# Network T1: single-site office

**Purpose.** Fictional lab network T1 with 5 Cisco IOS devices (PROJECT_SPEC section 2). Routing is
**static only**, which makes T1 the clean demo of a missing next hop: leave `core.cfg` out and edge's static
routes point at an address no device in the snapshot owns. Owner: Owais (M1). Lab configs only, never real devices.

**Status.** Configs and inventory from Phase 0 task 8; it parses cleanly in Batfish. `rules.yaml` was added in
Phase 1 task 1. The full rule check over every flow is Phase 1 task 4 (Hasan).

**Files.** `configs/<hostname>.cfg` (each starts with `!RANCID-CONTENT-TYPE: cisco`), `inventory.json`
(validated by `changetwin.schema.Inventory`) and `rules.yaml` (R1–R6 with 10.1.x addresses, validated by
`changetwin.schema.RulesFile`; R2's destination is the zone `internet` with `dst_ips: [198.51.100.10]`).
Its load and its match with the inventory are tested in `tests/unit/test_networks_t2.py`.

## Diagram

```
                 ISP (outside the lab, 203.0.113.2)
                  |
                  | Gi0/4  203.0.113.1/30
   guest ---Gi0/1-+
 10.1.10.0/24    edge  (Lo0 10.1.250.1)
   printer -Gi0/3-+
 10.1.30.0/24     | Gi0/0  10.1.255.0/30
                  | Gi0/0
                 core  (Lo0 10.1.250.2)
        Gi0/1 /   | Gi0/2   \ Gi0/3
 10.1.255.4/30   10.1.255.8/30   10.1.255.12/30
      Gi0/0 /     | Gi0/0     \ Gi0/0
         dc      acc          mgmt
  (Lo0 .250.3) (Lo0 .250.4)  (Lo0 .250.5)
  Gi0/1 payroll  Gi0/1 staff  Gi0/1 mgmt
  Gi0/2 dns
```

## Addressing

| Device | Interface | Address | Role |
|---|---|---|---|
| edge | Loopback0 | 10.1.250.1/32 | router loopback (R6) |
| edge | GigabitEthernet0/0 | 10.1.255.1/30 | link to core Gi0/0 |
| edge | GigabitEthernet0/1 | 10.1.10.1/24 | guest gateway, `GUEST_IN` inbound |
| edge | GigabitEthernet0/3 | 10.1.30.1/24 | printer gateway, `PRINTER_IN` inbound |
| edge | GigabitEthernet0/4 | 203.0.113.1/30 | ISP link (zone `internet`) |
| core | Loopback0 | 10.1.250.2/32 | router loopback (R6) |
| core | GigabitEthernet0/0 | 10.1.255.2/30 | link to edge Gi0/0 |
| core | GigabitEthernet0/1 | 10.1.255.5/30 | link to dc Gi0/0 |
| core | GigabitEthernet0/2 | 10.1.255.9/30 | link to acc Gi0/0 |
| core | GigabitEthernet0/3 | 10.1.255.13/30 | link to mgmt Gi0/0 |
| dc | Loopback0 | 10.1.250.3/32 | router loopback (R6) |
| dc | GigabitEthernet0/0 | 10.1.255.6/30 | link to core Gi0/1 |
| dc | GigabitEthernet0/1 | 10.1.200.1/24 | payroll gateway (server 10.1.200.10) |
| dc | GigabitEthernet0/2 | 10.1.201.1/24 | dns gateway (server 10.1.201.53) |
| acc | Loopback0 | 10.1.250.4/32 | router loopback (R6) |
| acc | GigabitEthernet0/0 | 10.1.255.10/30 | link to core Gi0/2 |
| acc | GigabitEthernet0/1 | 10.1.20.1/24 | staff gateway |
| mgmt | Loopback0 | 10.1.250.5/32 | router loopback (R6) |
| mgmt | GigabitEthernet0/0 | 10.1.255.14/30 | link to core Gi0/3 |
| mgmt | GigabitEthernet0/1 | 10.1.99.1/24 | mgmt gateway |

The internet test host for R2 is 198.51.100.10 (RFC 5737), reached through edge's default route.

## Routing (static only)

| Device | Routes |
|---|---|
| edge | default to the ISP 203.0.113.2; every internal subnet, the three other links and the four other loopbacks to core 10.1.255.2 |
| core | guest, printer and edge's loopback to 10.1.255.1; payroll, dns and dc's loopback to 10.1.255.6; staff and acc's loopback to 10.1.255.10; mgmt and mgmt's loopback to 10.1.255.14; default to edge 10.1.255.1 |
| dc, acc, mgmt | one default route to their core interface |

## ACL summary (on edge, inbound)

| ACL | Applied on | Lines | Rule intent |
|---|---|---|---|
| `GUEST_IN` | GigabitEthernet0/1 (guest) in | 10 deny ip guest to 10.0.0.0/8; 20 permit tcp guest any eq www; 30 permit tcp guest any eq 443; implicit deny | R1 guest cannot reach payroll (or any internal subnet); R2 guest reaches the internet on http and https |
| `PRINTER_IN` | GigabitEthernet0/3 (printer) in | 10 deny ip printer to staff 10.1.20.0/24; 20 permit ip printer any | R5 printer cannot reach staff; everything else allowed |

R3 (staff to dns), R4 (staff to payroll) and R6 (mgmt to every loopback) have no ACL in their path; they depend
on the static routes only.

## How it was checked

- `tests/unit/test_networks_t1.py`: inventory loads, file name equals hostname, RANCID header, interfaces in
  configs equal the inventory, /30 links, zone gateways are `.1`, loopbacks, ACLs defined and applied, no
  `password`/`secret`/`community` text.
- `tests/integration/test_networks_t1.py` (`nox -s integration`): every file `PASSED` in `fileParseStatus`,
  empty `initIssues` and `parseWarning`, and `layer3Edges` equal to the inventory links in both directions.
