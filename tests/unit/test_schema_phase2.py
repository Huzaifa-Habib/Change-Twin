"""Tests for the Phase 2 result-format changes in changetwin.schema (Phase 2 task 5).

Covers the models and rules of ADRs 0004 (``MIXED``), 0006 and 0012 (``root_cause``), 0007
(``unintended_impact``) and 0013 items 4, 8 and 9 (``rollback``, ``dependency_coverage``,
``lint``). Every rule has a rejecting test and an accepting test. Valid inputs start from the
committed examples ``docs/schemas/examples/result.json`` (a ``changetwin`` UNKNOWN case) and
``result-fail.json`` (a ``changetwin`` FAIL case) and are changed one field at a time.
The values are illustrative: they are not Batfish output.
"""

from __future__ import annotations

import ast
import copy
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from changetwin.errors import SchemaError
from changetwin.schema import (
    MAX_IMPACT_FLOWS,
    MAX_PATH_HOPS,
    RULE_IDS,
    DependencyCoverage,
    Disposition,
    Expect,
    LintCode,
    LintFinding,
    Result,
    ResultBody,
    Rollback,
    RollbackStatus,
    Verdict,
    check_result_against_rules,
    check_result_complete,
    json_schema,
    load_result,
    load_rules,
)

ROOT = Path(__file__).parents[2]
SCHEMA_DIR = ROOT / "docs" / "schemas"
EXAMPLES = SCHEMA_DIR / "examples"
PHASE_0_RESULT = Path(__file__).parent / "data" / "phase-0-result.json"
RESULT_EXAMPLES = ("result.json", "result-fail.json")

Data = dict[str, Any]
Mutation = Callable[[Data], None]

VALIDATOR = jsonschema.Draft202012Validator(
    json_schema(Result), format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
)
PROPERTY_SETTINGS = settings(suppress_health_check=[HealthCheck.too_slow])


def read_json(path: Path) -> Data:
    data: Data = json.loads(path.read_text(encoding="utf-8"))
    return data


def unknown_result() -> Data:
    """The UNKNOWN example: core.cfg missing, C1 fails for every rule."""
    return read_json(EXAMPLES / "result.json")


def fail_result() -> Data:
    """The FAIL example: R1 FAIL with a root cause, every other rule PASS."""
    return read_json(EXAMPLES / "result-fail.json")


def messages(exc: ValidationError) -> str:
    return " | ".join(
        ".".join(str(part) for part in error["loc"]) + ": " + str(error["msg"])
        for error in exc.errors()
    )


def assert_rejected(data: Data, fragment: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Result.model_validate(data)
    assert fragment in messages(caught.value), messages(caught.value)


def _rule(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index].update(changes)

    return apply


def _at(path: str, value: Any) -> Mutation:
    """Set a value by a dotted path; list indexes are numbers (``rules.0.root_cause.fix``)."""

    def apply(data: Data) -> None:
        *parents, last = path.split(".")
        node: Any = data
        for part in parents:
            node = node[int(part)] if isinstance(node, list) else node[part]
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value

    return apply


def _top(**changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data.update(changes)

    return apply


def _baseline(workflow: str) -> Mutation:
    """A baseline workflow: gate skipped, no ranking, no Phase 2 sections."""

    def apply(data: Data) -> None:
        data["workflow"] = workflow
        for key in ("rollback", "unintended_impact", "lint", "rollout", "lint_incomplete"):
            data[key] = None
        for entry in data["rules"]:
            entry["checks"] = {"C1": "skipped", "C2": "skipped", "C3": "skipped"}
            entry["priority"] = None
            entry["root_cause"] = None
            entry["dependency_coverage"] = None
            entry["fix_hint"] = None

    return apply


def _root_cause(data: Data) -> Data:
    root: Data = data["rules"][0]["root_cause"]
    return root


def _impact_flow(index: int, dst: str, covered_by: str | None = None) -> Data:
    """A changed flow guest -> payroll with a distinct source address."""
    return {
        "flow": {
            "src_ip": f"10.1.10.{index}",
            "dst_ip": dst,
            "protocol": "TCP",
            "dst_port": 443,
            "start_location": "@enter(edge[GigabitEthernet0/1])",
        },
        "src_zone": "guest",
        "dst_zone": "payroll",
        "direction": "newly_allowed",
        "old_dispositions": ["DENIED_IN"],
        "new_dispositions": ["DELIVERED_TO_SUBNET"],
        "covered_by": covered_by,
    }


def _impact(status: str, listed: int, found: int, reason: str | None = None) -> Mutation:
    def apply(data: Data) -> None:
        data["unintended_impact"] = {
            "status": status,
            "status_reason": reason,
            "flows_found": found,
            "flows": [_impact_flow(index + 1, "10.1.200.10") for index in range(listed)],
            "groups": (
                [
                    {
                        "src_zone": "guest",
                        "dst_zone": "payroll",
                        "direction": "newly_allowed",
                        "count": found,
                    }
                ]
                if found
                else []
            ),
        }

    return apply


def _lint(**changes: Any) -> Data:
    finding: Data = copy.deepcopy(fail_result()["lint"][0])
    finding.update(changes)
    return finding


def _coverage(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index]["dependency_coverage"].update(changes)

    return apply


def _apply(data: Data, *mutations: Mutation) -> Data:
    for mutate in mutations:
        mutate(data)
    return data


# ================================================================ examples and compatibility


@pytest.mark.parametrize("name", RESULT_EXAMPLES)
def test_example_passes_model_and_exported_schema(name: str) -> None:
    data = read_json(EXAMPLES / name)
    assert [error.message for error in VALIDATOR.iter_errors(data)] == []
    committed = json.loads((SCHEMA_DIR / "result.schema.json").read_text(encoding="utf-8"))
    assert committed == json_schema(Result)
    Result.model_validate(data)


@pytest.mark.parametrize("name", RESULT_EXAMPLES)
def test_example_round_trips_without_loss(name: str) -> None:
    # Every field and value survives load -> dump; only the key order may differ.
    path = EXAMPLES / name
    result = load_result(path)
    assert result.model_dump(mode="json") == read_json(path)
    assert Result.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("name", RESULT_EXAMPLES)
def test_examples_match_rules_and_are_complete(name: str) -> None:
    result = load_result(EXAMPLES / name)
    check_result_against_rules(result, load_rules(EXAMPLES / "rules.yaml"))
    check_result_complete(result)


def test_web_copy_of_the_example_is_identical() -> None:
    web_copy = ROOT / "web" / "public" / "examples" / "result.json"
    assert web_copy.read_bytes() == (EXAMPLES / "result.json").read_bytes()


def test_phase_0_result_still_loads_with_every_new_field_empty() -> None:
    result = load_result(PHASE_0_RESULT)
    assert (result.rollback, result.unintended_impact, result.lint) == (None, None, None)
    assert all(entry.root_cause is None for entry in result.rules)
    assert all(entry.dependency_coverage is None for entry in result.rules)
    assert [error.message for error in VALIDATOR.iter_errors(read_json(PHASE_0_RESULT))] == []
    # Dumping fills the new fields with null; loading that again gives the same result.
    assert Result.model_validate_json(result.model_dump_json()) == result


def test_phase_0_result_is_not_complete() -> None:
    with pytest.raises(SchemaError) as caught:
        check_result_complete(load_result(PHASE_0_RESULT))
    message = str(caught.value)
    for part in ("rollback", "unintended_impact", "lint", "rules[5].dependency_coverage"):
        assert part in message


def test_baseline_results_are_complete_without_phase_2_sections() -> None:
    data = _apply(fail_result(), _baseline("batfish_only"))
    check_result_complete(Result.model_validate(data))


def test_result_body_still_excludes_only_the_volatile_fields() -> None:
    new_fields = {"rollback", "unintended_impact", "lint"}
    assert new_fields <= set(ResultBody.model_fields)
    assert not {"root_cause", "dependency_coverage"} & set(ResultBody.model_fields)


def test_new_fields_are_optional_in_the_exported_schema() -> None:
    schema = json_schema(Result)
    assert not {"rollback", "unintended_impact", "lint"} & set(schema["required"])
    rule = schema["$defs"]["RuleResult"]
    assert not {"root_cause", "dependency_coverage"} & set(rule["required"])


# ================================================================ rejections

# (name, base factory, mutation, expected fragment)
REJECTS: list[tuple[str, Callable[[], Data], Mutation, str]] = [
    # root_cause (ADRs 0006, 0012)
    (
        "changetwin FAIL without root_cause",
        fail_result,
        _rule(0, root_cause=None),
        "a changetwin FAIL needs a root_cause",
    ),
    (
        "changetwin FAIL with root_cause left out",
        fail_result,
        lambda d: d["rules"][0].pop("root_cause"),
        "a changetwin FAIL needs a root_cause",
    ),
    (
        "root_cause on a PASS",
        fail_result,
        lambda d: d["rules"][1].update(root_cause=_root_cause(d)),
        "root_cause is set only for a changetwin FAIL",
    ),
    (
        "root_cause on an UNKNOWN",
        unknown_result,
        _rule(0, root_cause=_root_cause(fail_result())),
        "root_cause is set only for a changetwin FAIL",
    ),
    (
        "root_cause on a batfish_only FAIL",
        lambda: _apply(fail_result(), _baseline("batfish_only")),
        _rule(0, root_cause=_root_cause(fail_result())),
        "root_cause is set only for a changetwin FAIL",
    ),
    (
        "neither responsible nor not_found_reason",
        fail_result,
        _at("rules.0.root_cause.responsible", None),
        "exactly one of 'responsible' or 'not_found_reason'",
    ),
    (
        "both responsible and not_found_reason",
        fail_result,
        _at("rules.0.root_cause.not_found_reason", "no ACL line matched"),
        "exactly one of 'responsible' or 'not_found_reason'",
    ),
    (
        "fix without a responsible line",
        fail_result,
        lambda d: _root_cause(d).update(responsible=None, not_found_reason="no line found"),
        "a fix needs a responsible line",
    ),
    (
        "fix on another device",
        fail_result,
        _at("rules.0.root_cause.fix.device", "core"),
        "a fix must edit the device and file of the responsible line",
    ),
    (
        "fix on another file",
        fail_result,
        _at("rules.0.root_cause.fix.file", "configs/core.cfg"),
        "a fix must edit the device and file of the responsible line",
    ),
    ("empty old path", fail_result, _at("rules.0.root_cause.old_path", []), "at least 1 item"),
    (
        "path too long",
        fail_result,
        lambda d: _root_cause(d).update(new_path=_root_cause(d)["new_path"][:1] * 65),
        f"at most {MAX_PATH_HOPS} items",
    ),
    (
        "unknown disposition",
        fail_result,
        _at("rules.0.root_cause.new_disposition", "DROPPED"),
        "new_disposition",
    ),
    (
        "added line with an old line number",
        fail_result,
        _at("rules.0.root_cause.responsible.old_line", 12),
        "a line that is added needs old_line null",
    ),
    (
        "removed line with a new line number",
        fail_result,
        _at("rules.0.root_cause.responsible.change", "removed"),
        "a line that is removed needs old_line set",
    ),
    (
        "changed line without an old line number",
        fail_result,
        _at("rules.0.root_cause.responsible.change", "changed"),
        "a line that is changed needs old_line set",
    ),
    (
        "unknown responsible kind",
        fail_result,
        _at("rules.0.root_cause.responsible.kind", "NAT"),
        "kind",
    ),
    (
        "responsible text with a newline",
        fail_result,
        _at("rules.0.root_cause.responsible.text", "permit\nip any any"),
        "should match pattern",
    ),
    (
        "responsible file outside configs",
        fail_result,
        _at("rules.0.root_cause.responsible.file", "../edge.cfg"),
        "should match pattern",
    ),
    (
        "responsible line 0",
        fail_result,
        _at("rules.0.root_cause.responsible.new_line", 0),
        "greater than or equal to 1",
    ),
    (
        "not_verified fix without a reason",
        fail_result,
        _at("rules.0.root_cause.fix.status", "not_verified"),
        "a fix that is not_verified needs a status_reason",
    ),
    ("fix without lines", fail_result, _at("rules.0.root_cause.fix.lines", []), "at least 1"),
    (
        "fix with too many lines",
        fail_result,
        _at("rules.0.root_cause.fix.lines", [" permit ip any any"] * 65),
        "at most 64 items",
    ),
    (
        "unknown fix action",
        fail_result,
        _at("rules.0.root_cause.fix.action", "apply_now"),
        "action",
    ),
    ("unknown fix status", fail_result, _at("rules.0.root_cause.fix.status", "maybe"), "status"),
    (
        "flow with a bad address",
        fail_result,
        _at("rules.0.root_cause.flow.src_ip", "10.1.10.300"),
        "IPv4",
    ),
    (
        "flow port too large",
        fail_result,
        _at("rules.0.root_cause.flow.dst_port", 70000),
        "less than or equal to 65535",
    ),
    (
        "flow port as text",
        fail_result,
        _at("rules.0.root_cause.flow.dst_port", "443"),
        "valid integer",
    ),
    (
        "flow protocol in lower case",
        fail_result,
        _at("rules.0.root_cause.flow.protocol", "tcp"),
        "should match pattern",
    ),
    (
        "flow start location with a newline",
        fail_result,
        _at("rules.0.root_cause.flow.start_location", "edge\n[x]"),
        "should match pattern",
    ),
    (
        "hop action in lower case",
        fail_result,
        _at("rules.0.root_cause.new_path.0.action", "forwarded"),
        "should match pattern",
    ),
    (
        "hop filter with a space",
        fail_result,
        _at("rules.0.root_cause.new_path.0.filter", "GUEST IN"),
        "should match pattern",
    ),
    (
        "hop with an abbreviated interface",
        fail_result,
        _at("rules.0.root_cause.new_path.0.in_interface", "Gi0/1"),
        "should match pattern",
    ),
    (
        "hop device in upper case",
        fail_result,
        _at("rules.0.root_cause.new_path.0.device", "EDGE"),
        "should match pattern",
    ),
    (
        "extra root_cause field",
        fail_result,
        _at("rules.0.root_cause.html", "<b>x</b>"),
        "Extra inputs are not permitted",
    ),
    # dependency_coverage (ADR 0013 item 8)
    (
        "PASS with coverage below 1",
        unknown_result,
        lambda d: d["rules"][0].update(
            verdict="PASS",
            checks={"C1": "pass", "C2": "pass", "C3": "pass"},
            missing_devices=[],
            batfish={**d["rules"][0]["batfish"], "dispositions": ["DENIED_IN"]},
        ),
        "PASS needs dependency_coverage ratio 1",
    ),
    (
        "FAIL with coverage below 1",
        fail_result,
        lambda d: d["rules"][0].update(
            dependency_coverage=unknown_result()["rules"][0]["dependency_coverage"]
        ),
        "FAIL needs dependency_coverage ratio 1",
    ),
    (
        "coverage in a baseline workflow",
        lambda: _apply(fail_result(), _baseline("any_warning")),
        _rule(1, dependency_coverage=fail_result()["rules"][1]["dependency_coverage"]),
        "dependency_coverage is set only in the changetwin workflow",
    ),
    (
        "ratio not rounded as specified",
        unknown_result,
        _coverage(0, ratio=0.63),
        "ratio must be 5/8 rounded to four places",
    ),
    ("ratio above 1", fail_result, _coverage(0, ratio=1.5), "less than or equal to 1"),
    ("ratio as text", fail_result, _coverage(0, ratio="1"), "valid number"),
    (
        "ok larger than total",
        fail_result,
        _coverage(0, devices={"ok": 4, "total": 3, "missing": []}),
        "ok (4) is larger than total (3)",
    ),
    (
        "missing list does not match the gap",
        fail_result,
        _coverage(0, devices={"ok": 2, "total": 3, "missing": []}),
        "missing must list exactly total - ok = 1 items",
    ),
    (
        "missing devices unsorted",
        unknown_result,
        _coverage(5, devices={"ok": 3, "total": 5, "missing": ["edge", "core"]}),
        "missing must be sorted",
    ),
    (
        "not-understood blocks repeated",
        fail_result,
        _coverage(
            0,
            blocks={
                "ok": 1,
                "total": 3,
                "not_understood": [{"device": "edge", "block": "router ospf 1"}] * 2,
            },
        ),
        "not_understood must be sorted and listed once each",
    ),
    (
        "empty dependency set",
        fail_result,
        _coverage(
            0,
            devices={"ok": 0, "total": 0, "missing": []},
            links={"ok": 0, "total": 0, "missing": []},
            blocks={"ok": 0, "total": 0, "not_understood": []},
        ),
        "a dependency set holds at least one item",
    ),
    # rollback (ADR 0013 item 4)
    (
        "rollback in a baseline workflow",
        lambda: _apply(fail_result(), _baseline("batfish_only")),
        _top(rollback=fail_result()["rollback"]),
        "rollback is set only in the changetwin workflow",
    ),
    (
        "rollback status does not match the verdicts",
        fail_result,
        _at("rollback.status", "unknown"),
        "rollback status must be restores_all",
    ),
    (
        "rollback rules out of order",
        fail_result,
        lambda d: d["rollback"]["rules"].reverse(),
        "rollback rules must be R1 to R6 in order",
    ),
    (
        "rollback with five rules",
        fail_result,
        lambda d: d["rollback"]["rules"].pop(),
        "at least 6 items",
    ),
    (
        "rollback UNKNOWN for a forward PASS",
        fail_result,
        lambda d: d["rollback"].update(
            status="unknown",
            rules=[
                {**d["rollback"]["rules"][0], "verdict": "UNKNOWN"},
                *d["rollback"]["rules"][1:],
            ],
        ),
        "UNKNOWN exactly when the forward verdict is UNKNOWN",
    ),
    (
        "rollback PASS for a forward UNKNOWN",
        unknown_result,
        lambda d: d["rollback"]["rules"][0].update(verdict="PASS"),
        "UNKNOWN exactly when the forward verdict is UNKNOWN",
    ),
    (
        "rollback verdict contradicts the swapped facts",
        fail_result,
        lambda d: d["rollback"].update(
            status="breaks_rules",
            rules=[{**d["rollback"]["rules"][0], "verdict": "FAIL"}, *d["rollback"]["rules"][1:]],
        ),
        "contradicts the swapped Batfish facts",
    ),
    (
        "unknown rollback status",
        fail_result,
        _at("rollback.status", "partial"),
        "status",
    ),
    # unintended_impact (ADR 0007)
    (
        "impact in a baseline workflow",
        lambda: _apply(fail_result(), _baseline("any_warning")),
        _top(unintended_impact=fail_result()["unintended_impact"]),
        "unintended_impact is set only in the changetwin workflow",
    ),
    (
        "impact complete although the gate failed",
        unknown_result,
        _impact("complete", 0, 0),
        "a failed gate check needs status incomplete_input",
    ),
    (
        "impact capped although the gate failed",
        unknown_result,
        _impact("capped", MAX_IMPACT_FLOWS, 60),
        "a failed gate check needs status incomplete_input",
    ),
    (
        "more than 50 flows listed",
        fail_result,
        _impact("capped", MAX_IMPACT_FLOWS + 1, 60),
        f"at most {MAX_IMPACT_FLOWS} items",
    ),
    (
        "complete but not every flow listed",
        fail_result,
        _impact("complete", 2, 3),
        "status complete needs every found flow listed",
    ),
    (
        "capped with fewer than 50 flows",
        fail_result,
        _impact("capped", 10, 60),
        "status capped needs 50 flows listed and more found",
    ),
    (
        "capped with nothing more found",
        fail_result,
        _impact("capped", MAX_IMPACT_FLOWS, MAX_IMPACT_FLOWS),
        "status capped needs 50 flows listed and more found",
    ),
    (
        "more flows listed than found",
        fail_result,
        lambda d: d["unintended_impact"].update(
            flows_found=1, groups=[{**d["unintended_impact"]["groups"][0], "count": 1}]
        ),
        "2 flows listed but flows_found is 1",
    ),
    (
        "timed out with flows",
        fail_result,
        _impact("timed_out", 1, 1, reason="timed out after 120 s"),
        "status timed_out lists and counts no flows",
    ),
    (
        "timed out without a reason",
        fail_result,
        _impact("timed_out", 0, 0),
        "status timed_out needs a status_reason",
    ),
    (
        "error without a reason",
        fail_result,
        _impact("error", 0, 0),
        "status error needs a status_reason",
    ),
    (
        "incomplete input without a reason",
        unknown_result,
        _at("unintended_impact.status_reason", None),
        "status incomplete_input needs a status_reason",
    ),
    (
        "flows unsorted",
        fail_result,
        lambda d: d["unintended_impact"]["flows"].reverse(),
        "flows must be sorted and listed once each",
    ),
    (
        "flow listed twice",
        fail_result,
        lambda d: d["unintended_impact"]["flows"].__setitem__(
            1, d["unintended_impact"]["flows"][0]
        ),
        "flows must be sorted and listed once each",
    ),
    (
        "group counts do not add up",
        fail_result,
        _at("unintended_impact.groups.0.count", 3),
        "the group counts must add up to flows_found",
    ),
    (
        "listed flow without its group",
        fail_result,
        _at("unintended_impact.groups.0.direction", "newly_blocked"),
        "every listed flow needs its group in groups",
    ),
    (
        "groups unsorted",
        fail_result,
        _at(
            "unintended_impact.groups",
            [
                {"src_zone": "staff", "dst_zone": None, "direction": "newly_allowed", "count": 1},
                {
                    "src_zone": "guest",
                    "dst_zone": "payroll",
                    "direction": "newly_allowed",
                    "count": 1,
                },
            ],
        ),
        "groups must be sorted and listed once each",
    ),
    (
        "group count 0",
        fail_result,
        _at("unintended_impact.groups.0.count", 0),
        "greater than or equal to 1",
    ),
    (
        "impact dispositions unsorted",
        fail_result,
        _at("unintended_impact.flows.0.new_dispositions", ["DENIED_IN", "DELIVERED_TO_SUBNET"]),
        "new_dispositions must be sorted and listed once each",
    ),
    (
        "impact flow without dispositions",
        fail_result,
        _at("unintended_impact.flows.0.old_dispositions", []),
        "at least 1 item",
    ),
    (
        "impact flow covered by an unknown rule",
        fail_result,
        _at("unintended_impact.flows.0.covered_by", "R7"),
        "covered_by",
    ),
    (
        "unknown impact status",
        fail_result,
        _at("unintended_impact.status", "partial"),
        "status",
    ),
    # lint (ADR 0013 item 9)
    (
        "lint in a baseline workflow",
        lambda: _apply(fail_result(), _baseline("batfish_only")),
        _top(lint=[]),
        "lint is set only in the changetwin workflow",
    ),
    (
        "lint unsorted",
        fail_result,
        _top(lint=[_lint(line=40), _lint(line=38)]),
        "lint must be sorted and listed once each",
    ),
    (
        "lint finding repeated",
        fail_result,
        _top(lint=[_lint(), _lint()]),
        "lint must be sorted and listed once each",
    ),
    ("unknown lint code", fail_result, _top(lint=[_lint(code="ANY_ANY")]), "code"),
    ("lint line 0", fail_result, _top(lint=[_lint(line=0)]), "greater than or equal to 1"),
    (
        "lint batfish_confirmed as text",
        fail_result,
        _top(lint=[_lint(batfish_confirmed="yes")]),
        "valid boolean",
    ),
    (
        "lint text with an escape character",
        fail_result,
        _top(lint=[_lint(text="deny ip any any\x1b[31m")]),
        "should match pattern",
    ),
    (
        "lint message empty",
        fail_result,
        _top(lint=[_lint(message="")]),
        "should match pattern",
    ),
    # change_type (ADR 0004)
    ("unknown change type", fail_result, _top(change_type="NAT"), "change_type"),
]


@pytest.mark.parametrize(
    ("factory", "mutate", "fragment"),
    [pytest.param(b, m, f, id=name) for name, b, m, f in REJECTS],
)
def test_phase_2_rules_reject(factory: Callable[[], Data], mutate: Mutation, fragment: str) -> None:
    data = factory()
    mutate(data)
    assert_rejected(data, fragment)


def _breaks_r2(data: Data) -> None:
    """R2 (ALLOW) was blocked and the change repairs it: rolling back breaks it again."""
    entry = data["rules"][1]
    entry["batfish"].update(old_ok=False, new_ok=True)
    data["rollback"]["status"] = "breaks_rules"
    data["rollback"]["rules"][1].update(verdict="FAIL", reason="rolling back blocks R2 again")


ACCEPTS: list[tuple[str, Callable[[], Data], list[Mutation]]] = [
    (
        "root cause not found, no fix",
        fail_result,
        [
            lambda d: _root_cause(d).update(
                responsible=None, fix=None, not_found_reason="no ACL line or route matched"
            )
        ],
    ),
    ("responsible line without a fix", fail_result, [_at("rules.0.root_cause.fix", None)]),
    (
        "fix not verified because it timed out",
        fail_result,
        [
            _at("rules.0.root_cause.fix.status", "not_verified"),
            _at("rules.0.root_cause.fix.status_reason", "timed out"),
        ],
    ),
    (
        "removed route restored",
        fail_result,
        [
            _at("rules.0.root_cause.responsible.kind", "ROUTE"),
            _at("rules.0.root_cause.responsible.change", "removed"),
            _at("rules.0.root_cause.responsible.old_line", 52),
            _at("rules.0.root_cause.responsible.new_line", None),
            _at("rules.0.root_cause.fix.action", "restore_route"),
        ],
    ),
    (
        "changed and unchanged lines carry both numbers",
        fail_result,
        [
            _at("rules.0.root_cause.responsible.change", "changed"),
            _at("rules.0.root_cause.responsible.old_line", 36),
        ],
    ),
    (
        "ICMP flow without a port",
        fail_result,
        [
            _at("rules.0.root_cause.flow.protocol", "ICMP"),
            _at("rules.0.root_cause.flow.dst_port", None),
        ],
    ),
    (
        "path of 64 hops",
        fail_result,
        [lambda d: _root_cause(d).update(new_path=_root_cause(d)["new_path"][:1] * 64)],
    ),
    ("rollback breaks a repaired rule", fail_result, [_breaks_r2]),
    ("impact capped at 50", fail_result, [_impact("capped", MAX_IMPACT_FLOWS, 75)]),
    (
        "impact timed out",
        fail_result,
        [_impact("timed_out", 0, 0, reason="timed out after 120 s")],
    ),
    ("impact error", fail_result, [_impact("error", 0, 0, reason="Batfish returned an error")]),
    ("impact complete and empty", fail_result, [_impact("complete", 0, 0)]),
    (
        "incomplete input with flows",
        unknown_result,
        [_impact("incomplete_input", 3, 3, reason="C1 failed for R1")],
    ),
    (
        "impact flow with unknown zones and newly blocked",
        fail_result,
        [
            _at("unintended_impact.flows.1.dst_zone", None),
            _at("unintended_impact.flows.1.direction", "newly_blocked"),
            lambda d: d["unintended_impact"].update(
                flows=list(reversed(d["unintended_impact"]["flows"])),
                groups=[
                    {
                        "src_zone": "guest",
                        "dst_zone": None,
                        "direction": "newly_blocked",
                        "count": 1,
                    },
                    {**d["unintended_impact"]["groups"][0], "count": 1},
                ],
            ),
        ],
    ),
    (
        "lint with every code, sorted",
        fail_result,
        [
            _top(
                lint=[
                    _lint(code=code.value, line=30 + index, batfish_confirmed=confirmed)
                    for index, (code, confirmed) in enumerate(
                        zip(LintCode, [None, None, True, False, None], strict=True)
                    )
                ]
            )
        ],
    ),
    ("empty lint", fail_result, [_top(lint=[])]),
    ("mixed change", fail_result, [_top(change_type="MIXED")]),
    (
        "UNKNOWN with full coverage (C1 failed on an INSUFFICIENT_INFO trace)",
        unknown_result,
        [
            lambda d: d["rules"][1].update(
                dependency_coverage=fail_result()["rules"][1]["dependency_coverage"],
                missing_devices=[],
                # Phase 3: the hint names no missing device, only the INSUFFICIENT_INFO trace.
                fix_hint={
                    **d["rules"][1]["fix_hint"],
                    "devices": [],
                    "insufficient_info": True,
                },
            )
        ],
    ),
    (
        "changetwin result without any Phase 2 section (before Phase 2)",
        unknown_result,
        [
            _top(rollback=None, unintended_impact=None, lint=None),
            *[_rule(i, dependency_coverage=None) for i in range(6)],
        ],
    ),
    ("baseline FAIL without root cause", fail_result, [_baseline("batfish_only")]),
]


@pytest.mark.parametrize(
    ("factory", "mutations"),
    [pytest.param(b, m, id=name) for name, b, m in ACCEPTS],
)
def test_phase_2_rules_accept(factory: Callable[[], Data], mutations: list[Mutation]) -> None:
    data = _apply(factory(), *mutations)
    result = Result.model_validate(data)
    assert [
        error.message for error in VALIDATOR.iter_errors(json.loads(result.model_dump_json()))
    ] == []


def test_new_models_are_frozen() -> None:
    result = Result.model_validate(fail_result())
    root = result.rules[0].root_cause
    assert root is not None
    with pytest.raises(ValidationError, match="frozen"):
        root.flow.dst_port = 22  # type: ignore[misc]


def test_loader_reports_a_missing_root_cause_as_schema_error(tmp_path: Path) -> None:
    data = _apply(fail_result(), _rule(0, root_cause=None))
    path = tmp_path / "result.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SchemaError, match="a changetwin FAIL needs a root_cause"):
        load_result(path)


# ================================================================ property tests

COUNTS = st.integers(0, 6)


@st.composite
def coverages(draw: st.DrawFn, *, full: bool) -> Data:
    """A valid dependency coverage; ``full`` gives one with nothing missing (ratio 1)."""
    device_names = sorted(
        set(draw(st.lists(st.from_regex(r"[a-z][a-z0-9]{0,6}", fullmatch=True), max_size=4)))
    )
    devices_total = draw(st.integers(1, 8)) + (0 if full else len(device_names))
    missing = [] if full else device_names
    blocks_total = draw(COUNTS)
    links_total = draw(COUNTS)
    ok = devices_total - len(missing) + blocks_total + links_total
    total = devices_total + blocks_total + links_total
    return {
        "devices": {"ok": devices_total - len(missing), "total": devices_total, "missing": missing},
        "links": {"ok": links_total, "total": links_total, "missing": []},
        "blocks": {"ok": blocks_total, "total": blocks_total, "not_understood": []},
        "ratio": round(ok / total, 4),
    }


@given(coverages(full=False))
@PROPERTY_SETTINGS
def test_coverage_ratio_is_a_share_and_is_one_only_when_nothing_is_missing(data: Data) -> None:
    coverage = DependencyCoverage.model_validate(data)
    assert 0 <= coverage.ratio <= 1
    assert (coverage.ratio == 1) == (not coverage.devices.missing)


@given(st.lists(st.sampled_from(Verdict), min_size=6, max_size=6), st.sampled_from(RollbackStatus))
@PROPERTY_SETTINGS
def test_exactly_one_rollback_status_fits_any_verdicts(
    verdicts: list[Verdict], status: RollbackStatus
) -> None:
    data = {
        "status": status,
        "rules": [
            {"rule": rule, "verdict": verdict, "reason": "x"}
            for rule, verdict in zip(RULE_IDS, verdicts, strict=True)
        ],
    }
    if Verdict.FAIL in verdicts:
        expected = RollbackStatus.BREAKS_RULES
    elif Verdict.UNKNOWN in verdicts:
        expected = RollbackStatus.UNKNOWN
    else:
        expected = RollbackStatus.RESTORES_ALL
    if status == expected:
        Rollback.model_validate(data)
    else:
        with pytest.raises(ValidationError, match="rollback status must be"):
            Rollback.model_validate(data)


LINT_FINDINGS = st.builds(
    lambda code, line, confirmed: _lint(code=code.value, line=line, batfish_confirmed=confirmed),
    st.sampled_from(LintCode),
    st.integers(1, 500),
    st.none() | st.booleans(),
)


@given(st.lists(LINT_FINDINGS, max_size=8))
@PROPERTY_SETTINGS
def test_lint_is_accepted_exactly_when_sorted_and_unique(findings: list[Data]) -> None:
    keys = [LintFinding.model_validate(item).sort_key() for item in findings]
    data = _apply(fail_result(), _top(lint=findings))
    if keys == sorted(set(keys)):
        assert Result.model_validate(data).lint is not None
    else:
        assert_rejected(data, "lint must be sorted and listed once each")


def batfish_verdict(expect: str, old_ok: bool, new_ok: bool) -> str:
    """PROJECT_SPEC section 6, written out independently of the schema module."""
    if expect == "DENY":
        return "FAIL" if new_ok and not old_ok else "PASS"
    return "FAIL" if old_ok and not new_ok else "PASS"


@st.composite
def phase_2_results(draw: st.DrawFn) -> Data:
    """A changetwin result with every Phase 2 section, consistent with its verdicts."""
    data = fail_result()
    any_unknown = False
    for entry in data["rules"]:
        expect = draw(st.sampled_from(Expect))
        old_ok, new_ok = draw(st.booleans()), draw(st.booleans())
        entry.update(expect=expect.value, priority=None, root_cause=None)
        entry["batfish"].update(old_ok=old_ok, new_ok=new_ok, dispositions=["DENIED_IN"])
        unknown = draw(st.booleans())
        if unknown:
            any_unknown = True
            entry.update(
                verdict="UNKNOWN",
                checks={"C1": "skipped", "C2": "skipped", "C3": "fail"},
                dependency_coverage=draw(coverages(full=False)),
            )
        else:
            forward = batfish_verdict(expect.value, old_ok, new_ok)
            entry.update(
                verdict=forward,
                checks={"C1": "pass", "C2": "pass", "C3": "pass"},
                dependency_coverage=draw(coverages(full=True)),
            )
            if forward == "FAIL":
                entry["root_cause"] = fail_result()["rules"][0]["root_cause"]
                entry["priority"] = draw(st.none() | st.sampled_from(["High", "Medium", "Low"]))
        entry["missing_devices"] = []
    back = []
    for entry in data["rules"]:
        if entry["verdict"] == "UNKNOWN":
            verdict = "UNKNOWN"
        else:
            # Rolling back swaps the roles of the two snapshots.
            facts = entry["batfish"]
            verdict = batfish_verdict(entry["expect"], facts["new_ok"], facts["old_ok"])
        back.append({"rule": entry["rule"], "verdict": verdict, "reason": "swapped snapshots"})
    verdicts = {item["verdict"] for item in back}
    status = (
        "breaks_rules"
        if "FAIL" in verdicts
        else "unknown"
        if "UNKNOWN" in verdicts
        else "restores_all"
    )
    data["rollback"] = {"status": status, "rules": back}
    found = draw(st.integers(0, 3))
    impact_status = "incomplete_input" if any_unknown else "complete"
    _impact(impact_status, found, found, reason="C3 failed")(data)
    data["lint"] = sorted(
        {
            json.dumps(item, sort_keys=True): item
            for item in draw(st.lists(LINT_FINDINGS, max_size=4))
        }.values(),
        key=lambda item: LintFinding.model_validate(item).sort_key(),
    )
    return data


@given(phase_2_results())
@PROPERTY_SETTINGS
def test_phase_2_results_round_trip_and_match_the_exported_schema(data: Data) -> None:
    result = Result.model_validate(data)
    check_result_complete(result)
    text = result.model_dump_json()
    assert Result.model_validate_json(text) == result
    assert Result.model_validate(yaml.safe_load(text)) == result
    VALIDATOR.validate(json.loads(text))


# ================================================================ architecture

ENGINE_MODULES = frozenset(
    {
        "acl_lint",
        "batfish_client",
        "cli",
        "dependency",
        "features",
        "gate",
        "golden",
        "inventory",
        "ios_blocks",
        "masking",
        "pipeline",
        "ranking",
        "root_cause",
        "secrets",
        "verdict",
    }
)


def test_schema_imports_nothing_from_engine_modules() -> None:
    tree = ast.parse((ROOT / "changetwin" / "schema.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "schema.py must not use relative imports"
            imported.add(node.module or "")
    first_party = {
        name for name in imported if name.split(".")[0] in {"changetwin", "api", "ml", "tools"}
    }
    assert first_party == {"changetwin.errors"}
    assert not {name.split(".")[-1] for name in imported} & ENGINE_MODULES
    third_party = (
        {name.split(".")[0] for name in imported - first_party}
        - set(sys.stdlib_module_names)
        - {"__future__"}
    )
    assert third_party == {"pydantic", "yaml"}


def test_disposition_enum_is_unchanged_by_phase_2() -> None:
    # Root cause and impact reuse the Phase 0 dispositions; none was added or renamed.
    assert [item.value for item in Disposition] == [
        "ACCEPTED",
        "DELIVERED_TO_SUBNET",
        "EXITS_NETWORK",
        "DENIED_IN",
        "DENIED_OUT",
        "NO_ROUTE",
        "NULL_ROUTED",
        "NEIGHBOR_UNREACHABLE",
        "LOOP",
        "INSUFFICIENT_INFO",
    ]
