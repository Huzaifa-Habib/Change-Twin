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
