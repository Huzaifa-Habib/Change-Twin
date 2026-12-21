# ChangeTwin: progress update after Phase 2

**For:** Engr. M. Saleem (supervisor) · **Group:** CNS-14, SSUET · **Date:** 21 Dec 2026
**Team:** Huzaifa (lead, 047) · Owais (001) · Hasan (016) · Jahanzaib (027)

## 1. The project in one paragraph

Before a network engineer changes a Cisco router, ChangeTwin checks the change on a copy of the network.
It answers six fixed questions (rules R1 to R6, for example "guests must not reach the payroll server").
For each rule it says **PASS**, **FAIL** or **UNKNOWN**, and why. It uses Batfish, a free network
analysis tool, to do the checking. If an input it needs is missing or not understood, it says
UNKNOWN instead of guessing PASS. Later, a small machine learning model will rank each FAIL as High,
Medium or Low.

## 2. Where we are

We have 7 phases. Three are finished. Each phase ends only when its checks pass and the result is
recorded with a version tag.

| Phase | What it delivers | Status | Tag |
|---|---|---|---|
| 0 Setup | Project skeleton, rules for code quality and security, data formats | ✅ Done (1 Dec) | `v0.0-foundation` |
| 1 Lab networks | 3 practice networks (5, 7 and 8 routers), 5 demo cases, proof Batfish reads them | ✅ Done (5 Dec), you saw the evidence | `v0.1-labs` |
| 2 Core engine | The checker itself: reads configs, runs Batfish, gives verdicts | ✅ Done (13 Dec, tagged 21 Dec) | `v0.3-engine` |
| 3 Product & pilot | Web app connected to the engine, 20 pilot cases, Docker setup | ⏭️ Next | |
| 4 150 cases & ML | Full test set and the ranking model | Not started | |
| 5 Evaluation | Measure accuracy, harden security, version 1.0 | Not started | |
| 6 Report & defence | Final report, slides, viva | Not started | |

## 3. What works today

- You give ChangeTwin the old and new router configs. It checks all six rules and writes a result file.
- **When a rule FAILs,** it points to the exact config line that caused it and suggests a fix. It then
  tests the fix on a copy. It never changes your files.
- **When something is missing or unclear,** it says UNKNOWN and lists what is missing, for example a router
  file or a link.
- **Extra safety checks:** whether undoing the change (rollback) would restore all the rules, warnings about
  risky ACL lines, and side effects on traffic outside the six rules.
- **Tamper evidence:** every run saves its inputs and outputs with a fingerprint (hash) chain, so any later
  edit to them can be detected.
- **Fair comparison:** the same case can run in 3 modes. "Batfish only" and "any warning" are simpler
  methods; "ChangeTwin" is our full method. This lets us show later where our method does better.
- A web app and an API exist, so far on sample data. Phase 3 connects them to the real engine.

## 4. How we make sure it is correct

- **2,654 automatic tests** run on every change. Almost every line of the engine is tested: 100% of
  the engine code, 100% of the ML code, and 99% of the API.
- **80 live tests** run against the real Batfish tool, with no tests skipped.
- **The 5 demo cases** give the expected answer in all 3 modes (15 saved results). We compare against these
  saved results every time, so a change that breaks an old answer is caught.
- **Security** is checked on every change: a scan for leaked passwords, a check of the libraries we use
  for known security problems, a scan of the Docker images, and protection against harmful uploads.
- **One task = one pull request.** Each one is checked automatically and reviewed by its owner before it joins
  the main code.

## 5. Each member's work

### Huzaifa (team lead): M5 Report & Integration
- **Role:** leads the team, owns the repository, the automatic checks, the data formats, the API and web app,
  and the final release.
- **Done:**
  - Phase 0: set up the project, the automatic checks and the security rules.
  - Phase 0: wrote the data formats all modules share.
  - Phase 1: made a mock-up of the report page and the supervisor pack.
  - Phase 2: built the API and web app on sample data, with security tests; added the new result fields;
    made the saved-results (regression) check.
- **Next (Phase 3):** connect the web app to the engine, safe file upload, Docker setup, and report sections
  for the root cause, the fix and side effects.

### Owais: M1 Input & Inventory
- **Role:** everything about the input: the practice networks and reading Cisco config files correctly.
- **Done:**
  - Phases 0–1: built the 3 practice networks, their inventories and the 6 rules, and the 5 demo cases.
  - Phase 2: wrote the config reader, which splits configs into blocks and maps each line back to its file.
  - Phase 2: worked out which devices and links each rule depends on.
  - Phase 2: hid passwords in saved copies, added ACL warnings (lint), and detects the change type (ACL or
    routing) and rejects anything else.
- **Next (Phase 3):** write 20 pilot cases with Hasan, and the facts behind the "how to fix this UNKNOWN" hints.

### Hasan: M2 Batfish + M3 Coverage Gate
- **Role:** the heart of the engine: running Batfish, the coverage gate (no PASS without full input), and the
  verdicts.
- **Done:**
  - Phases 0–1: set up Batfish, tested what it can and cannot read, checked that all rules hold in every
    network, and made the evidence tool.
  - Phase 2: built the Batfish connection and the coverage gate (checks C1–C4).
  - Phase 2: wrote the verdict logic for the 3 modes, the rollback check, and the root cause with the tested
    fix.
  - Phase 2: built the full pipeline, the command-line tool and the tamper-evident chain.
- **Next (Phase 3):** 20 pilot cases with Owais, "how to fix" hints for UNKNOWN, results in standard formats
  (JUnit, SARIF), and a safe order for rolling out changes.

### Jahanzaib: M4 Ranking + Evaluation
- **Role:** the machine learning part (High/Medium/Low ranking) and measuring how well ChangeTwin works.
- **Done:**
  - Phases 0–1: wrote the rubric for labelling severity, the list of features, and a training dry run.
  - Phase 2: built the features from each result and a simple rule-based ranking to compare the model against.
- **Next (Phase 3):** a dry run of the evaluation script. The model is trained in Phase 4, after two members
  label 90 cases by hand, each on their own.

## 6. How the team works

- **Planning:** each phase starts with a written plan (tasks, owner, tests, exit checks), and the lead
  approves it before any code is written.
- **AI tools:** we use an AI coding assistant (Claude Code). As you advised, each member must know and be able
  to explain their own module. For that we keep:
  - an AI-use log of every merged pull request (`docs/ai_usage.md`);
  - a study pack for every pull request;
  - each member's own learning notes.
- **Human-only work:**
  - The expected answers for test cases are confirmed by a named member.
  - The severity labels for the ML model will be given by team members only, never by the AI.
  - Approvals are recorded only when they really happen.
- **Records:** every decision is written down (`docs/adr/`), progress is tracked in `docs/progress.md` and
  `docs/TRACKER.md`, and each phase's proof is in `docs/phases/PHASE-N.md`.

## 7. Open points

- **Three small follow-up issues** are open, none blocking:
  - #94 (Hasan): how the pipeline handles a root cause it cannot build;
  - #81 (Huzaifa): show the ACL blocks the lint could not read;
  - #58: keep the demo case ids reserved in Phase 4.
- **Members' learning notes** for Phase 2 still need to be written by each member before the viva.
- **The laptop has little free memory,** so the heavy checks run online in GitHub Actions instead.
  The results are the same, and they are recorded.

## 8. Next step

Phase 3 (Product & pilot). The plan is written next and needs the lead's approval before any code. At its end,
the web app runs the real engine, and the 20 pilot cases are all correct. Each one is confirmed by a member.
