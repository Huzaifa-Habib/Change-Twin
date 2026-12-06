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
