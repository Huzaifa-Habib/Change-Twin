# ADR 0001: Record significant decisions as ADRs

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
ChangeTwin is built by four people over about seven months, with help from Claude Code agents. Many choices
(tool versions, the threat model, how cases are generated, what to do when a target cannot be met) will be
questioned later by the supervisor, the panel or a team member who was not present when the choice was made.
The final report and the viva also need to explain why things are the way they are.

Decisions recorded only in chat, commit messages or pull request comments are hard to find and easy to lose.
`CLAUDE.md` already requires an ADR for each significant decision and for any scope change. This was decision D1
in `docs/phases/PHASE-0.md`, approved by the user on 30 Nov 2026.

## Decision
We will record each significant decision as an Architecture Decision Record (ADR) in `docs/adr/`, named
`NNNN-short-title.md` with a four-digit number, using the Michael Nygard format in `docs/adr/0000-template.md`
(Title, Status, Date, Context, Decision, Consequences).

- A decision is significant if it changes scope, a tool or version pin, a data format, a security control, the
  dataset or the evaluation method, or if reversing it later would cost real work.
- An accepted ADR is never rewritten. A changed decision gets a new ADR, and the old one is marked
  "Superseded by ADR NNNN".
- Any scope change needs an ADR and the user's approval before work starts.
- An ADR is added through a normal pull request and reviewed by at least one member.

## Consequences
- Reviewers, the supervisor and the panel can read why a choice was made without searching chat history.
- The final report can cite ADRs directly.
- Writing ADRs takes a little time on each significant decision.
- The team must judge what counts as "significant". When unsure, write a short ADR.
