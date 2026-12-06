# changetwin (Python package)

**Purpose.** The ChangeTwin engine: input and inventory (M1), Batfish verification (M2), coverage gate (M3)
and failure ranking (M4). The engine modules arrive in Phase 2.

**What is here in Phase 0**
- `__init__.py`: package docstring and `__version__`.
- `errors.py`: `ChangeTwinError` and its subclasses `SchemaError`, `GoldenFileError`, `UploadRejectedError`
  and `TrainingError` (M4, with `FeatureRowError`, `LeakageError`, `ModelIntegrityError`).
- `schema.py`: frozen Pydantic models for the four data formats (PROJECT_SPEC section 4, ADR 0004):
  `Inventory`, `RulesFile`, `CaseSpec`, `Result` (and `ResultBody`, a result without its volatile
  fields). Loaders `load_inventory`, `load_rules`, `load_case`, `load_result` read files of at most 1 MiB,
  parse YAML only with `yaml.safe_load`, and raise `SchemaError` with a short message. Cross-file checks
  `check_rules_against_inventory`, `check_result_against_rules`, `check_result_against_case`; also
  `is_valid_identifier` and `json_schema`.
- `golden.py`: the golden regression checker used by `nox -s regression` and `nox -s update-golden`.
  A golden file has the shape of `schema.ResultBody`. Public functions: `load_golden_dir`,
  `load_golden_case`, `summary_line`, `format_change_line`, `record_golden_change`, `main`.

**Example**
```python
from pathlib import Path
from changetwin.schema import check_rules_against_inventory, load_inventory, load_rules

examples = Path("docs/schemas/examples")
rules = load_rules(examples / "rules.yaml")
check_rules_against_inventory(rules, load_inventory(examples / "inventory.json"))
rules.by_id("R1").expect
# <Expect.DENY: 'DENY'>

from changetwin.golden import load_golden_dir, summary_line

cases = load_golden_dir(Path("tests/golden"))
summary_line(cases, Path("tests/golden"))
# 'regression: 0 golden cases (tests/golden has no case files yet)'
```
Command line: `uv run python -m changetwin.golden check tests/golden`.

## Secret masking (`masking.py`, M1)

**Purpose.** Mask passwords and community strings in the copies ChangeTwin shares: the evidence files
and the report (threat model control C34). **Never** call it on a config given to Batfish (control C35): a
masked line can itself cause a parse warning and change the verdict. The module is pure and imports only
the standard library (checked by `tests/unit/test_architecture.py`). It was moved here from
`tools/evidence.py` in Phase 2 task 3 with the same behaviour; `tools/evidence.py` switches to it in task 13.
The file is not called `secrets.py` (the name in the first plan) because `.gitignore` and the pre-commit
hook `forbid-secret-files` block that name on purpose.

**What it masks.** The word after `password`, `secret`, `authentication-key`, `key-string` and `md5` (after
an optional one-digit encryption type), the word after `community`, the community of
`snmp-server host <addr> [traps|informs] [version <v> [<level>]] <community>`, and server keys
(`tacacs-server key`, `radius-server key`, and `key <type> <value>` in a server block). Keywords match whole
words in any case. Each secret becomes `<masked>`; all spacing and line endings stay exactly as they were,
and masking twice changes nothing.

**Public names**
- `MASK`: the replacement text, `"<masked>"`.
- `mask_line(line)`, `mask_text(text)`: return the masked text and the number of values replaced.
- `mask_value(value)`: masks every string inside a JSON value; keys, numbers, booleans and nulls are kept.
- `mask_answer(answer)`: masks only `answerElements[i].rows` of a raw Batfish answer and returns a copy.
- `JsonValue`: the type of a value parsed from JSON.

**Example**
```python
from changetwin.masking import mask_line, mask_text

mask_line("enable secret 5 $1$abcd$xyz")
# ('enable secret 5 <masked>', 1)
mask_text("hostname edge\nsnmp-server community public RO\n")
# ('hostname edge\nsnmp-server community <masked> RO\n', 1)
```

## Ranking features (M4, `features.py`)
Owner: Jahanzaib (agent `jahanzaib-m4`), Phase 2 task 6. Builds the eight features of `ml/features.md`
(PROJECT_SPEC section 8) for one failing rule entry of a `changetwin` result. PASS, UNKNOWN and other
workflows get no vector. Missing or out-of-range values raise `FeatureRowError`; nothing is imputed.
`change_type` maps ACL to 1, ROUTE to 0 and MIXED to 1. It imports only the standard library,
`changetwin.schema` and `changetwin.errors` (never `ml/`, `api/`, `web/` or pybatfish; tested).
- `FEATURE_NAMES`, `RULE_COUNT`, `FeatureVector` (`values()`, `as_dict()`).
- `build_features(result, rule)` (run time), `build_all_features(result)` (one per FAIL entry),
  `build_dataset_features(result, case, rules, rule)` (runs `check_result_against_rules` and
  `check_result_against_case` first; case fields are never features).
- `change_acl`, `coverage_ratio`, `unknown_rules`, `failing_rules`, and `anomalies(vector)` (0 changed
  flows or a 0-hop trace on a FAIL, listed for the error analysis).

```python
from changetwin.features import build_all_features

[v.as_dict() for v in build_all_features(result)]
```
