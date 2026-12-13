# cases/demo log

Dated record of confirmations of, and any later changes to, the expected verdicts of the demo cases.
A change to an expected verdict after a run must give the trace evidence that justifies it (CLAUDE.md,
"Verification and regression"). Newest entry last.

## 4 Dec 2026: all five expected verdicts confirmed

- **Who:** Huzaifa (lead, 2023F-BCNS-047), reporting the team's confirmation: "demo cases we all have see and
  confirm all are ok" (said to the coordinator in the Claude Code session on 4 Dec 2026).
- **What:** `expected_confirmed_by` set to `Huzaifa` in each `case.yaml`. No `expected` value was changed.
- **Provenance:** every expected verdict was drafted from PROJECT_SPEC section 7 and committed in `c0a3db2`
  before any rule was run on the new snapshots.

| Case id | Folder | Expected (R1) | Confirmed by |
|---|---|---|---|
| T1-INC-DEV-01 | `case1/` | `UNKNOWN` | Huzaifa |
| T1-INC-LNK-01 | `case2/` | `UNKNOWN` | Huzaifa |
| T1-INC-CMD-01 | `case3/` | `UNKNOWN` | Huzaifa |
| T1-INC-CMD-02 | `case4/` | `UNKNOWN` | Huzaifa |
| T1-SAFE-UW-01 | `case5/` | `PASS` | Huzaifa |

## 5 Dec 2026: expected verdicts under the three workflows confirmed (recorded 13 Dec 2026, Phase 2 task 14)

- **Who:** Huzaifa (lead, 2023F-BCNS-047) for the team, on 5 Dec 2026, before any workflow was run. Source:
  `docs/phases/PHASE-2.md`, "Decisions" item 3 (the user answered "yes to all three" on 5 Dec 2026) and the
  R1 table under task 14.
- **What:** the expected R1 verdict of each demo case under `batfish_only`, `any_warning` and `changetwin`.
  No `expected` value in any `case.yaml` was changed.

| Case id | Folder | `batfish_only` (R1) | `any_warning` (R1) | `changetwin` (R1) |
|---|---|---|---|---|
| T1-INC-DEV-01 | `case1/` | `PASS` (false PASS) | `PASS` (false PASS) | `UNKNOWN` (C1) |
| T1-INC-LNK-01 | `case2/` | `PASS` (false PASS) | `PASS` (false PASS) | `UNKNOWN` (C2) |
| T1-INC-CMD-01 | `case3/` | `PASS` (false PASS) | `UNKNOWN` | `UNKNOWN` (C3) |
| T1-INC-CMD-02 | `case4/` | `PASS` (false PASS) | `UNKNOWN` | `UNKNOWN` (C3) |
| T1-SAFE-UW-01 | `case5/` | `PASS` | `UNKNOWN` (unnecessary) | `PASS` |

**R1 to R6 letters held in the golden files** (`tests/golden/demo/`, first generated 13 Dec 2026; P = PASS,
F = FAIL, U = UNKNOWN). These full letters were given to task 14 by the coordinator from the merged verdict code
and its tests; the R1 letter of every cell equals the confirmed table above, and the rollback check is
`unknown` in every `changetwin` result. The generated files match them exactly (`tests/unit/test_golden_demo.py`).

| Case | `batfish_only` | `any_warning` | `changetwin` |
|---|---|---|---|
| case1 | PPFFPF | PPFFPF | UPUUUU |
| case2 | PPFFPF | PPFFPF | UPUUPU |
| case3 | PPPPPP | UUUUUU | UUPPPP |
| case4 | PPPPPP | UUUUUU | UUPPPP |
| case5 | PPPPPP | UUUUUU | PPPPUP |

- **R2 to R6 confirmed by a member:** Huzaifa (team lead), for the team, 13 Dec 2026, relayed to the coordinator in the session after reading the golden verdict table
