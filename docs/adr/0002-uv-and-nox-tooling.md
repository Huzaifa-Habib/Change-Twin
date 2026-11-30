# ADR 0002: Use uv and nox, pin Python 3.12 and Node.js 26 LTS, and ship a minimal web app in Phase 0

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
Four members work on their own Windows machines, and CI runs on GitHub. Every machine must install the same
dependency versions and run the same checks with the same commands, or "it works on my machine" problems will
waste the short Phase 0 week and hurt the reproducibility target ("`nox -s generate run_all train evaluate`
recreates every result").

Facts checked on 30 Nov 2026:
- **pybatfish.** The latest release on PyPI is `2026.9.17.3748` (released 18 Sep 2026). It declares
  `Requires: Python >=3.10` and has classifiers for Python 3.10, 3.11, 3.12, 3.13 and 3.14.
- **Node.js.** v26.13.1 is listed as "Latest LTS" on nodejs.org.
- **Lead's machine before installation.** Python 3.14.7 on PATH, no uv, no nox, Node.js v24.12.0 with npm 11.7.0.
- **Lead's machine after installation (30 Nov 2026).** uv 0.13.10, Python 3.12.16 (installed with
  `uv python install 3.12`), nox 2026.10.20, pre-commit 4.7.0, Node.js v26.13.1 and npm 11.7.0. These
  versions were confirmed again on 30 Nov 2026 with `uv --version`, `nox --version`, `pre-commit --version`,
  `node -v`, `npm -v`, and by running the uv-managed Python 3.12 interpreter with `--version`.

Without a web app in Phase 0, the `nox -s web` session and the CI `web` job would have nothing to lint, type
check or test, so they would pass without checking anything.

These were decisions D2, D3 and D5 in `docs/phases/PHASE-0.md`, approved by the user on 30 Nov 2026.

## Decision
**Python dependencies (D2).** We will manage Python dependencies with `uv`. `pyproject.toml` lists the
dependencies and `uv.lock`, produced only by `uv lock`, is committed. Nobody edits the lock file by hand.

**Command runner (D2).** We will use `nox` as the single command runner. Every check that a member or CI runs
(lint, type check, tests, security, regression, web, verify, integration, update-golden, and later sessions)
is a nox session. CI calls the same sessions as members do locally.

**Python version (D2).** We will pin Python to 3.12 with `requires-python = ">=3.12,<3.13"` and a
`.python-version` file. pybatfish 2026.9.17.3748 supports Python 3.10 to 3.14, so 3.12 is supported. We chose
3.12 because it is a mature release in the middle of that range, rather than the newest one (3.14), which
gives the most room for the other libraries we need to have wheels and stable support. Python is installed
with `uv python install 3.12`, so the Python on PATH (3.14.7 on the lead's machine) does not matter.

**Node.js version (D3).** We will use Node.js 26 LTS (v26.13.1, the "Latest LTS" on nodejs.org on
30 Nov 2026) with npm and a committed `package-lock.json` for the `web/` app.

**Minimal web app (D5).** Phase 0 includes a minimal `web/` app (Vite, React, TypeScript in strict mode, ESLint,
Prettier, Vitest with React Testing Library and one render test), so that `nox -s web` and the CI `web` job
check real code from the start.

## Consequences
- One install command (`uv sync`) and one runner (`nox`) on every machine and in CI. Results are repeatable.
- Every member must install uv, nox and Node.js 26 LTS. Caches on the lead's machine live under `E:\dev-cache\`.
- Python 3.13 and 3.14 features cannot be used. Moving to a newer Python later needs a new ADR, a check that
  pybatfish and every other dependency support it, and a fresh `uv lock`.
- Dependency upgrades happen through Dependabot pull requests or a deliberate `uv lock --upgrade`, never by
  editing the lock file.
- The minimal web app adds a little Phase 0 work, but the `web` gate is real from day one and Phase 2 builds on
  a working toolchain.
- The versions above are facts for 30 Nov 2026. The versions in use at each phase close are recorded in that
  phase's "Verification evidence" section.
