# cases/pilot log

Dated record of confirmations of, and any later changes to, the expected verdicts of the 20 pilot cases.
A change to an expected verdict after a run must give the trace evidence that justifies it (CLAUDE.md,
"Verification and regression"). The expectation is never edited to match a run. Newest entry last.

## 21 Dec 2026: 20 pilot cases built, expected verdicts drafted (not confirmed)

- **Who:** `owais-m1` (agent for Owais, M1), Phase 3 task 2, decision D1. The configs are Owais's part; the
  `expected` values are drafts written from PROJECT_SPEC section 7 (the category fixes the target rule's
  verdict) and section 6 (the gate and the Batfish verdict), for Hasan's review (`hasan-m2-m3` next).
- **Before any run:** no pilot case has been given to Batfish or the pipeline.
- **Ids:** decision D1 names the ids with a `P` number. The schema's case-id pattern (`Tn-<code>-NN`) does not
  accept that yet, so each case uses the interim id `Tn-<code>-9k` for `Pk` until Phase 3 task 3 widens the
  pattern. Both are listed below.
- `expected` is the verdict of the target rule in the `changetwin` workflow. The other rules and the two
  baseline workflows are not drafted here.

🔔 **Human gate.** A member reads each draft (the change in `case.yaml`'s description and the diff of `old/`
and `new/`) and sets their own name in `expected_confirmed_by`, and in the last column here, before Phase 3
task 12 runs any pilot case. An agent never fills a name.

| Case id | D1 id | Folder | Category | Target rule | Expected | Confirmed by |
|---|---|---|---|---|---|---|
| T1-ACL-91 | T1-ACL-P01 | `T1-ACL-91/` | `acl_violation` | R5 | `FAIL` |  |
| T1-ACL-92 | T1-ACL-P02 | `T1-ACL-92/` | `acl_violation` | R2 | `FAIL` |  |
| T1-RTE-91 | T1-RTE-P01 | `T1-RTE-91/` | `route_violation` | R3 | `FAIL` |  |
| T1-RTE-92 | T1-RTE-P02 | `T1-RTE-92/` | `route_violation` | R6 | `FAIL` |  |
| T1-INC-LNK-91 | T1-INC-LNK-P01 | `T1-INC-LNK-91/` | `incomplete_link` | R5 | `UNKNOWN` |  |
| T1-SAFE-91 | T1-SAFE-P01 | `T1-SAFE-91/` | `safe` | R1 | `PASS` |  |
| T2-ACL-91 | T2-ACL-P01 | `T2-ACL-91/` | `acl_violation` | R4 | `FAIL` |  |
| T2-ACL-92 | T2-ACL-P02 | `T2-ACL-92/` | `acl_violation` | R5 | `FAIL` |  |
| T2-RTE-91 | T2-RTE-P01 | `T2-RTE-91/` | `route_violation` | R3 | `FAIL` |  |
| T2-INC-DEV-91 | T2-INC-DEV-P01 | `T2-INC-DEV-91/` | `incomplete_device` | R5 | `UNKNOWN` |  |
| T2-INC-CMD-91 | T2-INC-CMD-P01 | `T2-INC-CMD-91/` | `incomplete_command` | R1 | `UNKNOWN` |  |
| T2-SAFE-91 | T2-SAFE-P01 | `T2-SAFE-91/` | `safe` | R4 | `PASS` |  |
| T2-SAFE-UW-91 | T2-SAFE-UW-P01 | `T2-SAFE-UW-91/` | `safe_unrelated_warning` | R1 | `PASS` |  |
| T3-ACL-91 | T3-ACL-P01 | `T3-ACL-91/` | `acl_violation` | R2 | `FAIL` |  |
| T3-RTE-91 | T3-RTE-P01 | `T3-RTE-91/` | `route_violation` | R4 | `FAIL` |  |
| T3-RTE-92 | T3-RTE-P02 | `T3-RTE-92/` | `route_violation` | R6 | `FAIL` |  |
| T3-INC-DEV-91 | T3-INC-DEV-P01 | `T3-INC-DEV-91/` | `incomplete_device` | R4 | `UNKNOWN` |  |
| T3-INC-LNK-91 | T3-INC-LNK-P01 | `T3-INC-LNK-91/` | `incomplete_link` | R3 | `UNKNOWN` |  |
| T3-INC-CMD-91 | T3-INC-CMD-P01 | `T3-INC-CMD-91/` | `incomplete_command` | R1 | `UNKNOWN` |  |
| T3-SAFE-91 | T3-SAFE-P01 | `T3-SAFE-91/` | `safe` | R5 | `PASS` |  |
