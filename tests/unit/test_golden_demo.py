"""Functional and regression tests: the committed demo golden files hold the confirmed verdicts.

The expected letters below were confirmed by Huzaifa (lead) for the team on 5 Dec 2026, before any
run (PHASE-2 "Decisions" item 3; ``cases/demo/LOG.md``). A golden file that disagrees fails here as
well as in ``nox -s regression``. These expectations are never adjusted to fit a result.
"""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
DEMO = ROOT / "tests" / "golden" / "demo"
CASES = ROOT / "cases" / "demo"
LETTERS = {"PASS": "P", "FAIL": "F", "UNKNOWN": "U"}

EXPECTED: dict[str, dict[str, str]] = {
    "case1": {"batfish_only": "PPFFPF", "any_warning": "PPFFPF", "changetwin": "UPUUUU"},
    "case2": {"batfish_only": "PPFFPF", "any_warning": "PPFFPF", "changetwin": "UPUUPU"},
    "case3": {"batfish_only": "PPPPPP", "any_warning": "UUUUUU", "changetwin": "UUPPPP"},
    "case4": {"batfish_only": "PPPPPP", "any_warning": "UUUUUU", "changetwin": "UUPPPP"},
    "case5": {"batfish_only": "PPPPPP", "any_warning": "UUUUUU", "changetwin": "PPPPUP"},
}
"""R1 to R6 letters per case and workflow (P = PASS, F = FAIL, U = UNKNOWN)."""

R1_EXPECTED: dict[str, dict[str, str]] = {
    "case1": {"batfish_only": "PASS", "any_warning": "PASS", "changetwin": "UNKNOWN"},
    "case2": {"batfish_only": "PASS", "any_warning": "PASS", "changetwin": "UNKNOWN"},
    "case3": {"batfish_only": "PASS", "any_warning": "UNKNOWN", "changetwin": "UNKNOWN"},
    "case4": {"batfish_only": "PASS", "any_warning": "UNKNOWN", "changetwin": "UNKNOWN"},
    "case5": {"batfish_only": "PASS", "any_warning": "UNKNOWN", "changetwin": "PASS"},
}
"""The R1 table of PHASE-2 task 14, word for word."""


def load(case: str, workflow: str) -> dict[str, object]:
    data: dict[str, object] = json.loads(
        (DEMO / case / f"{workflow}.json").read_text(encoding="utf-8")
    )
    return data


def letters(data: dict[str, object]) -> str:
    rules = data["rules"]
    assert isinstance(rules, list)
    return "".join(LETTERS[entry["verdict"]] for entry in rules)


@pytest.mark.parametrize("case", sorted(EXPECTED))
@pytest.mark.parametrize("workflow", ["batfish_only", "any_warning", "changetwin"])
def test_golden_verdicts_are_the_confirmed_ones(case: str, workflow: str) -> None:
    assert letters(load(case, workflow)) == EXPECTED[case][workflow]


def test_full_table_agrees_with_the_phase_2_r1_table() -> None:
    for case, row in EXPECTED.items():
        for workflow, value in row.items():
            assert {"P": "PASS", "F": "FAIL", "U": "UNKNOWN"}[value[0]] == R1_EXPECTED[case][
                workflow
            ]


@pytest.mark.parametrize("case", sorted(EXPECTED))
def test_rollback_is_unknown_and_only_in_changetwin(case: str) -> None:
    rollback = load(case, "changetwin")["rollback"]
    assert isinstance(rollback, dict)
    assert rollback["status"] == "unknown"
    for baseline in ("batfish_only", "any_warning"):
        assert load(case, baseline).get("rollback") is None


@pytest.mark.parametrize("case", sorted(EXPECTED))
def test_case_ids_match_the_case_specs(case: str) -> None:
    spec = (CASES / case / "case.yaml").read_text(encoding="utf-8")
    for workflow in ("batfish_only", "any_warning", "changetwin"):
        assert f"id: {load(case, workflow)['case_id']}" in spec


def test_cases_1_and_2_list_core_as_missing() -> None:
    for case in ("case1", "case2"):
        text = json.dumps(load(case, "changetwin"))
        assert '"core"' in text


def test_no_volatile_or_machine_specific_text() -> None:
    for path in sorted(DEMO.rglob("*.json")):
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        assert "created_at" not in data
        assert "git_commit" not in data
        for fragment in ("changetwin-fix-", "\\\\", "Users", "worktrees"):
            assert fragment not in text, f"{path.name}: {fragment}"
