# Backup video: storyboard (Phase 1)

**Purpose:** a short recording to play if the live demo cannot run (no Docker, no network, a slow laptop).
**Length:** about 4 minutes · **Recorded by:** the team (this file is the plan only; no video exists yet).
**Format:** screen recording at 1920×1080, with a spoken voice-over and on-screen captions of the voice-over.

## Recording rules

- Record the real tool and the real terminal. Do not edit, crop out or speed up any output that is quoted as
  evidence; cut only the waiting time, and show a caption "(waiting time cut)" where it is cut.
- Use the commit tagged at the Phase 1 close. Show `git rev-parse --short HEAD` on screen at the start.
- The lab configs are fictional and contain no secrets; still, close every other window and terminal tab
  before recording.
- Captions repeat the voice-over, so the video works without sound.

## Shots

| # | Time | On screen | Voice-over (draft) | Caption / note |
|---|---|---|---|---|
| 1 | 0:00–0:15 | Title card: "ChangeTwin, Phase 1: lab networks and proof", group CNS-14 | "This is ChangeTwin. It checks a Cisco IOS change before deployment, and refuses to say PASS when an input the rule depends on is missing or not understood." | Title card |
| 2 | 0:15–0:30 | Terminal: `git rev-parse --short HEAD`, `docker ps` showing the pinned Batfish container | "We use the commit tagged at the end of Phase 1, and Batfish pinned by its image digest." | Commit and digest visible |
| 3 | 0:30–1:00 | `networks/T1/`, `T2/`, `T3/` folders and one `inventory.json` | "There are three fictional lab networks with five, seven and eight routers." | Show the folder tree |
| 4 | 1:00–1:30 | The parse-result test or command for T1 to T3, run live | "Every config file parses cleanly, and the links Batfish sees match our inventory." | Real output, not edited |
| 5 | 1:30–2:10 | `tools/baseline_check.py` on T1, T2, T3 | "Before any change, all six rules hold in every network." | Show the table and the exit code |
| 6 | 2:10–3:00 | Demo case 1: the change in `GUEST_IN`, the missing `core.cfg`, and the saved evidence in `evidence/demo/case1/` | "In demo case 1 the change opens guest traffic to payroll, and the core router's file is missing. Batfish cannot follow the traffic past it. Here is the disposition it reports." | Read the real disposition from the evidence; do not script it in advance |
| 7 | 3:00–3:30 | Cases 2 to 5, one evidence folder each, briefly | "Cases 2 to 5 cover a missing link, commands Batfish does not understand, and a safe change with an unrelated warning. Each is recorded as it actually behaved." | One sentence per case |
| 8 | 3:30–3:50 | Browser: the web report mock-up at `http://127.0.0.1:5173` | "This is the report page mock-up. It shows the example result format: each verdict in words with an icon, the reason, the coverage-gate checks, and warnings as plain text." | Caption: "Mock-up showing the format example, not a real run" |
| 9 | 3:50–4:00 | End card: next phase and the team | "Next, in Phase 2, we build the engine that produces these reports." | End card |

## Before recording

- [ ] The Phase 1 evidence is merged and `docs/supervisor/phase-1-evidence.md` is filled in.
- [ ] Shots 4 to 7 use exactly the commands and folders named in that file.
- [ ] The voice-over is rehearsed once against the real output and corrected where it differs.

## After recording

- Recorded on: ___ · Recorded by: ___ · File location (not committed to the repository): ___
- Checked against the evidence by: ___
