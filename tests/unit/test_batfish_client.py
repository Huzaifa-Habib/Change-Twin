"""Unit, module, functional and architecture tests for ``changetwin.batfish_client`` (M2).

No Batfish service is needed: the parsers run on the raw answers saved under
``evidence/demo/`` (real Batfish output, never edited), the orchestration runs against a canned
backend that serves those same files, and the pybatfish edge runs against fake ``pybatfish``
modules placed in ``sys.modules``.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import json
import logging
import sys
import types
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import batfish_client as bc
from changetwin.errors import (
    BatfishAnswerError,
    BatfishError,
    BatfishInputError,
    BatfishServiceError,
)
from changetwin.schema import load_inventory, load_rules
from tools.experiments.common import T1_FLOWS

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence" / "demo"
CASES = ROOT / "cases" / "demo"
T1 = ROOT / "networks" / "T1"
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")
CLIENT_FILE = ROOT / "changetwin" / "batfish_client.py"
T1_DIRECTED_EDGES = 8
CASE1_NEW_FILES = 4
CASE2_NEW_EDGES = 6
ICMP_ECHO = 8
RULES = 6
QUESTIONS_PER_RULE = 4  # SUCCESS and FAILURE on both snapshots


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _packets(case: str) -> tuple[tuple[bc.PacketSpec, ...], tuple[bc.PacketSpec, ...]]:
    folder = CASES / case
    rules = load_rules(folder / "rules.yaml")
    return (
        bc.rule_packets(rules, load_inventory(folder / "inventory_old.json")),
        bc.rule_packets(rules, load_inventory(folder / "inventory_new.json")),
    )


def _envelope(question: str, rows: list[Any], status: str = "SUCCESS") -> dict[str, Any]:
    columns = [{"name": name} for name in sorted(bc.EXPECTED_COLUMNS[question])]
    return {
        "status": status,
        "answerElements": [{"metadata": {"columnMetadata": columns}, "rows": rows}],
    }


# ------------------------------------------------------------------ testFilters (experiment 8)

EXP8_PERMIT_LINE = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
# The Trace column exactly as experiment 8 printed it (docs/batfish_notes.md, exp8-permit).
EXP8_PERMIT_TRACE = json.loads(
    '[{"traceElement": {"fragments": [{"class": "org.batfish.datamodel.TraceElement$TextFragment",'
    ' "text": "Matched line "}, {"class": "org.batfish.datamodel.TraceElement$LinkFragment",'
    ' "text": "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443", "vendorStructureId":'
    ' {"filename": "configs/edge.cfg", "structureName": "GUEST_IN: 5 permit tcp 10.1.10.0'
    ' 0.0.0.255 host 10.1.200.10 eq 443", "structureType": "extended ipv4 access-list line"}}]}}]'
)
EXP8_PERMIT_ANSWER = _envelope(
    "testFilters",
    [{"Action": "PERMIT", "Line_Content": EXP8_PERMIT_LINE, "Trace": EXP8_PERMIT_TRACE}],
)


def test_parse_test_filters_reads_the_experiment_8_row() -> None:
    assert bc.parse_test_filters(EXP8_PERMIT_ANSWER) == bc.FilterMatch(
        "PERMIT", EXP8_PERMIT_LINE, "configs/edge.cfg"
    )


def test_parse_test_filters_without_a_row_or_a_vendor_id() -> None:
    assert bc.parse_test_filters(_envelope("testFilters", [])) is None
    row = {"Action": "DENY", "Line_Content": None, "Trace": [{"traceElement": None}, {}]}
    assert bc.parse_test_filters(_envelope("testFilters", [row])) == bc.FilterMatch(
        "DENY", None, None
    )
    text_only = [{"traceElement": {"fragments": [{"text": "Matched line "}]}}]
    row = {"Action": "DENY", "Line_Content": "10 deny ip any any", "Trace": text_only}
    assert bc.parse_test_filters(_envelope("testFilters", [row])) == bc.FilterMatch(
        "DENY", "10 deny ip any any", None
    )


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([{"Action": "PERMIT"}, {"Action": "PERMIT"}], "at most one row"),
        ([{"Action": "MAYBE"}], "unexpected action"),
        ([{"Action": 1}], "testFilters.Action"),
        ([{"Action": "DENY", "Trace": "x"}], "testFilters.Trace"),
    ],
)
def test_parse_test_filters_refuses_other_shapes(rows: list[Any], message: str) -> None:
    with pytest.raises(BatfishAnswerError, match=message):
        bc.parse_test_filters(_envelope("testFilters", rows))


# ------------------------------------------------------------------ parsing the saved evidence


@pytest.fixture(scope="module")
def facts() -> dict[str, bc.CaseFacts]:
    return {name: bc.load_evidence_facts(EVIDENCE / name) for name in CASE_NAMES}


def test_old_snapshot_is_t1_in_every_demo_case(facts: dict[str, bc.CaseFacts]) -> None:
    for case in facts.values():
        old = case.old
        assert [f.file for f in old.files] == [
            f"configs/{d}.cfg" for d in ("acc", "core", "dc", "edge", "mgmt")
        ]
        assert {f.status for f in old.files} == {"PASSED"}
        assert old.nodes == ("acc", "core", "dc", "edge", "mgmt")
        assert not old.parse_warnings
        assert not old.init_issues
        assert not old.undefined_references
        assert len(old.layer3_edges) == T1_DIRECTED_EDGES
        assert [r.rule for r in old.reachability] == ["R1", "R2", "R3", "R4", "R5", "R6"]
        assert old.rule("R1").success == ()
        assert old.rule("R1").failure_dispositions == ("DENIED_IN",)


def test_case1_missing_core(facts: dict[str, bc.CaseFacts]) -> None:
    new = facts["case1"].new
    assert "core" not in new.nodes
    assert len(new.files) == CASE1_NEW_FILES
    assert new.layer3_edges == ()
    r1 = new.rule("R1")
    assert r1.success == ()
    assert r1.failure_dispositions == ("INSUFFICIENT_INFO",)
    assert [t.nodes for t in r1.traces] == [("edge",)]
    changed = {d.name: d.changed_flows for d in facts["case1"].differential}
    assert changed == {"R1": 0, "R2": 0, "R3": 1, "R4": 1, "R5": 0, "R6": 1}


def test_case2_missing_link_loops(facts: dict[str, bc.CaseFacts]) -> None:
    new = facts["case2"].new
    assert len(new.layer3_edges) == CASE2_NEW_EDGES
    r1 = new.rule("R1")
    assert r1.failure_dispositions == ("LOOP",)
    assert [t.nodes for t in r1.traces] == [("edge", "core", "edge")]
    hop = r1.traces[0].hops[0]
    assert hop.in_interface == "GigabitEthernet0/1"
    assert hop.out_interface == "GigabitEthernet0/0"
    assert any(s.type == "Filter" and s.filter == "GUEST_IN" for s in hop.steps)


@pytest.mark.parametrize(
    ("case", "status", "line", "details"),
    [
        ("case3", "PARTIALLY_UNRECOGNIZED", 37, "This syntax is unrecognized"),
        ("case4", "PASSED", 37, "Unsupported clause in extended access list: log-input"),
        ("case5", "PARTIALLY_UNRECOGNIZED", 48, "This syntax is unrecognized"),
    ],
)
def test_warning_cases(
    facts: dict[str, bc.CaseFacts], case: str, status: str, line: int, details: str
) -> None:
    new = facts[case].new
    edge = next(f for f in new.files if f.file == "configs/edge.cfg")
    assert edge.status == status
    assert edge.file_format == "CISCO_IOS"
    assert edge.nodes == ("edge",)
    assert [(w.file, w.line) for w in new.parse_warnings] == [("configs/edge.cfg", line)]
    (issue,) = new.init_issues
    assert issue.details == details
    assert issue.type == "Parse warning"
    assert issue.nodes == ()
    assert issue.source_lines == (bc.SourceLines("configs/edge.cfg", (line,)),)
    assert issue.line_text == new.parse_warnings[0].text
    assert new.rule("R1").failure_dispositions == ("DENIED_IN",)
    assert all(d.changed_flows == 0 for d in facts[case].differential)


def test_layer3_edges_and_versions(facts: dict[str, bc.CaseFacts]) -> None:
    edges = facts["case5"].old.layer3_edges
    pairs = {(e.interface.node, e.remote_interface.node) for e in edges}
    assert ("core", "edge") in pairs
    assert ("edge", "core") in pairs
    first = next(e for e in edges if e.interface == bc.InterfaceRef("acc", "GigabitEthernet0/0"))
    assert first.ips == ("10.1.255.10",)
    assert first.remote_ips == ("10.1.255.9",)
    assert facts["case5"].versions == bc.BatfishVersions(
        "2026.12.08.3965", "0.0.0", "2026.09.17.3748"
    )
    assert facts["case5"].impact is None


def test_routing_steps_and_flow(facts: dict[str, bc.CaseFacts]) -> None:
    r3 = facts["case5"].new.rule("R3")
    (row,) = r3.success
    assert row.flow == bc.Flow(
        "acc", "GigabitEthernet0/1", "10.1.20.0", "10.1.201.53", "UDP", 49152, 53, None, None
    )
    assert row.trace_count == 1
    core = row.traces[0].hops[1]
    routing = next(s for s in core.steps if s.type == "Routing")
    assert routing.action == "FORWARDED"
    assert routing.routes == (bc.Route("static", "10.1.201.0/24", "ip 10.1.255.6"),)
    dc = row.traces[0].hops[2]
    connected = next(s for s in dc.steps if s.type == "Routing")
    assert connected.routes[0].next_hop == "interface GigabitEthernet0/2"
    assert r3.dispositions == ("DELIVERED_TO_SUBNET",)


def test_differential_rows_and_zones(facts: dict[str, bc.CaseFacts]) -> None:
    case = facts["case1"]
    r3 = case.rule_differential("R3")
    (row,) = r3.flows
    assert [t.disposition for t in row.snapshot_traces] == ["INSUFFICIENT_INFO"]
    assert [t.disposition for t in row.reference_traces] == ["DELIVERED_TO_SUBNET"]
    assert row.snapshot_trace_count == 1
    inventory = load_inventory(CASES / "case1" / "inventory_new.json")
    assert bc.zones_touched(r3, [inventory]) == ("dns", "staff")
    assert bc.zones_touched(case.rule_differential("R1"), [inventory]) == ()


def test_lookups_raise_key_error(facts: dict[str, bc.CaseFacts]) -> None:
    case = facts["case1"]
    assert case.snapshot("old") is case.old
    assert case.snapshot("new") is case.new
    with pytest.raises(KeyError):
        case.snapshot("other")
    with pytest.raises(KeyError):
        case.new.rule("R9")
    with pytest.raises(KeyError):
        case.rule_differential("R9")


# ------------------------------------------------------------------ answer shape checks


def test_status_other_than_success_is_refused() -> None:
    with pytest.raises(BatfishAnswerError, match="status is 'FAILURE'"):
        bc.parse_parse_warnings(_envelope("parseWarning", [], status="FAILURE"))


def test_changed_columns_are_refused() -> None:
    answer = _load(EVIDENCE / "case3" / "new" / "parseWarning.json")
    answer = copy.deepcopy(answer)
    answer["answerElements"][0]["metadata"]["columnMetadata"].pop()
    with pytest.raises(BatfishAnswerError, match="columns differ"):
        bc.parse_parse_warnings(answer)


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        {"status": "SUCCESS"},
        {"status": "SUCCESS", "answerElements": []},
        {"status": "SUCCESS", "answerElements": ["x"]},
        {"status": "SUCCESS", "answerElements": [{"metadata": {"columnMetadata": [1]}}]},
    ],
)
def test_malformed_envelopes_are_refused(answer: object) -> None:
    with pytest.raises(BatfishAnswerError):
        bc.parse_file_status(answer)


@pytest.mark.parametrize(
    "row",
    [
        {"Filename": "f", "Line": True, "Text": "t", "Parser_Context": "", "Comment": ""},
        {"Filename": "f", "Line": "7", "Text": "t", "Parser_Context": "", "Comment": ""},
        {"Filename": 3, "Line": 7, "Text": "t", "Parser_Context": "", "Comment": ""},
    ],
)
def test_wrong_value_types_are_refused(row: dict[str, object]) -> None:
    with pytest.raises(BatfishAnswerError):
        bc.parse_parse_warnings(_envelope("parseWarning", [row]))


def test_nullable_text_columns_become_empty() -> None:
    row = {"Filename": "f", "Line": 7, "Text": "t", "Parser_Context": None, "Comment": None}
    (warning,) = bc.parse_parse_warnings(_envelope("parseWarning", [row]))
    assert warning == bc.ParseWarning("f", 7, "t", "", "")


def test_undefined_references_columns_from_experiment_3() -> None:
    row = {
        "File_Name": "configs/core.cfg",
        "Struct_Type": "ipv4 acl",
        "Ref_Name": "PAYROLL_GUARD",
        "Context": "interface outgoing ip access-list",
        "Lines": {"filename": "configs/core.cfg", "lines": [19]},
    }
    (ref,) = bc.parse_undefined_references(_envelope("undefinedReferences", [row]))
    assert ref.lines == bc.SourceLines("configs/core.cfg", (19,))
    assert ref.ref_name == "PAYROLL_GUARD"


def test_step_details_of_every_kind() -> None:
    trace = {
        "disposition": "NULL_ROUTED",
        "hops": [
            {
                "node": "core",
                "steps": [
                    {"type": "EnterInputInterface", "action": "RECEIVED", "detail": None},
                    {
                        "type": "Routing",
                        "action": "NULL_ROUTED",
                        "detail": {
                            "routes": [
                                {
                                    "protocol": "static",
                                    "network": "10.1.200.0/24",
                                    "nextHop": {"type": "discard"},
                                },
                                {
                                    "protocol": "static",
                                    "network": "0.0.0.0/0",
                                    "nextHopIp": "10.1.255.1",
                                },
                                {"protocol": "static", "network": "1.0.0.0/8"},
                            ]
                        },
                    },
                    {"type": "Other", "action": "X", "detail": {"inputInterface": "Gi0/1"}},
                ],
            }
        ],
    }
    flow = {
        "ingressNode": "acc",
        "srcIp": "1.1.1.1",
        "dstIp": "2.2.2.2",
        "ipProtocol": "ICMP",
        "icmpType": 8,
        "icmpCode": 0,
    }
    rows = [{"Flow": flow, "Traces": [trace], "TraceCount": 1}]
    rule = bc.parse_reachability(
        "R4", _envelope("reachability", []), _envelope("reachability", rows)
    )
    (hop,) = rule.failure[0].traces[0].hops
    assert hop.node == "core"
    assert hop.in_interface is None
    routing = hop.steps[1]
    assert [r.next_hop for r in routing.routes] == ["discard", "ip 10.1.255.1", ""]
    assert hop.steps[2] == bc.Step("Other", "X")
    assert rule.failure[0].flow.icmp_type == ICMP_ECHO
    assert rule.failure[0].flow.ingress_interface is None


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=12,
)

PARSERS = {
    "fileParseStatus": bc.parse_file_status,
    "initIssues": bc.parse_init_issues,
    "parseWarning": bc.parse_parse_warnings,
    "layer3Edges": bc.parse_layer3_edges,
    "undefinedReferences": bc.parse_undefined_references,
    "reachability": lambda answer: bc.parse_reachability("R1", answer, answer),
    "differentialReachability": lambda answer: bc.parse_differential("R1", answer),
}


@given(st.sampled_from(sorted(PARSERS)), JSON)
def test_any_json_answer_parses_or_raises_answer_error(question: str, answer: object) -> None:
    with contextlib.suppress(BatfishAnswerError):
        PARSERS[question](answer)


@given(
    st.sampled_from(sorted(PARSERS)),
    st.lists(
        st.dictionaries(
            st.sampled_from(sorted({c for cols in bc.EXPECTED_COLUMNS.values() for c in cols})),
            JSON,
        ),
        max_size=3,
    ),
)
def test_any_row_values_parse_or_raise_answer_error(
    question: str, rows: list[dict[str, Any]]
) -> None:
    with contextlib.suppress(BatfishAnswerError):
        PARSERS[question](_envelope(question, rows))


@given(
    st.lists(
        st.tuples(
            st.text(min_size=1, max_size=20),
            st.integers(min_value=1, max_value=10_000),
            st.text(max_size=40),
            st.text(max_size=20),
        ),
        max_size=5,
    )
)
def test_parse_warning_round_trip(items: list[tuple[str, int, str, str]]) -> None:
    rows = [
        {"Filename": f, "Line": n, "Text": t, "Parser_Context": "[ctx]", "Comment": c}
        for f, n, t, c in items
    ]
    parsed = bc.parse_parse_warnings(_envelope("parseWarning", rows))
    assert [(w.file, w.line, w.text, w.comment) for w in parsed] == items


# ------------------------------------------------------------------ packets


def test_rule_packets_equal_experiment_4_flows() -> None:
    specs = bc.rule_packets(load_rules(T1 / "rules.yaml"), load_inventory(T1 / "inventory.json"))
    assert [(s.name, s.start, s.src_ips, s.dst_ips, s.applications) for s in specs] == [
        (f.rule, f.start, f.src_ips, f.dst_ips, f.applications) for f in T1_FLOWS
    ]


def test_rule_packets_reject_unknown_source_zone() -> None:
    rules = load_rules(T1 / "rules.yaml")
    inventory = load_inventory(T1 / "inventory.json")
    reduced = inventory.model_copy(
        update={"zones": tuple(z for z in inventory.zones if z.name != "guest")}
    )
    with pytest.raises(BatfishInputError, match="source zone guest"):
        bc.rule_packets(rules, reduced)


def test_zone_packets_one_per_zone() -> None:
    inventory = load_inventory(T1 / "inventory.json")
    specs = bc.zone_packets(inventory)
    assert [s.name for s in specs] == [z.name for z in inventory.zones]
    guest = specs[0]
    assert guest.start == "@enter(edge[GigabitEthernet0/1])"
    assert guest.src_ips == "10.1.10.0/24"
    assert guest.dst_ips.split(",") == [str(z.cidr) for z in inventory.zones]
    assert guest.applications == ()


# ------------------------------------------------------------------ snapshot folders


def test_check_snapshot_dir_accepts_demo_folder() -> None:
    assert bc.check_snapshot_dir(CASES / "case1" / "new") == (CASES / "case1" / "new").resolve()


def test_check_snapshot_dir_refusals(tmp_path: Path) -> None:
    with pytest.raises(BatfishInputError, match="not a directory"):
        bc.check_snapshot_dir(tmp_path / "missing")
    with pytest.raises(BatfishInputError, match="no configs"):
        bc.check_snapshot_dir(tmp_path)
    configs = tmp_path / "configs"
    configs.mkdir()
    with pytest.raises(BatfishInputError, match="no config files"):
        bc.check_snapshot_dir(tmp_path)
    (configs / "r1.cfg").write_text("hostname r1\n", encoding="utf-8")
    (configs / "notes.exe").write_text("x", encoding="utf-8")
    with pytest.raises(BatfishInputError, match=r"only \.cfg and \.txt"):
        bc.check_snapshot_dir(tmp_path)
    (configs / "notes.exe").unlink()
    (configs / "sub").mkdir()
    with pytest.raises(BatfishInputError, match="not a regular file"):
        bc.check_snapshot_dir(tmp_path)


def test_check_snapshot_dir_refuses_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Creating real symlinks needs extra rights on Windows, so the link is simulated.
    (tmp_path / "configs").mkdir()
    config = tmp_path / "configs" / "r1.cfg"
    config.write_text("hostname r1\n", encoding="utf-8")
    real_is_symlink = Path.is_symlink
    for linked in (tmp_path, tmp_path / "configs", config):
        monkeypatch.setattr(
            Path, "is_symlink", lambda self, linked=linked: self == linked or real_is_symlink(self)
        )
        with pytest.raises(BatfishInputError):
            bc.check_snapshot_dir(tmp_path)
    monkeypatch.setattr(Path, "is_symlink", real_is_symlink)
    assert bc.check_snapshot_dir(tmp_path) == tmp_path.resolve()


# ------------------------------------------------------------------ evidence loading errors


def _copy_evidence(tmp_path: Path, case: str = "case5") -> Path:
    import shutil  # noqa: PLC0415

    target = tmp_path / case
    shutil.copytree(EVIDENCE / case, target)
    return target


def test_load_evidence_errors(tmp_path: Path) -> None:
    with pytest.raises(BatfishInputError, match=r"no old/reachability"):
        bc.load_evidence_facts(tmp_path)
    folder = _copy_evidence(tmp_path)
    (folder / "new" / "parseWarning.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(BatfishAnswerError, match="not JSON"):
        bc.load_evidence_facts(folder)
    (folder / "new" / "parseWarning.json").unlink()
    with pytest.raises(BatfishInputError, match="is missing"):
        bc.load_evidence_facts(folder)


def test_load_evidence_refuses_huge_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _copy_evidence(tmp_path)
    monkeypatch.setattr(bc, "MAX_EVIDENCE_BYTES", 10)
    with pytest.raises(BatfishInputError, match="larger than"):
        bc.load_evidence_facts(folder)


def test_load_evidence_ignores_incomplete_rules(tmp_path: Path) -> None:
    folder = _copy_evidence(tmp_path)
    (folder / "old" / "reachability" / "R6-FAILURE.json").unlink()
    (folder / "old" / "reachability" / "README.txt").write_text("x", encoding="utf-8")
    facts = bc.load_evidence_facts(folder)
    assert [r.rule for r in facts.old.reachability] == ["R1", "R2", "R3", "R4", "R5"]


# ------------------------------------------------------------------ orchestration (functional)


class EvidenceBackend:
    """A canned backend that serves the saved raw answers of one demo case."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.loaded: list[tuple[Path, str]] = []
        self.asked: list[tuple[str, ...]] = []

    def load_snapshot(self, folder: Path, name: str) -> None:
        self.loaded.append((folder, name))

    def table(self, question: str, snapshot: str) -> object:
        self.asked.append(("table", question, snapshot))
        return _load(self.folder / snapshot / f"{question}.json")

    def reachability(self, snapshot: str, packets: bc.PacketSpec, action: str) -> object:
        self.asked.append(("reachability", snapshot, packets.name, action))
        return _load(self.folder / snapshot / "reachability" / f"{packets.name}-{action}.json")

    def differential(self, snapshot: str, reference: str, packets: bc.PacketSpec) -> object:
        self.asked.append(("differential", snapshot, reference, packets.name))
        if packets.name.startswith("R"):
            return _load(self.folder / "differentialReachability" / f"{packets.name}.json")
        return _envelope("differentialReachability", [])

    def versions(self) -> bc.BatfishVersions:
        versions = _load(self.folder / "manifest.json")["versions"]
        return bc.BatfishVersions(
            versions["batfish"], versions["batfish_api"], versions["pybatfish"]
        )


@pytest.mark.parametrize("case", CASE_NAMES)
def test_collect_case_facts_equals_saved_evidence(case: str) -> None:
    old_packets, new_packets = _packets(case)
    backend = EvidenceBackend(EVIDENCE / case)
    folder = CASES / case
    collected = bc.collect_case_facts(
        backend, bc.CaseInput(folder / "old", folder / "new", old_packets, new_packets)
    )
    assert collected == bc.load_evidence_facts(EVIDENCE / case)
    assert [name for _, name in backend.loaded] == ["old", "new"]
    assert backend.loaded[0][0] == (folder / "old").resolve()
    assert sum(1 for item in backend.asked if item[0] == "reachability") == (
        RULES * QUESTIONS_PER_RULE
    )
    assert sum(1 for item in backend.asked if item[0] == "differential") == RULES


def test_collect_case_facts_with_impact() -> None:
    old_packets, new_packets = _packets("case5")
    zones = bc.zone_packets(load_inventory(CASES / "case5" / "inventory_new.json"))
    folder = CASES / "case5"
    facts = bc.collect_case_facts(
        EvidenceBackend(EVIDENCE / "case5"),
        bc.CaseInput(folder / "old", folder / "new", old_packets, new_packets, zones),
    )
    assert facts.impact is not None
    assert [d.name for d in facts.impact] == [z.name for z in zones]
    assert all(d.changed_flows == 0 for d in facts.impact)


def test_collect_case_facts_refuses_mismatched_packets() -> None:
    old_packets, new_packets = _packets("case5")
    folder = CASES / "case5"
    backend = EvidenceBackend(EVIDENCE / "case5")
    with pytest.raises(BatfishInputError, match="same rules"):
        bc.collect_case_facts(
            backend, bc.CaseInput(folder / "old", folder / "new", old_packets, new_packets[:-1])
        )
    assert backend.loaded == []


def test_collect_case_facts_checks_folders_before_loading(tmp_path: Path) -> None:
    old_packets, new_packets = _packets("case5")
    backend = EvidenceBackend(EVIDENCE / "case5")
    with pytest.raises(BatfishInputError):
        bc.collect_case_facts(
            backend, bc.CaseInput(CASES / "case5" / "old", tmp_path, old_packets, new_packets)
        )
    assert backend.loaded == []


# ------------------------------------------------------------------ network names


def test_unique_network_name() -> None:
    first = bc.unique_network_name("changetwin-run")
    second = bc.unique_network_name("changetwin-run")
    assert first != second
    assert first.startswith("changetwin-run-")
    assert len(first) == len("changetwin-run-") + 12


@pytest.mark.parametrize("prefix", ["", "-x", "a b", "x" * 49, "a/b", "../x"])
def test_unique_network_name_refuses_bad_prefix(prefix: str) -> None:
    with pytest.raises(BatfishInputError):
        bc.unique_network_name(prefix)


class FakeNetworks:
    """Records set_network/delete_network calls."""

    def __init__(self, fail_delete: bool = False) -> None:
        self.events: list[tuple[str, str]] = []
        self.fail_delete = fail_delete

    def set_network(self, name: str) -> None:
        self.events.append(("set", name))

    def delete_network(self, name: str) -> None:
        self.events.append(("delete", name))
        if self.fail_delete:
            raise ConnectionError("service gone")


def test_temporary_network_deletes_on_success_and_failure() -> None:
    session = FakeNetworks()
    with bc.temporary_network(session, "changetwin-t") as name:
        assert session.events == [("set", name)]
    assert session.events[-1] == ("delete", name)
    with pytest.raises(RuntimeError), bc.temporary_network(session, "changetwin-t") as second:
        raise RuntimeError("boom")
    assert session.events[-1] == ("delete", second)


def test_temporary_network_logs_failed_delete(caplog: pytest.LogCaptureFixture) -> None:
    session = FakeNetworks(fail_delete=True)
    with caplog.at_level(logging.WARNING), bc.temporary_network(session, "changetwin-t") as name:
        pass
    assert f"could not delete Batfish network {name}" in caplog.text


# ------------------------------------------------------------------ the pybatfish edge, faked


class FakeConstraints:
    """Stands in for pybatfish's HeaderConstraints and PathConstraints."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs


class FakeBatfishError(Exception):
    """Stands in for pybatfish.exception.BatfishException."""


class FakeQuestion:
    def __init__(self, session: FakeSession, name: str, kwargs: Mapping[str, Any]) -> None:
        self.session = session
        self.name = name
        self.kwargs = kwargs

    def answer(self, snapshot: str, reference_snapshot: str | None = None) -> object:
        return self.session.answer(self.name, self.kwargs, snapshot, reference_snapshot)


class FakeQ:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    def __getattr__(self, name: str) -> Any:
        def build(**kwargs: Any) -> FakeQuestion:
            return FakeQuestion(self.session, name, kwargs)

        return build


class FakeSession(FakeNetworks):
    """A fake pybatfish Session serving one demo case's saved answers."""

    def __init__(self, folder: Path, starts: Mapping[tuple[str, str], str]) -> None:
        super().__init__()
        self.folder = folder
        self.starts = starts
        self.q = FakeQ(self)
        self.uploads: list[tuple[str, str]] = []
        self.fail_on: str | None = None

    def init_snapshot(self, upload: str, name: str, overwrite: bool) -> None:
        assert overwrite
        self.uploads.append((upload, name))

    def get_component_versions(self) -> dict[str, str]:
        return {"Batfish": "2026.12.08.3965", "api_version": "0.0.0"}

    def answer(
        self, name: str, kwargs: Mapping[str, Any], snapshot: str, reference: str | None
    ) -> object:
        if name == self.fail_on:
            raise FakeBatfishError(f"{name} failed")
        if name in bc.TABLE_QUESTIONS:
            return _load(self.folder / snapshot / f"{name}.json")
        start = kwargs["pathConstraints"].kwargs["startLocation"]
        dst = kwargs["headers"].kwargs["dstIps"]
        rule = self.starts[start, dst]
        if name == "reachability":
            action = kwargs["actions"]
            return _load(self.folder / snapshot / "reachability" / f"{rule}-{action}.json")
        assert (snapshot, reference) == ("new", "old")
        return _load(self.folder / "differentialReachability" / f"{rule}.json")


@pytest.fixture
def fake_pybatfish(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Put fake pybatfish modules in sys.modules (the dev group has no pybatfish)."""
    root = types.ModuleType("pybatfish")
    root.__version__ = "2026.09.17.3748"  # type: ignore[attr-defined]
    flow = types.ModuleType("pybatfish.datamodel.flow")
    flow.HeaderConstraints = FakeConstraints  # type: ignore[attr-defined]
    flow.PathConstraints = FakeConstraints  # type: ignore[attr-defined]
    exception = types.ModuleType("pybatfish.exception")
    exception.BatfishException = FakeBatfishError  # type: ignore[attr-defined]
    session_module = types.ModuleType("pybatfish.client.session")
    session_module.Session = lambda host, port: ("session", host, port)  # type: ignore[attr-defined]
    for name, module in {
        "pybatfish": root,
        "pybatfish.datamodel": types.ModuleType("pybatfish.datamodel"),
        "pybatfish.datamodel.flow": flow,
        "pybatfish.exception": exception,
        "pybatfish.client": types.ModuleType("pybatfish.client"),
        "pybatfish.client.session": session_module,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    yield


def _fake_session(case: str) -> tuple[FakeSession, bc.CaseInput]:
    old_packets, new_packets = _packets(case)
    starts = {(p.start, p.dst_ips): p.name for p in (*old_packets, *new_packets)}
    folder = CASES / case
    return (
        FakeSession(EVIDENCE / case, starts),
        bc.CaseInput(folder / "old", folder / "new", old_packets, new_packets),
    )


@pytest.mark.usefixtures("fake_pybatfish")
def test_client_collects_through_the_edge_and_deletes_network() -> None:
    session, case = _fake_session("case3")
    client = bc.BatfishClient(
        network_prefix="changetwin-unit", session_factory=lambda h, p: session
    )
    facts = client.collect(case)
    assert facts == bc.load_evidence_facts(EVIDENCE / "case3")
    (set_event, delete_event) = session.events
    assert set_event[0] == "set"
    assert delete_event == ("delete", set_event[1])
    assert [name for _, name in session.uploads] == ["old", "new"]


@pytest.mark.usefixtures("fake_pybatfish")
def test_client_wraps_service_failure_and_still_deletes_network() -> None:
    session, case = _fake_session("case1")
    session.fail_on = "layer3Edges"
    client = bc.BatfishClient(
        network_prefix="changetwin-unit", session_factory=lambda h, p: session
    )
    with pytest.raises(BatfishServiceError, match="docker compose up -d") as info:
        client.collect(case)
    assert isinstance(info.value.__cause__, FakeBatfishError)
    assert [kind for kind, _ in session.events] == ["set", "delete"]


@pytest.mark.usefixtures("fake_pybatfish")
def test_client_wraps_connection_error() -> None:
    def refuse(host: str, port: int) -> Any:
        raise ConnectionRefusedError(f"{host}:{port}")

    with pytest.raises(BatfishServiceError):
        bc.BatfishClient(port=9, session_factory=refuse).collect(_fake_session("case1")[1])


@pytest.mark.usefixtures("fake_pybatfish")
def test_client_refuses_bad_prefix_before_connecting() -> None:
    calls: list[object] = []
    client = bc.BatfishClient(network_prefix="bad prefix", session_factory=lambda h, p: calls)
    with pytest.raises(BatfishInputError):
        client.collect(_fake_session("case1")[1])
    assert calls == []


@pytest.mark.usefixtures("fake_pybatfish")
def test_answer_errors_are_not_reported_as_service_errors() -> None:
    session, case = _fake_session("case1")
    original = session.answer

    def broken(name: str, kwargs: Mapping[str, Any], snapshot: str, ref: str | None) -> object:
        if name == "initIssues":
            return {"status": "FAILURE"}
        return original(name, kwargs, snapshot, ref)

    session.answer = broken  # type: ignore[method-assign]
    client = bc.BatfishClient(
        network_prefix="changetwin-unit", session_factory=lambda h, p: session
    )
    with pytest.raises(BatfishAnswerError):
        client.collect(case)
    assert [kind for kind, _ in session.events] == ["set", "delete"]


@pytest.mark.usefixtures("fake_pybatfish")
def test_backend_refuses_unknown_table_question() -> None:
    with pytest.raises(ValueError, match="not a table question"):
        bc.PybatfishBackend(object()).table("traceroute", "new")


class FilterSession:
    """A fake session that records the ``testFilters`` call and returns a fixed answer."""

    def __init__(self, answer: object) -> None:
        self.q = self
        self.answer_value = answer
        self.calls: list[tuple[Mapping[str, Any], str]] = []

    def testFilters(self, **kwargs: Any) -> FilterSession:  # noqa: N802 - pybatfish's name
        self.kwargs = kwargs
        return self

    def answer(self, snapshot: str) -> object:
        self.calls.append((self.kwargs, snapshot))
        return self.answer_value


@pytest.mark.usefixtures("fake_pybatfish")
@pytest.mark.parametrize("start", ["@enter(edge[GigabitEthernet0/1])", None])
def test_backend_asks_test_filters_with_experiment_8_arguments(start: str | None) -> None:
    session = FilterSession(EXP8_PERMIT_ANSWER)
    flow = bc.Flow(
        "edge", "GigabitEthernet0/1", "10.1.10.0", "10.1.200.10", "TCP", 49152, 443, None, None
    )
    raw = bc.PybatfishBackend(session).test_filters("new", "edge", "GUEST_IN", flow, start)
    assert bc.parse_test_filters(raw) == bc.FilterMatch(
        "PERMIT", EXP8_PERMIT_LINE, "configs/edge.cfg"
    )
    kwargs, snapshot = session.calls[0]
    assert snapshot == "new"
    assert (kwargs["nodes"], kwargs["filters"], kwargs.get("startLocation")) == (
        "edge",
        "GUEST_IN",
        start,
    )
    assert kwargs["headers"].kwargs == {
        "srcIps": "10.1.10.0",
        "dstIps": "10.1.200.10",
        "ipProtocols": ["TCP"],
        "srcPorts": "49152",
        "dstPorts": "443",
    }
    icmp = bc.Flow("edge", None, "10.1.10.0", "10.1.200.10", "ICMP", None, None, 8, 0)
    bc.PybatfishBackend(session).test_filters("old", "edge", "GUEST_IN", icmp, None)
    assert session.calls[1][0]["headers"].kwargs["dstPorts"] is None


# ------------------------------------------------------------------ filterLineReachability (exp 10)

# The three rows experiment 10 printed for the shadowing_line fixture (docs/batfish_notes.md).
EXP10_SHADOWING_ROWS: list[dict[str, Any]] = [
    {
        "Sources": ["edge: GUEST_IN"],
        "Unreachable_Line_Action": action,
        "Unreachable_Line": line,
        "Blocking_Lines": ["5 deny ip 10.1.10.0 0.0.0.255 any"],
        "Different_Action": different,
        "Reason": "BLOCKING_LINES",
        "Additional_Info": None,
    }
    for action, line, different in (
        ("DENY", "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255", False),
        ("PERMIT", "20 permit tcp 10.1.10.0 0.0.0.255 any eq www", True),
        ("PERMIT", "30 permit tcp 10.1.10.0 0.0.0.255 any eq 443", True),
    )
]
EXP10_SHADOWING_ANSWER = _envelope("filterLineReachability", EXP10_SHADOWING_ROWS)


def test_filter_line_reachability_columns_are_experiment_10s() -> None:
    assert bc.EXPECTED_COLUMNS["filterLineReachability"] == frozenset(
        {
            "Sources",
            "Unreachable_Line",
            "Unreachable_Line_Action",
            "Blocking_Lines",
            "Different_Action",
            "Reason",
            "Additional_Info",
        }
    )


def test_parse_filter_line_reachability_keeps_the_rows_in_order() -> None:
    rows = bc.parse_filter_line_reachability(EXP10_SHADOWING_ANSWER)
    assert [row["Unreachable_Line"] for row in rows] == [
        row["Unreachable_Line"] for row in EXP10_SHADOWING_ROWS
    ]
    assert bc.parse_filter_line_reachability(_envelope("filterLineReachability", [])) == ()


def test_parse_filter_line_reachability_refuses_a_renamed_column() -> None:
    renamed = copy.deepcopy(EXP10_SHADOWING_ANSWER)
    columns = renamed["answerElements"][0]["metadata"]["columnMetadata"]
    for column in columns:
        if column["name"] == "Blocking_Lines":
            column["name"] = "Blocking_Line"
    with pytest.raises(BatfishAnswerError, match="filterLineReachability"):
        bc.parse_filter_line_reachability(renamed)
    with pytest.raises(BatfishAnswerError):
        bc.parse_filter_line_reachability(_envelope("filterLineReachability", [], "FAILURE"))


class LinesSession:
    """A fake session that records the ``filterLineReachability`` call."""

    def __init__(self, answer: object) -> None:
        self.q = self
        self.answer_value = answer
        self.calls: list[tuple[Mapping[str, Any], str]] = []

    def filterLineReachability(self, **kwargs: Any) -> LinesSession:  # noqa: N802 - pybatfish's
        self.kwargs = kwargs
        return self

    def answer(self, snapshot: str) -> object:
        self.calls.append((self.kwargs, snapshot))
        return self.answer_value


def test_backend_asks_filter_line_reachability_with_experiment_10_arguments() -> None:
    session = LinesSession(EXP10_SHADOWING_ANSWER)
    raw = bc.PybatfishBackend(session).filter_line_reachability("new", "edge")
    assert raw == EXP10_SHADOWING_ANSWER
    assert session.calls == [({"nodes": "edge"}, "new")]


class _DownError(Exception):
    """Stands in for a service failure type."""


class _LiveBackend:
    def __init__(self, error: Exception | None) -> None:
        self.error = error

    def test_filters(self, *args: object) -> object:
        if self.error:
            raise self.error
        return EXP8_PERMIT_ANSWER

    def filter_line_reachability(self, snapshot: str, node: str) -> object:
        if self.error:
            raise self.error
        return EXP10_SHADOWING_ANSWER


def _live(error: Exception | None = None) -> bc.LiveCase:
    facts = bc.load_evidence_facts(EVIDENCE / "case5")
    return bc.LiveCase(facts, _LiveBackend(error), (_DownError,))  # type: ignore[arg-type]


FLOW = bc.Flow(
    "edge", "GigabitEthernet0/1", "10.1.10.0", "10.1.200.10", "TCP", 49152, 443, None, None
)


def test_live_case_parses_the_follow_up_answers() -> None:
    live = _live()
    assert live.test_filters("new", "edge", "GUEST_IN", FLOW, None) == bc.FilterMatch(
        "PERMIT", EXP8_PERMIT_LINE, "configs/edge.cfg"
    )
    assert len(live.filter_lines("new", "edge")) == len(EXP10_SHADOWING_ROWS)


def test_live_case_wraps_service_failures(caplog: pytest.LogCaptureFixture) -> None:
    live = _live(_DownError("connection reset"))
    with pytest.raises(BatfishServiceError, match="testFilters"):
        live.test_filters("new", "edge", "GUEST_IN", FLOW, None)
    with pytest.raises(BatfishServiceError, match="filterLineReachability"):
        live.filter_lines("new", "edge")
    assert "connection reset" in caplog.text


def test_live_case_lets_other_errors_through() -> None:
    with pytest.raises(KeyError):
        _live(KeyError("bug")).filter_lines("new", "edge")


@pytest.mark.usefixtures("fake_pybatfish")
def test_open_case_keeps_the_network_until_the_block_ends() -> None:
    session, case = _fake_session("case5")
    client = bc.BatfishClient(
        network_prefix="changetwin-unit", session_factory=lambda h, p: session
    )
    with client.open_case(case) as live:
        assert live.facts == bc.load_evidence_facts(EVIDENCE / "case5")
        assert [kind for kind, _ in session.events] == ["set"]
    assert [kind for kind, _ in session.events] == ["set", "delete"]


@pytest.mark.usefixtures("fake_pybatfish")
def test_open_case_does_not_rename_the_callers_errors() -> None:
    session, case = _fake_session("case5")
    client = bc.BatfishClient(
        network_prefix="changetwin-unit", session_factory=lambda h, p: session
    )
    with pytest.raises(OSError, match="the caller's own"), client.open_case(case):
        raise OSError("the caller's own")
    assert [kind for kind, _ in session.events] == ["set", "delete"]


@pytest.mark.usefixtures("fake_pybatfish")
def test_default_session_factory_opens_a_pybatfish_session() -> None:
    assert bc.BatfishClient().session_factory("127.0.0.1", 9996) == (
        "session",
        "127.0.0.1",
        9996,
    )


def test_errors_are_batfish_errors() -> None:
    for error in (BatfishAnswerError, BatfishInputError, BatfishServiceError):
        assert issubclass(error, BatfishError)


# ------------------------------------------------------------------ architecture

EDGE_FUNCTIONS = frozenset(
    {
        "PybatfishBackend._constraints",
        "PybatfishBackend.test_filters",
        "PybatfishBackend.versions",
        "_open_session",
        "_service_errors",
    }
)
"""The only functions of ``batfish_client.py`` that may import pybatfish."""

ALLOWED_PACKAGES = frozenset({"changetwin.errors", "changetwin.schema", "pybatfish"})


def _imports_with_owner(tree: ast.Module) -> Iterator[tuple[str, str, int]]:
    """Yield ``(module, owning function as Class.method or function, line)`` for every import.

    A function nested in another function counts as its outer function; module level is ``""``.
    """

    def visit(node: ast.AST, cls: str, func: str) -> Iterator[tuple[str, str, int]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from visit(child, child.name, func)
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = func or (f"{cls}.{child.name}" if cls else child.name)
                yield from visit(child, cls, name)
            elif isinstance(child, ast.Import):
                for alias in child.names:
                    yield alias.name, func, child.lineno
            elif isinstance(child, ast.ImportFrom) and child.module and child.level == 0:
                yield child.module, func, child.lineno
            else:
                if (
                    isinstance(child, ast.Call)
                    and ast.unparse(child.func) in {"importlib.import_module", "import_module"}
                    and child.args
                    and isinstance(child.args[0], ast.Constant)
                ):
                    yield str(child.args[0].value), func, child.lineno
                yield from visit(child, cls, func)

    yield from visit(tree, "", "")


def test_import_walker_names_owners() -> None:
    source = (
        "import json\n"
        "class A:\n    def m(self):\n        import pybatfish\n"
        "def f():\n    def g():\n        from pybatfish.x import y\n"
        "def h():\n    m = importlib.import_module('pybatfish.z')\n"
    )
    found = [(m, o) for m, o, _ in _imports_with_owner(ast.parse(source))]
    assert found == [
        ("json", ""),
        ("pybatfish", "A.m"),
        ("pybatfish.x", "f"),
        ("pybatfish.z", "h"),
    ]


def test_pybatfish_is_imported_only_inside_the_edge() -> None:
    tree = ast.parse(CLIENT_FILE.read_text(encoding="utf-8"))
    found = [
        (owner, line)
        for module, owner, line in _imports_with_owner(tree)
        if module.split(".")[0] == "pybatfish"
    ]
    assert found, "the edge must import pybatfish somewhere"
    assert {owner for owner, _ in found} <= EDGE_FUNCTIONS, found


def test_client_imports_only_stdlib_errors_schema_and_pybatfish() -> None:
    tree = ast.parse(CLIENT_FILE.read_text(encoding="utf-8"))
    for module, _, line in _imports_with_owner(tree):
        top = module.split(".")[0]
        if top in sys.stdlib_module_names or module == "__future__":
            continue
        assert module in ALLOWED_PACKAGES or top == "pybatfish", f"line {line}: {module}"
        assert top not in {"api", "web", "ml", "tools"}


def test_module_import_does_not_load_pybatfish() -> None:
    code = (
        "import sys; import changetwin.batfish_client; "
        "assert not any(m.split('.')[0] == 'pybatfish' for m in sys.modules)"
    )
    import subprocess  # noqa: PLC0415

    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT)  # noqa: S603
