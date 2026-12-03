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
- secrets: `forbid-secret-files` (see "Secrets and sensitive files"), `detect-private-key` and
  `gitleaks` on the staged changes;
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

## Secrets and sensitive files

ChangeTwin needs no secrets: no API keys, passwords or tokens. The lab configs are fictional. Three
layers keep secrets out of the repository:

1. `.gitignore` ignores the file types below.
2. The `forbid-secret-files` pre-commit hook rejects them even if someone runs `git add -f`.
   Matching ignores case and works in any folder.
3. `gitleaks` scans the staged content of every commit, and `nox -s security` and CI scan the whole
   history.

Blocked file names and patterns:

| Pattern | Why |
|---|---|
| `.env`, `.env.*` (`.env.example` is allowed) | environment files with keys and passwords |
| `*.pem`, `*.key`, `*.p12`, `*.pfx` | private keys and certificate bundles |
| `id_rsa*`, `id_ed25519*` | SSH keys |
| `*.kdbx` | KeePass password databases |
| `credentials*.json`, `secrets.*` | cloud and service credentials |
| `*.tfvars` | Terraform variables, often with secrets |
| `.npmrc`, `.pypirc` | can hold registry tokens |
| `.claude/settings.local.json` | personal Claude Code settings |

If the hook blocks a file you really need, do not rename it to get past the hook. Ask Huzaifa (team
lead). The pattern list is in `.pre-commit-config.yaml` and `.gitignore`; change both together in a
reviewed pull request.

### If a secret is committed

1. Treat it as leaked as soon as it is pushed, even to a branch, even if you delete it a minute later.
2. **Rotate it first:** revoke or change the key, token or password where it was issued.
3. Tell Huzaifa (team lead) and open an issue that does **not** contain the secret.
4. Remove the file in a normal commit. Rewriting git history (`git filter-repo`, force-push) happens
   only with the lead's approval, because it breaks every other clone. Rotating the secret is what
   actually protects you; a history rewrite does not undo a leak.
5. If gitleaks reports a false positive, the lead decides whether to add it to `.gitleaksignore`.

## Continuous integration

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every pull request and on every push to
`main`. Each job runs the same nox session you run locally, so a green `nox -s verify` on your machine
should mean a green CI run:

| Job | Runs |
|---|---|
| `lint` | `nox -s lint` |
| `typecheck` | `nox -s typecheck` |
| `tests` | `nox -s tests` with `HYPOTHESIS_PROFILE=ci` |
| `security` | `nox -s security` (full git history for gitleaks) |
| `regression` | `nox -s regression` |
| `web` | `nox -s web`, then `npm audit --audit-level=high` and `npm run build` |
| `pre-commit` | `pre-commit run --all-files`, with every hook including the local ones |

Rules for the workflow:

- Every `uses:` is pinned to a full 40-character commit SHA, with the release in a comment
  (`# v7.0.1`). Resolve the SHA from the GitHub API (`gh api repos/<owner>/<repo>/git/ref/tags/<tag>`;
  for an annotated tag follow it to the commit), never from memory. Dependabot proposes updates.
- The token is read-only (`permissions: contents: read`) and checkout uses `persist-credentials: false`.
- Every job has `timeout-minutes`. A newer push to the same branch or pull request cancels the older run.
- gitleaks is installed by [`.github/scripts/install-gitleaks.sh`](.github/scripts/install-gitleaks.sh):
  the pinned 8.30.1 Linux release, checked against a pinned SHA-256 and the release's checksums file.

### Hypothesis profiles

`tests/conftest.py` registers two Hypothesis profiles, chosen with the `HYPOTHESIS_PROFILE` environment
variable:

- `default` (used locally): 100 examples per property and no per-example time limit (`deadline=None`).
  The time limit only measured how fast the machine was, so it failed at random on a busy machine.
- `ci`: the same, plus `derandomize=True` (the same examples on every run) and `print_blob=True` (a failure
  prints a blob you can replay with `@reproduce_failure`).

To run the tests exactly as CI does: `HYPOTHESIS_PROFILE=ci nox -s tests` (PowerShell:
`$env:HYPOTHESIS_PROFILE = "ci"; nox -s tests`).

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

## Shared workspace rules

Several people and team agents work on one machine at the same time, each in their own git worktree, and they
share one local Batfish. In Phase 1 round 1 the verify logs of three agents ended up mixed in one file, and a
wrong study pack was committed from a shared scratch file. These rules prevent that:

- **Unique log and scratch names.** Write logs and scratch files only under names that start with who you are
  (member or agent) and the task, for example `E:/dev-cache/owais-m1-t3-network-verify.log`. Never use a shared
  name such as `verify.log` or `scratch.md`.
- **No bare `git stash`.** The stash stack is shared by every worktree of the repository, so `git stash pop`
  can apply someone else's changes. Save unfinished work with a WIP commit on your own branch instead.
- **No rebase of a pushed branch, no force-push.** The repository ruleset blocks force-push on every branch.
  Bring a branch up to date with `git merge origin/main`.
- **Unique Batfish network names.** When you use the shared local Batfish, give every run its own network name
  (for example `<member>-<task>-<run>`), so two runs never overwrite each other's snapshots.
