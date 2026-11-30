# cases

**Purpose.** Change cases: an old and a new config set, inventories, rules and a `case.yaml` with the expected
verdict written before the case is run (PROJECT_SPEC sections 4 and 7).

| Folder | Content | Phase |
|---|---|---|
| `demo/` | hand-made demonstration cases | Phase 1 onward |
| `pilot/` | the 20 pilot cases (a member reads each trace) | Phase 3 |
| `spec/` | case specifications used by the generator | Phase 4 |
| `generated/` | the 150 scripted cases (50 per network) | Phase 4 |

`expected_confirmed_by` stays `null` until a member confirms the verdict. Later changes to an expected verdict
are logged with trace evidence in `cases/<group>/LOG.md`.
