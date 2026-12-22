# Phase 3: Product & pilot (Objective 2)

**Status:** approved by the user on 21 Dec 2026 with decisions D1–D4 as proposed, in progress.
**Planning window:** 1 – 31 Mar 2027 (`docs/PHASES.md`). Phase 2 closed early (13 Dec 2026), so Phase 3 can start
as soon as this plan is approved.
**Tag on close:** `v0.5-pilot`
**Starts from:** `v0.3-engine` (`bf52256`)

## Goal
Turn the engine into a product a user can run, and prove it on 20 new cases. By the end:
- `docker compose up` on a clean machine starts Batfish, the API and the web app, all on `127.0.0.1`;
- a user uploads an old/new config zip in the web app, the real pipeline runs, and the report shows each rule's
  verdict with its reason, the root cause and verified fix of every FAIL, the fix hint of every UNKNOWN, the
  impact, the dependency coverage and a plain-English summary;
- the result can be exported as a change record (Markdown and print view), JUnit XML and SARIF;
- 20 pilot cases, with expected verdicts written and confirmed by a member before they run, all give the
  expected verdict, and their results join the golden regression.

## Working rules (unchanged from Phase 2)
- One task = one branch = one PR, each with its own Prompt 8 pack (`docs/study/prompt8/PR-<n>.md`).
- Every PR passes CI (the `verify` sessions) and, if it touches Batfish, the `integration` job. Because the
  laptop has little free memory, heavy checks (integration, image scan, the compose test) run in GitHub
  Actions; the coordinator re-runs the light checks locally and reads the CI logs before merging.
- Unit, module, architecture, functional and regression tests for every module. Hypothesis tests for anything
  that reads untrusted input (uploads, zips, config text).
- **Never invent or edit Batfish output.** New Batfish behaviour is measured first and recorded in
  `docs/batfish_notes.md`.
- Schema changes need the four-member review of the Phase 0 formats. Golden files change only through
  `nox -s update-golden -- --reason "<why>"` with the user's approval.
- Agents never edit another member's files; a cross-module need becomes a GitHub issue to the owner.
- Security checklist on every line (OWASP Top 10 and API Top 10, XSS, zip slip, ReDoS, size, time and rate
  limits, untrusted config and Batfish text). Config lines, warnings, names and hints are rendered as plain text
  only.
- 🔔 Human gates are flagged to the lead as soon as they come up.

## Tasks, in order

### Round 0: carried over from Phase 2 (small, run first)
#### 0a. [x] Root-cause error handling (issue #94), owner Hasan (`hasan-m2-m3`) (done by hasan-m2-m3, review: Hasan; #108; follow-up #107 in task 3)
- Decide and test what `pipeline._root_cause` does when `build_root_cause` raises `RootCauseError`: the
  verdict stays, `root_cause` records "not built" with the reason, and the run does not fail. Log the abandoned
  fix-verify thread after a timeout.
- Files: `changetwin/pipeline.py`, `changetwin/root_cause.py`, tests.
#### 0b. Lint "not understood" blocks shown (issue #81), owner Huzaifa (`huzaifa-m5`)
- The result and report list the ACL blocks the lint could not read, as plain text.
- Files: `api/`, `web/src/report/`, tests. A schema change, if any, joins task 3.
#### 0c. [x] Dependency updates, coordinator (done 22 Dec 2026: #96, #99, #100, #111 merged after fresh CI; #101 replaced by #111)
- Dependabot #96, #99, #100 and #101 (minor and patch groups) are merged one at a time if CI is green. #13, #17
  stay held (ADR 0005). #73 is never merged (ADR 0010).

### Round 1 (no shared files; run in parallel, at most 3 agents)
#### 1. [x] Facts for the fix hints, owner Owais (`owais-m1`) (done by owais-m1, review: Owais; #105)
- Pure functions that give, for a gate finding, the device file that should exist, the two ends of a missing
  link (device and interface from the inventory), and the file, line, block and text of an unparsed line.
- Files: `changetwin/inventory.py`, `changetwin/ios_blocks.py` (or a new M1 module), tests with Hypothesis.
#### 2. [x] Pilot case folders, owners Owais and Hasan (`owais-m1`, then `hasan-m2-m3`) (done by owais-m1 #109, #117 and hasan-m2-m3 #112; review: Owais, Hasan; 🔔 member confirmation of the 20 drafts still open)
- 20 case folders in `cases/pilot/` (mix in decision D1), each with old/new snapshots, `case.yaml` and a drafted
  `expected` per rule, marked `expected_confirmed_by: null`. Owais builds the configs; Hasan drafts the expected
  verdicts from the spec, before any case is run.
- `cases/pilot/LOG.md` started. *(Owais's part done by owais-m1, review: Owais; #109 — interim ids `Tn-<code>-9k` until task 3 widens the id pattern; Hasan's review of the drafts in progress.)*
- 🔔 **Human gate:** a member reads each draft and sets their name in `expected_confirmed_by` before task 12
  runs the cases. No case runs before that.
#### 3. Result format changes for Phase 3, owner Huzaifa (`huzaifa-m5`)
- One schema PR: `rules[*].fix_hint` (only on a `changetwin` UNKNOWN, required there), `rollout` (status,
  unsafe states, safe order, "exhaustive" or "not exhaustive"), and #81's field if needed. Validators, the
  exported JSON Schemas and examples.
- 🔔 **Human gate:** all four members review it (`docs/approvals/phase-3-formats.md`).
#### 4. [x] Evaluation dry run, owner Jahanzaib (`jahanzaib-m4`) (done by jahanzaib-m4, review: Jahanzaib; #106)
- `ml/run_eval.py` reads saved `result.json` files (demo cases and synthetic rows) and writes the summary table
  (accuracy, false PASS, unnecessary UNKNOWN per workflow) to a temporary folder. It is a dry run, so no real
  metrics are reported.
- Files: `ml/run_eval.py`, tests.
#### 5. [x] Containers and compose, owner Huzaifa (`huzaifa-m5`) (done by huzaifa-m5, review: Huzaifa; #116)
- Dockerfiles for the API and the web app (multi-stage, non-root, base images pinned by digest), nginx with the
  security headers (CSP `default-src 'self'`, `nosniff`, `no-referrer`, `frame-ancestors 'none'`), and the full
  `docker-compose.yml`: every port on `127.0.0.1`, `no-new-privileges`, `read_only` where possible, and
  healthchecks.
- A CI job starts the stack on a fresh runner and checks health and the headers (decision D3). The Trivy scan
  covers the new images.

### Round 2
#### 6. Fix hint for every UNKNOWN, owner Hasan (after 1 and 3)
- `fix_hint` built from the gate's findings (C1 missing device, C2 missing link, C3 unparsed line) using task 1's
  facts. Unit tests: one hint per check.
#### 7. Pipeline outputs: JUnit and SARIF, owners Huzaifa (format) then Hasan (CLI)
- Huzaifa: pure mappings from a result to JUnit XML and SARIF 2.1.0, with the SARIF schema pinned in the
  repository and validation tests.
- Hasan: `--formats json,junit,sarif` in the CLI, writing `result.junit.xml` and `result.sarif` next to
  `result.json`; `docs/pipeline.md` with a local `pre-push` hook and a self-hosted runner example.
- Tests: the FAIL and UNKNOWN counts in all three files are equal.
#### 8. Safe rollout order, owner Hasan (after 3)
- Intermediate snapshots in fresh temporary folders; exhaustive search for at most 4 changed devices, otherwise
  the user's order plus a deterministic greedy search marked "not exhaustive"; a snapshot cap and a time limit.
  Batfish timing measured and recorded first.
- Tests: a fake-oracle unit test that finds the only safe order among 24 using exactly 2^k − 2 states; a T1
  fixture that breaks R6 in one order only (integration); forward verdicts identical with rollout on and off.
#### 9. [x] API wired to the pipeline, with safe upload, owner Huzaifa (after 5) (done by huzaifa-m5, review: Huzaifa; #122)
- `POST` upload of an old/new zip:
  - limits: at most 20 MB per file, 200 entries and 100 MB uncompressed;
  - only `.cfg`/`.txt` under `configs/`;
  - absolute paths, `..`, symlinks and duplicate names are rejected;
  - every resolved path is checked to stay inside the target;
  - files are extracted into a fresh folder.
- The run itself (decision D2): one run at a time, a time limit, an id-checked result. Out-of-scope diffs get
  the helpful error from issue #5. Rate limits stay; no stack traces.
- Tests: abuse tests (oversize, zip bomb, zip slip, symlink, wrong extension, duplicate names), and Hypothesis
  on the extractor. No endpoint or UI action applies a fix.
#### 10. Report and web sections, owner Huzaifa (after 3 and 6)
- Each rule shows its verdict and reason, plus dependency coverage.
- Each FAIL shows its root-cause line and the fix, marked "Advice only. Not applied to your files.", with its
  verification status.
- Each UNKNOWN shows its fix hint.
- The "Unintended impact" section states its status in words; `timed_out` and `incomplete_input` are never
  shown as "no impact".
- Compliance references: only the verified rows of `docs/compliance_mapping.md`, never the word "compliant".
- A plain-English summary from fixed templates, with no language model.
- The topology view (ADR 0009, decision D4):
  - built from `inventory_new.json`;
  - the failing path is highlighted hop by hop, with a text hop list;
  - the drop marker is not shown by colour alone;
  - it works from the keyboard.
- Tests: hostile text (`<script>`, `"><svg onload=...>`, very long lines) renders as text; axe and jsx-a11y
  checks; golden summaries.
#### 11. Change record, owner Huzaifa (after 10)
- `changetwin/change_record.py` (pure Markdown builder), `GET /api/results/{case_id}/change-record.md`, print
  view `/results/<case_id>/record` with a print style sheet. Sections as in `docs/PHASES.md`, including the
  evidence hashes and the chain head, and blank fields for people.
- Tests:
  - golden records;
  - hostile text stays inside code blocks;
  - seeded secrets never appear unmasked;
  - axe on the print view.

### Round 3
#### 12. Run the pilot, owners Hasan and Owais (after 2's 🔔 gate, 6, 7 and 8)
- Run all 20 pilot cases under the three workflows, with evidence saved through the hash chain. Any verdict
  that differs from the confirmed expectation is investigated from the trace and logged in `cases/pilot/LOG.md`.
  The expectation is never edited to match.
- 🔔 **Human gate:** for every pilot FAIL, a member reads the root cause and fix and writes "agree" or "disagree,
  because ..." in `cases/pilot/LOG.md`.
#### 13. Pilot golden regression and exports, owner Huzaifa (after 11 and 12)
- Pilot results added through `nox -s update-golden`. Every pilot case gets a JUnit file, a SARIF file and a
  change record, checked against `result.json` and the manifest.
- 🔔 **Human gate:** the user approves the golden reason.

## Exit criteria (from `docs/PHASES.md`)
- [ ] 20 of 20 pilot cases correct, with every expected verdict confirmed by a named member.
- [ ] `docker compose up` works on a clean machine (CI job on a fresh runner); upload abuse tests pass;
  Trivy shows no high or critical issues.
- [ ] Enhancement checks (ADRs 0006, 0007, 0009):
  - hostile text renders as text in the report, the impact section and the topology view;
  - the topology view works under the production CSP;
  - jsx-a11y passes;
  - `timed_out` and `incomplete_input` are never shown as "no impact";
  - there is no endpoint or UI action that applies a fix;
  - every pilot FAIL has a member's note in `cases/pilot/LOG.md`.
- [ ] Quality checks (ADR 0012):
  - every pilot FAIL has a `root_cause` with its line, in the result and the report;
  - every pilot UNKNOWN has a `fix_hint`, in the result and the report;
  - the schema rejects a `changetwin` UNKNOWN without `fix_hint`, and a `fix_hint` anywhere else;
  - there is one hint test each for C1, C2 and C3;
  - hostile hint text renders as text.
- [ ] Industry checks (ADR 0013):
  - every pilot change record's hashes match the manifest, with no unmasked secret;
  - only verified compliance references are shown, and the templates never say "compliant";
  - the FAIL and UNKNOWN counts in JUnit and SARIF equal those in `result.json`, and the SARIF file validates
    against the pinned 2.1.0 schema;
  - the rollout fixture reports its unsafe state and the safe order;
  - forward verdicts are identical with rollout on and off;
  - every pilot impact summary matches `result.json`.
- [ ] 🔔 The Phase 3 schema changes are approved by all four members (`docs/approvals/phase-3-formats.md`).
- [ ] A Prompt 8 pack exists for every PR merged in the phase; members write their own learning rows.
- [ ] CI (the `verify` sessions) and the `integration` job are green on `main`.
- [ ] `CHANGELOG.md` and `docs/progress.md` updated; tag `v0.5-pilot` proposed and confirmed by the user.

## Decisions (approved by the user on 21 Dec 2026, as proposed)
- **D1. Pilot mix.** 20 cases, roughly the dataset's shares:
  - 5 ACL violations and 5 route violations;
  - 2 each of missing device, missing link and unsupported command;
  - 3 safe cases and 1 safe case with an unrelated warning.
  - They are spread over T1 (6), T2 (7) and T3 (7).
  - The ids carry a `P` number (for example `T2-RTE-P03`), so the Phase 4 generator cannot reuse them (as in
    #58). If the case-id pattern rejects that, task 3 widens it.
- **D2. How the API runs a case.** As a background job: upload, receive a run id, then poll for the result. Only
  one run at a time, because Batfish needs most of the memory, with a time limit. A second upload waits or gets
  a clear "busy" message.
- **D3. "Clean machine" test.** A GitHub Actions job builds the images and starts the stack on a fresh runner,
  then checks health, the headers and one demo upload. It runs in the cloud because the laptop has too little
  free memory.
- **D4. Topology view.** Drawn as plain SVG from the inventory with a fixed layout, with no new graph library,
  so the CSP stays `default-src 'self'` and the supply chain stays small.

## Risks
| Risk | Effect | Mitigation |
|---|---|---|
| A pilot case does not behave as expected in Batfish | Pilot below 20/20 | Expected verdicts drafted from the spec and confirmed before running; differences investigated from the trace and logged, never edited to fit |
| Rollout search is slow on bigger changes | Time limits hit | Exhaustive only for ≤ 4 devices; snapshot cap and time limit; timing recorded; T4 tuning stays in Phase 5 |
| Upload is the main attack surface | Zip slip, zip bomb, XSS | Limits from CLAUDE.md, Hypothesis tests on the extractor, plain-text rendering, CSP |
| Laptop memory | Local Batfish and compose runs fail | Heavy runs in GitHub Actions; one run at a time in the API |
| Many M5 tasks on one member | Bottleneck for Huzaifa | Round 1 and 2 M5 tasks share no files and run in parallel with others; the order above puts the API and report after the schema |
| Schema review needs four people | Delay | One schema PR early in Round 1 (task 3) |

## Verification evidence
(Filled at phase close with the real CI and integration run results.)
