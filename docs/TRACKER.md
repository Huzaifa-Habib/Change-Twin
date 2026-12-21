# ChangeTwin master tracker

The single record of everything in the project: what is done, what is in progress, what is left, what was added,
every decision, and the time left to the release. The coordinator updates it in the same change as every merge,
decision or new item.

**Rules**
- **Done stays done.** A finished row keeps its PR and date and is never reopened. If a finished item later
  breaks, a *new* row is added that links to the old one.
- **Nothing is dropped silently.** An item leaves "open" only by being done (with a PR or a recorded decision),
  moved to a named phase, or removed by a recorded decision.
- **Human gates are tracked, never filled by AI.** Approvals, labels, expected-verdict confirmations, learning
  rows and supervisor records are done by people.
- Dates are real dates. "Days left" is counted from the "Last updated" date.

**Last updated:** 22 Dec 2026 · **Current phase:** 3 (Product & pilot), plan approved 21 Dec 2026, in progress (5 / 13 tasks + 0a, 0c merged; task 3 waiting for the four-member review) · **Next tag:** `v0.5-pilot`

## 1. Countdown

| Milestone | Date | Days left |
|---|---|---|
| Objective 1 (Phase 1 closed) | 31 Jan 2027 | 41 |
| Objective 2 (pilot, Phase 3 closed) | 31 Mar 2027 | 100 |
| Objective 3 (150 cases + ML, Phase 4 closed) | 30 Apr 2027 | 130 |
| Engine freeze | 31 May 2027 | 161 |
| **Production-ready release `v1.0` (Phase 5 closed)** | **15 Jun 2027** | **176** |
| Report & defence (Phase 6) | 30 Jun 2027 (department dates may move it) | 191 |

## 2. Phases at a glance

| Phase | Window | Tag | Status | Tasks done |
|---|---|---|---|---|
| 0 Setup & foundations | to 7 Dec 2026 | `v0.0-foundation` | ✅ closed 1 Dec 2026 (#31) | 9 / 9 |
| 1 Lab networks & proof | to 31 Jan 2027 | `v0.1-labs` | ✅ closed 5 Dec 2026 | 9 / 9 |
| 2 Core engine M1–M3 | 1 Feb – 10 Mar 2027 | `v0.3-engine` | ✅ closed 13 Dec 2026 (#95), tag confirmed 21 Dec 2026 | 14 / 14 |
| 3 Product & pilot | 1 – 31 Mar 2027 | `v0.5-pilot` | 🔄 in progress (plan approved 21 Dec 2026, #103) | 5 / 13 |
| 4 150 cases & ML | 15 Mar – 30 Apr 2027 | `v0.9-dataset` | ⏳ not started | 0 |
| 5 Evaluation & hardening | 1 May – 15 Jun 2027 | `v1.0` | ⏳ not started | 0 |
| 6 Report & defence | 15 – 30 Jun 2027 | `v1.0.x` | ⏳ not started | 0 |

Status key: ✅ done · 🔄 in progress · 🔍 in review (PR open) · ⛔ blocked · ⏳ not started.

## 3. Phase 0: Setup & foundations ✅ closed

| # | Task | Owner | Status | PR |
|---|---|---|---|---|
| 1 | Repository scaffold (uv, ruff, mypy, pytest, nox) | Huzaifa | ✅ | #8 |
| 2 | ADRs 0000–0003 and threat model | Huzaifa | ✅ | #3 |
| 3 | Pre-commit hooks and contributing guide | Huzaifa | ✅ | #9 |
| 4 | CI, repository files, minimal web app | Huzaifa | ✅ | #12 |
| 5 | AI-use log and supervisor question | Huzaifa | ✅ | #2, #21 |
| 6 | Data formats, schemas and loaders (4 approvals) | Huzaifa | ✅ | #18 |
| 7 | Local Batfish pinned, smoke test | Hasan | ✅ | #10 |
| 8 | Draft T1 configs and inventory | Owais | ✅ | #23 |
| 9 | ML rubric and feature drafts | Jahanzaib | ✅ | #4 |
| – | Team agents and plan; approvals and learning files; study guides; ADRs 0006–0009; Prompt 8 packs; guardrails; phase close | Huzaifa + all | ✅ | #1, #16, #19–#22, #24–#28, #30–#32 |

## 4. Phase 1: Lab networks & proof ✅

| # | Task | Owner | Status | PR / branch | Merged |
|---|---|---|---|---|---|
| 1 | T1 rules and T2 network | Owais | ✅ | #36 | 2 Dec 2026 |
| 2 | T3 network | Owais | ✅ | #37 | 2 Dec 2026 |
| 3 | Batfish experiments (candidate hunt) | Hasan | ✅ | #42 | 2 Dec 2026 |
| 4 | Baseline rule check (T1–T3, R1–R6) | Hasan | ✅ | #53 | 4 Dec 2026 |
| 5 | Demo cases 1–5 (expected verdicts confirmed by a member) | Owais builds, Hasan runs | ✅ verdicts confirmed by Huzaifa for the team | #57 | 4 Dec 2026 |
| 6 | Evidence tool and demo evidence | Hasan | ✅ | #61 | 5 Dec 2026 |
| 7 | Rubric examples and training dry run | Jahanzaib | ✅ | #39 | 4 Dec 2026 |
| 8 | Report-page mock-up and supervisor pack | Huzaifa | ✅ | #38 | 2 Dec 2026 |
| 9 | Supply-chain checks (Trivy, SBOMs, Scorecard) | Huzaifa | ✅ | #35 | 4 Dec 2026 |

**Phase 1 exit criteria**

| Criterion | Status |
|---|---|
| Every file of T1, T2, T3 PASSED | ✅ shown by the integration tests in #36, #37 (verified by the coordinator) |
| `layer3Edges` equals each inventory | ✅ same tests |
| Baseline check: all six rules hold in every network | ✅ #53 (re-run by the coordinator: "baseline: OK, all rules hold in T1, T2, T3") |
| Demo cases 1, 2, 5 real saved outputs; 3, 4 recorded as they behaved | ✅ task 5 (#57), task 6 (#61); page `docs/supervisor/phase-1-evidence.md` |
| 🔔 Supervisor has seen the evidence (recorded by the lead) | ✅ reported by the lead 5 Dec 2026: "good keep it up" (`docs/supervisor/phase-1-evidence.md`) |
| Prompt 8 pack for every merged PR | ✅ every task and ADR PR has a pack (#34–#39, #42–#44, #47, #48, #50–#53, #56, #57, #61, #62); the bookkeeping PRs #45, #46, #54, #55, #59, #63 have none, as at the Phase 0 close |
| `nox -s verify` + `nox -s integration` green; CI green on main | ✅ at `8fec3aa`: 916 + 59 passed, CI success |
| CHANGELOG, progress, tag `v0.1-labs` proposed and confirmed | ✅ confirmed by the user 5 Dec 2026 |

## 4a. Phase 2: Core engine ✅

| # | Task | Owner | Status | PR / branch | Merged |
|---|---|---|---|---|---|
| 1 | Config blocks and line mapping | Owais | ✅ | #69 | 8 Dec 2026 |
| 2 | Inventory loader and dependency sets | Owais | ✅ | #68 | 8 Dec 2026 |
| 3 | Secret masking in M1 (`changetwin/masking.py`) | Owais | ✅ | #66 | 8 Dec 2026 |
| 4 | Batfish client and experiments 8–10 | Hasan | ✅ | #75 | 8 Dec 2026 |
| 5 | Result format changes (four-member review) | Huzaifa | ✅ approval relayed by the lead | #71 | 8 Dec 2026 |
| 6 | ML features and rule-based baseline | Jahanzaib | ✅ | #70 | 8 Dec 2026 |
| 7 | API and web app on mock data | Huzaifa | ✅ | #72 | 8 Dec 2026 |
| 8 | Coverage gate C1–C4, dependency coverage | Hasan | ✅ | #77 | 10 Dec 2026 |
| 9 | Verdicts, workflows, rollback | Hasan | ✅ | #82 | 10 Dec 2026 |
| 10 | Root cause, verified fix, impact | Hasan | ✅ (live ADR 0006 integration checks pending) | #85 | 10 Dec 2026 |
| 11 | ACL lint (advisory) | Owais | ✅ | #79 | 10 Dec 2026 |
| 12 | `change_type` from the diff (issue #5) | Owais | ✅ | #78 | 10 Dec 2026 |
| 13 | Pipeline, CLI, evidence hash chain | Hasan | ✅ | #87 | 13 Dec 2026 |
| 14 | Golden regression for the demo cases | Huzaifa | ✅ golden reason approved by the lead | #89 | 13 Dec 2026 |

## 5. Work in flight (outside the task list)

| Item | Owner | Status | Where |
|---|---|---|---|
| CI integration job (cloud) + root-cause live checks | Huzaifa, Hasan | ✅ 13 Dec 2026 | #91, #93 |
| Batfish image `test-2026.12.20.3993` (CI image-scan: new HIGH CVEs; evidence regenerated in CI; 5 scoped pebble Go stdlib exceptions until 2027-01-31, approved by the lead; golden `batfish_image` only) | Hasan, coordinator | ✅ 21 Dec 2026 | #104 |
| Batfish image `test-2026.12.08.3965` (CI image-scan: 9 new HIGH CVEs in the old pin after the 9 Dec Trivy DB update; no new ignore entry) | Hasan | ✅ 10 Dec 2026 | #83 |
| Records of merged PRs + agent workspace rules | Huzaifa | ✅ 4 Dec 2026 | #43 |
| Quality upgrades plan (ADR 0012) | Huzaifa | ✅ 4 Dec 2026 | #44 |
| This tracker | Huzaifa | ✅ 4 Dec 2026 | #45 |
| Records for #39, #43, #44, #45 | Huzaifa | ✅ 4 Dec 2026 | #46 |
| Unique Batfish network name per run | Hasan | ✅ 4 Dec 2026 | #47 (closes #41) |
| Network tests on per-run names | Owais | ✅ 4 Dec 2026 | #50 (closes #49) |
| Batfish test-build image (clears the Trivy gate) | Hasan | ✅ 4 Dec 2026 | #48 (closes #40) |
| Flaky axe test (5 s timeout under load, seen 3 Dec) | Huzaifa | ✅ 4 Dec 2026 | #51 |
| ADR 0009 base value and consistency wording | Huzaifa | ✅ 4 Dec 2026 | #52 (closes #29) |
| Records for #46–#53 | Huzaifa | ✅ 4 Dec 2026 | #54 |
| Records for #52, #54, #56 and the team approvals | Huzaifa | ✅ 4 Dec 2026 | #55 |
| Records for #35, #55, #57 | Huzaifa | ✅ 5 Dec 2026 | #59 |
| `ml/experiments/` in `ml/README.md`; ADR 0009 study notes resolved | Jahanzaib | ✅ 4 Dec 2026 | #56 |
| Industry upgrades plan (ADR 0013, items 1–11), `docs/compliance_mapping.md`, draft practitioner study | Huzaifa | ✅ | #62 |

## 6. Open issues

| Issue | What | Owner | Planned in |
|---|---|---|---|
| #5 | Derive `change_type` from the diff for uploads; reject uploads touching neither ACL nor routing (decided 3 Dec) | Owais | Phase 2 |
| #58 | Reserve the five demo case ids so Phase 4 generated cases cannot reuse them | Hasan (generator) | Phase 4 |

Closed: #6, #7 (Phase 0); #11 (#39), #41 (#47), #49 (#50), #40 (#48), #29 (#52), all 4 Dec 2026.

Held on purpose: Dependabot #13 (TypeScript 7) and #17 (ESLint major), held by ADR 0005; revisit in Phase 2.

## 7. Human gates (people only)

| Gate | Who | Status |
|---|---|---|
| Review of PR #3 (ADRs, threat model) | Hasan | ⏳ carried from Phase 0 |
| Review of PR #4 (rubric drafts) | Owais | ⏳ carried from Phase 0 |
| Review of #42 conclusions (gate warning mapping, Cisco references, `reflect` blind spot) | Hasan | ✅ team approval reported by the lead, 4 Dec 2026 |
| Review of #39 rubric examples | labellers (Jahanzaib, Owais), decider Huzaifa | ✅ team approval reported by the lead, 4 Dec 2026 |
| Learning-file rows for every Prompt 8 pack (`docs/learning/*.md`, currently 0 rows each) | each member | ⏳ before the viva / Phase close |
| Demo-case expected verdicts confirmed (`expected_confirmed_by`) | a member | ✅ see below |
| Supervisor sees Phase 1 evidence; meeting recorded in `docs/supervisor/phase-1-evidence.md` | Huzaifa | ✅ reported by the lead 5 Dec 2026 |
| `.trivyignore` entry for setuptools CVE-2025-47273 | Huzaifa | ✅ approved by the lead 4 Dec 2026 (#35) |
| Demo-case expected verdicts (task 5) | a member | ✅ confirmed by Huzaifa for the team, 4 Dec 2026 (`cases/demo/LOG.md`) |
| Review of #57 code | Owais | ⏳ |
| Four-member review of the Phase 2 result format (#71), `docs/approvals/phase-2-formats.md` | all four, recorded by the lead | ✅ relayed by the lead ("we all are okay"), recorded by the coordinator on his instruction, 8 Dec 2026 |
| Review of #52 (ADR 0009 amendment) and `ml/experiments/` placement | Huzaifa, Jahanzaib | ✅ 4 Dec 2026 |
| Review of #47, #48, #53 | Hasan | ✅ team approval reported by the lead, 4 Dec 2026 |
| Review of #50 | Owais | ✅ team approval reported by the lead, 4 Dec 2026 |
| Severity labels (90) | Jahanzaib (A), Owais (B), Huzaifa (decider) | ⏳ Phase 4 |
| Review of the ADR 0013 PR (industry upgrades) | team, lead | ✅ merged #62, 5 Dec 2026 |
| ISO/IEC 27001:2022 Annex A 8.20, 8.22, 8.32 confirmed against the official text (`docs/compliance_mapping.md`, unverified) | a member with access to the standard | ⏳ before Phase 3 display |
| Supervisor asked whether the practitioner study needs an ethics review; answer recorded by the lead (ADR 0013, open question 4) | Huzaifa | ⏳ before Phase 4 recruiting |
| Practitioner-study responses (filled by participants, transcribed by members) | participants, Jahanzaib, Huzaifa | ⏳ Phase 5 |

## 8. Decisions log

| Date | Decision | By | Record |
|---|---|---|---|
| 30 Nov 2026 | Phase 0 plan approved | lead | #1 |
| 1 Dec 2026 | Enhancements ADRs 0006–0009 approved | lead | #24 |
| 1 Dec 2026 | Phase 1 plan approved; supply-chain task 9 added (ADR 0010) | lead | #33, #35 |
| 1 Dec 2026 | T4 evaluation-only stress network | lead | ADR 0011, #34 |
| 2 Dec 2026 | Trivy gate: try the Batfish test build, not a mass ignore list | lead | issue #40 |
| 2 Dec 2026 | Fix every issue as it appears; never carry it forward | lead | this tracker |
| 2 Dec 2026 | Quality upgrades 1–5 within approved scope, recorded in ADR 0012 (ADR 0005 is ESLint) | lead | #44 |
| 2 Dec 2026 | No force-push anywhere (repository rule); branches are updated by merging main | repo rule | #43 |
| 3 Dec 2026 | Uploads touching neither ACL nor routing are rejected | lead | issue #5 |
| 3 Dec 2026 | Ablation: full gate, −C1, −C2, −C3, −C4 (= `any_warning`), no gate (= `batfish_only`); false PASS, unnecessary UNKNOWN and McNemar per variant | coordinator, delegated by the lead | ADR 0012 (#44) |
| 4 Dec 2026 | An upload changing both ACL and routing blocks is `MIXED` (already ADR 0004; corrected in #44 where it was listed as open) | ADR 0004 | #44 |
| 3 Dec 2026 | Master tracker kept in `docs/TRACKER.md`, updated with every change | lead | #45 |
| 3 Dec 2026 | Merge #39 after the errors move (CLAUDE.md: exceptions in `changetwin/errors.py`) | lead | #39 |
| 4 Dec 2026 | Merge the records PRs #43, #44, #45 | lead | this file |
| 4 Dec 2026 | Swap the shared Batfish to the test build (agent's `docker stop` was blocked) | lead | #48 |
| 4 Dec 2026 | All members approve the pending reviews (#39 rubric, #42, #47, #48, #50, #52, #53); not covering demo-case verdicts or the #35 exception, which come later | lead | this file |
| 4 Dec 2026 | Demo-case expected verdicts confirmed ("we all have seen and confirm all are ok"); coordinator reviewed each independently | lead | `cases/demo/LOG.md`, #57 |
| 4 Dec 2026 | Approve the setuptools Trivy exception (purl-scoped, expires 31 Jan 2027) | lead | #35 |
| 4 Dec 2026 | Run independent agents in parallel ("don't wait for memory"); only Batfish-dependent steps wait for the swap | lead | this file |
| 5 Dec 2026 | Industry upgrades 1–11 (change record, compliance mapping, JUnit/SARIF, rollback, practitioner study, evidence hash chain, rollout order, dependency coverage, ACL lint, plain-English summary, trend dashboard), within approved scope; the lead reported the supervisor's agreement (relayed, not recorded from the supervisor directly) | lead | ADR 0013 |
| 5 Dec 2026 | Supervisor saw the Phase 1 evidence ("good keep it up"); close Phase 1 and tag `v0.1-labs`; start the Phase 2 plan | lead | `docs/supervisor/phase-1-evidence.md`, `docs/phases/PHASE-1.md` |
| 5 Dec 2026 | Phase 2 plan approved; masking moves to `changetwin/secrets.py`; CLI exit codes 0/1/2/3 defined in Phase 2; draft workflow verdicts for the demo cases confirmed by the lead for the team | lead | `docs/phases/PHASE-2.md`, #65 |
| 8 Dec 2026 | Masking module named `changetwin/masking.py`, not `secrets.py`: the `.gitignore` and secret-file guards block `secrets.*` and are kept | coordinator | #66 |
| 8 Dec 2026 | Four-member approval of the Phase 2 result format conveyed by the lead; coordinator authorised to record it | lead | `docs/approvals/phase-2-formats.md`, #71 |
| 8 Dec 2026 | Every line and feature from now on is checked against an explicit threat checklist (OWASP Top 10 and API Top 10, injection/XSS, zip slip, ReDoS, size/time/rate limits, untrusted config and Batfish text); finish quickly to a production-ready standard | lead | this file |
| 8 Dec 2026 | Dependabot #73 (Batfish image back to `54cb0ed`) not merged: the pinned test build `a399e6d` is required by ADR 0010 and #48 | coordinator | #73 |
| 21 Dec 2026 | Phase 3 plan approved with D1–D4 as proposed (pilot mix, background-job API, cloud clean-machine test, plain SVG topology) | lead | `docs/phases/PHASE-3.md`, #103 |
| 21 Dec 2026 | Batfish pin `test-2026.12.20.3993`; accept the 5 pebble Go stdlib findings as scoped exceptions expiring 2027-01-31; regenerate the demo evidence in GitHub Actions; golden reason approved | lead | #104, ADR 0010 |
| 21 Dec 2026 | Phase 2 closed: tag `v0.3-engine` on `bf52256` confirmed; start Phase 3 planning; a short plain-English progress update for the supervisor | lead | `docs/phases/PHASE-2.md`, `docs/updates/2026-12-advisor-update-phase-2.md` |

## 9. Added scope (all within the approved proposal)

| Addition | Phases | Record |
|---|---|---|
| Root cause + verified fix for FAILs | 2, 3, 5, 6 | ADR 0006 |
| Differential impact report | 2, 3, 5 | ADR 0007 |
| Coverage-gate value evaluation (3 workflows, McNemar) | 2, 4, 5, 6 | ADR 0008 |
| Path view and explained ranking | 2, 3, 4 | ADR 0009 |
| Supply-chain checks | 1 | ADR 0010 |
| T4 stress network (evaluation only) | 4, 5 | ADR 0011 |
| Quality upgrades: ablation, root-cause line, fix hint for UNKNOWN, benchmark + command catalogue, timing + exit codes | 2–5 | ADR 0012 (#44) |
| Industry upgrades: change record, compliance mapping, JUnit/SARIF, rollback, practitioner study, evidence hash chain, rollout order, dependency coverage, ACL lint, impact summary, trend dashboard | 1–5 | ADR 0013 |

## 10. Later phases: what remains

- **Phase 2 (core engine):** `ios_blocks`, `inventory`, `dependency`, `secrets` (Owais) · `batfish_client`, `verdict`, `gate`, `pipeline`, `cli` (Hasan) · `features`, `ml/baseline` (Jahanzaib) · FastAPI + React on mock data (Huzaifa) · golden regression for 5 demo cases · ADR 0006–0009 tasks · issue #5 code.
- **Phase 3 (product & pilot):** 20 pilot cases + LOG (Hasan, Owais) · API wired, uploads with limits, Dockerfiles, nginx, compose (Huzaifa) · `run_eval.py` dry run (Jahanzaib) · report sections, topology view.
- **Phase 4 (150 cases & ML):** mutations, generator, validator, `run_all` (Owais, Hasan) · hand labelling, kappa, training with held-out folds, model hash (Jahanzaib) · priority in the app (Huzaifa) · T4.
- **Phase 5 (evaluation & hardening):** frozen-engine rerun, `summary.csv`, charts, error analysis, gate value, ablation · user manual, release checklist · `v1.0`.
- **Phase 6 (report & defence):** report, poster, slides, demo video, handover, two rehearsals, supervisor sign-off.

## 11. Risks being watched

| Risk | Mitigation | Status |
|---|---|---|
| Batfish image carries fixable HIGH/CRITICAL CVEs | test build (#48); return to the next official release | ✅ one approved exception (setuptools, #35, expires 31 Jan 2027) |
| Parallel runs collide on one Batfish | unique network names (#47, #50) | ✅ |
| Agents clashing on shared scratch files or the git stash | workspace rules in every agent file (#43) | 🔍 |
| Flaky axe test under machine load | measured per-test timeout, no weakened assertion | ✅ #51 |
| Low memory when several nox runs overlap | one heavy run at a time | ✅ in practice |
| Drive or usage-limit interruptions | worktree state checked on resume; agents relaunched with exact state | ✅ in practice |
| Phase 1 tag name differs between `PHASES.md` (`v0.1-evidence`) and `PHASE-1.md` (`v0.1-labs`) | aligned to `v0.1-labs` | ✅ #44 |
