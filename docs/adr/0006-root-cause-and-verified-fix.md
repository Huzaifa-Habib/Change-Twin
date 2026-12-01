# ADR 0006: Explain each FAIL with its root cause and a Batfish-verified fix suggestion

- **Status:** Accepted
- **Date:** 2026-12-01
- **Approval:** Approved by the user (Huzaifa, team lead) on 2026-12-01 ("adopt all four top ideas and write
  the ADRs"). This ADR records a planned feature. Nothing in it is built yet.

## Context
Today a FAIL in `result.json` says which rule broke, its Batfish facts (`old_ok`, `new_ok`, dispositions,
`diff_flows`, `diff_zones`, `trace_hops`) and a one-line reason (PROJECT_SPEC section 4, `changetwin/schema.py`
`RuleResult`). It does not say *which packet* now behaves differently, *which config line* caused it, or *what
to change* to put it right. An engineer has to read the traces and the diff by hand. That is also the part of
the job where a plain Batfish run gives the least help.

Batfish already returns what we need, as recorded in `docs/batfish_notes.md` (experiment of 30 Nov 2026):
- a `reachability` trace is a disposition plus one hop per device, and each hop lists its steps, for example
  `PERMITTED(SERVER_OUT (EGRESS_FILTER))` or `FORWARDED(... Routes: [static (Network: 203.0.113.0/24, ...)])`;
- `differentialReachability` returns example flows whose outcome differs between two snapshots, with both
  snapshots' traces.

The pybatfish documentation page "Access-lists and firewall rules"
(<https://pybatfish.readthedocs.io/en/latest/notebooks/filters.html>, read 1 Dec 2026) documents
`testFilters` ("Returns how a flow is processed by a filter (ACLs, firewall rules)") and `searchFilters`
("Finds flows for which a filter takes a particular behavior"), both returning the columns
`Node, Filter_Name, Flow, Action, Line_Content, Trace`. `Line_Content` is the ACL line that matched. We have not
yet run either question on our own configs; that is a Phase 2 experiment.

M1 (Owais) already plans the config block parser with 1-based line numbers that must match Batfish's
`parseWarning.Line` (PROJECT_SPEC section 6). That parser can map a Batfish ACL line or route back to a block
and a line number in the old and the new file.

## Decision
We will add, for every FAIL in the `changetwin` workflow, four pieces of evidence:

1. **Failing flow.** One concrete flow of the failing rule (source IP, destination IP, protocol, destination
   port, start location) and its hop-by-hop path in the old and the new snapshot, taken from the Batfish
   traces M2 already collects. When several flows fail, we keep the first in a fixed sort order (source IP,
   destination IP, protocol, port), so the choice does not depend on Batfish's row order.
2. **Responsible line.** The config line that decides the flow's new outcome:
   - for a disposition decided by an ACL (`DENIED_IN`, `DENIED_OUT`, or a permit that lets DENY-rule traffic
     through), the ACL and line named by the trace step, confirmed with `testFilters` and its `Line_Content`;
   - for a routing outcome (`NO_ROUTE`, `NULL_ROUTED`, a different next hop), the route that was added, removed
     or changed, found by comparing the route used in the old trace with the new snapshot's routes.
   M1 maps that line to the old and the new file, block and line number, and labels it `added`, `removed`,
   `changed` or `unchanged` using the block diff. If no line can be found, the result says "root cause not
   found" with the reason. It never guesses.
3. **Proposed minimal fix.** The smallest edit to the new config that would restore the rule: remove or move
   the added ACL line, restore a removed ACL line or route, or restore a changed route. Fixes are built only
   from lines that exist in the old or new config and were parsed by M1; the tool never writes free text
   into a config.
4. **Fix verification.** M1 builds a patched copy of the new snapshot in a fresh temporary folder, applies
   the fix there, and M2 runs Batfish on it. The fix is **verified** only if, on the patched copy, the target
   rule's Batfish verdict is PASS, the coverage gate checks C1 to C3 all pass, and no rule that was PASS on the
   new snapshot becomes FAIL. Otherwise it is **not verified**, with the reason (which condition failed, or a
   timeout or error).

Hard limits on the feature:
- The fix is **advice only**. It is never deployed, never applied to the user's files, and never changes the
  verdict, the coverage gate, the ranking features or the priority. The FAIL stays a FAIL.
- The verdict is computed first and written before root-cause work starts. A failure or timeout in this
  feature leaves the verdict untouched and records `not verified` with the reason.
- It runs only for FAIL in the `changetwin` workflow. PASS and UNKNOWN get no root cause. The baseline
  workflows (`batfish_only`, `any_warning`) get none.

## Scope
**In scope:** ACL entries in named and numbered ACLs, static routes and OSPF routing statements in the three
lab networks; one failing flow and one fix per FAIL rule; one Batfish verification run per fix.

**Out of scope:** applying or deploying a fix; editing the user's files; several alternative fixes or a
search for the "best" fix; fixes for UNKNOWN (the input is missing, so the right answer is to supply it);
fixes for commands outside ACL and routing; any change to the verdict logic of PROJECT_SPEC section 6.

## Owners and phases
| Part | Owner | Phase |
|---|---|---|
| Choose the failing flow, find the responsible ACL line or route from the traces (`testFilters`, routes), run the verification snapshot, record the Batfish behaviour in `docs/batfish_notes.md` | Hasan (M2) | 2 |
| Map Batfish lines to old/new file, block and line number; build the patched copy in a fresh temporary folder | Owais (M1) | 2 |
| Result-format changes, report section, web view ("advice only, not applied" label, fix status) | Huzaifa (M5) | 2 (schema), 3 (report and UI) |

## Planned changes to `changetwin/schema.py` (Phase 2, M5; not made by this ADR)
- New model `Flow`: `src_ip`, `dst_ip`, `protocol`, `dst_port` (or null), `start_location`.
- New model `TraceHop`: `device`, `in_interface`, `out_interface` (each nullable), `action` (the Batfish step
  type, for example `FORWARDED`, `PERMITTED`, `DENIED`), `filter` (ACL name or null). Shared with ADR 0009.
- New model `ResponsibleLine`: `kind` (`ACL_LINE`, `ROUTE`), `change` (`added`, `removed`, `changed`,
  `unchanged`), `device`, `file`, `block`, `old_line` and `new_line` (1-based or null), `text`
  (untrusted plain text, masked in report copies only, as `ConfigWarning.text`).
- New model `FixSuggestion`: `action` (`remove_line`, `restore_line`, `restore_route`, `move_line`), `device`,
  `file`, `block`, `lines` (the proposed lines, bounded length), `status` (`verified`, `not_verified`),
  `status_reason`.
- New model `RootCause`: `flow`, `old_path` and `new_path` (tuples of `TraceHop`, at most 64), `old_disposition`,
  `new_disposition`, `responsible` (`ResponsibleLine` or null), `not_found_reason` (or null), `fix`
  (`FixSuggestion` or null).
- `RuleResult` gains `root_cause: RootCause | None`. A validator requires it to be null unless the workflow is
  `changetwin` and the verdict is FAIL, the same way `priority` is constrained today (ADR 0004).
- The demo and pilot golden files change through `nox -s update-golden -- --reason "..."` with the user's
  approval, as CLAUDE.md requires.

## Security considerations
- **Untrusted configs.** The fix is built only from parsed lines of the user's old or new config and from a
  fixed set of edit actions. No text is evaluated or passed to a shell. Line text is shown as plain text.
- **Temporary folders.** The patched copy lives in a fresh folder made with `tempfile.mkdtemp` under the
  run's own work folder. Every path written is resolved and checked to stay inside that folder. The user's
  files are opened read-only and never written. The folder is deleted in a `finally` block, and the Batfish
  snapshot is deleted after the run, because the Batfish container keeps snapshots in a 1 GiB tmpfs
  (`docs/batfish_notes.md`).
- **Masking.** The patched copy given to Batfish is never masked (threat model C35). Line text copied into
  evidence or report copies is masked (C34).
- **Timeouts.** Each verification run has a time limit (threat model C44, C49). A timeout gives
  `not_verified` with the reason "timed out", never a crash and never a changed verdict.
- **UI.** All config text, device and ACL names are rendered as React text nodes. No
  `dangerouslySetInnerHTML`. The UI has no button or endpoint that applies a fix.

## Acceptance tests
- Unit (M1): line mapping of an added, a removed and a changed ACL line and route, with Hypothesis tests over
  generated block lists; the patched copy is built in a new folder, and the source folder is byte-identical
  before and after (hash check).
- Unit (M2): choosing the failing flow is independent of row order (shuffled input gives the same flow).
- Integration (M2, `nox -s integration`): an ACL FAIL fixture and a route FAIL fixture on T1 each give the
  right responsible line and a `verified` fix; a fixture whose proposed fix breaks another rule gives
  `not_verified` with that reason; a forced tiny timeout gives `not_verified` and the FAIL verdict unchanged.
- Schema (M5): `root_cause` is rejected on PASS, UNKNOWN and baseline-workflow entries.
- API and web (M5): the fix is shown with the label "Advice only. Not applied to your files."; a hostile line
  text (`<script>`, very long lines) renders as text; there is no endpoint that writes a fix.
- Golden regression covers the new fields for the pilot FAIL cases.

## Risks
- **The responsible line is not unique** (for example, two ACL lines overlap). Mitigation: report the line
  Batfish says matched (`Line_Content`) and say that others may overlap; never claim more than Batfish shows.
- **A verified fix may still be wrong for the engineer's intent.** Mitigation: "verified" means only "this
  edit makes R1 to R6 hold in Batfish on the patched copy", and the report says exactly that.
- **Extra Batfish run per FAIL** adds time and memory. Mitigation: one verification per FAIL rule, a time
  limit, snapshot deletion; measured in Phase 2 and recorded in `docs/batfish_notes.md`.
- **`testFilters` behaviour on our configs is unconfirmed.** Mitigation: a Phase 2 experiment recorded in
  `docs/batfish_notes.md` before code depends on it; if it does not work as documented, fall back to the
  ACL name from the trace step and M1's block parser, and record that.

## Consequences
- The report explains a FAIL in the engineer's terms: the packet, the line, the edit, and Batfish's check
  of that edit.
- The engine and the result format grow, and golden files change once in Phase 2.
- Evaluation (Phase 5) can report how many of the 90 FAIL cases got a verified fix, whatever the number is.
