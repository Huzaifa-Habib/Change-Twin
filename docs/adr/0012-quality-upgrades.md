# ADR 0012: Add five quality upgrades inside the approved scope

- **Status:** Proposed (requested by the user, Huzaifa, team lead, on 2026-12-02; it becomes Accepted when the
  user approves the pull request that adds it)
- **Date:** 2026-12-02
- **Number:** the user asked for this decision to be recorded in "ADR 0005". ADR 0005 already exists and is an
  accepted, unrelated decision ("ESLint 9 for web lint"). ADR 0001 says an accepted ADR is never rewritten, so
  this decision gets the next free number instead. 0010 is held by the open pull request #35 (supply-chain
  checks) and 0011 exists (T4), so this is ADR 0012.

This ADR records **planned work**. Nothing in it is built yet, and no item starts before its phase.

## Context
On 2 Dec 2026 the user asked for five quality upgrades, each placed in a later phase:

1. An ablation study of the coverage gate (Phase 5). On 3 Dec 2026 the lead delegated the design to the
   coordinator, which extended it to C4 and the no-gate baseline, with unnecessary UNKNOWN and a McNemar test
   per variant.
2. A root-cause line for every FAIL, in `result.json` and the report (Phases 2 and 3).
3. A fix hint for every UNKNOWN (Phase 3).
4. The 150 cases published as a documented benchmark, plus a catalogue of IOS commands that Batfish flags,
   each with evidence (Phases 4 and 5).
5. Timing per case, and CLI exit codes: 0 when every rule is PASS, non-zero when any rule is FAIL or UNKNOWN
   (Phase 5).

Several of these overlap with decisions that already exist. This ADR builds on them and does not repeat them:

| Item | Existing decision | What is already planned | What this ADR adds |
|---|---|---|---|
| 1 | ADR 0008 | Whole-workflow comparison of `batfish_only`, `any_warning` and `changetwin` on the 150 cases, with false PASS, confusion matrices and McNemar | Gate-only reruns with C1, C2 or C3 turned off; one table of six variants (B1 and B2 reused as "no gate" and "no C4"); unnecessary UNKNOWN and McNemar per variant |
| 2 | ADR 0006, ADR 0004 | `rules[*].root_cause` (`RootCause`, with `responsible: ResponsibleLine`) for every `changetwin` FAIL, built from the traces and `testFilters`; Phase 2 and 3 tasks | An explicit exit-gate check that every FAIL has a `root_cause`, and the line shown in the report |
| 3 | ADR 0006 | Fix advice for FAILs only; ADR 0006 lists "fixes for UNKNOWN" as out of scope | `fix_hint` for UNKNOWN: what input to supply, never a config edit |
| 4 | Phase 1 task 3 (merged PR #42, `tools/experiments/exp1_candidates.py`, `docs/batfish_notes.md` experiment 1) | A candidate hunt on the pinned image: 25 cited IOS lines flagged (21 `UNRECOGNIZED`, 4 `WARNING_ONLY`), with saved output | A maintained catalogue built on those results, and a written benchmark description of the 150 cases |
| 5 | ADR 0011 | Per-stage timing and memory on T4 only (snapshot load, questions, gate) | Timing for every case run, and defined CLI exit codes |

**Existing names.** ADR 0006 already names the result field `root_cause` (on each `rules[*]` entry), with the
responsible config line in `root_cause.responsible` (a `ResponsibleLine` object: device, file, block, old and
new line number, text). The user's "root-cause line" is that object, not a separate string field, so no new
name is added and nothing is renamed. ADR 0004 and `changetwin/schema.py` do not use either name yet. Neither
`root_cause` nor `fix_hint` exists in `changetwin/schema.py` or `docs/schemas/` today.

**Evidence from Phase 1 (PR #42, `docs/batfish_notes.md`).**
- Experiment 7: `testFilters` returns `Line_Content`, the exact ACL line that decides the packet, so the
  responsible line can be read from Batfish. On an unrecognised line it names the wrong line (the line was
  dropped), so the root cause may only be built after the gate has passed the rule.
- Experiment 5: a missing device file is not a parse problem (`fileParseStatus` and `initIssues` say
  nothing), and `INSUFFICIENT_INFO` does not always appear. A C1 hint must come from the inventory-against-files
  check, not from dispositions alone.
- Experiment 1: `PASSED` does not mean understood (a12, a13, a14, i03, o09 warn on a `PASSED` file); some
  warnings name the next line, not the line itself (i01, i02); one control (c01, `reflect`) is mishandled with
  no warning at all.

**Exit codes.** PROJECT_SPEC does not define CLI exit codes. The only exit codes recorded so far are those of
`tools/batfish_smoke.py` in `docs/batfish_notes.md` (0 all PASSED, 1 a file not PASSED, 2 a path outside the
repository, 3 Batfish not reachable).

**Scope check.** Every item uses only what the CLAUDE.md scope lock already allows: the three lab networks
(and T4, ADR 0011), Cisco IOS, ACL and routing changes, R1 to R6, the 150 scripted cases, Batfish, the coverage
gate, the report, FastAPI and React. No item adds a vendor, a live or real device, an emulator, NAT, VPN,
Wi-Fi, automatic deployment, user accounts or cloud hosting. "Publishing" the benchmark (item 4) means
documenting it inside this repository; it does not mean hosting it on a website, a data portal or any cloud
service. So this ADR is not a scope extension, and the scope-lock line in CLAUDE.md does not change.

## Decision

### 1. Ablation of the coverage gate checks (Phase 5)
The request named C1, C2 and C3. On 3 Dec 2026 the lead (Huzaifa) delegated the open question "include C4?"
to the coordinator ("decision is on you, what is best for the project"); the coordinator chose to include C4
and the no-gate baseline, together with two more measures per variant, for the reasons below.

We will report one ablation table on the 150 cases (target rule only, ADR 0008 definitions), run on the frozen
engine, with six variants:

| Variant | Meaning | How it is produced |
|---|---|---|
| Full gate | C1 to C4 (the `changetwin` workflow); the reference | existing run |
| No C1 | C1 treated as passed; C2 to C4 unchanged | new gate-only rerun |
| No C2 | C2 treated as passed; the rest unchanged | new gate-only rerun |
| No C3 | C3 treated as passed; the rest unchanged | new gate-only rerun |
| No C4 | every warning counts as related; this is the existing `any_warning` workflow (B2, ADR 0008) | existing run, no new run |
| No gate | the Batfish verdict as it is; this is the existing `batfish_only` workflow (B1, ADR 0008) | existing run, no new run |

For every variant we report:
- **False PASS:** expected FAIL or UNKNOWN, answered PASS (ADR 0008).
- **Unnecessary UNKNOWN:** answered UNKNOWN where the expected verdict is PASS or FAIL.
- **Exact McNemar test against the full gate,** on false PASS and on unnecessary UNKNOWN, computed as ADR 0008
  already does for workflows (`math.comb`, no new dependency).

The numbers are reported whatever they are; there is no target for a variant, and each count is also broken
down by case category.

**Why these measures.** C1 to C3 are safety checks: their value shows as false PASS prevented. C4 is a scoping
rule (it keeps unrelated warnings from blocking a verdict): its value shows as precision, that is, unnecessary
UNKNOWN prevented. Together the table answers two examiner questions: "does each check earn its place?" and "is
the tool just over-cautious?".

- The gate-only reruns reuse the same snapshots and Batfish answers as the `changetwin` run, so only the gate
  differs.
- Turning a check off is an evaluation option of the pipeline only. It is not offered in the web app or the
  API, and a product run always uses the full gate.
- **Caveat to check in Phase 5 (flagged, not decided here).** B2 is "UNKNOWN if any warning exists anywhere,
  or any file is not PASSED" (PROJECT_SPEC section 6). It has no device check (C1) and no link check (C2). So
  "no C4" equals B2 only on cases where C1 and C2 pass; on `incomplete_device` and `incomplete_link` cases B2
  can answer PASS where "C1 to C3 with every warning related" answers UNKNOWN. The table must label the row
  as B2 and say this, or the row must be computed as a gate-only rerun instead (open question 1 below).
- How the variant results are stored is decided in Phase 5 with the schema review below. Today's validator
  requires all three checks to be `pass` for a `changetwin` PASS or FAIL (ADR 0004), so a variant result needs
  either its own field (for example `disabled_checks`) or its own output folder outside `result.json`.

### 2. Root-cause line for every FAIL (Phases 2 and 3)
We will build the root cause exactly as ADR 0006 decides, and make it a gate check:
- Every `changetwin` FAIL has `rules[*].root_cause` set, and `root_cause.responsible` names the changed
  config line that the Batfish trace matched (device, file, block, old and new line number, and the line
  text). When no line can be found, ADR 0006's `not_found_reason` is used; the tool never guesses.
- The report and the web app show that line next to the FAIL, as plain text.

### 3. Fix hint for every UNKNOWN (Phase 3)
We will add `rules[*].fix_hint` to `result.json`. It is set on every `changetwin` UNKNOWN and is null on PASS,
FAIL and on the baseline workflows. It tells the engineer what input to supply, built only from facts the
result already holds:
- **C1, missing device:** the device name and the file it needs (`configs/<device>.cfg`), or that the file is
  there but Batfish could not read it (status `FAILED`), or that a trace ended in `INSUFFICIENT_INFO`.
- **C2, missing link:** both ends of the link (`a`, `a_if`, `b`, `b_if`) from the inventory, saying it was
  expected but is not in `layer3Edges`.
- **C3, unparsed line:** the file, line number, block and text of each related warning, and a pointer to the
  catalogue entry of item 4 when the command is in it. The hint quotes the line Batfish warned about and does
  not claim that line is the culprit, because some warnings name the next line (experiment 1, i01 and i02).

A fix hint is advice in words. It never contains a config edit, it is never run through Batfish, and it never
changes the verdict. This keeps ADR 0006's rule that UNKNOWN gets no config fix ("the input is missing, so the
right answer is to supply it"). Config text inside a hint is untrusted and is shown as plain text, masked in
report copies only, like `ConfigWarning.text`.

### 4. Benchmark and IOS command catalogue (Phases 4 and 5)
- **Benchmark.** We will document the 150 cases in the repository as a benchmark: what each category tests,
  the counts per network, how the cases are generated (specs, `tools/generate_cases.py`, the mutation
  operators of ADR 0008), how expected verdicts were written first and confirmed by a named member, how to
  rerun them (`nox -s generate run_all evaluate`), and the known limits (fictional lab networks, one vendor,
  generated cases). The documentation describes the cases that exist, with their real counts.
- **Catalogue.** We will keep a catalogue of real IOS commands that the pinned Batfish image flags. Each entry
  has the command, the Cisco IOS documentation that shows real IOS accepts it, and the saved Batfish output
  (`fileParseStatus`, `parseWarning` or `initIssues`) from a recorded run with the image digest and pybatfish
  version. It starts from the 25 cited lines of Phase 1 task 3 (PR #42). An entry without saved Batfish
  output is not listed. A typo is never an entry. Lines whose warning lands on another line (i01, i02) and
  lines Batfish mishandles without any warning (c01) are listed separately as known C3 blind spots, not as
  catalogue entries, because the gate cannot catch them from warnings.

### 5. Per-case timing and CLI exit codes (Phase 5)
- **Timing.** Every case run records its wall-clock time, total and per stage (snapshot load, Batfish
  questions, gate, root cause, impact), measured with `time.perf_counter` like ADR 0011. Timing is volatile:
  it is never part of a golden file. Where it is stored (a timing file in `results/`, or a volatile field in
  `result.json` that the golden comparison removes like `created_at`) is decided in Phase 5.
- **Exit codes.** The CLI ends with 0 when every rule is PASS and with a non-zero code when any rule is FAIL or
  UNKNOWN. The proposed codes, to be confirmed by the user and fixed in Phase 5, are: 0 all PASS; 1 at least
  one FAIL; 2 no FAIL and at least one UNKNOWN; 3 the input was refused (validation error); 4 Batfish not
  reachable or another service error. Codes 3 and 4 keep a refused input or a broken service from looking like
  a verdict.

### Schema review
`root_cause` and `fix_hint` are changes to the `result.json` format, which all four members approved in
Phase 0 (`docs/approvals/phase-0-formats.md`). We will make the changes in `changetwin/schema.py` and
`docs/schemas/` only in their own phases (`root_cause` in Phase 2 with ADR 0006, `fix_hint` in Phase 3), and
each change needs the same review by all four members. This ADR does not change the schema.

## Open questions for the user
1. **"No C4" row: reuse B2 or rerun?** The lead decided that "no C4" is the existing `any_warning` (B2) run.
   B2 also lacks C1 and C2 (see the caveat in item 1). Keep B2 and label the difference, or compute the row as a
   gate-only rerun (C1 to C3 on, every warning related), which needs no new Batfish run?
2. **Item 5 owner.** No owner was named. Proposed: Hasan (owns `pipeline.py` and `cli.py`).
3. **Exit code numbers.** Are the proposed codes 0 to 4 acceptable, or should every non-PASS outcome be 1?
4. **Where variant and timing results live.** A field in `result.json` (needs the four-member schema review) or
   separate files in `results/`. Decided in Phase 5; the default proposal is separate files, so `result.json`
   does not change for these two items.
5. **Where the benchmark and catalogue documents live.** Proposed: `docs/benchmark.md` and
   `docs/ios_catalogue.md`, with the saved Batfish output under `tests/integration/fixtures/experiments/` or
   `results/`.

## Owners and phases
| Item | Part | Owner | Phase |
|---|---|---|---|
| 1 | Pipeline option that turns one gate check off; variant runs on the frozen engine | Hasan (M3) | 5 |
| 1 | False PASS, unnecessary UNKNOWN and McNemar per variant and per category, table in `results/`, recreated by `nox -s evaluate` | Jahanzaib (M4) | 5 |
| 2 | Responsible line from the traces and `testFilters` (ADR 0006) | Hasan (M2) | 2 |
| 2 | `root_cause` schema model (ADR 0006); the line in the report and web app | Huzaifa (M5) | 2 (schema), 3 (report and UI) |
| 3 | Building `fix_hint` from the gate's findings | Hasan (M3) | 3 |
| 3 | Device files, inventory links and block mapping used by the hint | Owais (M1) | 3 |
| 3 | `fix_hint` schema field; showing it in the report and web app | Huzaifa (M5) | 3 |
| 4 | Benchmark documentation; IOS command catalogue with evidence | Owais (M1) | 4 (draft), 5 (final) |
| 5 | Per-case timing in the pipeline and `run_all.py`; CLI exit codes | owner to be named by the user (proposed: Hasan, who owns `pipeline.py` and `cli.py`) | 5 |

The user named owners for items 1 to 4. Item 5 has no named owner yet.

## Security considerations
- **Ablation switch.** The option that turns a check off exists only for the evaluation run. The API and the
  web app have no way to set it, and a test checks that a product run always uses all checks. Otherwise a
  "PASS" with a check turned off could be mistaken for a real PASS.
- **Untrusted text.** Root-cause line text and fix-hint text come from uploaded configs. They are rendered as
  React text nodes only, never as HTML, and masked in evidence and report copies only (never in files given
  to Batfish).
- **Catalogue evidence.** The catalogue is written from saved experiment output. It never edits or
  invents Batfish output (CLAUDE.md).
- **Exit codes.** A refused input or an unreachable Batfish service never ends with 0.

## Acceptance tests (planned)
- Item 1: a unit test shows each gate-only variant changes only its own check; `nox -s evaluate` recreates the
  six-variant table with false PASS, unnecessary UNKNOWN and the McNemar result per variant; a test shows the
  API cannot turn a check off.
- Item 2: a schema test rejects a `changetwin` FAIL without `root_cause` and rejects `root_cause` anywhere else
  (ADR 0006); the golden files for the demo and pilot FAILs hold the root cause.
- Item 3: a schema test rejects a `changetwin` UNKNOWN without `fix_hint` and rejects `fix_hint` anywhere else;
  unit tests build one hint for each of C1, C2 and C3; a web test renders hostile hint text as text.
- Item 4: every catalogue entry links a saved Batfish output file that exists in the repository (test); the
  benchmark counts match the generated cases (test).
- Item 5: CLI tests for each exit code; a test shows timing fields are removed before the golden comparison.

## Risks
- **Ablation results look obvious.** Turning off C1 should raise false PASS mainly on `incomplete_device`
  cases. That is the point: it shows each check does the job it was designed for. If a check turns out to
  change nothing, that is reported too.
- **Root cause not found for some FAIL.** ADR 0006 allows `not_found_reason`. The Phase 3 gate below lists any
  pilot FAIL whose responsible line was not found; the user decides whether that blocks the phase.
- **Phase load.** Phases 4 and 5 already carry the 150 cases, the ML, T4 and ADR 0008. Mitigation: items 1 and
  5 reuse runs that ADR 0008 and ADR 0011 already need, and item 4 builds on Phase 1 task 3.
- **Schema churn.** Two result changes in two phases. Mitigation: one four-member review per change, and
  golden files updated only through `nox -s update-golden` with the user's approval.

## Consequences
- The report can show what each gate check contributes, the exact line behind each FAIL, and what to supply
  for each UNKNOWN.
- The result format grows by two fields, each in its own reviewed change.
- The CLI becomes usable in a script: a non-zero exit means "do not deploy yet".
- The 150 cases and the catalogue become a documented, reusable part of the repository.
