# Study guide: Huzaifa, M5 Report & Integration

**Member:** Huzaifa (2023F-BCNS-047), team lead · **Module:** M5 Report & Integration (repository, CI, release)
**Covers:** everything merged in M5 up to 1 Dec 2026: PRs #1, #2, #3, #8, #9, #12 and #16 (Phase 0).
**Written by:** `huzaifa-m5`, from the code on `main`. It is study material only. Your own confirmation goes in
`docs/learning/huzaifa.md`, written by you after Prompt 8.

Open PRs are not covered: #18 (data formats, Phase 0 task 6, which also carries ADR 0004) and the Dependabot
PRs #13 and #17. When #18 merges, this guide gets a section on `changetwin/schema.py`.

**Update (1 Dec 2026):** #18, #21 and #24 have since merged. Each merged M5 PR now has a Prompt 8 study pack in
[`prompt8/`](prompt8/README.md) (`PR-18.md` covers `changetwin/schema.py`). The planned work you own from ADRs 0006
to 0009 is in the section [Enhancements I own (ADRs 0006–0009)](#enhancements-i-own-adrs-00060009) at the
end of this guide.

---

## (a) Your role and responsibilities

You have two jobs.

**1. Owner of M5 Report & Integration.** In the spec (`docs/PROJECT_SPEC.md`, section 5) M5 owns `schema.py`,
`api/`, `web/`, Docker and CI. In `CLAUDE.md` and `.github/CODEOWNERS` that means:

- repository tooling: `pyproject.toml`, `uv.lock`, `noxfile.py`, `.pre-commit-config.yaml`, `.github/*`,
  `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`;
- project documents: ADRs, `docs/threat_model.md`, `docs/ai_usage.md`, `docs/supervisor_questions.md`, and later
  `docs/user_manual.md`;
- the data formats: `changetwin/schema.py`, `changetwin/errors.py`, the JSON Schemas and examples;
- the product shell: the FastAPI app (`api/`), the React app (`web/`), Dockerfiles, nginx and the full compose
  file;
- the release (`v1.0`), the final report assembly and the handover package.

**2. Team lead.** You are the default code owner of the whole repository (`*  @Huzaifa-Habib` in CODEOWNERS),
the only member with a GitHub account so far, the person who records offline approvals in `docs/approvals/`,
the person who records supervisor answers, and the decider in the severity labelling (Phase 4). You also
confirm each phase close before the next phase starts.

What you must never hand to the tool: severity labels, the confirmation of expected verdicts, supervisor
sign-offs, and your own learning-file entries (`CLAUDE.md`, "Human-only work").

## (b) The project in one page

**Problem.** Batfish can say a change is "safe" when it simply could not see the problem. Three ways this
happens (spec section 1):
1. A device config file is missing. Traffic that would cross that device ends in `INSUFFICIENT_INFO`, which
   Batfish groups with failures such as `DENIED_IN`. For a rule that must DENY, that looks like a PASS.
2. An expected link is missing from the configs. Same effect.
3. A relevant command is not understood. Batfish reports it in `parseWarning`, but separately from the
   reachability answer, so it is easy to miss.

**Approach.** ChangeTwin takes the old and new configs of a fictional lab network, an inventory and a rules file.
It asks Batfish whether each rule still holds, and before it accepts the answer it checks that everything the
rule depends on was present and understood.

**The six rules** (the same ids in every network):

| Id | Traffic | Must be |
|---|---|---|
| R1 | guest to payroll server, https | DENY |
| R2 | guest to internet test host, http and https | ALLOW |
| R3 | staff to DNS server, dns | ALLOW |
| R4 | staff to payroll server, https | ALLOW |
| R5 | printer to staff subnet, all traffic | DENY |
| R6 | mgmt to every router loopback, ssh | ALLOW |

**PASS / FAIL / UNKNOWN.** "ok" means the rule's traffic got through. A DENY rule FAILs if the new snapshot is ok
and the old one was not; an ALLOW rule FAILs if the old one was ok and the new one is not. Otherwise PASS.
UNKNOWN means ChangeTwin refuses to give PASS or FAIL because an input the rule depends on is missing or not
understood.

**The coverage gate (M3)**, applied to both snapshots, in order:
- **C1 Device:** every device the rule depends on has a file that did not fail to parse, and no traced flow ends
  in `INSUFFICIENT_INFO`.
- **C2 Link:** every link the rule depends on appears in Batfish's `layer3Edges`.
- **C3 Warning:** no parse warning, init issue or undefined reference falls inside a block the rule depends on.
  A warning that cannot be mapped to a block counts as related.
- **C4:** warnings outside the dependency set are listed as unrelated and never change the verdict.

The "dependency set" (M1) is every device, link, interface, ACL block and routing block on any simple path
from the rule's source zone to its destination.

**Three workflows** are compared: `batfish_only` (accept Batfish's verdict), `any_warning` (UNKNOWN if any
warning exists anywhere) and `changetwin` (the gate, then Batfish's verdict).

**Ranking (M4).** A Random Forest ranks confirmed FAILs High, Medium or Low using eight features (rule priority,
protected hit, affected flows, affected subnets, change type, trace length, coverage ratio, unknown rules). It
only adds a priority to a FAIL; it never changes a verdict. Labels come from two members labelling
independently (target Cohen's kappa at least 0.60).

**Dataset and targets.** 150 scripted cases over three networks (T1 5 devices, T2 7, T3 8). Targets: 0 false
PASS on the 30 incomplete-input cases, at least 86 of 90 violations FAIL, at least 27 of 30 safe changes PASS,
and a Random Forest macro-F1 at least 0.10 above a simple baseline on held-out networks.

**Scope.** Local tool only. No real devices, no other vendors, no NAT, VPN or Wi-Fi, no automatic deployment, no
user accounts, no cloud hosting.

## (c) How M5 works and how it connects to M1 to M4

What exists today is the foundation. The end-to-end picture, from `docs/threat_model.md` section 3, is:

```
 [ user ] --(browser, 127.0.0.1)--> [ nginx ] --> [ FastAPI ] --> [ changetwin ] --> [ Batfish ]
           web/ (M5)                 (M5, P3)      api/ (M5, P2)   M1 -> M2 -> M3 -> M4   (container, M2)
```

| Piece | Owner | Status on `main` |
|---|---|---|
| React web app `web/` | M5 | minimal placeholder page with tests (PR #12) |
| nginx with security headers | M5 | Phase 3 |
| FastAPI `api/` | M5 | package stub (`API_VERSION = "0"`, PR #8); routes in Phase 2 |
| Data formats `changetwin/schema.py` | M5 | open PR #18 (Phase 0 task 6) |
| Errors `changetwin/errors.py` | M5 | merged (PR #8) |
| Golden checker `changetwin/golden.py` | M5 | merged (PR #8) |
| M1 parsing, inventory, dependency sets | Owais | Phase 2 |
| M2 Batfish client, M3 gate and pipeline | Hasan | Batfish container and smoke test merged (PR #10); engine in Phase 2 |
| M4 features and ranking | Jahanzaib | rubric and feature drafts merged (PR #4) |
| Tooling, CI, quality gates | M5 | merged (PRs #8, #9, #12) |

**How M5 connects to the others.**
- **Data formats are the contract.** M1 reads `inventory.json` and `rules.yaml`, the pipeline writes
  `result.json`, M4 reads results to build features, the API returns results, the web app shows them. All of
  those shapes are defined once, in `schema.py`, by M5. That is why the formats PR needs all four members'
  approval.
- **One error base class.** Every module raises subclasses of `ChangeTwinError` (`errors.py`), so the CLI and
  the API can catch one class and show a safe message. Hasan's `tools/batfish_smoke.py` already imports it.
- **One command runner.** Every member's code is checked by the same nox sessions locally and in CI, so a
  module cannot merge if it breaks lint, types, tests, coverage, security or the golden regression.
- **The golden regression guards everyone's output.** Once the engine exists, the stored results of the demo
  and pilot cases are compared with fresh results; any difference in any module fails CI.
- **Integration is yours.** In Phase 3 the API calls the pipeline (M1 to M3), adds the priority (M4) and
  returns a report; the full compose file runs web, API and Batfish together.

## (d) Each merged M5 PR and what it built

| PR | Merged | What it built |
|---|---|---|
| #1 `docs(m5): add team agents and approved Phase 0 plan` | 30 Nov | The four agent definitions in `.claude/agents/`, the approved `docs/phases/PHASE-0.md`, and edits to `CLAUDE.md`, `PHASES.md`, `PROJECT_SPEC.md` and `progress.md`. This set up the coordinator-plus-agents way of working. |
| #2 `docs(m5): add AI-use log and supervisor question` | 30 Nov | `docs/ai_usage.md` (one line per merged PR: date, PR, agent, what was generated, human reviewer) and `docs/supervisor_questions.md` with Q1 about AI tools, answer fields blank. Phase 0 task 1. |
| #3 `docs(m5): add ADRs 0000-0003 and threat model` | 30 Nov | The ADR template (0000), ADR 0001 (use ADRs), 0002 (uv and nox, Python 3.12, Node 26, minimal web app), 0003 (local-only threat model) and `docs/threat_model.md` with controls C01 to C43. Phase 0 task 2. |
| #8 `build(m5): repository scaffold, uv tooling and nox sessions` | 30 Nov | Folder tree with READMEs, `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`, `.gitattributes`, `noxfile.py` (nine sessions), `changetwin/__init__.py`, `errors.py`, `golden.py`, the `api/` stub, unit tests, `docs/golden-changes.md`, `CHANGELOG.md`. Phase 0 task 3. |
| #9 `chore(m5): add pinned pre-commit hooks and contributing guide` | 30 Nov | `.pre-commit-config.yaml` (hygiene hooks, secret-file blocklist, ruff, mypy via uv, gitleaks binary), `CONTRIBUTING.md`, more secret patterns in `.gitignore`. Phase 0 task 4. |
| #12 `ci(m5): GitHub CI, repository files and minimal web app` | 30 Nov | `.github/workflows/ci.yml` (seven jobs, SHA-pinned actions, read-only token), the gitleaks install script, Dependabot, CODEOWNERS, PR and issue templates, `SECURITY.md`, Hypothesis profiles in `tests/conftest.py`, threat-model control C44, and the minimal `web/` app with tests. Phase 0 task 5. |
| #16 `docs(m5): offline approvals, learning files and knowledge-check gate` | 1 Dec | `docs/approvals/phase-0-formats.md` (blank table), `docs/learning/<member>.md` (four blank logs), a knowledge-check item in every phase exit gate in `PHASES.md` and `CLAUDE.md`, the Prompt 8 line in the PR template, ADR 0005 (stay on ESLint 9), and the Dependabot `eslint-major` group. |

## (e) Walkthroughs

### e1. `pyproject.toml`

- `requires-python = ">=3.12,<3.13"`: Python is pinned to 3.12 (ADR 0002). pybatfish supports 3.10 to 3.14; 3.12
  was chosen as a mature middle version. Without the upper bound, uv could resolve for 3.13 and pick wheels that
  were never tested.
- Runtime dependencies are only `pydantic` and `pyyaml`. Dev tools are in the `dev` group. `pybatfish` is in a
  separate `integration` group pinned exactly (`==2026.9.17.3748`), so the normal test run never needs Batfish;
  that group was added by Hasan's PR #10, not by PR #8.
- `[tool.ruff]`: line length 100, rule sets `E, F, W, I, B, UP, S, SIM, RUF, N, PL` as CLAUDE.md requires. `S`
  is the bandit-style security set (it flags `shell=True`, `eval`, `pickle`). `S101` (assert) is allowed only in
  `tests/`.
- `[tool.mypy]`: `strict = true`, the pydantic plugin, `warn_unreachable`, on `changetwin` and `api`.
- `[tool.pytest.ini_options]`: `--strict-markers` (a mistyped marker is an error, not a silent new marker),
  `--strict-config`, the `integration` marker, `xfail_strict = true` (an xfail test that passes fails the run, so
  xfail cannot hide a fixed or broken test).
- `[tool.coverage.run] branch = true`: branch coverage, not only lines. The per-package thresholds are not here;
  they are enforced in the nox `tests` session (see e2), because one `fail_under` cannot hold two thresholds.
- `[tool.bandit] exclude_dirs`: tests, venvs and `web` are not scanned.

`uv.lock` is produced only by `uv lock` and never edited by hand. `.python-version` holds `3.12`.
`.gitattributes` forces LF line endings (also on Windows) and marks the lock files as generated.

### e2. `noxfile.py`

Module settings:
- `nox.needs_version = ">=2025.2.9"`: an old nox fails at once instead of misreading the file.
- `default_venv_backend = "uv"`: each session's virtual environment is created by uv (fast).
- `error_on_external_run = True`: a session may only run a program installed in its own venv unless the call
  says `external=True`. Without it, a missing tool could silently fall back to some other copy on PATH.
- `nox.options.sessions = ["verify"]`: plain `nox` runs every gate.
- Constants: `PYTHON = "3.12"`, `PYTHON_TARGETS = ("changetwin", "api")`, `COVERAGE_GATES = (("changetwin", 90),
  ("api", 80))`, `PYTEST_NO_TESTS_COLLECTED = 5`.

Functions and sessions:

| Name | What it does | Why this way | What breaks without it |
|---|---|---|---|
| `install_locked(session, *extra_groups)` | Runs `uv sync --locked --group dev [--group ...]` into the session's venv (`UV_PROJECT_ENVIRONMENT`). | `--locked` fails if `uv.lock` is out of date instead of updating it, so CI and every member test exactly the locked versions. | Each machine could install different versions; "works on my machine". |
| `lint` | `ruff check .` then `ruff format --check .` | The check never rewrites files; it only reports. | Style and bug-pattern rules (including `S` security rules) would not be enforced. |
| `typecheck` | `mypy changetwin api` with the strict settings | Same targets as the pre-commit hook. | Type errors reach `main`. |
| `tests` | `pytest -m "not integration" --cov --cov-branch --cov-report=term-missing`, then `coverage report --include=<pkg>/* --fail-under=<n>` once per package | Two separate reports, so the well-covered package cannot hide the other; if a package has no data, `coverage report` fails. | The 90% and 80% thresholds would not be enforced, or one would mask the other. |
| `security` | Fails first if `gitleaks` is not on PATH; then `bandit -c pyproject.toml -r changetwin api`; `uv export --frozen --all-groups --no-emit-project` to a temporary requirements file; `pip-audit --requirement ... --require-hashes --disable-pip --strict`; then `gitleaks git --redact` over the whole history | pip-audit checks the exact locked versions with hashes, not whatever is installed. gitleaks is never skipped: a missing binary is an error. `--redact` keeps a found secret out of the log. | Known-vulnerable dependencies and committed secrets would not be caught. |
| `regression` | `python -m changetwin.golden check tests/golden` | Decision D6: it runs now, prints "0 golden cases" while there are none, and fails if the folder is malformed. | A broken golden folder would go unnoticed until Phase 2. |
| `web` | `python=False`. Errors if `web/package.json` is missing or `npm` is not found; then `npm ci`, `npm run lint`, `npm run typecheck`, `npm test` in `web/` | `npm ci` installs exactly `package-lock.json`. A missing app is an error, not a skip. | Frontend lint, strict types and tests would not gate merges. |
| `verify` | `session.notify` on lint, typecheck, tests, security, regression, web | One command for the whole definition of done. | Members would have to remember six commands. |
| `integration` | Installs the `integration` group (pybatfish) and runs `pytest -m integration`; if pytest exits 5 ("no tests collected") it errors with a clear message | An integration run that tests nothing must not look green. | A typo in a marker could make the integration gate pass with zero tests. |
| `_parse_reason(posargs)` | Reads `--reason` from the arguments after `--` with `argparse` (`exit_on_error=False`, `parse_known_args`); returns `None` if missing or blank | Pure function, easy to reason about. | `update-golden` could not refuse a missing reason. |
| `update-golden` | Refuses without a non-empty `--reason`; otherwise runs `python -m changetwin.golden record --reason ... --log docs/golden-changes.md` and logs that no generator exists yet | Golden files may change only with a written reason and the user's approval (CLAUDE.md). The generator arrives in Phase 2. | Goldens could be changed silently, which defeats the regression. |

### e3. `changetwin/errors.py`

Four classes:
- `ChangeTwinError(Exception)`: the base class for every error raised on purpose. Its message must be safe to
  show the user: no stack trace, no secrets.
- `SchemaError`: an input file does not match its format (raised after Pydantic validation fails, naming the file
  and field).
- `GoldenFileError`: a golden file is malformed or out of place. The regression fails on it rather than skipping
  the file.
- `UploadRejectedError`: an upload breaks a rule from the threat model (size, entries, absolute path, `..`,
  symlink, duplicate name, zip slip). Defined now, used from Phase 3.

Why: callers (CLI, API) catch one base class, log the details and return a plain message. This is how control
C43 ("API errors never show a stack trace") will be met. The list is kept small on purpose: a subclass is added
only when a caller must tell that failure apart. Without it each module would invent its own exceptions and the
API would need to know them all, or catch bare `Exception`, which CLAUDE.md forbids.

Tests (`tests/unit/test_errors.py`): every subclass derives from the base, is caught by the base with its message
kept, the base is not mistaken for a subclass, the subclasses are distinct, and `__all__` matches the public
names, each with a docstring.

### e4. `changetwin/golden.py`

Purpose: load and check the golden regression files in `tests/golden/`. In Phase 0 it checks only that the folder
is well formed; comparing with fresh results arrives with the engine in Phase 2.

Constants:
- `VOLATILE_FIELDS = {"created_at", "git_commit"}`: fields that change on every run. A golden file that contains
  them would differ on every run, so they are rejected.
- `ALLOWED_NON_CASE_FILES = {"README.md"}`, `MAX_REASON_LENGTH = 300`.

Models (Pydantic, `strict=True`, `extra="allow"`):
- `GoldenRule`: `rule` (non-empty string) and `verdict` (exactly `PASS`, `FAIL` or `UNKNOWN`).
- `GoldenCase`: `case_id`, `workflow` (non-empty) and `rules` (at least one). `strict=True` means `7` is not
  accepted as a string; `extra="allow"` keeps the other `result.json` fields. This is the minimum shape; the full
  `Result` model from `schema.py` is meant to replace it.

Functions:

| Function | What it does | Why / what breaks without it |
|---|---|---|
| `load_golden_case(path)` | Reads UTF-8, parses JSON, requires a JSON object, rejects volatile fields, validates `GoldenCase`. Every failure becomes a `GoldenFileError` naming the file (and for JSON errors the line and column). | One clear error type with a useful message. Without the volatile check, goldens would be flaky. |
| `load_golden_dir(directory)` | Fails if the folder is missing. Walks it recursively in sorted order. Rejects symlinks, and any file that is not `*.json` or `README.md`. Rejects a duplicate `(case_id, workflow)`. Returns the cases. | Sorted order makes output repeatable. A file named `case.jsn` would otherwise be silently ignored and its case never checked. A symlink could point outside the folder. Duplicates would make the comparison ambiguous. The same case under two workflows is allowed. |
| `summary_line(cases, directory)` | Returns `regression: 0 golden cases (... has no case files yet)` or `regression: N golden cases valid in ...`. | Decision D6: an empty harness says so clearly instead of looking like a real pass. |
| `format_change_line(reason, today)` | Strips the reason; rejects empty, multi-line or longer than 300 characters; returns `- YYYY-MM-DD: reason`. | Keeps `docs/golden-changes.md` one line per change; a multi-line reason could break the Markdown list. |
| `record_golden_change(log_path, reason, today)` | Validates the reason first, requires the log to exist, adds a newline if the file does not end with one, appends the line (LF). | Reason is checked before any write, so a bad reason never touches the file. Requiring an existing log stops a typo from creating a stray file. |
| `_build_parser()` / `main(argv)` | CLI with two subcommands, `check [directory]` and `record --reason ... [--log ...]`. Returns 0 on success, 1 on `GoldenFileError` (message on stderr), 2 on argument errors (argparse). | nox calls it as `python -m changetwin.golden`. Distinct exit codes let CI tell "bad file" from "bad command". |

`today` is a parameter rather than read inside the function, so tests can pass a fixed date (pure functions,
side effects at the edges).

Tests (`tests/unit/test_golden.py`): empty folder, valid file, malformed JSON with location, a table of wrong
shapes (list instead of object, missing `case_id`, empty `rules`, bad verdict, number as `case_id`, each volatile
field), missing folder, unexpected file, non-UTF-8 bytes, duplicates, same case under two workflows, symlink
(simulated with `monkeypatch`, because real symlinks need extra rights on Windows), the change-line rules, append
behaviour, and `main` for each exit code. Two Hypothesis property tests feed random bytes and random JSON
objects and assert the only possible failure is `GoldenFileError`, never a crash.

### e5. `tests/conftest.py` (Hypothesis profiles)

Two profiles, chosen by `HYPOTHESIS_PROFILE`:
- `default`: 100 examples, `deadline=None`. The per-example deadline measured machine speed, not correctness;
  creating a temporary folder per example once took over 200 ms on a busy Windows machine.
- `ci`: same, plus `derandomize=True` (the same examples every run, so CI is reproducible) and `print_blob=True`
  (a failure prints a blob you can replay locally).

No assertion was weakened to fix the timing issue: only the time limit was removed.

### e6. `.pre-commit-config.yaml`

Runs on every `git commit`. Every `rev:` is an exact release tag.

| Hook | What it does | Why |
|---|---|---|
| `check-yaml`, `check-json`, `check-toml` | Files must parse | Broken config files fail early. |
| `check-merge-conflict` | Rejects leftover `<<<<<<<` markers | |
| `check-added-large-files --maxkb=1024` | Blocks files over 1 MB | Keeps binaries and dumps out of git. |
| `detect-private-key` | Blocks private key headers | Secret defence. |
| `end-of-file-fixer`, `trailing-whitespace`, `mixed-line-ending --fix=lf` | Fix whitespace and line endings (`.bat`, `.cmd`, `.ps1` keep CRLF) | Clean diffs; matches `.gitattributes`. |
| `ruff-check`, `ruff-format` (rev `v0.17.6`) | Lint and format | Keep this rev equal to ruff in `uv.lock`. |
| `forbid-secret-files` (local, `language: fail`) | Rejects any staged file whose name matches the secret pattern list (`.env*` except `.env.example`, `*.pem`, `*.key`, `id_rsa*`, `credentials*.json`, `.claude/settings.local.json`, and more), case-insensitive | Works even after `git add -f` bypasses `.gitignore`. |
| `mypy` (local, `uv run --locked mypy changetwin api`) | Strict type check from the lock | A mirrors-mypy hook would need its own copy of every dependency and could drift from the lock. |
| `gitleaks` (local, installed binary 8.30.1) | Scans the staged changes for secrets, redacted | The official hook needs a Go toolchain, which the Windows machines lack. |

`CONTRIBUTING.md` explains installing the hooks, the gitleaks binary with its checksum, and what to do if a secret
is committed: rotate it first, then tell the lead; a history rewrite does not undo a leak.

### e7. CI: `.github/workflows/ci.yml` and the gitleaks script

Runs on every pull request and every push to `main`. Top level:
- `permissions: contents: read`: the token can only read the repository (least privilege, C42).
- `concurrency` with `cancel-in-progress`: a newer push cancels the older run.
- `env`: Python 3.12, Node 26, uv 0.13.10, nox 2026.10.20, pre-commit 4.7.0, `HYPOTHESIS_PROFILE=ci`.

Every job runs on `ubuntu-24.04`, has a `timeout-minutes`, checks out with `persist-credentials: false` (the
token is not left in `.git/config`), and uses actions pinned to full 40-character commit SHAs with the release in
a comment (C41). A moved or hijacked tag cannot change what runs.

| Job | Steps |
|---|---|
| `lint` | setup Python and uv, install nox, `nox -s lint` |
| `typecheck` | same, `nox -s typecheck` |
| `tests` | same, `nox -s tests` (with the `ci` Hypothesis profile) |
| `security` | `fetch-depth: 0` (full history for gitleaks), install gitleaks via the script, `nox -s security` |
| `regression` | `nox -s regression` |
| `web` | setup Node 26 with npm cache, `nox -s web`, then `npm audit --audit-level=high` and `npm run build` |
| `pre-commit` | install gitleaks, `uvx pre-commit==4.7.0 run --all-files --show-diff-on-failure`; no hook is skipped |

`.github/scripts/install-gitleaks.sh` downloads gitleaks 8.30.1 over HTTPS only (`--proto '=https' --tlsv1.2`),
checks the archive against a SHA-256 pinned in the script **and** against the release's checksums file, and only
then unpacks it. A mismatch in either stops the job.

Other repository files:
- `.github/dependabot.yml`: weekly updates for `uv`, `npm` (`/web`), `github-actions`, `docker` and
  `docker-compose`. Minor and patch updates are grouped per ecosystem; majors come one per PR. A 7-day cooldown
  delays version updates (not security updates) for uv and npm. The `eslint-major` group (ADR 0005) moves `eslint`
  and `@eslint/js` majors together.
- `.github/CODEOWNERS`: `@Huzaifa-Habib` for everything; the other members' lines are commented with
  `TODO(username)` because their usernames are not known, and guessing would notify a stranger.
- `PULL_REQUEST_TEMPLATE.md`: summary, owner and agent, files, a verification table with real results, a
  security checklist, docs and changelog, reviewer, and the Prompt 8 line.
- Issue templates `bug.md` and `task.md`. `SECURITY.md`: private reporting, scope and out of scope.

### e8. The web app (`web/`)

- `src/App.tsx`: one `<main>` with an `<h1>ChangeTwin</h1>` and a paragraph saying the web app arrives in Phase 2.
  It exists so the `web` gate tests real code (decision D5).
- `src/main.tsx`: finds `#root`, throws a clear error if it is missing (rather than rendering into nothing), and
  renders `<App />` in `StrictMode`.
- `src/App.test.tsx`: checks the heading by role and level and the notice text, and runs `axe-core` on the
  rendered page and expects zero accessibility violations.
- `src/test/setup.ts`: adds the jest-dom matchers and calls `cleanup()` after each test.
- `tsconfig.json`: `strict`, plus `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, `noUnusedLocals`,
  `noImplicitReturns` and others.
- `eslint.config.js` (ESLint 9 flat config): typescript-eslint `strictTypeChecked` and `stylisticTypeChecked`,
  react-hooks, jsx-a11y `strict`. `no-explicit-any` is an error, and `no-restricted-syntax` forbids
  `dangerouslySetInnerHTML`, assigning `innerHTML`/`outerHTML`, and `insertAdjacentHTML`. Config lines and
  warnings are untrusted text, so they must only ever be rendered as React text, which escapes them.
- `vite.config.ts`: dev and preview servers bind `127.0.0.1` with fixed ports; `sourcemap: false`; Vitest uses
  jsdom.
- `package.json`: exact versions, `engines.node >=26`; `lint` is ESLint with zero warnings then
  `prettier --check`. `package-lock.json` is committed and installed with `npm ci`.

### e9. The threat model and the ADRs

`docs/threat_model.md` lists assets (correct verdicts first: a wrong PASS is the worst outcome), the trust
boundary (the user and repository code are trusted; every file or request is untrusted until validated), the
untrusted inputs, the attacker (someone who controls the content of a file the user opens, plus supply-chain
risk), what is out of scope, and one control per CLAUDE.md security rule (C01 to C44) with the phase that builds
it.

- **ADR 0000:** the Michael Nygard template (Context, Decision, Consequences). Accepted ADRs are never rewritten;
  a new ADR supersedes an old one.
- **ADR 0001:** record significant decisions as ADRs (scope, tool or version pins, formats, security controls,
  dataset, evaluation).
- **ADR 0002:** uv and nox, Python 3.12, Node 26 LTS, and the minimal web app in Phase 0.
- **ADR 0003:** local-only, single-user tool: services on `127.0.0.1`, no accounts, no secrets; the user is
  trusted, the input files are not.
- **ADR 0005:** stay on ESLint 9 because `eslint-plugin-jsx-a11y` 6.10.2 does not support ESLint 10; revisit in
  Phase 2.
- There is no ADR 0004 on `main`: it is in the open formats PR #18 (result format).

### e10. Process documents (PRs #1, #2, #16)

- `docs/ai_usage.md`: one row per merged PR (date, PR, agent, what was generated, human reviewer). The
  coordinator adds rows after merge.
- `docs/supervisor_questions.md`: Q1 on AI tools, now answered (recorded 1 Dec 2026).
- `docs/approvals/phase-0-formats.md`: the offline approval table for the formats PR (the teammates have no
  GitHub accounts). Only you fill it in.
- `docs/learning/<member>.md`: each member's own study confirmations, written by the member. Since 1 Dec 2026
  the knowledge check at phase close lists the merged PRs that have no Prompt 8 study pack in
  `docs/study/prompt8/`, and the phase does not close until each has one. Members study the packs and write their
  own rows before the viva or when the supervisor asks.

## (f) How it is tested and how to run each check

| Check | Command | What "pass" looks like today |
|---|---|---|
| List sessions | `nox -l` | nine sessions listed |
| Lint | `nox -s lint` | ruff reports no errors; format check clean |
| Types | `nox -s typecheck` | mypy: no issues in `changetwin` and `api` |
| Unit tests and coverage | `nox -s tests` | tests pass; `changetwin/` at least 90%, `api/` at least 80% |
| Tests as CI runs them | `$env:HYPOTHESIS_PROFILE = "ci"; nox -s tests` (PowerShell) | same, derandomized |
| Security | `nox -s security` | bandit no issues, pip-audit no known vulnerabilities, gitleaks no leaks |
| Golden regression | `nox -s regression` | `regression: 0 golden cases (tests/golden has no case files yet)` |
| Web | `nox -s web` | ESLint and Prettier clean, `tsc` clean, Vitest 2 tests pass |
| Everything | `nox -s verify` | all six sessions above pass |
| Batfish | `docker compose up -d`, then `nox -s integration` | Hasan's smoke test passes (needs Docker) |
| Hooks | `pre-commit run --all-files` | every hook Passed |
| Refuse golden change | `nox -s update-golden` | fails with "refuses to run without a reason" |

Testing ideas to be able to explain: unit tests for every function, table-driven (`parametrize`) failure cases,
Hypothesis property tests for anything that parses untrusted input, branch coverage, `--strict-markers` and
`xfail_strict` so tests cannot be hidden, and the same nox sessions in CI and locally.

## (g) Security decisions and why

| Decision | Why |
|---|---|
| Local only, `127.0.0.1`, no accounts, no secrets (ADR 0003) | The tool is single-user; the real risk is hostile input files, not network attackers. No secrets means nothing to leak. |
| Untrusted-input focus: Pydantic at the boundary, `yaml.safe_load` only, upload limits (planned C01 to C14) | A config, zip or YAML file from elsewhere could be malformed or hostile. |
| Actions pinned to commit SHAs, `contents: read`, `persist-credentials: false` | A tag can be moved to malicious code; a SHA cannot. A read-only token limits damage from a compromised step. |
| Locked dependencies (`uv sync --locked`, `npm ci`), `pip-audit --require-hashes`, `npm audit`, Dependabot | Everyone runs the same, checked versions; known vulnerabilities fail the build. |
| gitleaks in pre-commit, in `nox -s security` and in CI over the full history; secret-file blocklist | Three layers: stop the file, stop the content, and catch anything already in history. |
| gitleaks binary checked against two SHA-256 sources in CI | A tampered download stops the job. |
| No `any`, no raw HTML in the web app (ESLint errors) | Config lines can contain text that looks like HTML or script; React text escapes it. |
| One error base class, no stack traces to the user | Stack traces leak paths and code details (C43). |
| Golden files without volatile fields, changed only with a logged reason | Stops silent changes to the expected results. |
| Never mask files given to Batfish (planned C35) | A masked line can itself cause a parse warning and change the verdict. |

## (h) Viva question bank

### Basic

1. **What does ChangeTwin do?** It checks a proposed Cisco IOS change before deployment. For six named rules it
   answers PASS, FAIL or UNKNOWN with a reason, using Batfish, and it refuses to say PASS when an input a rule
   depends on is missing or not understood.
2. **What is your module?** M5 Report & Integration: the data formats, the error classes, the API, the web app,
   Docker and nginx, and the repository tooling, CI and release. I am also the team lead.
3. **What is nox and why use it?** A Python command runner. Every check is a nox session, so members and CI run
   exactly the same commands. `nox -s verify` runs them all.
4. **What is uv and what is `uv.lock`?** uv installs Python and dependencies. `uv.lock` records the exact version
   and hash of every package. We install with `--locked`, which fails if the lock is out of date.
5. **Why Python 3.12?** pybatfish supports 3.10 to 3.14; 3.12 is mature and in the middle of that range, so the
   other libraries are most likely to have stable wheels (ADR 0002).
6. **What is a golden file?** A stored result of a demo or pilot case with the time and commit removed. A fresh
   run must match it exactly, or CI fails.
7. **What does `nox -s regression` print today and why?** `regression: 0 golden cases (...)`. There are no golden
   files until the engine exists; the session still checks that the folder is well formed (decision D6).
8. **What is an ADR?** An Architecture Decision Record: a short file with the context, the decision and the
   consequences. Accepted ADRs are never rewritten; a new one supersedes it.
9. **What is pre-commit?** A tool that runs checks on every `git commit`: whitespace, file formats, secret
   detection, ruff and mypy. A failing hook stops the commit.

### Design

10. **Why are the coverage thresholds in the noxfile and not in `pyproject.toml`?** Coverage has one
    `fail_under`, but we need 90% for `changetwin/` and 80% for `api/`. Two separate `coverage report --include`
    calls enforce each one, so one package cannot hide the other.
11. **Why does `update-golden` require `--reason`?** Golden files are the expected results. Changing them without
    a written reason and approval would let a regression be "fixed" by changing the expectation.
12. **Why does `load_golden_dir` reject unknown files instead of ignoring them?** A file named `case.jsn` would be
    ignored, and that case would never be checked, while CI stays green.
13. **Why are `created_at` and `git_commit` rejected in golden files?** They change on every run, so every
    comparison would fail.
14. **Why one base exception class?** The CLI and the API can catch `ChangeTwinError`, log the details and show a
    safe message. Each subclass exists only because a caller needs to tell that failure apart.
15. **Why a minimal web app in Phase 0?** Without it the `web` gate would pass with nothing to check. Now lint,
    strict types, tests and the build are proven before real UI work starts (D5).
16. **Why does `integration` fail when no tests are collected?** pytest's exit code 5 means nothing ran. A green
    integration gate that tested nothing would be false evidence.
17. **Why is pybatfish in a separate dependency group?** The unit tests and CI should not need Batfish. Only
    `nox -s integration` installs it.
18. **Why do the property tests use Hypothesis?** They generate hundreds of random inputs and check that the
    loader either accepts a file or raises `GoldenFileError`, never crashes. That finds cases a person would not
    think to write.
19. **Why a `ci` Hypothesis profile?** `derandomize=True` makes CI runs repeatable, and `print_blob=True` lets a
    failure be replayed locally.

### Security

20. **Why pin GitHub Actions to commit SHAs?** A tag such as `v7` can be moved to different code by whoever
    controls it. A full SHA always means the same code. Dependabot updates the SHA and the comment together.
21. **What does `permissions: contents: read` protect against?** A compromised step gets a token that can only
    read the repository: it cannot push, change releases or edit issues.
22. **How do you stop secrets being committed?** `.gitignore`, the `forbid-secret-files` hook (works even after
    `git add -f`), `detect-private-key`, gitleaks on staged changes, and gitleaks over the full history in
    `nox -s security` and CI.
23. **What do you do if a secret is committed anyway?** Rotate it first, then tell the lead and remove it in a
    normal commit. A history rewrite only with the lead's approval; it does not undo a leak.
24. **Why does the web app forbid `dangerouslySetInnerHTML`?** Config lines and Batfish warnings are untrusted
    text. Inserting them as HTML could run script. React text rendering escapes them.
25. **Why are services bound to `127.0.0.1`?** ChangeTwin is a local single-user tool (ADR 0003). Nothing should
    be reachable from the network.
26. **What is zip slip and where will you stop it?** A zip entry such as `../../x` or an absolute path that writes
    outside the extraction folder. In Phase 3 the upload code will reject absolute paths, `..`, symlinks and
    duplicates, and check that every resolved path stays inside a fresh folder, raising `UploadRejectedError`.
27. **Why is the gitleaks download checked twice?** Against a SHA-256 pinned in our script and against the
    release's checksums file, so a tampered or swapped download stops the job.
28. **What does pip-audit with `--require-hashes` check?** The exact locked versions exported from `uv.lock`,
    including hashes, against the known-vulnerability database. `--strict` fails if any package cannot be
    checked.

### What if

29. **What if a member pushes code that lowers coverage below 90%?** The `tests` job fails and the PR cannot
    merge. The fix is more tests, never a lower threshold.
30. **What if someone edits `uv.lock` by hand or forgets to re-lock?** `uv sync --locked` fails in every Python
    session and in CI.
31. **What if gitleaks is not installed on a member's machine?** `nox -s security` stops with an error telling
    them to install it. It never skips the check.
32. **What if Dependabot opens a major update that breaks the build?** CI fails on that PR, and it is not merged.
    Majors come one per PR for that reason. Example: the ESLint 10 Dependabot PRs (#14, #15) were closed
    unmerged, and ADR 0005 records why we stay on ESLint 9 (jsx-a11y does not support ESLint 10 yet).
33. **What if a golden result changes because of a real bug fix?** Run `nox -s update-golden -- --reason "..."`
    with the user's approval; the reason is logged in `docs/golden-changes.md`.
34. **What if Batfish is not running?** Unit tests and `nox -s verify` still work; only `nox -s integration`
    needs Batfish.
35. **What if the panel asks to run it on the internet?** That is out of scope. It would need a new ADR and a new
    threat model: authentication, TLS, rate limiting and audit logs.

### Project level (team lead, integration, whole system)

36. **How do the modules fit together?** M1 parses configs and builds each rule's dependency set; M2 asks Batfish
    for facts on both snapshots; M3 applies the coverage gate and the verdict; M4 ranks FAILs; M5 defines the
    data formats, exposes the pipeline through the API and shows the report in the web app.
37. **How do you keep four members' work consistent?** Shared data formats in `schema.py`, one error base class,
    one set of nox gates locally and in CI, CODEOWNERS, one task per branch and PR, and the golden regression.
38. **Why does the formats PR need all four members' approval?** Every module reads or writes those formats.
    Changing them later would break other members' code.
39. **How is AI assistance controlled?** Each member has their own agent that works only in that member's
    files. Every PR is reviewed, logged in `docs/ai_usage.md`, and studied by its owner (Prompt 8 and the
    learning file). Labels, expected-verdict confirmations and sign-offs stay with people.
40. **How do you know a phase is really done?** Its exit gate in `PHASES.md` is checked against real evidence:
    `nox -s verify`, CI on `main`, integration where needed, the knowledge check, then a tag confirmed by the user.
41. **What is the worst possible failure of the tool, and how does the design prevent it?** A false PASS on a
    risky change. The coverage gate returns UNKNOWN whenever a dependency is missing or not understood, and the
    target is 0 false PASS on the 30 incomplete-input cases.
42. **How will someone reproduce your results?** Clone, `docker compose up`, and run
    `nox -s generate run_all train evaluate` (later phases). All versions are pinned: locks, image digests and
    action SHAs.

## (i) Known limitations and planned next work

**Limitations now:**
- `api/` is a stub and `web/` is a placeholder page; neither does anything for the user yet.
- `changetwin/schema.py` is not on `main` (open PR #18). `GoldenCase` checks only a minimum shape until the full
  `Result` model replaces it.
- The regression checks only that golden files are well formed; there are no goldens and no comparison yet.
- `docs/threat_model.md` still shows every control as "planned", although several now exist in code (for example
  C33 gitleaks, C36 lockfiles, C37 pip-audit, C38 npm audit, C39 Dependabot, C41 SHA pins, C42 read-only
  permissions, and Hasan's Batfish compose settings). The status column needs an update with PR numbers and
  tests.
- CODEOWNERS names only the team lead; the other members' lines wait for their GitHub usernames.
- ESLint 9 is end-of-life (accepted in ADR 0005; revisit in Phase 2).
- Dependabot does not update `.pre-commit-config.yaml`; hook revs are bumped by hand with `pre-commit autoupdate`.
- The `tests` coverage gate on `api/` is easy to meet while `api/` holds only a constant.

**Planned next work (from `docs/PHASES.md`):**
- Phase 0: merge the formats PR (#18) with the four members' offline approvals recorded; close the phase.
- Phase 1: a report-page mock-up from a sample `result.json`, slides and a backup video.
- Phase 2: the FastAPI app and the React report UI on mock data, CORS for the local origin only, path-parameter
  checks, error handling without stack traces, API tests, and golden comparison for the five demo cases.
- Phase 3: the API wired to the pipeline, uploads with every limit and abuse tests, non-root pinned Dockerfiles,
  nginx security headers, the full compose file, a Trivy scan.
- Phase 4: priority in the API and web app, a dataset browser.
- Phase 5 and 6: error-handling hardening, user manual, release checklist, `v1.0`, the final report and handover.

---

## Enhancements I own (ADRs 0006–0009)

**Status:** approved by you on 1 Dec 2026 and recorded in ADRs 0006 to 0009 (PR #24). **None of this is built
yet.** This section says what you own in each ADR and how it is planned to work, so you can defend the design
before the code exists. The full explanation for all four members, with made-up examples and the team pitch, is in
[`enhancements.md`](enhancements.md). The PR itself is explained in [`prompt8/PR-24.md`](prompt8/PR-24.md).

### What you own, ADR by ADR

| ADR | What you own | Phase | How it will work |
|---|---|---|---|
| All four | The ADRs themselves, the `CLAUDE.md` scope-lock line, and threat-model controls C45 to C51 | done in PR #24 (docs) | Each ADR names owners, phases, schema changes, security controls and acceptance tests. ADR 0007 is a scope extension, so the scope lock names it. |
| 0006 Root cause and verified fix | Schema models `Flow`, `TraceHop`, `ResponsibleLine`, `FixSuggestion`, `RootCause`, the field `RuleResult.root_cause` and its validator; the golden-file update | 2 | A validator allows `root_cause` only on a `changetwin` FAIL, the same way `priority` is constrained today (`_workflow_problems` in `schema.py`). Paths are capped at 64 hops; line text is untrusted plain text, like `ConfigWarning.text`. The golden files change once through `nox -s update-golden -- --reason "..."`, only with your approval. |
| 0006 | The report and web section: root cause, the fix, its status, and the label "Advice only. Not applied to your files." | 3 | All text is rendered as React text. There is no endpoint, CLI command or button that applies a fix (C46), and a test checks that none exists. |
| 0007 Differential impact | Schema models `ImpactFlow`, `ImpactGroup`, `UnintendedImpact` and `ResultBody.unintended_impact` | 2 | A validator requires the section for `changetwin` and forbids it for the baselines; more than 50 flows is rejected; flows and groups are sorted so goldens are stable. |
| 0007 | The "Unintended impact" report and web section | 3 | The status is shown in words (`complete`, `capped`, `timed_out`, `incomplete_input`, `error`). Uncovered flows (no rule) come first. "No unintended impact" is shown only for `complete` with zero flows. |
| 0008 Gate value | `CaseSpec.mutations` (at least one pattern-checked `MutationName`, written by the generator, never by hand) and the extra check that a result refers to an existing case | 4 | The metrics and `results/gate_value.csv` are Jahanzaib's; you assemble the report chapter from his numbers in Phase 6, and every number must match the CSV. |
| 0009 Path view and explained ranking | The topology and failing-path view, the hop list, accessibility | 3 | Layout computed in our own TypeScript (at most 8 devices, no graph library); SVG built from React elements; the drop point shown by a cross, a dashed edge and a text label; a numbered hop list that is also the SVG's accessible description; keyboard access to every hop. |
| 0009 | `FeatureContribution`, `PriorityExplanation`, `RuleResult.priority_explanation`; the contribution chart and reason in the web app | 4 | The explanation is required exactly when `priority` is set; a validator checks base value plus contributions equals the probability within 0.001 (values rounded to 4 decimals). The method and reasons come from Jahanzaib's `ranking.py`. |
| 0006, 0007, 0009 | User-manual sections (Phase 5) and demo-video segments (Phase 6) | 5, 6 | They describe the feature as built and tested, not as planned. |

### Security you are responsible for in these features

- **C46:** the fix is advice only. No API route, CLI command or UI action applies or deploys it.
- **C50:** the SVG is never built as a string, never set through `innerHTML` or `dangerouslySetInnerHTML`, has no
  `href`, `xlink:href`, `<foreignObject>` or event attribute built from data, uses DOM ids from list indexes, and
  is styled with CSS classes so it works under the nginx CSP `default-src 'self'`.
- **C51 (your view side):** the ranking reason comes from fixed templates and the feature-name enum; the UI shows
  it as text and never as generated free text.
- **Honest status:** `not_verified`, `timed_out` and `incomplete_input` are never shown as good news.

### Viva questions on your enhancements

1. **Which of the four is a scope extension, and how did you handle it?** ADR 0007, the differential impact
   report. `CLAUDE.md` says any scope change needs an ADR and the user's approval. ADR 0007 records the approval of
   1 Dec 2026, lists what is added and what stays out, and the scope-lock line now names it.
2. **How will the schema stop a root cause from appearing on a PASS?** A validator on `RuleResult` will reject
   `root_cause` unless the workflow is `changetwin` and the verdict is FAIL, the same pattern `_workflow_problems`
   already uses for `priority`. A schema test checks PASS, UNKNOWN and baseline entries are rejected.
3. **How do you make sure the UI never applies a fix?** There will be no endpoint, CLI command or button that
   writes a fix; the section is labelled "Advice only. Not applied to your files."; and a test checks that no such
   endpoint exists (C46).
4. **A device name in an uploaded inventory is `"><svg onload=alert(1)>`. What happens in the path view?** It is
   rendered as a React text node, which escapes it, so it shows as text. Nothing in the SVG is built as a string or
   through `innerHTML`, no event attribute comes from data, and DOM ids come from list indexes. A Vitest test with
   hostile names checks that no extra elements appear.
5. **Why no inline styles in the path view?** The nginx CSP is `default-src 'self'`, which blocks inline style
   attributes. Styling uses CSS classes and SVG presentation attributes, and the view is tested under the
   production headers in the compose stack.
6. **How is the drop point shown to someone who cannot see colour?** A cross marker on the device, a dashed line
   after it, the label "Dropped here: ..." and the numbered text hop list. Colour is extra, never the only signal.
7. **The impact query timed out. What does the report say?** "Timed out", with no list and never "no unintended
   impact". A timeout means we do not know, and saying "none" would be the false comfort the gate exists to stop.
8. **Why are contribution values rounded, and why the 0.001 tolerance?** Golden files are compared exactly, so
   values are rounded to 4 decimals to keep tiny float differences from failing CI. Rounding eight contributions
   can move the sum slightly, so the validator allows 0.001.
9. **How do the golden files change when these fields arrive?** Once, in Phase 2 (and again when Phase 4 fields
   arrive), through `nox -s update-golden -- --reason "..."`, which logs the reason in `docs/golden-changes.md`,
   and only with your approval as the user.
10. **Who owns which part of the root-cause feature?** Hasan finds the failing flow, the responsible line and runs
    the verification (M2); Owais maps the line to the files and builds the patched copy (M1); you own the result
    format, the report section and the web view (M5).
11. **Why does `CaseSpec.mutations` have to be generated?** So it always matches what the generator really did. A
    hand-typed list could drift and spoil Jahanzaib's per-operator mutation scores.
12. **Is any of this in the code today?** No. `schema.py` on `main` has none of these models yet; the ADRs list the
    schema changes as planned work for Phases 2 and 4.
