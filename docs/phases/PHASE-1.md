# Phase 1: Lab networks & proof (Objective 1)

**Status:** closed on 5 Dec 2026 (tag `v0.1-labs`, confirmed by the user). Approved by the user on 1 Dec 2026.
**Planning window:** to 31 Jan 2027 (Objective 1 date in `docs/PHASES.md`). Phases run strictly in order.
**Tag on close:** `v0.1-labs`
**Starts from:** `v0.0-foundation` (00296752)

## Goal
Prove, with real Batfish output, that the three lab networks are correct and that the coverage gate's idea
works before the engine is written. By the end:
- T1, T2 and T3 all parse cleanly.
- Every inventory matches what Batfish sees.
- All six rules hold in every baseline network.
- The five demo cases exist and have been run.
- Their evidence is saved with versions and hashes.
- The Batfish behaviours that Phases 2–4 depend on are measured, not assumed.

## Working rules (unchanged from Phase 0)
- One task = one branch = one PR. Each PR includes its own Prompt 8 pack (`docs/study/prompt8/PR-<n>.md`).
- Every PR passes `nox -s verify` and CI. Every task that touches Batfish also passes `nox -s integration`.
  The coordinator re-runs both before merging.
- Every module gets unit, module, architecture, functional and regression tests. Problems are fixed in the same
  task.
- Security on every commit:
  - Configs are fictional, and use documentation ranges or the spec's 10.X plan.
  - No passwords, secrets or community strings in lab configs.
  - The secret-file hook and gitleaks run on every commit.
- **Never invent or edit Batfish output.** Every Batfish claim is backed by a real run, recorded in
  `docs/batfish_notes.md`.
- 🔔 Human gates are flagged to the lead as they come up: expected verdicts confirmed by a member, and the
  supervisor seeing the evidence.

## Tasks, in order

### 1. [x] T1 rules and T2 network (done by owais-m1, review: Owais; merged in #36)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/t2-network` · **Depends on:** nothing
- **Files:**
  - `networks/T1/rules.yaml` (R1–R6 for T1).
  - `networks/T2/configs/{edge,core1,core2,floor1,floor2,dc,mgmt}.cfg`. OSPF area 0 everywhere, edge originates
    the default route, and `GUEST_IN`/`PRINTER_IN` sit on floor1. Two paths for every rule.
  - `networks/T2/inventory.json`, `networks/T2/rules.yaml`, `networks/T2/README.md`.
  - `tests/unit/test_networks_t2.py`, `tests/integration/test_networks_t2.py`.
- **Tests:**
  - Inventory and rules load through the schema loaders.
  - The file name equals the hostname, and the RANCID header is present.
  - Interfaces in the configs equal those in the inventory, both ways.
  - The /30 links are unique, and there are no secret lines.
  - OSPF `network` statements cover every link and loopback.
  - Integration: every file PASSED; `layer3Edges` equals the inventory links in both directions; `initIssues`
    is empty (or every entry explained in the README).

### 2. [x] T3 network (done by owais-m1, review: Owais; merged in #37)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/t3-network` · **Depends on:** nothing (runs in parallel with 1)
- **Files:**
  - `networks/T3/configs/` for the 8 devices in PROJECT_SPEC §2, with separate OSPF per site.
  - Static routes across the WAN, with redistribution on both WAN routers. Per the Owais study guide, check
    whether wan-br needs `default-information originate`, and whether wan-hq routes cover the branch loopbacks
    for R6.
  - `inventory.json`, `rules.yaml`, `README.md`, and unit and integration tests as in task 1.
- **Tests:** as task 1, plus a check that R1, R3 and R4 traffic crosses the WAN link.

### 3. [x] Batfish experiments (the "candidate hunt") (done by hasan-m2-m3, review: Hasan; merged in #42)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m2/batfish-experiments` · **Depends on:** nothing (uses T1)
- **Files:** `docs/batfish_notes.md` (new sections), `tools/experiments/` (small scripts, typed, kept for
  reproducibility) and the fixtures they use.
- **Experiments, each with the command, the real output and a conclusion:**
  1. Real IOS commands that Batfish flags (unrecognised or partially recognised), as candidates for demo case 3,
     demo case 4 and the 10 `incomplete_command` cases. Never typos. Cite a Cisco command reference for each.
  2. Whether `parseWarning.Line` matches 1-based file line numbers (needed by M1 blocks and C3).
  3. The columns of `undefinedReferences`, and an ACL applied but never defined (the demo case 4 fallback).
  4. `reachability` with SUCCESS and FAILURE on T1, and the full set of dispositions seen.
  5. Which disposition a missing `core.cfg` gives R1 (expected `INSUFFICIENT_INFO`; to be confirmed).
  6. `differentialReachability` on a T1 change: rows per changed flow, `maxTraces`, run time. Inputs to ADR 0007.
  7. `testFilters` / `searchFilters` returning the matching ACL line. An input to ADR 0006.
- **Tests:** each experiment script has a unit test for its pure parsing part; an integration test re-runs
  experiments 2 and 3 so the notes cannot drift silently.

### 4. [x] Baseline rule check (done by hasan-m2-m3, review: Hasan; merged in #53)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m2/baseline-check` · **Depends on:** 1, 2
- **Files:** `tools/baseline_check.py`, `tests/unit/test_baseline_check.py`,
  `tests/integration/test_baseline.py`.
- **What it does:**
  - For each network, it loads the snapshot.
  - For each rule in `rules.yaml`, it runs reachability and applies the "ok" definition from PROJECT_SPEC §6:
    any destination for DENY, every destination for ALLOW.
  - It asserts that all six rules hold, and that `layer3Edges` equals the inventory.
  - Output is a table per network. The exit code is non-zero on any failure.
- **Tests:**
  - Unit: the ok logic for DENY and ALLOW on canned trace rows, including partial ALLOW.
  - Negative: a deliberately broken copy of T1, made in a temp folder, makes the check fail.
  - Integration: T1, T2 and T3 all hold.
  - Security: no input path escapes the networks folder.

### 5. [x] Demo cases 1–5 (done by owais-m1, review: Owais; verdicts confirmed by Huzaifa for the team; merged in #57)
- **Owner:** Owais (`owais-m1`) builds; Hasan (`hasan-m2-m3`) runs · **Branch:** `m1/demo-cases` · **Depends on:** 3, 4
- **Files:** `cases/demo/case1`–`case5/`, each holding:
  - `old/configs/`, `new/configs/`, `inventory_old.json`, `inventory_new.json`, `rules.yaml` and `case.yaml`;
  - a README describing the change.
- **Expected verdicts:** drafted from PROJECT_SPEC §7, with `expected_confirmed_by: null`.
  🔔 A member confirms each one before it is run. Cases 3 and 4 use the commands found in task 3.
- **Tests:**
  - Every case loads through `load_case`.
  - The old snapshot passes the baseline check, and the change touches only the new snapshot.
  - The case id, category and expected value are consistent; the schema enforces this.

### 6. [x] Evidence tool and demo evidence (done by hasan-m2-m3, review: Hasan; merged in #61)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m2/evidence` · **Depends on:** 5
- **Files:** `tools/evidence.py`, `evidence/demo/case1`–`case5/`, and unit and integration tests.
- **What it saves:** the raw Batfish facts from PROJECT_SPEC §6 for both snapshots, plus:
  - the Batfish version, image digest and pybatfish version;
  - the SHA-256 of every input file;
  - the run time.
- **Masking:** passwords and community strings are masked in the evidence copies only, never in files given to
  Batfish (threat-model control C35).
- **Results:** cases 1, 2 and 5 must produce real saved outputs. Cases 3 and 4 are recorded exactly as they
  behaved.
- **Tests:** unit tests for the masking (Hypothesis on random config text) and the hash manifest; an integration
  test regenerates case 1's evidence and compares it with the saved copy, ignoring volatile fields.

### 7. [x] Rubric examples and a training dry run (done by jahanzaib-m4, review: Jahanzaib; merged in #39)
- **Owner:** Jahanzaib (`jahanzaib-m4`) · **Branch:** `m4/train-dry-run` · **Depends on:** nothing
- **Files:**
  - `ml/rubric.md`: abstract worked examples only, with **no labels for any case**.
  - `ml/features.md`: closes issue #11.
  - `ml/train.py`: a dry run on clearly synthetic rows produced by a seeded generator, never stored as labels;
    leave-one-topology-out, macro-F1, the baseline and the SHA-256 model hash.
  - `tests/unit/test_train.py`.
- **Tests:** a deterministic dry run with the seed fixed; the leakage guard (a test topology is never seen in
  training); the model hash is written and checked before loading; and an architecture test that `ml/` never
  reads `cases/` labels in Phase 1.

### 8. [x] Report-page mock-up and supervisor pack (done by huzaifa-m5, review: Huzaifa; merged in #38)
- **Owner:** Huzaifa (`huzaifa-m5`) · **Branch:** `m5/report-mockup` · **Depends on:** nothing (uses
  `docs/schemas/examples/result.json`)
- **Files:**
  - A `web/` report page rendering a sample `result.json`. All text is rendered as plain text, and the page is
    accessible: verdicts are shown with text, not colour alone. Vitest + RTL + axe tests.
  - `docs/supervisor/phase-1-evidence.md`: a one-page summary of the Phase 1 evidence for the supervisor.
    🔔 The lead records the meeting.
  - The slide outline and a backup-video storyboard. The video itself is recorded by the team.
  - The first PR of the phase also adds the `docs/ai_usage.md` rows for #31 and #32.
- **Tests:** render tests for PASS, FAIL and UNKNOWN; a test that a `<script>` in a warning is shown as text; no
  `dangerouslySetInnerHTML` (ESLint already blocks it).

### 9. [x] Supply-chain hardening (added on approval, 1 Dec 2026) (done by huzaifa-m5, review: Huzaifa; merged in #35)
- **Owner:** Huzaifa (`huzaifa-m5`) · **Branch:** `m5/supply-chain` · **Depends on:** nothing
- **Why:** CLAUDE.md already requires a Trivy image scan; this task builds it, together with the other checks
  professional teams run on every build. No scope change; recorded in ADR 0010.
- **Files:**
  - `.github/workflows/ci.yml`: a Trivy scan of the pinned Batfish image digest, failing on fixable HIGH or
    CRITICAL findings (with a documented, reviewed `.trivyignore` only when needed).
  - CycloneDX SBOMs for the Python (uv lock) and npm dependencies, uploaded as CI artifacts.
  - `.github/workflows/scorecard.yml`: an OpenSSF Scorecard workflow with SHA-pinned actions and least privilege.
  - `docs/adr/0010-supply-chain-checks.md` and `docs/threat_model.md` (control status updated).
- **Tests:** CI green with the new jobs; a negative test showing Trivy fails on a known-vulnerable image (run
  locally, not committed); every new action pinned to a full SHA.

## Order and parallel work
- **Round 1:** tasks 1, 2, 3, 7, 8 and 9 share no files and run in parallel, each in its own worktree.
- **Round 2:** task 4, after 1 and 2.
- **Round 3:** task 5, after 3 and 4.
- **Round 4:** task 6.

## Exit criteria (from `docs/PHASES.md`)
- [x] Every file of T1, T2 and T3 PASSED.
- [x] `layer3Edges` equals each inventory.
- [x] The baseline check shows all six rules hold in every network.
- [x] Demo cases 1, 2 and 5 produce real saved outputs; cases 3 and 4 are recorded as they actually behaved.
- [x] 🔔 The supervisor has seen the evidence, recorded by the lead in `docs/supervisor/phase-1-evidence.md`.
- [x] A Prompt 8 pack exists for every PR merged in the phase (task and ADR PRs; see the note below).
- [x] `nox -s verify` and `nox -s integration` are green; CI is green on `main`.
- [x] `CHANGELOG.md` and `docs/progress.md` are updated, and the tag `v0.1-labs` is proposed and confirmed by the
  user.

## Risks
| Risk | Effect | Mitigation |
|---|---|---|
| Too few real IOS commands that Batfish flags | demo case 3/4 and `incomplete_command` cases short | task 3 searches early; the spec allows moving the remainder to device/link cases with an ADR |
| T3 WAN redistribution subtleties (default route, loopbacks for R6) | baseline fails on T3 | flagged in the Owais guide; the baseline check finds it; fix in task 2 |
| Batfish behaviour differs from what the ADRs assume | Phase 2 designs built on sand | task 3 measures it first; ADRs 0006/0007 are updated from real output |
| Docker Desktop stops (seen at the Phase 0 close) | integration runs fail | the coordinator checks `docker info` before every integration run |
| Expected verdicts not confirmed by a member | demo cases cannot count | 🔔 flagged to the lead as soon as task 5 drafts them |

## Verification evidence
Recorded by the coordinator on 5 Dec 2026, from runs on `main` at `8fec3aa` (after PR #63) in a clean worktree.

- `nox -s verify` (local, `HYPOTHESIS_PROFILE=ci`): exit 0, "Ran 7 sessions in 7 minutes", all successful.
  lint "All checks passed!"; typecheck successful; tests **916 passed, 59 deselected** (integration), coverage
  100% lines and branches in total (1133 statements, 266 branches), `changetwin/` 100% (698 statements, gate
  90%), `api/` 100% (gate 80%); security successful (pip-audit "No known vulnerabilities found", gitleaks "no
  leaks found"); regression "0 golden cases (tests/golden has no case files yet)"; web "Tests 54 passed (54)".
- `nox -s integration`: **59 passed, 916 deselected** in 307.95 s, session successful, against the pinned
  Batfish `batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b`
  (service 2026.12.02.3951), container healthy and bound to 127.0.0.1.
- CI on `main` at `8fec3aa`: https://github.com/Huzaifa-Habib/Change-Twin/actions/runs/47532471182, conclusion
  **success**; Scorecard https://github.com/Huzaifa-Habib/Change-Twin/actions/runs/47532471198, **success**.
- Lab networks (`tools/batfish_smoke.py networks/T1`, `T2`, `T3`): "smoke: OK, all 5 file(s) PASSED", "all 7",
  "all 8". pybatfish `initIssues` and `parseWarning`: 0 rows each for T1, T2 and T3.
- Baseline check (`uv run --group integration python -m tools.baseline_check`, 5 Dec 2026 at `aadf9f1`): exit 0,
  "baseline: OK, all rules hold in T1, T2, T3". Table in `docs/supervisor/phase-1-evidence.md` section 3.
- Demo evidence: `evidence/demo/case1`–`case5/` from real runs of `tools/evidence.py` (#61); the coordinator
  re-ran `tests/integration/test_evidence.py` (2 passed: case 1 regenerated and matched the saved copy) and read
  every saved summary. Results in `docs/supervisor/phase-1-evidence.md` section 4.
- Supervisor: saw `docs/supervisor/phase-1-evidence.md` on 5 Dec 2026 and said "good keep it up", as reported
  by the lead and recorded on that page by the coordinator on his instruction.
- Prompt 8 packs: every task and ADR PR of the phase has one (#34–#39, #42–#44, #47, #48, #50–#53, #56, #57,
  #61, #62). The bookkeeping PRs (#45 tracker, and the records PRs #46, #54, #55, #59, #63) have none, as at
  the Phase 0 close.
- Tool versions at close: Python 3.12.16 (uv-managed), uv 0.13.10, nox 2026.10.20, Node v26.13.1 / npm 11.7.0,
  Docker Engine 29.10.1, gitleaks 8.30.1, Batfish 2026.12.02.3951 (digest above), pybatfish 2026.09.17.3748.

### Open items carried into Phase 2
- Issue #5 (Owais): derive `change_type` from the diff; reject uploads touching neither ACL nor routing.
- Issue #58: reserve the demo case ids so Phase 4 generated cases cannot reuse them.
- Reviews still pending: Owais on PR #4 (from Phase 0) and on the #57 code.
- Dependabot PRs #13 (TypeScript 7) and #17 (ESLint major), held by ADR 0005.
- ADR 0013 open questions 1 to 5 (lead), and the ISO/IEC 27001:2022 control IDs, still unverified.
- Learning rows in `docs/learning/` are written by members before the viva.
