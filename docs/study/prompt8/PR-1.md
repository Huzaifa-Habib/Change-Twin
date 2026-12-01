# PR #1: Team agents and approved Phase 0 plan

**Owner:** Huzaifa (M5, team lead) · **Agent:** `huzaifa-m5` (commit of docs edited by the coordinator session)
· **Merged:** 2026-11-30 · **Phase / task:** Phase 0 setup, before task 1
**Files:** `.claude/agents/owais-m1.md`, `.claude/agents/hasan-m2-m3.md`, `.claude/agents/jahanzaib-m4.md`,
`.claude/agents/huzaifa-m5.md`, `CLAUDE.md`, `docs/PHASES.md`, `docs/PROJECT_SPEC.md`, `docs/phases/PHASE-0.md`,
`docs/progress.md`

Study pack for Prompt 8 (`PROMPTS.md`). Written by `huzaifa-m5` from the merged PR. Read it next to the files on
`main`, answer the questions without looking, then write your own row in `docs/learning/huzaifa.md`.

## (a) Summary

PR #1 set up how the team works with Claude Code. It added one agent definition per member in `.claude/agents/`,
so each member's tasks are done by an agent that may only touch that member's files, and it added a "Team agents"
section to `CLAUDE.md` that makes the main session a **coordinator**: it never does a member's task itself, it
hands the task to the owner's agent, checks the agent's claims by re-running the checks, and ticks the task with
the agent's name and the human reviewer. The PR also committed the approved Phase 0 plan
(`docs/phases/PHASE-0.md`: environment facts, folder tree, nine tasks in order with owners, files and checks,
exit criteria, risks and decisions D1 to D8), and small edits to `PHASES.md`, `PROJECT_SPEC.md` and
`progress.md`. It contains no code.

## (b) Walkthrough

### `.claude/agents/<agent>.md` (four files)

- **What they do:** each file defines one sub-agent. The YAML front matter has `name` (for example
  `huzaifa-m5`), a `description` that lists the member's tasks (Claude Code uses it to decide which agent fits a
  task), `model: inherit` (the agent uses the same model as the session), a `color` for the terminal, and
  `disallowedTools: Agent`. The body says whose work the agent does, lists "Your area" (the files it owns), "How
  you work" (do only the coordinator's task, do not edit other members' files, branch `m<n>/<task>`, Conventional
  Commits with the trailer `Agent: <name>`, PR title prefix such as `[Huzaifa · M5]`) and a fixed report format.
- **Member-specific rules:** `owais-m1` must check every network with Batfish (all files PASSED, `layer3Edges`
  equal to the inventory); `hasan-m2-m3` must never invent or edit Batfish output and must implement the gate
  exactly as PROJECT_SPEC section 6 says; `jahanzaib-m4` must never fill, suggest or pre-fill a severity label
  and must keep the ML design of section 8; `huzaifa-m5` must implement and test every security rule in its area
  and never record a supervisor answer or approval that did not happen.
- **Why it is written this way:** one agent per member makes ownership visible in every branch, commit and PR,
  so each member can find and study exactly their own work. `disallowedTools: Agent` stops an agent from
  starting other agents, so only the coordinator delegates and every task has one owner.
- **What breaks if removed:** the coordinator would have nobody to hand tasks to; the work would be done in one
  undivided session with no record of whose module a change belongs to.
- **How it is tested:** not tested automatically. Reviewed by Huzaifa. CI and pre-commit did not exist yet
  (they came in PRs #9 and #12).

### `CLAUDE.md` ("Team agents" section)

- **What it does:** a table mapping each agent to its member and module, and the coordinator rules: announce
  `Now: <Member> (<agent>) · Phase N · Task n: <title>` and set the "Active" line in `docs/progress.md`; run tasks
  in the order of `PHASE-N.md`; run two agents at once only if their tasks share no files; re-run the checks an
  agent reports before ticking its task as `done by <agent>, review: <member>`; log every merged PR in
  `docs/ai_usage.md`; turn cross-module changes into GitHub issues; keep phase start and close with the
  coordinator.
- **Why:** an agent's report is a claim. Re-running its checks is how the coordinator avoids ticking work that
  does not pass. The "no shared files" rule prevents two agents overwriting each other.
- **What breaks if removed:** nothing would stop the main session from doing a member's work itself, or ticking
  unchecked work.

### `docs/phases/PHASE-0.md`

- **What it does:** the approved Phase 0 plan. Sections: goal; the environment checked on the lead's machine on
  30 Nov 2026 (before and after installing uv 0.13.10, Python 3.12.16, nox 2026.10.20, pre-commit 4.7.0,
  Node v26.13.1; pybatfish `2026.9.17.3748` supports Python 3.10 to 3.14); the folder tree (decision D7); tasks 1
  to 9 with owner, branch, dependencies, files and checks; exit criteria; risks; decisions D1 to D8; an empty
  "Verification evidence" section to fill at phase close.
- **Why:** `CLAUDE.md` requires a written phase plan and the user's approval before any code. Writing facts with
  dates (versions found, versions installed) lets later readers check them.
- **What breaks if removed:** no agreed task order, owners or checks; the exit gate could not be checked against
  a plan.

### `docs/PHASES.md`, `docs/PROJECT_SPEC.md`, `docs/progress.md`

- `PHASES.md` gained a note: phases run strictly in order and the dates are planning windows; a phase starts only
  after the previous one is closed and confirmed.
- `PROJECT_SPEC.md` gained the network folder layout: `networks/T1|T2|T3/` with `configs/<hostname>.cfg`,
  `inventory.json` and `rules.yaml` (decision D7).
- `progress.md` moved Phase 0 to "in progress", added the "Active" line, set the next step, and recorded the
  licence decision D8 (no licence file for now; revisit in Phase 6).

## (c) Panel questions

1. **Why does each member have their own agent?** So every piece of AI-assisted work belongs to one member's
   module, on that member's branch, with that member's name in the PR title. The member can then study and defend
   exactly their own work, which is the supervisor's condition for using AI.
2. **What is the coordinator, and what may it not do?** The main Claude Code session. It plans phases, hands each
   task to the owner's agent, checks the agent's claims and ticks tasks. It never does a member's task itself.
3. **How does the coordinator know an agent's work really passes?** It re-runs the checks the agent reports
   before ticking the task. A report alone is not evidence.
4. **What is `disallowedTools: Agent` for?** It removes the tool that starts sub-agents, so an agent cannot hand
   its task to another agent. Only the coordinator delegates.
5. **What are decisions D1 to D8?** D1 use ADRs; D2 uv and nox with Python 3.12; D3 Node 26 LTS; D4 local-only
   threat model; D5 a minimal web app in Phase 0; D6 the regression session runs from day one and says "0 golden
   cases"; D7 the folder tree; D8 no licence file for now. D1 to D4 became ADRs 0001 to 0003 in PR #3.
6. **Why does the plan record the versions found before installation?** It shows the starting point (Python 3.14
   on PATH, no uv, no nox, Node 24) and why each install was needed, with the date the facts were checked.

## (d) Trap questions

1. **Does anything technically stop `owais-m1` from editing `schema.py`?** Not a tool rule. The agent's
   instructions forbid it and the coordinator checks the files changed. `CODEOWNERS` (PR #12) names only Huzaifa
   because the other members' GitHub usernames are not known, so it cannot enforce per-member ownership yet.
2. **Why not let one big session do everything faster?** Speed is not the risk; ownership is. With one session,
   nobody could say which member understands which change, and the supervisor's condition would be hard to meet.
3. **If an agent says "all tests passed", may the coordinator tick the task?** No. It must re-run the checks
   itself first (`CLAUDE.md`, coordinator rules).
4. **Why are two agents allowed to run at the same time at all?** Only when their tasks share no files, so their
   changes cannot conflict. Otherwise tasks run in the plan's order.

## (e) Say it in one minute

> PR 1 set up how our team uses Claude Code. Each of the four members has an agent in `.claude/agents` that may
> only work in that member's files and follows that member's rules: Owais's agent must check networks with
> Batfish, Hasan's must never invent Batfish output, Jahanzaib's must never touch severity labels, and mine must
> implement and test every security rule. The main session is a coordinator: it gives each task to the owner's
> agent, re-runs the checks the agent claims, and only then ticks the task with the agent's name and the human
> reviewer. Agents cannot start other agents. The same PR committed the approved Phase 0 plan: the environment we
> found, the folder tree, nine tasks in order with owners and checks, the exit criteria and decisions D1 to D8.
> There is no code in it; it is the working agreement the rest of the project follows.
