# RainBomb ML Learning Strategy — Design

## Intent

Help a beginner learn how machine learning fits into RainBomb, then safely
understand and run the existing offline ML pipeline when real data is ready.
Learning examples must never be presented as evidence that the flood model
works.

## Goals

- Teach the ideas in small steps using plain language and concrete examples.
- Reuse the existing CSV, LightGBM, validation, evaluation, and SHAP pipeline.
- Make data quality and honest evaluation prerequisites for real model claims.
- Keep the Risk Engine as the only source of production risk scores and alerts.

## Non-goals

- No application code changes, new dependencies, database setup, or ML service.
- No production use of model scores or automated alerts.
- No invented external-data endpoint or assumption that community reports already
  contain time-aligned features.

## Anti-goals

- Never train or report model performance from simulated/unverified labels.
- Never treat many prediction rows from one flood as many independent flood
  events.
- Never use values learned after `prediction_at` as model inputs.
- Never claim report time is the same as the actual start of flooding.

## Approaches

1. **Learn model concepts first (chosen):** use small, clearly labeled teaching
   examples to understand features, labels, prediction, and evaluation, then
   inspect and use RainBomb's existing pipeline. This fits the user's beginner
   goal without confusing practice data with evidence.
2. **Prepare real data before teaching models:** maximizes early relevance to
   the real system but makes the first learning steps depend on collecting and
   verifying data.
3. **Build a database-backed ML platform first:** adds infrastructure that the
   current CSV-based offline pipeline does not need.

## Design

The learning path begins with concepts and a guided tour of the current code,
then moves to real time-aligned labels, gated offline training, held-out
evaluation, and a shadow-only recommendation. Teaching examples may explain
ideas but cannot pass as RainBomb evidence. The plan will identify the mismatch
between the code's 30-row gate and Phase 10's 30-event requirement; event
independence and label quality need review before interpreting any metrics.

## Constraints

- Training and evaluation read CSV; PostgreSQL is not required by the current
  ML scripts.
- Each eligible row needs a verified label, `is_simulated=false`, and features
  known at its timezone-aware `prediction_at`.
- A negative label needs verified no-flood coverage for the same forecast
  horizon.
- Evaluation holds out later times and separate areas, and requires both
  classes in training and holdout.
- The existing evaluation reports precision, recall, and a report-time-based
  lead-time proxy; it deliberately does not report accuracy or AUC.
- The ML probability scaled to 0–100 is not a calibrated production risk score.

## Open decisions for later, not assumed here

- Which forecast horizon is useful to pilot users and can be supported by
  trustworthy labels.
- Which flood reports count as verified and how independent flood events are
  identified.
- What evidence and expert review would be required before any operational
  pilot.
