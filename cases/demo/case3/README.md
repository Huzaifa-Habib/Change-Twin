# Demo case 3: a real IOS command Batfish does not understand (T1-INC-CMD-01)

**Spec item.** PROJECT_SPEC section 7, demo case 3: "The same permit, written with a command real IOS accepts
but Batfish flags. Expected UNKNOWN (C3). [...] Never use a typo."

## The change (new snapshot only)

`new/configs/edge.cfg`, line 37, a new first entry of `GUEST_IN`: the demo permit with a log cookie.
```
 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG
```
Nothing else changes.

## Source of the command (not a typo)

- **Candidate a01** in `docs/batfish_notes.md`, "Phase 1 experiments", experiment 1 (`tools/experiments/exp1_candidates.py`).
  The line above is a01's line exactly, unchanged.
- **Cisco reference:** *Cisco IOS Security Command Reference: Commands M to R*, "pac key through port-misuse",
  entry **permit (IP)**, TCP form, `log` with an optional `user-defined-cookie`:
  https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/m1/sec-m1-cr-book/sec-cr-p1.html
- **What experiment 1 recorded** (old image and test build `2026.12.02.3951`, identical): file
  `PARTIALLY_UNRECOGNIZED`, a `parseWarning` on the line itself ("This syntax is unrecognized"), and
  `testFilters` matching the R1 packet on `10 deny ...`, not on the new permit. Batfish drops the line, so it
  analyses a network in which the change is not there.

## Expected verdict

| Rule | Expected | Check that should decide it |
|---|---|---|
| R1 (target) | `UNKNOWN` | C3 warning: the `parseWarning` at edge line 37 lies inside `GUEST_IN`, a block in R1's dependency set |

**Why.** On a real router this line permits guest to payroll and breaks R1. Batfish ignores it and still sees
the deny, so trusting Batfish alone would give a false PASS. C3 must refuse to answer and point at line 37.

## Human gate

**Confirmed.** `case.yaml` holds `expected_confirmed_by: Huzaifa`. The expected verdict above was drafted from
PROJECT_SPEC section 7 and committed in `c0a3db2` before any rule was run. On 4 Dec 2026 the lead, Huzaifa,
confirmed it for the team after the members had read the cases (entry in `cases/demo/LOG.md`). The expected
value was not changed by the confirmation. The case may now be run (Phase 1 task 6). Any later change to the
expected verdict is logged with trace evidence in `cases/demo/LOG.md`.

## Files

| Path | Content |
|---|---|
| `old/configs/` | `networks/T1/configs` byte for byte (checked by `tests/unit/test_demo_cases.py`) |
| `new/configs/` | T1 plus only the change above (same test) |
| `inventory_old.json`, `inventory_new.json` | `networks/T1/inventory.json` unchanged |
| `rules.yaml` | `networks/T1/rules.yaml` unchanged |
| `case.yaml` | id, category, change type, target rule, expected verdict, who confirmed it |
