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
- `golden.py` (M5, Phase 2 task 14): the golden generator and regression check used by
  `nox -s regression` and `nox -s update-golden`. `generate_golden` runs every case of `GOLDEN_SETS`
  (the five demo cases) offline from `evidence/` through `pipeline.run_case` under all three workflows;
  `golden_bytes` drops the volatile fields (`created_at`, `git_commit`) and writes sorted, indented UTF-8
  JSON with an LF end, so a run twice gives byte-identical files. `compare_golden` lists every missing,
  differing or extra file; `write_golden` makes the folder match. Set, case and workflow names must
  match the id pattern (`check_name`) and every path stays inside its base folder. A golden file has
  the shape of `schema.ResultBody`. Other public functions: `load_golden_dir`, `load_golden_case`,
  `golden_relpath`, `golden_body`, `summary_line`, `format_change_line`, `record_golden_change`, `main`.
  Because it runs the pipeline, it sits in the top import layer with `cli`.

**Example**
```python
from pathlib import Path
from changetwin.schema import check_rules_against_inventory, load_inventory, load_rules

examples = Path("docs/schemas/examples")
rules = load_rules(examples / "rules.yaml")
check_rules_against_inventory(rules, load_inventory(examples / "inventory.json"))
rules.by_id("R1").expect
# <Expect.DENY: 'DENY'>

from changetwin.golden import compare_golden, generate_golden

fresh = generate_golden(Path("cases"), Path("evidence"))  # 15 files, offline
compare_golden(fresh, Path("tests/golden"))
# []  (one message per missing, differing or extra file otherwise)
```
Command line: `uv run python -m changetwin.golden check tests/golden` (what `nox -s regression` runs) and
`uv run python -m changetwin.golden update tests/golden --reason "<why>"` (what `nox -s update-golden`
runs; use the nox session).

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

## `change_type.py`: change type of a user upload (M1, Phase 2 task 12, issue #5)

**Purpose.** A dataset case states its `change_type` in `case.yaml`; a user upload has none, so this module
derives it from the block diff of the old and new snapshots (ADR 0004, PROJECT_SPEC section 4): `ACL`,
`ROUTE` or `MIXED`. A change it cannot check is refused with `OutOfScopeChangeError` (in
`changetwin/errors.py`). The API message for it comes with the upload endpoint (Phase 3, M5). Pure text
handling: it imports only the standard library, `errors`, `ios_blocks`, `masking` and `schema` (tested).

**What each added or removed line counts as.** The module fails closed: a line is accepted only when it is
on one of these lists.

| Class | Lines |
|---|---|
| ACL | entries of `ip access-list standard\|extended NAME` (`[seq] permit\|deny\|remark`); numbered IPv4 `access-list N permit\|deny\|remark` (N in 1-199, 1300-2699); `ip access-group NAME in\|out` on an interface (applying an ACL is an ACL change) |
| ROUTE | `router ospf N` and its sub-commands in `OSPF_COMMANDS` (`redistribute` only of `static`, `connected`, `ospf`); IPv4 static routes `ip route PREFIX MASK ...`; `ip ospf ...` on an interface |
| Neutral (accepted, sets no type) | `hostname`, `version`, `end`, a closed `banner`, an indented `!`; the header of an Ethernet or loopback interface and its `description`, `ip address`, `shutdown` (with or without `no`) |
| Out of scope (refused) | NAT, VPN (`crypto`, tunnel, dialer, virtual-template interfaces), Wi-Fi, IPv6, VRFs, routing protocols other than OSPF and static routes (`OUT_OF_SCOPE_COMMANDS`) |
| Unknown (refused) | everything else, for example `ntp server`, `ip helper-address`, a subinterface, or an indented line under a command with no sub-mode |

**Decision.** Any out-of-scope or unknown line refuses the whole change, even next to a valid ACL edit. Then:
ACL lines only give `ACL`, routing lines only give `ROUTE`, both give `MIXED`, and neither (an empty diff, or
only interface descriptions, addresses, host names or banners) is refused.

**Extra fail-closed checks.** A changed indented line outside every block (the block diff cannot see it, but
Batfish may read it) is refused; so is a change in a banner that is never closed (it would hide later lines as
banner text). A file that is only in the old snapshot is not classified: it is missing input, which the
coverage gate reports (C1); it is listed in `missing_from_new`. A file only in the new snapshot is classified
line by line.

**Messages.** Plain text. They name the file (only when it is a plain path), line number, snapshot and a fixed
reason, plus at most two keyword-shaped words of the masked line (`ip nat`), never names, addresses or
secrets; at most `MAX_LISTED_FINDINGS` lines are listed and the rest counted. All checks are word-based and
linear; a 1 MB line is classified in milliseconds (tested).

**Public interface.** `classify_change(old, new)` -> `ChangeClassification` (`change_type`, `acl_blocks`,
`routing_blocks`, `missing_from_new`); `derive_change_type(old, new)` -> `ChangeType`;
`classify_snapshots(old_dir, new_dir)` reads two snapshot folders; `classify_line(kind, block_name, text)` ->
`LineVerdict` (`line_class`, `reason`); `LineClass`, `BlockRef`, `ScopeFinding`, `OSPF_COMMANDS`,
`OUT_OF_SCOPE_COMMANDS`, `MAX_LISTED_FINDINGS`.

**Example** (demo case 1: an ACL entry added, `core.cfg` left out of the new snapshot)
```python
from pathlib import Path
from changetwin.change_type import classify_snapshots

result = classify_snapshots(Path("cases/demo/case1/old"), Path("cases/demo/case1/new"))
result.change_type, result.missing_from_new
# (<ChangeType.ACL: 'ACL'>, ('configs/core.cfg',))
```

## `batfish_client.py` (M2, Batfish client; owner Hasan)

**Purpose.** Loads the old and new snapshots of a case into Batfish and returns the PROJECT_SPEC section 6
facts of both as frozen dataclasses. It computes no verdict; the gate and the verdict (M3) read these facts.

**Layers.**
- *Pure parsing:* `parse_file_status`, `parse_init_issues`, `parse_parse_warnings`, `parse_layer3_edges`,
  `parse_undefined_references`, `parse_reachability`, `parse_differential`, `parse_test_filters` (one
  `testFilters` row: `Action`, `Line_Content` and the `vendorStructureId` file, experiment 8; used by
  `root_cause.py`), `parse_filter_line_reachability` (the `filterLineReachability` rows with the seven
  columns of experiment 10, for the lint's `batfish_confirmed`; issue #80). Each takes a raw answer (the JSON
  the service sent, the same shape `tools/evidence.py` saves), checks `status == "SUCCESS"` and the column
  names measured in `docs/batfish_notes.md` (`EXPECTED_COLUMNS`), and raises `BatfishAnswerError` for
  anything else. Also `zones_touched`.
- *Orchestration:* `collect_case_facts(backend, CaseInput)` asks `fileParseStatus`, `initIssues`,
  `parseWarning`, `layer3Edges`, `undefinedReferences` and `reachability` (SUCCESS and FAILURE for each rule)
  of both snapshots, and `differentialReachability` (new against old) per rule, plus the optional ADR 0007
  impact query (`zone_packets`: one question per source zone, experiment 9). `load_evidence_facts(folder)`
  parses a saved `evidence/<group>/<case>/` folder into the same `CaseFacts` without Batfish.
- *Batfish edge:* `BatfishClient.collect(CaseInput)` and `PybatfishBackend` (also
  `PybatfishBackend.test_filters`, the arguments experiment 8 used, and
  `PybatfishBackend.filter_line_reachability(snapshot, node)`, experiment 10's). `BatfishClient.open_case`
  is a context manager that keeps the network open and yields a `LiveCase` (`facts`, `test_filters`,
  `filter_lines`) for the pipeline's follow-up questions; the network is deleted when the block ends, and
  errors raised inside the block pass through unchanged. pybatfish is imported only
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

## `gate.py` (M3, coverage gate C1 to C4; owner Hasan)

**Purpose.** The control that stops a false PASS. For each rule it checks, in **both** snapshots, that every
input the rule depends on is present and understood (PROJECT_SPEC section 6). Pure: it reads
`SnapshotFacts` (M2), the parsed configs (`ios_blocks.read_snapshot`) and the dependency sets
(`dependency.dependency_sets`), and never calls Batfish.

**Checks, in order** (a failed check makes the later ones `skipped`, as in the PROJECT_SPEC example):
- **C1 Device.** Each dependency device has exactly one file with status `PASSED` or
  `PARTIALLY_UNRECOGNIZED`, whose `Nodes` name the device and which M1 could read; and no traced flow of the
  rule ends in `INSUFFICIENT_INFO`. The device list comes from the inventory (Phase 1 finding 1: a missing
  file is not a parse failure). `FAILED` and every status not measured on our image fail C1.
- **C2 Link.** Each dependency link is in `layer3Edges` in both directions.
- **C3 Warning.** No `parseWarning`, `initIssues` or `undefinedReferences` entry falls in a dependency block
  (findings 2, 3, 5). A warning counts against the block holding its line and against a block ending on the
  line before (finding 4). A warning that cannot be placed (no line, a line outside the file, a file not
  parsed or not a device file, a block name too long for the result) counts as related. A dependency block
  missing from its config, or an ACL applied but not defined, also fails C3.
- **C4.** Warnings in other blocks are listed as `unrelated_warnings` and never change a check.

Reasons are plain text, for example `C1: device file missing (new): core`,
`C2: link missing (new): core GigabitEthernet0/1 to dc GigabitEthernet0/0`,
`C3: warning in a dependency block (new): configs/edge.cfg line 37 (ip access-list extended GUEST_IN)`.

**Dependency coverage** (ADR 0013 item 8) is counted over both snapshots together (an item is `ok` only if it
is fine in every snapshot whose dependency set holds it) and is always counted in full, also for a skipped
check. So demo case 1 lists `core` and both of core's R1 links as missing, while `missing_links` stays empty
because C2 did not run. Every kind matches its check: a `pass` check has no missing item of its kind. Blocks of
a device without a usable file are not counted (C1 reports the device). Coverage never changes a verdict.

**Fail closed.** Unknown statuses, hostname/file mismatches and unplaceable warnings fail a check. Input the
gate cannot judge raises `GateError` (no verdict at all): views that are not one old and one new snapshot, a
rule without a dependency set or reachability facts, a warning file outside `configs/<name>.cfg|txt`, an
`initIssues` row with neither a line nor a known node, more than 10 000 warning entries in a snapshot or
1 000 to list for a rule. Batfish and config text is only compared, escaped and bounded: warning text with
`display_text` (control characters shown as `\xNN`, tab kept because `ConfigText` allows it, cut to 1 000
characters); every reason and every coverage block name with `reason_text` (the tab is escaped too, cut to
500 or 300 characters), so every string the gate returns validates against the result models (a Hypothesis
test feeds arbitrary block names, file names and warning text). A dependency block name that is odd config
text is stored escaped; two names that become equal count as one item, ok only if both are; the one regex applied to it is anchored, has no nested repetition and runs on a length-checked
string (a ReDoS test feeds it megabyte-long hostile input).

**Rollback.** The result does not depend on which snapshot is "before" (a property test swaps them), so the
rollback check (task 9) is UNKNOWN exactly when the forward gate fails.

**Known blind spot: `reflect`.** Phase 1 experiment 1, control `c01`: an ACL entry
`... eq 443 reflect GUESTREFLECT` leaves the file `PASSED` with **no warning**, yet `testFilters` matches the
R1 packet on the following `deny`, so Batfish did not apply the entry. No gate check can see this: C1 sees a
usable file, C2 is unaffected and C3 has no warning to map. A change that uses `reflect` can therefore get a
false PASS. No lab or dataset case uses `reflect`; the report lists it as a known limit.

**Public API.** `SnapshotView(snapshot, facts, configs, dependencies)`, `evaluate_gate(rules, views)` gives a
read-only `{rule: GateResult}`, `evaluate_rule(rule, views)`, `GateResult` (`checks`, `reason`,
`missing_devices`, `missing_links`, `related_warnings`, `unrelated_warnings`, `coverage`, `passed`),
`snapshot_warnings(facts, snapshot)`, `place_warning(raw, configs, blocks)` giving a `PlacedWarning`,
`device_of_file`, `display_text`, `reason_text`. Errors: `GateError` (`changetwin/errors.py`).

**Example**
```python
from pathlib import Path
from changetwin.batfish_client import load_evidence_facts
from changetwin.dependency import dependency_sets
from changetwin.gate import SNAPSHOT_ORDER, SnapshotView, evaluate_rule
from changetwin.inventory import load_case_inputs, read_configs
from changetwin.ios_blocks import read_snapshot
from changetwin.schema import RuleId

folder, base = Path("cases/demo/case1"), Path("cases")
case = load_case_inputs(folder, base=base)
facts = load_evidence_facts(Path("evidence/demo/case1"))
views = [
    SnapshotView(
        name,
        facts.snapshot(name.value),
        read_snapshot(folder / name.value),
        dependency_sets(
            case.inventory(name), case.rules, read_configs(folder / name, base=base).texts
        ),
    )
    for name in SNAPSHOT_ORDER
]
result = evaluate_rule(RuleId.R1, views)
result.reason
# 'C1: device file missing (new): core; a traced flow ends in INSUFFICIENT_INFO (new)'
result.coverage.devices.missing, result.coverage.ratio
# (('core',), 0.9167)
```

## `verdict.py` (M3, verdicts, the three workflows and the rollback check; owner Hasan)

**Purpose.** Turns the Batfish facts (M2) and the gate result (task 8) into one verdict per rule, PASS, FAIL or
UNKNOWN, with a one-line plain-text reason (PROJECT_SPEC section 6, ADR 0008), and gives the rollback check
(ADR 0013 item 4). Pure: no Batfish call, no file read.

**"ok"** means the rule's traffic got through: any destination for DENY, every destination for ALLOW. Because
`reachability` returns example flows (Phase 1 experiment 4), DENY is ok with at least one `SUCCESS` row and
ALLOW is ok with no `FAILURE` row. A rule with no row for either action was not analysed: that raises
`BatfishAnswerError` instead of reading an empty `FAILURE` run as "every destination reached".

**Batfish verdict.** DENY: FAIL if `new_ok and not old_ok`. ALLOW: FAIL if `old_ok and not new_ok`. Otherwise
PASS. A DENY rule whose traffic already got through in the old snapshot is a PASS by this definition (the change
did not cause it); the reason says "already got through in old".

**Workflows**
| Workflow | Verdict | Checks |
|---|---|---|
| `batfish_only` (B1) | the Batfish verdict; never UNKNOWN | all `skipped` |
| `any_warning` (B2) | UNKNOWN if either snapshot has any `parseWarning`, `initIssues` or `undefinedReferences` row, or any file not `PASSED`; otherwise the Batfish verdict | all `skipped` |
| `changetwin` | UNKNOWN with the gate's reason if a gate check failed; otherwise the Batfish verdict | the gate's |

**Rollback** (`changetwin` only). The reverse change, new to old, through the same gate: UNKNOWN with the
forward reason exactly when the forward gate failed, otherwise the Batfish verdict with `old_ok` and `new_ok`
swapped. Summary: `restores_all`, `breaks_rules` (any FAIL) or `unknown` (any UNKNOWN, no FAIL). It never
changes a forward verdict (a test runs the forward verdicts with the rollback check on and off).

**Fail closed.** A `changetwin` PASS or FAIL needs a gate result for the same rule with C1, C2 and C3 all
`pass`, no reason and dependency coverage 1; a failed gate needs a `fail` and a reason. Anything else raises
`GateError`. Batfish file names and statuses in a B2 reason are escaped (control characters and tabs shown as
`\xNN`), at most five are named, and every reason is cut to 500 characters. A Hypothesis test checks the core
property: `changetwin` never gives PASS or FAIL when any gate check failed.

**Demo cases** (saved evidence; R1 matches the table in `docs/phases/PHASE-2.md` task 14). Letters are R1 to
R6: P = PASS, F = FAIL, U = UNKNOWN.

| Case | `batfish_only` | `any_warning` | `changetwin` | rollback |
|---|---|---|---|---|
| 1 missing device | PPFFPF | PPFFPF | UPUUUU | UPUUUU, `unknown` |
| 2 missing link | PPFFPF | PPFFPF | UPUUPU | UPUUPU, `unknown` |
| 3 `log GUESTTAG` | PPPPPP | UUUUUU | UUPPPP | UUPPPP, `unknown` |
| 4 `log-input` | PPPPPP | UUUUUU | UUPPPP | UUPPPP, `unknown` |
| 5 safe, unrelated warning | PPPPPP | UUUUUU | PPPPUP | PPPPUP, `unknown` |

**Public API.** `traffic_ok(expect, reach, snapshot)`, `batfish_verdict(expect, old_ok, new_ok)`,
`traffic_facts(rule, facts)` giving `TrafficFacts` (`verdict`, `rollback_verdict`), `snapshot_noise(facts,
snapshot)` giving `SnapshotNoise`, `verdict_batfish_only`, `verdict_any_warning`, `verdict_changetwin` giving a
`RuleVerdict`, `decide(workflow, rules, facts, gates)` for R1 to R6, `rollback_rule`, `rollback_status`,
`rollback_check(rules, facts, gates)` giving the schema's `Rollback`. Errors: `BatfishAnswerError`, `GateError`.

**Example**
```python
from changetwin.schema import Workflow
from changetwin.verdict import decide, rollback_check

# rules, facts and the gate results as in the gate.py example above (evaluate_gate(RULE_IDS, views))
[v.verdict.value for v in decide(Workflow.CHANGETWIN, case.rules, facts, gates)]
# ['UNKNOWN', 'PASS', 'UNKNOWN', 'UNKNOWN', 'UNKNOWN', 'UNKNOWN']
rollback_check(case.rules, facts, gates).status
# <RollbackStatus.UNKNOWN: 'unknown'>
```

## `root_cause.py` (M3, root cause, verified fix and unintended impact; owner Hasan)

**Purpose.** Explains every `changetwin` FAIL (ADRs 0006, 0009, 0012) and builds the unintended-impact section
(ADR 0007). It runs **only after the gate has passed the rule** (Phase 1 finding 3, experiment 7: on a network
Batfish did not fully understand, `testFilters` names the wrong line). `build_root_cause` raises
`RootCauseError` for anything else (PASS, UNKNOWN, a baseline workflow, a failed check).

**What it builds** (all validated by the `schema.py` models):
- *Failing flow* (`failing_flow`): from the rule's `differentialReachability` rows and from `reachability`
  rows whose flow is identical in both snapshots, every flow whose outcome turned bad (DENY rule: new trace in
  the SUCCESS set, old not; ALLOW rule: the reverse). The first in ADR 0006's fixed order is kept, so Batfish's
  row order does not matter (a Hypothesis test shuffles rows and traces). No such flow raises `RootCauseError`.
- *Paths* (`trace_path`): one `TraceHop` per device; the hop's action is its last step action other than
  `RECEIVED`/`TRANSMITTED`; the filter is the denying ACL, else the last one.
- *Responsible line.* If the blocked trace (old for DENY, new for ALLOW) ends in `DENIED_IN`/`DENIED_OUT`:
  the denying node and ACL from its `Filter` step, and the line `testFilters` matched in each snapshot
  (`FilterLookup`, the M2 edge), mapped by its text to a line of that ACL's block (`find_acl_line`).
  Otherwise the route: the first shared hop whose `Routing` step differs, mapped to its static `ip route`
  line (`find_route_line`). An added line, or one changed in place (same ACL sequence number or same route
  prefix), is responsible; else a removed one. Learned routes (OSPF, connected), unmapped or repeated lines,
  and unchanged lines give `not_found_reason`; the tool never guesses.
- *Fix* (advice only): `remove_line` for an added line, `restore_line`/`restore_route` for a removed or changed
  one (a removed line goes back before its first surviving successor). `FixVerifier` applies the edits to a
  patched copy in a fresh temporary folder (`ios_blocks.patched_copy`; the input is only read, a hash test
  checks it), runs the pipeline's judge in a worker thread with a time limit (`DEFAULT_VERIFY_SECONDS` 120),
  and gives `verified` only if the rule is a `changetwin` PASS on the copy and no rule that passed on the new
  snapshot fails there (`fix_status`). A timeout, a `ChangeTwinError` or a failed condition gives
  `not_verified` with the reason. The verdict is never changed.
  On a timeout a WARNING names the case and rule, and the worker thread is abandoned (pybatfish cannot
  cancel a question, experiment 9); `log_abandoned_outcome` logs how it ends later (WARNING on an error,
  DEBUG otherwise) and its result is discarded. The patched copy is deleted before `verify` returns, so
  the abandoned worker can no longer read it. What it can still do: finish a Batfish request already
  sent in its own temporary network (deleted by `BatfishClient.collect`), and finish an upload already
  under way, which uses pybatfish's temporary zip in the system temporary folder (pybatfish removes it
  after a successful upload; `docs/batfish_notes.md`, issue #94 section).
  It never writes the case folder, the evidence or a `result.json`. Any error type other than
  `ChangeTwinError` from the judge is raised, not turned into `not_verified`.
- *Unintended impact* (`impact_report`): the per-zone `differentialReachability` rows (experiment 9), with
  source zone, destination zone, direction, dispositions and `covered_by` (the first rule whose source zone,
  destination address and application match; applications by IANA port: https 443, http 80, ssh 22, dns 53).
  Rows whose success did not change are left out (logged); duplicates are listed once; at most 50 are listed
  and all are counted in groups. Status `incomplete_input` when the gate failed for any rule, else `capped` or
  `complete`; `impact_unavailable` builds `timed_out` and `error`.

**Untrusted text.** Config lines go into the result through `gate.display_text`, reasons through
`gate.reason_text`; edits keep the raw line so the patched copy is exact. Regexes are anchored and bounded.

**Demo cases.** No demo case has a `changetwin` FAIL (cases 1 to 4 UNKNOWN by the gate, case 5 PASS or R5
UNKNOWN), so none gets a root cause; a test records this. The ACL and route behaviour is tested on the
experiment 8 fixtures (`permit`, `deny_www`, `route_null`, `route_removed`, with T1 as old):

| Fixture | Rule | Responsible line | Fix |
|---|---|---|---|
| `permit` | R1 | edge `GUEST_IN` line 37 `5 permit tcp ... eq 443`, added | `remove_line` |
| `deny_www` | R2 | edge `GUEST_IN` `15 deny tcp ... eq www`, added | `remove_line` |
| `route_null` | R4 | core line 38 `ip route 10.1.200.0 255.255.255.0 Null0`, changed | `restore_route` (`... 10.1.255.6`) |
| `route_removed` | R4 | core old line 38 `ip route 10.1.200.0 255.255.255.0 10.1.255.6`, removed | `restore_route` before new line 38 |

**Public API.** `failing_flow`, `schema_flow`, `start_location`, `trace_path`, `hop_action`, `hop_filter`,
`find_acl_line`, `find_route_line`, `fix_status`, `FixVerifier`, `build_root_cause`, `impact_report`,
`impact_unavailable`; types `FlowPair`, `LineFinding`, `FilterLookup`, `Judge`. Error: `RootCauseError`.

## `pipeline.py` (M3, one case end to end; owner Hasan)

**Purpose.** Runs one case folder through M1, M2 and M3 and builds a schema-valid `Result` per workflow
(`batfish_only`, `any_warning`, `changetwin`). The case folder is only read; results go elsewhere.

**Steps.** `load_case_folder(folder, base=...)` checks the folder (M1's path checks, no symlinks, both
snapshot folders, `rules.yaml`, both inventories, the optional `case.yaml`; an upload without `case.yaml`
takes its folder name as the case id), classifies the change (`OutOfScopeChangeError` for NAT, VPN and other
out-of-scope lines) and refuses a `case.yaml` whose `change_type` differs from the diff. `run_case(case,
source, RunStamp(commit, time), workflows=..., features=...)` asks the facts source, runs the gate (C1 to
C4), the verdicts and, for `changetwin` only, root cause with a verified fix, impact, rollback, dependency
coverage and the advisory lint. `write_results(run, out_dir)` writes `<out>/<workflow>/result.json`
atomically and refuses an output folder inside or around the case folder.

**Facts sources.** `EvidenceSource(evidence_dir)` reads what `tools/evidence.py` saved, after checking that
every input file listed in its `manifest.json` has the same SHA-256 in the case folder and that no file was
added (`check_evidence_inputs`); the image must be pinned by digest. It cannot ask follow-up questions, so a
FAIL decided by an ACL gets `not_found_reason` ("testFilters was not looked up..."), the impact status is
`error` with a reason, and lint findings keep `batfish_confirmed: null`. `BatfishSource(client, image)` asks
Batfish through `BatfishClient.open_case` and checks a proposed fix on a patched copy in a temporary folder.

**Switches.** `Features(root_cause, impact, rollback, coverage, lint)` turns the explanations off; the verdicts
never change (a test runs all five demo cases both ways). A `changetwin` FAIL with `root_cause=False` raises
`PipelineError`, because a FAIL must always carry its explanation.

**Fail closed.** A missing rule in the facts, an unknown disposition, a Batfish value that does not fit the
result format, or saved evidence from other inputs raises `PipelineError`; no result is written then.

**Root cause not built** (issue #94). If `build_root_cause` raises `RootCauseError` (a line or value that
does not fit the result format), the FAIL verdict stays exactly as decided and the run goes on: the root
cause keeps the failing flow and its paths, with no line and no fix, and `not_found_reason` reads
`the root cause was not built: <reason>` (`ROOT_CAUSE_NOT_BUILT`, logged at WARNING with the case and
rule). Other error types still stop the run. A `RootCauseError` from choosing the failing flow or building
its paths also still stops it, because the result format has no root cause without a flow yet (issue
#107, for the Phase 3 schema change).

**Demo verdicts** (saved evidence, R1 to R6; rollback `unknown` in all five):

| Case | batfish_only | any_warning | changetwin |
|---|---|---|---|
| 1 | PPFFPF | PPFFPF | UPUUUU |
| 2 | PPFFPF | PPFFPF | UPUUPU |
| 3 | PPPPPP | UUUUUU | UUPPPP |
| 4 | PPPPPP | UUUUUU | UUPPPP |
| 5 | PPPPPP | UUUUUU | PPPPUP |

**Example**
```python
import datetime as dt
from pathlib import Path
from changetwin.pipeline import (
    EvidenceSource,
    RunStamp,
    load_case_folder,
    run_case,
    verdict_letters,
)
from changetwin.schema import Workflow

case = load_case_folder(Path("cases/demo/case5"), base=Path("cases"))
run = run_case(
    case, EvidenceSource(Path("evidence/demo/case5")), RunStamp("0000000", dt.datetime.now(dt.UTC))
)
verdict_letters(run.verdicts[Workflow.CHANGETWIN])
# 'PPPPUP'
```

**Public API.** `load_case_folder`, `case_request`, `run_case`, `write_results`, `result_bytes`,
`check_evidence_inputs`, `image_digest`, `verdict_letters`, `gate_results`, `batfish_facts`; types
`CaseFolder`, `Features`, `RunStamp`, `CaseRun`, `EvidenceSource`, `BatfishSource`, `SavedAnalysis`.
Error: `PipelineError`.

## `cli.py` (M3, command line; owner Hasan)

```
uv run python -m changetwin.cli cases/demo/case1 --offline           # from evidence/demo/case1
uv run --group integration python -m changetwin.cli cases/demo/case1  # ask Batfish (docker compose up -d)
```
Options: `--cases-dir` (default `cases`), `--workflow batfish_only|any_warning|changetwin|all`, `--out`
(default `results`), `--offline`, `--evidence-dir`, `--host`, `--port`, `--without <feature>` (repeatable),
`--git-commit`, `--batfish-image sha256:...`, `--log-file`.

**Exit codes** (PHASE-2 decision 2): 0 every rule PASS, 1 any FAIL, 2 any UNKNOWN and no FAIL, 3 input error
or no result (bad path or argument, out-of-scope change, Batfish not available, evidence that does not match).
The `changetwin` verdicts decide when that workflow ran.

**Safety.** Every folder name below `--cases-dir` must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`; `..`, paths
outside the base and symlinks are refused. Errors are one plain line on standard error, never a stack trace;
`--log-file` keeps the details. The git commit is read from `.git` files (no `git` process), the image digest
from `docker-compose.yml` through `yaml.safe_load`. No shell, no `eval`. Error: `CliError`.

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

## Facts for the fix hints (M1, `hint_facts.py`)
Owner: Owais (agent `owais-m1`), Phase 3 task 1, ADR 0012 upgrade 3. When the coverage gate answers UNKNOWN,
the fix hint (Phase 3 task 6, M3) says which input to supply. This module gives the hint its facts, one per
gate finding, taken only from the inventory and the parsed configs. Every function is pure: it opens no file,
makes no Batfish call and never writes or suggests a config line. It imports only `errors`, `inventory`,
`ios_blocks` and `schema` (checked in `tests/unit/test_architecture.py` and `tests/unit/test_hint_facts.py`).

| Gate finding | Function | Fact |
|---|---|---|
| C1 missing device (`missing_devices`) | `device_file_fact(inventory, device, files)` | `DeviceFileFact`: `device`, `expected_file` (`configs/<device>.cfg`), `present_files` (that device's `.cfg`/`.txt` files present; non-empty means a file is there but not usable), `file_present` |
| C2 missing link (`missing_links`) | `link_fact(inventory, link, configs=None)` | `LinkFact` with ends `a` and `b` in the inventory's order (the link may be given either way round); each `LinkEndFact` has `device`, `interface`, `config_file` and `interface_configured` (whether that config has an `interface <name>` block; `None` without a single config) |
| C3 related warning (`parseWarning`, `initIssues`, `undefinedReferences`) | `line_fact(configs, file, line)` | `LineFact`: `file`, `line`, `status` (`found`, `no_line`, `file_not_read`, `outside_file`), `text` exactly as in the file, `block` and `previous` (`BlockFact`: `kind`, `name`, `start`, `end`) |

- The line lookup is `ParsedConfig.map_line`, the same one the gate uses, so `block` is the block the gate
  named, and `previous` is the block that ends on the line just before (Phase 1 finding 4). A hint quotes the
  line and does not claim it is the culprit.
- **Untrusted text.** `text` and block names are returned as they are in the file, control characters
  included, cut to `MAX_FACT_TEXT_CHARS` (1000) with `text_cut`/`name_cut` set. Show them as plain text and
  escape them (for example `gate.display_text`). No regular expression runs on config text.
- **Paths.** `config_file_name(name)` accepts only a relative name under `configs/` (back slashes read as
  `/`; no absolute path, drive, `:`, empty, `.` or `..` part, control character, or more than 255 characters)
  and raises `UnsafePathError` otherwise. `expected_config_file(device)` checks the device name first.
- **Errors.** A device or link that is not in the inventory raises `SchemaError` (the gate takes both from the
  inventory, so this means the inputs do not match). A file that is not among the configs, a warning with no
  line, or a line outside the file is not an error: `status` says which.
- Constants: `MAX_FACT_TEXT_CHARS`, `MAX_FILE_CHARS`, `MAX_DEVICE_CHARS`, `EXPECTED_SUFFIX`.

**Example** (demo cases 1 to 3, new snapshots)
```python
from pathlib import Path
from changetwin.hint_facts import device_file_fact, line_fact, link_fact
from changetwin.inventory import load_case_inputs
from changetwin.ios_blocks import read_snapshot
from changetwin.schema import Link, Snapshot

cases = Path("cases")
case1 = load_case_inputs(cases / "demo/case1", base=cases)
device_file_fact(case1.inventory(Snapshot.NEW), "core", read_snapshot(cases / "demo/case1/new"))
# DeviceFileFact(device='core', expected_file='configs/core.cfg', present_files=())

case2 = load_case_inputs(cases / "demo/case2", base=cases)
link = Link(a="core", a_if="GigabitEthernet0/1", b="dc", b_if="GigabitEthernet0/0")
fact = link_fact(case2.inventory(Snapshot.NEW), link, read_snapshot(cases / "demo/case2/new"))
fact.a.device, fact.a.interface_configured, fact.b.device, fact.b.interface_configured
# ('core', False, 'dc', True)

fact = line_fact(read_snapshot(cases / "demo/case3/new"), "configs/edge.cfg", 37)
fact.text, fact.block.kind, fact.block.name
# (' 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG', <BlockKind.ACL: 'acl'>,
#  'ip access-list extended GUEST_IN')
```
