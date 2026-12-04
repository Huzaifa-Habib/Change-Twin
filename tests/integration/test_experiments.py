"""Integration tests: re-run Batfish experiments 2 and 3 and assert what the notes record.

The notes are ``docs/batfish_notes.md``, section "Phase 1 experiments".

If Batfish ever behaves differently (a new image, a new pybatfish), these tests fail, so the notes
cannot drift silently. Needs ``docker compose up -d``; run with ``nox -s integration``. Nothing
Batfish returns is edited; the tests only compare.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tools.experiments import exp2_line_numbers as exp2
from tools.experiments import exp3_undefined_refs as exp3
from tools.experiments.common import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    T1_FLOWS,
    dispositions,
    experiment_session,
    fixture_dir,
    line_number_of,
    load_snapshot,
    records,
    run_reachability,
)

pytestmark = pytest.mark.integration

NETWORK_PREFIX = "changetwin-experiments-it"


@pytest.fixture(scope="module")
def session() -> Iterator[Any]:
    """A pybatfish session on a network of its own, deleted after the module (issue #41)."""
    with experiment_session(DEFAULT_HOST, DEFAULT_PORT, NETWORK_PREFIX) as bf:
        yield bf


@pytest.fixture(scope="module")
def crlf_dir() -> Iterator[Path]:
    """A CRLF copy of the experiment 2 fixture in a fresh temporary folder."""
    with tempfile.TemporaryDirectory(prefix="exp2-crlf-it-") as tmp:
        folder = Path(tmp) / "snapshot"
        (folder / "configs").mkdir(parents=True)
        source = fixture_dir(exp2.FIXTURE_NAME) / "configs"
        for path in source.glob("*.cfg"):
            text = path.read_text(encoding="utf-8")
            (folder / "configs" / path.name).write_bytes(exp2.to_crlf(text).encode("utf-8"))
        yield folder


# ------------------------------------------------------------------ experiment 2


@pytest.mark.parametrize("variant", ["lf", "crlf"])
def test_parse_warning_line_is_the_one_based_file_line(
    session: Any, crlf_dir: Path, variant: str
) -> None:
    folder = fixture_dir(exp2.FIXTURE_NAME) if variant == "lf" else crlf_dir
    text, rows = exp2.run_variant(session, folder, f"it-exp2-{variant}")
    checks = exp2.check_warning_lines(text, rows)
    assert checks, "expected parse warnings"
    assert all(check.matches for check in checks), checks
    offsets = exp2.probe_offsets(text, [check.line for check in checks])
    assert offsets == {
        exp2.GLOBAL_PROBE: 0,
        exp2.BLOCK_END_PROBE: None,  # silent: no warning at all
        exp2.INTERFACE_PROBE: 0,
        exp2.ACL_PROBE: 0,
        exp2.NEXT_LINE_PROBE: 1,  # reported on the next line ("no shutdown")
        exp2.LAST_PROBE: 0,
    }
    assert len(checks) == len(exp2.PROBES) - 1


def test_non_acl_line_in_acl_rejects_the_rest_of_the_acl(session: Any) -> None:
    text, rows = exp2.run_variant(
        session, fixture_dir(exp2.FOREIGN_FIXTURE_NAME), "it-exp2-foreign"
    )
    first = line_number_of(text, exp2.INTERFACE_PROBE)
    last = line_number_of(text, "remark anything else from guest is dropped by the implicit deny")
    assert sorted(int(str(row["Line"])) for row in rows) == list(range(first, last + 1))
    assert all(check.matches for check in exp2.check_warning_lines(text, rows))


# ------------------------------------------------------------------ experiment 3


@pytest.fixture(scope="module")
def undefined_acl(session: Any) -> str:
    """The experiment 3 snapshot, loaded once."""
    return load_snapshot(session, fixture_dir(exp3.FIXTURE_NAME), "it-exp3-undefined-acl")


def test_undefined_references_columns_and_row(session: Any, undefined_acl: str) -> None:
    frame = session.q.undefinedReferences().answer(snapshot=undefined_acl).frame()
    assert list(frame.columns) == ["File_Name", "Struct_Type", "Ref_Name", "Context", "Lines"]
    refs = exp3.parse_undefined_references(records(frame))
    assert [(r.file, r.struct_type, r.ref_name, r.context, r.lines) for r in refs] == [
        (
            "configs/core.cfg",
            "ipv4 acl",
            "PAYROLL_GUARD",
            "interface outgoing ip access-list",
            (19,),
        )
    ]
    core = (fixture_dir(exp3.FIXTURE_NAME) / "configs" / "core.cfg").read_text(encoding="utf-8")
    assert line_number_of(core, "ip access-group PAYROLL_GUARD out") == refs[0].lines[0]


def test_undefined_acl_is_invisible_to_parse_checks(session: Any, undefined_acl: str) -> None:
    q = session.q
    statuses = {
        row["Status"] for row in records(q.fileParseStatus().answer(snapshot=undefined_acl).frame())
    }
    assert statuses == {"PASSED"}
    assert q.parseWarning().answer(snapshot=undefined_acl).frame().empty
    assert q.initIssues().answer(snapshot=undefined_acl).frame().empty


def test_traffic_through_undefined_acl_is_not_filtered(session: Any, undefined_acl: str) -> None:
    r4 = next(flow for flow in T1_FLOWS if flow.rule == "R4")
    success = run_reachability(session, undefined_acl, r4, "SUCCESS")
    assert dispositions(success) == ("DELIVERED_TO_SUBNET",)
    assert [trace.nodes for result in success for trace in result.traces] == [("acc", "core", "dc")]
    assert run_reachability(session, undefined_acl, r4, "FAILURE") == []
