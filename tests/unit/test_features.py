"""Tests for ``changetwin/features.py``: the eight ranking features of ``ml/features.md``.

Every result here is hand-made from the example rules in ``docs/schemas/examples/rules.yaml``.
No test reads a dataset case, and no test creates, suggests or uses a severity label: features
describe a FAIL, they never classify it (CLAUDE.md, "Human-only work").
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import features
from changetwin.errors import ChangeTwinError, FeatureRowError, SchemaError
from changetwin.features import (
    FEATURE_NAMES,
    RULE_COUNT,
    FeatureVector,
    anomalies,
    build_all_features,
    build_dataset_features,
    build_features,
    change_acl,
    coverage_ratio,
    failing_rules,
    unknown_rules,
)
from changetwin.schema import (
    RULE_IDS,
    CaseSpec,
    ChangeType,
    ResultBody,
    RuleId,
    RulesFile,
    Verdict,
    Workflow,
    load_result,
    load_rules,
)

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "docs" / "schemas" / "examples"
RULES: RulesFile = load_rules(EXAMPLES / "rules.yaml")

DIGEST = "sha256:" + "0" * 64
FAIL, PASS, UNKNOWN = Verdict.FAIL, Verdict.PASS, Verdict.UNKNOWN

# (expect, verdict) -> (old_ok, new_ok) that make the verdict agree with PROJECT_SPEC section 6.
FACTS: dict[tuple[str, Verdict], tuple[bool, bool]] = {
    ("DENY", FAIL): (False, True),
    ("DENY", PASS): (False, False),
    ("ALLOW", FAIL): (True, False),
    ("ALLOW", PASS): (True, True),
}


# A minimal root cause that the Phase 2 format requires on every changetwin FAIL (ADR 0012). It is
# hand-made and says no line was found, so it proposes no fix. It is not a feature: the vector never
# reads it.
ROOT_CAUSE: Final[dict[str, Any]] = {
    "flow": {
        "src_ip": "10.1.10.10",
        "dst_ip": "10.1.200.10",
        "protocol": "TCP",
        "dst_port": 443,
        "start_location": "@enter(edge[GigabitEthernet0/1])",
    },
    "old_path": [
        {
            "device": "edge",
            "in_interface": "GigabitEthernet0/1",
            "out_interface": None,
            "action": "DENIED",
            "filter": "GUEST_IN",
        }
    ],
    "new_path": [
        {
            "device": "edge",
            "in_interface": "GigabitEthernet0/1",
            "out_interface": "GigabitEthernet0/0",
            "action": "FORWARDED",
            "filter": "GUEST_IN",
        }
    ],
    "old_disposition": "DENIED_IN",
    "new_disposition": "DELIVERED_TO_SUBNET",
    "responsible": None,
    "not_found_reason": "hand-made root cause for a unit test",
    "fix": None,
}


# ---------------------------------------------------------------- hand-made results


def entry(
    rule_id: RuleId,
    verdict: Verdict,
    workflow: Workflow = Workflow.CHANGETWIN,
    facts: tuple[int, int, int] = (0, 0, 0),
) -> dict[str, Any]:
    """One rule entry whose copies match the example rules and whose facts match its verdict.

    ``facts`` is ``(diff_flows, diff_zones, trace_hops)``.
    """
    flows, zones, hops = facts
    rule = RULES.by_id(rule_id)
    if verdict == UNKNOWN:
        old_ok, new_ok = False, False
        checks = {"C1": "fail", "C2": "skipped", "C3": "skipped"}
    else:
        old_ok, new_ok = FACTS[(rule.expect.value, verdict)]
        status = "pass" if workflow == Workflow.CHANGETWIN else "skipped"
        checks = {"C1": status, "C2": status, "C3": status}
    root_cause = ROOT_CAUSE if workflow == Workflow.CHANGETWIN and verdict == FAIL else None
    return {
        "rule": rule_id.value,
        "name": rule.name,
        "expect": rule.expect.value,
        "rule_priority": rule.priority,
        "protected": rule.protected,
        "verdict": verdict.value,
        "reason": f"hand-made {verdict.value} for a unit test",
        "checks": checks,
        "missing_devices": [],
        "missing_links": [],
        "related_warnings": [],
        "unrelated_warnings": [],
        "batfish": {
            "old_ok": old_ok,
            "new_ok": new_ok,
            "dispositions": [],
            "diff_flows": flows,
            "diff_zones": zones,
            "trace_hops": hops,
        },
        "priority": None,
        "root_cause": root_cause,
    }


def make_result(
    verdicts: dict[RuleId, Verdict] | None = None,
    facts: dict[RuleId, tuple[int, int, int]] | None = None,
    change_type: str = "ACL",
    workflow: Workflow = Workflow.CHANGETWIN,
    case_id: str = "T1-ACL-01",
) -> ResultBody:
    """A validated result; rules not named in ``verdicts`` PASS, facts are (flows, zones, hops)."""
    verdicts = verdicts or {}
    facts = facts or {}
    rules = [
        entry(rule, verdicts.get(rule, PASS), workflow, facts.get(rule, (0, 0, 0)))
        for rule in RULE_IDS
    ]
    return ResultBody.model_validate(
        {
            "case_id": case_id,
            "workflow": workflow.value,
            "change_type": change_type,
            "tool_versions": {"batfish_image": DIGEST, "pybatfish": "2026.9.17.3748"},
            "rules": rules,
        }
    )


def make_case(change_type: str = "ACL", case_id: str = "T1-ACL-01") -> CaseSpec:
    """A hand-made violation case spec (never a dataset file; its verdict is not confirmed)."""
    category = "acl_violation" if change_type == "ACL" else "route_violation"
    return CaseSpec.model_validate(
        {
            "id": case_id,
            "topology": "T1",
            "category": category,
            "change_type": change_type,
            "target_rule": "R1",
            "expected": "FAIL",
            "description": "hand-made case for a unit test",
            "expected_confirmed_by": None,
        }
    )


def with_batfish(result: ResultBody, rule: RuleId, **update: object) -> ResultBody:
    """Copy a result with changed Batfish facts for one rule, skipping validation on purpose."""
    rules = []
    for item in result.rules:
        if item.rule == rule:
            batfish = item.batfish.model_copy(update=update)
            item = item.model_copy(update={"batfish": batfish})  # noqa: PLW2901
        rules.append(item)
    return result.model_copy(update={"rules": tuple(rules)})


def with_entry(result: ResultBody, rule: RuleId, **update: object) -> ResultBody:
    """Copy a result with a changed field on one rule entry, skipping validation on purpose."""
    rules = tuple(
        item.model_copy(update=update) if item.rule == rule else item for item in result.rules
    )
    return result.model_copy(update={"rules": rules})


# ---------------------------------------------------------------- names and order


def test_feature_names_are_the_spec_eight_in_order() -> None:
    assert FEATURE_NAMES == (
        "rule_priority",
        "protected_hit",
        "affected_flows",
        "affected_subnets",
        "change_acl",
        "trace_length",
        "coverage_ratio",
        "unknown_rules",
    )
    assert RULE_COUNT == len(RULE_IDS) == 6  # noqa: PLR2004


def test_training_columns_are_the_same_tuple() -> None:
    from ml.rows import FEATURE_NAMES as ROW_NAMES  # noqa: PLC0415

    assert ROW_NAMES is FEATURE_NAMES


def test_vector_fields_cover_exactly_the_feature_names() -> None:
    fields = set(FeatureVector.__dataclass_fields__) - {"case_id", "rule"}
    assert fields == set(FEATURE_NAMES)


# ---------------------------------------------------------------- each feature on hand-made results


def test_rule_priority_and_protected_hit_come_from_the_failing_entry() -> None:
    # R2 is priority 1, not protected; R1 is priority 3, protected (example rules.yaml).
    result = make_result({RuleId.R1: FAIL, RuleId.R2: FAIL})
    r1, r2 = build_features(result, RuleId.R1), build_features(result, RuleId.R2)
    assert (r1.rule_priority, r1.protected_hit) == (3, 1)
    assert (r2.rule_priority, r2.protected_hit) == (1, 0)


def test_affected_flows_subnets_and_trace_length_come_from_batfish_facts() -> None:
    result = make_result({RuleId.R1: FAIL}, {RuleId.R1: (12, 3, 4), RuleId.R2: (99, 9, 9)})
    vector = build_features(result, RuleId.R1)
    assert (vector.affected_flows, vector.affected_subnets, vector.trace_length) == (12, 3, 4)


@pytest.mark.parametrize(
    ("change_type", "expected"),
    [("ACL", 1), ("ROUTE", 0), ("MIXED", 1), (ChangeType.ACL, 1), (ChangeType.ROUTE, 0)],
)
def test_change_acl_mapping(change_type: str, expected: int) -> None:
    assert change_acl(change_type) == expected


@pytest.mark.parametrize("bad", ["acl", "", "NAT", "ACL ", None, 1])
def test_change_acl_refuses_other_values(bad: Any) -> None:
    with pytest.raises(FeatureRowError, match="no default"):
        change_acl(bad)


@pytest.mark.parametrize(("change_type", "expected"), [("ACL", 1), ("ROUTE", 0), ("MIXED", 1)])
def test_change_acl_in_a_built_vector(change_type: str, expected: int) -> None:
    result = make_result({RuleId.R1: FAIL}, change_type=change_type)
    assert build_features(result, RuleId.R1).change_acl == expected


def test_coverage_ratio_and_unknown_rules() -> None:
    result = make_result({RuleId.R1: FAIL, RuleId.R3: UNKNOWN, RuleId.R6: UNKNOWN})
    assert unknown_rules(result) == 2  # noqa: PLR2004
    assert coverage_ratio(result) == pytest.approx(4 / 6)
    vector = build_features(result, RuleId.R1)
    assert vector.unknown_rules == 2  # noqa: PLR2004
    assert vector.coverage_ratio == pytest.approx(4 / 6)


def test_coverage_ratio_is_one_with_no_unknown_rule() -> None:
    vector = build_features(make_result({RuleId.R1: FAIL}), RuleId.R1)
    assert (vector.coverage_ratio, vector.unknown_rules) == (1.0, 0)


def test_most_unknown_rules_a_ranked_fail_can_have() -> None:
    verdicts = {rule: UNKNOWN for rule in RULE_IDS} | {RuleId.R4: FAIL}
    vector = build_features(make_result(verdicts), RuleId.R4)
    assert vector.unknown_rules == 5  # noqa: PLR2004
    assert vector.coverage_ratio == pytest.approx(1 / 6)


def test_values_and_as_dict_follow_feature_order() -> None:
    result = make_result({RuleId.R1: FAIL, RuleId.R5: UNKNOWN}, {RuleId.R1: (7, 2, 3)})
    vector = build_features(result, "R1")
    assert vector.values() == (3.0, 1.0, 7.0, 2.0, 1.0, 3.0, 5 / 6, 1.0)
    assert list(vector.as_dict()) == list(FEATURE_NAMES)
    assert all(isinstance(value, float) for value in vector.values())
    assert (vector.case_id, vector.rule) == ("T1-ACL-01", RuleId.R1)


# ---------------------------------------------------------------- what gets a vector


def test_failing_rules_lists_only_changetwin_fails() -> None:
    result = make_result({RuleId.R2: FAIL, RuleId.R5: FAIL, RuleId.R3: UNKNOWN})
    assert failing_rules(result) == (RuleId.R2, RuleId.R5)
    assert [v.rule for v in build_all_features(result)] == [RuleId.R2, RuleId.R5]


@pytest.mark.parametrize("workflow", [Workflow.BATFISH_ONLY, Workflow.ANY_WARNING])
def test_other_workflows_are_never_ranked(workflow: Workflow) -> None:
    result = make_result({RuleId.R1: FAIL}, workflow=workflow)
    assert failing_rules(result) == ()
    assert build_all_features(result) == ()
    with pytest.raises(FeatureRowError, match="only changetwin results are ranked"):
        build_features(result, RuleId.R1)


@pytest.mark.parametrize("verdict", [PASS, UNKNOWN])
def test_pass_and_unknown_get_no_vector(verdict: Verdict) -> None:
    result = make_result({RuleId.R1: verdict, RuleId.R2: FAIL})
    with pytest.raises(FeatureRowError, match="only a confirmed FAIL gets features"):
        build_features(result, RuleId.R1)


def test_unknown_rule_id_is_refused() -> None:
    with pytest.raises(FeatureRowError, match="no rule entry"):
        build_features(make_result({RuleId.R1: FAIL}), "R7")


def test_example_result_has_nothing_to_rank() -> None:
    # The docstring example: the schema example is an UNKNOWN case.
    result = load_result(EXAMPLES / "result.json")
    assert failing_rules(result) == ()
    assert build_all_features(result) == ()


# ---------------------------------------------------------------- missing values are never imputed


@pytest.mark.parametrize("field", ["diff_flows", "diff_zones", "trace_hops"])
@pytest.mark.parametrize("bad", [None, -1, True, 2.5, "3"])
def test_missing_or_bad_batfish_fact_stops(field: str, bad: object) -> None:
    result = with_batfish(make_result({RuleId.R1: FAIL}), RuleId.R1, **{field: bad})
    with pytest.raises(FeatureRowError, match="T1-ACL-01 R1"):
        build_features(result, RuleId.R1)


@pytest.mark.parametrize("bad", [None, 0, 4, True, "3"])
def test_missing_or_bad_rule_priority_stops(bad: object) -> None:
    result = with_entry(make_result({RuleId.R1: FAIL}), RuleId.R1, rule_priority=bad)
    with pytest.raises(FeatureRowError, match="rule_priority"):
        build_features(result, RuleId.R1)


@pytest.mark.parametrize("bad", [None, 1, "true"])
def test_missing_or_bad_protected_stops(bad: object) -> None:
    result = with_entry(make_result({RuleId.R1: FAIL}), RuleId.R1, protected=bad)
    with pytest.raises(FeatureRowError, match="protected"):
        build_features(result, RuleId.R1)


def test_missing_change_type_stops() -> None:
    result = make_result({RuleId.R1: FAIL}).model_copy(update={"change_type": None})
    with pytest.raises(FeatureRowError, match="change_type"):
        build_features(result, RuleId.R1)


@pytest.mark.parametrize("keep", [5, 0])
def test_result_without_six_rules_stops(keep: int) -> None:
    result = make_result({RuleId.R1: FAIL})
    short = result.model_copy(update={"rules": result.rules[:keep]})
    with pytest.raises(FeatureRowError, match="exactly the six rules"):
        unknown_rules(short)
    with pytest.raises(FeatureRowError, match="exactly the six rules"):
        coverage_ratio(short)


def test_feature_errors_are_changetwin_errors() -> None:
    assert issubclass(FeatureRowError, ChangeTwinError)


# ---------------------------------------------------------------- the vector checks itself


def good_vector(**update: Any) -> FeatureVector:
    values: dict[str, Any] = {
        "case_id": "T1-ACL-01",
        "rule": RuleId.R1,
        "rule_priority": 2,
        "protected_hit": 0,
        "affected_flows": 5,
        "affected_subnets": 1,
        "change_acl": 1,
        "trace_length": 3,
        "coverage_ratio": 1.0,
        "unknown_rules": 0,
    }
    return FeatureVector(**(values | update))


@pytest.mark.parametrize(
    "update",
    [
        {"rule_priority": 0},
        {"rule_priority": 4},
        {"protected_hit": 2},
        {"protected_hit": True},
        {"affected_flows": -1},
        {"affected_subnets": 1.5},
        {"change_acl": -1},
        {"trace_length": None},
        {"unknown_rules": 6, "coverage_ratio": 0.0},
        {"coverage_ratio": 0.5},
        {"coverage_ratio": 1},
        {"coverage_ratio": float("nan")},
        {"coverage_ratio": float("inf")},
    ],
)
def test_vector_refuses_out_of_range_values(update: dict[str, Any]) -> None:
    with pytest.raises(FeatureRowError):
        good_vector(**update)


def test_vector_is_frozen() -> None:
    vector = good_vector()
    with pytest.raises(AttributeError):
        vector.affected_flows = 9  # type: ignore[misc]


# ---------------------------------------------------------------- anomalies for the error analysis


def test_anomalies_lists_zero_flows_and_zero_trace() -> None:
    vector = build_features(make_result({RuleId.R1: FAIL}), RuleId.R1)
    assert anomalies(vector) == (
        "T1-ACL-01 R1: affected_flows is 0 on a FAIL",
        "T1-ACL-01 R1: trace_length is 0 on a FAIL",
    )


def test_anomalies_empty_for_ordinary_values() -> None:
    result = make_result({RuleId.R1: FAIL}, {RuleId.R1: (4, 1, 3)})
    assert anomalies(build_features(result, RuleId.R1)) == ()


# ---------------------------------------------------------------- dataset results: checked first


def test_dataset_features_after_both_checks() -> None:
    result = make_result({RuleId.R1: FAIL}, {RuleId.R1: (6, 2, 3)})
    vector = build_dataset_features(result, make_case(), RULES, RuleId.R1)
    assert vector == build_features(result, RuleId.R1)


def test_dataset_features_refuse_a_drifted_rule_copy() -> None:
    result = make_result({RuleId.R1: FAIL})
    rules = RULES.model_copy(
        update={
            "rules": tuple(
                rule.model_copy(update={"priority": 1}) if rule.id == RuleId.R1 else rule
                for rule in RULES.rules
            )
        }
    )
    with pytest.raises(SchemaError, match="rule_priority"):
        build_dataset_features(result, make_case(), rules, RuleId.R1)


def test_dataset_features_refuse_a_wrong_case() -> None:
    result = make_result({RuleId.R1: FAIL}, change_type="ACL")
    with pytest.raises(SchemaError, match="change_type"):
        build_dataset_features(result, make_case("ROUTE", "T1-RTE-01"), RULES, RuleId.R1)


def test_case_fields_never_change_the_vector() -> None:
    # Category, expected verdict, target rule, description and confirmation are not features.
    result = make_result({RuleId.R1: FAIL, RuleId.R4: FAIL}, {RuleId.R4: (3, 1, 2)})
    case = make_case()
    other = case.model_copy(
        update={
            "target_rule": RuleId.R4,
            "description": "another text",
            "expected_confirmed_by": "Owais",
        }
    )
    for rule in (RuleId.R1, RuleId.R4):
        assert build_dataset_features(result, case, RULES, rule) == build_dataset_features(
            result, other, RULES, rule
        )


# ---------------------------------------------------------------- properties (Hypothesis)

verdict_maps = st.fixed_dictionaries(
    {rule: st.sampled_from([PASS, FAIL, UNKNOWN]) for rule in RULE_IDS}
).filter(lambda verdicts: FAIL in verdicts.values())
fact_maps = st.fixed_dictionaries(
    {
        rule: st.tuples(
            st.integers(0, 10_000_000), st.integers(0, 10_000_000), st.integers(0, 10_000_000)
        )
        for rule in RULE_IDS
    }
)
change_types = st.sampled_from(["ACL", "ROUTE", "MIXED"])


@given(verdict_maps, fact_maps, change_types)
def test_property_value_ranges(
    verdicts: dict[RuleId, Verdict], facts: dict[RuleId, tuple[int, int, int]], change_type: str
) -> None:
    result = make_result(verdicts, facts, change_type)
    vectors = build_all_features(result)
    fails = [rule for rule in RULE_IDS if verdicts[rule] == FAIL]
    unknown = sum(verdict == UNKNOWN for verdict in verdicts.values())
    assert [vector.rule for vector in vectors] == fails
    for vector in vectors:
        rule = RULES.by_id(vector.rule)
        values = vector.as_dict()
        assert len(vector.values()) == len(FEATURE_NAMES)
        assert values["rule_priority"] in {1.0, 2.0, 3.0}
        assert values["rule_priority"] == rule.priority
        assert values["protected_hit"] == float(rule.protected)
        assert (vector.affected_flows, vector.affected_subnets, vector.trace_length) == facts[
            vector.rule
        ]
        assert values["change_acl"] == (0.0 if change_type == "ROUTE" else 1.0)
        assert 0 <= vector.unknown_rules == unknown <= RULE_COUNT - 1
        assert 1 / 6 <= vector.coverage_ratio <= 1.0
        assert vector.coverage_ratio == pytest.approx((RULE_COUNT - unknown) / RULE_COUNT)


@given(verdict_maps, fact_maps, change_types)
def test_property_deterministic(
    verdicts: dict[RuleId, Verdict], facts: dict[RuleId, tuple[int, int, int]], change_type: str
) -> None:
    first = build_all_features(make_result(verdicts, facts, change_type))
    second = build_all_features(make_result(verdicts, facts, change_type))
    assert first == second
    assert [v.values() for v in first] == [v.values() for v in second]


@given(verdict_maps, fact_maps)
def test_property_round_trip_through_json(
    verdicts: dict[RuleId, Verdict], facts: dict[RuleId, tuple[int, int, int]]
) -> None:
    # A result written to result.json and read back gives the same vectors.
    result = make_result(verdicts, facts)
    again = ResultBody.model_validate_json(result.model_dump_json())
    assert build_all_features(again) == build_all_features(result)


# ---------------------------------------------------------------- architecture

FEATURES_FILE = ROOT / "changetwin" / "features.py"
FEATURES_ALLOWED: frozenset[str] = frozenset({"changetwin.schema", "changetwin.errors"})
FEATURES_FORBIDDEN_TOPS: frozenset[str] = frozenset(
    {"ml", "api", "web", "tools", "pybatfish", "sklearn", "joblib", "numpy"}
)


def import_findings(source: str) -> list[str]:
    """Return every import of ``source`` that ``changetwin/features.py`` must not make."""
    findings = []
    for node in ast.walk(ast.parse(source)):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""] if node.level == 0 else ["<relative import>"]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name | ast.Attribute)
            and ast.unparse(node.func) in {"__import__", "importlib.import_module", "import_module"}
        ):
            modules = ["<dynamic import>"]
        for module in modules:
            top = module.split(".")[0]
            if module == "__future__" or (
                top in sys.stdlib_module_names and module not in {"importlib"}
            ):
                continue
            if module in FEATURES_ALLOWED and top not in FEATURES_FORBIDDEN_TOPS:
                continue
            findings.append(f"line {node.lineno}: {module}")
    return findings


def test_features_imports_only_schema_errors_and_stdlib() -> None:
    assert import_findings(FEATURES_FILE.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "snippet",
    [
        "from ml.rows import FEATURE_NAMES",
        "import ml",
        "import api",
        "from web import x",
        "from pybatfish.client.session import Session",
        "import sklearn",
        "import joblib",
        "import numpy as np",
        "from changetwin.golden import load_golden_dir",
        "from . import schema",
        "__import__('ml')",
        "importlib.import_module('ml.train')",
    ],
)
def test_import_checker_catches(snippet: str) -> None:
    assert import_findings(snippet)


@pytest.mark.parametrize(
    "snippet",
    [
        "from changetwin.schema import Verdict",
        "from changetwin.errors import FeatureRowError",
        "import math\nfrom dataclasses import dataclass",
        "from __future__ import annotations",
    ],
)
def test_import_checker_allows(snippet: str) -> None:
    assert not import_findings(snippet)


def test_features_module_has_no_mutable_globals() -> None:
    mutable = (list, dict, set, bytearray)
    for name in dir(features):
        if name.startswith("__"):
            continue
        assert not isinstance(getattr(features, name), mutable), name
