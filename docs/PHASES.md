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
| 1 Lab networks & proof | 8 Dec 2026 – 31 Jan 2027 | Objective 1 | `v0.1-labs` |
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

## Industry upgrades (within approved scope)
Approved by the lead on 5 Dec 2026; the lead reported the supervisor's agreement (relayed, not recorded from the
supervisor directly). Recorded in ADR 0013. These are planned tasks, apart from the two Phase 1 documents
delivered with the ADR. None starts before its phase, none changes a verdict, a gate check or a priority, and
none changes the scope lock: everything runs locally on the lab networks, with no ticketing-system link, no
accounts and no cloud.

| # | Upgrade | Phase | Owners | Builds on |
|---|---|---|---|---|
| 1 | Change-record export for a change advisory board: Markdown file and a print-to-PDF HTML view | 3 | Huzaifa | ADRs 0004, 0006, 0007, 0012; Phase 1 evidence |
| 2 | Compliance mapping, worded "provides supporting evidence for" (`docs/compliance_mapping.md`) | 1 (doc), 3 (display) | Huzaifa | R1–R6, the gate |
| 3 | JUnit XML and SARIF 2.1.0 next to `result.json`; exit codes; local hook and self-hosted runner samples | 3 | Hasan (CLI), Huzaifa (format) | ADR 0012 item 5 |
| 4 | Rollback check: the reverse change through the same rules and gate (`rollback`) | 2 | Hasan, Huzaifa (schema) | PROJECT_SPEC §6 |
| 5 | Practitioner study with 3–5 working engineers (SUS, task times, ratings) | 1 (draft), 5 (run) | Jahanzaib with Huzaifa | ADR 0008 |
| 6 | Tamper-evident evidence: manifest hash chain and a `verify` command | 2 | Hasan | Phase 1 task 6 |
| 7 | Safe rollout order: intermediate snapshots, exhaustive search for ≤ 4 devices, otherwise user order plus greedy (`rollout`) | 3 (timing on T4 in 5) | Hasan, Huzaifa (schema) | ADR 0011 |
| 8 | Dependency coverage on every verdict (`rules[*].dependency_coverage`; not the ML `coverage_ratio`) | 2 | Hasan, Huzaifa (schema) | gate C1–C3 |
| 9 | Risky-pattern lint on the ACL diff, advisory only (`lint`) | 2 | Owais, Huzaifa (schema) | M1 block parser |
| 10 | Plain-English impact summary from fixed templates (no language model) | 3 | Huzaifa | ADRs 0006, 0007, 0012 |
| 11 | Change-risk trend dashboard from saved runs, local only | 5 | Huzaifa (web), Jahanzaib (metrics) | saved results |

**Schema note.** `rollback`, `dependency_coverage` and `lint` (Phase 2) and `rollout` (Phase 3) change the
`result.json` format, so each needs the four-member review of the Phase 0 formats; golden files change only
through `nox -s update-golden` with the user's approval. ADR 0013 does not change the schema.

The tasks and checks below are marked "(ADR 0013)" in the phase they belong to. Open questions are listed in
ADR 0013 (scope wording, exit codes needed in Phase 3, rollout limits, ethics review, the "Run by" field).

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

**Added (ADR 0013, documents only, delivered with the ADR):** `docs/compliance_mapping.md`, each control ID
marked verified (with its official source) or unverified (item 2, Huzaifa) · the draft practitioner-study
protocol, consent form and questionnaire in `docs/evaluation/practitioner_study.md`, marked draft (item 5,
Huzaifa). Neither adds to the Phase 1 exit gate.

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

**Added tasks (ADR 0013, items 4, 6, 8 and 9):**
- Rollback check (item 4): rollback verdicts for R1–R6 from the same snapshots with `old_ok` and `new_ok`
  swapped, through the same gate; summary `restores_all`, `breaks_rules` or `unknown` (Hasan) · the `rollback`
  schema field and its validator against the swapped values (Huzaifa). Files: `changetwin/pipeline.py`,
  `changetwin/verdict.py`, `changetwin/schema.py`, `docs/schemas/`. Tests: every `expect`/`old_ok`/`new_ok`
  combination; UNKNOWN whenever the forward gate fails.
- Hash chain (item 6): manifest fields `result_sha256` and `prev_manifest_sha256`, a canonical-JSON manifest
  hash, and `python -m tools.evidence verify <case>` that reports every mismatch and exits non-zero (Hasan).
  Files: `tools/evidence.py` and its tests. Tests: a three-run chain verifies; a one-byte edit to an input, a
  result or a middle manifest is reported at the right place; Hypothesis tests on the canonical form.
- Dependency coverage (item 8): per-rule counts of devices, links and blocks present and understood, with the
  missing lists (Hasan) · the `rules[*].dependency_coverage` schema field with a validator that a `changetwin`
  PASS or FAIL has ratio 1 (Huzaifa). Files: `changetwin/gate.py`, `changetwin/schema.py`. Tests: per kind,
  Hypothesis on the ratio, schema rejection of PASS/FAIL below 1.
- ACL lint (item 9): advisory codes `PERMIT_IP_ANY_ANY`, `DENY_REMOVED_ABOVE_PERMIT`, `SHADOWED_LINE`,
  `SHADOWING_LINE`, `DENY_WITHOUT_LOG` from the old/new ACL blocks, with the `filterLineReachability` experiment
  recorded in `batfish_notes.md` before code relies on it (Owais) · the `lint` schema field (Huzaifa). Files:
  `changetwin/ios_blocks.py` (or a new M1 module), `changetwin/schema.py`. Tests: one per code, Hypothesis on
  generated ACL blocks, an integration comparison with `filterLineReachability`.
- Each of the three schema fields is reviewed by all four members, like the Phase 0 formats.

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
**Industry checks (ADR 0013):** every demo-case result has `rollback`, `dependency_coverage` on every rule and a
`lint` list, all held in the golden files; demo cases 1 and 2 list `core` and the core–dc link as missing in
`dependency_coverage`; the R1–R6 verdicts of every demo case are identical with rollback, dependency coverage and
lint on and off (test); `verify` passes on the demo evidence and fails with the right message on an edited copy.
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

**Added tasks (ADR 0013, items 1, 2, 3, 6, 7, 8 and 10):**
- Change record (item 1): a pure Markdown builder (proposed `changetwin/change_record.py`), the endpoint
  `GET /api/results/{case_id}/change-record.md`, and a print view `/results/<case_id>/record` in the web app with
  a print style sheet for "Print to PDF"; sections: summary, rules, root cause, fix and fix hint, impact, lint,
  rollback, rollout, compliance references, evidence hashes and chain head, tool versions, run details, and blank
  fields for people (Huzaifa). Tests: golden records for demo and pilot cases; hostile text inside code blocks;
  seeded secrets never appear unmasked; axe on the print view.
- Compliance references (item 2): verified rows of `docs/compliance_mapping.md` shown per rule in the report and
  the change record; unverified rows never shown (Huzaifa).
- Pipeline output (item 3): `--formats json,junit,sarif` writing `result.junit.xml` and `result.sarif` next to
  `result.json`, the exit codes, and `docs/pipeline.md` with a local `pre-push` hook and a self-hosted runner
  snippet (Hasan) · the verdict-to-JUnit and verdict-to-SARIF mappings, the SARIF 2.1.0 JSON schema pinned in the
  repository, and validation tests (Huzaifa).
- Chain head in the change record (item 6) (Huzaifa).
- Safe rollout order (item 7): intermediate snapshots in fresh temporary folders, exhaustive search for at most 4
  changed devices, otherwise the user's order plus a deterministic greedy search marked "not exhaustive", with a
  snapshot cap and a time limit (Hasan) · the `rollout` schema field, reviewed by all four members, and its
  report display (Huzaifa). Tests: a fake-oracle unit test that finds the only safe order among 24 and uses
  exactly 2^k − 2 states; a T1 fixture that breaks R6 in one order only.
- Dependency coverage shown on every verdict in the report and web app (item 8) (Huzaifa).
- Plain-English impact summary (item 10): fixed templates from verdicts, root cause, fix hint and ADR 0007 impact
  groups; no language model (Huzaifa). Tests: golden summaries; identical input gives identical text; a
  non-`complete` impact status never gives "no impact".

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
**Industry checks (ADR 0013):** every pilot case exports a change record whose evidence hashes match the
manifest, with no unmasked secret (test); every reference shown in the report and record is "verified" in
`docs/compliance_mapping.md`, and the templates never say "compliant" (test); for every pilot case the FAIL and
UNKNOWN counts in `result.junit.xml` and `result.sarif` equal those in `result.json`, and the SARIF file
validates against the pinned 2.1.0 schema; the rollout fixture reports its unsafe state and the safe order, and
forward verdicts are identical with the rollout check on and off; every pilot case has an impact summary whose
facts match `result.json` (test).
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

**Added task (ADR 0013, item 5):** start recruiting 3–5 working network engineers for the practitioner study,
after the supervisor's answer on an ethics review has been recorded by the lead; the protocol leaves draft status
only after the team approves it in a reviewed PR (Jahanzaib with Huzaifa).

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

**Added tasks (ADR 0013, items 5, 7 and 11):**
- Practitioner study (item 5): sessions with 3–5 engineers on the frozen build following
  `docs/evaluation/practitioner_study.md`; SUS per participant, task times and success, "would this have caught
  it" ratings and themed open answers, anonymised in `docs/evaluation/practitioner_results.md` (Jahanzaib with
  Huzaifa). People fill and transcribe every response.
- Rollout timing (item 7): time and memory of the intermediate snapshots on T4 at each size, with the other
  per-stage timings of ADR 0011; the snapshot cap and time limit tuned from them in a reviewed PR (Hasan).
- Trend dashboard (item 11): pure metric functions (proposed `changetwin/trends.py`): FAIL verdicts reported per
  rule, UNKNOWN rate and most frequently missing inputs per week, evaluation runs excluded (Jahanzaib) · the runs
  index endpoint with path checks and size and count caps, and the React page with a table view for each chart
  (Huzaifa).
- User manual sections on the change record, the JUnit/SARIF outputs and hook, the rollback and rollout checks,
  dependency coverage, lint, the summary and the dashboard (Huzaifa).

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
**Industry checks (ADR 0013):** the practitioner results are reported with one row per participant (or the study
is reported as not run, with the reason), and a test finds no e-mail address or phone number in
`docs/evaluation/`; the rollout timing table on T4 is in `results/`; the dashboard numbers for a fixed set of
saved runs equal those computed by `nox -s evaluate` from the same files (test), and evaluation runs are excluded
(test).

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
