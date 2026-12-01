# PR #9: Pinned pre-commit hooks and contributing guide

**Owner:** Huzaifa (M5, team lead) · **Agent:** `huzaifa-m5` · **Merged:** 2026-11-30 · **Phase / task:** Phase 0,
task 4
**Files:** `.pre-commit-config.yaml` (new), `CONTRIBUTING.md` (new), `.gitignore`, `docs/golden-changes.md`
(whitespace fix only), `docs/ai_usage.md`, `docs/phases/PHASE-0.md`, `docs/progress.md`

Study pack for Prompt 8 (`PROMPTS.md`). Written by `huzaifa-m5` from the merged PR. Read it next to the files on
`main`, answer the questions without looking, then write your own row in `docs/learning/huzaifa.md`.

## (a) Summary

PR #9 is Phase 0 task 4. It added pre-commit hooks that run on every `git commit`, so problems are stopped on the
member's machine before they reach a PR: file hygiene (YAML, JSON and TOML must parse, no merge markers, no file
over 1 MB, LF line endings, no trailing whitespace), secret defences (a blocklist of secret-bearing file names,
private-key detection, and gitleaks on the staged changes), and the Python checks (ruff lint and format, strict
mypy through uv from the lock). Every `rev:` is an exact release tag. It also wrote `CONTRIBUTING.md` (tools,
installing the hooks, gitleaks on Windows, what to do if a secret is committed, branch and PR rules) and added the
same secret patterns to `.gitignore`.

## (b) Walkthrough

### `.pre-commit-config.yaml`

Top: `minimum_pre_commit_version: "4.0.0"`, `default_install_hook_types: [pre-commit]`,
`default_stages: [pre-commit]`. A comment says Dependabot does not update this file; revs are bumped with
`pre-commit autoupdate` in a reviewed PR, and ruff must stay equal to the version in `uv.lock`.

| Hook | What it does | Why | Breaks if removed |
|---|---|---|---|
| `check-yaml`, `check-json`, `check-toml` (pre-commit-hooks `v6.0.0`) | the file must parse | a broken CI file or schema fails early | broken config reaches CI |
| `check-merge-conflict` | rejects `<<<<<<<` markers | | conflict markers committed |
| `check-added-large-files --maxkb=1024` | blocks files over 1 MB | keeps dumps and binaries out of git | the repository grows with junk |
| `detect-private-key` | blocks private key headers | secret defence | a key could be committed |
| `end-of-file-fixer`, `trailing-whitespace`, `mixed-line-ending --fix=lf` (not `.bat`, `.cmd`, `.ps1`) | fixes whitespace and line endings | clean diffs; matches `.gitattributes` | noisy diffs, CRLF on Windows |
| `ruff-check`, `ruff-format` (ruff-pre-commit `v0.17.6`) | lint and format | same version as `uv.lock` | style and security lint only in CI |
| `forbid-secret-files` (local, `language: fail`) | rejects any staged file whose path matches the pattern list: `.env` and `.env.*` (but not `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.kdbx`, `*.tfvars`, `id_rsa*`, `id_ed25519*`, `credentials*.json`, `secrets.*`, `.npmrc`, `.pypirc`, `.claude/settings.local.json`; case-insensitive, in any folder | works even after `git add -f` gets past `.gitignore` | a forced `.env` could be committed |
| `mypy` (local, `uv run --locked mypy changetwin api`) | strict type check with the lock's versions | a mirrors-mypy hook keeps its own copy of the dependencies and can drift from the lock | type errors only found in CI |
| `gitleaks` (local, `gitleaks git --pre-commit --staged --redact --no-banner --verbose`) | scans the staged changes for secrets, redacted | the official hook needs Go to build, which the Windows machines lack | secret content (not just file names) gets through |

**How it is tested:** the PR description records `pre-commit run --all-files` passing and negative tests run on
throwaway branches that were never pushed: a fake AWS key was blocked by gitleaks (`aws-access-token`), a
private-key header by `detect-private-key`, a CRLF file with trailing spaces was fixed, an unused import was
blocked by ruff (`F401`), a forced `.env` and `server.key` were blocked by `forbid-secret-files`, and
`.env.example` was allowed. From PR #12, CI runs every hook (`pre-commit run --all-files`).

### `CONTRIBUTING.md`

- **Tools table:** uv, Python 3.12, nox, pre-commit, gitleaks 8.30.1, Node.js 26 LTS, Docker Desktop.
- **Installing the hooks:** optional cache variables on `E:\dev-cache\` (`UV_CACHE_DIR`, `PRE_COMMIT_HOME`, ...),
  install gitleaks, `uv sync --locked`, `pre-commit install`, then `pre-commit run --all-files` once.
- **gitleaks on Windows:** download the 8.30.1 release zip, check its SHA-256 against the release's checksums file
  (`certutil -hashfile`), put `gitleaks.exe` on PATH. `nox -s security` uses the same binary and fails if it is
  missing.
- **Secrets:** ChangeTwin needs none; three layers keep them out (`.gitignore`, `forbid-secret-files`, gitleaks).
  If a secret is committed: rotate it first, then tell the lead; a history rewrite only with the lead's approval,
  because it does not undo a leak.
- **Never `--no-verify`.**

### `.gitignore` and `docs/golden-changes.md`

- `.gitignore` gained the same secret patterns plus `!.env.example`. The PR checked that no tracked file became
  ignored (`git ls-files -ci --exclude-standard` printed nothing).
- `docs/golden-changes.md`: `end-of-file-fixer` removed a trailing blank line. `record_golden_change` still
  appends correctly because the file ends with a newline.

## (c) Panel questions

1. **What is pre-commit and why use it as well as CI?** It runs checks on every `git commit` on the member's
   machine. It stops problems before they are pushed, and CI then runs the same hooks again as a backstop.
2. **How do you keep secrets out of the repository?** Three layers: `.gitignore` for secret file types, the
   `forbid-secret-files` hook that blocks them even when force-added, and gitleaks scanning the staged content.
   `detect-private-key` adds a fourth check for key headers, and `nox -s security` scans the full history.
3. **Why is gitleaks a local hook and not the official one?** The official hook is `language: golang` and needs a
   Go toolchain to build. The Windows machines have none, so the hook runs the installed, checksum-checked 8.30.1
   binary.
4. **Why does the mypy hook use `uv run --locked`?** So it uses exactly the versions and settings that
   `nox -s typecheck` uses. A mirrors-mypy hook has its own dependency copy and can disagree with CI.
5. **Why are all `rev:` values exact tags?** So everyone runs the same hook versions. Updates come as a reviewed
   PR with `pre-commit autoupdate`.
6. **What do you do if a secret is committed?** Rotate it first, then tell the lead and remove it in a normal
   commit. Rewriting history needs the lead's approval and does not undo the leak.

## (d) Trap questions

1. **What if someone runs `git commit --no-verify`?** The hooks are skipped locally, which `CLAUDE.md` and
   `CONTRIBUTING.md` forbid. CI's `pre-commit` job and the `security` job still run the same checks on the PR, so
   it cannot merge with a failing hook.
2. **Why not rely on `.gitignore` alone for secrets?** `git add -f` bypasses `.gitignore`. The
   `forbid-secret-files` hook rejects the file by name regardless.
3. **Does Dependabot keep the hook versions up to date?** No, Dependabot does not read this file. Revs are
   updated by hand with `pre-commit autoupdate`, and ruff must match `uv.lock`.
4. **Why is `.env.example` allowed?** It is the conventional place for documented, non-secret settings. ChangeTwin
   needs no secrets and does not create one, but the exclusion keeps the rule from blocking a harmless file.

## (e) Say it in one minute

> PR 9 added the pre-commit hooks that run on every commit, before anything is pushed. They check that YAML, JSON
> and TOML parse, block merge markers and files over a megabyte, force LF line endings and remove trailing spaces.
> Three hooks guard secrets: one rejects secret-bearing file names like `.env` or `*.key` even if force-added, one
> detects private keys, and gitleaks scans the staged content. Ruff and strict mypy run too, mypy through uv from
> the lock so it matches CI exactly. Every hook version is an exact tag. The negative cases were tested on
> throwaway branches: a fake AWS key, a private key, a forced `.env` and an unused import were all blocked. The same PR
> wrote CONTRIBUTING.md: how to install the tools and hooks, gitleaks on Windows with a checksum check, and what
> to do if a secret ever gets committed.
