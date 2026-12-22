# Prompt 8 study packs

The supervisor allowed AI tools on the condition that each member knows their role and can explain how their own
work was built (`docs/supervisor_questions.md`, Q1). A **Prompt 8 study pack** is the written form of Prompt 8 in
`PROMPTS.md` ("Teach me the code merged in PR #n so I can defend it in the viva without help"), prepared ahead of
time so a member can study when it suits them: before the viva, or when the supervisor asks.

## What a pack is

One file per merged pull request: `docs/study/prompt8/PR-<n>.md`. It is written by the PR owner's agent
(`owais-m1`, `hasan-m2-m3`, `jahanzaib-m4` or `huzaifa-m5`) from the merged code, and it describes only what
exists in that PR. Every pack has the same five sections, in this order (see [`TEMPLATE.md`](TEMPLATE.md)):

| Section | What it holds |
|---|---|
| (a) Summary | One paragraph: what the PR added and why. |
| (b) Walkthrough | File by file, function by function, in plain language: what it does, why it is written that way, what breaks if it is removed, and how it is tested. |
| (c) Panel questions | At least 5 questions a panel might ask, each with a model answer. |
| (d) Trap questions | At least 3 follow-up "what if" or "why not" questions, with answers. |
| (e) Say it in one minute | A short spoken explanation you could give without notes. |

Since 1 Dec 2026 every new PR includes its own pack (`CLAUDE.md`, coordinator rules). At phase close the
coordinator lists the PRs merged in the phase that have no pack and stops until each has one.

## How a member uses a pack

1. **Read the walkthrough** next to the real files on `main`. Open each file it names and find each function.
2. **Answer the questions without looking.** Cover sections (c) and (d), read each question, and say or write
   your answer first.
3. **Check against the model answers.** Note anything you missed or got wrong, and go back to the code for it.
4. **Write a learning row in your own words** in `docs/learning/<member>.md`: what you studied, the questions
   you practised, any open doubts, and your confirmation that you can explain the work. Do this before the viva
   or when the supervisor asks.

Then practise section (e) aloud until you can give it in about a minute.

## What a pack is not

- It is not proof of understanding. The proof is your own row in `docs/learning/<member>.md`, written by you.
  Claude Code never writes, suggests or marks done a learning row (`CLAUDE.md`, "Human-only work").
- It is not a design document. If a pack and the code disagree, the code is right and the pack needs a fix in a
  reviewed PR.
- It does not describe planned work as if it existed. Planned work is named as planned, with its ADR or phase.

## Packs so far

| PR | Owner | Title | Pack |
|---|---|---|---|
| #1 | Huzaifa (M5) | Team agents and approved Phase 0 plan | [`PR-1.md`](PR-1.md) |
| #2 | Huzaifa (M5) | AI-use log and supervisor question | [`PR-2.md`](PR-2.md) |
| #3 | Huzaifa (M5) | ADRs 0000 to 0003 and threat model | [`PR-3.md`](PR-3.md) |
| #8 | Huzaifa (M5) | Repository scaffold, uv tooling and nox sessions | [`PR-8.md`](PR-8.md) |
| #9 | Huzaifa (M5) | Pinned pre-commit hooks and contributing guide | [`PR-9.md`](PR-9.md) |
| #12 | Huzaifa (M5) | GitHub CI, repository files and minimal web app | [`PR-12.md`](PR-12.md) |
| #16 | Huzaifa (M5) | Offline approvals, learning files and knowledge-check gate | [`PR-16.md`](PR-16.md) |
| #18 | Huzaifa (M5) | Data formats, schemas and loaders | [`PR-18.md`](PR-18.md) |
| #21 | Huzaifa (M5) | Supervisor answer to Q1 and M5 study guide | [`PR-21.md`](PR-21.md) |
| #24 | Huzaifa (M5) | ADRs 0006 to 0009 for the four approved enhancements | [`PR-24.md`](PR-24.md) |
| #28 | Huzaifa (M5) | Claude Code project guardrails (`.claude/settings.json`) | [`PR-28.md`](PR-28.md) |
| #30 | Huzaifa (M5) | Prompt 8 study packs and knowledge-check gate change | [`PR-30.md`](PR-30.md) |
| #34 | Huzaifa (M5) | ADR 0011, T4 evaluation-only stress network | [`PR-34.md`](PR-34.md) |
| #35 | Huzaifa (M5) | Trivy image scan, CycloneDX SBOMs and OpenSSF Scorecard | [`PR-35.md`](PR-35.md) |
| #38 | Huzaifa (M5) | Report-page mock-up and Phase 1 supervisor pack | [`PR-38.md`](PR-38.md) |
| #36 | Owais (M1) | T1 rules and the T2 two-floor OSPF network | [`PR-36.md`](PR-36.md) |
| #37 | Owais (M1) | Lab network T3 (head office and branch over a WAN) | [`PR-37.md`](PR-37.md) |
| #39 | Jahanzaib (M4) | Rubric examples and a training dry run | [`PR-39.md`](PR-39.md) |
| #42 | Hasan (M2) | Batfish experiments (the "candidate hunt") | [`PR-42.md`](PR-42.md) |
| #43 | Huzaifa (M5) | Phase 1 round 1 records and agent workspace rules | [`PR-43.md`](PR-43.md) |
| #44 | Huzaifa (M5) | ADR 0012, quality upgrades within approved scope | [`PR-44.md`](PR-44.md) |
| #47 | Hasan (M2) | Per-run Batfish network names (#41) | [`PR-47.md`](PR-47.md) |
| #48 | Hasan (M2) | Batfish test build for the Trivy gate (#40) | [`PR-48.md`](PR-48.md) |
| #50 | Owais (M1) | Per-run Batfish network names in the network tests (#49) | [`PR-50.md`](PR-50.md) |
| #51 | Huzaifa (M5) | Stable axe accessibility tests under load | [`PR-51.md`](PR-51.md) |
| #52 | Huzaifa (M5) | ADR 0009 base value and consistency wording (#29) | [`PR-52.md`](PR-52.md) |
| #56 | Jahanzaib (M4) | `ml/experiments/` listed; ADR 0009 study notes resolved | [`PR-56.md`](PR-56.md) |
| #57 | Owais (M1) | Demo cases 1 to 5 with confirmed expected verdicts | [`PR-57.md`](PR-57.md) |
| #53 | Hasan (M2) | Baseline rule check for T1, T2 and T3 | [`PR-53.md`](PR-53.md) |
| #62 | Huzaifa (M5) | ADR 0013, eleven industry upgrades within approved scope | [`PR-62.md`](PR-62.md) |
| #66 | Owais (M1) | Secret masking moved into `changetwin.masking` (Phase 2 task 3) | [`PR-66.md`](PR-66.md) |
| #69 | Owais (M1) | Config blocks and line mapping (`ios_blocks.py`) | [`PR-69.md`](PR-69.md) |
| #68 | Owais (M1) | Inventory loader and dependency sets (Phase 2 task 2) | [`PR-68.md`](PR-68.md) |
| #71 | Huzaifa (M5) | Phase 2 result format changes (Phase 2 task 5) | [`PR-71.md`](PR-71.md) |
| #72 | Huzaifa (M5) | Read-only API and web app on mock data (Phase 2 task 7) | [`PR-72.md`](PR-72.md) |
| #70 | Jahanzaib (M4) | ML features and the rule-based baseline (Phase 2 task 6) | [`PR-70.md`](PR-70.md) |
| #75 | Hasan (M2) | Batfish client and Phase 2 experiments (Phase 2 task 4) | [`PR-75.md`](PR-75.md) |
| #77 | Hasan (M3) | Coverage gate C1 to C4 and dependency coverage (Phase 2 task 8) | [`PR-77.md`](PR-77.md) |
| #78 | Owais (M1) | `change_type` from the block diff, out-of-scope uploads (Phase 2 task 12) | [`PR-78.md`](PR-78.md) |
| #79 | Owais (M1) | Advisory ACL lint (`acl_lint.py`, Phase 2 task 11) | [`PR-79.md`](PR-79.md) |
| #82 | Hasan (M3) | Verdicts, three workflows and the rollback check (Phase 2 task 9) | [`PR-82.md`](PR-82.md) |
| #83 | Hasan (M2) | Batfish image `test-2026.12.08.3965` for the Trivy gate | [`PR-83.md`](PR-83.md) |
| #85 | Hasan (M3) | Root cause, verified fix and unintended impact (Phase 2 task 10) | [`PR-85.md`](PR-85.md) |
| #87 | Hasan (M3) | Pipeline, CLI and the evidence hash chain (Phase 2 task 13) | [`PR-87.md`](PR-87.md) |
| #89 | Huzaifa (M5) | Golden regression for the demo cases (Phase 2 task 14) | [`PR-89.md`](PR-89.md) |
| #91 | Huzaifa (M5) | Integration tests with the pinned Batfish in GitHub Actions (Phase 2 close support) | [`PR-91.md`](PR-91.md) |
| #93 | Hasan (M3) | Root cause live checks on Batfish (ADR 0006, issue #92) | [`PR-93.md`](PR-93.md) |
| #104 | Hasan (M2) | Batfish `test-2026.12.20.3993`, demo evidence regenerated in CI, scoped pebble exceptions | [`PR-104.md`](PR-104.md) |
| #105 | Owais (M1) | Facts for the fix hints (Phase 3 task 1) | [`PR-105.md`](PR-105.md) |
| #106 | Jahanzaib (M4) | Evaluation dry run (Phase 3 task 4) | [`PR-106.md`](PR-106.md) |
| #108 | Hasan (M3) | RootCauseError handling and abandoned fix-verify log (Phase 3 task 0a, #94) | [`PR-108.md`](PR-108.md) |
| #109 | Owais (M1) | 20 pilot case folders with drafted expected verdicts (Phase 3 task 2) | [`PR-109.md`](PR-109.md) |
| #112 | Hasan (M3) | Desk review of the 20 pilot drafts (Phase 3 task 2) | [`PR-112.md`](PR-112.md) |
| #116 | Huzaifa (M5) | Containers, compose stack and clean-machine CI job (Phase 3 task 5) | [`PR-116.md`](PR-116.md) |
| #117 | Owais (M1) | Pilot route cases kept inside the lab (#114, #115) | [`PR-117.md`](PR-117.md) |
| #122 | Huzaifa (M5) | Upload API wired to the pipeline, one run at a time (Phase 3 task 9) | [`PR-122.md`](PR-122.md) |

Packs for the other members' merged PRs (#4, #10, #19, #20, #22, #23) are written by their own agents.

PRs that only add Prompt 8 packs or study-guide sections (for example #25, #26 and #27) do not need their own
pack, because they are themselves the study material. This avoids an endless chain of packs about packs.
