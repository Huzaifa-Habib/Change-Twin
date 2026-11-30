"""Integration test: the local Batfish parses the smoke fixture and every file is PASSED.

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996). Run with
``nox -s integration``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    EXIT_OK,
    PASSED,
    fetch_parse_status,
    judge_parse_status,
    main,
    validate_snapshot_dir,
)

FIXTURE = Path(__file__).parent / "fixtures" / "smoke"
REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


def test_fixture_parses_and_every_file_passed() -> None:
    snapshot = validate_snapshot_dir(FIXTURE, REPO_ROOT)
    rows = fetch_parse_status(snapshot, DEFAULT_HOST, DEFAULT_PORT)
    assert [row["File_Name"] for row in rows] == ["configs/r1.cfg"]
    assert all(row["Status"] == PASSED for row in rows)
    assert judge_parse_status(rows).ok


def test_cli_exits_zero_on_fixture() -> None:
    assert main([str(FIXTURE)]) == EXIT_OK
