# Network T2: two-floor office

**Purpose.** Fictional lab network T2 with 7 Cisco IOS devices (PROJECT_SPEC section 2). All routing is
**OSPF area 0**, and every rule has **two paths**, one through each core. So a rule's dependency set must
include both core1 and core2. If only the path Batfish happened to use were checked, a missing `core2.cfg` or a
broken core2 link could be missed while equal-cost multipath (ECMP) still sends traffic through core2.
Owner: Owais (M1). Lab configs only, never real devices.

**Status.** Phase 1 task 1. It parses cleanly in Batfish, `layer3Edges` equals the inventory, and one
traceroute per rule gives the expected disposition (see "How it was checked"). The full baseline rule check
over every flow is Phase 1 task 4 (Hasan).

**Files.** `configs/<hostname>.cfg` (each starts with `!RANCID-CONTENT-TYPE: cisco`), `inventory.json`
(validated by `changetwin.schema.Inventory`) and `rules.yaml` (validated by `changetwin.schema.RulesFile`).

## Diagram

```
                     ISP (203.0.113.2, outside the lab)
                      |
                      | Gi0/2  203.0.113.1/30  (not in OSPF)
                    edge  (Lo0 10.2.250.1, originates the default route)
            Gi0/0  /        \  Gi0/1
     10.2.255.0/30            10.2.255.4/30
           Gi0/0 /            \ Gi0/0
  (Lo0 .250.2) core1 -------- core2 (Lo0 .250.3)
                  Gi0/1 10.2.255.8/30 Gi0/1

  Below the cores, each device has its Gi0/0 uplink to core1 and its Gi0/1 uplink to core2:

  device                uplink to core1        uplink to core2        zones
  floor1 (Lo0 .250.4)   Gi0/0 -- core1 Gi0/2   Gi0/1 -- core2 Gi0/2   guest Gi0/2 10.2.10.0/24 (GUEST_IN in)
                                                                      printer Gi0/3 10.2.30.0/24 (PRINTER_IN in)
  floor2 (Lo0 .250.5)   Gi0/0 -- core1 Gi0/3   Gi0/1 -- core2 Gi0/3   staff Gi0/2 10.2.20.0/24
  dc     (Lo0 .250.6)   Gi0/0 -- core1 Gi0/4   Gi0/1 -- core2 Gi0/4   payroll Gi0/2 10.2.200.0/24
                                                                      dns Gi0/3 10.2.201.0/24
  mgmt   (Lo0 .250.7)   Gi0/0 -- core1 Gi0/5   none (single-homed)    mgmt Gi0/1 10.2.99.0/24
```

## Links

| # | Link | Side A | Side B | Subnet |
|---|---|---|---|---|
| 1 | edge–core1 | edge Gi0/0 `10.2.255.1` | core1 Gi0/0 `10.2.255.2` | `10.2.255.0/30` |
| 2 | edge–core2 | edge Gi0/1 `10.2.255.5` | core2 Gi0/0 `10.2.255.6` | `10.2.255.4/30` |
| 3 | core1–core2 | core1 Gi0/1 `10.2.255.9` | core2 Gi0/1 `10.2.255.10` | `10.2.255.8/30` |
| 4 | floor1–core1 | floor1 Gi0/0 `10.2.255.13` | core1 Gi0/2 `10.2.255.14` | `10.2.255.12/30` |
| 5 | floor1–core2 | floor1 Gi0/1 `10.2.255.17` | core2 Gi0/2 `10.2.255.18` | `10.2.255.16/30` |
| 6 | floor2–core1 | floor2 Gi0/0 `10.2.255.21` | core1 Gi0/3 `10.2.255.22` | `10.2.255.20/30` |
| 7 | floor2–core2 | floor2 Gi0/1 `10.2.255.25` | core2 Gi0/3 `10.2.255.26` | `10.2.255.24/30` |
| 8 | dc–core1 | dc Gi0/0 `10.2.255.29` | core1 Gi0/4 `10.2.255.30` | `10.2.255.28/30` |
| 9 | dc–core2 | dc Gi0/1 `10.2.255.33` | core2 Gi0/4 `10.2.255.34` | `10.2.255.32/30` |
| 10 | mgmt–core1 | mgmt Gi0/0 `10.2.255.37` | core1 Gi0/5 `10.2.255.38` | `10.2.255.36/30` |

Interface names are written in full in the configs (`GigabitEthernet0/0`); `Gi` is used here only for space.

## Zones and loopbacks

| Device | Interface | Address | Role |
|---|---|---|---|
| edge | Loopback0 | 10.2.250.1/32 | router loopback (R6) |
| edge | GigabitEthernet0/2 | 203.0.113.1/30 | ISP link (zone `internet`) |
| core1 | Loopback0 | 10.2.250.2/32 | router loopback (R6) |
| core2 | Loopback0 | 10.2.250.3/32 | router loopback (R6) |
| floor1 | Loopback0 | 10.2.250.4/32 | router loopback (R6) |
| floor1 | GigabitEthernet0/2 | 10.2.10.1/24 | guest gateway, `GUEST_IN` inbound |
| floor1 | GigabitEthernet0/3 | 10.2.30.1/24 | printer gateway, `PRINTER_IN` inbound |
| floor2 | Loopback0 | 10.2.250.5/32 | router loopback (R6) |
| floor2 | GigabitEthernet0/2 | 10.2.20.1/24 | staff gateway |
| dc | Loopback0 | 10.2.250.6/32 | router loopback (R6) |
| dc | GigabitEthernet0/2 | 10.2.200.1/24 | payroll gateway (server 10.2.200.10) |
| dc | GigabitEthernet0/3 | 10.2.201.1/24 | dns gateway (server 10.2.201.53) |
| mgmt | Loopback0 | 10.2.250.7/32 | router loopback (R6) |
| mgmt | GigabitEthernet0/1 | 10.2.99.1/24 | mgmt gateway |

Loopback numbers follow the device order in `inventory.json` (edge 1 … mgmt 7). The internet test host for
R2 is 198.51.100.10 (RFC 5737), reached through edge's default route.

## OSPF design

- One process, `router ospf 1`, on every router. `router-id` is the router's Loopback0 address.
- **Area 0 everywhere.** Each router has one `network <subnet> <wildcard> area 0` statement per /30 link
  (wildcard `0.0.0.3`), one for its loopback (`0.0.0.0`, a single host), and one per user zone (`0.0.0.255`).
- **Zone interfaces are passive** (`passive-interface`): their subnets are advertised, but no OSPF neighbour is
  formed towards the user LANs.
- **The ISP link is not in OSPF.** No `network` statement covers 203.0.113.0/30; OSPF is never run towards
  the provider.
- **Default route.** edge has the only static route, `ip route 0.0.0.0 0.0.0.0 203.0.113.2`, and
  `default-information originate`. IOS advertises the default into OSPF only while edge itself has a default
  route, which the static route provides. Every other router learns the default from edge.
- **Equal costs.** Every link is GigabitEthernet with the default cost, so a floor or dc router reaches edge, dc
  or the other floor at the same cost through core1 and through core2. Batfish returns two traces for those
  flows (see below).
- **mgmt is single-homed** to core1, as the spec's link list says. R6 therefore has one path from mgmt to core1;
  beyond core1 every other router still has a second, disjoint path (through core2, or through edge to core2),
  but it is a backup path with a higher cost, so R6 shows one trace per loopback.

## ACLs (on floor1, inbound)

| ACL | Applied on | Lines | Rule intent |
|---|---|---|---|
| `GUEST_IN` | GigabitEthernet0/2 (guest) in | 10 deny ip guest to 10.0.0.0/8; 20 permit tcp guest any eq www; 30 permit tcp guest any eq 443; implicit deny | R1 guest cannot reach payroll (or any internal subnet); R2 guest reaches the internet on http and https |
| `PRINTER_IN` | GigabitEthernet0/3 (printer) in | 10 deny ip printer to staff 10.2.20.0/24; 20 permit ip printer any | R5 printer cannot reach staff; everything else allowed |

These are the same lines as T1, with 10.2.x addresses. R3 (staff to dns), R4 (staff to payroll) and R6 (mgmt to
every loopback) have no ACL in their path; they depend on OSPF only.

## Rules (`rules.yaml`)

| Id | Source zone (device) | Destination | Apps | Expect | Two paths |
|---|---|---|---|---|---|
| R1 | guest (floor1) | payroll 10.2.200.10 (dc) | https | DENY | floor1–core1–dc and floor1–core2–dc |
| R2 | guest (floor1) | internet 198.51.100.10 (via edge) | http, https | ALLOW | floor1–core1–edge and floor1–core2–edge |
| R3 | staff (floor2) | dns 10.2.201.53 (dc) | dns | ALLOW | floor2–core1–dc and floor2–core2–dc |
| R4 | staff (floor2) | payroll 10.2.200.10 (dc) | https | ALLOW | floor2–core1–dc and floor2–core2–dc |
| R5 | printer (floor1) | staff 10.2.20.0/24 (floor2) | all | DENY | floor1–core1–floor2 and floor1–core2–floor2 |
| R6 | mgmt (mgmt) | every router's Loopback0 | ssh | ALLOW | mgmt–core1, then two disjoint paths from core1 |

R2's destination is written as the zone `internet` (the ISP link 203.0.113.0/30 on edge) with
`dst_ips: [198.51.100.10]`, the same as T1.

## How it was checked

- `tests/unit/test_networks_t2.py` (no Batfish): inventory and both `rules.yaml` files (T1 and T2) load through
  the schema loaders and match their inventories; file name equals hostname; RANCID header; interfaces in the
  configs equal the inventory both ways; the ten links are the spec's links, each one shared /30, all
  different; zone gateways are `.1`; loopbacks 10.2.250.N; ACLs defined, applied inbound on floor1 and nowhere
  else; no `password`/`secret`/`community` text; one OSPF process per router with the loopback as router-id;
  every link end, loopback and internal zone covered by an area 0 `network` statement, zones passive, the ISP
  link not covered, no stray statements; edge has the only static route (the ISP default) and is the only
  router with `default-information originate`; two disjoint paths, one per core, for R1–R5, and two disjoint
  paths beyond core1 for every R6 destination.
- `tests/integration/test_networks_t2.py` (`nox -s integration`): every file `PASSED`; empty `initIssues`,
  `parseWarning` and `undefinedReferences`; `layer3Edges` equals the inventory links in both directions;
  every OSPF session `ESTABLISHED` on exactly the inventory links; one traceroute per rule (and per app and
  destination) with the dispositions and paths below.

Real output from the local Batfish (image digest and pybatfish version as in `docs/batfish_notes.md`),
1 Dec 2026:

```
            File_Name  Status File_Format       Nodes
0   configs/core1.cfg  PASSED   CISCO_IOS   ['core1']
1   configs/core2.cfg  PASSED   CISCO_IOS   ['core2']
2      configs/dc.cfg  PASSED   CISCO_IOS      ['dc']
3    configs/edge.cfg  PASSED   CISCO_IOS    ['edge']
4  configs/floor1.cfg  PASSED   CISCO_IOS  ['floor1']
5  configs/floor2.cfg  PASSED   CISCO_IOS  ['floor2']
6    configs/mgmt.cfg  PASSED   CISCO_IOS    ['mgmt']
initIssues: Empty DataFrame
parseWarning: Empty DataFrame
undefinedReferences: Empty DataFrame
layer3Edges rows: 20   (10 links x 2 directions; equal to inventory.json)
```

`initIssues` and `parseWarning` are empty, so there is nothing to explain.

Traceroutes (start `@enter(<zone device>[<zone interface>])`, source the zone's `.10`):

```
R1 10.2.200.10 ['https'] TraceCount= 1 [('DENIED_IN', ['floor1'])]
R2 198.51.100.10 ['http'] TraceCount= 2 [('EXITS_NETWORK', ['floor1', 'core1', 'edge']), ('EXITS_NETWORK', ['floor1', 'core2', 'edge'])]
R2 198.51.100.10 ['https'] TraceCount= 2 [('EXITS_NETWORK', ['floor1', 'core1', 'edge']), ('EXITS_NETWORK', ['floor1', 'core2', 'edge'])]
R3 10.2.201.53 ['dns'] TraceCount= 2 [('DELIVERED_TO_SUBNET', ['floor2', 'core1', 'dc']), ('DELIVERED_TO_SUBNET', ['floor2', 'core2', 'dc'])]
R4 10.2.200.10 ['https'] TraceCount= 2 [('DELIVERED_TO_SUBNET', ['floor2', 'core1', 'dc']), ('DELIVERED_TO_SUBNET', ['floor2', 'core2', 'dc'])]
R5 10.2.20.10 None TraceCount= 1 [('DENIED_IN', ['floor1'])]
R6 10.2.250.1 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1', 'edge'])]
R6 10.2.250.2 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1'])]
R6 10.2.250.3 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1', 'core2'])]
R6 10.2.250.4 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1', 'floor1'])]
R6 10.2.250.5 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1', 'floor2'])]
R6 10.2.250.6 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt', 'core1', 'dc'])]
R6 10.2.250.7 ['ssh'] TraceCount= 1 [('ACCEPTED', ['mgmt'])]
```

What the traces show:
- The DENY rules (R1, R5) stop at floor1 with `DENIED_IN`: `GUEST_IN` and `PRINTER_IN` drop the flow before
  any routing decision, so there is one trace.
- The ALLOW rules R2, R3 and R4 have **two equal-cost traces**, one through each core.
- R2 ends `EXITS_NETWORK` at edge: the packet leaves through the ISP interface towards a next hop that is not in
  the snapshot.
- R6 has one trace per loopback, because from core1 the direct link is always the cheapest path.
