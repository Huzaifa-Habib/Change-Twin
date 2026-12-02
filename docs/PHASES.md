# ChangeTwin: phase plan

Work strictly phase by phase. Each phase ends with its exit gate, a `PHASE-N.md` evidence section, a CHANGELOG
entry, an update to `progress.md`, a git tag, and the user's confirmation.

> **Schedule note (30 Nov 2026):** Phase 0 was planned for 10–30 Nov and starts late. Finish it by 7 Dec 2026.
> The Objective 1 date (31 Jan 2027) does not move.
> Phases run strictly in order. The dates are planning windows: a phase starts only after the previous one is
> closed and confirmed by the user.

| Phase | Dates | Proposal objective | Tag |
|---|---|---|---|
| 0 Setup & foundations | to 7 Dec 2026 | prepares all | `v0.0-foundation` |
| 1 Lab networks & proof | 8 Dec 2026 – 31 Jan 2027 | Objective 1 | `v0.1-evidence` |
| 2 Core engine M1–M3 | 1 Feb – 10 Mar 2027 | toward Objective 2 | `v0.3-engine` |
| 3 Product & pilot | 1 – 31 Mar 2027 | Objective 2 | `v0.5-pilot` |
| 4 150 cases & ML | 15 Mar – 30 Apr 2027 | Objective 3 | `v0.9-dataset` |
| 5 Evaluation & hardening | 1 May – 15 Jun 2027 (engine freeze 31 May) | Objective 4 | `v1.0` |
| 6 Report & defence | 15 – 30 Jun 2027 (adjust to the department's dates) | 8th semester | `v1.0.x` |

## Quality upgrades (within approved scope)
Requested by the user on 2 Dec 2026 and recorded in ADR 0012 (the user asked for ADR 0005, which is an
unrelated accepted decision, so the next free number was used). These are planned tasks. None of them starts
before its phase, and none changes the scope lock: "publishing" the benchmark means documenting it in this
repository, not hosting it anywhere.

| # | Upgrade | Phase | Owners | Builds on |
|---|---|---|---|---|
| 1 | Ablation study, one table of six variants: full gate (C1–C4), no C1, no C2, no C3 (each turned off in turn), no C4 (= `any_warning`, B2) and no gate (= `batfish_only`, B1); false PASS, unnecessary UNKNOWN and an exact McNemar test against the full gate per variant (C4 and the two extra measures decided by the lead, 3 Dec 2026) | 5 | Hasan, Jahanzaib | ADR 0008 (whole-workflow comparison) |
| 2 | Root-cause line for every FAIL (the changed config line the Batfish trace matched), in `result.json` (`rules[*].root_cause`) and the report | 2–3 | Hasan, Huzaifa | ADR 0006 (already planned; ADR 0012 adds the gate check) |
| 3 | Fix hint for every UNKNOWN (missing device, missing link, or the unparsed line), in `result.json` (`rules[*].fix_hint`) and the report | 3 | Hasan, Owais | new; ADR 0006 covers FAILs only |
| 4 | The 150 cases documented as a benchmark, plus a catalogue of IOS commands Batfish flags, each with evidence | 4–5 | Owais | Phase 1 task 3 (PR #42: 25 cited lines flagged on the pinned image) |
| 5 | Timing per case, and CLI exit codes (0 = all PASS, non-zero = any FAIL or UNKNOWN) | 5 | to be named (proposed: Hasan) | ADR 0011 (per-stage timing on T4) |

**Schema note.** `root_cause` and `fix_hint` change the `result.json` format. The schema change is Phase 2–3
work (`root_cause` in Phase 2, `fix_hint` in Phase 3) and is not made now: `changetwin/schema.py` and
`docs/schemas/` stay as they are until then. The Phase 0 formats were approved by all four members
(`docs/approvals/phase-0-formats.md`), so each schema change needs the same four-member review.

The tasks and checks below are marked "(ADR 0012)" in the phase they belong to.
Open questions for the user are listed in ADR 0012: whether the "no C4" row reuses B2 as it is (B2 also has no
C1 or C2) or is a gate-only rerun, the owner of item 5, the exit-code numbers, and where variant and timing
results are stored.

## Phase 0: Setup & foundations
**Tasks**
- [ ] (Huzaifa) Repository scaffold: folder tree from PROJECT_SPEC, `pyproject.toml` (uv), `uv.lock`, ruff, mypy, pytest, coverage config, `noxfile.py`
- [ ] (Huzaifa) Pre-commit: ruff, ruff-format, mypy, gitleaks, check-yaml, check-json, detect-private-key, end-of-file-fixer, trailing-whitespace
- [ ] (Huzaifa) GitHub: CI workflow (lint, typecheck, tests, security, web), Dependabot, CODEOWNERS, PR and issue templates, SECURITY.md, CONTRIBUTING.md
- [ ] (Huzaifa) `changetwin/schema.py`: Pydantic models for the four formats, exported JSON Schemas, example files, and tests
- [ ] (Huzaifa) `docs/threat_model.md`, ADR 0001 (use ADRs), ADR 0002 (uv + nox tooling), ADR 0003 (local-only threat model)
- [ ] (Hasan) `docker-compose.yml` with Batfish only, bound to 127.0.0.1, image pinned by digest, healthcheck; `tools/batfish_smoke.py`; `docs/batfish_notes.md`
- [ ] (Owais) Draft T1 configs and `inventory.json`, following PROJECT_SPEC section 2
- [ ] (Jahanzaib) Drafts of `ml/rubric.md` and `ml/features.md`
- [ ] (Huzaifa) `docs/ai_usage.md` started; ask the supervisor whether AI tools are allowed and record the answer

**Exit gate:** `nox -s verify` is green locally and in CI; `nox -s integration` loads T1 and every file shows
PASSED; the formats pull request reviewed and approved by all four members; offline approvals recorded by the
team lead in `docs/approvals/phase-0-formats.md`.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 1: Lab networks & proof (Objective 1)
**Tasks:** T1, T2 and T3 complete (Owais) · inventories and `rules.yaml` validated by the schema (Owais) ·
baseline check that all six rules hold in every network (Hasan) · demo cases 1–5 (Owais + Hasan) ·
`tools/evidence.py` and `evidence/demo/` with versions (Hasan) · candidate hunt for unsupported commands, recorded
in `batfish_notes.md` · rubric with examples and a `train.py` dry run on synthetic rows (Jahanzaib) · report-page
mock-up from a sample `result.json`, slides and a backup video (Huzaifa).

**Exit gate:** every file PASSED; `layer3Edges` equals each inventory; demo cases 1, 2 and 5 produce real saved
outputs; cases 3 and 4 recorded as they actually behaved; the supervisor has seen the evidence.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 2: Core engine (M1–M3)
**Tasks:** `ios_blocks`, `inventory`, `dependency`, `secrets` with Hypothesis tests (Owais) · `batfish_client`,
`verdict`, `gate`, `pipeline` for three workflows, `cli` (Hasan) · `features`, `ml/baseline` (Jahanzaib) ·
FastAPI and React on mock data, API tests (Huzaifa) · golden regression for the 5 demo cases.

**Added tasks (ADRs 0006–0009, approved by the user on 1 Dec 2026):** root cause for each FAIL from the traces
(failing flow, responsible ACL line via `testFilters` or route) and the fix verification run on the patched
copy, with the `testFilters` and timing experiments in `batfish_notes.md` (Hasan, ADR 0006) · mapping Batfish
lines to old/new file, block and line number, and the patched copy built in a fresh temporary folder (Owais,
ADR 0006) · the bounded `differentialReachability` impact query (zone subnets only, 50-flow cap, time limit,
`covered_by` mapping) and its experiments in `batfish_notes.md` (Hasan, ADR 0007) · the `TraceHop` path data
(Hasan, ADRs 0006 and 0009) · the workflow flag that runs any case as `batfish_only`, `any_warning` or
`changetwin` from the same snapshots (Hasan, ADR 0008) · schema models `Flow`, `TraceHop`, `RootCause`,
`FixSuggestion`, `UnintendedImpact` and their validators, golden files updated with the user's approval
(Huzaifa, ADRs 0006 and 0007).

**Added tasks (ADR 0012, quality upgrade 2):** the responsible config line of every FAIL from the trace, as
in ADR 0006 (Hasan) · a schema rule that a `changetwin` FAIL must have `rules[*].root_cause`, reviewed by all
four members like the Phase 0 formats (Huzaifa).

**Added task (issue #5, decided by the lead on 3 Dec 2026):** for a user upload (no `case.yaml`), `change_type`
is derived from the old/new diff by block: ACL blocks give `ACL`, routing blocks give `ROUTE` (Owais) · an
upload whose diff touches neither ACL nor routing blocks is rejected at the input boundary as out of scope,
with a helpful error message and no new `change_type` value (Owais for the check, Huzaifa for the API error).

**Exit gate:** the CLI gives the spec's verdicts for all five demo cases under all three workflows; golden
regression green; coverage thresholds met.
**Enhancement checks (ADRs 0006–0008):** under `nox -s integration`, an ACL FAIL fixture and a route FAIL
fixture each give the right responsible line and a `verified` fix, and a fix that breaks another rule gives
`not_verified`; the user's input folder is byte-identical before and after a run (hash test); the impact query
lists a side-effect flow outside R1–R6 on its fixture; the R1–R6 verdicts of all five demo cases are identical
with root cause and impact on and off; a forced tiny time limit gives `not_verified` / `timed_out` and leaves
every verdict unchanged.
**Quality check (ADR 0012):** every `changetwin` FAIL in the golden files and the integration fixtures has a
`root_cause` whose `responsible` line is set (any "not found" is listed for the user, who decides whether it
blocks the phase); a schema test rejects a `changetwin` FAIL without `root_cause`.
**Input check (issue #5):** a test shows an upload whose diff touches neither ACL nor routing blocks is
rejected with a helpful message (CLI and API), and that an ACL-only and a routing-only diff get `ACL` and
`ROUTE`.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 3: Product & pilot (Objective 2)
**Tasks:** 20 pilot cases with expected verdicts written first, plus `cases/pilot/LOG.md` (Hasan + Owais) · API
wired to the pipeline, upload with all security limits, Dockerfiles (non-root, pinned), nginx security headers,
full compose (Huzaifa) · `run_eval.py` dry run (Jahanzaib) · pilot results added to the golden regression.

**Added tasks (ADRs 0006, 0007, 0009):** report and web sections for the root cause, the fix ("Advice only. Not
applied to your files.") and its verification status, and the "Unintended impact" section with its status in
words (Huzaifa) · topology view from `inventory_new.json` with the failing path highlighted hop by hop, a text
hop list, a drop marker that is not colour-only, and keyboard access (Huzaifa, ADR 0009) · for every pilot FAIL,
a member reads the root cause and fix and records "agree" or "disagree, because ..." in `cases/pilot/LOG.md`
(Hasan + Owais).

**Added tasks (ADR 0012, quality upgrades 2 and 3):** the root-cause line shown next to each FAIL in the report
and the web app (Huzaifa) · `fix_hint` for every `changetwin` UNKNOWN, built from the gate's findings: the
missing device and its file, the missing link's two ends, or the unparsed line's file, line, block and text
(Hasan) · the device-file, inventory-link and block facts the hint uses (Owais) · the `fix_hint` schema field,
reviewed by all four members, and its report and web display (Huzaifa).

**Exit gate:** 20 of 20 pilot cases correct, with every expected verdict confirmed by a named member; `docker compose up` works on a clean machine; upload abuse tests
pass (oversize, zip slip, symlink, wrong extension); Trivy shows no high or critical issues.
**Enhancement checks (ADRs 0006, 0007, 0009):** web tests show hostile names and config text (`<script>`,
`"><svg onload=...>`, very long lines) rendered as text in the report, the impact section and the topology
view; the topology view works under the production CSP in the compose stack; jsx-a11y lint passes; a
`timed_out` or `incomplete_input` impact status is never shown as "no impact"; there is no API endpoint or UI
action that applies a fix; every pilot FAIL has a member's root-cause note in `cases/pilot/LOG.md`.
**Quality checks (ADR 0012):** every pilot FAIL has a `root_cause` with its responsible line in `result.json`
and in the report; every pilot UNKNOWN has a `fix_hint` in `result.json` and in the report; a schema test
rejects a `changetwin` UNKNOWN without `fix_hint` and a `fix_hint` on any other entry; unit tests build one
hint for each of C1, C2 and C3; hostile hint text renders as text in the web app.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 4: 150 cases & ML (Objective 3)
**Tasks:** `mutations.py`, case specs, `generate_cases.py`, `validate_cases.py` (exact counts, clean old snapshots),
`run_all.py` (Owais + Hasan) · labelling done by hand by the members (A: Jahanzaib, B: Owais, decider: Huzaifa; Claude Code only builds the sheet), kappa, `train.py` with held-out
folds, `model.joblib` plus its SHA-256 (Jahanzaib) · priority shown in the API and web app, dataset browser (Huzaifa).

**Added tasks (ADRs 0008, 0009):** every generated case records its mutation operator names in `case.yaml`
`mutations` (Owais, ADR 0008) · `run_all.py` writes a result per case for each of the three workflows (Hasan,
ADR 0008) · `run_eval.py` on the dataset: per-workflow confusion matrices, false PASS, false FAIL, accuracy,
mutation scores and the exact McNemar test (Jahanzaib, ADR 0008) · per-tree path contributions and template
reasons in `changetwin/ranking.py` (Jahanzaib, ADR 0009) · schema fields `CaseSpec.mutations` and
`PriorityExplanation` (Huzaifa) · contribution chart and reason next to each priority in the web app (Huzaifa,
ADR 0009).

**Added tasks (ADR 0012, quality upgrade 4):** a draft benchmark description of the 150 cases (categories,
counts per network, generation, how expected verdicts were confirmed, how to rerun them, known limits) and a
draft catalogue of real IOS commands the pinned Batfish image flags, starting from the Phase 1 task 3
candidates, each entry with its Cisco documentation and saved Batfish output (Owais).

**Exit gate:** counts exact; all old snapshots clean; kappa reported (at least 0.60, or the rubric revised and
labelling redone); fold scores saved; the model hash is checked when it loads.
**Enhancement checks (ADRs 0008, 0009):** every case lists at least one known mutation name; all 150 cases
have results in all three workflows; for every ranked FAIL, base value plus contributions equals the predicted
probability (test), and the explanation is identical across two runs.
**Quality checks (ADR 0012):** the benchmark counts match the generated cases (test); every catalogue entry
links a saved Batfish output file that exists in the repository (test).

**Added tasks (ADR 0011, T4 stress network, approved by the user on 1 Dec 2026):** the T4 topology spec and
`tools/generate_topology.py`, writing only inside `networks/T4/`, with tests for determinism and path refusal
(Owais) · the generated T4 configs, `inventory.json` and `rules.yaml` at about 10, 20 and 30 routers, and the
T4 case spec built with `tools/mutations.py`, expected verdicts written first and confirmed by a member (Owais) ·
T4 loaded in Batfish at each size, the R1–R6 baseline check, per-stage timing and memory hooks (snapshot load,
the questions, the gate), and the memory findings in `batfish_notes.md` (Hasan) · schema support for `T4` and a
separate T4 case-id pattern (Huzaifa).

**T4 checks (ADR 0011):** at every size, every file is PASSED and `layer3Edges` equals the inventory; the
baseline check passes R1–R6; generating twice from the same spec and seed gives byte-identical files; the
generator refuses an output path outside `networks/T4/`; no T4 case or row appears in the labels, `train.py`
or the fold scores (test).
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 5: Evaluation & hardening (Objective 4)
**Tasks:** final rerun on the frozen engine, `summary.csv`, charts, error analysis (Jahanzaib + Hasan) · error
handling, version pinning, user manual, release checklist (Huzaifa) · lab and dataset chapters (Owais).

**Added tasks (ADRs 0006–0008):** final gate-value run on the frozen engine: `results/gate_value.csv`,
confusion-matrix and mutation-score charts, and the error analysis of every false PASS in any workflow
(Jahanzaib + Hasan) · fix-verification rate (verified fixes out of the FAIL cases) and unintended-impact counts
reported (Hasan) · user manual sections on the root cause, the fix advice and the impact section (Huzaifa).

**Added tasks (ADR 0012, quality upgrades 1, 4 and 5):** a pipeline option, for evaluation only, that turns
off one gate check (C1, C2 or C3) and the three gate-only variant runs on the frozen engine (Hasan) · the
six-variant ablation table (full gate, no C1, no C2, no C3, no C4 = B2, no gate = B1) with false PASS,
unnecessary UNKNOWN and an exact McNemar test against the full gate, per variant and per case category, in
`results/` (Jahanzaib) · the final benchmark description and
catalogue on the frozen engine and image (Owais) · per-case timing (total and per stage) and the CLI exit codes
(owner to be named by the user) · user manual sections on the fix hint and the exit codes (Huzaifa).

**Exit gate:** `nox -s generate run_all train evaluate` recreates every number; all targets reported, whether met
or missed; fresh-machine test passed; `v1.0` tagged with release notes.
**Enhancement checks (ADRs 0006–0008):** `nox -s evaluate` recreates `results/gate_value.csv` and its charts;
the ChangeTwin false-PASS count on all 150 cases (target 0) and the `batfish_only` false-PASS count are both
reported, whatever they are; the fix-verification rate is reported.
**Quality checks (ADR 0012):** `nox -s evaluate` recreates the six-variant ablation table, with the false-PASS
count, the unnecessary-UNKNOWN count and the McNemar result of every variant reported whatever they are; a test shows the API
and the web app cannot turn a check off; the benchmark description and the catalogue match the frozen
dataset and image; per-case timing is recorded for every run and kept out of the golden comparison (test);
CLI tests cover each exit code, and an all-PASS run exits 0 while any FAIL or UNKNOWN exits non-zero.

**Added tasks (ADR 0011, T4 stress network):** T4 case runs in all three workflows on the frozen engine, and the
timing and memory runs at 10, 20 and 30 routers (Hasan) · the T4 gate-value metrics (ADR 0008 metrics, reported
separately from the 150 cases), the performance table and chart in `results/` (Jahanzaib) · the report section
on generalisation and scalability (Huzaifa).

**T4 checks (ADR 0011):** a performance table with run time and peak memory per stage at each size is committed
in `results/` and recreated by `nox -s evaluate`; the T4 ChangeTwin false-PASS count (target 0) and the T4
`batfish_only` false-PASS count are both reported, whatever they are; if a size does not fit in memory, the
largest size that does is reported as such.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.

## Phase 6: Report & defence
**Tasks:** final report (including an AI-assistance statement drawn from `docs/ai_usage.md`), poster, slides, demo video, handover package, two timed rehearsals in which each member explains their own module without notes.

**Added tasks (ADRs 0006–0009):** a report chapter on the coverage gate's value against the no-gate baseline,
from `results/gate_value.csv` (Jahanzaib supplies the numbers, Huzaifa assembles) · demo-video segments on the
root cause and verified fix, the impact section and the path view (Huzaifa).

**Exit gate:** every number in the report matches `summary.csv`; supervisor sign-off.
**Enhancement checks (ADR 0008):** every gate-value number in the report matches `results/gate_value.csv`.
**Knowledge check (exit gate):** a Prompt 8 study pack exists in `docs/study/prompt8/` for every PR merged in
the phase (written by the owner's agent); members study the packs and write their own learning-file rows before
the viva or when the supervisor asks.
