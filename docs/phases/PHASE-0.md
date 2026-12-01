# Phase 0: Setup & foundations

**Status:** approved by the user on 30 Nov 2026; closed on 1 Dec 2026, tag `v0.0-foundation` waiting for confirmation
**Deadline:** 7 Dec 2026 (see the schedule note in `docs/PHASES.md`)
**Tag on close:** `v0.0-foundation`

## Goal
Give the team a working repository before any engine code is written: the folder tree, tooling and quality
gates (`nox -s verify` green locally and in CI), the four data formats as Pydantic models with JSON Schemas,
a pinned local Batfish that parses a draft of network T1, and the first project documents (ADRs, threat model,
AI-use log, ML rubric and feature drafts).

## Environment checked on 30 Nov 2026 (lead's machine)

Installed on 30 Nov 2026 after approval: uv 0.13.10 (winget), Python 3.12.16 (`uv python install 3.12`),
nox 2026.10.20 and pre-commit 4.7.0 (`uv tool install`), Node.js v26.13.1 with npm 11.7.0 (winget
`OpenJS.NodeJS.LTS`), Docker Desktop started (`docker info` server 29.7.2). Caches are on E: (`UV_CACHE_DIR`,
`UV_PYTHON_INSTALL_DIR`, `UV_TOOL_DIR`, `PRE_COMMIT_HOME` under `E:\dev-cache\`; npm cache `E:\dev-cache\npm`).

The table below shows the state before installation.
| Item | Found | Needed |
|---|---|---|
| OS | Windows 10 Pro 22H2, build 10.0.19045.6466 | (any) |
| Python | 3.14.7 on PATH | 3.12, installed by `uv python install 3.12` (see D2) |
| uv | **not installed** | latest uv |
| nox | **not installed** | installed with `uv tool install nox` |
| Node.js / npm | v24.12.0 / 11.7.0 | v26.13.1 "Latest LTS" (Lithium), per nodejs.org (see D3) |
| Docker | Engine CLI 29.7.2, Compose v5.4.0, **daemon not running** | Docker Desktop running (Linux engine) |
| Git / gh | 2.51.2.windows.1 / gh 2.97.0 | (ok) |

pybatfish on PyPI: latest `2026.9.17.3748` (released 18 Sep 2026), `Requires: Python >=3.10`, with classifiers
for 3.10, 3.11, 3.12, 3.13 and 3.14. Python 3.12 is supported.

## Folder tree (approved as D7)
```
changetwin/            Python package (M1–M4 modules land here in Phase 2); Phase 0: __init__.py, errors.py, schema.py
api/                   FastAPI app (Phase 2); Phase 0: package stub only
web/                   React + Vite + TypeScript (Phase 2); Phase 0: minimal app so the `web` session runs (see D5)
networks/T1|T2|T3/     configs/*.cfg, inventory.json, rules.yaml
cases/                 demo/, pilot/, spec/, generated/ (filled from Phase 1)
ml/                    rubric.md, features.md (Phase 0); train/evaluate code later
tools/                 batfish_smoke.py (Phase 0); evidence.py, generators later
results/  evidence/    outputs of later phases (kept with a README only)
tests/                 unit/, integration/, golden/
docs/                  adr/, phases/, schemas/, threat_model.md, batfish_notes.md, ai_usage.md
.github/               workflows/, CODEOWNERS, PULL_REQUEST_TEMPLATE.md, ISSUE_TEMPLATE/, dependabot.yml
```

## Tasks, in order
Each task is one branch and one pull request. Tick the box when the PR is merged and add a line to
`docs/ai_usage.md`. "Checks" lists what must pass before the PR is merged, on top of whatever `nox -s verify`
already covers at that point.

### 1. [x] AI-use log and supervisor question (done by huzaifa-m5, review: Huzaifa)
- **Owner:** Huzaifa · **Branch:** `m5/ai-usage-log` · **Depends on:** nothing
- **Files:** `docs/ai_usage.md` (table: date, PR, what was generated, reviewer), `docs/supervisor_questions.md`
  (the question about AI tools, with a blank answer field).
- **Checks:** markdown review by one member. The supervisor's answer is recorded **by Huzaifa** only after it is
  given; Claude Code never fills it in.

### 2. [x] ADRs and threat model (done by huzaifa-m5, review: Huzaifa; Hasan's review pending)
- **Owner:** Huzaifa · **Branch:** `m5/adr-threat-model` · **Depends on:** nothing (parallel with task 1)
- **Files:** `docs/adr/0000-template.md`, `docs/adr/0001-use-adrs.md`, `docs/adr/0002-uv-and-nox-tooling.md`
  (includes the Python 3.12 and Node 26 LTS pins), `docs/adr/0003-local-only-threat-model.md`,
  `docs/threat_model.md` (assets, trust boundary, untrusted inputs, upload limits, the controls listed in CLAUDE.md).
- **Checks:** every control in CLAUDE.md "Security rules" appears in `threat_model.md` with the phase that
  implements it; review by Hasan.

### 3. [x] Repository scaffold (done by huzaifa-m5, review: Huzaifa)
- **Owner:** Huzaifa · **Branch:** `m5/repo-scaffold` · **Depends on:** 2 (tooling ADR)
- **Files:** the folder tree above with READMEs; `pyproject.toml` (Python `>=3.12,<3.13`, ruff, mypy strict,
  pytest, coverage with branch=true and `fail_under` 90 for `changetwin/`, 80 for `api/`), `uv.lock` (made by
  `uv lock`), `.python-version`, `noxfile.py` with sessions `lint`, `typecheck`, `tests`, `security`
  (bandit, pip-audit, gitleaks), `regression`, `web`, `verify`, `integration`, `update-golden`;
  `changetwin/__init__.py`, `changetwin/errors.py`, `tests/unit/test_errors.py`, `tests/golden/README.md`,
  `docs/golden-changes.md`, `CHANGELOG.md`, `.gitignore`, `.env.example` is **not** created (no secrets needed).
- **Checks:** `nox -l` lists every session; `nox -s lint typecheck tests security` passes; `update-golden` refuses
  to run without `--reason`; coverage report shows branch coverage.

### 4. [x] Pre-commit hooks (done by huzaifa-m5, review: Huzaifa)
- **Owner:** Huzaifa · **Branch:** `m5/pre-commit` · **Depends on:** 3
- **Files:** `.pre-commit-config.yaml` (ruff, ruff-format, mypy, gitleaks, check-yaml, check-json,
  detect-private-key, end-of-file-fixer, trailing-whitespace; hook revisions pinned), CONTRIBUTING.md section on
  installing hooks.
- **Checks:** `pre-commit run --all-files` passes; a throwaway test commit with a fake AWS-style key is blocked
  by gitleaks (done locally, not pushed; result noted in the PR).

### 5. [x] GitHub CI and repository files (done by huzaifa-m5, review: Huzaifa)
- **Owner:** Huzaifa · **Branch:** `m5/ci-github` · **Depends on:** 3, 4
- **Files:** `.github/workflows/ci.yml` (jobs: lint, typecheck, tests, security, web; actions pinned to full
  commit SHAs; `permissions: contents: read`), `.github/dependabot.yml` (pip/uv, npm, github-actions, docker),
  `.github/CODEOWNERS` (per the ownership table), `.github/PULL_REQUEST_TEMPLATE.md`,
  `.github/ISSUE_TEMPLATE/{bug,task}.md`, `SECURITY.md`, `CONTRIBUTING.md`; minimal `web/` app (Vite + React +
  TypeScript strict, ESLint with typescript-eslint/react-hooks/jsx-a11y, Prettier, Vitest + RTL, one render test,
  `package-lock.json`).
- **Checks:** CI green on the PR; `nox -s web` passes locally; `npm audit --audit-level=high` clean; a grep shows
  no action referenced by tag only.

### 6. [x] Data formats (the "formats PR") (done by huzaifa-m5, review: all four members, offline approvals recorded in docs/approvals/phase-0-formats.md)
- **Owner:** Huzaifa · **Branch:** `m5/schema` · **Depends on:** 3
- **Files:** `changetwin/schema.py` (Pydantic models: Inventory, RulesFile, CaseSpec, Result, with the validation
  rules from PROJECT_SPEC section 4), `tools/export_schemas.py`, `docs/schemas/{inventory,rules,case,result}.schema.json`,
  `docs/schemas/examples/` (one valid example per format, taken from PROJECT_SPEC), `tests/unit/test_schema.py`.
- **Checks:** examples validate; invalid cases are rejected with tests for each rule (unknown link or zone device,
  interface used twice, bad CIDR, duplicate zone name, rule with both or neither of `dst`/`dst_devices`, unknown
  category); Hypothesis round-trip test (model → JSON → model); a test that the committed JSON Schemas equal the
  freshly exported ones; YAML loaded only via `yaml.safe_load`; coverage ≥ 90% for `changetwin/`.
  **Reviewed and approved by all four members**; offline approvals recorded by the team lead in
  `docs/approvals/phase-0-formats.md` (exit-gate requirement).

### 7. [x] Local Batfish (done by hasan-m2-m3, review: Huzaifa; Hasan's review pending)
- **Owner:** Hasan · **Branch:** `m2/batfish-compose` · **Depends on:** 3
- **Files:** `docker-compose.yml` (service `batfish` only, image `batfish/allinone` pinned by digest, ports bound
  to `127.0.0.1`, `no-new-privileges`, healthcheck), `tools/batfish_smoke.py` (loads a snapshot folder, prints
  `fileParseStatus`, exits non-zero unless every file is PASSED), `tests/integration/test_batfish_smoke.py`
  (marked `integration`), `docs/batfish_notes.md` (image digest, pybatfish version, date, how they were matched).
- **Checks:** `docker compose up -d` reaches healthy; `nox -s integration` runs the smoke test against a tiny
  fixture snapshot; `nox -s verify` does not need Batfish. Whether the image can run as non-root or read-only is
  tested and recorded in `batfish_notes.md`, not assumed.

### 8. [x] Draft T1 network (done by owais-m1, review: Huzaifa; static routing per PROJECT_SPEC section 2)
- **Owner:** Owais · **Branch:** `m1/t1-draft` · **Depends on:** 6 (schema) and 7 (Batfish)
- **Files:** `networks/T1/configs/{edge,core,dc,acc,mgmt}.cfg` (layout, naming and addresses from
  PROJECT_SPEC section 2, each starting with `!RANCID-CONTENT-TYPE: cisco`), `networks/T1/inventory.json`,
  `networks/T1/README.md`.
- **Checks:** `inventory.json` validates against the schema (unit test); a test that each file name equals its
  `hostname`; `nox -s integration` loads T1 and every file shows PASSED (exit-gate requirement). Full rule
  checks are Phase 1 work.

### 9. [x] ML rubric and feature drafts (done by jahanzaib-m4, review: Huzaifa; Owais's review pending; open questions in issues #5–#7 and the files)
- **Owner:** Jahanzaib · **Branch:** `m4/rubric-features` · **Depends on:** nothing
- **Files:** `ml/rubric.md` (High/Medium/Low definitions and decision questions, **no labels for any case**),
  `ml/features.md` (the eight features from PROJECT_SPEC section 8: source field, type, range, how a missing
  value is handled).
- **Checks:** review by Owais (second labeller) and Huzaifa (decider). Claude Code may format the documents but
  writes no example labels for real cases.

## Exit criteria (from `docs/PHASES.md`)
- [x] `nox -s verify` green locally.
- [x] CI green on `main`.
- [x] `nox -s integration` loads T1 and every file shows PASSED.
- [x] The formats PR (task 6) reviewed and approved by all four members; offline approvals recorded by the team
  lead in `docs/approvals/phase-0-formats.md`.
- [x] Knowledge check (rule changed by the user on 1 Dec 2026): a Prompt 8 study pack exists in
  `docs/study/prompt8/` for every PR merged in Phase 0 (pack-only PRs excepted). Members study the packs and write
  their own learning rows before the viva or when the supervisor asks.
- [ ] `CHANGELOG.md` and `docs/progress.md` updated (done), tag `v0.0-foundation` proposed (done) and confirmed by the user (waiting).

## Risks
| Risk | Effect | Mitigation |
|---|---|---|
| Phase starts 3 weeks late; one week left | Phase 1 squeezed | Tasks 1, 2 and 9 run in parallel with 3; T1 draft only needs to parse, not satisfy rules |
| uv and nox missing, Docker not running on the lead's machine | blocks task 3 and the integration gate | install before task 3; each member checks their own machine |
| gitleaks pre-commit hook needs Go or a binary on Windows | hook fails to install | use the pinned official hook; fall back to the binary release and record it in CONTRIBUTING |
| No pybatfish/Batfish version pairing documented | silent behaviour changes | record the image digest and pybatfish version together in `batfish_notes.md` |
| `web` and `regression` sessions have little to run in Phase 0 | a session that tests nothing | see D5 and D6 |

## Decisions
Phases run strictly in order; dates are planning windows. The two direct commits to `main` (d9d99a6, 5b35cdc) were
accepted by the user; from now on nothing is committed to `main` directly.

| # | Decision | Record |
|---|---|---|
| D1 | Use ADRs for significant decisions | ADR 0001 (task 2) |
| D2 | uv + nox; Python pinned to 3.12 (supported by pybatfish 2026.9.17.3748) | ADR 0002 (task 2) |
| D3 | Node.js 26 LTS (v26.13.1, "Latest LTS" on nodejs.org on 30 Nov 2026) | ADR 0002 (task 2) |
| D4 | Local-only, single-user threat model | ADR 0003 (task 2) |
| D5 | Phase 0 includes a minimal `web/` app so `nox -s web` and the CI `web` job test something real | approved 30 Nov 2026; recorded in ADR 0002 |
| D6 | `nox -s regression` runs the golden harness, prints "0 golden cases" clearly while there are none, and fails if `tests/golden/` is malformed | approved 30 Nov 2026 |
| D7 | Folder tree above; networks in `networks/T1..T3` (PROJECT_SPEC section 2 updated to match) | approved 30 Nov 2026 |
| D8 | Repository licence | no licence file for now (all rights reserved); revisit with the supervisor in Phase 6 (open question in `progress.md`) |

## Verification evidence
Recorded by the coordinator on 1 Dec 2026, from runs on `main` at 7dcfba0 (after PR #30) in a clean worktree.

- `nox -s verify` (local, `HYPOTHESIS_PROFILE=ci`): exit 0, "Ran 7 sessions in 6 minutes", all successful.
  lint "All checks passed!"; typecheck successful; tests **388 passed, 6 deselected** (integration), coverage
  100% lines and branches for `changetwin/` (gate 90%) and `api/` (gate 80%); security (bandit, pip-audit,
  gitleaks) successful; regression "0 golden cases"; web "Tests 2 passed (2)".
- CI run on `main`: https://github.com/Huzaifa-Habib/Change-Twin/actions/runs/46667899001, conclusion
  **success** (lint, typecheck, tests, security, regression, web, pre-commit).
- `nox -s integration`: **6 passed, 388 deselected**, session successful. The first attempt failed because Docker
  Desktop had stopped (Batfish unreachable on 127.0.0.1:9996); after Docker was restarted the run passed.
  T1 `fileParseStatus` (`tools/batfish_smoke.py networks/T1`):
  ```
  configs/acc.cfg   PASSED  CISCO_IOS    ['acc']
  configs/core.cfg  PASSED  CISCO_IOS    ['core']
  configs/dc.cfg    PASSED  CISCO_IOS    ['dc']
  configs/edge.cfg  PASSED  CISCO_IOS    ['edge']
  configs/mgmt.cfg  PASSED  CISCO_IOS    ['mgmt']
  smoke: OK, all 5 file(s) PASSED
  ```
  The container was healthy and bound to `127.0.0.1:9996` only.
- Formats PR approvals: all four members approved PR #18 through the team lead's GitHub link on 1 Dec 2026,
  recorded in `docs/approvals/phase-0-formats.md` by Huzaifa (via the coordinator, on his instruction).
- Tool versions at close: Python 3.12.16 (uv-managed), uv 0.13.10, nox 2026.10.20, pre-commit 4.7.0,
  Node v26.13.1 / npm 11.7.0, Docker Engine 29.10.1, gitleaks 8.30.1, Batfish image
  `batfish/allinone@sha256:54cb0ed94fd9a3c1ca0985f73e5be479e955cee9b9f6a6799b66be3364fd8e5c` (Batfish
  2026.08.27.3685), pybatfish 2026.9.17.3748.

### Open items carried into Phase 1
- Reviews named in the plan but still pending: Hasan on PR #3; Owais on PR #4.
- Dependabot PRs #13 (TypeScript 7) and #17 (ESLint major) are held by ADR 0005; revisit in Phase 2.
- Issue #11 (update `ml/features.md` for #5/#6/#7) and issue #29 (two ADR 0009 wording fixes).
- Issue #5 stays open for Owais's Phase 2 diff-based change-type derivation.
- Learning rows in `docs/learning/` are written by members before the viva.
