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
  `read_config_summary` is a minimal reader of block headers and `ip access-group` lines; the full block parser
  (`ios_blocks.py`, Phase 2 task 1) replaces it with the same names.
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
