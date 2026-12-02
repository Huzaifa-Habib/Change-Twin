# Network T3: head office and branch

**Purpose.** Fictional lab network T3 with 8 Cisco IOS devices (PROJECT_SPEC section 2). A head office and a
branch each run their own OSPF; one WAN /30 joins them and carries only static routes. T3 is the network that
tests dependencies across a routing boundary (OSPF, then static, then OSPF): a route change on a WAN router, or a
missing WAN router file, breaks rules R1, R3 and R4 even though nothing at either site changed. Owner: Owais (M1).
Lab configs only, never real devices.

**Status.** Phase 1 task 2. Every file PASSED in Batfish, with no init issues or parse warnings, and
`layer3Edges` equals the inventory (see "How it was checked").

**Files.** `configs/<hostname>.cfg` (each starts with `!RANCID-CONTENT-TYPE: cisco`), `inventory.json`
(validated by `changetwin.schema.Inventory`) and `rules.yaml` (validated by `changetwin.schema.RulesFile`).

## Diagram

```
             HEAD OFFICE (OSPF process 1, area 0)              |        BRANCH (OSPF process 1, area 0)
                                                               |
   ISP (outside the lab, 203.0.113.2)                          |
     | Gi0/4 203.0.113.1/30                                    |
   hq-edge (Lo0 10.3.250.1)                                    |
     | Gi0/0  10.3.255.0/30                                    |
     | Gi0/0                                                   |
   hq-core (Lo0 10.3.250.2)                                    |
     | Gi0/1          | Gi0/2          | Gi0/3                 |
     | .255.4/30      | .255.8/30      | .255.12/30            |
     | Gi0/0          | Gi0/0          | Gi0/0                 |
   hq-dc            hq-mgmt          wan-hq ===== WAN 10.3.255.16/30 ===== wan-br
   (Lo0 .250.3)     (Lo0 .250.4)     (Lo0 .250.5) Gi0/1   (static only)   Gi0/1 (Lo0 .250.6)
   Gi0/1 payroll    Gi0/1 mgmt                                 |             | Gi0/0  10.3.255.20/30
   Gi0/2 dns                                                   |             | Gi0/0
                                                               |           br-core (Lo0 .250.7)
                                                               |             | Gi0/1  10.3.255.24/30
                                                               |             | Gi0/0
                                                               |           br-acc (Lo0 .250.8)
                                                               |           Gi0/1 guest   (GUEST_IN in)
                                                               |           Gi0/2 staff
                                                               |           Gi0/3 printer (PRINTER_IN in)
```

The WAN /30 (wan-hq Gi0/1 to wan-br Gi0/1) is the only link between the two sites. It is not in either OSPF
process.

## Addressing

| Device | Interface | Address | Role |
|---|---|---|---|
| hq-edge | Loopback0 | 10.3.250.1/32 | router loopback (R6), OSPF router ID |
| hq-edge | GigabitEthernet0/0 | 10.3.255.1/30 | link to hq-core Gi0/0 |
| hq-edge | GigabitEthernet0/4 | 203.0.113.1/30 | ISP link (zone `internet`), not in OSPF |
| hq-core | Loopback0 | 10.3.250.2/32 | router loopback (R6) |
| hq-core | GigabitEthernet0/0 | 10.3.255.2/30 | link to hq-edge Gi0/0 |
| hq-core | GigabitEthernet0/1 | 10.3.255.5/30 | link to hq-dc Gi0/0 |
| hq-core | GigabitEthernet0/2 | 10.3.255.9/30 | link to hq-mgmt Gi0/0 |
| hq-core | GigabitEthernet0/3 | 10.3.255.13/30 | link to wan-hq Gi0/0 |
| hq-dc | Loopback0 | 10.3.250.3/32 | router loopback (R6) |
| hq-dc | GigabitEthernet0/0 | 10.3.255.6/30 | link to hq-core Gi0/1 |
| hq-dc | GigabitEthernet0/1 | 10.3.200.1/24 | payroll gateway (server 10.3.200.10), passive |
| hq-dc | GigabitEthernet0/2 | 10.3.201.1/24 | dns gateway (server 10.3.201.53), passive |
| hq-mgmt | Loopback0 | 10.3.250.4/32 | router loopback (R6) |
| hq-mgmt | GigabitEthernet0/0 | 10.3.255.10/30 | link to hq-core Gi0/2 |
| hq-mgmt | GigabitEthernet0/1 | 10.3.99.1/24 | mgmt gateway, passive |
| wan-hq | Loopback0 | 10.3.250.5/32 | router loopback (R6) |
| wan-hq | GigabitEthernet0/0 | 10.3.255.14/30 | link to hq-core Gi0/3 |
| wan-hq | GigabitEthernet0/1 | 10.3.255.17/30 | WAN link to wan-br Gi0/1, not in OSPF |
| wan-br | Loopback0 | 10.3.250.6/32 | router loopback (R6) |
| wan-br | GigabitEthernet0/0 | 10.3.255.21/30 | link to br-core Gi0/0 |
| wan-br | GigabitEthernet0/1 | 10.3.255.18/30 | WAN link to wan-hq Gi0/1, not in OSPF |
| br-core | Loopback0 | 10.3.250.7/32 | router loopback (R6) |
| br-core | GigabitEthernet0/0 | 10.3.255.22/30 | link to wan-br Gi0/0 |
| br-core | GigabitEthernet0/1 | 10.3.255.25/30 | link to br-acc Gi0/0 |
| br-acc | Loopback0 | 10.3.250.8/32 | router loopback (R6) |
| br-acc | GigabitEthernet0/0 | 10.3.255.26/30 | link to br-core Gi0/1 |
| br-acc | GigabitEthernet0/1 | 10.3.10.1/24 | guest gateway, `GUEST_IN` inbound, passive |
| br-acc | GigabitEthernet0/2 | 10.3.20.1/24 | staff gateway, passive |
| br-acc | GigabitEthernet0/3 | 10.3.30.1/24 | printer gateway, `PRINTER_IN` inbound, passive |

Loopback numbers follow the device order in `inventory.json`. The internet test host for R2 is 198.51.100.10
(RFC 5737), reached through hq-edge's default route.

## Routing design

| Device | Routing |
|---|---|
| hq-edge | head-office OSPF on Lo0 and Gi0/0; static default to the ISP 203.0.113.2; `default-information originate` |
| hq-core, hq-dc, hq-mgmt | head-office OSPF on every interface; zone LANs passive |
| wan-hq | head-office OSPF on Lo0 and Gi0/0 only; 8 static routes to 10.3.255.18 (wan-br) for the branch zones 10.3.10.0/24, 10.3.20.0/24, 10.3.30.0/24, the branch links 10.3.255.20/30 and 10.3.255.24/30, and the branch loopbacks 10.3.250.6, .7 and .8; `redistribute static subnets` |
| wan-br | branch OSPF on Lo0 and Gi0/0 only; one static default to 10.3.255.17 (wan-hq); `redistribute static subnets` and `default-information originate` |
| br-core, br-acc | branch OSPF on every interface; zone LANs passive |

How the traffic finds its way:
- **Branch to head office and internet (R1, R2, R3, R4).** br-acc and br-core follow the OSPF external default
  from wan-br, wan-br follows its static default over the WAN, wan-hq follows the OSPF external default from
  hq-edge or the head-office OSPF routes to payroll and dns.
- **Head office to branch (R6, and every return path).** hq-core and hq-mgmt learn the eight branch prefixes as
  OSPF external routes from wan-hq, which forwards them over the WAN by its static routes. The branch loopbacks are
  in wan-hq's static routes on purpose: R6 needs mgmt to reach wan-br, br-core and br-acc.
- **Branch guest internet traffic** leaves through hq-edge; there is no branch ISP.

### Finding: `redistribute static subnets` does not carry wan-br's default route

Checked in Batfish on 1 Dec 2026 (Batfish 2026.08.27.3685, pybatfish 2026.9.17.3748, image digest in
`docs/batfish_notes.md`). A scratch copy of T3 with `default-information originate` removed from wan-br (and
`redistribute static subnets` kept) was compared with the committed T3. `routes(network="0.0.0.0/0")` returned:

```
no default-information originate on wan-br:
      Node    Network Protocol                                     Next_Hop Metric Admin_Distance
0  hq-core  0.0.0.0/0   ospfE2   interface GigabitEthernet0/0 ip 10.3.255.1      1            110
1    hq-dc  0.0.0.0/0   ospfE2   interface GigabitEthernet0/0 ip 10.3.255.5      1            110
2  hq-edge  0.0.0.0/0   static                               ip 203.0.113.2      0              1
3  hq-mgmt  0.0.0.0/0   ospfE2   interface GigabitEthernet0/0 ip 10.3.255.9      1            110
4   wan-br  0.0.0.0/0   static                               ip 10.3.255.17      0              1
5   wan-hq  0.0.0.0/0   ospfE2  interface GigabitEthernet0/0 ip 10.3.255.13      1            110
R3 trace: NO_ROUTE ['br-acc']

committed T3 (with default-information originate on wan-br):
      Node    Network Protocol                                     Next_Hop Metric Admin_Distance
0   br-acc  0.0.0.0/0   ospfE2  interface GigabitEthernet0/0 ip 10.3.255.25      1            110
1  br-core  0.0.0.0/0   ospfE2  interface GigabitEthernet0/0 ip 10.3.255.21      1            110
...rows for hq-core, hq-dc, hq-edge, hq-mgmt, wan-br and wan-hq as above...
R3 trace: DELIVERED_TO_SUBNET ['br-acc', 'br-core', 'wan-br', 'wan-hq', 'hq-core', 'hq-dc']
```

So, as on real IOS, `redistribute static subnets` alone leaves br-core and br-acc without a default route, and
every branch-to-head-office rule fails with `NO_ROUTE` at br-acc. `default-information originate` on wan-br is
required, and it is in the committed config. The integration test
`test_redistribute_static_alone_does_not_carry_wan_br_default` re-runs this comparison on every
`nox -s integration`, so the finding cannot drift silently.

## ACL summary (on br-acc, inbound)

| ACL | Applied on | Lines | Rule intent |
|---|---|---|---|
| `GUEST_IN` | GigabitEthernet0/1 (guest) in | 10 deny ip guest to 10.0.0.0/8; 20 permit tcp guest any eq www; 30 permit tcp guest any eq 443; implicit deny | R1 guest cannot reach payroll (or any internal subnet); R2 guest reaches the internet on http and https |
| `PRINTER_IN` | GigabitEthernet0/3 (printer) in | 10 deny ip printer to staff 10.3.20.0/24; 20 permit ip printer any | R5 printer cannot reach staff; everything else allowed |

R3 (staff to dns), R4 (staff to payroll) and R6 (mgmt to every loopback) have no ACL in their path; they depend
on OSPF at both sites and the WAN static routes. R5's source and destination are both on br-acc, so R5 never
leaves br-acc.

## Rules (`rules.yaml`)

| Id | Source → destination | Addresses | Path in T3 |
|---|---|---|---|
| R1 | guest → payroll | 10.3.200.10, https, DENY | denied by `GUEST_IN` on br-acc; without the ACL it would cross the WAN to hq-dc |
| R2 | guest → internet | 198.51.100.10, http and https, ALLOW | br-acc, br-core, wan-br, WAN, wan-hq, hq-core, hq-edge, out to the ISP |
| R3 | staff → dns | 10.3.201.53, dns, ALLOW | br-acc, br-core, wan-br, WAN, wan-hq, hq-core, hq-dc |
| R4 | staff → payroll | 10.3.200.10, https, ALLOW | same path as R3 |
| R5 | printer → staff | 10.3.20.0/24, all traffic, DENY | denied by `PRINTER_IN` on br-acc |
| R6 | mgmt → every router loopback | 10.3.250.1 to .8, ssh, ALLOW | head-office loopbacks over OSPF; branch loopbacks over the WAN |

## How it was checked

- `tests/unit/test_networks_t3.py` (no Batfish): inventory and rules load through the schema loaders and match
  each other; file name equals hostname; RANCID header; no `password`/`secret`/`community` text; interfaces in
  configs equal the inventory both ways; /30 links, all different; zone gateways are `.1`; loopbacks; ACLs defined
  and applied; the WAN /30 is the only link between the sites; one OSPF process in area 0 per router with the
  loopback as router ID; OSPF `network` statements cover every site link, loopback and internal zone and never
  the WAN or the ISP link; wan-hq has exactly one static route per branch zone, link and loopback; wan-br has only
  the default; both WAN routers redistribute statics; only hq-edge and wan-br originate a default.
- `tests/integration/test_networks_t3.py` (`nox -s integration`): every file `PASSED` in `fileParseStatus`;
  empty `initIssues` and `parseWarning`; `layer3Edges` equal to the inventory links in both directions; the
  branch learns the default as `ospfE2`; hq-core learns the branch loopbacks and zones as `ospfE2`; the
  redistribution finding above; and one sample traceroute per rule: R1 `DENIED_IN` by `GUEST_IN` (and, with
  filters ignored, delivered over the WAN), R2 `EXITS_NETWORK` at hq-edge over the WAN, R3 and R4
  `DELIVERED_TO_SUBNET` over the WAN, R5 `DENIED_IN` by `PRINTER_IN`, and R6 `ACCEPTED` at all eight loopbacks
  (crossing the WAN exactly for the three branch routers).
