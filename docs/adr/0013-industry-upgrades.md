# ADR 0013: Add eleven industry upgrades inside the approved scope

- **Status:** Accepted
- **Date:** 2026-12-05
- **Approval:** approved by the lead on 5 Dec 2026; the lead reported the supervisor's agreement (relayed, not
  recorded from the supervisor directly). This wording covers all eleven items. Items 1 to 6 were approved
  first; items 7 to 11 were added the same day, and the lead then reported the supervisor's agreement for them
  as well. Nothing else is recorded about the approval: no meeting date, no quote and no further names.

This ADR records **planned work**. Apart from the two documents delivered with it (item 2's
`docs/compliance_mapping.md` and item 5's draft `docs/evaluation/practitioner_study.md`), nothing in it is
built yet, and no item starts before its phase.

## Context
ChangeTwin answers PASS, FAIL or UNKNOWN for six rules on a proposed Cisco IOS change (PROJECT_SPEC). ADRs 0006
to 0009 and 0012 already make each answer explainable: a root cause and a verified fix for every FAIL (ADR 0006), the
unintended impact beyond R1 to R6 (ADR 0007), the gate's measured value (ADR 0008), the failing path and an
explained ranking (ADR 0009), and a fix hint for every UNKNOWN (ADR 0012).

What is still missing is the step from "a correct answer on screen" to "an answer a network team can use in its
own change process". In a company, a router change normally goes through a change ticket that a change advisory
board (CAB) reviews before a maintenance window. The ticket has to state the change, its risk, the tests done,
the rollback plan and the approvals, and auditors later read these tickets as evidence. The lead asked for
eleven upgrades that close this gap, each placed in a phase and with an owner.

**Scope check (applies to every item; each item also states it).** Every item uses only what the CLAUDE.md
scope lock already allows: the lab networks T1 to T3 (and T4 for evaluation, ADR 0011), Cisco IOS, ACL and
routing changes (static and OSPF), R1 to R6, the 150 scripted cases, Batfish, the coverage gate, the report,
FastAPI and React, and the Random Forest ranking. No item adds a vendor, a real or live device, an emulator,
NAT, VPN, Wi-Fi, automatic deployment, user accounts, cloud hosting or a connection to a ticketing system.
Every new output is evidence or advice; **no item changes a PASS, FAIL or UNKNOWN verdict, a gate check or a
priority.** So this ADR is not a scope extension, and the scope-lock line in CLAUDE.md does not change. If the
user judges any item to be a scope extension, the user updates CLAUDE.md (open question 1).

**How the items relate to existing decisions.**

| # | Item | Builds on | New result data (schema change) |
|---|---|---|---|
| 1 | Change-record export (Markdown + print-to-PDF HTML) | ADRs 0004, 0006, 0007, 0012; Phase 1 evidence (task 6) | none: built from `result.json` and the evidence manifest |
| 2 | Compliance mapping, "supporting evidence for" | R1 to R6 (PROJECT_SPEC section 3), the gate | none: a static table |
| 3 | JUnit XML and SARIF 2.1.0 next to the JSON result; hook and CI samples | ADR 0012 item 5 (exit codes) | none in `result.json`; two new output files |
| 4 | Rollback check (the reverse change) | PROJECT_SPEC section 6 verdict logic, the gate | `rollback` (top level) |
| 5 | Practitioner evaluation (3 to 5 engineers) | ADR 0008 (evaluation), Phase 5 | none |
| 6 | Tamper-evident evidence (hash chain and `verify`) | Phase 1 task 6 manifest (SHA-256 of every input file) | none in `result.json`; manifest fields |
| 7 | Safe rollout order | the gate, ADR 0011 (timing on T4) | `rollout` (top level) |
| 8 | Dependency coverage per verdict | the gate C1 to C3, M1 dependency sets | `rules[*].dependency_coverage` |
| 9 | Risky-pattern lint on the ACL diff | M1 block parser; Batfish `filterLineReachability` | `lint` (top level) |
| 10 | Plain-English impact summary | ADR 0007 impact data, ADRs 0006 and 0012 | none: derived text |
| 11 | Change-risk trend dashboard (local) | saved `result.json` files | none: an index of saved runs |

**Names chosen to avoid clashes.** The ML feature `coverage_ratio` (PROJECT_SPEC section 8) already means
"non-UNKNOWN rules divided by 6". Item 8 is a different measure, so its field is `dependency_coverage`, never
`coverage_ratio`. The ADR 0007 field `unintended_impact` keeps its name; item 10 is a text view of it, not a
new field. The top-level `rollback`, `rollout` and `lint` names are free in `changetwin/schema.py` today.

## Decision
We will add the eleven items below. Each one states the problem it solves in a company, how it works, where it
fits, its phase and owner, its tests and exit-gate check, its security notes and its risks. Field and file
names are proposals, confirmed in each item's phase by the schema review below.

### 1. Change-record export for a change advisory board (Phase 3, owner Huzaifa)
**Problem in a company.** Engineers copy results by hand into the change ticket. Copies drift, evidence is lost,
and the CAB sees a summary without the reasons. Auditors later find tickets that say "tested" with no record of
what was tested.

**How it works.** One action ("Export change record") turns one `changetwin` result into:
- a **Markdown file** (`change-record-<case_id>.md`) that can be attached to or pasted into any ticket system;
- an **HTML print view** in the web app (route `/results/<case_id>/record`) with a print style sheet, which the
  engineer saves as PDF with the browser's "Print to PDF". This needs no new PDF library and no headless browser.

Both are built from `result.json`, the evidence manifest (item 6) and the static compliance table (item 2).
Sections, in this order:
1. Change summary: case or upload id, `change_type` (ADR 0004), the devices and config blocks changed, and the
   item 10 summary sentence.
2. Rules checked: R1 to R6 with expect, verdict, reason and the item 8 dependency coverage.
3. For each FAIL, the root cause and the advice-only fix with its verification status (ADR 0006, ADR 0012 item 2);
   for each UNKNOWN, the fix hint (ADR 0012 item 3).
4. Unintended impact with its status in words (ADR 0007), lint findings (item 9), rollback result (item 4) and
   rollout result (item 7).
5. Compliance references for the rules involved (item 2), with the "supporting evidence for" wording.
6. Evidence: the SHA-256 of every input file and of `result.json`, the hash-chain head (item 6), the tool
   versions (`tool_versions`: Batfish image digest, pybatfish) and the git commit.
7. Run details: `created_at`, and "Run by", a name the engineer types at export time, printed as
   "as entered, not verified" because the tool has no user accounts.
8. Blank fields for people: ticket number, change window, CAB decision, approved by, date. The tool never fills
   them.

**Integration.** No `result.json` change. The Markdown builder is a pure function in M5 code (proposed
`changetwin/change_record.py`) with an API endpoint `GET /api/results/{case_id}/change-record.md`; the case id
passes the CLAUDE.md path-parameter pattern and resolves inside the results folder (C13, C14).

**Scope.** Inside the scope lock: the report, FastAPI and React, local files only. It is not an integration
with a ticketing system (that would need accounts and network access, both out of scope).

**Tests and exit-gate check.** Golden tests: the Markdown record for each demo and pilot case is compared with a
stored copy, volatile fields removed; hostile config text (`<script>`, Markdown links and images, backticks,
very long lines, control characters) appears inside code spans or blocks as literal text; a web test renders the
print view with hostile text as text and passes axe. **Phase 3 check:** every pilot case exports a record whose
evidence hashes match the manifest, and no record contains an unmasked password or community string (test with
seeded secrets in a fixture).

**Security.** Config text in the record comes only from the masked report copies (C34). In Markdown, untrusted
text is placed in fenced code blocks whose fence is longer than any backtick run in the text, other text is
escaped, and no raw HTML, link or image is ever built from data, because a ticket system renders Markdown. The
HTML view uses React text nodes only (no `dangerouslySetInnerHTML`) and works under the production CSP. New
threat-model control C54.

**Risks.** People may read the record as an approval. Mitigation: the header says "Pre-deployment analysis on a
model of the network. Not an approval." The "Run by" name is unverified; the record says so.

### 2. Compliance mapping, worded as supporting evidence (Phase 1 document, Phase 3 display, owner Huzaifa)
**Problem in a company.** Network teams must show auditors that boundary rules are kept and that changes are
analysed before deployment. A tool's output is easier to use as audit evidence when it names the controls it
helps with.

**How it works.** `docs/compliance_mapping.md` (delivered with this ADR) maps R1 to R6, the coverage gate, the
rollback check, the change record and the hash chain to named controls, always worded as "provides supporting
evidence for", **never** "makes compliant". Each control ID is marked **verified** (checked against an official
source, with the URL and the date) or **unverified** (the official text could not be read). Control text is
paraphrased, never copied. The document also lists what ChangeTwin does **not** support (for example post-change
verification on deployed systems).

Verification done for this ADR (5 Dec 2026, details in the mapping document):
- **NIST SP 800-53 Rev. 5:** SC-7, CM-3, CM-3(2), CM-4, CM-4(1), CM-4(2): verified against NIST's official OSCAL
  catalog (release 5.2.0).
- **PCI DSS v4.0:** 1.2.2, 1.3, 1.3.1, 1.3.2, 6.5, 6.5.1, 6.5.2: verified against the requirement text printed in
  the PCI SSC's official Self-Assessment Questionnaire D for Merchants (v4.0, April 2022).
- **CIS Controls:** Controls 4 and 12: verified at control level against the official CIS v8.1 pages; the v8
  page did not list the titles, so v8 itself is not separately confirmed. No safeguard numbers are cited.
- **ISO/IEC 27001:2022 Annex A 8.20, 8.22, 8.32:** **unverified.** The standard is sold, not published, and the
  official pages returned HTTP 403. A member with access must confirm them.

**Integration.** Phase 3: the report and the change record (item 1) show, for each rule involved, the verified
references from a static table in M5 code generated from the document. **Unverified rows are never shown** until
a member confirms them in a reviewed pull request.

**Scope.** Documentation and a static table only. No compliance claim, no new rule.

**Tests and exit-gate check.** Phase 3: a test checks that every reference shown in the report has the status
"verified" in the document, and that the words "compliant" and "ensures compliance" never appear in the report or
record templates.

**Security.** None beyond the wording risk below.

**Risks.** Over-claiming. Mitigation: the fixed wording, a disclaimer that compliance is assessed by an auditor
or a qualified assessor for an organisation's real environment, and the note that the lab networks are fictional
(the "payroll" zone is not a cardholder data environment).

### 3. Pipeline output: JUnit XML and SARIF 2.1.0 (Phase 3, owner Hasan; format schema Huzaifa)
**Problem in a company.** Network teams that keep configs in Git want a pre-merge check that stops a risky
change, and their CI tools already understand JUnit test reports and SARIF static-analysis reports.

**How it works.** With an option (proposed `--formats json,junit,sarif`), the CLI writes, next to `result.json`:
- `result.junit.xml`: one `<testsuite>` per case, one `<testcase>` per rule (`classname` the case id, `name`
  `R1` to `R6`). PASS is a passed test case; FAIL is a `<failure>` with the reason; UNKNOWN is an `<error>` with
  the reason and the fix hint. UNKNOWN is never `<skipped>`, which CI tools show as harmless.
- `result.sarif`: a SARIF 2.1.0 log with one run, `tool.driver.name` "ChangeTwin", the six rules as
  `reportingDescriptor`s, and one `result` per rule. FAIL maps to `kind: "fail"`, `level: "error"`, located at the
  responsible line (ADR 0006: file and new line number). UNKNOWN maps to `kind: "open"` (the tool could not decide)
  and PASS to `kind: "pass"`. The exact rules on `level` for non-`fail` kinds are checked against the OASIS SARIF
  2.1.0 specification and its JSON schema in Phase 3 and recorded in this item's README.
- The **exit codes** are those ADR 0012 item 5 fixes (proposed: 0 all PASS, 1 any FAIL, 2 UNKNOWN and no FAIL,
  3 input refused, 4 Batfish not reachable). A hook depends on them (open question 2).
- **Documented samples** (`docs/pipeline.md`): a local Git `pre-push` hook script and a CI job snippet for a
  **local, self-hosted runner** on the engineer's own machine with the local Batfish container. No cloud runner and
  no hosted service is set up by the project.

**Integration.** Both files are views of `result.json`; they never hold a verdict that `result.json` does not.
Huzaifa writes the mapping tables and the validation (SARIF against the official 2.1.0 JSON schema, pinned as a
file in the repository; JUnit against a fixed structure test, because JUnit XML has no single official schema).

**Scope.** Inside the scope lock: the CLI and local files. "CI" here means the user's own runner; the project's
GitHub Actions do not run Batfish against user configs.

**Tests and exit-gate check.** Unit tests map every verdict to both formats; the SARIF output validates against
the pinned schema; a JUnit file round-trips through a safe parser in tests; CLI tests cover each exit code.
**Phase 3 check:** for every pilot case, the counts of FAIL and UNKNOWN in the JUnit and SARIF files equal those
in `result.json` (test).

**Security.** Files are written with a serializer (`xml.etree.ElementTree` for writing, `json`), never by string
concatenation; XML-invalid control characters are removed from untrusted text; paths in SARIF are relative to the
case folder, so no local absolute path leaks; output files are written only inside the result folder. Any XML the
tool ever parses goes through `defusedxml`. The hook sample never uses `eval` or unquoted variables. New control
C55.

**Risks.** CI tools display SARIF `open` results differently; some hide them. Mitigation: the exit code is the
gate, and the README says so. SARIF line numbers need the ADR 0006 responsible line; when it is not found, the
result has no region and says why.

### 4. Rollback check (Phase 2, owner Hasan; schema field Huzaifa)
**Problem in a company.** Every change ticket needs a rollback plan, and a CAB asks "if this goes wrong, does
backing it out put us back where we were?". Most teams answer that from memory.

**How it works.** The pipeline runs the **reverse change** (new to old): the same six rules, the same verdict
logic of PROJECT_SPEC section 6 with the two snapshots in swapped roles, and the same coverage gate C1 to C4. Both
snapshots are already loaded and already queried, so no extra Batfish snapshot is needed; only the verdict
function runs again with `old_ok` and `new_ok` swapped. The rollback verdict per rule is:
- **PASS:** rolling back does not break the rule;
- **FAIL:** rolling back breaks the rule (for example, the change repaired R5, so backing it out brings the
  violation back);
- **UNKNOWN:** the gate failed for that rule, with the same reason as the forward check.

A summary status: `restores_all` (every rule PASS), `breaks_rules` (any FAIL) or `unknown` (any UNKNOWN and no
FAIL).

**Data format.** Top-level `rollback: {status, rules: [{rule, verdict, reason}]}`, six entries in R1 to R6 order;
set for `changetwin`, null for the baseline workflows.

**Integration.** Uses ADR 0004's verdict consistency rules (a validator checks each rollback verdict against
the swapped `old_ok`/`new_ok`); shown in the report and the change record (item 1). The model of rollback is the
**end state** (the old configs). It does not model the command sequence that undoes a change on a live router.

**Scope.** Inside the scope lock: the same snapshots, rules and gate. No device is touched.

**Tests and exit-gate check.** Unit tests: the rollback verdict for each combination of `expect`, `old_ok` and
`new_ok`; UNKNOWN whenever the forward gate fails; forward verdicts identical with the rollback check on and off.
**Phase 2 check:** every demo-case result has a `rollback` section, and golden files include it.

**Security.** No new input. The rollback is evidence only and never changes the forward verdict (C58).

**Risks.** On the scripted dataset the old snapshot satisfies all six rules by construction (PROJECT_SPEC
section 6), so the rollback is `restores_all` whenever the inputs are complete. Its value is on user uploads,
whose old state is not validated, and as a recorded statement in the change record. The report says that the
check covers the end state, not the order of rollback commands.

### 5. Practitioner evaluation with working network engineers (Phase 5, owners Jahanzaib with Huzaifa)
**Problem in a company.** A tool is adopted only if engineers find it usable and believe it would catch real
problems. The evaluation so far (ADR 0008) measures correctness on scripted cases, not usefulness.

**How it works.** 3 to 5 working network engineers, outside the team, each use the tool on the demo cases and two
pilot FAIL cases in a session of about 45 minutes. We collect: the System Usability Scale (SUS, 10 items), the
time and success of each task, a 1-to-5 rating "would a check like this have caught a problem of this kind before
deployment?", and open comments. Each participant signs an informed-consent form first. Results are anonymised
(participant ids P1 to P5); the repository holds only role and years-of-experience band, never names, employers,
contact details or signatures. The draft protocol, consent form and questionnaire are in
`docs/evaluation/practitioner_study.md` (marked draft). People run the sessions and fill the responses; **the
tool and its agents never fill, suggest or summarise responses before members have transcribed them.**

**Integration.** Reported in Phase 5 next to the ADR 0008 numbers as a separate, small qualitative study; no
number from it is merged into the targets of PROJECT_SPEC section 9.

**Scope.** Inside the scope lock: it evaluates the local tool on the project's fictional lab cases. Participants
never bring real configs from their employers and never connect anything to a real device.

**Tests and exit-gate check.** **Phase 5 check:** the results file holds a row per participant (or the study is
reported as not run, with the reason), the SUS score is computed by the documented formula, and a test scans
`docs/evaluation/` for e-mail addresses and phone numbers and fails if any appear.

**Security and privacy.** Consent forms with names are kept on paper by the lead, outside the repository.
Withdrawal is possible until the anonymised results are merged. Whether SSUET needs an ethics review is asked of
the supervisor before any session (open question 4); nothing is assumed.

**Risks.** Recruiting may fail or give fewer than 3 people. Mitigation: start recruiting in Phase 4; report the
real number. With 3 to 5 people, no statistical claim is made; each score is reported.

### 6. Tamper-evident evidence: a hash chain and a `verify` command (Phase 2, owner Hasan)
**Problem in a company.** Audit evidence is only useful if a reviewer can tell it has not been edited after the
fact. Plain files on disk can be changed silently.

**How it works.** Each evidence manifest (Phase 1 task 6 already records the SHA-256 of every input file) gains:
- `result_sha256`: the SHA-256 of the `result.json` of that run;
- `prev_manifest_sha256`: the SHA-256 of the previous run's manifest for the same case, or null for the first run
  (the chain's start);
- the manifest's own hash, computed over a canonical form (UTF-8 JSON, sorted keys, no extra whitespace, LF),
  which the next run stores as its `prev_manifest_sha256`; the newest one is the **chain head**.

A `verify` command (proposed `python -m tools.evidence verify <case>`) recomputes every file hash, every result
hash and every link of the chain, and reports each mismatch (which file, expected and actual hash), exiting
non-zero on any mismatch. The change record (item 1) prints the chain head.

**What it does and does not do.** It **detects** edits; it does not **prevent** them. Someone who rewrites every
manifest from the edited point onward makes a chain that verifies by itself. The head printed in a change record
that was attached to a ticket elsewhere is the outside anchor that exposes such a rewrite. No signing keys and no
secrets are used (C31 stays true).

**Integration.** Manifest fields only; `result.json` is unchanged. Builds on Phase 1 task 6 (in progress in
`m2/evidence`), which is not changed by this ADR.

**Scope.** Inside the scope lock: local files and hashing.

**Tests and exit-gate check.** Unit tests: a chain of three runs verifies; changing one byte in an input file, a
result or a middle manifest is reported at the right place; a removed manifest breaks the chain; Hypothesis tests
for the canonical form (key order and whitespace do not change the hash). **Phase 2 check:** `verify` passes on
the demo evidence, and an edited copy fails with the right message.

**Security.** Hashes use `hashlib.sha256`; paths from the manifest are resolved and checked to stay inside the
case's evidence folder before reading; `verify` never "repairs" a chain. New control C56.

**Risks.** Re-running a case adds a link, so the chain grows; the manifest stays small (hashes only).

### 7. Safe rollout order (Phase 3, owner Hasan; schema field Huzaifa)
**Problem in a company.** A change touching several routers is applied one router at a time. Between steps the
network is in a mixed state that nobody checked, and that is when outages and lock-outs happen (for example the
management path of R6 cut halfway through).

**How it works.** For a change that touches k devices, each **intermediate state** is the old configs with the
new configs of the devices applied so far. The pipeline builds the needed intermediate snapshots, runs the same
six rules through the same coverage gate on each (verdict logic of PROJECT_SPEC section 6, comparing the old
snapshot with the intermediate one), and reports any intermediate state that breaks a rule. Then it looks for a
safe order:
- **k ≤ 4 (at most 24 orders): exhaustive.** Every order is a path through subsets of the changed devices, so only
  the 2^k − 2 proper non-empty subsets need a snapshot (at most 14 for k = 4). An order is safe when every state on
  it has no FAIL and no UNKNOWN.
- **k > 4: the user's order (if given) plus a greedy search.** At each step the next device is the first, in name
  order, whose addition keeps every rule PASS. The report says that this search is **not exhaustive**.
- If none is found, the result says **"no safe order found"**, and which state and rule blocked each attempt.
- k = 1 gives status `not_applicable`.

**Data format.** Top-level `rollout: {status, devices_changed, search, user_order, safe_order, states_checked,
unsafe_states: [{applied, rule, verdict, reason}]}`. `status` is `safe_order_found`, `no_safe_order_found`,
`not_applicable`, `capped`, `timed_out` or `incomplete_input`; `search` is `exhaustive` or `greedy`;
`unsafe_states` is sorted and capped. Set for `changetwin` only.

**Integration.** Intermediate snapshots are built like ADR 0006's patched copy (fresh temporary folder, user files
read-only, C45). The final state's verdicts are the normal result and are never changed by this item.
**Batfish cost:** one snapshot per intermediate state; the time and memory are measured on T4 (ADR 0011) in
Phase 5 with the other per-stage timings, and the snapshot cap and time limit are tuned from those numbers.

**Scope.** Inside the scope lock: snapshots of the lab networks, the same rules and gate. The order of commands
inside one device is not modelled (a device's change is applied as a whole), and nothing is deployed.

**Tests and exit-gate check.** Unit tests on a fake rule oracle: the exhaustive search finds the only safe order
among 24, reports none when none exists, and needs exactly 2^k − 2 states; the greedy search is deterministic.
Integration: a T1 fixture whose two-device change breaks R6 when applied in one order and not the other.
**Phase 3 check:** that fixture reports the unsafe state and the safe order; forward verdicts are identical with
the rollout check on and off.

**Security.** A hostile upload could touch many devices. Controls: the snapshot cap, a time limit, the snapshots
deleted after the run, and a `capped` or `timed_out` status that never reads as "safe". New control C57.

**Risks.** Cost on T2 and T3 changes touching many devices. Mitigation: the cap and the greedy fallback; numbers
reported from T4.

### 8. Dependency coverage on every verdict (Phase 2, owner Hasan; schema field Huzaifa)
**Problem in a company.** "UNKNOWN" alone does not tell an engineer how close the check was to complete, and a
reviewer cannot see how much of a rule's dependency set a PASS rested on.

**How it works.** For each rule, the gate counts the dependency items (M1's dependency set) that are present and
understood, per kind: devices (C1), links (C2) and config blocks (C3, no related warning). It lists the missing or
not-understood items.

**Data format.** `rules[*].dependency_coverage: {devices: {ok, total, missing}, links: {ok, total, missing},
blocks: {ok, total, not_understood}, ratio}`, with `ratio` = all `ok` divided by all `total`, rounded to four
places, lists sorted. Set for `changetwin`, null for the baseline workflows.

**Integration.** Shown on every verdict ("dependency coverage 11 of 12"). It **never changes the verdict**: a
validator checks that a `changetwin` PASS or FAIL has `ratio` 1, which follows from C1 to C3 passing; the reverse
does not hold, because C1 also fails on an `INSUFFICIENT_INFO` trace that is not a missing item. It is not the
ML feature `coverage_ratio` and does not feed the ranking.

**Scope.** Inside the scope lock: counts the gate already computes.

**Tests and exit-gate check.** Unit tests per kind; Hypothesis test that `ratio` is in [0, 1] and equals 1 when no
item is missing; a schema test rejecting PASS or FAIL with `ratio` below 1. **Phase 2 check:** every demo-case
result has the field, and demo cases 1 and 2 list `core` and the core to dc link as missing.

**Security.** Names come from the validated inventory and are rendered as text. No new input.

**Risks.** A reader may take 92% as "almost PASS". Mitigation: the report says "PASS needs every dependency
present and understood".

### 9. Risky-pattern lint on the ACL diff (Phase 2, owner Owais)
**Problem in a company.** Reviewers catch some risky ACL edits by eye: an `any any` permit, a deny removed above a
permit, a line that can never match. These are easy to miss in a long diff.

**How it works.** Before Batfish runs, M1's block parser compares the old and new ACL blocks and reports
advisory findings with fixed codes and fixed message templates:
- `PERMIT_IP_ANY_ANY`: an added `permit ip any any` line;
- `DENY_REMOVED_ABOVE_PERMIT`: a removed deny line that sat above a permit in the same ACL;
- `SHADOWED_LINE` and `SHADOWING_LINE`: an added line that can never match because of an earlier line, or that
  makes a later line unreachable. Where possible this is confirmed with Batfish `filterLineReachability`; its
  behaviour on our configs is checked by experiment first and recorded in `docs/batfish_notes.md`, and each
  finding says whether Batfish confirmed it;
- `DENY_WITHOUT_LOG`: a deny line without `log` in an ACL applied on an interface of a zone named by R1 or R5
  (guest, payroll, printer, staff).

**Data format.** Top-level `lint: [{code, device, file, block, line, text, message, batfish_confirmed}]`, sorted,
`batfish_confirmed` true, false or null (not checked). `text` is untrusted config text.

**Integration.** Lint findings are advisory and **never change a PASS, FAIL or UNKNOWN verdict**; they are
listed in the report and the change record. The `filterLineReachability` call goes through M2's
`batfish_client`.

**Scope.** Inside the scope lock: ACL changes on Cisco IOS only; no routing lint.

**Tests and exit-gate check.** Unit tests per code with Hypothesis tests on generated ACL blocks; an integration
test comparing `SHADOWED_LINE` with `filterLineReachability` on a fixture. **Phase 2 check:** the verdicts of
every demo case are identical with lint on and off (test).

**Security.** Text is masked in report copies only (C34) and rendered as text; messages come from fixed
templates (C58).

**Risks.** Noise, especially `DENY_WITHOUT_LOG`. Mitigation: advisory wording and a fixed, short list of codes.

### 10. Plain-English impact summary (Phase 3, owner Huzaifa)
**Problem in a company.** CAB members are often not network specialists. They need one or two sentences: what
the change opens or closes, and which checks it fails.

**How it works.** A deterministic template (no language model, runs locally) builds the summary from fields the
result already has: the verdicts, the root-cause flow (ADR 0006), the fix hint (ADR 0012) and the ADR 0007 impact
groups. Examples: "This change opens guest to payroll on TCP 443. 1 of 6 rules fails (R1)."; "ChangeTwin could
not check R1: the file for core is missing." When the impact status is not `complete`, the summary says "the
impact list may be incomplete".

**Integration.** Derived text, not stored in `result.json`; shown at the top of the report and in the change
record (item 1).

**Scope.** Inside the scope lock: the report.

**Tests and exit-gate check.** Golden tests of the summary for every demo and pilot case; a test that identical
results give identical text; a test that a non-`complete` impact status never yields "no impact". **Phase 3
check:** every pilot case has a summary, and each sentence's facts match `result.json` (test).

**Security.** Values come only from enums, validated zone and device names, IP addresses and ports; no config
text is put in the sentence. Rendered as plain text.

**Risks.** Templates read awkwardly for unusual results. Mitigation: a fallback sentence that lists the verdicts.

### 11. Change-risk trend dashboard, local only (Phase 5, owners Huzaifa (web) with Jahanzaib (metrics))
**Problem in a company.** A team lead wants to see over time which rules changes break most often, how often the
tool cannot decide, and which inputs are most often missing, to fix the process rather than single changes.

**How it works.** A page in the React app reads a local index of saved runs (proposed `results/runs/index.json`,
built from saved `result.json` files) and shows, per week of `created_at`: per rule, the count of FAIL verdicts
reported; the UNKNOWN rate; and the most frequently missing inputs (missing devices, missing links, unparsed
related commands). Each chart has a table view. The metrics are pure functions written by Jahanzaib (proposed
`changetwin/trends.py`); the page and the API endpoint are Huzaifa's.

**Integration.** Reads results only. Evaluation runs (the 150 cases, ablation, T4) are kept out of the index by
default, because they are scripted and would distort a trend. "FAIL reported" is the wording; the tool cannot know
whether a change was then stopped.

**Scope.** Inside the scope lock: FastAPI and React on the local machine. No accounts, no cloud, no sharing.

**Tests and exit-gate check.** Unit tests of each metric on fixed runs; a test that evaluation runs are excluded;
web tests with hostile names; axe passes. **Phase 5 check:** the dashboard numbers for a fixed set of saved runs
equal those computed by `nox -s evaluate` from the same files (test).

**Security.** The API reads only inside the runs folder (path checks, C14), caps the number and size of files it
reads, binds to `127.0.0.1`, and renders all names as text. New control C59.

**Risks.** Few runs give empty charts. Mitigation: the page says how many runs it is based on.

### Schema review
`rollback` (item 4), `dependency_coverage` (item 8) and `lint` (item 9) in Phase 2, and `rollout` (item 7) in
Phase 3, change the `result.json` format that all four members approved in Phase 0
(`docs/approvals/phase-0-formats.md`). Each change is made in `changetwin/schema.py` and `docs/schemas/` only in
its own phase, with the same four-member review, and golden files change only through
`nox -s update-golden -- --reason "..."` with the user's approval. The manifest fields of item 6 and the JUnit and
SARIF mappings of item 3 are reviewed the same way. **This ADR does not change the schema.**

## Owners and phases
| Item | Part | Owner | Phase |
|---|---|---|---|
| 1 | Markdown builder, API endpoint, print view | Huzaifa (M5) | 3 |
| 2 | `docs/compliance_mapping.md` | Huzaifa (M5) | 1 (delivered with this ADR) |
| 2 | Verified references in the report and change record | Huzaifa (M5) | 3 |
| 3 | CLI writers for JUnit and SARIF; exit codes; hook and runner samples | Hasan (M3) | 3 |
| 3 | Mapping tables, pinned SARIF schema, validation tests | Huzaifa (M5) | 3 |
| 4 | Rollback verdicts in the pipeline | Hasan (M3) | 2 |
| 4 | `rollback` schema field, report display | Huzaifa (M5) | 2 (schema), 3 (report) |
| 5 | Draft protocol, consent form and questionnaire | Huzaifa (M5) | 1 (delivered with this ADR, draft) |
| 5 | Running the sessions, analysis and reporting | Jahanzaib (M4) with Huzaifa (M5) | 5 |
| 6 | Hash chain in the manifest; `verify` command | Hasan (M2) | 2 |
| 6 | Chain head in the change record | Huzaifa (M5) | 3 |
| 7 | Intermediate snapshots, search, cap and time limit | Hasan (M3) | 3 |
| 7 | `rollout` schema field, report display | Huzaifa (M5) | 3 |
| 7 | Timing on T4 | Hasan (M2) | 5 |
| 8 | Counts in the gate | Hasan (M3) | 2 |
| 8 | `dependency_coverage` schema field, display | Huzaifa (M5) | 2 (schema), 3 (display) |
| 9 | Lint codes in the block parser | Owais (M1) | 2 |
| 9 | `lint` schema field | Huzaifa (M5) | 2 |
| 10 | Summary templates | Huzaifa (M5) | 3 |
| 11 | Trend metrics | Jahanzaib (M4) | 5 |
| 11 | Runs index endpoint and dashboard page | Huzaifa (M5) | 5 |

## Security considerations
Planned threat-model controls (added to `docs/threat_model.md` as "planned"):
- **C54 (item 1):** change-record Markdown escapes untrusted text (fenced code blocks, escaped specials, no raw
  HTML, links or images from data); the HTML view uses React text nodes only; config text comes from masked
  copies only.
- **C55 (item 3):** JUnit and SARIF written by serializers, control characters removed, paths relative to the
  case folder, output only inside the result folder, any XML parsing through `defusedxml`.
- **C56 (item 6):** the hash chain detects edits and is checked by `verify`; it is never described as
  prevention, and `verify` never repairs.
- **C57 (item 7):** the rollout search is bounded by a snapshot cap and a time limit; intermediate snapshots follow
  C45; `capped` and `timed_out` never read as safe.
- **C58 (items 4, 8, 9, 10):** rollback, dependency coverage, lint findings and the summary are evidence or
  advice only and never change a verdict, a gate check or a priority (test per item).
- **C59 (item 11):** the dashboard reads only the local runs folder with path checks and size and count caps.
- **C60 (item 5):** no personal data in the repository beyond participant id, role and experience band; no
  participant brings real configs.

## Open questions for the user
1. **Scope wording.** This ADR treats all eleven items as inside the scope lock. If the user sees any of them
   (for example the rollout search or the study with outside engineers) as a scope extension, the user updates the
   scope-lock line in CLAUDE.md; the agents do not edit it.
2. **Exit codes for item 3.** ADR 0012 item 5 fixes the exit codes in Phase 5, but the hook of item 3 needs them in
   Phase 3. Proposed: bring the exit-code part of ADR 0012 item 5 forward to Phase 3 (timing stays in Phase 5).
3. **Item 7 limits.** The snapshot cap and the time limit (proposed 30 snapshots and 600 s per case) are tuned from
   the T4 measurements; until then, are these defaults acceptable?
4. **Ethics review for item 5.** Does SSUET require an ethics review or a supervisor signature for a study with
   outside participants? To be asked of the supervisor; the answer is recorded by the lead.
5. **Item 1 "Run by".** A typed name, printed as unverified, is proposed. The alternative is to leave it blank for
   the engineer to fill on paper.

## Risks
- **Phase load.** Phases 2, 3 and 5 already carry ADRs 0006 to 0012. Mitigation: items 4, 8 and 10 reuse data the
  pipeline already computes; item 6 extends Phase 1's manifest; item 7 is the only item that adds Batfish runs,
  and it has a cap.
- **Schema churn.** Four new result fields in two phases. Mitigation: one four-member review per phase, golden
  files changed only with the user's approval.
- **Over-claiming to industry readers.** Mitigation: "supporting evidence", "advisory", "not exhaustive", "not an
  approval" and "detects, does not prevent" are fixed wordings, tested where they appear in templates.

## Consequences
- A result becomes a document a CAB can review, a check a Git-based team can run before merging, and evidence an
  auditor can trace and verify.
- The report answers three more CAB questions: "can we roll it back?", "in what order do we apply it?" and "what
  does it do, in one sentence?".
- The result format grows by four fields, each in its own reviewed change, and the evidence manifest by three.
- Phase 5 gains a small practitioner study, reported whatever its results.
