# docs/schemas

**Purpose.** JSON Schemas (Draft 2020-12) of the four data formats, exported from the Pydantic models in
`changetwin/schema.py`, and one valid example per format in `examples/`.

| File | Format | Model |
|---|---|---|
| `inventory.schema.json` | `inventory_old.json`, `inventory_new.json` | `Inventory` |
| `rules.schema.json` | `rules.yaml` | `RulesFile` |
| `case.schema.json` | `case.yaml` | `CaseSpec` |
| `result.schema.json` | `result.json` | `Result` |

**Do not edit the schema files.** Change the model, then run `uv run python -m tools.export_schemas` and commit
both. `uv run python -m tools.export_schemas --check` and a unit test fail when a committed file differs
from a fresh export.

**The Pydantic models are the authority.** JSON Schema cannot express most cross-field rules (devices
exist, an interface is used once, the six rule ids, sorted lists, verdict consistency). Those rules live
only in the models, so a document can pass a schema and still be rejected by ChangeTwin. The decisions
behind the result format are in ADR 0004.
