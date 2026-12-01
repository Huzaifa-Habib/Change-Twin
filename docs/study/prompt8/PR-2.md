# PR #2: AI-use log and supervisor question

**Owner:** Huzaifa (M5, team lead) · **Agent:** `huzaifa-m5` · **Merged:** 2026-11-30 · **Phase / task:** Phase 0,
task 1
**Files:** `docs/ai_usage.md` (new), `docs/supervisor_questions.md` (new), `docs/phases/PHASE-0.md`,
`docs/progress.md`

Study pack for Prompt 8 (`PROMPTS.md`). Written by `huzaifa-m5` from the merged PR. Read it next to the files on
`main`, answer the questions without looking, then write your own row in `docs/learning/huzaifa.md`.

## (a) Summary

PR #2 is Phase 0 task 1. It created two process documents. `docs/ai_usage.md` is the AI-use log: one row per
merged pull request that an AI agent helped to produce, with the date, PR number, agent, what was generated and
the human reviewer. `docs/supervisor_questions.md` holds the questions the team must ask the supervisor, Engr.
M. Saleem, starting with Q1: may the team use AI coding tools, where must they not be used, and what disclosure
is expected. The answer fields were left blank on purpose, because only Huzaifa may record an answer and only
after the supervisor gives it. The PR also ticked task 1 in `PHASE-0.md` and moved the "Active" line in
`progress.md` to task 2. It contains no code.

## (b) Walkthrough

### `docs/ai_usage.md`

- **What it does:** a header explaining the log, then a table with the columns Date, PR, Agent, What was
  generated, Human reviewer. The PR added the first two rows (#1 and #2).
- **Rules written in the header:** one line per merged PR that an agent helped to produce; the coordinator adds
  the line after the merge, agents do not add rows themselves; "Agent" is the team agent that did the work;
  "Human reviewer" is the member who reviewed and approved the PR.
- **Why it is written this way:** a row is added after the merge because only then are the PR number and the
  reviewer final. Agents do not write their own rows, so the log is not the agent vouching for itself.
- **What breaks if removed:** no record of which work was AI-assisted and who reviewed it. That record is also
  what each member uses to find their own PRs to study.
- **How it is tested:** not tested automatically; reviewed by Huzaifa. The coordinator keeps it current after
  every merge (`CLAUDE.md`, coordinator rules).

### `docs/supervisor_questions.md`

- **What it does:** states who may record answers (only Huzaifa, only after the supervisor actually answers;
  Claude Code never fills, guesses or pre-fills an answer, date or name), then Q1 with three sub-questions and
  blank fields: Asked on, Asked by, Answer, Recorded by.
- **Why:** a supervisor decision is human-only work (`CLAUDE.md`). An invented answer would be a false record of
  a decision that did not happen. Q1 also describes the safeguards the team offered: every change reviewed in a
  PR, logged in `ai_usage.md`, and labels, expected verdicts and sign-offs done by members only.
- **What breaks if removed:** the team would have no written question and no place to record the answer before
  relying on AI tools.
- **Later change:** the answer was recorded by Huzaifa on 1 Dec 2026 in PR #21 (see `PR-21.md`).

### `docs/phases/PHASE-0.md` and `docs/progress.md`

- Task 1 is ticked as `done by huzaifa-m5, review: Huzaifa`, the format the coordinator rules require.
- The "Active" line moved to `Phase 0 · Task 2: ADRs and threat model`.

## (c) Panel questions

1. **What is `docs/ai_usage.md` for?** It is the record of which merged PRs an AI agent helped with, what it
   produced and which member reviewed it. It lets the team show how AI was used and lets each member find their
   own PRs to study.
2. **Who adds rows to the log, and when?** The coordinator session, after the PR is merged. Agents never add
   their own rows.
3. **Why did the team ask the supervisor before relying on AI?** It is the supervisor's project to assess. The
   team needed to know whether AI was allowed, where it must not be used, and what disclosure he expected.
4. **Why were the answer fields left blank?** A supervisor answer is a human decision. Only Huzaifa records it,
   and only after it is given. Claude Code never fills it in.
5. **What safeguards did Q1 promise?** Every change reviewed by a member in a PR, every merged PR logged with
   what the AI produced and who reviewed it, and severity labels, expected verdicts and sign-offs done by members
   only, never by the tool.

## (d) Trap questions

1. **Why not let each agent log its own work at the end of its task?** The PR number and the reviewer are only
   final after the merge, and a self-written entry is the agent vouching for itself. The coordinator logs it
   after checking.
2. **What if the supervisor had said no?** The team would have had to stop using the tool for project work. The
   log shows exactly which PRs were AI-assisted, so the team could see what would need to be redone or reviewed.
   (This did not happen: in PR #21 he allowed AI use, on the condition that each member knows their own work.)
3. **Could the coordinator write "Answer: yes, allowed" because the team expected it?** No. That would record a
   decision that had not happened, which `CLAUDE.md` forbids. The field stays blank until Huzaifa records the
   real answer.

## (e) Say it in one minute

> PR 2 was Phase 0 task 1. It created two documents. The AI-use log, `docs/ai_usage.md`, has one row for every
> merged pull request an AI agent helped with: the date, the PR, the agent, what was generated and the member who
> reviewed it. The coordinator adds the row after the merge, so agents never vouch for themselves. The second file,
> `docs/supervisor_questions.md`, holds our question to the supervisor: may we use AI tools, where not, and what
> disclosure he expects. We told him that every change is reviewed, every PR is logged, and labels, expected
> verdicts and sign-offs stay with us. The answer fields were left blank because only I may record his answer, and
> only after he gives it; that happened later, in PR 21.
