"""Unit, module, functional, property and regression tests for ``changetwin.gate`` (M3).

No Batfish service is needed. The functional tests run the gate on the real Batfish answers saved
under ``evidence/demo/`` (never edited) with the demo case configs; the unit tests use a small
two-device network whose facts are built in this file, so each check can be made to pass and to
fail on purpose.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import TypedDict, Unpack

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter

from changetwin import gate
from changetwin.batfish_client import (
    FileStatus,
    Flow,
    FlowTraces,
    Hop,
    InitIssue,
    InterfaceRef,
    Layer3Edge,
    ParseWarning,
    RuleReachability,
    SnapshotFacts,
    SourceLines,
    Trace,
    UndefinedReference,
    load_evidence_facts,
)
from changetwin.dependency import BlockRef as DependencyBlock
from changetwin.dependency import DependencySet, dependency_set, dependency_sets
from changetwin.errors import ChangeTwinError, GateError
from changetwin.gate import (
    MAX_LISTED_WARNINGS,
    MAX_REASON_CHARS,
    MAX_SNAPSHOT_WARNINGS,
    MAX_TEXT_CHARS,
    NO_TEXT,
    SNAPSHOT_ORDER,
    GateResult,
    RawWarning,
    SnapshotView,
    WarningSource,
    device_of_file,
    display_text,
    evaluate_gate,
    evaluate_rule,
    place_warning,
    reason_text,
    snapshot_warnings,
)
from changetwin.inventory import load_case_inputs, read_configs
from changetwin.ios_blocks import ParsedConfig, parse_config, read_snapshot
from changetwin.schema import (
    RULE_IDS,
    BatfishFacts,
    ChangeType,
    CheckStatus,
    ConfigWarning,
    DependencyCoverage,
    Disposition,
    Expect,
    Inventory,
    Link,
    Reason,
    ResultBody,
    Rollback,
    RollbackRule,
    RollbackStatus,
    Rule,
    RuleId,
    RuleResult,
    Snapshot,
    ToolVersions,
    Topology,
    Verdict,
    Workflow,
    Zone,
)

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence" / "demo"
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")
PASS, FAIL, SKIP = CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.SKIPPED
OLD, NEW = Snapshot.OLD, Snapshot.NEW
R1 = RuleId.R1
IMAGE = "sha256:" + "a" * 64
FAST_SECONDS = 2.0

# ---------------------------------------------------------------- a two-device test network
#
# a Gi0/1 (zone src) -- a -- Gi0/0 ==== Gi0/0 -- b -- Gi0/1 (zone dst); a Gi0/2 is zone other.
# R1 (src -> dst) depends on a, b, their link, the four interfaces on the path, SRC_IN and both
# routes. OTHER and interface Gi0/2 are not in R1's dependency set.

A_CFG = """hostname a
!
interface GigabitEthernet0/0
 ip address 10.0.0.1 255.255.255.252
!
interface GigabitEthernet0/1
 ip address 10.1.1.1 255.255.255.0
 ip access-group SRC_IN in
!
ip access-list extended SRC_IN
 10 permit ip any any
!
interface GigabitEthernet0/2
 ip address 10.9.9.1 255.255.255.0
!
ip access-list extended OTHER
 10 deny ip any any
!
ip route 10.2.2.0 255.255.255.0 10.0.0.2
end
"""
# Line numbers in A_CFG used below.
A_SRC_IN_ENTRY = 11  # " 10 permit ip any any" inside SRC_IN
A_BANG_AFTER_SRC_IN = 12  # "!" right after SRC_IN (Phase 1 finding 4)
A_GI02_HEADER = 13  # "interface GigabitEthernet0/2", after a "!"
A_OTHER_ENTRY = 17  # inside OTHER, not a dependency block
A_ACCESS_GROUP = 8  # " ip access-group SRC_IN in" inside interface Gi0/1
A_END = 20  # "end", right after the "ip route" block

B_CFG = """hostname b
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.252
!
interface GigabitEthernet0/1
 ip address 10.2.2.1 255.255.255.0
!
ip route 10.1.1.0 255.255.255.0 10.0.0.1
end
"""

INVENTORY = Inventory(
    topology=Topology.T1,
    devices=("a", "b"),
    links=(Link(a="a", a_if="GigabitEthernet0/0", b="b", b_if="GigabitEthernet0/0"),),
    zones=(
        Zone(
            name="src", cidr=IPv4Network("10.1.1.0/24"), device="a", interface="GigabitEthernet0/1"
        ),
        Zone(
            name="dst", cidr=IPv4Network("10.2.2.0/24"), device="b", interface="GigabitEthernet0/1"
        ),
        Zone(
            name="other",
            cidr=IPv4Network("10.9.9.0/24"),
            device="a",
            interface="GigabitEthernet0/2",
        ),
    ),
)
RULE = Rule(
    id=R1,
    name="Src to Dst",
    src="src",
    dst="dst",
    dst_ips=(IPv4Address("10.2.2.10"),),
    apps=(),
    expect=Expect.DENY,
    priority=3,
    protected=True,
)
LINK = INVENTORY.links[0]
LINK_TEXT = "a GigabitEthernet0/0 to b GigabitEthernet0/0"
BOTH_EDGES = (
    ("a", "GigabitEthernet0/0", "b", "GigabitEthernet0/0"),
    ("b", "GigabitEthernet0/0", "a", "GigabitEthernet0/0"),
)


def _trace(disposition: str) -> FlowTraces:
    flow = Flow("a", "GigabitEthernet0/1", "10.1.1.0", "10.2.2.10", "TCP", 49152, 443, None, None)
    return FlowTraces(flow, (Trace(disposition, (Hop("a", ()),)),), 1)


def _edge(a: str, a_if: str, b: str, b_if: str) -> Layer3Edge:
    return Layer3Edge(InterfaceRef(a, a_if), ("10.0.0.1",), InterfaceRef(b, b_if), ("10.0.0.2",))


class _Changes(TypedDict, total=False):
    """Facts of the test network that a test changes; everything else stays clean."""

    texts: Mapping[str, str]
    files: Sequence[FileStatus]
    edges: Iterable[tuple[str, str, str, str]]
    parse_warnings: Sequence[ParseWarning]
    init_issues: Sequence[InitIssue]
    undefined: Sequence[UndefinedReference]
    failure: Sequence[str]
    m1_texts: Mapping[str, str]


def _view(snapshot: Snapshot = NEW, **changes: Unpack[_Changes]) -> SnapshotView:
    """Build one snapshot of the test network; each change replaces one fact."""
    texts = changes.get("texts", {"a": A_CFG, "b": B_CFG})
    configs = {
        f"configs/{device}.cfg": parse_config(text, f"configs/{device}.cfg")
        for device, text in texts.items()
    }
    files = changes.get(
        "files", [FileStatus(f"configs/{d}.cfg", "PASSED", "CISCO_IOS", (d,)) for d in texts]
    )
    failure = changes.get("failure", ("DENIED_IN",))
    facts = SnapshotFacts(
        snapshot=snapshot.value,
        files=tuple(files),
        init_issues=tuple(changes.get("init_issues", ())),
        parse_warnings=tuple(changes.get("parse_warnings", ())),
        layer3_edges=tuple(_edge(*edge) for edge in changes.get("edges", BOTH_EDGES)),
        undefined_references=tuple(changes.get("undefined", ())),
        reachability=(RuleReachability("R1", (), tuple(_trace(d) for d in failure)),),
    )
    deps = {R1: dependency_set(INVENTORY, RULE, changes.get("m1_texts", texts))}
    return SnapshotView(snapshot, facts, configs, deps)


def _pw(line: int, text: str = "bad", file: str = "configs/a.cfg") -> ParseWarning:
    return ParseWarning(file, line, text, "[ctx]", "This syntax is unrecognized")


def _gate(new: SnapshotView | None = None, old: SnapshotView | None = None) -> GateResult:
    return evaluate_rule(R1, [old or _view(OLD), new or _view(NEW)])


def _statuses(result: GateResult) -> tuple[CheckStatus, CheckStatus, CheckStatus]:
    return result.checks.statuses()


# ---------------------------------------------------------------- clean network: every check passes


def test_clean_snapshots_pass_every_check_with_full_coverage() -> None:
    result = _gate()
    assert _statuses(result) == (PASS, PASS, PASS)
    assert result.passed
    assert result.reason is None
    assert result.missing_devices == result.missing_links == result.related_warnings == ()
    assert result.unrelated_warnings == ()
    coverage = result.coverage
    assert coverage.ratio == 1
    assert (coverage.devices.ok, coverage.devices.total) == (2, 2)
    assert (coverage.links.ok, coverage.links.total) == (1, 1)
    # 4 interface blocks, SRC_IN and one ip route on each device.
    assert (coverage.blocks.ok, coverage.blocks.total) == (7, 7)


# ---------------------------------------------------------------- C1 device


def test_c1_fails_when_a_dependency_file_is_missing_and_skips_c2_c3() -> None:
    result = _gate(_view(texts={"a": A_CFG}, edges=()))
    assert _statuses(result) == (FAIL, SKIP, SKIP)
    assert result.reason == "C1: device file missing (new): b"
    assert result.missing_devices == ("b",)
    assert result.missing_links == ()  # C2 did not run
    assert result.related_warnings == ()
    # Coverage is evidence and is counted in full: b and its link are missing.
    assert result.coverage.devices.missing == ("b",)
    assert result.coverage.links.missing == (LINK,)
    assert result.coverage.ratio < 1


def test_c1_fails_on_insufficient_info_even_with_every_device_present() -> None:
    result = _gate(_view(failure=("INSUFFICIENT_INFO",)))
    assert _statuses(result) == (FAIL, SKIP, SKIP)
    assert result.reason == "C1: a traced flow ends in INSUFFICIENT_INFO (new)"
    assert result.missing_devices == ()
    # ADR 0013 item 8: ratio 1 does not imply a pass, because INSUFFICIENT_INFO is not an item.
    assert result.coverage.ratio == 1


def test_c1_reports_the_old_snapshot_too() -> None:
    result = _gate(old=_view(OLD, texts={"a": A_CFG}, edges=()))
    assert result.reason == "C1: device file missing (old): b"
    assert result.missing_devices == ("b",)


@pytest.mark.parametrize("status", ["FAILED", "UNKNOWN", "EMPTY", "IGNORED", "", "passed"])
def test_c1_fails_closed_on_any_status_not_measured_as_usable(status: str) -> None:
    files = [
        FileStatus("configs/a.cfg", "PASSED", "CISCO_IOS", ("a",)),
        FileStatus("configs/b.cfg", status, "CISCO_IOS", ("b",)),
    ]
    result = _gate(_view(files=files))
    assert _statuses(result) == (FAIL, SKIP, SKIP)
    assert result.reason == "C1: device file not usable (new): b"


def test_c1_accepts_partially_unrecognized_files() -> None:
    files = [
        FileStatus("configs/a.cfg", "PARTIALLY_UNRECOGNIZED", "CISCO_IOS", ("a",)),
        FileStatus("configs/b.cfg", "PASSED", "CISCO_IOS", ("b",)),
    ]
    assert _statuses(_gate(_view(files=files))) == (PASS, PASS, PASS)


def test_c1_fails_when_the_hostname_differs_from_the_file_name() -> None:
    files = [
        FileStatus("configs/a.cfg", "PASSED", "CISCO_IOS", ("a",)),
        FileStatus("configs/b.cfg", "PASSED", "CISCO_IOS", ("b2",)),
    ]
    assert _gate(_view(files=files)).reason == "C1: device file not usable (new): b"


def test_c1_fails_when_m1_could_not_read_the_file() -> None:
    result = _gate(_view(m1_texts={"a": A_CFG}))
    assert result.reason == "C1: device file not usable (new): b"


def test_c1_fails_when_batfish_lists_a_file_the_gate_has_not_parsed() -> None:
    view = _view()
    view = dataclasses.replace(view, configs={"configs/a.cfg": view.configs["configs/a.cfg"]})
    assert _gate(view).reason == "C1: device file not usable (new): b"


def test_c1_fails_when_a_device_has_two_usable_files() -> None:
    view = _view()
    configs = dict(view.configs)
    configs["configs/b.txt"] = parse_config(B_CFG, "configs/b.txt")
    files = (*view.facts.files, FileStatus("configs/b.txt", "PASSED", "CISCO_IOS", ("b",)))
    view = dataclasses.replace(
        view, configs=configs, facts=dataclasses.replace(view.facts, files=files)
    )
    assert _gate(view).reason == "C1: device file not usable (new): b"


def test_c1_ignores_non_device_files_but_still_needs_every_device() -> None:
    view = _view()
    files = (*view.facts.files, FileStatus("configs/README.txt", "PASSED", "UNKNOWN", ()))
    view = dataclasses.replace(view, facts=dataclasses.replace(view.facts, files=files))
    assert _statuses(_gate(view)) == (PASS, PASS, PASS)


# ---------------------------------------------------------------- C2 link


def test_c2_fails_when_a_link_is_missing_and_skips_c3() -> None:
    result = _gate(_view(edges=()))
    assert _statuses(result) == (PASS, FAIL, SKIP)
    assert result.reason == f"C2: link missing (new): {LINK_TEXT}"
    assert result.missing_links == (LINK,)
    assert result.coverage.links.missing == (LINK,)


def test_c2_fails_closed_when_only_one_direction_is_seen() -> None:
    result = _gate(_view(edges=BOTH_EDGES[:1]))
    assert _statuses(result) == (PASS, FAIL, SKIP)
    assert result.missing_links == (LINK,)


def test_c2_fails_when_batfish_names_a_different_interface() -> None:
    edges = (
        ("a", "GigabitEthernet0/0", "b", "GigabitEthernet0/9"),
        ("b", "GigabitEthernet0/9", "a", "GigabitEthernet0/0"),
    )
    assert _statuses(_gate(_view(edges=edges))) == (PASS, FAIL, SKIP)


# ---------------------------------------------------------------- C3 warning and C4


def test_c3_fails_on_a_warning_inside_a_dependency_block() -> None:
    result = _gate(_view(parse_warnings=[_pw(A_SRC_IN_ENTRY, "10 permit ip any any log X")]))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.reason == (
        "C3: warning in a dependency block (new): configs/a.cfg line 11 "
        "(ip access-list extended SRC_IN)"
    )
    (warning,) = result.related_warnings
    assert warning == ConfigWarning(
        snapshot=NEW,
        file="configs/a.cfg",
        line=A_SRC_IN_ENTRY,
        text="10 permit ip any any log X",
        block="ip access-list extended SRC_IN",
        device="a",
    )
    assert [ref.block for ref in result.coverage.blocks.not_understood] == [
        "ip access-list extended SRC_IN"
    ]


def test_c3_counts_a_warning_on_the_line_after_a_block_against_that_block() -> None:
    result = _gate(_view(parse_warnings=[_pw(A_BANG_AFTER_SRC_IN)]))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.related_warnings[0].block == "ip access-list extended SRC_IN"


def test_c3_counts_a_warning_on_the_next_block_header_against_the_block_before() -> None:
    # "end" directly follows the "ip route" block, with no "!" between them.
    result = _gate(_view(parse_warnings=[_pw(A_END, "end")]))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.related_warnings[0].block == "ip route 10.2.2.0 255.255.255.0 10.0.0.2"


def test_c4_lists_a_warning_outside_the_dependency_set_and_passes() -> None:
    result = _gate(_view(parse_warnings=[_pw(A_OTHER_ENTRY), _pw(A_GI02_HEADER)]))
    assert _statuses(result) == (PASS, PASS, PASS)
    assert [w.block for w in result.unrelated_warnings] == [
        "interface GigabitEthernet0/2",
        "ip access-list extended OTHER",
    ]
    assert result.related_warnings == ()


@pytest.mark.parametrize(
    ("warning", "why"),
    [
        (_pw(999), "a line past the end of the file"),
        (_pw(0), "line 0"),
        (_pw(-3), "a negative line"),
        (_pw(5, file="configs/c.cfg"), "a file the gate has not parsed"),
        (_pw(5, file="configs/Bad_Name.cfg"), "a file that is not a device file"),
    ],
)
def test_c3_fails_closed_on_a_warning_that_cannot_be_placed(
    warning: ParseWarning, why: str
) -> None:
    result = _gate(_view(parse_warnings=[warning]))
    assert _statuses(result) == (PASS, PASS, FAIL), why
    assert result.reason is not None
    assert result.reason.startswith("C3: warning not placed in a block (new): ")
    assert result.related_warnings[0].block is None


def test_c3_out_of_range_lines_are_stored_as_no_line() -> None:
    for line in (0, -3, 10_000_001):
        assert _gate(_view(parse_warnings=[_pw(line)])).related_warnings[0].line is None


def test_c3_fails_on_an_init_issue_without_lines_using_the_nodes_file() -> None:
    issue = InitIssue(("a",), (), "Convert warning", "something odd", "", "")
    result = _gate(_view(init_issues=[issue]))
    assert _statuses(result) == (PASS, PASS, FAIL)
    (warning,) = result.related_warnings
    assert (warning.file, warning.line, warning.block, warning.text) == (
        "configs/a.cfg",
        None,
        None,
        "something odd",
    )


def test_c3_fails_on_an_undefined_reference_in_a_dependency_block() -> None:
    ref = UndefinedReference(
        "configs/a.cfg",
        "ipv4 acl",
        "GHOST",
        "interface incoming ip access-list",
        SourceLines("configs/a.cfg", (A_ACCESS_GROUP,)),
    )
    result = _gate(_view(undefined=[ref]))
    assert _statuses(result) == (PASS, PASS, FAIL)
    (warning,) = result.related_warnings
    assert warning.block == "interface GigabitEthernet0/1"
    assert warning.text == "undefined ipv4 acl GHOST (interface incoming ip access-list)"


def test_c3_fails_on_an_acl_applied_but_never_defined_even_without_a_batfish_row() -> None:
    text = A_CFG.replace("ip access-group SRC_IN in", "ip access-group GHOST in")
    result = _gate(_view(texts={"a": text, "b": B_CFG}))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.reason == "C3: ACL applied but not defined (new): a ip access-list GHOST"
    assert result.related_warnings == ()


def test_c3_fails_when_a_dependency_block_is_missing_from_its_config() -> None:
    text = A_CFG.replace(
        "interface GigabitEthernet0/1\n ip address 10.1.1.1 255.255.255.0\n"
        " ip access-group SRC_IN in\n!\n",
        "",
    )
    result = _gate(_view(texts={"a": text, "b": B_CFG}))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.reason == "C3: dependency block not found (new): a interface GigabitEthernet0/1"


def test_c3_fails_closed_when_the_block_name_cannot_be_stored() -> None:
    long_header = "banner-like " + "x" * 400
    text = A_CFG.replace("end\n", f"{long_header}\n bad line\n!\nend\n")
    view = _view(texts={"a": text, "b": B_CFG}, parse_warnings=[_pw(A_END + 1)])
    result = _gate(view)
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert result.related_warnings[0].block is None


def test_c3_reports_the_old_snapshot_and_lists_every_part() -> None:
    old = _view(OLD, parse_warnings=[_pw(A_SRC_IN_ENTRY)])
    new = _view(parse_warnings=[_pw(999)])
    result = _gate(new, old)
    assert result.reason == (
        "C3: warning in a dependency block (old): configs/a.cfg line 11 "
        "(ip access-list extended SRC_IN); warning not placed in a block (new): "
        "configs/a.cfg line 999"
    )
    assert [w.snapshot for w in result.related_warnings] == [NEW, OLD]


def test_same_warning_from_parse_warning_and_init_issues_is_listed_once() -> None:
    issue = InitIssue(
        (),
        (SourceLines("configs/a.cfg", (A_SRC_IN_ENTRY,)),),
        "Parse warning",
        "This syntax is unrecognized",
        "bad",
        "[ctx]",
    )
    result = _gate(_view(parse_warnings=[_pw(A_SRC_IN_ENTRY)], init_issues=[issue]))
    assert len(result.related_warnings) == 1


# ---------------------------------------------------------------- fail-closed input errors


def test_gate_refuses_views_that_are_not_one_old_and_one_new() -> None:
    for views in ([_view(NEW), _view(NEW)], [_view(OLD)], [_view(OLD), _view(NEW), _view(NEW)]):
        with pytest.raises(GateError, match="one old and one new"):
            evaluate_rule(R1, views)


def test_gate_refuses_facts_of_the_wrong_snapshot() -> None:
    old = dataclasses.replace(_view(OLD), facts=_view(NEW).facts)
    with pytest.raises(GateError, match="holds facts of the 'new' snapshot"):
        evaluate_rule(R1, [old, _view(NEW)])


def test_gate_refuses_a_rule_without_a_dependency_set() -> None:
    with pytest.raises(GateError, match="rule R2: no dependency set for the old snapshot"):
        evaluate_rule(RuleId.R2, [_view(OLD), _view(NEW)])


def test_gate_refuses_a_dependency_set_of_another_rule() -> None:
    view = _view()
    wrong = dataclasses.replace(view.dependencies[R1], rule=RuleId.R2)
    view = dataclasses.replace(view, dependencies={R1: wrong})
    with pytest.raises(GateError, match="no dependency set for the new snapshot"):
        _gate(view)


def test_gate_refuses_a_rule_without_reachability_facts() -> None:
    view = _view()
    view = dataclasses.replace(view, facts=dataclasses.replace(view.facts, reachability=()))
    with pytest.raises(GateError, match="no reachability facts in the new snapshot"):
        _gate(view)


@pytest.mark.parametrize(
    "file",
    ["other/a.cfg", "configs/sub/a.cfg", "configs/a.conf", "/etc/a.cfg", "configs/" + "a" * 90],
)
def test_gate_refuses_a_warning_file_the_result_cannot_hold(file: str) -> None:
    with pytest.raises(GateError, match="not a configs/ file name"):
        _gate(_view(parse_warnings=[_pw(3, file=file)]))


def test_gate_refuses_an_init_issue_with_no_line_and_no_known_node() -> None:
    issue = InitIssue(("ghost",), (), "Convert warning", "odd", "", "")
    with pytest.raises(GateError, match="names no line and no node with a file"):
        _gate(_view(init_issues=[issue]))


def test_gate_refuses_more_warnings_than_it_can_read() -> None:
    warnings = [_pw(A_OTHER_ENTRY, f"w{i}") for i in range(MAX_SNAPSHOT_WARNINGS + 1)]
    with pytest.raises(GateError, match="more than 10000 warning entries"):
        _gate(_view(parse_warnings=warnings))


def test_gate_refuses_more_warnings_than_a_result_can_list() -> None:
    warnings = [_pw(A_OTHER_ENTRY, f"w{i}") for i in range(MAX_LISTED_WARNINGS + 1)]
    with pytest.raises(GateError, match="more than 1000 warnings to list"):
        _gate(_view(parse_warnings=warnings))


@pytest.mark.parametrize(
    ("header", "stored"),
    [
        ("ip route 10.0.0.0 \x01 bad", "ip route 10.0.0.0 \\x01 bad"),
        ("ip route 10.0.0.0\tbad", "ip route 10.0.0.0 bad"),
        ("ip route x\ud800", "ip route x\\ud800"),
        ("ip route " + "9" * 400, "ip route " + "9" * 288 + "..."),
    ],
)
def test_coverage_stores_an_odd_dependency_block_name_escaped_and_fails_closed(
    header: str, stored: str
) -> None:
    """Regression (#77 review): a block name from config text never breaks the result format.

    The block is not in the config, so C3 fails; its name is stored escaped and cut to 300.
    """
    view = _view()
    deps = view.dependencies[R1]
    deps = dataclasses.replace(
        deps, routing_blocks=(*deps.routing_blocks, DependencyBlock("a", header))
    )
    result = _gate(dataclasses.replace(view, dependencies={R1: deps}))
    assert _statuses(result) == (PASS, PASS, FAIL)
    assert [ref.block for ref in result.coverage.blocks.not_understood] == [stored]
    _assert_fits_the_result_format(result)
    assert result.reason is not None
    assert "\t" not in result.reason


def test_coverage_that_the_format_still_rejects_raises_gate_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Defensive path: a coverage the models reject becomes GateError, never a raw error."""
    monkeypatch.setattr(gate, "_block_label", lambda name: "")
    with pytest.raises(GateError, match="dependency coverage cannot be stored"):
        _gate(_view(parse_warnings=[_pw(A_SRC_IN_ENTRY)]))


def test_two_block_names_escaped_alike_count_once_and_fail_if_either_fails() -> None:
    view = _view()
    deps = view.dependencies[R1]
    odd = (
        DependencyBlock("a", "ip route " + "7" * 400),
        DependencyBlock("a", "ip route " + "7" * 401),
    )
    deps = dataclasses.replace(deps, routing_blocks=(*deps.routing_blocks, *odd))
    result = _gate(dataclasses.replace(view, dependencies={R1: deps}))
    assert len(result.coverage.blocks.not_understood) == 1
    _assert_fits_the_result_format(result)


def test_reason_text_escapes_the_tab_that_display_text_keeps() -> None:
    assert display_text("a\tb") == "a\tb"  # ConfigText allows a tab (unchanged API)
    assert reason_text("a\tb") == "a\\x09b"  # Reason does not
    assert reason_text("x\n\x00\x7f\ud800") == "x\\x0a\\x00\\x7f\\ud800"
    assert reason_text("") == NO_TEXT
    assert reason_text("r" * 600) == "r" * 497 + "..."
    assert len(reason_text("\x00" * 5_000_000)) == MAX_REASON_CHARS


@given(st.text(max_size=1200))
def test_reason_text_always_fits_the_reason_field(text: str) -> None:
    shown = reason_text(text)
    assert 1 <= len(shown) <= MAX_REASON_CHARS
    _REASON.validate_python(shown)


def test_place_warning_refuses_a_file_the_result_cannot_hold() -> None:
    raw = RawWarning(NEW, WarningSource.PARSE_WARNING, "elsewhere/x.cfg", 1, "t")
    with pytest.raises(GateError, match="cannot be stored"):
        place_warning(raw, {}, ())


def test_gate_error_is_a_changetwin_error() -> None:
    assert issubclass(GateError, ChangeTwinError)


# ---------------------------------------------------------------- untrusted text


def test_display_text_escapes_control_characters_and_surrogates() -> None:
    assert display_text("a\tb") == "a\tb"
    assert display_text("a\nb\r\x00\x7f") == "a\\x0ab\\x0d\\x00\\x7f"
    assert display_text("x\ud800y") == "x\\ud800y"
    assert display_text("") == NO_TEXT
    assert len(display_text("é" * 5000)) == MAX_TEXT_CHARS


@given(st.text(max_size=3000))
def test_display_text_always_fits_the_result_format(text: str) -> None:
    shown = display_text(text)
    assert 1 <= len(shown) <= MAX_TEXT_CHARS
    ConfigWarning(snapshot=NEW, file="configs/a.cfg", line=1, text=shown, block=None, device=None)


_REASON: TypeAdapter[str] = TypeAdapter(Reason)


def _assert_fits_the_result_format(result: GateResult) -> None:
    """Every string the gate produces validates against the result models (round trip)."""
    if result.reason is not None:
        _REASON.validate_python(result.reason)
    DependencyCoverage.model_validate(result.coverage.model_dump())
    for warning in (*result.related_warnings, *result.unrelated_warnings):
        ConfigWarning.model_validate(warning.model_dump())
    RuleResult(
        rule=R1,
        name="x",
        expect=Expect.DENY,
        rule_priority=3,
        protected=True,
        verdict=Verdict.PASS if result.passed else Verdict.UNKNOWN,
        reason=result.reason or "all inputs present and understood",
        checks=result.checks,
        missing_devices=result.missing_devices,
        missing_links=result.missing_links,
        related_warnings=result.related_warnings,
        unrelated_warnings=result.unrelated_warnings,
        batfish=BatfishFacts(
            old_ok=False,
            new_ok=False,
            dispositions=(),
            diff_flows=0,
            diff_zones=0,
            trace_hops=0,
        ),
        priority=None,
        dependency_coverage=result.coverage,
    )


# Any text at all: tabs, every control character, lone surrogates, any Unicode.
_ANY_TEXT = st.text(st.characters(codec=None, exclude_categories=()), max_size=400)
_FILE_STEMS = st.one_of(
    st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_-]{0,20}", fullmatch=True),
    st.text(max_size=30),
)


@given(header=_ANY_TEXT, warning_text=_ANY_TEXT, stem=_FILE_STEMS, line=st.integers(-2, 40))
def test_every_reason_and_coverage_string_fits_the_result_format(
    header: str, warning_text: str, stem: str, line: int
) -> None:
    """#77 review: arbitrary block names, file names and warning text never give a bad string.

    The odd header goes into the config (as a block of its own) and into the dependency set; a
    warning with arbitrary text lands on an arbitrary line of an arbitrary file. The gate either
    gives a result whose every string validates, or refuses with GateError for a warning file the
    result format cannot hold (documented); it never returns a string the format rejects.
    """
    one_line = header.replace("\n", " ").replace("\r", " ")
    config = (
        A_CFG.replace("end\n", f"{one_line}\n bad line\n!\nend\n") if one_line.strip() else A_CFG
    )
    view = _view(
        texts={"a": config, "b": B_CFG},
        parse_warnings=[_pw(line, warning_text, file=f"configs/{stem}.cfg")],
        m1_texts={"a": A_CFG, "b": B_CFG},
    )
    deps = view.dependencies[R1]
    deps = dataclasses.replace(
        deps, routing_blocks=(*deps.routing_blocks, DependencyBlock("a", "ip route " + header))
    )
    view = dataclasses.replace(view, dependencies={R1: deps})
    try:
        result = _gate(view)
    except GateError as exc:
        assert "not a configs/ file name the result format can hold" in str(exc)
        return
    _assert_fits_the_result_format(result)


def test_long_adversarial_input_is_handled_quickly() -> None:
    """No regular expression in the gate backtracks on hostile text (ReDoS check)."""
    hostile_files = [
        "configs/" + "a" * 1_000_000 + ".cfg",
        "configs/" + "a-" * 500_000 + "!",
        "configs/" + "_" * 1_000_000,
    ]
    start = time.perf_counter()
    for file in hostile_files:
        assert device_of_file(file) is None
    assert len(display_text("\x00" * 5_000_000)) == MAX_TEXT_CHARS
    warning = _pw(A_OTHER_ENTRY, "permit " + "(a+)+" * 200_000)
    result = _gate(_view(parse_warnings=[warning]))
    assert len(result.unrelated_warnings[0].text) == MAX_TEXT_CHARS
    assert time.perf_counter() - start < FAST_SECONDS


@pytest.mark.parametrize(
    ("file", "device"),
    [
        ("configs/edge.cfg", "edge"),
        ("configs/core-2.txt", "core-2"),
        ("configs/Edge.cfg", None),
        ("configs/edge_1.cfg", None),
        ("configs/edge.cfg\n", None),
        ("configs\\edge.cfg", None),
        ("edge.cfg", None),
    ],
)
def test_device_of_file(file: str, device: str | None) -> None:
    assert device_of_file(file) == device


# ---------------------------------------------------------------- warnings list


def test_snapshot_warnings_expands_lines_and_keeps_every_source() -> None:
    issue = InitIssue(
        (),
        (SourceLines("configs/a.cfg", (3, 4)), SourceLines("configs/b.cfg", ())),
        "t",
        "d",
        "",
        "",
    )
    ref = UndefinedReference("configs/b.cfg", "ipv4 acl", "X", "ctx", SourceLines("", ()))
    facts = _view(parse_warnings=[_pw(7, "")], init_issues=[issue], undefined=[ref]).facts
    found = snapshot_warnings(facts, NEW)
    assert [(w.source, w.file, w.line) for w in found] == [
        (WarningSource.INIT_ISSUE, "configs/a.cfg", 3),
        (WarningSource.INIT_ISSUE, "configs/a.cfg", 4),
        (WarningSource.INIT_ISSUE, "configs/b.cfg", None),
        (WarningSource.PARSE_WARNING, "configs/a.cfg", 7),
        (WarningSource.UNDEFINED_REFERENCE, "configs/b.cfg", None),
    ]
    # An empty parseWarning text falls back to its comment.
    assert found[3].text == "This syntax is unrecognized"


# ---------------------------------------------------------------- Hypothesis: warning to block


@st.composite
def _config_and_owners(draw: st.DrawFn) -> tuple[str, list[int | None]]:
    """A config of interface blocks, separators and stray indented lines, with each line's owner.

    The owner (block index or ``None``) is known by construction, independently of ios_blocks.
    Separators are "!", a blank line, or none (the next block starts right after the last line).
    """
    lines: list[str] = []
    owners: list[int | None] = []
    for index in range(draw(st.integers(1, 6))):
        separator = draw(st.sampled_from(["!", "", None])) if index else None
        if separator is not None:
            lines.append(separator)
            owners.append(None)
            for _ in range(draw(st.integers(0, 1))):
                lines.append(" stray indented line")
                owners.append(None)
        lines.append(f"interface GigabitEthernet0/{index}")
        owners.append(index)
        for child in range(draw(st.integers(0, 3))):
            lines.append(f" description line {child}")
            owners.append(index)
    if draw(st.booleans()):
        lines.append("!")
        owners.append(None)
    return "".join(f"{line}\n" for line in lines), owners


def _expected_blocks(owners: list[int | None], line: int) -> set[int] | None:
    """The blocks a warning on ``line`` counts against (finding 4); ``None`` if outside the file."""
    if not 1 <= line <= len(owners):
        return None
    counted = {owners[line - 1]} - {None}
    if line >= 2:  # noqa: PLR2004 - the line before exists
        before = owners[line - 2]
        if before is not None and before != owners[line - 1]:
            counted.add(before)
    return {block for block in counted if block is not None}


@given(_config_and_owners(), st.data())
def test_warning_to_block_mapping_matches_the_finding_4_rule(
    built: tuple[str, list[int | None]], data: st.DataObject
) -> None:
    text, owners = built
    blocks = sorted({owner for owner in owners if owner is not None})
    dependency = set(data.draw(st.sets(st.sampled_from(blocks))))
    line = data.draw(st.integers(-1, len(owners) + 2))
    configs: Mapping[str, ParsedConfig] = {"configs/a.cfg": parse_config(text, "configs/a.cfg")}
    refs = [DependencyBlock("a", f"interface GigabitEthernet0/{index}") for index in dependency]
    raw = RawWarning(NEW, WarningSource.PARSE_WARNING, "configs/a.cfg", line, "x")
    placed = place_warning(raw, configs, refs)
    expected = _expected_blocks(owners, line)
    if not expected:  # outside the file, or on a line in no block and not right after one
        assert placed.related
        assert placed.warning.block is None
    else:
        assert placed.related == bool(expected & dependency)
        names = {f"interface GigabitEthernet0/{index}" for index in expected}
        assert placed.warning.block in names
        assert {name for _, name in placed.hits} == {
            f"interface GigabitEthernet0/{index}" for index in expected & dependency
        }


@given(_config_and_owners(), st.data())
def test_a_warning_on_another_device_file_is_never_related_through_this_device(
    built: tuple[str, list[int | None]], data: st.DataObject
) -> None:
    text, owners = built
    line = data.draw(st.integers(1, len(owners)))
    configs = {"configs/b.cfg": parse_config(text, "configs/b.cfg")}
    refs = [DependencyBlock("a", f"interface GigabitEthernet0/{i}") for i in range(6)]
    placed = place_warning(
        RawWarning(NEW, WarningSource.PARSE_WARNING, "configs/b.cfg", line, "x"), configs, refs
    )
    assert placed.related == (not _expected_blocks(owners, line))


# ---------------------------------------------------------------- Hypothesis: consistency and order


_Spec = tuple[frozenset[tuple[str, str, str, str]], str, tuple[int, ...], bool]
_SPECS = st.tuples(
    st.frozensets(st.sampled_from(BOTH_EDGES)),
    st.sampled_from(["both", "only_a", "b_failed"]),
    st.lists(st.integers(-1, 25), max_size=4).map(tuple),
    st.booleans(),
)


def _random_view(snapshot: Snapshot, spec: _Spec) -> SnapshotView:
    edges, files, lines, insufficient = spec
    texts = {"a": A_CFG} if files == "only_a" else {"a": A_CFG, "b": B_CFG}
    changes: _Changes = {
        "texts": texts,
        "edges": edges,
        "parse_warnings": [_pw(line, f"w{line}") for line in lines],
        "failure": ("INSUFFICIENT_INFO",) if insufficient else ("DENIED_IN",),
    }
    if files == "b_failed":
        changes["files"] = [
            FileStatus("configs/a.cfg", "PASSED", "CISCO_IOS", ("a",)),
            FileStatus("configs/b.cfg", "FAILED", "CISCO_IOS", ()),
        ]
    return _view(snapshot, **changes)


@given(_SPECS, _SPECS)
def test_gate_result_is_consistent_with_coverage_and_independent_of_order(
    old_spec: _Spec, new_spec: _Spec
) -> None:
    old = _random_view(OLD, old_spec)
    new = _random_view(NEW, new_spec)
    result = evaluate_rule(R1, [old, new])
    # Same result whichever snapshot comes first: the basis of "rollback UNKNOWN iff gate fails".
    assert evaluate_rule(R1, [new, old]) == result
    c1, c2, c3 = _statuses(result)
    coverage = result.coverage
    assert 0 <= coverage.ratio <= 1
    # A check that passed has no missing item of its kind.
    assert c1 != PASS or not coverage.devices.missing
    assert c2 != PASS or not coverage.links.missing
    assert c3 != PASS or not coverage.blocks.not_understood
    if result.passed:
        assert coverage.ratio == 1
        assert result.reason is None
    else:
        assert result.reason is not None
        assert result.reason.startswith(("C1: ", "C2: ", "C3: "))
    # The rules the result format enforces for a changetwin entry.
    assert not result.missing_devices or c1 == FAIL
    assert not result.missing_links or c2 == FAIL
    assert not result.related_warnings or c3 == FAIL
    if old_spec[3] or new_spec[3]:
        assert c1 == FAIL
    assert all(w.block is not None for w in result.unrelated_warnings)
    # The order C1, C2, C3: after the first failure every later check is skipped.
    statuses = [c1, c2, c3]
    if FAIL in statuses:
        first = statuses.index(FAIL)
        assert statuses[:first] == [PASS] * first
        assert statuses[first + 1 :] == [SKIP] * (2 - first)


@given(st.lists(st.integers(A_OTHER_ENTRY - 1, A_OTHER_ENTRY), max_size=5))
def test_c4_unrelated_warnings_never_change_a_check(lines: list[int]) -> None:
    for base in (_view(), _view(edges=()), _view(parse_warnings=[_pw(A_SRC_IN_ENTRY)])):
        extra = [_pw(line, f"unrelated {line}") for line in lines]
        noisy = dataclasses.replace(
            base,
            facts=dataclasses.replace(
                base.facts, parse_warnings=(*base.facts.parse_warnings, *extra)
            ),
        )
        assert _gate(noisy).checks == _gate(base).checks
        assert _gate(noisy).coverage == _gate(base).coverage


# ---------------------------------------------------------------- demo cases (saved evidence)


@cache
def _demo_views(case: str) -> tuple[SnapshotView, SnapshotView]:
    folder = CASES / "demo" / case
    inputs = load_case_inputs(folder, base=CASES)
    facts = load_evidence_facts(EVIDENCE / case)
    views = []
    for snapshot in SNAPSHOT_ORDER:
        texts = read_configs(folder / snapshot.value, base=CASES).texts
        views.append(
            SnapshotView(
                snapshot,
                facts.snapshot(snapshot.value),
                read_snapshot(folder / snapshot.value),
                dependency_sets(inputs.inventory(snapshot), inputs.rules, texts),
            )
        )
    return views[0], views[1]


@cache
def _demo(case: str) -> Mapping[RuleId, GateResult]:
    return evaluate_gate(RULE_IDS, _demo_views(case))


CORE_DC = Link(a="core", a_if="GigabitEthernet0/1", b="dc", b_if="GigabitEthernet0/0")
EDGE_CORE = Link(a="edge", a_if="GigabitEthernet0/0", b="core", b_if="GigabitEthernet0/0")


@pytest.mark.parametrize(
    ("case", "statuses", "reason"),
    [
        (
            "case1",
            (FAIL, SKIP, SKIP),
            "C1: device file missing (new): core; a traced flow ends in INSUFFICIENT_INFO (new)",
        ),
        (
            "case2",
            (PASS, FAIL, SKIP),
            "C2: link missing (new): core GigabitEthernet0/1 to dc GigabitEthernet0/0",
        ),
        (
            "case3",
            (PASS, PASS, FAIL),
            "C3: warning in a dependency block (new): configs/edge.cfg line 37 "
            "(ip access-list extended GUEST_IN)",
        ),
        (
            "case4",
            (PASS, PASS, FAIL),
            "C3: warning in a dependency block (new): configs/edge.cfg line 37 "
            "(ip access-list extended GUEST_IN)",
        ),
        ("case5", (PASS, PASS, PASS), None),
    ],
)
def test_demo_case_r1_gate(
    case: str, statuses: tuple[CheckStatus, ...], reason: str | None
) -> None:
    result = _demo(case)[R1]
    assert _statuses(result) == statuses
    assert result.reason == reason


def test_demo_cases_1_and_2_list_core_and_the_core_dc_link_as_missing() -> None:
    case1 = _demo("case1")[R1].coverage
    assert case1.devices.missing == ("core",)
    assert case1.links.missing == (CORE_DC, EDGE_CORE)
    assert _demo("case1")[R1].missing_devices == ("core",)
    case2 = _demo("case2")[R1]
    assert case2.coverage.links.missing == (CORE_DC,)
    assert case2.missing_links == (CORE_DC,)
    assert [(b.device, b.block) for b in case2.coverage.blocks.not_understood] == [
        ("core", "interface GigabitEthernet0/1")
    ]


@pytest.mark.parametrize("case", ["case3", "case4"])
def test_demo_cases_3_and_4_relate_the_dropped_permit(case: str) -> None:
    (warning,) = _demo(case)[R1].related_warnings
    assert (warning.snapshot, warning.file, warning.line, warning.block, warning.device) == (
        NEW,
        "configs/edge.cfg",
        37,
        "ip access-list extended GUEST_IN",
        "edge",
    )
    assert warning.text.startswith("5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log")


def test_demo_case_5_is_not_blocked_and_lists_its_warning_as_unrelated() -> None:
    result = _demo("case5")[R1]
    assert result.passed
    (warning,) = result.unrelated_warnings
    assert (warning.line, warning.block, warning.text) == (
        48,
        "ip access-list extended PRINTER_IN",
        "15 permit tcp 10.1.30.0 0.0.0.255 any eq 9100 log PRINTTAG",
    )
    # The same warning is related to R5 (printer to staff), whose source ACL is PRINTER_IN.
    r5 = _demo("case5")[RuleId.R5]
    assert _statuses(r5) == (PASS, PASS, FAIL)
    assert r5.related_warnings == (warning,)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_old_snapshots_never_cause_a_finding(case: str) -> None:
    for result in _demo(case).values():
        assert "(old)" not in (result.reason or "")


def _ok(reach: RuleReachability, expect: Expect) -> bool:
    """Experiment 4: DENY is 'ok' with any SUCCESS row, ALLOW with no FAILURE row."""
    return bool(reach.success) if expect == Expect.DENY else not reach.failure


def _verdict(expect: Expect, old_ok: bool, new_ok: bool) -> Verdict:
    """The PROJECT_SPEC section 6 Batfish verdict."""
    if expect == Expect.DENY:
        return Verdict.FAIL if new_ok and not old_ok else Verdict.PASS
    return Verdict.FAIL if old_ok and not new_ok else Verdict.PASS


@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_gate_results_fit_a_changetwin_result_with_its_rollback(case: str) -> None:
    """The gate's fields pass every result-format rule; rollback is UNKNOWN iff the gate fails."""
    inputs = load_case_inputs(CASES / "demo" / case, base=CASES)
    facts = load_evidence_facts(EVIDENCE / case)
    results = _demo(case)
    entries = []
    rollback = []
    for rule_id in RULE_IDS:
        rule = inputs.rules.by_id(rule_id)
        gated = results[rule_id]
        old_ok = _ok(facts.old.rule(rule_id), rule.expect)
        new_ok = _ok(facts.new.rule(rule_id), rule.expect)
        if gated.passed:
            verdict = _verdict(rule.expect, old_ok, new_ok)
            back = _verdict(rule.expect, new_ok, old_ok)  # rollback: the snapshots swap roles
        else:
            verdict = back = Verdict.UNKNOWN
        assert verdict != Verdict.FAIL  # no demo rule fails, so no root cause is needed here
        dispositions = sorted(
            {*facts.old.rule(rule_id).dispositions, *facts.new.rule(rule_id).dispositions}
        )
        entries.append(
            RuleResult(
                rule=rule_id,
                name=rule.name,
                expect=rule.expect,
                rule_priority=rule.priority,
                protected=rule.protected,
                verdict=verdict,
                reason=gated.reason or "all inputs present and understood",
                checks=gated.checks,
                missing_devices=gated.missing_devices,
                missing_links=gated.missing_links,
                related_warnings=gated.related_warnings,
                unrelated_warnings=gated.unrelated_warnings,
                batfish=BatfishFacts(
                    old_ok=old_ok,
                    new_ok=new_ok,
                    dispositions=tuple(Disposition(d) for d in dispositions),
                    diff_flows=0,
                    diff_zones=0,
                    trace_hops=0,
                ),
                priority=None,
                dependency_coverage=gated.coverage,
            )
        )
        rollback.append(RollbackRule(rule=rule_id, verdict=back, reason="rollback check"))
    verdicts = {entry.verdict for entry in rollback}
    status = RollbackStatus.RESTORES_ALL
    if Verdict.FAIL in verdicts:
        status = RollbackStatus.BREAKS_RULES
    elif Verdict.UNKNOWN in verdicts:
        status = RollbackStatus.UNKNOWN
    ResultBody(
        case_id=f"demo-{case}",
        workflow=Workflow.CHANGETWIN,
        change_type=ChangeType.ACL,
        tool_versions=ToolVersions(batfish_image=IMAGE, pybatfish="2026.9.17.3748"),
        rules=tuple(entries),
        rollback=Rollback(status=status, rules=tuple(rollback)),
    )


def test_gate_module_never_talks_to_batfish() -> None:
    source = (ROOT / "changetwin" / "gate.py").read_text(encoding="utf-8")
    assert "pybatfish" not in source.replace("``", "")
    for forbidden in ("import api", "import web", "import ml", "BatfishClient", "eval(", "exec("):
        assert forbidden not in source


def test_dependency_set_type_is_the_m1_one() -> None:
    # The gate reads M1's DependencySet directly; a view built in a test uses the same type.
    assert isinstance(_view().dependencies[R1], DependencySet)
