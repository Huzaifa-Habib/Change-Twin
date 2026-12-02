# Phase 1 slides: outline

**For:** the Phase 1 review with the supervisor (Objective 1, due 31 Jan 2027) · **Length:** about 10 minutes,
12 slides · **Owner:** Huzaifa (M5) builds the deck; each member presents their own slides.

This is an outline, not the deck. Numbers marked `___` come from `docs/supervisor/phase-1-evidence.md` at the
phase close and from nowhere else. Do not put a number on a slide before it is in that file.

| # | Title | Presenter | Content | Source |
|---|---|---|---|---|
| 1 | ChangeTwin: Phase 1, lab networks and proof | Huzaifa | Project name, group CNS-14, supervisor, members and modules, date | `README.md` |
| 2 | The problem in one picture | Huzaifa | A change looks "safe" to Batfish when a file, a link or a command is missing or not understood. The three causes from PROJECT_SPEC section 1. | PROJECT_SPEC §1 |
| 3 | What Phase 1 had to prove | Huzaifa | The Objective 1 exit criteria as a checklist, ticked only where the evidence exists | `docs/phases/PHASE-1.md` |
| 4 | Three lab networks | Owais | T1 (5 devices, static), T2 (7, OSPF, two paths per rule), T3 (8, OSPF per site, static over WAN). One simple diagram each, from `inventory.json`. | `networks/T*/README.md` |
| 5 | Every file parsed, every link seen | Owais | Parse results ___ / 20 files PASSED; `layer3Edges` equals the inventory: ___ | evidence summary §2 |
| 6 | The six rules hold before any change | Hasan | Baseline table, 3 networks × 6 rules: ___ | evidence summary §3 |
| 7 | What we measured in Batfish | Hasan | The experiments that Phases 2 to 4 depend on (line numbers, `INSUFFICIENT_INFO` for a missing file, dispositions, differential reachability), each with its one-line conclusion | `docs/batfish_notes.md` |
| 8 | Demo cases 1 to 5 | Hasan, Owais | The change in each case, the expected verdict (confirmed by ___), and what Batfish actually did | evidence summary §4 |
| 9 | Why the coverage gate matters: case 1 | Hasan | Plain Batfish: the DENY rule looks satisfied. Disposition seen: ___. The gate's answer will be UNKNOWN (C1), because `core` is missing. | `evidence/demo/case1/` |
| 10 | The report page (mock-up) | Huzaifa | Screenshot of the web mock-up rendering the example `result.json`: verdict text plus icon shape, reason, C1 to C3, warnings as plain text, the "planned" section. Say clearly that it shows the format example, not a real run. | `web/` |
| 11 | Ranking: groundwork only | Jahanzaib | The rubric and features documents; the dry run on clearly synthetic rows; no labels exist yet, and why (two members label independently in Phase 4) | `ml/rubric.md`, `ml/features.md` |
| 12 | Next: Phase 2, the engine | Huzaifa | M1 to M3 engine, the API, what the supervisor is asked to look at; questions | `docs/PHASES.md` |

## Rules for the deck

- Every number on a slide is copied from `docs/supervisor/phase-1-evidence.md`. If a target was missed, the slide
  says so.
- Screenshots are of the real tool or the real terminal output, never edited.
- The web slide names the page a mock-up and the data an example.
- No slide claims that a planned feature (ADRs 0006, 0007, 0009) exists.
- AI assistance is disclosed as in `docs/ai_usage.md`.

## Speaker checklist

- [ ] Each presenter can explain their slides without notes.
- [ ] The backup video (`docs/slides/backup-video-storyboard.md`) is recorded and plays offline.
- [ ] The laptop has Docker Desktop running and the Batfish image already pulled, if a live demo is planned.
