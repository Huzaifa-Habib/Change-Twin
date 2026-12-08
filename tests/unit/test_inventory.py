"""Tests for changetwin.inventory: safe paths, inventories and rules, and config files.

Unit tests cover each function and each refusal. Functional tests load the real lab networks
(``networks/T1`` to ``networks/T3``) and the five demo cases. Symlinks are simulated by patching
``Path.is_symlink``, because creating a real symlink on Windows needs extra rights; the code under
test is the same either way.
"""

from __future__ import annotations

import doctest
import shutil
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import inventory as inventory_module
from changetwin.errors import ChangeTwinError, SchemaError, UnsafePathError
from changetwin.inventory import (
    CASE_INVENTORY_FILES,
    CONFIGS_DIR,
    NETWORK_INVENTORY_FILE,
    RULES_FILE,
    CaseInputs,
    ConfigFiles,
    load_case_inputs,
    load_network,
    read_configs,
    resolve_inside,
    resolve_named_dir,
)
from changetwin.schema import RuleId, Snapshot, Topology

ROOT = Path(__file__).resolve().parents[2]
NETWORKS = ROOT / "networks"
DEMO = ROOT / "cases" / "demo"
NETWORK_DEVICES = {
    "T1": ("edge", "core", "dc", "acc", "mgmt"),
    "T2": ("edge", "core1", "core2", "floor1", "floor2", "dc", "mgmt"),
    "T3": ("hq-edge", "hq-core", "hq-dc", "hq-mgmt", "wan-hq", "wan-br", "br-core", "br-acc"),
}
DEMO_CASES = ("case1", "case2", "case3", "case4", "case5")


def _copy_network(tmp_path: Path, name: str = "T1") -> Path:
    target = tmp_path / "networks" / name
    shutil.copytree(NETWORKS / name, target)
    return target


def _copy_case(tmp_path: Path, name: str = "case1") -> Path:
    target = tmp_path / "cases" / name
    shutil.copytree(DEMO / name, target)
    return target


# ---------------------------------------------------------------- resolve_inside


def test_resolve_inside_joins_relative_parts(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    assert resolve_inside(tmp_path, "a", "b.json") == (tmp_path / "a" / "b.json").resolve()


def test_resolve_inside_accepts_a_nested_relative_part(tmp_path: Path) -> None:
    assert resolve_inside(tmp_path, Path("a/b")) == (tmp_path / "a" / "b").resolve()


@pytest.mark.parametrize(
    "part",
    ["..", "../x", "a/../../x", "/etc/passwd", "C:/Windows", "C:x", r"\\server\share", r"a\..\b"],
)
def test_resolve_inside_refuses_escaping_parts(tmp_path: Path, part: str) -> None:
    with pytest.raises(UnsafePathError, match="must be relative"):
        resolve_inside(tmp_path, part)


def test_resolve_inside_needs_an_existing_base(tmp_path: Path) -> None:
    with pytest.raises(UnsafePathError, match="does not exist"):
        resolve_inside(tmp_path / "missing", "x")


def test_resolve_inside_refuses_a_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "link").mkdir()
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "link" or real(self))
    with pytest.raises(UnsafePathError, match="symlink"):
        resolve_inside(tmp_path, "link", "x.json")


@given(st.lists(st.sampled_from(["a", "b", "..", ".", "c.json"]), min_size=1, max_size=5))
def test_resolve_inside_never_leaves_the_base(parts: list[str]) -> None:
    base = ROOT / "networks"
    try:
        resolved = resolve_inside(base, *parts)
    except UnsafePathError:
        assert ".." in parts
    else:
        assert resolved.is_relative_to(base.resolve())


# ---------------------------------------------------------------- resolve_named_dir


def test_resolve_named_dir_finds_a_network() -> None:
    assert resolve_named_dir(NETWORKS, "T2") == (NETWORKS / "T2").resolve()


@pytest.mark.parametrize("name", ["", "..", ".", "a/b", "-x", "x" * 65, "case1\n", "T1 "])
def test_resolve_named_dir_refuses_bad_names(name: str) -> None:
    with pytest.raises(UnsafePathError, match="folder name"):
        resolve_named_dir(NETWORKS, name)


def test_resolve_named_dir_refuses_a_missing_folder() -> None:
    with pytest.raises(UnsafePathError, match="no folder named 'T9'"):
        resolve_named_dir(NETWORKS, "T9")


def test_resolve_named_dir_refuses_a_file(tmp_path: Path) -> None:
    (tmp_path / "file1").write_text("x", encoding="utf-8")
    with pytest.raises(UnsafePathError, match="no folder named 'file1'"):
        resolve_named_dir(tmp_path, "file1")


# ---------------------------------------------------------------- load_network


@pytest.mark.parametrize("name", sorted(NETWORK_DEVICES))
def test_load_network_reads_each_lab_network(name: str) -> None:
    network = load_network(NETWORKS / name, base=NETWORKS)
    assert network.folder == (NETWORKS / name).resolve()
    assert network.inventory.topology == Topology(name)
    assert network.rules.topology == Topology(name)
    assert network.inventory.devices == NETWORK_DEVICES[name]
    assert {rule.id for rule in network.rules.rules} == set(RuleId)


def test_load_network_accepts_a_relative_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    network = load_network(Path("networks/T1"), base=Path("networks"))
    assert network.inventory.topology is Topology.T1


def test_load_network_refuses_a_folder_outside_the_base() -> None:
    with pytest.raises(UnsafePathError, match="outside the base folder"):
        load_network(DEMO / "case1", base=NETWORKS)


def test_load_network_refuses_dotdot() -> None:
    with pytest.raises(UnsafePathError, match=r"must not use '..'"):
        load_network(NETWORKS / ".." / "networks" / "T1", base=NETWORKS)


def test_load_network_refuses_a_missing_folder() -> None:
    with pytest.raises(UnsafePathError, match="is not a folder"):
        load_network(NETWORKS / "T9", base=NETWORKS)


def test_load_network_refuses_a_missing_base(tmp_path: Path) -> None:
    with pytest.raises(UnsafePathError, match="does not exist"):
        load_network(tmp_path / "x" / "T1", base=tmp_path / "x")


def test_load_network_refuses_a_symlinked_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _copy_network(tmp_path)
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "T1" or real(self))
    with pytest.raises(UnsafePathError, match="symlink"):
        load_network(folder, base=tmp_path / "networks")


def test_load_network_reports_a_missing_file(tmp_path: Path) -> None:
    folder = _copy_network(tmp_path)
    (folder / RULES_FILE).unlink()
    with pytest.raises(SchemaError, match=r"rules.yaml: cannot read file"):
        load_network(folder, base=tmp_path)


def test_load_network_rejects_a_rule_zone_not_in_the_inventory(tmp_path: Path) -> None:
    folder = _copy_network(tmp_path)
    text = (folder / NETWORK_INVENTORY_FILE).read_text(encoding="utf-8")
    text = text.replace('"name": "dns"', '"name": "resolver"')
    (folder / NETWORK_INVENTORY_FILE).write_text(text, encoding="utf-8")
    with pytest.raises(SchemaError, match=r"inventory.json: .*rule R3: zone 'dns'"):
        load_network(folder, base=tmp_path)


def test_load_network_rejects_a_rule_device_not_in_the_inventory(tmp_path: Path) -> None:
    folder = _copy_network(tmp_path)
    text = (folder / RULES_FILE).read_text(encoding="utf-8")
    text = text.replace("dst_devices: [edge, core,", "dst_devices: [edge, core9,")
    (folder / RULES_FILE).write_text(text, encoding="utf-8")
    with pytest.raises(SchemaError, match="rule R6: device 'core9' is not in the inventory"):
        load_network(folder, base=tmp_path)


def test_load_network_rejects_unsafe_yaml(tmp_path: Path) -> None:
    folder = _copy_network(tmp_path)
    (folder / RULES_FILE).write_text("!!python/object/apply:os.system ['x']\n", encoding="utf-8")
    with pytest.raises(SchemaError, match="not valid YAML"):
        load_network(folder, base=tmp_path)


# ---------------------------------------------------------------- load_case_inputs


@pytest.mark.parametrize("name", DEMO_CASES)
def test_load_case_inputs_reads_each_demo_case(name: str) -> None:
    case = load_case_inputs(DEMO / name, base=DEMO)
    assert isinstance(case, CaseInputs)
    assert case.inventory_old.topology is Topology.T1
    assert case.inventory_new.topology is Topology.T1
    assert case.inventory(Snapshot.OLD) is case.inventory_old
    assert case.inventory(Snapshot.NEW) is case.inventory_new


def test_case1_new_inventory_still_lists_the_missing_device() -> None:
    case = load_case_inputs(DEMO / "case1", base=DEMO)
    assert "core" in case.inventory_new.devices


def test_load_case_inputs_rejects_mixed_topologies(tmp_path: Path) -> None:
    folder = _copy_case(tmp_path)
    shutil.copyfile(NETWORKS / "T2" / NETWORK_INVENTORY_FILE, folder / "inventory_new.json")
    with pytest.raises(SchemaError, match=r"inventory_old.json is for T1 but inventory_new.json"):
        load_case_inputs(folder, base=tmp_path)


@pytest.mark.parametrize("snapshot", list(Snapshot))
def test_load_case_inputs_rejects_a_rule_zone_missing_from_either_inventory(
    tmp_path: Path, snapshot: Snapshot
) -> None:
    folder = _copy_case(tmp_path)
    path = folder / CASE_INVENTORY_FILES[snapshot]
    text = path.read_text(encoding="utf-8").replace('"name": "payroll"', '"name": "hr"')
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SchemaError, match=rf"{path.name}: .*zone 'payroll'"):
        load_case_inputs(folder, base=tmp_path)


def test_load_case_inputs_refuses_a_case_outside_the_base() -> None:
    with pytest.raises(UnsafePathError):
        load_case_inputs(DEMO / "case1", base=NETWORKS)


def test_errors_share_the_base_class() -> None:
    with pytest.raises(ChangeTwinError):
        load_case_inputs(DEMO / "case1", base=NETWORKS)


# ---------------------------------------------------------------- read_configs


@pytest.mark.parametrize("name", sorted(NETWORK_DEVICES))
def test_read_configs_reads_every_lab_config(name: str) -> None:
    configs = read_configs(NETWORKS / name, base=NETWORKS)
    assert set(configs.texts) == set(NETWORK_DEVICES[name])
    assert configs.unreadable == ()
    assert configs.folder == (NETWORKS / name / CONFIGS_DIR).resolve()
    for device, text in configs.texts.items():
        assert text.startswith("!RANCID-CONTENT-TYPE: cisco")
        assert f"hostname {device}" in text


def test_read_configs_case1_new_has_no_core() -> None:
    configs = read_configs(DEMO / "case1" / "new", base=DEMO)
    assert set(configs.texts) == {"edge", "dc", "acc", "mgmt"}


def test_read_configs_texts_are_read_only() -> None:
    configs = read_configs(NETWORKS / "T1", base=NETWORKS)
    with pytest.raises(TypeError):
        configs.texts["edge"] = "x"  # type: ignore[index]


def test_read_configs_without_a_configs_folder(tmp_path: Path) -> None:
    (tmp_path / "new").mkdir()
    configs = read_configs(tmp_path / "new", base=tmp_path)
    assert configs == ConfigFiles(folder=(tmp_path / "new" / CONFIGS_DIR).resolve())
    assert dict(configs.texts) == {}


def _configs_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "snap" / CONFIGS_DIR
    folder.mkdir(parents=True)
    return folder


def test_read_configs_lists_unusable_files(tmp_path: Path) -> None:
    folder = _configs_dir(tmp_path)
    (folder / "edge.cfg").write_bytes(b"hostname edge\n")
    (folder / "core.cfg").write_text("hostname core\n", encoding="utf-8")
    (folder / "core.txt").write_text("hostname core\n", encoding="utf-8")
    (folder / "Bad_Name.cfg").write_text("hostname x\n", encoding="utf-8")
    (folder / "dc.cfg").write_bytes(b"hostname dc\n\xff\xfe\n")
    (folder / "notes.md").write_text("ignored\n", encoding="utf-8")
    (folder / "sub.cfg").mkdir()
    configs = read_configs(tmp_path / "snap", base=tmp_path)
    assert dict(configs.texts) == {"edge": "hostname edge\n"}
    assert configs.unreadable == (
        ("Bad_Name.cfg", "file name is not a device name"),
        ("core.cfg", "another file has the same device name"),
        ("core.txt", "another file has the same device name"),
        ("dc.cfg", "file is larger than 20 MB or not UTF-8"),
    )


def test_read_configs_accepts_crlf_txt_and_a_bom(tmp_path: Path) -> None:
    folder = _configs_dir(tmp_path)
    (folder / "acc.txt").write_bytes(b"\xef\xbb\xbfhostname acc\r\n")
    configs = read_configs(tmp_path / "snap", base=tmp_path)
    assert dict(configs.texts) == {"acc": "hostname acc\r\n"}


def test_read_configs_lists_a_file_that_is_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _configs_dir(tmp_path)
    (folder / "edge.cfg").write_text("hostname edge\n", encoding="utf-8")
    monkeypatch.setattr(inventory_module, "MAX_CONFIG_BYTES", 5)
    configs = read_configs(tmp_path / "snap", base=tmp_path)
    assert configs.unreadable == (("edge.cfg", "file is larger than 20 MB or not UTF-8"),)


def test_read_configs_refuses_a_symlinked_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _configs_dir(tmp_path)
    (folder / "edge.cfg").write_text("hostname edge\n", encoding="utf-8")
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "edge.cfg" or real(self))
    with pytest.raises(UnsafePathError, match=r"'edge.cfg' is a symlink"):
        read_configs(tmp_path / "snap", base=tmp_path)


def test_read_configs_refuses_a_folder_outside_the_base(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    with pytest.raises(UnsafePathError):
        read_configs(NETWORKS / "T1", base=tmp_path / "a")


# ---------------------------------------------------------------- documentation


def test_module_docstring_example_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    result = doctest.testmod(inventory_module)
    assert result.attempted > 0
    assert result.failed == 0
