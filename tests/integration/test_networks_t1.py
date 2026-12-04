"""Integration test: the local Batfish parses lab network T1 cleanly and sees the inventory's links.

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996). Run with
``nox -s integration``. The assertions compare Batfish's answers as returned; nothing is edited.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from changetwin.schema import load_inventory
from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    EXIT_OK,
    PASSED,
    fetch_parse_status,
    judge_parse_status,
    main,
    temporary_network,
    validate_snapshot_dir,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
T1_DIR = REPO_ROOT / "networks" / "T1"
NETWORK_PREFIX = "changetwin-t1"
EXPECTED_FILES = sorted(f"configs/{device}.cfg" for device in ("edge", "core", "dc", "acc", "mgmt"))

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def session() -> Iterator[Any]:
    """A pybatfish session with the T1 snapshot loaded in a per-run network.

    The network is named ``changetwin-t1-<12 hex>`` and is deleted when the module ends,
    also on failure, so runs sharing one Batfish cannot overwrite each other (issue #49).
    """
    from pybatfish.client.session import Session  # noqa: PLC0415

    bf = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(bf, NETWORK_PREFIX):
        bf.init_snapshot(str(validate_snapshot_dir(T1_DIR, REPO_ROOT)), name="t1", overwrite=True)
        yield bf


def test_every_t1_file_passed() -> None:
    rows = fetch_parse_status(validate_snapshot_dir(T1_DIR, REPO_ROOT), DEFAULT_HOST, DEFAULT_PORT)
    assert sorted(str(row["File_Name"]) for row in rows) == EXPECTED_FILES
    assert all(row["Status"] == PASSED for row in rows)
    assert judge_parse_status(rows).ok


def test_smoke_cli_exits_zero_on_t1() -> None:
    assert main([str(T1_DIR)]) == EXIT_OK


def test_t1_has_no_init_issues_or_parse_warnings(session: Any) -> None:
    assert session.q.initIssues().answer().frame().empty
    assert session.q.parseWarning().answer().frame().empty


def test_layer3_edges_equal_inventory_links(session: Any) -> None:
    frame = session.q.layer3Edges().answer().frame()
    seen = {
        (
            (row.Interface.hostname, row.Interface.interface),
            (row.Remote_Interface.hostname, row.Remote_Interface.interface),
        )
        for row in frame.itertuples()
    }
    inventory = load_inventory(T1_DIR / "inventory.json")
    expected = set()
    for link in inventory.links:
        expected.add(((link.a, link.a_if), (link.b, link.b_if)))
        expected.add(((link.b, link.b_if), (link.a, link.a_if)))
    assert seen == expected
    assert len(frame) == len(expected)
