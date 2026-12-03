"""Unit tests for the pure parts of ``tools/experiments/``. They need no Batfish.

They also prove that every committed fixture under ``tests/integration/fixtures/experiments/``
is exactly "T1 plus the declared edits", so a fixture cannot drift from its description.
"""

from __future__ import annotations

import argparse
import re
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tools.experiments import (
    exp1_candidates,
    exp2_line_numbers,
    exp3_undefined_refs,
    exp4_reachability,
    exp6_differential,
    exp7_filters,
)
from tools.experiments.common import (
    DEFAULT_NETWORK_PREFIX,
    FIXTURES_DIR,
    Edit,
    ExperimentError,
    FixtureSpec,
    FlowResult,
    TraceSummary,
    all_fixture_specs,
    dispositions,
    line_number_of,
    read_t1_configs,
    render_fixture,
    run_main,
    summarise_trace,
    write_fixture,
)

EXIT_BAD_PREFIX = 2
EXIT_SERVICE_ERROR = 3

BASE = {"r1.cfg": "hostname r1\n!\ninterface Gi0/0\n ip address 192.0.2.1 255.255.255.0\n!\nend\n"}


# ------------------------------------------------------------------ fixture builder


def test_insert_before_after_and_replace() -> None:
    spec = FixtureSpec(
        "x",
        "test",
        (
            Edit("r1.cfg", "insert_before", "interface Gi0/0", ("ip routing",)),
            Edit("r1.cfg", "insert_after", "interface Gi0/0", (" description lab",)),
            Edit("r1.cfg", "replace", "end", ("!", "end")),
        ),
    )
    text = render_fixture(spec, BASE)["r1.cfg"]
    assert text.splitlines() == [
        "hostname r1",
        "!",
        "ip routing",
        "interface Gi0/0",
        " description lab",
        " ip address 192.0.2.1 255.255.255.0",
        "!",
        "!",
        "end",
    ]


def test_drop_file() -> None:
    base = {**BASE, "r2.cfg": "hostname r2\nend\n"}
    files = render_fixture(FixtureSpec("x", "t", (Edit("r2.cfg", "drop_file"),)), base)
    assert sorted(files) == ["r1.cfg"]


def test_hostname_keeps_only_the_renamed_file() -> None:
    base = {**BASE, "r2.cfg": "hostname r2\nend\n"}
    files = render_fixture(FixtureSpec("x", "t", hostname="h01", source_file="r1.cfg"), base)
    assert list(files) == ["h01.cfg"]
    assert files["h01.cfg"].splitlines()[0] == "hostname h01"


@pytest.mark.parametrize("anchor", ["missing line", "!"])
def test_anchor_must_occur_exactly_once(anchor: str) -> None:
    spec = FixtureSpec("x", "t", (Edit("r1.cfg", "insert_after", anchor, ("x",)),))
    with pytest.raises(ExperimentError, match="expected 1"):
        render_fixture(spec, BASE)


def test_edit_on_missing_file_is_rejected() -> None:
    with pytest.raises(ExperimentError, match="missing file"):
        render_fixture(FixtureSpec("x", "t", (Edit("nope.cfg", "drop_file"),)), BASE)


def test_hostname_source_must_exist() -> None:
    spec = FixtureSpec("x", "t", hostname="h", source_file="nope.cfg")
    with pytest.raises(ExperimentError, match="source file"):
        render_fixture(spec, BASE)


def test_write_fixture_removes_stale_files(tmp_path: Path) -> None:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "old.cfg").write_text("x\n", encoding="utf-8")
    write_fixture({"r1.cfg": "hostname r1\n"}, tmp_path)
    assert sorted(p.name for p in (tmp_path / "configs").iterdir()) == ["r1.cfg"]
    assert (tmp_path / "configs" / "r1.cfg").read_bytes() == b"hostname r1\n"


def _committed(folder: str) -> dict[str, str]:
    configs = FIXTURES_DIR / folder / "configs"
    return {p.name: p.read_bytes().decode("utf-8") for p in sorted(configs.glob("*.cfg"))}


def test_committed_fixtures_equal_t1_plus_declared_edits() -> None:
    base = read_t1_configs()
    expected: dict[str, dict[str, str]] = {}
    for spec in all_fixture_specs():
        expected.setdefault(spec.name.split("/")[0], {}).update(render_fixture(spec, base))
    assert sorted(expected) == sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_dir())
    for folder, files in expected.items():
        assert _committed(folder) == files, (
            f"fixture {folder} drifted; rewrite with --write-fixtures"
        )


def test_fixtures_have_no_secret_lines() -> None:
    for path in FIXTURES_DIR.rglob("*.cfg"):
        text = path.read_text(encoding="utf-8").lower()
        for word in ("password", "secret", "community"):
            assert word not in text, f"{path}: contains {word!r}"


# ------------------------------------------------------------------ small pure helpers


def test_line_number_of_is_one_based_and_ignores_indentation() -> None:
    second = 2
    assert line_number_of("a\n b\nc\n", "b") == second
    assert line_number_of("x\nx\n", "x", occurrence=second) == second
    with pytest.raises(ExperimentError):
        line_number_of("a\n", "z")


@given(st.lists(st.text(alphabet="abc ", min_size=1, max_size=5), min_size=1, max_size=20))
def test_crlf_keeps_line_numbers(lines: list[str]) -> None:
    lf = "\n".join(lines) + "\n"
    crlf = exp2_line_numbers.to_crlf(lf)
    assert crlf.splitlines() == lf.splitlines()
    assert crlf.count("\r\n") == len(lf.splitlines())


@dataclass
class _Node:
    hostname: str


@dataclass
class _Hop:
    node: object


@dataclass
class _Trace:
    disposition: str
    hops: list[_Hop]


def test_summarise_trace_reads_hostname_or_text() -> None:
    trace = _Trace("DENIED_IN", [_Hop(_Node("edge")), _Hop("core")])
    summary = summarise_trace(trace)
    assert summary == TraceSummary("DENIED_IN", ("edge", "core"))
    assert summary.hops == len(trace.hops)


def _result(*dispositions_: str) -> FlowResult:
    return FlowResult(
        "f", len(dispositions_), tuple(TraceSummary(d, ("a",)) for d in dispositions_)
    )


def test_dispositions_are_sorted_and_unique() -> None:
    results = [_result("EXITS_NETWORK", "ACCEPTED"), _result("ACCEPTED")]
    assert dispositions(results) == ("ACCEPTED", "EXITS_NETWORK")
    assert dispositions([]) == ()


# ------------------------------------------------------------------ experiment 1


@pytest.mark.parametrize(
    ("status", "lines", "probe", "expected"),
    [
        ("PARTIALLY_UNRECOGNIZED", [37], 37, "UNRECOGNIZED"),
        ("PASSED", [37], 37, "WARNING_ONLY"),
        ("PARTIALLY_UNRECOGNIZED", [23], 22, "WARNING_ELSEWHERE"),
        ("PASSED", [], 22, "NOT_FLAGGED"),
    ],
)
def test_classify(status: str, lines: list[int], probe: int, expected: str) -> None:
    assert exp1_candidates.classify(status, lines, probe) == expected


def test_candidate_ids_are_unique_and_every_candidate_cites_cisco() -> None:
    ids = [c.cid for c in exp1_candidates.CANDIDATES]
    assert len(ids) == len(set(ids))
    uncited = {
        c.cid for c in exp1_candidates.CANDIDATES if c.purpose != "control" and c.reference is None
    }
    # Flagged by Batfish, but the Cisco page could not be confirmed: never counted as candidates.
    assert uncited == {"o08", "o09"}
    for c in exp1_candidates.CANDIDATES:
        if c.reference is not None:
            assert c.reference.url.startswith("https://www.cisco.com/c/en/us/td/docs/")


def test_probe_lines_match_the_placement() -> None:
    lines = exp1_candidates.probe_lines(read_t1_configs())
    expected = {
        "a01": 37,  # top of GUEST_IN, above "10 deny"
        "i01": 22,  # right after "ip access-group GUEST_IN in"
        "g01": 65,  # just before "end"
        "o07": 67,  # inside the added router ospf block
    }
    assert {cid: lines[cid] for cid in expected} == expected


def test_summarise_skips_controls() -> None:
    by_id = {c.cid: c for c in exp1_candidates.CANDIDATES}
    outcomes = [
        exp1_candidates.Outcome(by_id["a01"], 37, "PARTIALLY_UNRECOGNIZED", (), "UNRECOGNIZED", ""),
        exp1_candidates.Outcome(by_id["c01"], 37, "PASSED", (), "NOT_FLAGGED", ""),
    ]
    assert exp1_candidates.summarise(outcomes) == {"UNRECOGNIZED": ["a01"]}


# ------------------------------------------------------------------ experiment 2


def test_check_warning_lines_reads_line_as_one_based() -> None:
    text = "hostname r1\nfoo bar\n baz qux\n"
    checks = exp2_line_numbers.check_warning_lines(
        text,
        [
            {"Line": 2, "Text": "foo bar"},
            {"Line": 3, "Text": "qux"},
            {"Line": 1, "Text": "foo bar"},
            {"Line": 9, "Text": "x"},
        ],
    )
    assert [c.matches for c in checks] == [True, True, False, False]
    assert checks[3].file_text == ""


def test_probe_offsets() -> None:
    text = exp2_line_numbers.render_fixture_text()
    start = {p: line_number_of(text, p) for p in exp2_line_numbers.PROBES}
    warned = [start[exp2_line_numbers.GLOBAL_PROBE], start[exp2_line_numbers.NEXT_LINE_PROBE] + 1]
    offsets = exp2_line_numbers.probe_offsets(text, warned)
    assert offsets[exp2_line_numbers.GLOBAL_PROBE] == 0
    assert offsets[exp2_line_numbers.NEXT_LINE_PROBE] == 1
    assert offsets[exp2_line_numbers.LAST_PROBE] is None


# ------------------------------------------------------------------ experiment 3


@dataclass
class _FileLines:
    filename: str
    lines: list[int]


def test_parse_undefined_references_accepts_object_and_dict_lines() -> None:
    rows: list[dict[str, object]] = [
        {
            "File_Name": "configs/core.cfg",
            "Struct_Type": "ipv4 acl",
            "Ref_Name": "PAYROLL_GUARD",
            "Context": "interface outgoing ip access-list",
            "Lines": _FileLines("configs/core.cfg", [19]),
        },
        {"File_Name": "configs/a.cfg", "Ref_Name": "X", "Lines": {"lines": [3, 1]}},
        {"File_Name": "configs/a.cfg", "Ref_Name": "Y", "Lines": "unexpected"},
    ]
    refs = exp3_undefined_refs.parse_undefined_references(rows)
    assert [(r.file, r.ref_name, r.lines) for r in refs] == [
        ("configs/a.cfg", "Y", ()),
        ("configs/a.cfg", "X", (1, 3)),
        ("configs/core.cfg", "PAYROLL_GUARD", (19,)),
    ]
    assert refs[2].struct_type == "ipv4 acl"


# ------------------------------------------------------------------ experiments 4, 6 and 7


def test_disposition_table_and_all_dispositions() -> None:
    runs = [
        exp4_reachability.RuleRun("s", "R1", "FAILURE", (_result("DENIED_IN"),)),
        exp4_reachability.RuleRun("s", "R1", "SUCCESS", ()),
    ]
    table = exp4_reachability.disposition_table(runs)
    assert table[0] == {
        "Snapshot": "s",
        "Rule": "R1",
        "Action": "FAILURE",
        "Rows": 1,
        "Traces": 1,
        "Dispositions": "DENIED_IN",
    }
    assert table[1]["Dispositions"] == "-"
    assert exp4_reachability.all_dispositions(runs, "FAILURE") == ("DENIED_IN",)
    assert exp4_reachability.all_dispositions(runs, "SUCCESS") == ()


def test_timing_summary() -> None:
    assert exp6_differential.timing_summary([0.5004, 2.0]) == {"min_s": 0.5, "max_s": 2.0}
    with pytest.raises(ValueError, match="no timings"):
        exp6_differential.timing_summary([])


def test_matched_lines() -> None:
    rows: list[dict[str, object]] = [{"Action": "DENY", "Line_Content": "10 deny ip any any"}, {}]
    assert exp7_filters.matched_lines(rows) == [("DENY", "10 deny ip any any"), ("", "")]


# ------------------------------------------------------------------ run_main network (issue #41)


class _FakeError(Exception):
    """Stands in for ``pybatfish.exception.BatfishException``."""


class _FakeSession:
    """A fake pybatfish ``Session`` that records the network calls."""

    sessions: ClassVar[list[_FakeSession]] = []

    def __init__(self, host: str, port: int) -> None:
        self.calls: list[tuple[str, str]] = []
        _FakeSession.sessions.append(self)

    def set_network(self, name: str) -> str:
        self.calls.append(("set", name))
        return name

    def delete_network(self, name: str) -> None:
        self.calls.append(("delete", name))

    def get_component_versions(self) -> dict[str, str]:
        return {"Batfish": "fake"}


@pytest.fixture
def fake_pybatfish(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the pybatfish modules that ``run_main`` imports with stand-ins."""
    root = types.ModuleType("pybatfish")
    root.__version__ = "fake"  # type: ignore[attr-defined]
    exception = types.ModuleType("pybatfish.exception")
    exception.BatfishException = _FakeError  # type: ignore[attr-defined]
    session_module = types.ModuleType("pybatfish.client.session")
    session_module.Session = _FakeSession  # type: ignore[attr-defined]
    for name, module in (
        ("pybatfish", root),
        ("pybatfish.exception", exception),
        ("pybatfish.client", types.ModuleType("pybatfish.client")),
        ("pybatfish.client.session", session_module),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(_FakeSession, "sessions", [])


@pytest.mark.usefixtures("fake_pybatfish")
def test_run_main_uses_a_unique_network_and_deletes_it() -> None:
    seen: list[str] = []

    def body(session: Any, args: argparse.Namespace) -> int:
        seen.append(session.calls[-1][1])
        return 0

    assert run_main("test", body, []) == 0
    assert run_main("test", body, []) == 0
    first, second = seen
    assert first != second
    assert re.fullmatch(rf"{DEFAULT_NETWORK_PREFIX}-[0-9a-f]{{12}}", first)
    for session, name in zip(_FakeSession.sessions, seen, strict=True):
        assert session.calls == [("set", name), ("delete", name)]


@pytest.mark.usefixtures("fake_pybatfish")
def test_run_main_deletes_the_network_when_batfish_fails() -> None:
    def body(session: Any, args: argparse.Namespace) -> int:
        raise _FakeError("Status is UNINITIALIZED")

    assert run_main("test", body, ["--network-prefix", "exp-it"]) == EXIT_SERVICE_ERROR
    (session,) = _FakeSession.sessions
    assert [call[0] for call in session.calls] == ["set", "delete"]
    assert session.calls[0][1].startswith("exp-it-")


@pytest.mark.usefixtures("fake_pybatfish")
def test_run_main_rejects_a_bad_network_prefix() -> None:
    def body(session: Any, args: argparse.Namespace) -> int:  # pragma: no cover - not reached
        return 0

    assert run_main("test", body, ["--network-prefix", "../x"]) == EXIT_BAD_PREFIX
    (session,) = _FakeSession.sessions
    assert session.calls == []
