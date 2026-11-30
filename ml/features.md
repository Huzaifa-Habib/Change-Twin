# Ranking features (draft)

Status: draft for Phase 0, written with Claude Code (agent `jahanzaib-m4`). It lists the eight features fixed
by PROJECT_SPEC section 8, with their exact names. No other features are used. `changetwin/features.py`
(Phase 2) will build them; until then this file is the reference.

## Scope
- A feature row is built only for a confirmed FAIL in the `changetwin` workflow. PASS and UNKNOWN results get
  no row and no priority.
- Features come only from data that exists at run time: `rules.yaml`, the change itself, and the
  `changetwin` `result.json`. Nothing from the label sheet, `case.yaml` `category`, `expected`, the case id or
  the description is ever a feature.
- The model and the baseline see the same eight features. The baseline uses two of them:
  score = `rule_priority` × `affected_flows`.

## The eight features

### 1. `rule_priority`
- **Source:** `rules.yaml`, the `priority` of the failing rule, matched by rule id to `result.json`
  `rules[*].rule`.
- **Type:** integer.
- **Range:** 1, 2 or 3.
- **Missing value:** cannot happen if `rules.yaml` passed schema validation (the field is required). If it is
  missing anyway, feature building stops with an error. No default is used.
- **Leakage note:** no leak of the label itself, but the rubric asks labellers to use rule priority, so the
  model can learn part of the rubric from this feature. That is intended: it is a real run-time input.
- Note: this is not the `priority` field in `result.json`. That field is the model's output (High, Medium,
  Low or null).

### 2. `protected_hit`
- **Source:** `rules.yaml`, the `protected` flag of the failing rule.
- **Type:** boolean, stored as 0 or 1.
- **Range:** 0 or 1.
- **Missing value:** cannot happen after schema validation. If missing, stop with an error.
- **Leakage note:** same as `rule_priority`: the rubric uses it, and it is a real run-time input.
- Open question: does `protected_hit` mean "the failing rule is protected" or "at least one protected rule
  fails in this result"? They differ only when several rules fail in one case.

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
- **Source:** the change type, ACL or ROUTE. In the dataset this is `case.yaml` `change_type`.
- **Type:** boolean, stored as 0 or 1 (1 for ACL).
- **Range:** 0 or 1.
- **Missing value:** for dataset cases the field is required by the schema; stop with an error if missing.
- **Leakage note:** no direct leak. `change_type` matches the category (`acl_violation` or
  `route_violation`) one to one in the FAIL cases, but the category is not a label, so this is acceptable.
- Open question: at run time (a user uploads old and new configs, with no `case.yaml`) where does
  `change_acl` come from? Options include the user stating it, or M1 deriving it from which blocks changed.
  This needs a decision with Owais (M1) and Huzaifa (M5, schema). Also: what if a change touches both ACL
  and routing blocks?

### 6. `trace_length`
- **Source:** `result.json` `rules[*].batfish.trace_hops`.
- **Type:** integer.
- **Range:** 0 or more.
- **Missing value:** stop with an error, no imputation.
- **Leakage note:** no leak; it is a Batfish fact.
- Open question: `trace_hops` is one number, but Batfish returns several traces, for two snapshots. Which
  one is it: the new snapshot, the longest trace, or the first? The spec does not say. M2 (Hasan) defines
  the field; this file should copy that definition once it exists.

### 7. `coverage_ratio`
- **Source:** `result.json` `rules[*].verdict` over all six rules: the number of rules whose verdict is not
  UNKNOWN, divided by 6.
- **Type:** float.
- **Range:** 0 to 1, in steps of 1/6. For a row that exists at all, at least one rule is FAIL, so the value
  is at least 1/6.
- **Missing value:** if `result.json` does not hold exactly six rule entries, stop with an error.
- **Leakage note:** no leak.
- Open question: the violation cases have complete inputs, so this feature may be 1.0 for almost every row
  and add little. That is a finding to report, not a reason to change the feature set.

### 8. `unknown_rules`
- **Source:** `result.json` `rules[*].verdict`: the number of rules whose verdict is UNKNOWN.
- **Type:** integer.
- **Range:** 0 to 5 (at least one rule is FAIL).
- **Missing value:** as `coverage_ratio`.
- **Leakage note:** no leak.
- Open question: with six rules, `coverage_ratio` = (6 − `unknown_rules`) ÷ 6, so the two features carry
  the same information. The spec lists both; they are kept as written. Should the report mention this?

## General open questions
- Open question: one feature row per case, or one per FAIL rule entry? This must match the unit of labelling
  in `ml/rubric.md` section 8.
- Open question: `result.json` does not hold `priority` (of the rule) or `protected`. Should
  `changetwin/features.py` read `rules.yaml` alongside `result.json`, or should the Result format copy these
  two fields into each rule entry? A change to the Result format belongs to Huzaifa (M5, `schema.py`).
