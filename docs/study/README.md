# Study guides

The supervisor allowed AI tools on the condition that each member knows their role and can explain how their
own work was built (`docs/supervisor_questions.md`, Q1). The study guides help with that.

**What they are.** One guide per member, for the module that member owns. A guide explains, in plain English,
the code and documents merged so far in that module: what each file and function does, why it is written that
way, what would break without it, how it is tested, the security decisions, and a bank of viva questions with
model answers. A guide describes only what exists in the repository.

| Member | Module | Guide |
|---|---|---|
| Owais (2023F-BCNS-001) | M1 Input & Inventory | not written yet |
| Hasan (2023F-BCNS-016) | M2 Batfish + M3 Coverage Gate | not written yet |
| Jahanzaib (2023F-BCNS-027) | M4 Ranking + Evaluation | not written yet |
| Huzaifa (2023F-BCNS-047) | M5 Report & Integration | [`huzaifa.md`](huzaifa.md) |
| All four members | The four enhancements (ADRs 0006 to 0009), viva questions per member and a whole-team pitch | [`enhancements.md`](enhancements.md) |

**Who updates them.** The member's own agent (`owais-m1`, `hasan-m2-m3`, `jahanzaib-m4`, `huzaifa-m5`) updates
the guide after each phase, through a normal pull request, so it covers everything merged in that module.

**What they are not.** A guide is study material, not proof of understanding. The proof stays in
`docs/learning/<member>.md`: each member writes their own entries there after running Prompt 8
(`PROMPTS.md`) on each merged pull request, in their own words. No agent writes, suggests or marks done a
learning entry, and the knowledge check at each phase close reads the learning files, not the guides.

**How to use a guide.** Read it next to the code, run the checks it lists, then run Prompt 8 on each pull
request and answer the questions without notes. Use the question bank for practice before rehearsals.
