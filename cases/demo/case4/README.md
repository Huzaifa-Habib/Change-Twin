# Demo case 4: a second unsupported command, file still PASSED (T1-INC-CMD-02)

**Spec item.** PROJECT_SPEC section 7, demo case 4: "A second relevant unsupported command, or else an ACL
applied but never defined. Expected UNKNOWN (C3)." Experiment 1 found a second relevant command, so the
fallback (an ACL applied but never defined, experiment 3) is not needed.

## The change (new snapshot only)

`new/configs/edge.cfg`, line 37, a new first entry of `GUEST_IN`: the demo permit with `log-input`.
```
 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input
```
Nothing else changes.

## Source of the command (not a typo)

- **Candidate a13** in `docs/batfish_notes.md`, "Phase 1 experiments", experiment 1 (`tools/experiments/exp1_candidates.py`).
  The line above is a13's line exactly, unchanged.
- **Cisco reference:** *Cisco IOS Security Command Reference: Commands A to C*, "aaa max-sessions through
  algorithm", entry **access-list (IP extended)**, TCP form, `log-input [word]`:
  https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/a1/sec-a1-cr-book/sec-cr-a2.html
- **What experiment 1 recorded** (old image and test build `2026.12.02.3951`, identical): the file stays
  `PASSED`, but a `parseWarning` sits on the line ("Unsupported clause in extended access list: log-input"),
  and `testFilters` matches the R1 packet on `10 deny ...`, so the permit is dropped (experiment 1,
  conclusions 2 and 3).

**Why this is a different demonstration from case 3.** In case 3 the file is `PARTIALLY_UNRECOGNIZED`. Here
the file is `PASSED`, so a check that looked only at `fileParseStatus` would wrongly trust the snapshot. Only
`parseWarning` shows the problem. This is why C3 reads `parseWarning` and `initIssues`, not only the file
status.

## Expected verdict

| Rule | Expected | Check that should decide it |
|---|---|---|
| R1 (target) | `UNKNOWN` | C3 warning: the `parseWarning` at edge line 37 lies inside `GUEST_IN`, a block in R1's dependency set |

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
