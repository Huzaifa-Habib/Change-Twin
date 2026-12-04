# Demo case 2: missing link (T1-INC-LNK-01)

**Spec item.** PROJECT_SPEC section 7, demo case 2: "The same permit, with core's interface towards dc removed.
Expected UNKNOWN (C2)."

## The change (new snapshot only)

1. `new/configs/edge.cfg`, line 37, the same demo permit as case 1 at the top of `GUEST_IN`:
   ```
    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443
   ```
2. `new/configs/core.cfg`: the whole `interface GigabitEthernet0/1` block (the link to dc
   GigabitEthernet0/0, 10.1.255.5/30) is removed, five lines including its closing `!`. Nothing else in core
   changes; its static routes towards dc (next hop 10.1.255.6) stay as they were. `inventory_new.json` still
   lists the core to dc link.

## Expected verdict

| Rule | Expected | Check that should decide it |
|---|---|---|
| R1 (target) | `UNKNOWN` | C2 link: the core GigabitEthernet0/1 to dc GigabitEthernet0/0 link is on R1's path and will be missing from `layer3Edges` |

**Why.** Every device file is present, so C1's device-file check has nothing to report. The payroll subnet
sits behind the missing link, so the permitted packet cannot be followed from core to dc, and a DENY rule such as
R1 would read "not delivered" as "still denied". The link check must catch the missing input instead. What
Batfish actually returns for this snapshot is recorded when the case is run (Phase 1 task 6), not here.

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
