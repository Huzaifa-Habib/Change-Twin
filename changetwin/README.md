# changetwin (Python package)

**Purpose.** The ChangeTwin engine: input and inventory (M1), Batfish verification (M2), coverage gate (M3)
and failure ranking (M4). The engine modules arrive in Phase 2.

**What is here in Phase 0**
- `__init__.py`: package docstring and `__version__`.
- `errors.py`: `ChangeTwinError` and its subclasses `SchemaError`, `GoldenFileError`, `UploadRejectedError`
  and `TrainingError` (M4, with `FeatureRowError`, `LeakageError`, `ModelIntegrityError`).
- `schema.py`: frozen Pydantic models for the four data formats (PROJECT_SPEC section 4, ADR 0004):
  `Inventory`, `RulesFile`, `CaseSpec`, `Result` (and `ResultBody`, a result without its volatile
  fields). Loaders `load_inventory`, `load_rules`, `load_case`, `load_result` read files of at most 1 MiB,
  parse YAML only with `yaml.safe_load`, and raise `SchemaError` with a short message. Cross-file checks
  `check_rules_against_inventory`, `check_result_against_rules`, `check_result_against_case`; also
  `is_valid_identifier` and `json_schema`.
- `golden.py`: the golden regression checker used by `nox -s regression` and `nox -s update-golden`.
  A golden file has the shape of `schema.ResultBody`. Public functions: `load_golden_dir`,
  `load_golden_case`, `summary_line`, `format_change_line`, `record_golden_change`, `main`.

**Example**
```python
from pathlib import Path
from changetwin.schema import check_rules_against_inventory, load_inventory, load_rules

examples = Path("docs/schemas/examples")
rules = load_rules(examples / "rules.yaml")
check_rules_against_inventory(rules, load_inventory(examples / "inventory.json"))
rules.by_id("R1").expect
# <Expect.DENY: 'DENY'>

from changetwin.golden import load_golden_dir, summary_line

cases = load_golden_dir(Path("tests/golden"))
summary_line(cases, Path("tests/golden"))
# 'regression: 0 golden cases (tests/golden has no case files yet)'
```
Command line: `uv run python -m changetwin.golden check tests/golden`.

## `ios_blocks.py`: config blocks and line mapping (M1, Phase 2 task 1)

**Purpose.** Pure text handling of Cisco IOS configs for the rest of the engine. No Batfish, no
`api`/`web`/`ml` imports (checked by `tests/unit/test_ios_blocks.py`).

**Block rules** (PROJECT_SPEC section 6, with the measured Batfish behaviour of
`docs/batfish_notes.md` experiments 1 and 2):
- A block starts at a line with no leading whitespace and owns the indented lines under it.
- A blank line or a `!` in column 0 ends a block and belongs to no block. An indented ` !` stays inside
  the open block. An indented line with no open block belongs to no block.
- Consecutive numbered `access-list N` lines with the same `N` are one block named `access-list N`.
- A multi-line `banner motd ^C ... ^C` is one block up to its closing delimiter.
- Block names are the header with whitespace runs made single; kinds are `acl`, `routing` (`router ...`
  and each `ip route ...` line), `interface`, `banner` and `other`.
- Lines are numbered from 1 and only `\n` breaks a line (`\r\n` counts once), the numbering Batfish uses
  for `parseWarning.Line` on LF and CRLF files (experiment 2). A carriage return without a line feed is
  refused with `ConfigTextError`, because Batfish's numbering for it was never measured.

**Line mapping.** `ParsedConfig.map_line(line)` and `locate(snapshot, file, line)` return a
`LineMapping` with the containing block and, by Phase 1 finding 4, the block that ends on the line just
before (a warning on the first line after a block counts against that block too, because Batfish reports
`ip inspect` on the next line). Two blocks that touch, such as consecutive `ip route` lines, therefore
both count for a warning on the second one. A line outside every block, or a file not in the snapshot, is
`mapped == False`; the coverage gate must count such a warning as related (C3).

**Block diff.** `diff_configs(old, new)` and `diff_snapshots(old, new)` compare blocks by name (all
blocks of one name together) and give `BlockChange` items (`added`, `removed`, `modified`) with the
removed and added lines and their own line numbers. Trailing whitespace and LF/CRLF are not changes.

**Patched copy (ADR 0006).** `apply_edits(config, edits)` is the pure text edit; `build_patched_copy`
copies a snapshot into a fresh `tempfile.mkdtemp` folder inside a work folder (outside the input) and
applies `LineEdit`s (`remove`, `insert_before`, `replace`, addressed by original line number, with an
optional `expected` text guard). `patched_copy` is the context manager that deletes the copy afterwards.
The input folder is only read; symbolic links and unsafe file names raise `PatchError`.

**Public interface**
- Types: `ConfigLine`, `Block` (`name`, `kind`, `lines`, `start`, `end`, `acl_name`, `interface_name`),
  `BlockKind`, `ParsedConfig` (`text()`, `line()`, `block_at()`, `map_line()`, `blocks_named()`,
  `acl_blocks()`), `LineMapping` (`block`, `previous`, `blocks`, `block_names`, `mapped`),
  `BlockChange`, `ChangeStatus`, `FileDiff`, `LineEdit`, `EditAction`.
- Functions: `split_lines`, `parse_config`, `read_config`, `read_snapshot`, `locate`, `diff_configs`,
  `diff_snapshots`, `apply_edits`, `build_patched_copy`, `patched_copy`.
- Errors (in `errors.py`): `ConfigTextError`, `PatchError`.

**Example** (demo case 3)
```python
from pathlib import Path
from changetwin.ios_blocks import diff_snapshots, locate, read_snapshot

new = read_snapshot(Path("cases/demo/case3/new"))
locate(new, "configs/edge.cfg", 37).block_names
# ('ip access-list extended GUEST_IN',)
old = read_snapshot(Path("cases/demo/case3/old"))
[
    (c.name, c.status.value, [l.number for l in c.added_lines])
    for d in diff_snapshots(old, new)
    for c in d.changes
]
# [('ip access-list extended GUEST_IN', 'modified', [37])]

## Secret masking (`masking.py`, M1)

**Purpose.** Mask passwords and community strings in the copies ChangeTwin shares: the evidence files
and the report (threat model control C34). **Never** call it on a config given to Batfish (control C35): a
masked line can itself cause a parse warning and change the verdict. The module is pure and imports only
the standard library (checked by `tests/unit/test_architecture.py`). It was moved here from
`tools/evidence.py` in Phase 2 task 3 with the same behaviour; `tools/evidence.py` switches to it in task 13.
The file is not called `secrets.py` (the name in the first plan) because `.gitignore` and the pre-commit
hook `forbid-secret-files` block that name on purpose.

**What it masks.** The word after `password`, `secret`, `authentication-key`, `key-string` and `md5` (after
an optional one-digit encryption type), the word after `community`, the community of
`snmp-server host <addr> [traps|informs] [version <v> [<level>]] <community>`, and server keys
(`tacacs-server key`, `radius-server key`, and `key <type> <value>` in a server block). Keywords match whole
words in any case. Each secret becomes `<masked>`; all spacing and line endings stay exactly as they were,
and masking twice changes nothing.

**Public names**
- `MASK`: the replacement text, `"<masked>"`.
- `mask_line(line)`, `mask_text(text)`: return the masked text and the number of values replaced.
- `mask_value(value)`: masks every string inside a JSON value; keys, numbers, booleans and nulls are kept.
- `mask_answer(answer)`: masks only `answerElements[i].rows` of a raw Batfish answer and returns a copy.
- `JsonValue`: the type of a value parsed from JSON.

**Example**
```python
from changetwin.masking import mask_line, mask_text

mask_line("enable secret 5 $1$abcd$xyz")
# ('enable secret 5 <masked>', 1)
mask_text("hostname edge\nsnmp-server community public RO\n")
# ('hostname edge\nsnmp-server community <masked> RO\n', 1)

## Inventory loader and dependency sets (M1, Phase 2 task 2)

**`inventory.py`** is the file edge of M1. It finds the inputs of a lab network folder (`inventory.json`,
`rules.yaml`, `configs/`) or a case folder (`inventory_old.json`, `inventory_new.json`, `rules.yaml`,
`old/configs/`, `new/configs/`), keeps every path inside a base folder, and validates through `schema.py`
(YAML only through `yaml.safe_load`).
- `resolve_inside(base, *parts)`: joins relative parts; refuses absolute parts, `..`, symlinks and anything that
  resolves outside `base` (`UnsafePathError`). `resolve_named_dir(base, name)` also checks the identifier rule.
- `load_network(folder, base=...)` → `NetworkInputs`; `load_case_inputs(folder, base=...)` → `CaseInputs`
  (both inventories, same topology, every rule zone and device in each inventory; otherwise `SchemaError`).
- `read_configs(snapshot_folder, base=...)` → `ConfigFiles`: device name → text for readable `.cfg`/`.txt`
  files, and `unreadable` (file, reason) for files over 20 MB, not UTF-8, badly named or duplicated. A missing
  file is not an error here: the coverage gate (C1) reports it.

**`dependency.py`** builds the dependency set of PROJECT_SPEC section 6 for each rule in one snapshot.
- `build_graph(inventory)`: a NetworkX multigraph, one edge per inventory link (key = link index).
- `path_elements(graph, source, targets)`: devices and links on any simple path. It does not list paths; it
  uses the biconnected components (block-cut tree), which gives the same answer in polynomial time. A
  Hypothesis test compares it with a brute-force listing of every simple path.
- `dependency_set(inventory, rule, configs)` → `DependencySet` with `devices`, `links`, `interfaces` (link
  interfaces plus source and destination zone interfaces), `acl_blocks`, `undefined_acls`, `routing_blocks`
  (`router …` and each `ip route …` line on the path devices), `devices_without_config`, and `blocks` (interface,
  ACL and routing blocks, for gate check C3). `dependency_sets(inventory, rules, configs)` does all six rules.
- Blocks are named by `BlockRef(device, header)`, the block's first line as written (`ip access-list extended
  GUEST_IN`, `router ospf 1`, `ip route 0.0.0.0 0.0.0.0 203.0.113.2`; numbered ACLs `access-list N`).
  `read_config_summary` is a minimal reader of block headers and `ip access-group` lines. Switching it to
  `ios_blocks.py` (its block kinds and ACL blocks) is a planned round-2 follow-up; the `BlockRef` names stay.
- A rule naming a zone or device that is not in the inventory raises `DependencyError`.

Note on T2: edge, core1, core2, floor1, floor2 and dc form one biconnected component, so every simple path
between two of them may pass through any other (for example floor1–core1–floor2–core2–dc). Every T2 rule
except R6 therefore depends on all six of these devices and their nine links.

**Example**
```python
from pathlib import Path
from changetwin.dependency import dependency_sets
from changetwin.inventory import load_case_inputs, read_configs

case = load_case_inputs(Path("cases/demo/case1"), base=Path("cases"))
configs = read_configs(Path("cases/demo/case1/new"), base=Path("cases"))
r1 = dependency_sets(case.inventory_new, case.rules, configs.texts)["R1"]
r1.devices, r1.devices_without_config
# (('core', 'dc', 'edge'), ('core',))
```

## `batfish_client.py` (M2, Batfish client; owner Hasan)

**Purpose.** Loads the old and new snapshots of a case into Batfish and returns the PROJECT_SPEC section 6
facts of both as frozen dataclasses. It computes no verdict; the gate and the verdict (M3) read these facts.

**Layers.**
- *Pure parsing:* `parse_file_status`, `parse_init_issues`, `parse_parse_warnings`, `parse_layer3_edges`,
  `parse_undefined_references`, `parse_reachability`, `parse_differential`. Each takes a raw answer (the JSON
  the service sent, the same shape `tools/evidence.py` saves), checks `status == "SUCCESS"` and the column
  names measured in `docs/batfish_notes.md` (`EXPECTED_COLUMNS`), and raises `BatfishAnswerError` for
  anything else. Also `zones_touched`.
- *Orchestration:* `collect_case_facts(backend, CaseInput)` asks `fileParseStatus`, `initIssues`,
  `parseWarning`, `layer3Edges`, `undefinedReferences` and `reachability` (SUCCESS and FAILURE for each rule)
  of both snapshots, and `differentialReachability` (new against old) per rule, plus the optional ADR 0007
  impact query (`zone_packets`: one question per source zone, experiment 9). `load_evidence_facts(folder)`
  parses a saved `evidence/<group>/<case>/` folder into the same `CaseFacts` without Batfish.
- *Batfish edge:* `BatfishClient.collect(CaseInput)` and `PybatfishBackend`. pybatfish is imported only
  inside the edge functions, so the package works without the `integration` group. Each run uses its own
  network `<prefix>-<12 hex digits>` (`unique_network_name`, `temporary_network`), deleted afterwards, also
  on failure. Snapshot folders are checked first (`check_snapshot_dir`: a real directory with a real
  `configs/` of regular `.cfg`/`.txt` files) and given to Batfish unmasked (threat model C35).

**Data types.** `CaseFacts` (`old`, `new`, `differential`, `versions`, `impact`), `SnapshotFacts`
(`files`, `init_issues`, `parse_warnings`, `layer3_edges`, `undefined_references`, `reachability`,
`rule(id)`, `nodes`), `RuleReachability` (`success`, `failure`, `*_dispositions`, `traces`), `FlowTraces`,
`Flow`, `Trace` (`disposition`, `hops`, `nodes`), `Hop` (`steps`, `in_interface`, `out_interface`), `Step`
(`filter`, `filter_type`, `routes`), `Route`, `RuleDifferential` (`changed_flows`), `DifferentialFlow`,
`PacketSpec` (`rule_packets`, `zone_packets`), `BatfishVersions`.

**Errors** (`changetwin/errors.py`): `BatfishError` and its subclasses `BatfishInputError` (bad folder,
packets or prefix; nothing is sent), `BatfishServiceError` (service unreachable or failing) and
`BatfishAnswerError` (the answer's shape differs from what was measured).

**Example**
```python
from pathlib import Path
from changetwin.batfish_client import load_evidence_facts

facts = load_evidence_facts(Path("evidence/demo/case1"))
facts.new.rule("R1").failure_dispositions
# ('INSUFFICIENT_INFO',)
[t.nodes for t in facts.new.rule("R1").traces]
# [('edge',)]
facts.rule_differential("R3").changed_flows
# 1
```
With Batfish running (`docker compose up -d`), `BatfishClient().collect(CaseInput(old_dir, new_dir,
old_packets, new_packets))` returns the same facts live; `tests/integration/test_batfish_client.py` checks
that the live facts of the five demo cases equal the saved ones.

## Ranking features (M4, `features.py`)
Owner: Jahanzaib (agent `jahanzaib-m4`), Phase 2 task 6. Builds the eight features of `ml/features.md`
(PROJECT_SPEC section 8) for one failing rule entry of a `changetwin` result. PASS, UNKNOWN and other
workflows get no vector. Missing or out-of-range values raise `FeatureRowError`; nothing is imputed.
`change_type` maps ACL to 1, ROUTE to 0 and MIXED to 1. It imports only the standard library,
`changetwin.schema` and `changetwin.errors` (never `ml/`, `api/`, `web/` or pybatfish; tested).
- `FEATURE_NAMES`, `RULE_COUNT`, `FeatureVector` (`values()`, `as_dict()`).
- `build_features(result, rule)` (run time), `build_all_features(result)` (one per FAIL entry),
  `build_dataset_features(result, case, rules, rule)` (runs `check_result_against_rules` and
  `check_result_against_case` first; case fields are never features).
- `change_acl`, `coverage_ratio`, `unknown_rules`, `failing_rules`, and `anomalies(vector)` (0 changed
  flows or a 0-hop trace on a FAIL, listed for the error analysis).

```python
from changetwin.features import build_all_features

[v.as_dict() for v in build_all_features(result)]
```

## Advisory ACL lint (M1, `acl_lint.py`)
Owner: Owais (agent `owais-m1`), Phase 2 task 11, ADR 0013 item 9. Flags risky edits in the **changed ACL
blocks only** with five fixed codes and fixed message templates (`MESSAGES`): `PERMIT_IP_ANY_ANY`,
`DENY_REMOVED_ABOVE_PERMIT`, `SHADOWED_LINE`, `SHADOWING_LINE`, `DENY_WITHOUT_LOG`. Findings are
`changetwin.schema.LintFinding` objects, sorted and unique, ready for `Result.lint`; `line` is in the old
file for a removed line, otherwise the new file.

**Lint never changes a verdict.** Every function is pure; the module imports only `ios_blocks`, `schema`,
`errors` and `pydantic.ValidationError`, never names a verdict, rule result or `Result`, and does not change
its inputs (all tested in `tests/unit/test_acl_lint.py`).

**What is understood.** Named `ip access-list standard|extended NAME` and numbered `access-list N` (standard
1-99/1300-1999, extended 100-199/2000-2699): optional sequence number, `permit`/`deny`/`remark`, protocol
(`ip`, a name or 0-255), `any`/`host A`/`A WILDCARD` (parsed by `ipaddress`), tcp/udp ports (`eq` one or more,
`neq`, `lt`, `gt`, `range`; numbers or a short list of IOS names), `established`, `log`, `log-input`.
Shadowing is single-line containment (one earlier line covers every packet of the added one).

**Not understood is never "clean".** Anything else (object groups, `time-range`, `fragments`, ICMP types,
`log` with a cookie, unknown port names, sequence numbers out of file order, non-ASCII or over-long lines) is
listed in `LintReport.not_understood` with a fixed reason and is never guessed. `LintReport.is_complete()` is
true only when nothing was skipped or truncated; `incomplete_blocks()` names the blocks whose lack of
findings means nothing. Demo cases 3 and 5 show this: their `log GUESTTAG`/`log PRINTTAG` lines are listed.

**Limits.** No regular expression runs on config text (words only, so linear time). `MAX_LINE_CHARS` 1000,
`MAX_ACL_LINES` 1000 per changed block, `MAX_COMPARISONS` 2,000,000 per run for the shadow checks,
`MAX_FINDINGS` 1000 (`truncated` is set past it). Past a limit, the block is listed as not understood.

**Batfish confirmation.** `parse_unreachable_rows(rows)` reads raw `filterLineReachability` rows strictly
(`LintError` on another shape); `confirm_with_batfish(report, rows, checked_devices)` sets
`batfish_confirmed` on `SHADOWED_LINE` (line is `Unreachable_Line`) and `SHADOWING_LINE` (line is in
`Blocking_Lines`), as measured in experiment 10. Lines without a sequence number, numbered ACLs and devices
not asked stay `None`.

- Types: `LintReport`, `NotUnderstood`, `UnreachableLine`. Constants: `MESSAGES`, `WATCHED_RULES` (R1, R5),
  the four limits.
- Functions: `lint_change(old, new, watched=None)`, `watched_acls(inventory, rules, snapshot)`,
  `parse_unreachable_rows(rows)`, `confirm_with_batfish(report, rows, checked_devices)`.
- Error (in `errors.py`): `LintError`.

```python
from pathlib import Path
from changetwin.acl_lint import lint_change, watched_acls
from changetwin.inventory import load_network
from changetwin.ios_blocks import read_snapshot

net = load_network(Path("networks/T1"), base=Path("networks"))
old = read_snapshot(Path("networks/T1"))
new = read_snapshot(Path("tests/integration/fixtures/experiments/shadowing_line"))
report = lint_change(old, new, watched_acls(net.inventory, net.rules, new))
[(f.code.value, f.line) for f in report.findings]
# [('DENY_WITHOUT_LOG', 37), ('SHADOWING_LINE', 37)]
```
