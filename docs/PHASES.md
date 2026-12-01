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
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 1: Lab networks & proof (Objective 1)
**Tasks:** T1, T2 and T3 complete (Owais) · inventories and `rules.yaml` validated by the schema (Owais) ·
baseline check that all six rules hold in every network (Hasan) · demo cases 1–5 (Owais + Hasan) ·
`tools/evidence.py` and `evidence/demo/` with versions (Hasan) · candidate hunt for unsupported commands, recorded
in `batfish_notes.md` · rubric with examples and a `train.py` dry run on synthetic rows (Jahanzaib) · report-page
mock-up from a sample `result.json`, slides and a backup video (Huzaifa).

**Exit gate:** every file PASSED; `layer3Edges` equals each inventory; demo cases 1, 2 and 5 produce real saved
outputs; cases 3 and 4 recorded as they actually behaved; the supervisor has seen the evidence.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 2: Core engine (M1–M3)
**Tasks:** `ios_blocks`, `inventory`, `dependency`, `secrets` with Hypothesis tests (Owais) · `batfish_client`,
`verdict`, `gate`, `pipeline` for three workflows, `cli` (Hasan) · `features`, `ml/baseline` (Jahanzaib) ·
FastAPI and React on mock data, API tests (Huzaifa) · golden regression for the 5 demo cases.

**Exit gate:** the CLI gives the spec's verdicts for all five demo cases under all three workflows; golden
regression green; coverage thresholds met.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 3: Product & pilot (Objective 2)
**Tasks:** 20 pilot cases with expected verdicts written first, plus `cases/pilot/LOG.md` (Hasan + Owais) · API
wired to the pipeline, upload with all security limits, Dockerfiles (non-root, pinned), nginx security headers,
full compose (Huzaifa) · `run_eval.py` dry run (Jahanzaib) · pilot results added to the golden regression.

**Exit gate:** 20 of 20 pilot cases correct, with every expected verdict confirmed by a named member; `docker compose up` works on a clean machine; upload abuse tests
pass (oversize, zip slip, symlink, wrong extension); Trivy shows no high or critical issues.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 4: 150 cases & ML (Objective 3)
**Tasks:** `mutations.py`, case specs, `generate_cases.py`, `validate_cases.py` (exact counts, clean old snapshots),
`run_all.py` (Owais + Hasan) · labelling done by hand by the members (A: Jahanzaib, B: Owais, decider: Huzaifa; Claude Code only builds the sheet), kappa, `train.py` with held-out
folds, `model.joblib` plus its SHA-256 (Jahanzaib) · priority shown in the API and web app, dataset browser (Huzaifa).

**Exit gate:** counts exact; all old snapshots clean; kappa reported (at least 0.60, or the rubric revised and
labelling redone); fold scores saved; the model hash is checked when it loads.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 5: Evaluation & hardening (Objective 4)
**Tasks:** final rerun on the frozen engine, `summary.csv`, charts, error analysis (Jahanzaib + Hasan) · error
handling, version pinning, user manual, release checklist (Huzaifa) · lab and dataset chapters (Owais).

**Exit gate:** `nox -s generate run_all train evaluate` recreates every number; all targets reported, whether met
or missed; fresh-machine test passed; `v1.0` tagged with release notes.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.

## Phase 6: Report & defence
**Tasks:** final report (including an AI-assistance statement drawn from `docs/ai_usage.md`), poster, slides, demo video, handover package, two timed rehearsals in which each member explains their own module without notes.

**Exit gate:** every number in the report matches `summary.csv`; supervisor sign-off.
**Knowledge check (exit gate):** before the phase closes, each member whose module changed in the phase
has run Prompt 8 (`PROMPTS.md`) on each of their merged PRs and confirmed in their own words, in
`docs/learning/<member>.md`, that they can explain the work.
