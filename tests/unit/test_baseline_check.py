"""Unit tests for ``tools/baseline_check.py`` (no Batfish needed).

The Batfish answers used here are canned rows written for the tests. They exercise the decision
logic only and make no claim about what Batfish returns; the real answers are checked in
``tests/integration/test_baseline.py``.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

import pytest

from changetwin.schema import Expect, Rule, load_inventory, load_rules
from tools import baseline_check as bc
from tools.experiments.common import FlowResult, RuleFlow, TraceSummary

REPO_ROOT = Path(__file__).resolve().parents[2]
NETWORKS = REPO_ROOT / "networks"
T1_RULES = load_rules(NETWORKS / "T1" / "rules.yaml")
T1_INVENTORY = load_inventory(NETWORKS / "T1" / "inventory.json")


def row(*dispositions: str, flow: str = "f") -> FlowResult:
    """One canned reachability row with one trace per disposition."""
    return FlowResult(flow, len(dispositions), tuple(TraceSummary(d, ("x",)) for d in dispositions))


def rule(rule_id: str) -> Rule:
    """The T1 rule with this id."""
    return next(item for item in T1_RULES.rules if item.id == rule_id)


ALLOW_RULE = rule("R3")
DENY_RULE = rule("R1")


# ------------------------------------------------------------------ the ok definition


@pytest.mark.parametrize(
    ("success", "failure", "expected"),
    [
        ([], [row("DENIED_IN")], False),  # nothing got through
        ([row("DELIVERED_TO_SUBNET")], [], True),  # some traffic got through
        ([row("DELIVERED_TO_SUBNET")], [row("DENIED_IN")], True),  # any destination is enough
        ([], [], False),
    ],
)
def test_traffic_ok_deny_means_any_success_row(
    success: list[FlowResult], failure: list[FlowResult], expected: bool
) -> None:
    assert bc.traffic_ok(Expect.DENY, success, failure) is expected


@pytest.mark.parametrize(
    ("success", "failure", "expected"),
    [
        ([row("ACCEPTED")], [], True),  # every destination reachable
        ([row("ACCEPTED")], [row("DENIED_OUT")], False),  # partial ALLOW: one destination fails
        ([], [row("NO_ROUTE")], False),
        ([], [], True),  # no FAILURE row; judge_rule rejects the empty answer separately
    ],
)
def test_traffic_ok_allow_means_no_failure_row(
    success: list[FlowResult], failure: list[FlowResult], expected: bool
) -> None:
    assert bc.traffic_ok(Expect.ALLOW, success, failure) is expected


def test_allow_rule_holds_with_success_only() -> None:
    check = bc.judge_rule(ALLOW_RULE, [row("DELIVERED_TO_SUBNET")], [])
    assert check.holds
    assert check.ok
    assert check.reasons == ()
    assert (check.success_rows, check.failure_rows) == (1, 0)
    assert check.dispositions == ("DELIVERED_TO_SUBNET",)


def test_partial_allow_does_not_hold() -> None:
    """One destination reachable, another not (the R6 shape of experiment 5): not every one."""
    check = bc.judge_rule(rule("R6"), [row("ACCEPTED", flow="a")], [row("NO_ROUTE", flow="b")])
    assert not check.ok
    assert not check.holds
    assert check.reasons == ("ALLOW rule: 1 FAILURE row(s), expected none",)
    assert check.dispositions == ("ACCEPTED", "NO_ROUTE")


def test_deny_rule_holds_with_failure_only() -> None:
    check = bc.judge_rule(DENY_RULE, [], [row("DENIED_IN")])
    assert check.holds
    assert not check.ok


def test_deny_rule_with_any_success_does_not_hold() -> None:
    check = bc.judge_rule(DENY_RULE, [row("DELIVERED_TO_SUBNET")], [row("DENIED_IN")])
    assert check.ok
    assert not check.holds
    assert check.reasons == ("DENY rule: 1 SUCCESS row(s), expected none",)


@pytest.mark.parametrize("the_rule", [ALLOW_RULE, DENY_RULE])
def test_no_rows_at_all_does_not_hold(the_rule: Rule) -> None:
    check = bc.judge_rule(the_rule, [], [])
    assert not check.holds
    assert check.reasons == ("reachability returned no rows for either action",)
    assert check.dispositions == ()


def test_insufficient_info_never_holds_even_for_deny() -> None:
    """A DENY rule whose only trace is INSUFFICIENT_INFO is not proven denied."""
    check = bc.judge_rule(DENY_RULE, [], [row("INSUFFICIENT_INFO")])
    assert not check.ok
    assert check.reasons == ("a trace ends in INSUFFICIENT_INFO",)


def test_insufficient_info_adds_to_other_reasons() -> None:
    check = bc.judge_rule(ALLOW_RULE, [], [row("INSUFFICIENT_INFO", "DENIED_IN")])
    assert check.reasons == (
        "ALLOW rule: 1 FAILURE row(s), expected none",
        "a trace ends in INSUFFICIENT_INFO",
    )


# ------------------------------------------------------------------ flows, files, edges


def test_rule_flow_for_t1_rules_matches_the_experiment_flows() -> None:
    """The flows built from rules.yaml equal the hand-written flows used in experiment 4."""
    from tools.experiments.common import T1_FLOWS  # noqa: PLC0415

    built = tuple(bc.rule_flow(item, T1_INVENTORY) for item in T1_RULES.rules)
    assert built == T1_FLOWS


def test_rule_flow_all_traffic_has_no_applications() -> None:
    flow = bc.rule_flow(rule("R5"), T1_INVENTORY)
    assert flow == RuleFlow(
        "R5", "DENY", "@enter(edge[GigabitEthernet0/3])", "10.1.30.0/24", "10.1.20.0/24"
    )


def test_rule_flow_rejects_unknown_source_zone() -> None:
    other = rule("R1").model_copy(update={"src": "nowhere"})
    with pytest.raises(bc.BaselineInputError, match="source zone nowhere"):
        bc.rule_flow(other, T1_INVENTORY)


def test_device_file_problems() -> None:
    assert bc.device_file_problems(["a", "b"], ["a.cfg", "b.cfg"]) == []
    assert bc.device_file_problems(["a", "b"], ["a.cfg", "c.cfg"]) == [
        "configs/b.cfg: missing (device in inventory)",
        "configs/c.cfg: not a device in the inventory",
    ]


def test_expected_edges_lists_both_directions() -> None:
    edges = bc.expected_edges(T1_INVENTORY)
    assert len(edges) == 2 * len(T1_INVENTORY.links)
    assert (("edge", "GigabitEthernet0/0"), ("core", "GigabitEthernet0/0")) in edges
    assert (("core", "GigabitEthernet0/0"), ("edge", "GigabitEthernet0/0")) in edges


def test_compare_edges() -> None:
    expected = bc.expected_edges(T1_INVENTORY)
    assert bc.compare_edges(expected, expected) == []
    one = (("edge", "GigabitEthernet0/0"), ("core", "GigabitEthernet0/0"))
    extra = (("dc", "GigabitEthernet0/9"), ("core", "GigabitEthernet0/9"))
    problems = bc.compare_edges((expected - {one}) | {extra}, expected)
    assert problems == [
        "layer3Edges is missing edge[GigabitEthernet0/0] -> core[GigabitEthernet0/0]",
        "layer3Edges has dc[GigabitEthernet0/9] -> core[GigabitEthernet0/9], not in the inventory",
    ]


# ------------------------------------------------------------------ check_network with canned rows


class FakeBackend:
    """A :class:`tools.baseline_check.Backend` that answers from canned data."""

    def __init__(
        self,
        edges: set[bc.Edge],
        answers: dict[tuple[str, str], Sequence[FlowResult]],
        parse_rows: list[dict[str, object]] | None = None,
    ) -> None:
        self.edges = edges
        self.answers = answers
        self.parse_rows = parse_rows
        self.loaded: list[tuple[Path, str]] = []

    def load(self, folder: Path, snapshot: str) -> None:
        self.loaded.append((folder, snapshot))

    def parse_status(self, snapshot: str) -> list[dict[str, object]]:
        if self.parse_rows is not None:
            return self.parse_rows
        folder = self.loaded[-1][0]
        return [
            {"File_Name": f"configs/{path.name}", "Status": "PASSED"}
            for path in sorted((folder / "configs").glob("*.cfg"))
        ]

    def layer3_edges(self, snapshot: str) -> set[bc.Edge]:
        return self.edges

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> list[FlowResult]:
        return list(self.answers.get((flow.rule, action), ()))


def holding_answers() -> dict[tuple[str, str], Sequence[FlowResult]]:
    """Canned answers under which all six T1 rules hold."""
    answers: dict[tuple[str, str], Sequence[FlowResult]] = {}
    for item in T1_RULES.rules:
        if item.expect == Expect.DENY:
            answers[(item.id, "FAILURE")] = [row("DENIED_IN")]
        else:
            answers[(item.id, "SUCCESS")] = [row("ACCEPTED")]
    return answers


def copy_t1(tmp_path: Path) -> Path:
    """A copy of networks/T1 in a fresh networks folder; returns that networks folder."""
    networks = tmp_path / "networks"
    shutil.copytree(NETWORKS / "T1", networks / "T1")
    return networks


def test_check_network_all_hold_on_t1() -> None:
    inputs = bc.load_network(NETWORKS, "T1")
    backend = FakeBackend(bc.expected_edges(inputs.inventory), holding_answers())
    report = bc.check_network(backend, inputs)
    assert report.ok
    assert report.problems == ()
    assert [check.rule for check in report.rules] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert backend.loaded == [(inputs.folder, "baseline-t1")]
    text = bc.format_report(report)
    assert text.startswith("baseline T1:\nRule  Name")
    assert text.endswith("T1: OK")


def test_broken_t1_copy_missing_device_file_fails(tmp_path: Path) -> None:
    """Negative: a T1 copy without core.cfg fails even if every rule looked fine."""
    networks = copy_t1(tmp_path)
    (networks / "T1" / "configs" / "core.cfg").unlink()
    inputs = bc.load_network(networks, "T1")
    report = bc.check_network(
        FakeBackend(bc.expected_edges(inputs.inventory), holding_answers()), inputs
    )
    assert not report.ok
    assert report.problems == ("configs/core.cfg: missing (device in inventory)",)


def test_broken_t1_copy_inventory_link_differs_fails(tmp_path: Path) -> None:
    """Negative: the inventory names an interface the configs do not use, so the edges differ."""
    networks = copy_t1(tmp_path)
    inventory_path = networks / "T1" / "inventory.json"
    text = inventory_path.read_text(encoding="utf-8")
    broken = text.replace(
        '"b": "dc", "b_if": "GigabitEthernet0/0"', '"b": "dc", "b_if": "GigabitEthernet0/7"'
    )
    assert broken != text
    inventory_path.write_text(broken, encoding="utf-8")
    inputs = bc.load_network(networks, "T1")
    seen_by_batfish = bc.expected_edges(T1_INVENTORY)  # what the unchanged configs give
    report = bc.check_network(FakeBackend(seen_by_batfish, holding_answers()), inputs)
    assert not report.ok
    assert "layer3Edges is missing core[GigabitEthernet0/1] -> dc[GigabitEthernet0/7]" in (
        report.problems
    )


def test_broken_rule_and_parse_status_are_reported() -> None:
    inputs = bc.load_network(NETWORKS, "T1")
    answers = holding_answers()
    answers[("R1", "SUCCESS")] = [row("DELIVERED_TO_SUBNET")]
    parse_rows: list[dict[str, object]] = [
        {"File_Name": "configs/edge.cfg", "Status": "PARTIALLY_UNRECOGNIZED"}
    ]
    report = bc.check_network(
        FakeBackend(bc.expected_edges(inputs.inventory), answers, parse_rows), inputs
    )
    assert not report.ok
    assert report.problems == ("configs/edge.cfg: status PARTIALLY_UNRECOGNIZED, expected PASSED",)
    text = bc.format_report(report)
    assert "  R1: DENY rule: 1 SUCCESS row(s), expected none" in text
    assert text.endswith("T1: FAILED")


# ------------------------------------------------------------------ security: names and paths


@pytest.mark.parametrize(
    "name",
    ["..", "../T1", "T1/../T2", "T1/configs", "/etc", "C:\\Windows", "", "-T1", "T 1", "T1\n"],
)
def test_bad_network_names_are_rejected(name: str) -> None:
    with pytest.raises(bc.BaselineInputError, match="must match"):
        bc.resolve_network_dir(NETWORKS, name)


def test_missing_network_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(bc.BaselineInputError, match="does not exist"):
        bc.resolve_network_dir(tmp_path, "T1")


def test_network_without_configs_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "T1").mkdir()
    with pytest.raises(bc.BaselineInputError, match="no configs/"):
        bc.resolve_network_dir(tmp_path, "T1")


def test_resolved_folder_is_a_direct_child_of_the_networks_folder() -> None:
    folder = bc.resolve_network_dir(NETWORKS, "T2")
    assert folder.parent == NETWORKS.resolve()


def test_link_escaping_the_networks_folder_is_rejected(tmp_path: Path) -> None:
    """A network folder that is a link to somewhere else is refused (zip-slip style escape)."""
    outside = tmp_path / "outside"
    shutil.copytree(NETWORKS / "T1", outside)
    networks = tmp_path / "networks"
    networks.mkdir()
    try:
        (networks / "T1").symlink_to(outside, target_is_directory=True)
    except OSError:
        # Windows without the symlink privilege: use a directory junction instead.
        import _winapi  # noqa: PLC0415

        _winapi.CreateJunction(str(outside), str(networks / "T1"))
    with pytest.raises(bc.BaselineInputError, match="outside"):
        bc.resolve_network_dir(networks, "T1")


def test_topology_must_match_the_folder(tmp_path: Path) -> None:
    networks = tmp_path / "networks"
    shutil.copytree(NETWORKS / "T1", networks / "T2")
    with pytest.raises(bc.BaselineInputError, match="same topology"):
        bc.load_network(networks, "T2")


def test_invalid_rules_file_is_an_input_error(tmp_path: Path) -> None:
    networks = copy_t1(tmp_path)
    (networks / "T1" / "rules.yaml").write_text("topology: T1\nrules: []\n", encoding="utf-8")
    with pytest.raises(bc.BaselineInputError, match="T1: "):
        bc.load_network(networks, "T1")


# ------------------------------------------------------------------ main


def test_main_rejects_bad_input_before_contacting_batfish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never(*args: object) -> list[bc.NetworkReport]:
        raise AssertionError("Batfish must not be contacted")

    monkeypatch.setattr(bc, "_run_with_batfish", never)
    assert bc.main(["../T1"]) == bc.EXIT_BAD_INPUT
    assert bc.main(["T1", "--network-prefix", "bad prefix"]) == bc.EXIT_BAD_INPUT


def test_main_exit_codes(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    inputs = bc.load_network(NETWORKS, "T1")
    good = bc.check_network(
        FakeBackend(bc.expected_edges(inputs.inventory), holding_answers()), inputs
    )
    bad = bc.NetworkReport("T1", ("configs/core.cfg: missing (device in inventory)",), good.rules)

    calls: list[tuple[list[str], str, int, str]] = []

    def fake_run(
        items: Sequence[bc.NetworkInputs], host: str, port: int, prefix: str
    ) -> list[bc.NetworkReport]:
        calls.append(([item.name for item in items], host, port, prefix))
        return [good]

    monkeypatch.setattr(bc, "_run_with_batfish", fake_run)
    caplog.set_level("INFO", logger="changetwin.tools.baseline_check")
    assert bc.main([]) == bc.EXIT_OK
    assert calls[-1] == (["T1", "T2", "T3"], "127.0.0.1", 9996, "changetwin-baseline")
    assert "baseline: OK, all rules hold in T1" in caplog.text
    assert "T1: OK" in caplog.text

    monkeypatch.setattr(bc, "_run_with_batfish", lambda *args: [bad])
    assert bc.main(["T1"]) == bc.EXIT_FAILED
    assert "baseline: FAILED in T1" in caplog.text

    def unreachable(*args: object) -> list[bc.NetworkReport]:
        raise bc.BatfishServiceError("Batfish at 127.0.0.1:9996 failed: refused")

    monkeypatch.setattr(bc, "_run_with_batfish", unreachable)
    assert bc.main(["T1"]) == bc.EXIT_SERVICE_ERROR
