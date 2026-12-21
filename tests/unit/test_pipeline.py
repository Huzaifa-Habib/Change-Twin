"""Unit, functional and regression tests for :mod:`changetwin.pipeline` (no Batfish needed).

The five demo cases run end to end on the saved evidence (``evidence/demo/``) through
:class:`~changetwin.pipeline.EvidenceSource`. The FAIL paths (root cause, verified fix, impact,
lint confirmation) run on temporary cases built from T1 and the Phase 2 experiment fixtures, with
hand-built facts in the shape the experiments measured (``docs/batfish_notes.md``, experiments 8
and 10) served by fakes of the M2 client. They are test doubles, never saved as evidence.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import doctest
import hashlib
import json
import shutil
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from changetwin import pipeline as pl
from changetwin import root_cause as rc
from changetwin.batfish_client import (
    CaseFacts,
    CaseInput,
    DifferentialFlow,
    FilterMatch,
    Flow,
    FlowTraces,
    Hop,
    Route,
    RuleDifferential,
    RuleReachability,
    Step,
    Trace,
    load_evidence_facts,
)
from changetwin.errors import (
    BatfishInputError,
    BatfishServiceError,
    OutOfScopeChangeError,
    PipelineError,
    RootCauseError,
    SchemaError,
    UnsafePathError,
)
from changetwin.schema import (
    CheckStatus,
    FixAction,
    FixStatus,
    ImpactStatus,
    LintCode,
    Result,
    RollbackStatus,
    RootCause,
    RuleId,
    Snapshot,
    Verdict,
    Workflow,
    check_result_complete,
    load_result,
)
from changetwin.verdict import RuleVerdict

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence" / "demo"
T1 = ROOT / "networks" / "T1"
FIXTURES = ROOT / "tests" / "integration" / "fixtures" / "experiments"
IMAGE = "sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32"
STAMP = pl.RunStamp("0000000", dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.UTC))
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")

# The expected demo verdicts (R1 to R6), as given for PHASE-2 task 13 and in verdict.py's README.
DEMO_LETTERS: Mapping[str, tuple[str, str, str]] = {
    "case1": ("PPFFPF", "PPFFPF", "UPUUUU"),
    "case2": ("PPFFPF", "PPFFPF", "UPUUPU"),
    "case3": ("PPPPPP", "UUUUUU", "UUPPPP"),
    "case4": ("PPPPPP", "UUUUUU", "UUPPPP"),
    "case5": ("PPPPPP", "UUUUUU", "PPPPUP"),
}

GI1 = "GigabitEthernet0/1"
EDGE_FILE = "configs/edge.cfg"
PERMIT_5 = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
DENY_10 = "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"


# ---------------------------------------------------------------- helpers


def _demo(name: str) -> pl.CaseFolder:
    return pl.load_case_folder(CASES / "demo" / name, base=CASES)


def _run_demo(name: str, features: pl.Features | None = None) -> pl.CaseRun:
    return pl.run_case(_demo(name), pl.EvidenceSource(EVIDENCE / name), STAMP, features=features)


def _letters(run: pl.CaseRun) -> tuple[str, ...]:
    return tuple(pl.verdict_letters(run.verdicts[workflow]) for workflow in pl.WORKFLOWS)


def _tree(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _make_case(tmp: Path, new_configs: Path, *, name: str = "case1", spec: bool = False) -> Path:
    """A case folder ``cases/lab/<name>`` with T1 as old and ``new_configs`` as new."""
    folder = tmp / "cases" / "lab" / name
    for snapshot, source in (("old", T1 / "configs"), ("new", new_configs)):
        shutil.copytree(source, folder / snapshot / "configs")
    for target in ("inventory_old.json", "inventory_new.json"):
        shutil.copy(T1 / "inventory.json", folder / target)
    shutil.copy(T1 / "rules.yaml", folder / "rules.yaml")
    if spec:
        shutil.copy(CASES / "demo" / "case1" / "case.yaml", folder / "case.yaml")
    return folder


def _load(folder: Path) -> pl.CaseFolder:
    return pl.load_case_folder(folder, base=folder.parents[1])


def _received() -> Step:
    return Step("EnterInputInterface", "RECEIVED", interface=GI1)


def _filter(action: str) -> Step:
    return Step("Filter", action, interface=GI1, filter="GUEST_IN", filter_type="INGRESS_FILTER")


def _routing(network: str, next_hop: str) -> Step:
    return Step("Routing", "FORWARDED", routes=(Route("static", network, next_hop),))


SENT = Step("ExitOutputInterface", "TRANSMITTED")
PERMIT_FLOW = Flow("edge", GI1, "10.1.10.0", "10.1.200.10", "TCP", 49152, 443, None, None)
PERMIT_OLD = Trace("DENIED_IN", (Hop("edge", (_received(), _filter("DENIED"))),))
PERMIT_NEW = Trace(
    "DELIVERED_TO_SUBNET",
    (
        Hop(
            "edge",
            (_received(), _filter("PERMITTED"), _routing("10.1.200.0/24", "ip 10.1.255.2"), SENT),
        ),
        Hop(
            "core",
            (
                Step("EnterInputInterface", "RECEIVED"),
                _routing("10.1.200.0/24", "ip 10.1.255.6"),
                SENT,
            ),
        ),
        Hop(
            "dc",
            (
                Step("EnterInputInterface", "RECEIVED"),
                SENT,
                Step("ArpCheck", "DELIVERED_TO_SUBNET"),
            ),
        ),
    ),
)
EXP10_SHADOWING_ROWS: tuple[Mapping[str, object], ...] = (
    {
        "Sources": ["edge: GUEST_IN"],
        "Unreachable_Line_Action": "DENY",
        "Unreachable_Line": "10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
        "Blocking_Lines": ["5 deny ip 10.1.10.0 0.0.0.255 any"],
        "Different_Action": False,
        "Reason": "BLOCKING_LINES",
        "Additional_Info": None,
    },
)


@pytest.fixture(scope="module")
def t1_facts() -> CaseFacts:
    """T1's facts in both snapshots (demo case 5's old snapshot is exactly T1), nothing changed."""
    saved = load_evidence_facts(EVIDENCE / "case5")
    new = dataclasses.replace(saved.old, snapshot="new")
    differential = tuple(RuleDifferential(f"R{i}", ()) for i in range(1, 7))
    return CaseFacts(saved.old, new, differential, saved.versions, None)


def _with_r1_fail(facts: CaseFacts) -> CaseFacts:
    """The facts of experiment 8's ``permit`` fixture: R1's https now reaches payroll."""
    reach = tuple(
        RuleReachability("R1", (FlowTraces(PERMIT_FLOW, (PERMIT_NEW,), 1),), ())
        if item.rule == "R1"
        else item
        for item in facts.new.reachability
    )
    row = DifferentialFlow(PERMIT_FLOW, (PERMIT_NEW,), 1, (PERMIT_OLD,), 1)
    differential = tuple(
        RuleDifferential("R1", (row,)) if item.name == "R1" else item for item in facts.differential
    )
    return dataclasses.replace(
        facts, new=dataclasses.replace(facts.new, reachability=reach), differential=differential
    )


@dataclass
class FakeSource:
    """A facts source that yields a fixed analysis and records the requests."""

    analysis: pl.CaseAnalysis
    requests: list[CaseInput] = field(default_factory=list)

    @contextmanager
    def open(self, case: pl.CaseFolder, request: CaseInput) -> Iterator[pl.CaseAnalysis]:
        del case
        self.requests.append(request)
        yield self.analysis


@dataclass
class FakeLive:
    """Stands in for ``LiveCase`` (M2): fixed ``testFilters`` rows and lint rows."""

    facts: CaseFacts
    filters: Mapping[str, FilterMatch | None] = field(default_factory=dict)
    lines: tuple[Mapping[str, object], ...] = ()
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def test_filters(
        self, snapshot: str, node: str, filter_name: str, flow: Flow, start: str | None, /
    ) -> FilterMatch | None:
        del flow
        self.calls.append(("testFilters", snapshot, node, filter_name, str(start)))
        return self.filters.get(snapshot)

    def filter_lines(self, snapshot: str, node: str) -> tuple[Mapping[str, object], ...]:
        self.calls.append(("filterLineReachability", snapshot, node))
        return self.lines


@dataclass
class FakeClient:
    """Stands in for ``BatfishClient`` (M2)."""

    live: FakeLive
    patched_facts: CaseFacts
    collected: list[CaseInput] = field(default_factory=list)
    opened: list[CaseInput] = field(default_factory=list)

    @contextmanager
    def open_case(self, case: CaseInput) -> Iterator[FakeLive]:
        self.opened.append(case)
        yield self.live

    def collect(self, case: CaseInput) -> CaseFacts:
        self.collected.append(case)
        return self.patched_facts


# ---------------------------------------------------------------- functional: the demo cases


@pytest.mark.parametrize("name", CASE_NAMES)
def test_demo_case_gives_the_expected_verdicts(name: str) -> None:
    run = _run_demo(name)
    assert _letters(run) == DEMO_LETTERS[name]
    changetwin = run.results[Workflow.CHANGETWIN]
    assert changetwin.rollback is not None
    assert changetwin.rollback.status == RollbackStatus.UNKNOWN
    check_result_complete(changetwin)
    assert all(entry.dependency_coverage is not None for entry in changetwin.rules)
    for workflow in (Workflow.BATFISH_ONLY, Workflow.ANY_WARNING):
        baseline = run.results[workflow]
        assert (baseline.rollback, baseline.unintended_impact, baseline.lint) == (None, None, None)
        assert all(entry.dependency_coverage is None for entry in baseline.rules)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_demo_results_are_valid_and_match_the_case(name: str) -> None:
    run = _run_demo(name)
    case_id = run.case.case_id
    for workflow, result in run.results.items():
        assert result.workflow == workflow
        assert result.case_id == case_id
        assert result.tool_versions.batfish_image == IMAGE
        assert result.tool_versions.pybatfish == "2026.09.17.3748"
        assert Result.model_validate_json(pl.result_bytes(result)) == result


@pytest.mark.parametrize("name", ["case1", "case2"])
def test_cases_1_and_2_list_core_and_the_core_dc_link_as_missing(name: str) -> None:
    r1 = _run_demo(name).results[Workflow.CHANGETWIN].rules[0]
    coverage = r1.dependency_coverage
    assert coverage is not None
    assert coverage.ratio < 1
    missing = {(link.a, link.b) for link in coverage.links.missing}
    assert ("core", "dc") in missing or ("dc", "core") in missing
    if name == "case1":
        assert coverage.devices.missing == ("core",)


def test_saved_evidence_has_no_impact_query_and_says_so() -> None:
    impact = _run_demo("case5").results[Workflow.CHANGETWIN].unintended_impact
    assert impact is not None
    assert impact.status == ImpactStatus.ERROR
    assert impact.status_reason == pl.OFFLINE_IMPACT_REASON


def test_case5_lists_its_warning_as_unrelated_for_r1() -> None:
    r1 = _run_demo("case5").results[Workflow.CHANGETWIN].rules[0]
    assert r1.verdict == Verdict.PASS
    assert r1.unrelated_warnings
    assert all(warning.block for warning in r1.unrelated_warnings)


def test_batfish_section_reads_the_saved_facts() -> None:
    r1 = _run_demo("case1").results[Workflow.BATFISH_ONLY].rules[0]
    assert (r1.batfish.old_ok, r1.batfish.new_ok) == (False, False)
    assert [str(d) for d in r1.batfish.dispositions] == ["DENIED_IN", "INSUFFICIENT_INFO"]
    assert r1.batfish.diff_flows == 0
    assert r1.batfish.trace_hops == 1


# ---------------------------------------------------------------- switching explanations off


@pytest.mark.parametrize("name", CASE_NAMES)
def test_verdicts_are_identical_with_every_explanation_on_and_off(name: str) -> None:
    full = _run_demo(name)
    bare = _run_demo(name, pl.Features.none())
    for workflow in pl.WORKFLOWS:
        on = [(v.rule, v.verdict, v.reason, v.checks) for v in full.verdicts[workflow]]
        off = [(v.rule, v.verdict, v.reason, v.checks) for v in bare.verdicts[workflow]]
        assert on == off
        assert [e.verdict for e in full.results[workflow].rules] == [
            e.verdict for e in bare.results[workflow].rules
        ]
    changetwin = bare.results[Workflow.CHANGETWIN]
    assert (changetwin.rollback, changetwin.unintended_impact, changetwin.lint) == (None,) * 3
    assert all(entry.dependency_coverage is None for entry in changetwin.rules)


@pytest.mark.parametrize("off", [item.name for item in dataclasses.fields(pl.Features)])
def test_each_explanation_alone_changes_no_verdict(off: str) -> None:
    features = dataclasses.replace(pl.Features(), **{off: False})
    assert not features.complete
    assert _letters(_run_demo("case5", features)) == DEMO_LETTERS["case5"]


def test_features_none_and_complete() -> None:
    assert pl.Features().complete
    assert not any(dataclasses.asdict(pl.Features.none()).values())


# ---------------------------------------------------------------- the input is only read


@pytest.mark.parametrize("name", CASE_NAMES)
def test_input_folder_is_byte_identical_after_a_run(name: str, tmp_path: Path) -> None:
    folder = CASES / "demo" / name
    before = _tree(folder)
    evidence_before = _tree(EVIDENCE / name)
    run = _run_demo(name)
    written = pl.write_results(run, tmp_path / "out")
    assert _tree(folder) == before
    assert _tree(EVIDENCE / name) == evidence_before
    assert set(written) == set(pl.WORKFLOWS)
    for workflow, path in written.items():
        assert path == tmp_path / "out" / workflow.value / pl.RESULT_FILE
        assert load_result(path) == run.results[workflow]


def test_live_fix_check_leaves_the_input_byte_identical(
    tmp_path: Path, t1_facts: CaseFacts
) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    before = _tree(folder)
    live = FakeLive(_with_r1_fail(t1_facts), _exp8_filters())
    client = FakeClient(live, t1_facts)
    pl.run_case(_load(folder), pl.BatfishSource(client, IMAGE), STAMP)
    assert client.collected, "the fix was checked on a patched copy"
    assert _tree(folder) == before


# ---------------------------------------------------------------- FAIL: root cause and fix


def _exp8_filters() -> dict[str, FilterMatch | None]:
    return {
        "old": FilterMatch("DENY", DENY_10, EDGE_FILE),
        "new": FilterMatch("PERMIT", PERMIT_5, EDGE_FILE),
    }


def test_live_fail_gets_its_line_and_a_verified_fix(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    facts = dataclasses.replace(_with_r1_fail(t1_facts), impact=())
    live = FakeLive(facts, _exp8_filters())
    client = FakeClient(live, t1_facts)
    run = pl.run_case(_load(folder), pl.BatfishSource(client, IMAGE), STAMP)
    assert pl.verdict_letters(run.verdicts[Workflow.CHANGETWIN]) == "FPPPPP"
    assert pl.verdict_letters(run.verdicts[Workflow.BATFISH_ONLY]) == "FPPPPP"
    result = run.results[Workflow.CHANGETWIN]
    cause = result.rules[0].root_cause
    assert cause is not None
    assert cause.responsible is not None
    assert (cause.responsible.device, cause.responsible.new_line) == ("edge", 37)
    assert cause.fix is not None
    assert (cause.fix.action, cause.fix.status) == (FixAction.REMOVE_LINE, FixStatus.VERIFIED)
    assert all(entry.root_cause is None for entry in run.results[Workflow.BATFISH_ONLY].rules)
    assert result.unintended_impact is not None
    assert result.unintended_impact.status == ImpactStatus.COMPLETE
    assert result.rollback is not None
    assert result.rollback.status == RollbackStatus.RESTORES_ALL
    (patched,) = client.collected
    assert patched.old_dir == folder / "old"
    assert not patched.new_dir.is_relative_to(folder)
    assert client.opened[0].impact_packets is not None
    assert ("testFilters", "old", "edge", "GUEST_IN", f"@enter(edge[{GI1}])") in live.calls


def test_offline_fail_says_the_line_was_not_looked_up(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(_with_r1_fail(t1_facts), IMAGE))
    run = pl.run_case(_load(folder), source, STAMP)
    cause = run.results[Workflow.CHANGETWIN].rules[0].root_cause
    assert cause is not None
    assert (cause.responsible, cause.fix) == (None, None)
    assert cause.not_found_reason == pl.OFFLINE_FILTERS_REASON
    assert str(cause.old_disposition) == "DENIED_IN"
    assert [hop.device for hop in cause.new_path] == ["edge", "core", "dc"]


def test_root_cause_cannot_be_switched_off_for_a_fail(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(_with_r1_fail(t1_facts), IMAGE))
    features = dataclasses.replace(pl.Features(), root_cause=False)
    with pytest.raises(PipelineError, match="root cause cannot be switched off"):
        pl.run_case(_load(folder), source, STAMP, features=features)
    run = pl.run_case(_load(folder), source, STAMP, workflows=(Workflow.BATFISH_ONLY,))
    assert pl.verdict_letters(run.verdicts[Workflow.BATFISH_ONLY]) == "FPPPPP"


# ---------------------------------------------------------------- root cause not built (issue #94)


def _raise_root_cause_error(*args: object) -> None:
    del args
    raise RootCauseError("rule R1: a hop device does not fit the result format")


def _cause_not_built(cause: RootCause | None) -> None:
    assert cause is not None
    assert (cause.responsible, cause.fix) == (None, None)
    assert cause.not_found_reason == (
        f"{pl.ROOT_CAUSE_NOT_BUILT}: rule R1: a hop device does not fit the result format"
    )
    assert [hop.device for hop in cause.new_path] == ["edge", "core", "dc"]


def test_root_cause_error_keeps_the_verdict_and_records_why(
    tmp_path: Path,
    t1_facts: CaseFacts,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unit: ``build_root_cause`` raising ``RootCauseError`` does not stop the run."""
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(_with_r1_fail(t1_facts), IMAGE))
    expected = pl.run_case(_load(folder), source, STAMP)
    monkeypatch.setattr(pl, "build_root_cause", _raise_root_cause_error)
    with caplog.at_level("WARNING", logger="changetwin.pipeline"):
        run = pl.run_case(_load(folder), source, STAMP)
    assert _letters(run) == _letters(expected) == ("FPPPPP", "FPPPPP", "FPPPPP")
    for workflow in pl.WORKFLOWS:
        assert run.verdicts[workflow] == expected.verdicts[workflow]
    result = run.results[Workflow.CHANGETWIN]
    check_result_complete(result)
    assert result.rules[0].verdict == Verdict.FAIL
    _cause_not_built(result.rules[0].root_cause)
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.name == "changetwin.pipeline" and r.levelname == "WARNING"
    ]
    assert warnings == [
        "case case1 rule R1: the root cause was not built; the verdict FAIL stays: "
        "rule R1: a hop device does not fit the result format"
    ]


@pytest.mark.parametrize("error", [ValueError("a bug"), BatfishInputError("bad folder")])
def test_other_root_cause_errors_are_not_swallowed(
    tmp_path: Path,
    t1_facts: CaseFacts,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(_with_r1_fail(t1_facts), IMAGE))

    def broken(*args: object) -> None:
        del args
        raise error

    monkeypatch.setattr(pl, "build_root_cause", broken)
    with pytest.raises(type(error), match=str(error)):
        pl.run_case(_load(folder), source, STAMP)


def test_no_failing_flow_still_stops_the_run(
    tmp_path: Path, t1_facts: CaseFacts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result format cannot hold a root cause without a flow yet (issue #107)."""
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(_with_r1_fail(t1_facts), IMAGE))
    monkeypatch.setattr(pl, "failing_flow", _raise_root_cause_error)
    with pytest.raises(RootCauseError, match="does not fit"):
        pl.run_case(_load(folder), source, STAMP)


def test_live_root_cause_error_from_the_line_search_keeps_the_verdict(
    tmp_path: Path, t1_facts: CaseFacts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Module: the real ``build_root_cause`` raises; the live run still gives a valid result."""
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    facts = dataclasses.replace(_with_r1_fail(t1_facts), impact=())
    client = FakeClient(FakeLive(facts, _exp8_filters()), t1_facts)
    monkeypatch.setattr(rc, "find_acl_line", _raise_root_cause_error)
    run = pl.run_case(_load(folder), pl.BatfishSource(client, IMAGE), STAMP)
    assert pl.verdict_letters(run.verdicts[Workflow.CHANGETWIN]) == "FPPPPP"
    result = run.results[Workflow.CHANGETWIN]
    check_result_complete(result)
    assert Result.model_validate_json(pl.result_bytes(result)) == result
    _cause_not_built(result.rules[0].root_cause)
    assert client.collected == [], "no fix, so no patched copy was judged"


def test_live_fix_check_logs_name_the_case(
    tmp_path: Path, t1_facts: CaseFacts, caplog: pytest.LogCaptureFixture
) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    facts = dataclasses.replace(_with_r1_fail(t1_facts), impact=())

    @dataclass
    class FailingClient(FakeClient):
        def collect(self, case: CaseInput) -> CaseFacts:
            raise BatfishServiceError("Batfish failed")

    client = FailingClient(FakeLive(facts, _exp8_filters()), t1_facts)
    with caplog.at_level("WARNING", logger="changetwin.root_cause"):
        run = pl.run_case(_load(folder), pl.BatfishSource(client, IMAGE), STAMP)
    cause = run.results[Workflow.CHANGETWIN].rules[0].root_cause
    assert cause is not None
    assert cause.fix is not None
    assert cause.fix.status == FixStatus.NOT_VERIFIED
    assert "case case1 rule R1: fix verification failed: Batfish failed" in [
        r.getMessage() for r in caplog.records
    ]


@pytest.mark.parametrize("name", CASE_NAMES)
def test_demo_verdicts_are_unchanged_when_root_causes_cannot_be_built(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Functional: the saved demo evidence gives the same verdicts and results."""
    expected = _run_demo(name)
    monkeypatch.setattr(pl, "build_root_cause", _raise_root_cause_error)
    run = _run_demo(name)
    assert _letters(run) == DEMO_LETTERS[name]
    assert run.results == expected.results


# ---------------------------------------------------------------- lint confirmation


def test_live_lint_confirms_a_shadowing_line(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "shadowing_line" / "configs")
    live = FakeLive(t1_facts, lines=EXP10_SHADOWING_ROWS)
    run = pl.run_case(_load(folder), pl.BatfishSource(FakeClient(live, t1_facts), IMAGE), STAMP)
    lint = run.results[Workflow.CHANGETWIN].lint
    assert lint is not None
    shadowing = [f for f in lint if f.code == LintCode.SHADOWING_LINE]
    assert [(f.line, f.batfish_confirmed) for f in shadowing] == [(37, True)]
    assert ("filterLineReachability", "new", "edge") in live.calls
    assert pl.verdict_letters(run.verdicts[Workflow.CHANGETWIN]) == "PPPPPP"


def test_offline_lint_leaves_shadow_findings_unconfirmed(
    tmp_path: Path, t1_facts: CaseFacts
) -> None:
    folder = _make_case(tmp_path, FIXTURES / "shadowing_line" / "configs")
    run = pl.run_case(_load(folder), FakeSource(pl.SavedAnalysis(t1_facts, IMAGE)), STAMP)
    lint = run.results[Workflow.CHANGETWIN].lint
    assert lint is not None
    assert {f.code for f in lint} >= {LintCode.SHADOWING_LINE}
    assert all(f.batfish_confirmed is None for f in lint)


def test_saved_analysis_has_no_follow_up_questions(t1_facts: CaseFacts) -> None:
    saved = pl.SavedAnalysis(t1_facts, IMAGE)
    assert saved.judge is None
    assert saved.filter_lines("new", "edge") is None
    with pytest.raises(PipelineError, match="not looked up"):
        saved.test_filters("new", "edge", "GUEST_IN", PERMIT_FLOW, None)


# ---------------------------------------------------------------- fail closed


def test_facts_without_every_rule_are_refused(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    short = dataclasses.replace(t1_facts, differential=t1_facts.differential[:5])
    with pytest.raises(PipelineError, match="no answers for rule R6"):
        pl.run_case(_load(folder), FakeSource(pl.SavedAnalysis(short, IMAGE)), STAMP)


def test_unknown_disposition_is_refused(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    odd = Trace("TELEPORTED", ())
    reach = tuple(
        RuleReachability("R2", (*item.success, FlowTraces(PERMIT_FLOW, (odd,), 1)), item.failure)
        if item.rule == "R2"
        else item
        for item in t1_facts.new.reachability
    )
    facts = dataclasses.replace(t1_facts, new=dataclasses.replace(t1_facts.new, reachability=reach))
    source = FakeSource(pl.SavedAnalysis(facts, IMAGE))
    with pytest.raises(PipelineError, match="TELEPORTED"):
        pl.run_case(_load(folder), source, STAMP, workflows=(Workflow.BATFISH_ONLY,))


def test_unknown_disposition_in_a_failing_flow_is_refused(t1_facts: CaseFacts) -> None:
    with pytest.raises(PipelineError, match="WARPED"):
        pl._disposition("WARPED", "rule R1")


def test_a_value_that_does_not_fit_the_format_is_refused(
    tmp_path: Path, t1_facts: CaseFacts
) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(t1_facts, "not-a-digest"))
    with pytest.raises(PipelineError, match="does not fit the result format"):
        pl.run_case(_load(folder), source, STAMP)


def test_at_least_one_workflow_and_duplicates_once(tmp_path: Path, t1_facts: CaseFacts) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    source = FakeSource(pl.SavedAnalysis(t1_facts, IMAGE))
    with pytest.raises(PipelineError, match="at least one workflow"):
        pl.run_case(_load(folder), source, STAMP, workflows=())
    run = pl.run_case(
        _load(folder), source, STAMP, workflows=(Workflow.ANY_WARNING, Workflow.ANY_WARNING)
    )
    assert list(run.results) == [Workflow.ANY_WARNING]
    assert source.requests[-1].impact_packets is None


# ---------------------------------------------------------------- the input boundary


def test_upload_without_case_yaml_uses_the_folder_name(tmp_path: Path) -> None:
    case = _load(_make_case(tmp_path, FIXTURES / "permit" / "configs", name="upload-7"))
    assert (case.case_id, case.spec, str(case.change_type)) == ("upload-7", None, "ACL")


def test_upload_with_a_bad_folder_name_is_refused(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs", name="bad name")
    with pytest.raises(PipelineError, match="not a valid case id"):
        _load(folder)


def test_case_yaml_change_type_must_match_the_diff(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "route_null" / "configs", spec=True)
    with pytest.raises(PipelineError, match=r"case.yaml says change_type ACL"):
        _load(folder)


def test_out_of_scope_change_is_refused_before_batfish(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    edge = folder / "new" / "configs" / "edge.cfg"
    edge.write_bytes(edge.read_bytes() + b"ip nat inside source list 1 interface Gi0/0 overload\n")
    with pytest.raises(OutOfScopeChangeError):
        _load(folder)


def test_case_outside_its_base_is_refused(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    with pytest.raises(UnsafePathError):
        pl.load_case_folder(folder, base=tmp_path / "elsewhere")


def test_missing_snapshot_folder_is_refused(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    shutil.rmtree(folder / "new")
    with pytest.raises(BatfishInputError):
        _load(folder)


def test_invalid_input_file_is_refused(tmp_path: Path) -> None:
    folder = _make_case(tmp_path, FIXTURES / "permit" / "configs")
    (folder / "rules.yaml").write_text("topology: T1\nrules: []\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        _load(folder)


def test_case_request_uses_each_snapshot_inventory() -> None:
    case = _demo("case1")
    request = pl.case_request(case, impact=True)
    assert [p.name for p in request.old_packets] == [f"R{i}" for i in range(1, 7)]
    assert request.impact_packets is not None
    assert pl.case_request(case, impact=False).impact_packets is None
    assert case.snapshot_dir(Snapshot.NEW) == case.folder / "new"


# ---------------------------------------------------------------- saved evidence must match


def _copy_demo(tmp: Path, name: str = "case1") -> tuple[Path, Path]:
    """Copy a demo case and its evidence; return (case folder, evidence folder)."""
    case = tmp / "cases" / "demo" / name
    evidence = tmp / "evidence" / "demo" / name
    shutil.copytree(CASES / "demo" / name, case)
    shutil.copytree(EVIDENCE / name, evidence)
    return case, evidence


def _run_copy(case: Path, evidence: Path) -> pl.CaseRun:
    return pl.run_case(_load(case), pl.EvidenceSource(evidence), STAMP)


def test_copied_case_and_evidence_still_run(tmp_path: Path) -> None:
    case, evidence = _copy_demo(tmp_path)
    assert _letters(_run_copy(case, evidence)) == DEMO_LETTERS["case1"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("edit", "new/configs/edge.cfg has changed"),
        ("remove", "new/configs/edge.cfg is missing"),
        ("add", "new/configs/extra.cfg is not in the evidence manifest"),
    ],
)
def test_evidence_from_other_inputs_is_refused(tmp_path: Path, change: str, message: str) -> None:
    case, evidence = _copy_demo(tmp_path)
    loaded = _load(case)  # validated first; the folder then changes under the evidence
    manifest = json.loads((evidence / "manifest.json").read_text(encoding="utf-8"))
    edge = case / "new" / "configs" / "edge.cfg"
    if change == "edit":
        edge.write_bytes(edge.read_bytes() + b"!\n")
    elif change == "remove":
        edge.unlink()
    else:
        shutil.copy(edge, edge.with_name("extra.cfg"))
    with pytest.raises(PipelineError, match=message):
        pl.check_evidence_inputs(manifest, loaded)


def test_an_edited_config_is_refused_through_the_source(tmp_path: Path) -> None:
    case, evidence = _copy_demo(tmp_path)
    edge = case / "new" / "configs" / "edge.cfg"
    edge.write_bytes(edge.read_bytes() + b"!\n")
    with pytest.raises(PipelineError, match=r"edge.cfg has changed"):
        _run_copy(case, evidence)


def test_many_differences_are_counted(tmp_path: Path) -> None:
    case, evidence = _copy_demo(tmp_path)
    loaded = _load(case)
    manifest = json.loads((evidence / "manifest.json").read_text(encoding="utf-8"))
    for index in range(7):
        shutil.copy(
            case / "new" / "configs" / "edge.cfg", case / "new" / "configs" / f"x{index}.cfg"
        )
    with pytest.raises(PipelineError, match="and 2 more"):
        pl.check_evidence_inputs(manifest, loaded)


def _edit_manifest(evidence: Path, change: object) -> None:
    path = evidence / "manifest.json"
    if isinstance(change, bytes):
        path.write_bytes(change)
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    assert callable(change)
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (b"{not json", "is not JSON"),
        (b"[1, 2]", "is not a JSON object"),
        (lambda d: d.pop("batfish_snapshots"), "batfish_snapshots is missing"),
        (lambda d: d["batfish_snapshots"].update(old=3), "batfish_snapshots.old is missing"),
        (lambda d: d["batfish_snapshots"].update(new="x/new"), "must be <case>/old"),
        (lambda d: d.pop("inputs"), "inputs is missing"),
        (lambda d: d["inputs"].append(3), "an inputs entry is not an object"),
        (lambda d: d["inputs"].append({"path": "other/x.cfg", "sha256": "0"}), "outside the case"),
        (lambda d: d.pop("versions"), "versions is missing"),
        (lambda d: d["versions"].update(image="batfish/allinone:latest"), "pinned by sha256"),
    ],
)
def test_broken_manifest_is_refused(tmp_path: Path, change: object, message: str) -> None:
    case, evidence = _copy_demo(tmp_path)
    _edit_manifest(evidence, change)
    with pytest.raises(PipelineError, match=message):
        _run_copy(case, evidence)


def test_missing_or_huge_evidence_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case, evidence = _copy_demo(tmp_path)
    with pytest.raises(PipelineError, match="no evidence folder"):
        _run_copy(case, tmp_path / "nowhere")
    monkeypatch.setattr(pl, "MAX_MANIFEST_BYTES", 10)
    with pytest.raises(PipelineError, match="larger than 1 MiB"):
        _run_copy(case, evidence)
    (evidence / "manifest.json").unlink()
    with pytest.raises(PipelineError, match=r"has no manifest.json"):
        _run_copy(case, evidence)


@pytest.mark.parametrize(
    "image",
    [
        "batfish/allinone:latest",
        "other/image@sha256:" + "0" * 64,
        "batfish/allinone@sha256:" + "0" * 63,
        "batfish/allinone@sha256:" + "G" * 64,
        "batfish/allinone@md5:" + "0" * 64,
    ],
)
def test_image_digest_refuses_unpinned_images(image: str) -> None:
    with pytest.raises(PipelineError, match="pinned by sha256"):
        pl.image_digest(image)


def test_image_digest_reads_the_pin() -> None:
    assert pl.image_digest(f"batfish/allinone@{IMAGE}") == IMAGE


# ---------------------------------------------------------------- writing results


def test_results_are_never_written_into_the_case_folder(tmp_path: Path) -> None:
    run = _run_demo("case1")
    for target in (run.case.folder / "out", run.case.folder, run.case.folder.parent):
        with pytest.raises(PipelineError, match="outside the case folder"):
            pl.write_results(run, target)


def test_results_replace_older_ones_and_refuse_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _run_demo("case5")
    first = pl.write_results(run, tmp_path)
    second = pl.write_results(run, tmp_path)
    assert first == second
    assert sorted(p.name for p in (tmp_path / "changetwin").iterdir()) == [pl.RESULT_FILE]
    target = first[Workflow.CHANGETWIN]
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == target or original(self))
    with pytest.raises(PipelineError, match="is a symlink"):
        pl.write_results(run, tmp_path)


def test_result_bytes_are_json_with_one_lf() -> None:
    data = pl.result_bytes(_run_demo("case5").results[Workflow.CHANGETWIN])
    assert data.endswith(b"}\n")
    assert b"\r" not in data
    assert json.loads(data)["workflow"] == "changetwin"


def test_verdict_letters() -> None:
    verdicts: Sequence[RuleVerdict] = _run_demo("case1").verdicts[Workflow.CHANGETWIN]
    assert pl.verdict_letters(verdicts) == "UPUUUU"
    assert pl.verdict_letters(()) == ""


def test_gate_checks_appear_only_in_changetwin() -> None:
    run = _run_demo("case3")
    r1 = run.results[Workflow.CHANGETWIN].rules[0]
    assert r1.checks.C3 == CheckStatus.FAIL
    assert (
        run.results[Workflow.ANY_WARNING].rules[0].checks.statuses() == (CheckStatus.SKIPPED,) * 3
    )
    assert r1.rule == RuleId.R1


@dataclass(frozen=True)
class _Reason:
    reason: str | None


def test_gate_failure_names_the_first_failed_rule() -> None:
    passing = {rule: _Reason(None) for rule in RuleId}
    assert pl._gate_failure(passing) is None  # type: ignore[arg-type]
    failing = {**passing, RuleId.R4: _Reason("C1: device file missing (new): core")}
    assert pl._gate_failure(failing) == (  # type: ignore[arg-type]
        "the gate failed for R4: C1: device file missing (new): core"
    )


def test_module_doctest() -> None:
    assert doctest.testmod(pl, raise_on_error=True).failed == 0
