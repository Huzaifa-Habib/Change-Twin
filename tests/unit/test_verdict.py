"""Unit, module, functional, property and regression tests for ``changetwin.verdict`` (M3).

No Batfish service is needed. The functional tests run the three workflows and the rollback check
on the real Batfish answers saved under ``evidence/demo/`` (never edited) with the demo case
configs and the coverage gate (task 8). The R1 row is the table drafted in
``docs/phases/PHASE-2.md`` task 14 before any run; the other rules are observed regression facts.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter

from changetwin.batfish_client import (
    CaseFacts,
    FileStatus,
    Flow,
    FlowTraces,
    Hop,
    InitIssue,
    ParseWarning,
    RuleReachability,
    SnapshotFacts,
    SourceLines,
    Trace,
    UndefinedReference,
    load_evidence_facts,
)
from changetwin.dependency import dependency_sets
from changetwin.errors import BatfishAnswerError, ChangeTwinError, GateError
from changetwin.gate import (
    MAX_REASON_CHARS,
    SNAPSHOT_ORDER,
    GateResult,
    SnapshotView,
    evaluate_gate,
)
from changetwin.inventory import load_case_inputs, read_configs
from changetwin.ios_blocks import read_snapshot
from changetwin.schema import (
    RULE_IDS,
    BatfishFacts,
    BlockCoverage,
    ChangeType,
    Checks,
    CheckStatus,
    DependencyCoverage,
    DeviceCoverage,
    Disposition,
    Expect,
    LinkCoverage,
    Reason,
    ResultBody,
    Rollback,
    RollbackStatus,
    RuleId,
    RuleResult,
    RulesFile,
    Snapshot,
    ToolVersions,
    Verdict,
    Workflow,
)
from changetwin.verdict import (
    PARSED_STATUS,
    SKIPPED_CHECKS,
    RuleVerdict,
    SnapshotNoise,
    TrafficFacts,
    batfish_verdict,
    decide,
    rollback_check,
    rollback_rule,
    rollback_status,
    snapshot_noise,
    traffic_facts,
    traffic_ok,
    verdict_any_warning,
    verdict_batfish_only,
    verdict_changetwin,
)

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
EVIDENCE = ROOT / "evidence" / "demo"
CASE_NAMES = ("case1", "case2", "case3", "case4", "case5")
PASS, FAIL, UNKNOWN = Verdict.PASS, Verdict.FAIL, Verdict.UNKNOWN
P, F, S = CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.SKIPPED
OLD, NEW = Snapshot.OLD, Snapshot.NEW
DENY, ALLOW = Expect.DENY, Expect.ALLOW
R1 = RuleId.R1
IMAGE = "sha256:" + "a" * 64
B1, B2, CT = Workflow.BATFISH_ONLY, Workflow.ANY_WARNING, Workflow.CHANGETWIN
REASON = TypeAdapter(Reason)
MANY_FILES = 50
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# ---------------------------------------------------------------- hand-built facts


def _rows(*dispositions: str) -> tuple[FlowTraces, ...]:
    flow = Flow("a", "Gi0/1", "10.1.1.0", "10.2.2.10", "TCP", 49152, 443, None, None)
    return tuple(FlowTraces(flow, (Trace(d, (Hop("a", ()),)),), 1) for d in dispositions)


def _reach(
    success: tuple[str, ...] = (), failure: tuple[str, ...] = (), rule: str = "R1"
) -> RuleReachability:
    return RuleReachability(rule, _rows(*success), _rows(*failure))


def _snapshot(
    name: Snapshot, reach: tuple[RuleReachability, ...] = (), files: tuple[FileStatus, ...] = ()
) -> SnapshotFacts:
    return SnapshotFacts(
        snapshot=name.value,
        files=files,
        init_issues=(),
        parse_warnings=(),
        layer3_edges=(),
        undefined_references=(),
        reachability=reach,
    )


def _full_coverage() -> DependencyCoverage:
    return DependencyCoverage(
        devices=DeviceCoverage(ok=1, total=1, missing=()),
        links=LinkCoverage(ok=0, total=0, missing=()),
        blocks=BlockCoverage(ok=0, total=0, not_understood=()),
        ratio=1.0,
    )


def _partial_coverage() -> DependencyCoverage:
    return DependencyCoverage(
        devices=DeviceCoverage(ok=1, total=2, missing=("core",)),
        links=LinkCoverage(ok=0, total=0, missing=()),
        blocks=BlockCoverage(ok=0, total=0, not_understood=()),
        ratio=0.5,
    )


def _gate(
    checks: tuple[CheckStatus, CheckStatus, CheckStatus] = (P, P, P),
    reason: str | None = None,
    rule: RuleId = R1,
    coverage: DependencyCoverage | None = None,
) -> GateResult:
    passed = checks == (P, P, P)
    return GateResult(
        rule=rule,
        checks=Checks(C1=checks[0], C2=checks[1], C3=checks[2]),
        reason=reason,
        missing_devices=(),
        missing_links=(),
        related_warnings=(),
        unrelated_warnings=(),
        coverage=coverage or (_full_coverage() if passed else _partial_coverage()),
    )


FAILED_GATE = _gate((F, S, S), "C1: device file missing (new): core")
CLEAN = (SnapshotNoise(OLD, 0, ()), SnapshotNoise(NEW, 0, ()))
NOISY = (SnapshotNoise(OLD, 0, ()), SnapshotNoise(NEW, 1, ("configs/edge.cfg BAD",)))


def _traffic(expect: Expect, old_ok: bool, new_ok: bool, rule: RuleId = R1) -> TrafficFacts:
    return TrafficFacts(rule=rule, expect=expect, old_ok=old_ok, new_ok=new_ok)


# ---------------------------------------------------------------- every expect x old_ok x new_ok

# (expect, old_ok, new_ok, forward verdict, rollback verdict, words in the forward reason)
COMBINATIONS: list[tuple[Expect, bool, bool, Verdict, Verdict, str]] = [
    (DENY, False, False, PASS, PASS, "the traffic stays denied"),
    (DENY, False, True, FAIL, PASS, "traffic that must be denied gets through in new"),
    (DENY, True, False, PASS, FAIL, "the traffic stays denied"),
    (DENY, True, True, PASS, PASS, "traffic that must be denied already got through in old"),
    (ALLOW, False, False, PASS, PASS, "traffic that must be allowed already failed in old"),
    (ALLOW, False, True, PASS, FAIL, "the traffic still reaches every destination"),
    (
        ALLOW,
        True,
        False,
        FAIL,
        PASS,
        "traffic that must be allowed no longer reaches every destination in new",
    ),
    (ALLOW, True, True, PASS, PASS, "the traffic still reaches every destination"),
]
COMBINATION_IDS = [f"{e}-old{int(o)}-new{int(n)}" for e, o, n, *_ in COMBINATIONS]


def test_the_table_covers_every_combination_once() -> None:
    keys = {(e, o, n) for e, o, n, *_ in COMBINATIONS}
    assert keys == {(e, o, n) for e in Expect for o in (False, True) for n in (False, True)}
    assert len(COMBINATIONS) == len(keys)


@pytest.mark.parametrize("row", COMBINATIONS, ids=COMBINATION_IDS)
def test_every_combination_in_every_workflow_and_the_rollback(
    row: tuple[Expect, bool, bool, Verdict, Verdict, str],
) -> None:
    expect, old_ok, new_ok, forward, back, words = row
    traffic = _traffic(expect, old_ok, new_ok)
    assert batfish_verdict(expect, old_ok, new_ok) == forward
    assert traffic.verdict == forward
    assert traffic.rollback_verdict == back
    b1 = verdict_batfish_only(traffic)
    assert (b1.verdict, b1.checks, b1.workflow) == (forward, SKIPPED_CHECKS, B1)
    assert words in b1.reason
    assert verdict_any_warning(traffic, CLEAN).verdict == forward
    assert verdict_any_warning(traffic, NOISY).verdict == UNKNOWN
    passed = verdict_changetwin(traffic, _gate())
    assert passed.verdict == forward
    assert passed.reason.startswith(f"C1 to C3 passed: {words} (")
    assert verdict_changetwin(traffic, FAILED_GATE).verdict == UNKNOWN
    assert rollback_rule(traffic, _gate()).verdict == back
    unknown = rollback_rule(traffic, FAILED_GATE)
    assert (unknown.verdict, unknown.reason) == (UNKNOWN, FAILED_GATE.reason)


@pytest.mark.parametrize("row", COMBINATIONS, ids=COMBINATION_IDS)
def test_every_combination_fits_the_result_format_consistency_rules(
    row: tuple[Expect, bool, bool, Verdict, Verdict, str],
) -> None:
    """The schema's own consistency check (ADR 0004) accepts each verdict this module gives."""
    expect, old_ok, new_ok, forward, _, _ = row
    traffic = _traffic(expect, old_ok, new_ok)
    for verdict in (verdict_batfish_only(traffic), verdict_any_warning(traffic, CLEAN)):
        entry = _rule_result(verdict, "Rule", 3, protected=True, dispositions=())
        assert entry.verdict == forward


def test_rollback_reason_names_the_reverse_direction() -> None:
    entry = rollback_rule(_traffic(DENY, True, False), _gate())
    assert entry.reason.startswith("rollback (new to old), C1 to C3 passed: ")
    assert "traffic that must be denied gets through in old" in entry.reason
    assert "got through: new no, old yes" in entry.reason


# ---------------------------------------------------------------- "ok" (experiment 4)


@pytest.mark.parametrize(
    ("expect", "success", "failure", "ok"),
    [
        (DENY, ("DELIVERED_TO_SUBNET",), (), True),
        (DENY, (), ("DENIED_IN",), False),
        (DENY, (), ("INSUFFICIENT_INFO",), False),
        (DENY, ("ACCEPTED",), ("DENIED_IN",), True),  # some traffic got through
        (ALLOW, ("EXITS_NETWORK",), (), True),
        (ALLOW, (), ("DENIED_IN",), False),
        (ALLOW, ("ACCEPTED",), ("NO_ROUTE",), False),  # not every destination
        (ALLOW, (), ("INSUFFICIENT_INFO",), False),
    ],
)
def test_traffic_ok_follows_experiment_4(
    expect: Expect, success: tuple[str, ...], failure: tuple[str, ...], ok: bool
) -> None:
    assert traffic_ok(expect, _reach(success, failure), NEW) is ok


@pytest.mark.parametrize("expect", list(Expect))
def test_traffic_ok_refuses_a_rule_with_no_row_at_all(expect: Expect) -> None:
    # An empty FAILURE run would otherwise read as "every destination reached": fail closed.
    with pytest.raises(BatfishAnswerError, match=r"rule R1: .* no row .* new snapshot"):
        traffic_ok(expect, _reach(), NEW)


def _case_facts(old: SnapshotFacts, new: SnapshotFacts) -> CaseFacts:
    real = load_evidence_facts(EVIDENCE / "case5")
    return CaseFacts(old=old, new=new, differential=(), versions=real.versions)


@cache
def _rules() -> RulesFile:
    return load_case_inputs(CASES / "demo" / "case1", base=CASES).rules


def test_traffic_facts_reads_both_snapshots() -> None:
    facts = _case_facts(
        _snapshot(OLD, (_reach(failure=("DENIED_IN",)),)),
        _snapshot(NEW, (_reach(success=("DELIVERED_TO_SUBNET",)),)),
    )
    assert traffic_facts(_rules().by_id(R1), facts) == _traffic(DENY, False, True)


@pytest.mark.parametrize("missing", [OLD, NEW])
def test_traffic_facts_refuses_a_rule_without_reachability(missing: Snapshot) -> None:
    reach = (_reach(failure=("DENIED_IN",)),)
    old = _snapshot(OLD, () if missing == OLD else reach)
    new = _snapshot(NEW, () if missing == NEW else reach)
    with pytest.raises(BatfishAnswerError, match=f"no reachability facts in the {missing}"):
        traffic_facts(_rules().by_id(R1), _case_facts(old, new))


# ---------------------------------------------------------------- any_warning (B2)


def test_snapshot_noise_counts_every_warning_source_and_every_file_not_passed() -> None:
    facts = _snapshot(
        NEW,
        files=(
            FileStatus("configs/a.cfg", PARSED_STATUS, "CISCO_IOS", ("a",)),
            FileStatus("configs/b.cfg", "PARTIALLY_UNRECOGNIZED", "CISCO_IOS", ("b",)),
            FileStatus("configs/c.cfg", "FAILED", "UNKNOWN", ()),
        ),
    )
    facts = dataclasses.replace(
        facts,
        parse_warnings=(ParseWarning("configs/b.cfg", 3, "x", "[c]", "c"),),
        init_issues=(InitIssue(("b",), (), "Parse warning", "d", "t", "p"),),
        undefined_references=(
            UndefinedReference(
                "configs/b.cfg", "ipv4 access-list", "X", "ctx", SourceLines("configs/b.cfg", (4,))
            ),
        ),
    )
    noise = snapshot_noise(facts, NEW)
    assert noise == SnapshotNoise(
        NEW, 3, ("configs/b.cfg PARTIALLY_UNRECOGNIZED", "configs/c.cfg FAILED")
    )
    assert not noise.clean
    assert snapshot_noise(_snapshot(OLD), OLD).clean


@pytest.mark.parametrize(
    "noise",
    [
        (SnapshotNoise(OLD, 2, ()), SnapshotNoise(NEW, 0, ())),
        (SnapshotNoise(OLD, 0, ()), SnapshotNoise(NEW, 0, ("configs/edge.cfg FAILED",))),
    ],
)
def test_any_warning_is_unknown_on_noise_in_either_snapshot(
    noise: tuple[SnapshotNoise, SnapshotNoise],
) -> None:
    result = verdict_any_warning(_traffic(DENY, False, True), noise)
    assert result.verdict == UNKNOWN
    assert result.reason.startswith("any_warning: ")
    assert result.checks == SKIPPED_CHECKS


def test_any_warning_reason_names_snapshots_and_counts_long_file_lists() -> None:
    files = tuple(f"configs/d{i}.cfg FAILED" for i in range(7))
    result = verdict_any_warning(
        _traffic(ALLOW, True, True), (SnapshotNoise(OLD, 1, ()), SnapshotNoise(NEW, 0, files))
    )
    assert result.reason == (
        "any_warning: 1 warning row(s) (old); file not PASSED (new): configs/d0.cfg FAILED, "
        "configs/d1.cfg FAILED, configs/d2.cfg FAILED, configs/d3.cfg FAILED, "
        "configs/d4.cfg FAILED and 2 more"
    )


@pytest.mark.parametrize(
    "noise",
    [(), (SnapshotNoise(NEW, 0, ()),), (SnapshotNoise(NEW, 0, ()), SnapshotNoise(NEW, 0, ()))],
)
def test_any_warning_needs_one_old_and_one_new_snapshot(noise: tuple[SnapshotNoise, ...]) -> None:
    with pytest.raises(GateError, match="exactly one old and one new"):
        verdict_any_warning(_traffic(DENY, False, False), noise)


def test_hostile_file_names_are_escaped_and_reasons_are_cut() -> None:
    long_name = "configs/" + "\n" * 5000 + ".cfg"
    files = tuple(
        FileStatus(long_name + str(i), "BAD\x00" * 100, "X", ()) for i in range(MANY_FILES)
    )
    noise = (snapshot_noise(_snapshot(OLD, files=files), OLD), CLEAN[1])
    result = verdict_any_warning(_traffic(DENY, False, False), noise)
    assert len(result.reason) == len(REASON.validate_python(result.reason)) <= MAX_REASON_CHARS
    assert result.reason.endswith("...")
    assert CONTROL.search(result.reason) is None
    assert "\\x0a" in result.reason


# ---------------------------------------------------------------- changetwin and the gate


def test_changetwin_keeps_the_gate_fields() -> None:
    result = verdict_changetwin(_traffic(DENY, False, False), FAILED_GATE)
    assert result.verdict == UNKNOWN
    assert result.reason == FAILED_GATE.reason
    assert result.checks == FAILED_GATE.checks
    assert result.dependency_coverage == FAILED_GATE.coverage
    passed = verdict_changetwin(_traffic(DENY, False, False), _gate())
    assert (passed.verdict, passed.dependency_coverage) == (PASS, _full_coverage())


@pytest.mark.parametrize(
    ("gate", "problem"),
    [
        (_gate(rule=RuleId.R2), "result is for rule R2"),
        (_gate(reason="odd"), "passed every check but gave a reason"),
        (_gate(coverage=_partial_coverage()), "dependency coverage is not complete"),
        (_gate((P, S, P), "C2: skipped"), "none failed"),
        (_gate((S, S, S), "nothing ran"), "none failed"),
        (_gate((F, S, S)), "failed a check but gave no reason"),
    ],
)
def test_changetwin_and_rollback_refuse_an_inconsistent_gate(
    gate: GateResult, problem: str
) -> None:
    traffic = _traffic(DENY, False, True)
    with pytest.raises(GateError, match=f"rule R1: the gate .*{re.escape(problem)}"):
        verdict_changetwin(traffic, gate)
    with pytest.raises(GateError, match=f"rule R1: the gate .*{re.escape(problem)}"):
        rollback_rule(traffic, gate)


def test_decide_changetwin_needs_a_gate_result_for_every_rule() -> None:
    facts = load_evidence_facts(EVIDENCE / "case5")
    with pytest.raises(GateError, match="rule R1: no gate result"):
        decide(CT, _rules(), facts)
    partial: dict[RuleId, GateResult] = {
        rule: gate for rule, gate in _demo_gates("case5").items() if rule != RuleId.R6
    }
    with pytest.raises(GateError, match="rule R6: no gate result"):
        decide(CT, _rules(), facts, partial)
    with pytest.raises(GateError, match="rule R6: no gate result"):
        rollback_check(_rules(), facts, partial)


def test_baselines_ignore_the_gate() -> None:
    facts = load_evidence_facts(EVIDENCE / "case1")
    for workflow in (B1, B2):
        assert decide(workflow, _rules(), facts) == decide(
            workflow, _rules(), facts, _demo_gates("case1")
        )


def test_errors_are_changetwin_errors() -> None:
    assert issubclass(GateError, ChangeTwinError)
    assert issubclass(BatfishAnswerError, ChangeTwinError)


# ---------------------------------------------------------------- rollback summary


@pytest.mark.parametrize(
    ("verdicts", "status"),
    [
        ([PASS] * 6, RollbackStatus.RESTORES_ALL),
        ([PASS] * 5 + [FAIL], RollbackStatus.BREAKS_RULES),
        ([UNKNOWN] * 5 + [FAIL], RollbackStatus.BREAKS_RULES),
        ([PASS] * 5 + [UNKNOWN], RollbackStatus.UNKNOWN),
    ],
)
def test_rollback_status(verdicts: list[Verdict], status: RollbackStatus) -> None:
    assert rollback_status(verdicts) == status


@given(st.lists(st.sampled_from(list(Verdict)), min_size=6, max_size=6))
def test_rollback_status_matches_the_result_format_rule(verdicts: list[Verdict]) -> None:
    status = rollback_status(verdicts)
    rules = [
        {"rule": rule, "verdict": verdict, "reason": "r"}
        for rule, verdict in zip(RULE_IDS, verdicts, strict=True)
    ]
    assert Rollback.model_validate({"status": status, "rules": rules}).status == status


# ---------------------------------------------------------------- properties

_EXPECTS = st.sampled_from(list(Expect))
_STATUS = st.sampled_from(list(CheckStatus))
_CHECKS = st.tuples(_STATUS, _STATUS, _STATUS)
# Real gate reasons are already plain text (gate.py); any printable reason is enough here.
_PRINTABLE = st.characters(min_codepoint=0x20, max_codepoint=0x7E)
_REASONS = st.none() | st.text(_PRINTABLE, min_size=1, max_size=40).map(lambda t: "C9: " + t)


@st.composite
def _any_gate(draw: st.DrawFn) -> GateResult:
    """Any gate result, consistent or not, including ones the real gate never gives."""
    checks = draw(_CHECKS)
    coverage = draw(st.sampled_from([_full_coverage(), _partial_coverage()]))
    rule = draw(st.sampled_from([R1, R1, R1, RuleId.R2]))
    return _gate(checks, draw(_REASONS), rule, coverage)


@given(_EXPECTS, st.booleans(), st.booleans(), _any_gate())
def test_changetwin_never_passes_when_a_gate_check_fails(
    expect: Expect, old_ok: bool, new_ok: bool, gate: GateResult
) -> None:
    """The core anti-false-PASS property: a PASS or FAIL needs C1, C2 and C3 all 'pass'."""
    traffic = _traffic(expect, old_ok, new_ok)
    try:
        result = verdict_changetwin(traffic, gate)
    except GateError:
        return
    if result.verdict != UNKNOWN:
        assert gate.checks.statuses() == (P, P, P)
        assert gate.reason is None
        assert result.verdict == traffic.verdict
    if CheckStatus.FAIL in gate.checks.statuses():
        assert result.verdict == UNKNOWN
        assert result.reason == gate.reason


@given(_EXPECTS, st.booleans(), st.booleans(), _any_gate())
def test_rollback_is_unknown_exactly_when_the_forward_gate_fails(
    expect: Expect, old_ok: bool, new_ok: bool, gate: GateResult
) -> None:
    traffic = _traffic(expect, old_ok, new_ok)
    try:
        forward = verdict_changetwin(traffic, gate)
    except GateError:
        with pytest.raises(GateError):
            rollback_rule(traffic, gate)
        return
    back = rollback_rule(traffic, gate)
    assert (back.verdict == UNKNOWN) == (forward.verdict == UNKNOWN)
    assert (back.verdict == UNKNOWN) == (CheckStatus.FAIL in gate.checks.statuses())
    if back.verdict != UNKNOWN:
        assert back.verdict == batfish_verdict(expect, new_ok, old_ok)


@given(_EXPECTS, st.booleans(), st.booleans())
def test_the_three_workflows_agree_when_the_gate_passes_and_nothing_is_noisy(
    expect: Expect, old_ok: bool, new_ok: bool
) -> None:
    traffic = _traffic(expect, old_ok, new_ok)
    verdicts = {
        verdict_batfish_only(traffic).verdict,
        verdict_any_warning(traffic, CLEAN).verdict,
        verdict_changetwin(traffic, _gate()).verdict,
    }
    assert verdicts == {traffic.verdict}


@given(_EXPECTS, st.booleans(), st.booleans())
def test_batfish_only_never_answers_unknown(expect: Expect, old_ok: bool, new_ok: bool) -> None:
    assert verdict_batfish_only(_traffic(expect, old_ok, new_ok)).verdict != UNKNOWN


@given(
    st.lists(st.text(max_size=200), max_size=12),
    st.lists(st.text(max_size=60), min_size=12, max_size=12),
    st.integers(min_value=0, max_value=10_000),
)
def test_every_reason_is_plain_text_within_the_limit(
    names: list[str], statuses: list[str], warnings: int
) -> None:
    files = tuple(
        FileStatus(name, status, "X", ()) for name, status in zip(names, statuses, strict=False)
    )
    facts = _snapshot(NEW, files=files)
    noise = (CLEAN[0], dataclasses.replace(snapshot_noise(facts, NEW), warnings=warnings))
    for expect in Expect:
        traffic = _traffic(expect, True, False)
        reasons = [
            verdict_any_warning(traffic, noise).reason,
            verdict_batfish_only(traffic).reason,
            verdict_changetwin(traffic, _gate()).reason,
            rollback_rule(traffic, _gate()).reason,
        ]
        for reason in reasons:
            assert REASON.validate_python(reason) == reason


# ---------------------------------------------------------------- demo cases (saved evidence)


@cache
def _demo_gates(case: str) -> Mapping[RuleId, GateResult]:
    folder = CASES / "demo" / case
    inputs = load_case_inputs(folder, base=CASES)
    facts = load_evidence_facts(EVIDENCE / case)
    views = [
        SnapshotView(
            snapshot,
            facts.snapshot(snapshot.value),
            read_snapshot(folder / snapshot.value),
            dependency_sets(
                inputs.inventory(snapshot),
                inputs.rules,
                read_configs(folder / snapshot.value, base=CASES).texts,
            ),
        )
        for snapshot in SNAPSHOT_ORDER
    ]
    return evaluate_gate(RULE_IDS, views)


@cache
def _demo(case: str, workflow: Workflow) -> tuple[RuleVerdict, ...]:
    rules = load_case_inputs(CASES / "demo" / case, base=CASES).rules
    return decide(workflow, rules, load_evidence_facts(EVIDENCE / case), _demo_gates(case))


# PHASE-2.md task 14: the R1 table drafted before any run and confirmed by the lead.
R1_TABLE = {
    "case1": (PASS, PASS, UNKNOWN, "C1: "),
    "case2": (PASS, PASS, UNKNOWN, "C2: "),
    "case3": (PASS, UNKNOWN, UNKNOWN, "C3: "),
    "case4": (PASS, UNKNOWN, UNKNOWN, "C3: "),
    "case5": (PASS, UNKNOWN, PASS, "C1 to C3 passed: "),
}


@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_r1_matches_the_phase_2_table(case: str) -> None:
    b1, b2, ct, prefix = R1_TABLE[case]
    assert (_demo(case, B1)[0].verdict, _demo(case, B2)[0].verdict) == (b1, b2)
    assert _demo(case, CT)[0].verdict == ct
    assert _demo(case, CT)[0].reason.startswith(prefix)


# Observed on the saved evidence (regression): every rule, R1 to R6, per workflow, and rollback.
# B1 and B2 FAIL R3, R4 and R6 in cases 1 and 2 because the missing device or link cuts the ALLOW
# traffic (FAILURE rows: INSUFFICIENT_INFO in case 1, LOOP in case 2); changetwin says UNKNOWN.
DEMO_TABLE = {
    "case1": ("PPFFPF", "PPFFPF", "UPUUUU", "UPUUUU", RollbackStatus.UNKNOWN),
    "case2": ("PPFFPF", "PPFFPF", "UPUUPU", "UPUUPU", RollbackStatus.UNKNOWN),
    "case3": ("PPPPPP", "UUUUUU", "UUPPPP", "UUPPPP", RollbackStatus.UNKNOWN),
    "case4": ("PPPPPP", "UUUUUU", "UUPPPP", "UUPPPP", RollbackStatus.UNKNOWN),
    "case5": ("PPPPPP", "UUUUUU", "PPPPUP", "PPPPUP", RollbackStatus.UNKNOWN),
}
LETTER = {"P": PASS, "F": FAIL, "U": UNKNOWN}


def _letters(verdicts: tuple[Verdict, ...]) -> str:
    return "".join(v.value[0] for v in verdicts)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_every_rule_in_every_workflow_and_the_rollback(case: str) -> None:
    b1, b2, ct, back, status = DEMO_TABLE[case]
    assert _letters(tuple(v.verdict for v in _demo(case, B1))) == b1
    assert _letters(tuple(v.verdict for v in _demo(case, B2))) == b2
    assert _letters(tuple(v.verdict for v in _demo(case, CT))) == ct
    rules = load_case_inputs(CASES / "demo" / case, base=CASES).rules
    rollback = rollback_check(rules, load_evidence_facts(EVIDENCE / case), _demo_gates(case))
    assert _letters(tuple(entry.verdict for entry in rollback.rules)) == back
    assert rollback.status == status
    for forward, entry in zip(_demo(case, CT), rollback.rules, strict=True):
        if entry.verdict == UNKNOWN:
            assert entry.reason == forward.reason


def test_demo_case_5_r5_is_unknown_because_of_the_printer_in_warning() -> None:
    r5 = _demo("case5", CT)[4]
    assert r5.rule == RuleId.R5
    assert r5.reason == (
        "C3: warning in a dependency block (new): configs/edge.cfg line 48 "
        "(ip access-list extended PRINTER_IN)"
    )


@pytest.mark.parametrize("case", CASE_NAMES)
def test_forward_verdicts_are_the_same_with_the_rollback_check_on_and_off(case: str) -> None:
    rules = load_case_inputs(CASES / "demo" / case, base=CASES).rules
    facts = load_evidence_facts(EVIDENCE / case)
    before = decide(CT, rules, facts, _demo_gates(case))
    rollback_check(rules, facts, _demo_gates(case))
    assert decide(CT, rules, facts, _demo_gates(case)) == before


def _rule_result(
    verdict: RuleVerdict,
    name: str,
    priority: int,
    *,
    protected: bool,
    dispositions: tuple[str, ...],
) -> RuleResult:
    return RuleResult(
        rule=verdict.rule,
        name=name,
        expect=verdict.traffic.expect,
        rule_priority=priority,
        protected=protected,
        verdict=verdict.verdict,
        reason=verdict.reason,
        checks=verdict.checks,
        missing_devices=verdict.missing_devices,
        missing_links=verdict.missing_links,
        related_warnings=verdict.related_warnings,
        unrelated_warnings=verdict.unrelated_warnings,
        batfish=BatfishFacts(
            old_ok=verdict.traffic.old_ok,
            new_ok=verdict.traffic.new_ok,
            dispositions=tuple(Disposition(d) for d in dispositions),
            diff_flows=0,
            diff_zones=0,
            trace_hops=0,
        ),
        priority=None,
        dependency_coverage=verdict.dependency_coverage,
    )


@pytest.mark.parametrize("workflow", list(Workflow))
@pytest.mark.parametrize("case", CASE_NAMES)
def test_demo_verdicts_fit_the_result_format(case: str, workflow: Workflow) -> None:
    """Every result-format rule holds, including the rollback consistency check (ADR 0004)."""
    inputs = load_case_inputs(CASES / "demo" / case, base=CASES)
    facts = load_evidence_facts(EVIDENCE / case)
    entries = []
    for verdict in _demo(case, workflow):
        rule = inputs.rules.by_id(verdict.rule)
        seen = {*facts.old.rule(rule.id).dispositions, *facts.new.rule(rule.id).dispositions}
        entries.append(
            _rule_result(
                verdict,
                rule.name,
                rule.priority,
                protected=rule.protected,
                dispositions=tuple(sorted(seen)),
            )
        )
    rollback = None
    if workflow == CT:
        rollback = rollback_check(inputs.rules, facts, _demo_gates(case))
    body = ResultBody(
        case_id=f"demo-{case}",
        workflow=workflow,
        change_type=ChangeType.ACL,
        tool_versions=ToolVersions(batfish_image=IMAGE, pybatfish="2026.9.17.3748"),
        rules=tuple(entries),
        rollback=rollback,
    )
    assert tuple(entry.verdict for entry in body.rules) == tuple(
        v.verdict for v in _demo(case, workflow)
    )


def test_demo_any_warning_reasons() -> None:
    assert _demo("case1", B2)[0].reason.startswith("no warning and every file PASSED: ")
    assert _demo("case3", B2)[0].reason == (
        "any_warning: 2 warning row(s) (new); file not PASSED (new): "
        "configs/edge.cfg PARTIALLY_UNRECOGNIZED"
    )
    assert _demo("case4", B2)[0].reason == "any_warning: 2 warning row(s) (new)"


# ---------------------------------------------------------------- architecture


def test_verdict_module_is_pure() -> None:
    source = (ROOT / "changetwin" / "verdict.py").read_text(encoding="utf-8")
    for forbidden in (
        "pybatfish",
        "BatfishClient",
        "eval(",
        "exec(",
        "print(",
        "open(",
        "import api",
        "import ml",
        "import web",
    ):
        assert forbidden not in source.replace("``", "")


def test_a_tab_in_batfish_text_is_escaped_for_a_reason() -> None:
    """Regression: warning text may hold a tab, a reason may not (found by the property test)."""
    files = (FileStatus("configs/a.cfg", "ODD\tSTATUS", "X", ()),)
    noise = (CLEAN[0], snapshot_noise(_snapshot(NEW, files=files), NEW))
    reason = verdict_any_warning(_traffic(DENY, False, False), noise).reason
    assert reason == r"any_warning: file not PASSED (new): configs/a.cfg ODD\x09STATUS"
    assert REASON.validate_python(reason) == reason
