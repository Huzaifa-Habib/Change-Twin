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

**Phase 2 fields of `result.json`** (Phase 2 task 5; all four members review them like the Phase 0 formats,
`docs/approvals/phase-2-formats.md`). Each is set only in the `changetwin` workflow, is null in the baseline
workflows, and may be left out, so results written before Phase 2 still load:

| Field | Model | Decision | Rule the model checks |
|---|---|---|---|
| `rules[*].root_cause` | `RootCause` (`Flow`, `TraceHop`, `ResponsibleLine`, `FixSuggestion`) | ADRs 0006, 0009, 0012 | required on every `changetwin` FAIL, null everywhere else; exactly one of `responsible` or `not_found_reason` |
| `rules[*].dependency_coverage` | `DependencyCoverage` | ADR 0013 item 8 | a `changetwin` PASS or FAIL needs `ratio` 1; `ratio` = all `ok` / all `total`, four places |
| `rollback` | `Rollback` | ADR 0013 item 4 | R1 to R6 in order; UNKNOWN exactly when the forward verdict is; others match the swapped `old_ok`/`new_ok`; status follows the verdicts |
| `unintended_impact` | `UnintendedImpact` | ADR 0007 | at most 50 sorted flows; group counts add up to `flows_found`; never `complete` or `capped` when a gate check failed |
| `lint` | `LintFinding` | ADR 0013 item 9 | sorted, each once; advisory only |

`changetwin.schema.check_result_complete` checks that a `changetwin` result has all of them (the pipeline and the
golden files must; a Phase 0 result does not). `change_type` `MIXED` (ADR 0004) was already in the Phase 0
format.
