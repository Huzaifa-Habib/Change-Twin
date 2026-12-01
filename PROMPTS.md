# Prompts for Claude Code

Setup (once):
1. Create an empty GitHub repository named `changetwin` and clone it into a folder on your E: drive, for example `E:\changetwin`.
2. Copy `CLAUDE.md` to the repository root, and `docs/PROJECT_SPEC.md`, `docs/PHASES.md` and `docs/progress.md` into `docs/`.
3. Commit them on `main` ("docs: add project rules, spec and phase plan"). This is the only commit made directly to `main`.
4. Install Docker Desktop, Git, uv and Node.js LTS. Open Claude Code in the repository folder.

---

## Prompt 1: first session (paste exactly)

```
You are the engineering lead for ChangeTwin, our final-year project. Before doing anything, read CLAUDE.md,
docs/progress.md, docs/PHASES.md and docs/PROJECT_SPEC.md in full.

Then:
1. Summarise back to me in 10 lines or fewer: what ChangeTwin does, the scope limits, the current phase and its exit gate.
   List anything in the docs that is unclear or contradictory.
2. Check my machine: OS, Python, uv, Node, Docker and Git versions, and whether Docker is running. Confirm that the
   Python version you plan to pin is supported by the current pybatfish release (check pypi.org/project/pybatfish).
   Use the current Node LTS from nodejs.org. Do not guess versions.
3. Write docs/phases/PHASE-0.md using the Phase 0 tasks in docs/PHASES.md. For every task include: owner, branch name,
   files to create, the tests or checks that prove it works, and the order. Add a "Verification evidence" section
   to fill in at the end, and a "Decisions" section that points to ADRs.
4. Stop and wait for my approval. Do not write any code or configuration until I say "approved".
```

## Prompt 2: after you approve the plan

```
Approved. Carry out Phase 0 task by task in the order of docs/phases/PHASE-0.md.

For each task:
- create the branch, make the change, add or update tests, and run the relevant nox sessions;
- show me the real command output summary;
- commit with a Conventional Commit message, push, and open a pull request with gh using our PR template;
- tick the task in PHASE-0.md.

Rules for this phase:
- Pin the Batfish image by the digest you get from `docker pull` / `docker inspect`. Never write a digest you did not read.
- Pin GitHub Actions to full commit SHAs that you look up, with a comment naming the version.
- Branch protection is set in the GitHub web settings or via `gh api`. Give me the exact command or steps; do not
  assume it is already on.
- If a check fails, fix the cause. Never skip, weaken or disable a check.
- After each task, tell me in 3 lines: what changed, how it was verified, and what is next.
- If something needs a decision from the team (licence, tool choice, anything not in the spec), stop and ask.
```

## Prompt 3: closing a phase

```
Close phase <N>. Run `nox -s verify`, and `nox -s integration` if this phase needs Batfish. Check every item in the
exit gate of docs/PHASES.md against real evidence, and list anything not met. Fill in the "Verification evidence"
section of docs/phases/PHASE-<N>.md with the commands and real results. Update CHANGELOG.md and docs/progress.md,
and propose the git tag. Do not start phase <N+1>. Wait for my confirmation.
```

## Prompt 4: starting the next phase

```
Phase <N-1> is confirmed closed. Read CLAUDE.md, docs/progress.md, docs/PHASES.md (phase <N>) and
docs/PROJECT_SPEC.md again. Write docs/phases/PHASE-<N>.md with tasks, owners, branches, files, tests, exit
criteria and risks. Then stop and wait for approval.
```

## Prompt 5: resuming in a new session

```
Resume work. Read CLAUDE.md and docs/progress.md, then the current docs/phases/PHASE-N.md. Run `git status` and
`git log --oneline -15`. Tell me in 5 lines: the current phase, the last finished task, any open branch or failing
check, and the next task. Wait for my go-ahead before changing anything.
```

## Prompt 6: a teammate working on their own module

```
I am <name>, owner of <module>. Read CLAUDE.md, docs/progress.md and the current docs/phases/PHASE-N.md.
Work only on my tasks in this phase: <task list>. Follow the same branch, test, verify and pull-request rules.
Do not change files owned by another module. If my work needs a change there, write it up as a GitHub issue
for the owner instead.
```

## Prompt 7: a regression or failure appears

```
CI or the golden regression failed on <branch/check>. Do not update golden files, and do not weaken or skip any
test. Find the cause: show the failing output, the diff, and the commit that introduced it. Explain whether the
code or the expectation is wrong, with evidence. Propose the fix, and wait for my approval if it changes an
expected verdict or a golden file.
```

## Prompt 8: learning your module for the viva (each member, from the study packs, before the viva)

```
I am <name>, owner of <module>. Teach me the code merged in PR #<n> so I can defend it in the viva without help.
Go file by file and function by function in plain language: what it does, why it is written this way, what would
break if it were removed, and how it is tested. Then ask me 5 questions a panel might ask about it, one at a time,
and correct my answers. Do not change any code.
```
