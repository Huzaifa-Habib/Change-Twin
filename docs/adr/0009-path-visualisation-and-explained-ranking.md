# ADR 0009: Show the failing path on the topology and explain each ranking

- **Status:** Accepted
- **Date:** 2026-12-01
- **Approval:** Approved by the user (Huzaifa, team lead) on 2026-12-01 ("adopt all four top ideas and write
  the ADRs"). This ADR records a planned feature. Nothing in it is built yet.

## Context
Two parts of the report are hard to read today:
- A FAIL is described in words and counts. The engineer cannot see *where* in the network the traffic went
  or stopped. ADR 0006 adds the hop-by-hop path of one failing flow (`TraceHop` lists), and
  `inventory_new.json` already holds every device, link and zone (PROJECT_SPEC section 4).
- A High, Medium or Low priority comes from a Random Forest (PROJECT_SPEC section 8) with no reason attached.
  An engineer, or an examiner, cannot tell which of the eight features drove it.

For the explanation we considered two methods:
1. **TreeSHAP** through the `shap` package. Well known, with a consistency guarantee. It is a large new
   dependency with compiled parts (it pulls in `numba` and `llvmlite`), which adds supply-chain surface
   (`pip-audit`, lockfile size, wheel availability for Python 3.12 on every member's machine).
2. **Per-tree path contributions** (the "Saabas" method). For each tree, follow the sample's path from root to
   leaf; each split moves the predicted class probability, and that change is credited to the split's
   feature. Averaged over the 100 trees, the contributions plus the training-set base value add up exactly to
   the forest's predicted probability. It needs only `scikit-learn`'s public tree arrays
   (`estimators_[i].tree_`: `feature`, `threshold`, `children_left`, `children_right`, `value`), about fifty
   lines of code and no new dependency.

## Decision
**Visual failing path.** The web app draws the topology from `inventory_new.json` (devices as nodes, links as
edges, zones as labelled stubs) and highlights the failing flow's path from ADR 0006 hop by hop:
- The layout is computed in our own TypeScript code (a deterministic layered layout over at most 8 devices),
  with no new graph library.
- The SVG is built from React elements. Every name is a React text node.
- The drop point is marked by **shape, line style and a text label**, not colour alone: a cross marker on the
  device, a dashed edge after it, and the label "Dropped here: DENIED_IN by GUEST_IN, line 3" (text from the
  result).
- Next to the drawing there is an ordered list of the hops in text ("1. edge, in GigabitEthernet0/1, permitted
  by GUEST_IN"), which is also the accessible description of the SVG (`role="img"` with `aria-labelledby`).
  Every hop is reachable with the keyboard, with a visible focus state.
- The old and new paths can be shown one after the other, so the change is visible.

**Explained ranking.** We will use **per-tree path contributions** (option 2). Reasons: no new dependency;
exact additivity, which a test can check; and it is easy to explain in the viva ("follow each tree, credit
each split"). Its known weakness, that it can favour features split near the root, is acceptable for a
100-tree forest of depth 4 with eight features, and the report says which method is used. For each ranked
FAIL:
- the contribution of each of the eight features to the predicted class's probability, sorted by size;
- the base value (the training-set share of that class);
- a plain-English reason built from a fixed template and the top two contributions, for example "Ranked
  High mainly because the rule is protected and priority 3; the number of changed flows added a little."

The explanation never changes the priority, the verdict or the model. It is computed from the same loaded
model whose SHA-256 was checked (threat model C19).

## Scope
**In scope:** a topology and path view for every FAIL with a root cause (ADR 0006); a hop list in text; per-
feature contributions and a template reason for every ranked FAIL.

**Out of scope:** an interactive network editor; drawing UNKNOWN or PASS paths (UNKNOWN shows the missing
device or link from the coverage gate in the same drawing, marked in text, but no path); global model
explanations beyond the evaluation's own feature importance; any new graph or explanation dependency;
free-text explanations written by a language model.

## Owners and phases
| Part | Owner | Phase |
|---|---|---|
| Topology and path view, hop list, accessibility, contribution chart and reason in the web app | Huzaifa (M5) | 3 (path view), 4 (ranking explanation view) |
| Path-contribution function in `changetwin/ranking.py`, the reason templates, tests | Jahanzaib (M4) | 4 |
| The `TraceHop` path data (from ADR 0006) | Hasan (M2) | 2 |

## Planned changes to `changetwin/schema.py` (Phase 4, M5; not made by this ADR)
- `TraceHop` (defined for ADR 0006) is reused; no extra path field.
- New model `FeatureContribution`: `feature` (an enum of the eight feature names in `ml/features.md`),
  `value` (the feature value), `contribution` (float, rounded to 4 decimal places so golden files are stable).
- New model `PriorityExplanation`: `method` (`path_contributions`), `probability` (the forest's predicted
  probability for the chosen class), `base_value`, `contributions` (exactly eight, sorted by absolute
  contribution, then name), `reason` (bounded plain text).
- `RuleResult` gains `priority_explanation: PriorityExplanation | None`, required exactly when `priority` is
  set. A validator checks that `base_value` plus the contributions equals `probability` within 0.001 (the
  tolerance covers the 4-decimal rounding).

## Security considerations
- **SVG from untrusted names.** Device, interface, zone and ACL names come from user files. They are checked
  by the schema patterns, and the UI uses them only as React text nodes or attribute values React escapes.
  The SVG is never built as a string, never set through `innerHTML` or `dangerouslySetInnerHTML`, and never
  contains `href`, `xlink:href`, `<foreignObject>` or event attributes built from data. DOM ids are made from
  list indexes, not from names (threat model C50).
- **CSP.** The view works under the nginx CSP `default-src 'self'`: styling uses CSS classes and SVG
  presentation attributes, not inline `style` attributes, and is tested with the production headers.
- **Explanation text.** The reason is built from fixed templates and the enum of feature names; no config
  text goes into it (threat model C51).

## Acceptance tests
- Web (M5, Vitest and React Testing Library): the path view renders hostile names (`<script>`, `"><svg
  onload=...>`, very long names) as text, with no extra elements; the drop point has a text label and a
  non-colour marker; the hop list matches the path; keyboard navigation reaches every hop; jsx-a11y lint
  passes.
- Web: the view works with the production CSP in the compose stack (Phase 3 exit gate).
- Unit (M4): for random feature rows (Hypothesis) on a small trained forest, base value plus contributions
  equals `predict_proba` within 1e-9 before rounding; the reason template names the two largest contributions;
  the explanation is identical across runs.
- Schema (M5): `priority_explanation` is rejected when `priority` is null, and when the sum check fails.

## Risks
- **Layout looks messy on T2** (two paths per rule). Mitigation: a fixed layered layout per topology level;
  check it on all three networks in Phase 3.
- **Contributions are misread as causes.** Mitigation: the UI says "how the model weighed this case", not
  "why the failure happened"; the root cause (ADR 0006) answers the second question.
- **Path contributions disagree with SHAP.** Accepted: we document the method and its weakness; we do not
  claim SHAP's guarantees.

## Consequences
- The report shows where traffic goes and stops, and why the model ranked a failure as it did.
- More web code and tests in Phases 3 and 4; no new dependencies.
