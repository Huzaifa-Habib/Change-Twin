"""Golden regression files: generate, check, compare and log changes (module M5).

The golden files in ``tests/golden/`` hold the results of the demo cases (and, from Phase 3, the
pilot cases) with the volatile fields removed. Only this module writes them:

- :func:`generate_golden` runs every case of :data:`GOLDEN_SETS` through the pipeline
  (``changetwin.pipeline.run_case``) from the evidence that ``tools/evidence.py`` saved, under all
  three workflows, and turns each result into golden bytes (:func:`golden_bytes`): the result
  without :data:`VOLATILE_FIELDS`, written as sorted, indented UTF-8 JSON with an LF end, so the
  same result always gives the same bytes.
- ``nox -s regression`` (``python -m changetwin.golden check``) loads every golden file
  (:func:`load_golden_dir`), generates fresh results and fails on any difference, missing file or
  file the generator does not produce (:func:`compare_golden`).
- ``nox -s update-golden -- --reason "<why>"`` (``python -m changetwin.golden update``) checks the
  reason first, regenerates the files (:func:`write_golden`) and appends the reason to
  ``docs/golden-changes.md`` with the user's approval marked as pending
  (:func:`format_change_line`).

Every set, case and workflow name used in a path must match
:data:`changetwin.schema.ID_PATTERN`, and every path must resolve inside its base folder
(``inventory.resolve_inside``: no ``..``, no absolute part, no symlink).

A golden file has the shape of :class:`changetwin.schema.ResultBody`: a full ``result.json``
(:class:`changetwin.schema.Result`) without the volatile fields in
:data:`changetwin.schema.RESULT_VOLATILE_FIELDS`. :data:`GoldenCase` is that model.

Example:
    >>> from pathlib import Path
    >>> outputs = generate_golden(Path("cases"), Path("evidence"))
    >>> sorted(outputs)[0].as_posix()
    'demo/case1/any_warning.json'
    >>> compare_golden(outputs, Path("tests/golden"))
    []
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Final

from pydantic import ValidationError

from changetwin.errors import ChangeTwinError, GoldenFileError
from changetwin.inventory import resolve_inside
from changetwin.pipeline import (
    WORKFLOWS,
    EvidenceSource,
    RunStamp,
    load_case_folder,
    run_case,
)
from changetwin.schema import RESULT_VOLATILE_FIELDS, Result, ResultBody, is_valid_identifier

__all__ = [
    "ALLOWED_NON_CASE_FILES",
    "GOLDEN_SETS",
    "GOLDEN_STAMP",
    "MAX_REASON_LENGTH",
    "PENDING_APPROVAL",
    "VOLATILE_FIELDS",
    "GoldenCase",
    "check_name",
    "compare_golden",
    "format_change_line",
    "generate_golden",
    "golden_body",
    "golden_bytes",
    "golden_relpath",
    "load_golden_case",
    "load_golden_dir",
    "main",
    "record_golden_change",
    "summary_line",
    "write_golden",
]

VOLATILE_FIELDS: Final[frozenset[str]] = RESULT_VOLATILE_FIELDS
"""Top-level result fields that change on every run and must not be stored in a golden file."""

ALLOWED_NON_CASE_FILES: Final[frozenset[str]] = frozenset({"README.md"})
"""File names allowed in the golden folder that are not golden case files."""

MAX_REASON_LENGTH: Final = 300
"""Longest reason accepted by :func:`record_golden_change`."""

PENDING_APPROVAL: Final = "(user approval: pending)"
"""Appended to every new change-log line. A person replaces it once the user has approved."""

GOLDEN_SETS: Final[Mapping[str, tuple[str, ...]]] = {
    "demo": ("case1", "case2", "case3", "case4", "case5"),
}
"""Set name -> case folders below ``<cases>/<set>/``; each also has ``<evidence>/<set>/<case>/``."""

GOLDEN_STAMP: Final = RunStamp("0000000", dt.datetime(2000, 1, 1, tzinfo=dt.UTC))
"""The fixed stamp of a golden run. Its fields are volatile and are removed from every file."""

DEFAULT_GOLDEN_DIR: Final = Path("tests/golden")
DEFAULT_CHANGE_LOG: Final = Path("docs/golden-changes.md")
DEFAULT_CASES_DIR: Final = Path("cases")
DEFAULT_EVIDENCE_DIR: Final = Path("evidence")
MAX_DIFF_LINES: Final = 12
"""Most diff lines shown for one changed golden file."""

GOLDEN_SUFFIX: Final = ".json"

GoldenCase = ResultBody
"""The shape of a golden case file: a ``result.json`` without its volatile fields."""

GoldenOutputs = Mapping[PurePosixPath, bytes]
"""Golden file path relative to the golden folder -> the bytes it must hold."""


# ---------------------------------------------------------------- loading and checking


def load_golden_case(path: Path) -> GoldenCase:
    """Load and check one golden case file.

    Args:
        path: Path to a ``.json`` golden file.

    Returns:
        The parsed golden case.

    Raises:
        GoldenFileError: If the file cannot be read, is not valid UTF-8 JSON, is not a JSON
            object, contains a volatile field, or does not match :data:`GoldenCase`
            (:class:`changetwin.schema.ResultBody`).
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


def _golden_files(directory: Path) -> list[Path]:
    """Every ``*.json`` file under the golden folder, sorted; other files and symlinks fail.

    Raises:
        GoldenFileError: If the folder is missing or holds a symlink or an unexpected file.
    """
    if not directory.is_dir():
        msg = f"{directory.as_posix()}: golden folder does not exist"
        raise GoldenFileError(msg)
    files: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            msg = f"{path.as_posix()}: symlinks are not allowed in the golden folder"
            raise GoldenFileError(msg)
        if path.is_dir():
            continue
        if path.suffix != GOLDEN_SUFFIX:
            if path.name in ALLOWED_NON_CASE_FILES:
                continue
            msg = (
                f"{path.as_posix()}: unexpected file in the golden folder "
                "(only *.json and README.md)"
            )
            raise GoldenFileError(msg)
        files.append(path)
    return files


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
    cases: list[GoldenCase] = []
    seen: dict[tuple[str, str], Path] = {}
    for path in _golden_files(directory):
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
    """Return the one-line result of a passing regression check.

    Args:
        cases: The loaded golden cases.
        directory: The folder they came from, used in the message.

    Returns:
        A line starting with ``regression:``.
    """
    if not cases:
        return f"regression: 0 golden cases ({directory.as_posix()} has no case files yet)"
    return (
        f"regression: {len(cases)} golden cases in {directory.as_posix()} "
        "match freshly generated results"
    )


# ---------------------------------------------------------------- generating


def check_name(name: str, what: str) -> str:
    """Check that a set, case or workflow name is safe to use as one path part.

    Args:
        name: The name.
        what: What it names, used in the message (``"case"``, ``"workflow"``).

    Returns:
        The name, unchanged.

    Raises:
        GoldenFileError: If the name does not match :data:`changetwin.schema.ID_PATTERN`.
    """
    if not is_valid_identifier(name):
        msg = (
            f"golden {what} name {name[:64]!r} is not valid (1 to 64 letters, digits, '_' or '-', "
            "starting with a letter or digit)"
        )
        raise GoldenFileError(msg)
    return name


def golden_relpath(set_name: str, case: str, workflow: str) -> PurePosixPath:
    """Return a golden file's path relative to the golden folder: ``<set>/<case>/<workflow>.json``.

    Args:
        set_name: The golden set, for example ``demo``.
        case: The case folder name, for example ``case1``.
        workflow: The workflow value, for example ``changetwin``.

    Returns:
        The relative path.

    Raises:
        GoldenFileError: If a name is not a valid id.
    """
    return PurePosixPath(
        check_name(set_name, "set"),
        check_name(case, "case"),
        check_name(workflow, "workflow") + GOLDEN_SUFFIX,
    )


def golden_body(result: Result) -> dict[str, object]:
    """Return a result as JSON data without its volatile fields.

    Args:
        result: A validated result.

    Returns:
        The JSON-ready data of :class:`changetwin.schema.ResultBody`.
    """
    body: dict[str, object] = result.model_dump(mode="json", exclude=set(VOLATILE_FIELDS))
    return body


def golden_bytes(result: Result) -> bytes:
    """Serialise a result as a golden file, deterministically.

    Keys are sorted, the indent is two spaces, non-ASCII text is kept as UTF-8, NaN is refused and
    the file ends with one LF, so the same result always gives the same bytes.

    Args:
        result: A validated result.

    Returns:
        The bytes of the golden file.
    """
    text = json.dumps(
        golden_body(result), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def generate_golden(
    cases_dir: Path,
    evidence_dir: Path,
    sets: Mapping[str, Sequence[str]] = GOLDEN_SETS,
) -> dict[PurePosixPath, bytes]:
    """Run every golden case from its saved evidence and return the golden files it gives.

    Each case runs once under all three workflows with every explanation switched on, through
    the pipeline's offline backend (:class:`changetwin.pipeline.EvidenceSource`). Batfish is
    never asked, and its saved answers are only read.

    Args:
        cases_dir: The cases base folder, normally ``cases``.
        evidence_dir: The evidence base folder, normally ``evidence``.
        sets: Set name -> case folder names.

    Returns:
        Relative golden path -> bytes, for 3 files per case.

    Raises:
        GoldenFileError: If a set or case name is not a valid id.
        ChangeTwinError: If a path leaves its base folder, or the case or its evidence is
            rejected by the pipeline.
    """
    outputs: dict[PurePosixPath, bytes] = {}
    for set_name, cases in sets.items():
        for case_name in cases:
            parts = (check_name(set_name, "set"), check_name(case_name, "case"))
            case = load_case_folder(resolve_inside(cases_dir, *parts), base=cases_dir)
            source = EvidenceSource(resolve_inside(evidence_dir, *parts))
            run = run_case(case, source, GOLDEN_STAMP, workflows=WORKFLOWS)
            for workflow in WORKFLOWS:
                relpath = golden_relpath(set_name, case_name, workflow.value)
                outputs[relpath] = golden_bytes(run.results[workflow])
    return outputs


# ---------------------------------------------------------------- comparing and writing


def _diff(relpath: PurePosixPath, old: bytes, new: bytes) -> str:
    """The first lines of a unified diff between a golden file and a fresh result."""
    lines = list(
        difflib.unified_diff(
            old.decode("utf-8", errors="replace").splitlines(),
            new.decode("utf-8", errors="replace").splitlines(),
            fromfile=f"golden/{relpath.as_posix()}",
            tofile="fresh",
            n=1,
            lineterm="",
        )
    )
    shown = lines[:MAX_DIFF_LINES]
    if len(lines) > MAX_DIFF_LINES:
        shown.append(f"... {len(lines) - MAX_DIFF_LINES} more diff lines")
    return "\n".join(shown)


def _relative(path: Path, root: Path) -> PurePosixPath:
    """A golden file's path relative to the golden folder."""
    return PurePosixPath(path.relative_to(root).as_posix())


def compare_golden(expected: GoldenOutputs, golden_dir: Path) -> list[str]:
    """Compare freshly generated golden bytes with the files in the golden folder.

    Args:
        expected: Relative golden path -> fresh bytes (:func:`generate_golden`).
        golden_dir: The golden folder.

    Returns:
        One message per problem, sorted by path: a missing file, a file whose bytes differ (with
        the first diff lines) or a ``*.json`` file the generator does not produce. Empty when
        everything matches.

    Raises:
        GoldenFileError: If the folder is missing or holds a symlink or an unexpected file.
        ChangeTwinError: If a golden path leaves the golden folder.
    """
    present = {_relative(path, golden_dir) for path in _golden_files(golden_dir)}
    problems: list[str] = []
    for relpath in sorted(set(expected) | present):
        if relpath not in expected:
            problems.append(f"{relpath.as_posix()}: not produced by the generator; remove it")
            continue
        if relpath not in present:
            problems.append(f"{relpath.as_posix()}: missing golden file")
            continue
        old = resolve_inside(golden_dir, *relpath.parts).read_bytes()
        if old != expected[relpath]:
            problems.append(
                f"{relpath.as_posix()}: differs from the fresh result\n"
                + _diff(relpath, old, expected[relpath])
            )
    return problems


def _write_atomic(target: Path, data: bytes) -> None:
    """Write a file through a temporary name in the same folder, then move it into place."""
    staging = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex[:12]}")
    try:
        staging.write_bytes(data)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def write_golden(expected: GoldenOutputs, golden_dir: Path) -> list[str]:
    """Make the golden folder hold exactly the generated files.

    Files whose bytes already match are left alone; changed and new files are written through a
    temporary file; ``*.json`` files the generator does not produce are removed.

    Args:
        expected: Relative golden path -> bytes (:func:`generate_golden`).
        golden_dir: The golden folder. It must exist.

    Returns:
        One line per changed file: ``added``, ``changed`` or ``removed`` and its path, sorted by
        path. Empty when nothing changed.

    Raises:
        GoldenFileError: If the folder is missing or holds a symlink or an unexpected file.
        ChangeTwinError: If a golden path leaves the golden folder.
    """
    present = {_relative(path, golden_dir) for path in _golden_files(golden_dir)}
    changes: list[str] = []
    for relpath in sorted(set(expected) | present):
        target = resolve_inside(golden_dir, *relpath.parts)
        if relpath not in expected:
            target.unlink()
            changes.append(f"removed {relpath.as_posix()}")
            continue
        data = expected[relpath]
        if relpath in present and target.read_bytes() == data:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(target, data)
        changes.append(f"{'changed' if relpath in present else 'added'} {relpath.as_posix()}")
    return changes


# ---------------------------------------------------------------- change log


def format_change_line(reason: str, today: dt.date) -> str:
    """Build the log line for one golden change.

    The line ends with :data:`PENDING_APPROVAL`: the tool never records an approval. A person
    replaces the marker with the approver and date once the user has approved the change.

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
    return f"- {today.isoformat()}: {cleaned} {PENDING_APPROVAL}\n"


def _check_log(log_path: Path) -> None:
    """Fail if the change log does not exist."""
    if not log_path.is_file():
        msg = f"{log_path.as_posix()}: golden change log does not exist"
        raise GoldenFileError(msg)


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
    _check_log(log_path)
    existing = log_path.read_text(encoding="utf-8")
    prefix = "" if existing.endswith("\n") or not existing else "\n"
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(prefix + line)
    return line


# ---------------------------------------------------------------- command line


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m changetwin.golden",
        description="Check or regenerate the golden regression files.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="compare the golden files with fresh results")
    update = commands.add_parser("update", help="regenerate the golden files and log the reason")
    update.add_argument("--reason", required=True)
    update.add_argument("--log", type=Path, default=DEFAULT_CHANGE_LOG)
    for command in (check, update):
        command.add_argument("directory", nargs="?", type=Path, default=DEFAULT_GOLDEN_DIR)
        command.add_argument("--cases-dir", type=Path, default=DEFAULT_CASES_DIR)
        command.add_argument("--evidence-dir", type=Path, default=DEFAULT_EVIDENCE_DIR)
    return parser


def _check(args: argparse.Namespace) -> int:
    cases = load_golden_dir(args.directory)
    problems = compare_golden(generate_golden(args.cases_dir, args.evidence_dir), args.directory)
    if problems:
        sys.stderr.write(
            f"regression: FAILED: {len(problems)} golden file problem(s) in "
            f"{args.directory.as_posix()}\n"
        )
        for problem in problems:
            sys.stderr.write(problem + "\n")
        sys.stderr.write(
            'Golden files change only through: nox -s update-golden -- --reason "<why>" '
            "(with the user's approval)\n"
        )
        return 1
    sys.stdout.write(summary_line(cases, args.directory) + "\n")
    return 0


def _update(args: argparse.Namespace) -> int:
    today = dt.datetime.now(dt.UTC).date()
    format_change_line(args.reason, today)  # refuse a bad reason before anything is written
    _check_log(args.log)
    expected = generate_golden(args.cases_dir, args.evidence_dir)
    changes = write_golden(expected, args.directory)
    load_golden_dir(args.directory)
    if not changes:
        sys.stdout.write("update-golden: golden files already match; nothing recorded\n")
        return 0
    for change in changes:
        sys.stdout.write(f"update-golden: {change}\n")
    line = record_golden_change(args.log, args.reason, today)
    sys.stdout.write(f"update-golden: recorded in {args.log.as_posix()}: {line}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point used by ``nox -s regression`` and ``nox -s update-golden``.

    Args:
        argv: Arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        ``0`` on success and ``1`` when a golden file differs or is rejected, the reason is
        rejected, or a case cannot be run. Argument errors exit with code ``2`` through
        :mod:`argparse`.
    """
    args = _build_parser().parse_args(argv)
    try:
        return _check(args) if args.command == "check" else _update(args)
    except ChangeTwinError as exc:
        sys.stderr.write(f"{args.command}: FAILED: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
