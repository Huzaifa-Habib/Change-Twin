# ml

**Purpose.** Severity ranking of confirmed FAILs (module M4, owner Jahanzaib).

**What is here**
- `rubric.md`: the labelling rubric, with worked examples that give properties only and no levels.
- `features.md`: the eight features of PROJECT_SPEC section 8, their sources in `result.json` and their
  missing-value rules.
- `rows.py`: `FeatureRow` (eight features, a topology and a class), `FEATURE_NAMES` (column order,
  re-exported from `changetwin/features.py` so training columns and run-time vectors are one tuple) and
  `LEVELS` (High, Medium, Low).
- `metrics.py`: `macro_f1` over High, Medium and Low (all three always count, `zero_division=0`). Moved
  out of `train.py` in Phase 2 task 6 so `baseline.py` can use it without importing `train.py`.
- `baseline.py` (Phase 2 task 6): the rule-based baseline of PROJECT_SPEC section 8 and nothing more:
  `baseline_score` (= `rule_priority` x `affected_flows`, on a `FeatureRow` or the eight values of
  `changetwin.features.FeatureVector.values()`), `BaselineCutoffs` (`classify`, `predict`: High if
  score >= `high`, Medium if score >= `low`, else Low; `low <= high`, both finite), `candidate_cutoffs`
  and `fit_baseline` (best training macro-F1 over every candidate pair, ties to the smallest pair;
  training rows only). It does not encode `rubric.md`: that would be a tool suggesting labels. Tests:
  `tests/unit/test_baseline.py`.
- `train.py`: leave-one-topology-out evaluation of the Random Forest
  (`n_estimators=100, max_depth=4, random_state=42`) against the rule-based baseline
  (`rule_priority` x `affected_flows`, cut-offs fitted on training rows only), macro-F1, and saving and
  loading a model with its SHA-256. The baseline and `macro_f1` live in `baseline.py` and `metrics.py`
  and are re-exported here. Public functions: `macro_f1`, `baseline_score`, `fit_baseline`,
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

**Example (features of a FAIL, then the baseline)**
```python
from changetwin.features import build_all_features
from ml.baseline import BaselineCutoffs

vectors = build_all_features(result)  # one vector per changetwin FAIL entry
cutoffs = BaselineCutoffs(low=2.0, high=12.0)  # in evaluation: fit_baseline(training rows)
cutoffs.predict([v.values() for v in vectors])
```

**Planned:** the label sheet, `ml/kappa.py` and training on real labels (Phase 4).
