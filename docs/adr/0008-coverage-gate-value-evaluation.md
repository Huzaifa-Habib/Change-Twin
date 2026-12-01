# ADR 0008: Measure the value of the coverage gate against a no-gate baseline

- **Status:** Accepted
- **Date:** 2026-12-01
- **Approval:** Approved by the user (Huzaifa, team lead) on 2026-12-01 ("adopt all four top ideas and write
  the ADRs"). This ADR records a planned evaluation. Nothing in it is built yet.

## Context
The project's claim is that a plain Batfish run can say PASS when an input the rule depends on was missing
or not understood, and that the coverage gate stops this (PROJECT_SPEC section 1). The targets in section 9
check ChangeTwin on its own (0 false PASS on the 30 incomplete-input cases, at least 86 of 90 violations,
at least 27 of 30 safe changes). They do not show, side by side and on the same cases, how often the gate
prevents a wrong answer that Batfish alone would give. That comparison is the research contribution an
examiner will ask about.

The pieces already exist in the plan:
- PROJECT_SPEC section 6 defines three workflows, and `changetwin/schema.py` already has `Workflow`
  values `batfish_only` (B1, "accept the Batfish verdict as it is", never UNKNOWN), `any_warning` (B2) and
  `changetwin`. B1 is exactly a plain-Batfish baseline that answers PASS or FAIL only.
- The 150 cases are generated from specs by `tools/mutations.py` (PROJECT_SPEC section 7), so every case is
  an injected change of a known kind.
- Each case has an `expected` verdict written before the run and confirmed by a named member
  (`expected_confirmed_by`, CLAUDE.md "Human-only work").

## Decision
We will run all 150 cases in each workflow and report, per workflow, on the **target rule** of each case
(150 decisions per workflow; other rules have no confirmed expected verdict, so they are not scored):

1. **Confusion matrix.** Rows: expected PASS, FAIL, UNKNOWN. Columns: answered PASS, FAIL, UNKNOWN. B1 has an
   empty UNKNOWN column by design.
2. **False PASS.** Expected FAIL or UNKNOWN, answered PASS. This is the dangerous error.
3. **False FAIL.** Expected PASS or UNKNOWN, answered FAIL.
4. **Accuracy.** Answer equals expected, over 150.
5. **Mutation score.** For each workflow, the share of fault-injecting cases (expected FAIL or UNKNOWN, 120
   cases) in which the workflow did **not** answer PASS, overall and per mutation operator of
   `tools/mutations.py`. A second, stricter score counts only answers equal to the expected verdict. The 30
   safe cases are reported separately as the false-alarm rate (answered FAIL or UNKNOWN).
6. **Paired comparison.** Because both workflows answer the same 150 cases, we report the exact McNemar test
   on false PASS (cases where one workflow gives a false PASS and the other does not), computed with the
   binomial distribution in the Python standard library (`math.comb`), so no new dependency is added.

**The no-gate mode is the existing `batfish_only` workflow.** The "no-gate pipeline flag" is the pipeline
and CLI option that selects `--workflow batfish_only` (and `any_warning`), which Phase 2 already builds
("`pipeline` for three workflows"). We will not add a fourth workflow that means the same thing. `any_warning`
results exist anyway and are shown as a third column.

**Targets.**
- Proposed new target: **ChangeTwin false PASS = 0 on all 150 cases** (the section 9 target covers the 30
  incomplete-input cases; this one covers every case).
- The `batfish_only` false-PASS count is **reported honestly, whatever it is**. There is no target for it,
  and nothing is tuned to make it larger or smaller.
- The section 9 targets are unchanged. Every target is reported as met or missed.

## Scope
**In scope:** the existing 150 cases, the three existing workflows, the metrics above, tables and charts in
`results/` and the final report, recreated by `nox -s evaluate`.

**Out of scope:** extra cases beyond the 150 (the mutation score is computed per operator over the same
cases, not over new ones); new baseline tools other than plain Batfish; changing any expected verdict after
the run except through `cases/<group>/LOG.md` with trace evidence (CLAUDE.md).

## Owners and phases
| Part | Owner | Phase |
|---|---|---|
| Record the mutation operator(s) of each generated case; make every operator name stable | Owais (M1) | 4 |
| Confirm the pipeline/CLI workflow flag runs all 150 cases in each workflow from the same snapshots; `run_all.py` writes one result per case per workflow | Hasan (M2/M3) | 2 (flag), 4 (`run_all`) |
| Metrics, confusion matrices, mutation scores, McNemar test, tables and charts, error analysis | Jahanzaib (M4) | 4 (`run_eval.py` on the dataset), 5 (final run on the frozen engine) |
| Result and case format changes; showing the comparison in the final report | Huzaifa (M5) | 4 (schema), 6 (report) |

## Planned changes to `changetwin/schema.py` (Phase 4, M5; not made by this ADR)
- `CaseSpec` gains `mutations: tuple[MutationName, ...]` (at least one), the operator names from
  `tools/mutations.py`, written by `tools/generate_cases.py` and never by hand. `MutationName` is a pattern-
  checked identifier; the allowed names are listed by M1 in Phase 4.
- `check_result_against_case` also checks that `result.json` refers to an existing case. No change to
  `RuleResult` or `Result`: the per-workflow results already exist.
- The evaluation outputs (`results/summary.csv` and the new `results/gate_value.csv`) are M4 files; their
  columns are fixed by Jahanzaib in Phase 4.

## Security considerations
- The evaluation reads only repository files (`cases/`, `results/`), loaded through the existing schema
  loaders with their size limits; no new untrusted input.
- The tables and charts are generated files; any case text shown in the web dataset browser is rendered as
  plain text.

## Acceptance tests
- Unit (M4): metric functions on hand-made confusion matrices (including an empty UNKNOWN column and a
  workflow with zero false PASS); the McNemar function on known small examples.
- Unit (M1): every generated case lists at least one mutation name, and every name is in the operator list.
- Integration (M2/M3): a demo case run in all three workflows gives three results from one pair of snapshots.
- `nox -s evaluate` recreates `results/gate_value.csv` and the charts byte for byte from `results/`.

## Risks
- **The baseline looks artificially weak.** B1 can never say UNKNOWN, so its false PASS on incomplete
  inputs is partly by design. Mitigation: say so in the report, and show `any_warning` too, which is the fairer
  "cautious" baseline.
- **Same cases, few of them.** 150 decisions per workflow give wide uncertainty. Mitigation: report counts,
  not only percentages, and the exact test.
- **Expected verdicts drive every number.** Mitigation: only cases with `expected_confirmed_by` set count, as
  CLAUDE.md already requires.
- **ChangeTwin misses the 0 target.** Mitigation: none needed; it is reported as missed, with the error
  analysis.

## Consequences
- The report can show, in one table, what the coverage gate adds over Batfish alone on the same data.
- `case.yaml` grows one generated field, and M4 gets one more output file.
