"""Running an uploaded case through the pipeline in a child process, with a time limit (D2).

This is the one API module that drives the engine: it calls
:func:`changetwin.pipeline.run_case` with a live :class:`~changetwin.pipeline.BatfishSource`,
exactly as the command line does.

Why a child process: a Python thread cannot be stopped, and a Batfish question can take minutes. The
run happens in a ``spawn`` child that gets only strings (:class:`ChildArgs`) and writes only files:
``<out>/<workflow>/result.json`` on success, or ``<out>/error.json`` with a safe message when the
engine refused the case. :class:`ProcessRunner` waits at most ``timeout`` seconds, then stops the
child (terminate, then kill). The parent never trusts the child's files blindly: each result
is read back through :func:`changetwin.schema.load_result` and must name the run's case id, and
the error file is size-capped JSON whose message is flattened and shortened before it is shown.

A child stopped at the time limit cannot delete its Batfish network; Batfish keeps it in memory
until the service restarts (``docker compose restart batfish``). Every run uses a new network
name, so a left-over network never mixes with a later run.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import multiprocessing
import re
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Final

from api.jobs import RunJob, RunOutcome, RunState
from api.upload import extract_snapshot
from changetwin.batfish_client import BatfishClient
from changetwin.cli import DEFAULT_COMPOSE_FILE, compose_image, read_git_commit
from changetwin.errors import (
    BatfishServiceError,
    ChangeTwinError,
    CliError,
    SchemaError,
    UploadRejectedError,
)
from changetwin.pipeline import (
    RESULT_FILE,
    WORKFLOWS,
    BatfishSource,
    FactsSource,
    RunStamp,
    load_case_folder,
    run_case,
    write_results,
)
from changetwin.schema import Result, Workflow, load_result

__all__ = [
    "ERROR_FILE",
    "EXIT_REFUSED",
    "MAX_MESSAGE_CHARS",
    "UNKNOWN_COMMIT",
    "ChildArgs",
    "ProcessRunner",
    "execute",
    "list_networks",
    "network_dir",
    "prepare_job",
    "read_outcome",
    "resolve_commit",
    "resolve_image",
    "run_in_child",
    "safe_message",
]

LOGGER = logging.getLogger(__name__)

ERROR_FILE: Final = "error.json"
"""The file a child writes when the engine refused the case."""

EXIT_REFUSED: Final = 2
"""Child exit code when the engine refused the case (``error.json`` holds the reason)."""

MAX_MESSAGE_CHARS: Final = 600
"""Longest message shown for a refused run."""

MAX_ERROR_FILE_BYTES: Final = 16 * 1024
"""Largest ``error.json`` read back."""

STOP_GRACE_SECONDS: Final = 5.0
"""How long a child gets to end after ``terminate`` before it is killed."""

UNKNOWN_COMMIT: Final = "0000000"
"""Commit written into results when the API cannot tell which commit it runs (no ``.git``)."""

NETWORK_FILES: Final = ("inventory.json", "rules.yaml")
"""The lab network files every upload is checked with."""

MAX_NETWORK_FILE_BYTES: Final = 1024 * 1024
"""Largest lab network file copied (the schema loaders cap files at 1 MiB too)."""

_ID_RE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

NO_RESULT_MESSAGE: Final = "The check stopped without a result. The details are in the server log."
"""Message of a run whose child ended without a result or an error file."""


@dataclass(frozen=True)
class ChildArgs:
    """Everything the child process needs, as plain strings and numbers.

    Attributes:
        case_dir: The case folder.
        base: The folder it lies inside.
        out_dir: Where results go.
        host: The Batfish host.
        port: The Batfish port.
        image: The Batfish image digest, ``sha256:...``.
        git_commit: The commit written into each result.
        created_at: The run time, ISO 8601 in UTC.
    """

    case_dir: str
    base: str
    out_dir: str
    host: str
    port: int
    image: str
    git_commit: str
    created_at: str


def _log_removal_error(function: Callable[..., object], path: str, exc: BaseException) -> None:
    """Log a file the clean-up could not delete instead of failing silently."""
    LOGGER.warning("could not delete %r after a refused upload: %s", Path(path).name, exc)


def resolve_image(configured: str | None, compose_file: Path = DEFAULT_COMPOSE_FILE) -> str | None:
    """Return the Batfish image digest written into results.

    Args:
        configured: ``CHANGETWIN_API_BATFISH_IMAGE``, already validated as ``sha256:...``.
        compose_file: The repository's compose file, read when nothing is configured.

    Returns:
        The digest, or ``None`` if it is neither configured nor readable (uploads are then refused
        with ``not_configured``).
    """
    if configured is not None:
        return configured
    try:
        return compose_image(compose_file)
    except CliError as exc:
        LOGGER.warning("no Batfish image digest: %s", exc)
        return None


def resolve_commit(configured: str | None, start: Path) -> str:
    """Return the commit written into results.

    Args:
        configured: ``CHANGETWIN_API_GIT_COMMIT``, already validated as hex.
        start: Where to look for ``.git`` when nothing is configured.

    Returns:
        The commit, or :data:`UNKNOWN_COMMIT` if it cannot be told.
    """
    if configured is not None:
        return configured
    found = read_git_commit(start)
    if found is None or re.fullmatch(r"[0-9a-f]{7,40}", found) is None:
        LOGGER.warning("cannot tell the git commit; results will say %s", UNKNOWN_COMMIT)
        return UNKNOWN_COMMIT
    return found


def network_dir(networks: Path, name: str) -> Path | None:
    """Return a lab network folder, or ``None`` if there is no usable one by that name.

    The name is a path parameter, so it must match the id pattern; the folder must be a real
    directory (not a link) directly inside ``networks`` holding regular ``inventory.json`` and
    ``rules.yaml`` files (threat model C13, C14).

    Args:
        networks: The networks folder.
        name: The requested network, for example ``T1``.

    Returns:
        The resolved folder, or ``None``.
    """
    if _ID_RE.fullmatch(name) is None or networks.is_symlink() or not networks.is_dir():
        return None
    root = networks.resolve()
    folder = root / name
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != root:
        return None
    for file_name in NETWORK_FILES:
        path = folder / file_name
        if path.is_symlink() or not path.is_file():
            return None
    return folder.resolve()


def list_networks(networks: Path) -> tuple[str, ...]:
    """Return the usable lab network names, sorted.

    Args:
        networks: The networks folder.

    Returns:
        The names that :func:`network_dir` accepts.
    """
    if networks.is_symlink() or not networks.is_dir():
        return ()
    return tuple(
        sorted(entry.name for entry in networks.iterdir() if network_dir(networks, entry.name))
    )


def _copy_network_file(source: Path, target: Path) -> None:
    """Copy one lab network file into the case folder (size-capped, exclusive create)."""
    if source.stat().st_size > MAX_NETWORK_FILE_BYTES:
        msg = f"{source.name} of the lab network is larger than 1 MiB"
        raise SchemaError(msg)
    with target.open("xb") as sink:
        sink.write(source.read_bytes())


def prepare_job(
    run_id: str, network_folder: Path, runs_root: Path, archives: tuple[IO[bytes], IO[bytes]]
) -> RunJob:
    """Build a run's fresh case folder from the two zips and check it before Batfish is asked.

    Layout: ``<runs_root>/<run_id>/cases/<run_id>/{old,new}/configs/``, the lab network's
    ``inventory.json`` as both ``inventory_old.json`` and ``inventory_new.json``, and its
    ``rules.yaml``; results go to ``<runs_root>/<run_id>/out/``. The case folder is then
    validated exactly as the command line validates a case
    (:func:`changetwin.pipeline.load_case_folder`), which also refuses a change ChangeTwin cannot
    check (issue #5) with :class:`OutOfScopeChangeError`. On any error the run folder is deleted
    again (unless it existed before, which is refused).

    Args:
        run_id: The reserved run id (a fresh folder name).
        network_folder: The lab network's folder (from :func:`network_dir`); its name is the
            network name.
        runs_root: The folder of all runs.
        archives: The ``old`` and the ``new`` zip, open for binary reading.

    Returns:
        The job, ready to start.

    Raises:
        UploadRejectedError: If a zip breaks an upload rule, or the run folder already exists.
        OutOfScopeChangeError: If the change cannot be checked.
        ChangeTwinError: If the case folder is not valid for another reason.
    """
    runs_root.mkdir(parents=True, exist_ok=True)
    workdir = runs_root / run_id
    try:
        workdir.mkdir()
    except FileExistsError as exc:
        msg = "the run folder already exists; nothing was written"
        raise UploadRejectedError(msg) from exc
    base = workdir / "cases"
    case_dir = base / run_id
    try:
        case_dir.mkdir(parents=True)
        for label, archive in zip(("old", "new"), archives, strict=True):
            try:
                extract_snapshot(archive, case_dir / label)
            except UploadRejectedError as exc:
                msg = f"{label} zip: {exc}"
                raise UploadRejectedError(msg) from exc
        _copy_network_file(network_folder / "inventory.json", case_dir / "inventory_old.json")
        _copy_network_file(network_folder / "inventory.json", case_dir / "inventory_new.json")
        _copy_network_file(network_folder / "rules.yaml", case_dir / "rules.yaml")
        load_case_folder(case_dir, base=base)
    except BaseException:
        shutil.rmtree(workdir, onexc=_log_removal_error)
        raise
    return RunJob(
        run_id=run_id,
        network=network_folder.name,
        workdir=workdir,
        case_dir=case_dir,
        base=base,
        out_dir=workdir / "out",
    )


def safe_message(exc: BaseException) -> str:
    """Return the one-line message shown to the user for an error that ended a run.

    Args:
        exc: The error.

    Returns:
        A flat message of at most :data:`MAX_MESSAGE_CHARS` characters, never a stack trace.
    """
    if isinstance(exc, BatfishServiceError):
        text = f"Batfish is not available: {exc}"
    elif isinstance(exc, ChangeTwinError):
        # OutOfScopeChangeError already says "This change cannot be checked: ..." (issue #5).
        text = str(exc)
    elif isinstance(exc, ModuleNotFoundError) and (exc.name or "").startswith("pybatfish"):
        text = "The Batfish client (pybatfish) is not installed where the API runs."
    else:
        text = NO_RESULT_MESSAGE
    flat = " ".join(text.split()) or NO_RESULT_MESSAGE
    flat = flat[:1].upper() + flat[1:]
    if not flat.endswith("."):
        flat += "."
    return flat if len(flat) <= MAX_MESSAGE_CHARS else flat[: MAX_MESSAGE_CHARS - 3] + "..."


def execute(args: ChildArgs, source: FactsSource) -> None:
    """Run the case and write its results (the child's work, callable in-process for tests).

    Args:
        args: The run's paths and stamp.
        source: Where the Batfish facts come from.

    Raises:
        ChangeTwinError: If the engine refuses the case or a module fails.
    """
    case = load_case_folder(Path(args.case_dir), base=Path(args.base))
    stamp = RunStamp(args.git_commit, dt.datetime.fromisoformat(args.created_at))
    run = run_case(case, source, stamp)
    write_results(run, Path(args.out_dir))


def run_in_child(args: ChildArgs) -> None:
    """Entry point of the child process: run the case against the live Batfish service.

    Exits 0 with results written, :data:`EXIT_REFUSED` with ``error.json`` written, or 1 after an
    unexpected error (logged with its traceback on the child's standard error, the server log).

    Args:
        args: The run's paths and stamp.
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    source = BatfishSource(BatfishClient(host=args.host, port=args.port), args.image)
    try:
        execute(args, source)
    except (ChangeTwinError, ModuleNotFoundError) as exc:
        LOGGER.warning("run refused: %s", exc, exc_info=exc)
        error = {"message": safe_message(exc)}
        (Path(args.out_dir) / ERROR_FILE).write_text(json.dumps(error), encoding="utf-8")
        sys.exit(EXIT_REFUSED)
    except Exception:
        LOGGER.exception("run failed unexpectedly")
        sys.exit(1)


def _error_message(out_dir: Path) -> str | None:
    """Read the child's ``error.json`` message, if there is a usable one."""
    path = out_dir / ERROR_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ERROR_FILE_BYTES:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        LOGGER.warning("the run's error file is not valid JSON")
        return None
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, str) or not message.strip():
        return None
    flat = " ".join(message.split())
    return flat if len(flat) <= MAX_MESSAGE_CHARS else flat[: MAX_MESSAGE_CHARS - 3] + "..."


def read_outcome(job: RunJob, exit_code: int | None) -> RunOutcome:
    """Turn a finished child's exit code and files into an outcome.

    Args:
        job: The run.
        exit_code: The child's exit code.

    Returns:
        ``done`` with every workflow's validated result, or ``failed`` with a message.
    """
    if exit_code != 0:
        message = _error_message(job.out_dir) if exit_code == EXIT_REFUSED else None
        LOGGER.warning("run %s: child exited with %s", job.run_id, exit_code)
        return RunOutcome(RunState.FAILED, message or NO_RESULT_MESSAGE)
    results: dict[Workflow, Result] = {}
    try:
        for workflow in WORKFLOWS:
            result = load_result(job.out_dir / workflow.value / RESULT_FILE)
            if result.case_id != job.run_id:
                msg = f"{workflow.value} result names another case"
                raise SchemaError(msg)
            results[workflow] = result
    except SchemaError as exc:
        LOGGER.error("run %s: result refused: %s", job.run_id, exc)
        return RunOutcome(RunState.FAILED, NO_RESULT_MESSAGE)
    return RunOutcome(RunState.DONE, None, results)


@dataclass(frozen=True)
class ProcessRunner:
    """Runs each job in a ``spawn`` child process and stops it at the time limit.

    Attributes:
        host: The Batfish host.
        port: The Batfish port.
        image: The Batfish image digest written into each result.
        git_commit: The commit written into each result.
        timeout: Most seconds one run may take.
        target: The child's entry point (tests give a module-level fake).
        clock: Gives the run time (tests give a fixed one).
    """

    host: str
    port: int
    image: str
    git_commit: str
    timeout: float
    target: Callable[[ChildArgs], None] = run_in_child
    clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)

    def __call__(self, job: RunJob) -> RunOutcome:
        """Run one job in a child process.

        Args:
            job: The accepted upload.

        Returns:
            The outcome; ``timed_out`` if the child was stopped at the time limit.
        """
        job.out_dir.mkdir(parents=True, exist_ok=True)
        args = ChildArgs(
            case_dir=str(job.case_dir),
            base=str(job.base),
            out_dir=str(job.out_dir),
            host=self.host,
            port=self.port,
            image=self.image,
            git_commit=self.git_commit,
            created_at=self.clock().replace(microsecond=0).isoformat(),
        )
        context = multiprocessing.get_context("spawn")
        child = context.Process(target=self.target, args=(args,), name=f"run-{job.run_id[:8]}")
        child.start()
        child.join(self.timeout)
        if child.is_alive():
            LOGGER.warning("run %s: over %.0f s, stopping it", job.run_id, self.timeout)
            child.terminate()
            child.join(STOP_GRACE_SECONDS)
            if child.is_alive():
                child.kill()
                child.join()
            return RunOutcome(
                RunState.TIMED_OUT,
                f"The check took longer than {self.timeout:.0f} seconds and was stopped. "
                "No verdict was given. Try again, or check a smaller change.",
            )
        return read_outcome(job, child.exitcode)
