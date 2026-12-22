"""Evaluate a trained model on a later-time, held-out-area dataset split."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from ml.pipeline import (
    FEATURE_COLUMNS,
    Sample,
    binary_metrics,
    comparison_rows,
    feature_matrix,
    read_dataset,
    require_both_classes,
    require_training_labels,
    temporal_spatial_split,
    validate_model_manifest,
)

# ASSUMPTION: a 20-point disagreement is material for offline review; domain experts
# must confirm or revise this before interpreting any operational policy.
DEFAULT_DIVERGENCE_THRESHOLD = 20


def _shap_summary(model: Any, samples: list[Sample]) -> dict[str, float]:
    import numpy as np
    import shap

    matrix = np.asarray(feature_matrix(samples), dtype=float)
    values = shap.TreeExplainer(model).shap_values(matrix)
    if isinstance(values, list):
        values = values[1]
    values = np.asarray(values)
    if values.ndim == 3:
        values = values[:, :, 1]
    if values.shape != matrix.shape:
        raise ValueError("SHAP returned an unexpected feature matrix shape")
    return {
        name: round(float(np.abs(values[:, index]).mean()), 6)
        for index, name in enumerate(FEATURE_COLUMNS)
    }


def _write_predictions(path: Path, rows: list[dict[str, int | bool | str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = (
        "area_id",
        "prediction_at",
        "ml_score",
        "rule_score",
        "combined_score",
        "needs_review",
    )
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--horizon-hours", type=float, required=True)
    parser.add_argument("--probability-threshold", type=float, default=0.5)
    parser.add_argument(
        "--divergence-threshold",
        type=int,
        default=DEFAULT_DIVERGENCE_THRESHOLD,
    )
    parser.add_argument("--metrics-out", type=Path, required=True)
    parser.add_argument("--predictions-out", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if not 0 < args.probability_threshold < 1:
            raise ValueError("probability_threshold must be between 0 and 1")
        samples = require_training_labels(
            read_dataset(args.dataset, args.horizon_hours)
        )
        training, testing, split = temporal_spatial_split(samples)
        require_both_classes(training, "training")
        require_both_classes(testing, "holdout")
        dataset_sha256 = validate_model_manifest(
            args.model, args.dataset, args.horizon_hours
        )

        import lightgbm as lgb

        model = lgb.Booster(model_file=str(args.model))
        if model.feature_name() != list(FEATURE_COLUMNS):
            raise ValueError("model feature names do not match the dataset schema")
        probabilities = [
            float(value) for value in model.predict(feature_matrix(testing))
        ]
        predicted = [value >= args.probability_threshold for value in probabilities]
        decisions = comparison_rows(testing, probabilities, args.divergence_threshold)
        counts = {
            "review_flagged_rows": sum(bool(row["needs_review"]) for row in decisions),
        }
        report: dict[str, Any] = {
            "scope": "offline_experiment_only",
            "dataset_sha256": dataset_sha256,
            "horizon_hours": args.horizon_hours,
            "split": split,
            "training_rows": len(training),
            "holdout_rows": len(testing),
            "probability_threshold": args.probability_threshold,
            "metrics": binary_metrics(testing, predicted),
            "shap_mean_absolute_contribution": _shap_summary(model, testing),
            "decision_policy": {
                "combined_score": "max(ml_score, rule_score)",
                "review_threshold_points": args.divergence_threshold,
            },
            "counts": counts,
        }
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        args.metrics_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        _write_predictions(args.predictions_out, decisions)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    print(f"Offline evaluation saved to {args.metrics_out}")
    print(f"Per-row comparisons saved to {args.predictions_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
