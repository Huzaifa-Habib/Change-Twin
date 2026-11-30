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
