# Offline training dataset schema

This CSV is an offline input to `ml/train.py` and `ml/evaluate.py`. It is not an
API contract and must never be fed into production risk scoring. Do not include
names, phone numbers, photos, or precise coordinates.

The file must have exactly the following columns. Header order may vary.

| Column | Type / unit | Meaning |
|---|---|---|
| `area_id` | Non-empty string | Stable tambon identifier used only for spatial holdout. |
| `prediction_at` | ISO 8601 timestamp with timezone | Time when all feature values were available. |
| `event_at` | ISO 8601 timestamp with timezone, or empty | Time of the verified flood report for positive rows; empty for negative rows. This is a report-time proxy, not verified flood onset. |
| `flooded` | `true` or `false` | Verified flood label within the supplied `--horizon-hours`; negative rows need a verified no-flood observation covering the same horizon. |
| `verified` | `true` or `false` | Expert/admin verification state. Only `true` rows are eligible. |
| `is_simulated` | `true` or `false` | Provenance marker. Simulated rows are never eligible for training or evaluation. |
| `rule_score` | Integer, 0–100 | Score produced by the existing Risk Engine at `prediction_at`; comparison only, not a model feature. |
| `runoff_factor` | Number, 0–1 | `components.factors.runoff.value` at `prediction_at`. |
| `drainage_factor` | Number, 0–1 | `components.factors.drainage.value` at `prediction_at`. |
| `tide_factor` | Number, 0–1 | `components.factors.tide.value` at `prediction_at`. |
| `canal_factor` | Number, 0–1 | `components.factors.canal.value` at `prediction_at`. |
| `lowland_factor` | Number, 0–1 | `components.factors.lowland.value` at `prediction_at`. |
| `exposure` | Number, 0–1 | Area exposure from the Risk Engine components at `prediction_at`. |
| `compound_flag` | `0` or `1` | Risk Engine compound-event flag at `prediction_at`; model feature only. |
| `missing_input_count` | Non-negative integer | Number of missing Risk Engine inputs at `prediction_at`. |

Use one row per `area_id` and `prediction_at`. Every feature and `rule_score`
must be known at prediction time; do not use values from after `prediction_at`.
All timestamps must include an offset. Positive `event_at` values must occur
after `prediction_at` and within the CLI horizon.

The pipeline requires at least 30 verified, non-simulated rows and at least two
areas. It then trains on earlier rows from training areas and evaluates only
later rows from held-out areas. Small datasets may not produce usable splits;
the pipeline stops instead of silently weakening the split. Metrics are
exploratory; they must not be presented as production performance.

The reported mean lead time is measured to the first positive prediction for
each area/report-time pair. Because `event_at` is report time, it is only a
proxy for time until the flood was reported, not time before the flood began.
The ML score is a predicted probability scaled to 0–100; it is not a calibrated
or production risk score.

The current community-label export contains labels but not the time-aligned
Risk Engine feature columns above. Prepare and review this dataset separately;
the ML scripts do not query or modify any application database.
