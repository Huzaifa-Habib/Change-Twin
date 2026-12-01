# Study guide: the four enhancements (ADRs 0006 to 0009)

**For:** all four members, for the final viva. **Written by:** `huzaifa-m5`, 1 Dec 2026.
**Status:** the user (Huzaifa, team lead) approved these four enhancements on 1 Dec 2026. They are **planned,
not built**. This guide explains the decisions in the ADRs; it does not describe running code. When a part is
built, its owner's own study guide covers the code.

| # | Enhancement | ADR | Phases | Owners |
|---|---|---|---|---|
| 1 | Root cause and verified fix suggestion | `docs/adr/0006-root-cause-and-verified-fix.md` | 2, 3 | Hasan, Owais, Huzaifa |
| 2 | Side-effect detection (differential impact) | `docs/adr/0007-differential-impact-report.md` | 2, 3 | Hasan, Huzaifa |
| 3 | Coverage gate value evaluation | `docs/adr/0008-coverage-gate-value-evaluation.md` | 4, 5 | Jahanzaib, Hasan, Owais |
| 4 | Visual failing path and explained ranking | `docs/adr/0009-path-visualisation-and-explained-ranking.md` | 3, 4 | Huzaifa, Jahanzaib |

**About the examples.** Every example below is made up. It uses an imaginary network with addresses in
10.9.0.0/16, which none of our lab networks (T1 to T3 use 10.1, 10.2 and 10.3) uses. The examples show what
the report is meant to say. They are **not** Batfish output, and they are not cases from the dataset.

---

## Part 1. The four enhancements, one at a time

### 1. Root cause and verified fix suggestion (ADR 0006)

**The problem, for a non-expert.** Today ChangeTwin is like a smoke alarm: it tells you "rule R1 FAILS" and
gives a short reason. An engineer then has to dig through traces and config files to find out which packet
is the problem, which line caused it, and what to change. A good alarm should also say *which room* and
*what to do*.

**How it works, step by step.**
1. ChangeTwin finds a FAIL in the normal way (coverage gate, then the Batfish verdict). The verdict is written
   first and never changes after this point.
2. **Failing flow.** From the Batfish traces M2 already collects, pick one concrete packet of the failing rule:
   source, destination, protocol, port. If there are several, pick the first in a fixed sort order, so the
   answer does not depend on the order Batfish happens to return rows.
3. **Responsible line.** Read the trace hop by hop. If an ACL decided the packet's fate, the trace names the
   ACL; Batfish's `testFilters` question names the exact line that matched (column `Line_Content`). If a route
   decided it (no route, or a different next hop), compare the route used in the old trace with the new
   routes.
4. **Map to the diff.** M1's block parser finds that line in the old and new config files, with block and
   line number, and says whether it was added, removed, changed or unchanged.
5. **Propose a minimal fix.** The smallest edit that should restore the rule: remove the added line, restore
   the removed line or route, or move a line.
6. **Verify the fix.** Copy the new snapshot into a fresh temporary folder, apply the fix there (never to the
   user's files), and ask Batfish again. The fix is "verified" only if the rule now holds, the coverage gate
   still passes, and no other rule that passed now fails. Otherwise it is "not verified", with the reason.
7. Show it all in the report, labelled "Advice only. Not applied to your files."

**Made-up example.** A change adds `permit tcp 10.9.10.0 0.0.0.255 host 10.9.200.10 eq 443` at the top of the
guest ACL. Rule "guest must not reach payroll on https" now FAILS. The report would say:
- *Failing flow:* 10.9.10.5 to 10.9.200.10, TCP 443, entering the edge router's guest interface.
- *Path (new):* edge, core, dc; delivered. *Path (old):* edge; denied by the guest ACL.
- *Responsible line:* guest ACL, new file line 4, added by this change.
- *Fix:* remove that line. *Fix status:* verified (rule holds, gate passes, no other rule broken).

**Why this makes ChangeTwin more than a Batfish wrapper.** Batfish gives traces and answers questions one at a
time. ChangeTwin joins three things Batfish does not join on its own: the trace, the line in the engineer's own
diff, and a second Batfish run that checks the proposed edit. It answers "what do I change?" and proves the
answer on a copy, while keeping the verdict honest and untouched.

### 2. Side-effect detection: the differential impact report (ADR 0007)

**The problem, for a non-expert.** ChangeTwin checks six named rules. A change can also break something no
rule mentions, like a plumber who fixes the kitchen tap and, without noticing, turns off the water to the
bathroom. The six checks would all be green, and the side effect would go unseen.

**How it works, step by step.**
1. After the normal checks, M2 asks Batfish's `differentialReachability` question once per case: "which flows
   succeed in one snapshot but not the other?" (pybatfish "Differential Questions" page).
2. The search is **bounded**: only start points and addresses in the inventory's zone subnets, at most 50
   example flows listed (the rest counted), and a time limit (proposed 120 s).
3. Each flow gets its source zone, destination zone, direction (newly allowed or newly blocked), and which
   rule covers it, if any. Flows that no rule covers are the side effects and are shown first.
4. A summary groups the flows by zone pair and direction.
5. The section has a status: complete, capped, timed out, incomplete input, or error. If the coverage gate
   found a missing device, link or related warning anywhere in the case, the status is "incomplete input",
   because a list built from incomplete files may be missing flows.
6. It is **evidence only**: R1 to R6 verdicts, the gate and the ranking do not change.

**Made-up example.** A change adds `deny udp any host 10.9.201.53 eq 53` to the printer ACL to "tidy up". All
six rules still PASS. The impact section would show: *printer to dns, newly blocked, 1 example flow, covered
by: no rule*. The engineer sees that printers can no longer resolve names, something no rule asked about.

**Why this makes ChangeTwin more than a Batfish wrapper.** A wrapper would pass the question through and dump
the table. ChangeTwin bounds the search to the zones it knows, labels each flow with zones and the rule that
covers it, separates real side effects from rule traffic, and refuses to say "no side effects" when the input
was incomplete. That last point is the coverage gate idea applied to a new question.

**Why it needed a scope extension.** CLAUDE.md lists exactly what is in scope. Listing changed flows beyond
R1 to R6 was not in the approved list, so the user approved it on 1 Dec 2026 and ADR 0007 records what is
added and what stays out.

### 3. Coverage gate value evaluation (ADR 0008)

**The problem, for a non-expert.** We say "Batfish alone can give a false 'safe'; our gate stops it". An
examiner will ask: *by how much?* A claim needs a measurement on the same data, the way a new medicine is
compared with a placebo on the same kind of patients.

**How it works, step by step.**
1. Run all 150 cases in each workflow: `changetwin` (with the gate) and `batfish_only` (plain Batfish, PASS or
   FAIL only). `any_warning` is shown too, because it exists anyway.
2. For each case, score the target rule against its expected verdict (written before the run and confirmed
   by a named member).
3. Build a confusion matrix per workflow: expected PASS/FAIL/UNKNOWN against answered PASS/FAIL/UNKNOWN.
4. Count **false PASS** (expected FAIL or UNKNOWN, answered PASS; the dangerous error), **false FAIL**
   (expected PASS or UNKNOWN, answered FAIL) and **accuracy**.
5. **Mutation score:** every case is a fault injected by `tools/mutations.py`. Of the 120 cases that inject a
   fault (expected FAIL or UNKNOWN), what share did each workflow *not* call PASS? Reported overall and per
   mutation operator, plus a stricter score that counts only exactly right answers.
6. **Paired test:** both workflows answer the same cases, so the exact McNemar test compares their false PASS.
7. Targets: ChangeTwin false PASS = 0 on all 150 cases (proposed), and the baseline's count reported honestly,
   whatever it is.

**Made-up example.** Imagine 10 test cases, 4 of them with a missing file. Plain Batfish says PASS on 3 of
those 4 because it cannot see past the missing router; ChangeTwin says UNKNOWN on all 4. The table would show
false PASS 3 for the baseline and 0 for ChangeTwin, and the mutation score per operator would show that the
"remove a device file" operator is the one the baseline misses. (Invented numbers for illustration only.)

**Why this makes ChangeTwin more than a Batfish wrapper.** It turns the project's central claim into a
measured result against Batfish itself. A wrapper has nothing to compare against; ChangeTwin shows what it adds
in numbers.

### 4. Visual failing path and explained ranking (ADR 0009)

**The problem, for a non-expert.** A list of hops and a word like "High" are hard to trust. People understand
a map with the route drawn on it, and they trust a score more when they can see what pushed it up.

**How it works, step by step: the path.**
1. Draw the network from `inventory_new.json`: routers as boxes, links as lines, zones as labelled stubs.
2. Draw the failing packet's path from the root-cause trace, one hop at a time.
3. Mark the drop point with a cross shape, a dashed line after it, and a text label ("Dropped here: DENIED_IN
   by GUEST_IN, line 3"). Colour helps but is never the only signal.
4. Next to the drawing, the same path as a numbered text list. Screen readers read that list, and the keyboard
   can reach every hop.

**How it works, step by step: the ranking.**
1. The Random Forest has 100 small trees. For one FAIL, follow the case down each tree.
2. Every split moves the predicted probability of the chosen class up or down. Credit that move to the feature
   the split used.
3. Average over the 100 trees. The base value (how common that class was in training) plus the eight
   contributions equals the model's probability exactly. A test checks this.
4. Show the contributions as a small bar chart and a one-line reason from a fixed template.

**Made-up example.** A FAIL ranked High might show: *base value 0.30; protected rule +0.28; rule priority 3
+0.21; changed flows +0.06; other features about 0.* Reason: "Ranked High mainly because the rule is protected
and priority 3." (Invented numbers.)

**Why per-tree path contributions and not TreeSHAP?** TreeSHAP needs the `shap` package, a big dependency with
compiled parts. Path contributions need about fifty lines over scikit-learn's own tree arrays, add up exactly,
and are easy to explain. The known weakness (they can favour features split near the root) is acceptable for
shallow trees and is stated in the report.

**Why this makes ChangeTwin more than a Batfish wrapper.** Batfish has no picture of your inventory and no
ranking at all. ChangeTwin shows the path on the engineer's own topology and opens up its own model's
decision.

---

## Part 2. What each member owns

### Owais (M1 Input & Inventory)

**You own:**
- ADR 0006, Phase 2: mapping a Batfish line (ACL line or route) to the old and new file, block and line
  number, labelled added/removed/changed/unchanged; building the patched copy in a fresh temporary folder.
- ADR 0008, Phase 4: recording the mutation operator names of each generated case in `case.yaml`
  `mutations`, with stable names.
- ADR 0006, Phase 3 (with Hasan): reading each pilot FAIL's root cause and fix and recording agree/disagree in
  `cases/pilot/LOG.md`.

**Key concepts.** Config blocks and 1-based line numbers (they must match Batfish's `parseWarning.Line`); a
block-level diff; why the patched copy must be a copy (the user's files are never written); temporary folders
and path containment; why the patched copy is never masked (a masked line can create a parse warning);
mutation operators as named fault types.

**Viva questions.**
1. **What does your part of the root-cause feature do?** It takes the ACL line or route that Batfish says
   decided the packet and finds it in the user's old and new files, with block and line number, and says
   whether the change added, removed or changed it.
2. **Why do line numbers have to match Batfish's?** Batfish reports lines by number. If our numbering were off by
   one, we would point the engineer at the wrong line. That is why the spec asks us to confirm it and record
   the result in `batfish_notes.md`.
3. **How is the patched copy built safely?** In a new folder from `tempfile.mkdtemp` under the run's work
   folder. Every path we write is resolved and checked to stay inside it. The source files are only read. The
   folder is deleted in a `finally` block.
4. **How do you prove the user's files were not touched?** A test hashes the input folder before and after a run
   and requires the hashes to be identical.
5. **Why not mask passwords in the patched copy?** Batfish must see the real file. A masked line can create its
   own parse warning, which could change the coverage gate's answer (threat model C35).
6. **What if the responsible line cannot be found?** The result says "root cause not found" with the reason. We
   never guess a line.
7. **What is a mutation operator?** A named kind of fault the generator injects into the new snapshot, for
   example "add a permit line" or "remove a device file". Recording it lets the evaluation score each kind of
   fault separately.
8. **Why is `mutations` generated and never typed by hand?** So it always matches what the generator really did.
   A hand-typed list could drift from the change and spoil the per-operator scores.
9. **Can the fix text contain anything the user typed freely?** No. It is built only from lines our parser read
   from the old or new config, plus a fixed set of edit actions (threat model C47).

### Hasan (M2 Batfish + M3 Coverage Gate)

**You own:**
- ADR 0006, Phase 2: choosing the failing flow, finding the responsible ACL line (`testFilters`) or route,
  running the fix verification on the patched copy, and the experiments in `batfish_notes.md`.
- ADR 0007, Phase 2: the bounded `differentialReachability` query (zones only, 50-flow cap, time limit,
  `covered_by`), and its experiments.
- ADR 0008, Phases 2 and 4: the workflow flag (`batfish_only`, `any_warning`, `changetwin`) and `run_all.py`
  results for all three workflows.
- ADR 0009, Phase 2: the hop-by-hop `TraceHop` data the path view draws.
- Phase 5: the fix-verification rate and impact counts.

**Key concepts.** A trace is a disposition plus one hop per device, each with steps such as `PERMITTED(...)`
or `FORWARDED(...)` (`batfish_notes.md`); `testFilters` and its `Line_Content` column; `differentialReachability`
inputs (`pathConstraints`, `headers`, `actions`, `maxTraces`, `invertSearch`, `ignoreFilters`) and columns
(`Flow, Snapshot_Traces, Snapshot_TraceCount, Reference_Traces, Reference_TraceCount`); rows are example
flows, not totals; client-side time limits because the question has no timeout input; why evidence never
changes a verdict.

**Viva questions.**
1. **How do you find the line that caused a FAIL?** The trace step names the ACL that permitted or denied the
   packet. `testFilters` on that flow returns `Line_Content`, the line that matched. For routing outcomes we
   compare the route used in the old trace with the new routes.
2. **When is a fix "verified"?** When, on the patched copy, the target rule's Batfish verdict is PASS, the gate
   checks C1 to C3 pass, and no rule that was PASS on the new snapshot becomes FAIL.
3. **Can a fix change a verdict?** No. The verdict is written first. The fix is advice only and a failure or
   timeout in it gives "not verified", never a different verdict.
4. **What does `differentialReachability` return?** Flows that succeed in one snapshot but not the other, with
   the columns `Flow`, `Snapshot_Traces`, `Snapshot_TraceCount`, `Reference_Traces`, `Reference_TraceCount`, as
   the pybatfish docs list and our 30 Nov experiment confirmed.
5. **Why bound the impact query?** A hostile or large change could make it slow or huge. We search only the
   inventory's zone subnets, list at most 50 flows, and stop at a time limit.
6. **Why "example flows" and not "affected packets"?** Each row is an example flow Batfish picked, not a count
   of all packets. How many rows Batfish returns per changed set is a Phase 2 experiment.
7. **Why status `incomplete_input`?** If a device or link is missing, the impact list may miss flows too.
   Saying "no impact" then would be the same false comfort the gate exists to stop.
8. **What is the no-gate mode?** The existing `batfish_only` workflow: it accepts Batfish's verdict as it is and
   never says UNKNOWN. We did not add a new workflow that means the same thing.
9. **Why pick the failing flow in a fixed sort order?** We have not verified that Batfish's row order is stable,
   and golden files must be deterministic.
10. **What resource risk does fix verification add?** One extra snapshot per FAIL. Batfish keeps snapshots in a
    1 GiB tmpfs, so we delete each verification snapshot after use and measure time and memory in Phase 2.

### Jahanzaib (M4 Ranking + Evaluation)

**You own:**
- ADR 0008, Phases 4 and 5: confusion matrices, false PASS, false FAIL, accuracy, mutation scores, the exact
  McNemar test, `results/gate_value.csv`, charts and the error analysis.
- ADR 0009, Phase 4: per-tree path contributions and template reasons in `changetwin/ranking.py`.
- Phase 6: the numbers for the report chapter on the gate's value.

**Key concepts.** Confusion matrix; false PASS versus false FAIL; mutation score (caught = not PASS) and the
strict score; paired data and McNemar's test; Saabas path contributions, base value and additivity;
TreeSHAP and why we did not use it; explanations never change a priority.

**Viva questions.**
1. **What is a false PASS and why is it the key number?** Expected FAIL or UNKNOWN, but the tool said PASS. It
   is the error that lets a bad change through, so it is what the gate exists to prevent.
2. **Why score only the target rule?** Only the target rule has an expected verdict confirmed by a member.
   Scoring other rules would mean scoring against unconfirmed answers.
3. **Why can the baseline never answer UNKNOWN, and is that unfair?** `batfish_only` accepts Batfish's PASS or
   FAIL as it is, by definition. Part of its false PASS is by design, so we say so and also show `any_warning`,
   the more cautious baseline.
4. **What is the mutation score?** Of the 120 cases that inject a fault, the share each workflow did not call
   PASS, overall and per mutation operator. A stricter version counts only exactly correct answers.
5. **Why McNemar's test?** Both workflows answer the same cases, so the data is paired. McNemar looks only at the
   cases where they disagree. We compute the exact version with `math.comb`, so no new dependency.
6. **How do path contributions work?** Follow the case down each tree; each split changes the class
   probability, and that change is credited to the split's feature. Averaged over 100 trees, base value plus
   contributions equals the forest's probability exactly.
7. **Why not TreeSHAP?** It needs `shap`, a large dependency with compiled parts. Path contributions need no new
   dependency, add up exactly, and are easy to explain. Their weakness, favouring features near the root, is
   stated.
8. **How do you test the explanation?** A Hypothesis test on a small trained forest checks that base value plus
   contributions equals `predict_proba` within 1e-9, and that two runs give the same explanation.
9. **Does the explanation use the labels?** No. It uses the trained model and the eight run-time features only.
   The labels were made by people and are never suggested or touched by the tool.
10. **What if ChangeTwin misses the 0 false PASS target?** We report it as missed, with an error analysis of each
    false PASS. No threshold or test is changed to hide it.

### Huzaifa (M5 Report & Integration)

**You own:**
- All four ADRs, `CLAUDE.md` scope-lock line, threat model controls C45 to C51.
- ADRs 0006 and 0007, Phase 2: schema models `Flow`, `TraceHop`, `RootCause`, `FixSuggestion`,
  `UnintendedImpact`, their validators, and the golden-file update (with the user's approval).
- Phase 3: the report and web sections for root cause, fix advice and impact; the topology and path view.
- Phase 4: `CaseSpec.mutations` and `PriorityExplanation`; the contribution chart and reason in the web app.
- Phases 5 and 6: user manual sections, the report chapter, the demo video segments.

**Key concepts.** Scope lock and why a scope change needs an ADR and the user's approval; validators that tie
new fields to verdicts (root cause only on a changetwin FAIL, explanation only when a priority exists);
rendering untrusted text safely in React (text nodes, no `dangerouslySetInnerHTML`, no string-built SVG);
CSP `default-src 'self'` and why styling uses classes; accessibility beyond colour; golden-file changes only
through `nox -s update-golden`.

**Viva questions.**
1. **Which of the four is a scope extension, and how was it handled?** The differential impact report. CLAUDE.md
   says any scope change needs an ADR and the user's approval. ADR 0007 records the approval of 1 Dec 2026,
   lists what is added and what stays out, and the scope-lock line now names it.
2. **How does the schema stop a root cause from appearing where it should not?** A validator rejects
   `root_cause` unless the workflow is `changetwin` and the verdict is FAIL, as `priority` is constrained today.
3. **How is the SVG made safe from hostile device names?** It is built from React elements; names are text
   nodes; nothing goes through `innerHTML` or `dangerouslySetInnerHTML`; no `href` or event attributes come
   from data; DOM ids come from list indexes.
4. **Why no inline styles in the path view?** The nginx CSP is `default-src 'self'`, which blocks inline style
   attributes. We use CSS classes and SVG presentation attributes and test under the production headers.
5. **How is the drop point shown without relying on colour?** A cross marker, a dashed line after it, a text label
   and the numbered hop list.
6. **How does the UI make sure a fix is never applied?** There is no endpoint or button that applies it, the
   section is labelled "Advice only. Not applied to your files.", and a test checks that no such endpoint
   exists.
7. **Why can't the UI say "no unintended impact" on a timeout?** A timeout or incomplete input means we do not
   know. Showing "none" would be a false comfort, which is the very thing ChangeTwin exists to avoid.
8. **What happens to the golden files?** The new fields change the demo and pilot results once in Phase 2. That
   goes through `nox -s update-golden -- --reason "..."`, which logs the reason in `docs/golden-changes.md`, and
   only with the user's approval.
9. **Why are contribution values rounded?** Golden files are compared exactly. Rounding to 4 decimals keeps tiny
   floating-point differences from failing CI, and the sum check allows 0.001 for the rounding.
10. **What did you not change in this PR?** No code and no `schema.py`. The ADRs list the schema changes as
    planned work for the owning phase.

---

## Part 3. Whole-team pitch

**The 60-second version (any member can give it).**

> A network engineer wants to change a router's configuration and asks: is it safe? Batfish can model the
> network and answer, but it can say "safe" when it simply could not see the problem, because a file was
> missing, a link was missing, or a command was not understood. ChangeTwin checks six business rules, and for
> each one it first checks that everything the rule depends on was present and understood. Only then does it
> accept Batfish's answer; otherwise it says UNKNOWN and tells you what is missing.
>
> When a rule fails, ChangeTwin shows the exact packet, the line in your change that caused it, and a minimal
> fix, which it checks with Batfish on a copy. It never touches your files and never deploys anything. It also
> lists traffic the change affects beyond the six rules, draws the failing path on your own network map, and
> ranks failures High, Medium or Low with the reasons behind the ranking.
>
> And we measured it: on the same 150 test cases we compare ChangeTwin with plain Batfish, counting how often
> each says "safe" when it should not. Our target is zero for ChangeTwin, and we report the baseline's number
> honestly, whatever it is.

**Three things to stress if the panel pushes.**
1. **Honesty over confidence.** ChangeTwin prefers UNKNOWN to a false PASS, and the same idea runs through the
   enhancements: "not verified", "timed out" and "incomplete input" are shown as such, never as good news.
2. **Evidence never overrides the verdict.** The fix, the impact list, the drawing and the explanation all sit
   beside the verdict. None of them can turn a FAIL into a PASS.
3. **Measured, not claimed.** The gate's value is a number from a paired comparison on the same cases,
   recreated by `nox -s evaluate`.

**Who answers what.**
- Input files, line mapping, patched copies, mutations: **Owais**.
- Batfish questions, the gate, fix verification, the impact query, the no-gate workflow: **Hasan**.
- Ranking, explanations, metrics, McNemar, charts: **Jahanzaib**.
- Formats, API, web app, the drawing, security of rendering, scope and ADRs, release: **Huzaifa**.
