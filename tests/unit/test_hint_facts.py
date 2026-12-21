"""Unit, module, architecture, functional and property tests for :mod:`changetwin.hint_facts`.

Phase 3 task 1 (ADR 0012 upgrade 3). No Batfish is needed: the functional tests read the lab
networks T1 to T3, the demo cases and the gate findings already stored in ``tests/golden/demo``
(read only), and check that each fact fits the finding it is for.
"""

from __future__ import annotations

import ast
import dataclasses
import doctest
import json
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import hint_facts
from changetwin.errors import ChangeTwinError, SchemaError, UnsafePathError
from changetwin.gate import device_of_file
from changetwin.hint_facts import (
    EXPECTED_SUFFIX,
    MAX_FACT_TEXT_CHARS,
    MAX_FILE_CHARS,
    BlockFact,
    DeviceFileFact,
    LineFact,
    LineStatus,
    LinkEndFact,
    LinkFact,
    config_file_name,
    device_file_fact,
    expected_config_file,
    line_fact,
    link_fact,
)
from changetwin.inventory import load_case_inputs, load_network
from changetwin.ios_blocks import BlockKind, ParsedConfig, locate, parse_config, read_snapshot
from changetwin.schema import Inventory, Link, Snapshot

ROOT = Path(__file__).parents[2]
NETWORKS = ROOT / "networks"
DEMO = ROOT / "cases" / "demo"
GOLDEN = ROOT / "tests" / "golden" / "demo"
MODULE_FILE = Path(hint_facts.__file__)
TOPOLOGIES = ("T1", "T2", "T3")
EDGE = "configs/edge.cfg"
GUEST = "ip access-list extended GUEST_IN"
SECONDS_LIMIT = 2.0
"""Generous wall-clock bound for one adversarial input (the work is linear)."""
DEMO_PERMIT_LINE = 37
"""The line of the demo permit in the new ``edge.cfg`` of demo cases 3 and 4 (case READMEs)."""

CONFIG = (
    "hostname edge\n"  # 1
    "!\n"  # 2
    "interface GigabitEthernet0/1\n"  # 3
    " ip access-group GUEST_IN in\n"  # 4
    "ip access-list extended GUEST_IN\n"  # 5
    " 5 permit ip any any log TAG\n"  # 6
    "!\n"  # 7
    "   \n"  # 8 (whitespace only: no block)
    " orphan line\n"  # 9 (indented with no open block)
    "end\n"  # 10
)


def snap(text: str = CONFIG, file: str = EDGE) -> dict[str, ParsedConfig]:
    """Return a one-file snapshot."""
    return {file: parse_config(text, file)}


def inventory(**overrides: Any) -> Inventory:
    """Return a small valid inventory (two devices, one link, one zone)."""
    data: dict[str, Any] = {
        "topology": "T1",
        "devices": ["edge", "core"],
        "links": [
            {"a": "edge", "a_if": "GigabitEthernet0/1", "b": "core", "b_if": "GigabitEthernet0/0"}
        ],
        "zones": [
            {
                "name": "guest",
                "cidr": "10.1.10.0/24",
                "device": "edge",
                "interface": "GigabitEthernet0/2",
            }
        ],
    }
    data.update(overrides)
    return Inventory.model_validate(data)


LINK = Link(a="edge", a_if="GigabitEthernet0/1", b="core", b_if="GigabitEthernet0/0")
REVERSED = Link(a="core", a_if="GigabitEthernet0/0", b="edge", b_if="GigabitEthernet0/1")


# ---------------------------------------------------------------- config_file_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("configs/edge.cfg", "configs/edge.cfg"),
        ("configs\\edge.cfg", "configs/edge.cfg"),
        ("configs/sub/edge.txt", "configs/sub/edge.txt"),
        ("configs/x", "configs/x"),
    ],
)
def test_config_file_name_accepts_relative_names_under_configs(name: str, expected: str) -> None:
    assert config_file_name(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "",
        "configs",
        "configs/",
        "edge.cfg",
        "/configs/edge.cfg",
        "\\configs\\edge.cfg",
        "\\\\server\\share\\configs\\edge.cfg",
        "C:/configs/edge.cfg",
        "configs/C:edge.cfg",
        "configs/edge.cfg:stream",
        "configs/../edge.cfg",
        "configs/../../etc/passwd",
        "configs/./edge.cfg",
        "configs//edge.cfg",
        "configs\\..\\edge.cfg",
        "other/configs/edge.cfg",
        "configs/edge\x00.cfg",
        "configs/edge\n.cfg",
        "configs/edge\x7f.cfg",
        "configs/" + "a" * MAX_FILE_CHARS,
    ],
)
def test_config_file_name_refuses_unsafe_names(name: str) -> None:
    with pytest.raises(UnsafePathError) as info:
        config_file_name(name)
    # The message never echoes a control character from untrusted input.
    assert not any(ord(c) < 0x20 or ord(c) == 0x7F for c in str(info.value))  # noqa: PLR2004


def test_unsafe_path_error_is_a_changetwin_error() -> None:
    with pytest.raises(ChangeTwinError):
        config_file_name("../x")


# ---------------------------------------------------------------- C1: device file


def test_expected_config_file_is_configs_device_cfg() -> None:
    assert EXPECTED_SUFFIX == ".cfg"
    assert expected_config_file("core") == "configs/core.cfg"
    assert expected_config_file("a" * 63) == f"configs/{'a' * 63}.cfg"


@pytest.mark.parametrize(
    "device", ["", "Core", "-core", "core/x", "../core", "core.cfg", "a" * 64, "co re", "core\n"]
)
def test_expected_config_file_refuses_bad_device_names(device: str) -> None:
    with pytest.raises(UnsafePathError):
        expected_config_file(device)


def test_device_file_fact_for_an_absent_file() -> None:
    fact = device_file_fact(inventory(), "core", ["configs/edge.cfg"])
    assert fact == DeviceFileFact("core", "configs/core.cfg", ())
    assert not fact.file_present


def test_device_file_fact_lists_present_files_sorted_and_unique() -> None:
    files = ["configs\\core.txt", "configs/core.cfg", "configs/core.cfg", "configs/edge.cfg"]
    fact = device_file_fact(inventory(), "core", iter(files))
    assert fact.present_files == ("configs/core.cfg", "configs/core.txt")
    assert fact.file_present


@pytest.mark.parametrize(
    "file", ["configs/core.conf", "configs/sub/core.cfg", "core.cfg", "configs/Core.cfg"]
)
def test_device_file_fact_ignores_files_that_are_not_the_devices(file: str) -> None:
    assert device_file_fact(inventory(), "core", [file]).present_files == ()


def test_device_file_fact_refuses_a_device_not_in_the_inventory() -> None:
    with pytest.raises(SchemaError, match="not in the T1 inventory"):
        device_file_fact(inventory(), "dc", [])


def test_device_file_fact_refuses_an_unsafe_device_name_first() -> None:
    with pytest.raises(UnsafePathError):
        device_file_fact(inventory(), "../core", [])


# ---------------------------------------------------------------- C2: link


def test_link_fact_without_configs_gives_inventory_ends() -> None:
    fact = link_fact(inventory(), LINK)
    assert fact == LinkFact(
        a=LinkEndFact("edge", "GigabitEthernet0/1", None, None),
        b=LinkEndFact("core", "GigabitEthernet0/0", None, None),
    )
    assert fact.link == LINK


def test_link_fact_keeps_the_inventory_order_for_a_reversed_link() -> None:
    assert link_fact(inventory(), REVERSED) == link_fact(inventory(), LINK)


def test_link_fact_refuses_a_link_not_in_the_inventory() -> None:
    other = Link(a="edge", a_if="GigabitEthernet0/3", b="core", b_if="GigabitEthernet0/0")
    with pytest.raises(SchemaError, match="not in the T1 inventory"):
        link_fact(inventory(), other)


def test_link_fact_tells_whether_each_interface_is_configured() -> None:
    configs = snap()  # edge has GigabitEthernet0/1; core has no file
    fact = link_fact(inventory(), LINK, configs)
    assert fact.a == LinkEndFact("edge", "GigabitEthernet0/1", EDGE, True)
    assert fact.b == LinkEndFact("core", "GigabitEthernet0/0", None, None)


def test_link_fact_reports_a_missing_interface_block() -> None:
    configs = snap() | snap(
        "hostname core\n!\ninterface GigabitEthernet0/9\n!\n", "configs/core.cfg"
    )
    assert link_fact(inventory(), LINK, configs).b == LinkEndFact(
        "core", "GigabitEthernet0/0", "configs/core.cfg", False
    )


def test_link_fact_does_not_guess_between_two_files_of_one_device() -> None:
    configs = snap() | snap("hostname edge\n", "configs/edge.txt")
    assert link_fact(inventory(), LINK, configs).a == LinkEndFact(
        "edge", "GigabitEthernet0/1", None, None
    )


def test_link_fact_matches_the_interface_header_with_extra_spaces() -> None:
    configs = snap("interface   GigabitEthernet0/1  \n shutdown\n")
    assert link_fact(inventory(), LINK, configs).a.interface_configured is True


# ---------------------------------------------------------------- C3: line


def test_line_fact_found_inside_a_block() -> None:
    fact = line_fact(snap(), EDGE, 6)
    assert fact == LineFact(
        file=EDGE,
        line=6,
        status=LineStatus.FOUND,
        text=" 5 permit ip any any log TAG",
        text_cut=False,
        block=BlockFact(BlockKind.ACL, GUEST, False, 5, 6),
        previous=None,
    )
    assert fact.blocks == (fact.block,)


def test_line_fact_names_the_block_that_ends_just_before() -> None:
    # Line 5 starts the ACL; the interface block ends on line 4 (Phase 1 finding 4).
    fact = line_fact(snap(), EDGE, 5)
    assert fact.block == BlockFact(BlockKind.ACL, GUEST, False, 5, 6)
    assert fact.previous == BlockFact(
        BlockKind.INTERFACE, "interface GigabitEthernet0/1", False, 3, 4
    )
    assert [b.kind for b in fact.blocks] == [BlockKind.ACL, BlockKind.INTERFACE]


def test_line_fact_after_a_block_with_no_block_of_its_own() -> None:
    fact = line_fact(snap(), EDGE, 7)  # the "!" after the ACL
    assert fact.status is LineStatus.FOUND
    assert fact.text == "!"
    assert fact.block is None
    assert fact.previous is not None
    assert fact.previous.name == GUEST


@pytest.mark.parametrize("line", [8, 9])
def test_line_fact_for_a_line_in_no_block(line: int) -> None:
    fact = line_fact(snap(), EDGE, line)
    assert fact.status is LineStatus.FOUND
    assert fact.blocks == ()


@pytest.mark.parametrize(
    ("file", "line", "status"),
    [
        ("configs/core.cfg", 1, LineStatus.FILE_NOT_READ),
        (EDGE, None, LineStatus.NO_LINE),
        (EDGE, 0, LineStatus.OUTSIDE_FILE),
        (EDGE, -1, LineStatus.OUTSIDE_FILE),
        (EDGE, 11, LineStatus.OUTSIDE_FILE),
        (EDGE, 10**12, LineStatus.OUTSIDE_FILE),
    ],
)
def test_line_fact_when_the_line_cannot_be_read(file: str, line: int | None, status: str) -> None:
    assert line_fact(snap(), file, line) == LineFact(file, line, status, None, False, None, None)


def test_line_fact_accepts_back_slashes() -> None:
    assert line_fact(snap(), "configs\\edge.cfg", 6).file == EDGE


def test_line_fact_refuses_an_unsafe_file() -> None:
    with pytest.raises(UnsafePathError):
        line_fact(snap(), "../edge.cfg", 1)


def test_line_fact_text_is_exact_for_crlf_tabs_and_control_characters() -> None:
    text = "hostname edge\r\nbanner\tx\x1b[31m \u202e\r\n"
    fact = line_fact(snap(text), EDGE, 2)
    assert fact.text == "banner\tx\x1b[31m \u202e"  # no line ending, nothing escaped or changed


def test_line_fact_keeps_undecodable_bytes_as_read(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "edge.cfg").write_bytes(b"hostname edge\n bad \xff byte\n")
    fact = line_fact(read_snapshot(tmp_path), EDGE, 2)
    assert fact.text == " bad \udcff byte"


def test_line_fact_cuts_a_long_line_and_a_long_block_name() -> None:
    header = "ip access-list extended " + "N" * (2 * MAX_FACT_TEXT_CHARS)
    entry = " 10 permit ip any any " + "x" * (5 * MAX_FACT_TEXT_CHARS)
    fact = line_fact(snap(f"{header}\n{entry}\n"), EDGE, 2)
    assert fact.text is not None
    assert fact.block is not None
    assert len(fact.text) == MAX_FACT_TEXT_CHARS
    assert fact.text == entry[:MAX_FACT_TEXT_CHARS]
    assert fact.text_cut
    assert len(fact.block.name) == MAX_FACT_TEXT_CHARS
    assert fact.block.name_cut


def test_line_fact_text_of_exactly_the_limit_is_not_cut() -> None:
    entry = "x" * MAX_FACT_TEXT_CHARS
    fact = line_fact(snap(entry + "\n"), EDGE, 1)
    assert fact.text == entry
    assert not fact.text_cut


def test_a_huge_line_and_huge_names_are_handled_quickly() -> None:
    big = "interface " + "a" * 3_000_000
    configs = snap(big + "\n")
    start = time.perf_counter()
    fact = line_fact(configs, EDGE, 1)
    for name in ("configs/" + "a/" * 5_000_000, "\\" * 5_000_000, "a" * 5_000_000):
        with pytest.raises(UnsafePathError):
            line_fact(configs, name, 1)
    with pytest.raises(UnsafePathError):
        expected_config_file("a" * 5_000_000)
    assert time.perf_counter() - start < SECONDS_LIMIT
    assert fact.text_cut


# ---------------------------------------------------------------- module


def test_module_docstring_example_runs() -> None:
    finder = doctest.DocTestFinder()
    runner = doctest.DocTestRunner(optionflags=doctest.ELLIPSIS)
    tests = [t for t in finder.find(hint_facts) if t.examples]
    assert tests
    for test in tests:
        runner.run(test)
    assert runner.summarize(verbose=False).failed == 0


def test_public_names_exist_and_are_documented() -> None:
    for name in hint_facts.__all__:
        value = getattr(hint_facts, name)
        if callable(value):
            assert value.__doc__, name


@pytest.mark.parametrize(
    "fact",
    [
        DeviceFileFact("core", "configs/core.cfg", ()),
        LinkEndFact("core", "GigabitEthernet0/0", None, None),
        BlockFact(BlockKind.ACL, GUEST, False, 1, 2),
        LineFact(EDGE, None, LineStatus.NO_LINE, None, False, None, None),
    ],
)
def test_facts_are_frozen(fact: object) -> None:
    field = dataclasses.fields(fact)[0].name  # type: ignore[arg-type]
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(fact, field, "changed")


def test_functions_do_not_change_their_inputs() -> None:
    configs = snap()
    before = {key: (cfg.lines, cfg.blocks, cfg.owners) for key, cfg in configs.items()}
    inv = inventory()
    dumped = inv.model_dump()
    files = ["configs/core.cfg"]
    line_fact(configs, EDGE, 5)
    link_fact(inv, LINK, configs)
    device_file_fact(inv, "core", files)
    assert {key: (cfg.lines, cfg.blocks, cfg.owners) for key, cfg in configs.items()} == before
    assert inv.model_dump() == dumped
    assert files == ["configs/core.cfg"]


# ---------------------------------------------------------------- architecture


def _imports(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            found.add(node.module)
    return found


def test_hint_facts_imports_only_m1_modules_and_the_formats() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    changetwin = {name for name in _imports(tree) if name.startswith("changetwin")}
    assert changetwin == {
        "changetwin.errors",
        "changetwin.inventory",
        "changetwin.ios_blocks",
        "changetwin.schema",
    }
    banned = {"pybatfish", "api", "web", "ml", "tools", "pydantic", "yaml"}
    assert not {name.split(".")[0] for name in _imports(tree)} & banned


def test_hint_facts_is_pure_no_files_no_eval_no_subprocess() -> None:
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    names = {
        node.id if isinstance(node, ast.Name) else node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Name | ast.Attribute)
    }
    banned = {"open", "eval", "exec", "subprocess", "system", "read_text", "read_bytes"}
    banned |= {"write_text", "write_bytes", "Path", "glob", "iterdir", "mkdir"}
    assert not names & banned
    assert "os" not in _imports(tree)


# ---------------------------------------------------------------- functional: T1 to T3


@pytest.mark.parametrize("topology", TOPOLOGIES)
def test_every_inventory_device_has_its_expected_file(topology: str) -> None:
    network = load_network(NETWORKS / topology, base=NETWORKS)
    configs = read_snapshot(NETWORKS / topology)
    for device in network.inventory.devices:
        fact = device_file_fact(network.inventory, device, configs)
        assert fact.present_files == (fact.expected_file,)
        assert device_of_file(fact.expected_file) == device


@pytest.mark.parametrize("topology", TOPOLOGIES)
def test_every_inventory_link_has_both_interfaces_configured(topology: str) -> None:
    network = load_network(NETWORKS / topology, base=NETWORKS)
    configs = read_snapshot(NETWORKS / topology)
    assert network.inventory.links
    for link in network.inventory.links:
        fact = link_fact(network.inventory, link, configs)
        assert fact.link == link
        for end in (fact.a, fact.b):
            assert end.config_file == expected_config_file(end.device)
            assert end.interface_configured is True


@pytest.mark.parametrize("topology", TOPOLOGIES)
def test_every_line_maps_like_the_gate_lookup(topology: str) -> None:
    configs = read_snapshot(NETWORKS / topology)
    for file, config in configs.items():
        for number in range(1, len(config.lines) + 2):
            fact = line_fact(configs, file, number)
            mapping = locate(configs, file, number)
            assert tuple(b.name for b in fact.blocks) == mapping.block_names
            if number > len(config.lines):
                assert fact.status is LineStatus.OUTSIDE_FILE
            else:
                assert fact.text == config.line(number).text


# ---------------------------------------------------------------- functional: demo cases


def golden_r1(case: str) -> dict[str, Any]:
    """Return the stored ``changetwin`` R1 result of a demo case (read only)."""
    data = json.loads((GOLDEN / case / "changetwin.json").read_text(encoding="utf-8"))
    rules: list[dict[str, Any]] = data["rules"]
    return next(rule for rule in rules if rule["rule"] == "R1")


def test_demo_case1_c1_core_file_is_missing_in_new_only() -> None:
    r1 = golden_r1("case1")
    assert r1["missing_devices"] == ["core"]
    case = load_case_inputs(DEMO / "case1", base=DEMO)
    new = device_file_fact(case.inventory(Snapshot.NEW), "core", read_snapshot(DEMO / "case1/new"))
    old = device_file_fact(case.inventory(Snapshot.OLD), "core", read_snapshot(DEMO / "case1/old"))
    assert new == DeviceFileFact("core", "configs/core.cfg", ())
    assert old.present_files == ("configs/core.cfg",)


def test_demo_case2_c2_link_lacks_cores_interface() -> None:
    r1 = golden_r1("case2")
    (missing,) = (Link.model_validate(link) for link in r1["missing_links"])
    case = load_case_inputs(DEMO / "case2", base=DEMO)
    configs = read_snapshot(DEMO / "case2" / "new")
    fact = link_fact(case.inventory(Snapshot.NEW), missing, configs)
    assert fact.link == missing
    ends = {end.device: end for end in (fact.a, fact.b)}
    assert ends["core"] == LinkEndFact("core", "GigabitEthernet0/1", "configs/core.cfg", False)
    assert ends["dc"] == LinkEndFact("dc", "GigabitEthernet0/0", "configs/dc.cfg", True)
    old = link_fact(case.inventory(Snapshot.OLD), missing, read_snapshot(DEMO / "case2" / "old"))
    assert old.a.interface_configured is True
    assert old.b.interface_configured is True


@pytest.mark.parametrize("case", ["case3", "case4"])
def test_demo_c3_warning_line_fits_the_gate_finding(case: str) -> None:
    (warning,) = golden_r1(case)["related_warnings"]
    configs = read_snapshot(DEMO / case / warning["snapshot"])
    fact = line_fact(configs, warning["file"], warning["line"])
    assert fact.status is LineStatus.FOUND
    assert fact.line == DEMO_PERMIT_LINE
    assert fact.text is not None
    assert fact.text.strip() == warning["text"]  # Batfish strips the indent; the fact does not
    assert fact.text.startswith(" 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443")
    assert fact.block is not None
    assert fact.block.kind is BlockKind.ACL
    assert fact.block.name == warning["block"] == GUEST


# ---------------------------------------------------------------- properties (Hypothesis)

_WORDS = st.sampled_from(
    [
        "hostname edge",
        "interface GigabitEthernet0/1",
        " ip address 10.0.0.1 255.255.255.252",
        "ip access-list extended GUEST_IN",
        " 10 permit ip any any",
        "access-list 10 permit any",
        "router ospf 1",
        " network 10.0.0.0 0.0.0.255 area 0",
        "ip route 0.0.0.0 0.0.0.0 10.0.0.2",
        "banner motd ^C",
        "text ^C",
        "!",
        " !",
        "",
        "   ",
        "end",
    ]
)
_LINE = st.one_of(_WORDS, st.text(alphabet=st.characters(exclude_characters="\r\n"), max_size=40))
_CONFIG = st.lists(_LINE, max_size=40).map(lambda lines: "".join(f"{line}\n" for line in lines))


@given(text=_CONFIG, number=st.integers(min_value=-5, max_value=60))
def test_line_fact_agrees_with_the_line_mapping(text: str, number: int) -> None:
    configs = snap(text)
    config = configs[EDGE]
    fact = line_fact(configs, EDGE, number)
    assert fact.file == EDGE
    assert fact.line == number
    if 1 <= number <= len(config.lines):
        mapping = config.map_line(number)
        assert fact.status is LineStatus.FOUND
        assert fact.text == config.lines[number - 1].text[:MAX_FACT_TEXT_CHARS]
        assert tuple(b.name for b in fact.blocks) == mapping.block_names
        assert tuple(b.kind for b in fact.blocks) == tuple(b.kind for b in mapping.blocks)
        for block in fact.blocks:
            assert block.start <= block.end
        if fact.block is not None:
            assert fact.block.start <= number <= fact.block.end
        if fact.previous is not None:
            assert fact.previous.end == number - 1
    else:
        assert fact.status is LineStatus.OUTSIDE_FILE
        assert fact.text is None
        assert fact.blocks == ()


@given(name=st.text(max_size=300))
def test_config_file_name_never_returns_an_escaping_path(name: str) -> None:
    try:
        safe = config_file_name(name)
    except UnsafePathError:
        return
    parts = safe.split("/")
    assert parts[0] == "configs"
    assert len(parts) >= 2  # noqa: PLR2004
    assert not {"", ".", ".."} & set(parts)
    assert "\\" not in safe
    assert ":" not in safe


@given(name=st.text(max_size=80))
def test_expected_config_file_is_always_safe(name: str) -> None:
    try:
        file = expected_config_file(name)
    except UnsafePathError:
        return
    assert config_file_name(file) == file
    assert device_of_file(file) == name


@given(
    files=st.lists(
        st.one_of(
            st.sampled_from(["configs/core.cfg", "configs/core.txt", "configs\\core.cfg"]),
            st.text(max_size=30),
        ),
        max_size=10,
    )
)
def test_device_file_fact_present_files_are_only_the_devices(files: list[str]) -> None:
    fact = device_file_fact(inventory(), "core", files)
    assert set(fact.present_files) <= {"configs/core.cfg", "configs/core.txt"}
    assert list(fact.present_files) == sorted(set(fact.present_files))
    for present in fact.present_files:
        assert present in {f.replace("\\", "/") for f in files}
