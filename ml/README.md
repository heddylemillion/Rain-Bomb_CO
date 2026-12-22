# ML experiments (Phase 10)

This directory is an offline research pipeline; it does not change application
scores or connect to the backend. The existing Risk Engine remains the sole
source of production risk scores.

## Dataset gate

Training and evaluation require at least 30 **verified, non-simulated** labels.
The current community-report export does not include time-aligned feature values,
so prepare a CSV matching [`schema/labels_schema.md`](schema/labels_schema.md).
The validator checks the exact columns, timestamps, labels, numeric ranges,
duplicate area/times, and prediction horizon. It never accepts simulated or
unverified rows toward the 30-label gate.

## Commands

From the repository root, install the isolated ML dependencies:

```bash
uv sync --project ml
```

On macOS, LightGBM also needs the OpenMP runtime (`libomp`), which must be
installed separately with the machine's package manager.

Train an offline LightGBM model. Training also writes a `.manifest.json` file
beside the model. Keep both generated artifacts together and outside version
control:

```bash
uv run --project ml python -m ml.train /path/to/verified_features.csv \
  --horizon-hours 6 --model-out /tmp/rainburst-model.txt
```

Evaluate the exact same CSV used for training; the manifest binds its hash,
the model hash, and the prediction horizon, and evaluation stops if any differ.
Evaluation uses a later-time, held-out-area split and produces SHAP summary and
row-level comparison files:

```bash
uv run --project ml python -m ml.evaluate /path/to/verified_features.csv \
  --horizon-hours 6 --model /tmp/rainburst-model.txt \
  --metrics-out /tmp/rainburst-evaluation.json \
  --predictions-out /tmp/rainburst-comparison.csv
```

The split reserves later timestamps and separate area IDs for holdout. The
evaluation reports precision, recall, and mean lead time from prediction to
verified report time (the earliest positive prediction per event; a proxy, not
confirmed flood onset). The ML score is a predicted probability scaled to
0–100, not a calibrated production risk score. It deliberately does not report
accuracy or AUC. The comparison output uses the higher of the ML
score and rule score and flags differences of at least 20 points for review.
That 20-point threshold is an offline assumption and needs expert confirmation.
These outputs are advisory research results only and must not be connected to
production alerting.

## Synthetic fixture and tests

`tests/fixtures/synthetic_labels.csv` exists only to test parsing and rejection.
It is marked `is_simulated=true`, cannot pass the training gate, and must never
be used to report model metrics. Run the dependency-free validator tests with:

```bash
python3 -m unittest discover -s ml/tests -v
```
