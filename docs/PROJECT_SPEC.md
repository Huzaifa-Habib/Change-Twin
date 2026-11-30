# ChangeTwin: project specification

This is the source of truth for what to build. It follows the proposal the panel accepted in November 2026.
If code and this file disagree, raise it. Do not silently pick one.

## 1. Problem
A proposed router change can get a "safe" Batfish result even though an input the checked rule depends on was
missing or not understood:
1. **A device file is missing.** Batfish cannot follow traffic past it. Its documentation names that outcome
   `INSUFFICIENT_INFO` ("some device configs are missing") and groups it with failure outcomes such as
   `DENIED_IN`. For a DENY rule this looks like PASS, and no parse warning appears.
2. **An expected link is missing** from the files. The effect is the same.
3. **A relevant command is not understood.** Batfish lists it in `parseWarning`, but separately from the
   reachability answer.

ChangeTwin checks, for each rule, that everything the rule depends on was present and understood before it
accepts Batfish's answer.

## 2. Lab networks
| Network | Devices | Routing | Purpose |
|---|---|---|---|
| T1 single-site office | 5: edge, core, dc, acc, mgmt | static only | clean demo of a missing next hop |
| T2 two-floor office | 7: edge, core1, core2, floor1, floor2, dc, mgmt | OSPF area 0 | two paths per rule |
| T3 head office + branch | 8: hq-edge, hq-core, hq-dc, hq-mgmt, wan-hq, wan-br, br-core, br-acc | OSPF per site, static over WAN | WAN dependency |

**Naming.** The file name is the hostname in lower case (`core.cfg` holds `hostname core`). Interfaces are
written in full (`GigabitEthernet0/1`). Each file starts with `!RANCID-CONTENT-TYPE: cisco`.

**Address plan.** X = 1, 2 or 3 for T1, T2, T3.
| Zone | Subnet | Key host |
|---|---|---|
| guest | 10.X.10.0/24 | gateway .1 |
| staff | 10.X.20.0/24 | gateway .1 |
| printer | 10.X.30.0/24 | gateway .1 |
| mgmt | 10.X.99.0/24 | gateway .1 |
| payroll | 10.X.200.0/24 | server 10.X.200.10 |
| dns | 10.X.201.0/24 | server 10.X.201.53 |
| router loopbacks | 10.X.250.N/32 | one per router (rule R6) |
| point-to-point links | 10.X.255.0/30, .4/30, … | |
| internet | ISP link 203.0.113.0/30 | test host 198.51.100.10 |

T1 layout: edge (guest Gi0/1, printer Gi0/3, ISP Gi0/4), core in the centre, dc (payroll Gi0/1, dns Gi0/2),
acc (staff Gi0/1) and mgmt (mgmt Gi0/1). Links: edge–core, core–dc, core–acc, core–mgmt. On edge, ACL
`GUEST_IN` is applied inbound on the guest interface and `PRINTER_IN` inbound on the printer interface.

T2 layout: edge (ISP), core1, core2, floor1 (guest, printer), floor2 (staff), dc (payroll, dns), mgmt (mgmt).
Links: edge–core1, edge–core2, core1–core2, floor1–core1, floor1–core2, floor2–core1, floor2–core2, dc–core1,
dc–core2, mgmt–core1. All in OSPF area 0; edge originates the default route. `GUEST_IN` and `PRINTER_IN` sit on
floor1's guest and printer interfaces. Every rule has two paths, so dependency sets must include both cores.

T3 layout: the head office has hq-edge (ISP), hq-core, hq-dc (payroll, dns), hq-mgmt (mgmt) and wan-hq. The branch has
wan-br, br-core and br-acc (guest, staff, printer). Links: hq-edge–hq-core, hq-core–hq-dc, hq-core–hq-mgmt,
hq-core–wan-hq, wan-hq–wan-br (WAN /30), wan-br–br-core, br-core–br-acc. OSPF runs separately at each site. Static
routes cross the WAN: wan-hq has routes to the branch subnets, and wan-br has a default route to wan-hq. Each WAN router
redistributes its static routes into its site's OSPF. Branch guest internet traffic leaves through hq-edge.
`GUEST_IN` and `PRINTER_IN` sit on br-acc. Rules R1, R3 and R4 cross the WAN.

Interface numbering is the author's choice but must be identical in configs and `inventory.json`.

Each network lives in `networks/T1/`, `networks/T2/` and `networks/T3/`, with `configs/<hostname>.cfg`,
`inventory.json` and `rules.yaml` in each folder.

## 3. Rules (the same ids in every network; only the addresses change)
| Id | Source → destination | Service | Must be | Priority | Protected |
|---|---|---|---|---|---|
| R1 | guest → payroll server | https | DENY | 3 | yes |
| R2 | guest → internet test host | http, https | ALLOW | 1 | no |
| R3 | staff → dns server | dns | ALLOW | 3 | yes |
| R4 | staff → payroll server | https | ALLOW | 2 | yes |
| R5 | printer → staff subnet | all traffic | DENY | 2 | no |
| R6 | mgmt → every router loopback | ssh | ALLOW | 3 | yes |

## 4. Data formats (validated by Pydantic models in `changetwin/schema.py`; JSON Schema exported to `docs/schemas/`)
**inventory_{old,new}.json**
```json
{"topology": "T1",
 "devices": ["edge", "core", "dc", "acc", "mgmt"],
 "links": [{"a": "edge", "a_if": "GigabitEthernet0/0", "b": "core", "b_if": "GigabitEthernet0/0"}],
 "zones": [{"name": "guest", "cidr": "10.1.10.0/24", "device": "edge", "interface": "GigabitEthernet0/1"}]}
```
Validation: link and zone devices exist, no interface is used twice, CIDRs are valid, zone names are unique.
In incomplete-input cases the inventory still lists the missing device, because the engineer knows it exists.

**rules.yaml**
```yaml
topology: T1
rules:
  - {id: R1, name: Guest to Payroll, src: guest, dst: payroll, dst_ips: [10.1.200.10],
     apps: [https], expect: DENY, priority: 3, protected: true}
  - {id: R6, name: Management to routers, src: mgmt, dst_devices: [edge, core, dc, acc, mgmt],
     dst_ips: [10.1.250.1, 10.1.250.2, 10.1.250.3, 10.1.250.4, 10.1.250.5],
     apps: [ssh], expect: ALLOW, priority: 3, protected: true}
```
Each rule has exactly one of `dst` (a zone) or `dst_devices`. `apps: []` means all traffic.

**case.yaml**
```yaml
id: T1-INC-DEV-01
topology: T1
category: incomplete_device    # acl_violation | route_violation | incomplete_device | incomplete_link |
                               # incomplete_command | safe | safe_unrelated_warning
change_type: ACL               # ACL | ROUTE
target_rule: R1
expected: UNKNOWN              # written BEFORE running
description: Permit Guest to Payroll in GUEST_IN; core.cfg left out
```
**Case folder:** `old/configs/*.cfg`, `new/configs/*.cfg`, `inventory_old.json`, `inventory_new.json`,
`rules.yaml`, `case.yaml`.

**result.json** (one file per case per workflow)
```json
{"case_id": "T1-INC-DEV-01", "workflow": "changetwin", "git_commit": "a1b2c3d",
 "created_at": "2027-04-12T10:20:00Z",
 "tool_versions": {"batfish_image": "sha256:…", "pybatfish": "…"},
 "rules": [{"rule": "R1", "name": "Guest to Payroll", "expect": "DENY", "verdict": "UNKNOWN",
   "reason": "C1: device file missing or unreadable (new): core",
   "checks": {"C1": "fail", "C2": "skipped", "C3": "skipped"},
   "missing_devices": ["core"], "missing_links": [],
   "related_warnings": [], "unrelated_warnings": [],
   "batfish": {"old_ok": false, "new_ok": false, "dispositions": ["DENIED_IN", "INSUFFICIENT_INFO"],
               "diff_flows": 0, "diff_zones": 0, "trace_hops": 0},
   "priority": null}]}
```
Warning item: `{file, line, text, block, device}`. The values above illustrate the format only.

## 5. Modules
| Module | Package files | Owner |
|---|---|---|
| M1 Input & Inventory | `ios_blocks.py`, `inventory.py`, `dependency.py`, `secrets.py` | Owais |
| M2 Batfish Verification | `batfish_client.py` | Hasan |
| M3 Coverage Gate | `gate.py`, `verdict.py`, `pipeline.py`, `cli.py` | Hasan |
| M4 Failure Ranking | `features.py`, `ranking.py`, `ml/` | Jahanzaib |
| M5 Report & Integration | `schema.py`, `api/`, `web/`, Docker, CI | Huzaifa |

## 6. Decision logic
**Config blocks (M1).** A block starts at a line with no leading space and owns the indented lines under it.
`!` and blank lines end a block. Numbered `access-list N` lines form one block. Line numbers are 1-based;
confirm they match Batfish's `parseWarning.Line` and record the result in `docs/batfish_notes.md`.

**Dependency set (M1).** Build a NetworkX graph from the inventory. Collect every device and link on any simple
path from the source zone's device to the destination device(s), the interfaces on those links plus the source
and destination zone interfaces, the ACL blocks applied on those interfaces, and every routing block
(`router …`, `ip route …`) on the path devices.

**Batfish facts (M2), for both snapshots.** These are the confirmed output columns:
- `fileParseStatus`: File_Name, Status, File_Format, Nodes
- `initIssues`: Nodes, Source_Lines, Type, Details, Line_Text, Parser_Context
- `parseWarning`: Filename, Line, Text, Parser_Context, Comment
- `layer3Edges`: Interface, IPs, Remote_Interface, Remote_IPs
- `undefinedReferences`: confirm its columns with `.frame().columns`
- `reachability`: Flow, Traces, TraceCount. Run it with actions `SUCCESS` and with `FAILURE`, and record every trace disposition.
- `differentialReachability` between old and new: the number of changed flows, and the number of zones those flows touch.

**Coverage gate (M3).** Applied to both snapshots, in this order:
- **C1 Device:** every dependency device has a file whose status is not FAILED, and no traced flow of the
  rule ends in `INSUFFICIENT_INFO`. Otherwise UNKNOWN.
- **C2 Link:** every dependency link appears in `layer3Edges`. Otherwise UNKNOWN.
- **C3 Warning:** no `parseWarning`, `initIssues` or `undefinedReferences` entry falls inside a dependency
  block. A warning that cannot be mapped to a block counts as related. Otherwise UNKNOWN.
- **C4:** warnings outside the dependency set are listed as unrelated and never change the verdict.

**Batfish verdict.** "ok" means the rule's traffic got through: any destination for DENY, every destination for ALLOW.
- DENY rule: FAIL if `new_ok and not old_ok`, otherwise PASS.
- ALLOW rule: FAIL if `old_ok and not new_ok`, otherwise PASS.

The old snapshot of every case must satisfy all six rules. A validator enforces this.

**Three workflows**
| Workflow | Logic |
|---|---|
| `batfish_only` (B1) | accept the Batfish verdict as it is |
| `any_warning` (B2) | UNKNOWN if any warning exists anywhere, or any file is not PASSED; otherwise the Batfish verdict |
| `changetwin` | gate C1–C4, then the Batfish verdict |

## 7. Dataset (150 cases, 50 per network)
| Category | Total | Expected |
|---|---|---|
| acl_violation | 45 | FAIL |
| route_violation | 45 | FAIL |
| incomplete_device / incomplete_link / incomplete_command | 10 / 10 / 10 | UNKNOWN |
| safe / safe_unrelated_warning | 20 / 10 | PASS |

Case ids: `T1-ACL-01`, `T2-RTE-03`, `T3-INC-DEV-02`, `T1-INC-LNK-01`, `T2-INC-CMD-04`, `T3-SAFE-05`,
`T1-SAFE-UW-02`. Cases are generated from spec files in `cases/spec/*.yaml` by `tools/generate_cases.py`
using `tools/mutations.py`, and every mutation changes only the new snapshot. If too few relevant unsupported
commands exist for `incomplete_command`, move the remainder to device and link cases and record the change in an ADR.

**Demo cases** (`cases/demo/case1`–`case5`, network T1, target rule R1):
1. A permit line from guest to payroll at the top of `GUEST_IN`, with `core.cfg` removed. Expected UNKNOWN (C1).
2. The same permit, with core's interface towards dc removed. Expected UNKNOWN (C2).
3. The same permit, written with a command real IOS accepts but Batfish flags. Expected UNKNOWN (C3). This must
   be found by experiment. Never use a typo, because a real router would reject a typo too.
4. A second relevant unsupported command, or else an ACL applied but never defined. Expected UNKNOWN (C3).
5. A safe change, plus an unrecognised line in `PRINTER_IN`. Expected PASS for R1 (C4 unrelated), and B2 gives UNKNOWN.

## 8. Machine learning (M4)
- Labels: two members label the 90 FAIL cases High/Medium/Low independently, using `ml/rubric.md`, and a
  decider resolves disagreements. Target Cohen's kappa ≥ 0.60.
- Eight features: rule_priority, protected_hit, affected_flows (diff_flows), affected_subnets (diff_zones),
  change_acl, trace_length, coverage_ratio (non-UNKNOWN rules ÷ 6), unknown_rules.
- Model: `RandomForestClassifier(n_estimators=100, max_depth=4, random_state=42)`.
- Evaluation: train on two topologies and test on the third, three times. Metric: macro-F1.
- Baseline: score = rule_priority × affected_flows, with High/Medium/Low cut-offs fitted on training data only.
- Deployment: retrain on all 90, save `ml/model.joblib` plus its SHA-256. At run time the model only adds a
  priority to FAIL results. It never changes a verdict and never trains.

## 9. Targets (Objective 4, due 15 Jun 2027)
- ChangeTwin: 0 false PASS on the 30 incomplete-input cases.
- At least 86 of 90 violations reported FAIL.
- At least 27 of 30 safe changes reported PASS, including at least 9 of the 10 with an unrelated warning.
- Random Forest macro-F1 at least 0.10 above the baseline on held-out topologies.

Report every missed target honestly. All numbers must be reproducible from `results/` with `nox -s evaluate`.

## 10. Production (v1.0)
A local release: `docker compose up` on a clean machine opens the web app at `http://127.0.0.1:5173`.
`nox -s generate run_all train evaluate` recreates every result. CI is green, versions are pinned, and the user
manual is complete. Real devices are never touched.
