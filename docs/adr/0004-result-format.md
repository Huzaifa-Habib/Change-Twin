# ADR 0004: Make result.json self-contained, with rule copies checked against rules.yaml

- **Status:** Proposed (accepted when the formats PR, Phase 0 task 6, is approved by all four members)
- **Date:** 2026-11-30

## Context
PROJECT_SPEC section 4 defines `result.json`, one file per case per workflow. Three questions were open when
`changetwin/schema.py` was written (Phase 0 task 6):

1. **Issue #7.** The ranking features `rule_priority` and `protected_hit` (PROJECT_SPEC section 8,
   `ml/features.md` features 1 and 2) come from `rules.yaml`, but the spec's `result.json` carries neither
   field. `changetwin/features.py` would have to read `rules.yaml` next to every result, and the report would
   have to do the same to show why a FAIL matters. The spec's result already copies two rule fields (`name`
   and `expect`), so a result is partly self-contained already. The field name `priority` is taken: it is the
   ranking output (High, Medium, Low or null).
2. **Issue #5.** The feature `change_acl` comes from `case.yaml` `change_type` (ACL or ROUTE) for dataset
   cases. A user upload in the web app has no `case.yaml`, so the result needs another source, and a change
   can touch both ACL and routing blocks.
3. How strict the result format is. The golden regression files (`tests/golden/`) are results without the
   volatile fields, and they are compared exactly from Phase 2 on, so the shape must be deterministic.

Options considered for issue #7:
- (a) Keep the result as in the spec and let `features.py` and the report read `rules.yaml`. One copy only,
  but every consumer needs two files and must match them by rule id; a result on its own cannot be ranked
  or explained.
- (b) Copy `priority` and `protected` into every rule entry, with no check. Self-contained, but the copy can
  drift from `rules.yaml` without anyone noticing.
- (c) Copy them, as (b), and make `rules.yaml` the only place they are written: the pipeline fills the copy
  from the validated `RulesFile`, and a check compares every copy with `rules.yaml`.

## Decision
**Issue #7.** We will use option (c). Every `rules[*]` entry in `result.json` carries `rule_priority`
(integer 1 to 3, copied from the rule's `priority`) and `protected` (boolean), next to the `name` and
`expect` copies the spec already has. The name `rule_priority` avoids a clash with the ranking output
`priority` and matches the feature name in `ml/features.md`. `rules.yaml` stays the single source of truth:
`changetwin.schema.check_result_against_rules(result, rules)` raises `SchemaError` if `name`, `expect`,
`rule_priority` or `protected` differ from `rules.yaml`. The pipeline (M3) writes the copies only from the
loaded `RulesFile`, and `features.py` (M4) may read them from the result alone.

**Issue #5.** We will add a top-level `change_type` field to `result.json` with the values `ACL`, `ROUTE` or
`MIXED`. `case.yaml` keeps only `ACL` or `ROUTE`, as the spec says.
- For a **user upload**, M1 (Owais) derives the value in Phase 2 from the old/new config diff: `ACL` if only
  ACL blocks changed, `ROUTE` if only routing blocks changed (`router …`, `ip route …`), and `MIXED` if both
  did. This derivation is M1 work and is not built in this task.
- For a **dataset case**, the result copies `case.yaml` `change_type`, and
  `check_result_against_case(result, case)` checks that the case id and the change type match. The diff
  is not used for dataset cases: incomplete-input cases also remove files or interfaces on purpose (demo
  case 2 removes core's interface towards dc), so a diff would report more than the intended change.
- How `change_acl` treats `MIXED` (for example 1 because an ACL block changed) is M4's decision
  (Jahanzaib). In the dataset `MIXED` never occurs, so it affects only uploads.
- A diff that touches neither ACL nor routing blocks has no value in this format. Owais decides in Phase 2
  whether such an upload is rejected (it is outside the scope: ACL and routing changes only) or needs a new
  value, which would be a schema change in a reviewed pull request.

**Strictness.** A result holds exactly the six rules R1 to R6, in that order. Lists that a golden file
compares (`missing_devices`, `missing_links`, `dispositions`, both warning lists) must be sorted and hold
each item once. The model also checks that a result is consistent with PROJECT_SPEC section 6: a
non-UNKNOWN verdict equals the Batfish verdict from `expect`, `old_ok` and `new_ok`; in the `changetwin`
workflow UNKNOWN needs a failed check and PASS or FAIL needs all three checks `pass`; the baseline workflows
skip every check and `batfish_only` never answers UNKNOWN; and `priority` is set only on a `changetwin` FAIL.

## Consequences
- `features.py` and the report can work from one `result.json`; the cost is four small copied fields per rule
  and one check that callers must run (the pipeline when it writes, M4 when it loads a dataset).
- If `rules.yaml` changes, old results fail `check_result_against_rules` instead of being ranked with stale
  values. That is intended.
- Two consumers already depend on these names: `ml/features.md` should cite `rules[*].rule_priority` and
  `rules[*].protected` for features 1 and 2, and `rules[*]`/`change_type` for `change_acl`. That file belongs
  to Jahanzaib (M4), who updates it.
- The consistency checks put part of the verdict logic of section 6 into the schema. If M3 (Hasan) finds a
  case the checks do not allow, the schema changes in a reviewed pull request; the checks are never relaxed
  to make one result pass.
- Issue #7 is closed by the formats PR. Issue #5 stays open until M1 implements the diff derivation in
  Phase 2.
