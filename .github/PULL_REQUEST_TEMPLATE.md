<!-- Title: [<Member> · M<n>] <type>(<scope>): <summary>   e.g. [Owais · M1] feat(m1): add dependency sets -->

## Summary

<!-- What this pull request does and why, in two to five sentences. Link the task: Phase N, Task n. -->

Phase: · Task:

## Owner / agent

- Owner (member and module):
- Agent (if a team agent did the work, e.g. `huzaifa-m5`; otherwise "none"):

## Files

<!-- The files added or changed, one line each, with a few words on what changed. -->

-

## Verification

<!-- Paste the exact commands you ran and their real results (summary lines). Never write "passed"
     for a check you did not run in this branch. Write "not run: <why>" instead. -->

| Command | Result |
|---|---|
| `nox -s lint` | |
| `nox -s typecheck` | |
| `nox -s tests` | |
| `nox -s security` | |
| `nox -s regression` | |
| `nox -s web` | |
| `nox -s integration` (only if Batfish is involved) | |
| `pre-commit run --all-files` | |

## Security checklist

- [ ] No secrets, and no secret-bearing files (`.env`, keys, `credentials*.json`, `.claude/settings.local.json`, ...)
- [ ] Every new input is validated at the boundary (Pydantic; YAML only through `yaml.safe_load`)
- [ ] Paths and uploads follow the limits in `CLAUDE.md` (size, entries, zip slip, symlinks, path parameters)
- [ ] No `shell=True`, `eval`/`exec`, or unpickling of untrusted data
- [ ] Frontend: no `any`, no `dangerouslySetInnerHTML`; untrusted text rendered as plain text
- [ ] New dependencies, images or Actions are pinned (lockfile, digest or full commit SHA)
- [ ] No test weakened, skipped or deleted, and no threshold lowered

## Docs / CHANGELOG

- [ ] Package README, ADR or `docs/` updated where behaviour changed
- [ ] `CHANGELOG.md` entry (or "not needed: <why>")
- [ ] `docs/threat_model.md` control status updated if a control was implemented

## Reviewer

<!-- The team member who reviews this pull request. AI-generated work is logged in docs/ai_usage.md after merge. -->

Reviewer:

<!-- The owner records this after running Prompt 8 (PROMPTS.md) and adding a row to docs/learning/<member>.md.
     Leave it "pending" until then; the phase cannot close while any merged PR is still pending. -->

Owner has studied this change (Prompt 8): yes / pending
