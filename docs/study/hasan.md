# Study guide: Hasan (M2 Batfish + M3 Coverage Gate)

**For:** Hasan (2023F-BCNS-016) · **Written:** 1 Dec 2026, during Phase 0 · **State of the code:** `main` at
PR #16 (`bba1347`). Section (i), on the enhancements of ADRs 0006 to 0009, was added on 1 Dec 2026 at `0d57459`.
Prompt 8 packs for your merged PRs are in `docs/study/prompt8/` (`PR-10.md`, `PR-22.md`).

This guide helps you learn your own module well enough to explain it in the viva without notes. It describes
what is merged today and what the plan says comes later. Every statement about how Batfish behaves comes from
`docs/batfish_notes.md` (our own runs, with the image digest and pybatfish version) or from
`docs/PROJECT_SPEC.md`. When something has not been checked by a run yet, the guide says so.

It does not replace Prompt 8. After you study a merged PR, run Prompt 8 (`PROMPTS.md`) on it and write your own
row in `docs/learning/hasan.md`. Only you fill in that file.

**Labels used in this guide**
- **[merged]**: the code or decision is on `main` now.
- **[planned, Phase N]**: described in PROJECT_SPEC or PHASES, not written yet.
- **[not yet verified]**: the spec states it, but no ChangeTwin run has checked it yet. It must be checked and
  recorded in `docs/batfish_notes.md` before code relies on it.

---

## (a) Your role and responsibilities

You own two modules:

- **M2 Batfish Verification.** Everything that talks to Batfish: the local Batfish container, the smoke test,
  the notes on Batfish behaviour, and later `changetwin/batfish_client.py`, which asks Batfish questions about
  the old and new snapshots and turns the answers into plain facts.
- **M3 Coverage Gate.** The part that decides the answer: `verdict.py` (the plain Batfish verdict), `gate.py`
  (checks C1 to C4), `pipeline.py` (the three workflows), and `cli.py` (the command line).

Files you own now or will own:

| File | State |
|---|---|
| `docker-compose.yml` (the Batfish service) | [merged] PR #10 |
| `tools/batfish_smoke.py` and its tests | [merged] PR #10 |
| `docs/batfish_notes.md` | [merged] PR #10, grows every phase |
| `tools/evidence.py`, `evidence/demo/` | [planned, Phase 1] |
| `changetwin/batfish_client.py`, `verdict.py`, `gate.py`, `pipeline.py`, `cli.py` | [planned, Phase 2] |
| `cases/pilot/*`, `cases/pilot/LOG.md` (with Owais) | [planned, Phase 3] |
| `tools/generate_cases.py`, `tools/validate_cases.py`, `tools/run_all.py` (with Owais) | [planned, Phase 4] |
| Golden files for demo and pilot cases (only through `nox -s update-golden` with approval) | [planned, Phases 2–3] |

Your responsibilities beyond code:

1. **Batfish honesty.** No Batfish output is ever invented or edited. Any claim about Batfish behaviour is backed
   by a run or the official docs and written in `docs/batfish_notes.md` with the image digest and pybatfish
   version.
2. **The worst outcome is a wrong PASS.** The gate exists to stop that. When an input is missing or not
   understood, the answer must be UNKNOWN.
3. **Version pairing.** The Batfish image digest and the pybatfish pin change together, in one PR, with the
   smoke test and `nox -s integration` re-run.
4. **Human-only work.** You may draft expected verdicts for cases, but only a team member confirms them
   (`expected_confirmed_by`). Expected verdicts are written before a case is run.
5. **Knowledge check.** After each merged PR in your area, study it (Prompt 8) and confirm in your own words in
   `docs/learning/hasan.md`. The phase does not close until this is done.

---

## (b) The project in one page

**Problem.** Before an engineer pushes a change to a Cisco IOS router (for example a new ACL line or a new static
route), they want to know: does this change break any of our network rules? Batfish can answer this without
touching real devices. It reads config files, builds a model of the network, and simulates where packets go.

The danger is that Batfish can give an answer that **looks safe but is not trustworthy**, because an input the
rule depends on was missing or not understood (PROJECT_SPEC section 1):

1. **A device file is missing.** Batfish cannot follow traffic past that device. The docs call the result
   `INSUFFICIENT_INFO` and group it with failure outcomes such as `DENIED_IN`. For a rule that must DENY,
   "traffic did not get through" looks exactly like a PASS.
2. **An expected link is missing** from the files. Same effect.
3. **A relevant command is not understood.** Batfish reports it in `parseWarning`, but separately from the
   reachability answer, so it is easy to miss.

**What ChangeTwin does.** For each of six named rules (R1–R6: guest must not reach payroll, staff must reach DNS,
management must reach every router by SSH, and so on), it answers **PASS, FAIL or UNKNOWN with the reason**. It
uses Batfish for the analysis and a **coverage gate** that refuses to say PASS when something the rule depends
on is missing or not understood. A small Random Forest then ranks confirmed FAILs as High, Medium or Low.

**Scope.** Three fictional lab networks (T1 with 5 devices, static routes; T2 with 7 devices, OSPF; T3 with 8
devices, two OSPF sites joined by static WAN routes). ACL and routing changes only. 150 scripted test cases. A
local tool: FastAPI back end, React front end, Batfish in Docker, all on `127.0.0.1`. No real devices, no
emulators, no other vendors, no NAT, VPN or Wi-Fi, no automatic deployment, no cloud.

**The team.**

| Module | Owner | Job |
|---|---|---|
| M1 Input & Inventory | Owais | split configs into blocks, read inventory, build the dependency set for each rule |
| M2 Batfish + M3 Gate | Hasan | ask Batfish, apply the gate, decide the verdict |
| M4 Ranking + Evaluation | Jahanzaib | features, Random Forest, evaluation |
| M5 Report & Integration | Huzaifa (lead) | formats, API, web app, CI, release |

**Targets (Objective 4, June 2027).** Zero false PASS on the 30 incomplete-input cases; at least 86 of 90
violations reported FAIL; at least 27 of 30 safe changes reported PASS (including 9 of the 10 with an unrelated
warning); Random Forest macro-F1 at least 0.10 above the baseline on held-out networks.

**Phases.** 0 Setup (now) · 1 Lab networks and proof · 2 Core engine · 3 Product and pilot · 4 150 cases and
ML · 5 Evaluation · 6 Report and defence.

---

## (c) How M2 and M3 work, and will work

### c.1 What Batfish is

Batfish is an open-source network configuration analysis tool. It does not log in to routers and it does not
run router software. It **reads config text**, builds a vendor-independent model of every device (interfaces,
addresses, ACLs, static routes, OSPF and so on), computes the routing tables the network would converge to, and
then answers questions about that model, such as "where does a packet from this subnet to that host go, and
does it get through?".

Key idea for the viva: **Batfish's answers are about its model of the configs, not about real routers.** If a
config line is not understood, the model is missing that piece, and Batfish tells us so through parse
statuses and warnings. ChangeTwin's job is to read those signals instead of ignoring them.

How it runs for us: Batfish is a Java service in a Docker container (`batfish/allinone`). Our Python code talks
to it over HTTP with the **pybatfish** client library, port 9996 only (see section d).

### c.2 How Batfish turns configs into a model

1. **Snapshot upload.** pybatfish sends a folder that has a `configs/` subfolder. Each file is one device.
   [merged: the smoke test does this with `Session.init_snapshot`.]
2. **Parsing.** Each file is parsed with the vendor grammar (our files start with `!RANCID-CONTENT-TYPE: cisco`
   so the format is clear). Our run shows the format detected as `CISCO_IOS`.
3. **Per-file status.** `fileParseStatus` reports one row per file. Seen in our runs: `PASSED` (every line
   understood) and `PARTIALLY_UNRECOGNIZED` (some lines not understood). The smoke tool also treats `FAILED`,
   `EMPTY` and `UNKNOWN` (and any other value) as not passed; those three values come from our code's list,
   and we have not yet produced them in a run.
4. **Model building and data plane.** Batfish converts the parsed config into its model, then computes routes.
   Problems in this stage appear in `initIssues`.
5. **Questions.** We then ask questions such as `reachability` and `traceroute` against the model.

Real result we recorded (30 Nov 2026): adding one made-up interface line
` ip ospf this-is-not-a-real-command 42` to the fixture changed the file status from `PASSED` to
`PARTIALLY_UNRECOGNIZED`, **not** `FAILED`. One bad line does not fail the whole file. This matters for the
gate design: C1 treats only `FAILED` as a missing device, and C3 handles unrecognised lines.

### c.3 Snapshots: old and new

A **snapshot** is one complete set of configs at one moment. Every case has two:

- **old**: the network before the change. By design, the old snapshot of every case satisfies all six rules,
  and a validator will enforce this [planned, Phase 4: `validate_cases.py`].
- **new**: the network after the proposed change. Every mutation changes only the new snapshot.

Case folder layout (PROJECT_SPEC section 4): `old/configs/*.cfg`, `new/configs/*.cfg`, `inventory_old.json`,
`inventory_new.json`, `rules.yaml`, `case.yaml`.

Batfish can hold both snapshots in one network and compare them. Our issue #6 experiment did exactly this with
`differentialReachability` (section d.6).

### c.4 The Batfish questions we use

| Question | What it tells us | State |
|---|---|---|
| `fileParseStatus` | one row per file: File_Name, Status, File_Format, Nodes | [merged] columns confirmed by our run |
| `initIssues` | problems found while building the model (spec columns: Nodes, Source_Lines, Type, Details, Line_Text, Parser_Context) | [planned, Phase 2] columns [not yet verified] by a ChangeTwin run |
| `parseWarning` | lines not understood (spec columns: Filename, Line, Text, Parser_Context, Comment) | [planned, Phase 2]; line numbering vs M1's blocks [not yet verified] |
| `layer3Edges` | which layer 3 links Batfish found (Interface, IPs, Remote_Interface, Remote_IPs) | [planned, Phase 1–2] |
| `undefinedReferences` | names used but never defined, for example an ACL applied but not written | [planned]; spec says confirm its columns with `.frame().columns` |
| `reachability` | for a set of packets, which ones get through (`SUCCESS`) or fail (`FAILURE`): Flow, Traces, TraceCount | [merged in notes] run in the issue #6 experiment |
| `traceroute` | the path of one flow, hop by hop, with every step | [merged in notes] run in the issue #6 experiment |
| `differentialReachability` | flows whose outcome differs between two snapshots | [merged in notes] run in the issue #6 experiment |

**What a trace looks like (real output from our experiment).** A trace is a disposition (the final outcome)
plus a list of hops, one hop per device, and each hop is a list of steps:

```
DELIVERED_TO_SUBNET
1. node: r1
  RECEIVED(GigabitEthernet0/2)
  FORWARDED(Forwarded out interface: GigabitEthernet0/0 with resolved next-hop IP: 198.51.100.2, Routes: [static (Network: 203.0.113.0/24, Next Hop: ip 198.51.100.2)])
  TRANSMITTED(GigabitEthernet0/0)
2. node: r2a
  ...
3. node: r3
  RECEIVED(GigabitEthernet0/0)
  FORWARDED(Forwarded out interface: GigabitEthernet0/2, Routes: [connected (Network: 203.0.113.0/24, Next Hop: interface GigabitEthernet0/2)])
  PERMITTED(SERVER_OUT (EGRESS_FILTER))
  TRANSMITTED(GigabitEthernet0/2)
  DELIVERED_TO_SUBNET(Output Interface: GigabitEthernet0/2, Resolved Next Hop IP: 203.0.113.10)
```

(The `...` marks hop 2 shortened here; the full text is in `docs/batfish_notes.md`.)

Dispositions seen in our own runs so far: `DELIVERED_TO_SUBNET`, `DENIED_OUT` (dropped by an outbound ACL),
`DENIED_IN` (dropped by an inbound ACL). `INSUFFICIENT_INFO` is named in the spec from the Batfish docs; we have
**not yet produced it in a run** [not yet verified]. Demo case 1 in Phase 1 (a device file removed) is where we
expect to see it, and the real result will be recorded.

How a rule becomes a query [planned, Phase 2; the exact form is not decided]: in the issue #6 experiment, the
start location was `@enter(r1[GigabitEthernet0/2])` (packets entering the source zone's interface) and the
headers were source 192.0.2.10, destination 203.0.113.10, TCP, destination port 443. `batfish_client.py` will
build the same kind of query from `rules.yaml` (source zone interface from the inventory, `dst_ips`, `apps`)
and run `reachability` twice per snapshot, with actions `SUCCESS` and `FAILURE`, recording every disposition.

### c.5 The verdict logic [planned, Phase 2: `verdict.py`]

First define **ok** for one snapshot: "the rule's traffic got through".

- For a **DENY** rule, ok means traffic reached **any** destination (one leak is enough).
- For an **ALLOW** rule, ok means traffic reached **every** destination (R6 has one loopback per router, and
  all must be reachable).

Then compare old and new:

| Rule | FAIL when | otherwise |
|---|---|---|
| DENY | `new_ok and not old_ok` (the change opened forbidden traffic) | PASS |
| ALLOW | `old_ok and not new_ok` (the change broke required traffic) | PASS |

Because every old snapshot satisfies all rules, for a DENY rule `old_ok` is False and for an ALLOW rule
`old_ok` is True, so in practice the verdict is decided by `new_ok`.

This verdict alone is what Batfish "says". Its weakness: for a DENY rule, `new_ok = False` can mean "the ACL
blocked it" **or** "Batfish could not follow the packet because a device file is missing". Both are "not ok",
so both give PASS. That is the false PASS the gate is there to stop.

### c.6 The coverage gate C1–C4 [planned, Phase 2: `gate.py`]

The gate runs **before** the Batfish verdict is accepted, on **both** snapshots, in this order. It uses the
**dependency set** from M1: every device and link on any simple path from the source zone's device to the
destination device(s), the interfaces on those links plus the zone interfaces, the ACL blocks applied on those
interfaces, and the routing blocks (`router ...`, `ip route ...`) on the path devices.

| Check | Passes when | If not |
|---|---|---|
| **C1 Device** | every dependency device has a file whose status is not `FAILED`, **and** no traced flow of the rule ends in `INSUFFICIENT_INFO` | UNKNOWN, reason names the device(s) |
| **C2 Link** | every dependency link appears in `layer3Edges` | UNKNOWN, reason names the link(s) |
| **C3 Warning** | no `parseWarning`, `initIssues` or `undefinedReferences` entry falls inside a dependency block; **a warning that cannot be placed in a block counts as related** | UNKNOWN, reason lists the warnings |
| **C4 Unrelated** | warnings outside the dependency set are listed as "unrelated" | never changes the verdict |

If C1–C3 all pass, the Batfish verdict (PASS or FAIL) is accepted. The `result.json` example shows how a
stopped check looks: `"checks": {"C1": "fail", "C2": "skipped", "C3": "skipped"}`, with
`"reason": "C1: device file missing or unreadable (new): core"`.

**Why refuse PASS when an input is missing or not understood?** Because a PASS is a promise: "this change does
not break the rule". If the model is missing a device, a link, or a relevant command, Batfish answered a
question about a **different network** from the real one. Its "not delivered" might be because of the change,
or because the model simply stops at the gap. We cannot tell which, so the honest answer is UNKNOWN with the
reason, and the engineer fixes the input. A wrong PASS lets a bad change reach production; an UNKNOWN costs a
few minutes of checking. That asymmetry is the core design argument.

**Why C3 counts an unplaceable warning as related.** If we cannot map a warning to a block, we cannot prove it
is outside the dependency set. Treating it as unrelated would be guessing in the unsafe direction. Counting it
as related may give an extra UNKNOWN, which is safe.

**Why C4 exists.** A gate that says UNKNOWN for any warning anywhere would be useless in practice, because real
configs often have harmless unsupported lines. C4 is what lets ChangeTwin still say PASS when the only warning is
in, say, `PRINTER_IN` and the rule is R1 (demo case 5). This is what separates ChangeTwin from the `any_warning`
workflow.

**Why both snapshots.** The verdict compares old with new. If the old snapshot is incomplete, `old_ok` is not
trustworthy either, so the comparison is not trustworthy.

### c.7 The three workflows [planned, Phase 2: `pipeline.py`]

These exist so the evaluation can show what the gate adds.

| Workflow | Logic |
|---|---|
| `batfish_only` (B1) | accept the Batfish verdict as it is |
| `any_warning` (B2) | UNKNOWN if any warning exists anywhere, or any file is not PASSED; otherwise the Batfish verdict |
| `changetwin` | gate C1–C4, then the Batfish verdict |

How the five demo cases are meant to separate them (PROJECT_SPEC section 7; real results come in Phase 1–2):

| Demo case | What it is | Expected (ChangeTwin) |
|---|---|---|
| 1 | permit guest→payroll at the top of `GUEST_IN`, `core.cfg` removed | UNKNOWN (C1) |
| 2 | same permit, core's interface towards dc removed | UNKNOWN (C2) |
| 3 | same permit, written with a command real IOS accepts but Batfish flags (found by experiment, never a typo) | UNKNOWN (C3) |
| 4 | a second relevant unsupported command, or an ACL applied but never defined | UNKNOWN (C3) |
| 5 | a safe change plus an unrecognised line in `PRINTER_IN` | PASS for R1 (C4); B2 gives UNKNOWN |

The point of case 1: B1 trusts "not delivered" and says PASS, which is wrong. The spec says no parse warning
appears for a missing device, so B2 may also have nothing to react to [not yet verified; Phase 1 evidence will
show]. Only C1, which compares the inventory's device list with the files, catches it. Case 5 shows the other
side: B2 is too strict.

### c.8 How M2 and M3 connect to the other modules

```
 M1 (Owais)                     M2 (Hasan)                     M3 (Hasan)
 inventory, rules.yaml  ───┐    batfish_client.py              gate.py  C1 C2 C3 C4
 ios_blocks (blocks,       ├──> fileParseStatus, initIssues,──> verdict.py (old_ok/new_ok)
   line numbers)           │    parseWarning, layer3Edges,      pipeline.py (3 workflows)
 dependency set per rule ──┘    undefinedReferences,            cli.py
                                reachability, diffReach                  │
                                                                         v
                                                       result.json (schema by M5)
                                                         │                 │
                                                         v                 v
                                       M4 (Jahanzaib): features,   M5 (Huzaifa): API,
                                       ranking of FAILs only       web report, CI
```

- **From M1** you take the dependency set (devices, links, blocks) and the block boundaries with line numbers.
  C3 depends on M1's line numbers matching Batfish's `parseWarning.Line` [not yet verified; to be recorded in
  `batfish_notes.md`].
- **To M4** you give the `batfish` facts in `result.json`: `diff_flows`, `diff_zones`, `trace_hops`, plus the
  verdicts used for `coverage_ratio` and `unknown_rules`. The model only adds a priority to FAIL results and never
  changes a verdict.
- **To M5** you give `result.json` in the format defined by `changetwin/schema.py` (M5's file). The API calls your
  pipeline; the web app shows your reasons and warnings as plain text.
- **If you need a change in another member's file**, you describe it and it becomes a GitHub issue for the owner.
  You never edit their files. Example: the issue #6 decision needs `ml/features.md` (M4) updated by Jahanzaib.

---

## (d) PR #10, line by line

PR #10, "[Hasan · M2/M3] feat(m2): pinned local Batfish with smoke test", merged as `098854d`. Phase 0 task 7.
It added `docker-compose.yml`, `tools/batfish_smoke.py`, 15 unit tests, 2 integration tests, a one-router
fixture, `docs/batfish_notes.md`, and small edits to `pyproject.toml`, `uv.lock` and `noxfile.py`. It closed
issue #6.

### d.1 `docker-compose.yml`

One service, `batfish`. Setting by setting:

**`image: batfish/allinone@sha256:54cb0ed9...8e5c`**
- A tag like `latest` can be moved to a different image at any time. A digest is the hash of the content, so it
  always names exactly the same bytes. This is threat model control C22.
- The digest is the multi-architecture **index** digest from `docker buildx imagetools inspect`. Docker picks the
  right platform image from it (the linux/amd64 manifest is `sha256:a8abaa30...d58f`).
- It runs Batfish `2026.08.27.3685`, checked with `GET /v2/version`, which returned
  `{"Batfish":"2026.08.27.3685","api_version":"0.0.0"}`.
- It is paired with pybatfish `2026.9.17.3748`. The docs give no compatibility table, only "upgrade Batfish and
  Pybatfish together", so we took the newest of each on the same day and proved the pair by running it.

**`entrypoint:` (the java line)**
- The image's entrypoint is `./wrapper.sh` and its command is empty. `wrapper.sh` starts Batfish **and** a
  Jupyter notebook server on `0.0.0.0:8888`, and exits if either stops.
- We do not need Jupyter, and it listens on all interfaces inside the container, so we replace the entrypoint
  with the same java line `wrapper.sh` uses.
- Why `entrypoint` and not `command`: a first attempt used `command:`. `docker compose ps` showed
  `"./wrapper.sh java -..."`, and Jupyter was still running, because a command is only passed to the
  entrypoint as arguments. Only replacing the entrypoint removes `wrapper.sh`.
- The flags, as copied from `wrapper.sh`:
  - `-XX:-UseCompressedOops` (a JVM memory setting, kept as the image uses it);
  - `-XX:+UseContainerSupport` (the JVM reads the container's memory limit);
  - `-XX:MaxRAMPercentage=80` (heap up to 80% of that memory; measured `MaxHeapSize = 3242196992`, about
    3.0 GiB, in a 3.77 GiB Docker VM);
  - `-Dlog4j.configurationFile=log4j2.yaml`, `-cp allinone-bundle.jar org.batfish.allinone.Main`;
  - `-runclient false` (service only, no interactive client);
  - `-loglevel warn`;
  - `-coordinatorargs "-templatedirs questions -containerslocation /data/containers"`: one argument string
    telling the coordinator where the question templates are and to store networks under `/data/containers`.
- Checked: inside the container PID 1 is `java ...`, running as `uid 1000 gid 1000`, and the smoke test passed.

**`ports: - "127.0.0.1:9996:9996"`**
- pybatfish talks only to port 9996 (`Session(port=None)` falls back to `SVC_CFG_WORK_V2_PORT = 9996`). The old
  `port_v1` (9997) is accepted but not used. 8888 was Jupyter. So we publish one port.
- The `127.0.0.1` part means only programs on this machine can connect. Without it, Docker publishes on all
  interfaces and anyone on the same Wi-Fi could send configs to Batfish. Threat model control C20.
- Checked: `docker compose port batfish 9996` gives `127.0.0.1:9996`; `netstat` shows
  `TCP 127.0.0.1:9996 0.0.0.0:0 LISTENING` and nothing on 8888 or 9997.

**`user: "1000:1000"`**
- The image runs as root by default (`Config.User` is empty). uid/gid 1000 is the image's existing `ubuntu`
  user. Running as non-root limits damage if the process is compromised. Control C23.
- Checked: healthy after about 20 s, smoke `configs/r1.cfg PASSED`, exit 0.

**`read_only: true` plus `tmpfs`**
- `read_only` makes the container's root filesystem read-only, so a compromised process cannot change its own
  programs. Control C25.
- Batfish must write somewhere: it stores networks and snapshots under `/data` (`HOME=/data`). With
  `read_only` and **no** tmpfs the container still looked healthy (the old healthcheck only called
  `/v2/version`), but every snapshot upload failed with HTTP 500:
  `java.io.UncheckedIOException: java.io.IOException: Unable to create directory '/data/containers/ids/...'`.
  The smoke tool exited 3.
- The fix is two in-memory filesystems: `/data` (owned by uid 1000, mode 0700, 1 GiB) and `/tmp` (mode 1777,
  256 MiB). The mode 0700 means only the Batfish user can read stored configs.
- Consequence: snapshots are lost on `docker compose down`. That is intended, because every ChangeTwin run
  uploads its own snapshots. The 1 GiB limit must be re-checked with T3 (8 devices, two snapshots) in Phase 1.

**`security_opt: - no-new-privileges:true`**
- Stops any process in the container from gaining more privileges, for example through a setuid program.
  Control C24. Tested: works.

**`cap_drop: - ALL`**
- Linux capabilities are pieces of root power (bind low ports, change file owners, and so on). Batfish needs
  none of them, so all are dropped. Tested: healthy, smoke PASSED.

**`restart: "no"`**
- The service is started by hand for integration runs. It does not restart on its own.

**`healthcheck:`**
- The image has `python3` but no `curl` or `wget`, so the check is a short Python script. It passes only if:
  1. `GET http://127.0.0.1:9996/v2/version` returns HTTP 200 with a non-empty `Batfish` value (the same endpoint
     pybatfish calls in `get_component_versions()`), and
  2. a temporary file can be created in `/data`.
- Why part 2: the read-only experiment showed that the API can answer while storage is broken. Checked: the
  storage probe alone, with a read-only `/data`, fails with `OSError: [Errno 30] Read-only file system` and
  exit code 1. With the final file, `docker compose ps` shows `Up 15 seconds (healthy)`.
- Timing: every 10 s, 8 s timeout, 6 retries, 60 s start period (Java startup is slow). Control C26.
- Note: the `>-` YAML block folds the lines into one line; the `;` separators keep it valid Python.

**What is not set, and why:** no `mem_limit` (measured 418.6 MiB after the smoke test and 886.4 MiB after the
issue #6 experiments; the docs give no figure, so plan for at least 2 GiB free and re-measure with T3).

### d.2 `tools/batfish_smoke.py`, function by function

Purpose: send one snapshot folder to Batfish, ask `fileParseStatus`, print the table, and exit non-zero unless
every file is `PASSED`. It never edits or filters what Batfish returns.

Design: a **pure part** (no Batfish, no pybatfish, unit-tested) and an **I/O edge** (`fetch_parse_status`) that
imports pybatfish only when called. pybatfish is in the `integration` dependency group, so `nox -s tests` does
not install it and the unit tests run without it.

**Constants.** `DEFAULT_HOST = "127.0.0.1"`, `DEFAULT_PORT = 9996`, `PASSED`, the column names `File_Name` and
`Status`, `NETWORK_NAME = "changetwin-smoke"`, `SNAPSHOT_NAME = "smoke"`, `REPO_ROOT` (the folder above
`tools/`), and the four exit codes.

**`SnapshotPathError(ChangeTwinError)`.** A custom exception, derived from the project's base error in
`changetwin/errors.py`, as CLAUDE.md requires.

**`ParseJudgement` (frozen dataclass).** `ok: bool` and `reasons: tuple[str, ...]`. Frozen so it cannot be changed
after it is made; a tuple so it is immutable too.

**`validate_snapshot_dir(snapshot, base) -> Path`.**
1. Resolves both paths (`.resolve()` removes `..` and follows links).
2. If the resolved snapshot is not inside the resolved base (`is_relative_to`), raises "resolves outside". This
   blocks `../../somewhere` and absolute paths elsewhere, and a link that points outside.
3. If it is not a folder, raises "does not exist or is not a folder".
4. If it has no `configs/` subfolder, raises "has no configs/ subfolder" (Batfish expects that layout).
5. Returns the resolved path, which is the one used afterwards.

If removed: the tool would upload any folder on the disk to Batfish, which breaks the path rule in CLAUDE.md.

**`judge_parse_status(rows) -> ParseJudgement`.**
- Empty table: not ok, reason "fileParseStatus returned no files". (An empty answer proves nothing.)
- For each row: if `File_Name` or `Status` is missing, a reason "row N: missing column(s) ..." (then the table
  cannot show that the file parsed). If the status is not exactly `PASSED`, a reason
  "<file>: status <status>, expected PASSED".
- ok only if there are no reasons. Every problem is reported, not just the first.
- It is an **allow-list**: only `PASSED` is good. Any new or unexpected status is a failure by default. That is the
  safe direction.

**`format_table(rows) -> str`.** Prints every column Batfish returned, in first-seen order, aligned, with a dash
line under the header. Empty table gives `(no rows)`. It does not drop columns, so the printed evidence is the
whole answer.

**`fetch_parse_status(snapshot_dir, host, port) -> list[dict]`.** The only function that talks to Batfish.
1. Imports `Session` from pybatfish (here, not at the top of the file; `# noqa: PLC0415` tells ruff this is on
   purpose).
2. `Session(host=host, port=port)`, `set_network("changetwin-smoke")`,
   `init_snapshot(str(snapshot_dir), name="smoke", overwrite=True)` (overwrite so a re-run does not fail).
3. `session.q.fileParseStatus().answer().frame()` gives a pandas DataFrame. `session.q` is typed `Any` because
   pybatfish creates question methods at run time from templates, which mypy cannot see.
4. Converts the frame to a list of dicts with string keys, values unchanged.

**`_build_parser()`.** argparse: positional `snapshot`, `--base` (default the repository root), `--host`,
`--port`.

**`main(argv) -> int`.**
1. Parses arguments; sets logging to INFO on stdout, and pybatfish's logger to WARNING (it logs every status poll
   at INFO).
2. Validates the path. On `SnapshotPathError`: logs `smoke: <reason>` and returns **2**, before contacting
   Batfish.
3. Imports `BatfishException`, then calls `fetch_parse_status`. On `OSError` (requests' `ConnectionError` and
   `Timeout` derive from it) or `BatfishException`: logs the host, port and error and returns **3**.
4. Logs the table, judges it. ok: logs `smoke: OK, all N file(s) PASSED` and returns **0**. Otherwise logs each
   reason and returns **1**.
5. `if __name__ == "__main__": sys.exit(main())`.

Other exceptions are not caught on purpose: an unexpected bug shows a traceback instead of being hidden
(CLAUDE.md: never swallow errors silently).

### d.3 Exit codes

| Code | Meaning | Real check (30 Nov 2026) |
|---|---|---|
| 0 | every file PASSED | fixture: `configs/r1.cfg PASSED CISCO_IOS ['r1']`, `smoke: OK, all 1 file(s) PASSED` |
| 1 | a file did not pass, or the table was unusable | scratch copy with a made-up line: `PARTIALLY_UNRECOGNIZED`, `smoke: configs/r1.cfg: status PARTIALLY_UNRECOGNIZED, expected PASSED` |
| 2 | the snapshot path was rejected | a path outside the repository: `smoke: snapshot path ... resolves outside ...` |
| 3 | Batfish not reachable or returned an error | `--port 9`, and also the read-only `/data` experiment (HTTP 500) |

Separate codes let a script or CI tell "your config is bad" (1) from "your command is wrong" (2) from "Batfish is
down" (3).

### d.4 The tests

**Unit tests, `tests/unit/test_batfish_smoke.py` (15 tests, no Batfish needed):**
- `judge_parse_status`: all PASSED is ok; one FAILED is not ok with the exact reason; `PARTIALLY_UNRECOGNIZED` is
  not ok; empty table is not ok; a missing `Status` or `File_Name` column is not ok (2 parametrised cases); three
  different problems give three reasons.
- `format_table`: keeps every column and value; empty gives `(no rows)`.
- `validate_snapshot_dir`: a valid folder resolves; a missing folder, a folder without `configs/`, a `..` path
  outside the base, and an absolute path outside the base are all rejected.
- `main`: a bad path returns exit 2 **before** contacting Batfish (the test runs without Batfish, so if it tried to
  connect the test could not return 2).

**Integration tests, `tests/integration/test_batfish_smoke.py` (2 tests, marked `integration`):**
- The fixture parses, the only file is `configs/r1.cfg`, every status is `PASSED`, and the judgement is ok.
- The command line returns exit 0 on the fixture.
- `tests/integration/__init__.py` exists because both test files are named `test_batfish_smoke.py`; without it
  pytest stops with "import file mismatch".

**The fixture** `tests/integration/fixtures/smoke/configs/r1.cfg`: one fictional router `r1` with a loopback, one
interface and one static route, using RFC 5737 documentation addresses. It starts with
`!RANCID-CONTENT-TYPE: cisco`.

**What the tests do not cover:** exit codes 1 and 3 are checked by the manual runs recorded in the notes, not by
an automated test, and `tools/` is not part of the 90% coverage gate (that gate is for `changetwin/` and `api/`).
Be ready to say this if asked.

**Verification reported in PR #10:** `nox -s integration`: `2 passed, 56 deselected`; lint, typecheck, security
and regression passed; bandit no issues; pip-audit "No known vulnerabilities found"; gitleaks no leaks. The PR
also reported a known flaky Hypothesis deadline test in an M5 file, not from this PR.

### d.5 Shared files changed (kept small)

- `pyproject.toml`: a new dependency group `integration = ["pybatfish==2026.9.17.3748"]`.
- `uv.lock`: changed only by `uv add` / `uv lock`, never by hand.
- `noxfile.py`: `install_locked(session, *extra_groups)` so the `integration` session installs pybatfish. That
  session runs `pytest -m integration` and fails with a clear message if no integration test is collected
  (pytest exit code 5), so an empty run can never look like a pass.

### d.6 The trace_length decision (issue #6, closed by PR #10)

**Question.** M4's feature 6, `trace_length`, is copied from `result.json` `rules[*].batfish.trace_hops`: one
integer per rule. But one rule produces many traces: two snapshots, the `SUCCESS` and `FAILURE` runs, several
flows (R6 has one destination per router), and several traces per flow when there are equal-cost paths. Which
one is the number?

**What we ran (30 Nov 2026).** A throw-away topology: `r1` → two equal-cost static paths via `r2a` and `r2b` →
`r3`, where `r3` has an outbound ACL `SERVER_OUT`. The old snapshot denies TCP 443 from 192.0.2.0/24 to
203.0.113.10; the new one adds a permit above the deny. Real output:

```
=== reachability snapshot=old actions=FAILURE: rows=1 columns=['Flow', 'Traces', 'TraceCount']
 row 0: TraceCount=2 len(Traces)=2 type=ListWrapper
   trace 0: disposition=DENIED_OUT len(hops)=3 nodes=['r1', 'r2a', 'r3']
   trace 1: disposition=DENIED_OUT len(hops)=3 nodes=['r1', 'r2b', 'r3']
=== reachability snapshot=new actions=SUCCESS: rows=1 columns=['Flow', 'Traces', 'TraceCount']
 row 0: TraceCount=2 len(Traces)=2 type=ListWrapper
   trace 0: disposition=DELIVERED_TO_SUBNET len(hops)=3 nodes=['r1', 'r2a', 'r3']
   trace 1: disposition=DELIVERED_TO_SUBNET len(hops)=3 nodes=['r1', 'r2b', 'r3']
```

(Only two of the four reachability runs are shown; the other two returned 0 rows. Full output in the notes.)

A second variant dropped the flow with an inbound ACL on `r1`:
`traceroute ingress_drop row 0: TraceCount=1 [('DENIED_IN', 1, ['r1'])]`, against 3 hops when delivered.

**Facts learned.** (1) `reachability` returns one row per flow with `Traces` and `TraceCount`. (2)
`len(trace.hops)` counts the devices visited, first and last included. (3) The count changes between snapshots
when a change moves the drop point (3 against 1), so which snapshot you pick matters. (4) Equal-cost paths give
several traces for one flow.

**The rule decided.** `trace_hops` = the **largest `len(trace.hops)`** over **every trace of every flow** from the
rule's `reachability` queries (`SUCCESS` and `FAILURE` together) on the **new snapshot**; 0 if the new snapshot
returned no trace.

**Why, in short.**
- New snapshot: the change exists only there. Old traces describe the unchanged path, and every old snapshot
  satisfies all rules, so the old value would mostly repeat the rule's identity.
- Largest: gives one value regardless of how many paths or flows, and does not depend on row or trace order,
  which we have not verified to be stable. "First trace" would.
- Both action runs: with equal-cost paths that behave differently, a flow can appear in both.
- 0 only when the rule could not be analysed (for example UNKNOWN). Those rows are never FAIL, and M4 trains only
  on confirmed FAILs, so M4's "stop on a missing value" rule is not affected.

**Follow-up.** `ml/features.md` belongs to Jahanzaib (M4); he copies the definition there. You did not edit it.

---

## (e) How to run and debug it

All commands from the repository root. Docker Desktop must be running.

**Start Batfish and wait until healthy**
```bash
docker compose up -d
docker compose ps          # wait for "(healthy)"; it takes about 20 s, up to the 60 s start period
docker compose port batfish 9996    # should print 127.0.0.1:9996
```

**Run the smoke test by hand**
```bash
uv run --group integration python tools/batfish_smoke.py tests/integration/fixtures/smoke
echo $?                    # 0, 1, 2 or 3 (PowerShell: $LASTEXITCODE)
```

**Run the integration tests**
```bash
nox -s integration         # expected: 2 passed, the unit tests deselected
```

**Stop it** (all snapshots are lost, which is fine)
```bash
docker compose down
```

**Debugging by exit code**

| Symptom | Likely cause | What to do |
|---|---|---|
| exit 3, connection refused | Batfish not started or not healthy yet | `docker compose ps`; wait; `docker compose logs batfish` |
| exit 3, HTTP 500 on upload | Batfish cannot write `/data` (this is what happened with `read_only` and no tmpfs) | check the `tmpfs` lines; the healthcheck should already report unhealthy |
| container stays `unhealthy` | API not answering or `/data` not writable | `docker compose logs batfish`; `docker inspect --format '{{json .State.Health}}' <container>` shows the probe output |
| exit 2 | path wrong, outside the repository, or no `configs/` | pass a folder inside the repo that has `configs/` |
| exit 1 | a file is not `PASSED` | read the table, then ask `parseWarning` (below) |
| nox integration says no tests collected | the marker or test file is missing | the session fails on purpose; never "fix" it by skipping |

**Reading `fileParseStatus`.** One row per file. `File_Name` is the path inside the snapshot
(`configs/r1.cfg`). `Status` is the key column: only `PASSED` is clean. `File_Format` should be `CISCO_IOS`; if not,
check the `!RANCID-CONTENT-TYPE: cisco` first line. `Nodes` lists the hostnames Batfish found in the file; for our
naming rule it must match the file name (`core.cfg` holds `hostname core`).

**When a file is `PARTIALLY_UNRECOGNIZED`, find the line.** In a Python session with the integration group
(this is a manual debugging step, not code in the repository):

```python
from pybatfish.client.session import Session

bf = Session(host="127.0.0.1")
bf.set_network("changetwin-smoke")
bf.set_snapshot("smoke")
print(bf.q.parseWarning().answer().frame())
```

The spec lists its columns as Filename, Line, Text, Parser_Context, Comment. ChangeTwin has not yet recorded a
`parseWarning` run in `batfish_notes.md`; when you do (Phase 1), record the real columns and whether `Line` is
1-based, as the spec asks.

**Rules while debugging.** Never edit a config file that Batfish sees to "clean" it (no masking of passwords in
files given to Batfish, since a masked line can itself create a warning). Never edit Batfish output. Put
experiments in a scratch folder and record results, with the digest and pybatfish version, in the notes.

---

## (f) Security decisions and why

Threat model (ADR 0003): a single-user local tool. The main risk is untrusted input (configs, zips, YAML, JSON),
not network attackers.

| Decision | Why | Where |
|---|---|---|
| Port bound to `127.0.0.1` only | Batfish has no login. On all interfaces anyone on the network could upload configs or run questions | compose, C20 |
| Only port 9996 published | pybatfish uses only 9996; fewer open ports, less attack surface | compose |
| Jupyter removed (entrypoint override) | it listened on `0.0.0.0:8888` inside the container, not needed | compose |
| Image pinned by digest | a tag can be moved to a tampered image; a digest cannot change | compose, C22 |
| Non-root user 1000 | limits damage if Batfish or a parser bug is exploited | compose, C23 |
| `no-new-privileges` | blocks privilege gain through setuid programs | compose, C24 |
| `cap_drop: ALL` | Batfish needs no root powers | compose |
| `read_only` + tmpfs `/data` 0700 | the container cannot change its own programs; stored configs readable only by the Batfish user; nothing kept after `down` | compose, C25 |
| Healthcheck checks storage too | a "healthy" container that cannot store snapshots is a silent failure | compose, C26 |
| Snapshot path must resolve inside the base folder | stops `..` and absolute paths sending other files to Batfish | `validate_snapshot_dir` |
| Allow-list on parse status | any unexpected status is a failure, never a pass | `judge_parse_status` |
| pybatfish in a separate group, version pinned with `==`, in `uv.lock` | reproducible; pip-audit covers it (security session exports all groups) | `pyproject.toml` |
| No masking of files given to Batfish | a masked line can create a parse warning and change the result; masking is for evidence copies only | CLAUDE.md |
| Fixture uses RFC 5737 addresses and a fictional device | no real network data in the repository | fixture |

---

## (g) Viva question bank (with model answers)

Say the answers in your own words. Each answer here is short on purpose.

### Basic

1. **What does ChangeTwin do, in one sentence?**
   For a proposed Cisco IOS change, it says PASS, FAIL or UNKNOWN for each of six named rules, with the reason,
   using Batfish, and it refuses to say PASS when an input the rule depends on is missing or not understood.

2. **What are your modules?**
   M2, the Batfish side (container, client, questions, notes), and M3, the coverage gate, the verdict, the three
   workflows and the CLI.

3. **What is Batfish?**
   An open-source tool that reads network config files, builds a model of every device and of the routing, and
   answers questions about that model, such as whether a packet reaches a host. It never touches real devices.

4. **What is pybatfish?**
   The Python client library for Batfish. Our code uses it to upload snapshots and ask questions over HTTP on port
   9996.

5. **What is a snapshot?**
   One complete set of configs for a network at one moment, a folder with `configs/`. Each case has an old one
   (before the change) and a new one (after).

6. **What does the smoke test check?**
   That Batfish is running and that every file in a snapshot parses with status `PASSED`. It prints the whole
   `fileParseStatus` table and exits 0 only if every row is `PASSED`.

7. **What are the exit codes of `batfish_smoke.py`?**
   0 all PASSED; 1 a file did not pass or the table was unusable; 2 the path was rejected; 3 Batfish could not be
   reached or returned an error.

8. **What do PASS, FAIL and UNKNOWN mean?**
   PASS: the inputs were complete and Batfish shows the change keeps the rule. FAIL: the inputs were complete and
   the change breaks the rule. UNKNOWN: something the rule depends on was missing or not understood, so we cannot
   trust either answer; the reason says what.

### Batfish internals

9. **What columns does `fileParseStatus` return?**
   `File_Name, Status, File_Format, Nodes`. We confirmed this in our own run on 30 Nov 2026.

10. **What happens when a config has one line Batfish does not understand?**
    In our run, one made-up interface line changed the file from `PASSED` to `PARTIALLY_UNRECOGNIZED`, not
    `FAILED`. The rest of the file is still used. The line is reported by `parseWarning`.

11. **What is a disposition? Name some you have seen.**
    The final outcome of a traced packet. In our runs: `DELIVERED_TO_SUBNET`, `DENIED_OUT` (outbound ACL),
    `DENIED_IN` (inbound ACL). `INSUFFICIENT_INFO` is named in the spec from the docs; we have not produced it
    yet, and demo case 1 will.

12. **What is the difference between `reachability` and `traceroute`?**
    `traceroute` traces specific flows you give it. `reachability` searches a space of packets (start location
    and header constraints) and returns flows with the chosen outcome (`SUCCESS` or `FAILURE`), each with its
    traces. We run `reachability` twice per snapshot, once for each action.

13. **What does `differentialReachability` give you?**
    Flows whose outcome differs between two snapshots, with traces from both. In our experiment it returned one
    row: new `DELIVERED_TO_SUBNET` against old `DENIED_OUT`. We use the number of changed flows and the zones
    they touch as M4 features.

14. **Why does one flow have two traces?**
    Equal-cost paths. In our experiment the packet could go via `r2a` or `r2b`, so `TraceCount=2`. In T2 every rule
    has two paths, so this will happen there.

15. **How many hops is a trace, and what is a hop?**
    A hop is one device. `len(trace.hops)` counts every device visited, first and last included: 3 for
    `r1, r2a, r3`, and 1 when `r1` drops the packet inbound.

16. **Which port does pybatfish use, and how do you know?**
    9996. `Session(port=None)` falls back to `SVC_CFG_WORK_V2_PORT = 9996` in the pybatfish source. The old 9997
    argument is accepted but not used. `netstat` showed only 9996 listening and the tests passed.

17. **How did you choose the pybatfish version to go with the image?**
    The docs only say to upgrade them together; there is no compatibility table. We took the newest image and the
    newest pybatfish on the same day and proved the pair by running the smoke test, `reachability`, `traceroute`
    and `differentialReachability`. They change together in one PR from now on.

### Design

18. **Explain the Batfish verdict.**
    "ok" means traffic got through: any destination for a DENY rule, every destination for an ALLOW rule. DENY
    fails if `new_ok and not old_ok`; ALLOW fails if `old_ok and not new_ok`; otherwise PASS.

19. **Why UNKNOWN rather than PASS when an input is missing?**
    Because a missing device or link makes the packet stop in Batfish's model, and for a DENY rule "stopped" looks
    like "blocked". Batfish answered about a different network from the real one. A PASS would be a promise we
    cannot back. A wrong PASS lets a harmful change through; an UNKNOWN only costs the engineer a check.

20. **Explain C1 to C4.**
    C1: every dependency device has a file that did not FAIL, and no traced flow ends `INSUFFICIENT_INFO`. C2: every
    dependency link is in `layer3Edges`. C3: no parse warning, init issue or undefined reference inside a
    dependency block, and an unplaceable warning counts as related. C4: other warnings are listed as unrelated and
    do not change the verdict. C1–C3 failing gives UNKNOWN.

21. **Why does C1 treat only `FAILED` as a missing device, not `PARTIALLY_UNRECOGNIZED`?**
    Our run showed one bad line gives `PARTIALLY_UNRECOGNIZED`, and most of the file is still modelled. Whether
    that bad line matters depends on where it is, which is C3's job. If C1 rejected every partial file, every
    harmless warning would cause UNKNOWN and C4 would be pointless.

22. **Why does C1 also check for `INSUFFICIENT_INFO` when it already checks files?**
    The file check compares the inventory with the files; the disposition is direct evidence from Batfish's own
    trace that it ran out of information. The spec asks for both so that a gap is caught even if one signal is
    absent. Exactly when Batfish produces `INSUFFICIENT_INFO` is still to be confirmed by experiment (demo case 1),
    so say that honestly if pressed.

23. **Why does C3 count an unplaceable warning as related?**
    If we cannot place it, we cannot prove it is harmless. Counting it as unrelated would be a guess in the unsafe
    direction. The cost is an occasional extra UNKNOWN, which is safe.

24. **Why have three workflows?**
    To measure what the gate adds. `batfish_only` shows the false PASS problem. `any_warning` shows that the naive
    fix is too strict (UNKNOWN for harmless warnings, as in demo case 5). `changetwin` should get both right.

25. **Why check both snapshots with the gate?**
    The verdict compares old with new. If the old snapshot is incomplete, `old_ok` is unreliable, so the comparison
    is unreliable.

26. **Why is `trace_length` the largest hop count on the new snapshot?**
    The change exists only in the new snapshot. Largest gives one value however many traces or flows there are and
    does not depend on order, which we have not verified to be stable. It is 0 only when nothing was traced, which
    happens only for rules that are never FAIL, so M4's training data is unaffected.

27. **Why is the smoke tool split into pure functions and one I/O function?**
    The judging logic can be unit-tested fast without Batfish or pybatfish, and the code that talks to Batfish is in
    one small place. CLAUDE.md asks for side effects at the edges.

### Security

28. **Why bind to `127.0.0.1`?**
    Batfish has no authentication. Bound to all interfaces, anyone on the same network could upload configs or run
    questions. We checked it with `docker compose port` and `netstat`.

29. **Why pin the image by digest and not a tag?**
    A tag can be moved to a different or tampered image; a digest is the hash of the content. It also makes results
    reproducible, because the Batfish version is fixed.

30. **The container is read-only. How does Batfish store anything?**
    Two tmpfs mounts: `/data` (1 GiB, mode 0700, owned by uid 1000) and `/tmp`. Without them every upload failed
    with HTTP 500, `Unable to create directory '/data/containers/ids/...'`. Snapshots are lost on `down`, which is
    fine because every run uploads its own.

31. **Why did you change the healthcheck to test `/data`?**
    In the read-only experiment the API still answered `/v2/version` and Docker said healthy, while every upload
    failed. A healthcheck must test what the service is used for. Now an unwritable `/data` makes it unhealthy.

32. **Why `entrypoint` instead of `command`?**
    The image's entrypoint `wrapper.sh` starts Batfish and Jupyter. A `command` is only passed to the entrypoint as
    arguments, and we saw Jupyter still running. Replacing the entrypoint runs Batfish alone.

33. **How does the smoke tool stop path traversal?**
    It resolves the path, which removes `..` and follows links, then checks the result is inside the base folder
    with `is_relative_to`. Tests cover `..` and absolute paths outside. It rejects the path before contacting
    Batfish.

34. **Why never mask passwords in files given to Batfish?**
    A masked line may no longer be valid IOS, which can create a parse warning and change the verdict. Masking is
    done only on evidence and report copies.

### "What if"

35. **What if Batfish mis-parses a line?**
    Two cases. If Batfish flags it, the line appears in `parseWarning`; if it falls in a dependency block, C3 gives
    UNKNOWN, and if it is elsewhere, C4 lists it as unrelated. If Batfish silently models it wrongly with no
    warning, the gate cannot see that. Our defences there: the old snapshot must satisfy all six rules, Phase 1
    checks that `layer3Edges` equals each inventory, the 20 pilot traces are read by a person, and expected
    verdicts are written by people before running. This is a stated limitation.

36. **What if Batfish is down during a run?**
    The smoke tool exits 3 with the host, port and error. The planned pipeline must also fail clearly, never produce
    a PASS. A missing answer is not evidence of safety.

37. **What if a new Batfish version changes a column name or a status value?**
    `judge_parse_status` reports a missing column as a failure and treats any status other than `PASSED` as a
    failure, so the change shows up as a failing check, not a silent pass. The image and pybatfish change only
    together in one PR, with the smoke and integration tests re-run.

38. **What if the inventory is wrong, for example it forgets a device?**
    The dependency set is built from the inventory, so a device missing from the inventory is not checked by C1.
    The spec handles the intended case: in incomplete-input cases the inventory still lists the missing device,
    because the engineer knows it exists. M1's validation and the Phase 1 `layer3Edges` check also help. The gate is
    only as good as the inventory, and you should say so.

39. **What if `/data` fills up with T3?**
    Uploads would fail and the smoke test would exit 3. The notes already say to re-check the 1 GiB limit with T3 in
    Phase 1.

40. **What if a demo case 3 candidate is a typo?**
    Not allowed. A real router would reject a typo too, so it proves nothing. Case 3 must use a command real IOS
    accepts but Batfish flags, found by experiment. (The smoke test's negative run did use a made-up line, but only
    to test the tool's exit code 1, not as a case.)

### Project-level

41. **How do you know Batfish is right?**
    We do not assume it. Batfish is a model, and every claim we make about it comes from a run recorded with the
    image digest and pybatfish version, or from the official docs. We check its model against what we know: every
    file must be `PASSED` in the clean networks, `layer3Edges` must equal the inventory, the old snapshots must
    satisfy all six rules, and people read the pilot traces. Where Batfish says it is unsure (warnings, failed files,
    `INSUFFICIENT_INFO`), the gate turns that into UNKNOWN instead of trusting the answer.

42. **How will you prove the gate works?**
    With 150 scripted cases whose expected verdicts are written and confirmed by a member before running. The
    target is zero false PASS on the 30 incomplete-input cases, while still passing at least 27 of 30 safe changes.
    The three workflows are compared on the same cases.

43. **What did AI tools do in your module, and how do you know the work is right?**
    The team agent drafted code and docs; every Batfish fact in them comes from runs recorded in the notes, and all
    checks were re-run. Each merged PR is logged in `docs/ai_usage.md` with its human reviewer, and I studied each
    one with Prompt 8 and recorded it in my learning log.

44. **Why only Cisco IOS, ACLs and static/OSPF routes?**
    The scope the panel approved. It is enough to show the three ways an input can be missing, and keeps the
    networks and the 150 cases manageable for four people. Other vendors, NAT and VPN would need an ADR and
    approval.

45. **What is the main limitation of the approach?**
    ChangeTwin can only see gaps Batfish reports or that the inventory reveals. A silent mis-model, or an inventory
    that is itself wrong, is not caught by the gate. It also works on fictional lab networks only.

---

## (h) Limitations and next work

**Limitations now (Phase 0)**
- Only `fileParseStatus` columns are confirmed by our runs. `initIssues`, `parseWarning`, `layer3Edges` and
  `undefinedReferences` columns are from the spec and still need a recorded run.
- `INSUFFICIENT_INFO` has not been produced in a run yet.
- Whether `parseWarning.Line` matches M1's 1-based line numbers is not checked yet. C3 depends on it.
- No memory limit on the container; memory and the 1 GiB `/data` tmpfs are measured only on tiny snapshots.
- Exit codes 1 and 3 of the smoke tool are verified by recorded manual runs, not by automated tests.
- Whether trace and row order is stable across runs is not verified (the `trace_length` rule avoids depending on
  it).
- Batfish is a model of configs, not a router. A silent mis-model is outside what the gate can detect.

**Next work in your area**
- **Phase 0 close:** `nox -s integration` loads T1 (when Owais's T1 configs land) and every file shows `PASSED`;
  study PR #10 with Prompt 8 and add your row to `docs/learning/hasan.md`.
- **Phase 1:** baseline check that all six rules hold in T1, T2 and T3; `layer3Edges` equals each inventory; demo
  cases 1–5 with Owais; `tools/evidence.py` and `evidence/demo/` with versions; the hunt for real-IOS commands
  Batfish flags (for demo cases 3 and 4), recorded in `batfish_notes.md`; record `INSUFFICIENT_INFO`,
  `parseWarning` columns and line numbering; re-measure memory with T3.
- **Phase 2:** `batfish_client.py`, `verdict.py`, `gate.py`, `pipeline.py` (three workflows), `cli.py`, with tests
  and golden regression for the five demo cases.
- **Phase 3:** 20 pilot cases with Owais, expected verdicts written and confirmed by a member before running,
  `cases/pilot/LOG.md`.
- **Phase 4:** `generate_cases.py`, `validate_cases.py` (exact counts, clean old snapshots), `run_all.py`.
- **Phase 5:** final rerun on the frozen engine and error analysis with Jahanzaib.

---

## (i) Enhancements I own (ADRs 0006–0009)

**Added:** 1 Dec 2026, at `main` `0d57459` (PR #24, the four ADRs). The user (Huzaifa, team lead) approved the
four enhancements on 1 Dec 2026. **All of this is [planned, Phase 2] or later. Nothing here is built.** The
whole-team view is in `docs/study/enhancements.md`; this section covers your part only.

| ADR | What you build | Phase |
|---|---|---|
| 0006 Root cause and verified fix | choose the failing flow; find the responsible ACL line or route from the traces; run the fix verification on the patched copy; record the experiments | 2 |
| 0007 Differential impact report | the bounded `differentialReachability` query, the 50-flow cap, the time limit, the zone and `covered_by` mapping; record the experiments | 2 |
| 0008 Coverage gate value | the pipeline/CLI workflow flag (the no-gate mode) and `run_all.py` writing one result per case per workflow | 2 (flag), 4 (`run_all`) |
| 0009 Path view and explained ranking | the `TraceHop` path data that M5 draws | 2 |

Boundaries: Owais (M1) maps Batfish lines to files, blocks and line numbers and builds the patched copy;
Huzaifa (M5) changes `changetwin/schema.py`, the report and the web view; Jahanzaib (M4) computes the
evaluation metrics and the ranking explanation. You do not edit their files.

### i.1 Root-cause trace analysis and fix verification (ADR 0006)

Runs only for a **FAIL** in the `changetwin` workflow, and only **after** the verdict is written.

1. **Pick one failing flow.** From the traces you already collect, take the first failing flow in a fixed sort
   order (source IP, destination IP, protocol, port). Why fixed: we have not verified that Batfish's row order is
   stable, and golden files must not change between runs. The planned unit test shuffles the input and expects
   the same flow.
2. **Find the responsible line.**
   - ACL outcome (`DENIED_IN`, `DENIED_OUT`, or a permit that lets DENY-rule traffic through): the trace step
     names the filter. Our recorded trace shows the form for a permit: `PERMITTED(SERVER_OUT (EGRESS_FILTER))`
     (`batfish_notes.md`). `testFilters` on that flow is documented to give the matching line in `Line_Content`.
   - Routing outcome (`NO_ROUTE`, `NULL_ROUTED`, a different next hop): compare the route used in the old trace
     (the `FORWARDED(... Routes: [static (Network: ..., Next Hop: ...)])` step, seen in our trace) with the new
     snapshot's routes.
   - If no line can be found: "root cause not found" with the reason. Never a guess.
3. **Propose a minimal fix** from a fixed set of actions (`remove_line`, `restore_line`, `restore_route`,
   `move_line`), built only from lines M1 parsed from the old or new config. No free text (threat model C47).
4. **Verify it.** M1 builds a patched copy of the new snapshot in a fresh `tempfile.mkdtemp` folder; you run
   Batfish on it. **Verified** only if the target rule's Batfish verdict is PASS, gate checks C1 to C3 all pass,
   and no rule that was PASS on the new snapshot becomes FAIL. Otherwise **not verified**, with the condition
   that failed, "timed out", or the error.

Hard limits: the fix is advice only (C46); it never changes the verdict, the gate, the features or the priority;
a failure or timeout gives `not_verified`, never a crash (C49); the verification snapshot is deleted after the
run because Batfish keeps snapshots in a 1 GiB tmpfs (C45, `batfish_notes.md` "Consequence of tmpfs"); the
patched copy given to Batfish is never masked (C35).

### i.2 `differentialReachability` and its bounds (ADR 0007)

**What it is.** A Batfish question that "Returns flows that are successful in one snapshot but not in another"
(pybatfish "Differential Questions" page, read 1 Dec 2026, quoted in ADR 0007). We run it with the new snapshot
against the old one as reference, once per case.

**What our run confirmed** (`batfish_notes.md`, 30 Nov 2026): the columns `Flow, Snapshot_Traces,
Snapshot_TraceCount, Reference_Traces, Reference_TraceCount`; one row for a flow newly delivered
(`Snapshot_Traces: [('DELIVERED_TO_SUBNET', 3), ('DELIVERED_TO_SUBNET', 3)]`,
`Reference_Traces: [('DENIED_OUT', 3), ('DENIED_OUT', 3)]`) and one row for a flow newly denied at the first
router (`Snapshot_Traces=[('DENIED_IN', 1)]`).

**The bounds, and why each exists:**

| Bound | Value | Why |
|---|---|---|
| Search space | start locations = zone interfaces from `inventory_new.json`; source and destination addresses = the inventory's zone subnets (plus the rules' destination IPs) | keeps the question small and the answer meaningful; no other address space is searched |
| Cap | at most 50 example flows listed, sorted by source zone, destination zone, then the flow fields; the rest only counted | a big routing change could list many flows; sorting makes the list deterministic |
| Time limit | client-side, proposed 120 s, tuned in Phase 2 | the docs page lists **no timeout input**, so we must enforce it ourselves (C49) |
| `maxTraces` | used once its effect is confirmed | fewer traces per flow, smaller answer (C48) |
| Answer size | capped when read from Batfish | a hostile change must not produce a huge `result.json` (C48) |

**Status values:** `complete`, `capped`, `timed_out`, `incomplete_input`, `error`. If the gate found a missing
device, link or related warning for **any** rule in the case, the status is `incomplete_input`, because a list
built from incomplete files may miss flows. The report never says "no unintended impact" unless the status is
`complete` with zero flows. Each flow gets its source and destination zone, `newly_allowed` or `newly_blocked`,
its old and new dispositions, and `covered_by` (the rule id, or null for a true side effect).

**Evidence only.** R1 to R6 verdicts, C1 to C4, the workflows and the eight ranking features do not change. The
per-rule `diff_flows` and `diff_zones` keep their definitions.

### i.3 The no-gate pipeline mode (ADR 0008)

The no-gate mode is **the existing `batfish_only` workflow** (B1: accept Batfish's verdict as it is, never
UNKNOWN), selected with the pipeline/CLI workflow option (`--workflow batfish_only`, and `any_warning` for B2).
We deliberately do **not** add a fourth workflow that means the same thing. Your part: make sure the flag runs
all three workflows from the **same** pair of snapshots (integration test: one demo case, three results), and
that `run_all.py` writes one result per case per workflow. Jahanzaib then scores the target rule of each of the
150 cases against its confirmed expected verdict: confusion matrix, false PASS, false FAIL, accuracy, mutation
score per operator, and the exact McNemar test on false PASS. Proposed target: ChangeTwin false PASS = 0 on all
150 cases. The `batfish_only` count is reported honestly, whatever it is; nothing in your code is tuned to make
it look better or worse.

### i.4 The path data for ADR 0009

You provide `TraceHop` records (device, in and out interface, the step action such as `FORWARDED`, `PERMITTED`
or `DENIED`, the filter name) for the old and new path of the failing flow, at most 64 hops. They come straight
from the trace steps; M5 draws them. The ranking explanation is Jahanzaib's part, not yours.

### i.5 Confirmed versus still to be confirmed

**Confirmed**, by our run in `batfish_notes.md` (image `batfish/allinone@sha256:54cb0ed9...8e5c`, pybatfish
`2026.9.17.3748`) or by the official docs as quoted in the ADRs:
- A trace is a disposition plus one hop per device, each hop a list of steps; a permit step looks like
  `PERMITTED(SERVER_OUT (EGRESS_FILTER))`; a forward step names the route used. [our run]
- Equal-cost paths give several traces for one flow; a change that moves the drop point changes the hop count
  (3 vs 1). [our run]
- `differentialReachability` columns as above, for both a newly delivered and a newly denied flow. [our run]
- `differentialReachability` inputs `pathConstraints`, `headers`, `actions` (default success), `maxTraces`,
  `invertSearch`, `ignoreFilters`, and no timeout input. [docs, quoted in ADR 0007]
- `testFilters` and `searchFilters` exist and return `Node, Filter_Name, Flow, Action, Line_Content, Trace`.
  [docs, quoted in ADR 0006; not run by us]

**To confirm in Phase 2.** Each result goes into `batfish_notes.md`, with the digest and pybatfish version,
before code depends on it:
- `testFilters` on our own configs: does `Line_Content` give the exact ACL line, in a form M1 can map to a block
  and line number? If not, fall back to the ACL name from the trace step and M1's parser, and record that.
- The exact text of a **deny** step for `DENIED_IN` and `DENIED_OUT`. Our notes print only the disposition and
  hop count for the denied traces, not their steps.
- What a `NO_ROUTE` or `NULL_ROUTED` trace looks like (not yet produced in a run).
- How many `differentialReachability` rows one changed set of packets gives (rows are example flows, not totals).
- How `pathConstraints` start locations and `headers` limits behave on T1 to T3, and what `maxTraces` changes.
- How long the impact query and one fix verification take on T3, the memory used, and how the client-side time
  limit is enforced.
- That deleting the verification snapshot frees the tmpfs space.
- Whether Batfish's row and trace order is stable (the design does not depend on it either way).
- `INSUFFICIENT_INFO`, still not produced in a run (it matters here because C1 must pass on the patched copy).

### i.6 Viva questions on the enhancements

1. **What does "verified fix" mean, exactly?**
   On a patched copy of the new snapshot, the target rule's Batfish verdict is PASS, gate checks C1 to C3 pass,
   and no rule that was PASS on the new snapshot turns FAIL. It means "this edit makes the rules hold in
   Batfish", not "this is what the engineer meant".

2. **Can root-cause work change a FAIL into a PASS?**
   No. The verdict is computed and written first. The fix is advice only; a failure or timeout in the feature
   gives `not_verified` and leaves the verdict untouched.

3. **Why is the fix built only from existing config lines?**
   So no free text, and nothing a hostile config contains beyond parsed lines, can be injected into the patched
   copy. The fix uses a fixed set of edit actions over lines M1 parsed (threat model C47).

4. **Why do you need `testFilters` if the trace already names the ACL?**
   The trace step names the filter; `testFilters` is documented to return the matching line in `Line_Content`.
   We have not run it on our configs yet. That is a Phase 2 experiment, with a fallback to the trace step and
   M1's parser if it does not behave as documented.

5. **Why give the impact query a time limit, and why client-side?**
   A large or hostile change could make it slow. The pybatfish docs page lists no timeout input for
   `differentialReachability`, so our client must enforce the limit. A timeout gives `timed_out`, never
   "no impact".

6. **Why does a gate problem in any rule make the impact status `incomplete_input`?**
   The impact query covers the whole case, not one rule. If a device or link is missing anywhere, the list may be
   missing flows. Saying "no side effects" then would be the same false comfort the gate exists to stop.

7. **Does the impact report affect ranking or verdicts?**
   No. It is evidence only. The six verdicts, C1 to C4, the workflows and the eight features are unchanged.

8. **What is the no-gate mode, and why not add a new workflow for it?**
   It is the `batfish_only` workflow, selected by the workflow flag. A second workflow with the same meaning
   would duplicate code and could drift apart from the first.

9. **Why must all three workflows run from the same snapshots?**
   The comparison is paired: the McNemar test compares the workflows' answers on the same 150 cases. If the
   snapshots differed, a difference in answers could come from the inputs, not from the gate.

10. **Isn't the baseline unfair, since `batfish_only` can never say UNKNOWN?**
    Partly, by design, and the report says so. That is why `any_warning` is shown too, as the cautious baseline.
    Its counts are reported honestly whatever they are, and nothing is tuned.

11. **What resource risk do the enhancements add to Batfish?**
    One more query per case and one more snapshot per FAIL. Batfish keeps snapshots in a 1 GiB tmpfs, and memory
    has only been measured on tiny snapshots (418.6 MiB and 886.4 MiB), so each verification snapshot is deleted
    after use, and time and memory are measured on T3 in Phase 2.

12. **What have you actually confirmed about these questions so far?**
    From our 30 Nov run: the trace structure, the permit and forward step forms, several traces for equal-cost
    paths, and the `differentialReachability` columns. From the docs: the `differentialReachability` inputs (no
    timeout input) and the `testFilters` columns. Everything else, including `testFilters` on our configs and the
    deny step text, is to confirm in Phase 2.
