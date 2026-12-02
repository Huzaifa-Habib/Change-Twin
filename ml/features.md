# Ranking features

Status: draft, written with Claude Code (agent `jahanzaib-m4`). Phase 0 task 9 wrote the first version;
Phase 1 task 7 updated features 1, 2, 5 and 6 from the decisions in ADR 0004 (issues #5 and #7) and
`docs/batfish_notes.md` (issue #6), which closes issue #11. It lists the eight features fixed by
PROJECT_SPEC section 8, with their exact names. No other features are used. `changetwin/features.py`
(Phase 2) will build them; until then this file is the reference. The column order used for training is
`FEATURE_NAMES` in `ml/rows.py`, which is the order below.

## Scope
- A feature row is built only for a confirmed FAIL in the `changetwin` workflow. PASS and UNKNOWN results get
  no row and no priority.
- Features come only from data that exists at run time: the change itself and the `changetwin`
  `result.json`. Since ADR 0004 a result is self-contained: every `rules[*]` entry carries copies of the
  rule's `priority` (as `rule_priority`) and `protected`, and the top level carries `change_type`. Nothing
  from the label sheet, `case.yaml` `category`, `expected`, the case id or the description is ever a feature.
- Before building rows from dataset results, `changetwin.schema.check_result_against_rules(result, rules)`
  and `check_result_against_case(result, case)` are run, so the copied fields cannot have drifted from
  `rules.yaml` and `case.yaml`. A result that fails either check gets no row.
- The model and the baseline see the same eight features. The baseline uses two of them:
  score = `rule_priority` × `affected_flows`.

## The eight features

### 1. `rule_priority`
- **Source:** `result.json` `rules[*].rule_priority` of the failing rule entry. It is a copy of the rule's
  `priority` in `rules.yaml` (ADR 0004, `changetwin/schema.py` `RuleResult.rule_priority`), and
  `check_result_against_rules` verifies the copy.
- **Type:** integer.
- **Range:** 1, 2 or 3.
- **Missing value:** cannot happen: the Result schema requires the field and limits it to 1 to 3. If it is
  missing anyway, feature building stops with an error. No default is used.
- **Leakage note:** no leak of the label itself, but the rubric asks labellers to use rule priority, so the
  model can learn part of the rubric from this feature. That is intended: it is a real run-time input.
- Note: this is not the `priority` field in `result.json`. That field is the model's output (High, Medium,
  Low or null). The different name (`rule_priority`) is there to avoid that clash (ADR 0004).

### 2. `protected_hit`
- **Source:** `result.json` `rules[*].protected` of the failing rule entry, a checked copy of the rule's
  `protected` flag in `rules.yaml` (ADR 0004, `RuleResult.protected`).
- **Type:** boolean, stored as 0 or 1.
- **Range:** 0 or 1.
- **Meaning (decided in Phase 1 task 7):** "the failing rule this row describes is protected". It does not
  look at the other rules of the result. Reasons: the other per-rule features (`rule_priority`,
  `affected_flows`, `affected_subnets`, `trace_length`) all describe that one rule entry, so this one does
  too; and the result now carries the flag on each entry, so no second file is needed. If one row per case
  is chosen (open question below), the row describes the rule chosen by that decision, and this feature is
  that rule's flag.
- **Missing value:** cannot happen after schema validation (the field is required). If missing, stop with an
  error.
- **Leakage note:** same as `rule_priority`: the rubric uses it, and it is a real run-time input.

### 3. `affected_flows`
- **Source:** `result.json` `rules[*].batfish.diff_flows` for the failing rule (the number of flows that
  `differentialReachability` reports as changed between old and new).
- **Type:** integer.
- **Range:** 0 or more. No upper limit is set by the spec.
- **Missing value:** a confirmed FAIL means Batfish ran on both snapshots, so the value should exist. If it is
  missing or null, stop with an error and list the case in the error analysis. It is not replaced by 0,
  because 0 would make the failure look small.
- **Leakage note:** no leak; it is a Batfish fact. Labellers may also read it (rubric "blast radius").
- Open question: a FAIL with `diff_flows` = 0 may be possible (for example if the changed flows fall outside
  the query). Should that be allowed, or treated as an error to investigate?

### 4. `affected_subnets`
- **Source:** `result.json` `rules[*].batfish.diff_zones` (the number of zones the changed flows touch).
- **Type:** integer.
- **Range:** 0 or more; in practice at most the number of zones in the inventory.
- **Missing value:** as `affected_flows`: stop with an error, no imputation.
- **Leakage note:** no leak; it is a Batfish fact that labellers may also read.
- Open question: the feature is named "subnets" but its source counts zones. In these networks each zone is
  one subnet, so they match. Confirm that this stays true.

### 5. `change_acl`
- **Source:** `result.json` top-level `change_type` (ADR 0004, `ResultBody.change_type`), with the values
  `ACL`, `ROUTE` or `MIXED`.
  - For a dataset case the result copies `case.yaml` `change_type` (only `ACL` or `ROUTE`), and
    `check_result_against_case` checks the copy.
  - For a user upload, M1 (Owais) derives the value from the old/new config diff in Phase 2: `ACL` if only
    ACL blocks changed, `ROUTE` if only routing blocks changed, `MIXED` if both did (ADR 0004).
- **Type:** boolean, stored as 0 or 1.
- **Mapping (decided in Phase 1 task 7):** `ACL` → 1, `ROUTE` → 0, **`MIXED` → 1**.
- **Why `MIXED` maps to 1.** The feature answers one yes/no question: "did this change touch an ACL?". A
  `MIXED` change did touch an ACL block, so 1 is the true answer and 0 would be false. The other options are
  worse:
  - *Refuse to rank a `MIXED` FAIL.* The FAIL is still reported (the model never changes a verdict), but the
    engineer loses the ranking for exactly the larger changes that most need one.
  - *Add a third value or a second feature.* That changes the eight features fixed by PROJECT_SPEC section 8,
    which needs an ADR, and the model could not learn it anyway: `MIXED` never occurs in the dataset.
  - *Map to 0 (count it as a routing change).* It would be false, and routing changes are not "safer" by any
    rule in the spec.
- **Limit to report.** No training row is `MIXED`, so for an upload with `change_type` `MIXED` the model ranks
  an input it has never seen in that combination. The report (M5) should say so next to the priority; this
  is a proposal for Huzaifa, not built here.
- **Missing value:** the Result schema requires `change_type`; stop with an error if it is missing.
- **Leakage note:** no direct leak. `change_type` matches the category (`acl_violation` or
  `route_violation`) one to one in the FAIL cases, but the category is not a label, so this is acceptable.

### 6. `trace_length`
- **Source:** `result.json` `rules[*].batfish.trace_hops` (`BatfishFacts.trace_hops`).
- **Definition (M2, `docs/batfish_notes.md`, "trace_length definition (issue #6)"):** the **largest
  `len(trace.hops)`** over **every trace of every flow** returned by the rule's `reachability` queries (the
  `SUCCESS` run and the `FAILURE` run together) on the **new snapshot**. A hop is one device in the trace,
  first and last included. If the new snapshot returned no trace for the rule, the value is 0.
- **Why this definition** (from the notes): the change being ranked exists only in the new snapshot; the
  largest value does not depend on row or trace order, so it is deterministic with equal-cost paths; and the
  value changes when a change moves the drop point (3 hops when delivered, 1 when dropped at the first
  router in the recorded experiment), which is the effect the feature should see.
- **Type:** integer.
- **Range:** 0 or more. A confirmed FAIL always has at least one new-snapshot trace, so 0 should not occur
  in a row; if it does, list the case in the error analysis.
- **Missing value:** stop with an error, no imputation.
- **Leakage note:** no leak; it is a Batfish fact.

### 7. `coverage_ratio`
- **Source:** `result.json` `rules[*].verdict` over all six rules: the number of rules whose verdict is not
  UNKNOWN, divided by 6.
- **Type:** float.
- **Range:** 0 to 1, in steps of 1/6. For a row that exists at all, at least one rule is FAIL, so the value
  is at least 1/6.
- **Missing value:** if `result.json` does not hold exactly six rule entries, stop with an error (the Result
  schema already requires R1 to R6 in order).
- **Leakage note:** no leak.
- Note: the violation cases have complete inputs, so this feature may be 1.0 for almost every row and add
  little. That is a finding to report, not a reason to change the feature set.

### 8. `unknown_rules`
- **Source:** `result.json` `rules[*].verdict`: the number of rules whose verdict is UNKNOWN.
- **Type:** integer.
- **Range:** 0 to 5 (at least one rule is FAIL).
- **Missing value:** as `coverage_ratio`.
- **Leakage note:** no leak.
- Note: with six rules, `coverage_ratio` = (6 − `unknown_rules`) ÷ 6, so the two features carry the same
  information. The spec lists both; they are kept as written, and the report says so.

## Open questions
- Open question: one feature row per case, or one per FAIL rule entry? This must match the unit of labelling
  in `ml/rubric.md` section 8, which the labellers and the decider settle before labelling.
- Open question: `affected_flows` = 0 on a FAIL (feature 3) and the subnet/zone match (feature 4).
