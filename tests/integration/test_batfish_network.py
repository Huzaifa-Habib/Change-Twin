"""Integration test: two runs that share one Batfish service do not interfere (issue #41).

Two threads, each with its own pybatfish session, upload different snapshots under the same
snapshot name at the same moment (a barrier releases them together) and ask ``fileParseStatus``.
Each must see only its own files, the two network names must differ, and both networks must be gone
afterwards. With the old fixed network name the uploads overwrote each other (``400 Bad Request``
``NoSuchFileException ... .tmp`` and ``Status is UNINITIALIZED``, seen on 2 Dec 2026).

Needs ``docker compose up -d``; run with ``nox -s integration``.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    fetch_parse_status,
    temporary_network,
    validate_snapshot_dir,
)

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOTS = (
    (FIXTURES / "smoke", ["configs/r1.cfg"]),
    (
        FIXTURES / "experiments" / "no_core",
        sorted(f"configs/{d}.cfg" for d in ("acc", "dc", "edge", "mgmt")),
    ),
)
PREFIX = "changetwin-it-concurrent"
ROUNDS = 3
TIMEOUT_S = 120


@dataclass(frozen=True)
class RunResult:
    """What one thread saw."""

    network: str
    files: list[str]


def _one_run(snapshot: Path, barrier: threading.Barrier) -> RunResult:
    """Upload ``snapshot`` as ``snap`` in a fresh network once the barrier opens; list its files."""
    from pybatfish.client.session import Session  # noqa: PLC0415

    session: Any = Session(host=DEFAULT_HOST, port=DEFAULT_PORT)
    with temporary_network(session, PREFIX) as network:
        barrier.wait(timeout=TIMEOUT_S)
        session.init_snapshot(
            str(validate_snapshot_dir(snapshot, REPO_ROOT)), name="snap", overwrite=True
        )
        frame = session.q.fileParseStatus().answer(snapshot="snap").frame()
        files = sorted(str(name) for name in frame["File_Name"])
    return RunResult(network, files)


@pytest.mark.parametrize("round_no", range(ROUNDS))
def test_concurrent_snapshots_do_not_interfere(round_no: int) -> None:
    from pybatfish.client.session import Session  # noqa: PLC0415

    barrier = threading.Barrier(len(SNAPSHOTS))
    with ThreadPoolExecutor(max_workers=len(SNAPSHOTS)) as pool:
        futures = [pool.submit(_one_run, path, barrier) for path, _ in SNAPSHOTS]
        results = [future.result(timeout=TIMEOUT_S) for future in futures]

    for result, (_, expected) in zip(results, SNAPSHOTS, strict=True):
        assert result.files == expected, round_no
    assert len({result.network for result in results}) == len(SNAPSHOTS)
    remaining = set(Session(host=DEFAULT_HOST, port=DEFAULT_PORT).list_networks())
    assert remaining.isdisjoint(result.network for result in results)


def test_concurrent_smoke_runs_both_pass() -> None:
    """Two full smoke runs at once (the shape of the 2 Dec failure) both return their table."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                fetch_parse_status,
                validate_snapshot_dir(path, REPO_ROOT),
                DEFAULT_HOST,
                DEFAULT_PORT,
            )
            for path, _ in SNAPSHOTS
        ]
        tables = [future.result(timeout=TIMEOUT_S) for future in futures]
    for rows, (_, expected) in zip(tables, SNAPSHOTS, strict=True):
        assert sorted(str(row["File_Name"]) for row in rows) == expected
        assert all(row["Status"] == "PASSED" for row in rows)
