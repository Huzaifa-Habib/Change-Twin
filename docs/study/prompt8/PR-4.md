# Prompt 8 pack: PR #4 (severity rubric and feature drafts)

**For:** Jahanzaib (2023F-BCNS-027), owner of M4 Failure Ranking and Evaluation.
**Written by:** Claude Code (agent `jahanzaib-m4`), 1 Dec 2026, on request of the user.
**PR:** #4, `[Jahanzaib · M4] docs(m4): add severity rubric and feature drafts`, merged in Phase 0 (task 9).

This pack prepares Jahanzaib for Prompt 8 (`PROMPTS.md`). It is study material only. It is **not** the record
that Jahanzaib has studied the PR: that row goes in `docs/learning/jahanzaib.md`, written by Jahanzaib in his own
words after he has answered the questions himself.

**No severity labels.** This pack names no case and gives no level for any case or for any realistic
situation (CLAUDE.md, "Human-only work"). Where a level word appears, it is the rubric's abstract definition.

---

## (a) Summary

PR #4 added two documentation files and no code:

| File | What it is |
|---|---|
| `ml/rubric.md` | the guide two people use, alone, to give each confirmed FAIL a High, Medium or Low label |
| `ml/features.md` | the eight numbers the Random Forest and the baseline see, with source, type, range, missing-value rule and a leakage note |

It also added one line to `docs/ai_usage.md` (the AI-use log) and ticked Phase 0 task 9 in
`docs/phases/PHASE-0.md`. Both files are **drafts**: they list their own open questions, marked
"Open question:", for the labellers (Jahanzaib, Owais) and the decider (Huzaifa) to settle before labelling.

The two files fit together. The rubric tells humans how to judge a failure; the features file tells the model
what facts it gets. Both use the same facts (priority, protected, changed flows, zones), so the model can learn
the humans' judgement from run-time data. Neither file says how to turn the facts into a level, because that is
exactly what the humans add and the model must learn.

**What has changed since PR #4 merged** (so you are not caught out):
- `trace_length` is now defined by M2 in `docs/batfish_notes.md` (PR #10): the largest `len(trace.hops)` over
  every trace of the rule's reachability queries on the new snapshot. `changetwin/schema.py` documents
  `trace_hops` the same way.
- ADR 0004 (formats PR #18) answered issue #7: every `rules[*]` entry in `result.json` now carries copies
  `rule_priority` and `protected`, checked against `rules.yaml`. It also added a top-level `change_type` in
  `result.json` with `ACL`, `ROUTE` or `MIXED`; how `change_acl` treats `MIXED` is left to you (M4).
- Issue #11 (yours, still open) is the follow-up: copy these decisions into `ml/features.md` and remove the
  answered open questions. `ml/features.md` in `main` still shows the old wording.

---

## (b) Walkthrough in plain language

### b.1 `ml/rubric.md`

**Header (status line).** Says it is a draft, written with Claude Code, to be reviewed by both labellers and
the decider, with no labels for any case.
- *Why:* readers must know it is not final and that no AI-made label hides inside it.
- *Without it:* someone could treat the draft as frozen and start labelling with unsettled open questions.

**Section 1: what the label is for.** A label ranks a confirmed FAIL so an engineer knows which failure to look
at first. It never changes a verdict. PASS and UNKNOWN are never labelled. The labels are both the training data
and the answer key, so they must come from people working independently.
- *Why:* keeps ML out of the safety decision. A wrong label can only mis-order failures, never hide one.
- *Without it:* people might think the model decides safety, or might label UNKNOWN cases, which would put the
  gate's job and the model's job in the same column.

**Section 2: what a labeller may look at.** Allowed: `case.yaml` (change type, target rule, description),
`rules.yaml`, the old and new configs and their difference, and the `changetwin` `result.json`. Not allowed:
the other labeller's sheet, any model or baseline output, any label suggested by a tool or an AI.
- *Why:* the allowed list is the evidence a real engineer would have. The forbidden list protects independence
  (kappa) and stops the labels from copying the model (which would make the ML evaluation circular).
- *Without it:* a labeller who saw the baseline score could anchor on it, and the model would then "beat" a
  baseline that had shaped its own answer key.

**Section 3: properties the rubric uses.** A table of seven properties, all defined in PROJECT_SPEC: rule
priority, protected, direction of failure (a broken DENY rule means blocked traffic now gets through; a broken
ALLOW rule means needed traffic is now cut off), changed flows, zones touched, other failing rules, change type.
"Blast radius" means flows, zones and other failing rules taken together.
- *Why:* it ties human judgement to facts that exist and can be checked. It uses no property the spec does not
  define, so nothing new is invented.
- *Without it:* each labeller would use their own private criteria, and kappa would drop for reasons that have
  nothing to do with the cases.

**Section 4: level definitions.** High, Medium and Low are described in words, as guides for judgement and
explicitly "not a formula". It leaves one open question: the numbers behind "wide" and "narrow", which must be
agreed before labelling and not chosen by looking at labelled cases.
- *Why words and not a formula:* if the level were a fixed formula of the features, the model would only relearn
  that formula and the human labels would add nothing. The baseline is the formula; the labels are the
  judgement.
- *Why the numbers must be agreed first:* picking "wide = 3 zones" after seeing which cases got which labels
  would fit the rubric to the data, a form of leakage into the rubric itself.
- *Without it:* no shared meaning of the three words, so the two labellers would disagree on almost everything.

**Section 5: decision questions, in order.** Confirmed FAIL? Protected? Priority? Direction? Blast radius?
Which level fits? Are you sure?
- *Why in order:* the same sequence for every case makes labelling repeatable and makes disagreements easy to
  trace ("we split at question 5"). The first question also catches broken cases: every violation case is
  expected to be FAIL, so a non-FAIL is reported to the case owner, not labelled.
- *Without it:* two people could reach different levels by weighing the same facts in a different order.

**Section 6: ties and uncertain cases.** Between two levels choose the higher and write "tie: ... or ...".
Always exactly one label, never blank, never two. If the case itself looks wrong, do not label it; report it.
The expected verdict only changes through `cases/<group>/LOG.md` with trace evidence.
- *Why choose higher:* a missed serious failure costs more than an over-ranked small one.
- *Cost of the rule:* it can push labels upwards and create class imbalance. The note column makes ties
  countable, so this can be reported.
- *Without it:* blanks and double labels would break kappa (kappa needs one label per item from each rater).

**Section 7: labelling procedure.** A is Jahanzaib, B is Owais, decider is Huzaifa. Freeze the rubric (its git
commit written on each sheet). Claude Code builds only an empty sheet. Each labeller works alone and commits
their own sheet. Kappa target at least 0.60; below that, revise and redo, and still report the first kappa. The
decider settles disagreements only, with a name and a one-line reason. Only humans record labels.
- *Why freeze:* if the rubric changed half way, the two sheets would not measure the same thing.
- *Why the decider touches only disagreements:* agreed labels are the most reliable; changing them would add one
  person's opinion on top of two.
- *Without it:* no audit trail of who labelled what, under which rubric version.

**Section 8: open questions.** (1) Unit of labelling: one label per case, or one per FAIL rule entry? (2) If per
case, which rule decides when several fail? (3) Is a broken DENY rule more serious than a broken ALLOW rule at
the same priority? (4) Numbers for "wide" and "narrow".
- *Why listed, not answered:* these are judgement calls for the labellers and decider, not for an AI agent.
- *Without it:* the agent would have silently made design decisions that shape every label.

**Section 9: examples.** Only the labellers may write examples, using made-up situations not among the 150
cases. Claude Code writes none.
- *Why:* an example label for a realistic case would anchor both labellers on the same answer and inflate kappa.

### b.2 `ml/features.md`

**Scope.** One feature row per confirmed FAIL in the `changetwin` workflow. Features come only from run-time
data (`rules.yaml`, the change, the `changetwin` `result.json`). Never from the label sheet, `category`,
`expected`, the case id or the description. Model and baseline see the same eight features; the baseline uses
score = `rule_priority` × `affected_flows`.
- *Why:* this paragraph is the main leakage guard. `expected` and `category` exist only in the dataset, not for a
  real user, so a model trained on them would be useless in real use and would look better than it is.
- *Without it:* the case id or category could slip in and the score would measure memory, not ranking.

**The eight features.** For each one the file gives source, type, range, missing-value rule and leakage note.

| # | Feature | Plain meaning | Key point in the file |
|---|---|---|---|
| 1 | `rule_priority` | how important the broken rule is (1 to 3) | not the same as the ranking output `priority` |
| 2 | `protected_hit` | is the broken rule protected (0/1) | open question: failing rule protected, or any protected rule failing |
| 3 | `affected_flows` | how many flows changed | missing is an error, never 0; open question on a FAIL with 0 flows |
| 4 | `affected_subnets` | how many zones the changed flows touch | named "subnets" but counts zones; true while one zone is one subnet |
| 5 | `change_acl` | ACL change (1) or route change (0) | matches category one to one in FAIL cases, but category is not a label |
| 6 | `trace_length` | hops on the path | open in the file; since defined in `docs/batfish_notes.md` |
| 7 | `coverage_ratio` | share of the six rules not UNKNOWN | likely almost constant on violation cases |
| 8 | `unknown_rules` | number of UNKNOWN rules | redundant with 7: ratio = (6 − unknown) ÷ 6 |

**The missing-value rule (all eight).** Stop with an error; never fill 0 or a default.
- *Why:* a silent 0 for `affected_flows` would make a failure look small, and the model would rank it low for a
  reason that is really a bug.
- *Without it:* bugs in M2 or M3 would turn into wrong rankings with no error anywhere.

**The leakage notes.** Each feature says whether it could leak the label. Features 1 to 4 are also things the
rubric asks labellers to read. The file calls this intended: the model should learn human judgement from the same
facts, and the baseline checks whether a simple formula of two of them does as well.

**General open questions.** One row per case or per FAIL rule entry (must match the unit of labelling), and
where `priority` and `protected` come from (answered since by ADR 0004: copies in each `rules[*]` entry).

### b.3 The other two changes in the PR

- `docs/ai_usage.md`: one line saying `jahanzaib-m4` drafted these files and who reviewed them. CLAUDE.md requires
  a line per merged PR, so the final report can disclose AI use honestly.
- `docs/phases/PHASE-0.md`: task 9 ticked as done, with Owais's review still pending and the open questions
  pointed to issues #5 to #7.

### b.4 How it was checked

There is no code, so there are no unit tests. The PR body records three grep checks: no case ids
(`T[123]-(ACL|RTE|INC|SAFE)`), no rule ids tied to a level, and level words only in the abstract definitions.
The nox sessions did not exist in `main` yet. The real test of these files comes later: kappa on the two sheets
(Phase 4) tests the rubric, and `changetwin/features.py` tests (Phase 2) will test the feature definitions.

---

## (c) Panel questions with model answers

1. **Why is the rubric written in words and not as a scoring formula?**
   If the level were a formula of the features, the Random Forest would just relearn the formula and the human
   labels would add nothing. The rule-based baseline already is a formula (priority × flows with two cut-offs).
   The rubric asks for human judgement guided by the same facts, and the model's job is to learn that judgement.

2. **What may a labeller look at, and what not, and why?**
   They may read the case file, the rules, the old and new configs and the `changetwin` result. They may not see
   the other labeller's sheet (independence, so kappa means something), any model or baseline output (otherwise
   the answer key copies the thing it is meant to test), or any label suggested by a tool or an AI.

3. **Why does the tie rule choose the higher level?**
   Under-ranking a serious failure is worse than over-ranking a small one: the engineer might look at it too
   late. The cost is that labels may drift upwards, so ties are noted and counted, and class counts per fold are
   reported.

4. **What is data leakage here and how do the feature definitions prevent it?**
   Leakage is information that would not exist in real use, or that comes from the test set, getting into the
   features or training. `ml/features.md` bans the case id, `category`, `expected`, the description and the
   labels as features. Every feature comes from `rules.yaml`, the change and the `changetwin` result, which a real
   user would have.

5. **Why does a missing feature value stop with an error instead of using 0?**
   Because 0 is a real, meaningful value. A FAIL whose `affected_flows` was lost by a bug would look like a tiny
   failure and be ranked low. An error makes the bug visible and the case goes to the error analysis.

6. **`coverage_ratio` and `unknown_rules` carry the same information. Why keep both?**
   The approved spec fixes the eight features, and changing them is a design change. The file states the
   redundancy openly (ratio = (6 − unknown) ÷ 6), and the report will mention it. For a tree model a redundant
   feature does little harm; it mainly splits the importance between the two.

7. **Why does the labelling procedure freeze the rubric and write its commit on each sheet?**
   So both sheets are made under exactly the same rules, and anyone can check which version was used. If the
   rubric changed half way, a disagreement could come from the rubric change rather than from the case.

8. **What is the unit-of-labelling open question, and why does it matter?**
   The spec says "label the 90 FAIL cases", but at run time the model adds a priority to each FAIL rule entry. If
   one case has two failing rules, one reading gives one label and the other gives two. The feature rows must
   follow the same unit, or the model would be trained on rows that do not match the labels.

---

## (d) Trap questions with answers

1. **"An AI agent wrote your rubric. So the AI decided your labels, didn't it?"**
   No. The agent drafted a guide with no labels and no examples, and left every judgement call as an open
   question. The labellers and decider review, settle and freeze it. Each label is chosen by a person working
   alone, and only the labellers may write examples. CLAUDE.md forbids the agent from filling, suggesting or
   pre-filling any label.

2. **"Your labellers read `diff_flows`, which is also a feature. That's leakage."**
   No. Leakage is test or future information reaching the model. `diff_flows` is a real run-time fact that both
   the human and the model get, by design. The label is still a human judgement over many facts, not a function
   of this one. The baseline measures how far a simple formula on it gets.

3. **"`change_acl` is the same as the category in the FAIL cases. You're feeding the model the category."**
   The category says ACL violation or route violation, which is not the label (High, Medium, Low). The change
   type is a real input at run time (in `result.json` `change_type` since ADR 0004). So it is not leakage. What I
   still decide is how `MIXED` maps to `change_acl` for uploads.

4. **"Kappa is above 0.60, so your labels are correct."**
   Kappa shows the two people agree beyond chance, so the rubric is repeatable. It does not show they are right:
   two people can agree on the same mistake. It also says nothing about the model.

5. **"If kappa is low, why not drop the cases where they disagree?"**
   That would keep only the easy cases and make both kappa and the model's score look better than they are. The
   rubric says: revise the rubric, relabel, report the first kappa too, and let the decider settle disagreements
   with a written reason.

6. **"Why not just let the decider label everything? One expert is enough."**
   One person's labels cannot be checked for repeatability. Two independent sheets let us measure agreement with
   kappa. The decider only breaks ties between A and B.

---

## (e) Say it in one minute

> PR #4 is the groundwork for my module, and it has no code. It added two drafts. The rubric is the guide two of
> us use, each alone, to label every confirmed FAIL as High, Medium or Low, so an engineer knows which failure to
> look at first. The label never changes a verdict, and PASS and UNKNOWN are never labelled. The rubric uses only
> facts the spec defines: rule priority, protected, direction, changed flows, zones and other failing rules. It
> describes the levels in words, not as a formula, because the model should learn human judgement, not a formula
> we could have written ourselves; the baseline is that formula. It fixes the procedure: freeze the rubric, label
> alone, kappa at least 0.60, decider for disagreements only, and only humans write labels. The features file
> defines the eight numbers the model sees, all from run-time data, never the case id, category or expected
> verdict, and a missing value is an error, never a zero. Every judgement call is left as an open question for
> the labellers. Since then the Batfish notes have defined trace length, and ADR 0004 has said where priority,
> protected and change type come from; issue #11 copies those answers into the features file.
