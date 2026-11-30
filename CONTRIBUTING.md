# Contributing to ChangeTwin

ChangeTwin is a four-person final-year project (SSUET FYDP group CNS-14). The full rules for code, security,
testing and documentation are in [`CLAUDE.md`](CLAUDE.md); this file covers setting up a machine and the
day-to-day workflow. Tool versions and the reasons for them are in
[`docs/adr/0002-uv-and-nox-tooling.md`](docs/adr/0002-uv-and-nox-tooling.md).

## Tools you need

| Tool | Version | Install |
|---|---|---|
| uv | latest | `winget install astral-sh.uv` (Windows) or the installer on docs.astral.sh/uv |
| Python | 3.12 | `uv python install 3.12` |
| nox | 2026.10.20 or later | `uv tool install nox` |
| pre-commit | 4.7.0 or later | `uv tool install pre-commit` |
| gitleaks | 8.30.1 | binary release (see below) |
| Node.js / npm | 26 LTS | nodejs.org or `winget install OpenJS.NodeJS.LTS` |
| Docker Desktop | current | needed for Batfish (`nox -s integration`) |

## Pre-commit hooks

The hooks in [`.pre-commit-config.yaml`](.pre-commit-config.yaml) run on every `git commit`:

- file hygiene: `check-yaml`, `check-json`, `check-toml`, `check-merge-conflict`,
  `check-added-large-files` (over 1 MB is blocked), `end-of-file-fixer`, `trailing-whitespace`,
  `mixed-line-ending --fix=lf` (`.bat`, `.cmd` and `.ps1` keep CRLF, as in `.gitattributes`);
- secrets: `detect-private-key` and `gitleaks` on the staged changes;
- Python: `ruff-check`, `ruff-format` and `mypy --strict` on `changetwin/` and `api/`.

A hook that fixes a file (for example, trailing whitespace) stops the commit. Check the change, `git add` the
file again and commit again.

### Install

1. Optional, to keep caches off the system drive (Windows, run once, then open a new terminal):

   ```powershell
   setx UV_CACHE_DIR "E:\dev-cache\uv"
   setx UV_TOOL_DIR "E:\dev-cache\uv-tools"
   setx UV_PYTHON_INSTALL_DIR "E:\dev-cache\uv-python"
   setx PRE_COMMIT_HOME "E:\dev-cache\pre-commit"
   ```

   `PRE_COMMIT_HOME` is where pre-commit keeps the hook environments. If you skip this step it uses
   `%USERPROFILE%\.cache\pre-commit`.
2. Install gitleaks (see the next section) and check that `gitleaks version` prints `8.30.1`.
3. Install the project environment: `uv sync --locked`.
4. In the repository folder: `pre-commit install`.
5. Check everything once: `pre-commit run --all-files`. The first run downloads the hook environments and
   takes a few minutes.

### gitleaks on Windows

The official gitleaks hook is built from source with Go. We do not require Go, so the `gitleaks` hook is a
`local` hook that runs the installed binary:

```
gitleaks git --pre-commit --staged --redact --no-banner --verbose
```

Install the binary from the gitleaks GitHub releases page: download `gitleaks_8.30.1_windows_x64.zip`, check
its SHA-256 against `gitleaks_8.30.1_checksums.txt` from the same release (`certutil -hashfile <zip> SHA256`),
unzip `gitleaks.exe` into a folder on your `PATH`, then run `gitleaks version`. On Linux or macOS use the
matching release archive or your package manager, at the same version. `nox -s security` uses the same binary to
scan the whole git history, and it fails (never skips) when gitleaks is missing.

### mypy hook

The `mypy` hook runs `uv run --locked mypy changetwin api`, so it uses the versions in `uv.lock`, the
`[tool.mypy]` settings in `pyproject.toml` (strict, pydantic plugin) and `types-PyYAML`: exactly what
`nox -s typecheck` runs. If `uv.lock` is out of date the hook fails instead of updating it.

### Updating hook versions

Every `rev:` is pinned to an exact release tag. Update them with `pre-commit autoupdate` in its own pull
request, and keep the `ruff-pre-commit` rev equal to the ruff version in `uv.lock`.

Never use `git commit --no-verify`. If a hook fails and you cannot see why, ask the module owner or
Huzaifa (team lead).

## Branches, commits and pull requests

- **Branches:** never commit to `main`. One task is one branch and one pull request. Name branches
  `<module>/<short-name>`, for example `m1/dependency-sets` or `m5/pre-commit`.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/) with the module as scope, for
  example `feat(m3): add C2 link check` or `chore(m5): pin pre-commit hooks`. Commits made by a team agent
  add the trailer `Agent: <agent-name>`.
- **Pull requests:** use the template in `.github/`. Fill in what changed, the checks you ran with their real
  results, and the reviewer. Run `nox -s verify` before asking for review.
- **Ownership:** each module has an owner (see `CLAUDE.md`). Do not edit another member's files; open an
  issue assigned to the owner instead.
- **Never:** force-push `main`, skip hooks, weaken a test or lower a coverage threshold to make CI pass, or
  commit `.env` or any secret.
- **AI use:** every merged pull request gets one line in `docs/ai_usage.md` (date, PR, what was generated,
  who reviewed it).
