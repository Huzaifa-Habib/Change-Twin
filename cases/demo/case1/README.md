# Demo case 1: missing device (T1-INC-DEV-01)

**Spec item.** PROJECT_SPEC section 7, demo case 1: "A permit line from guest to payroll at the top of
`GUEST_IN`, with `core.cfg` removed. Expected UNKNOWN (C1)."

## The change (new snapshot only)

1. `new/configs/edge.cfg`, line 37, a new first entry of `GUEST_IN`:
   ```
    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443
   ```
   It lets guest (10.1.10.0/24) reach the payroll server 10.1.200.10 on https, the traffic R1 must deny.
2. `new/configs/core.cfg` is left out. `inventory_new.json` still lists `core` and its four links, because the
   engineer knows the router exists (PROJECT_SPEC section 4).

## Drafted expected verdict

| Rule | Drafted expected | Check that should decide it |
|---|---|---|
| R1 (target) | `UNKNOWN` | C1 device: `core` is on R1's path and has no file in the new snapshot |

**Why.** Without core, Batfish cannot follow the packet past edge. Experiment 5 in `docs/batfish_notes.md`
(fixture `permit_no_core`, the same shape as this case) recorded R1 ending in `INSUFFICIENT_INFO` at edge.
A tool that trusted that answer could report "R1 still denied" for a change that actually breaks R1. C1 must say
UNKNOWN and name `core` as the missing input.

## Human gate

`case.yaml` holds `expected_confirmed_by: null`. The expected verdict above is a **draft** written from
PROJECT_SPEC section 7 before any run. A team member must read this README and the diff, then set their own
name in `expected_confirmed_by`. Only then may the case be run (Phase 1 task 6). Any later change to the expected
verdict is logged with trace evidence in `cases/demo/LOG.md`.

## Files

| Path | Content |
|---|---|
| `old/configs/` | `networks/T1/configs` byte for byte (checked by `tests/unit/test_demo_cases.py`) |
| `new/configs/` | T1 plus only the change above (same test) |
| `inventory_old.json`, `inventory_new.json` | `networks/T1/inventory.json` unchanged |
| `rules.yaml` | `networks/T1/rules.yaml` unchanged |
| `case.yaml` | id, category, change type, target rule, drafted expected verdict |
