# Changelog

All notable changes to ChangeTwin are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Each phase closes with a tag (Phase 0:
`v0.0-foundation`); the release is `v1.0`.

## [Unreleased]

### Added
- Upload API wired to the pipeline (Phase 3 task 9, #122): `POST /api/uploads/{network}` takes an old/new zip
  pair checked against every upload rule (threat model C03 to C12) and refuses out-of-scope diffs with issue #5's
  message; the run happens in the background, one at a time, in a child process with a time limit (decision D2);
  `GET /api/runs/{run_id}` returns the result. The API image now includes pybatfish and the lab networks, and the
  compose CI job uploads demo case 1 against Batfish.

### Changed
- Batfish image pinned to test build `test-2026.12.20.3993` (`sha256:d4e9691b...`, #104): the old pin `0d0fa270...`
  (`test-2026.12.08.3965`) failed the Trivy gate on 7 fixable HIGH findings. The new build fixes the ubuntu
  finding (CVE-2026-150246); the five Go `stdlib` 1.27.3 findings in `usr/bin/pebble` are scoped, expiring
  exceptions (until 2027-01-31) approved by the lead on 21 Dec 2026 (ADR 0010). The demo evidence was regenerated
  on the new image in GitHub Actions (`evidence-regen.yml`) and committed unchanged; the hash chain gained its
  first link; the golden files changed only in `tool_versions.batfish_image` (approved by the lead).

## [v0.3-engine] - 2026-12-13 (tag confirmed and created 21 Dec 2026)

Phase 2 (Core engine). Verification evidence is in `docs/phases/PHASE-2.md`.

### Added
- Phase 2 round 1 (8 Dec 2026): `changetwin/masking.py` (#66), `changetwin/ios_blocks.py` (#69),
  `changetwin/inventory.py` and `changetwin/dependency.py` (#68), `changetwin/batfish_client.py` with
  experiments 8–10 (#75), the Phase 2 result format: root cause, dependency coverage, rollback, unintended
  impact and lint (#71), `changetwin/features.py` and `ml/baseline.py` (#70), and a read-only API and web app
  on mock data with security tests and rate limits (#72).
- Phase 2 round 2 (10 Dec 2026): the coverage gate C1–C4 with dependency coverage (`changetwin/gate.py`, #77),
  verdicts for the three workflows and the rollback check (`changetwin/verdict.py`, #82), the advisory ACL lint
  (`changetwin/acl_lint.py`, #79), and `change_type` from the block diff with out-of-scope uploads rejected
  (`changetwin/change_type.py`, #78, issue #5).
- Phase 2 task 10 (10 Dec 2026): root cause for every `changetwin` FAIL whose gate passed, with the failing flow,
  old and new paths, the responsible ACL line or static route, an advice-only fix checked on a patched copy within
  a time limit, and the unintended-impact list (`changetwin/root_cause.py`, `testFilters` in the Batfish client, #85).
- Phase 2 task 13 (13 Dec 2026): `changetwin/pipeline.py` and the `changetwin` CLI run one case under one or all three
  workflows and write one `result.json` each; `filterLineReachability` in the Batfish client; the evidence hash
  chain (`result_sha256`, `prev_manifest_sha256`) with `python -m tools.evidence verify <case>` (#87).
- Phase 2 task 14 (13 Dec 2026): the first golden files, 5 demo cases x 3 workflows in `tests/golden/demo/`, made by
  `nox -s update-golden` and checked by `nox -s regression` (#89; reason approved by the lead).
- CI job `Integration` runs `nox -s integration` on the compose-pinned Batfish in GitHub Actions (#91), and live
  root-cause checks for ADR 0006 (#93, issue #92).

### Changed
- Batfish image pinned to test build `test-2026.12.08.3965` (`sha256:0d0fa270...`, #83): the old pin
  `a399e6db...` failed the Trivy gate on 9 fixable HIGH findings (dbus, libc) after the 9 Dec Trivy DB update. Demo
  evidence regenerated from a live run; Batfish answers are unchanged. No new Trivy ignore entry.

## [v0.1-labs] - 2026-12-05

Phase 1 (Lab networks & proof) closed. Verification evidence is in `docs/phases/PHASE-1.md`; the supervisor
evidence page is `docs/supervisor/phase-1-evidence.md`.

### Added
- Phase 1 task 6 (#61): `tools/evidence.py` saves the raw Batfish answers of both snapshots, versions,
  the image digest and the SHA-256 of every input and output file; demo evidence for cases 1 to 5 in
  `evidence/demo/` (now tracked, issue #60); masking in evidence copies only (threat model C35).
- `docs/supervisor/phase-1-evidence.md` filled from saved output (networks, baseline, demo cases, known limits).
- ADR 0013, industry upgrades 1 to 11 (approved by the lead on 5 Dec 2026; the lead reported the supervisor's
  agreement, relayed, not recorded from the supervisor directly). Planned work inside the approved scope, nothing
  built yet: a change-record export for a change advisory board, a compliance mapping, JUnit XML and SARIF 2.1.0
  output, a rollback check, a practitioner study, a tamper-evident evidence hash chain with `verify`, a safe
  rollout order, dependency coverage per verdict, an advisory ACL lint, a plain-English impact summary and a local
  trend dashboard. The tasks and checks in `docs/PHASES.md` (Phases 1 to 5), tracker rows, and planned
  threat-model controls C54 to C60.
- `docs/compliance_mapping.md` (ADR 0013 item 2): R1 to R6 and the gate's evidence mapped to NIST SP 800-53
  Rev. 5, PCI DSS v4.0 and CIS Controls v8.1 controls as "supporting evidence", each ID marked verified with its
  official source; ISO/IEC 27001:2022 Annex A 8.20, 8.22 and 8.32 are marked unverified (the official text could
  not be read).
- `docs/evaluation/practitioner_study.md` (ADR 0013 item 5), a draft protocol, consent form and questionnaire
  (SUS, task times, "would this have caught it" ratings) for a Phase 5 study with 3 to 5 working engineers.
- ADR 0011, approved by the user on 1 Dec 2026 (planned work, nothing built yet): T4, a generated,
  evaluation-only stress network of about 10, 20 and 30 Cisco IOS routers, for the coverage gate's
  generalisation (ADR 0008 metrics, target ChangeTwin false PASS = 0) and per-stage time and memory. No labels
  and no ML on T4. The T4 tasks and checks in `docs/PHASES.md` (Phases 4 and 5), a "T4 stress network" section
  in `docs/study/enhancements.md`, and the Prompt 8 pack for this PR.
- Report-page mock-up in `web/` (Phase 1, task 8): renders the bundled example `result.json` (a byte-for-byte
  copy of `docs/schemas/examples/result.json`) after a runtime check against the ADR 0004 format. Every string
  is rendered as plain text; each verdict is shown as text plus an icon whose shape differs per verdict. Vitest,
  React Testing Library and axe tests, including PASS, FAIL, UNKNOWN and a `<script>` warning shown as text.
  Dev dependency `@testing-library/user-event` for the keyboard-order test.
- `docs/supervisor/phase-1-evidence.md` (a one-page template filled at the Phase 1 close; the meeting record is
  left blank for the lead), `docs/slides/phase-1-outline.md` and `docs/slides/backup-video-storyboard.md`.
- `docs/ai_usage.md` rows for #31 and #32, and the Prompt 8 pack for this PR (`docs/study/prompt8/PR-38.md`).
- T1 rules and lab network T2 (Phase 1, task 1, #36): `networks/T1/rules.yaml` (R1 to R6), and T2, seven Cisco
  IOS devices in OSPF area 0 with the edge router originating the ISP default and the GUEST_IN and PRINTER_IN
  ACLs inbound on floor1. `inventory.json`, `rules.yaml`, a README with the diagram and real Batfish output, unit
  tests and Batfish integration tests (every file PASSED, `layer3Edges` and OSPF sessions equal to the
  inventory, one traceroute per rule), and the Prompt 8 pack.
- Lab network T3 (Phase 1, task 2, #37): eight Cisco IOS devices, a head office and a branch each running their
  own OSPF, joined by one WAN /30 that carries only static routes, redistributed into OSPF on both WAN routers
  (wan-br also uses `default-information originate`, found necessary in a Batfish run). `inventory.json`,
  `rules.yaml`, a README with the diagram and the checks, unit tests and Batfish integration tests (every file
  PASSED, `layer3Edges` equal to the inventory), and the Prompt 8 pack.
- Phase 1 Batfish experiments 1 to 7 (`tools/experiments/`, `docs/batfish_notes.md`) (Phase 1, task 3, #42), with
  fixtures, unit and integration tests, and the Prompt 8 pack.
- "Shared workspace rules" in every team agent definition (`.claude/agents/`) and in `CONTRIBUTING.md`: unique
  log and scratch file names, WIP commits instead of `git stash`, `git merge origin/main` instead of rebase or
  force-push, and a unique Batfish network name per run.
- `docs/ai_usage.md` rows for #33, #34, #36, #37, #38 and #42, and the Prompt 8 pack for #43
  (`docs/study/prompt8/PR-43.md`).
- Severity rubric worked examples (no levels for any case) and a `ml/train.py` dry run on seeded synthetic rows:
  leave-one-topology-out folds, macro-F1 against the rule-based baseline, and the model's SHA-256 checked before
  `joblib.load` (Phase 1, task 7, #39). The training errors live in `changetwin/errors.py`; `ml/features.md`
  records the decisions from issues #5–#7 (closes #11).
- ADR 0012, quality upgrades within approved scope (planned work, nothing built yet, #44): an ablation of the
  coverage gate (full, −C1, −C2, −C3, −C4, no gate), a root-cause line for every FAIL, a fix hint for every
  UNKNOWN, the 150 cases as a documented benchmark with a catalogue of IOS commands Batfish flags, per-case timing
  and CLI exit codes. `docs/PHASES.md` and `docs/PROJECT_SPEC.md` updated, including the issue #5 upload rule.
- `docs/TRACKER.md`, the master project tracker (#45).
- `docs/ai_usage.md` rows for #39, #43, #44 and #45.
- Baseline rule check `tools/baseline_check.py`: all six rules hold in T1, T2 and T3 on the pinned Batfish
  (Phase 1, task 4, #53).
- `docs/ai_usage.md` rows for #46, #47, #48, #50, #51 and #53, and for #52, #54 and #56.

- Demo cases 1 to 5 (`cases/demo/`) built on T1, with expected verdicts written before any run and confirmed
  for the team by the lead (`cases/demo/LOG.md`) (Phase 1 task 5, #57).
- Supply-chain checks: Trivy image gate on every pinned image (fails on fixable HIGH/CRITICAL), CycloneDX SBOMs
  and OpenSSF Scorecard; one approved, purl-scoped exception for setuptools CVE-2025-47273 that expires on
  31 Jan 2027 (ADR 0010; Phase 1 task 9, #35).
- `docs/ai_usage.md` rows for #35, #55 and #57.

### Fixed
- Each Batfish run uses its own network (`<prefix>-<12 hex>`) and deletes it afterwards, so parallel runs no
  longer overwrite each other (#47, closes #41); the T1/T2/T3 network tests use it too (#50, closes #49).
- Web: the axe accessibility tests use a measured 30 s timeout so they no longer fail under machine load;
  assertions unchanged (#51).

### Changed
- ADR 0009 amended: the base value is the mean of the trees' root-node class shares (shown by the experiment
  `ml/experiments/base_value.py`), and the weakness is reworded as split-order dependence (not consistent), with
  citation (#52, closes #29).
- Local Batfish pinned to the test build `test-2026.12.02.3951` (`sha256:a399e6db…`) to pass the Trivy image
  gate; return to the next official release when published (#48, closes #40). All seven Phase 1 experiments
  give the same answers on it.
- `docs/PHASES.md`: the Phase 1 tag is `v0.1-labs`, matching the approved `docs/phases/PHASE-1.md` (#44).
- `CLAUDE.md` scope lock: the in-scope list now names the "T4 evaluation-only stress network (ADR 0011)". The
  out-of-scope list is unchanged.

## [v0.0-foundation] - 2026-12-01 (proposed; tag waits for the user's confirmation)

Phase 0 (Setup & foundations) closed. Verification evidence is in `docs/phases/PHASE-0.md`.

### Added
- Project rules (`CLAUDE.md`), project specification and phase plan (`docs/PROJECT_SPEC.md`, `docs/PHASES.md`).
- Team agent definitions in `.claude/agents/` and the approved Phase 0 plan (`docs/phases/PHASE-0.md`) (#1).
- AI-use log (`docs/ai_usage.md`) and the supervisor question about AI tools (`docs/supervisor_questions.md`) (#2).
- ADRs 0000 to 0003 (template, use of ADRs, uv and nox tooling, local-only threat model) and
  `docs/threat_model.md` (#3).
- Repository scaffold (Phase 0 task 3): the folder tree with a README per folder, `pyproject.toml` (Python
  3.12, ruff, mypy strict, pytest, branch coverage), `uv.lock`, `.python-version`, `noxfile.py` with the
  sessions `lint`, `typecheck`, `tests`, `security`, `regression`, `web`, `verify`, `integration` and
  `update-golden`, `changetwin/errors.py`, the golden checker `changetwin/golden.py`, unit tests,
  `docs/golden-changes.md`, `.gitignore` and `.gitattributes` (LF line endings).
- Offline approval record for the formats PR (`docs/approvals/phase-0-formats.md`), per-member learning files
  (`docs/learning/`), a knowledge-check item in every phase exit gate, and a Prompt 8 line in the PR template.
- ADR 0005: stay on ESLint 9 for the web lint; Dependabot `eslint-major` group for `eslint` and `@eslint/js`.
- The supervisor's answer to Q1 (use of AI tools) in `docs/supervisor_questions.md`, and study guides in
  `docs/study/` (README and Huzaifa's guide for M5).
- ADRs 0006 to 0009, approved by the user on 1 Dec 2026 (planned work, nothing built yet): root cause and
  Batfish-verified fix suggestion, advice only (0006); bounded differential impact report, a scope extension
  (0007); coverage gate value evaluation against the no-gate `batfish_only` baseline, with mutation scores
  (0008); failing-path view and per-tree path-contribution explanations of the ranking (0009).
- The new tasks and exit-gate checks for these ADRs in `docs/PHASES.md` (Phases 2 to 6), planned threat-model
  controls C45 to C51, and the study guide `docs/study/enhancements.md`.
- Pinned pre-commit hooks with a secret-file blocklist (#9); CI with SHA-pinned actions, Dependabot,
  CODEOWNERS, templates, SECURITY.md and the minimal web app (#12); hardened, digest-pinned local Batfish with a
  smoke tool and `docs/batfish_notes.md` (#10); data formats in `changetwin/schema.py` with JSON Schemas,
  examples, safe loaders, contract and architecture tests, and ADR 0004 (#18); the draft T1 network (#23).
- Study guides for every member (#19, #20, #22), Prompt 8 study packs for every Phase 0 PR (#25, #26, #27, #30)
  and the project guardrails `.claude/settings.json` (#28).
- Prompt 8 study packs in `docs/study/prompt8/` (README, template, and packs for PRs #1, #2, #3, #8, #9, #12, #16,
  #18, #21, #24 and #30), and a section "Enhancements I own (ADRs 0006–0009)" in `docs/study/huzaifa.md`.

### Changed
- `CLAUDE.md` scope lock: the in-scope list now names the four enhancements, including the
  "differential impact report (ADR 0007)".
- Knowledge check (user decision, 1 Dec 2026): every phase exit gate in `docs/PHASES.md` and the "Closing a phase"
  step in `CLAUDE.md` now require a Prompt 8 study pack in `docs/study/prompt8/` for every PR merged in the phase;
  members study the packs and write their own learning rows before the viva or when the supervisor asks. A new
  coordinator rule in `CLAUDE.md` says every new PR includes its own pack.
