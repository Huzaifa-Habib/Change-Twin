# docs/schemas/examples

One valid example per data format, built from PROJECT_SPEC sections 2 to 4 for network T1, plus a second
result example for a FAIL. The values show the format only. They are not Batfish output, not a dataset case,
and not the real T1 network: the files in `networks/T1/` (owner Owais) and the case folders are authoritative.

| File | Format | Model in `changetwin/schema.py` |
|---|---|---|
| `inventory.json` | `inventory_old.json` / `inventory_new.json` | `Inventory` |
| `rules.yaml` | `rules.yaml` | `RulesFile` |
| `case.yaml` | `case.yaml` | `CaseSpec` |
| `result.json` | `result.json` (a `changetwin` UNKNOWN) | `Result` |
| `result-fail.json` | `result.json` (a `changetwin` FAIL) | `Result` |

`result.json` follows the PROJECT_SPEC example (case `T1-INC-DEV-01`, core.cfg missing) for all six rules,
as the format requires. Since Phase 2 it also carries the Phase 2 sections: `dependency_coverage` on every
rule (core and its links missing), an `unknown` rollback, an `incomplete_input` impact list and an empty `lint`
list. `web/public/examples/result.json` is a byte-for-byte copy of it.

`result-fail.json` (case id `T1-ACL-01`, illustrative) shows a `changetwin` FAIL of R1 with every Phase 2
field filled in: the `root_cause` (failing flow, old and new path, the added ACL line and a verified fix),
full dependency coverage, a rollback that restores every rule, two changed flows in `unintended_impact` (one
covered by R1, one side effect) and one `lint` finding. The FAIL is not ranked (`priority` is null), because
ranking arrives in Phase 4.

Since Phase 3, `result.json` also has a C1 `fix_hint` on every rule (supply `configs/core.cfg`), an
`incomplete_input` rollout and an empty `lint_incomplete` list; `api/mock_results/T1-INC-DEV-01/result.json` is
another byte copy. `result-fail.json` has a `not_applicable` rollout (one changed device) and one
`lint_incomplete` entry; its rules carry no `fix_hint`, because a hint belongs only to an UNKNOWN.

The Phase 0 version of `result.json`, without any Phase 2 field, is kept in
`tests/unit/data/phase-0-result.json` to prove that results written before Phase 2 still load.

`tests/unit/test_schema.py` and `tests/unit/test_schema_phase2.py` check that each example passes both its
Pydantic model and its exported JSON Schema, that the files agree with each other, and that the result examples
round-trip without loss.
