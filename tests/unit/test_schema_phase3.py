"""Tests for the Phase 3 result-format changes in changetwin.schema (Phase 3 task 3).

Covers ``rules[*].fix_hint`` (ADR 0012 upgrade 3), ``rollout`` (ADR 0013 item 7),
``lint_incomplete`` (issue #81) and the widened dataset case id (Phase 3 decision D1). Every rule
has a rejecting test and an accepting test. Valid inputs start from the committed examples
``docs/schemas/examples/result.json`` (a ``changetwin`` UNKNOWN, C1 failed) and
``result-fail.json`` (a ``changetwin`` FAIL) and are changed one field at a time. The values are
illustrative: they are not Batfish output.
"""

from __future__ import annotations

import copy
import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from changetwin import acl_lint, hint_facts, ios_blocks
from changetwin.errors import SchemaError
from changetwin.schema import (
    MAX_EXHAUSTIVE_DEVICES,
    MAX_HINT_TEXT_CHARS,
    MAX_UNSAFE_STATES,
    RULE_IDS,
    BlockProblem,
    CaseSpec,
    ConfigBlockKind,
    DeviceHint,
    FixHint,
    HintLineStatus,
    LineHint,
    LinkEndHint,
    LinkHint,
    LintNotUnderstood,
    Result,
    ResultBody,
    Rollout,
    RolloutStatus,
    check_result_complete,
    check_result_complete_phase3,
    json_schema,
    load_inventory,
    load_result,
)

ROOT = Path(__file__).parents[2]
SCHEMA_DIR = ROOT / "docs" / "schemas"
EXAMPLES = SCHEMA_DIR / "examples"
PHASE_0_RESULT = Path(__file__).parent / "data" / "phase-0-result.json"
GOLDEN_DEMO = ROOT / "tests" / "golden" / "demo"

Data = dict[str, Any]
Mutation = Callable[[Data], None]

VALIDATOR = jsonschema.Draft202012Validator(
    json_schema(Result), format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
)
PROPERTY_SETTINGS = settings(suppress_health_check=[HealthCheck.too_slow], max_examples=60)
PHASE_3_TOP = ("rollout", "lint_incomplete")

LINK = {"a": "edge", "a_if": "GigabitEthernet0/0", "b": "core", "b_if": "GigabitEthernet0/0"}
WARNING = {
    "snapshot": "new",
    "file": "configs/edge.cfg",
    "line": 12,
    "text": " 5 permit ip any any log TAG",
    "block": "ip access-list extended GUEST_IN",
    "device": "edge",
}


def read_json(path: Path) -> Data:
    data: Data = json.loads(path.read_text(encoding="utf-8"))
    return data


def unknown_result() -> Data:
    """The UNKNOWN example: core.cfg missing, C1 fails for every rule, each with a C1 hint."""
    return read_json(EXAMPLES / "result.json")


def fail_result() -> Data:
    """The FAIL example: R1 FAIL with a root cause, every other rule PASS, no fix hint."""
    return read_json(EXAMPLES / "result-fail.json")


def messages(exc: ValidationError) -> str:
    return " | ".join(
        ".".join(str(part) for part in error["loc"]) + ": " + str(error["msg"])
        for error in exc.errors()
    )


def rejected(model: Any, data: Data, fragment: str) -> None:
    with pytest.raises(ValidationError) as caught:
        model.model_validate(data)
    assert fragment in messages(caught.value), messages(caught.value)


# ---------------------------------------------------------------- builders


def end(
    device: str, interface: str = "GigabitEthernet0/0", *, configured: bool | None = True
) -> Data:
    return {
        "device": device,
        "interface": interface,
        "config_file": None if configured is None else f"configs/{device}.cfg",
        "interface_configured": configured,
    }


def block(start: int = 10, finish: int = 20, **changes: Any) -> Data:
    item: Data = {
        "kind": "acl",
        "name": "ip access-list extended GUEST_IN",
        "name_cut": False,
        "start": start,
        "end": finish,
    }
    item.update(changes)
    return item


def line_hint(**changes: Any) -> Data:
    item: Data = {
        "snapshot": "new",
        "file": "configs/edge.cfg",
        "line": 12,
        "status": "found",
        "text": " 5 permit ip any any log TAG",
        "text_cut": False,
        "block": block(),
        "previous": None,
    }
    item.update(changes)
    return item


def hint(check: str = "C1", **changes: Any) -> Data:
    item: Data = {
        "check": check,
        "summary": "Supply the missing input, then run the check again.",
        "devices": [],
        "insufficient_info": False,
        "links": [],
        "lines": [],
        "blocks": [],
    }
    item.update(changes)
    return item


def c1_hint() -> Data:
    return hint(
        devices=[{"device": "core", "expected_file": "configs/core.cfg", "present_files": []}]
    )


def rollout(**changes: Any) -> Data:
    """A finished exhaustive search over two devices that found the order core, edge."""
    item: Data = {
        "status": "safe_order_found",
        "status_reason": None,
        "devices_changed": ["core", "edge"],
        "user_order": ["edge", "core"],
        "exhaustive": True,
        "safe_order": ["core", "edge"],
        "states_checked": 2,
        "snapshot_cap": 14,
        "unsafe_states_found": 1,
        "unsafe_states": [
            {"applied": ["edge"], "rule": "R6", "verdict": "FAIL", "reason": "R6 path cut"}
        ],
    }
    item.update(changes)
    return item


def c2_unknown(entry: Data) -> None:
    """Turn a C1 UNKNOWN entry into a C2 UNKNOWN entry with one missing link and its hint."""
    entry["checks"] = {"C1": "pass", "C2": "fail", "C3": "skipped"}
    entry["missing_devices"] = []
    entry["batfish"]["dispositions"] = [
        d for d in entry["batfish"]["dispositions"] if d != "INSUFFICIENT_INFO"
    ]
    entry["missing_links"] = [LINK]
    entry["fix_hint"] = hint("C2", links=[{"a": end("edge"), "b": end("core")}])


def c3_unknown(entry: Data) -> None:
    """Turn a C1 UNKNOWN entry into a C3 UNKNOWN entry with one related warning and its hint."""
    entry["checks"] = {"C1": "pass", "C2": "pass", "C3": "fail"}
    entry["missing_devices"] = []
    entry["batfish"]["dispositions"] = [
        d for d in entry["batfish"]["dispositions"] if d != "INSUFFICIENT_INFO"
    ]
    entry["related_warnings"] = [WARNING]
    entry["fix_hint"] = hint(
        "C3",
        lines=[line_hint()],
        blocks=[
            {"device": "edge", "block": "ip access-list extended MGMT", "problem": "not_found"}
        ],
    )


def _rule(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index].update(changes)

    return apply


def _hint(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index]["fix_hint"].update(changes)

    return apply


def _top(**changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data.update(changes)

    return apply


def _baseline(workflow: str, *, keep_hints: bool = False) -> Mutation:
    def apply(data: Data) -> None:
        data["workflow"] = workflow
        for key in ("rollback", "unintended_impact", "lint", *PHASE_3_TOP):
            data[key] = None
        for entry in data["rules"]:
            entry["checks"] = {"C1": "skipped", "C2": "skipped", "C3": "skipped"}
            entry["dependency_coverage"] = None
            entry["root_cause"] = None
            entry["priority"] = None
            if not keep_hints:
                entry["fix_hint"] = None

    return apply


def _apply(data: Data, *mutations: Mutation) -> Data:
    for mutate in mutations:
        mutate(data)
    return data


def without_phase_3(data: Data) -> Data:
    for key in PHASE_3_TOP:
        data.pop(key, None)
    for entry in data["rules"]:
        entry.pop("fix_hint", None)
    return data


# ================================================================ examples and compatibility


@pytest.mark.parametrize("name", ["result.json", "result-fail.json"])
def test_examples_are_phase_3_complete_and_pass_the_exported_schema(name: str) -> None:
    data = read_json(EXAMPLES / name)
    assert [error.message for error in VALIDATOR.iter_errors(data)] == []
    result = load_result(EXAMPLES / name)
    check_result_complete_phase3(result)
    assert result.model_dump(mode="json") == data


def test_unknown_example_has_a_c1_hint_on_every_rule() -> None:
    result = load_result(EXAMPLES / "result.json")
    for entry in result.rules:
        assert entry.fix_hint is not None
        assert [device.device for device in entry.fix_hint.devices] == ["core"]
    assert result.rollout is not None
    assert result.rollout.status is RolloutStatus.INCOMPLETE_INPUT


def test_copies_of_the_unknown_example_are_identical() -> None:
    original = (EXAMPLES / "result.json").read_bytes()
    for copy_path in (
        ROOT / "web" / "public" / "examples" / "result.json",
        ROOT / "api" / "mock_results" / "T1-INC-DEV-01" / "result.json",
    ):
        assert copy_path.read_bytes() == original, copy_path


def test_phase_2_result_loads_and_serialises_without_phase_3_keys() -> None:
    data = without_phase_3(unknown_result())
    result = Result.model_validate(data)
    assert result.rollout is None
    assert result.lint_incomplete is None
    assert all(entry.fix_hint is None for entry in result.rules)
    dumped = result.model_dump(mode="json")
    assert dumped == data  # null Phase 3 fields are left out: same bytes as before Phase 3
    assert not set(PHASE_3_TOP) & set(dumped)
    assert all("fix_hint" not in entry for entry in dumped["rules"])
    check_result_complete(result)  # still Phase 2 complete


def test_phase_2_result_is_not_phase_3_complete() -> None:
    result = Result.model_validate(without_phase_3(unknown_result()))
    with pytest.raises(SchemaError) as caught:
        check_result_complete_phase3(result)
    message = str(caught.value)
    for part in ("rollout", "lint_incomplete", "rules[0].fix_hint", "rules[5].fix_hint"):
        assert part in message


def test_changetwin_unknown_without_fix_hint_is_rejected_by_the_phase_3_check() -> None:
    data = _apply(unknown_result(), _rule(2, fix_hint=None))
    result = Result.model_validate(data)  # loads, like any older result
    with pytest.raises(SchemaError, match=r"rules\[2\]\.fix_hint"):
        check_result_complete_phase3(result)


def test_phase_3_check_still_requires_phase_2_sections() -> None:
    result = Result.model_validate(_apply(unknown_result(), _top(lint=None)))
    with pytest.raises(SchemaError, match="lint"):
        check_result_complete_phase3(result)


def test_baseline_results_are_phase_3_complete_without_any_section() -> None:
    check_result_complete_phase3(
        Result.model_validate(_apply(fail_result(), _baseline("batfish_only")))
    )


def test_explicit_nulls_are_accepted_and_dropped() -> None:
    data = without_phase_3(unknown_result())
    data.update(rollout=None, lint_incomplete=None)
    for entry in data["rules"]:
        entry["fix_hint"] = None
    dumped = Result.model_validate(data).model_dump(mode="json")
    assert dumped == without_phase_3(unknown_result())


def test_phase_0_result_still_loads() -> None:
    result = load_result(PHASE_0_RESULT)
    assert (result.rollout, result.lint_incomplete) == (None, None)


@pytest.mark.parametrize(
    "path", sorted(GOLDEN_DEMO.glob("*/*.json")), ids=lambda p: p.parent.name + "/" + p.stem
)
def test_golden_files_load_and_serialise_to_the_same_bytes(path: Path) -> None:
    data = read_json(path)
    body = ResultBody.model_validate(data)
    assert body.model_dump(mode="json") == data


def test_result_body_holds_the_phase_3_fields() -> None:
    assert set(PHASE_3_TOP) <= set(ResultBody.model_fields)


# ================================================================ rejections

REJECTS: list[tuple[str, Callable[[], Data], list[Mutation], str]] = [
    # fix_hint only on a changetwin UNKNOWN (ADR 0012)
    ("fix hint on a PASS", fail_result, [_rule(1, fix_hint=c1_hint())], "fix_hint is set only"),
    ("fix hint on a FAIL", fail_result, [_rule(0, fix_hint=c1_hint())], "fix_hint is set only"),
    (
        "fix hint in batfish_only",
        fail_result,
        [_baseline("batfish_only"), _rule(1, fix_hint=c1_hint())],
        "fix_hint is set only",
    ),
    (
        "fix hint on an any_warning UNKNOWN",
        unknown_result,
        [
            _baseline("any_warning", keep_hints=True),
            *[_rule(i, verdict="UNKNOWN") for i in range(6)],
        ],
        "fix_hint is set only",
    ),
    # fix_hint against its rule's gate outcome
    (
        "hint for the wrong check",
        unknown_result,
        [_hint(0, **hint("C2", links=[{"a": end("edge"), "b": end("core")}]))],
        "first failed check is C1",
    ),
    (
        "hint device not missing",
        unknown_result,
        [
            _hint(
                0,
                devices=[{"device": "dc", "expected_file": "configs/dc.cfg", "present_files": []}],
            )
        ],
        "must be in missing_devices",
    ),
    (
        "hint link not missing",
        unknown_result,
        [
            lambda d: c2_unknown(d["rules"][0]),
            _hint(0, links=[{"a": end("core", "GigabitEthernet0/1"), "b": end("dc")}]),
        ],
        "must be in missing_links",
    ),
    (
        "hint line without its warning",
        unknown_result,
        [lambda d: c3_unknown(d["rules"][0]), _hint(0, lines=[line_hint(line=13, block=block())])],
        "must match a related warning",
    ),
    (
        "hint on an UNKNOWN with no failed check",
        unknown_result,
        [_rule(0, checks={"C1": "pass", "C2": "pass", "C3": "pass"}, missing_devices=[])],
        "UNKNOWN needs at least one failed check",
    ),
    # FixHint shape
    (
        "C1 hint with a link",
        unknown_result,
        [_hint(0, links=[{"a": end("edge"), "b": end("core")}])],
        "links is for a C2 hint",
    ),
    (
        "C1 hint with nothing",
        unknown_result,
        [_hint(0, devices=[])],
        "needs at least one of: devices",
    ),
    ("summary too long", unknown_result, [_hint(0, summary="x" * 501)], "at most 500"),
    ("summary with a newline", unknown_result, [_hint(0, summary="two\nlines")], "summary"),
    ("unknown hint field", unknown_result, [_hint(0, config_edit="no shutdown")], "Extra inputs"),
    # rollout against the result
    (
        "rollout after a gate failure",
        unknown_result,
        [_top(rollout=rollout())],
        "a failed gate check needs status",
    ),
    (
        "rollout in batfish_only",
        fail_result,
        [_baseline("batfish_only"), _top(rollout=rollout())],
        "rollout is set only",
    ),
    (
        "lint gaps in batfish_only",
        fail_result,
        [_baseline("batfish_only"), _top(lint_incomplete=[])],
        "lint_incomplete is set only",
    ),
    (
        "lint gaps not sorted",
        fail_result,
        [lambda d: d.update(lint_incomplete=d["lint_incomplete"] * 2)],
        "lint_incomplete must be sorted",
    ),
    (
        "lint gap with a control character",
        fail_result,
        [lambda d: d["lint_incomplete"][0].update(text="bad\x07bell")],
        "lint_incomplete.0.text",
    ),
]


@pytest.mark.parametrize(
    ("factory", "mutations", "fragment"),
    [pytest.param(f, m, frag, id=name) for name, f, m, frag in REJECTS],
)
def test_phase_3_result_rules_reject(
    factory: Callable[[], Data], mutations: list[Mutation], fragment: str
) -> None:
    rejected(Result, _apply(factory(), *mutations), fragment)


ACCEPTS: list[tuple[str, Callable[[], Data], list[Mutation]]] = [
    ("C2 hint", unknown_result, [lambda d: c2_unknown(d["rules"][0])]),
    ("C3 hint with a line and a block", unknown_result, [lambda d: c3_unknown(d["rules"][0])]),
    (
        "C1 hint on an INSUFFICIENT_INFO trace",
        unknown_result,
        [_rule(0, missing_devices=[]), _hint(0, devices=[], insufficient_info=True)],
    ),
    (
        "C1 hint for an unusable file",
        unknown_result,
        [
            _hint(
                0,
                devices=[
                    {
                        "device": "core",
                        "expected_file": "configs/core.cfg",
                        "present_files": ["configs/core.cfg", "configs/core.txt"],
                    }
                ],
            )
        ],
    ),
    ("safe rollout on a FAIL change", fail_result, [_top(rollout=rollout())]),
    (
        "rollout not checked after a gate failure",
        unknown_result,
        [
            _top(
                rollout=rollout(
                    status="not_checked",
                    status_reason="turned off",
                    user_order=None,
                    exhaustive=False,
                    safe_order=None,
                    states_checked=0,
                    unsafe_states_found=0,
                    unsafe_states=[],
                )
            )
        ],
    ),
    ("no lint gaps", fail_result, [_top(lint_incomplete=[])]),
    (
        "lint gap for a whole file",
        fail_result,
        [
            _top(
                lint_incomplete=[
                    {
                        "file": "configs/Edge_1.cfg",
                        "block": None,
                        "line": None,
                        "text": None,
                        "reason": "file name is not configs/<device>.cfg",
                    }
                ]
            )
        ],
    ),
]


@pytest.mark.parametrize(
    ("factory", "mutations"), [pytest.param(f, m, id=name) for name, f, m in ACCEPTS]
)
def test_phase_3_result_rules_accept(
    factory: Callable[[], Data], mutations: list[Mutation]
) -> None:
    data = _apply(factory(), *mutations)
    result = Result.model_validate(data)
    assert [error.message for error in VALIDATOR.iter_errors(data)] == []
    assert Result.model_validate_json(result.model_dump_json()) == result


# ---------------------------------------------------------------- the hint models alone

MODEL_REJECTS: list[tuple[str, Any, Data, str]] = [
    (
        "expected file of another device",
        DeviceHint,
        {"device": "core", "expected_file": "configs/dc.cfg", "present_files": []},
        "expected_file must be configs/core.cfg",
    ),
    (
        "expected file .txt",
        DeviceHint,
        {"device": "core", "expected_file": "configs/core.txt", "present_files": []},
        "expected_file must be",
    ),
    (
        "present file of another device",
        DeviceHint,
        {
            "device": "core",
            "expected_file": "configs/core.cfg",
            "present_files": ["configs/dc.cfg"],
        },
        "present_files may only name",
    ),
    (
        "present files unsorted",
        DeviceHint,
        {
            "device": "core",
            "expected_file": "configs/core.cfg",
            "present_files": ["configs/core.txt", "configs/core.cfg"],
        },
        "present_files must be sorted",
    ),
    (
        "path outside configs",
        DeviceHint,
        {"device": "core", "expected_file": "../core.cfg", "present_files": []},
        "expected_file",
    ),
    (
        "configured without a file",
        LinkEndHint,
        {**end("edge"), "config_file": None},
        "interface_configured is set exactly",
    ),
    (
        "file without configured",
        LinkEndHint,
        {**end("edge"), "interface_configured": None},
        "interface_configured is set exactly",
    ),
    (
        "file of another device",
        LinkEndHint,
        {**end("edge"), "config_file": "configs/core.cfg"},
        "config_file must be a file of device 'edge'",
    ),
    ("short interface name", LinkEndHint, {**end("edge"), "interface": "Gi0/0"}, "interface"),
    (
        "link to itself",
        LinkHint,
        {"a": end("edge"), "b": end("edge", "GigabitEthernet0/1")},
        "to itself",
    ),
    (
        "block ends before it starts",
        LineHint,
        line_hint(block=block(12, 11)),
        "cannot end before it starts",
    ),
    (
        "cut block name too short",
        LineHint,
        line_hint(block=block(name_cut=True)),
        "a cut name holds exactly",
    ),
    ("empty block name", LineHint, line_hint(block=block(name="")), "a block name cannot be empty"),
    ("unknown block kind", LineHint, line_hint(block=block(kind="vpn")), "kind"),
    (
        "no_line with a line",
        LineHint,
        line_hint(status="no_line", text=None, block=None),
        "status no_line needs line null",
    ),
    (
        "found without a line",
        LineHint,
        line_hint(line=None, block=None),
        "status found needs a line number",
    ),
    (
        "outside_file without a line",
        LineHint,
        line_hint(status="outside_file", line=None, text=None, block=None),
        "status outside_file needs a line number",
    ),
    (
        "found without text",
        LineHint,
        line_hint(text=None),
        "text is set exactly when status is found",
    ),
    (
        "text on a file not read",
        LineHint,
        line_hint(status="file_not_read", block=None),
        "text is set exactly",
    ),
    ("cut text too short", LineHint, line_hint(text_cut=True), "a cut text holds exactly"),
    (
        "cut flag without text",
        LineHint,
        line_hint(status="file_not_read", text=None, text_cut=True, block=None),
        "a cut text holds exactly",
    ),
    (
        "block on a line not found",
        LineHint,
        line_hint(status="outside_file", text=None),
        "block and previous are set only",
    ),
    (
        "block not holding the line",
        LineHint,
        line_hint(block=block(13, 20)),
        "block must hold the line",
    ),
    (
        "previous not ending before",
        LineHint,
        line_hint(previous=block(1, 9, kind="interface", name="interface GigabitEthernet0/1")),
        "previous must end on the line before",
    ),
    ("text too long", LineHint, line_hint(text="x" * (MAX_HINT_TEXT_CHARS + 1)), "at most 1000"),
    ("text with a newline", LineHint, line_hint(text="a\nb"), "text"),
    (
        "C2 hint with a device",
        FixHint,
        hint("C2", devices=c1_hint()["devices"], links=[{"a": end("edge"), "b": end("core")}]),
        "devices is for a C1 hint",
    ),
    (
        "C3 hint with insufficient_info",
        FixHint,
        hint("C3", insufficient_info=True, lines=[line_hint()]),
        "insufficient_info is for a C1 hint",
    ),
    ("C2 hint empty", FixHint, hint("C2"), "needs at least one of: links"),
    ("C3 hint empty", FixHint, hint("C3"), "needs at least one of: lines, blocks"),
    ("devices repeated", FixHint, hint(devices=c1_hint()["devices"] * 2), "devices must be sorted"),
    (
        "links repeated",
        FixHint,
        hint("C2", links=[{"a": end("edge"), "b": end("core")}] * 2),
        "links must be sorted",
    ),
    ("lines repeated", FixHint, hint("C3", lines=[line_hint()] * 2), "lines must be sorted"),
    (
        "blocks repeated",
        FixHint,
        hint("C3", blocks=[{"device": "edge", "block": "x", "problem": "not_found"}] * 2),
        "blocks must be sorted",
    ),
    (
        "unknown block problem",
        FixHint,
        hint("C3", blocks=[{"device": "edge", "block": "x", "problem": "typo"}]),
        "problem",
    ),
    ("unknown check", FixHint, hint("C4", devices=c1_hint()["devices"]), "check"),
    ("insufficient_info as a string", FixHint, hint(insufficient_info="true"), "insufficient_info"),
]


@pytest.mark.parametrize(
    ("model", "data", "fragment"),
    [pytest.param(m, d, frag, id=name) for name, m, d, frag in MODEL_REJECTS],
)
def test_hint_models_reject(model: Any, data: Data, fragment: str) -> None:
    rejected(model, data, fragment)


def test_hint_models_accept_edge_values() -> None:
    long_text = "y" * MAX_HINT_TEXT_CHARS
    hint_line = LineHint.model_validate(
        line_hint(
            text=long_text,
            text_cut=True,
            block=block(12, 12, name=long_text, name_cut=True),
            previous=block(1, 11, kind="interface", name="interface GigabitEthernet0/1"),
        )
    )
    assert hint_line.text == long_text
    assert LineHint.model_validate(line_hint(text="", block=None)).text == ""  # a blank line
    no_line = LineHint.model_validate(
        line_hint(status="file_not_read", line=None, text=None, block=None)
    )
    assert no_line.warning_key() == ("new", "configs/edge.cfg", None)
    assert LineHint.model_validate(line_hint(text="\tindented with a tab")).text_cut is False
    assert LinkEndHint.model_validate(end("edge", configured=None)).config_file is None
    assert LinkHint.model_validate({"a": end("edge"), "b": end("core")}).link().sort_key() == (
        "edge",
        "GigabitEthernet0/0",
        "core",
        "GigabitEthernet0/0",
    )


# ---------------------------------------------------------------- rollout model alone

ROLLOUT_REJECTS: list[tuple[str, Data, str]] = [
    (
        "devices unsorted",
        rollout(devices_changed=["edge", "core"]),
        "devices_changed must be sorted",
    ),
    (
        "safe order misses a device",
        rollout(safe_order=["core"]),
        "safe_order must be an order of exactly",
    ),
    (
        "safe order repeats a device",
        rollout(safe_order=["core", "core"]),
        "safe_order must be an order",
    ),
    (
        "safe order has a foreign device",
        rollout(safe_order=["core", "dc"]),
        "safe_order must be an order",
    ),
    ("user order not a permutation", rollout(user_order=["edge"]), "user_order must be an order"),
    ("found without a safe order", rollout(safe_order=None), "safe_order is set exactly"),
    (
        "no safe order but one given",
        rollout(status="no_safe_order_found"),
        "safe_order is set exactly",
    ),
    (
        "safe order through an unsafe state",
        rollout(safe_order=["edge", "core"]),
        "passes through a listed unsafe state",
    ),
    (
        "not_applicable for two devices",
        rollout(
            status="not_applicable",
            safe_order=None,
            exhaustive=False,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
        "not_applicable is for at most one",
    ),
    (
        "search for one device",
        rollout(
            devices_changed=["edge"],
            user_order=None,
            safe_order=["edge"],
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
        "needs at least two changed devices",
    ),
    (
        "not_checked without a reason",
        rollout(
            status="not_checked",
            safe_order=None,
            exhaustive=False,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
        "needs a status_reason",
    ),
    (
        "not_checked with states",
        rollout(status="not_checked", status_reason="off", safe_order=None, exhaustive=False),
        "checks no states",
    ),
    (
        "timed_out without a reason",
        rollout(status="timed_out", safe_order=None, exhaustive=False),
        "status timed_out needs a status_reason",
    ),
    (
        "exhaustive for five devices",
        rollout(
            devices_changed=list("abcde"),
            user_order=None,
            safe_order=list("abcde"),
            unsafe_states_found=0,
            unsafe_states=[],
        ),
        "exhaustive is true only",
    ),
    (
        "exhaustive but timed out",
        rollout(status="timed_out", status_reason="limit", safe_order=None),
        "exhaustive is true only",
    ),
    ("small search not exhaustive", rollout(exhaustive=False), "is exhaustive"),
    (
        "more states than the cap",
        rollout(snapshot_cap=1),
        "states_checked cannot exceed snapshot_cap",
    ),
    (
        "capped below the cap",
        rollout(
            status="capped",
            status_reason="cap",
            exhaustive=False,
            safe_order=None,
            states_checked=1,
        ),
        "capped needs states_checked equal",
    ),
    ("exhaustive beyond 2^k - 2", rollout(states_checked=3), "at most 2^k - 2 = 2 states"),
    (
        "no safe order without an unsafe state",
        rollout(
            status="no_safe_order_found", safe_order=None, unsafe_states_found=0, unsafe_states=[]
        ),
        "needs at least one unsafe state",
    ),
    (
        "unsafe states unsorted",
        rollout(
            status="no_safe_order_found",
            safe_order=None,
            unsafe_states_found=2,
            unsafe_states=[
                {"applied": ["edge"], "rule": "R6", "verdict": "FAIL", "reason": "x"},
                {"applied": ["core"], "rule": "R1", "verdict": "FAIL", "reason": "x"},
            ],
        ),
        "unsafe_states must be sorted",
    ),
    (
        "more listed than found",
        rollout(unsafe_states_found=0),
        "unsafe states listed but unsafe_states_found is 0",
    ),
    ("found not all listed", rollout(unsafe_states_found=3), "lists every found state"),
    (
        "more found than six per state",
        rollout(states_checked=0, unsafe_states_found=1),
        "six rules per checked state",
    ),
    (
        "unsafe state with every device",
        rollout(
            status="no_safe_order_found",
            safe_order=None,
            unsafe_states=[
                {"applied": ["core", "edge"], "rule": "R1", "verdict": "FAIL", "reason": "x"}
            ],
        ),
        "proper subset",
    ),
    (
        "unsafe state with a foreign device",
        rollout(
            unsafe_states=[{"applied": ["dc"], "rule": "R1", "verdict": "FAIL", "reason": "x"}]
        ),
        "proper subset",
    ),
    (
        "unsafe state that passes",
        rollout(
            unsafe_states=[{"applied": ["edge"], "rule": "R6", "verdict": "PASS", "reason": "x"}]
        ),
        "FAIL or UNKNOWN verdict",
    ),
    (
        "unsafe state applied unsorted",
        rollout(
            devices_changed=["a", "b", "c"],
            user_order=None,
            safe_order=["c", "a", "b"],
            states_checked=6,
            unsafe_states=[{"applied": ["b", "a"], "rule": "R1", "verdict": "FAIL", "reason": "x"}],
        ),
        "applied must be sorted",
    ),
    (
        "unsafe state applies nothing",
        rollout(unsafe_states=[{"applied": [], "rule": "R1", "verdict": "FAIL", "reason": "x"}]),
        "applied",
    ),
    ("zero snapshot cap", rollout(snapshot_cap=0), "snapshot_cap"),
    ("unknown status", rollout(status="safe"), "status"),
    ("exhaustive as a number", rollout(exhaustive=1), "exhaustive"),
]


@pytest.mark.parametrize(
    ("data", "fragment"), [pytest.param(d, f, id=n) for n, d, f in ROLLOUT_REJECTS]
)
def test_rollout_rejects(data: Data, fragment: str) -> None:
    rejected(Rollout, data, fragment)


ROLLOUT_ACCEPTS: list[tuple[str, Data]] = [
    ("exhaustive safe order", rollout()),
    (
        "exhaustive proof of no safe order",
        rollout(
            status="no_safe_order_found",
            safe_order=None,
            unsafe_states_found=2,
            unsafe_states=[
                {"applied": ["core"], "rule": "R1", "verdict": "UNKNOWN", "reason": "x"},
                {"applied": ["edge"], "rule": "R6", "verdict": "FAIL", "reason": "x"},
            ],
        ),
    ),
    (
        "greedy safe order for five devices",
        rollout(
            devices_changed=list("abcde"),
            user_order=None,
            exhaustive=False,
            safe_order=list("edcba"),
            states_checked=9,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
    (
        "greedy finds none for five devices",
        rollout(
            devices_changed=list("abcde"),
            user_order=list("abcde"),
            exhaustive=False,
            safe_order=None,
            status="no_safe_order_found",
            states_checked=9,
            unsafe_states_found=1,
            unsafe_states=[{"applied": ["a"], "rule": "R2", "verdict": "FAIL", "reason": "x"}],
        ),
    ),
    (
        "capped",
        rollout(
            status="capped",
            status_reason="snapshot cap reached",
            exhaustive=False,
            safe_order=None,
            states_checked=14,
            devices_changed=list("abcde"),
            user_order=None,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
    (
        "timed out",
        rollout(status="timed_out", status_reason="time limit", exhaustive=False, safe_order=None),
    ),
    (
        "error",
        rollout(
            status="error",
            status_reason="snapshot failed to load",
            exhaustive=False,
            safe_order=None,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
    (
        "one device",
        rollout(
            status="not_applicable",
            devices_changed=["edge"],
            user_order=None,
            exhaustive=False,
            safe_order=None,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
    (
        "no device",
        rollout(
            status="not_applicable",
            devices_changed=[],
            user_order=None,
            exhaustive=False,
            safe_order=None,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
    (
        "incomplete input",
        rollout(
            status="incomplete_input",
            status_reason="C1 failed",
            exhaustive=False,
            safe_order=None,
            states_checked=0,
            unsafe_states_found=0,
            unsafe_states=[],
        ),
    ),
]


@pytest.mark.parametrize("data", [pytest.param(d, id=n) for n, d in ROLLOUT_ACCEPTS])
def test_rollout_accepts(data: Data) -> None:
    model = Rollout.model_validate(data)
    assert Rollout.model_validate_json(model.model_dump_json()) == model


def test_rollout_lists_at_most_the_cap_and_counts_the_rest() -> None:
    devices = [f"d{i:02d}" for i in range(12)]  # 72 unsafe pairs, more than the cap
    states = [
        {"applied": [device], "rule": rule, "verdict": "FAIL", "reason": "x"}
        for device in devices
        for rule in RULE_IDS
    ]
    states.sort(key=lambda s: (len(s["applied"]), s["applied"], s["rule"]))
    data = rollout(
        status="no_safe_order_found",
        devices_changed=devices,
        user_order=None,
        exhaustive=False,
        safe_order=None,
        states_checked=20,
        snapshot_cap=20,
        unsafe_states_found=len(states),
        unsafe_states=states[:MAX_UNSAFE_STATES],
    )
    assert len(Rollout.model_validate(data).unsafe_states) == MAX_UNSAFE_STATES
    data["unsafe_states"] = states[: MAX_UNSAFE_STATES + 1]
    rejected(Rollout, data, "unsafe_states")


# ---------------------------------------------------------------- case ids (decision D1)


@pytest.mark.parametrize("case_id", ["T2-RTE-P03", "T1-SAFE-UW-P01", "T3-INC-DEV-P20", "T1-ACL-01"])
def test_pilot_and_dataset_case_ids_are_accepted(case_id: str) -> None:
    code = case_id.split("-", 1)[1].rsplit("-", 1)[0]
    category = {
        "RTE": "route_violation",
        "SAFE-UW": "safe_unrelated_warning",
        "INC-DEV": "incomplete_device",
        "ACL": "acl_violation",
    }[code]
    expected = {"route_violation": "FAIL", "acl_violation": "FAIL", "incomplete_device": "UNKNOWN"}
    case = CaseSpec.model_validate(
        {
            "id": case_id,
            "topology": case_id[:2],
            "category": category,
            "change_type": "ROUTE" if category == "route_violation" else "ACL",
            "target_rule": "R1",
            "expected": expected.get(category, "PASS"),
            "description": "pilot case",
            "expected_confirmed_by": None,
        }
    )
    assert case.id == case_id


@pytest.mark.parametrize(
    ("case_id", "fragment"),
    [
        ("T2-RTE-PP3", "id"),
        ("T2-RTE-P3", "id"),
        ("T2-RTE-X03", "id"),
        ("T2-RTE-p03", "id"),
        ("T2-ACL-P03", "needs the code RTE"),
        ("T1-RTE-P03", "does not start with topology T2"),
    ],
)
def test_bad_pilot_case_ids_are_rejected(case_id: str, fragment: str) -> None:
    data = {
        "id": case_id,
        "topology": "T2",
        "category": "route_violation",
        "change_type": "ROUTE",
        "target_rule": "R1",
        "expected": "FAIL",
        "description": "pilot case",
        "expected_confirmed_by": None,
    }
    rejected(CaseSpec, data, fragment)


# ================================================================ property tests

ANY_CHARS = st.characters(max_codepoint=0x2FFF)
MAX_REASON_CHARS = 500
SPACE = 0x20
DEL = 0x7F


def one_line(text: str, *, tab: bool) -> bool:
    return all((tab and char == "\t") or (ord(char) >= SPACE and ord(char) != DEL) for char in text)


@given(st.text(ANY_CHARS, max_size=1100))
@PROPERTY_SETTINGS
def test_quoted_line_text_is_accepted_exactly_when_bounded_and_one_line(text: str) -> None:
    allowed = len(text) <= MAX_HINT_TEXT_CHARS and one_line(text, tab=True)
    data = line_hint(text=text, block=None)
    if allowed:
        assert LineHint.model_validate(data).text == text
    else:
        with pytest.raises(ValidationError):
            LineHint.model_validate(data)


@given(st.text(ANY_CHARS, max_size=600))
@PROPERTY_SETTINGS
def test_hint_summary_is_accepted_exactly_when_bounded_and_one_line(summary: str) -> None:
    allowed = 1 <= len(summary) <= MAX_REASON_CHARS and one_line(summary, tab=False)
    data = c1_hint() | {"summary": summary}
    if allowed:
        assert FixHint.model_validate(data).summary == summary
    else:
        with pytest.raises(ValidationError):
            FixHint.model_validate(data)


DEVICE_SETS = st.lists(
    st.from_regex(r"[a-z][a-z0-9]{0,5}", fullmatch=True), min_size=2, max_size=7, unique=True
).map(sorted)


@given(DEVICE_SETS, st.randoms(use_true_random=False))
@PROPERTY_SETTINGS
def test_any_permutation_is_a_valid_safe_order(devices: list[str], rnd: Any) -> None:
    order = list(devices)
    rnd.shuffle(order)
    small = len(devices) <= MAX_EXHAUSTIVE_DEVICES
    data = rollout(
        devices_changed=devices,
        user_order=list(reversed(order)),
        safe_order=order,
        exhaustive=small,
        states_checked=0,
        unsafe_states_found=0,
        unsafe_states=[],
    )
    assert Rollout.model_validate(data).safe_order == tuple(order)
    flipped = data | {"exhaustive": not small}
    with pytest.raises(ValidationError):
        Rollout.model_validate(flipped)


@given(DEVICE_SETS, st.data())
@PROPERTY_SETTINGS
def test_a_safe_order_that_is_not_a_permutation_is_rejected(
    devices: list[str], data: st.DataObject
) -> None:
    order = list(devices)
    change = data.draw(st.sampled_from(["drop", "repeat", "foreign"]))
    if change == "drop":
        order.pop(data.draw(st.integers(0, len(order) - 1)))
    elif change == "repeat":
        order[0] = order[-1]
    else:
        order[0] = "zz-not-changed"
    item = rollout(
        devices_changed=devices,
        user_order=None,
        safe_order=order,
        exhaustive=len(devices) <= MAX_EXHAUSTIVE_DEVICES,
        states_checked=0,
        unsafe_states_found=0,
        unsafe_states=[],
    )
    rejected(Rollout, item, "safe_order must be an order of exactly the changed devices")


@given(
    st.integers(2, MAX_EXHAUSTIVE_DEVICES).flatmap(
        lambda k: st.tuples(st.just(k), st.sets(st.integers(1, 2**k - 2)))
    )
)
@PROPERTY_SETTINGS
def test_exhaustive_search_of_a_fake_oracle_fits_the_format(case: tuple[int, set[int]]) -> None:
    """A fake rule oracle marks some intermediate states unsafe; the search result must validate.

    This is the shape task 8's exhaustive search produces: 2^k - 2 states, the unsafe ones listed,
    and the first order (in name order) that avoids them, or no_safe_order_found.
    """
    k, unsafe_masks = case
    devices = [f"r{i}" for i in range(k)]

    def subset(mask: int) -> tuple[str, ...]:
        return tuple(d for i, d in enumerate(devices) if mask >> i & 1)

    unsafe = {subset(mask) for mask in unsafe_masks}
    safe_order = next(
        (
            list(order)
            for order in itertools.permutations(devices)
            if not any(tuple(sorted(order[:n])) in unsafe for n in range(1, k))
        ),
        None,
    )
    states = sorted(
        (
            {"applied": list(s), "rule": "R6", "verdict": "FAIL", "reason": "R6 broken"}
            for s in unsafe
        ),
        key=lambda s: (len(s["applied"]), s["applied"]),
    )
    data = rollout(
        status="safe_order_found" if safe_order else "no_safe_order_found",
        devices_changed=devices,
        user_order=None,
        exhaustive=True,
        safe_order=safe_order,
        states_checked=2**k - 2,
        unsafe_states_found=len(states),
        unsafe_states=states,
    )
    if safe_order is None and not states:  # pragma: no cover - an oracle with no unsafe state
        return
    model = Rollout.model_validate(data)
    assert model.states_checked == 2**k - 2


def test_the_only_safe_order_among_24_fits_the_format() -> None:
    devices = ["a", "b", "c", "d"]
    only = ("c", "a", "d", "b")
    prefixes = {tuple(sorted(only[:n])) for n in range(1, 4)}
    unsafe = sorted(
        (s for n in range(1, 4) for s in itertools.combinations(devices, n) if s not in prefixes),
        key=lambda s: (len(s), s),
    )
    data = rollout(
        devices_changed=devices,
        user_order=devices,
        safe_order=list(only),
        states_checked=14,
        unsafe_states_found=len(unsafe),
        unsafe_states=[
            {"applied": list(s), "rule": "R6", "verdict": "FAIL", "reason": "x"} for s in unsafe
        ],
    )
    assert Rollout.model_validate(data).safe_order == only
    for order in itertools.permutations(devices):
        if order != only:
            rejected(
                Rollout, data | {"safe_order": list(order)}, "passes through a listed unsafe state"
            )


# ================================================================ M1 facts fit the format


def test_m1_facts_map_onto_the_hint_models() -> None:
    inventory = load_inventory(EXAMPLES / "inventory.json")
    text = (
        "hostname edge\n!\ninterface GigabitEthernet0/0\n ip address 10.0.0.1 255.255.255.252\n"
        "!\nip access-list extended GUEST_IN\n 5 permit ip any any log TAG\n!\n"
    )
    configs = {"configs/edge.cfg": ios_blocks.parse_config(text, "configs/edge.cfg")}

    device = hint_facts.device_file_fact(inventory, "core", ["configs/edge.cfg"])
    DeviceHint(
        device=device.device, expected_file=device.expected_file, present_files=device.present_files
    )

    link = hint_facts.link_fact(inventory, inventory.links[0], configs)
    ends = [
        LinkEndHint(
            device=e.device,
            interface=e.interface,
            config_file=e.config_file,
            interface_configured=e.interface_configured,
        )
        for e in (link.a, link.b)
    ]
    assert LinkHint(a=ends[0], b=ends[1]).link() == link.link

    fact = hint_facts.line_fact(configs, "configs/edge.cfg", 7)
    assert fact.block is not None
    line = LineHint(
        snapshot="new",
        file=fact.file,
        line=fact.line,
        status=HintLineStatus(fact.status.value),
        text=fact.text,
        text_cut=fact.text_cut,
        block={
            "kind": ConfigBlockKind(fact.block.kind.value),
            "name": fact.block.name,
            "name_cut": fact.block.name_cut,
            "start": fact.block.start,
            "end": fact.block.end,
        },
        previous=None,
    )
    assert line.block is not None
    assert line.block.kind is ConfigBlockKind.ACL


def test_schema_enums_match_the_m1_enums() -> None:
    assert [k.value for k in ConfigBlockKind] == [k.value for k in ios_blocks.BlockKind]
    assert [s.value for s in HintLineStatus] == [s.value for s in hint_facts.LineStatus]
    assert {p.value for p in BlockProblem} == {"not_defined", "not_found"}


def test_lint_not_understood_maps_onto_lint_incomplete() -> None:
    item = acl_lint.NotUnderstood(
        file="configs/edge.cfg",
        block="ip access-list extended GUEST_IN",
        line=4,
        text="permit foo",
        reason="the protocol is not understood",
    )
    gap = LintNotUnderstood(
        file=item.file, block=item.block, line=item.line, text=item.text or None, reason=item.reason
    )
    assert gap.sort_key()[0] == "configs/edge.cfg"


# ================================================================ exported schema contract


def test_exported_schema_is_current() -> None:
    committed = json.loads((SCHEMA_DIR / "result.schema.json").read_text(encoding="utf-8"))
    assert committed == json_schema(Result)


def test_phase_3_fields_are_optional_with_null_default() -> None:
    schema = json_schema(Result)
    assert not set(PHASE_3_TOP) & set(schema["required"])
    for key in PHASE_3_TOP:
        assert schema["properties"][key]["default"] is None
    rule = schema["$defs"]["RuleResult"]
    assert "fix_hint" not in rule["required"]
    assert rule["properties"]["fix_hint"]["default"] is None


def test_exported_definitions_are_closed_and_bounded() -> None:
    defs = json_schema(Result)["$defs"]
    for name in (
        "FixHint",
        "DeviceHint",
        "LinkHint",
        "LinkEndHint",
        "LineHint",
        "HintBlock",
        "BlockHint",
        "Rollout",
        "UnsafeState",
        "LintNotUnderstood",
    ):
        assert defs[name]["additionalProperties"] is False, name
    assert defs["FixHint"]["properties"]["summary"]["maxLength"] == MAX_REASON_CHARS
    text = defs["LineHint"]["properties"]["text"]["anyOf"][0]
    assert text["maxLength"] == MAX_HINT_TEXT_CHARS
    assert defs["RolloutStatus"]["enum"] == [s.value for s in RolloutStatus]
    assert defs["Rollout"]["properties"]["unsafe_states"]["maxItems"] == MAX_UNSAFE_STATES
    assert set(defs["FixHint"]["required"]) == set(FixHint.model_fields)


@pytest.mark.parametrize(
    ("mutate", "where"),
    [
        (lambda d: d["rules"][0]["fix_hint"].pop("check"), "check"),
        (lambda d: d["rules"][0]["fix_hint"].update(config_edit="x"), "config_edit"),
        (lambda d: d["rollout"].update(status="safe"), "safe"),
        (lambda d: d["rollout"].update(snapshot_cap=0), "0"),
        (
            lambda d: d["lint_incomplete"].append(
                {"file": "/etc/passwd", "block": None, "line": None, "text": None, "reason": "x"}
            ),
            "/etc/passwd",
        ),
    ],
)
def test_exported_schema_rejects_bad_phase_3_shapes(mutate: Mutation, where: str) -> None:
    data = unknown_result()
    mutate(data)
    errors = [error.message for error in VALIDATOR.iter_errors(data)]
    assert errors, where
    assert any(where in message for message in errors), errors


def test_models_are_frozen() -> None:
    model = FixHint.model_validate(c1_hint())
    with pytest.raises(ValidationError):
        model.summary = "changed"  # type: ignore[misc]
    roll = Rollout.model_validate(rollout())
    with pytest.raises(ValidationError):
        roll.exhaustive = False  # type: ignore[misc]
    assert copy.deepcopy(roll) == roll


# ================================================================ root cause not built (issue #107)

NOT_BUILT = "the root cause was not built: no flow has a trace in both snapshots"


def test_changetwin_fail_may_carry_root_cause_not_built_instead() -> None:
    data = _apply(fail_result(), _rule(0, root_cause=None, root_cause_not_built=NOT_BUILT))
    result = Result.model_validate(data)
    assert result.rules[0].root_cause_not_built == NOT_BUILT
    assert [error.message for error in VALIDATOR.iter_errors(data)] == []
    assert result.model_dump(mode="json") == data
    check_result_complete_phase3(result)


def test_root_cause_not_built_is_left_out_when_null() -> None:
    dumped = Result.model_validate(fail_result()).model_dump(mode="json")
    assert all("root_cause_not_built" not in entry for entry in dumped["rules"])


@pytest.mark.parametrize(
    ("mutations", "fragment"),
    [
        pytest.param(
            [_rule(0, root_cause_not_built=NOT_BUILT)],
            "set exactly one of root_cause and root_cause_not_built",
            id="both",
        ),
        pytest.param(
            [_rule(0, root_cause=None)],
            "a changetwin FAIL needs a root_cause (ADR 0012) or root_cause_not_built",
            id="neither",
        ),
        pytest.param(
            [_rule(1, root_cause_not_built=NOT_BUILT)],
            "root_cause_not_built is set only for a changetwin FAIL",
            id="on a PASS",
        ),
        pytest.param(
            [_baseline("batfish_only"), _rule(0, root_cause_not_built=NOT_BUILT)],
            "root_cause_not_built is set only for a changetwin FAIL",
            id="in batfish_only",
        ),
        pytest.param(
            [_rule(0, root_cause=None, root_cause_not_built="x" * 501)],
            "root_cause_not_built",
            id="too long",
        ),
        pytest.param(
            [_rule(0, root_cause=None, root_cause_not_built="two\nlines")],
            "root_cause_not_built",
            id="two lines",
        ),
    ],
)
def test_root_cause_not_built_rules_reject(mutations: list[Mutation], fragment: str) -> None:
    rejected(Result, _apply(fail_result(), *mutations), fragment)


def test_root_cause_not_built_on_an_unknown_is_rejected() -> None:
    data = _apply(unknown_result(), _rule(0, root_cause_not_built=NOT_BUILT))
    rejected(Result, data, "root_cause_not_built is set only for a changetwin FAIL")
