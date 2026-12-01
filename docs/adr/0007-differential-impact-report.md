# ADR 0007: Add a bounded differential impact report (scope extension)

- **Status:** Accepted
- **Date:** 2026-12-01
- **Approval:** Approved by the user (Huzaifa, team lead) on 2026-12-01 ("adopt all four top ideas and write
  the ADRs"). This ADR is a **scope extension**: CLAUDE.md's scope lock says any scope change needs an ADR
  and the user's approval, and this ADR is that record. The scope-lock line in `CLAUDE.md` now lists
  "differential impact report (ADR 0007)". Nothing in this ADR is built yet.

## Context
ChangeTwin checks six named rules, R1 to R6 (PROJECT_SPEC section 3). A change can also alter traffic that
no rule names, for example a new ACL line that blocks the printer from reaching DNS. Today such a side effect
is invisible in the report unless it happens to break one of the six rules.

PROJECT_SPEC section 6 already asks M2 to run `differentialReachability` between the old and the new
snapshot, but only to count changed flows and zones for one rule (`diff_flows`, `diff_zones`, used as ranking
features 3 and 4). The same question can list the changed flows themselves.

**What we have confirmed about `differentialReachability`:**
- The pybatfish documentation page "Differential Questions", section "Differential Reachability"
  (<https://pybatfish.readthedocs.io/en/latest/notebooks/differentialQuestions.html>, read 1 Dec 2026) describes
  it as "Returns flows that are successful in one snapshot but not in another", shows the call
  `bf.q.differentialReachability().answer(snapshot='forwarding-change', reference_snapshot='forwarding').frame()`,
  lists the optional inputs `pathConstraints` (PathConstraints), `headers` (HeaderConstraints), `actions`
  (DispositionSpec, default success), `maxTraces` (int), `invertSearch` (bool) and `ignoreFilters` (bool,
  default False), and the columns `Flow, Snapshot_Traces, Snapshot_TraceCount, Reference_Traces,
  Reference_TraceCount`.
- Our own experiment (`docs/batfish_notes.md`, 30 Nov 2026, the pinned image and pybatfish) returned exactly
  those columns, for a flow newly delivered in one variant and for a flow newly denied in the other.
- The documentation page describes **no timeout input**.

**Still to be confirmed by experiment in Phase 2 (record in `docs/batfish_notes.md`):** how many rows Batfish
returns for one changed set of packets (the rows are example flows, so a row count is not a count of all
affected packets); how `pathConstraints` start locations and `headers` source and destination limits behave
on our networks; how `maxTraces` affects the answer; how long the question takes on T3; and how a client-side
time limit is enforced, since the question has none.

## Decision
We will add an **Unintended impact** section to every `changetwin` result and report:

1. M2 runs `differentialReachability` (new snapshot against the old one as reference) once per case, bounded:
   - **Zone subnets only.** Start locations are the zone interfaces from `inventory_new.json`, and source and
     destination addresses are limited to the inventory's zone subnets (plus the rules' destination IPs,
     which lie inside them or on router loopbacks). No other address space is searched.
   - **Capped.** At most 50 example flows are listed in `result.json` (sorted by source zone, destination
     zone, then the flow fields, so the list is deterministic); the rest are only counted.
   - **Time-limited.** The run has a time limit (proposed 120 s, tuned in Phase 2). On timeout the section says
     "timed out" and lists nothing.
2. Each listed flow gets its source zone, destination zone, direction (`newly_allowed` or `newly_blocked`),
   its old and new dispositions, and `covered_by` (the rule id whose traffic it is, or null). Flows covered by
   a rule are already judged by R1 to R6; the report puts the uncovered flows first, as the side effects.
3. A summary groups the flows by (source zone, destination zone, direction) with a count per group.
4. The section has a status: `complete`, `capped`, `timed_out`, `incomplete_input` or `error`. If the coverage
   gate found a missing device, link or related warning for **any** rule in the case, the status is
   `incomplete_input` and the report says the list may be missing flows. The report never says "no
   unintended impact" when the status is not `complete` with zero flows.

The section is **evidence only**:
- R1 to R6 verdicts, the coverage gate C1 to C4 and the three workflows are unchanged.
- It never turns a FAIL into a PASS, never turns UNKNOWN into anything else, and never changes a priority.
- It does not feed the ranking model. The eight features of PROJECT_SPEC section 8 stay as they are; the
  existing per-rule `diff_flows` and `diff_zones` keep their current definitions.
- It is produced for the `changetwin` workflow only; the baseline workflows do not get it.

## Scope
**Added to scope:** one bounded `differentialReachability` query per case between the old and new snapshots
of the three lab networks; a capped, summarised list of changed flows between zones; an "Unintended impact"
section in `result.json`, the report and the web app.

**Stays out of scope:** a new rule or a new verdict for side effects; turning side effects into PASS/FAIL;
searching address space outside the inventory zones (the internet beyond the rule's test host, arbitrary
subnets); real or live devices, emulators, other vendors, NAT, VPN and Wi-Fi (unchanged); automatic
deployment; any change to the dataset size (still 150 cases), the six rules or the ML features.

## Owners and phases
| Part | Owner | Phase |
|---|---|---|
| The bounded query, the cap, the time limit, the zone and `covered_by` mapping, and the Batfish experiments in `docs/batfish_notes.md` | Hasan (M2) | 2 |
| Result-format changes; the report and web section | Huzaifa (M5) | 2 (schema), 3 (report and UI) |

## Planned changes to `changetwin/schema.py` (Phase 2, M5; not made by this ADR)
- New model `ImpactFlow`: `flow` (the `Flow` model of ADR 0006), `src_zone`, `dst_zone` (zone names or null),
  `direction` (`newly_allowed`, `newly_blocked`), `old_dispositions`, `new_dispositions` (sorted, each once),
  `covered_by` (`RuleId` or null).
- New model `ImpactGroup`: `src_zone`, `dst_zone`, `direction`, `count`.
- New model `UnintendedImpact`: `status` (`complete`, `capped`, `timed_out`, `incomplete_input`, `error`),
  `status_reason`, `flows_found` (count), `flows` (tuple of `ImpactFlow`, at most 50, sorted), `groups` (sorted).
- `ResultBody` gains a top-level `unintended_impact: UnintendedImpact | None`; a validator requires it to be
  set for `changetwin` and null for the baseline workflows.
- Golden files change once in Phase 2 through `nox -s update-golden` with the user's approval.

## Security considerations
- **Resource exhaustion.** A hostile or large config could make the query slow or the answer huge. Controls:
  the zone-only search space, the 50-flow cap, `maxTraces` (once its effect is confirmed), the time limit, and
  a cap on the answer size read from Batfish (threat model C48).
- **Untrusted text.** Zone names come from the validated inventory; flow fields are IP addresses, protocols and
  ports from Batfish. The UI renders them as text only.
- **No silent PASS.** A timeout or error is shown as such; it never reads as "no impact".

## Acceptance tests
- Integration (M2): a fixture with a side effect outside R1 to R6 (for example a new deny from the printer
  zone to DNS) lists that flow with `covered_by: null` and direction `newly_blocked`; a safe fixture with no
  change gives `complete` with zero flows.
- Integration (M2): the R1 to R6 verdicts for every demo case are identical with the impact query on and off
  (a test runs both and compares).
- Unit (M2): the cap keeps the first 50 flows in the fixed sort order; a forced tiny time limit gives
  `timed_out` and leaves every verdict unchanged; a case with a C1 failure gives `incomplete_input`.
- Schema (M5): `unintended_impact` is rejected on baseline workflows; more than 50 flows is rejected.
- Web (M5): the section shows the status in words, and a `timed_out` or `incomplete_input` status is never
  shown as "no impact".

## Risks
- **Row counts are example flows, not totals.** Mitigation: the report says "example flows found", not
  "packets affected", until the Phase 2 experiment says more.
- **Slow on T3.** Mitigation: measure in Phase 2; if the 120 s limit is too short, tune it in a reviewed PR and
  record the measurement.
- **Noise.** A routing change can move many flows. Mitigation: grouping by zone pair and direction, and the
  cap.
- **Scope creep.** Mitigation: this ADR fixes what is added. Anything more (new rules from side effects,
  wider search) needs a new ADR and the user's approval.

## Consequences
- ChangeTwin reports what a change does beyond the six rules, which plain rule checking cannot show.
- One more Batfish query per case, and a larger `result.json`.
- The final report must present the section as evidence, not as a verdict.
