# ml

**Purpose.** Severity ranking of confirmed FAILs (module M4, owner Jahanzaib).

**What is here**
- `rubric.md`: the labelling rubric, with worked examples that give properties only and no levels.
- `features.md`: the eight features of PROJECT_SPEC section 8, their sources in `result.json` and their
  missing-value rules.
- `rows.py`: `FeatureRow` (eight features, a topology and a class), `FEATURE_NAMES` (column order) and
  `LEVELS` (High, Medium, Low).
- `train.py`: leave-one-topology-out evaluation of the Random Forest
  (`n_estimators=100, max_depth=4, random_state=42`) against the rule-based baseline
  (`rule_priority` x `affected_flows`, cut-offs fitted on training rows only), macro-F1, and saving and
  loading a model with its SHA-256. Public functions: `macro_f1`, `baseline_score`, `fit_baseline`,
  `leave_one_topology_out`, `check_no_leak`, `make_model`, `fit_model`, `predict`, `evaluate`,
  `sha256_file`, `save_model`, `recorded_sha256`, `load_model`, `dry_run`, `main`.
- `synthetic.py`: `generate_rows(seed, rows_per_topology)`, clearly synthetic rows for the Phase 1 dry run
  (topologies `SYN-A`, `SYN-B`, `SYN-C`, classes from random weights). They are never written to disk and are
  not labels.
- `experiments/`: small, reproducible experiments that back a statement in an ADR (see
  `experiments/README.md`). `base_value.py` is the evidence for ADR 0009 ("Evidence for the base value"): it fits
  the spec's forest on synthetic rows only from `synthetic.py`, splits each prediction into per-tree path
  contributions and checks which base value makes them add up to `predict_proba`. It writes nothing to disk and
  makes no labels. Run it with `uv run python -m ml.experiments.base_value` (`--seed` for another draw); it exits
  0 when the mean of the trees' root-node class shares makes the sum exact within 1e-9 for every row. Tests:
  `tests/unit/test_base_value_experiment.py`.
- Errors: `TrainingError`, `FeatureRowError`, `LeakageError` and `ModelIntegrityError` live in
  `changetwin/errors.py` (all subclasses of `ChangeTwinError`), as CLAUDE.md requires.

**Rules**
- Severity labels are made only by two team members labelling independently; no tool or AI fills or
  suggests them. No code here reads `cases/` (an architecture test checks this).
- A model file is unpickled only after its SHA-256 matches the record written at training time
  (`<model>.sha256`); on a mismatch `load_model` raises `ModelIntegrityError` without loading.
- Model files go to `ml/models/`, which is gitignored. No model is committed in Phase 1; the real
  `ml/model.joblib` and its SHA-256 arrive in Phase 4.

**Example (synthetic dry run)**
```
uv run python -m ml.train --dry-run            # seed 2026, 30 rows per synthetic topology
uv run python -m ml.train --dry-run --seed 7   # another synthetic draw
```
The command logs per-fold, mean and pooled macro-F1 for the model and the baseline, writes
`ml/models/dry-run-model.joblib`, its `.sha256` sidecar and `dry-run-metrics.json` (marked
`"synthetic": true`), and loads the model back through the hash check. The numbers describe random data and
mean nothing about ChangeTwin.

**Planned:** `changetwin/features.py` and `ml/baseline.py` (Phase 2), the label sheet, `ml/kappa.py` and
training on real labels (Phase 4).
