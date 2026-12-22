"""Shared dataset validation and offline evaluation helpers."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

MIN_VERIFIED_LABELS = 30
FEATURE_COLUMNS = (
    "runoff_factor",
    "drainage_factor",
    "tide_factor",
    "canal_factor",
    "lowland_factor",
    "exposure",
    "compound_flag",
    "missing_input_count",
)
REQUIRED_COLUMNS = (
    "area_id",
    "prediction_at",
    "event_at",
    "flooded",
    "verified",
    "is_simulated",
    "rule_score",
    *FEATURE_COLUMNS,
)


@dataclass(frozen=True)
class Sample:
    area_id: str
    prediction_at: datetime
    event_at: datetime | None
    flooded: bool
    verified: bool
    is_simulated: bool
    rule_score: int
    features: tuple[float, ...]


def _parse_bool(value: str, column: str, line: int) -> bool:
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise ValueError(f"line {line}: {column} must be true or false")
    return normalized == "true"


def _parse_timestamp(value: str, column: str, line: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as error:
        raise ValueError(
            f"line {line}: {column} must be an ISO 8601 timestamp"
        ) from error
    if parsed.utcoffset() is None:
        raise ValueError(f"line {line}: {column} must include a timezone")
    return parsed


def read_dataset(path: Path, horizon_hours: float) -> list[Sample]:
    if not math.isfinite(horizon_hours) or horizon_hours <= 0:
        raise ValueError("horizon_hours must be a positive finite number")

    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None:
            raise ValueError("dataset is empty or missing its header")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("dataset header contains duplicate columns")
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames)
        extra = set(reader.fieldnames) - set(REQUIRED_COLUMNS)
        if missing or extra:
            details = []
            if missing:
                details.append(f"missing columns: {', '.join(sorted(missing))}")
            if extra:
                details.append(f"unexpected columns: {', '.join(sorted(extra))}")
            raise ValueError("invalid dataset header; " + "; ".join(details))

        samples: list[Sample] = []
        seen: set[tuple[str, datetime]] = set()
        for line, row in enumerate(reader, start=2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"line {line}: row has a missing or extra field")
            area_id = row["area_id"].strip()
            if not area_id:
                raise ValueError(f"line {line}: area_id cannot be empty")
            prediction_at = _parse_timestamp(
                row["prediction_at"], "prediction_at", line
            )
            duplicate_key = (area_id, prediction_at)
            if duplicate_key in seen:
                raise ValueError(f"line {line}: duplicate area_id and prediction_at")
            seen.add(duplicate_key)

            flooded = _parse_bool(row["flooded"], "flooded", line)
            event_text = row["event_at"].strip()
            event_at = (
                _parse_timestamp(event_text, "event_at", line) if event_text else None
            )
            if flooded and event_at is None:
                raise ValueError(f"line {line}: flooded rows require event_at")
            if not flooded and event_at is not None:
                raise ValueError(
                    f"line {line}: non-flooded rows must leave event_at empty"
                )
            if event_at is not None:
                lead_hours = (event_at - prediction_at).total_seconds() / 3600
                if lead_hours <= 0 or lead_hours > horizon_hours:
                    raise ValueError(
                        f"line {line}: event_at must be after prediction_at and "
                        f"within the {horizon_hours:g}-hour horizon"
                    )

            verified = _parse_bool(row["verified"], "verified", line)
            is_simulated = _parse_bool(row["is_simulated"], "is_simulated", line)
            try:
                rule_score = int(row["rule_score"])
            except ValueError as error:
                raise ValueError(
                    f"line {line}: rule_score must be an integer"
                ) from error
            if not 0 <= rule_score <= 100:
                raise ValueError(f"line {line}: rule_score must be between 0 and 100")

            values: list[float] = []
            for column in FEATURE_COLUMNS:
                try:
                    value = float(row[column])
                except ValueError as error:
                    raise ValueError(
                        f"line {line}: {column} must be numeric"
                    ) from error
                if not math.isfinite(value):
                    raise ValueError(f"line {line}: {column} must be finite")
                if column == "compound_flag":
                    if value not in {0.0, 1.0}:
                        raise ValueError(f"line {line}: compound_flag must be 0 or 1")
                elif column == "missing_input_count":
                    if value < 0 or not value.is_integer():
                        raise ValueError(
                            f"line {line}: missing_input_count must be a non-negative integer"
                        )
                elif not 0 <= value <= 1:
                    raise ValueError(f"line {line}: {column} must be between 0 and 1")
                values.append(value)

            samples.append(
                Sample(
                    area_id=area_id,
                    prediction_at=prediction_at,
                    event_at=event_at,
                    flooded=flooded,
                    verified=verified,
                    is_simulated=is_simulated,
                    rule_score=rule_score,
                    features=tuple(values),
                )
            )
    if not samples:
        raise ValueError("dataset has a header but no rows")
    return samples


def require_training_labels(samples: list[Sample]) -> list[Sample]:
    eligible = [
        sample for sample in samples if sample.verified and not sample.is_simulated
    ]
    if len(eligible) < MIN_VERIFIED_LABELS:
        raise ValueError(
            f"Training/evaluation blocked: found {len(eligible)} verified, "
            f"non-simulated labels; at least {MIN_VERIFIED_LABELS} are required. "
            "Synthetic or unverified rows cannot satisfy this gate."
        )
    return eligible


def temporal_spatial_split(
    samples: list[Sample],
) -> tuple[list[Sample], list[Sample], dict[str, str | list[str]]]:
    areas = sorted({sample.area_id for sample in samples})
    times = sorted({sample.prediction_at for sample in samples})
    if len(areas) < 2:
        raise ValueError("temporal/spatial split requires at least two distinct areas")
    if len(times) < 2:
        raise ValueError(
            "temporal/spatial split requires at least two prediction times"
        )

    holdout_count = min(len(areas) - 1, max(1, math.ceil(len(areas) * 0.2)))
    holdout_areas = areas[-holdout_count:]
    cutoff_index = min(len(times) - 2, max(0, math.ceil(len(times) * 0.8) - 1))
    cutoff = times[cutoff_index]
    training = [
        sample
        for sample in samples
        if sample.area_id not in holdout_areas and sample.prediction_at <= cutoff
    ]
    testing = [
        sample
        for sample in samples
        if sample.area_id in holdout_areas and sample.prediction_at > cutoff
    ]
    if not training or not testing:
        raise ValueError(
            "temporal/spatial split produced an empty training or holdout set; "
            "provide more rows across multiple areas and times"
        )
    return (
        training,
        testing,
        {
            "time_cutoff": cutoff.isoformat(),
            "holdout_areas": holdout_areas,
        },
    )


def require_both_classes(samples: list[Sample], split_name: str) -> None:
    if {sample.flooded for sample in samples} != {False, True}:
        raise ValueError(
            f"{split_name} split must contain flooded and non-flooded labels"
        )


def feature_matrix(samples: list[Sample]) -> list[tuple[float, ...]]:
    return [sample.features for sample in samples]


def binary_metrics(
    samples: list[Sample], predictions: list[bool]
) -> dict[str, float | int | None]:
    if len(samples) != len(predictions):
        raise ValueError("prediction count must match sample count")
    true_positive = sum(
        sample.flooded and predicted for sample, predicted in zip(samples, predictions)
    )
    false_positive = sum(
        not sample.flooded and predicted
        for sample, predicted in zip(samples, predictions)
    )
    false_negative = sum(
        sample.flooded and not predicted
        for sample, predicted in zip(samples, predictions)
    )
    first_prediction_by_event: dict[tuple[str, datetime], datetime] = {}
    for sample, predicted in zip(samples, predictions):
        if not predicted or not sample.flooded or sample.event_at is None:
            continue
        key = (sample.area_id, sample.event_at)
        first_prediction_by_event[key] = min(
            sample.prediction_at,
            first_prediction_by_event.get(key, sample.prediction_at),
        )
    lead_times = [
        (event_at - prediction_at).total_seconds() / 3600
        for (_, event_at), prediction_at in first_prediction_by_event.items()
    ]
    return {
        "precision": (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else None
        ),
        "recall": (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else None
        ),
        "mean_lead_time_hours": (
            sum(lead_times) / len(lead_times) if lead_times else None
        ),
        "true_positive_count": true_positive,
    }


def comparison_rows(
    samples: list[Sample],
    probabilities: list[float],
    divergence_threshold: int,
) -> list[dict[str, int | bool | str]]:
    if len(samples) != len(probabilities):
        raise ValueError("probability count must match sample count")
    if not 1 <= divergence_threshold <= 100:
        raise ValueError("divergence_threshold must be between 1 and 100")

    rows = []
    for sample, probability in zip(samples, probabilities):
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("model probabilities must be finite and between 0 and 1")
        ml_score = int(probability * 100 + 0.5)
        rows.append(
            {
                "area_id": sample.area_id,
                "prediction_at": sample.prediction_at.isoformat(),
                "ml_score": ml_score,
                "rule_score": sample.rule_score,
                "combined_score": max(ml_score, sample.rule_score),
                "needs_review": abs(ml_score - sample.rule_score)
                >= divergence_threshold,
            }
        )
    return rows


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _model_manifest_path(model_path: Path) -> Path:
    return model_path.with_name(f"{model_path.name}.manifest.json")


def write_model_manifest(
    model_path: Path, dataset_path: Path, horizon_hours: float
) -> None:
    if not math.isfinite(horizon_hours) or horizon_hours <= 0:
        raise ValueError("horizon_hours must be a positive finite number")
    manifest = {
        "version": 1,
        "model_sha256": _file_sha256(model_path),
        "dataset_sha256": _file_sha256(dataset_path),
        "horizon_hours": horizon_hours,
    }
    _model_manifest_path(model_path).write_text(
        json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8"
    )


def validate_model_manifest(
    model_path: Path, dataset_path: Path, horizon_hours: float
) -> str:
    manifest_path = _model_manifest_path(model_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ValueError(
            f"model manifest not found at {manifest_path}; retrain the model"
        ) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid model manifest at {manifest_path}") from error

    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("unsupported or invalid model manifest")
    if manifest.get("horizon_hours") != horizon_hours:
        raise ValueError("model manifest horizon does not match evaluation horizon")
    if manifest.get("model_sha256") != _file_sha256(model_path):
        raise ValueError("model file does not match its manifest")
    dataset_sha256 = _file_sha256(dataset_path)
    if manifest.get("dataset_sha256") != dataset_sha256:
        raise ValueError("evaluation dataset does not match the model training dataset")
    return dataset_sha256
