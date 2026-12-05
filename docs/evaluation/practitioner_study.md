# Practitioner study: protocol, consent form and questionnaire (DRAFT)

- **Status:** DRAFT. Not approved for use. Planned for Phase 5 (ADR 0013, item 5). Owners: Jahanzaib (M4,
  evaluation) with Huzaifa (M5).
- **Before any session:** the supervisor is asked whether SSUET needs an ethics review or a signature for a study
  with outside participants (ADR 0013, open question 4). The answer is recorded by the lead, not by a tool.
- **Who fills what:** participants fill the forms; a member runs the session and transcribes. Claude Code and the
  team agents never fill, suggest, pre-fill or summarise responses before members have transcribed them.

## 1. Purpose
The ADR 0008 evaluation measures whether ChangeTwin's verdicts are correct on scripted cases. This study asks a
different question: **do working network engineers find the tool usable, and do they think it would catch the
kind of problem it is built for?** It is small and qualitative. It makes no statistical claim.

Research questions:
1. How usable do engineers rate the tool (System Usability Scale, SUS)?
2. Can they complete the core tasks, and how long do the tasks take?
3. Do they believe checks of this kind would have caught a problem before deployment?
4. What do they find missing, confusing or wrong?

## 2. Participants
- **Number:** 3 to 5. The real number is reported, whatever it is.
- **Inclusion:** currently working as a network engineer or administrator, with at least one year of hands-on
  work on Cisco IOS ACLs or routing (static or OSPF).
- **Exclusion:** members of group CNS-14, the supervisor, and anyone assessing the project.
- **Recruitment:** through the members' professional contacts, starting in Phase 4. Participation is voluntary and
  unpaid. No one is asked through their employer.
- **Recorded about each participant (only):** participant id (P1 to P5), role (free text, for example "network
  engineer"), and years of experience as a band (1–2, 3–5, 6–10, more than 10).
- **Never recorded in the repository:** names, employers, contact details, signatures, photos, audio or video.

## 3. Setup
- The tool runs locally on a member's laptop with the frozen Phase 5 build (`v1.0` candidate), the local Batfish
  container and the web app at `http://127.0.0.1:5173`.
- Cases used: demo cases 1, 2 and 5 (`cases/demo/`) and two pilot FAIL cases chosen and fixed before the first
  session (their ids are written in section 8 before any session).
- **Participants never bring or upload real configurations** from their work. Only the project's fictional lab
  cases are used. Nothing is connected to a real device.
- A facilitator (one member) runs the session; a second member may take notes. A stopwatch or the laptop clock
  measures task times.

## 4. Session plan (about 45 minutes)
| Step | Minutes | What happens |
|---|---|---|
| 1 | 5 | Welcome; the information sheet and consent form (section 6) are read and signed. Questions answered. |
| 2 | 5 | A two-minute spoken introduction of ChangeTwin, the same words for everyone (section 7). No training on the tasks. |
| 3 | 20 | Tasks T1 to T4 (section 5). The participant thinks aloud; the facilitator does not help unless the participant is stuck for 3 minutes, which is recorded as "assisted". |
| 4 | 10 | Questionnaire (section 8): SUS, the "would it have caught it" ratings, open questions. |
| 5 | 5 | Thanks; how to withdraw. |

## 5. Tasks and success criteria (fixed before the first session)
| Task | Instruction given to the participant | Success when the participant ... |
|---|---|---|
| T1 | "Check demo case 1 and tell me whether the change is safe for rule R1, and why." | says R1 cannot be decided (UNKNOWN) because a device file is missing, and names the device |
| T2 | "Check demo case 5 and tell me whether R1 is affected." | says R1 is PASS and that the warning shown is unrelated to R1 |
| T3 | "Check pilot FAIL case A and tell me which line caused the problem and what the tool suggests." | names the responsible line and reads the fix as advice, not as something applied |
| T4 | "Export the change record for pilot FAIL case B as you would attach it to a ticket." | produces the Markdown file or the PDF from the print view |

Recorded per task: time from the end of the instruction to the participant's answer (seconds), success (yes,
assisted, no), and any notes on errors.

## 6. Information sheet and consent form (draft)
**Study title:** Usability of ChangeTwin, a pre-deployment checker for Cisco IOS changes.
**Who is running it:** final-year design project group CNS-14, SSUET, supervised by the project supervisor.

**What you will do.** Use a local tool on four short tasks with fictional lab networks, think aloud, and fill a
short questionnaire. It takes about 45 minutes.

**What we record.** Your answers to the questionnaire, the time and result of each task, and written notes of
what you say during the tasks. We record your role and a band of years of experience. We do **not** record your
name, employer or contact details with your answers, and we make no audio or video recording.

**How your answers are used.** Anonymised answers (as P1 to P5) are reported in the project's final report and
stored in the project's repository. This signed form is kept on paper by the team lead, separately from the
answers, and is not put in the repository.

**Please do not** bring, describe or upload any real configuration, address or incident detail that could
identify your employer or its network.

**Voluntary.** You may stop at any time without giving a reason. You may withdraw your answers until the
anonymised results are added to the repository (date to be filled before the session: ____________); after that,
the answers cannot be linked back to you.

**Risks and benefits.** No known risks beyond the time taken. There is no payment.

**Questions.** Ask the facilitator, or contact the team lead through the details given on paper.

| Statement | Initial |
|---|---|
| I have read the information above and had the chance to ask questions. | |
| I take part voluntarily and know I can stop at any time. | |
| I agree that my anonymised answers may be used and stored as described. | |
| I will not share real configurations or details that identify my employer. | |

Participant signature: ______________________ Date: ____________
Facilitator signature: ______________________ Date: ____________

## 7. Spoken introduction (read the same for everyone)
"ChangeTwin checks a proposed router change before it is deployed. For six named rules it says PASS, FAIL or
UNKNOWN, with the reason. UNKNOWN means something the rule depends on was missing or not understood, so the tool
refuses to say PASS. Everything today uses fictional lab networks on this laptop. Please think aloud while you
work; we are testing the tool, not you."

## 8. Questionnaire (draft)
**Participant id:** P__ · **Role:** ______________ · **Experience band:** 1–2 / 3–5 / 6–10 / more than 10 years

**Cases used in this study (fixed before the first session):** pilot FAIL case A: ________ · pilot FAIL case B:
________

### 8.1 System Usability Scale (SUS)
Standard SUS items (Brooke, 1996, "SUS: a 'quick and dirty' usability scale"), unchanged except "system" is the
tool you just used. 1 = strongly disagree, 5 = strongly agree.

| # | Statement | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| 1 | I think that I would like to use this system frequently. | | | | | |
| 2 | I found the system unnecessarily complex. | | | | | |
| 3 | I thought the system was easy to use. | | | | | |
| 4 | I think that I would need the support of a technical person to be able to use this system. | | | | | |
| 5 | I found the various functions in this system were well integrated. | | | | | |
| 6 | I thought there was too much inconsistency in this system. | | | | | |
| 7 | I would imagine that most people would learn to use this system very quickly. | | | | | |
| 8 | I found the system very cumbersome to use. | | | | | |
| 9 | I felt very confident using the system. | | | | | |
| 10 | I needed to learn a lot of things before I could get going with this system. | | | | | |

### 8.2 "Would this have caught it?"
For each kind of problem: "In your experience, would a check like this have caught a problem of this kind before
deployment?" 1 = certainly not, 5 = certainly yes; "n/a" if you have no experience of this kind of problem.

| Kind of problem | 1 | 2 | 3 | 4 | 5 | n/a |
|---|---|---|---|---|---|---|
| An ACL change that opens access between segments that must stay separate | | | | | | |
| A routing change (static or OSPF) that cuts required access | | | | | | |
| A check that looked safe but missed a device or link that was not in the input | | | | | | |
| A command the analysis tool did not understand | | | | | | |
| A multi-router change that breaks access partway through (rollout order) | | | | | | |

"Have you seen a problem of one of these kinds at work?" yes / no / prefer not to say. (Please give no details
that identify your employer.)

### 8.3 Open questions
1. What was most useful?
2. What was confusing or hard to trust?
3. What is missing before you would use this in your team's change process?
4. Would a change advisory board accept the change record as it is? What would they ask for?
5. Anything else?

## 9. Analysis (planned)
- **SUS score per participant:** for odd items, score − 1; for even items, 5 − score; sum the ten values and
  multiply by 2.5 (range 0 to 100). Report every participant's score, plus the median and range. No significance
  test and no comparison with published averages beyond a cautious note, because n is 3 to 5.
- **Tasks:** per task, the number of successes, assisted and failed attempts, and each time.
- **Ratings:** the count of each rating per kind of problem.
- **Open answers:** grouped into themes by two members independently, then compared; disagreements are listed.
- **Reporting:** in Phase 5, `docs/evaluation/practitioner_results.md` (anonymised) and a section of the final
  report. Results are reported whatever they are, including if the study could not be run.

## 10. Data handling
- Paper consent forms: kept by the team lead, outside the repository, until the end of the project; then handled
  as SSUET requires (to be confirmed with the supervisor).
- Transcribed answers: anonymised before they are committed. A test scans `docs/evaluation/` for e-mail
  addresses and phone numbers (ADR 0013, item 5).
- No tool or agent generates, completes or edits a participant's answers.
