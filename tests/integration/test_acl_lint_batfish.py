"""Integration test: the ACL lint's shadow findings against Batfish ``filterLineReachability``.

Uses the experiment 10 fixtures (``docs/batfish_notes.md``): T1 as the old snapshot, and
``shadowed_line`` and ``shadowing_line`` as new ones. Batfish's rows are read from the raw answer
and never edited; the test only compares them with what the lint found. Needs
``docker compose up -d``; run with ``nox -s integration``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from changetwin.acl_lint import (
    LintReport,
    UnreachableLine,
    confirm_with_batfish,
    lint_change,
    parse_unreachable_rows,
)
from changetwin.ios_blocks import read_snapshot
from changetwin.schema import LintCode
from tools.experiments.common import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    REPO_ROOT,
    experiment_session,
    fixture_dir,
    load_snapshot,
)

pytestmark = pytest.mark.integration

NETWORK_PREFIX = "changetwin-it-acl-lint"
T1 = REPO_ROOT / "networks" / "T1"


@pytest.fixture(scope="module")
def session() -> Iterator[Any]:
    """A pybatfish session on a network of its own, deleted after the module."""
    with experiment_session(DEFAULT_HOST, DEFAULT_PORT, NETWORK_PREFIX) as bf:
        yield bf


def unreachable(session: Any, folder: Path, name: str) -> tuple[UnreachableLine, ...]:
    """Ask ``filterLineReachability`` on edge and parse the raw rows with the lint's reader."""
    load_snapshot(session, folder, name)
    answer = session.q.filterLineReachability(nodes="edge").answer(snapshot=name)
    raw: dict[str, Any] = json.loads(json.dumps(answer))
    return parse_unreachable_rows(raw["answerElements"][0]["rows"])


def added_texts(report: LintReport, code: LintCode) -> set[str]:
    """Return the texts of the findings with one code."""
    return {f.text for f in report.findings if f.code is code}


def test_t1_has_no_unreachable_line(session: Any) -> None:
    assert unreachable(session, T1, "it-acl-lint-t1") == ()


@pytest.mark.parametrize(
    ("fixture", "code", "line"),
    [
        ("shadowed_line", LintCode.SHADOWED_LINE, 38),
        ("shadowing_line", LintCode.SHADOWING_LINE, 37),
    ],
)
def test_shadow_findings_equal_filter_line_reachability(
    session: Any, fixture: str, code: LintCode, line: int
) -> None:
    folder = fixture_dir(fixture)
    rows = unreachable(session, folder, f"it-acl-lint-{fixture}")
    report = lint_change(read_snapshot(T1), read_snapshot(folder))
    confirmed = confirm_with_batfish(report, rows, ["edge"])
    shadow = [f for f in confirmed.findings if f.code is code]
    assert [(f.line, f.batfish_confirmed) for f in shadow] == [(line, True)]
    # Both directions on this fixture: the lines Batfish names equal the lint's findings.
    if code is LintCode.SHADOWED_LINE:
        batfish_texts = {r.line for r in rows}
    else:
        batfish_texts = {text for r in rows for text in r.blocking}
        # The lint's count of hidden later lines equals Batfish's number of unreachable rows.
        assert f"{len(rows)} later line(s)" in shadow[0].message
    assert batfish_texts == added_texts(report, code)
    assert all(source == ("edge", "GUEST_IN") for r in rows for source in r.sources)
