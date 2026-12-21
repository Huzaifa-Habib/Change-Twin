"""Background runs, one at a time (Phase 3 task 9, decision D2).

Batfish needs most of the laptop's memory, so the API runs at most one check at a time. An upload
first :meth:`RunManager.reserve` s the single slot (a second upload is told the API is busy), then
extracts and validates its zips, then :meth:`RunManager.start` s the run on a worker thread, or
:meth:`RunManager.release` s the slot if the upload was refused. The caller polls
:meth:`RunManager.get` with the run id; the id is random (128 bits), so one run's result cannot be
guessed from another's.

The run itself is done by a :class:`Runner`. The API uses :class:`api.runner.ProcessRunner`,
which runs the pipeline in a child process and stops it at the time limit; tests give a fake
runner. Whatever the runner does, the slot is freed and the run's working folder deleted when it
ends, and an unexpected exception becomes a ``failed`` run with a fixed message (the details go to
the server log).

Only the last :data:`MAX_KEPT_RUNS` finished runs are kept, in memory; nothing is written to disk
except the working folder of the active run.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final, Protocol

from changetwin.schema import Result, Workflow

__all__ = [
    "MAX_KEPT_RUNS",
    "RUN_ID_BYTES",
    "UNEXPECTED_FAILURE",
    "RunJob",
    "RunManager",
    "RunOutcome",
    "RunRecord",
    "RunState",
    "Runner",
]

LOGGER = logging.getLogger(__name__)

MAX_KEPT_RUNS: Final = 20
"""Most finished runs kept in memory; the oldest is forgotten first."""

RUN_ID_BYTES: Final = 16
"""Random bytes in a run id (32 hex digits, which also match the path-parameter pattern)."""

UNEXPECTED_FAILURE: Final = (
    "The check stopped because of an unexpected error. The details are in the server log."
)
"""Message of a run whose runner raised an unexpected exception."""


class RunState(StrEnum):
    """Where a run is: ``running``, then ``done``, ``failed`` or ``timed_out``."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class RunJob:
    """One accepted upload, ready to run.

    Attributes:
        run_id: The run id, also the case id and the case folder name.
        network: The lab network the upload is checked against (``T1``, ``T2`` or ``T3``).
        workdir: The run's own fresh folder; deleted when the run ends.
        case_dir: The case folder inside ``workdir`` (``old/``, ``new/``, inventories, rules).
        base: The folder the case folder must lie inside (its parent).
        out_dir: Where the run writes ``<workflow>/result.json``, outside the case folder.
    """

    run_id: str
    network: str
    workdir: Path
    case_dir: Path
    base: Path
    out_dir: Path


@dataclass(frozen=True)
class RunOutcome:
    """What a runner reports when a run ends.

    Attributes:
        state: ``done``, ``failed`` or ``timed_out``.
        message: A message for the user when the run did not finish (never a stack trace).
        results: Each workflow's validated result when ``done``.
    """

    state: RunState
    message: str | None = None
    results: Mapping[Workflow, Result] = field(default_factory=dict)


@dataclass(frozen=True)
class RunRecord:
    """A run as the result endpoint reports it.

    Attributes:
        run_id: The run id.
        network: The lab network.
        state: Where the run is.
        message: Why it did not finish, if so.
        results: The results when ``done``.
    """

    run_id: str
    network: str
    state: RunState
    message: str | None = None
    results: Mapping[Workflow, Result] = field(default_factory=dict)


class Runner(Protocol):
    """Runs one job to the end (and enforces the time limit) and reports the outcome."""

    def __call__(self, job: RunJob) -> RunOutcome:
        """Run the job.

        Args:
            job: The accepted upload.

        Returns:
            The outcome.
        """
        ...


def _log_removal_error(function: Callable[..., object], path: str, exc: BaseException) -> None:
    """Log a file the clean-up could not delete instead of failing silently."""
    LOGGER.warning("could not delete %r after a run: %s", Path(path).name, exc)


class RunManager:
    """Keeps the single run slot and the finished runs.

    Args:
        runner: Runs a job; called on a worker thread.
        max_kept: Most finished runs kept.
        new_id: Makes a run id (tests pass a fixed one).
    """

    def __init__(
        self,
        runner: Runner,
        max_kept: int = MAX_KEPT_RUNS,
        new_id: Callable[[], str] = lambda: secrets.token_hex(RUN_ID_BYTES),
    ) -> None:
        self._runner = runner
        self._max_kept = max_kept
        self._new_id = new_id
        self._lock = threading.Lock()
        self._active: str | None = None
        self._runs: OrderedDict[str, RunRecord] = OrderedDict()
        self._threads: dict[str, threading.Thread] = {}

    @property
    def busy(self) -> bool:
        """Whether the slot is taken (an upload is being prepared or a run is going)."""
        with self._lock:
            return self._active is not None

    def reserve(self) -> str | None:
        """Take the single slot for a new upload.

        Returns:
            A new run id, or ``None`` if another upload or run holds the slot.
        """
        with self._lock:
            if self._active is not None:
                return None
            run_id = self._new_id()
            self._active = run_id
            return run_id

    def release(self, run_id: str) -> None:
        """Give the slot back after an upload was refused before it started.

        Args:
            run_id: The id :meth:`reserve` returned.
        """
        with self._lock:
            if self._active == run_id and run_id not in self._threads:
                self._active = None

    def start(self, job: RunJob) -> None:
        """Start a reserved run on a worker thread.

        Args:
            job: The accepted upload; ``job.run_id`` must hold the slot.

        Raises:
            RuntimeError: If ``job.run_id`` does not hold the slot (a programming error).
        """
        with self._lock:
            if self._active != job.run_id or job.run_id in self._threads:
                msg = "start() needs the run id that holds the slot"
                raise RuntimeError(msg)
            self._store(RunRecord(job.run_id, job.network, RunState.RUNNING))
            thread = threading.Thread(
                target=self._work, args=(job,), name=f"run-{job.run_id[:8]}", daemon=True
            )
            self._threads[job.run_id] = thread
        thread.start()

    def get(self, run_id: str) -> RunRecord | None:
        """Return a run by id.

        Args:
            run_id: The run id.

        Returns:
            The run, or ``None`` if there is no such run (or it was forgotten).
        """
        with self._lock:
            return self._runs.get(run_id)

    def wait(self, run_id: str, timeout: float | None = None) -> bool:
        """Wait for a run's worker thread to end (for tests and an orderly shutdown).

        Args:
            run_id: The run id.
            timeout: Most seconds to wait.

        Returns:
            ``True`` if the run is no longer going.
        """
        with self._lock:
            thread = self._threads.get(run_id)
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def _store(self, record: RunRecord) -> None:
        """Keep a record, forgetting the oldest finished runs beyond the limit (lock held)."""
        self._runs[record.run_id] = record
        self._runs.move_to_end(record.run_id)
        while len(self._runs) > self._max_kept:
            oldest = next(iter(self._runs))
            if oldest == self._active:
                break
            del self._runs[oldest]

    def _work(self, job: RunJob) -> None:
        """Run a job, record the outcome, delete its folder and free the slot."""
        try:
            outcome = self._runner(job)
        except Exception:
            LOGGER.exception("run %s failed unexpectedly", job.run_id)
            outcome = RunOutcome(RunState.FAILED, UNEXPECTED_FAILURE)
        finally:
            shutil.rmtree(job.workdir, onexc=_log_removal_error)
        LOGGER.info("run %s ended: %s", job.run_id, outcome.state)
        with self._lock:
            self._store(
                RunRecord(job.run_id, job.network, outcome.state, outcome.message, outcome.results)
            )
            self._threads.pop(job.run_id, None)
            if self._active == job.run_id:
                self._active = None
