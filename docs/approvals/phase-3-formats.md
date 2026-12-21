# Phase 3 result-format changes: member approvals

**What is being approved:** the Phase 3 schema pull request, Phase 3 task 3 (`changetwin/schema.py`, the exported
JSON Schemas `docs/schemas/result.schema.json` and `docs/schemas/case.schema.json`, the examples in
`docs/schemas/examples/` and the web types in `web/src/report/result.ts`). It adds `rules[*].fix_hint`
(ADR 0012 upgrade 3), `rollout` (ADR 0013 item 7) `lint_incomplete` (issue #81) and `rules[*].root_cause_not_built` (issue #107) to `result.json`, and lets
pilot case ids carry a `P` (Phase 3 decision D1). These change the formats that all four members approved in
Phase 0 (`docs/approvals/phase-0-formats.md`), so the Phase 3 exit gate needs the same review by all four members.

**Why this file exists:** the teammates have no GitHub accounts, so their reviews happen offline (in person or
through a shared link). The team lead records each review here.

**Who fills it in:** only Huzaifa (team lead) fills in the tables below, after each member has actually reviewed
the pull request. Claude Code never fills, suggests or pre-fills any cell.

## Fields under review

| # | Field | Shape | Rule the model checks |
|---|---|---|---|
| 1 | `rules[*].fix_hint` | `FixHint {check, summary, devices, insufficient_info, links, lines, blocks}` or absent | only on a `changetwin` UNKNOWN; answers the first failed check; only that check's fields filled; at least one item |
| 2 | `fix_hint.check` | `C1`, `C2` or `C3` | equals the rule's first failed check |
| 3 | `fix_hint.summary` | one line, at most 500 characters | no control characters |
| 4 | `fix_hint.devices[]` | `DeviceHint {device, expected_file, present_files}` | `expected_file` = `configs/<device>.cfg`; `present_files` only that device's `.cfg`/`.txt`, sorted; device in `missing_devices` |
| 5 | `fix_hint.insufficient_info` | boolean | C1 only |
| 6 | `fix_hint.links[]` | `LinkHint {a, b}`, each `LinkEndHint {device, interface, config_file, interface_configured}` | ends differ; `config_file` and `interface_configured` both set or both null; link in `missing_links` |
| 7 | `fix_hint.lines[]` | `LineHint {snapshot, file, line, status, text, text_cut, block, previous}` | `status` in `found`, `no_line`, `file_not_read`, `outside_file`; text only when found, at most 1000 characters, may be empty; block holds the line; previous ends on the line before; matches a related warning |
| 8 | `HintBlock` | `{kind, name, name_cut, start, end}` | `kind` in `acl`, `routing`, `interface`, `banner`, `other`; name at most 1000 characters, not empty; start ≤ end |
| 9 | `fix_hint.blocks[]` | `BlockHint {device, block, problem}` | `problem` in `not_defined`, `not_found` (C3 failures with no warning) |
| 10 | `rollout.status` | `safe_order_found`, `no_safe_order_found`, `not_applicable`, `not_checked`, `capped`, `timed_out`, `incomplete_input`, `error` | reason required for the last five except `not_applicable`; after a gate failure only `incomplete_input`, `not_applicable`, `not_checked` |
| 11 | `rollout.devices_changed` | sorted device names, at most 64 | `not_applicable` for at most 1; a search or `capped` needs at least 2 |
| 12 | `rollout.user_order`, `rollout.safe_order` | device lists or null | each an order of exactly the changed devices; `safe_order` only for `safe_order_found`; it avoids every listed unsafe state |
| 13 | `rollout.exhaustive` | boolean | true only for a finished search of at most 4 devices, and then required |
| 14 | `rollout.states_checked`, `rollout.snapshot_cap` | counts (cap 1 to 10 000) | checked ≤ cap; `capped` means checked = cap; exhaustive means checked ≤ 2^k − 2; no states for `not_applicable`/`not_checked` |
| 15 | `rollout.unsafe_states_found`, `rollout.unsafe_states[]` | count and `UnsafeState {applied, rule, verdict, reason}`, at most 64 listed | sorted by size, devices, rule; FAIL or UNKNOWN only; `applied` a proper non-empty subset; every found state listed up to 64 |
| 16 | `lint_incomplete[]` | `LintNotUnderstood {file, block, line, text, reason}` or absent | sorted, each once; `changetwin` only |
| 17 | `case.yaml` `id` | `Tn-<code>-NN` or `Tn-<code>-PNN` | prefix still matches topology and category |
| 18 | `rules[*].root_cause_not_built` | one line, at most 500 characters, or absent | a `changetwin` FAIL has exactly one of `root_cause` and this; set nowhere else (issue #107) |
| 19 | `check_result_complete_phase3()` | function | requires `rollout`, `lint_incomplete` and a `fix_hint` on every `changetwin` UNKNOWN |

## Member reviews

| Member | Date | How they reviewed (in person / link) | Decision | Requested changes |
|---|---|---|---|---|
| Owais (2023F-BCNS-001) | | | | |
| Hasan (2023F-BCNS-016) | | | | |
| Jahanzaib (2023F-BCNS-027) | | | | |
| Huzaifa (2023F-BCNS-047) | | | | |

Recorded by: (left blank for Huzaifa)
