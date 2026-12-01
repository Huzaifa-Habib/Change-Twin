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

**Prompt 8 study packs.** Each merged pull request also has its own study pack in
[`prompt8/`](prompt8/README.md): a summary, a file-by-file walkthrough, panel questions, trap questions and a
one-minute explanation. The owner's agent writes the pack, and every new PR includes its own. At each phase close
the coordinator checks that every PR merged in the phase has a pack.

**What they are not.** A guide or a pack is study material, not proof of understanding. The proof stays in
`docs/learning/<member>.md`: each member studies the packs and writes their own rows there, in their own words,
before the viva or when the supervisor asks. No agent writes, suggests or marks done a learning row.

**How to use a guide.** Read it next to the code, run the checks it lists, then work through the Prompt 8 pack of
each pull request and answer the questions without notes. Use the question bank for practice before rehearsals.
