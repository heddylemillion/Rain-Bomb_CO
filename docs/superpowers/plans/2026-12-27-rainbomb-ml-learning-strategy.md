# RainBomb ML Learning and Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. This plan is a beginner's learning and operating roadmap; it does not authorize product-code changes.

**Goal:** Learn the RainBomb ML path from beginner concepts to a carefully evaluated offline model without treating practice data as real flood evidence.

**Architecture:** Follow the current offline CSV pipeline: validate time-aligned, verified labels; split by later time and held-out areas; train LightGBM; evaluate and explain results. The Risk Engine remains the only production source of risk scores and alerts.

**Tech Stack:** Existing Python ML project, `uv`, CSV, LightGBM, and SHAP; no new dependencies or database service are needed for the current pipeline.

**Spec:** `docs/superpowers/specs/2026-12-27-rainbomb-ml-learning-design.md`

## Global Constraints

- Risk scores used by the application come from the Risk Engine, not the chatbot, frontend, or experimental ML.
- Mock/seed data must be marked `is_simulated=true`; simulated labels never count toward ML training or evaluation.
- Every feature must be available at `prediction_at`; timestamps include a timezone.
- Negative labels require verified no-flood coverage for the full selected horizon.
- Do not use personal names, phone numbers, photos, or precise coordinates in the ML CSV.
- Do not claim that `event_at` is actual flood onset; it currently represents verified report time.
- Do not connect ML outputs to production alerts. ML scores are uncalibrated research values.
- The scripts require 30 verified, non-simulated rows, but Phase 10 says 30 events. Treat 30 independent verified events as the minimum planning gate; 30 rows alone do not prove this.
- Do not add a package, change an external-data adapter, or invent an endpoint as part of this learning plan.

## Review Focus

- **A simulated or unverified label appears in training:** verify it is excluded and cannot satisfy the eligible-label gate.
- **A negative sample lacks a fully observed forecast horizon:** reject it rather than calling it a verified no-flood.
- **A feature was recorded after prediction time:** remove/rebuild the row; never allow future information into the model.
- **Many rows describe the same flood event:** count and review independent events, not just CSV rows; the current schema has no explicit event ID.
- **A time/area split has too few samples or only one class:** stop and collect more representative data rather than weakening the split.

---

### Task 1: Learn the RainBomb ML map

**Files:**
- Read: `docs/BUILD_PLAN.md` (Phase 10)
- Read: `ml/README.md`
- Read: `ml/schema/labels_schema.md`
- Read: `ml/train.py`
- Read: `ml/evaluate.py`

**Interfaces:**
- Consumes: the existing Phase 10 design and CLI commands.
- Produces: a plain-language understanding of the flow `CSV → checks → split → model → evaluation`.

- [ ] **Step 1: Explain the four beginner terms**

Write one sentence in your own words for each:

1. A **feature** is a clue available before a prediction, such as a rainfall/runoff factor.
2. A **label** is the verified outcome the model is learning to predict.
3. **Training** is showing examples to the model so it can learn patterns.
4. **Evaluation** is checking predictions on examples that were kept out of training.

- [ ] **Step 2: Trace one CSV row**

Use the schema to point out `area_id`, `prediction_at`, `flooded`, `verified`,
`is_simulated`, and one feature. Explain why the feature must have been known at
`prediction_at`.

- [ ] **Step 3: Check understanding**

Done when you can explain why a flood report received after the prediction is a
label, not a feature available to that earlier prediction.

### Task 2: Practice the idea without making model claims

**Files:**
- Read: `ml/tests/fixtures/synthetic_labels.csv`
- Read: `ml/tests/test_pipeline.py`

**Interfaces:**
- Consumes: the terms from Task 1.
- Produces: a small hand-worked example that teaches features, labels, and false alarms; it is not a RainBomb dataset.

- [ ] **Step 1: Make a tiny paper example**

Create 5 made-up rows on paper with one made-up feature and a made-up
yes/no outcome. Mark the whole exercise **SIMULATED — LEARNING ONLY**.

- [ ] **Step 2: Hand-check the predictions**

Choose a simple rule such as “predict yes when the made-up feature is above a
chosen value.” Count correct warnings, missed yes outcomes, and false alarms.
Do not call this model performance.

- [ ] **Step 3: Confirm the safety boundary**

Run the dependency-free validator tests:

```bash
python3 -m unittest discover -s ml/tests -v
```

Expected: all validator tests pass, including rejection of simulated or
unverified rows for training eligibility. Never use the fixture to report
RainBomb metrics.

### Task 3: Check the real-data gate before training

**Files:**
- Read: `ml/schema/labels_schema.md`
- Read: `ml/pipeline.py`
- Read: `docs/BUILD_PLAN.md` (Phase 9 and Phase 10)

**Interfaces:**
- Consumes: the CSV requirements and validation rules.
- Produces: a go/no-go checklist for collecting real examples; no training yet.

- [ ] **Step 1: Choose the prediction question and horizon**

Write down what “flooded within the next N hours” means and why that horizon
would help a user. Do not copy the example six-hour horizon as a real-world
decision without domain review.

- [ ] **Step 2: Define a trustworthy positive and negative**

Document who verifies a flood report. For a negative, require evidence that the
area was observed and did not flood throughout the same full horizon.

- [ ] **Step 3: Check data provenance and event independence**

For each row, record where its label came from and whether another row belongs
to the same real flood. Do not count repeated time samples from one flood as
independent events. The current schema has no event ID, so resolve how this is
reviewed before using the 30-event target.

- [ ] **Step 4: Check the data gate**

Confirm all exact schema columns, timezone offsets, unique
`area_id`/`prediction_at` pairs, `verified=true`, and `is_simulated=false`.
Confirm there are at least 30 eligible rows, at least two areas, multiple
prediction times, and enough positives and negatives for both sides of the
holdout split. The code gate is necessary, not proof of sufficient evidence.

- [ ] **Step 5: Keep unresolved sources unresolved**

The current community-report export lacks time-aligned features. Do not invent
an agency API or imply that the export can provide those features. Confirm a
trusted source and lawful process for the required observations before building
the CSV.

### Task 4: Run the existing offline training

**Files:**
- Read: `ml/README.md`
- Use: verified, non-simulated CSV matching `ml/schema/labels_schema.md`

**Interfaces:**
- Consumes: a CSV that passed Task 3.
- Produces: a LightGBM model and its dataset/model manifest outside version control.

- [ ] **Step 1: Install the existing ML project dependencies**

From the repository root, follow the README:

```bash
uv sync --project ml
```

On macOS, install the documented OpenMP runtime only if required by LightGBM.
Do not add dependencies to the application.

- [ ] **Step 2: Train only on eligible real labels**

Use a private/local CSV path and a horizon already chosen in Task 3:

```bash
uv run --project ml python -m ml.train /path/to/verified_features.csv \
  --horizon-hours 6 --model-out /tmp/rainburst-model.txt
```

Replace `6` only with the reviewed horizon. Expected: model and
`/tmp/rainburst-model.txt.manifest.json` are written; otherwise stop and fix the
dataset/split issue rather than relaxing its checks.

- [ ] **Step 3: Protect the artifacts**

Keep the model and manifest together, outside Git. The manifest binds the
dataset hash, model hash, and horizon.

### Task 5: Evaluate without peeking

**Files:**
- Read: `ml/evaluate.py`
- Use: the exact same CSV, model, and horizon from Task 4

**Interfaces:**
- Consumes: the matching dataset/model manifest.
- Produces: offline metrics JSON, per-row comparison CSV, and feature explanation summary.

- [ ] **Step 1: Run held-out evaluation**

```bash
uv run --project ml python -m ml.evaluate /path/to/verified_features.csv \
  --horizon-hours 6 --model /tmp/rainburst-model.txt \
  --metrics-out /tmp/rainburst-evaluation.json \
  --predictions-out /tmp/rainburst-comparison.csv
```

Use the reviewed horizon from Task 3. Expected: evaluation checks the manifest,
uses later times and held-out areas, and writes the two outputs.

- [ ] **Step 2: Read the metrics in plain language**

Read precision as “of the warnings, how many were right?” and recall as “of
the verified floods, how many did the model warn about?” Read lead time only as
the current report-time proxy, not time before flood onset.

- [ ] **Step 3: Inspect disagreements and missed floods**

Review the holdout rows, especially false negatives and the rows flagged for a
large rule/model score difference. Record what data or labeling issue might
explain each case; do not assume SHAP proves cause.

- [ ] **Step 4: State limits beside every result**

Do not present accuracy or AUC as the current pipeline's result. State that
the probabilities are uncalibrated and that the small data gate does not
establish reliable real-world performance.

### Task 6: Decide whether to continue, collect more data, or stop

**Files:**
- Read: `docs/BUILD_PLAN.md` (Phase 9 and Phase 10)
- Use: Task 5 outputs and event-level data review

**Interfaces:**
- Consumes: holdout results, label review, and unresolved Phase 9 readiness work.
- Produces: a written go/no-go decision for further offline research only.

- [ ] **Step 1: Review by area, time, event, and class**

Check whether the holdout covers distinct places, later dates, positive and
negative cases, and independent flood events. If not, stop and collect better
data.

- [ ] **Step 2: Review Phase 9 readiness**

Track the remaining hardening, privacy, expert-review, and pilot-readiness
items in `docs/BUILD_PLAN.md`. Passing ML tests does not complete Phase 9.

- [ ] **Step 3: Keep the production boundary**

Even if the offline results look promising, do not connect ML scores to
production risk scores, alerts, chatbot answers, or user-facing warnings.
Any future operational use needs a separately reviewed design and evidence
threshold.

### Final Verification: Reproduce and explain the result

**Files:**
- Use: `ml/README.md`, `ml/schema/labels_schema.md`, saved local artifacts, and the evaluation outputs

**Interfaces:**
- Consumes: all completed tasks.
- Produces: a beginner-readable report and a repeatable checklist.

- [ ] Re-run `python3 -m unittest discover -s ml/tests -v`; expected: validator tests pass.
- [ ] Verify model and manifest refer to the same dataset hash and forecast horizon.
- [ ] Verify every reported row is verified, non-simulated, and time-aligned.
- [ ] Report row count and independently reviewed event count separately.
- [ ] Explain precision, recall, and report-time lead proxy without claiming production readiness.
- [ ] Confirm no ML score is used by production code or alerts.
- [ ] If any item fails, label the result **not ready** and state the specific missing evidence.
