from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from ml import pipeline
from ml.pipeline import (
    FEATURE_COLUMNS,
    Sample,
    binary_metrics,
    comparison_rows,
    read_dataset,
    require_training_labels,
    temporal_spatial_split,
)

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_labels.csv"


def sample(
    area: str,
    hour: int,
    flooded: bool,
    *,
    simulated: bool = False,
    verified: bool = True,
    event_hour: int | None = None,
    rule_score: int = 50,
) -> Sample:
    timestamp = datetime(2026, 1, 1, hour, tzinfo=UTC)
    event_at = (
        datetime(2026, 1, 1, event_hour, tzinfo=UTC) if event_hour is not None else None
    )
    return Sample(
        area_id=area,
        prediction_at=timestamp,
        event_at=event_at,
        flooded=flooded,
        verified=verified,
        is_simulated=simulated,
        rule_score=rule_score,
        features=tuple(0.5 for _ in FEATURE_COLUMNS),
    )


class DatasetValidationTests(unittest.TestCase):
    def test_synthetic_fixture_parses_but_cannot_train(self) -> None:
        rows = read_dataset(FIXTURE, horizon_hours=6)
        self.assertEqual(len(rows), 4)
        with self.assertRaisesRegex(ValueError, "at least 30"):
            require_training_labels(rows)

    def test_header_rejects_missing_columns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("area_id,flooded\n1,false\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid dataset header"):
                read_dataset(path, horizon_hours=6)

    def test_positive_event_must_fit_horizon(self) -> None:
        content = FIXTURE.read_text(encoding="utf-8").replace(
            "2026-01-01T02:00:00Z", "2026-01-01T08:00:00Z", 1
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "late-event.csv"
            path.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "within the 6-hour horizon"):
                read_dataset(path, horizon_hours=6)

    def test_real_verified_label_gate_is_exactly_30(self) -> None:
        rows = [
            sample(
                f"area-{index % 2}",
                index % 6,
                bool(index % 2),
                event_hour=(index % 6) + 1 if index % 2 else None,
            )
            for index in range(30)
        ]
        with self.assertRaisesRegex(ValueError, "found 29"):
            require_training_labels(rows[:29])
        self.assertEqual(len(require_training_labels(rows)), 30)

    def test_model_manifest_rejects_a_different_evaluation_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model_path = root / "model.txt"
            training_data = root / "training.csv"
            evaluation_data = root / "evaluation.csv"
            model_path.write_bytes(b"model artifact")
            training_data.write_text("training data\n", encoding="utf-8")
            evaluation_data.write_text("different data\n", encoding="utf-8")

            pipeline.write_model_manifest(model_path, training_data, 6)

            with self.assertRaisesRegex(ValueError, "dataset"):
                pipeline.validate_model_manifest(model_path, evaluation_data, 6)


class EvaluationLogicTests(unittest.TestCase):
    def test_split_holds_out_areas_and_future_times(self) -> None:
        rows = [
            sample(
                area, hour, bool(hour % 2), event_hour=hour + 1 if hour % 2 else None
            )
            for area in ("area-a", "area-b")
            for hour in range(6)
        ]
        training, holdout, details = temporal_spatial_split(rows)
        self.assertTrue(training)
        self.assertTrue(holdout)
        self.assertTrue(
            {row.area_id for row in training}.isdisjoint(row.area_id for row in holdout)
        )
        cutoff = datetime.fromisoformat(str(details["time_cutoff"]))
        self.assertTrue(all(row.prediction_at <= cutoff for row in training))
        self.assertTrue(all(row.prediction_at > cutoff for row in holdout))

    def test_metrics_and_max_score_review_decision(self) -> None:
        rows = [
            sample("area-a", 0, True, event_hour=2, rule_score=70),
            sample("area-b", 0, False, rule_score=20),
        ]
        metrics = binary_metrics(rows, [True, True])
        self.assertEqual(metrics["precision"], 0.5)
        self.assertEqual(metrics["recall"], 1.0)
        self.assertEqual(metrics["mean_lead_time_hours"], 2.0)

        decisions = comparison_rows(rows, [0.4, 0.9], divergence_threshold=20)
        self.assertEqual(decisions[0]["combined_score"], 70)
        self.assertTrue(decisions[0]["needs_review"])
        self.assertEqual(decisions[1]["combined_score"], 90)
        self.assertTrue(decisions[1]["needs_review"])

    def test_lead_time_counts_first_prediction_per_reported_event(self) -> None:
        rows = [
            sample("area-a", 0, True, event_hour=5),
            sample("area-a", 2, True, event_hour=5),
        ]
        metrics = binary_metrics(rows, [True, True])
        self.assertEqual(metrics["mean_lead_time_hours"], 5.0)
        self.assertEqual(metrics["true_positive_count"], 2)


if __name__ == "__main__":
    unittest.main()
