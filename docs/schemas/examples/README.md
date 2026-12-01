# docs/schemas/examples

One valid example per data format, built from PROJECT_SPEC sections 2 to 4 for network T1. The values show
the format only. They are not Batfish output, not a dataset case, and not the real T1 network: the files
in `networks/T1/` (owner Owais) and the case folders are authoritative.

| File | Format | Model in `changetwin/schema.py` |
|---|---|---|
| `inventory.json` | `inventory_old.json` / `inventory_new.json` | `Inventory` |
| `rules.yaml` | `rules.yaml` | `RulesFile` |
| `case.yaml` | `case.yaml` | `CaseSpec` |
| `result.json` | `result.json` | `Result` |

`result.json` follows the PROJECT_SPEC example (case `T1-INC-DEV-01`, core.cfg missing) for all six rules,
as the format requires. `tests/unit/test_schema.py` checks that each example passes both its Pydantic model
and its exported JSON Schema, and that the four files agree with each other.
