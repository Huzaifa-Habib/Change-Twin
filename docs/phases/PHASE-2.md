# Phase 2: Core engine (M1–M3)

**Status:** approved by the user on 5 Dec 2026, in progress. The three open questions were answered "yes" (below).
**Planning window:** 1 Feb – 10 Mar 2027 (`docs/PHASES.md`). Phase 1 closed early (5 Dec 2026), so Phase 2 can
start as soon as this plan is approved. Phases run strictly in order.
**Tag on close:** `v0.3-engine`
**Starts from:** `v0.1-labs` (79425ac)

## Goal
Turn the Phase 1 proof into a working engine. By the end, `python -m changetwin.cli` takes a case folder and
writes a `result.json` for each workflow (`batfish_only`, `any_warning`, `changetwin`), and:
- the coverage gate (C1 to C4) refuses PASS whenever an input a rule depends on is missing or not understood;
- every `changetwin` FAIL carries its root cause (the responsible config line) and a verified fix (ADRs 0006,
  0012), with the bounded impact query (ADR 0007) and the path data (ADR 0009);
- every result carries the rollback check, dependency coverage and ACL lint (ADR 0013 items 4, 8, 9), and the
  evidence manifests form a verifiable hash chain (item 6);
- the five demo cases give the spec's verdicts under all three workflows, held in golden files;
- the API and the React app run on mock data, with security tests and request limits.

## What Phase 1 measured that this phase must follow
These are real Batfish results (`docs/batfish_notes.md`, `docs/supervisor/phase-1-evidence.md`). The design
below depends on them; none of them is re-guessed here.
1. **A missing device file is not a parse failure** (experiment 5). C1 compares the inventory's device list with
   the snapshot's files; it does not look for a `FAILED` status. `INSUFFICIENT_INFO` appears only if a traced
   flow reaches the missing device.
2. **`PASSED` does not mean understood** (experiment 1, demo case 4). C3 reads `parseWarning`, `initIssues` and
   `undefinedReferences`, never only `fileParseStatus`.
3. **A flagged ACL line is dropped** (experiment 1, demo cases 3 and 4): Batfish analyses a network without the
   change. This is the false PASS C3 exists to refuse.
4. **Warnings can land on the next line, or vanish before `!`** (experiments 1 and 2). C3 maps a warning to the
   block that contains its line, and a warning on the first line after a block also counts against the block
   before it.
5. **An undefined ACL lets traffic through** with no parse warning (experiment 3). Only `undefinedReferences`
   shows it, so C3 reads it.
6. **`differentialReachability` does not count `DENIED_IN` → `INSUFFICIENT_INFO` or `LOOP` as a change**
   (demo cases 1 and 2: 0 changed flows for R1). The gate and the verdict never rely on it; it is used only for
   the impact report (ADR 0007).
7. **Known blind spot:** an ACL entry with `reflect` is mishandled with no warning (control c01). No gate check
   can see it; it is listed in the README of `gate.py` and in the report as a known limit.

## Working rules (unchanged from Phase 1)
- One task = one branch = one PR, each with its own Prompt 8 pack (`docs/study/prompt8/PR-<n>.md`).
- Every PR passes `nox -s verify` and CI; every task that touches Batfish also passes `nox -s integration`.
  The coordinator re-runs both before merging.
- Every module gets **unit, module, architecture, functional and regression** tests, and problems are fixed in
  the same task. Parsers and anything reading untrusted text get Hypothesis property tests.
- **Never invent or edit Batfish output.** Every Batfish behaviour code relies on is first measured and recorded
  in `docs/batfish_notes.md`.
- Security on every commit: the secret-file hook and gitleaks; no `shell=True`, `eval`, `exec` or unpickling;
  paths checked to stay inside their base folder.
- **Schema changes** (`changetwin/schema.py`, `docs/schemas/`) need the four-member review of the Phase 0
  formats. **Golden files** change only through `nox -s update-golden -- --reason "<why>"` with the user's
  approval.
- Agents never edit another member's files; a cross-module need becomes a GitHub issue to the owner.
- 🔔 Human gates are flagged to the lead as soon as they come up (listed under each task).

## Tasks, in order

### Round 1 (no shared files; run in parallel)

#### 1. [x] Config blocks and line mapping (done by owais-m1, review: Owais; #69)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/ios-blocks` · **Depends on:** nothing
- **Files:** `changetwin/ios_blocks.py`, `tests/unit/test_ios_blocks.py`, `changetwin/README.md` section.
- **What it does:** splits a config into blocks (PROJECT_SPEC §6: a block starts at an unindented line and owns
  the indented lines under it; `!` and blank lines end it; numbered `access-list N` lines form one block), with
  1-based line numbers for old and new files. Maps a Batfish line (file, line) to its block, including the
  "first line after a block counts against the block before it" rule (Phase 1 finding 4). Gives the block-level
  diff of old against new (used by tasks 9, 10 and 12) and builds a patched copy of a config in a fresh
  temporary folder (ADR 0006).
- **Tests:** unit cases per rule, LF and CRLF; Hypothesis: every line belongs to exactly one block or to none,
  re-joining blocks gives the original text, line numbers are stable; regression on the T1–T3 configs and the
  demo cases (block names and line ranges match the Phase 1 warnings, e.g. demo case 3 line 37 is in
  `GUEST_IN`).

#### 2. [x] Inventory loader and dependency sets (done by owais-m1, review: Owais; #68)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/dependency-sets` · **Depends on:** nothing (uses task 1's
  block names through a small interface agreed in the PR)
- **Files:** `changetwin/inventory.py`, `changetwin/dependency.py`, their unit tests.
- **What it does:** loads and validates both inventories and `rules.yaml` through `changetwin/schema.py`; builds
  the NetworkX graph; for each rule returns the dependency set of PROJECT_SPEC §6: devices and links on every
  simple path, the interfaces on them plus the zone interfaces, the ACL blocks applied on those interfaces, and
  every routing block on the path devices.
- **Tests:** hand-checked dependency sets for R1–R6 on T1, T2 and T3; Hypothesis on generated small graphs
  (every returned link lies on a simple path; the source and destination devices are always included);
  rejection of a rule whose zone or device is not in the inventory.

#### 3. [x] Secret masking moved into M1 (done by owais-m1, review: Owais; #66)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/secrets` · **Depends on:** nothing
- **Files:** `changetwin/masking.py`, its tests. `tools/evidence.py` keeps working unchanged in this task;
  Hasan switches it to import from `changetwin.masking` in task 13 (issue opened by Owais).
- **What it does:** the masking of passwords and community strings for evidence and report copies only
  (threat model C35), moved from `tools/evidence.py` into the spec's M1 module so the API and the report use the
  same code. Never applied to files given to Batfish.
- **Tests:** the Phase 1 masking tests carried over, plus Hypothesis (idempotent, spacing kept, an injected
  secret never survives, text without trigger words unchanged).

#### 4. [x] Batfish client and the Phase 2 experiments (done by hasan-m2-m3, review: Hasan; #75)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m2/batfish-client` · **Depends on:** nothing
- **Files:** `changetwin/batfish_client.py`, unit and integration tests, `docs/batfish_notes.md` (new sections),
  `tools/experiments/` (new scripts).
- **What it does:** loads both snapshots in a uniquely named network that is deleted afterwards, and returns
  typed facts (the PROJECT_SPEC §6 questions) for both snapshots. Pure parsing of the answers is separate from
  the Batfish edge, so it can be unit-tested on the saved demo evidence.
- **Experiments first** (each with the command, real output and conclusion in `batfish_notes.md`):
  `testFilters` and `reachability` traces on our ACL and route FAIL fixtures (ADR 0006); the bounded
  `differentialReachability` impact query with zone subnets, a 50-flow cap and timing (ADR 0007);
  `filterLineReachability` on shadowed and shadowing ACL lines (ADR 0013 item 9).
- **Tests:** unit tests on the saved `evidence/demo/` answers; integration on T1–T3 and the demo cases; a
  test that no Batfish network is left behind.

#### 5. [x] Result format changes for Phase 2 (one schema PR, four-member review) (done by huzaifa-m5, review: all four members; #71)
- **Owner:** Huzaifa (`huzaifa-m5`) · **Branch:** `m5/schema-phase-2` · **Depends on:** nothing
- **Files:** `changetwin/schema.py`, `docs/schemas/`, `docs/schemas/examples/`, `web/src/report/result.ts`
  types, tests.
- **What it changes:** the models `Flow`, `TraceHop`, `RootCause` (with `ResponsibleLine`),
  `FixSuggestion`, `UnintendedImpact` (ADRs 0006, 0007, 0009); `rules[*].root_cause`, required on every
  `changetwin` FAIL (ADR 0012); `rollback`, `rules[*].dependency_coverage` (ratio 1 required for a
  `changetwin` PASS or FAIL) and `lint` (ADR 0013 items 4, 8, 9); `change_type` value `MIXED` (ADR 0004).
  Every new field is null or absent outside the `changetwin` workflow, so older results still load.
- **Tests:** validators for each rule above, round-trip of every example, the exported JSON Schemas match the
  models, a `changetwin` FAIL without `root_cause` is rejected, PASS/FAIL with coverage below 1 is rejected.
- 🔔 **Review needed:** all four members review this PR like the Phase 0 formats; the lead records the
  approvals in `docs/approvals/phase-2-formats.md`. Tasks 8 to 13 write these fields, so this PR is merged
  before them.

#### 6. [x] ML features and the rule-based baseline (done by jahanzaib-m4, review: Jahanzaib; #70)
- **Owner:** Jahanzaib (`jahanzaib-m4`) · **Branch:** `m4/features-baseline` · **Depends on:** nothing (reads
  the Phase 0 `result.json` fields; `MIXED` from task 5 is handled when it lands)
- **Files:** `changetwin/features.py`, `ml/baseline.py`, their tests.
- **What it does:** the feature vector of `ml/features.md` from a `result.json` FAIL and its case, and the
  rule-based High/Medium/Low baseline that the model is compared against in Phase 5. No labels are created:
  the 90 severity labels stay human-only.
- **Tests:** each feature on hand-made results; Hypothesis on value ranges; the baseline's rules on fixed
  examples; an architecture test that `changetwin/features.py` imports nothing from `ml/`.

#### 7. [x] API and web app on mock data (done by huzaifa-m5, review: Huzaifa; #72)
- **Owner:** Huzaifa (`huzaifa-m5`) · **Branch:** `m5/api-mock` · **Depends on:** nothing (uses the existing
  example results; switches to task 5's examples when merged)
- **Files:** `api/` (FastAPI app, routes, settings), `web/src/` (fetch from the API), tests,
  `docs/threat_model.md` (rate-limit and request-limit controls).
- **What it does:** read-only endpoints that list cases and return a stored `result.json`, and a health
  endpoint; the React report loads results through the API. No upload yet (Phase 3).
- **Security:** Pydantic validation of every parameter; the path pattern `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`
  and a resolve-inside-base check; rate limiting and request size and time limits; CORS to the local web
  origin only; security headers; errors with a helpful message and no stack trace.
- **Tests:** API unit and functional tests (coverage at least 80%); OWASP API Top 10 style tests (path
  traversal, oversized body, bad ids, rate limit hit, CORS refused for other origins, no stack trace on
  error); web tests with Vitest and React Testing Library, axe checks kept green.

### Round 2 (after tasks 1, 2, 4 and 5 are merged)

#### 8. [x] Coverage gate C1–C4 and dependency coverage (done by hasan-m2-m3, review: Hasan; #77)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m3/gate` · **Depends on:** 1, 2, 4, 5
- **Files:** `changetwin/gate.py`, its tests, `changetwin/README.md` section (including the `reflect` blind
  spot).
- **What it does:** C1 to C4 exactly as PROJECT_SPEC §6, following Phase 1 findings 1 to 5, applied to both
  snapshots; reasons in plain words (`C1: device file missing (new): core`); `dependency_coverage` per rule
  (ADR 0013 item 8).
- **Tests:** one fixture per check that fails it and one that passes; the five demo cases from the saved
  evidence (cases 1–4 UNKNOWN by C1, C2, C3, C3; case 5 not blocked, its warning listed as unrelated);
  Hypothesis on warning-to-block mapping; demo cases 1 and 2 list `core` and the core–dc link as missing.

#### 9. [x] Verdicts, the three workflows and the rollback check (done by hasan-m2-m3, review: Hasan; #82)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m3/verdict` · **Depends on:** 5, 8
- **Files:** `changetwin/verdict.py`, its tests.
- **What it does:** the Batfish verdict ("ok" = any destination for DENY, every destination for ALLOW), the
  three workflows (`batfish_only`, `any_warning`, `changetwin`; ADR 0008), and the rollback verdicts from the
  same snapshots with `old_ok` and `new_ok` swapped through the same gate, summarised as `restores_all`,
  `breaks_rules` or `unknown` (ADR 0013 item 4).
- **Tests:** every `expect` × `old_ok` × `new_ok` combination; each workflow on the demo-case facts; rollback
  UNKNOWN whenever the forward gate fails.

#### 10. [x] Root cause, verified fix, impact and path data (done by hasan-m2-m3, review: Hasan; #85)
- **Owner:** Hasan (`hasan-m2-m3`), with Owais for the line mapping (task 1) · **Branch:** `m3/root-cause`
  · **Depends on:** 1, 4, 5, 9
- **Files:** `changetwin/root_cause.py` (name agreed in the PR), tests, `docs/batfish_notes.md`.
- **What it does:** for every `changetwin` FAIL, the failing flow, its old and new path (`TraceHop`), and the
  responsible line from `testFilters` or the route, mapped to file, block and line (ADRs 0006, 0009, 0012);
  the advice-only fix checked on a patched copy (`verified` / `not_verified`); the bounded impact query
  (ADR 0007). Root cause is built only after the gate has passed the rule (Phase 1 finding 3).
- **Tests:** the ADR 0006–0008 enhancement checks of `docs/PHASES.md`: ACL and route FAIL fixtures give the
  right line and a `verified` fix; a fix that breaks another rule gives `not_verified`; a forced tiny time limit
  gives `not_verified` / `timed_out` and changes no verdict; the user's input folder is byte-identical before
  and after (hash test).

#### 11. [x] ACL lint (advisory) (done by owais-m1, review: Owais; #79)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/acl-lint` · **Depends on:** 1, 4 (the
  `filterLineReachability` experiment), 5
- **Files:** `changetwin/acl_lint.py` (new M1 module), tests.
- **What it does:** advisory codes `PERMIT_IP_ANY_ANY`, `DENY_REMOVED_ABOVE_PERMIT`, `SHADOWED_LINE`,
  `SHADOWING_LINE`, `DENY_WITHOUT_LOG` on the changed ACL blocks (ADR 0013 item 9). Lint never changes a
  verdict.
- **Tests:** one fixture per code; Hypothesis on generated ACL blocks; an integration comparison with
  `filterLineReachability`.

#### 12. [x] `change_type` from the diff, and out-of-scope uploads (issue #5) (done by owais-m1, review: Owais; #78)
- **Owner:** Owais (`owais-m1`) · **Branch:** `m1/change-type` · **Depends on:** 1, 5
- **Files:** `changetwin/inventory.py` or a small new M1 module, tests.
- **What it does:** derives `ACL`, `ROUTE` or `MIXED` from the block diff; raises a clear error (custom class
  in `changetwin/errors.py`) for a diff that touches neither. The API message for it is added by Huzaifa in
  Phase 3 with the upload endpoint.
- **Tests:** an ACL-only, a routing-only, a mixed and an out-of-scope diff; Hypothesis on block diffs.

### Round 3 (after round 2)

#### 13. [x] Pipeline, CLI and the evidence hash chain (done by hasan-m2-m3, review: Hasan; #87)
- **Owner:** Hasan (`hasan-m2-m3`) · **Branch:** `m3/pipeline-cli` · **Depends on:** 3, 8–12
- **Files:** `changetwin/pipeline.py`, `changetwin/cli.py`, `tools/evidence.py` (hash chain, import of
  `changetwin.masking`), tests.
- **What it does:** runs a case end to end under a chosen workflow (or all three) and writes one
  `result.json` per workflow; the evidence manifest gains `result_sha256` and `prev_manifest_sha256`, and
  `python -m tools.evidence verify <case>` reports any mismatch (ADR 0013 item 6). The CLI refuses unsafe paths
  and out-of-scope changes with a helpful message.
- **Tests:** functional runs on the five demo cases; the R1–R6 verdicts are identical with root cause, impact,
  rollback, coverage and lint switched on and off; the input folder is byte-identical after a run; `verify`
  passes on the demo evidence and fails with the right message on an edited copy; an architecture test of the
  import layers (M1 → M2 → M3; nothing in `changetwin/` imports `api/`, `web/` or `ml/`).

#### 14. [x] Golden regression for the demo cases (done by huzaifa-m5, review: Huzaifa; #89)
- **Owner:** Huzaifa (`huzaifa-m5`), run by Hasan · **Branch:** `m5/golden-demo` · **Depends on:** 13
- **Files:** the golden generator in `changetwin/golden.py` and `noxfile.py` (`update-golden`),
  `tests/golden/demo/`, `docs/golden-changes.md`.
- **What it does:** the first golden files, 5 cases × 3 workflows, volatile fields removed.
- **Expected workflow verdicts for R1, drafted before any run** (from PROJECT_SPEC §6 and the saved Phase 1
  evidence; `expected_confirmed_by: null` until a member confirms):

  | Case | `batfish_only` | `any_warning` | `changetwin` |
  |---|---|---|---|
  | 1 missing device | PASS (false PASS) | PASS (false PASS: no file is "not PASSED", no warning) | UNKNOWN (C1) |
  | 2 missing link | PASS (false PASS) | PASS (false PASS) | UNKNOWN (C2) |
  | 3 `log GUESTTAG` | PASS (false PASS) | UNKNOWN | UNKNOWN (C3) |
  | 4 `log-input` | PASS (false PASS) | UNKNOWN | UNKNOWN (C3) |
  | 5 safe, unrelated warning | PASS | UNKNOWN (unnecessary) | PASS |

- Confirmed by Huzaifa (lead) for the team on 5 Dec 2026, before any run (see "Decisions"); task 14 records it
  in `cases/demo/LOG.md`. 🔔 The user approves the first `nox -s update-golden` reason.

## Order and parallel work
- **Round 1:** tasks 1–7 share no files and run in parallel, each in its own worktree. Task 5 is merged first
  among them, because tasks 8–13 write its fields.
- **Round 2:** tasks 8 and 11 after 1, 2, 4 and 5; task 9 after 8; task 10 after 9; task 12 after 1 and 5.
- **Round 3:** task 13, then task 14.

## Exit criteria (from `docs/PHASES.md`)
- [x] The CLI gives the spec's verdicts for all five demo cases under all three workflows; golden regression
  green; coverage thresholds met. (15 golden files match the confirmed table; `regression` and `tests` green on
  `main`; coverage below.)
- [x] Enhancement checks (ADRs 0006–0008) pass under `nox -s integration`, as listed in task 10. (Live in the CI
  `integration` job: #93's four root-cause checks, the byte-identical input folder, and
  `test_impact_query_finds_side_effect`. The "verdicts identical with root cause and impact on and off" check runs
  in the unit suite on the saved demo evidence: `test_verdicts_are_identical_with_every_explanation_on_and_off`.)
- [x] Quality check (ADR 0012): every `changetwin` FAIL in the golden files and fixtures has a `root_cause`
  with its `responsible` line set; a schema test rejects a FAIL without it. (The demo goldens have no
  `changetwin` FAIL; the live fixtures `permit`, `route_null` and `https_moved_up` each have the line;
  `tests/unit/test_schema_phase2.py` rejects "changetwin FAIL without root_cause".)
- [x] Input check (issue #5): out-of-scope diffs are rejected with a helpful message; ACL-only and routing-only
  diffs get `ACL` and `ROUTE`. (`tests/unit/test_change_type.py`, `tests/unit/test_cli.py`.)
- [x] Industry checks (ADR 0013): every demo result has `rollback`, `dependency_coverage` on every rule and a
  `lint` list, held in the golden files; cases 1 and 2 list `core` and the core–dc link as missing; verdicts are
  identical with these on and off; `verify` passes on the demo evidence and fails on an edited copy. (Held in the
  five `changetwin` results; the `batfish_only` and `any_warning` baseline results carry none of the three, by
  design. Rollback is `unknown` in all five; lint lists are empty.)
- [x] API security tests pass (task 7), including rate limiting and no stack traces. (CI `tests`.)
- [x] 🔔 The Phase 2 schema changes are approved by all four members (`docs/approvals/phase-2-formats.md`).
  (Relayed by the lead on 8 Dec 2026, recorded as relayed.)
- [x] A Prompt 8 pack exists for every task and ADR PR merged in the phase. (#66, #68–#72, #75, #77–#79, #82,
  #83, #85, #87, #89, #91, #93.)
- [x] `nox -s verify` and `nox -s integration` are green; CI is green on `main`. (Run in GitHub Actions on
  `main` at `94be8f6`, not on the laptop, at the lead's request: about 0.6 GB of its 7.9 GB RAM was free. The CI
  jobs are the `verify` sessions one by one.)
- [x] `CHANGELOG.md` and `docs/progress.md` are updated, and the tag `v0.3-engine` is proposed and confirmed by
  the user. (Proposed on 13 Dec 2026; confirmed by the lead on 21 Dec 2026; tag `v0.3-engine` on `bf52256`.)

## Risks
| Risk | Effect | Mitigation |
|---|---|---|
| The schema review (task 5) takes long | tasks 8–13 wait | task 5 starts first; tasks 1–4, 6, 7 do not need it |
| `testFilters` or route traces do not give a usable line on our fixtures | root cause incomplete | task 4 measures first; any "not found" is listed for the user (ADR 0012) |
| Root-cause fix verification or the impact query is slow | integration runs too long | bounded queries, time limits, `timed_out` instead of waiting (ADRs 0006, 0007) |
| Warning-to-block mapping misses a case | a false PASS | finding 4 rule, Hypothesis tests, and "a warning that cannot be mapped counts as related" |
| The `reflect` blind spot | a silent false PASS on configs using `reflect` | documented as a known limit; no lab or dataset case uses it |
| `differentialReachability` misread as "no change" | missed cases 1 and 2 | the gate and the verdict never use it (finding 6); it feeds only the impact report |
| Docker Desktop or Batfish stops | integration fails | the coordinator checks `docker info` before every integration run |
| Agents bound to the wrong worktree | refused commands, lost time | agents get their own worktree; the coordinator never enters a worktree while agents run |
| Scope creep from the added items | delays | every item is already in an ADR; anything new needs an ADR and the user's approval |

## Decisions (answered by the user on 5 Dec 2026: "yes to all three")
1. **Masking in M1 (task 3):** the masking moves from `tools/evidence.py` into `changetwin/masking.py` (named `masking`, not `secrets`, because `.gitignore` and the secret-file pre-commit guard block any `secrets.*` file; the guards were kept), and
   `tools/evidence.py` imports it in task 13.
2. **CLI exit codes, defined in this phase (task 13):** 0 = every rule PASS, 1 = any FAIL, 2 = any UNKNOWN (and
   no FAIL), 3 = input error. ADR 0012 item 5 and ADR 0013 item 3 reuse them; ADR 0013 open question 2 is
   answered by this.
3. **Expected workflow verdicts (task 14):** the draft table is confirmed by Huzaifa (lead) for the team on
   5 Dec 2026, before any run. Task 14 copies this confirmation into `cases/demo/LOG.md`.

## Verification evidence
Recorded by the coordinator on 13 Dec 2026 from real runs on `main` at commit `94be8f6`. The laptop had about
0.6 GB of free RAM, so both suites ran in GitHub Actions at the lead's request.

**`nox -s verify`, as CI run 49124584825 (workflow `CI`, push to `main`, `94be8f6`): success.** Jobs and their
summary lines:

| Job | Result |
|---|---|
| lint | `All checks passed!` |
| typecheck | `Success: no issues found in 31 source files` |
| tests | `2654 passed, 80 deselected in 93.80s`; coverage `changetwin/` 100% (bar 90), `ml/` 100% (bar 90), `api/` 99% (bar 80), all code 99% |
| security | bandit `No issues identified.`; pip-audit `No known vulnerabilities found`; gitleaks `no leaks found` |
| regression | `regression: 15 golden cases in tests/golden match freshly generated results` |
| web | `Test Files 10 passed (10)`, `Tests 107 passed (107)` |
| pre-commit, sbom, image-scan | success |

**`nox -s integration`, as run 49124601671 (workflow `Integration`, `workflow_dispatch` on `main`, `94be8f6`):
success.** Batfish `batfish/allinone@sha256:0d0fa270b04855894d1581769467e82aefc935927d872c0a807d11b277c459fa`
(compose pin, container image and repo digest all equal), `/v2/version`
`{"Batfish":"2026.12.08.3965","api_version":"0.0.0"}`, pybatfish 2026.9.17.3748. Summary:
`80 passed, 2654 deselected in 207.78s (0:03:27)`; JUnit check `tests=80 skipped=0 failed_or_error=0
root_cause_tests=4`.

**Demo verdicts** (R1–R6; from `tests/golden/demo/`, checked by `regression`):

| Case | `batfish_only` | `any_warning` | `changetwin` | rollback |
|---|---|---|---|---|
| 1 missing device | PPFFPF | PPFFPF | UPUUUU | unknown |
| 2 missing link | PPFFPF | PPFFPF | UPUUPU | unknown |
| 3 `log GUESTTAG` | PPPPPP | UUUUUU | UUPPPP | unknown |
| 4 `log-input` | PPPPPP | UUUUUU | UUPPPP | unknown |
| 5 safe, unrelated warning | PPPPPP | UUUUUU | PPPPUP | unknown |

**Root cause live checks** (#93, ADR 0006): `permit` R1 gives edge `GUEST_IN` line 37 and a `verified` fix;
`route_null` R4 gives core line 38 and a `verified` route restore; `https_moved_up` gives `not_verified` ("the fix
breaks R2"); a 1 ms time limit gives `not_verified` ("timed out") with every verdict unchanged.

**Open follow-ups (not exit blockers):** issue #94 (M3: `RootCauseError` handling in the pipeline, logging the
abandoned fix-check thread); #80 (M2), #81 (M5 lint "not understood" in the result format); threat model C34/C35
and CODEOWNERS still name `secrets.py`.
