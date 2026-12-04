# ml/experiments

**Purpose.** Small, reproducible experiments that back a statement in an ADR. Each one uses clearly
synthetic rows from `ml/synthetic.py`, writes nothing to disk and never creates or suggests a severity label.

**What is here**
- `base_value.py` (ADR 0009, issue #29; written by `huzaifa-m5`, the ADR's author, for Jahanzaib's M4
  ranking work): fits the spec's Random Forest on synthetic rows, splits each prediction into per-tree path
  contributions, and compares two base values. Public names: `TreeArrays`, `tree_arrays`, `node_shares`,
  `path_contributions`, `forest_contributions`, `training_share`, `run`, `describe`, `Outcome`, `main`.
  Tests: `tests/unit/test_base_value_experiment.py`.

**Example**
```
uv run python -m ml.experiments.base_value                 # seed 2026, 30 rows per synthetic topology
uv run python -m ml.experiments.base_value --seed 7
```
It exits 0 when the mean of the trees' root-node class shares makes `base + sum(contributions)` equal
`predict_proba` within 1e-9 for every row, and 1 otherwise. The class shares describe random data and mean
nothing about ChangeTwin.
