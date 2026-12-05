# Phase 1 evidence summary for the supervisor (template)

**Project:** ChangeTwin (FYDP, SSUET, group CNS-14) · **Supervisor:** Engr. M. Saleem · **Phase:** 1, Lab
networks and proof (Objective 1)

> **Status: shown to the supervisor, 5 Dec 2026.** Every value comes from real output saved on 5 Dec 2026.
> The `initIssues` counts were measured at the close (`8fec3aa`) with pybatfish `initIssues` and `parseWarning`. A value is written here only after the command that
> produced it has been run and its output saved under `evidence/` or pasted into `docs/phases/PHASE-1.md`.

## 0. What the supervisor asked Phase 1 to show

The supervisor's exact words were not written down. This is the lead's summary of the condition he set,
given to the coordinator on 5 Dec 2026 and written here in the coordinator's words. It is **not a quote**:

> Before implementation continues, show that the team is building what the approved proposal states, and that
> the Batfish loophole is real and is covered: Batfish can give a confident answer when an input it depends on
> is missing or was not understood, and ChangeTwin must not turn that into a PASS.

How this page answers it:
- **Building what was stated:** sections 2 and 3 (the three lab networks and the six rules) and section 4
  (the five demo cases from PROJECT_SPEC section 7).
- **The loophole is real:** section 4, cases 1 to 4, from saved Batfish output, plus the experiments listed in
  section 5.
- **The loophole is covered:** each demo case is matched to the coverage-gate check (C1 to C3) that sees it.
  The gate itself is built in Phase 2; Phase 1 shows from real output that the signal each check needs exists.
- **Known limits:** section 6.

## 1. Tool versions used for every result on this page

| Item | Value | Source |
|---|---|---|
| Batfish image digest | `batfish/allinone@sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b` (service `2026.12.02.3951`) | `docs/batfish_notes.md`, "Baseline rule check"; printed by the run below |
| pybatfish version | `2026.09.17.3748` | printed by the run below |
| Repository commit | `aadf9f1` for sections 2 and 3; `8fec3aa` at the close (verification in `docs/phases/PHASE-1.md`) | `git rev-parse --short HEAD` |

## 2. Lab networks: T1, T2 and T3 parse results

`tools/baseline_check.py` fails a network if any file is not `PASSED` or if `layer3Edges` differs from the
inventory links in either direction. It exited 0 for all three networks (section 3), so both hold.

| Network | Devices | Files PASSED (of total) | `layer3Edges` equals `inventory.json` (both directions) | `initIssues` (count, explained in README?) | Command / test |
|---|---|---|---|---|---|
| T1 single-site office | 5 | 5 / 5 | yes | 0 (and 0 `parseWarning`) | `uv run --group integration python -m tools.baseline_check` |
| T2 two-floor office | 7 | 7 / 7 | yes | 0 (and 0 `parseWarning`) | same |
| T3 head office + branch | 8 | 8 / 8 | yes | 0 (and 0 `parseWarning`) | same |

## 3. Baseline check: all six rules hold in every unchanged network

From `tools/baseline_check.py` (Phase 1, task 4). "Holds" uses the definition in PROJECT_SPEC section 6: for a
DENY rule, no destination is reached; for an ALLOW rule, every destination is reached.

| Network | R1 | R2 | R3 | R4 | R5 | R6 | Exit code |
|---|---|---|---|---|---|---|---|
| T1 | holds (DENIED_IN) | holds (EXITS_NETWORK) | holds (DELIVERED_TO_SUBNET) | holds (DELIVERED_TO_SUBNET) | holds (DENIED_IN) | holds (ACCEPTED) | 0 |
| T2 | holds (DENIED_IN) | holds (EXITS_NETWORK) | holds (DELIVERED_TO_SUBNET) | holds (DELIVERED_TO_SUBNET) | holds (DENIED_IN) | holds (ACCEPTED) | 0 |
| T3 | holds (DENIED_IN) | holds (EXITS_NETWORK) | holds (DELIVERED_TO_SUBNET) | holds (DELIVERED_TO_SUBNET) | holds (DENIED_IN) | holds (ACCEPTED) | 0 |

(One exit code for the whole run; it covers all three networks.) Last line of the output:
`baseline: OK, all rules hold in T1, T2, T3`.

Command run: `uv run --group integration python -m tools.baseline_check` (Batfish network
`changetwin-baseline-f0a6f05bf380`, deleted after the run) · Date: 5 Dec 2026, re-run by the coordinator at
commit `aadf9f1`. The same result was first recorded on 4 Dec 2026 in `docs/batfish_notes.md`.

## 4. Demo cases 1 to 5 (network T1, target rule R1)

The "expected" column is the draft from PROJECT_SPEC section 7. A case counts only after a member has
confirmed its expected verdict (`expected_confirmed_by` in `case.yaml`) **before** the case was run.

| Case | Change | Expected (draft) | Confirmed by (member) | What Batfish actually did | Evidence folder |
|---|---|---|---|---|---|
| 1 | Guest-to-payroll permit at the top of `GUEST_IN`; `core.cfg` removed | UNKNOWN (C1) | Huzaifa, for the team, 4 Dec 2026 (`cases/demo/LOG.md`) | 4 files, all `PASSED`, no warnings; 0 `layer3Edges`; R1: 0 SUCCESS rows, FAILURE ends in `INSUFFICIENT_INFO` | `evidence/demo/case1/` |
| 2 | The same permit; core's interface towards dc removed | UNKNOWN (C2) | Huzaifa, for the team, 4 Dec 2026 | 5 files, all `PASSED`, no warnings; 6 `layer3Edges` (8 before); R1: 0 SUCCESS rows, FAILURE ends in `LOOP` | `evidence/demo/case2/` |
| 3 | The same permit written `... eq 443 log GUESTTAG` (candidate a01) | UNKNOWN (C3) | Huzaifa, for the team, 4 Dec 2026 | `edge.cfg` `PARTIALLY_UNRECOGNIZED`; `parseWarning` on line 37 ("This syntax is unrecognized"); R1 still `DENIED_IN`: the permit was dropped | `evidence/demo/case3/` |
| 4 | The same permit written `... eq 443 log-input` (candidate a13) | UNKNOWN (C3) | Huzaifa, for the team, 4 Dec 2026 | every file `PASSED`, but `parseWarning` on line 37 ("Unsupported clause in extended access list: log-input"); R1 still `DENIED_IN`: the permit was dropped | `evidence/demo/case4/` |
| 5 | A safe change plus an unrecognised line in `PRINTER_IN` | PASS for R1 (unrelated warning); B2 gives UNKNOWN | Huzaifa, for the team, 4 Dec 2026 | `edge.cfg` `PARTIALLY_UNRECOGNIZED`; `parseWarning` on line 48, inside `PRINTER_IN` (not on R1's path); R1 `DENIED_IN` as before | `evidence/demo/case5/` |

All five cases produced real saved outputs (`uv run --group integration python -m tools.evidence`, 5 Dec 2026,
PR #61). Every case behaved as its draft predicted at the Batfish level; the verdicts themselves are computed
by the gate in Phase 2. The old snapshot is the same in all five: 5 files `PASSED`, 8 `layer3Edges`, R1
`DENIED_IN`.

**What this shows: the loophole is real.** A tool that only asked Batfish "is any guest packet delivered to
payroll?" would answer **PASS** for R1 in cases 1 to 4, because no SUCCESS row exists in any of them:

| Case | Why "no SUCCESS row" is not a real PASS | Gate check that sees it, and the signal it needs (present in the saved output) |
|---|---|---|
| 1 | The router on the path is missing, so the packet cannot be followed | C1: the inventory lists `core`, the snapshot has no `core.cfg`; R1 ends in `INSUFFICIENT_INFO` |
| 2 | The link to payroll is missing, so the packet loops instead of arriving | C2: the core–dc link is in the inventory but not in `layer3Edges` |
| 3 | Batfish dropped the new permit and analysed a network without the change; on a real router guest would now reach payroll | C3: `parseWarning` on line 37, inside `GUEST_IN`, which is on R1's path |
| 4 | The same, and the file still says `PASSED`, so a status-only check is fooled too | C3: `parseWarning` on line 37 (this is why C3 reads `parseWarning`, not only `fileParseStatus`) |
| 5 | Here PASS is right: the warning is in `PRINTER_IN`, which R1 never uses | C3 maps the warning to a block off R1's path, so it does not block R1; a "refuse on any warning" tool (B2) would say an unnecessary UNKNOWN |

One more finding from the saved output: `differentialReachability` reports **0 changed flows for R1** in every
case, because a move from `DENIED_IN` to `INSUFFICIENT_INFO` or `LOOP` is not counted as a change. A tool that
trusted the differential answer alone would also miss cases 1 and 2. The gate does not rely on it.

Commands used for cases 3 and 4 (with the Cisco reference):
- Case 3, `log GUESTTAG` (a user-defined log cookie): *Cisco IOS Security Command Reference: Commands M to R*,
  entry **permit (IP)**,
  https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/m1/sec-m1-cr-book/sec-cr-p1.html
- Case 4, `log-input`: *Cisco IOS Security Command Reference: Commands A to C*, entry **access-list (IP
  extended)**, https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/security/a1/sec-a1-cr-book/sec-cr-a2.html

## 5. Where the evidence is

| What | Location |
|---|---|
| Raw Batfish facts for both snapshots, per demo case | `evidence/demo/case1/` to `evidence/demo/case5/` |
| SHA-256 of every input file, versions, run time | the manifest in each evidence folder: `evidence/demo/caseN/manifest.json` (it also holds the SHA-256 of every saved answer; `tests/unit/test_evidence.py` checks both against the committed files) |
| Batfish behaviour measured in Phase 1 (experiments 1 to 7) | `docs/batfish_notes.md`, sections "Phase 1 experiments", "Batfish test build `test-2026.12.02.3951`", "Baseline rule check" and "Demo case evidence" |
| Verification output at the phase close (`nox -s verify`, `nox -s integration`) | `docs/phases/PHASE-1.md`, "Verification evidence" |
| Report-page mock-up rendering the example result | `web/` (run `npm run dev` in `web/`); no screenshots are saved in the repository; the page is shown live, and its axe accessibility tests run in `nox -s web` |

Passwords and community strings are masked in the evidence copies only, never in the files given to Batfish
(threat model control C35). The lab configs contain no secrets.

## 6. Open points for the supervisor

Known limits, stated now rather than found later:
- **A silent blind spot.** One real IOS line, an ACL entry with `reflect` (experiment 1, control c01), is
  mishandled by Batfish with **no warning at all**, so no gate check can see it. No lab config uses `reflect`.
  It is recorded as a known limitation, and the claim made for C3 is "every line Batfish warns about", not
  "every line Batfish does not understand".
- **Warnings on the wrong line.** For `ip inspect` and `ip admission`, Batfish names the next line, and before a
  `!` gives no warning at all (experiments 1 and 2). These commands are not used in any case.
- **Phase 1 shows the signals, not the gate.** The coverage gate (C1 to C4) and the verdicts are built in
  Phase 2, and the demo cases become its first regression tests there.

Decisions taken since the proposal, for the supervisor's information:
- ADR 0012 (quality upgrades) and ADR 0013 (industry upgrades, items 1 to 11). The lead reports the supervisor
  agreed to ADR 0013; that agreement is written in the ADR as relayed by the lead.

Questions for the supervisor:
- Does SSUET need an ethics review for the practitioner study (ADR 0013, item 5)?

---

Shown to supervisor on: 5 Dec 2026, after this page was merged in #63 (as reported by the lead) / Recorded by: Huzaifa (team lead),
via the coordinator on his instruction, 5 Dec 2026

Supervisor comments (as said, recorded by the lead): "good keep it up"

<!-- Only the team lead (Huzaifa) fills the two lines above, after the meeting has happened, or the coordinator
     writes exactly what he reports, on his instruction. Claude Code never fills them on its own (CLAUDE.md,
     "Human-only work": supervisor decisions and sign-offs). -->
