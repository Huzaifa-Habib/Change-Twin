"""Batfish smoke test: load one snapshot and check that every config file parses.

The tool sends a snapshot folder (a folder with a ``configs/`` subfolder) to the local Batfish
service, asks the ``fileParseStatus`` question, writes the table, and exits non-zero unless every
file has the status ``PASSED``. It never edits or filters what Batfish returns.

The module has a pure part, which needs neither Batfish nor pybatfish and is unit-tested
(:func:`validate_snapshot_dir`, :func:`judge_parse_status`, :func:`format_table`), and an I/O edge
(:func:`fetch_parse_status`, :func:`temporary_network`), which imports pybatfish only when it is
called. pybatfish is in the ``integration`` dependency group, so ``nox -s tests`` does not install
it.

Every run uses its own Batfish network, named by :func:`unique_network_name` (a fixed prefix plus
a random suffix), and deletes it when it ends, also on failure. Two runs that share one Batfish
service (two worktrees, or a developer and CI) therefore never overwrite each other's snapshot
(issue #41).

Example:
    Start Batfish with ``docker compose up -d``, then run::

        uv run --group integration python tools/batfish_smoke.py tests/integration/fixtures/smoke
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from changetwin.errors import ChangeTwinError

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "NETWORK_PREFIX",
    "NETWORK_PREFIX_PATTERN",
    "NETWORK_SUFFIX_LENGTH",
    "PASSED",
    "REQUIRED_COLUMNS",
    "NetworkNameError",
    "ParseJudgement",
    "SnapshotPathError",
    "fetch_parse_status",
    "format_table",
    "judge_parse_status",
    "main",
    "temporary_network",
    "unique_network_name",
    "validate_snapshot_dir",
]

LOGGER = logging.getLogger("changetwin.tools.batfish_smoke")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9996
"""pybatfish's default service port (``Session(port=...)``, 9996 in pybatfish 2026.9.17.3748)."""

PASSED = "PASSED"
FILE_COLUMN = "File_Name"
STATUS_COLUMN = "Status"
REQUIRED_COLUMNS = (FILE_COLUMN, STATUS_COLUMN)
NETWORK_PREFIX = "changetwin-smoke"
"""Prefix of the per-run network name; the full name is ``changetwin-smoke-<12 hex digits>``."""
NETWORK_PREFIX_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")
"""A prefix is 1 to 48 letters, digits, ``_`` or ``-`` and starts with a letter or digit."""
NETWORK_SUFFIX_LENGTH = 12
"""Hex digits of a random UUID4 appended to the prefix (48 random bits)."""
SNAPSHOT_NAME = "smoke"
REPO_ROOT = Path(__file__).resolve().parent.parent

EXIT_OK = 0
EXIT_NOT_PASSED = 1
EXIT_BAD_INPUT = 2
EXIT_SERVICE_ERROR = 3


class SnapshotPathError(ChangeTwinError):
    """The snapshot path is missing, has no ``configs/`` folder, or lies outside the base folder."""


class NetworkNameError(ChangeTwinError):
    """A network-name prefix is empty, too long, or has characters outside ``[A-Za-z0-9_-]``."""


@dataclass(frozen=True)
class ParseJudgement:
    """The verdict on one ``fileParseStatus`` table.

    Attributes:
        ok: True only when the table has at least one row and every row has status ``PASSED``.
        reasons: One plain-text reason per problem found; empty when ``ok`` is True.
    """

    ok: bool
    reasons: tuple[str, ...]


def validate_snapshot_dir(snapshot: Path, base: Path) -> Path:
    """Check that a snapshot folder exists, has ``configs/`` and resolves inside ``base``.

    Args:
        snapshot: The snapshot folder given by the user (relative paths are taken from the
            current directory).
        base: The folder the snapshot must stay inside after resolving ``..`` and links.

    Returns:
        The resolved snapshot folder.

    Raises:
        SnapshotPathError: If the folder lies outside ``base``, does not exist, is not a folder,
            or has no ``configs/`` subfolder.
    """
    base_resolved = base.resolve()
    resolved = snapshot.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise SnapshotPathError(f"snapshot path {snapshot} resolves outside {base_resolved}")
    if not resolved.is_dir():
        raise SnapshotPathError(f"snapshot folder {snapshot} does not exist or is not a folder")
    if not (resolved / "configs").is_dir():
        raise SnapshotPathError(f"snapshot folder {snapshot} has no configs/ subfolder")
    return resolved


def judge_parse_status(rows: Sequence[Mapping[str, object]]) -> ParseJudgement:
    """Judge a ``fileParseStatus`` table: ok only if it is non-empty and every file is PASSED.

    Any other status (``PARTIALLY_UNRECOGNIZED``, ``FAILED``, ``EMPTY``, ``UNKNOWN`` or a value
    not listed here) is a failure. A row without the ``File_Name`` or ``Status`` column is a
    failure too, because then the table cannot show that the file parsed.

    Args:
        rows: The table as one mapping per row (column name to value), as Batfish returned it.

    Returns:
        The judgement, with one reason per problem.
    """
    if not rows:
        return ParseJudgement(ok=False, reasons=("fileParseStatus returned no files",))
    reasons: list[str] = []
    for index, row in enumerate(rows):
        missing = [column for column in REQUIRED_COLUMNS if column not in row]
        if missing:
            reasons.append(f"row {index}: missing column(s) {', '.join(missing)}")
            continue
        status = str(row[STATUS_COLUMN])
        if status != PASSED:
            reasons.append(f"{row[FILE_COLUMN]}: status {status}, expected {PASSED}")
    return ParseJudgement(ok=not reasons, reasons=tuple(reasons))


def format_table(rows: Sequence[Mapping[str, object]]) -> str:
    """Format the table as aligned plain text, with every column Batfish returned.

    Args:
        rows: The table as one mapping per row.

    Returns:
        The table text, or ``"(no rows)"`` for an empty table.
    """
    if not rows:
        return "(no rows)"
    columns: list[str] = []
    for row in rows:
        columns.extend(column for column in row if column not in columns)
    cells = [[str(row.get(column, "")) for column in columns] for row in rows]
    widths = [
        max(len(column), *(len(line[i]) for line in cells)) for i, column in enumerate(columns)
    ]
    lines = ["  ".join(column.ljust(widths[i]) for i, column in enumerate(columns)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    lines.extend(
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(line)).rstrip() for line in cells
    )
    return "\n".join(lines)


def unique_network_name(prefix: str) -> str:
    """Return a Batfish network name that no other run will choose: ``<prefix>-<12 hex digits>``.

    The suffix is the first 12 hex digits of a random UUID4, so two runs pick the same name only
    with a probability of about 2**-48.

    Args:
        prefix: A fixed, readable part such as ``changetwin-smoke``.

    Returns:
        The network name, at most 61 characters, matching ``^[A-Za-z0-9][A-Za-z0-9_-]*$``.

    Raises:
        NetworkNameError: If the prefix does not match :data:`NETWORK_PREFIX_PATTERN`.
    """
    if not NETWORK_PREFIX_PATTERN.fullmatch(prefix):
        raise NetworkNameError(
            f"network prefix {prefix!r} must be 1-48 characters of [A-Za-z0-9_-], "
            "starting with a letter or digit"
        )
    return f"{prefix}-{uuid.uuid4().hex[:NETWORK_SUFFIX_LENGTH]}"


@contextmanager
def temporary_network(session: Any, prefix: str) -> Iterator[str]:
    """Point a pybatfish session at a new, uniquely named network and delete it afterwards.

    The network is deleted when the ``with`` block ends, whether it ends normally or with an
    exception. If the delete itself fails, the failure is logged as a warning and the block's own
    outcome (its result or its exception) is kept.

    Args:
        session: A pybatfish ``Session`` (or any object with ``set_network`` and
            ``delete_network``).
        prefix: The network-name prefix, see :func:`unique_network_name`.

    Yields:
        The network name in use.

    Raises:
        NetworkNameError: If the prefix is invalid (nothing is created then).
    """
    name = unique_network_name(prefix)
    session.set_network(name)
    LOGGER.debug("using Batfish network %s", name)
    try:
        yield name
    finally:
        _delete_network(session, name)


def _delete_network(session: Any, name: str) -> None:
    """Delete a Batfish network; log a failure as a warning so it cannot hide the run's result.

    Args:
        session: A pybatfish ``Session``.
        name: The network to delete.
    """
    from pybatfish.exception import BatfishException  # noqa: PLC0415

    try:
        session.delete_network(name)
    except (OSError, BatfishException) as exc:
        # requests' HTTPError and ConnectionError derive from OSError.
        LOGGER.warning("could not delete Batfish network %s: %s", name, exc)
    else:
        LOGGER.debug("deleted Batfish network %s", name)


def fetch_parse_status(
    snapshot_dir: Path, host: str, port: int, *, network_prefix: str = NETWORK_PREFIX
) -> list[dict[str, object]]:
    """Initialise the snapshot in Batfish and return the ``fileParseStatus`` table unchanged.

    The snapshot goes into a network of its own (:func:`temporary_network`), which is deleted
    before the function returns or raises.

    Args:
        snapshot_dir: A folder already checked by :func:`validate_snapshot_dir`.
        host: The Batfish service host.
        port: The Batfish service port.
        network_prefix: The prefix of the per-run network name.

    Returns:
        One dict per row, with the column names Batfish used.
    """
    # pybatfish lives in the optional `integration` group; import it only at the I/O edge.
    from pybatfish.client.session import Session  # noqa: PLC0415

    LOGGER.info("connecting to Batfish at %s:%d", host, port)
    session = Session(host=host, port=port)
    with temporary_network(session, network_prefix):
        session.init_snapshot(str(snapshot_dir), name=SNAPSHOT_NAME, overwrite=True)
        # pybatfish creates question attributes at run time from templates, so mypy cannot see
        # them.
        questions: Any = session.q
        frame = questions.fileParseStatus().answer().frame()
        records: list[dict[str, object]] = [
            {str(key): value for key, value in record.items()}
            for record in frame.to_dict(orient="records")
        ]
    return records


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The argument parser for :func:`main`.
    """
    parser = argparse.ArgumentParser(
        description="Load a snapshot into Batfish and check that every file PASSED parsing."
    )
    parser.add_argument("snapshot", type=Path, help="snapshot folder that contains configs/")
    parser.add_argument(
        "--base",
        type=Path,
        default=REPO_ROOT,
        help="folder the snapshot must resolve inside (default: the repository root)",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Batfish host (default 127.0.0.1)")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Batfish port (default 9996)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the smoke test from the command line and return the exit code.

    Exit codes: 0 every file PASSED; 1 a file did not pass or the table was unusable;
    2 the snapshot path was rejected; 3 Batfish could not be reached or returned an error.

    Args:
        argv: The arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    # pybatfish logs every work-status poll at INFO; keep only its warnings.
    logging.getLogger("pybatfish").setLevel(logging.WARNING)
    try:
        snapshot_dir = validate_snapshot_dir(args.snapshot, args.base)
    except SnapshotPathError as exc:
        LOGGER.error("smoke: %s", exc)
        return EXIT_BAD_INPUT

    from pybatfish.exception import BatfishException  # noqa: PLC0415

    try:
        rows = fetch_parse_status(snapshot_dir, args.host, args.port)
    except (OSError, BatfishException) as exc:
        # requests' ConnectionError and Timeout derive from OSError.
        LOGGER.error("smoke: Batfish at %s:%d failed: %s", args.host, args.port, exc)
        return EXIT_SERVICE_ERROR

    LOGGER.info("fileParseStatus for %s:\n%s", snapshot_dir, format_table(rows))
    judgement = judge_parse_status(rows)
    if judgement.ok:
        LOGGER.info("smoke: OK, all %d file(s) PASSED", len(rows))
        return EXIT_OK
    for reason in judgement.reasons:
        LOGGER.error("smoke: %s", reason)
    return EXIT_NOT_PASSED


if __name__ == "__main__":
    sys.exit(main())
