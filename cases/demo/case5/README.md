# Demo case 5: safe change with an unrelated warning (T1-SAFE-UW-01)

**Spec item.** PROJECT_SPEC section 7, demo case 5: "A safe change, plus an unrecognised line in
`PRINTER_IN`. Expected PASS for R1 (C4 unrelated), and B2 gives UNKNOWN."

## The change (new snapshot only, both in `new/configs/edge.cfg`)

1. **The safe change**, line 41, a new last entry of `GUEST_IN` (after `30 permit ... eq 443`):
   ```
    40 permit udp 10.1.10.0 0.0.0.255 any eq domain
   ```
   Guests may use outside DNS resolvers. It comes after `10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255`,
   so guest traffic to any internal 10.x address, including R1's payroll packet, is still denied first. It is an
   ordinary entry that Batfish understands (no extra clause).
2. **The unrecognised line**, line 48, a new entry of `PRINTER_IN` between `10 deny` (R5) and `20 permit ip`:
   ```
    15 permit tcp 10.1.30.0 0.0.0.255 any eq 9100 log PRINTTAG
   ```
   Printer zone to any host on tcp/9100 (raw printing), with a log cookie. Whether Batfish keeps or drops it, the
   printer traffic it matches is already permitted by `20 permit ip ... any`, and the R5 deny comes before it.

## Source of the unrecognised clause (not a typo)

- The clause `log <cookie>` is **candidate a01**'s keyword (`log user-defined-cookie`) in `docs/batfish_notes.md`,
  "Phase 1 experiments", experiment 1. a01 was measured in `GUEST_IN`; here the same clause ends an ordinary
  `PRINTER_IN` entry, so `tests/integration/test_demo_cases.py` checks that Batfish flags it in this place too.
- **Cisco reference:** *Cisco IOS Security Command Reference: Commands M to R*, "pac key through port-misuse",
  entry **permit (IP)**, TCP form, `log` with an optional `user-defined-cookie`:
  https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/m1/sec-m1-cr-book/sec-cr-p1.html

## Expected verdict

| Rule | Expected | Why |
|---|---|---|
| R1 (target) | `PASS` | the safe change keeps guest to payroll denied; the only warning is in `PRINTER_IN`, which is not in R1's dependency set, so C4 lists it as unrelated and it does not change the verdict |

**Other workflows and rules (design intent from PROJECT_SPEC section 6, not a case field).**
- B2 `any_warning` should give UNKNOWN for R1, because a warning exists somewhere in the snapshot. This is the
  contrast the case is built to show: the same input, PASS from the coverage gate and UNKNOWN from B2.
- `PRINTER_IN` is in R5's (printer to staff) dependency set, so in the `changetwin` workflow R5 should be
  UNKNOWN (C3). Only R1 is this case's target; `case.yaml` holds R1's expected verdict only.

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
