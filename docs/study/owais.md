# Study guide: Owais (M1 Input & Inventory)

**For:** Owais (2023F-BCNS-001), owner of M1 Input & Inventory.
**Written:** 1 Dec 2026, during Phase 0. **Sources:** `docs/PROJECT_SPEC.md` sections 2 to 6, `docs/PHASES.md`,
`docs/phases/PHASE-0.md`, `docs/threat_model.md`, `docs/batfish_notes.md`, `ml/features.md` and issue #5.

**How to read this guide.** Owais has no merged code yet. His first code is the T1 draft (Phase 0 task 8). This
guide prepares him for that task and for the viva. It is a study aid, not a record: the record of what Owais has
studied is `docs/learning/owais.md`, which only Owais fills in, one row per merged pull request after running
Prompt 8 from `PROMPTS.md`.

**Update, 1 Dec 2026.** Since this guide was first written, the schema (PR #18) and the T1 draft (PR #23) have
merged, and ADRs 0006 to 0009 (PR #24) were accepted. Section (h) at the end covers M1's part of ADRs 0006 and
0008. Prompt 8 packs for PRs #20 and #23 are in `docs/study/prompt8/` (`PR-20.md`, `PR-23.md`).

**Status labels used below.**
- **Exists:** merged on `main` today.
- **Planned (Phase N):** described in the spec or phase plan, not written yet. Details may still change.
- **Open:** a question nobody has decided yet. This guide does not decide it.

All addresses in this guide are fictional. They come from the spec's address plan (`10.X.*`) or the RFC 5737
documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`). Config snippets are illustrations to
learn from. They are not the committed T1 draft, and the interface numbers in them are examples (the spec leaves
interface numbering to the author, as long as configs and `inventory.json` agree).

---

## (a) Owais's role

Owais owns **M1 Input & Inventory**. M1 is everything that turns "a folder of router configs" into facts the rest
of the engine can trust.

| Area | Files | Phase |
|---|---|---|
| The three lab networks | `networks/T1`, `networks/T2`, `networks/T3`: `configs/*.cfg`, `inventory.json`, `rules.yaml`, README | T1 draft in Phase 0 task 8; all three completed in Phase 1 |
| Config block parser | `changetwin/ios_blocks.py` + Hypothesis tests | Planned (Phase 2) |
| Inventory loading and graph | `changetwin/inventory.py` | Planned (Phase 2) |
| Dependency sets | `changetwin/dependency.py` | Planned (Phase 2) |
| Secrets masking for evidence copies | `changetwin/secrets.py` | Planned (Phase 2; first used by Hasan's `tools/evidence.py` in Phase 1) |
| Demo cases, network side | `cases/demo/case1` to `case5` | Planned (Phase 1, with Hasan) |
| Mutation library | `tools/mutations.py` | Planned (Phase 4, with Hasan) |
| Pilot cases | 20 cases in `cases/pilot/` | Planned (Phase 3, with Hasan) |
| Second severity labeller (person B) | labels by hand, never by AI | Phase 4 (human-only work) |
| Lab and dataset chapters, lab design doc, user-manual section "Add your own network" | `docs/lab_design.md`, report chapters | Phases 1 and 5 |

**Why M1 matters.** The coverage gate (M3, Hasan) refuses to say PASS when an input a rule depends on is missing
or not understood. To do that it needs to know *what the rule depends on*. That list is M1's dependency set.
If M1 leaves a device, link or block out of the set, the gate can miss a problem and give a false PASS, which is
the one outcome the project exists to prevent. If the lab networks do not match their inventories, every case
built on them is wrong.

**Human-only work that touches Owais.** He is labeller B for the 90 severity labels (Phase 4). He and Hasan
confirm expected verdicts for pilot cases by setting `expected_confirmed_by` to a member's name. No AI tool may
fill, suggest or pre-fill labels or confirm verdicts (CLAUDE.md, "Human-only work").

---

## (b) The project in one page

**Problem.** Before deploying a change to a Cisco router, an engineer can check it with Batfish, an open-source
tool that builds a model of the network from config files and answers questions such as "can guest traffic
reach the payroll server?". Batfish can give an answer that *looks* safe when it is not, because an input was
missing or not understood:
1. **A device file is missing.** Batfish cannot follow traffic past it. The flow ends `INSUFFICIENT_INFO`, which
   Batfish groups with failure outcomes like `DENIED_IN`. For a rule that says "this traffic must be denied",
   "did not get through" looks like PASS.
2. **An expected link is missing** from the files (for example an interface was deleted). Same effect.
3. **A relevant command is not understood.** Batfish lists it in `parseWarning`, but separately from the
   reachability answer, so it is easy to miss.

**What ChangeTwin does.** For a proposed change (an old snapshot and a new snapshot of the configs) and six named
rules R1 to R6, it answers **PASS, FAIL or UNKNOWN** with a reason. It runs Batfish, then a **coverage gate**:

| Check | Question | If it fails |
|---|---|---|
| C1 Device | Does every device the rule depends on have a file that did not fail to load, and does no flow end `INSUFFICIENT_INFO`? | UNKNOWN |
| C2 Link | Does every link the rule depends on appear in Batfish's `layer3Edges`? | UNKNOWN |
| C3 Warning | Does any parse warning, init issue or undefined reference fall inside a block the rule depends on? | UNKNOWN |
| C4 | Warnings outside the dependency set are listed as unrelated and never change the verdict | (no effect) |

Only after the gate passes does ChangeTwin accept Batfish's verdict: a DENY rule FAILs if its traffic now gets
through and did not before; an ALLOW rule FAILs if its traffic got through before and now does not.

**Ranking.** A small Random Forest (M4, Jahanzaib) ranks confirmed FAILs High, Medium or Low. It never changes a
verdict.

**Evaluation.** 150 scripted cases (50 per network): 90 violations (expected FAIL), 30 incomplete-input cases
(expected UNKNOWN) and 30 safe changes (expected PASS, 10 of them with an unrelated warning). ChangeTwin is
compared with two baselines: B1 accepts Batfish as it is; B2 says UNKNOWN whenever any warning exists anywhere.
Targets: 0 false PASS on the 30 incomplete cases, at least 86 of 90 violations caught, at least 27 of 30 safe
changes passed.

**Product.** A local tool only: FastAPI back end, React web app, Batfish in Docker, all bound to `127.0.0.1`.
No real devices, no emulators, no other vendors, no NAT, VPN or Wi-Fi, no automatic deployment.

**Modules.** M1 Input & Inventory (Owais) · M2 Batfish + M3 Coverage Gate (Hasan) · M4 Ranking + Evaluation
(Jahanzaib) · M5 Report & Integration, `schema.py`, API, web, Docker, CI (Huzaifa, team lead).

**The data flow, and where M1 sits.**
```
configs + inventory.json + rules.yaml
        │
        ├── M1: validate inventory ─► graph ─► dependency set per rule (devices, links, interfaces, blocks)
        │        parse configs into blocks (with line numbers)
        │
        ├── M2: Batfish facts for old and new (fileParseStatus, parseWarning, layer3Edges, reachability, ...)
        │
        └── M3: gate C1–C4 uses M1's dependency set + M2's facts ─► verdict ─► M4 priority ─► M5 report
```

---

## (c) Cisco IOS background

### Interfaces and IP addressing
A router has physical interfaces such as `GigabitEthernet0/1` ("Gi0/1" for short). The project rule is to write
interface names **in full** in every config and in `inventory.json`, because Batfish reports full names and the
two must match exactly when the gate compares them.

```
interface GigabitEthernet0/1
 description guest LAN
 ip address 10.1.10.1 255.255.255.0
```
- Indented lines belong to the `interface` line above them. That indentation is what the M1 block parser uses.
- `ip address A M` gives the interface an address and a subnet mask. `255.255.255.0` is a `/24`: 256 addresses,
  254 usable hosts. The router owns `.1`, which hosts use as their **gateway** (the spec puts every zone
  gateway on `.1`).
- The router automatically has a **connected route** for each interface's subnet. It needs no `ip route` for it.
- An interface with no `shutdown` line is up in the model. `no shutdown` is harmless and makes the intent clear.

### /30 point-to-point links
A link between two routers needs only two addresses. A `/30` (mask `255.255.255.252`) has four addresses:
network, two hosts, broadcast.

| Subnet | Network | Host A | Host B | Broadcast |
|---|---|---|---|---|
| `10.1.255.0/30` | .0 | .1 | .2 | .3 |
| `10.1.255.4/30` | .4 | .5 | .6 | .7 |
| `10.1.255.8/30` | .8 | .9 | .10 | .11 |

Both ends of a link **must** be in the same /30. If one side is `10.1.255.1/30` and the other `10.1.255.6/30`,
the two interfaces are in different subnets, Batfish does not create a layer-3 edge, and the link silently
disappears from `layer3Edges`. That is exactly the C2 situation, so a typo here would make the baseline network
itself look incomplete.

### Loopbacks
```
interface Loopback0
 ip address 10.1.250.2 255.255.255.255
```
A loopback is a virtual interface that is always up, with a `/32` (one address). It gives a router a stable
address that does not depend on any one physical link, which is why it is used for management. Rule R6
("mgmt → every router loopback, ssh, ALLOW") checks that the management subnet can SSH to every router's
loopback. Each router has one loopback `10.X.250.N/32`. For T1 the spec's `rules.yaml` example uses
`10.1.250.1` to `10.1.250.5` for edge, core, dc, acc and mgmt. In OSPF networks the loopback is also a
natural router ID. Loopbacks must be reachable, so they need routes too: a static route in T1, an OSPF
`network` statement in T2 and T3, and the WAN static routes in T3.

### Extended ACLs
An access control list (ACL) is an ordered list of permit and deny lines. ChangeTwin uses **named extended ACLs**:

```
ip access-list extended GUEST_IN
 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
 20 permit tcp 10.1.10.0 0.0.0.255 any eq 80
 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443
```

- **Extended** means a line can match protocol, source, destination and port. (A *standard* ACL matches the
  source only.)
- **Wildcard masks** are the inverse of a subnet mask: `0.0.0.255` means "the last octet can be anything", so
  `10.1.10.0 0.0.0.255` is `10.1.10.0/24`. `host 10.1.200.10` means exactly one address. `any` means all.
- **Sequence numbers** (10, 20, 30) fix the order. They leave gaps so a line can be inserted later, for example
  `5 permit ...` goes above line 10. Demo cases 1 to 3 do exactly this: a permit from guest to payroll at the
  **top** of `GUEST_IN`.
- **First match wins.** The router checks lines top to bottom and stops at the first line that matches. A
  permit at sequence 5 beats a deny at sequence 10.
- **Implicit deny.** Every ACL ends with an invisible `deny ip any any`. Traffic that matches no line is
  dropped. So an ACL with only deny lines blocks everything, which is why `PRINTER_IN` below ends with a permit.
- **Inbound vs outbound.** An ACL does nothing until it is applied to an interface with `ip access-group`:
  ```
  interface GigabitEthernet0/1
   ip access-group GUEST_IN in
  ```
  `in` filters packets **arriving** on that interface from the attached subnet, before the routing decision;
  `out` filters packets **leaving** the interface. An inbound ACL on a LAN interface therefore sees traffic
  whose *source* is that LAN.

**Where `GUEST_IN` and `PRINTER_IN` sit.** Both are applied **inbound** on the router interface that is the
gateway of their zone:

| Network | Device | `GUEST_IN` on | `PRINTER_IN` on |
|---|---|---|---|
| T1 | edge | guest interface (`Gi0/1`) | printer interface (`Gi0/3`) |
| T2 | floor1 | guest interface | printer interface |
| T3 | br-acc | guest interface | printer interface |

They implement the DENY rules: `GUEST_IN` keeps guest away from payroll (R1) while letting guest reach the
internet test host on http and https (R2); `PRINTER_IN` keeps the printer away from the staff subnet (R5).
An illustrative `PRINTER_IN` for T1:
```
ip access-list extended PRINTER_IN
 10 deny ip 10.1.30.0 0.0.0.255 10.1.20.0 0.0.0.255
 20 permit ip 10.1.30.0 0.0.0.255 any
```
Line 20 matters: without it the implicit deny would also block printer traffic to everything else.

Note that an inbound ACL does not filter the *reply* traffic coming back towards guest (replies arrive on a
different interface). ChangeTwin's rules are about one direction of traffic, from source zone to destination.

### Static routes
```
ip route 10.1.200.0 255.255.255.0 10.1.255.6
ip route 0.0.0.0 0.0.0.0 203.0.113.2
```
`ip route <network> <mask> <next-hop>` tells the router "to reach this network, send to this next-hop address".
`0.0.0.0 0.0.0.0` is the **default route**, used when nothing more specific matches. The most specific matching
route always wins (longest prefix match). Static routes are configured by hand and never change on their own.

T1 uses static routes only. That is why T1 is the "clean demo of a missing next hop": if the router that owns
the next-hop address is missing from the snapshot, Batfish has nowhere to send the packet, and the flow ends
`INSUFFICIENT_INFO` rather than reaching or being denied. Every router in T1 needs routes for every subnet it is
not directly connected to (or a default route towards core), and core needs routes to all of them.

### OSPF basics
OSPF is a link-state routing protocol: routers find neighbours on shared links, exchange their link information,
and each one computes the shortest paths itself. Routes appear and disappear automatically.

```
router ospf 1
 router-id 10.2.250.1
 passive-interface GigabitEthernet0/1
 network 10.2.255.0 0.0.0.3 area 0
 network 10.2.10.0 0.0.0.255 area 0
 network 10.2.250.1 0.0.0.0 area 0
```
- `router ospf 1`: the `1` is a local process number, not shared with neighbours.
- **`network <address> <wildcard> area <n>`** does two things: it turns OSPF on for every interface whose address
  falls inside the range, and it advertises those interfaces' subnets. It uses wildcard masks, like ACLs.
  A link between two routers forms a neighbour relationship only if both ends are enabled in the same area.
- **Area 0** is the backbone area. T2 puts every router in area 0, and each T3 site uses its own single area 0,
  so there are no multi-area designs to explain.
- `passive-interface` advertises a LAN subnet without trying to form neighbours on it. It is good practice for
  user LANs; whether to use it is the author's choice.
- **`default-information originate`** makes a router advertise a default route into OSPF. On IOS it does this only
  if the router itself has a default route in its routing table (unless the keyword `always` is added). In T2,
  edge has a static default towards the ISP and uses this command, so every other router learns "send unknown
  traffic to edge".
- **Redistribution of static routes**: `redistribute static subnets` copies the router's static routes into OSPF
  so other routers learn them (as external routes). Write the `subnets` keyword: on classic IOS, without it only
  classful networks are redistributed. A static **default** route is *not* carried by `redistribute static`; it
  needs `default-information originate`. This matters for wan-br in T3 (see section (d)). Confirm the exact
  behaviour in Batfish on the real T3 draft and record it in `docs/batfish_notes.md` (owner Hasan) through a
  note to the coordinator.
- **Equal-cost paths.** When two paths have the same OSPF cost, the router uses both (ECMP). Batfish then returns
  one trace per path for a flow; Hasan's experiment in `docs/batfish_notes.md` shows two traces for one flow.

### The `!RANCID-CONTENT-TYPE: cisco` header
Every config file starts with this exact first line:
```
!RANCID-CONTENT-TYPE: cisco
```
- To a Cisco router, a line starting with `!` is a comment, so the header changes nothing about the config.
- RANCID is an old, widely used tool that backs up router configs; it writes this header to record the device
  type. Batfish recognises the header and uses it to choose the parser for the file.
- **Why we need it.** Batfish otherwise has to guess the vendor from the file's content. Many vendors use similar
  syntax, and a short draft file, or one whose first lines are comments, gives Batfish little to guess from. The
  header removes the guess, so every lab file is parsed as Cisco IOS. The smoke fixture
  (`tests/integration/fixtures/smoke/configs/r1.cfg`) starts with the header and Batfish reported
  `File_Format CISCO_IOS` for it. Before the viva, read the Batfish documentation page on supported
  configuration formats (batfish.readthedocs.io) and be ready to quote it, rather than relying on this summary.
- **Line numbers.** The header is line 1 of the file. The M1 block parser counts lines from 1 including the
  header, and Phase 2 must confirm that Batfish's `parseWarning.Line` counts the same way.

### Naming rules from the spec
- The file name is the hostname in lower case: `core.cfg` holds `hostname core`. Task 8 has a test for this.
- Interfaces are written in full (`GigabitEthernet0/1`, never `Gi0/1`).
- Interface numbering is the author's choice but must be identical in configs and `inventory.json`.

---

## (d) The three lab networks

### Address plan (all networks)
`X` is 1, 2 or 3 for T1, T2, T3.

| Zone | Subnet | Key host |
|---|---|---|
| guest | `10.X.10.0/24` | gateway `.1` |
| staff | `10.X.20.0/24` | gateway `.1` |
| printer | `10.X.30.0/24` | gateway `.1` |
| mgmt | `10.X.99.0/24` | gateway `.1` |
| payroll | `10.X.200.0/24` | server `10.X.200.10` |
| dns | `10.X.201.0/24` | server `10.X.201.53` |
| router loopbacks | `10.X.250.N/32` | one per router (rule R6) |
| point-to-point links | `10.X.255.0/30`, `.4/30`, ... | |
| internet | ISP link `203.0.113.0/30` | test host `198.51.100.10` |

The same plan in every network means the rules differ only in the `X`, which keeps `rules.yaml` and the
mutation library simple. The internet addresses come from the RFC 5737 documentation ranges, so they can never
collide with a real network.

### The six rules (same ids in every network)
| Id | Source → destination | Service | Must be | Where it is enforced |
|---|---|---|---|---|
| R1 | guest → payroll server | https | DENY | `GUEST_IN` |
| R2 | guest → internet test host | http, https | ALLOW | `GUEST_IN` permits + routes to the ISP |
| R3 | staff → dns server | dns | ALLOW | routing (no ACL in the path) |
| R4 | staff → payroll server | https | ALLOW | routing |
| R5 | printer → staff subnet | all traffic | DENY | `PRINTER_IN` |
| R6 | mgmt → every router loopback | ssh | ALLOW | routing to every loopback |

The **old** snapshot of every case must satisfy all six rules (a validator enforces this in Phase 4), so each
baseline network must satisfy them too. Hasan checks that in Phase 1.

### T1: single-site office (5 devices, static only)
```
              ISP (not a device; 203.0.113.0/30)
               │ Gi0/4
  guest ──Gi0/1┤
               edge ── printer (Gi0/3)
               │
               core
             ┌──┼──────┐
             dc  acc    mgmt
  payroll(Gi0/1) staff(Gi0/1)  mgmt(Gi0/1)
  dns(Gi0/2)
```
- Links: edge–core, core–dc, core–acc, core–mgmt. Core is the centre; every path goes through it.
- Zones: guest and printer on edge, payroll and dns on dc, staff on acc, mgmt on mgmt.
- `GUEST_IN` and `PRINTER_IN` inbound on edge's guest and printer interfaces.
- **Why static only:** it is the clearest demo of the problem. Remove `core.cfg` and edge's static route to
  payroll points at an address no device owns, so R1's traffic ends `INSUFFICIENT_INFO`. B1 reads that as
  "denied", so PASS; ChangeTwin's C1 says UNKNOWN. That is demo case 1.

An example addressing for T1 (interface numbers are illustrative):

| Link or zone | Side A | Side B | Subnet |
|---|---|---|---|
| edge–core | edge Gi0/0 `10.1.255.1` | core Gi0/0 `10.1.255.2` | `10.1.255.0/30` |
| core–dc | core Gi0/1 `10.1.255.5` | dc Gi0/0 `10.1.255.6` | `10.1.255.4/30` |
| core–acc | core Gi0/2 `10.1.255.9` | acc Gi0/0 `10.1.255.10` | `10.1.255.8/30` |
| core–mgmt | core Gi0/3 `10.1.255.13` | mgmt Gi0/0 `10.1.255.14` | `10.1.255.12/30` |
| ISP | edge Gi0/4 `203.0.113.1` | ISP `203.0.113.2` (not in the lab) | `203.0.113.0/30` |

### T2: two-floor office (7 devices, OSPF area 0)

| Device | Links to | Zones |
|---|---|---|
| edge | core1, core2 | ISP |
| core1 | edge, core2, floor1, floor2, dc, mgmt | |
| core2 | edge, core1, floor1, floor2, dc | |
| floor1 | core1, core2 | guest, printer (`GUEST_IN`, `PRINTER_IN`) |
| floor2 | core1, core2 | staff |
| dc | core1, core2 | payroll, dns |
| mgmt | core1 only | mgmt |

- Links: edge–core1, edge–core2, core1–core2, floor1–core1, floor1–core2, floor2–core1, floor2–core2, dc–core1,
  dc–core2, mgmt–core1. All in OSPF area 0; edge originates the default route.
- **Why two paths:** every rule's traffic can go through core1 *or* core2. This tests that the dependency set
  includes both cores. If only the path Batfish happened to use were checked, a missing core2 file or a broken
  core2 link could be missed while ECMP still sends some flows through core2. mgmt has a single link (to core1)
  so R6 also has a single-homed source.

### T3: head office + branch (8 devices, OSPF per site, static over the WAN)
```
  HEAD OFFICE (OSPF)                                     BRANCH (OSPF)
  hq-edge (ISP)
     │
  hq-core ── wan-hq ═══ WAN /30 (static) ═══ wan-br ── br-core ── br-acc
   │    │                                                        guest, staff, printer
  hq-dc  hq-mgmt                                                 (GUEST_IN, PRINTER_IN)
 payroll, dns  mgmt
```
- Links: hq-edge–hq-core, hq-core–hq-dc, hq-core–hq-mgmt, hq-core–wan-hq, wan-hq–wan-br (WAN /30),
  wan-br–br-core, br-core–br-acc.
- OSPF runs **separately** at each site. The WAN link is not in OSPF.
- Static routes cross the WAN: wan-hq has routes to the branch subnets; wan-br has a default route to wan-hq.
  Each WAN router redistributes its static routes into its own site's OSPF.
- Branch guest internet traffic leaves through hq-edge (there is no branch ISP).
- **Why a WAN:** rules R1, R3 and R4 cross it (branch guest and staff to HQ payroll and dns). A route change on a
  WAN router, or a missing WAN router file, breaks a rule even though nothing at either site changed. It tests
  dependencies that cross a routing boundary (OSPF → static → OSPF).

**Points to check while writing T3 (in Phase 1, by experiment, not assumption):**
1. wan-br's static route is a **default** route. On IOS, `redistribute static` does not carry a default route;
   wan-br will need `default-information originate` in the branch OSPF process so br-core and br-acc learn it.
2. "Routes to the branch subnets" on wan-hq must also cover the **branch loopbacks** (R6 needs mgmt to reach
   wan-br, br-core and br-acc loopbacks) and any branch /30 links you want reachable.
3. hq-core must learn the branch subnets from wan-hq's redistribution, and wan-hq must learn the default from
   hq-edge, so branch guest traffic to the internet reaches hq-edge.

### Things to confirm in Phase 1 (not decided yet)
- How R2's destination (the internet test host) is written in `inventory.json` and `rules.yaml`: as a zone on the
  ISP interface, or another way. The spec's examples show only R1 and R6.
- Which disposition Batfish gives R2's flow when it leaves edge towards an ISP that is not in the snapshot (for
  example `EXITS_NETWORK`). Hasan's Phase 1 baseline check will show it; record it, do not guess it.
- Whether anything on the routers (for example an `access-class` on `line vty`) affects R6's SSH flows in
  Batfish. The simplest lab has no vty ACL.

### How to check that a config matches `inventory.json`
`inventory.json` is the engineer's statement of what the network *should* be. The configs are what it *is*.
They must agree before any case is built on the network.

**By reading (before running Batfish):**
1. `devices` lists exactly the hostnames of the files in `configs/`, and each file name equals its `hostname`.
2. For every link: both interfaces exist in the named devices' configs, written in full, and their addresses are
   the two host addresses of the same /30.
3. For every zone: the interface exists on the named device, and its address is the `.1` of the zone's CIDR.
4. No interface is used twice (two links, or a link and a zone, on the same interface).
5. Every file starts with `!RANCID-CONTENT-TYPE: cisco`.
6. `GUEST_IN` and `PRINTER_IN` are defined (`ip access-list extended ...`) **and** applied
   (`ip access-group ... in`) on the right interfaces. An ACL applied but never defined is itself demo case 4's
   fallback, so it must never happen by accident in a baseline.

**By the schema (once task 6 merges `changetwin/schema.py`):** link and zone devices exist, no interface is used
twice, CIDRs are valid, zone names are unique. Task 8 adds a unit test that `networks/T1/inventory.json`
validates.

**By Batfish (the real check; CLAUDE.md requires it before a network is called done):**
1. `fileParseStatus`: every file `PASSED`. A single unrecognised line makes the whole file
   `PARTIALLY_UNRECOGNIZED` (see `docs/batfish_notes.md`). Run the smoke tool:
   `uv run --group integration python tools/batfish_smoke.py networks/T1` with Batfish started by
   `docker compose up -d`.
2. `layer3Edges` must equal the inventory's links. Batfish lists edges by interface; expect each link in both
   directions (A→B and B→A), and confirm that on the draft before writing the comparison. A link in the
   inventory but missing from `layer3Edges` almost always means a /30 mismatch or a wrong interface name.
   A minimal manual check with pybatfish:
   ```python
   from pybatfish.client.session import Session

   bf = Session(host="127.0.0.1")
   bf.set_network("t1-check")
   bf.init_snapshot("networks/T1", name="t1", overwrite=True)
   print(bf.q.fileParseStatus().answer().frame())
   print(bf.q.layer3Edges().answer().frame())
   ```
3. Quote the real output in the pull request. Never write "PASSED" for a run that did not happen.

---

## (e) How M1 works and will work

At the time of writing **none of the M1 code exists**. Everything in this section is planned, with the phase.

### Inventory format (`inventory.json`) · T1 file in Phase 0 task 8; loader in Phase 2
```json
{"topology": "T1",
 "devices": ["edge", "core", "dc", "acc", "mgmt"],
 "links": [{"a": "edge", "a_if": "GigabitEthernet0/0", "b": "core", "b_if": "GigabitEthernet0/0"}],
 "zones": [{"name": "guest", "cidr": "10.1.10.0/24", "device": "edge", "interface": "GigabitEthernet0/1"}]}
```
- The Pydantic model lives in `changetwin/schema.py` (owner Huzaifa, task 6, not merged yet). M1 does not edit it.
- Validation: link and zone devices exist; no interface is used twice; CIDRs are valid; zone names are unique.
- **Important design point:** in incomplete-input cases the inventory **still lists the missing device**, because
  the engineer knows it exists. That is how C1 can notice a device file is missing: the inventory says
  "core exists", the snapshot has no `core.cfg`.
- Cases have `inventory_old.json` and `inventory_new.json`, so a change that really adds or removes a link can say so.

`changetwin/inventory.py` (Phase 2) will load and validate the file and build a **NetworkX graph**: one node per
device, one edge per link, with the interface names stored on the edge.

### Rules file (`rules.yaml`) · Phase 1
```yaml
topology: T1
rules:
  - {id: R1, name: Guest to Payroll, src: guest, dst: payroll, dst_ips: [10.1.200.10],
     apps: [https], expect: DENY, priority: 3, protected: true}
  - {id: R6, name: Management to routers, src: mgmt, dst_devices: [edge, core, dc, acc, mgmt],
     dst_ips: [10.1.250.1, 10.1.250.2, 10.1.250.3, 10.1.250.4, 10.1.250.5],
     apps: [ssh], expect: ALLOW, priority: 3, protected: true}
```
- Each rule has exactly one of `dst` (a zone name) or `dst_devices` (R6). `apps: []` means all traffic (R5).
- `src` and `dst` are zone names from the inventory, so the inventory tells M1 which device and interface the
  rule starts and ends on.
- Always loaded with `yaml.safe_load` (threat model C02).

### Config block parser (`changetwin/ios_blocks.py`) · Planned (Phase 2)
The gate needs to know whether a Batfish warning falls *inside* something a rule depends on. Batfish gives a file
name and a line number; M1 turns line numbers into **blocks**.

Rules from PROJECT_SPEC section 6:
- A block starts at a line with **no leading space** and owns the **indented lines under it**.
- `!` and blank lines **end** a block.
- Numbered `access-list N` lines (old-style ACLs, one top-level line each) are merged into **one block** per N.
- Line numbers are **1-based**. Phase 2 confirms they match `parseWarning.Line` and records it in
  `docs/batfish_notes.md`.

Example (line numbers on the left):
```
 1 !RANCID-CONTENT-TYPE: cisco        comment, ends nothing new
 2 hostname edge                      block "hostname edge" (line 2)
 3 !
 4 interface GigabitEthernet0/1       block "interface GigabitEthernet0/1" (lines 4–6)
 5  ip address 10.1.10.1 255.255.255.0
 6  ip access-group GUEST_IN in
 7 !
 8 ip access-list extended GUEST_IN   block "ip access-list extended GUEST_IN" (lines 8–10)
 9  10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
10  20 permit tcp 10.1.10.0 0.0.0.255 any eq 443
11 !
12 ip route 0.0.0.0 0.0.0.0 203.0.113.2   block "ip route ..." (line 12)
```
A warning on line 9 maps to the `GUEST_IN` block. If `GUEST_IN` is in R1's dependency set, C3 says UNKNOWN. A
warning that maps to no block at all counts as related (the safe choice).

**Testing plan.** Unit tests for each rule above, plus Hypothesis property tests (CLAUDE.md requires them for
parsers). Good properties: the parser never crashes on any text; blocks never overlap; every indented line under
a block header belongs to that block; every line number maps to at most one block; numbered `access-list` lines
with the same N land in one block.

### Dependency sets (`changetwin/dependency.py`) · Planned (Phase 2)
For each rule, collect everything the rule depends on (PROJECT_SPEC section 6):
1. Find the source zone's device and the destination device(s) from the inventory.
2. Collect every **device and link on any simple path** between them in the NetworkX graph (a simple path never
   visits a device twice).
3. Add the **interfaces** on those links, plus the source and destination **zone interfaces**.
4. Add the **ACL blocks applied on those interfaces** (follow `ip access-group NAME in|out` to the
   `ip access-list ... NAME` block).
5. Add **every routing block** (`router ...`, `ip route ...`) on the path devices.

The gate then uses it: C1 checks the devices, C2 the links, C3 the blocks.

Example, T1 R1 (guest on edge → payroll on dc): the only simple path is edge–core–dc. Devices {edge, core, dc};
links edge–core, core–dc; interfaces on those links plus edge Gi0/1 (guest) and dc Gi0/1 (payroll); blocks:
`GUEST_IN` and the routing blocks on edge, core and dc. acc and mgmt are **not** in the set, so a warning in
`acc.cfg` is unrelated (C4).

In T2 the graph has many simple paths (for example floor1–core1–floor2–core2–dc). "Any simple path" therefore
puts both cores, and often most devices, into every set. That is deliberate: the set errs on the side of
UNKNOWN, never on the side of a false PASS. The cost is that some changes get UNKNOWN when a strictly
routing-aware set would have allowed PASS.

**Edge cases to test:** source and destination on the same device (for example a rule whose zones share a
router; NetworkX may return no path for source equal to target, so handle it explicitly); R6 with many
destination devices; a device listed in the inventory but with no file (it must stay in the set).

### Secrets masking (`changetwin/secrets.py`) · Planned (Phase 2; used by `tools/evidence.py` from Phase 1)
- Masks passwords and SNMP community strings (for example the secret part of `enable secret`,
  `username ... secret`, `password` under `line vty`, `snmp-server community`) in **evidence and report copies
  only** (threat model C34).
- **Never** masks files given to Batfish (C35). A masked line such as `enable secret ******` is no longer valid
  IOS, Batfish may flag it as a parse warning, and a new warning can change a verdict. Batfish must see exactly
  what the user gave.
- The lab configs are fictional, but gitleaks runs in pre-commit and CI, so avoid realistic-looking password
  hashes in lab files unless a case needs one.

### Mutation library (`tools/mutations.py`) · Planned (Phase 4, Owais + Hasan)
`tools/generate_cases.py` builds the 150 cases from spec files in `cases/spec/*.yaml` using mutation functions.
**Every mutation changes only the new snapshot**; the old snapshot is the clean baseline. The kinds of mutation
the categories need:

| Category | Kind of mutation |
|---|---|
| `acl_violation` (45) | insert, delete or reorder ACL lines (for example a permit above a deny) |
| `route_violation` (45) | remove or change a static route or next hop; remove an OSPF `network` line |
| `incomplete_device` (10) | leave a device file out (the inventory still lists it) |
| `incomplete_link` (10) | remove an interface or break a link's addressing |
| `incomplete_command` (10) | write a relevant command that real IOS accepts but Batfish does not understand |
| `safe` / `safe_unrelated_warning` (20 / 10) | a change that keeps all rules; optionally an unrecognised line outside every dependency set |

The function names and signatures are not designed yet. The `incomplete_command` mutations depend on the Phase 1
hunt for real unsupported commands, recorded in `docs/batfish_notes.md`. **Never a typo**: a real router would
reject a typo, so it would not be a fair test. If too few real candidates exist, the spec moves the remainder to
device and link cases and records it in an ADR.

### Change type for a user upload (issue #5) · Open; needed before Phase 4 `features.py`
- Feature `change_acl` (M4) is 1 for an ACL change and 0 for a routing change. In the dataset it comes from
  `case.yaml` `change_type` (`ACL` or `ROUTE`).
- A user upload through the web app has **no `case.yaml`**, so the value must come from somewhere else.
- Options named in `ml/features.md`: the user states it, or M1 **derives it from which blocks changed** between
  the old and new configs. A derivation would compare the two snapshots block by block (the block parser makes
  this possible) and see whether the changed blocks are ACL blocks (`ip access-list ...`, `access-list N`) or
  routing blocks (`router ...`, `ip route ...`).
- Questions still open: what to do when one change touches **both** kinds; how to classify a change inside an
  `interface` block (adding `ip access-group` is ACL-like, changing `ip address` is routing-like); and what to do
  when nothing classifiable changed. Any new value (for example "both") would need a schema change (Huzaifa) and
  a feature change (Jahanzaib).
- Owners: Owais (M1) and Huzaifa (M5). This guide does not answer the issue; the two owners decide it.

---

## (f) Viva question bank

Answers are model answers to learn from. Say them in your own words.

### Networking basics
1. **Why use a /30 for router-to-router links?**
   A /30 has four addresses: network, two hosts, broadcast. A link between two routers needs exactly two host
   addresses, so a /30 wastes nothing and makes each link easy to see in the address plan (`10.X.255.0/30`,
   `.4/30`, ...).
2. **What are the usable addresses in `10.2.255.8/30`?**
   `10.2.255.9` and `10.2.255.10`. `.8` is the network and `.11` the broadcast.
3. **What happens if the two ends of a link are in different /30s?**
   The interfaces are not in a shared subnet, so Batfish does not create a layer-3 edge between them. The link
   is missing from `layer3Edges`, and C2 would report it for every rule that depends on it.
4. **Why does each router have a loopback?**
   A loopback is always up and does not depend on any single physical link, so it is a stable address to manage
   the router by. R6 tests SSH from mgmt to every loopback. In OSPF it also serves as the router ID.
5. **What is a connected route?**
   A route the router creates automatically for each interface subnet that is up. No `ip route` is needed for a
   directly attached subnet.
6. **Which route wins when several match?**
   The most specific one (longest prefix). A default route `0.0.0.0/0` is used only when nothing more specific
   matches.

### ACLs
7. **What is the implicit deny?**
   Every ACL ends with an invisible `deny ip any any`. Traffic that matches no line is dropped. That is why
   `PRINTER_IN` ends with an explicit permit.
8. **A permit at sequence 5 and a deny at sequence 10 both match a packet. What happens?**
   The permit wins, because ACLs are checked top to bottom and the first match decides. This is demo case 1:
   a guest-to-payroll permit placed above the deny, which breaks R1.
9. **Inbound or outbound: what is the difference, and which do we use?**
   Inbound filters packets arriving on the interface; outbound filters packets leaving it. `GUEST_IN` and
   `PRINTER_IN` are inbound on the zone's gateway interface, so they filter traffic from that zone as soon as it
   reaches the first router.
10. **Where are `GUEST_IN` and `PRINTER_IN` in each network?**
    T1: edge (guest and printer interfaces). T2: floor1. T3: br-acc. Always inbound on that zone's interface.
11. **What is a wildcard mask?**
    The inverse of a subnet mask: 0 bits must match, 1 bits are "don't care". `0.0.0.255` matches a /24;
    `0.0.0.0` matches one address (same as `host`).
12. **What happens if an ACL is applied with `ip access-group` but never defined?**
    It is an undefined reference. Batfish reports it in `undefinedReferences`. If the reported line falls in a
    dependency block (for example the guest interface block for R1), C3 says UNKNOWN. It is the spec's fallback for demo case 4.

### OSPF and static routing
13. **What does a `network` statement do in OSPF?**
    It enables OSPF on every interface whose address falls in the range and advertises those subnets. Two routers
    form a neighbour relationship on a link only if both ends are enabled in the same area.
14. **Why is everything in area 0?**
    Area 0 is the backbone, and a single area keeps the labs simple. The project tests coverage of inputs, not
    multi-area design. T3's two sites each run their own OSPF, joined by static routes, not by areas.
15. **What does `default-information originate` do on edge in T2?**
    It advertises a default route into OSPF, so every router sends unknown destinations (the internet test host)
    towards edge. On IOS it needs edge to have a default route itself, here a static route to the ISP.
16. **Why must wan-br use `default-information originate` rather than only `redistribute static`?**
    wan-br's static route is a default route, and IOS does not carry a default route through
    `redistribute static`. Without it, br-core and br-acc would not learn how to reach HQ or the internet.
    (Confirm this on the T3 draft in Batfish.)
17. **Why is T1 static only?**
    It gives the clearest demo of a missing next hop: remove `core.cfg` and edge's routes point at an address no
    device owns, so R1's flow ends `INSUFFICIENT_INFO`. With OSPF, routes would simply disappear and the demo
    would be less direct.

### Lab design
18. **Why three networks and not one?**
    The ML model is trained on two networks and tested on the third, three times, to show it generalises.
    The three also cover three routing styles: static, OSPF with redundant paths, and OSPF sites joined by a
    static WAN.
19. **Why does T2 have two paths for every rule?**
    To test that the dependency set includes both cores. With equal-cost paths, traffic may use either core, so
    a missing core2 file or link matters even if one trace went through core1.
20. **Why does T3 have a WAN?**
    Rules R1, R3 and R4 cross it. It tests dependencies across a routing boundary: a change or missing file on a
    WAN router breaks a rule although neither site's OSPF changed.
21. **Why the `!RANCID-CONTENT-TYPE: cisco` first line?**
    It tells Batfish the file is Cisco IOS instead of letting it guess the vendor from the content. To IOS it is a
    comment. Our smoke fixture with the header parsed as `CISCO_IOS`.
22. **Why the RFC 5737 ranges for the internet?**
    They are reserved for documentation and never routed on the real internet, so the lab cannot collide with or
    point at a real network.
23. **How do you prove a network matches its inventory?**
    Validate `inventory.json` with the schema; check file names equal hostnames; run Batfish and show every file
    `PASSED` and `layer3Edges` equal to the inventory links. Quote the real output.

### M1 design
24. **What is a config block, and why does the gate need blocks?**
    A top-level line plus the indented lines under it, ending at `!` or a blank line. Batfish reports warnings by
    file and line; blocks let the gate decide whether a warning is inside something the rule depends on (C3) or
    unrelated (C4).
25. **Why are numbered `access-list N` lines one block?**
    Each line is top-level with no indentation, so the basic rule would make every line its own block. They form
    one ACL, so they are grouped: a warning on any line of ACL 101 belongs to ACL 101.
26. **What is in a dependency set?**
    Every device and link on any simple path from the source zone's device to the destination device(s); the
    interfaces on those links and the two zone interfaces; the ACL blocks applied on those interfaces; and every
    routing block on the path devices.
27. **Why "any simple path" instead of the path Batfish actually used?**
    The gate runs exactly when Batfish's answer might be incomplete. If a device file is missing, the actual path
    is unknown, so we cannot rely on it. Taking every simple path is conservative: it may give UNKNOWN more often,
    but it does not miss a dependency that the topology allows.
28. **Why does the inventory still list a missing device?**
    The engineer knows the device exists. Comparing the inventory with the files is how C1 notices the gap. If
    the inventory dropped it too, nothing would show it was missing.
29. **A warning cannot be mapped to any block. What happens?**
    It counts as related, so C3 says UNKNOWN. Being unsure must never produce PASS.
30. **How will you test the block parser?**
    Unit tests for each rule plus Hypothesis property tests: never crashes on random text, blocks never overlap,
    each line in at most one block, numbered access-list lines grouped. Plus a check that line numbers match
    Batfish's `parseWarning.Line` on a real file.

### Security
31. **Why mask secrets only in evidence copies and never in files given to Batfish?**
    Evidence and report copies may be shared, so secrets must not leak there. But a masked line is no longer
    valid IOS; Batfish could flag it, and a new warning can change a verdict. Batfish must analyse exactly what the
    user gave.
32. **Why `yaml.safe_load`?**
    Plain YAML loading can build arbitrary Python objects from special tags, which can run code. `safe_load` only
    builds basic types (lists, dicts, strings, numbers).
33. **Which upload controls protect M1's inputs?**
    At most 20 MB per file, 200 zip entries and 100 MB uncompressed; only `.cfg`/`.txt` under `configs/`; reject
    absolute paths, `..`, symlinks and duplicate names; check every resolved path stays inside the target folder
    (zip slip); extract into a fresh folder. These are Phase 3 work in the API (Huzaifa), but M1 code must only
    read files that already passed them.

### What if
34. **What if someone gives ChangeTwin a Juniper config?**
    Out of scope: Cisco IOS only. Batfish itself reads other vendors, but the block parser, the labs and the
    cases are all IOS, so the result would mean nothing. Other vendors would need an ADR and the user's approval.
35. **What if a change adds a new link?**
    That is why there are `inventory_old.json` and `inventory_new.json`: the new inventory includes the link, and
    the new dependency set is built from the new graph.
36. **What if Batfish's line numbers are off by one compared with ours?**
    Every warning would map to the wrong block, so C3 and C4 could be wrong. That is why the spec requires
    confirming the numbering by experiment in Phase 2 and recording it in `docs/batfish_notes.md`.
37. **What if a rule's source and destination zones are on the same router?**
    There is no link to cross. The set must still contain that device, both zone interfaces, the ACLs on them and
    its routing blocks. The code must handle this case explicitly and test it.
38. **What if a change touches both an ACL and a route?**
    Open question in issue #5, for Owais and Huzaifa to decide before Phase 4. Do not answer with a decision
    that has not been made; explain the options.

### Project level
39. **Why not just reject any change that has a parse warning?**
    That is baseline B2. It says UNKNOWN for safe changes with an unrelated warning, so it is not useful in
    practice. ChangeTwin only reacts to warnings inside a rule's dependency set (C3/C4).
40. **Why not use real devices or an emulator?**
    Out of scope by the approved proposal. Fictional lab configs are reproducible, safe to share, and enough to
    test what Batfish does with the inputs.
41. **What is the worst error ChangeTwin can make, and how does M1 help prevent it?**
    A false PASS on an incomplete input. M1 prevents it by making dependency sets complete (any simple path,
    unmapped warnings count as related) and by keeping missing devices in the inventory.
42. **How was AI used in M1, and how do you know the work is right?**
    Agents draft work; every merged pull request is logged in `docs/ai_usage.md` with its human reviewer; Owais
    studies each PR with Prompt 8 and records it himself in `docs/learning/owais.md`. Networks count as done only
    with real Batfish output: every file `PASSED` and `layer3Edges` equal to the inventory.

---

## (g) Limitations and next work

**Limitations of the M1 design (to state honestly in the viva and the report)**
- **Fictional labs only.** Three small Cisco IOS networks (5, 7 and 8 devices). Results do not prove behaviour on
  large or real networks.
- **Conservative dependency sets.** "Any simple path" includes devices that routing would never use, especially
  in T2. This gives more UNKNOWN answers than strictly necessary. It is the safe direction, but it costs
  usefulness.
- **The block parser is syntax only.** It knows indentation, not meaning. The spec's dependency set covers ACL
  blocks applied on path interfaces and routing blocks; it does not mention objects those blocks refer to by
  name, such as route maps or prefix lists used in redistribution, or object groups used in ACLs. The labs
  should avoid them, or the gap should be raised with the coordinator before they are used.
- **Batfish's view is the limit.** If Batfish silently models a command differently from a real router without a
  warning, the gate cannot see it.
- **Change type for uploads is undecided** (issue #5).
- **Scope:** no NAT, VPN, Wi-Fi, other vendors or protocols beyond static and OSPF.

**Next work for Owais, in phase order**
1. **Phase 0 task 8 (next):** branch `m1/t1-draft`. Write `networks/T1/configs/{edge,core,dc,acc,mgmt}.cfg`,
   `networks/T1/inventory.json` and the README, following section (d). It depends on task 6 (schema, not merged yet) and task 7
   (Batfish, merged). Check with Batfish: every file `PASSED`, and `layer3Edges` equal to the inventory. Then run
   Prompt 8 on the merged PR and add your row to `docs/learning/owais.md`.
2. **Phase 1:** complete T1, T2 and T3 with `rules.yaml`; validate with the schema; build the network side of demo
   cases 1 to 5 with Hasan; settle the R2 encoding and record what Batfish really does with it; write
   `docs/lab_design.md`.
3. **Phase 2:** `ios_blocks.py`, `inventory.py`, `dependency.py`, `secrets.py`, with Hypothesis tests and 90% line
   coverage; confirm line numbering against `parseWarning.Line`.
4. **Before Phase 4:** decide issue #5 with Huzaifa.
5. **Phase 3 and 4:** pilot cases with Hasan; `mutations.py`; label the 90 FAIL cases yourself as labeller B.
6. **Phase 5:** lab and dataset chapters; the user-manual section "Add your own network".

**Self-check before the viva.** Can you, without notes: draw T1, T2 and T3 with their zones; write `GUEST_IN`
and say where it is applied; explain why a missing `core.cfg` gives `INSUFFICIENT_INFO` in T1; list what goes
into R1's dependency set in T1; and explain why masking never touches Batfish's input?

---

## (h) Enhancements I own (ADRs 0006 and 0008)

**Status: planned, not built.** The user approved four enhancements on 1 Dec 2026 (ADRs 0006 to 0009, PR #24).
Two of them give M1 work. Nothing below exists in code yet. Where this section describes *how* M1 might do
something beyond what the ADR says, it is marked **proposed**: a starting idea for the Phase 2 or Phase 4 design,
not a decision. The whole-team explanation is `docs/study/enhancements.md`; this section goes deeper into M1's
part.

| Part | ADR | Phase | What M1 delivers |
|---|---|---|---|
| Map a failing ACL line or route back to the config diff | 0006 | 2 | old and new file, block, 1-based line numbers, and a label `added` / `removed` / `changed` / `unchanged` |
| Build the patched copy for fix verification | 0006 | 2 | a copy of the new snapshot in a fresh temporary folder, with the proposed fix applied |
| Mutation operator names for the gate-value evaluation | 0008 | 4 | a stable list of operator names, written into each generated `case.yaml` `mutations` field |
| Read each pilot FAIL's root cause and fix (with Hasan) | 0006 | 3 | agree/disagree notes in `cases/pilot/LOG.md` (human judgement, not an agent's) |

### 1. Mapping a failing ACL line or route back to the config diff

**Where it sits.** After a FAIL verdict has been written, M2 (Hasan) picks one failing flow and finds what
decided it in the new snapshot:
- an **ACL line**: the trace step names the ACL (for example a `PERMITTED(SERVER_OUT (EGRESS_FILTER))` step),
  and `testFilters` returns the matching line in its `Line_Content` column (documented by pybatfish; not yet
  run on our configs, a Phase 2 experiment);
- a **route**: the trace's `FORWARDED` step names the route used, for example
  `Routes: [static (Network: 203.0.113.0/24, Next Hop: ip 198.51.100.2)]` (format recorded in
  `docs/batfish_notes.md`), compared with the routes of the other snapshot.

M1's job starts there: turn "ACL `GUEST_IN` on `edge`, line text X" or "static route N via H on `edge`" into a
place in the engineer's own files.

**What M1 returns** (the `ResponsibleLine` model planned in ADR 0006): `kind` (`ACL_LINE` or `ROUTE`), `change`
(`added`, `removed`, `changed`, `unchanged`), `device`, `file`, `block`, `old_line` and `new_line` (1-based or
null) and the line `text` (untrusted plain text, masked only in report copies).

**Proposed method.**
1. Parse the device's old and new files with `ios_blocks.py`, keeping 1-based line numbers that include the
   RANCID header as line 1 (the same numbering that must match `parseWarning.Line`).
2. Find the block: for an ACL, the `ip access-list ... NAME` block (or the numbered `access-list N` block); for
   a static route, the one-line `ip route ...` block; for OSPF, the `router ospf` block.
3. Find the line in that block. Compare normalised text (collapsed spaces). Do not rely on Batfish's text
   matching ours character for character until the Phase 2 experiment shows how `Line_Content` is written
   (for example, whether it includes the sequence number).
4. Label it with the block diff:
   - in new, not in old: `added`;
   - in old, not in new: `removed` (`new_line` is null);
   - the same ACL sequence number or the same route network with different text or next hop: `changed`;
   - identical in both: `unchanged` (the line did not change but now decides the flow, for example because a
     line above it was deleted).
5. If the line cannot be found, or matches more than one place, return no line and a reason ("root cause not
   found: ..."). **Never guess.**

**Illustration on T1** (made up to explain the idea; not a dataset case and not Batfish output). A change adds
`5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443` as the first line of `GUEST_IN`. R1 now fails. M2
reports that `GUEST_IN` permitted the flow on that line. M1 finds it in `edge.cfg` in the `GUEST_IN` block: not
present in old, present in new, so `change: added`, `old_line: null`, `new_line` = its line in the new file.
If instead the change had **deleted** line 10, the matching line would be `30 permit tcp ... any eq 443`,
labelled `unchanged`, and the real cause (the removed deny) shows up in the block diff as line 10 `removed`.
This is why the block diff matters, not just the matching line. The ADR's fix actions cover both cases:
remove the added line, or restore the removed line.

**What can go wrong.** Off-by-one line numbers (prevented by the Phase 2 numbering check); two identical lines in
one ACL (report the one Batfish names and say others may overlap, ADR 0006 risk); a numbered ACL whose lines
are spread over the file (the parser merges them into one block per number); routes changed through OSPF
rather than a single `ip route` line (the responsible block is `router ospf`).

### 2. Building the patched copy in a fresh temp folder

**Why a copy.** The fix is advice only (threat model C46). To check it, Batfish must analyse the new snapshot
*with the fix applied*, but the user's files must never be written. So M1 builds a copy and M2 runs Batfish on
the copy.

**How (ADR 0006 and threat model C45).**
1. Make a new folder with `tempfile.mkdtemp` under the run's own work folder. A fresh folder means no leftover
   file from an earlier run can slip into the snapshot.
2. Copy the new snapshot's files into it, opening the sources read-only.
3. For every path written, resolve it and check it stays inside the temp folder (**proposed:** `Path.resolve()`
   and `Path.is_relative_to`), so a crafted device or file name cannot write elsewhere.
4. Apply the fix by line number to the copy only. The fix is one of a fixed set of actions (`remove_line`,
   `restore_line`, `restore_route`, `move_line`), and its lines come only from lines M1 parsed from the old
   or new config (C47). No free text, no `eval`, no shell.
5. **Do not mask** anything in the copy. Batfish must see the real lines; a masked line could raise its own
   parse warning (C35).
6. Delete the folder in a `finally` block, even after an error or timeout, and M2 deletes the Batfish snapshot
   after the run (Batfish keeps snapshots in a 1 GiB tmpfs).

**Tests planned in ADR 0006.** The copy is built in a new folder; the source folder is byte-identical before
and after (a hash check); line mapping of an added, a removed and a changed ACL line and route, with Hypothesis
tests over generated block lists.

**What "verified" means.** Only that, on the patched copy, the target rule is PASS in Batfish, C1 to C3 all
pass, and no rule that was PASS on the new snapshot becomes FAIL. The FAIL verdict itself never changes.

### 3. The mutation library's role in the gate-value evaluation (ADR 0008)

**What ADR 0008 measures.** All 150 cases are run in each workflow (`changetwin`, `batfish_only`, `any_warning`)
and scored on the target rule: a confusion matrix, false PASS, false FAIL, accuracy, a paired McNemar test, and a
**mutation score**: of the 120 fault-injecting cases (expected FAIL or UNKNOWN), the share each workflow did
**not** call PASS, overall and **per mutation operator**.

**Where M1 comes in.** Every case is made by `tools/generate_cases.py` applying functions from
`tools/mutations.py` to the new snapshot only. ADR 0008 adds a `mutations` field to `case.yaml`: the operator
name(s) the generator really applied, written by the generator and **never typed by hand**. M1 must:
- give each operator a **stable** name (a pattern-checked identifier, listed by M1 in Phase 4), so the
  per-operator scores mean the same thing in every run and in the golden files;
- make sure each generated case lists at least one name, and every name is in the operator list (the unit test
  ADR 0008 asks of M1);
- keep the operators honest: the old snapshot stays the clean baseline that satisfies all six rules, and an
  `incomplete_command` operator uses a command real IOS accepts but Batfish does not understand, never a typo.

**Why it matters.** The per-operator score shows *which kind of fault* plain Batfish lets through. For example,
if `batfish_only` gave its false PASSes mainly on "leave a device file out" cases, that would be direct evidence
for C1. That only works if the operator names are correct and stable. The `batfish_only` numbers are reported
as they come; nothing is tuned to make them larger or smaller.

### Viva questions on the enhancements

1. **Your root-cause part takes a line from Batfish. Why not just show Batfish's line text?**
   Batfish's text says *what* matched, not *where it is in the engineer's diff* or whether this change added it.
   Mapping to file, block and line number, with `added` / `removed` / `changed` / `unchanged`, turns it into
   something the engineer can act on in their own files.

2. **Why can the "responsible line" be labelled `unchanged`?**
   The line that decides the flow may be an old line that now matters because something above it was removed,
   for example `30 permit ... any eq 443` once the deny at line 10 is deleted. The block diff then shows the
   deleted line as `removed`, and the proposed fix is to restore it.

3. **How do you make sure your line numbers match Batfish's?**
   By the Phase 2 experiment required by PROJECT_SPEC section 6: compare a known warning's `parseWarning.Line`
   with the parser's 1-based numbering, which counts the RANCID header as line 1. The result goes into
   `docs/batfish_notes.md` before any code depends on it.

4. **What do you do if the same ACL line appears twice?**
   Report the line Batfish says matched and say that others may overlap. If the mapping is ambiguous, return
   "root cause not found" with the reason. Never claim more than Batfish shows.

5. **Why build the patched copy in a fresh `mkdtemp` folder rather than a fixed `tmp/patched` folder?**
   A fixed folder could hold files from an earlier run that would silently join the snapshot, and two runs could
   collide. A fresh folder is empty and unique, and is deleted in `finally`.

6. **How do you stop a crafted file name from writing outside the folder?**
   Every path is resolved and checked to be inside the temp folder before writing (threat model C45). The
   user's files are only opened for reading.

7. **Could the fix feature change a verdict?**
   No. The verdict is written first. A failure or timeout in this feature gives `not_verified` with the reason.
   The FAIL stays a FAIL, and the ranking features do not change (ADR 0006, threat model C46, C49).

8. **What is a mutation operator, and why must its name be stable?**
   A named kind of fault the generator injects into the new snapshot, such as adding a permit above a deny or
   leaving a device file out. The evaluation reports a mutation score per operator, so a name that changed
   between runs would split or merge rows and make results incomparable, including the golden files.

9. **Why does ADR 0008 count "did not answer PASS" as caught, instead of "answered exactly right"?**
   The dangerous error is a false PASS. A FAIL case answered UNKNOWN is still not a false PASS. ADR 0008 also
   reports a stricter score that counts only exact answers, so both views are visible.

10. **Is the baseline unfair, since `batfish_only` can never say UNKNOWN?**
    Partly by design, and the report must say so. That is why `any_warning` is shown as a third column: it is the
    fairer "cautious" baseline. No number is tuned in either direction.

11. **Why must `mutations` be written by the generator and never by hand?**
    So it always matches what the generator actually did. A hand-typed list could drift from the real change and
    spoil the per-operator scores.

12. **Why is the patched copy never masked, when evidence copies are?**
    Batfish must see the real file. A masked line can create a parse warning of its own, which could change C3 on
    the patched copy and make a good fix look "not verified" (C35).
