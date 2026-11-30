"""Golden regression files: load, check and log changes.

The golden files in ``tests/golden/`` hold the results of the demo and pilot cases with the
volatile fields (``created_at``, ``git_commit``) removed. ``nox -s regression`` loads every file
and fails on the first one that is not valid JSON or does not have the expected shape. Comparing
fresh results with the goldens needs the engine and arrives in Phase 2; Phase 0 checks only that
the folder is well formed.

The shape checked here is the minimum every golden file must have. The full ``Result`` model
arrives with ``changetwin/schema.py`` (Phase 0 task 6) and will replace :class:`GoldenCase`.

Example:
    >>> from pathlib import Path
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     line = summary_line(load_golden_dir(Path(tmp)), Path(tmp))
    >>> line.startswith("regression: 0 golden cases")
    True
"""

import argparse
import datetime as dt
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from changetwin.errors import GoldenFileError

__all__ = [
    "ALLOWED_NON_CASE_FILES",
    "MAX_REASON_LENGTH",
    "VOLATILE_FIELDS",
    "GoldenCase",
    "GoldenRule",
    "format_change_line",
    "load_golden_case",
    "load_golden_dir",
    "main",
    "record_golden_change",
    "summary_line",
]

VOLATILE_FIELDS: frozenset[str] = frozenset({"created_at", "git_commit"})
"""Top-level result fields that change on every run and must not be stored in a golden file."""

ALLOWED_NON_CASE_FILES: frozenset[str] = frozenset({"README.md"})
"""File names allowed in the golden folder that are not golden case files."""

MAX_REASON_LENGTH = 300
"""Longest reason accepted by :func:`record_golden_change`."""

DEFAULT_GOLDEN_DIR = Path("tests/golden")
DEFAULT_CHANGE_LOG = Path("docs/golden-changes.md")


class GoldenRule(BaseModel):
    """One rule verdict inside a golden case.

    Attributes:
        rule: The rule id, for example ``R1``.
        verdict: The verdict ChangeTwin gave for the rule.
    """

    model_config = ConfigDict(extra="allow", strict=True)

    rule: str = Field(min_length=1)
    verdict: Literal["PASS", "FAIL", "UNKNOWN"]


class GoldenCase(BaseModel):
    """The minimum shape of a golden case file (a ``result.json`` without volatile fields).

    Attributes:
        case_id: The case id, for example ``T1-INC-DEV-01``.
        workflow: The workflow that produced the result, for example ``changetwin``.
        rules: At least one rule verdict.
    """

    model_config = ConfigDict(extra="allow", strict=True)

    case_id: str = Field(min_length=1)
    workflow: str = Field(min_length=1)
    rules: list[GoldenRule] = Field(min_length=1)


def load_golden_case(path: Path) -> GoldenCase:
    """Load and check one golden case file.

    Args:
        path: Path to a ``.json`` golden file.

    Returns:
        The parsed golden case.

    Raises:
        GoldenFileError: If the file cannot be read, is not valid UTF-8 JSON, is not a JSON
            object, contains a volatile field, or does not match :class:`GoldenCase`.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        msg = f"{path.as_posix()}: cannot read file as UTF-8 ({exc})"
        raise GoldenFileError(msg) from exc
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as exc:
        msg = (
            f"{path.as_posix()}: not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})"
        )
        raise GoldenFileError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path.as_posix()}: expected a JSON object, found {type(data).__name__}"
        raise GoldenFileError(msg)
    volatile = sorted(VOLATILE_FIELDS.intersection(data))
    if volatile:
        names = ", ".join(volatile)
        msg = f"{path.as_posix()}: volatile fields must be removed from golden files: {names}"
        raise GoldenFileError(msg)
    try:
        return GoldenCase.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}"
            for error in exc.errors()
        )
        msg = f"{path.as_posix()}: wrong shape ({problems})"
        raise GoldenFileError(msg) from exc


def load_golden_dir(directory: Path) -> list[GoldenCase]:
    """Load every golden case file under a folder, recursively.

    Only ``*.json`` files are case files. ``README.md`` is allowed; any other file, and any
    symlink, is an error so that a mistyped file name cannot hide a golden case.

    Args:
        directory: The golden folder, normally ``tests/golden``.

    Returns:
        The golden cases sorted by file path. An empty list means the folder has no case files.

    Raises:
        GoldenFileError: If the folder is missing, holds an unexpected file or symlink, a file is
            malformed, or two files have the same ``(case_id, workflow)``.
    """
    if not directory.is_dir():
        msg = f"{directory.as_posix()}: golden folder does not exist"
        raise GoldenFileError(msg)
    cases: list[GoldenCase] = []
    seen: dict[tuple[str, str], Path] = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            msg = f"{path.as_posix()}: symlinks are not allowed in the golden folder"
            raise GoldenFileError(msg)
        if path.is_dir():
            continue
        if path.suffix != ".json":
            if path.name in ALLOWED_NON_CASE_FILES:
                continue
            msg = (
                f"{path.as_posix()}: unexpected file in the golden folder "
                "(only *.json and README.md)"
            )
            raise GoldenFileError(msg)
        case = load_golden_case(path)
        key = (case.case_id, case.workflow)
        if key in seen:
            msg = (
                f"{path.as_posix()}: duplicate golden case {case.case_id} ({case.workflow}), "
                f"already in {seen[key].as_posix()}"
            )
            raise GoldenFileError(msg)
        seen[key] = path
        cases.append(case)
    return cases


def summary_line(cases: Sequence[GoldenCase], directory: Path) -> str:
    """Return the one-line result of the regression check.

    Args:
        cases: The loaded golden cases.
        directory: The folder they came from, used in the message.

    Returns:
        A line starting with ``regression:``.
    """
    if not cases:
        return f"regression: 0 golden cases ({directory.as_posix()} has no case files yet)"
    return (
        f"regression: {len(cases)} golden cases valid in {directory.as_posix()}; "
        "comparison with fresh results arrives with the engine in Phase 2"
    )


def format_change_line(reason: str, today: dt.date) -> str:
    """Build the log line for one golden change.

    Args:
        reason: Why the goldens change. Must be one non-empty line of at most
            :data:`MAX_REASON_LENGTH` characters.
        today: The date of the change.

    Returns:
        A Markdown list item for ``docs/golden-changes.md``.

    Raises:
        GoldenFileError: If the reason is empty, spans several lines or is too long.
    """
    cleaned = reason.strip()
    if not cleaned:
        msg = "a non-empty --reason is required to change golden files"
        raise GoldenFileError(msg)
    if "\n" in cleaned or "\r" in cleaned:
        msg = "--reason must be a single line"
        raise GoldenFileError(msg)
    if len(cleaned) > MAX_REASON_LENGTH:
        msg = f"--reason is longer than {MAX_REASON_LENGTH} characters"
        raise GoldenFileError(msg)
    return f"- {today.isoformat()}: {cleaned}\n"


def record_golden_change(log_path: Path, reason: str, today: dt.date) -> str:
    """Append one golden change to the change log.

    Args:
        log_path: Path to ``docs/golden-changes.md``. It must already exist.
        reason: Why the goldens change (see :func:`format_change_line`).
        today: The date of the change.

    Returns:
        The line that was appended.

    Raises:
        GoldenFileError: If the reason is invalid or the log file does not exist.
    """
    line = format_change_line(reason, today)
    if not log_path.is_file():
        msg = f"{log_path.as_posix()}: golden change log does not exist"
        raise GoldenFileError(msg)
    existing = log_path.read_text(encoding="utf-8")
    prefix = "" if existing.endswith("\n") or not existing else "\n"
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(prefix + line)
    return line


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m changetwin.golden", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="load and check every golden file")
    check.add_argument("directory", nargs="?", type=Path, default=DEFAULT_GOLDEN_DIR)
    record = commands.add_parser("record", help="append a reason to the golden change log")
    record.add_argument("--reason", required=True)
    record.add_argument("--log", type=Path, default=DEFAULT_CHANGE_LOG)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point used by ``nox -s regression`` and ``nox -s update-golden``.

    Args:
        argv: Arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        ``0`` on success and ``1`` when a golden file or the reason is rejected. Argument errors
        exit with code ``2`` through :mod:`argparse`.
    """
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "check":
            cases = load_golden_dir(args.directory)
            sys.stdout.write(summary_line(cases, args.directory) + "\n")
        else:
            line = record_golden_change(args.log, args.reason, dt.datetime.now(dt.UTC).date())
            sys.stdout.write(f"update-golden: recorded in {args.log.as_posix()}: {line}")
    except GoldenFileError as exc:
        sys.stderr.write(f"{args.command}: FAILED: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
