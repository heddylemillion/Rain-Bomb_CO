"""Train an offline LightGBM baseline from verified, real labels."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ml.pipeline import (
    FEATURE_COLUMNS,
    feature_matrix,
    read_dataset,
    require_both_classes,
    require_training_labels,
    temporal_spatial_split,
    write_model_manifest,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--horizon-hours", type=float, required=True)
    parser.add_argument("--model-out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    try:
        samples = require_training_labels(
            read_dataset(args.dataset, args.horizon_hours)
        )
        training, testing, _split = temporal_spatial_split(samples)
        require_both_classes(training, "training")
        import lightgbm as lgb

        dataset = lgb.Dataset(
            feature_matrix(training),
            label=[int(sample.flooded) for sample in training],
            feature_name=list(FEATURE_COLUMNS),
        )
        model = lgb.train(
            {
                "objective": "binary",
                "learning_rate": 0.05,
                "num_leaves": 15,
                "seed": args.seed,
                "verbosity": -1,
            },
            dataset,
            num_boost_round=100,
        )
        args.model_out.parent.mkdir(parents=True, exist_ok=True)
        model.save_model(str(args.model_out))
        write_model_manifest(args.model_out, args.dataset, args.horizon_hours)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    print(
        f"Offline model saved to {args.model_out}; "
        f"trained on {len(training)} verified real rows; "
        f"{len(testing)} rows reserved for later holdout evaluation."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
