"""Tests for changetwin.schema: every validation rule, the loaders, round trips and the contract.

Each rule has an accepting and a rejecting test. Valid inputs start from the committed examples in
``docs/schemas/examples/`` and are changed one field at a time.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
import tempfile
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from changetwin.errors import SchemaError
from changetwin.schema import (
    MAX_DEPTH,
    MAX_FILE_BYTES,
    RESULT_VOLATILE_FIELDS,
    RULE_IDS,
    App,
    CaseSpec,
    Category,
    ChangeType,
    CheckStatus,
    Disposition,
    Expect,
    Inventory,
    Member,
    Priority,
    Result,
    ResultBody,
    RulesFile,
    Snapshot,
    Topology,
    Verdict,
    Workflow,
    check_result_against_case,
    check_result_against_rules,
    check_rules_against_inventory,
    is_valid_identifier,
    json_schema,
    load_case,
    load_inventory,
    load_result,
    load_rules,
)
from tools.export_schemas import SCHEMA_MODELS, build_schemas, main, render, stale_files

ROOT = Path(__file__).parents[2]
SCHEMA_DIR = ROOT / "docs" / "schemas"
EXAMPLES = SCHEMA_DIR / "examples"

Data = dict[str, Any]
Mutation = Callable[[Data], None]


def read_example(name: str) -> Data:
    text = (EXAMPLES / name).read_text(encoding="utf-8")
    data: Data = json.loads(text) if name.endswith(".json") else yaml.safe_load(text)
    return data


def inventory_data() -> Data:
    return read_example("inventory.json")


def rules_data() -> Data:
    return read_example("rules.yaml")


def case_data() -> Data:
    return read_example("case.yaml")


def result_data() -> Data:
    return read_example("result.json")


def fail_example() -> Data:
    return read_example("result-fail.json")


def passing_result() -> Data:
    """A valid changetwin result where nothing changed: every check passes, every rule PASSes.

    The Phase 2 sections are consistent with that: full dependency coverage (copied from the FAIL
    example, where every check passes), a rollback that restores every rule, and no impact.
    """
    data = result_data()
    full_coverage = [entry["dependency_coverage"] for entry in fail_example()["rules"]]
    for entry, coverage in zip(data["rules"], full_coverage, strict=True):
        ok = entry["expect"] == "ALLOW"
        entry["verdict"] = "PASS"
        entry["reason"] = "C1-C3 passed; Batfish verdict PASS"
        entry["checks"] = {"C1": "pass", "C2": "pass", "C3": "pass"}
        entry["missing_devices"] = []
        entry["batfish"]["old_ok"] = ok
        entry["batfish"]["new_ok"] = ok
        entry["batfish"]["dispositions"] = ["DELIVERED_TO_SUBNET"] if ok else ["DENIED_IN"]
        entry["dependency_coverage"] = coverage
        entry["fix_hint"] = None  # a fix hint belongs only to an UNKNOWN (Phase 3)
    data["rollout"] = fail_example()["rollout"]  # no gate failure: not the "incomplete_input" one
    data["rollback"] = {
        "status": "restores_all",
        "rules": [
            {"rule": entry["rule"], "verdict": "PASS", "reason": "rollback keeps the rule"}
            for entry in data["rules"]
        ],
    }
    data["unintended_impact"] = {
        "status": "complete",
        "status_reason": None,
        "flows_found": 0,
        "flows": [],
        "groups": [],
    }
    return data


def failing_result() -> Data:
    """A valid changetwin result where R1 (DENY) now lets traffic through: FAIL, ranked High.

    Its ``root_cause`` (required on a changetwin FAIL, ADR 0012) is the FAIL example's.
    """
    data = passing_result()
    entry = data["rules"][0]
    entry["verdict"] = "FAIL"
    entry["reason"] = "Batfish verdict FAIL: traffic now delivered"
    entry["batfish"].update(new_ok=True, dispositions=["DELIVERED_TO_SUBNET"], diff_flows=1)
    entry["priority"] = "High"
    entry["root_cause"] = fail_example()["rules"][0]["root_cause"]
    return data


def warning(**changes: Any) -> Data:
    item: Data = {
        "snapshot": "new",
        "file": "configs/edge.cfg",
        "line": 12,
        "text": " permit tcp any any eq 443",
        "block": "ip access-list extended PRINTER_IN",
        "device": "edge",
    }
    item.update(changes)
    return item


def messages(exc: ValidationError) -> str:
    return " | ".join(f"{error['loc']} {error['msg']}" for error in exc.errors())


def assert_rejected(model: type[BaseModel], data: Data, fragment: str) -> None:
    with pytest.raises(ValidationError) as info:
        model.model_validate(data)
    assert fragment in messages(info.value), messages(info.value)


# ================================================================ examples


@pytest.mark.parametrize(
    ("model", "factory"),
    [
        (Inventory, inventory_data),
        (RulesFile, rules_data),
        (CaseSpec, case_data),
        (Result, result_data),
        (Result, passing_result),
        (Result, failing_result),
    ],
)
def test_valid_inputs_are_accepted(model: type[BaseModel], factory: Callable[[], Data]) -> None:
    model.model_validate(factory())


def test_examples_agree_with_each_other() -> None:
    inventory = load_inventory(EXAMPLES / "inventory.json")
    rules = load_rules(EXAMPLES / "rules.yaml")
    case = load_case(EXAMPLES / "case.yaml")
    result = load_result(EXAMPLES / "result.json")
    check_rules_against_inventory(rules, inventory)
    check_result_against_rules(result, rules)
    check_result_against_case(result, case)
    assert result.created_at == dt.datetime(2027, 4, 12, 10, 20, tzinfo=dt.UTC)
    assert rules.by_id(RULE_IDS[5]).dst_devices == ("edge", "core", "dc", "acc", "mgmt")


# ================================================================ inventory


def _set(path: str, value: Any) -> Mutation:
    """Return a mutation that sets ``a.b.0.c`` style paths."""

    def apply(data: Data) -> None:
        *parents, last = path.split(".")
        target: Any = data
        for part in parents:
            target = target[int(part)] if part.isdigit() else target[part]
        if last.isdigit():
            target[int(last)] = value
        else:
            target[last] = value

    return apply


def _delete(path: str) -> Mutation:
    def apply(data: Data) -> None:
        *parents, last = path.split(".")
        target: Any = data
        for part in parents:
            target = target[int(part)] if part.isdigit() else target[part]
        del target[last]

    return apply


def _append(path: str, value: Any) -> Mutation:
    def apply(data: Data) -> None:
        target: Any = data
        for part in path.split("."):
            target = target[int(part)] if part.isdigit() else target[part]
        target.append(copy.deepcopy(value))

    return apply


INVENTORY_REJECTS: list[tuple[str, Mutation, str]] = [
    ("unknown link device", _set("links.0.b", "core9"), "device 'core9' is not in devices"),
    ("unknown zone device", _set("zones.0.device", "edge9"), "device 'edge9' is not in devices"),
    (
        "interface used by a link and a zone",
        _set("zones.0.interface", "GigabitEthernet0/0"),
        "interface edge GigabitEthernet0/0 is used more than once",
    ),
    (
        "interface used by two zones",
        _set("zones.1.interface", "GigabitEthernet0/1"),
        "interface edge GigabitEthernet0/1 is used more than once",
    ),
    ("bad CIDR, host bits set", _set("zones.0.cidr", "10.1.10.1/24"), "valid IPv4 network"),
    ("bad CIDR, prefix 33", _set("zones.0.cidr", "10.1.10.0/33"), "valid IPv4 network"),
    ("bad CIDR, not an address", _set("zones.0.cidr", "guest"), "valid IPv4 network"),
    ("bad CIDR, IPv6", _set("zones.0.cidr", "2001:db8::/64"), "valid IPv4 network"),
    ("duplicate zone name", _set("zones.1.name", "guest"), "zone name used more than once: guest"),
    ("overlapping zones", _set("zones.1.cidr", "10.1.0.0/16"), "overlap"),
    ("duplicate device", _append("devices", "edge"), "device listed more than once: edge"),
    ("link to itself", _set("links.0.b", "edge"), "link from 'edge' to itself"),
    ("abbreviated interface", _set("links.0.a_if", "Gi0/0"), "should match pattern"),
    ("upper-case device", _set("devices.0", "Edge"), "should match pattern"),
    ("unknown topology", _set("topology", "T4"), "topology"),
    ("no devices", _set("devices", []), "at least 1 item"),
    ("no zones", _set("zones", []), "at least 1 item"),
    ("extra top-level field", _set("site", "hq"), "Extra inputs are not permitted"),
    ("extra link field", _set("links.0.speed", 1000), "Extra inputs are not permitted"),
    ("missing field", _delete("links"), "Field required"),
    ("device as a number", _set("devices.0", 5), "Input should be a valid string"),
]


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [pytest.param(m, f, id=name) for name, m, f in INVENTORY_REJECTS],
)
def test_inventory_rejects(mutate: Mutation, fragment: str) -> None:
    data = inventory_data()
    mutate(data)
    assert_rejected(Inventory, data, fragment)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(_set("zones.0.interface", "GigabitEthernet0/9"), id="new free interface"),
        pytest.param(_set("zones.0.cidr", "10.1.10.0/25"), id="smaller subnet"),
        pytest.param(_set("links.0.a_if", "GigabitEthernet0/0/0.10"), id="sub-interface"),
        pytest.param(_set("links", []), id="no links"),
        pytest.param(_set("devices.0", "hq-edge"), id="hyphenated device (zones and link stale)"),
    ],
)
def test_inventory_accepts_variants(mutate: Mutation) -> None:
    data = inventory_data()
    mutate(data)
    if data["devices"][0] == "hq-edge":  # keep references valid for the renamed device
        for item in (*data["links"], *data["zones"]):
            for key in ("a", "b", "device"):
                if item.get(key) == "edge":
                    item[key] = "hq-edge"
    Inventory.model_validate(data)


def test_inventory_same_interface_name_on_two_devices_is_fine() -> None:
    data = inventory_data()
    # Every device uses GigabitEthernet0/0 for its uplink in the example: that is not a reuse.
    assert sum(link["b_if"] == "GigabitEthernet0/0" for link in data["links"]) == len(data["links"])
    Inventory.model_validate(data)


# ================================================================ rules


def _rule(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index].update(changes)

    return apply


def _rule_drop(index: int, key: str) -> Mutation:
    def apply(data: Data) -> None:
        del data["rules"][index][key]

    return apply


RULES_REJECTS: list[tuple[str, Mutation, str]] = [
    (
        "both dst and dst_devices",
        _rule(0, dst_devices=["dc"]),
        "exactly one of 'dst' or 'dst_devices'",
    ),
    ("neither dst nor dst_devices", _rule_drop(0, "dst"), "exactly one of 'dst' or 'dst_devices'"),
    ("explicit null dst", _rule(5, dst=None), "'dst' must be left out, not null"),
    ("explicit null dst_devices", _rule(0, dst_devices=None), "'dst_devices' must be left out"),
    ("empty dst_devices", _rule(5, dst_devices=[], dst_ips=[]), "at least 1 item"),
    ("unknown rule id", _rule(0, id="R7"), "id"),
    ("duplicate rule id", _rule(1, id="R1"), "rule id used more than once: R1"),
    ("missing rule", lambda d: d["rules"].pop(), "at least 6 items"),
    ("seven rules", lambda d: d["rules"].append(d["rules"][0]), "at most 6 items"),
    ("priority 0", _rule(0, priority=0), "greater than or equal to 1"),
    ("priority 4", _rule(0, priority=4), "less than or equal to 3"),
    ("priority as text", _rule(0, priority="3"), "Input should be a valid integer"),
    ("priority as bool", _rule(0, priority=True), "Input should be a valid integer"),
    ("protected as text", _rule(0, protected="yes"), "Input should be a valid boolean"),
    ("protected as 1", _rule(0, protected=1), "Input should be a valid boolean"),
    ("unknown app", _rule(0, apps=["telnet"]), "apps"),
    ("repeated app", _rule(1, apps=["http", "http"]), "apps repeated: http"),
    ("repeated ip", _rule(0, dst_ips=["10.1.200.10", "10.1.200.10"]), "dst_ips repeated"),
    ("no ips", _rule(0, dst_ips=[]), "at least 1 item"),
    ("bad ip", _rule(0, dst_ips=["10.1.200.300"]), "dst_ips"),
    ("same src and dst", _rule(0, dst="guest"), "src and dst are the same zone 'guest'"),
    ("fewer ips than devices", _rule(5, dst_ips=["10.1.250.1"]), "one address per entry"),
    ("repeated device", _rule(5, dst_devices=["edge"] * 5), "dst_devices repeated: edge"),
    (
        "subnet with dst_devices",
        _rule(5, dst_ips=["10.1.250.0/24", "10.1.250.2", "10.1.250.3", "10.1.250.4", "10.1.250.5"]),
        "every dst_ips entry must be a single address",
    ),
    ("unknown expect", _rule(0, expect="BLOCK"), "expect"),
    ("lower-case expect", _rule(0, expect="deny"), "expect"),
    ("multi-line name", _rule(0, name="Guest\nPayroll"), "should match pattern"),
    ("empty name", _rule(0, name=""), "should match pattern"),
    ("extra rule field", _rule(0, owner="Owais"), "Extra inputs are not permitted"),
    ("bad zone name", _rule(0, src="Guest Zone"), "should match pattern"),
    ("topology missing", lambda d: d.pop("topology"), "Field required"),
]


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [pytest.param(m, f, id=name) for name, m, f in RULES_REJECTS],
)
def test_rules_reject(mutate: Mutation, fragment: str) -> None:
    data = rules_data()
    mutate(data)
    assert_rejected(RulesFile, data, fragment)


def test_rules_accept_any_order_all_traffic_and_subnets() -> None:
    data = rules_data()
    data["rules"].reverse()
    data["rules"][0]["apps"] = []
    rules = RulesFile.model_validate(data)
    assert [rule.id for rule in rules.rules] == list(reversed(RULE_IDS))
    r5 = rules.by_id(RULE_IDS[4])
    assert r5.apps == ()
    assert r5.dst_ips == (IPv4Network("10.1.20.0/24"),)
    assert rules.by_id(RULE_IDS[0]).dst_ips == (IPv4Address("10.1.200.10"),)


def test_rule_dump_leaves_out_unused_destination() -> None:
    rules = RulesFile.model_validate(rules_data())
    dumped = rules.model_dump(mode="json")["rules"]
    assert "dst_devices" not in dumped[0]
    assert dumped[0]["dst"] == "payroll"
    assert "dst" not in dumped[5]
    assert dumped[4]["dst_ips"] == ["10.1.20.0/24"]


# ================================================================ case


def _case(**changes: Any) -> Data:
    data = case_data()
    data.update(changes)
    return data


CASE_REJECTS: list[tuple[str, Data, str]] = [
    ("unknown category", _case(category="incomplete_vlan"), "category"),
    ("bad id regex, slash", _case(id="T1/INC-DEV-01"), "should match pattern"),
    ("bad id regex, dots", _case(id="../T1-INC-DEV-01"), "should match pattern"),
    ("bad id regex, one digit", _case(id="T1-INC-DEV-1"), "should match pattern"),
    ("bad id regex, trailing newline", _case(id="T1-INC-DEV-01\n"), "should match pattern"),
    ("id of another topology", _case(id="T2-INC-DEV-01"), "does not start with topology T1"),
    ("id of another category", _case(id="T1-INC-LNK-01"), "needs the code INC-DEV"),
    ("expected does not fit category", _case(expected="PASS"), "needs expected UNKNOWN"),
    ("wrong verdict enum", _case(expected="OK"), "expected"),
    ("lower-case verdict", _case(expected="unknown"), "expected"),
    ("mixed change type", _case(change_type="MIXED"), "change_type"),
    (
        "acl violation with a route change",
        _case(id="T1-ACL-01", category="acl_violation", expected="FAIL", change_type="ROUTE"),
        "needs change_type ACL",
    ),
    (
        "route violation with an acl change",
        _case(id="T1-RTE-01", category="route_violation", expected="FAIL", change_type="ACL"),
        "needs change_type ROUTE",
    ),
    ("unknown member", _case(expected_confirmed_by="Claude"), "expected_confirmed_by"),
    ("multi-line description", _case(description="a\nb"), "should match pattern"),
    ("long description", _case(description="x" * 301), "at most 300 characters"),
    ("extra field", _case(severity="High"), "Extra inputs are not permitted"),
    ("unknown target rule", _case(target_rule="R0"), "target_rule"),
]


@pytest.mark.parametrize(
    ("data", "fragment"),
    [pytest.param(d, f, id=name) for name, d, f in CASE_REJECTS],
)
def test_case_rejects(data: Data, fragment: str) -> None:
    assert_rejected(CaseSpec, data, fragment)


def test_case_needs_confirmed_by_key_even_when_null() -> None:
    data = case_data()
    del data["expected_confirmed_by"]
    assert_rejected(CaseSpec, data, "Field required")


@pytest.mark.parametrize(
    ("case_id", "category", "expected", "change_type"),
    [
        ("T1-ACL-01", "acl_violation", "FAIL", "ACL"),
        ("T2-RTE-03", "route_violation", "FAIL", "ROUTE"),
        ("T3-INC-DEV-02", "incomplete_device", "UNKNOWN", "ROUTE"),
        ("T1-INC-LNK-01", "incomplete_link", "UNKNOWN", "ACL"),
        ("T2-INC-CMD-04", "incomplete_command", "UNKNOWN", "ACL"),
        ("T3-SAFE-05", "safe", "PASS", "ROUTE"),
        ("T1-SAFE-UW-02", "safe_unrelated_warning", "PASS", "ACL"),
    ],
)
def test_case_accepts_every_spec_id(
    case_id: str, category: str, expected: str, change_type: str
) -> None:
    data = _case(
        id=case_id,
        topology=case_id[:2],
        category=category,
        expected=expected,
        change_type=change_type,
        expected_confirmed_by="Owais",
    )
    case = CaseSpec.model_validate(data)
    assert case.expected_confirmed_by is Member.OWAIS


# ================================================================ result


def _entry(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index].update(changes)

    return apply


def _facts(index: int, **changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data["rules"][index]["batfish"].update(changes)

    return apply


def _top(**changes: Any) -> Mutation:
    def apply(data: Data) -> None:
        data.update(changes)

    return apply


def _baseline(workflow: str) -> Mutation:
    """Turn a changetwin result into a baseline one: no gate checks, no Phase 2 or 3 sections."""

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


SKIP = {"C1": "skipped", "C2": "skipped", "C3": "skipped"}
ALL_PASS = {"C1": "pass", "C2": "pass", "C3": "pass"}
LINK = {"a": "core", "a_if": "GigabitEthernet0/1", "b": "dc", "b_if": "GigabitEthernet0/0"}

# (name, base factory, mutation, expected fragment)
RESULT_REJECTS: list[tuple[str, Callable[[], Data], Mutation, str]] = [
    ("wrong verdict enum", result_data, _entry(0, verdict="OK"), "verdict"),
    ("bad case id regex", result_data, _top(case_id="../etc"), "should match pattern"),
    ("case id too long", result_data, _top(case_id="a" * 65), "should match pattern"),
    ("case id leading dash", result_data, _top(case_id="-a"), "should match pattern"),
    ("unknown workflow", result_data, _top(workflow="b3"), "workflow"),
    ("unknown change type", result_data, _top(change_type="NAT"), "change_type"),
    ("extra field", result_data, _top(notes="x"), "Extra inputs are not permitted"),
    ("extra rule field", result_data, _entry(0, severity="High"), "Extra inputs"),
    ("rules out of order", result_data, lambda d: d["rules"].reverse(), "R1 to R6 in order"),
    ("five rules", result_data, lambda d: d["rules"].pop(), "at least 6 items"),
    (
        "UNKNOWN without a failed check",
        result_data,
        _entry(0, checks=SKIP, missing_devices=[]),
        "UNKNOWN needs at least one failed check",
    ),
    (
        "PASS with a skipped check",
        passing_result,
        _entry(0, checks={**ALL_PASS, "C3": "skipped"}),
        "needs C1, C2 and C3 all 'pass'",
    ),
    (
        "missing devices with C1 pass",
        result_data,
        _entry(0, checks={"C1": "pass", "C2": "fail", "C3": "skipped"}),
        "missing_devices needs C1 'fail'",
    ),
    (
        "INSUFFICIENT_INFO with C1 pass",
        result_data,
        _entry(0, missing_devices=[], checks={"C1": "pass", "C2": "fail", "C3": "skipped"}),
        "INSUFFICIENT_INFO trace needs C1 'fail'",
    ),
    (
        "missing links with C2 skipped",
        result_data,
        _entry(0, missing_links=[LINK]),
        "missing_links needs C2 'fail'",
    ),
    (
        "related warning with C3 skipped",
        result_data,
        _entry(0, related_warnings=[warning()]),
        "related_warnings needs C3 'fail'",
    ),
    (
        "batfish_only answers UNKNOWN",
        result_data,
        _baseline("batfish_only"),
        "batfish_only never answers UNKNOWN",
    ),
    (
        "baseline runs gate checks",
        passing_result,
        _top(workflow="any_warning"),
        "runs no gate checks",
    ),
    (
        "priority on a PASS",
        passing_result,
        _entry(1, priority="Low"),
        "priority is set only for a changetwin FAIL",
    ),
    (
        "priority on a batfish_only FAIL",
        lambda: _apply(failing_result(), _baseline("batfish_only"), _entry(0, priority="High")),
        _top(),
        "priority is set only for a changetwin FAIL",
    ),
    ("unknown priority", failing_result, _entry(0, priority="Critical"), "priority"),
    (
        "verdict contradicts Batfish facts",
        passing_result,
        _facts(0, new_ok=True),
        "contradicts the Batfish facts",
    ),
    (
        "missing devices unsorted",
        result_data,
        _entry(0, missing_devices=["dc", "core"]),
        "missing_devices must be sorted",
    ),
    (
        "missing devices repeated",
        result_data,
        _entry(0, missing_devices=["core", "core"]),
        "missing_devices must be sorted",
    ),
    (
        "missing links repeated",
        result_data,
        _entry(0, checks={"C1": "fail", "C2": "fail", "C3": "skipped"}, missing_links=[LINK, LINK]),
        "missing_links must be sorted",
    ),
    (
        "dispositions unsorted",
        result_data,
        _facts(0, dispositions=["INSUFFICIENT_INFO", "DENIED_IN"]),
        "dispositions must be sorted",
    ),
    ("unknown disposition", result_data, _facts(0, dispositions=["DROPPED"]), "dispositions"),
    (
        "unrelated warning without a block",
        passing_result,
        _entry(0, unrelated_warnings=[warning(block=None)]),
        "an unrelated warning needs a block",
    ),
    (
        "warnings unsorted",
        passing_result,
        _entry(0, unrelated_warnings=[warning(line=20), warning(line=3)]),
        "unrelated_warnings must be sorted",
    ),
    (
        "warning file outside configs",
        passing_result,
        _entry(0, unrelated_warnings=[warning(file="../edge.cfg")]),
        "should match pattern",
    ),
    (
        "warning line 0",
        passing_result,
        _entry(0, unrelated_warnings=[warning(line=0)]),
        "greater than or equal to 1",
    ),
    (
        "warning text with a newline",
        passing_result,
        _entry(0, unrelated_warnings=[warning(text="a\nb")]),
        "should match pattern",
    ),
    (
        "warning text with an escape character",
        passing_result,
        _entry(0, unrelated_warnings=[warning(text="a\x1b[31m")]),
        "should match pattern",
    ),
    (
        "created_at not UTC",
        result_data,
        _top(created_at="2027-04-12T15:20:00+05:00"),
        "must be in UTC",
    ),
    ("created_at naive", result_data, _top(created_at="2027-04-12T10:20:00"), "must be in UTC"),
    ("created_at as a number", result_data, _top(created_at=1_800_000_000), "ISO 8601"),
    ("git commit not hex", result_data, _top(git_commit="xyz1234"), "should match pattern"),
    ("git commit too short", result_data, _top(git_commit="a1b2c3"), "should match pattern"),
    (
        "digest placeholder",
        result_data,
        _top(tool_versions={"batfish_image": "sha256:…", "pybatfish": "2026.9.17.3748"}),
        "should match pattern",
    ),
    (
        "pybatfish version text",
        result_data,
        _top(tool_versions={"batfish_image": "sha256:" + "0" * 64, "pybatfish": "latest"}),
        "should match pattern",
    ),
    ("diff_flows as text", result_data, _facts(0, diff_flows="3"), "valid integer"),
    ("diff_flows negative", result_data, _facts(0, diff_flows=-1), "greater than or equal to 0"),
    ("trace_hops as bool", result_data, _facts(0, trace_hops=True), "valid integer"),
    ("old_ok as text", result_data, _facts(0, old_ok="false"), "valid boolean"),
    ("unknown check status", result_data, _entry(0, checks={**SKIP, "C1": "ok"}), "C1"),
    ("check C4 added", result_data, _entry(0, checks={**SKIP, "C4": "pass"}), "Extra inputs"),
    ("rule_priority missing", result_data, lambda d: d["rules"][0].pop("rule_priority"), "Field"),
    ("protected as text", result_data, _entry(0, protected="true"), "valid boolean"),
    ("reason empty", result_data, _entry(0, reason=""), "should match pattern"),
]


def _apply(data: Data, *mutations: Mutation) -> Data:
    for mutate in mutations:
        mutate(data)
    return data


@pytest.mark.parametrize(
    ("factory", "mutate", "fragment"),
    [pytest.param(b, m, f, id=name) for name, b, m, f in RESULT_REJECTS],
)
def test_result_rejects(factory: Callable[[], Data], mutate: Mutation, fragment: str) -> None:
    data = factory()
    mutate(data)
    assert_rejected(Result, data, fragment)


@pytest.mark.parametrize(
    ("factory", "mutations"),
    [
        pytest.param(
            passing_result,
            [_entry(0, unrelated_warnings=[warning(line=3), warning(line=20)])],
            id="sorted unrelated warnings",
        ),
        pytest.param(
            passing_result,
            [_entry(0, unrelated_warnings=[warning(line=None, device=None, text="\tremark x")])],
            id="warning without line or device, with a tab",
        ),
        pytest.param(
            result_data,
            [
                _entry(
                    0,
                    checks={"C1": "fail", "C2": "fail", "C3": "fail"},
                    missing_links=[LINK],
                    related_warnings=[warning(block=None), warning(snapshot="old", block=None)],
                )
            ],
            id="every check fails, unmapped related warnings",
        ),
        pytest.param(failing_result, [_entry(0, priority=None)], id="FAIL not ranked yet"),
        pytest.param(failing_result, [_top(change_type="MIXED")], id="mixed change"),
        pytest.param(failing_result, [_baseline("batfish_only")], id="batfish_only PASS and FAIL"),
        pytest.param(result_data, [_baseline("any_warning")], id="any_warning UNKNOWN"),
        pytest.param(
            result_data, [_top(created_at="2027-04-12T10:20:00+00:00")], id="UTC as +00:00"
        ),
        pytest.param(
            result_data, [_top(case_id="upload-20270412-1", git_commit="a" * 40)], id="upload id"
        ),
    ],
)
def test_result_accepts_variants(factory: Callable[[], Data], mutations: list[Mutation]) -> None:
    Result.model_validate(_apply(factory(), *mutations))


def test_result_body_has_no_volatile_fields() -> None:
    assert set(Result.model_fields) - set(ResultBody.model_fields) == RESULT_VOLATILE_FIELDS
    body = {k: v for k, v in result_data().items() if k not in RESULT_VOLATILE_FIELDS}
    ResultBody.model_validate(body)
    assert_rejected(ResultBody, result_data(), "Extra inputs are not permitted")


def test_models_are_frozen() -> None:
    result = Result.model_validate(result_data())
    with pytest.raises(ValidationError, match="frozen"):
        result.case_id = "other"  # type: ignore[misc]


# ================================================================ cross-file checks


def test_rules_against_inventory_rejects_unknown_zone_device_and_topology() -> None:
    inventory = Inventory.model_validate(inventory_data())
    data = rules_data()
    data["topology"] = "T2"
    data["rules"][0]["dst"] = "finance"
    data["rules"][5]["dst_devices"] = ["edge", "core", "dc", "acc", "core9"]
    with pytest.raises(SchemaError) as info:
        check_rules_against_inventory(RulesFile.model_validate(data), inventory)
    text = str(info.value)
    assert "rules are for T2, inventory is T1" in text
    assert "rule R1: zone 'finance' is not in the inventory" in text
    assert "rule R6: device 'core9' is not in the inventory" in text


@pytest.mark.parametrize(
    ("field", "value", "fragment"),
    [
        ("rule_priority", 1, "rule R1: rule_priority is 1, rules.yaml has 3"),
        ("protected", False, "rule R1: protected is False, rules.yaml has True"),
        ("name", "Guest to Pay", "rule R1: name is 'Guest to Pay'"),
        ("expect", "ALLOW", "rule R1: expect is"),
    ],
)
def test_result_against_rules_rejects_a_changed_copy(field: str, value: Any, fragment: str) -> None:
    rules = RulesFile.model_validate(rules_data())
    data = passing_result()
    data["rules"][0][field] = value
    if field == "expect":  # keep the entry valid on its own: ALLOW with ok/ok is a PASS
        data["rules"][0]["batfish"].update(old_ok=True, new_ok=True)
    with pytest.raises(SchemaError, match=r"does not match rules\.yaml") as info:
        check_result_against_rules(Result.model_validate(data), rules)
    assert fragment in str(info.value)


def test_result_against_case_rejects_other_id_and_change_type() -> None:
    case = CaseSpec.model_validate(case_data())
    result = Result.model_validate(
        {**result_data(), "case_id": "T1-ACL-01", "change_type": "MIXED"}
    )
    with pytest.raises(SchemaError) as info:
        check_result_against_case(result, case)
    assert "case_id is T1-ACL-01" in str(info.value)
    assert "change_type is MIXED, case.yaml has ACL" in str(info.value)


# ================================================================ identifiers


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("T1-INC-DEV-01", True),
        ("a", True),
        ("A_b-9", True),
        ("x" * 64, True),
        ("x" * 65, False),
        ("", False),
        ("-a", False),
        ("_a", False),
        ("a/b", False),
        ("..", False),
        ("a b", False),
        ("a\n", False),
        ("é", False),
    ],
)
def test_is_valid_identifier(value: str, valid: bool) -> None:
    assert is_valid_identifier(value) is valid


# ================================================================ loaders


def write(tmp_path: Path, name: str, content: str | bytes) -> Path:
    path = tmp_path / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_bytes(content.encode("utf-8"))
    return path


LOADERS: list[tuple[Callable[[Path], BaseModel], str]] = [
    (load_inventory, "inventory.json"),
    (load_rules, "rules.yaml"),
    (load_case, "case.yaml"),
    (load_result, "result.json"),
]


@pytest.mark.parametrize(("loader", "name"), LOADERS)
def test_loader_reads_example(loader: Callable[[Path], BaseModel], name: str) -> None:
    assert isinstance(loader(EXAMPLES / name), BaseModel)


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ('{"topology": "T1",', "not valid JSON (line 1"),
        ("[1, 2]", "the top level must be a mapping (an object), found list"),
        ('"text"', "found str"),
        ("null", "found nothing"),
        ("", "not valid JSON"),
        ('{"topology": "T1", "topology": "T2"}', "duplicate key 'topology'"),
        ('{"a": NaN}', "NaN is not allowed"),
        ('{"a": Infinity}', "Infinity is not allowed"),
        ('{"a": 1e999}', "numbers must be finite"),
        ("[" * (MAX_DEPTH + 5) + "]" * (MAX_DEPTH + 5), "found list"),
        ('{"a": ' + "[" * (MAX_DEPTH + 5) + "]" * (MAX_DEPTH + 5) + "}", "nested more than"),
        ('{"a": ' + "[" * 100_000 + "]" * 100_000 + "}", "nested more than"),
        ('{"topology": "T1"}', "does not match the Inventory format (devices: Field required"),
    ],
)
def test_json_loader_rejects(tmp_path: Path, content: str, fragment: str) -> None:
    path = write(tmp_path, "inventory.json", content)
    with pytest.raises(SchemaError) as info:
        load_inventory(path)
    assert fragment in str(info.value)
    assert str(info.value).startswith(path.as_posix())


ALIAS_BOMB = "\n".join(
    [
        "a: &a [x, x, x, x, x, x, x, x, x, x]",
        "b: &b [*a, *a, *a, *a, *a, *a, *a, *a, *a, *a]",
        "c: &c [*b, *b, *b, *b, *b, *b, *b, *b, *b, *b]",
        "d: &d [*c, *c, *c, *c, *c, *c, *c, *c, *c, *c]",
        "e: &e [*d, *d, *d, *d, *d, *d, *d, *d, *d, *d]",
        "f: [*e, *e, *e, *e, *e, *e, *e, *e, *e, *e]",
    ]
)


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("topology: [T1", "not valid YAML (line"),
        ("- a\n- b\n", "the top level must be a mapping (an object), found list"),
        ("just text\n", "found str"),
        ("", "found nothing"),
        ("# only a comment\n", "found nothing"),
        ("!!python/object/apply:os.system ['echo hi']\n", "not valid YAML"),
        ("a: !!python/object:builtins.object {}\n", "not valid YAML"),
        ("a: !!python/name:builtins.eval\n", "not valid YAML"),
        ("a: 1\n---\nb: 2\n", "not valid YAML"),
        ("1: one\n", "every key must be a string, found int"),
        ("? [a, b]\n: c\n", "not valid YAML"),
        (ALIAS_BOMB, "document holds more than"),
        ("a: .nan\n", "numbers must be finite"),
        ("topology: T1\nrules: []\n", "does not match the RulesFile format (rules: "),
    ],
)
def test_yaml_loader_rejects(tmp_path: Path, content: str, fragment: str) -> None:
    path = write(tmp_path, "rules.yaml", content)
    with pytest.raises(SchemaError) as info:
        load_rules(path)
    assert fragment in str(info.value)


def test_yaml_tag_is_never_executed(tmp_path: Path) -> None:
    marker = tmp_path / "created-by-yaml"
    content = (
        "!!python/object/apply:pathlib.Path.touch "
        f"[!!python/object/apply:pathlib.Path ['{marker.as_posix()}']]\n"
    )
    with pytest.raises(SchemaError):
        load_case(write(tmp_path, "case.yaml", content))
    assert not marker.exists()


def test_yaml_loader_does_not_quote_the_input_line(tmp_path: Path) -> None:
    path = write(tmp_path, "case.yaml", "id: T1-ACL-01\nsecret-ish: [unclosed\n")
    with pytest.raises(SchemaError) as info:
        load_case(path)
    assert "unclosed" not in str(info.value)


def test_validation_message_has_no_input_value_and_is_capped(tmp_path: Path) -> None:
    data = {f"field{i}": "VALUE-XYZ" for i in range(20)}
    path = write(tmp_path, "case.yaml", yaml.safe_dump(data))
    with pytest.raises(SchemaError) as info:
        load_case(path)
    text = str(info.value)
    assert "VALUE-XYZ" not in text
    assert "and " in text
    assert "more)" in text


@pytest.mark.parametrize(("loader", "name"), LOADERS)
def test_loader_rejects_oversized_file(
    tmp_path: Path, loader: Callable[[Path], BaseModel], name: str
) -> None:
    path = write(tmp_path, name, b" " * (MAX_FILE_BYTES + 1))
    with pytest.raises(SchemaError, match="larger than"):
        loader(path)


def test_loader_accepts_file_at_the_size_cap(tmp_path: Path) -> None:
    text = (EXAMPLES / "case.yaml").read_text(encoding="utf-8")
    padded = text + "#" * (MAX_FILE_BYTES - len(text.encode("utf-8")) - 1) + "\n"
    assert len(padded.encode("utf-8")) == MAX_FILE_BYTES
    load_case(write(tmp_path, "case.yaml", padded))


@pytest.mark.parametrize(
    ("loader", "name", "fragment"),
    [
        (load_inventory, "inventory.yaml", "expected a .json file"),
        (load_result, "result.txt", "expected a .json file"),
        (load_rules, "rules.yml", "expected a .yaml file"),
        (load_case, "case.json", "expected a .yaml file"),
    ],
)
def test_loader_rejects_wrong_suffix(
    tmp_path: Path, loader: Callable[[Path], BaseModel], name: str, fragment: str
) -> None:
    with pytest.raises(SchemaError, match=fragment):
        loader(write(tmp_path, name, "{}"))


def test_loader_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SchemaError, match="cannot read file"):
        load_result(tmp_path / "result.json")


def test_loader_rejects_folder(tmp_path: Path) -> None:
    folder = tmp_path / "result.json"
    folder.mkdir()
    with pytest.raises(SchemaError, match="cannot read file"):
        load_result(folder)


def test_loader_rejects_bom_and_bad_utf8(tmp_path: Path) -> None:
    with pytest.raises(SchemaError, match="byte order mark"):
        load_inventory(write(tmp_path, "inventory.json", b"\xef\xbb\xbf{}"))
    with pytest.raises(SchemaError, match=r"not valid UTF-8 \(byte 1\)"):
        load_rules(write(tmp_path, "rules.yaml", b"a\xff: 1"))


def test_loader_rejects_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A real symlink needs extra rights on Windows, so the check is driven through is_symlink.
    path = write(tmp_path, "case.yaml", (EXAMPLES / "case.yaml").read_text(encoding="utf-8"))
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == path or real_is_symlink(self))
    with pytest.raises(SchemaError, match="symlinks are not accepted"):
        load_case(path)


def test_yaml_parse_error_without_mark(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def broken(_text: str) -> object:
        raise yaml.YAMLError

    monkeypatch.setattr(yaml, "safe_load", broken)
    with pytest.raises(SchemaError, match=r"not valid YAML \(YAMLError\)"):
        load_case(write(tmp_path, "case.yaml", "a: 1\n"))


def test_yaml_recursion_error_is_a_schema_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def deep(_text: str) -> object:
        raise RecursionError

    monkeypatch.setattr(yaml, "safe_load", deep)
    with pytest.raises(SchemaError, match="nested more than"):
        load_case(write(tmp_path, "case.yaml", "a: 1\n"))


# ================================================================ property tests

DEVICE_NAMES = st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True)
ZONE_NAMES = st.from_regex(r"[a-z][a-z0-9_]{0,8}", fullmatch=True)
LINE_TEXT = st.text(
    alphabet=st.characters(
        min_codepoint=0x20, exclude_characters="\x7f", exclude_categories=["Cs"]
    ),
    min_size=1,
    max_size=40,
)
CONFIG_TEXT = st.text(
    alphabet=st.characters(
        min_codepoint=0x09,
        exclude_characters=[chr(code) for code in range(0x0A, 0x20)] + ["\x7f"],
        exclude_categories=["Cs"],
    ),
    min_size=1,
    max_size=40,
)
IPV4 = st.ip_addresses(v=4).map(lambda ip: IPv4Address(str(ip)))
NETWORKS = st.builds(
    lambda ip, prefix: IPv4Network((ip, prefix), strict=False), IPV4, st.integers(8, 32)
)


@st.composite
def inventories(draw: st.DrawFn) -> Inventory:
    devices = draw(st.lists(DEVICE_NAMES, min_size=2, max_size=6, unique=True))
    used: dict[str, int] = dict.fromkeys(devices, 0)

    def port(device: str) -> str:
        used[device] += 1
        return f"GigabitEthernet0/{used[device]}"

    links = []
    for _ in range(draw(st.integers(0, 6))):
        a, b = draw(st.lists(st.sampled_from(devices), min_size=2, max_size=2, unique=True))
        links.append({"a": a, "a_if": port(a), "b": b, "b_if": port(b)})
    names = draw(st.lists(ZONE_NAMES, min_size=2, max_size=6, unique=True))
    zones = []
    for index, name in enumerate(names):
        device = draw(st.sampled_from(devices))
        prefix = draw(st.integers(16, 30))
        cidr = IPv4Network((f"10.{index}.0.0", prefix))
        zones.append({"name": name, "cidr": str(cidr), "device": device, "interface": port(device)})
    topology = draw(st.sampled_from(Topology))
    return Inventory.model_validate(
        {"topology": topology, "devices": devices, "links": links, "zones": zones}
    )


@st.composite
def rules_files(draw: st.DrawFn) -> RulesFile:
    inventory = draw(inventories())
    zones = [zone.name for zone in inventory.zones]
    rules = []
    for rule_id in draw(st.permutations(RULE_IDS)):
        src = draw(st.sampled_from(zones))
        rule: Data = {
            "id": rule_id,
            "name": draw(LINE_TEXT),
            "src": src,
            "apps": draw(st.lists(st.sampled_from(App), unique=True)),
            "expect": draw(st.sampled_from(Expect)),
            "priority": draw(st.integers(1, 3)),
            "protected": draw(st.booleans()),
        }
        if draw(st.booleans()):
            rule["dst"] = draw(st.sampled_from([z for z in zones if z != src]))
            rule["dst_ips"] = draw(
                st.lists(st.one_of(IPV4, NETWORKS), min_size=1, max_size=4, unique_by=str)
            )
        else:
            targets = draw(
                st.lists(st.sampled_from(inventory.devices), min_size=1, max_size=4, unique=True)
            )
            rule["dst_devices"] = targets
            rule["dst_ips"] = draw(
                st.lists(IPV4, min_size=len(targets), max_size=len(targets), unique=True)
            )
        rules.append(rule)
    return RulesFile.model_validate({"topology": inventory.topology, "rules": rules})


EXPECTED_BY_CATEGORY = {
    Category.ACL_VIOLATION: ("ACL", Verdict.FAIL, [ChangeType.ACL]),
    Category.ROUTE_VIOLATION: ("RTE", Verdict.FAIL, [ChangeType.ROUTE]),
    Category.INCOMPLETE_DEVICE: ("INC-DEV", Verdict.UNKNOWN, [ChangeType.ACL, ChangeType.ROUTE]),
    Category.INCOMPLETE_LINK: ("INC-LNK", Verdict.UNKNOWN, [ChangeType.ACL, ChangeType.ROUTE]),
    Category.INCOMPLETE_COMMAND: ("INC-CMD", Verdict.UNKNOWN, [ChangeType.ACL, ChangeType.ROUTE]),
    Category.SAFE: ("SAFE", Verdict.PASS, [ChangeType.ACL, ChangeType.ROUTE]),
    Category.SAFE_UNRELATED_WARNING: ("SAFE-UW", Verdict.PASS, [ChangeType.ACL, ChangeType.ROUTE]),
}


@st.composite
def cases(draw: st.DrawFn) -> CaseSpec:
    category = draw(st.sampled_from(Category))
    code, expected, change_types = EXPECTED_BY_CATEGORY[category]
    topology = draw(st.sampled_from(Topology))
    number = draw(st.integers(0, 99))
    return CaseSpec.model_validate(
        {
            "id": f"{topology}-{code}-{number:02d}",
            "topology": topology,
            "category": category,
            "change_type": draw(st.sampled_from(change_types)),
            "target_rule": draw(st.sampled_from(RULE_IDS)),
            "expected": expected,
            "description": draw(LINE_TEXT),
            "expected_confirmed_by": draw(st.none() | st.sampled_from(Member)),
        }
    )


@st.composite
def warnings_lists(draw: st.DrawFn, *, need_block: bool) -> list[Data]:
    items = draw(
        st.lists(
            st.fixed_dictionaries(
                {
                    "snapshot": st.sampled_from(Snapshot),
                    "file": DEVICE_NAMES.map(lambda d: f"configs/{d}.cfg"),
                    "line": st.none() | st.integers(1, 10_000),
                    "text": CONFIG_TEXT,
                    "block": CONFIG_TEXT if need_block else st.none() | CONFIG_TEXT,
                    "device": st.none() | DEVICE_NAMES,
                }
            ),
            max_size=3,
        )
    )
    models = {
        (
            w["snapshot"],
            w["file"],
            w["line"] or 0,
            w["text"],
            w["block"] or "",
            w["device"] or "",
        ): w
        for w in items
    }
    return [models[key] for key in sorted(models)]


@st.composite
def rule_results(draw: st.DrawFn, rule_id: str, workflow: Workflow) -> Data:
    expect = draw(st.sampled_from(Expect))
    old_ok, new_ok = draw(st.booleans()), draw(st.booleans())
    if expect == Expect.DENY:
        batfish = Verdict.FAIL if new_ok and not old_ok else Verdict.PASS
    else:
        batfish = Verdict.FAIL if old_ok and not new_ok else Verdict.PASS
    dispositions = set(draw(st.lists(st.sampled_from(Disposition), max_size=4)))
    missing_devices: list[str] = []
    missing_links: list[Data] = []
    related: list[Data] = []
    priority = None
    root_cause = None
    if workflow == Workflow.CHANGETWIN:
        if draw(st.booleans()):
            verdict = Verdict.UNKNOWN
            statuses = draw(st.lists(st.sampled_from(CheckStatus), min_size=3, max_size=3))
            statuses[draw(st.integers(0, 2))] = CheckStatus.FAIL
            if statuses[0] == CheckStatus.FAIL:
                missing_devices = sorted(set(draw(st.lists(DEVICE_NAMES, max_size=3))))
            else:
                dispositions.discard(Disposition.INSUFFICIENT_INFO)
            if statuses[1] == CheckStatus.FAIL and draw(st.booleans()):
                missing_links = [
                    {
                        "a": "core",
                        "a_if": "GigabitEthernet0/1",
                        "b": "dc",
                        "b_if": "GigabitEthernet0/0",
                    }
                ]
            if statuses[2] == CheckStatus.FAIL:
                related = draw(warnings_lists(need_block=False))
        else:
            verdict = batfish
            statuses = [CheckStatus.PASS] * 3
            dispositions.discard(Disposition.INSUFFICIENT_INFO)
            if verdict == Verdict.FAIL:
                priority = draw(st.none() | st.sampled_from(Priority))
                root_cause = fail_example()["rules"][0]["root_cause"]
    else:
        statuses = [CheckStatus.SKIPPED] * 3
        verdict = batfish
        if workflow == Workflow.ANY_WARNING and draw(st.booleans()):
            verdict = Verdict.UNKNOWN
        related = draw(warnings_lists(need_block=False))
    return {
        "rule": rule_id,
        "name": draw(LINE_TEXT),
        "expect": expect,
        "rule_priority": draw(st.integers(1, 3)),
        "protected": draw(st.booleans()),
        "verdict": verdict,
        "reason": draw(LINE_TEXT),
        "checks": dict(zip(("C1", "C2", "C3"), statuses, strict=True)),
        "missing_devices": missing_devices,
        "missing_links": missing_links,
        "related_warnings": related,
        "unrelated_warnings": draw(warnings_lists(need_block=True)),
        "batfish": {
            "old_ok": old_ok,
            "new_ok": new_ok,
            "dispositions": sorted(dispositions),
            "diff_flows": draw(st.integers(0, 10_000)),
            "diff_zones": draw(st.integers(0, 50)),
            "trace_hops": draw(st.integers(0, 20)),
        },
        "priority": priority,
        "root_cause": root_cause,
    }


@st.composite
def results(draw: st.DrawFn) -> Result:
    workflow = draw(st.sampled_from(Workflow))
    return Result.model_validate(
        {
            "case_id": draw(st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", fullmatch=True)),
            "workflow": workflow,
            "git_commit": draw(st.from_regex(r"[0-9a-f]{7,40}", fullmatch=True)),
            "created_at": draw(
                st.datetimes(
                    min_value=dt.datetime(2000, 1, 1),
                    max_value=dt.datetime(2100, 1, 1),
                    timezones=st.just(dt.UTC),
                )
            ),
            "change_type": draw(st.sampled_from(ChangeType)),
            "tool_versions": {
                "batfish_image": "sha256:" + draw(st.binary(min_size=32, max_size=32)).hex(),
                "pybatfish": ".".join(
                    str(n) for n in draw(st.lists(st.integers(0, 9999), min_size=2, max_size=4))
                ),
            },
            "rules": [draw(rule_results(rule_id, workflow)) for rule_id in RULE_IDS],
        }
    )


MODEL_STRATEGIES: list[tuple[type[BaseModel], st.SearchStrategy[Any]]] = [
    (Inventory, inventories()),
    (RulesFile, rules_files()),
    (CaseSpec, cases()),
    (Result, results()),
]

_SCHEMA_VALIDATORS = {
    model: jsonschema.Draft202012Validator(
        json_schema(model), format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    for model in SCHEMA_MODELS.values()
}
PROPERTY_SETTINGS = settings(suppress_health_check=[HealthCheck.too_slow])


@pytest.mark.parametrize(
    ("model", "strategy"), MODEL_STRATEGIES, ids=lambda x: getattr(x, "__name__", "")
)
def test_round_trip_json(model: type[BaseModel], strategy: st.SearchStrategy[Any]) -> None:
    @PROPERTY_SETTINGS
    @given(strategy)
    def check(instance: BaseModel) -> None:
        text = instance.model_dump_json()
        assert model.model_validate_json(text) == instance
        assert model.model_validate(json.loads(text)) == instance
        # Contract: every valid model dumps to JSON that its exported JSON Schema accepts.
        _SCHEMA_VALIDATORS[model].validate(json.loads(text))

    check()


@pytest.mark.parametrize(
    ("loader", "name", "strategy"),
    [
        (load_inventory, "inventory.json", inventories()),
        (load_rules, "rules.yaml", rules_files()),
        (load_case, "case.yaml", cases()),
        (load_result, "result.json", results()),
    ],
)
def test_round_trip_through_files(
    loader: Callable[[Path], BaseModel], name: str, strategy: st.SearchStrategy[Any]
) -> None:
    @PROPERTY_SETTINGS
    @given(strategy)
    def check(instance: BaseModel) -> None:
        data = instance.model_dump(mode="json")
        text = json.dumps(data) if name.endswith(".json") else yaml.safe_dump(data)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            assert loader(path) == instance

    check()


@pytest.mark.parametrize(("loader", "name"), LOADERS)
def test_loaders_raise_only_schema_error_on_random_text(
    loader: Callable[[Path], BaseModel], name: str
) -> None:
    @given(st.text(max_size=300) | st.binary(max_size=300))
    def check(content: str | bytes) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), name, content)
            with contextlib.suppress(SchemaError):
                loader(path)

    check()


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=10),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=20,
)


@pytest.mark.parametrize(("loader", "name"), LOADERS)
def test_loaders_raise_only_schema_error_on_random_documents(
    loader: Callable[[Path], BaseModel], name: str
) -> None:
    @given(
        st.dictionaries(st.sampled_from(["topology", "rules", "id", "devices", "x"]), JSON_VALUES)
    )
    def check(document: Data) -> None:
        text = json.dumps(document) if name.endswith(".json") else yaml.safe_dump(document)
        with tempfile.TemporaryDirectory() as tmp, contextlib.suppress(SchemaError):
            loader(write(Path(tmp), name, text))

    check()


# ================================================================ contract (schemas and examples)


def test_committed_schemas_equal_a_fresh_export() -> None:
    assert stale_files(SCHEMA_DIR, build_schemas()) == []


@pytest.mark.parametrize("name", sorted(SCHEMA_MODELS))
def test_schema_is_valid_draft_2020_12(name: str) -> None:
    schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    jsonschema.Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize(
    ("schema_name", "example", "model"),
    [
        ("inventory.schema.json", "inventory.json", Inventory),
        ("rules.schema.json", "rules.yaml", RulesFile),
        ("case.schema.json", "case.yaml", CaseSpec),
        ("result.schema.json", "result.json", Result),
    ],
)
def test_example_validates_against_model_and_json_schema(
    schema_name: str, example: str, model: type[BaseModel]
) -> None:
    schema = json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))
    data = read_example(example)
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    assert [error.message for error in validator.iter_errors(data)] == []
    model.model_validate(data)


def test_json_schema_rejects_both_or_neither_destination() -> None:
    validator = jsonschema.Draft202012Validator(json_schema(RulesFile))
    both = rules_data()
    both["rules"][0]["dst_devices"] = ["dc"]
    neither = rules_data()
    del neither["rules"][0]["dst"]
    assert not validator.is_valid(both)
    assert not validator.is_valid(neither)


def test_render_is_deterministic() -> None:
    text = render({"b": 1, "a": {"d": "é", "c": [2, 1]}})
    assert (
        text
        == '{\n  "a": {\n    "c": [\n      2,\n      1\n    ],\n    "d": "é"\n  },\n  "b": 1\n}\n'
    )
    assert "\r" not in text
    assert build_schemas() == build_schemas()


def test_export_writes_then_check_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--out-dir", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(SCHEMA_MODELS)
    assert b"\r\n" not in (tmp_path / "result.schema.json").read_bytes()
    assert main(["--check", "--out-dir", str(tmp_path)]) == 0
    assert "4 schemas are current" in capsys.readouterr().out


def test_export_check_fails_on_changed_or_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--out-dir", str(tmp_path)]) == 0
    changed = tmp_path / "case.schema.json"
    changed.write_text(changed.read_text(encoding="utf-8").replace("ACL", "NAT"), encoding="utf-8")
    (tmp_path / "rules.schema.json").unlink()
    (tmp_path / "result.schema.json").write_bytes(b"\xff")
    assert main(["--check", "--out-dir", str(tmp_path)]) == 1
    assert "out of date: case.schema.json, result.schema.json, rules.schema.json" in (
        capsys.readouterr().err
    )


def test_export_rejects_missing_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--check", "--out-dir", str(tmp_path / "missing")]) == 1
    assert "is not a folder" in capsys.readouterr().err


def test_export_check_on_the_repository() -> None:
    assert main(["--check", "--out-dir", str(SCHEMA_DIR)]) == 0
