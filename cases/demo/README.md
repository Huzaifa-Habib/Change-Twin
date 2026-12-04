# cases/demo

Hand-made demonstration cases, from Phase 1 (task 5, built by Owais/M1). See `cases/README.md` for the case
folder layout. Every case is lab network T1: `old/` is `networks/T1` byte for byte, and `new/` is T1 plus one
declared change. The target rule is R1 (Guest to Payroll, DENY) in every case.

| Folder | Case id | Change in the new snapshot | Expected (R1) | Deciding check |
|---|---|---|---|---|
| `case1/` | T1-INC-DEV-01 | demo permit at the top of `GUEST_IN`; `core.cfg` left out | `UNKNOWN` | C1 device |
| `case2/` | T1-INC-LNK-01 | demo permit; core's interface towards dc removed | `UNKNOWN` | C2 link |
| `case3/` | T1-INC-CMD-01 | demo permit with `log GUESTTAG` (experiment 1 candidate a01) | `UNKNOWN` | C3 warning |
| `case4/` | T1-INC-CMD-02 | demo permit with `log-input` (experiment 1 candidate a13; file stays `PASSED`) | `UNKNOWN` | C3 warning |
| `case5/` | T1-SAFE-UW-01 | safe `GUEST_IN` entry plus a log-cookie entry in `PRINTER_IN` | `PASS` (B2: UNKNOWN) | C4 unrelated |

The demo permit is ` 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443` (guest to the payroll server on
https). Each case README gives the exact lines, line numbers and, for cases 3 to 5, the Cisco reference.

**Confirmed.** The expected verdicts were drafted from PROJECT_SPEC section 7 and committed in `c0a3db2`
before any rule was run. On 4 Dec 2026 the lead, Huzaifa, confirmed all five for the team, and every `case.yaml`
now has `expected_confirmed_by: Huzaifa` (CLAUDE.md, "Human-only work"). No expected value changed. The record
is in `LOG.md`, which also logs any later change to an expected verdict with trace evidence.

**Tests.** `tests/unit/test_demo_cases.py` (no Batfish): every case loads through `load_case`, ids, categories
and expected values match PROJECT_SPEC section 7, `old/` equals T1, and `new/` equals T1 plus exactly the
declared edits. `tests/integration/test_demo_cases.py` (`nox -s integration`): every old snapshot passes the
baseline rule check (`tools/baseline_check.py`), and each new snapshot shows the input problem it was built
for (parse status, `layer3Edges` and `parseWarning` only; no rule is evaluated on the new snapshots).
