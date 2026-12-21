# AI-use log

The ChangeTwin team uses an AI coding tool (Claude Code) to help with parts of the project. We will disclose
this assistance in the final report, and this log is the record that the disclosure is drawn from.

How the log works:

- There is one line for each merged pull request that an AI agent helped to produce.
- The coordinator session adds the line after the pull request is merged. Agents do not add rows themselves.
- "Agent" is the team agent that did the work (for example `huzaifa-m5`).
- "What was generated" says briefly what the AI produced: code, tests, documentation or configuration.
- "Human reviewer" is the team member who reviewed and approved the pull request.

Whether, and how, the supervisor allows AI tools in the FYDP is tracked in
[`supervisor_questions.md`](supervisor_questions.md).

| Date | PR | Agent | What was generated | Human reviewer |
|---|---|---|---|---|
| 2026-11-30 | #1 | huzaifa-m5 | Commit of the four team agent definitions and the approved Phase 0 plan (docs edited by the coordinator session) | Huzaifa |
| 2026-11-30 | #2 | huzaifa-m5 | `docs/ai_usage.md` and `docs/supervisor_questions.md` (documentation; answer fields left blank) | Huzaifa |
| 2026-11-30 | #3 | huzaifa-m5 | ADRs 0000–0003 and `docs/threat_model.md` (documentation) | Huzaifa (Hasan's review, named in the plan, still pending) |
| 2026-11-30 | #4 | jahanzaib-m4 | `ml/rubric.md` and `ml/features.md` drafts (documentation; no labels) | Huzaifa (Owais's review, named in the plan, still pending) |
| 2026-11-30 | #8 | huzaifa-m5 | Repository scaffold: pyproject, uv.lock, noxfile, changetwin package stubs, golden checker with tests, folder READMEs, CHANGELOG | Huzaifa |
| 2026-11-30 | #9 | huzaifa-m5 | Pinned pre-commit hooks (ruff, mypy, gitleaks, secret-file blocklist, hygiene hooks), CONTRIBUTING.md, .gitignore patterns | Huzaifa |
| 2026-11-30 | #10 | hasan-m2-m3 | Hardened, digest-pinned Batfish compose, `tools/batfish_smoke.py` with unit and integration tests, `docs/batfish_notes.md` (incl. trace_length definition, #6), pybatfish integration group | Huzaifa (Hasan's review, named in the plan, still pending) |
| 2026-11-30 | #12 | huzaifa-m5 | CI workflow (SHA-pinned actions, verified gitleaks), Dependabot, CODEOWNERS, PR/issue templates, SECURITY.md, minimal web app with tests, Hypothesis profiles, threat-model control C44 | Huzaifa |
| 2026-12-01 | #16 | huzaifa-m5 | Offline approval table and learning files (all blank), knowledge-check gate in PHASES.md and CLAUDE.md, PR template line, ADR 0005 (ESLint 9), Dependabot eslint-major group | Huzaifa |
| 2026-12-01 | #18 | huzaifa-m5 | `changetwin/schema.py` (Inventory, RulesFile, CaseSpec, Result), safe loaders, JSON Schemas and examples, export tool, schema/contract/architecture tests, ADR 0004 (#7, #5) | All four members (offline, see docs/approvals/phase-0-formats.md) |
| 2026-12-01 | #19 | jahanzaib-m4 | `docs/study/jahanzaib.md` study guide (no case labels) | Huzaifa |
| 2026-12-01 | #20 | owais-m1 | `docs/study/owais.md` study guide | Huzaifa |
| 2026-12-01 | #21 | huzaifa-m5 | Supervisor answer recorded verbatim, `docs/study/README.md`, `docs/study/huzaifa.md` | Huzaifa |
| 2026-12-01 | #22 | hasan-m2-m3 | `docs/study/hasan.md` study guide | Huzaifa |
| 2026-12-01 | #23 | owais-m1 | T1 draft: five static-routed Cisco IOS configs, inventory.json, README, 32 unit and 4 integration tests (all files PASSED in Batfish) | Huzaifa |
| 2026-12-01 | #24 | huzaifa-m5 | ADRs 0006–0009 (four approved enhancements, ADR 0007 scope extension), PHASES.md tasks, CLAUDE.md scope line, threat-model controls C45–C51, `docs/study/enhancements.md` | Huzaifa |
| 2026-12-01 | #25 | jahanzaib-m4 | Prompt 8 packs for #4 and #19; enhancements section in `docs/study/jahanzaib.md` (no case labels) | Huzaifa |
| 2026-12-01 | #26 | hasan-m2-m3 | Prompt 8 packs for #10 and #22; enhancements section in `docs/study/hasan.md` | Huzaifa |
| 2026-12-01 | #27 | owais-m1 | Prompt 8 packs for #20 and #23; enhancements section in `docs/study/owais.md` | Huzaifa |
| 2026-12-01 | #28 | none (written by Huzaifa) | `.claude/settings.json` guardrails; coordinator opened the PR and checked the SHA-256 | Huzaifa |
| 2026-12-01 | #30 | huzaifa-m5 | Prompt 8 packs for Huzaifa's PRs, pack README and template, knowledge-check gate change in PHASES.md and CLAUDE.md | Huzaifa |
| 2026-12-01 | #31 | coordinator | Phase 0 close: verification evidence in `docs/phases/PHASE-0.md`, `CHANGELOG.md`, `docs/progress.md`, AI-use rows | Huzaifa |
| 2026-12-01 | #32 | huzaifa-m5 | Prompt 8 pack for #28, pack README row, learning-file header update (no learning rows written), `PROMPTS.md` and study-guide notes | Huzaifa |
| 2026-12-01 | #33 | coordinator | Phase 1 plan `docs/phases/PHASE-1.md` (approved by the user, task 9 added on approval) and `docs/progress.md` | Huzaifa |
| 2026-12-01 | #34 | huzaifa-m5 | ADR 0011 (T4 evaluation-only stress network, planned work), PHASES.md T4 tasks, CLAUDE.md scope line, `docs/study/enhancements.md` section, Prompt 8 pack | Huzaifa |
| 2026-12-02 | #36 | owais-m1 | T1 `rules.yaml` and the T2 network: seven Cisco IOS configs, inventory.json, rules.yaml, README, unit and integration tests, Prompt 8 pack | Huzaifa |
| 2026-12-02 | #37 | owais-m1 | T3 network: eight Cisco IOS configs, inventory.json, rules.yaml, README, unit and integration tests, Prompt 8 pack | Huzaifa |
| 2026-12-02 | #38 | huzaifa-m5 | Report-page mock-up in `web/` with Vitest, RTL and axe tests; supervisor evidence template (meeting record blank), slide outline, video storyboard, AI-use rows for #31 and #32, Prompt 8 pack | Huzaifa |
| 2026-12-02 | #42 | hasan-m2-m3 | Batfish experiments 1 to 7: scripts in `tools/experiments/`, fixtures, unit and integration tests, results and conclusions in `docs/batfish_notes.md`, Prompt 8 pack | Huzaifa |
| 2026-12-04 | #39 | jahanzaib-m4 | `ml/train.py` dry run on seeded synthetic rows (leave-one-topology-out, macro-F1, baseline, SHA-256 model hash), `ml/rows.py`, `ml/synthetic.py`, rubric worked examples without levels, `ml/features.md` (closes #11), training errors in `changetwin/errors.py`, tests, Prompt 8 pack; merge of main by the coordinator | Huzaifa |
| 2026-12-04 | #43 | huzaifa-m5 | AI-use rows and task ticks for merged PRs, CHANGELOG and progress, shared workspace rules in every agent file and `CONTRIBUTING.md`, Prompt 8 pack | Huzaifa |
| 2026-12-04 | #44 | huzaifa-m5 | ADR 0012 quality upgrades (planned work), `docs/PHASES.md` section and exit gates, `docs/PROJECT_SPEC.md` `root_cause`/`fix_hint` and the issue #5 upload rule, Phase 1 tag aligned to `v0.1-labs`, Prompt 8 pack; two wording corrections by the coordinator | Huzaifa |
| 2026-12-04 | #45 | coordinator | Master project tracker `docs/TRACKER.md` | Huzaifa |
| 2026-12-04 | #46 | coordinator | Records for #39, #43, #44 and #45 and the tracker update | Huzaifa |
| 2026-12-04 | #47 | hasan-m2-m3 | Per-run Batfish network names deleted afterwards (`tools/batfish_smoke.py`, `tools/experiments/common.py`), concurrency integration test, notes section, Prompt 8 pack (closes #41) | Huzaifa (Hasan to review) |
| 2026-12-04 | #48 | hasan-m2-m3 | Batfish pinned to test build `test-2026.12.02.3951` for the Trivy gate; seven experiments re-run on it (same answers), notes section, Prompt 8 pack (closes #40); integration run by the coordinator | Huzaifa (Hasan to review) |
| 2026-12-04 | #50 | owais-m1 | T1/T2/T3 network integration fixtures moved to per-run Batfish networks, Prompt 8 pack (closes #49) | Huzaifa (Owais to review) |
| 2026-12-04 | #51 | huzaifa-m5 | Measured 30 s timeout for the four axe tests, guard test, Prompt 8 pack; assertions unchanged | Huzaifa |
| 2026-12-04 | #53 | hasan-m2-m3 | `tools/baseline_check.py` (all six rules hold in T1, T2, T3), unit, negative, security and integration tests, notes section, Prompt 8 pack | Huzaifa (Hasan to review) |
| 2026-12-04 | #52 | huzaifa-m5 | ADR 0009 amendment (base value = mean of the trees' root shares; split-order inconsistency with citation), base-value experiment `ml/experiments/base_value.py` with tests, study-guide corrections, Prompt 8 pack (closes #29) | Huzaifa (team approval reported by the lead, 4 Dec 2026) |
| 2026-12-04 | #54 | coordinator | Records for #46 to #53 and the tracker update | Huzaifa |
| 2026-12-04 | #56 | jahanzaib-m4 | `ml/experiments/` listed in `ml/README.md`; ADR 0009 study notes marked resolved by #52; Prompt 8 pack | Jahanzaib |
| 2026-12-04 | #35 | huzaifa-m5 | Trivy image gate, CycloneDX SBOMs, OpenSSF Scorecard (ADR 0010, threat model C40/C52/C53); `.trivyignore.yaml` with one purl-scoped, expiring exception (setuptools CVE-2025-47273) verified in the image; tests; Prompt 8 pack. Coordinator recorded the lead's approval of the exception | Huzaifa |
| 2026-12-04 | #55 | coordinator | Records for #52, #54, #56 and the team's review approvals | Huzaifa |
| 2026-12-04 | #57 | owais-m1 | Demo cases 1–5 (`cases/demo/`), READMEs, `LOG.md`, unit and integration tests, Prompt 8 pack; expected verdicts drafted before any run (c0a3db2) and confirmed by the lead for the team; coordinator reviewed each verdict independently | Huzaifa (lead confirmed verdicts; Owais to review code) |
| 2026-12-05 | #59 | coordinator | Records for #35, #55, #57; tasks 5 and 9 ticked | Huzaifa |
| 2026-12-05 | #61 | hasan-m2-m3 | `tools/evidence.py`, unit tests (81, Hypothesis masking) and integration test, demo evidence cases 1–5 from real Batfish runs, batfish_notes section, Prompt 8 pack; coordinator re-ran verify, integration test and read each saved summary | Huzaifa (Hasan to review code) |
| 2026-12-05 | #62 | huzaifa-m5 | ADR 0013 industry upgrades 1–11, compliance mapping (IDs checked against official sources, ISO marked unverified), draft practitioner study, PHASES/TRACKER/threat-model updates, Prompt 8 pack; coordinator re-ran verify | Huzaifa |
| 2026-12-05 | #63 | coordinator | Phase 1 supervisor evidence page (lead's summary of the condition, real saved outputs) and records for #59, #61, #62 | Huzaifa |
| 2026-12-05 | #64 | coordinator | Phase 1 close: verification evidence, CHANGELOG, progress, supervisor comment as relayed by the lead; tag `v0.1-labs` confirmed by the user | Huzaifa |
| 2026-12-05 | #65 | coordinator | Phase 2 plan (14 tasks, three rounds) with the lead's three decisions | Huzaifa |
| 2026-12-08 | #66 | owais-m1 | `changetwin/masking.py` (named so the secret-file guards stay intact), tests, architecture test, Prompt 8 pack; coordinator re-ran checks | Huzaifa (Owais to review) |
| 2026-12-08 | #69 | owais-m1 | `changetwin/ios_blocks.py` (blocks, line mapping, diffs, patched copies), `ConfigTextError`/`PatchError`, unit, Hypothesis and regression tests, Prompt 8 pack; coordinator resolved README merge conflicts and re-ran checks (286 passed) | Huzaifa (Owais to review) |
| 2026-12-08 | #68 | owais-m1 | `changetwin/inventory.py`, `changetwin/dependency.py` (networkx), tests, Prompt 8 pack; coordinator re-ran checks (217 passed) and pip-audit | Huzaifa (Owais to review) |
| 2026-12-08 | #72 | huzaifa-m5 | Read-only FastAPI app and web app on mock data, security tests and rate limits, Prompt 8 pack; coordinator merged main, rebuilt `uv.lock` with `uv lock`, re-ran checks (api coverage 99%, pip-audit, bandit) | Huzaifa |
| 2026-12-08 | #70 | jahanzaib-m4 | `changetwin/features.py`, `ml/baseline.py`, `ml/metrics.py` (moved from `ml/train.py`), tests, Prompt 8 pack; no labels created; coordinator re-ran checks (167 passed) | Huzaifa (Jahanzaib to review) |
| 2026-12-08 | #75 | hasan-m2-m3 | `changetwin/batfish_client.py`, Batfish errors, experiments 8–10 with fixtures and notes, unit and integration tests, Prompt 8 pack; coordinator re-ran checks (205 passed, 100% coverage) and the client integration test on live Batfish (14 passed) | Huzaifa (Hasan to review) |
| 2026-12-08 | #71 | huzaifa-m5 | Phase 2 result format (root_cause, dependency_coverage, rollback, unintended_impact, lint), JSON Schema and examples, web types, tests, Prompt 8 pack; fixture fix by jahanzaib-m4; coordinator refreshed the API mock and recorded the lead's relayed four-member approval | All four members (relayed by the lead, 8 Dec 2026) |
| 2026-12-10 | #83 | hasan-m2-m3 | Batfish image `test-2026.12.08.3965` pin (fixes 9 new HIGH CVEs in the CI image-scan), regenerated demo evidence from a live run (answers unchanged; only `instanceName` and manifest metadata differ), notes, ADR 0010 paragraph, Prompt 8 pack; coordinator checked CI (9/9 green) and the evidence diff | Huzaifa (Hasan to review) |
| 2026-12-10 | #77 | hasan-m2-m3 | `changetwin/gate.py` (C1–C4, dependency coverage, `reason_text`), `GateError`, Hypothesis tests, Prompt 8 pack; coordinator re-ran checks (221 passed, gate.py 100%) and merged main | Huzaifa (Hasan to review) |
| 2026-12-10 | #78 | owais-m1 | `changetwin/change_type.py` (allowlist, fail closed), `OutOfScopeChangeError`, tests, Prompt 8 pack (closes #5); coordinator resolved merge conflicts keeping both sides, re-ran checks (314 passed) | Huzaifa (Owais to review) |
| 2026-12-10 | #79 | owais-m1 | `changetwin/acl_lint.py` (advisory lint, `LintError`), tests, Prompt 8 pack; coordinator resolved merge conflicts keeping both sides, re-ran checks (455 passed) | Huzaifa (Owais to review) |
| 2026-12-10 | #82 | hasan-m2-m3 | `changetwin/verdict.py` (three workflows, rollback check), tests, Prompt 8 pack; coordinator merged main (kept main's gate.py), re-ran checks (222 passed, gate.py and verdict.py 100% branch) | Huzaifa (Hasan to review) |
| 2026-12-10 | #85 | hasan-m2-m3 | `changetwin/root_cause.py` (failing flow, paths, responsible line, advice-only fix checked by `FixVerifier`, unintended impact), `testFilters` edge in `batfish_client.py`, `RootCauseError`, tests, notes, Prompt 8 pack; agent run ended early on a network error, so the coordinator reviewed the diff itself (no shell/eval/network, fail-closed time limit) and re-ran checks (291 passed, root_cause.py and batfish_client.py 100% branch, bandit 0); live ADR 0006 integration checks not yet run (memory) | Huzaifa (Hasan to review) |
| 2026-12-13 | #87 | hasan-m2-m3 | `changetwin/pipeline.py`, `changetwin/cli.py` (path and id checks, out-of-scope refusal, no tracebacks to the user), `filterLineReachability` in the Batfish client, the evidence hash chain with `seal` and `verify` in `tools/evidence.py`, tests, Prompt 8 pack; agent run was stopped before its report, so the coordinator reviewed the diff itself (no shell/eval/network, `yaml.safe_load` only, symlinks refused, staged folder replace) and re-ran checks (499 passed; pipeline.py, cli.py, batfish_client.py 100% branch, tools/evidence.py 96%; bandit 0; demo verdicts match the PHASE-2 table) | Huzaifa (Hasan to review) |
| 2026-12-13 | #89 | huzaifa-m5 | `changetwin/golden.py` generator and check, `nox -s update-golden` and `regression`, the first golden files (`tests/golden/demo/`, 5 cases x 3 workflows, made only by `update-golden`), tests, Prompt 8 pack; coordinator read the verdict letters from all 15 files (match the confirmed table) and recorded the lead's approval of the reason and his R2–R6 confirmation for the team (13 Dec 2026) | Huzaifa (lead approval of the golden reason, 13 Dec 2026) |
| 2026-12-13 | #91 | huzaifa-m5 | `.github/workflows/integration.yml` (nox integration on the compose-pinned Batfish in GitHub Actions, digest check, fails on 0 tests or any skip), ADR 0010 addendum, Prompt 8 pack; coordinator checked the workflow (read-only token, no secrets, SHA-pinned actions, no event text in `run:`) and its runs (76 passed, 0 skipped) | Huzaifa |
| 2026-12-13 | #93 | hasan-m2-m3 | `tests/integration/test_root_cause_live.py` (ADR 0006 live checks), fixture `https_moved_up`, notes, Prompt 8 pack (closes #92); coordinator checked the CI integration log (80 passed, 0 skipped, 4 root-cause tests) and filed issue #94 for two code-reading notes | Huzaifa (Hasan to review) |
| 2026-12-21 | #104 | hasan-m2-m3, coordinator | Batfish pin `test-2026.12.20.3993`, `.github/workflows/evidence-regen.yml` (read-only, SHA-pinned; regenerates the demo evidence in GitHub Actions), demo evidence committed unchanged from the CI artifact, test constants, the chain-link evidence test, notes, Prompt 8 pack (agent); golden update and the 5 scoped pebble Trivy exceptions with ADR 0010 and threat_model C40 records (coordinator, on the lead's direct instruction, after the permission system blocked the agent). Squash title still says "draft: image-scan and golden pending"; at merge every CI job was green (image-scan, regression, tests, integration 80 passed) | Huzaifa (lead approved golden reason and exceptions), Hasan |
| 2026-12-21 | #105 | owais-m1 | `changetwin/hint_facts.py` (pure facts for C1/C2/C3 fix hints: device file, link ends, flagged line and block; path checks), tests incl. Hypothesis and architecture, README section, Prompt 8 pack; coordinator re-ran ruff, mypy, bandit and the tests (202 passed, 100% branch coverage) and read the path checks | Owais |
| 2026-12-21 | #106 | jahanzaib-m4 | `ml/run_eval.py` (evaluation dry run on saved results, labelled "dry run"; output outside the repo by default), verdict metrics in `ml/metrics.py`, tests, README, Prompt 8 pack; coordinator re-ran ruff, mypy, bandit and the ML tests (274 passed, `ml/` 100%). Open for Jahanzaib: confirm the rate denominators and target-rule-only scoring before Phase 4 | Jahanzaib |
