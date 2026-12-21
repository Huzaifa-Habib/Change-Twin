# Batfish notes (M2, owner Hasan)

Every statement here comes from a command we ran or from the official documentation. Each entry gives the
date, the image digest and the pybatfish version it was checked with. Batfish output is quoted as returned
and never edited.

## Pinned versions (checked 30 Nov 2026)

| Item | Value | How it was obtained |
|---|---|---|
| Image | `batfish/allinone@sha256:54cb0ed94fd9a3c1ca0985f73e5be479e955cee9b9f6a6799b66be3364fd8e5c` | `docker pull batfish/allinone:latest`, then `docker buildx imagetools inspect batfish/allinone:latest` (OCI image index digest; same value as `docker inspect --format '{{json .RepoDigests}}'`) |
| linux/amd64 manifest in that index | `sha256:a8abaa304b22c13024e426ca1bdf158d0be258af44a5b538fb8f9ef74ac9d58f` | same `imagetools inspect` output |
| Image created | `2026-08-27T20:11:31Z` | `docker inspect --format '{{.Created}}'` |
| Batfish service version | `2026.08.27.3685` | `GET http://127.0.0.1:9996/v2/version` returned `{"Batfish":"2026.08.27.3685","api_version":"0.0.0"}` |
| pybatfish | `2026.9.17.3748` (reports `2026.09.17.3748` as `pybatfish.__version__`) | resolved by `uv add --group integration pybatfish`, then pinned `==` in `pyproject.toml` |
| Python | 3.12.16 | `uv run --group integration python -c "import pybatfish, sys; ..."` |
| Java in the image | OpenJDK 25.0.4 | `java -version` inside the image |

**How the pair was matched.** Both official getting-started pages
(<https://batfish.readthedocs.io/en/latest/getting_started.html> and
<https://pybatfish.readthedocs.io/en/latest/getting_started.html>) give only one rule: "We recommend that
you upgrade Batfish and Pybatfish together." No compatibility table is published. We therefore took the
newest of each on the same day (image `latest` built 27 Aug 2026, pybatfish released 18 Sep 2026) and
proved the pair works by running it: the smoke test, `reachability`, `traceroute` and
`differentialReachability` below all answered without errors. The service reports `api_version` `0.0.0`.
**Rule:** the image digest and the pybatfish pin change together, in one pull request, with the smoke test
and `nox -s integration` re-run and this table updated.

**Pin history** (the table above is the record of 30 Nov 2026; each later pin has its own dated section with
its own table):

| From | Image (index digest) | Batfish service | pybatfish client | Why | Section |
|---|---|---|---|---|---|
| 30 Nov 2026 | `sha256:54cb0ed9…` (release `2026.08.27.3685`) | `2026.08.27.3685` | `2026.9.17.3748` | first pin | table above |
| 4 Dec 2026 (PR #48) | `sha256:a399e6db…` (`test-2026.12.02.3951`) | `2026.12.02.3951` | `2026.9.17.3748` | release image fails the Trivy gate (1,290 findings, issue #40) | "Batfish test build `test-2026.12.02.3951`" |
| 10 Dec 2026 | `sha256:0d0fa270b04855894d1581769467e82aefc935927d872c0a807d11b277c459fa` (`test-2026.12.08.3965`) | `2026.12.08.3965` | `2026.9.17.3748` | 9 new fixable HIGH ubuntu findings in `test-2026.12.02.3951` | "Batfish test build `test-2026.12.08.3965`" |
| 21 Dec 2026 | `sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32` (`test-2026.12.20.3993`) | `2026.12.20.3993` (image label; the service was not run locally) | `2026.9.17.3748` | 7 new fixable HIGH findings (login.defs/passwd, Go stdlib) in `test-2026.12.08.3965` | "Batfish test build `test-2026.12.20.3993`" |

## Ports

- pybatfish 2026.9.17.3748 connects only to port **9996**: `Session(port=None)` falls back to
  `Options.coordinator_work_v2_port` = `CoordConsts.SVC_CFG_WORK_V2_PORT = 9996`
  (`pybatfish/client/session.py`, `pybatfish/client/consts.py`). The deprecated `port_v1` argument (9997) is
  accepted but never stored or used.
- The docs' `docker run` publishes `-p 8888:8888 -p 9996:9996`. Port 8888 is the bundled Jupyter server,
  which ChangeTwin does not use.
- Our compose publishes only `127.0.0.1:9996:9996`. Checked on 30 Nov 2026:
  - `docker compose port batfish 9996` → `127.0.0.1:9996`
  - `docker inspect ... .NetworkSettings.Ports` → `{"9996/tcp":[{"HostIp":"127.0.0.1","HostPort":"9996"}]}`
  - `netstat -ano` → `TCP 127.0.0.1:9996 0.0.0.0:0 LISTENING`; nothing listening on 8888 or 9997.

## Container hardening results (threat model C20, C22–C26)

Tested one setting at a time on 30 Nov 2026 with Docker Engine 29.7.2 / Compose v5.4.0 (Docker Desktop,
4 CPUs, 3.77 GiB VM). For each setting: start, wait for the healthcheck, run `tools/batfish_smoke.py` on the
fixture, read the logs.

| Setting | Result | Kept? |
|---|---|---|
| `security_opt: no-new-privileges:true` | works | yes |
| `cap_drop: [ALL]` | works (healthy, smoke PASSED) | yes |
| `user: "1000:1000"` (the image's existing `ubuntu` user; the image default is root, `Config.User` is empty) | works: healthy after ~20 s, smoke `configs/r1.cfg PASSED`, exit 0 | yes |
| `read_only: true` **without** tmpfs | **fails for real work** although the container reports healthy (the old healthcheck only called `/v2/version`). Snapshot upload fails with HTTP 500. Exact errors: `java.io.UncheckedIOException: java.io.IOException: Unable to create directory '/data/containers/ids/b3JnLmJhdGZpc2guaWRlbnRpZmllcnMuTmV0d29ya0lk'` (at `org.batfish.storage.FileBasedStorage.mkdirs(FileBasedStorage.java:1163)`), and from Jupyter `OSError: [Errno 30] Read-only file system: '/data/.local'`. The smoke tool exited 3 (service error). | no |
| `read_only: true` + tmpfs `/data` (uid 1000, mode 0700, 1g) and `/tmp` (uid 1000, mode 1777, 256m), with `user: "1000:1000"` | works: healthy after ~20 s, smoke PASSED, exit 0 | yes |
| Replace the entrypoint to run only Batfish (no Jupyter) | works: healthy, smoke PASSED; inside the container PID 1 is `java ...`, the only other process is our probe, `uid 1000 gid 1000` | yes |
| `restart: "no"` | as asked; the service is started by hand for integration runs | yes |

**Entrypoint, not command.** The image has `Entrypoint=["./wrapper.sh"]` and `Cmd=null`. `wrapper.sh`
starts Batfish *and* `jupyter notebook --allow-root --ip=0.0.0.0 --port=8888`, then polls both every 60 s
and exits if either stops. A first attempt set `command:`; `docker compose ps` then showed
`"./wrapper.sh java -…"` and `/proc` inside the container still listed `jupyter-notebook`, because a command is
only passed to the entrypoint as arguments. The compose file therefore sets `entrypoint:` to the same java line
that `wrapper.sh` uses (`-XX:MaxRAMPercentage=80`, `-runclient false`, `-loglevel warn`,
`-coordinatorargs "-templatedirs questions -containerslocation /data/containers"`).

**Consequence of tmpfs.** Networks and snapshots live in memory and disappear on `docker compose down`.
That is intended: every ChangeTwin run uploads its own snapshots. The 1 GiB `/data` limit is enough for the
fixture and the experiments below; it must be re-checked with the full 8-device T3 network in Phase 1.

## Healthcheck

The image has `python3` but no `curl` or `wget`, so the healthcheck is a short Python script. It passes only
if both are true:
1. `GET http://127.0.0.1:9996/v2/version` returns HTTP 200 with a non-empty `Batfish` version. This is the
   same endpoint pybatfish calls in `get_component_versions()` (`pybatfish/client/restv2helper.py`).
2. A temporary file can be created in `/data`, Batfish's storage folder.

The second check exists because of the read-only test above: with a read-only `/data` the API still
answered `/v2/version` and Docker showed `healthy`, while every snapshot upload failed. Checked on
30 Nov 2026: the storage probe alone, run in the image with `--read-only --user 1000:1000` and no tmpfs,
fails with `OSError: [Errno 30] Read-only file system: '/data/tmppn85dpua'` and exit code 1. With the final
compose file, `docker compose ps` shows `Up 15 seconds (healthy)`.

## Memory

- The JVM sizes its heap from the container limit: `-XX:MaxRAMPercentage=80` gives
  `MaxHeapSize = 3242196992` (about 3.0 GiB) in our 3.77 GiB Docker VM (`java -XX:+PrintFlagsFinal`).
- Measured with `docker stats --no-stream`: **418.6 MiB** after the one-file smoke test, **886.4 MiB** after
  the two issue #6 experiments (four 4-device snapshots in total).
- No `mem_limit` is set, so the JVM may grow towards about 80% of the Docker VM memory. The official docs give
  no memory figure. Plan for at least 2 GiB free for Docker; re-measure with T3 (8 devices, two snapshots).

## Smoke test (`tools/batfish_smoke.py`)

Fixture `tests/integration/fixtures/smoke/configs/r1.cfg` (one fictional router, RFC 5737 addresses),
30 Nov 2026, image digest and pybatfish as above:

```
fileParseStatus for ...\tests\integration\fixtures\smoke:
File_Name       Status  File_Format  Nodes
--------------  ------  -----------  ------
configs/r1.cfg  PASSED  CISCO_IOS    ['r1']
smoke: OK, all 1 file(s) PASSED
```
Exit code 0. Columns returned: `File_Name, Status, File_Format, Nodes` (matches PROJECT_SPEC section 6).

Negative run (a scratch copy, not committed) with the extra interface line
` ip ospf this-is-not-a-real-command 42`:

```
File_Name       Status                  File_Format  Nodes
--------------  ----------------------  -----------  ------
configs/r1.cfg  PARTIALLY_UNRECOGNIZED  CISCO_IOS    ['r1']
smoke: configs/r1.cfg: status PARTIALLY_UNRECOGNIZED, expected PASSED
```
Exit code 1. Other exit codes checked: a path that resolves outside the repository gives exit 2
(`smoke: snapshot path ... resolves outside ...`); Batfish not reachable (`--port 9`) gives exit 3.

Note: one unrecognised line makes the whole file `PARTIALLY_UNRECOGNIZED`, not `FAILED`. The gate (C1)
treats only `FAILED` as a missing device; unrecognised lines are handled by C3 through `parseWarning`.

## Per-run network names (issue #41, 3 Dec 2026)

Image `batfish/allinone@sha256:54cb0ed9…` (service `2026.08.27.3685`), pybatfish `2026.09.17.3748`.

**Problem.** The smoke tool used the fixed network `changetwin-smoke` and the experiments a fixed
`changetwin-experiments(-it)`. Two runs on one Batfish service then share one network and one snapshot name.

**What pybatfish does** (read from the installed `pybatfish/client/session.py`, version above):
`Session.set_network(name)` first asks for the network (`GET`); only on `404` does it create it (`POST`). Two
runs that start together can both see `404`, and the second `POST` fails.

**Probe** (a scratch script, not committed): two threads, each with its own `Session`, released together by a
barrier; both call `set_network("changetwin-collision-probe")`, then `init_snapshot(..., name="snap",
overwrite=True)` with different folders (`fixtures/smoke`, 1 file; `fixtures/experiments/no_core`, 4 files),
then `fileParseStatus`. Three rounds. Exception text is cut at 300 characters by the probe.

First attempt (`set_network` outside the probe's `try`), the second thread's `set_network` raised:
```
requests.exceptions.HTTPError: 400 Client Error: Bad Request for url: http://127.0.0.1:9996/v2/networks?name=changetwin-collision-probe. Network 'changetwin-collision-probe' already exists!
```
Second attempt (everything inside the `try`):
```
round 0: smoke: HTTPError: 400 Client Error: Bad Request for url: http://127.0.0.1:9996/v2/networks/changetwin-collision-probe/snapshots/snap. Error uploading snapshot: java.io.UncheckedIOException: java.nio.file.NoSuchFileException: /data/containers/networks/93f7bfc7-3e67-462e-98bb-cdd7c8c00f8e/original/c25hcF8yMDI2LTEyLTAyV
round 0: no_core: files=['configs/r1.cfg']
round 1: smoke: files=['configs/r1.cfg']
round 1: no_core: HTTPError: 404 Client Error: Not Found for url: http://127.0.0.1:9996/v2/networks/changetwin-collision-probe/snapshots/snap.
round 2: smoke: files=['configs/r1.cfg']
round 2: no_core: HTTPError: 404 Client Error: Not Found for url: http://127.0.0.1:9996/v2/networks/changetwin-collision-probe/snapshots/snap.
```
(The two `404` lines ended in `snap. ` with one trailing space, because the response body was empty; the
repository's `trailing-whitespace` pre-commit hook removes that space. Nothing else was changed.)

**Conclusions.**
1. A shared network fails in three ways: the create race (`already exists!`), an upload error
   (`NoSuchFileException`), and, worst, **a silent wrong answer**: in round 0 the `no_core` run (4 files) got
   the other run's table (`configs/r1.cfg`) with no error at all. A verdict computed that way would be about
   the wrong configs.
2. Fix: every run now uses `unique_network_name(prefix)` = `<prefix>-<first 12 hex digits of a UUID4>` and
   `temporary_network(session, prefix)`, which deletes the network when the block ends, also on failure
   (`tools/batfish_smoke.py`; the experiments use it through `experiment_session`).
3. `tests/integration/test_batfish_network.py` repeats the probe's shape with unique names: 3 rounds plus two
   concurrent smoke runs, `4 passed in 13.77s` (3 Dec); re-run on 4 Dec, same image, `4 passed in 18.55s`.
   Each run saw only its own files, and neither network was in `list_networks()` afterwards.
4. Still open (4 Dec): `tests/integration/test_networks_t1.py`, `_t2.py` and `_t3.py` (owner Owais, M1) still
   call `set_network("changetwin-t1"/"-t2"/"-t3")`. After the full `nox -s integration` run on 4 Dec,
   `list_networks()` returned `['changetwin-experiments-it', 'changetwin-smoke', 'changetwin-t1',
   'changetwin-t2', 'changetwin-t3']`: no `<prefix>-<hex>` network was left behind; the fixed names come from
   earlier runs and from those three tests. Their owner can switch them to `temporary_network`.

**Update (4 Dec 2026), point 4:** fixed by PR #50 (issue #49, owner Owais), merged (PR #50, 4 Dec 2026). In that PR the
`session` fixture of `test_networks_t1.py`, `_t2.py` and `_t3.py` replaces `bf.set_network("changetwin-t1")`
(and `-t2`, `-t3`) with `with temporary_network(bf, NETWORK_PREFIX):` around `init_snapshot`, so each module
gets its own network, deleted at module teardown (read from `gh pr diff 50`). The fixed-name networks already
on the shared Batfish from earlier runs are not removed by that change.

## trace_length definition (issue #6)

**Question.** `ml/features.md` feature 6 `trace_length` is copied from `result.json`
`rules[*].batfish.trace_hops`, one integer per rule. A rule produces several traces: two snapshots (old and
new), the `SUCCESS` and `FAILURE` runs of `reachability`, several flows (for example R6 has one destination
per router), and several traces per flow when there are equal-cost paths (every T2 rule has two paths).
Which one defines the number?

**What Batfish really returns** (experiment on 30 Nov 2026, image digest and pybatfish as above).
Topology: `r1` (guest LAN 192.0.2.0/24 on Gi0/2) → two equal-cost static paths via `r2a` and `r2b` → `r3`
(server LAN 203.0.113.0/24, ACL `SERVER_OUT` outbound). Old snapshot denies tcp/443 from 192.0.2.0/24 to
203.0.113.10; the new one adds a permit line above the deny. Start location
`@enter(r1[GigabitEthernet0/2])`, headers src 192.0.2.10, dst 203.0.113.10, tcp, dst port 443.
Output as printed by our script (`len(hops)` and node names extracted from each `Trace`):

```
=== reachability snapshot=old actions=SUCCESS: rows=0 columns=['Flow', 'Traces', 'TraceCount']
=== reachability snapshot=old actions=FAILURE: rows=1 columns=['Flow', 'Traces', 'TraceCount']
 row 0: TraceCount=2 len(Traces)=2 type=ListWrapper
   trace 0: disposition=DENIED_OUT len(hops)=3 nodes=['r1', 'r2a', 'r3']
   trace 1: disposition=DENIED_OUT len(hops)=3 nodes=['r1', 'r2b', 'r3']
=== reachability snapshot=new actions=SUCCESS: rows=1 columns=['Flow', 'Traces', 'TraceCount']
 row 0: TraceCount=2 len(Traces)=2 type=ListWrapper
   trace 0: disposition=DELIVERED_TO_SUBNET len(hops)=3 nodes=['r1', 'r2a', 'r3']
   trace 1: disposition=DELIVERED_TO_SUBNET len(hops)=3 nodes=['r1', 'r2b', 'r3']
=== reachability snapshot=new actions=FAILURE: rows=0 columns=['Flow', 'Traces', 'TraceCount']
=== differentialReachability new vs old: rows=1 columns=['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
 row 0 Snapshot_Traces: [('DELIVERED_TO_SUBNET', 3), ('DELIVERED_TO_SUBNET', 3)]
 row 0 Reference_Traces: [('DENIED_OUT', 3), ('DENIED_OUT', 3)]
```

One trace printed in full (new snapshot, `traceroute`): a trace is a disposition plus a list of hops, one hop
per device, each hop a list of steps:

```
DELIVERED_TO_SUBNET
1. node: r1
  RECEIVED(GigabitEthernet0/2)
  FORWARDED(Forwarded out interface: GigabitEthernet0/0 with resolved next-hop IP: 198.51.100.2, Routes: [static (Network: 203.0.113.0/24, Next Hop: ip 198.51.100.2)])
  TRANSMITTED(GigabitEthernet0/0)
2. node: r2a
  RECEIVED(GigabitEthernet0/0)
  FORWARDED(Forwarded out interface: GigabitEthernet0/1 with resolved next-hop IP: 198.51.100.10, Routes: [static (Network: 203.0.113.0/24, Next Hop: ip 198.51.100.10)])
  TRANSMITTED(GigabitEthernet0/1)
3. node: r3
  RECEIVED(GigabitEthernet0/0)
  FORWARDED(Forwarded out interface: GigabitEthernet0/2, Routes: [connected (Network: 203.0.113.0/24, Next Hop: interface GigabitEthernet0/2)])
  PERMITTED(SERVER_OUT (EGRESS_FILTER))
  TRANSMITTED(GigabitEthernet0/2)
  DELIVERED_TO_SUBNET(Output Interface: GigabitEthernet0/2, Resolved Next Hop IP: 203.0.113.10)
```

Second variant: the changed snapshot drops the same flow with an inbound ACL on `r1` Gi0/2
(compared with the delivering snapshot):

```
traceroute delivers row 0: TraceCount=2 [('DELIVERED_TO_SUBNET', 3, ['r1', 'r2a', 'r3']), ('DELIVERED_TO_SUBNET', 3, ['r1', 'r2b', 'r3'])]
traceroute ingress_drop row 0: TraceCount=1 [('DENIED_IN', 1, ['r1'])]
differentialReachability row 0: Snapshot_Traces=[('DENIED_IN', 1)] Reference_Traces=[('DELIVERED_TO_SUBNET', 3), ('DELIVERED_TO_SUBNET', 3)]
```

Facts we rely on: (1) `reachability` returns one row per flow, with `Traces` (one trace per path) and
`TraceCount`; (2) `len(trace.hops)` counts the devices the packet visited, first and last included;
(3) the count differs between snapshots when a change moves the drop point (3 vs 1 above), so the choice of
snapshot matters; (4) equal-cost paths give several traces for one flow.

**Proposed rule.**

> `trace_hops` (and so `trace_length`) = the **largest `len(trace.hops)`** over **every trace of every flow**
> returned by the rule's `reachability` queries (the `SUCCESS` run and the `FAILURE` run together) on the
> **new snapshot**. A hop is one device in the trace. If the new snapshot returned no trace for the rule,
> the value is 0.

Why:
- **New snapshot.** The change being ranked exists only in the new snapshot. Every old snapshot satisfies all
  six rules by construction (the validator enforces it), so old traces describe the unchanged path and would
  make the feature close to a copy of the rule identity. The new trace shows the effect of the change: for a
  DENY rule that now FAILs, how far the forbidden traffic now travels; for an ALLOW rule that now FAILs, how far
  the traffic gets before it is dropped (1 for a drop at the first router, as above).
- **Largest, over all traces and flows.** It gives one value per rule however many equal-cost paths, flows or
  action runs there are, and it does not depend on the order of rows or traces, which we have not verified to
  be stable and do not want to depend on. "First trace" would depend on that order.
- **Both action runs.** A flow can appear in the `SUCCESS` run, the `FAILURE` run, or (with equal-cost paths
  that behave differently) in both; taking both runs counts every trace the spec already asks M2 to record.
- **0 when there is no trace.** This only happens when the new snapshot could not be analysed for the rule
  (for example an UNKNOWN rule, as in the PROJECT_SPEC `result.json` example). Those rows are never FAIL, and
  M4 trains only on confirmed FAILs, so the ML "stop on missing value" rule is unaffected.

Follow-up outside M2: `ml/features.md` (owner Jahanzaib, M4) should copy this definition into feature 6.
The experiment configs were throw-away files in a scratch folder, not committed; the T1–T3 lab networks will
show whether paths of different length occur in one rule.

## Phase 1 experiments (task 3, 2 Dec 2026)

Seven experiments that measure the Batfish behaviour Phases 2 to 4 depend on. All of them ran on
2 Dec 2026 against image `batfish/allinone@sha256:54cb0ed94fd9a3c1ca0985f73e5be479e955cee9b9f6a6799b66be3364fd8e5c`
(service `2026.08.27.3685`) with pybatfish `2026.09.17.3748`; every script prints these versions on its first
line. The scripts are in `tools/experiments/`, and their fixtures are in
`tests/integration/fixtures/experiments/`. Every fixture is a copy of lab network T1 plus a declared list of
edits (`tools/experiments/common.py`), and `tests/unit/test_experiments.py` proves each committed fixture
equals "T1 plus exactly those edits". To rebuild the fixtures after a T1 change, run
`uv run python -m tools.experiments.common --write-fixtures`.

Each experiment is run with `uv run --group integration python -m tools.experiments.<script>` while
`docker compose up -d` is running. Each output block below is the script's output exactly as printed, with
nothing edited. `tests/integration/test_experiments.py` re-runs experiments 2 and 3 in `nox -s integration`,
so a different image or pybatfish fails CI instead of quietly making these notes wrong.

### Experiment 1: real IOS commands that Batfish flags (`exp1_candidates.py`)

**Method.** Each line is placed in its own copy of T1 `edge.cfg`, renamed to the candidate id (fixture
`hunt/`, one device per candidate), so one unrecognised line cannot disturb another. The script records
`fileParseStatus` and `parseWarning` for each file and classifies the line:
- `UNRECOGNIZED`: the file is `PARTIALLY_UNRECOGNIZED` and a warning is on the line.
- `WARNING_ONLY`: a warning is on the line, but the file still `PASSED`.
- `WARNING_ELSEWHERE`: there are warnings, but none on the line.
- `NOT_FLAGGED`: there are no warnings.

ACL lines go at the top of `GUEST_IN`, and the script asks `testFilters` what happens to the R1 packet
(10.1.10.10 to 10.1.200.10, tcp/443). Interface lines go on edge Gi0/1, and the script asks
`interfaceProperties` whether the interface is still active and still has `GUEST_IN`. OSPF lines are used with a
`router ospf 1` block added to the file. Lines `c01` to `c10` are **controls**: real lines included only to show
what Batfish accepts without any warning. They are not candidates.

**Cisco references (never typos).** Every line used as a candidate is documented on a Cisco IOS command
reference page. We checked the pages on 2 Dec 2026:

| Ids | Keyword | Cisco page and entry |
|---|---|---|
| a01, a03 to a06, a09 to a12, a14 | `log` with a user-defined cookie, `time-range`, `match-any`/`match-all` with TCP flags, `precedence`, `tos`, `ttl`, `fragments` | *Cisco IOS Security Command Reference: Commands M to R*, "pac key through port-misuse", entry **permit (IP)**, TCP form: `[ established { match-any \| match-all } { + \| - } flag-name \| precedence precedence \| tos tos \| ttl operator value \| log \| time-range time-range-name \| fragments \| log \| [user-defined-cookie] ]` (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/m1/sec-m1-cr-book/sec-cr-p1.html>) |
| a07, a08 | `option option-name` | same page and entry, **generic protocol form** `permit protocol source source-wildcard destination destination-wildcard [ option option-name ]`. The TCP form does not list `option`, so these two candidates are written as `permit ip`. |
| a02, a13 | `log-input [word]` | *Cisco IOS Security Command Reference: Commands A to C*, "aaa max-sessions through algorithm", entry **access-list (IP extended)**, TCP form lists `log-input [ word]` (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/a1/sec-a1-cr-book/sec-cr-a2.html>) |
| g03 | `access-list compiled` | same A to C page, entry **access-list compiled** |
| i01 | `ip inspect inspection-name {in \| out}` | *Commands D to L*, "ip inspect through ip security strip", entry **ip inspect** (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/d1/sec-d1-cr-book/sec-cr-i2.html>) |
| i02 | `ip admission` | *Commands D to L*, "icmp idle-timeout through ip http ezvpn", entry **ip admission** (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/d1/sec-d1-cr-book/sec-cr-i1.html>) |
| i03, g01, g02 | `ip policy route-map`, `ip route static bfd`, `ip route profile` | *Cisco IOS IP Routing: Protocol-Independent Command Reference*, "A through R", entries of the same names (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_pi/command/iri-cr-book/iri-cr-a1.html>) |
| o03 | `ip ospf database-filter all out` | *Cisco IOS IP Routing: OSPF Command Reference*, "A through ip ospf demand-circuit", entry of the same name (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_ospf/command/iro-cr-book/m_ospf-a1.html>) |
| o01, o02, o04 to o07 | `ip ospf flood-reduction`, `ip ospf ttl-security`, `ip ospf prefix-suppression`, `ip ospf resync-timeout`, `ip ospf lls`, `prefix-suppression` | *OSPF Command Reference*, "ip ospf fast-reroute per-prefix through R", entries of the same names (<https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_ospf/command/iro-cr-book/m_ospf-i1.html>) |
| o08, o09 | `ttl-security all-interfaces`, `maximum-paths` | **Not confirmed.** Neither has its own entry on the OSPF "ip ospf fast-reroute per-prefix through R" page (`ttl-security all-interfaces` is named there only as a related command). They are recorded but **never used as candidates** (a unit test enforces this). |

Run note: the first run on 2 Dec wrote a07 and a08 as `permit tcp ... eq 443 option ...`. Checking the
reference showed that `option` is documented only in the generic form, so the two lines were changed to
`permit ip ...` and experiment 1 was run again. Only the second run is quoted below. Its result for the other
38 lines is identical to the first run.

**Output** (`uv run --group integration python -m tools.experiments.exp1_candidates`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
snapshot exp1-hunt:
Id   Context         Line  Status                  Class              Candidate
---  --------------  ----  ----------------------  -----------------  -----------------------------------------------------------------------------
a01  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG
a02  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input GUESTTAG
a03  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS
a04  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS
a05  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-any +syn +ack
a06  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-all +syn -ack
a07  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option record-route
a08  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option any-options
a09  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 precedence 5
a10  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 tos max-reliability
a11  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl range 1 255
a12  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl eq 64
a13  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input
a14  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 fragments
i01  interface       22    PARTIALLY_UNRECOGNIZED  WARNING_ELSEWHERE  ip inspect GUEST_FW in
i02  interface       22    PARTIALLY_UNRECOGNIZED  WARNING_ELSEWHERE  ip admission GUEST_AUTH
i03  interface       22    PASSED                  WARNING_ONLY       ip policy route-map GUEST_PBR
o01  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf flood-reduction
o02  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf ttl-security hops 1
o03  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf database-filter all out
o04  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf prefix-suppression
o05  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf resync-timeout 40
o06  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf lls disable
o07  ospf            67    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       prefix-suppression
o08  ospf            67    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ttl-security all-interfaces hops 1
o09  ospf            67    PASSED                  WARNING_ONLY       maximum-paths 4
g01  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip route static bfd GigabitEthernet0/0 10.1.255.2
g02  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip route profile
g03  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       access-list compiled
c01  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 reflect GUESTREFLECT
c02  acl             37    PASSED                  NOT_FLAGGED        5 evaluate GUESTREFLECT
c03  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 dscp af11
c04  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 established
c05  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log
c06  interface       22    PASSED                  NOT_FLAGGED        ip verify unicast source reachable-via rx
c07  interface       22    PASSED                  NOT_FLAGGED        standby 1 ip 10.1.10.254
c08  ospf_interface  22    PASSED                  NOT_FLAGGED        ip ospf bfd
c09  global          65    PASSED                  NOT_FLAGGED        ip route 10.1.200.0 255.255.255.0 10.1.255.2 track 1
c10  ospf            67    PASSED                  NOT_FLAGGED        nsf
a01 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG' Comment='This syntax is unrecognized'
a01 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a02 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input GUESTTAG' Comment='This syntax is unrecognized'
a02 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a03 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS' Comment='This syntax is unrecognized'
a03 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a04 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS' Comment='This syntax is unrecognized'
a04 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a05 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-any +syn +ack' Comment='This syntax is unrecognized'
a05 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a06 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-all +syn -ack' Comment='This syntax is unrecognized'
a06 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a07 parseWarning Line=37 Text='5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option record-route' Comment='This syntax is unrecognized'
a07 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a08 parseWarning Line=37 Text='5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option any-options' Comment='This syntax is unrecognized'
a08 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a09 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 precedence 5' Comment='This syntax is unrecognized'
a09 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a10 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 tos max-reliability' Comment='This syntax is unrecognized'
a10 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a11 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl range 1 255' Comment='This syntax is unrecognized'
a11 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a12 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl eq 64' Comment='Batfish does not model packet TTLs'
a12 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a13 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input' Comment='Unsupported clause in extended access list: log-input'
a13 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a14 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 fragments' Comment='Unsupported clause in extended access list: fragments'
a14 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
i01 parseWarning Line=23 Text='no shutdown' Comment='This syntax is unrecognized'
i01 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
i02 parseWarning Line=23 Text='no shutdown' Comment='This syntax is unrecognized'
i02 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
i03 parseWarning Line=22 Text='policy route-map GUEST_PBR' Comment='PBR is not supported'
i03 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o01 parseWarning Line=22 Text='ip ospf flood-reduction' Comment='This syntax is unrecognized'
o01 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o02 parseWarning Line=22 Text='ip ospf ttl-security hops 1' Comment='This syntax is unrecognized'
o02 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o03 parseWarning Line=22 Text='ip ospf database-filter all out' Comment='This syntax is unrecognized'
o03 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o04 parseWarning Line=22 Text='ip ospf prefix-suppression' Comment='This syntax is unrecognized'
o04 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o05 parseWarning Line=22 Text='ip ospf resync-timeout 40' Comment='This syntax is unrecognized'
o05 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o06 parseWarning Line=22 Text='ip ospf lls disable' Comment='This syntax is unrecognized'
o06 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o07 parseWarning Line=67 Text='prefix-suppression' Comment='This syntax is unrecognized'
o08 parseWarning Line=67 Text='ttl-security all-interfaces hops 1' Comment='This syntax is unrecognized'
o09 parseWarning Line=67 Text='maximum-paths 4' Comment='This feature is not currently supported'
g01 parseWarning Line=65 Text='ip route static bfd GigabitEthernet0/0 10.1.255.2' Comment='This syntax is unrecognized'
g02 parseWarning Line=65 Text='ip route profile' Comment='This syntax is unrecognized'
g03 parseWarning Line=65 Text='access-list compiled' Comment='This syntax is unrecognized'
c01 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c02 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c03 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c04 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c05 testFilters R1: PERMIT | 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log
c06 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
c07 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
c08 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
summary (controls excluded): {'UNRECOGNIZED': ['a01', 'a02', 'a03', 'a04', 'a05', 'a06', 'a07', 'a08', 'a09', 'a10', 'a11', 'o01', 'o02', 'o03', 'o04', 'o05', 'o06', 'o07', 'o08', 'g01', 'g02', 'g03'], 'WARNING_ONLY': ['a12', 'a13', 'a14', 'i03', 'o09'], 'WARNING_ELSEWHERE': ['i01', 'i02']}
```

**Conclusions.**
1. **There are enough candidates, so no ADR is needed for the `incomplete_command` fallback.** 21 cited lines
   are `UNRECOGNIZED` with the warning on their own line: a01 to a11, o01 to o07, and g01 to g03. A further 4
   cited lines are `WARNING_ONLY`: a12, a13, a14 and i03. Demo cases 3 and 4 and the 10 `incomplete_command`
   cases can all be drawn from these.
2. **A flagged ACL line is dropped, not kept.** For every flagged permit (a01 to a14), `testFilters` matches the
   R1 packet on `10 deny ...`, not on the line we added. Compare the control c05 (`... eq 443 log`), which is
   recognised and gives `PERMIT | 5 permit ... log`. A flagged line therefore makes Batfish analyse a network in
   which the change is not there. This is exactly the false PASS the coverage gate exists to refuse (C3). The R1 packet
   (a TCP SYN with no IP options, precedence 0 and no fragment) matches the added line as IOS defines it for
   a01, a02, a05, a06 and a13, so for these five the DENY proves that the line was dropped. For a03 and a04 the
   match depends on the time range. For a07 to a12 and a14 the packet would not match the line even if it were
   understood, so their `testFilters` rows show only that the ACL still answers.
3. **`PASSED` does not mean understood.** a12 (`ttl eq 64`: "Batfish does not model packet TTLs"), a13
   (`log-input`: "Unsupported clause in extended access list: log-input"), a14 (`fragments`), i03 (`PBR is not
   supported`) and o09 leave the file `PASSED`, but they do raise a `parseWarning`, and a13's permit is dropped
   (conclusion 2). **C3 must use `parseWarning` (and `initIssues`), never only `fileParseStatus`.**
4. **Some warnings point at the wrong line.** For `ip inspect GUEST_FW in` (i01) and `ip admission GUEST_AUTH`
   (i02), the warning names the **next** line (`Line=23 Text='no shutdown'`), not the line itself (22).
   Experiment 2 shows that when the next line is `!`, no warning appears at all. **i01 and i02 are therefore not
   used as candidates.** M1's block mapping must not assume that the warned line is the culprit (see experiment 2).
5. **A silently mishandled control.** c01 (`... eq 443 reflect GUESTREFLECT`) gives no warning, yet
   `testFilters` matches the R1 packet on `10 deny`, not on the `reflect` permit. This is observed only. We have
   not yet established whether Batfish leaves out reflexive entries on purpose. It does not affect any rule in
   our lab, because no lab config uses `reflect`, but it is recorded as a known blind spot of C3 (no warning to
   catch it). The other controls behave as IOS would: c03 (`dscp af11`) and c04 (`established`) do not match a
   SYN packet with DSCP 0.
6. The OSPF interface candidates (o01 to o06) were tested on edge Gi0/1, which is not an OSPF interface in T1.
   Before a T2 or T3 case uses one, the case author re-checks it on a real OSPF interface. Placement can matter,
   as the foreign-line result in experiment 2 shows.

### Experiment 2: is `parseWarning.Line` the 1-based file line? (`exp2_line_numbers.py`)

**Method.** Fixture `lines/` is T1 `edge.cfg` with a multi-line banner, a blank line and six flagged lines from
experiment 1 placed at known points:
- a global line (`access-list compiled`);
- the last line of a block (`ip admission` at the end of Loopback0);
- an interface line (`ip ospf lls disable`);
- an ACL line (the log-cookie permit);
- `ip inspect` (expected on the next line);
- the last global line before `end` (`ip route profile`).

The script loads the file twice, once as committed (LF) and once as a CRLF copy in a temporary folder. For each
warning it compares `Text` with line number `Line` of the file, counted from 1. A second fixture,
`acl_foreign_line/`, puts an interface command as the first line of `GUEST_IN`. This repeats a mistake in an
early draft of the fixture, and the result is worth recording.

**Output** (`uv run --group integration python -m tools.experiments.exp2_line_numbers`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
LF parseWarning vs file:
Line  Text                                                                   File line (1-based)                                                    Match
----  ---------------------------------------------------------------------  ---------------------------------------------------------------------  -----
15    access-list compiled                                                   access-list compiled                                                   True
31    ip ospf lls disable                                                    ip ospf lls disable                                                    True
39    no shutdown                                                            no shutdown                                                            True
48    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  True
77    ip route profile                                                       ip route profile                                                       True
LF probe offsets: {'access-list compiled': 0, 'ip admission GUEST_AUTH': None, 'ip ospf lls disable': 0, '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG': 0, 'ip inspect GUEST_FW in': 1, 'ip route profile': 0}
CRLF parseWarning vs file:
Line  Text                                                                   File line (1-based)                                                    Match
----  ---------------------------------------------------------------------  ---------------------------------------------------------------------  -----
15    access-list compiled                                                   access-list compiled                                                   True
31    ip ospf lls disable                                                    ip ospf lls disable                                                    True
39    no shutdown                                                            no shutdown                                                            True
48    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  True
77    ip route profile                                                       ip route profile                                                       True
CRLF probe offsets: {'access-list compiled': 0, 'ip admission GUEST_AUTH': None, 'ip ospf lls disable': 0, '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG': 0, 'ip inspect GUEST_FW in': 1, 'ip route profile': 0}
acl_foreign_line parseWarning:
Line  Text                                                             Match
----  ---------------------------------------------------------------  -----
37    ip ospf lls disable                                              True
38    10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255            True
39    remark R2: guest may reach the internet on http and https        True
40    20 permit tcp 10.1.10.0 0.0.0.255 any eq www                     True
41    30 permit tcp 10.1.10.0 0.0.0.255 any eq 443                     True
42    remark anything else from guest is dropped by the implicit deny  True
acl_foreign_line testFilters R2: DENY | no-match
every warning matched its 1-based line: True
```

**Conclusions.**
1. **Yes. `parseWarning.Line` is the 1-based line number in the file, for both LF and CRLF.** Every warning's
   `Text` equals line number `Line` (counted from 1), and the banner and blank line do not shift the numbers.
   M1's block parser and C3 can share line numbers directly.
2. **But the line that is warned about is not always the one at fault.** `ip inspect` is reported on the next
   line (offset 1, `no shutdown`). `ip admission` as the last line of a block before `!` gives **no warning at
   all** (offset `None`), although experiment 1 shows it is flagged when another line follows it in the same
   block. For C3 this means two rules. First, a warning maps to the block that contains its `Line`. Second, a
   warning on the first line after a block also counts against the block before it, or more simply, such
   commands are never used as test candidates. The silent case cannot be caught from warnings. This is why
   experiment 1 excludes i01 and i02.
3. **One foreign line can disable the rest of an ACL.** In `acl_foreign_line`, the interface command placed
   inside `GUEST_IN` makes Batfish reject **every following line of the ACL** (lines 37 to 42 are all warned
   about), and the R2 packet then gets `DENY | no-match`, an empty ACL. Each of those lines lies inside the
   `GUEST_IN` block, so C3 maps every warning to the right block and the result is UNKNOWN, not a false verdict.
   This is checked by `test_non_acl_line_in_acl_rejects_the_rest_of_the_acl`.

### Experiment 3: `undefinedReferences` and an ACL applied but never defined (`exp3_undefined_refs.py`)

**Method.** Fixture `undefined_acl/` is T1 with ` ip access-group PAYROLL_GUARD out` on core Gi0/1 (towards dc,
on the R1 and R4 paths). No `PAYROLL_GUARD` exists anywhere.

**Output** (`uv run --group integration python -m tools.experiments.exp3_undefined_refs`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/core.cfg  PASSED  CISCO_IOS    ['core']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
parseWarning:
(no rows)
initIssues:
(no rows)
undefinedReferences columns: ['File_Name', 'Struct_Type', 'Ref_Name', 'Context', 'Lines']
undefinedReferences rows:
File_Name         Struct_Type  Ref_Name       Context                            Lines
----------------  -----------  -------------  ---------------------------------  ---------------------
configs/core.cfg  ipv4 acl     PAYROLL_GUARD  interface outgoing ip access-list  configs/core.cfg:[19]
parsed: [UndefinedRef(file='configs/core.cfg', struct_type='ipv4 acl', ref_name='PAYROLL_GUARD', context='interface outgoing ip access-list', lines=(19,))]
R1 reachability actions=SUCCESS rows=0 dispositions=[]
R1 reachability actions=FAILURE rows=1 dispositions=['DENIED_IN']
  TraceCount=1 traces=[('DENIED_IN', ['edge'])]
R4 reachability actions=SUCCESS rows=1 dispositions=['DELIVERED_TO_SUBNET']
  TraceCount=1 traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
R4 reachability actions=FAILURE rows=0 dispositions=[]
```

**Conclusions.**
1. **Columns:** `File_Name, Struct_Type, Ref_Name, Context, Lines`. `Lines` is a `FileLines` object
   (printed `configs/core.cfg:[19]`) whose line numbers are 1-based. Line 19 is the `ip access-group` line
   (checked in the integration test). PROJECT_SPEC section 6 asked for these columns to be confirmed.
2. **An undefined ACL is invisible to every parse check.** All files are `PASSED`, and there is no
   `parseWarning` and no `initIssues` row. Only `undefinedReferences` reports it. **C3 must read
   `undefinedReferences`.**
3. **Batfish lets traffic through an undefined ACL.** R4 is still `DELIVERED_TO_SUBNET` through core, with
   no FAILURE row. (We have not checked this against a Cisco reference; the point here is only what Batfish
   does.) The trace looks completely normal, so without C3
   this would be a confident PASS on an unchecked input. This makes it a valid fallback for demo case 4.

### Experiment 4: `reachability` with SUCCESS and FAILURE on T1 (`exp4_reachability.py`)

**Method.** R1 to R6 for T1 (flows in `common.T1_FLOWS`, from PROJECT_SPEC section 3 and
`networks/T1/README.md`), each run with `actions=SUCCESS` and with `actions=FAILURE`, on T1 as committed and on
the `permit` fixture (the demo permit at the top of `GUEST_IN`).

**Output** (`uv run --group integration python -m tools.experiments.exp4_reachability`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
reachability summary:
Snapshot     Rule  Action   Rows  Traces  Dispositions
-----------  ----  -------  ----  ------  -------------------
exp4-t1      R1    SUCCESS  0     0       -
exp4-t1      R1    FAILURE  1     1       DENIED_IN
exp4-t1      R2    SUCCESS  1     1       EXITS_NETWORK
exp4-t1      R2    FAILURE  0     0       -
exp4-t1      R3    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-t1      R3    FAILURE  0     0       -
exp4-t1      R4    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-t1      R4    FAILURE  0     0       -
exp4-t1      R5    SUCCESS  0     0       -
exp4-t1      R5    FAILURE  1     1       DENIED_IN
exp4-t1      R6    SUCCESS  1     1       ACCEPTED
exp4-t1      R6    FAILURE  0     0       -
exp4-permit  R1    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R1    FAILURE  0     0       -
exp4-permit  R2    SUCCESS  1     1       EXITS_NETWORK
exp4-permit  R2    FAILURE  0     0       -
exp4-permit  R3    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R3    FAILURE  0     0       -
exp4-permit  R4    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R4    FAILURE  0     0       -
exp4-permit  R5    SUCCESS  0     0       -
exp4-permit  R5    FAILURE  1     1       DENIED_IN
exp4-permit  R6    SUCCESS  1     1       ACCEPTED
exp4-permit  R6    FAILURE  0     0       -
exp4-t1 R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DENIED_IN', ['edge'])]
exp4-t1 R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp4-t1 R3 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-t1 R4 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-t1 R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp4-t1 R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('ACCEPTED', ['mgmt', 'core', 'edge'])]
exp4-permit R1 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['edge', 'core', 'dc'])]
exp4-permit R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp4-permit R3 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-permit R4 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-permit R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp4-permit R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('ACCEPTED', ['mgmt', 'core', 'edge'])]
dispositions seen with actions=SUCCESS: ['ACCEPTED', 'DELIVERED_TO_SUBNET', 'EXITS_NETWORK']
dispositions seen with actions=FAILURE: ['DENIED_IN']
```

**Conclusions.**
1. **T1 satisfies all six rules.** The DENY rules (R1, R5) have no SUCCESS row, and the ALLOW rules (R2, R3,
   R4, R6) have no FAILURE row. With the demo permit, R1 gains a SUCCESS row (`DELIVERED_TO_SUBNET` via
   edge, core, dc), which is exactly the FAIL that demo case 1 needs.
2. **Dispositions seen:** SUCCESS gave `ACCEPTED` (to a router's own address, R6), `DELIVERED_TO_SUBNET` and
   `EXITS_NETWORK` (R2 to the internet host). FAILURE gave `DENIED_IN`. Experiment 5 adds `INSUFFICIENT_INFO`.
3. **`reachability` returns example flows, not one row per destination.** R6 lists five loopbacks but returns
   one SUCCESS row (to 10.1.250.1). So "every destination reachable" for an ALLOW rule must be tested as **no
   FAILURE row**, not as one SUCCESS row per destination. This matches the spec's "ok" definition: any SUCCESS
   for DENY, and no FAILURE for ALLOW.
4. In every row the example flow uses the lowest address of the source subnet (for example `10.1.10.0`); the
   TCP and UDP flows use source port 49152, and the TCP flows are a SYN.

### Experiment 5: which disposition does a missing `core.cfg` give? (`exp5_missing_device.py`)

**Method.** Fixture `no_core/` is T1 without `core.cfg`. Fixture `permit_no_core/` is the demo case 1 shape:
the demo permit and no `core.cfg`. All six rules are run with both actions.

**Output** (`uv run --group integration python -m tools.experiments.exp5_missing_device`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
exp5-no-core fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
exp5-no-core initIssues:
(no rows)
exp5-permit-no-core fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
exp5-permit-no-core initIssues:
(no rows)
reachability summary:
Snapshot             Rule  Action   Rows  Traces  Dispositions
-------------------  ----  -------  ----  ------  -----------------
exp5-no-core         R1    SUCCESS  0     0       -
exp5-no-core         R1    FAILURE  1     1       DENIED_IN
exp5-no-core         R2    SUCCESS  1     1       EXITS_NETWORK
exp5-no-core         R2    FAILURE  0     0       -
exp5-no-core         R3    SUCCESS  0     0       -
exp5-no-core         R3    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core         R4    SUCCESS  0     0       -
exp5-no-core         R4    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core         R5    SUCCESS  0     0       -
exp5-no-core         R5    FAILURE  1     1       DENIED_IN
exp5-no-core         R6    SUCCESS  1     1       EXITS_NETWORK
exp5-no-core         R6    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R1    SUCCESS  0     0       -
exp5-permit-no-core  R1    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R2    SUCCESS  1     1       EXITS_NETWORK
exp5-permit-no-core  R2    FAILURE  0     0       -
exp5-permit-no-core  R3    SUCCESS  0     0       -
exp5-permit-no-core  R3    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R4    SUCCESS  0     0       -
exp5-permit-no-core  R4    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R5    SUCCESS  0     0       -
exp5-permit-no-core  R5    FAILURE  1     1       DENIED_IN
exp5-permit-no-core  R6    SUCCESS  1     1       EXITS_NETWORK
exp5-permit-no-core  R6    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DENIED_IN', ['edge'])]
exp5-no-core R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp5-no-core R3 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-no-core R4 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-no-core R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp5-no-core R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.2:22 TCP (SYN)] traces=[('EXITS_NETWORK', ['mgmt'])]
exp5-no-core R6 FAILURE TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['mgmt'])]
exp5-permit-no-core R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['edge'])]
exp5-permit-no-core R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp5-permit-no-core R3 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-permit-no-core R4 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-permit-no-core R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp5-permit-no-core R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.2:22 TCP (SYN)] traces=[('EXITS_NETWORK', ['mgmt'])]
exp5-permit-no-core R6 FAILURE TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['mgmt'])]
dispositions seen with actions=SUCCESS: ['EXITS_NETWORK']
dispositions seen with actions=FAILURE: ['DENIED_IN', 'INSUFFICIENT_INFO']
```

**Conclusions.**
1. **Confirmed: with the demo permit and no core, R1 ends in `INSUFFICIENT_INFO`** at edge (FAILURE, one
   trace). C1's "no traced flow ends in INSUFFICIENT_INFO" catches demo case 1 as designed.
2. **A missing file is not a parse problem.** `fileParseStatus` lists only the four files that exist, and
   `initIssues` is empty. C1 must compare the inventory's device list with the files, not look for a `FAILED`
   status.
3. **`INSUFFICIENT_INFO` is not always present.** Without the permit, R1 is `DENIED_IN` at edge before the
   packet reaches the missing router, so no `INSUFFICIENT_INFO` appears. C1's device check (every dependency
   device has a file) is what makes this UNKNOWN.
4. **Traffic to a missing router's own address looks like success.** R6 to core's loopback 10.1.250.2 gives
   `EXITS_NETWORK` in the **SUCCESS** set, because the address no longer belongs to any device in the snapshot.
   This would look "ok" to an ALLOW rule if C1's device check were missing. The device check prevents it.

### Experiment 6: `differentialReachability` on a T1 change (`exp6_differential.py`), input to ADR 0007

**Method.** The reference is T1 and the snapshot is the `permit` fixture. Five ways of bounding the question are
each run 3 times, and the client times `answer()`:
- `unbounded`;
- `guest_start` (the guest interface only);
- `guest_payroll` (the guest interface and destination 10.1.200.10);
- `zones` (every T1 zone interface, with sources and destinations limited to the zone subnets and the loopbacks:
  the ADR 0007 bound);
- `zones_max1` (`zones` with `maxTraces=1`).

The time includes the client round trip on this laptop and is indicative only.

**Output** (`uv run --group integration python -m tools.experiments.exp6_differential`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
unbounded columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
unbounded flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
guest_start columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
guest_start flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
guest_payroll columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
guest_payroll flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
zones columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
zones flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
zones_max1 columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
zones_max1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
differentialReachability exp6-permit vs exp6-t1:
Variant        Rows  min_s  max_s
-------------  ----  -----  -----
unbounded      1     1.123  2.683
guest_start    1     0.261  0.946
guest_payroll  1     0.328  0.623
zones          1     0.437  1.102
zones_max1     1     0.38   0.424
```

**Conclusions.**
1. **Columns:** `Flow, Snapshot_Traces, Snapshot_TraceCount, Reference_Traces, Reference_TraceCount`.
2. **One row per changed flow, even unbounded.** The demo permit changes one flow class, and every variant
   returns exactly one row (`DELIVERED_TO_SUBNET`, 3 hops, against `DENIED_IN`, 1 hop). The representative
   source depends on the bound: `10.1.10.2` unbounded, and `10.1.10.0` when the source is limited to the zone
   subnets. So ADR 0007 must count changed flows by rows and must not compare flow addresses between bounds.
3. **`maxTraces=1` made no visible difference here**, because each side already had one trace. Its effect on
   equal-cost paths (T2) still has to be measured on T2.
4. **Time on T1:** every bounded variant answered within about 0.26 to 1.1 s, and unbounded within about 1.1 to
   2.7 s (best and worst of 3). On T1, bounding the question is not needed for speed.
   ADR 0007 keeps the zone bound for clarity of the report, and the T4 sizes (ADR 0011) will show whether it is
   needed for speed.

### Experiment 7: `testFilters` / `searchFilters` and the matching ACL line (`exp7_filters.py`), input to ADR 0006

**Method.** On three snapshots, T1, `permit` and `permit_log_cookie` (the permit with `log GUESTTAG`, which
experiment 1 found unrecognised), the script runs:
- `testFilters` on edge `GUEST_IN` with the R1 packet;
- `searchFilters` for any permitted guest packet to 10.1.200.10.

**Output** (`uv run --group integration python -m tools.experiments.exp7_filters`, exit code 0):

```
versions: {'Batfish': '2026.08.27.3685', 'pybatfish': '2026.09.17.3748'}
exp7-t1 testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-t1 testFilters R1 packet: [('DENY', '10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255')]
exp7-t1 testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-t1 searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-t1 searchFilters permit guest->payroll: rows=0 []
exp7-permit testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit testFilters R1 packet: [('PERMIT', '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443')]
exp7-permit testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit searchFilters permit guest->payroll: rows=1 [('PERMIT', '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443')]
exp7-permit searchFilters Flow: start=edge [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit-log-cookie testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit-log-cookie testFilters R1 packet: [('DENY', '10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255')]
exp7-permit-log-cookie testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit-log-cookie searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit-log-cookie searchFilters permit guest->payroll: rows=0 []
```

**Conclusions.**
1. **Yes, both questions name the matching line.** Columns: `Node, Filter_Name, Flow, Action, Line_Content,
   Trace`. On `permit`, `testFilters` gives `PERMIT | 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443`,
   the exact line responsible for the R1 FAIL. ADR 0006 can name the root-cause line from `Line_Content`.
2. `searchFilters` with `action="permit"` returns no row when nothing is permitted (T1), and one example flow
   with its line when something is (`permit`).
3. **On an unrecognised line, the filter questions report the wrong root cause.** On `permit_log_cookie`,
   `testFilters` names `10 deny ...`, and `searchFilters` finds nothing, because the line was dropped. A
   root-cause or verified-fix step (ADR 0006) must therefore run **only after the gate has passed the rule**.
   If it ran without the gate, it would "explain" a network that does not contain the change.

## Batfish test build `test-2026.12.02.3951` (issue #40, 4 Dec 2026)

**Why a test build.** The Trivy image-scan gate added in PR #35 (fixable HIGH and CRITICAL fail the job) fails
on the last official release, `batfish/allinone@sha256:54cb0ed9…` (Batfish 2026.08.27.3685), with 1,290
findings (issue #40). No newer official release existed on 4 Dec 2026. The lead chose on 2 Dec 2026 to try the
Batfish test build. `docker-compose.yml` now pins it. **Plan:** move back to the next official
`batfish/allinone` release when one is published, re-running this section's checks on it. The pin in
"Pinned versions (checked 30 Nov 2026)" above is the record of that date and is left as it was.

| Item | Value | How it was obtained (4 Dec 2026) |
|---|---|---|
| Image (OCI index digest) | `batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b` | `docker pull batfish/allinone:test-2026.12.02.3951` (`Digest: sha256:a399e6db…`) and `docker buildx imagetools inspect batfish/allinone:test-2026.12.02.3951` |
| linux/amd64 manifest | `sha256:2898e4e43d79584fc5be7814c76a38255c63d200e3834a4d790b836b937070af` | same `imagetools inspect` output |
| linux/arm64 manifest | `sha256:1d04725c2e9b30ec84a6efaa9f9939c8047b7d80a6c2d0920e2cad17d8437dd7` | same |
| Image created | `2026-12-02T13:01:50.975615803Z` | `docker image inspect --format '{{.Created}}'` |
| Labels | `org.batfish.batfish-version=2026.12.02.3951`, `org.batfish.batfish-tag=f49383f`, `org.batfish.pybatfish-tag=b289ed2`, base `ubuntu 26.04` | `docker image inspect --format '{{json .Config.Labels}}'` |
| Java in the image | `openjdk version "25.0.5.1" 2026-11-17` | `java -version` inside the image |
| Python in the image | `Python 3.14.4` at `/opt/venv/bin/python3` (used by the healthcheck) | `which python3; python3 --version` inside the image |
| pybatfish bundled in the image | `2026.12.2.3951` (not published on PyPI) | `pip show pybatfish` inside the image |
| pybatfish bundled in the old image | `2026.8.27.3685` | `pip show pybatfish` inside `sha256:54cb0ed9…` |
| pybatfish on PyPI | newest `2026.9.17.3748`; last five releases `2024.7.10.1530, 2024.7.22.1569, 2025.7.7.2423, 2026.8.19.3660, 2026.9.17.3748` | `https://pypi.org/pypi/pybatfish/json` |

**pybatfish pairing.** The client stays `pybatfish==2026.9.17.3748`, the newest release on PyPI, so `uv.lock`
does not change. The image's own client, `2026.12.2.3951`, is built from the same test commit but is not on PyPI,
so uv cannot pin it. With the old image the client (`2026.9.17.3748`) was also newer than the service
(`2026.08.27.3685`), so a client and service from different builds is not new. Whether this pair works is
decided by `nox -s integration` on the new image (see "Results on this image" below).

**Compose settings still fit.** `wrapper.sh` in the new image starts Batfish with exactly the java line that
`docker-compose.yml` uses as its `entrypoint` (`-XX:-UseCompressedOops -XX:+UseContainerSupport
-XX:MaxRAMPercentage=80 -Dlog4j.configurationFile=log4j2.yaml -cp allinone-bundle.jar org.batfish.allinone.Main
-runclient false -loglevel warn -coordinatorargs "-templatedirs questions -containerslocation /data/containers"`).
`id ubuntu` gives `uid=1000(ubuntu) gid=1000(ubuntu)`, so `user: "1000:1000"` is unchanged. `Entrypoint` is
`["./wrapper.sh"]`, `Cmd` is `null`, `HOME=/data`, as before.

**Trivy gate, run locally.** Trivy 0.76.2 Windows release (`trivy_0.76.2_windows-64bit.zip`, checked with
`sha256sum --check` against the release's `trivy_0.76.2_checksums.txt`: `trivy_0.76.2_windows-64bit.zip: OK`),
with the flags of the PR #35 `image-scan` job:
`trivy image --image-src remote --platform linux/amd64 --scanners vuln --ignore-unfixed --severity HIGH,CRITICAL
--exit-code 1 --no-progress --timeout 20m batfish/allinone@sha256:a399e6db…`. Exit code 1. Every target row
in the report summary is `0` except one:
```
Python (python-pkg)
===================
Total: 1 (HIGH: 1, CRITICAL: 0)

┌────────────┬────────────────┬──────────┬────────┬───────────────────┬───────────────┬────────────────────────────────────────────────────────┐
│  Library   │ Vulnerability  │ Severity │ Status │ Installed Version │ Fixed Version │                         Title                          │
├────────────┼────────────────┼──────────┼────────┼───────────────────┼───────────────┼────────────────────────────────────────────────────────┤
│ setuptools │ CVE-2025-47273 │ HIGH     │ fixed  │ 70.3.0            │ 78.1.1        │ setuptools: Path Traversal Vulnerability in setuptools │
│            │                │          │        │                   │               │ PackageIndex                                           │
│            │                │          │        │                   │               │ https://avd.aquasec.com/nvd/cve-2025-47273             │
└────────────┴────────────────┴──────────┴────────┴───────────────────┴───────────────┴────────────────────────────────────────────────────────┘
```
The run also printed
`WARN Third-party SBOM may lead to inaccurate vulnerability detection`.

**Where that finding comes from.** The same scan with `--format json` gives
`PkgID setuptools@70.3.0`, `PURL pkg:pypi/setuptools@70.3.0`, `PkgPath None` (no file path), layer
`sha256:cee5e396…`. Inside the image, the only file that names `setuptools@70.3.0` is
`/opt/venv/lib/python3.14/site-packages/pip/_vendor/bom.cdx.json`, the CycloneDX SBOM shipped with pip 26.3
(`pip 26.3 from /opt/venv/lib/python3.14/site-packages/pip (python 3.14)`). pip vendors only `pkg_resources`
from setuptools (`pip/_vendor/pkg_resources/` holds `LICENSE`, `__init__.py`). The installed setuptools is
`84.2.1`, there is a `/usr/share/python-wheels/setuptools-78.1.1-py3-none-any.whl`, and `find / -xdev -name
package_index.py` finds nothing. CVE-2025-47273 is titled "Path Traversal Vulnerability in setuptools
PackageIndex". This is input for the `.trivyignore` entry that PR #35 plans (owner Huzaifa, reviewed by the
lead); it is not a decision.

**Results on this image (4 Dec 2026).** On 4 Dec 2026 the lead's coordinator replaced the shared Batfish on
`127.0.0.1:9996` with this image (container `m2-batfish-image-batfish-1`, image id `a399e6dbb7cc`, healthy).
The client was `pybatfish==2026.9.17.3748` from `uv.lock`. The Batfish service was shared with other agents'
`nox` runs while these checks ran.

- `nox -s integration` (T1, T2, T3, smoke, experiments 2 and 3), run by the coordinator before PR #47 was
  merged into this branch: `37 passed, 681 deselected in 231.34s (0:03:51)`, exit code 0
  (log `E:/dev-cache/coord-pr48-int.log`). The run after the merge is in the PR #48 description.
- The seven `tools/experiments` scripts, re-run after merging PR #47 (so each run used its own network,
  `changetwin-experiments-<12 hex digits>`, deleted at the end). Each exited with code 0. The outputs are
  quoted below exactly as printed, from the `network:` line on; the lines before it are uv creating the
  virtual environment.

**Experiment 1** (`uv run --group integration python -m tools.experiments.exp1_candidates`, exit code 0):

```
network: changetwin-experiments-234d05bf1f9d
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
snapshot exp1-hunt:
Id   Context         Line  Status                  Class              Candidate
---  --------------  ----  ----------------------  -----------------  -----------------------------------------------------------------------------
a01  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG
a02  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input GUESTTAG
a03  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS
a04  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS
a05  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-any +syn +ack
a06  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-all +syn -ack
a07  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option record-route
a08  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option any-options
a09  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 precedence 5
a10  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 tos max-reliability
a11  acl             37    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl range 1 255
a12  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl eq 64
a13  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input
a14  acl             37    PASSED                  WARNING_ONLY       5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 fragments
i01  interface       22    PARTIALLY_UNRECOGNIZED  WARNING_ELSEWHERE  ip inspect GUEST_FW in
i02  interface       22    PARTIALLY_UNRECOGNIZED  WARNING_ELSEWHERE  ip admission GUEST_AUTH
i03  interface       22    PASSED                  WARNING_ONLY       ip policy route-map GUEST_PBR
o01  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf flood-reduction
o02  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf ttl-security hops 1
o03  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf database-filter all out
o04  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf prefix-suppression
o05  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf resync-timeout 40
o06  ospf_interface  22    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip ospf lls disable
o07  ospf            67    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       prefix-suppression
o08  ospf            67    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ttl-security all-interfaces hops 1
o09  ospf            67    PASSED                  WARNING_ONLY       maximum-paths 4
g01  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip route static bfd GigabitEthernet0/0 10.1.255.2
g02  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       ip route profile
g03  global          65    PARTIALLY_UNRECOGNIZED  UNRECOGNIZED       access-list compiled
c01  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 reflect GUESTREFLECT
c02  acl             37    PASSED                  NOT_FLAGGED        5 evaluate GUESTREFLECT
c03  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 dscp af11
c04  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 established
c05  acl             37    PASSED                  NOT_FLAGGED        5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log
c06  interface       22    PASSED                  NOT_FLAGGED        ip verify unicast source reachable-via rx
c07  interface       22    PASSED                  NOT_FLAGGED        standby 1 ip 10.1.10.254
c08  ospf_interface  22    PASSED                  NOT_FLAGGED        ip ospf bfd
c09  global          65    PASSED                  NOT_FLAGGED        ip route 10.1.200.0 255.255.255.0 10.1.255.2 track 1
c10  ospf            67    PASSED                  NOT_FLAGGED        nsf
a01 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG' Comment='This syntax is unrecognized'
a01 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a02 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input GUESTTAG' Comment='This syntax is unrecognized'
a02 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a03 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS' Comment='This syntax is unrecognized'
a03 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a04 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 time-range WORKHOURS' Comment='This syntax is unrecognized'
a04 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a05 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-any +syn +ack' Comment='This syntax is unrecognized'
a05 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a06 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 match-all +syn -ack' Comment='This syntax is unrecognized'
a06 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a07 parseWarning Line=37 Text='5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option record-route' Comment='This syntax is unrecognized'
a07 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a08 parseWarning Line=37 Text='5 permit ip 10.1.10.0 0.0.0.255 host 10.1.200.10 option any-options' Comment='This syntax is unrecognized'
a08 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a09 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 precedence 5' Comment='This syntax is unrecognized'
a09 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a10 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 tos max-reliability' Comment='This syntax is unrecognized'
a10 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a11 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl range 1 255' Comment='This syntax is unrecognized'
a11 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a12 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 ttl eq 64' Comment='Batfish does not model packet TTLs'
a12 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a13 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input' Comment='Unsupported clause in extended access list: log-input'
a13 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
a14 parseWarning Line=37 Text='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 fragments' Comment='Unsupported clause in extended access list: fragments'
a14 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
i01 parseWarning Line=23 Text='no shutdown' Comment='This syntax is unrecognized'
i01 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
i02 parseWarning Line=23 Text='no shutdown' Comment='This syntax is unrecognized'
i02 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
i03 parseWarning Line=22 Text='policy route-map GUEST_PBR' Comment='PBR is not supported'
i03 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o01 parseWarning Line=22 Text='ip ospf flood-reduction' Comment='This syntax is unrecognized'
o01 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o02 parseWarning Line=22 Text='ip ospf ttl-security hops 1' Comment='This syntax is unrecognized'
o02 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o03 parseWarning Line=22 Text='ip ospf database-filter all out' Comment='This syntax is unrecognized'
o03 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o04 parseWarning Line=22 Text='ip ospf prefix-suppression' Comment='This syntax is unrecognized'
o04 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o05 parseWarning Line=22 Text='ip ospf resync-timeout 40' Comment='This syntax is unrecognized'
o05 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o06 parseWarning Line=22 Text='ip ospf lls disable' Comment='This syntax is unrecognized'
o06 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
o07 parseWarning Line=67 Text='prefix-suppression' Comment='This syntax is unrecognized'
o08 parseWarning Line=67 Text='ttl-security all-interfaces hops 1' Comment='This syntax is unrecognized'
o09 parseWarning Line=67 Text='maximum-paths 4' Comment='This feature is not currently supported'
g01 parseWarning Line=65 Text='ip route static bfd GigabitEthernet0/0 10.1.255.2' Comment='This syntax is unrecognized'
g02 parseWarning Line=65 Text='ip route profile' Comment='This syntax is unrecognized'
g03 parseWarning Line=65 Text='access-list compiled' Comment='This syntax is unrecognized'
c01 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c02 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c03 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c04 testFilters R1: DENY | 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255
c05 testFilters R1: PERMIT | 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log
c06 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
c07 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
c08 Gi0/1 Active=True Incoming_Filter_Name=GUEST_IN
summary (controls excluded): {'UNRECOGNIZED': ['a01', 'a02', 'a03', 'a04', 'a05', 'a06', 'a07', 'a08', 'a09', 'a10', 'a11', 'o01', 'o02', 'o03', 'o04', 'o05', 'o06', 'o07', 'o08', 'g01', 'g02', 'g03'], 'WARNING_ONLY': ['a12', 'a13', 'a14', 'i03', 'o09'], 'WARNING_ELSEWHERE': ['i01', 'i02']}
```

**Experiment 2** (`uv run --group integration python -m tools.experiments.exp2_line_numbers`, exit code 0):

```
network: changetwin-experiments-0a1dce7b45e1
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
LF parseWarning vs file:
Line  Text                                                                   File line (1-based)                                                    Match
----  ---------------------------------------------------------------------  ---------------------------------------------------------------------  -----
15    access-list compiled                                                   access-list compiled                                                   True
31    ip ospf lls disable                                                    ip ospf lls disable                                                    True
39    no shutdown                                                            no shutdown                                                            True
48    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  True
77    ip route profile                                                       ip route profile                                                       True
LF probe offsets: {'access-list compiled': 0, 'ip admission GUEST_AUTH': None, 'ip ospf lls disable': 0, '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG': 0, 'ip inspect GUEST_FW in': 1, 'ip route profile': 0}
CRLF parseWarning vs file:
Line  Text                                                                   File line (1-based)                                                    Match
----  ---------------------------------------------------------------------  ---------------------------------------------------------------------  -----
15    access-list compiled                                                   access-list compiled                                                   True
31    ip ospf lls disable                                                    ip ospf lls disable                                                    True
39    no shutdown                                                            no shutdown                                                            True
48    5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG  True
77    ip route profile                                                       ip route profile                                                       True
CRLF probe offsets: {'access-list compiled': 0, 'ip admission GUEST_AUTH': None, 'ip ospf lls disable': 0, '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG': 0, 'ip inspect GUEST_FW in': 1, 'ip route profile': 0}
acl_foreign_line parseWarning:
Line  Text                                                             Match
----  ---------------------------------------------------------------  -----
37    ip ospf lls disable                                              True
38    10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255            True
39    remark R2: guest may reach the internet on http and https        True
40    20 permit tcp 10.1.10.0 0.0.0.255 any eq www                     True
41    30 permit tcp 10.1.10.0 0.0.0.255 any eq 443                     True
42    remark anything else from guest is dropped by the implicit deny  True
acl_foreign_line testFilters R2: DENY | no-match
every warning matched its 1-based line: True
```

**Experiment 3** (`uv run --group integration python -m tools.experiments.exp3_undefined_refs`, exit code 0):

```
network: changetwin-experiments-c1528824c735
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/core.cfg  PASSED  CISCO_IOS    ['core']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
parseWarning:
(no rows)
initIssues:
(no rows)
undefinedReferences columns: ['File_Name', 'Struct_Type', 'Ref_Name', 'Context', 'Lines']
undefinedReferences rows:
File_Name         Struct_Type  Ref_Name       Context                            Lines
----------------  -----------  -------------  ---------------------------------  ---------------------
configs/core.cfg  ipv4 acl     PAYROLL_GUARD  interface outgoing ip access-list  configs/core.cfg:[19]
parsed: [UndefinedRef(file='configs/core.cfg', struct_type='ipv4 acl', ref_name='PAYROLL_GUARD', context='interface outgoing ip access-list', lines=(19,))]
R1 reachability actions=SUCCESS rows=0 dispositions=[]
R1 reachability actions=FAILURE rows=1 dispositions=['DENIED_IN']
  TraceCount=1 traces=[('DENIED_IN', ['edge'])]
R4 reachability actions=SUCCESS rows=1 dispositions=['DELIVERED_TO_SUBNET']
  TraceCount=1 traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
R4 reachability actions=FAILURE rows=0 dispositions=[]
```

**Experiment 4** (`uv run --group integration python -m tools.experiments.exp4_reachability`, exit code 0):

```
network: changetwin-experiments-6981d3f00229
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
reachability summary:
Snapshot     Rule  Action   Rows  Traces  Dispositions
-----------  ----  -------  ----  ------  -------------------
exp4-t1      R1    SUCCESS  0     0       -
exp4-t1      R1    FAILURE  1     1       DENIED_IN
exp4-t1      R2    SUCCESS  1     1       EXITS_NETWORK
exp4-t1      R2    FAILURE  0     0       -
exp4-t1      R3    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-t1      R3    FAILURE  0     0       -
exp4-t1      R4    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-t1      R4    FAILURE  0     0       -
exp4-t1      R5    SUCCESS  0     0       -
exp4-t1      R5    FAILURE  1     1       DENIED_IN
exp4-t1      R6    SUCCESS  1     1       ACCEPTED
exp4-t1      R6    FAILURE  0     0       -
exp4-permit  R1    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R1    FAILURE  0     0       -
exp4-permit  R2    SUCCESS  1     1       EXITS_NETWORK
exp4-permit  R2    FAILURE  0     0       -
exp4-permit  R3    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R3    FAILURE  0     0       -
exp4-permit  R4    SUCCESS  1     1       DELIVERED_TO_SUBNET
exp4-permit  R4    FAILURE  0     0       -
exp4-permit  R5    SUCCESS  0     0       -
exp4-permit  R5    FAILURE  1     1       DENIED_IN
exp4-permit  R6    SUCCESS  1     1       ACCEPTED
exp4-permit  R6    FAILURE  0     0       -
exp4-t1 R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DENIED_IN', ['edge'])]
exp4-t1 R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp4-t1 R3 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-t1 R4 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-t1 R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp4-t1 R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('ACCEPTED', ['mgmt', 'core', 'edge'])]
exp4-permit R1 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['edge', 'core', 'dc'])]
exp4-permit R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp4-permit R3 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-permit R4 SUCCESS TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DELIVERED_TO_SUBNET', ['acc', 'core', 'dc'])]
exp4-permit R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp4-permit R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('ACCEPTED', ['mgmt', 'core', 'edge'])]
dispositions seen with actions=SUCCESS: ['ACCEPTED', 'DELIVERED_TO_SUBNET', 'EXITS_NETWORK']
dispositions seen with actions=FAILURE: ['DENIED_IN']
```

**Experiment 5** (`uv run --group integration python -m tools.experiments.exp5_missing_device`, exit code 0):

```
network: changetwin-experiments-f1218cd284c3
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
exp5-no-core fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
exp5-no-core initIssues:
(no rows)
exp5-permit-no-core fileParseStatus:
File_Name         Status  File_Format  Nodes
----------------  ------  -----------  --------
configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
exp5-permit-no-core initIssues:
(no rows)
reachability summary:
Snapshot             Rule  Action   Rows  Traces  Dispositions
-------------------  ----  -------  ----  ------  -----------------
exp5-no-core         R1    SUCCESS  0     0       -
exp5-no-core         R1    FAILURE  1     1       DENIED_IN
exp5-no-core         R2    SUCCESS  1     1       EXITS_NETWORK
exp5-no-core         R2    FAILURE  0     0       -
exp5-no-core         R3    SUCCESS  0     0       -
exp5-no-core         R3    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core         R4    SUCCESS  0     0       -
exp5-no-core         R4    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core         R5    SUCCESS  0     0       -
exp5-no-core         R5    FAILURE  1     1       DENIED_IN
exp5-no-core         R6    SUCCESS  1     1       EXITS_NETWORK
exp5-no-core         R6    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R1    SUCCESS  0     0       -
exp5-permit-no-core  R1    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R2    SUCCESS  1     1       EXITS_NETWORK
exp5-permit-no-core  R2    FAILURE  0     0       -
exp5-permit-no-core  R3    SUCCESS  0     0       -
exp5-permit-no-core  R3    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R4    SUCCESS  0     0       -
exp5-permit-no-core  R4    FAILURE  1     1       INSUFFICIENT_INFO
exp5-permit-no-core  R5    SUCCESS  0     0       -
exp5-permit-no-core  R5    FAILURE  1     1       DENIED_IN
exp5-permit-no-core  R6    SUCCESS  1     1       EXITS_NETWORK
exp5-permit-no-core  R6    FAILURE  1     1       INSUFFICIENT_INFO
exp5-no-core R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('DENIED_IN', ['edge'])]
exp5-no-core R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp5-no-core R3 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-no-core R4 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-no-core R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp5-no-core R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.2:22 TCP (SYN)] traces=[('EXITS_NETWORK', ['mgmt'])]
exp5-no-core R6 FAILURE TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['mgmt'])]
exp5-permit-no-core R1 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['edge'])]
exp5-permit-no-core R2 SUCCESS TraceCount=1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->198.51.100.10:80 TCP (SYN)] traces=[('EXITS_NETWORK', ['edge'])]
exp5-permit-no-core R3 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.201.53:53 UDP] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-permit-no-core R4 FAILURE TraceCount=1 flow=start=acc interface=GigabitEthernet0/1 [10.1.20.0:49152->10.1.200.10:443 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['acc'])]
exp5-permit-no-core R5 FAILURE TraceCount=1 flow=start=edge interface=GigabitEthernet0/3 [10.1.30.0->10.1.20.0 ICMP (type=8, code=0)] traces=[('DENIED_IN', ['edge'])]
exp5-permit-no-core R6 SUCCESS TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.2:22 TCP (SYN)] traces=[('EXITS_NETWORK', ['mgmt'])]
exp5-permit-no-core R6 FAILURE TraceCount=1 flow=start=mgmt interface=GigabitEthernet0/1 [10.1.99.0:49152->10.1.250.1:22 TCP (SYN)] traces=[('INSUFFICIENT_INFO', ['mgmt'])]
dispositions seen with actions=SUCCESS: ['EXITS_NETWORK']
dispositions seen with actions=FAILURE: ['DENIED_IN', 'INSUFFICIENT_INFO']
```

**Experiment 6** (`uv run --group integration python -m tools.experiments.exp6_differential`, exit code 0):

```
network: changetwin-experiments-5ec73a075e79
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
unbounded columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
unbounded flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
guest_start columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
guest_start flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
guest_payroll columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
guest_payroll flow=start=edge interface=GigabitEthernet0/1 [10.1.10.2:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
zones columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
zones flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
zones_max1 columns: ['Flow', 'Snapshot_Traces', 'Snapshot_TraceCount', 'Reference_Traces', 'Reference_TraceCount']
zones_max1 flow=start=edge interface=GigabitEthernet0/1 [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)] Snapshot_TraceCount=1 [('DELIVERED_TO_SUBNET', 3)] Reference_TraceCount=1 [('DENIED_IN', 1)]
differentialReachability exp6-permit vs exp6-t1:
Variant        Rows  min_s  max_s
-------------  ----  -----  -----
unbounded      1     1.932  5.391
guest_start    1     1.524  1.859
guest_payroll  1     2.236  2.846
zones          1     1.197  2.344
zones_max1     1     1.347  1.864
```

**Experiment 7** (`uv run --group integration python -m tools.experiments.exp7_filters`, exit code 0):

```
network: changetwin-experiments-8f4d0f88fd95
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
exp7-t1 testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-t1 testFilters R1 packet: [('DENY', '10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255')]
exp7-t1 testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-t1 searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-t1 searchFilters permit guest->payroll: rows=0 []
exp7-permit testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit testFilters R1 packet: [('PERMIT', '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443')]
exp7-permit testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit searchFilters permit guest->payroll: rows=1 [('PERMIT', '5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443')]
exp7-permit searchFilters Flow: start=edge [10.1.10.0:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit-log-cookie testFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit-log-cookie testFilters R1 packet: [('DENY', '10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255')]
exp7-permit-log-cookie testFilters Flow: start=edge [10.1.10.10:49152->10.1.200.10:443 TCP (SYN)]
exp7-permit-log-cookie searchFilters columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
exp7-permit-log-cookie searchFilters permit guest->payroll: rows=0 []
```

**Same and different, compared with "Phase 1 experiments" (old image `sha256:54cb0ed9…`, Batfish
2026.08.27.3685).** Each new output was compared line by line with the block recorded above
(`diff --strip-trailing-cr`, after removing the new `network:` line, which the old scripts did not print).
- **Different in every experiment:** only the first line, `versions: {'Batfish': '2026.12.02.3951', ...}`
  instead of `'2026.08.27.3685'`. The pybatfish version is the same.
- **Experiments 1, 2, 3, 4, 5 and 7: every other line is identical.** Same parse statuses, the same
  `parseWarning` lines, texts and comments, the same `testFilters`/`searchFilters` actions and matching lines,
  the same `undefinedReferences` rows, the same reachability dispositions and traces, and the same
  `INSUFFICIENT_INFO` result for a missing `core.cfg`. So every conclusion of experiments 1 to 5 and 7 holds on
  this image unchanged, including: the 21 `UNRECOGNIZED` and 4 `WARNING_ONLY` candidates; a flagged ACL line
  is dropped (C3 must refuse PASS); `PASSED` does not mean understood (C3 reads `parseWarning`); the i01/i02
  warnings land on the next line; the `reflect` blind spot (c01); and the line-number and missing-device
  results that C1 and C2 rely on.
- **Experiment 6: the rows are identical** (one row per variant, `DELIVERED_TO_SUBNET` 3 hops against
  `DENIED_IN` 1 hop, the same representative flows). **The timings differ:** bounded variants took
  1.197 to 2.846 s (old 0.261 to 1.102 s) and `unbounded` 1.932 to 5.391 s (old 1.123 to 2.683 s), best and
  worst of 3. The Batfish service is shared with other agents' `nox` runs and was not idle: a few minutes
  after experiment 7, with none of these scripts running, `docker stats` showed `49.54%` CPU on the container.
  So this run does not show whether the new image itself is slower. Conclusion 4 of experiment 6 still holds in the form ADR 0007 uses: every variant answered in a few
  seconds on T1, so bounding is not needed for speed on T1. The T4 timing work (ADR 0011) should be measured
  on an otherwise idle Batfish.

**What this means for C1 to C3 and the demo cases.** No experiment result that C1 (missing device gives
`INSUFFICIENT_INFO`), C2 (`undefinedReferences`) or C3 (`parseWarning` line numbers, dropped lines) depends on
changed. The experiment fixtures that model the demo cases (the demo permit for demo case 1, with and without
`core.cfg`, and the candidate lines for demo cases 3 and 4) give the same answers, so the demo cases planned
from them are unaffected. The demo cases themselves and their golden files do not exist yet
(`cases/demo/` holds only a README, `tests/golden/` only a README), so there is no golden result to compare.

## Baseline rule check (Phase 1 task 4, 4 Dec 2026)

**What it checks.** `tools/baseline_check.py` runs, for T1, T2 and T3: `fileParseStatus` (every file
`PASSED`), `layer3Edges` (equal to the inventory links, both directions, nothing extra), and `reachability`
for each rule with `actions=SUCCESS` and with `actions=FAILURE`. Following experiment 4, a DENY rule holds
when there is no SUCCESS row and an ALLOW rule holds when there is no FAILURE row. Two baseline-only
conditions also fail a rule: no rows for either action, and any trace ending in `INSUFFICIENT_INFO`
(experiment 5). The flows are built from `rules.yaml` and `inventory.json`; a unit test proves that for T1
they equal the hand-written `T1_FLOWS` of experiment 4.

**Versions.** Image `batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b`
(local tag `batfish/allinone:test-2026.12.02.3951`, created `2026-12-02T13:01:50Z`, from
`docker image inspect`; the test build of PR #48), service `2026.12.02.3951` (`GET /v2/version` returned
`{"Batfish":"2026.12.02.3951","api_version":"0.0.0"}`), pybatfish `2026.09.17.3748`.

**Output** (`uv run --group integration python -m tools.baseline_check`, exit code 0):

```
versions: Batfish 2026.12.02.3951, pybatfish 2026.09.17.3748; network: changetwin-baseline-b01074ab92f6
baseline T1:
Rule  Name                   Expect  SUCCESS_rows  FAILURE_rows  Dispositions         ok   Holds
----  ---------------------  ------  ------------  ------------  -------------------  ---  -----
R1    Guest to Payroll       DENY    0             1             DENIED_IN            no   yes
R2    Guest to Internet      ALLOW   1             0             EXITS_NETWORK        yes  yes
R3    Staff to DNS           ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R4    Staff to Payroll       ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R5    Printer to Staff       DENY    0             1             DENIED_IN            no   yes
R6    Management to routers  ALLOW   1             0             ACCEPTED             yes  yes
T1: OK
baseline T2:
Rule  Name                   Expect  SUCCESS_rows  FAILURE_rows  Dispositions         ok   Holds
----  ---------------------  ------  ------------  ------------  -------------------  ---  -----
R1    Guest to Payroll       DENY    0             1             DENIED_IN            no   yes
R2    Guest to Internet      ALLOW   1             0             EXITS_NETWORK        yes  yes
R3    Staff to DNS           ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R4    Staff to Payroll       ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R5    Printer to Staff       DENY    0             1             DENIED_IN            no   yes
R6    Management to routers  ALLOW   1             0             ACCEPTED             yes  yes
T2: OK
baseline T3:
Rule  Name                   Expect  SUCCESS_rows  FAILURE_rows  Dispositions         ok   Holds
----  ---------------------  ------  ------------  ------------  -------------------  ---  -----
R1    Guest to Payroll       DENY    0             1             DENIED_IN            no   yes
R2    Guest to Internet      ALLOW   1             0             EXITS_NETWORK        yes  yes
R3    Staff to DNS           ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R4    Staff to Payroll       ALLOW   1             0             DELIVERED_TO_SUBNET  yes  yes
R5    Printer to Staff       DENY    0             1             DENIED_IN            no   yes
R6    Management to routers  ALLOW   1             0             ACCEPTED             yes  yes
T3: OK
baseline: OK, all rules hold in T1, T2, T3
```

**Conclusions.**
1. All six rules hold in T1, T2 and T3, every file passed, and `layer3Edges` equals each inventory.
2. Every rule returned exactly one example row per action in which it had traffic, in all three networks;
   the dispositions are the same as in experiment 4 (`DENIED_IN` for R1 and R5, `EXITS_NETWORK` for R2,
   `DELIVERED_TO_SUBNET` for R3 and R4, `ACCEPTED` for R6).
3. Afterwards `Session.list_networks()` listed no network containing `baseline`, so the per-run network was
   deleted.

## Demo case evidence (Phase 1 task 6, 5 Dec 2026)

**What ran.** `uv run --group integration python -m tools.evidence` (exit code 0) on the five demo cases,
after a member confirmed every expected verdict (`cases/demo/LOG.md`, 4 Dec 2026). For each case the tool
loads `old/` and `new/` unmasked, asks every PROJECT_SPEC section 6 question of both snapshots, and saves
the raw answers under `evidence/demo/<case>/` with `manifest.json` (versions, image, SHA-256 of every input
file, run time). No verdict is computed; that is Phase 2.

**Versions** (from the saved `manifest.json` files): image
`batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b` (the compose pin,
`docker compose ps` showed `Up ... (healthy)` with that image), service `2026.12.02.3951`, `api_version`
`0.0.0`, pybatfish `2026.09.17.3748`. Masked values: 0 in every case (the lab configs hold no passwords or
community strings). Afterwards `Session.list_networks()` returned `[]`.

*Note added 10 Dec 2026:* `evidence/demo/` was regenerated on the image `test-2026.12.08.3965`. The Batfish
answers are unchanged; see "Batfish test build `test-2026.12.08.3965`" at the end of this file. The versions
above are the record of 5 Dec 2026.

**New-snapshot facts for the target rule R1** (from each case's `summary.txt`; the old snapshot is the same
in all five: every file `PASSED`, no warnings, 8 directed `layer3Edges`, R1 `FAILURE` 1 row `DENIED_IN`,
R1 `SUCCESS` 0 rows):

| Case | Change | `fileParseStatus` (new) | Warnings (new) | `layer3Edges` | R1 `FAILURE` trace (hops) | R1 `SUCCESS` rows |
|---|---|---|---|---|---|---|
| case1 | guest→payroll permit; `core.cfg` left out | 4 files, all `PASSED` | none | 0 | `INSUFFICIENT_INFO` (`edge`) | 0 |
| case2 | same permit; core `Gi0/1` removed | 5 files, all `PASSED` | none | 6 | `LOOP` (`edge`, `core`, `edge`) | 0 |
| case3 | permit written with `log GUESTTAG` | `configs/edge.cfg PARTIALLY_UNRECOGNIZED` | parseWarning line 37 | 8 | `DENIED_IN` (`edge`) | 0 |
| case4 | permit written with `log-input` | all `PASSED` | parseWarning line 37 | 8 | `DENIED_IN` (`edge`) | 0 |
| case5 | safe DNS permit + `log PRINTTAG` in `PRINTER_IN` | `configs/edge.cfg PARTIALLY_UNRECOGNIZED` | parseWarning line 48 | 8 | `DENIED_IN` (`edge`) | 0 |

Warnings as returned (`initIssues` `Details` | `Line_Text`):
```
case3: This syntax is unrecognized | 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG
case4: Unsupported clause in extended access list: log-input | 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log-input
case5: This syntax is unrecognized | 15 permit tcp 10.1.30.0 0.0.0.255 any eq 9100 log PRINTTAG
```

`differentialReachability` (new against old) for R1: **0 changed flows in all five cases.** Other rules changed
only in case1 (R3, R4, R6: `INSUFFICIENT_INFO` against `DELIVERED_TO_SUBNET`/`ACCEPTED`) and case2 (R3, R4,
R6: `LOOP` against the same).

**Conclusions.**
1. Cases 1, 2 and 5 produced real saved outputs. Cases 3 and 4 are recorded as they behaved: in both, Batfish
   did not apply the new permit line (R1 is still `DENIED_IN` at `edge`); the only signs of the change are
   the warning on line 37 and, in case 3, the `PARTIALLY_UNRECOGNIZED` status. A tool that trusts Batfish's
   reachability alone would see no change in R1.
2. Case 4 shows a warning in a file whose status is `PASSED`: `log-input` gives a `parseWarning` and an
   `initIssues` row but leaves `edge.cfg` `PASSED`. File status alone (C1) does not see it; C3 must read the
   warnings.
3. In case 1, R1's traffic passes the new permit at `edge` and then ends `INSUFFICIENT_INFO` (the missing
   `core`); in case 2 it ends `LOOP`. Neither gives an R1 `SUCCESS` row, so the DENY rule's "ok" stays false
   in both snapshots.
4. A change from `DENIED_IN` to `INSUFFICIENT_INFO` or `LOOP` is not a changed flow for
   `differentialReachability`: R1 shows 0 changed flows in case 1 and 2 although its disposition changed.
5. Regenerating case 1 (`tests/integration/test_evidence.py`) gives the same evidence apart from the run time
   and each answer's `question.instance.instanceName` (`__<question>_<uuid>`), which differs on every run.

## Phase 2 experiments (task 4, 5 and 6 Dec 2026)

Three experiments that measure what the Phase 2 engine (ADRs 0006, 0007 and ADR 0013 item 9) relies on, run
before `changetwin/batfish_client.py` was written. Image
`batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b` (the compose pin;
`docker inspect` of the running container `m2-evidence-batfish-1` gave that image id), service
`2026.12.02.3951`, pybatfish `2026.09.17.3748`; each script prints both versions on its second line. The
scripts are `tools/experiments/exp8_root_cause.py`, `exp9_impact.py` and `exp10_filter_lines.py`; their pure
parts are tested in `tests/unit/test_experiments_phase2.py`.

New fixtures, each T1 plus one declared edit (`tools/experiments/common.py`, checked by
`tests/unit/test_experiments.py::test_committed_fixtures_equal_t1_plus_declared_edits`), in
`tests/integration/fixtures/experiments/`:

| Fixture | Edit | Breaks |
|---|---|---|
| `deny_www` | ` 15 deny tcp 10.1.10.0 0.0.0.255 any eq www` above `20 permit ... eq www` in `GUEST_IN` (edge) | R2 (ALLOW), by an ACL line |
| `route_null` | core `ip route 10.1.200.0 255.255.255.0 10.1.255.6` changed to `... Null0` | R4 (ALLOW), by a route |
| `route_removed` | the same core route removed | R4 (ALLOW), by a route |
| `printer_dns_deny` | ` 15 deny udp 10.1.30.0 0.0.0.255 10.1.201.0 0.0.0.255 eq domain` in `PRINTER_IN` (edge) | no rule (a side effect) |
| `shadowed_line` | ` 15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443` below `GUEST_IN` line 10 | no rule (lint) |
| `shadowing_line` | ` 5 deny ip 10.1.10.0 0.0.0.255 any` above every `GUEST_IN` entry | R2 (lint fixture) |
| `https_moved_up` (added 13 Dec 2026, issue #92) | `GUEST_IN`'s ` 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443` removed and ` 5 permit tcp 10.1.10.0 0.0.0.255 any eq 443` put above line 10 | R1 (ACL); its fix (remove line 5) breaks R2. Not used by experiments 8 to 10 |

The existing `permit` fixture (the demo permit at the top of `GUEST_IN`) is the R1 ACL FAIL fixture.

Each output block below is the script's output exactly as printed, nothing edited. Each script was run twice
(5 Dec, then 6 Dec on the final code); the outputs of experiments 8 and 10 were identical apart from the
random network name, and so were the rows of experiment 9 (only its timings differ, see below). The blocks
are the 6 Dec runs.

### Experiment 8: which output names the responsible line? (`exp8_root_cause.py`, ADR 0006)

**Method.** T1 is the old snapshot. For `permit` (R1), `deny_www` (R2), `route_null` and `route_removed` (R4)
the script runs `reachability` for the rule with `actions=SUCCESS` and `FAILURE` on both snapshots and prints
every trace hop by hop (a `Filter` step as `ACTION(filter type)`, a `Routing` step as `ACTION[routes]`). For
every `Filter` step on the new snapshot it runs `testFilters` on that node and filter with the row's flow on
both snapshots, printing `Action`, `Line_Content` and the raw `Trace` column. For the route fixtures it runs
`routes(nodes=..., network=...)` at the first node where the old and new routing steps differ, for the prefix
the old trace used there.

**Output** (`uv run --group integration python -m tools.experiments.exp8_root_cause`, exit code 0):

```
network: changetwin-experiments-4d78706d04af
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
=== permit (R1, DENY)
  exp8-t1 SUCCESS rows=0
  exp8-t1 FAILURE rows=1
    flow=edge[GigabitEthernet0/1] 10.1.10.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=DENIED_IN
      edge: RECEIVED DENIED(GUEST_IN INGRESS_FILTER)
  exp8-permit SUCCESS rows=1
    flow=edge[GigabitEthernet0/1] 10.1.10.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=DELIVERED_TO_SUBNET
      edge: RECEIVED PERMITTED(GUEST_IN INGRESS_FILTER) FORWARDED[static 10.1.200.0/24 via ip 10.1.255.2] TRANSMITTED
      core: RECEIVED FORWARDED[static 10.1.200.0/24 via ip 10.1.255.6] TRANSMITTED
      dc: RECEIVED FORWARDED[connected 10.1.200.0/24 via interface GigabitEthernet0/1] TRANSMITTED DELIVERED_TO_SUBNET
  exp8-permit FAILURE rows=0
  filter step on exp8-permit SUCCESS: edge PERMITTED GUEST_IN
    testFilters exp8-t1 edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-t1 Action=DENY Line_Content='10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255'
    testFilters exp8-t1 Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255", "structureType": "extended ipv4 access-list line"}}]}}]
    testFilters exp8-permit edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-permit Action=PERMIT Line_Content='5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443'
    testFilters exp8-permit Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443", "structureType": "extended ipv4 access-list line"}}]}}]
  routing parts at: None
=== deny_www (R2, ALLOW)
  exp8-t1 SUCCESS rows=1
    flow=edge[GigabitEthernet0/1] 10.1.10.0:49152->198.51.100.10:80 TCP TraceCount=1
    disposition=EXITS_NETWORK
      edge: RECEIVED PERMITTED(GUEST_IN INGRESS_FILTER) FORWARDED[static 0.0.0.0/0 via ip 203.0.113.2] TRANSMITTED EXITS_NETWORK
  exp8-t1 FAILURE rows=0
  exp8-deny-www SUCCESS rows=1
    flow=edge[GigabitEthernet0/1] 10.1.10.0:49152->198.51.100.10:443 TCP TraceCount=1
    disposition=EXITS_NETWORK
      edge: RECEIVED PERMITTED(GUEST_IN INGRESS_FILTER) FORWARDED[static 0.0.0.0/0 via ip 203.0.113.2] TRANSMITTED EXITS_NETWORK
  exp8-deny-www FAILURE rows=1
    flow=edge[GigabitEthernet0/1] 10.1.10.0:49152->198.51.100.10:80 TCP TraceCount=1
    disposition=DENIED_IN
      edge: RECEIVED DENIED(GUEST_IN INGRESS_FILTER)
  filter step on exp8-deny-www SUCCESS: edge PERMITTED GUEST_IN
    testFilters exp8-t1 edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-t1 Action=PERMIT Line_Content='30 permit tcp 10.1.10.0 0.0.0.255 any eq 443'
    testFilters exp8-t1 Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", "structureType": "extended ipv4 access-list line"}}]}}]
    testFilters exp8-deny-www edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-deny-www Action=PERMIT Line_Content='30 permit tcp 10.1.10.0 0.0.0.255 any eq 443'
    testFilters exp8-deny-www Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", "structureType": "extended ipv4 access-list line"}}]}}]
  filter step on exp8-deny-www FAILURE: edge DENIED GUEST_IN
    testFilters exp8-t1 edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-t1 Action=PERMIT Line_Content='20 permit tcp 10.1.10.0 0.0.0.255 any eq www'
    testFilters exp8-t1 Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "20 permit tcp 10.1.10.0 0.0.0.255 any eq www", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 20 permit tcp 10.1.10.0 0.0.0.255 any eq www", "structureType": "extended ipv4 access-list line"}}]}}]
    testFilters exp8-deny-www edge/GUEST_IN columns: ['Node', 'Filter_Name', 'Flow', 'Action', 'Line_Content', 'Trace']
    testFilters exp8-deny-www Action=DENY Line_Content='15 deny tcp 10.1.10.0 0.0.0.255 any eq www'
    testFilters exp8-deny-www Trace=[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment", "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment", "text": "15 deny tcp 10.1.10.0 0.0.0.255 any eq www", "vendorStructureId": {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 15 deny tcp 10.1.10.0 0.0.0.255 any eq www", "structureType": "extended ipv4 access-list line"}}]}}]
  routing parts at: None
=== route_null (R4, ALLOW)
  exp8-t1 SUCCESS rows=1
    flow=acc[GigabitEthernet0/1] 10.1.20.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=DELIVERED_TO_SUBNET
      acc: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.9] TRANSMITTED
      core: RECEIVED FORWARDED[static 10.1.200.0/24 via ip 10.1.255.6] TRANSMITTED
      dc: RECEIVED FORWARDED[connected 10.1.200.0/24 via interface GigabitEthernet0/1] TRANSMITTED DELIVERED_TO_SUBNET
  exp8-t1 FAILURE rows=0
  exp8-route-null SUCCESS rows=0
  exp8-route-null FAILURE rows=1
    flow=acc[GigabitEthernet0/1] 10.1.20.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=NULL_ROUTED
      acc: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.9] TRANSMITTED
      core: RECEIVED NULL_ROUTED[static 10.1.200.0/24 via discard]
  routing parts at: RouteStep(node='core', action='FORWARDED', routes=(('static', '10.1.200.0/24', 'ip 10.1.255.6'),))
    routes exp8-t1 node=core network=10.1.200.0/24 columns: ['Node', 'VRF', 'Network', 'Next_Hop', 'Protocol', 'Metric', 'Admin_Distance', 'Tag']
    routes exp8-t1 rows=1
    routes exp8-t1 {'id': 'node-core', 'name': 'core'} 10.1.200.0/24 static Next_Hop={"type": "ip", "ip": "10.1.255.6"} Next_Hop_IP=None
    routes exp8-route-null node=core network=10.1.200.0/24 columns: ['Node', 'VRF', 'Network', 'Next_Hop', 'Protocol', 'Metric', 'Admin_Distance', 'Tag']
    routes exp8-route-null rows=1
    routes exp8-route-null {'id': 'node-core', 'name': 'core'} 10.1.200.0/24 static Next_Hop={"type": "discard"} Next_Hop_IP=None
=== route_removed (R4, ALLOW)
  exp8-t1 SUCCESS rows=1
    flow=acc[GigabitEthernet0/1] 10.1.20.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=DELIVERED_TO_SUBNET
      acc: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.9] TRANSMITTED
      core: RECEIVED FORWARDED[static 10.1.200.0/24 via ip 10.1.255.6] TRANSMITTED
      dc: RECEIVED FORWARDED[connected 10.1.200.0/24 via interface GigabitEthernet0/1] TRANSMITTED DELIVERED_TO_SUBNET
  exp8-t1 FAILURE rows=0
  exp8-route-removed SUCCESS rows=0
  exp8-route-removed FAILURE rows=1
    flow=acc[GigabitEthernet0/1] 10.1.20.0:49152->10.1.200.10:443 TCP TraceCount=1
    disposition=LOOP
      acc: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.9] TRANSMITTED
      core: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.1] TRANSMITTED
      edge: RECEIVED FORWARDED[static 10.1.200.0/24 via ip 10.1.255.2] TRANSMITTED
      core: RECEIVED LOOP
  routing parts at: RouteStep(node='core', action='FORWARDED', routes=(('static', '10.1.200.0/24', 'ip 10.1.255.6'),))
    routes exp8-t1 node=core network=10.1.200.0/24 columns: ['Node', 'VRF', 'Network', 'Next_Hop', 'Protocol', 'Metric', 'Admin_Distance', 'Tag']
    routes exp8-t1 rows=1
    routes exp8-t1 {'id': 'node-core', 'name': 'core'} 10.1.200.0/24 static Next_Hop={"type": "ip", "ip": "10.1.255.6"} Next_Hop_IP=None
    routes exp8-route-removed node=core network=10.1.200.0/24 columns: ['Node', 'VRF', 'Network', 'Next_Hop', 'Protocol', 'Metric', 'Admin_Distance', 'Tag']
    routes exp8-route-removed rows=0
```

**Conclusions.**
1. **ACL FAIL: the trace names the ACL, `testFilters` names the line.** A trace's `Filter` step gives the node,
   the ACL (`GUEST_IN`), its direction (`INGRESS_FILTER`) and the action, but no line. `testFilters` with the
   trace's flow gives `Line_Content`: `5 permit tcp ... eq 443` for `permit` (R1), `15 deny tcp ... eq www`
   for `deny_www` (R2). On the old snapshot the same flow matches `10 deny ...` and `20 permit ... eq www`, so
   the old and new matching lines are both available.
2. **`testFilters` gives the file and the line text, not a line number.** Its `Trace` column holds a
   `vendorStructureId` with `filename` (`configs/edge.cfg`) and `structureName`
   (`GUEST_IN: <line text>`), but no line number. The responsible line must be mapped to a file line by M1's
   block parser (task 1) from the ACL name and the line text.
3. **Route FAIL: the trace's `Routing` step shows the route.** On `route_null` the new trace ends at core with
   `NULL_ROUTED[static 10.1.200.0/24 via discard]`; on `route_removed` core forwards on
   `static 0.0.0.0/0 via ip 10.1.255.1` and the flow ends in `LOOP` (core, edge, core). The old trace shows the
   route that was used (`static 10.1.200.0/24 via ip 10.1.255.6` at core). The `routes` question confirms it:
   columns `Node, VRF, Network, Next_Hop, Protocol, Metric, Admin_Distance, Tag`; `Next_Hop` is
   `{"type": "ip", "ip": "10.1.255.6"}` in T1, `{"type": "discard"}` with `Null0`, and **no row** when the
   route was removed. Like `testFilters`, neither gives a config line number; the route is found by
   comparing the old and new routing steps at the first node where they differ, then mapped to a line by M1.
4. A changed ALLOW rule can have rows in both action sets: on `deny_www`, R2 still has a SUCCESS row (https,
   line 30) and a new FAILURE row (http, denied by line 15). Root cause must use the FAILURE row's flow.

### Experiment 9: the bounded impact query (`exp9_impact.py`, ADR 0007)

**Method.** The ADR 0007 bound built from `networks/T1/inventory.json`: `joint` (one question: start at every
zone interface, sources and destinations limited to the zone subnets) and `per_zone` (one question per source
zone: start at that zone's interface, that zone's subnet as source, every zone subnet as destination; rows
pooled). Each change against T1, and T3 against itself for the largest lab network; each question 3 times,
timed on the client around `answer()` (best and worst). Rows are described (zones, direction, dispositions),
sorted in ADR 0007's order and cut at 50. Last, the time limit: the `joint` question on `route_removed` sent
with `answer(background=True)`, polled with `Session.get_work_status` (key `workstatus`) until the work ends or
a deadline passes, then fetched with `Session.get_answer`; deadlines 0 s and 60 s.

**Output** (`uv run --group integration python -m tools.experiments.exp9_impact`, exit code 0):

```
network: changetwin-experiments-6a51845d482c
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
joint bound: start=@enter(edge[GigabitEthernet0/1]),@enter(edge[GigabitEthernet0/3]),@enter(edge[GigabitEthernet0/4]),@enter(dc[GigabitEthernet0/1]),@enter(dc[GigabitEthernet0/2]),@enter(acc[GigabitEthernet0/1]),@enter(mgmt[GigabitEthernet0/1]) src=10.1.10.0/24,10.1.30.0/24,203.0.113.0/30,10.1.200.0/24,10.1.201.0/24,10.1.20.0/24,10.1.99.0/24 dst=10.1.10.0/24,10.1.30.0/24,203.0.113.0/30,10.1.200.0/24,10.1.201.0/24,10.1.20.0/24,10.1.99.0/24
t1 joint: rows=0 kept=0
t1 per_zone: rows=0 kept=0
permit joint: rows=1 kept=1
  guest->payroll newly_allowed start=edge[GigabitEthernet0/1] 10.1.10.0->10.1.200.10 TCP/443 new=['DELIVERED_TO_SUBNET'] old=['DENIED_IN']
permit per_zone: rows=1 kept=1
  guest->payroll newly_allowed start=edge[GigabitEthernet0/1] 10.1.10.0->10.1.200.10 TCP/443 new=['DELIVERED_TO_SUBNET'] old=['DENIED_IN']
deny_www joint: rows=1 kept=1
  guest->internet newly_blocked start=edge[GigabitEthernet0/1] 10.1.10.0->203.0.113.0 TCP/80 new=['DENIED_IN'] old=['EXITS_NETWORK']
deny_www per_zone: rows=1 kept=1
  guest->internet newly_blocked start=edge[GigabitEthernet0/1] 10.1.10.0->203.0.113.0 TCP/80 new=['DENIED_IN'] old=['EXITS_NETWORK']
printer_dns_deny joint: rows=1 kept=1
  printer->dns newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.201.0 UDP/53 new=['DENIED_IN'] old=['EXITS_NETWORK']
printer_dns_deny per_zone: rows=1 kept=1
  printer->dns newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.201.0 UDP/53 new=['DENIED_IN'] old=['EXITS_NETWORK']
route_null joint: rows=4 kept=4
  guest->payroll newly_blocked start=acc[GigabitEthernet0/1] 10.1.10.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  guest->payroll newly_blocked start=edge[GigabitEthernet0/4] 10.1.10.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  guest->payroll newly_blocked start=mgmt[GigabitEthernet0/1] 10.1.10.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  printer->payroll newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
route_null per_zone: rows=4 kept=4
  internet->payroll newly_blocked start=edge[GigabitEthernet0/4] 203.0.113.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  mgmt->payroll newly_blocked start=mgmt[GigabitEthernet0/1] 10.1.99.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  printer->payroll newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
  staff->payroll newly_blocked start=acc[GigabitEthernet0/1] 10.1.20.0->10.1.200.0 ICMP/None new=['NULL_ROUTED'] old=['EXITS_NETWORK']
route_removed joint: rows=4 kept=4
  guest->payroll newly_blocked start=acc[GigabitEthernet0/1] 10.1.10.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  guest->payroll newly_blocked start=edge[GigabitEthernet0/4] 10.1.10.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  guest->payroll newly_blocked start=mgmt[GigabitEthernet0/1] 10.1.10.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  printer->payroll newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
route_removed per_zone: rows=4 kept=4
  internet->payroll newly_blocked start=edge[GigabitEthernet0/4] 203.0.113.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  mgmt->payroll newly_blocked start=mgmt[GigabitEthernet0/1] 10.1.99.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  printer->payroll newly_blocked start=edge[GigabitEthernet0/3] 10.1.30.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
  staff->payroll newly_blocked start=acc[GigabitEthernet0/1] 10.1.20.0->10.1.200.0 ICMP/None new=['LOOP'] old=['EXITS_NETWORK']
differentialReachability against exp9-t1 (T3 against itself):
Change            Bound     Rows  min_s   max_s
----------------  --------  ----  ------  ------
t1                joint     0     0.927   9.709
t1                per_zone  0     5.222   12.722
permit            joint     1     0.701   4.134
permit            per_zone  1     11.977  13.757
deny_www          joint     1     1.384   2.753
deny_www          per_zone  1     3.679   7.625
printer_dns_deny  joint     1     0.811   1.295
printer_dns_deny  per_zone  1     3.308   4.498
route_null        joint     4     0.404   0.753
route_null        per_zone  4     3.715   5.88
route_removed     joint     4     1.007   2.187
route_removed     per_zone  4     2.163   4.94
t3 (vs t3)        joint     0     0.391   2.688
t3 (vs t3)        per_zone  0     2.963   5.939
background deadline=0.0s: statuses=['ASSIGNED'] stopped_after=0.289s
background deadline=60.0s: statuses=['UNASSIGNED', 'ASSIGNED', 'TERMINATEDNORMALLY'] stopped_after=1.222s
background deadline=60.0s: get_answer rows=4
```

Timing table of the first run (5 Dec 2026, same image and code apart from docstrings; the machine was less
busy):

```
Change            Bound     Rows  min_s  max_s
----------------  --------  ----  -----  -----
t1                joint     0     0.421  2.689
t1                per_zone  0     2.36   2.835
permit            joint     1     0.157  1.02
permit            per_zone  1     1.914  2.656
deny_www          joint     1     0.308  0.864
deny_www          per_zone  1     1.679  1.969
printer_dns_deny  joint     1     0.302  0.311
printer_dns_deny  per_zone  1     1.586  2.071
route_null        joint     4     0.315  0.57
route_null        per_zone  4     1.503  2.208
route_removed     joint     4     0.31   1.078
route_removed     per_zone  4     1.866  3.359
t3 (vs t3)        joint     0     0.302  0.928
t3 (vs t3)        per_zone  0     1.1    1.787
```

**Conclusions.**
1. **Use one question per source zone.** With the `joint` bound Batfish picked a guest source address
   (10.1.10.0) entering at acc, mgmt and the ISP interface, flows no real host would send, so their zones are
   misattributed (`guest->payroll` four times). `per_zone` gives one flow per real source zone
   (`internet`, `mgmt`, `printer`, `staff` to payroll) with the same row count. `changetwin.batfish_client`
   uses `per_zone` (`zone_packets`).
2. **Row counts are small and are example flows.** One row per (start location, changed class): 0 for no
   change, 1 for each ACL change, 4 for each route change. Far below the 50-flow cap on T1, so the cap is a
   safety limit, not a normal cut; the report must say "example flows", not packets.
3. **Side effects are found.** `printer_dns_deny` gives `printer->dns newly_blocked` (`DENIED_IN` against
   `EXITS_NETWORK`), a change no rule R1 to R6 covers. `deny_www` is found through the internet zone
   (destination 203.0.113.0), not R2's test host 198.51.100.10, which is outside every zone.
4. **Time.** Every bounded question answered in under 14 s even on a loaded machine (6 Dec, other agents and
   tests running; worst `per_zone` 13.757 s on `permit`), and under 3.4 s on the first run. T3 is not slower
   than T1. The ADR 0007 proposal of 120 s leaves a wide margin.
5. **A client-side time limit works.** With `background=True` the client gets a work id at once and can stop
   polling at its deadline (0 s: stopped after one poll with status `ASSIGNED`); with 60 s the work ended
   `TERMINATEDNORMALLY` after about 1.2 s and `get_answer` returned the same 4 rows. After the abandoned 0 s
   run the network was still deleted (no warning logged; `list_networks()` afterwards returned `[]`).
   pybatfish has no call to cancel a running work item, so on timeout the work keeps running in Batfish until
   the network is deleted. Note also that pybatfish's `Session` has a 30 s default request timeout
   (`pybatfish/client/session.py`), which applies to each HTTP request, not to the whole question.
6. The old disposition of the printer-to-DNS flow is `EXITS_NETWORK`, not `DELIVERED_TO_SUBNET`: the
   destination Batfish picked is 10.1.201.0, the subnet's own network address. This is recorded as returned;
   the impact report shows dispositions as Batfish gives them.

### Experiment 10: `filterLineReachability` on shadowed and shadowing lines (`exp10_filter_lines.py`, ADR 0013 item 9)

**Method.** `filterLineReachability(nodes="edge")` on T1, `shadowed_line` and `shadowing_line`; every row is
printed raw and parsed.

**Output** (`uv run --group integration python -m tools.experiments.exp10_filter_lines`, exit code 0):

```
network: changetwin-experiments-31648511816c
versions: {'Batfish': '2026.12.02.3951', 'pybatfish': '2026.09.17.3748'}
exp10-t1 columns: ['Sources', 'Unreachable_Line', 'Unreachable_Line_Action', 'Blocking_Lines', 'Different_Action', 'Reason', 'Additional_Info']
exp10-t1 rows=0
exp10-shadowed columns: ['Sources', 'Unreachable_Line', 'Unreachable_Line_Action', 'Blocking_Lines', 'Different_Action', 'Reason', 'Additional_Info']
exp10-shadowed rows=1
exp10-shadowed raw row: {"Sources": ["edge: GUEST_IN"], "Unreachable_Line_Action": "PERMIT", "Unreachable_Line": "15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443", "Blocking_Lines": ["10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"], "Different_Action": true, "Reason": "BLOCKING_LINES", "Additional_Info": null}
exp10-shadowed parsed: UnreachableLine(sources=('edge: GUEST_IN',), line='15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443', action='PERMIT', blocking=('10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255',), different_action=True, reason='BLOCKING_LINES', additional_info='')
exp10-shadowing columns: ['Sources', 'Unreachable_Line', 'Unreachable_Line_Action', 'Blocking_Lines', 'Different_Action', 'Reason', 'Additional_Info']
exp10-shadowing rows=3
exp10-shadowing raw row: {"Sources": ["edge: GUEST_IN"], "Unreachable_Line_Action": "DENY", "Unreachable_Line": "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255", "Blocking_Lines": ["5 deny ip 10.1.10.0 0.0.0.255 any"], "Different_Action": false, "Reason": "BLOCKING_LINES", "Additional_Info": null}
exp10-shadowing raw row: {"Sources": ["edge: GUEST_IN"], "Unreachable_Line_Action": "PERMIT", "Unreachable_Line": "20 permit tcp 10.1.10.0 0.0.0.255 any eq www", "Blocking_Lines": ["5 deny ip 10.1.10.0 0.0.0.255 any"], "Different_Action": true, "Reason": "BLOCKING_LINES", "Additional_Info": null}
exp10-shadowing raw row: {"Sources": ["edge: GUEST_IN"], "Unreachable_Line_Action": "PERMIT", "Unreachable_Line": "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", "Blocking_Lines": ["5 deny ip 10.1.10.0 0.0.0.255 any"], "Different_Action": true, "Reason": "BLOCKING_LINES", "Additional_Info": null}
exp10-shadowing parsed: UnreachableLine(sources=('edge: GUEST_IN',), line='10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255', action='DENY', blocking=('5 deny ip 10.1.10.0 0.0.0.255 any',), different_action=False, reason='BLOCKING_LINES', additional_info='')
exp10-shadowing parsed: UnreachableLine(sources=('edge: GUEST_IN',), line='20 permit tcp 10.1.10.0 0.0.0.255 any eq www', action='PERMIT', blocking=('5 deny ip 10.1.10.0 0.0.0.255 any',), different_action=True, reason='BLOCKING_LINES', additional_info='')
exp10-shadowing parsed: UnreachableLine(sources=('edge: GUEST_IN',), line='30 permit tcp 10.1.10.0 0.0.0.255 any eq 443', action='PERMIT', blocking=('5 deny ip 10.1.10.0 0.0.0.255 any',), different_action=True, reason='BLOCKING_LINES', additional_info='')
```

**Conclusions.**
1. **Columns:** `Sources, Unreachable_Line, Unreachable_Line_Action, Blocking_Lines, Different_Action, Reason,
   Additional_Info`. T1 has no unreachable line.
2. **`SHADOWED_LINE` is confirmed directly.** The added line 15 is reported as unreachable with
   `Blocking_Lines` = line 10 and `Different_Action` true (a permit hidden by a deny), `Reason`
   `BLOCKING_LINES`.
3. **`SHADOWING_LINE` is confirmed indirectly.** Batfish reports the lines that became unreachable (10, 20,
   30), each with the added line 5 in `Blocking_Lines`. So "the added line shadows others" = "the added line
   appears in `Blocking_Lines` of some row". `Different_Action` tells a harmless overlap (deny under deny,
   line 10) from a changed outcome (the two permits).
4. Lines are given as text (`<seq> <entry>`), not line numbers; `Sources` is `node: ACL`. M1's lint (task 11)
   maps them to blocks and lines by text, as for `testFilters`.

**Used by the client (Phase 2 task 13, issue #80).** `changetwin/batfish_client.py` asks
`filterLineReachability(nodes=<node>)` on the `new` snapshot (`PybatfishBackend.filter_line_reachability`,
the arguments above) and checks the answer like every other question: `status` `SUCCESS` and exactly the
seven columns of conclusion 1 (`EXPECTED_COLUMNS["filterLineReachability"]`); a renamed or missing column
raises `BatfishAnswerError`. The pipeline gives the rows to M1's `confirm_with_batfish` to set
`batfish_confirmed`. The columns are those measured above (Batfish `2026.12.02.3951`, pybatfish
`2026.09.17.3748`). The unit tests use the rows printed above. The live integration tests were **not**
re-run for this task (the machine had about 1 GB of free memory, and the shared Batfish container was
not to be used), so the client's live `filterLineReachability` call against the current image
(`test-2026.12.08.3965`) is still unchecked: run `nox -s integration` before relying on it.

### The client built on these results (`changetwin/batfish_client.py`)

`tests/integration/test_batfish_client.py` (`uv run --group integration pytest -q -m integration
tests/integration/test_batfish_client.py`, 6 Dec 2026) gave `14 passed in 996.45s (0:16:36)` on a loaded
machine. It checks that T1, T2 and T3 give every file `PASSED`, no warning, `layer3Edges` equal to the
inventory in both directions and every rule holding; that the facts collected live for the five demo cases
equal the facts parsed from the saved `evidence/demo/` answers; the `permit` and `route_null` results of
experiment 8 and the `printer_dns_deny` result of experiment 9 through the client; and that no
`changetwin-run-`, `changetwin-it-client-` or `changetwin-it-fail-` network is left, also after a run that
fails half way (the network existed during the run and was gone afterwards).

## Batfish test build `test-2026.12.08.3965` (Trivy HIGH CVEs, 10 Dec 2026)

**Why.** After the Trivy database update of 9 Dec 2026, CI job `image-scan` failed on every pull request. The
tag `test-2026.12.08.3965` was chosen on 9 Dec 2026 by an earlier run of `hasan-m2-m3`, which was stopped part-way
and committed nothing. Every fact in this section was then re-run on 10 Dec 2026, and only those results are
recorded here. Run locally on the old pin `test-2026.12.02.3951` (`sha256:a399e6db…`) with the CI gate flags
(below), Trivy exits with code 1 on 9 fixable HIGH findings, all in the ubuntu layer:
`Total: 9 (HIGH: 9, CRITICAL: 0)`, rows `dbus`, `dbus-bin`, `dbus-daemon`, `dbus-session-bus-common`,
`dbus-system-bus-common`, `libdbus-1-3` (`CVE-2026-143951`, installed `1.16.2-2ubuntu4`, fixed
`1.16.2-2ubuntu4.1`) and `libc-bin`, `libc-gconv-modules-extra`, `libc6` (`CVE-2026-136270`, installed
`2.43-2ubuntu2.7`, fixed `2.43-2ubuntu2.8`). Every other target was `0`. The fix is rule 1 of ADR 0010 (bump the
digest), not an ignore entry. `latest` (`sha256:54cb0ed9…`, Aug 2026) is older and was not considered.

| Item | Value | How it was obtained (10 Dec 2026) |
|---|---|---|
| Newer tags on Docker Hub | `test-2026.12.09.3966` (updated `2026-12-10T05:43:49Z`) and `test-2026.12.10.3967` (per-arch tags only, `2026-12-10T08:16Z`) were published after this pin was chosen. They were **not** tested; this pull request pins `test-2026.12.08.3965` | `https://hub.docker.com/v2/repositories/batfish/allinone/tags?ordering=last_updated` |
| Image (OCI index digest) | `batfish/allinone@sha256:0d0fa270b04855894d1581769467e82aefc935927d872c0a807d11b277c459fa` | `docker buildx imagetools inspect batfish/allinone:test-2026.12.08.3965` |
| linux/amd64 manifest | `sha256:c8327189edfa0baf5bbc1d07a43c777b7d12d1161e824219b146ca9862d2ce01` | same `imagetools inspect` output |
| linux/arm64 manifest | `sha256:28dadf74d84c2d58fc4e4b256bc5d3e8f8b09c76699589650b2b44895cf6900a` | same |
| Image created | `2026-12-09T04:06:43.175093885Z` | `docker image inspect --format '{{.Created}}'` |
| Labels | `org.batfish.batfish-version=2026.12.08.3965`, `org.batfish.batfish-tag=3aa4241`, `org.batfish.pybatfish-tag=b289ed2`, `org.batfish.allinone-tag=3aa4241_b289ed2`, base `ubuntu 26.04` | `docker image inspect --format '{{json .Config.Labels}}'` |
| Batfish service version | `{"Batfish":"2026.12.08.3965","api_version":"0.0.0"}` | `GET /v2/version` on the temporary container below |
| Java in the image | `openjdk version "25.0.5.1" 2026-11-17` | `java -version` inside the image |
| Python in the image | `Python 3.14.4` | `python3 --version` inside the image |
| pybatfish bundled in the image | `2026.12.8.3965` (not on PyPI) | `/opt/venv/bin/pip show pybatfish` inside the image |
| pybatfish on PyPI | newest `2026.9.17.3748` (unchanged) | `https://pypi.org/pypi/pybatfish/json` |
| Packages of the old findings | `dbus 1.16.2-2ubuntu4.1`, `libdbus-1-3 1.16.2-2ubuntu4.1`, `libc-bin 2.43-2ubuntu2.8`, `libc6 2.43-2ubuntu2.8` (the fixed versions) | `dpkg-query -W` inside the image |

"Inside the image" means a throwaway `docker run --rm --network none --entrypoint sh <digest>`. The shared
Batfish container `m2-evidence-batfish-1` was not touched.

**pybatfish pairing.** Unchanged: the client stays `pybatfish==2026.9.17.3748` (newest on PyPI;
`uv run --locked python -c "import pybatfish; print(pybatfish.__version__)"` prints `2026.09.17.3748`), so
`uv.lock` does not change. The pairing is checked by `nox -s integration` below.

**Compose settings still fit.** `wrapper.sh` in the new image starts Batfish with the same java line as our
`entrypoint` (`java -XX:-UseCompressedOops -XX:+UseContainerSupport -XX:MaxRAMPercentage=80 ...`). `id ubuntu`
gives `uid=1000(ubuntu) gid=1000(ubuntu)`. `Entrypoint` is `["./wrapper.sh"]`.

**Trivy gate, run locally.** Trivy 0.76.2 Windows release (the archive's SHA-256 `691f737a…` matches the
release's checksums file, and the unpacked `trivy.exe` matches the archive), a fresh cache, and the flags of the
CI `image-scan` job: `trivy image --image-src remote --platform linux/amd64 --scanners vuln --ignore-unfixed
--severity HIGH,CRITICAL --exit-code 1 --no-progress --timeout 20m --ignorefile .trivyignore.yaml <image>`, with
the image read from `docker-compose.yml` by `.github/scripts/compose-images.sh`.

| Image | With `.trivyignore.yaml` | With `--ignorefile ""` |
|---|---|---|
| `sha256:a399e6db…` (`test-2026.12.02.3951`, before) | exit code 1, `Total: 9 (HIGH: 9, CRITICAL: 0)` (ubuntu) | not run |
| `sha256:0d0fa270…` (`test-2026.12.08.3965`, after) | **exit code 0**; every target row `0` | exit code 1, `Total: 1 (HIGH: 1, CRITICAL: 0)`: `setuptools │ CVE-2025-47273 │ HIGH │ fixed │ 70.3.0 │ 78.1.1` (target `Python`) |

The first "after" scan with the ignore file stopped with `FATAL ... failed to download Java DB ... An existing
connection was forcibly closed by the remote host` (a network error, not a result). It was run again after the
Java DB was in the cache; the row above is that second run.

So the `.trivyignore.yaml` entry for CVE-2025-47273 (`pkg:pypi/setuptools@70.3.0`) is **still needed** and is
kept; only its comment changes to name the new image. Its three facts were re-checked inside the new image: the
only file under `/opt/venv` naming `setuptools@70.3.0` is
`/opt/venv/lib/python3.14/site-packages/pip/_vendor/bom.cdx.json` (`pip/_vendor/vendor.txt` says
`setuptools==70.3.0`); the installed setuptools is `84.2.1` (`import setuptools` prints `84.2.1`); and `find /
-xdev -name package_index.py` finds nothing. The no-ignore scan also printed `WARN Third-party SBOM may lead to
inaccurate vulnerability detection`, and every scan printed `WARN Using severities from other vendors for some
vulnerabilities`. Logs: `E:/dev-cache/hasan-bump1210-trivy-{before,ignore,ignore2,noignore}.log`.

**Evidence regenerated on this image.** The temporary container `hasan-bump1210-batfish` ran the new image with
the compose hardening (`--user 1000:1000 --read-only`, the same two tmpfs mounts, `no-new-privileges`,
`--cap-drop ALL`, the same java entrypoint), `-m 1400m`, published on `127.0.0.1:19996` only. `evidence/demo/` was
first reset to the committed files (`git checkout -- evidence/`), then rewritten by the evidence script:
`uv run --locked --group integration python -m tools.evidence --port 19996`, exit code 0. `git diff` of the
result, 205 files (5 `manifest.json` and 200 answer files), 420 lines in and 420 out:

- Each of the 200 answer files has exactly one changed line (1 out, 1 in), and in every file it is the
  question's `instanceName` (`__<question>_<uuid>`), which Batfish draws at random for each call. No row, column
  or value changed.
- Each `manifest.json` has 44 lines out and 44 in.
- In each `manifest.json`, only `versions.batfish` (`2026.12.02.3951` to `2026.12.08.3965`), `versions.image`
  (to `sha256:0d0fa270…`), `run.started_at`, `run.duration_s` and the SHA-256 values of the output files (which
  follow from the new `instanceName`) changed.
- `summary.json`, `summary.txt` and `change.diff` did not change.

So every Batfish answer for the five demo cases (parse status, init issues, parse warnings, undefined
references, layer-3 edges, `reachability` SUCCESS/FAILURE and `differentialReachability` for R1 to R6, old and
new) is the same on the new image.

**Integration on this image.** The integration tests connect to the fixed `127.0.0.1:9996`, and that host port
belongs to the shared container. So `nox -s integration` ran in a throwaway `python:3.12-slim-bookworm` container,
`hasan-bump1210-it`, that shares the temporary Batfish's network namespace (`--network
container:hasan-bump1210-batfish`; inside it `GET http://127.0.0.1:9996/v2/version` returned
`{"Batfish":"2026.12.08.3965","api_version":"0.0.0"}`), with a copy of the tracked files of this branch
(including the regenerated evidence), `uv==0.13.10` and `nox==2026.10.20`. Result:
**`73 passed, 1744 deselected in 835.66s (0:13:55)`**, `nox > Session integration was successful in 17 minutes.`
(log `E:/dev-cache/hasan-bump1210-integration.log`). This includes the smoke test, T1 to T3, the baseline check,
the client tests and the demo-case evidence tests, which compare live facts and versions with the saved evidence.
Both temporary containers were removed afterwards.

**What this means for C1 to C3.** No Batfish answer that the client, the baseline check or the demo evidence
depends on changed between `2026.12.02.3951` and `2026.12.08.3965`. The seven `tools/experiments` scripts were not
re-run for this bump; their inputs overlap with the demo cases above, which gave identical answers.

## Root cause, verified fix and impact (`changetwin/root_cause.py`, Phase 2 task 10, 10 Dec 2026)

**No new Batfish run was made for this task.** The machine had about 1.3 GB of free memory, too little for a
second Batfish container next to the shared one, which this task must not touch. Everything the module relies
on was measured earlier and is listed here; anything not yet measured is treated as "not found", never guessed.

Relied on, with the experiment that measured it:
- **The trace names the denying node and ACL** (`Filter` step, `DENIED`, `GUEST_IN`, `INGRESS_FILTER`) but no line
  (experiment 8, conclusion 1). `root_cause.find_acl_line` reads the node and ACL from the blocked trace.
- **`testFilters` names the line and the file, not the line number** (experiments 7 and 8): columns
  `Node, Filter_Name, Flow, Action, Line_Content, Trace`; `Action` `PERMIT` or `DENY`; the `Trace` column's
  `vendorStructureId.filename` is `configs/edge.cfg`. `batfish_client.parse_test_filters` reads exactly these;
  its unit test uses the `Trace` value experiment 8 printed, copied verbatim. `PybatfishBackend.test_filters`
  sends the arguments experiment 8 sent (`headers` with source and destination address, protocol and ports;
  `nodes`, `filters`, and `startLocation` when the filter step has an input interface).
- **The line text maps to the file line by text inside the ACL block** (experiment 8 conclusion 2):
  `Line_Content` `5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443` is line 37
  ` 5 permit tcp ...` of the `permit` fixture's `edge.cfg`.
- **The route is the `Routing` step where the old and new traces part** (experiment 8 conclusion 3):
  `static 10.1.200.0/24 via ip 10.1.255.6` in T1, `via discard` with `Null0` (`route_null`), and a different
  route (`static 0.0.0.0/0 via ip 10.1.255.1`) when the route was removed (`route_removed`, `LOOP`).
- **Root cause only after the gate passed** (experiment 7 conclusion 3): on `permit_log_cookie` `testFilters`
  names the wrong line, so `build_root_cause` refuses any rule whose checks are not all `pass`.
- **A FAIL of an ALLOW rule can have rows in both action sets** (experiment 8 conclusion 4): the failing flow is
  chosen only among flows whose outcome turned bad, never from a row that still succeeds.
- **Impact rows are per source zone** (experiment 9 conclusion 1) and are example flows; pybatfish cannot cancel
  a running question (conclusion 5), so a fix verification that passes its time limit is reported
  `not_verified` ("timed out after N s") and left to finish.

Not measured, so the module gives `not_found_reason` rather than a line: `Line_Content` of a numbered
`access-list N` entry (it is matched only if its text equals a line of the block); a static route whose next hop
is an interface and an address together; a flow that uses several routes at the hop where the paths part; and
any learned route (`ospf`, `connected`).

**Still to run under `nox -s integration`** (ADR 0006 acceptance tests, task 10): the ACL (`permit`) and route
(`route_null`) fixtures give the right line and a `verified` fix with the live client as the judge; a fix that
breaks another rule gives `not_verified`; a forced tiny time limit gives `not_verified` and an unchanged verdict.
The unit tests check the same logic with experiment 8's traces and `testFilters` rows built by hand from the
printed output above and a fake judge; they are not a substitute for the live run. These were run on 13 Dec
2026; see the next section.

## Root cause live checks (ADR 0006 acceptance, issue #92, 13 Dec 2026)

**Where and on what.** GitHub Actions job `integration` of PR #93
(<https://github.com/Huzaifa-Habib/Change-Twin/actions/runs/49123262608>, `ubuntu-24.04`). The job started the
compose service and printed `compose pin: batfish/allinone@sha256:0d0fa270b04855894d1581769467e82aefc935927d872c0a807d11b277c459fa`,
the same value for `container image` and `repo digests`, and `GET /v2/version` returned
`{"Batfish":"2026.12.08.3965","api_version":"0.0.0"}`. The client was `pybatfish==2026.9.17.3748` (installed by
`uv sync --locked`). Nothing was run on a local Batfish.

**What ran.** `tests/integration/test_root_cause_live.py`, four tests. Each builds a case folder with T1 as the
old snapshot and one fixture as the new one, and runs `pipeline.run_case` with
`BatfishSource(BatfishClient(network_prefix="changetwin-it-rootcause"), <compose digest>)`. The failing flow and
both traces, the `testFilters` lines and the fix verification therefore all come from this Batfish; the judge
is the pipeline's own (`_live_judge`: Batfish, the gate and the `changetwin` verdicts on the patched copy).

**Result.** `80 passed, 2654 deselected in 208.92s (0:03:28)`; the job's JUnit check printed
`tests=80 skipped=0 failed_or_error=0 root_cause_tests=4`. Every assertion below held on the live answers, so
each is what Batfish and the pipeline returned (the test file holds the exact values):

| Check | Fixture | What the run returned |
|---|---|---|
| ACL line and verified fix | `permit` | Verdicts `FPPPPP` in all three workflows. R1 failing flow TCP to `10.1.200.10:443` from the guest subnet, start `@enter(edge[GigabitEthernet0/1])`; old path `edge` (`DENIED_IN`), new path `edge, core, dc` (`DELIVERED_TO_SUBNET`). Responsible line: `acl_line`, `added`, `edge`, `configs/edge.cfg`, block `ip access-list extended GUEST_IN`, new line 37, `5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443`. Fix `remove_line`, status `verified`, "on the patched copy R1 passes with C1 to C3 passed and no rule that passed turns to FAIL". The case folder was byte-identical after the run |
| Route line and verified fix | `route_null` | Verdicts `PPPFPP`. R4 failing flow TCP to `10.1.200.10:443` from the staff subnet, start `@enter(acc[GigabitEthernet0/1])`; old path `acc, core, dc` (`DELIVERED_TO_SUBNET`), new path `acc, core` (`NULL_ROUTED`). Responsible line: `route`, `changed`, `core`, `configs/core.cfg`, block and text `ip route 10.1.200.0 255.255.255.0 Null0`, old and new line 38. Fix `restore_route` with `ip route 10.1.200.0 255.255.255.0 10.1.255.6`, status `verified` (same note, R4) |
| A fix that breaks another rule | `https_moved_up` | Verdicts `FPPPPP` (R2 still passes through the moved line). Responsible line: `acl_line`, `added`, edge line 37, `5 permit tcp 10.1.10.0 0.0.0.255 any eq 443`. Fix `remove_line`, status `not_verified`, "the fix breaks R2: PASS on the new snapshot, FAIL on the patched copy" |
| Forced time limit | `permit`, `FixVerifier` with `time_limit=0.001` | Fix status `not_verified`, "timed out after 0.001 s". The `RuleVerdict`s of all three workflows equal those of the normal `permit` run, and the root cause is the same except the fix status and its reason. The verification thread was then waited for, and no `changetwin-it-rootcause-` network was left |

After every test no network with the test prefix was left. Per-test times (JUnit): 14.3 s (includes the shared
`permit` run), 14.2 s, 15.0 s and 7.6 s.

**Not measured here.** The tests do not show what the timed-out verification thread did after the time limit
(the pipeline does not log it); they only show it ended and left no network.

## Batfish test build `test-2026.12.20.3993` (Trivy HIGH CVEs, 21 Dec 2026)

**Why.** CI job `image-scan` failed on every pull request, for example run 50821981173 (PR #102). Its log, read
with `gh run view 50821981173 --log-failed`, shows the unchanged gate flags and, for the pinned
`batfish/allinone@sha256:0d0fa270…` (`test-2026.12.08.3965`, ubuntu 26.04):

- ubuntu target: `Total: 2 (HIGH: 2, CRITICAL: 0)`, rows `login.defs` and `passwd`, `CVE-2026-150246`, installed
  `1:4.17.4-2ubuntu3.1`, fixed `1:4.17.4-2ubuntu3.2`;
- `usr/bin/pebble (gobinary)`: `Total: 5 (HIGH: 5, CRITICAL: 0)`, package `stdlib`, installed `v1.27.3`,
  `CVE-2026-97044`, `CVE-2026-97048`, `CVE-2026-97049`, `CVE-2026-97050` and `CVE-2026-97053` (fixed `1.27.5`;
  some also list `1.26.12`);
- the `Python` target: `0` (the CVE-2025-47273 entry in `.trivyignore.yaml` still applies);
- `Process completed with exit code 1`.

All seven findings have a fixed version, so the fix is rule 1 of ADR 0010 (bump the digest), not an ignore entry.

| Item | Value | How it was obtained (21 Dec 2026) |
|---|---|---|
| Newest tags on Docker Hub | `test-2026.12.20.3993` (index, updated `2026-12-21T05:08:40Z`), and before it `test-2026.12.20.3992` (`2026-12-20T22:23Z`) and `test-2026.12.20.3991` (`2026-12-20T19:19Z`). Only `test-2026.12.20.3993` was considered | `https://hub.docker.com/v2/repositories/batfish/allinone/tags?page_size=8&ordering=last_updated` |
| Image (OCI index digest) | `batfish/allinone@sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32` (media type `application/vnd.oci.image.index.v1+json`; the Docker Hub tag API gives the same digest) | `docker buildx imagetools inspect batfish/allinone:test-2026.12.20.3993` |
| linux/amd64 manifest | `sha256:5420a6fe346208b4d34179e4765ec6c5f3a278ea313e6df8e6f4a502b6f83cca` | same `imagetools inspect` output |
| linux/arm64 manifest | `sha256:c6b5509c6727fd1b4206b86ee7aa2b24f34b5f2bfeda5b163f080557b8ce993d` | same |
| Image created | `2026-12-21T05:02:30.599019188Z` | `docker buildx imagetools inspect <index digest> --format '{{json (index .Image "linux/amd64")}}'` (reads the config blob only; no layers pulled) |
| Labels | `org.batfish.batfish-version=2026.12.20.3993`, `org.batfish.batfish-tag=faac4ce`, `org.batfish.pybatfish-tag=b289ed2` (same as the previous pin), `org.batfish.allinone-tag=faac4ce_b289ed2`, base `ubuntu` `26.04` | same |
| Entrypoint | `["./wrapper.sh"]` (unchanged; our compose file replaces it) | same |
| pybatfish on PyPI | newest `2026.9.17.3748` (unchanged), so `uv.lock` does not change | `https://pypi.org/pypi/pybatfish/json` |

**Not done locally, and why.** The coordinator reported about 0.6 GB of free memory of 7.9 GB and very little free disk on the laptop.
So the image (over 1 GB) was not pulled, and no Batfish was started. Trivy is installed on the laptop but was
not run: a remote scan still downloads every layer and the vulnerability databases, and the team keeps Trivy
scans in CI to save disk. Therefore the service
version, the Java and Python versions inside the image, the package versions of the fixed findings, the
`setuptools` facts behind the `.trivyignore.yaml` entry, `wrapper.sh` and the `ubuntu` user (uid 1000) were
**not** re-checked in this image. The checks are the CI jobs of the bump pull request: `image-scan` (Trivy, same
flags, reads the pin from `docker-compose.yml`) and `Integration` (`nox -s integration` on the compose digest).
Their real results are added below once they have run.

**Demo evidence.** `evidence/demo/` is **not** regenerated in this change. It was captured on
`test-2026.12.08.3965` (`versions.batfish` `2026.12.08.3965`, `versions.image` `sha256:0d0fa270…` in every
`manifest.json`), and it stays as it is: nothing here edits Batfish output. Effect on the checks, from reading
the tests on 21 Dec 2026:

- Offline checks do **not** need the evidence image to equal the compose pin. `nox -s regression`
  (`changetwin.golden check`) and `tests/unit/test_pipeline.py` take `batfish_image` from the evidence manifest,
  so the golden files and the unit test constant still name `sha256:0d0fa270…` and stay consistent.
- Two **integration** tests do compare the live service with the saved evidence:
  `tests/integration/test_evidence.py::test_case1_evidence_regenerates_identically` asserts
  `manifest["versions"] == saved_manifest["versions"]` (this includes `batfish` and `image`, and the new image is
  read from `docker-compose.yml`), and `tests/integration/test_batfish_client.py` asserts
  `live.versions.batfish == saved.versions.batfish` for the demo cases. With the new pin these compare
  `2026.12.20.3993` with the saved `2026.12.08.3965`.

So the evidence has to be regenerated on the new image by `python -m tools.evidence` against a live Batfish
(as in PR #83), followed by `nox -s update-golden` with the user's approval (the golden `batfish_image` would
change) and the expected versions in `tests/unit/test_pipeline.py` and `tests/unit/test_batfish_client.py`. That
needs a machine with enough memory and is left to the coordinator.

**CI results on PR #104 (21 Dec 2026).** Both read with `gh api repos/.../actions/jobs/<id>/logs`.

- `image-scan` (run 50824099169, job 156853967662), Trivy 0.76.2 with the unchanged flags on
  `batfish/allinone@sha256:d4e9691b…`: **exit code 1**. The ubuntu target is now `0` (CVE-2026-150246 in
  `login.defs`/`passwd` is gone), but `usr/bin/pebble (gobinary)` still gives `Total: 5 (HIGH: 5, CRITICAL: 0)`:
  `stdlib` `v1.27.3`, `CVE-2026-97044`, `CVE-2026-97048`, `CVE-2026-97049`, `CVE-2026-97050`, `CVE-2026-97053`
  (fixed `1.27.5`). So this build does **not** pass the gate on its own. On 21 Dec 2026 it was still the newest
  Batfish tag on Docker Hub. No ignore entry was added; that is a lead decision under ADR 0010.
- `Integration` (run 50824099184, job 156853966913): the job printed `compose pin:` and `container image:` both
  `batfish/allinone@sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32`, and `GET /v2/version`
  returned `{"Batfish":"2026.12.20.3993","api_version":"0.0.0"}`. Result: **`6 failed, 74 passed, 2654 deselected
  in 197.12s`**, `nox > Session integration failed.` The six failures are exactly the evidence-version checks
  described above:
  - `test_batfish_client.py::test_demo_case_facts_equal_saved_evidence[case1..case5]`, each at line 110,
    `assert '2026.12.20.3993' == '2026.12.08.3965'`. The three assertions before it (`live.old == saved.old`,
    `live.new == saved.new`, `live.differential == saved.differential`) held, so the parsed Batfish facts of all
    five demo cases on the new image equal the saved ones;
  - `test_evidence.py::test_case1_evidence_regenerates_identically` at line 40 (the `versions` block: Batfish
    version and image). The line before it, `compare_evidence(SAVED, out) == []`, held, so the case1 answers on the
    new image match the saved answers apart from the volatile fields.

  Every other integration test passed on the new image, including the four root-cause live checks.

**Demo evidence regenerated in GitHub Actions (21 Dec 2026).** New workflow `.github/workflows/evidence-regen.yml`
(read-only token, no secrets, the action SHAs of `integration.yml`, never pushes). Run 50827693486 on PR #104
(commit `35fa768`): it started Batfish from `docker-compose.yml`, checked that the container runs the compose digest,
copied the committed `evidence/demo` into a fresh folder `$RUNNER_TEMP/evidence-regen/evidence`, ran
`uv run --locked --group integration python -m tools.evidence --group demo --evidence-dir <that folder>` (each case:
`wrote 44 files ... (masked values: 0)`), then `python -m tools.evidence verify` (all five `verified`), and uploaded
the folder as artifact `evidence-regen`. `GET /v2/version` in the job: `{"Batfish":"2026.12.20.3993","api_version":"0.0.0"}`.
The committed evidence was copied in first so that the evidence script extends each case's hash chain; it did not
exist before this run because the PR #83 evidence was written before the chain (ADR 0013).

The artifact was fetched with `gh run download 50827693486 -n evidence-regen` and copied into `evidence/demo/`
unchanged (`diff -rq` against the download: no difference). Nothing was edited. `git diff` of the result:

- 200 answer files: exactly 1 line out and 1 in each, the random `instanceName`. No row, column or value changed.
- 5 `manifest.json`: `versions.batfish` `2026.12.08.3965` to `2026.12.20.3993`, `versions.image` to
  `sha256:d4e9691b…`, `run.started_at`, `run.duration_s`, the output SHA-256 values (from the new
  `instanceName`), and the new chain fields `result_sha256: null` and `prev_manifest_sha256`.
- 5 new files `chain/<sha256>.json`; for case1 `cmp` shows the link equals the manifest committed before.
- `summary.json`, `summary.txt` and `change.diff` did not change.

`uv run python -m tools.evidence verify caseN` on the laptop for case1 to case5: each `demo/caseN: verified (head …)`,
exit code 0 (heads `130832a7…`, `37091860…`, `3c73073d…`, `ad2c3ff3…`, `47db2ed7…`). The expected versions in
`tests/unit/test_pipeline.py` (`IMAGE`) and `tests/unit/test_batfish_client.py` now name the regenerated values.

Still open, from these runs: `changetwin.golden check` fails on 15 files, each differing only in
`tool_versions.batfish_image` (`0d0fa270…` to `d4e9691b…`); it needs `nox -s update-golden` with the user's
approval. `tests/unit/test_evidence.py::test_saved_demo_outputs_match_their_manifest_hashes` fails for all five
cases because it expects every file except `manifest.json` to be an output, and the new `chain/` link is not one.
Decision relayed by the coordinator on 21 Dec 2026 ("check chain files apart"): the test now still requires every
non-`chain/` file to be a listed output with a matching SHA-256 (and still 43 outputs), and in addition checks that
each `chain/<name>.json` is named by the chain hash of its content (`manifest_sha256`) and that the head's
`prev_manifest_sha256` names an existing link (or, with no previous head, that there are no links). With the
regenerated evidence it passes for all five cases. The five pebble Go `stdlib` findings
still fail `image-scan`: no ignore entry was added in this branch.

## What an abandoned fix check can still do (issue #94, Phase 3 task 0a, 21 Dec 2026)

Question: after `FixVerifier`'s time limit, the judge thread is abandoned (pybatfish cannot cancel a running
question, experiment 9 conclusion 5). Can it still write files after the run returns?

Source read, not a Batfish run (no Batfish service was needed; the pinned image stays
`batfish/allinone@sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32`). The pinned client wheel
`pybatfish-2026.9.17.3748-py3-none-any.whl` was downloaded from PyPI into a scratch folder; its SHA-256
`901fca27d47ad1aba910c5771be3c78dd6ab6f90d104ab882dacf8dd093c31c2` equals the hash in `uv.lock`. In
`pybatfish/client/session.py`, `Session.__init_snapshot_from_file` (lines 913 to 934), which `init_snapshot` uses for
a folder, reads:

```python
        if os.path.isdir(file_to_send):
            # delete=False because we re-open for reading
            with tempfile.NamedTemporaryFile(delete=False) as temp_zip_file:
                zip_dir(file_to_send, temp_zip_file)
                tmp_file_name = file_to_send = temp_zip_file.name
        ...
        with open(file_to_send, "rb") as fd:
            self.__init_snapshot_from_io(name, fd)

        # Cleanup tmp file if we made one
        if tmp_file_name is not None:
            try:
                os.remove(tmp_file_name)
            except OSError:
                ...
                pass
```

Conclusions:
1. Uploading a snapshot folder writes one zip of it into the system temporary folder. pybatfish removes it after a
   successful upload. It is not removed if the upload raises, and a failed removal is ignored.
2. `BatfishClient.collect` uploads first (after `check_snapshot_dir`), then asks questions and deletes its uniquely
   named network (`temporary_network`). The rest of the pipeline's judge (gate and verdicts) is pure, except that it
   reads the patched copy again.
3. So an abandoned worker can still: finish an upload already under way (the temporary zip above), finish Batfish
   requests already sent, and delete its own network. `FixVerifier` deletes the patched copy before `verify` returns,
   so a later step that reads the copy fails (`check_snapshot_dir` refuses a missing folder before anything is
   zipped). That failure is logged by `root_cause.log_abandoned_outcome`. The worker never writes the case folder,
   the evidence or a `result.json`: only the calling thread builds and writes results.
