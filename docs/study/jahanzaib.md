# Study guide: Jahanzaib (M4 Failure Ranking and Evaluation)

Written with Claude Code (agent `jahanzaib-m4`) on 1 Dec 2026, during Phase 0. It explains what exists and what
is planned, so that Jahanzaib can defend M4 in the viva. It is a study aid, not a record of learning: the
confirmation that Jahanzaib has studied each merged pull request goes in `docs/learning/jahanzaib.md`, written
by Jahanzaib only.

**This guide contains no severity labels.** It names no case, gives no level for any case, and the worked
examples use made-up counts that belong to no case (CLAUDE.md, "Human-only work").

Sources: `CLAUDE.md`, `docs/PROJECT_SPEC.md` (sections 3, 7, 8 and 9), `docs/PHASES.md`, `PROMPTS.md`
(Prompt 8), `ml/rubric.md`, `ml/features.md`, `docs/batfish_notes.md` (trace_length section), PR #4 and
issues #5, #7 and #11. Section (h) adds ADRs 0008 and 0009 (1 Dec 2026). Prompt 8 packs for PRs #4 and #19 are in
`docs/study/prompt8/`.

## Status key

| Mark | Meaning |
|---|---|
| **Merged** | in `main` now |
| **Planned** | fixed by PROJECT_SPEC or PHASES, but no code or file exists yet |
| **Open** | a question that still needs a team decision |

---

## (a) Jahanzaib's role

Jahanzaib (2023F-BCNS-027) owns **M4 Failure Ranking and Evaluation**.

- **Ranking.** For every rule that ChangeTwin reports as a confirmed FAIL, M4 adds a priority: High, Medium
  or Low. It never changes a verdict.
- **Evaluation.** M4 also produces the project's final numbers: `results/summary.csv`, the charts and the
  error analysis, reproducible with `nox -s evaluate` (Phase 5, together with Hasan).
- **Labeller A.** Jahanzaib is one of the two people who label the 90 FAIL cases by hand (labeller B is Owais,
  the decider is Huzaifa). Claude Code only builds the empty label sheet and computes kappa.

Files M4 owns (CODEOWNERS and the agent definition):

| File | What it is | Status | Phase |
|---|---|---|---|
| `ml/rubric.md` | how humans choose High/Medium/Low | Merged (draft, PR #4) | 0, examples in 1 |
| `ml/features.md` | the 8 features, sources and rules | Merged (draft, PR #4) | 0 |
| `ml/README.md` | package purpose | Merged (scaffold, PR #8) | 0 |
| `ml/train.py` | Random Forest training and fold evaluation | Planned | dry run in 1, real in 4 |
| `changetwin/features.py` | builds one feature row from a result | Planned | 2 |
| `ml/baseline.py` | rule-based baseline | Planned | 2 |
| `tools/run_eval.py` | runs the evaluation | Planned | dry run in 3, final in 5 |
| label sheet template, `ml/kappa.py` | empty sheet, agreement score | Planned | 4 |
| `tools/build_ml_table.py` | builds the training table | Planned | 4 |
| `ml/model.joblib` + SHA-256 | the trained model | Planned | 4 |
| `changetwin/ranking.py` | loads the model after a hash check, adds priority | Planned | 4 |
| `results/summary.csv`, charts, error analysis | final numbers | Planned | 5 |

Each phase ends with a knowledge check: Jahanzaib runs Prompt 8 from `PROMPTS.md` on each of his merged pull
requests and writes the confirmation in his own words in `docs/learning/jahanzaib.md`.

---

## (b) The project in one page

**Problem.** Batfish can analyse Cisco IOS configs and say whether a proposed change breaks a rule such as
"guest must not reach payroll". But Batfish can give a result that looks safe when an input was missing or
not understood:

1. **A device file is missing.** Batfish cannot follow traffic past it. The flow ends as `INSUFFICIENT_INFO`,
   which Batfish groups with failure outcomes such as `DENIED_IN`. For a DENY rule this looks like PASS.
2. **An expected link is missing** from the files. Same effect.
3. **A relevant command is not understood.** Batfish lists it in `parseWarning`, separately from the
   reachability answer, so it is easy to miss.

**What ChangeTwin does.** For each of six named rules (R1 to R6, PROJECT_SPEC section 3) it answers PASS, FAIL
or UNKNOWN with a reason. A **coverage gate** (M3) checks, per rule, that every device (C1), link (C2) and
config block (C3) the rule depends on was present and understood. If not, the answer is UNKNOWN, never PASS.
Warnings outside the rule's dependency set are listed as unrelated (C4) and do not change the verdict.

**Modules.**

| Module | Owner | Job |
|---|---|---|
| M1 Input & Inventory | Owais | parse config blocks, inventory, dependency sets |
| M2 Batfish + M3 Coverage Gate | Hasan | run Batfish, gate C1 to C4, verdicts, pipeline, CLI |
| M4 Ranking + Evaluation | Jahanzaib | severity ranking of FAILs, evaluation numbers |
| M5 Report & Integration | Huzaifa | schemas, API, web app, Docker, CI, release |

**Data.** Three fictional lab networks (T1 with 5 devices, static routing; T2 with 7 devices, OSPF; T3 with
8 devices, two sites joined by a WAN). 150 scripted cases, 50 per network: 90 violations (45 ACL, 45 route,
expected FAIL), 30 incomplete-input cases (expected UNKNOWN) and 30 safe changes (expected PASS).

**Three workflows compared.** `batfish_only` (accept Batfish as it is), `any_warning` (UNKNOWN if any warning
anywhere) and `changetwin` (the gate).

**Targets (PROJECT_SPEC section 9, due 15 Jun 2027).**
- 0 false PASS on the 30 incomplete-input cases.
- At least 86 of 90 violations reported FAIL.
- At least 27 of 30 safe changes reported PASS, including at least 9 of the 10 with an unrelated warning.
- Random Forest macro-F1 at least 0.10 above the baseline on held-out topologies. **This one is M4's.**

**Scope lock.** Fictional labs only, no real devices, Cisco IOS only, ACL and static/OSPF routing only. No
NAT, VPN, user accounts or cloud.

**Where we are.** Phase 0 (Setup & foundations), due 7 Dec 2026. M4's Phase 0 task (rubric and feature drafts)
is merged as PR #4.

---

## (c) How M4 works and will work

### c.1 Only confirmed FAILs are ranked (fixed by spec; Merged in the rubric and features drafts)

- A rule verdict of PASS or UNKNOWN gets no feature row, no label and no priority. The `priority` field in
  `result.json` stays `null` for them.
- A "confirmed FAIL" is a FAIL in the `changetwin` workflow, which means the gate checks C1 to C3 passed, so
  Batfish's answer was trusted.
- The model **never changes a verdict and never trains at run time** (PROJECT_SPEC section 8). It only adds
  a priority. This keeps the safety logic (the gate) fully deterministic and explainable, and keeps the ML
  out of the safety decision.

Why rank at all? An engineer with several FAILs needs to know which one to look at first. Ranking is a help
for attention, not a safety check.

### c.2 The eight features (fixed by spec; definitions Merged as a draft in `ml/features.md`)

| # | Feature | Source | Type |
|---|---|---|---|
| 1 | `rule_priority` | `rules.yaml` `priority` of the failing rule | int 1, 2, 3 |
| 2 | `protected_hit` | `rules.yaml` `protected` | 0/1 |
| 3 | `affected_flows` | `result.json` `batfish.diff_flows` | int ≥ 0 |
| 4 | `affected_subnets` | `result.json` `batfish.diff_zones` | int ≥ 0 |
| 5 | `change_acl` | change type (ACL = 1, ROUTE = 0) | 0/1 |
| 6 | `trace_length` | `result.json` `batfish.trace_hops` | int ≥ 0 |
| 7 | `coverage_ratio` | non-UNKNOWN rules ÷ 6 | float 0 to 1 |
| 8 | `unknown_rules` | number of UNKNOWN rules | int 0 to 5 |

Key rules from `ml/features.md`:
- Features come only from data that exists at run time. The case id, `category`, `expected`, the description
  and the label sheet are **never** features. That is the main guard against leakage.
- Missing values stop feature building with an error. Nothing is filled with 0 or a default, because a
  silent 0 for `affected_flows` would make a failure look small.
- `coverage_ratio` = (6 − `unknown_rules`) ÷ 6, so features 7 and 8 carry the same information. The spec lists
  both and they are kept. On violation cases the inputs are complete, so both may be almost constant; that is
  a finding to report, not a reason to change the feature set.
- `trace_length` is now defined by M2 in `docs/batfish_notes.md` (Merged in PR #10): the **largest
  `len(trace.hops)`** over every trace of every flow from the rule's `reachability` queries (the `SUCCESS` and
  `FAILURE` runs together) on the **new snapshot**; a hop is one device; 0 if there is no trace. Reasons: the
  change exists only in the new snapshot; "largest" does not depend on row or trace order; 0 only happens for
  rules that could not be analysed, and those are never FAIL. Copying this into `ml/features.md` is issue #11.

### c.3 The rule-based baseline (Planned, Phase 2, `ml/baseline.py`)

- **Score** = `rule_priority` × `affected_flows`.
- Two cut-offs turn the score into a level: score ≥ upper cut-off gives High, score ≥ lower cut-off gives
  Medium, otherwise Low.
- The cut-offs are **fitted on the training folds only**, never on the held-out topology. Fitting them on all
  the data would let the baseline peek at the test set, and the comparison with the Random Forest would be
  unfair in the baseline's favour.
- Open: how the cut-offs are fitted is not fixed by the spec. One honest option is to try every pair of
  candidate cut-offs taken from the training scores and keep the pair with the best training macro-F1. The
  method must be written down in `ml/baseline.py` before the labels exist.

Why have a baseline at all? A model is only worth its complexity if it beats a simple rule that an engineer
could write by hand. The baseline is that rule.

### c.4 The Random Forest (fixed by spec; Planned, Phase 4, `ml/train.py`)

`RandomForestClassifier(n_estimators=100, max_depth=4, random_state=42)`.

- **What it is.** 100 decision trees. Each tree is trained on a bootstrap sample of the rows (random rows
  drawn with replacement) and, at each split, looks at a random subset of the features. The forest predicts
  the class most trees vote for (scikit-learn averages the trees' class probabilities).
- **`max_depth=4`.** Each tree asks at most four questions on a path. With 90 rows, deeper trees would
  memorise individual rows. The cap keeps the model simple.
- **`random_state=42`.** Fixes the randomness, so `nox -s train evaluate` gives the same numbers every time.
- **Why a Random Forest:**
  - *Small data.* 90 rows and 8 features is a tiny tabular dataset. Forests work well on small tabular data
    and averaging many trees lowers variance compared with one tree.
  - *No scaling needed.* Trees split on thresholds, so integers, 0/1 flags and a ratio can be mixed as they
    are.
  - *Interpretability.* Each tree is a set of readable if/then questions, and the forest gives feature
    importances, so we can say which inputs drive the ranking.
  - *Feature importance.* `feature_importances_` (mean decrease in impurity) is cheap. It is biased towards
    features with many distinct values (such as `affected_flows`), so permutation importance on the held-out
    fold is a fairer check. Open: which one the report uses.
- **The settings are fixed.** There is no hyperparameter tuning. That also removes a leakage route: nobody can
  tune on the test topology.

### c.5 Class imbalance (Open; needs watching in Phase 4)

- The three levels may not be equally common. The rubric's tie rule ("between two levels, choose the higher")
  may push labels upwards.
- Effects: a model can score high **accuracy** by predicting the common class; a held-out topology may have
  very few rows of one class, or none, which makes that class's F1 unstable or undefined.
- What we do: report class counts per fold, use macro-F1 (below), and report the confusion matrix per fold.
- What we do **not** do without an ADR: add `class_weight="balanced"` or resampling. The spec fixes the model's
  settings; changing them is a design change.
- Open: what `ml/train.py` does when a class is absent from a test fold (for example scikit-learn's
  `zero_division` setting, and whether `labels=[High, Medium, Low]` is passed so all three classes always
  count). This must be decided and written down before results are seen.

### c.6 Leave-one-topology-out (fixed by spec; Planned)

Three folds:

| Fold | Train on | Test on |
|---|---|---|
| 1 | T2 + T3 | T1 |
| 2 | T1 + T3 | T2 |
| 3 | T1 + T2 | T3 |

Why not a random train/test split? Cases from the same network share devices, address plan, paths and
mutation patterns. With a random split, near-copies of a test case would sit in the training set, and the
score would measure memory of that network, not ranking skill. Holding out a whole network asks the honest
question: does the model work on a network it has never seen?

What stays the same: the six rule ids and their priorities are the same in all three networks, and the case
generator uses the same mutation types. So the held-out network is not fully independent. That is a
limitation to state in the report.

The deployed model is trained on all 90 rows after evaluation. The reported scores come from the three folds,
never from the deployed model scored on its own training data.

### c.7 Macro-F1 (fixed by spec)

For each class: precision = TP ÷ (TP + FP), recall = TP ÷ (TP + FN), F1 = 2 × P × R ÷ (P + R).
**Macro-F1** is the plain average of the three per-class F1 scores. Every class counts equally, however rare.

Made-up example (25 abstract rows, three classes X, Y, Z; rows are the truth, columns the prediction):

| | pred X | pred Y | pred Z | total |
|---|---|---|---|---|
| true X | 8 | 2 | 0 | 10 |
| true Y | 3 | 4 | 3 | 10 |
| true Z | 0 | 1 | 4 | 5 |

- X: P = 8/11 = 0.727, R = 8/10 = 0.800, F1 = 0.762
- Y: P = 4/7 = 0.571, R = 4/10 = 0.400, F1 = 0.471
- Z: P = 4/7 = 0.571, R = 4/5 = 0.800, F1 = 0.667
- Macro-F1 = (0.762 + 0.471 + 0.667) ÷ 3 = **0.633**. Accuracy = 16/25 = 0.64.

Why macro-F1 and not accuracy: imagine 70% of rows are X and a "model" always predicts X. Accuracy is 0.70.
F1 for X is 2 × 0.70 × 1 ÷ 1.70 = 0.82, F1 for Y and Z is 0, so macro-F1 = 0.27. Macro-F1 exposes the useless
model; accuracy hides it.

What macro-F1 hides:
- It treats the classes as unordered. Mistaking High for Low counts the same as High for Medium, although the
  first is much worse. The confusion matrix shows this; macro-F1 does not.
- A class with very few rows can swing the score a lot.
- An average over three folds hides how different the folds are. Report each fold.
- It says nothing about which features drove the result.

### c.8 The ≥ 0.10 margin (fixed by spec, Objective 4)

The target is: Random Forest macro-F1 at least 0.10 above the baseline on held-out topologies.

- 0.10 is a clear practical gap. With 90 rows, small differences such as 0.02 are within noise.
- Open: the spec does not say whether the margin is on the mean of the three folds, on each fold, or on all
  held-out predictions pooled. This must be fixed (in writing, before the labels exist) so the result cannot
  be chosen afterwards. A reasonable plan is to report all three and name one as the target in advance.
- If the target is missed, it is reported as missed (PROJECT_SPEC section 9). A small model that does not beat
  a simple rule is a valid finding.

### c.9 Cohen's kappa and two independent labellers (fixed by spec; Planned, `ml/kappa.py`)

Two members label the 90 FAIL cases independently with `ml/rubric.md`. Kappa measures how much they agree
beyond what chance alone would give.

**Formula.** κ = (p_o − p_e) ÷ (1 − p_e)
- p_o = observed agreement = share of items where both labellers chose the same level.
- p_e = agreement expected by chance = Σ over levels of (share of A's labels at that level × share of B's
  labels at that level).
- κ = 1 is perfect agreement; κ = 0 is no better than chance; κ < 0 is worse than chance.

**Interpretation** (Landis and Koch, 1977, a common guide): below 0 poor, 0.00 to 0.20 slight, 0.21 to 0.40
fair, 0.41 to 0.60 moderate, 0.61 to 0.80 substantial, 0.81 to 1.00 almost perfect. The project target
**κ ≥ 0.60** is the edge of "substantial".

**Why it matters.** The labels are both the training data and the answer key. If two careful people cannot
agree on a level, the label is partly noise, and no model can be expected to learn it. Kappa tells us whether
the rubric gives a repeatable answer. It needs two labellers working **alone**: if they discuss cases, the
agreement is copied, not independent, and kappa is inflated. A label written by a tool or an AI assistant
makes kappa and the ML evaluation meaningless, which is why CLAUDE.md forbids it.

**What happens if κ < 0.60** (rubric section 7 and the Phase 4 exit gate): the rubric is revised and labelling
is redone. The first kappa is still reported. Disagreements are then resolved by the decider (Huzaifa), who
writes a name and a one-line reason for each; agreed cases are left alone.

Open: plain (unweighted) Cohen's kappa or a weighted kappa? Weighted kappa gives partial credit for adjacent
levels (High vs Medium), which suits ordered levels. The spec says "Cohen's kappa", which usually means
unweighted. Decide and write it in `ml/kappa.py` before labelling; it may be useful to report both.

The worked example is in section (e).

### c.10 The model hash check (fixed by CLAUDE.md; Planned, Phase 4, `changetwin/ranking.py`)

- `ml/train.py` saves `ml/model.joblib` and records its SHA-256 at training time.
- `changetwin/ranking.py` computes the SHA-256 of the file and compares it with the recorded value **before**
  calling `joblib.load`. On a mismatch it refuses to load and raises a custom error from
  `changetwin/errors.py`.
- Why: joblib files are pickles, and unpickling can run arbitrary code. The check makes sure the file is
  exactly the one the team trained. The model is loaded only from the repository, never from an upload.
- The Phase 4 exit gate requires "the model hash is checked when it loads", with a test that a changed file is
  refused.

### c.11 What is merged and what is planned (summary)

| Item | Status |
|---|---|
| Rubric draft, feature draft (`ml/rubric.md`, `ml/features.md`) | Merged, PR #4 |
| `trace_length` definition (`docs/batfish_notes.md`) | Merged, PR #10 (Hasan) |
| Learning log file `docs/learning/jahanzaib.md` | Merged (empty table), PR #16 |
| Rubric examples, `train.py` dry run on synthetic rows | Planned, Phase 1 |
| `changetwin/features.py`, `ml/baseline.py` | Planned, Phase 2 |
| `tools/run_eval.py` dry run | Planned, Phase 3 |
| Label sheet, human labelling, `ml/kappa.py`, `ml/train.py`, model + SHA-256, `ranking.py` | Planned, Phase 4 |
| Final rerun, `results/summary.csv`, charts, error analysis | Planned, Phase 5 |

---

## (d) PR #4 explained: the rubric and features drafts

PR #4, `[Jahanzaib · M4] docs(m4): add severity rubric and feature drafts`, merged in Phase 0 (task 9). It
added `ml/rubric.md` and `ml/features.md` and logged the work in `docs/ai_usage.md`. It contains no code, no
labels and no worked examples.

### d.1 `ml/rubric.md` section by section

1. **Purpose.** The label ranks confirmed FAILs only and never changes a verdict.
2. **What a labeller may look at.** `case.yaml` (change type, target rule, description), `rules.yaml`, the old
   and new configs and their difference, and the `changetwin` `result.json`. **Not allowed:** the other
   labeller's sheet, any model or baseline output, any label suggested by a tool or an AI.
3. **Properties used.** Only spec-defined ones: rule priority, protected, direction (DENY rule broken means
   blocked traffic now gets through; ALLOW rule broken means needed traffic is cut off), changed flows, zones
   touched, other failing rules, change type. "Blast radius" = flows + zones + other failing rules together.
4. **Level definitions.** Guides for judgement, not a formula. High: protected rule broken with top priority
   or wide blast radius. Medium: matters but contained. Low: not protected, priority 1, narrow blast radius.
5. **Decision questions,** answered in order: confirmed FAIL? protected? priority? direction? blast radius?
   which level fits? sure?
6. **Ties and uncertain cases.** Between two levels choose the higher and note "tie". Never leave blank or give
   two labels. If the case itself looks wrong, do not label it; report it to the case owner.
7. **Procedure.** A: Jahanzaib, B: Owais, decider: Huzaifa. Freeze the rubric (git commit on each sheet).
   Claude Code builds an empty sheet only. Each labeller works alone and commits their own sheet. Kappa
   target 0.60; below it, revise and redo. The decider settles disagreements only.
8. **Open questions** (below).
9. **Examples.** Only the labellers may write examples, using made-up situations that are not among the 150
   cases. Claude Code writes none, because an example for a real or realistic case would bias both labellers.

Why the rubric uses words, not a formula: if the level were a formula of the features, the model would only
relearn the formula and the human labels would add nothing. The rubric asks for human judgement, guided by
the same properties the model sees.

### d.2 `ml/features.md` structure

For each of the 8 features: source field, type, range, missing-value rule and a leakage note (see c.2). Two
general rules: one feature row per confirmed FAIL only, and no feature from the case id, category, expected
verdict, description or labels.

### d.3 Open questions and where they are tracked

| Open question | File | Tracked in | Owner |
|---|---|---|---|
| Unit of labelling: one label per case, or per FAIL rule entry? | rubric §8, features "General" | not yet an issue; decide with labellers before labelling | Jahanzaib, Owais, Huzaifa |
| If one label per case, which failing rule decides it? | rubric §8 | same as above | same |
| Is a broken DENY rule more serious than a broken ALLOW rule at the same priority? | rubric §8 | rubric review before labelling | labellers + decider |
| Numbers behind "wide" and "narrow" | rubric §4 | rubric review; fixed before labelling, not by looking at cases | labellers + decider |
| `protected_hit`: failing rule protected, or any protected rule failing? | features §2 | issue #11 (update after #7) | Jahanzaib |
| A FAIL with `diff_flows` = 0: allowed or an error? | features §3 | not yet an issue; check with Hasan when real results exist | Jahanzaib, Hasan |
| "subnets" vs zones (one subnet per zone) | features §4 | stays true while the address plan has one subnet per zone | Jahanzaib |
| Where does `change_acl` come from for a user upload with no `case.yaml`? Both ACL and route changed? | features §5 | **issue #5** (Owais M1, Huzaifa M5); decided in Phase 0 task 6 | Owais, Huzaifa |
| What exactly is `trace_hops`? | features §6 | issue #6, **answered** in PR #10 (`docs/batfish_notes.md`); copy into features.md via **issue #11** | Hasan, then Jahanzaib |
| `coverage_ratio` almost constant on violation cases | features §7 | report as a finding | Jahanzaib |
| `coverage_ratio` and `unknown_rules` are redundant | features §8 | mention in the report | Jahanzaib |
| Should `result.json` carry the rule's priority and protected flag? | features "General" | **issue #7** (Huzaifa, `schema.py`), decided in Phase 0 task 6 | Huzaifa |

Issue #11 is the follow-up for Jahanzaib: once the formats PR (Phase 0 task 6) is merged, update features 1, 2,
5 and 6 in `ml/features.md` to match the decisions from #5, #6 and #7 and remove the answered questions.

---

## (e) Worked kappa calculation (made-up counts only)

These numbers are invented. Two raters, "Rater 1" and "Rater 2", sort 50 abstract items into three categories
X, Y and Z. They are not ChangeTwin cases and X, Y, Z are not tied to any severity level.

### Example 1

Rows are Rater 1, columns are Rater 2.

| | R2: X | R2: Y | R2: Z | Row total |
|---|---|---|---|---|
| **R1: X** | 14 | 3 | 1 | 18 |
| **R1: Y** | 2 | 12 | 3 | 17 |
| **R1: Z** | 1 | 2 | 12 | 15 |
| **Column total** | 17 | 17 | 16 | 50 |

1. Observed agreement: the diagonal. p_o = (14 + 12 + 12) ÷ 50 = 38 ÷ 50 = **0.760**.
2. Chance agreement: for each category, (row total × column total) ÷ N².
   - X: 18 × 17 = 306
   - Y: 17 × 17 = 289
   - Z: 15 × 16 = 240
   - p_e = (306 + 289 + 240) ÷ 2500 = 835 ÷ 2500 = **0.334**
3. κ = (0.760 − 0.334) ÷ (1 − 0.334) = 0.426 ÷ 0.666 = **0.640**.

Reading: 0.64 is "substantial" and just above a 0.60 target.

### Example 2: high agreement, low kappa

| | R2: X | R2: Y | R2: Z | Row total |
|---|---|---|---|---|
| **R1: X** | 40 | 3 | 1 | 44 |
| **R1: Y** | 2 | 1 | 0 | 3 |
| **R1: Z** | 1 | 0 | 2 | 3 |
| **Column total** | 43 | 4 | 3 | 50 |

- p_o = (40 + 1 + 2) ÷ 50 = 43 ÷ 50 = **0.860**
- p_e = (44 × 43 + 3 × 4 + 3 × 3) ÷ 2500 = (1892 + 12 + 9) ÷ 2500 = 1913 ÷ 2500 = **0.765**
- κ = (0.860 − 0.765) ÷ (1 − 0.765) = 0.095 ÷ 0.235 = **0.404** ("moderate", below 0.60)

Lesson: the raters agree 86% of the time, but almost everything is X, so chance alone would give 76.5%. Kappa
removes that chance part and shows that they rarely agree on the uncommon categories. This is why the project
uses kappa and not "percent agreement", and why class imbalance matters for the labels too.

How to check it in code (when `ml/kappa.py` exists): `sklearn.metrics.cohen_kappa_score(a, b)`, where `a` and
`b` are the two raters' lists in the same item order. Adding `weights="linear"` or `"quadratic"` gives the
weighted version.

---

## (f) Viva question bank

Model answers are short. Say them in your own words.

### ML basics

1. **What is a Random Forest?**
   Many decision trees, each trained on a random bootstrap sample of rows and a random subset of features at
   each split. The forest combines their votes. Averaging many varied trees reduces the variance of a single
   tree.

2. **Why did you choose a Random Forest?**
   The data is small and tabular (90 rows, 8 features). Forests do well there, need no feature scaling, are
   hard to overfit with a depth cap, and give feature importances so we can explain the ranking.

3. **Why not deep learning?**
   A neural network needs far more data than 90 rows; it would overfit and be hard to explain. The features are
   eight hand-made numbers, not images or text, so there is nothing for deep learning to learn that a tree
   cannot. It would add complexity without benefit.

4. **Why not a single decision tree, or logistic regression?**
   A single tree is very unstable on 90 rows: a few changed rows can change the whole tree. Logistic regression
   assumes a linear relation and needs scaling; the features include thresholds (priority 3, protected yes)
   that trees handle naturally. The spec fixes the Random Forest; the baseline gives the simple comparison.

5. **What do `n_estimators=100`, `max_depth=4` and `random_state=42` do?**
   100 trees; each tree at most four levels deep, which limits memorising; a fixed random seed so results are
   reproducible.

6. **How do you explain a prediction?**
   Feature importances show which inputs matter overall. For one prediction we can show the feature values and
   the class probabilities. Impurity importance favours features with many values, so permutation importance on
   the held-out fold is a fairer check.

7. **What is overfitting and how do you limit it?**
   Learning the training rows instead of the pattern. Limits: depth 4, averaging 100 trees, no tuning on test
   data, and evaluation only on a network the model has not seen.

8. **Does the model ever change a verdict?**
   No. It only fills the `priority` field of a confirmed FAIL. PASS, FAIL and UNKNOWN come from Batfish and the
   coverage gate. The model also never trains at run time.

### Evaluation

9. **What is macro-F1?**
   The average of the F1 score of each class, each class weighted equally. F1 is the harmonic mean of precision
   and recall.

10. **Why macro-F1 and not accuracy?**
    With uneven classes, a model that always predicts the common class can have high accuracy and be useless.
    Macro-F1 punishes it because the other classes score 0.

11. **What does macro-F1 hide?**
    It ignores order (High mistaken for Low counts like High for Medium), it is unstable for rare classes, the
    fold average hides differences between folds, and it gives no reason for the errors. We report the
    confusion matrix and per-fold scores too.

12. **What is the baseline and why do you need it?**
    Score = rule priority × affected flows, with two cut-offs for High/Medium/Low. It is the simple rule an
    engineer could write. The model must beat it by at least 0.10 macro-F1 to justify itself.

13. **How are the baseline cut-offs chosen?**
    On the training folds only, never on the held-out network. The exact search method is written in
    `ml/baseline.py` before labels exist.

14. **Why a margin of 0.10?**
    With 90 rows, small gaps are noise. 0.10 is a clear practical improvement and was fixed in the approved
    proposal, before any data existed.

15. **What if the Random Forest does not beat the baseline by 0.10?**
    We report it as missed, with the numbers. It would mean the simple rule is good enough for these networks,
    which is a valid result. We would not change features, settings or folds to reach the target.

16. **How do you make the numbers reproducible?**
    Fixed seed, fixed settings, pinned versions, results saved in `results/`, and `nox -s evaluate` recreates
    every number from them.

### Leakage

17. **What is data leakage?**
    Information that would not be available in real use, or that comes from the test set, getting into
    training or features. It makes scores look better than they really are.

18. **How do you prevent leakage?**
    Features only from run-time data (no case id, category, expected verdict, description or labels);
    leave-one-topology-out folds; baseline cut-offs fitted on training folds only; no hyperparameter tuning at
    all; the labellers never see model or baseline output.

19. **Why train on two topologies and test on the third?**
    Cases from one network are near-copies of each other. A random split would put siblings of a test case in
    training. Holding out a whole network tests whether the ranking works on an unseen network.

20. **Is leave-one-topology-out leakage-free?**
    Not completely. The six rules and their priorities are the same in every network, and the generator reuses
    the same mutation types. We state this as a limitation.

21. **`change_acl` matches the category (ACL or route violation). Isn't that leakage?**
    No. The category is not the label, and the change type is a real input at run time. Where it comes from for
    a user upload is issue #5.

22. **The labellers read `diff_flows`, which is also a feature. Is that leakage?**
    It is by design: the rubric asks humans to judge with the same facts the model gets. The label is still a
    human judgement, not a formula. The risk is that the model just relearns the rubric; that is what we want it
    to do, and the baseline checks whether a simple formula does as well.

### Labelling

23. **Why two independent labellers?**
    One person's labels cannot be checked. Two independent sets show whether the rubric gives a repeatable
    answer, measured by kappa. If they talked about cases, the agreement would be copied and kappa would be
    inflated.

24. **Explain Cohen's kappa.**
    κ = (p_o − p_e) ÷ (1 − p_e): observed agreement minus chance agreement, scaled so 1 is perfect and 0 is
    chance level. The target is 0.60.

25. **What if kappa is below 0.60?**
    Revise the rubric, relabel, and report both the first and the new kappa. We do not drop hard cases or
    change the threshold. A second round has a learning effect, which we state.

26. **Why not let an AI or a script label the cases?**
    The labels would then be a model's opinion, and kappa between a person and a model, or the ML score, would
    mean nothing. CLAUDE.md forbids it: Claude Code only builds an empty sheet and computes kappa.

27. **Jahanzaib built the model and is also a labeller. Is that a bias?**
    It is a risk. Mitigations: the rubric is frozen before labelling, labels are made before any training on
    real labels, the labeller never sees model or baseline output, and the second labeller and the decider
    are independent. We state it as a limitation.

28. **What does the decider do?**
    Huzaifa picks the final label only where A and B disagree, and writes a name and one-line reason. Agreed
    cases are not touched. Kappa is computed on A and B before the decider.

29. **Plain or weighted kappa?**
    The spec says Cohen's kappa. Weighted kappa gives partial credit for adjacent levels. The choice is
    written in `ml/kappa.py` before labelling; reporting both is useful.

### "What if" questions

30. **What if one class is missing from a held-out topology?**
    Its F1 is undefined there. `train.py` passes all three labels and sets `zero_division` explicitly, decided
    in advance, and we report class counts per fold.

31. **What if the classes are very unbalanced?**
    Macro-F1 already exposes it. We report class counts and confusion matrices. Class weights or resampling
    would change the fixed design and need an ADR.

32. **What if a FAIL has a missing feature value?**
    Feature building stops with an error. No zero or default is filled in, because that would hide a bug and
    could make a failure look small.

33. **What if someone replaces `model.joblib` with another file?**
    The SHA-256 check fails and the model is not loaded. This matters because joblib files are pickles, which
    can run code when loaded.

34. **What if a rule is UNKNOWN?**
    It gets no priority. Only confirmed FAILs are ranked. UNKNOWN rules do count in `unknown_rules` and
    `coverage_ratio` for the FAIL rows in the same result.

35. **What if the gate is wrong and a FAIL is really a false FAIL?**
    The ranking does not fix that; it only orders FAILs. A case that looks wrong is not labelled and is reported
    to the case owner; the expected verdict changes only through `cases/<group>/LOG.md` with trace evidence.

### Project level

36. **Why does ChangeTwin say UNKNOWN instead of PASS?**
    Because Batfish can look "safe" when a device file or link is missing, or a command was not understood. The
    gate refuses PASS when an input the rule depends on is missing or not understood.

37. **Why is ML used at all if it does not decide safety?**
    To help an engineer order several real failures. Keeping ML out of the verdict means a model error can
    only mis-order failures, never hide one.

38. **What are your targets and how are they checked?**
    Macro-F1 at least 0.10 above the baseline on held-out topologies, and kappa at least 0.60. The project
    targets are 0 false PASS on 30 incomplete cases, 86 of 90 FAIL, 27 of 30 PASS. All come from `results/` via
    `nox -s evaluate`, and missed targets are reported.

39. **How did you use AI tools, and how do you show you understand the work?**
    Claude Code drafted files under team rules; every merged PR is logged in `docs/ai_usage.md` with a human
    reviewer. After each merged PR I run Prompt 8 and record what I learned, in my own words, in
    `docs/learning/jahanzaib.md`.

40. **Why only fictional lab networks?**
    Scope lock: real devices are out of scope and never touched. Fictional networks let us script 150 cases
    with known expected verdicts written before running.

---

## (g) Limitations and next work

### Limitations to state honestly
- **Small dataset.** 90 labelled rows, roughly 30 per held-out network if the FAIL cases are split evenly.
  Scores will have wide uncertainty; three folds give only three numbers.
- **Synthetic cases.** Scripted mutations on fictional networks. Real changes may look different.
- **Held-out networks are not fully independent.** Same six rules, same priorities, same mutation types.
- **Features may be weak or redundant.** `coverage_ratio` and `unknown_rules` carry the same information and
  may be almost constant on violation cases.
- **Labels are subjective.** Even with κ ≥ 0.60 some labels are noise; the model's ceiling is limited by label
  agreement.
- **Labeller and model builder are the same person** for labeller A.
- **Macro-F1 ignores order** between levels.
- **Fixed settings.** No tuning, by design; another setting might score differently.

### Next work for M4
1. **Issue #11 (Phase 0):** after the formats PR (task 6) merges, update `ml/features.md` with the decisions on
   issues #5 (`change_acl` source), #6 (`trace_length`, already answered in `docs/batfish_notes.md`) and #7
   (priority and protected in Result), and remove the answered open questions.
2. **Before labelling (by Phase 4):** with Owais and Huzaifa, settle the rubric open questions (unit of
   labelling, which rule decides, DENY vs ALLOW, numbers for "wide" and "narrow") and freeze the rubric.
3. **Write down evaluation choices in advance:** how the 0.10 margin is measured (mean, per fold or pooled),
   plain or weighted kappa, the baseline cut-off method, and what happens when a class is missing in a fold.
4. **Phase 1:** rubric examples (written by the labellers, made-up situations only) and a `train.py` dry run on
   synthetic rows.
5. **Phase 2:** `changetwin/features.py` and `ml/baseline.py` with tests.
6. **Phase 3:** `tools/run_eval.py` dry run.
7. **Phase 4:** empty label sheet, human labelling, `ml/kappa.py`, `ml/train.py`, `model.joblib` with SHA-256,
   `changetwin/ranking.py` with the hash check.
8. **Phase 5:** final rerun, `results/summary.csv`, charts and error analysis.
9. **Every phase:** run Prompt 8 on each merged PR and write the row in `docs/learning/jahanzaib.md`.

---

## (h) Enhancements I own (ADRs 0008–0009)

Added 1 Dec 2026 (agent `jahanzaib-m4`). Sources: `docs/adr/0008-coverage-gate-value-evaluation.md`,
`docs/adr/0009-path-visualisation-and-explained-ranking.md` and `docs/study/enhancements.md`. The user (Huzaifa,
team lead) approved both ADRs on 1 Dec 2026. Everything here is **Planned**: no code exists yet. Every number
below is invented for teaching and belongs to no case and to no real run.

| Part | ADR | Phase | My files |
|---|---|---|---|
| With-gate versus no-gate evaluation | 0008 | 4 (on the dataset), 5 (final, frozen engine) | `tools/run_eval.py`, `results/gate_value.csv`, `results/summary.csv`, charts, error analysis |
| Explained ranking (per-tree path contributions, template reasons) | 0009 | 4 | `changetwin/ranking.py` and its tests |

Not mine (named so I can point to the right person): the workflow flag and `run_all.py` (Hasan), the
`mutations` field in `case.yaml` (Owais), the `PriorityExplanation` schema and the web chart (Huzaifa).

### h.1 The with-gate versus no-gate evaluation (ADR 0008)

**The question.** The project claims that plain Batfish can say PASS when an input is missing or not understood,
and that the gate stops this. ADR 0008 measures that claim on the same 150 cases, side by side.

**The workflows.** The "no-gate" mode is not new code. It is the existing `batfish_only` workflow (B1): it
accepts Batfish's answer as it is and can only say PASS or FAIL. `any_warning` (B2) says UNKNOWN when any
warning exists anywhere. `changetwin` is the gate. All three run on the same snapshots, so every case gives three
answers to compare.

**What is scored.** Only the **target rule** of each case: 150 decisions per workflow. The other five rules have
no member-confirmed expected verdict, so scoring them would mean scoring against answers nobody checked. Only
cases with `expected_confirmed_by` set count.

**The confusion matrix.** Rows are the expected verdict, columns the answer. Made-up example: an imaginary set
of 20 cases (6 expected PASS, 8 expected FAIL, 6 expected UNKNOWN) and two imaginary workflows, "plain" and
"gated".

| plain | answered PASS | answered FAIL | answered UNKNOWN |
|---|---|---|---|
| expected PASS | 5 | 1 | 0 |
| expected FAIL | 1 | 7 | 0 |
| expected UNKNOWN | 4 | 2 | 0 |

| gated | answered PASS | answered FAIL | answered UNKNOWN |
|---|---|---|---|
| expected PASS | 4 | 0 | 2 |
| expected FAIL | 0 | 7 | 1 |
| expected UNKNOWN | 0 | 0 | 6 |

Reading it:
- The plain workflow's UNKNOWN column is empty **by design**; that is what B1 looks like.
- **False PASS** = expected FAIL or UNKNOWN, answered PASS (the first column below the top row). Plain:
  1 + 4 = 5. Gated: 0. This is the dangerous error, the one the gate exists to stop.
- **False FAIL** = expected PASS or UNKNOWN, answered FAIL. Plain: 1 + 2 = 3. Gated: 0.
- **Accuracy** = the diagonal ÷ 20. Plain: (5 + 7 + 0) ÷ 20 = 0.60. Gated: (4 + 7 + 6) ÷ 20 = 0.85.
- **False-alarm rate** on the safe cases (expected PASS, answered FAIL or UNKNOWN). Plain: 1 of 6. Gated: 2 of 6.
  The gate is not free: caution costs some safe changes. This number must be shown next to the false PASS.

**The mutation score.** Every case is a fault injected by an operator in `tools/mutations.py` (or a safe change).
A fault-injecting case is one expected FAIL or UNKNOWN (120 of the 150 in the real dataset; 14 of the 20 here).
- **Loose score:** share of fault-injecting cases the workflow did **not** answer PASS, that is, it raised some
  alarm. Plain: (7 + 0) + (2 + 0) = 9 of 14 = 0.643. Gated: 14 of 14 = 1.000.
- **Strict score:** share answered exactly as expected. Plain: 7 + 0 = 7 of 14 = 0.500. Gated: 7 + 6 = 13 of
  14 = 0.929.
- Reported overall **and per operator** (the names come from the generated `mutations` field, never typed by
  hand). Per operator is where the story is: it shows which kind of fault plain Batfish misses, for example a
  "remove a device file" operator.
- The term comes from mutation testing in software: you inject known faults and count how many the checker
  "kills". Here a fault is killed when the workflow does not say PASS.

**The paired test (exact McNemar).** Both workflows answer the same cases, so the data is paired. McNemar uses
only the cases where they disagree on false PASS:
- b = cases where plain gives a false PASS and gated does not; c = the reverse.
- Under "no difference", each disagreement is a coin toss, so p = 2 × P(Binomial(b + c, 0.5) ≤ min(b, c)),
  capped at 1. In Python: `math.comb`, no new dependency.
- Example: b = 5, c = 0. p = 2 × (1 ÷ 2⁵) = 0.0625. With b = 6, c = 0, p = 0.03125.
- Lesson: even 5 against 0 is **not** significant at 0.05. With few disagreements the test has little power.
  That is why ADR 0008 asks for counts as well as percentages, and why we never say "significant" unless the p
  value says so.

**How to present an honest baseline.** This is the part the panel will push on.
1. **Say what the baseline can and cannot do.** B1 can never say UNKNOWN, so on the incomplete-input cases its
   only choices are PASS or FAIL. Part of its false PASS is built in. Say this before the panel does.
2. **Show the fairer cautious baseline too.** `any_warning` can say UNKNOWN. If ChangeTwin beats B1 but
   `any_warning` also has 0 false PASS, the honest story is "the gate matches the cautious baseline on safety
   and has fewer false alarms", which the false-alarm rate on the 10 safe cases with an unrelated warning shows.
3. **Fix the metrics before the run.** The definitions in ADR 0008 were written before any case was run, and
   expected verdicts are written and confirmed before the run. Nothing is tuned afterwards to make the baseline
   look worse or ChangeTwin better.
4. **Report counts with denominators** ("4 of 30"), not just percentages, and every target as met or missed.
5. **Show the cost side.** False FAIL and false alarm for every workflow, not only false PASS.
6. **Error analysis for every ChangeTwin false PASS,** if there is any. The proposed target is 0 on all 150
   cases; a miss is reported as a miss.
7. **State the limits.** 150 scripted cases on three fictional networks; the cases were designed by us to
   exercise the gate, so the gap may be larger than in real use.

### h.2 The explained ranking (ADR 0009)

**The problem.** A priority from the Random Forest comes with no reason. ADR 0009 adds, for every ranked FAIL,
how much each of the eight features pushed the predicted class's probability up or down, the base value, and a
one-line reason from a fixed template. It never changes the priority, the verdict or the model, and it is
computed from the same model whose SHA-256 was checked.

**Per-tree path contributions (the "Saabas" method), step by step.**
1. For one tree, every node holds the class shares of the training rows that reached it. Normalise the node's
   `value` row so it is a probability.
2. Follow the case from the root to its leaf (`children_left`, `children_right`, `feature`, `threshold`).
3. At each split, the probability of the chosen class changes from the parent to the child. Credit that change
   to the feature the parent split on.
4. The leaf probability = the root probability + the sum of the credits. This is exact for one tree.
5. The forest's `predict_proba` is the mean of the 100 trees' leaf probabilities. Average the credits per
   feature over the 100 trees and the root probabilities too: base value + the eight averaged contributions
   = the forest's probability, exactly (before rounding).

**Worked toy example (two trees, made-up numbers, abstract features a, b, c, class X).**

| Tree | Root P(X) | Step 1 | Step 2 | Leaf P(X) |
|---|---|---|---|---|
| 1 | 0.40 | split on a: 0.70 (a +0.30) | split on b: 0.60 (b −0.10) | 0.60 |
| 2 | 0.50 | split on b: 0.45 (b −0.05) | split on c: 0.55 (c +0.10) | 0.55 |

- Forest P(X) = (0.60 + 0.55) ÷ 2 = 0.575. Base value = (0.40 + 0.50) ÷ 2 = 0.45.
- a = 0.30 ÷ 2 = +0.15; b = (−0.10 − 0.05) ÷ 2 = −0.075; c = 0.10 ÷ 2 = +0.05.
- Check: 0.45 + 0.15 − 0.075 + 0.05 = 0.575. Additivity holds, which is what the Hypothesis test checks within
  1e-9.

**A detail to check in Phase 4.** ADR 0009 calls the base value "the training-set share of that class". In
scikit-learn each tree is grown on its own bootstrap sample, so each root holds that sample's class share, and
the forest base value is the **mean of the 100 root shares**. That is close to the training share but not always
equal to it. Additivity holds only with the mean of the root shares. Confirm this with a small experiment when
`ranking.py` is written; if confirmed, ask Huzaifa (the ADR's author) to correct the wording, since I do not edit
that file.
**Resolved by PR #52 (issue #29, 4 Dec 2026).** `ml/experiments/base_value.py` confirmed it on 90 synthetic rows:
with `bootstrap=True` the mean of the root shares adds up to `predict_proba` within 5.6e-16, while the training-set
share is off by up to 0.0097 on all 90 rows (with `bootstrap=False` both agree); ADR 0009 now says "mean of the
trees' root-node class shares".

**TreeSHAP, and why we did not use it.**
- TreeSHAP computes Shapley values for trees: each feature's effect is averaged over **every order** in which the
  features could be added. That gives two guarantees: local accuracy (it adds up, like ours) and
  **consistency** (if the model changes so a feature matters more, its attribution never goes down).
- Path contributions use **one order only**: the order in which the tree happens to split. So they add up, but
  they are not consistent, and credit for an interaction goes to whichever feature the tree split on at the step
  where the jump happened.
- Toy interaction (made up): the target is X only when both a and b are 1; a and b are independent, each 1 half
  the time. Root P(X) = 0.25. A tree that splits a first then b gives: a moves 0.25 to 0.50 (credit +0.25), b
  moves 0.50 to 1.00 (credit +0.50). Shapley gives each +0.375, because a and b play the same role. One order,
  unequal credit.
- **Careful in the viva:** ADR 0009 says the method "can favour features split near the root". In the toy
  example the **lower** split got more credit. The safe statement is: "credit depends on the order of the splits,
  so the method is not consistent; we state this weakness." Read Lundberg, Erion and Lee (2018), "Consistent
  individualized feature attribution for tree ensembles", before the viva, and raise the ADR wording with
  Huzaifa.
  **Resolved by PR #52 (issue #29, 4 Dec 2026):** ADR 0009 now says that a feature's credit depends on the order
  of the splits, so the method is not consistent, and cites Lundberg, Erion and Lee (2018), arXiv:1802.03888.
- Why we still chose path contributions (ADR 0009): **no new dependency** (`shap` pulls in `numba` and
  `llvmlite`, compiled parts that add supply-chain surface, `pip-audit` work and wheel risk on Python 3.12);
  **exact additivity** that a test can check; about **fifty lines** over scikit-learn's public tree arrays; easy to
  explain ("follow each tree, credit each split"). Depth-4 trees over eight features limit how much order can
  matter, and the report names the method and its weakness. We do not claim SHAP's guarantees.

**The output (schema planned by Huzaifa).** `method` = `path_contributions`, `probability`, `base_value`, exactly
eight `contributions` sorted by absolute size then name, each rounded to 4 decimals so golden files are stable,
and `reason`, built from a fixed template and the two largest contributions, with no config text in it. The
schema checks base value + contributions = probability within 0.001 (room for the rounding).

**How it is tested (M4 unit tests, planned).** Hypothesis generates random feature rows for a small forest
trained on synthetic rows (never on labels): additivity within 1e-9 before rounding; the reason names the two
largest contributions; two runs give the identical explanation.

**What the UI must say.** "How the model weighed this case", not "why the failure happened". The root cause
(ADR 0006) answers the second question. A contribution is about the model, not about the network.

### h.3 Viva questions with answers

1. **What exactly is the "no-gate" baseline?**
   The existing `batfish_only` workflow: it takes Batfish's PASS or FAIL as it is and never says UNKNOWN. We did
   not build a fourth workflow that means the same thing.

2. **Isn't comparing against a baseline that can never say UNKNOWN unfair?**
   Partly, and we say so. That is why we also show `any_warning`, which can say UNKNOWN, and report every
   workflow's false-alarm rate. The point is to show what plain Batfish gives an engineer today, on the same
   cases.

3. **Why score only the target rule?**
   Only the target rule has an expected verdict written before the run and confirmed by a named member. The
   other rules' answers would be scored against nothing anyone checked.

4. **What is the difference between the loose and the strict mutation score?**
   Loose: the workflow did not say PASS on a fault case, so it raised some alarm. Strict: it gave exactly the
   expected verdict. A FAIL answer on an incomplete-input case counts for loose but not for strict.

5. **Why McNemar and not a chi-squared test on the two tables?**
   The two workflows answer the same cases, so the samples are paired. McNemar uses only the cases where they
   disagree. We use the exact binomial version because the counts are small.

6. **Your gated workflow has 0 false PASS and the baseline has 5. Is that significant?**
   With 5 disagreements all one way, the exact two-sided p is 0.0625, so not at the 0.05 level. We report the
   counts and the p value as they are, and do not claim significance we do not have.

7. **What would make the gate look bad in this evaluation, and do you report it?**
   False alarms: safe changes called UNKNOWN or FAIL, especially the 10 with an unrelated warning. Yes, the
   false-alarm rate is reported for every workflow next to the false PASS.

8. **How does a per-tree path contribution work?**
   Follow the case down each tree; every split changes the probability of the chosen class; credit that change
   to the split's feature. Average over the 100 trees. Base value plus the contributions equals the forest's
   probability exactly.

9. **What is the base value?**
   The mean over the 100 trees of each root's class share, which is close to the training share of that class.
   It is where the explanation starts before any feature is considered.

10. **Why not TreeSHAP?**
    It needs the `shap` package with compiled dependencies, which adds supply-chain risk. Our method has no new
    dependency, adds up exactly and is easy to test and explain. Its weakness is that it is not consistent:
    credit depends on the order of the splits. We state that and do not claim SHAP's guarantees.

11. **Can the explanation change a priority or a verdict?**
    No. It is computed after the prediction, from the same hash-checked model, and nothing reads it back. The
    verdict comes from Batfish and the gate; the priority from `predict`.

12. **Does a large contribution mean that feature caused the failure?**
    No. It says how the model weighed that feature for this case. What caused the failure is the root cause from
    ADR 0006. The UI words it that way on purpose.

13. **How do you stop the reason text from carrying attacker-controlled text?**
    It is built only from fixed templates and the enum of the eight feature names, never from config text
    (threat model C51). The web app shows it as plain text.

14. **Why round contributions to four decimals, and does that break additivity?**
    Golden files are compared exactly, and tiny floating-point differences would fail CI. Rounding can shift the
    sum by a little, so the schema allows 0.001; the unit test checks 1e-9 before rounding.
