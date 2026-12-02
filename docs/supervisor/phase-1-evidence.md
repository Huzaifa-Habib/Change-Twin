# Phase 1 evidence summary for the supervisor (template)

**Project:** ChangeTwin (FYDP, SSUET, group CNS-14) · **Supervisor:** Engr. M. Saleem · **Phase:** 1, Lab
networks and proof (Objective 1)

> **Status: template.** Every blank (`___`) is filled at the Phase 1 close from real command output and the
> saved evidence. Nothing below is a result yet. A value is written here only after the command that produced
> it has been run and its output saved under `evidence/` or pasted into `docs/phases/PHASE-1.md`.

## 1. Tool versions used for every result on this page

| Item | Value | Source |
|---|---|---|
| Batfish image digest | ___ | `docs/batfish_notes.md` |
| pybatfish version | ___ | `uv.lock` / evidence manifest |
| Repository commit | ___ | `git rev-parse --short HEAD` at the close |

## 2. Lab networks: T1, T2 and T3 parse results

| Network | Devices | Files PASSED (of total) | `layer3Edges` equals `inventory.json` (both directions) | `initIssues` (count, explained in README?) | Command / test |
|---|---|---|---|---|---|
| T1 single-site office | 5 | ___ / 5 | ___ | ___ | ___ |
| T2 two-floor office | 7 | ___ / 7 | ___ | ___ | ___ |
| T3 head office + branch | 8 | ___ / 8 | ___ | ___ | ___ |

## 3. Baseline check: all six rules hold in every unchanged network

From `tools/baseline_check.py` (Phase 1, task 4). "Holds" uses the definition in PROJECT_SPEC section 6: for a
DENY rule, no destination is reached; for an ALLOW rule, every destination is reached.

| Network | R1 | R2 | R3 | R4 | R5 | R6 | Exit code |
|---|---|---|---|---|---|---|---|
| T1 | ___ | ___ | ___ | ___ | ___ | ___ | ___ |
| T2 | ___ | ___ | ___ | ___ | ___ | ___ | ___ |
| T3 | ___ | ___ | ___ | ___ | ___ | ___ | ___ |

Command run: ___ · Date: ___

## 4. Demo cases 1 to 5 (network T1, target rule R1)

The "expected" column is the draft from PROJECT_SPEC section 7. A case counts only after a member has
confirmed its expected verdict (`expected_confirmed_by` in `case.yaml`) **before** the case was run.

| Case | Change | Expected (draft) | Confirmed by (member) | What Batfish actually did | Evidence folder |
|---|---|---|---|---|---|
| 1 | Guest-to-payroll permit at the top of `GUEST_IN`; `core.cfg` removed | UNKNOWN (C1) | ___ | ___ | `evidence/demo/case1/` |
| 2 | The same permit; core's interface towards dc removed | UNKNOWN (C2) | ___ | ___ | `evidence/demo/case2/` |
| 3 | The same permit, written with a real IOS command that Batfish flags (from task 3) | UNKNOWN (C3) | ___ | ___ | `evidence/demo/case3/` |
| 4 | A second relevant unsupported command, or an ACL applied but never defined | UNKNOWN (C3) | ___ | ___ | `evidence/demo/case4/` |
| 5 | A safe change plus an unrecognised line in `PRINTER_IN` | PASS for R1 (unrelated warning); B2 gives UNKNOWN | ___ | ___ | `evidence/demo/case5/` |

Cases 1, 2 and 5 must have real saved outputs. Cases 3 and 4 are recorded exactly as they behaved, including
any difference from the draft. Commands used for cases 3 and 4 (with the Cisco reference): ___

## 5. Where the evidence is

| What | Location |
|---|---|
| Raw Batfish facts for both snapshots, per demo case | `evidence/demo/case1/` to `evidence/demo/case5/` |
| SHA-256 of every input file, versions, run time | the manifest in each evidence folder: ___ |
| Batfish behaviour measured in Phase 1 (experiments 1 to 7) | `docs/batfish_notes.md`, sections: ___ |
| Verification output at the phase close (`nox -s verify`, `nox -s integration`) | `docs/phases/PHASE-1.md`, "Verification evidence" |
| Report-page mock-up rendering the example result | `web/` (run `npm run dev` in `web/`); screenshots: ___ |

Passwords and community strings are masked in the evidence copies only, never in the files given to Batfish
(threat model control C35). The lab configs contain no secrets.

## 6. Open points for the supervisor

- ___

---

Shown to supervisor on: ___ / Recorded by: ___

Supervisor comments (as said, recorded by the lead): ___

<!-- Only the team lead (Huzaifa) fills the two lines above, after the meeting has happened. Claude Code and
     the team agents never fill them (CLAUDE.md, "Human-only work": supervisor decisions and sign-offs). -->
