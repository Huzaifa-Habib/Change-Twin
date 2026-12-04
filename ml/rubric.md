# Severity rubric (draft)

Status: draft, written with Claude Code (agent `jahanzaib-m4`) in Phase 0; section 9 (worked examples
without levels) added in Phase 1 task 7. It must be reviewed by the two labellers and the decider before any
labelling starts. It contains no labels for any case.

## 1. What the severity label is for
ChangeTwin answers PASS, FAIL or UNKNOWN for each of six rules (PROJECT_SPEC section 3). For a **confirmed
FAIL** only, a small Random Forest adds a priority of High, Medium or Low, so an engineer knows which failure
to look at first (PROJECT_SPEC section 8).

- The label ranks failures. It never changes a verdict. A FAIL stays a FAIL whatever its label.
- PASS and UNKNOWN results are never labelled and never ranked.
- The labels are the training and test data for the model. If they are not made by people, independently,
  the kappa score and the ML evaluation mean nothing.

## 2. What a labeller may look at
For each case, the labeller may read:
- `case.yaml`: the change type (ACL or ROUTE), the target rule and the description;
- `rules.yaml`: each rule's source, destination, service, `expect` (ALLOW or DENY), `priority` and `protected`;
- the old and new config files and the difference between them;
- the `changetwin` `result.json`: the verdict and reason for every rule, and the Batfish facts
  (`diff_flows`, `diff_zones`, `trace_hops`, dispositions).

The labeller must **not** look at: the other labeller's sheet, any model or baseline output, or any
label suggested by a tool or by an AI assistant.

## 3. Properties the rubric uses
Only properties that PROJECT_SPEC defines are used.

| Property | Where it comes from | Values |
|---|---|---|
| Rule priority | `rules.yaml` `priority` | 1, 2 or 3 (3 is the most important) |
| Protected | `rules.yaml` `protected` | yes or no |
| Direction of the failure | `rules.yaml` `expect` | DENY rule broken: traffic that must be blocked now gets through. ALLOW rule broken: traffic that must work is now blocked. |
| Changed flows | `result.json` `batfish.diff_flows` | whole number, 0 or more |
| Zones touched | `result.json` `batfish.diff_zones` | whole number, 0 or more |
| Other failing rules | `result.json` `rules[*].verdict` | how many of the six rules are FAIL in the same case |
| Change type | `case.yaml` `change_type` | ACL or ROUTE |

"Blast radius" in this rubric means the changed flows, the zones touched and the number of failing rules
taken together.

## 4. Level definitions
These are guides for judgement, not a formula. A labeller reads the whole case and chooses the level that
best describes how urgent the failure is.

**High.** The failure breaks a protected rule and has serious consequences: either the rule has the top
priority (3), or the blast radius is wide (several zones touched, or more than one rule failing). In the
abstract: a change that lets blocked traffic reach a protected destination, or that cuts off a protected
service that the network depends on, belongs here when its effect is large or its rule is top priority.

**Medium.** The failure matters but is contained. Typical shapes: a protected rule of lower priority broken
with a narrow blast radius; or a rule that is not protected but has priority 2 or more, or a wide blast
radius.

**Low.** The failure is real but limited: the rule is not protected, its priority is low (1), and the blast
radius is narrow (one zone, few changed flows, no other failing rules).

Open question: the words "wide" and "narrow" have no agreed numbers yet. The labellers and the decider should
agree on them (for example, a number of zones) **before** labelling starts, and write them here. The agreed
numbers must not be chosen by looking at the labelled cases.

## 5. Decision questions (answer in this order)
1. Is this a confirmed FAIL in the `changetwin` result (verdict FAIL, gate checks C1 to C3 passed)? If not,
   stop: the case is not labelled. Tell the case owner, because every one of the 90 violation cases is
   expected to be FAIL.
2. Is the broken rule protected?
3. What is the broken rule's priority (1, 2 or 3)?
4. Which way did the rule break: did blocked traffic get through (DENY rule), or was needed traffic cut off
   (ALLOW rule)? Write down which, in the note column.
5. How wide is the blast radius: how many flows changed, how many zones were touched, and do other rules fail
   in the same case?
6. Using the definitions in section 4, which level fits best?
7. Are you sure? If not, apply the rules in section 6 and write a short note.

## 6. Ties and uncertain cases
- **Between two levels:** choose the higher level and write "tie: <level> or <level>" in the note. A missed
  serious failure costs more than an over-ranked small one.
- **Unsure for another reason:** still choose exactly one level. Write the reason in the note. Never leave a
  label blank and never write two labels.
- **The case looks wrong** (for example, the FAIL itself seems mistaken, or the description does not match
  the configs): do not label it. Report it to the case owner. The expected verdict is changed only through
  `cases/<group>/LOG.md` with trace evidence, never by the labeller.
- **Several rules fail in one case:** see the open question in section 8.

## 7. Labelling procedure
1. The labellers are **A: Jahanzaib** and **B: Owais** (`docs/PHASES.md`, Phase 4). The decider is
   **Huzaifa**.
2. Before labelling, all three read this rubric, agree the open questions in section 4 and section 8, and
   freeze the rubric version (its git commit is written on each label sheet).
3. Claude Code builds an empty label sheet: one row per FAIL case with the case id and empty `label` and
   `note` columns. It never fills, suggests or pre-fills a label.
4. Each labeller fills their own copy alone, without talking about individual cases, and commits it
   themselves.
5. Cohen's kappa is computed on the two sheets (`ml/kappa.py`). The target is at least 0.60.
6. If kappa is below 0.60, the rubric is revised and labelling is redone (Phase 4 exit gate). The first
   kappa is still reported.
7. For every case where A and B disagree, the decider chooses the final label and writes their name and a
   one-line reason. The decider does not change cases where A and B agree.
8. Only humans record labels. A label written by a tool or an AI assistant makes the dataset invalid and must
   be removed.

## 8. Open questions for the reviewers
- Open question: is the unit of labelling the case (one label per case) or each FAIL rule entry in
  `result.json`? PROJECT_SPEC section 8 says "label the 90 FAIL cases", but at run time the model "adds a
  priority to FAIL results", and `result.json` has a `priority` field per rule. If a case can have more than
  one FAIL rule, the two readings differ.
- Open question: if one label per case, which rule's properties decide it when several rules fail: the target
  rule from `case.yaml`, or the most serious failing rule?
- Open question: should a DENY rule broken (blocked traffic gets through) count as more serious than an ALLOW
  rule broken (needed traffic cut off) at the same priority? The spec does not say. The draft leaves it to
  judgement.
- Open question: the numbers behind "wide" and "narrow" (section 4).

## 9. Worked examples (properties only, no levels)
These examples were added in Phase 1 task 7 by Claude Code (agent `jahanzaib-m4`). They show **how to read
the properties** and walk through the decision questions of section 5. Each one is an abstract situation
described only by its properties: no case, no case id, no network, no device or zone name.

**None of them gives a level.** Each stops at question 6 with "Level: chosen by the labeller". This is on
purpose: an example level written by a tool would bias both labellers in the same direction and make the
kappa meaningless (section 7, step 8; CLAUDE.md "Human-only work"). If the labellers and the decider want
examples with levels, they write them themselves, using made-up situations, before labelling starts.

Where each property is found (since ADR 0004, `result.json` carries checked copies of the rule fields):
`rules[*].rule_priority` and `rules[*].protected` (copies of `rules.yaml` `priority` and `protected`),
`rules[*].expect`, `rules[*].verdict`, `rules[*].batfish.diff_flows`, `rules[*].batfish.diff_zones`, and the
top-level `change_type`.

### Example 1: properties that all point the same way
- Properties: `expect` DENY; `protected` yes; `rule_priority` 3; `diff_flows` many (more than the agreed
  "wide" number); `diff_zones` several; one other rule in the same result is also FAIL; `change_type` ACL.
- Q1: FAIL in the `changetwin` workflow, C1 to C3 all `pass`: it is labelled.
- Q2: protected. Q3: priority 3. Q4: DENY rule broken, so traffic that must be blocked now gets through;
  write "DENY broken" in the note.
- Q5: wide on every measure: many flows, several zones, and a second failing rule.
- Q6: compare these answers with the definitions in section 4. **Level: chosen by the labeller.**
- Q7: if sure, no tie note is needed.

### Example 2: properties that all point the other way
- Properties: `expect` ALLOW; `protected` no; `rule_priority` 1; `diff_flows` 1; `diff_zones` 1; no other
  rule FAIL; `change_type` ROUTE.
- Q1: labelled. Q2: not protected. Q3: priority 1. Q4: ALLOW rule broken, so traffic that must work is now
  cut off; write "ALLOW broken" in the note.
- Q5: narrow on every measure.
- Q6: compare with section 4. **Level: chosen by the labeller.**

### Example 3: properties that pull in different directions
- Properties: `protected` yes; `rule_priority` 1; `diff_flows` many; `diff_zones` 1; no other rule FAIL.
- Q2 and Q3 pull apart: the rule is protected, but its priority is the lowest.
- Q5 is mixed: many flows, but in a single zone. The agreed meaning of "wide" (section 4 open question)
  decides whether this counts as wide; that is why the number must be agreed **before** labelling.
- Q6: the labeller chooses exactly one level. **Level: chosen by the labeller.**
- Q7: if two levels seem equally right, section 6 applies: choose the higher of the two and write
  "tie: `<level>` or `<level>`" in the note, with the two levels you hesitated between. Never leave the label
  blank and never write two labels.

### Example 4: a result that is not labelled
- Properties: the target rule's verdict is UNKNOWN, because C3 failed (a related config warning).
- Q1: not a confirmed FAIL, so the question list stops here. No label is written. Tell the case owner,
  because every violation case is expected to be FAIL.

### Example 5: a case that looks wrong
- Properties: verdict FAIL with C1 to C3 `pass`, but the rule that fails has nothing to do with the lines
  the diff changed, and the description names a different rule.
- Do not label it. Report it to the case owner. The expected verdict is changed only through
  `cases/<group>/LOG.md` with trace evidence, never by the labeller (section 6).

### Example 6: more than one rule fails
- Properties: two rule entries are FAIL in one result: one protected with priority 2, one not protected
  with priority 3.
- Which entry decides the label (or whether each entry gets its own label) is the open question in section 8.
  It must be answered before labelling; until then this example has no single path through the questions.
