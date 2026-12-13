"""Command line (module M3): check one case folder and write a ``result.json`` per workflow.

Usage::

    uv run python -m changetwin.cli cases/demo/case1 --offline          # from saved evidence
    uv run --group integration python -m changetwin.cli cases/demo/case1 # ask Batfish

The case folder must lie inside ``--cases-dir`` (default ``cases``), and every folder name below
it must match ``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$``; ``..``, absolute parts that leave the base
and symlinks are refused. Results are written to ``<out>/<path below the base>/<workflow>/
result.json`` (``--out``, default ``results``), never into the case folder, which is only read.
``--offline`` reads the facts that ``tools/evidence.py`` saved under ``<evidence-dir>/<path below
the base>`` instead of asking Batfish.

**Exit codes** (PHASE-2 decision 2): 0 every rule PASS, 1 any FAIL, 2 any UNKNOWN and no FAIL,
3 input error or no result (a bad path or argument, an out-of-scope change, Batfish not running,
evidence that does not match). The verdicts are those of the ``changetwin`` workflow when it ran,
otherwise of every workflow that ran.

**Errors** are one plain line on standard error, never a stack trace. ``--log-file`` keeps the
details (with tracebacks) for the developer. No shell is run and nothing is evaluated; YAML is
read only through ``yaml.safe_load``; the git commit is read from ``.git`` files, not by running
``git``.

Example:
    >>> main(["cases/demo/case1", "--offline", "--workflow", "changetwin",
    ...       "--out", "results", "--git-commit", "0000000"])  # doctest: +SKIP
    2
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import fields
from pathlib import Path, PurePath
from typing import Final, NoReturn, TextIO

import yaml

from changetwin.batfish_client import DEFAULT_HOST, DEFAULT_PORT, BatfishClient
from changetwin.errors import (
    BatfishServiceError,
    ChangeTwinError,
    CliError,
    OutOfScopeChangeError,
    UnsafePathError,
)
from changetwin.inventory import resolve_inside
from changetwin.pipeline import (
    WORKFLOWS,
    BatfishSource,
    CaseRun,
    EvidenceSource,
    FactsSource,
    Features,
    RunStamp,
    image_digest,
    load_case_folder,
    run_case,
    verdict_letters,
    write_results,
)
from changetwin.schema import Verdict, Workflow, is_valid_identifier
from changetwin.verdict import RuleVerdict

__all__ = [
    "EXIT_ANY_FAIL",
    "EXIT_ANY_UNKNOWN",
    "EXIT_INPUT_ERROR",
    "EXIT_PASS",
    "FEATURE_NAMES",
    "CliError",
    "case_parts",
    "compose_image",
    "exit_code",
    "features_without",
    "main",
    "parse_head",
    "parse_packed_refs",
    "read_git_commit",
]

LOGGER = logging.getLogger(__name__)

EXIT_PASS: Final = 0
"""Every rule PASS."""
EXIT_ANY_FAIL: Final = 1
"""At least one rule FAIL."""
EXIT_ANY_UNKNOWN: Final = 2
"""At least one rule UNKNOWN and none FAIL."""
EXIT_INPUT_ERROR: Final = 3
"""Input error or no result: nothing was judged."""

FEATURE_NAMES: Final = tuple(item.name for item in fields(Features))
"""The explanations ``--without`` can switch off."""

REPO_ROOT: Final = Path(__file__).resolve().parent.parent
DEFAULT_CASES_DIR: Final = Path("cases")
DEFAULT_OUT_DIR: Final = Path("results")
DEFAULT_EVIDENCE_DIR: Final = Path("evidence")
DEFAULT_COMPOSE_FILE: Final = REPO_ROOT / "docker-compose.yml"
MAX_GIT_FILE_BYTES: Final = 1024 * 1024
MAX_MESSAGE_CHARS: Final = 600

_SHA: Final = re.compile(r"[0-9a-f]{40}")
_REF: Final = re.compile(r"refs/[A-Za-z0-9._/-]{1,200}")
_WORKFLOW_CHOICES: Final = (*(workflow.value for workflow in WORKFLOWS), "all")


# ---------------------------------------------------------------- pure helpers


def case_parts(folder: Path, base: Path) -> tuple[str, ...]:
    """Return the folder names of a case folder below its base, each checked.

    The check is made on absolute paths before any symlink is followed (symlinks are refused
    later by M1's path checks).

    Args:
        folder: The case folder as given.
        base: The cases folder it must lie inside.

    Returns:
        The names below ``base``, for example ``("demo", "case1")``.

    Raises:
        UnsafePathError: If the path uses ``..``, lies outside ``base``, is ``base`` itself, or
            a name breaks the identifier rule.
    """
    if ".." in PurePath(folder).parts:
        msg = "the case path must not use '..'"
        raise UnsafePathError(msg)
    absolute = Path(os.path.abspath(folder))
    root = Path(os.path.abspath(base))
    if not absolute.is_relative_to(root) or absolute == root:
        msg = f"the case folder must lie inside the cases folder '{base.as_posix()}'"
        raise UnsafePathError(msg)
    parts = absolute.relative_to(root).parts
    for part in parts:
        if not is_valid_identifier(part):
            msg = (
                f"folder name {part[:64]!r} is not accepted: use 1 to 64 letters, digits, '_' "
                "or '-', starting with a letter or digit"
            )
            raise UnsafePathError(msg)
    return parts


def features_without(names: Iterable[str]) -> Features:
    """Return the options with the named explanations switched off.

    Args:
        names: Names from :data:`FEATURE_NAMES`.

    Returns:
        The options.

    Raises:
        CliError: If a name is not a feature.
    """
    off = set(names)
    unknown = sorted(off - set(FEATURE_NAMES))
    if unknown:
        msg = f"unknown feature {unknown[0][:40]!r}; choose from {', '.join(FEATURE_NAMES)}"
        raise CliError(msg)
    return Features(**{name: name not in off for name in FEATURE_NAMES})


def exit_code(verdicts: Iterable[RuleVerdict]) -> int:
    """Return the exit code for some verdicts (PHASE-2 decision 2).

    Args:
        verdicts: The verdicts that decide the code.

    Returns:
        1 if any is FAIL, else 2 if any is UNKNOWN, else 0.
    """
    seen = {verdict.verdict for verdict in verdicts}
    if Verdict.FAIL in seen:
        return EXIT_ANY_FAIL
    if Verdict.UNKNOWN in seen:
        return EXIT_ANY_UNKNOWN
    return EXIT_PASS


def parse_head(text: str) -> tuple[str | None, str | None]:
    """Read a git ``HEAD`` file.

    Args:
        text: The file's text.

    Returns:
        ``(commit, None)`` for a detached head, ``(None, ref)`` for a symbolic ref such as
        ``refs/heads/main``, or ``(None, None)`` for anything else.
    """
    line = text.strip()
    if _SHA.fullmatch(line):
        return line, None
    ref = line.removeprefix("ref: ")
    if ref != line and _REF.fullmatch(ref) and ".." not in ref:
        return None, ref
    return None, None


def parse_packed_refs(text: str, ref: str) -> str | None:
    """Find a ref's commit in a git ``packed-refs`` file.

    Args:
        text: The file's text.
        ref: The ref, for example ``refs/heads/main``.

    Returns:
        The commit, or ``None`` if the ref is not listed.
    """
    for line in text.splitlines():
        words = line.split()
        if len(words) == 2 and words[1] == ref and _SHA.fullmatch(words[0]):  # noqa: PLR2004
            return words[0]
    return None


# ---------------------------------------------------------------- file edges


def _small_text(path: Path) -> str | None:
    """Read a small text file, or ``None`` if it is missing, a link, too large or not UTF-8."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_GIT_FILE_BYTES:
        return None
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _git_dir(start: Path) -> Path | None:
    """Find the git folder of ``start`` or a parent (a ``.git`` folder, or a worktree's file)."""
    for folder in (start, *start.parents):
        dot_git = folder / ".git"
        if dot_git.is_dir() and not dot_git.is_symlink():
            return dot_git
        text = _small_text(dot_git)
        if text is not None and text.startswith("gitdir: "):
            return (folder / text.removeprefix("gitdir: ").strip()).resolve()
    return None


def read_git_commit(start: Path) -> str | None:
    """Read the commit checked out at ``start`` from git's files (no ``git`` process).

    Works for a normal clone and a worktree (``.git`` file, ``commondir``), with loose and packed
    refs.

    Args:
        start: A folder inside the repository.

    Returns:
        The full commit, or ``None`` when it cannot be read.
    """
    git_dir = _git_dir(start.resolve())
    if git_dir is None:
        return None
    commit, ref = parse_head(_small_text(git_dir / "HEAD") or "")
    if commit is not None or ref is None:
        return commit
    common = _small_text(git_dir / "commondir")
    roots = [git_dir]
    if common is not None:
        roots.append((git_dir / common.strip()).resolve())
    for root in roots:
        loose = _small_text(root / ref)
        if loose is not None and _SHA.fullmatch(loose.strip()):
            return loose.strip()
    packed = _small_text(roots[-1] / "packed-refs")
    return None if packed is None else parse_packed_refs(packed, ref)


def compose_image(compose_file: Path) -> str:
    """Return the digest of the Batfish image pinned in ``docker-compose.yml``.

    Args:
        compose_file: The compose file.

    Returns:
        ``sha256:<64 hex digits>``.

    Raises:
        CliError: If the file cannot be read or pins no ``batfish/allinone`` image by digest.
    """
    text = _small_text(compose_file)
    if text is None:
        msg = f"cannot read {compose_file.name}; pass --batfish-image sha256:<digest>"
        raise CliError(msg)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"{compose_file.name} is not valid YAML"
        raise CliError(msg) from exc
    image = None
    if isinstance(data, dict):
        services = data.get("services")
        if isinstance(services, dict) and isinstance(services.get("batfish"), dict):
            image = services["batfish"].get("image")
    if not isinstance(image, str):
        msg = f"{compose_file.name} has no batfish service image"
        raise CliError(msg)
    try:
        return image_digest(image)
    except ChangeTwinError as exc:
        raise CliError(str(exc)) from exc


# ---------------------------------------------------------------- argument parsing


class _Parser(argparse.ArgumentParser):
    """An argument parser that raises :class:`CliError` instead of exiting with code 2."""

    def error(self, message: str) -> NoReturn:
        """Raise the usage error, so it maps to exit code 3 (2 means UNKNOWN here).

        Args:
            message: argparse's message.

        Raises:
            CliError: Always.
        """
        raise CliError(message)


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = _Parser(
        prog="python -m changetwin.cli",
        description="Check a proposed change (one case folder) and write result.json files.",
    )
    parser.add_argument("case", type=Path, help="the case folder, for example cases/demo/case1")
    parser.add_argument("--cases-dir", type=Path, default=DEFAULT_CASES_DIR, help="default: cases")
    parser.add_argument(
        "--workflow", choices=_WORKFLOW_CHOICES, default="all", help="default: all three"
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="default: results")
    parser.add_argument(
        "--offline", action="store_true", help="read saved evidence instead of asking Batfish"
    )
    parser.add_argument(
        "--evidence-dir", type=Path, default=DEFAULT_EVIDENCE_DIR, help="default: evidence"
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Batfish host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Batfish port")
    parser.add_argument(
        "--without",
        action="append",
        default=[],
        choices=FEATURE_NAMES,
        help="switch an explanation off (repeatable); verdicts never change",
    )
    parser.add_argument("--git-commit", help="commit for result.json (default: read from .git)")
    parser.add_argument(
        "--batfish-image", help="image digest sha256:... (default: from docker-compose.yml)"
    )
    parser.add_argument("--log-file", type=Path, help="write details, with tracebacks, here")
    return parser


def _git_commit(given: str | None) -> str:
    """The commit for ``result.json``: the given one, or the checked-out one."""
    commit = given if given is not None else read_git_commit(Path.cwd())
    if commit is None:
        msg = "cannot read the git commit; pass --git-commit <sha>"
        raise CliError(msg)
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        msg = "--git-commit must be 7 to 40 lower-case hex digits"
        raise CliError(msg)
    return commit


def _source(args: argparse.Namespace, parts: Sequence[str]) -> tuple[FactsSource, str]:
    """The facts source and a description of it."""
    if args.offline:
        folder = resolve_inside(args.evidence_dir, *parts)
        return EvidenceSource(folder), f"saved evidence {Path(args.evidence_dir, *parts)}"
    image = args.batfish_image or compose_image(DEFAULT_COMPOSE_FILE)
    try:
        digest = image_digest(f"batfish/allinone@{image}") if args.batfish_image else image
    except ChangeTwinError as exc:
        raise CliError(str(exc)) from exc
    client = BatfishClient(host=args.host, port=args.port)
    return BatfishSource(client, digest), f"Batfish at {args.host}:{args.port}"


# ---------------------------------------------------------------- output


def _report(run: CaseRun, written: dict[Workflow, Path], source: str, out: TextIO) -> None:
    """Write the run's summary to standard output."""
    case = run.case
    out.write(f"case {case.case_id} ({case.change_type}), facts from {source}\n")
    for workflow, verdicts in run.verdicts.items():
        out.write(f"{workflow.value:<13} {verdict_letters(verdicts)}  {written[workflow]}\n")
    changetwin = run.verdicts.get(Workflow.CHANGETWIN)
    if changetwin is not None:
        out.write("changetwin reasons:\n")
        for verdict in changetwin:
            out.write(f"  {verdict.rule} {verdict.verdict}: {verdict.reason}\n")
        rollback = run.results[Workflow.CHANGETWIN].rollback
        if rollback is not None:
            out.write(f"rollback: {rollback.status}\n")


def _deciding(run: CaseRun) -> list[RuleVerdict]:
    """The verdicts that decide the exit code."""
    if Workflow.CHANGETWIN in run.verdicts:
        return list(run.verdicts[Workflow.CHANGETWIN])
    return [verdict for verdicts in run.verdicts.values() for verdict in verdicts]


_HANDLER_NAME: Final = "changetwin-cli"


def _configure_logging(log_file: Path | None) -> None:
    """Plain messages on standard error; full details only in the optional log file.

    The handlers are put on the ``changetwin`` logger and replace the ones an earlier call put
    there; other loggers' handlers are left alone.
    """
    package = logging.getLogger("changetwin")
    for handler in list(package.handlers):
        if handler.get_name() == _HANDLER_NAME:
            package.removeHandler(handler)
            handler.close()
    package.setLevel(logging.DEBUG)
    console = logging.StreamHandler(sys.stderr)
    console.set_name(_HANDLER_NAME)
    console.setLevel(logging.WARNING)
    console.setFormatter(logging.Formatter("%(message)s"))
    package.addHandler(console)
    if log_file is not None:
        details = logging.FileHandler(log_file, encoding="utf-8")
        details.set_name(_HANDLER_NAME)
        details.setLevel(logging.DEBUG)
        details.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
        package.addHandler(details)


def _message(exc: BaseException) -> str:
    """The one-line message shown for an error."""
    if isinstance(exc, OutOfScopeChangeError):
        text = f"the change cannot be checked: {exc}"
    elif isinstance(exc, UnsafePathError):
        text = f"unsafe path refused: {exc}"
    elif isinstance(exc, BatfishServiceError):
        text = f"Batfish is not available: {exc}"
    elif isinstance(exc, ChangeTwinError):
        text = str(exc)
    elif isinstance(exc, OSError):
        name = Path(exc.filename).name if isinstance(exc.filename, str) else "a file"
        text = f"could not read or write {name}: {exc.strerror or 'I/O error'}"
    else:
        text = "internal error; no result was written (see --log-file for details)"
    flat = " ".join(text.split())
    return flat if len(flat) <= MAX_MESSAGE_CHARS else flat[: MAX_MESSAGE_CHARS - 3] + "..."


def _run(args: argparse.Namespace, out: TextIO) -> int:
    """Validate the arguments, run the case and write the results."""
    parts = case_parts(args.case, args.cases_dir)
    features = features_without(args.without)
    commit = _git_commit(args.git_commit)
    workflows = WORKFLOWS if args.workflow == "all" else (Workflow(args.workflow),)
    case = load_case_folder(args.case, base=args.cases_dir)
    source, described = _source(args, parts)
    args.out.mkdir(parents=True, exist_ok=True)
    target = resolve_inside(args.out, *parts)
    stamp = RunStamp(commit, dt.datetime.now(dt.UTC).replace(microsecond=0))
    run = run_case(case, source, stamp, workflows=workflows, features=features)
    written = write_results(run, target)
    _report(run, written, described, out)
    return exit_code(_deciding(run))


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    """Run the command line and return the exit code.

    Args:
        argv: The arguments without the program name; ``None`` means ``sys.argv[1:]``.
        out: Where the summary goes; ``None`` means standard output.

    Returns:
        0, 1, 2 or 3 (see the module docstring).
    """
    stream = out if out is not None else sys.stdout
    _configure_logging(None)
    try:
        args = _build_parser().parse_args(argv)
        _configure_logging(args.log_file)
        return _run(args, stream)
    except Exception as exc:  # the CLI boundary: one plain line, never a stack trace
        LOGGER.debug("no result", exc_info=exc)
        LOGGER.error("error: %s", _message(exc))
        return EXIT_INPUT_ERROR
    finally:
        _close_log_file()


def _close_log_file() -> None:
    """Close the ``--log-file`` handler, so the file is not left open (and locked on Windows)."""
    package = logging.getLogger("changetwin")
    for handler in list(package.handlers):
        if handler.get_name() == _HANDLER_NAME and isinstance(handler, logging.FileHandler):
            package.removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    sys.exit(main())
