# ChangeTwin: rules for Claude Code

ChangeTwin is a four-person final-year design project (FYDP, SSUET, group CNS-14, supervisor Engr. M. Saleem).
It is a local tool that checks a proposed Cisco IOS change before deployment. For each of six named rules it
answers PASS, FAIL or UNKNOWN with the reason, using Batfish for analysis and a coverage gate that refuses to
say PASS when an input the rule depends on is missing or not understood. A small Random Forest ranks confirmed
FAILs High/Medium/Low. The panel approved the proposal in November 2026. Do not change its scope.

## Read these first, every session
1. `docs/progress.md`: the current phase, what is done, and what is next. Always start here.
2. `docs/PHASES.md`: the phase plan, owners, tasks and exit gates.
3. `docs/PROJECT_SPEC.md`: what to build (formats, logic, dataset, targets).
4. The current phase file, `docs/phases/PHASE-N.md`, if it exists.

## Team agents (who is doing the work)
The main session is the **coordinator**. It never does a member's task itself; it hands each task to the owner's agent
in `.claude/agents/`:

| Agent | Member | Module |
|---|---|---|
| `owais-m1` | Owais (2023F-BCNS-001) | M1 Input & Inventory |
| `hasan-m2-m3` | Hasan (2023F-BCNS-016) | M2 Batfish + M3 Coverage Gate |
| `jahanzaib-m4` | Jahanzaib (2023F-BCNS-027) | M4 Ranking + Evaluation |
| `huzaifa-m5` | Huzaifa (2023F-BCNS-047) | M5 Report & Integration |

Coordinator rules:
- Before each task, announce: `Now: <Member> (<agent>) · Phase N · Task n: <title>`, and set the "Active" line in
  `docs/progress.md`.
- Run tasks in the order given in `PHASE-N.md`. Run two agents at once only when their tasks share no files.
- After each agent returns, check its claims yourself (re-run the checks it reports) before ticking the task. In
  `PHASE-N.md`, tick it as `done by <agent>, review: <member>`.
- Log every merged pull request in `docs/ai_usage.md` with the agent name and the human reviewer.
- Cross-module changes become a GitHub issue assigned to the owner; agents never edit another member's files.
- Every new PR includes its own Prompt 8 study pack, `docs/study/prompt8/PR-<n>.md`, written by the owner's agent
  in the format of `docs/study/prompt8/README.md`.
- Phase start and phase close (plan, verification, progress, tag) stay with the coordinator.

## Phase discipline (hard rules)
- Work only on the phase named in `docs/progress.md`. If asked for later-phase work, say which phase it belongs
  to and ask before doing it.
- **Starting a phase:** write `docs/phases/PHASE-N.md` (goal, tasks with owner, files to create, tests,
  exit criteria, risks) and **stop for approval** before writing code.
- **During a phase:** one task = one branch = one pull request. Update the task checkbox in PHASE-N.md when
  the task is merged.
- **Closing a phase:** run `nox -s verify` (plus `nox -s integration` where Batfish is needed), paste the real
  command output summary into the "Verification evidence" section of PHASE-N.md, update `CHANGELOG.md` and
  `docs/progress.md`, propose the git tag, then **stop and wait** for the user to confirm before the next phase.
  **Knowledge check:** before proposing the tag, the coordinator lists the PRs merged in the phase that have no
  Prompt 8 study pack in `docs/study/prompt8/PR-<n>.md`, and stops until each has one. Members study the packs and
  write their own rows in `docs/learning/<member>.md` before the viva or when the supervisor asks. Learning rows
  stay member-written: Claude Code never writes, suggests or marks done learning rows.
- **Scope lock.** In scope: 3 fictional lab networks (5, 7, 8 Cisco IOS devices), ACL and routing changes
  (static and OSPF), six rules R1–R6, 150 scripted cases, Batfish, the coverage gate, the report, FastAPI + React,
  Random Forest ranking, root cause with a Batfish-verified fix suggestion, advice only (ADR 0006), differential
  impact report (ADR 0007), coverage gate value evaluation (ADR 0008), failing-path view with explained
  ranking (ADR 0009), and T4 evaluation-only stress network (ADR 0011). Out of scope: real or live devices,
  emulators, other vendors, NAT, VPN, Wi-Fi, automatic deployment, user accounts, cloud hosting. Any scope
  change needs an ADR and the user's approval.

## Human-only work (never do these yourself)
- **Severity labels.** The 90 High/Medium/Low labels come from two team members labelling independently. You may build
  the label sheet and compute kappa, but you must never fill, suggest or "pre-fill" labels. If asked to, refuse and
  point to this rule. Model-made labels would make the kappa and the ML evaluation invalid.
- **Expected verdicts.** You may draft `expected` in case specs, but mark each draft `expected_confirmed_by: null`.
  A case counts only after a member sets their name there. The 20 pilot cases also need a member to read the trace.
- **Supervisor decisions and sign-offs.** Prepare material only; never record an approval that did not happen.
- **Member approvals (`docs/approvals/`).** Only the team lead records a member's review or approval there. Never
  fill, suggest or pre-fill a row.
- **Learning files (`docs/learning/`).** Each member writes their own entries after running Prompt 8. Never fill,
  suggest or pre-fill an entry, and never mark one done.

## AI-use log
Append one line per merged pull request to `docs/ai_usage.md`: date, PR number, what you generated, and who on the
team reviewed it. The team will disclose AI assistance in the final report.

## Code standards
**Python (3.12; check pybatfish supports the chosen version before pinning)**
- Dependencies managed with `uv` and a committed `uv.lock`. Never edit the lock by hand.
- `ruff` for lint and format (rules: E, F, W, I, B, UP, S, SIM, RUF, N, PL), `mypy --strict` on `changetwin/` and `api/`.
- Full type hints. Google-style docstrings on every public function, class and module.
- Small pure functions; side effects (Batfish, files, network) live at the edges.
- `pathlib` for paths, `logging` for logs (no `print` in library code), dataclasses or Pydantic for structured data.
- Custom exception classes in `changetwin/errors.py`. Never a bare `except:`; never swallow errors silently.
- No mutable globals. Constants in UPPER_CASE.

**Frontend (React + Vite + TypeScript)**
- `strict: true`, ESLint (typescript-eslint, react-hooks, jsx-a11y), Prettier, Vitest + React Testing Library.
- No `any`, no `dangerouslySetInnerHTML`. Config lines and warnings are untrusted text: render them as plain text only.
- Accessible markup (labels, focus states, colour never the only signal).

**Git**
- Conventional Commits (`feat(m3): add C2 link check`). Branch names `<module>/<short-name>`, e.g. `m1/dependency-sets`.
- Never commit to `main`, never `--no-verify`, never force-push `main`. Pull requests use the template in `.github/`.

## Security rules
Threat model: a single-user local tool. The main risk is **untrusted input**: uploaded configs, zips, YAML and JSON.
Details are in `docs/threat_model.md`.
- Validate every input at the boundary with Pydantic. YAML only through `yaml.safe_load`.
- Uploads: at most 20 MB per file, 200 zip entries and 100 MB uncompressed in total. Only `.cfg`/`.txt` under
  `configs/`. Reject absolute paths, `..`, symlinks and duplicate names. Check every resolved path stays inside
  the target folder (zip slip). Extract into a fresh folder.
- Path parameters (group, case id) must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` and resolve inside the base folder.
- No `shell=True`, no `eval`/`exec`, no unpickling of untrusted data. `model.joblib` is loaded only from the repo,
  and its SHA-256 (recorded at training time) is checked before loading.
- Docker Compose binds every port to `127.0.0.1`. CORS allows only the local web origin.
- Containers: images pinned by digest, non-root user, `no-new-privileges`, `read_only` where possible, healthchecks.
- nginx sends security headers: CSP `default-src 'self'`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, `frame-ancestors 'none'`.
- No secrets are needed. `.env` is never committed. `gitleaks` runs in pre-commit and CI.
- Mask passwords and community strings in evidence and report copies only. **Never** mask files given to
  Batfish, because a masked line can itself create a parse warning.
- Supply chain: lockfiles, `pip-audit`, `npm audit --audit-level=high`, Dependabot, a Trivy image scan, and
  GitHub Actions pinned to full commit SHAs with least-privilege `permissions:`.
- API errors give a helpful message and never a stack trace. Details go to the server log.

## Verification and regression (definition of done)
A task is done only when all of these pass **and you have run them**:
`ruff check`, `ruff format --check`, `mypy`, `pytest` with branch coverage (at least 90% lines for `changetwin/`,
80% for `api/`), `bandit`, `pip-audit`, `gitleaks`, the frontend lint, type check and tests, and `nox -s regression`.
- Every new function gets tests. Use Hypothesis property tests for parsers and the zip extractor.
- **Golden regression:** results for the demo and pilot cases are stored in `tests/golden/` with volatile fields
  (time, commit) removed. Any difference fails CI. Golden files change only through
  `nox -s update-golden -- --reason "<why>"`, which appends the reason to `docs/golden-changes.md`, and only
  with the user's approval.
- Never weaken a test, lower a threshold, add skip/xfail, or delete a check to make CI pass. If stuck,
  stop and explain.
- **Never invent or edit Batfish output.** If Batfish behaviour is unclear, check the official docs
  (batfish.readthedocs.io, pybatfish.readthedocs.io) or run a minimal experiment, and record it in
  `docs/batfish_notes.md`.
- A case's expected verdict is written before the case is run. Any later change is logged with trace evidence in
  `cases/<group>/LOG.md`.

## Commands (nox; run `nox -l` for the list)
`nox -s lint` · `typecheck` · `tests` · `security` · `regression` · `web` · `verify` (all of these together) ·
`integration` (needs Batfish running) · `update-golden`. Later phases add `demo` · `generate` · `run_all` · `train` · `evaluate`.

## Documentation rules
- Each phase: `docs/phases/PHASE-N.md`. Each significant decision: an ADR in `docs/adr/NNNN-title.md`.
- `CHANGELOG.md` follows Keep a Changelog. `docs/progress.md` is always current.
- Each package has a short README covering its purpose, public functions and an example.
- Write in plain English. Documentation describes what exists, not plans dressed up as facts.

## Ownership (CODEOWNERS)
- M1 Input & Inventory: Owais (2023F-BCNS-001)
- M2 Batfish + M3 Coverage Gate: Hasan (2023F-BCNS-016)
- M4 Ranking + Evaluation: Jahanzaib (2023F-BCNS-027)
- M5 Report & Integration, repository, CI, release: Huzaifa (2023F-BCNS-047, team lead)

## How to report back
End every task with: what changed (files), how it was verified (the exact commands and their real results),
what is left, and the next step. Never say a check passed unless you ran it in this session.
