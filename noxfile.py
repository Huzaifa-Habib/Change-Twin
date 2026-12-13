"""Nox sessions for ChangeTwin: the single command runner for members and CI (ADR 0002).

Every Python session creates its virtual environment with uv and installs exactly the versions in
``uv.lock`` (``uv sync --locked``), so a stale lock fails instead of being silently updated.

Run ``nox -l`` to list the sessions. ``nox -s verify`` runs lint, typecheck, tests, security,
regression and web; ``nox -s integration`` needs a running Batfish service.
"""

import argparse
import shutil
import tempfile
from pathlib import Path

import nox
from nox.command import CommandFailed

nox.needs_version = ">=2025.2.9"
nox.options.default_venv_backend = "uv"
nox.options.error_on_external_run = True
nox.options.sessions = ["verify"]

ROOT = Path(__file__).parent
PYTHON = "3.12"
PYTHON_TARGETS = ("changetwin", "api", "ml")
COVERAGE_GATES = (("changetwin", 90), ("ml", 90), ("api", 80))
WEB_DIR = ROOT / "web"
GOLDEN_DIR = "tests/golden"
GOLDEN_CHANGE_LOG = "docs/golden-changes.md"
PYTEST_NO_TESTS_COLLECTED = 5


def install_locked(session: nox.Session, *extra_groups: str) -> None:
    """Install the project, its dev group and any extra groups into the venv from ``uv.lock``.

    Args:
        session: The running nox session.
        extra_groups: Further dependency groups to install, e.g. ``integration`` (pybatfish).
    """
    group_args = [arg for group in ("dev", *extra_groups) for arg in ("--group", group)]
    session.run_install(
        "uv",
        "sync",
        "--locked",
        *group_args,
        env={"UV_PROJECT_ENVIRONMENT": session.virtualenv.location},
        external=True,
    )


@nox.session(python=PYTHON)
def lint(session: nox.Session) -> None:
    """Run ruff lint and the ruff format check.

    Args:
        session: The running nox session.
    """
    install_locked(session)
    session.run("ruff", "check", ".")
    session.run("ruff", "format", "--check", ".")


@nox.session(python=PYTHON)
def typecheck(session: nox.Session) -> None:
    """Run mypy in strict mode on ``changetwin/``, ``api/`` and ``ml/``.

    Args:
        session: The running nox session.
    """
    install_locked(session)
    session.run("mypy", *PYTHON_TARGETS)


@nox.session(python=PYTHON)
def tests(session: nox.Session) -> None:
    """Run unit tests with branch coverage, then enforce one coverage threshold per package.

    The thresholds are 90% for ``changetwin/`` and ``ml/``, and 80% for ``api/``. Each is a separate
    ``coverage report --include`` call, so one package cannot hide the other. If a package has no
    measured data at all, ``coverage report`` exits with "No data to report" and the session fails.

    Args:
        session: The running nox session.
    """
    install_locked(session)
    session.run(
        "pytest",
        "-m",
        "not integration",
        "--cov",
        "--cov-branch",
        "--cov-report=term-missing",
        *session.posargs,
    )
    for package, threshold in COVERAGE_GATES:
        session.log(f"coverage gate: {package}/ must reach {threshold}% (lines and branches)")
        session.run(
            "coverage",
            "report",
            f"--include={package}/*",
            f"--fail-under={threshold}",
        )


@nox.session(python=PYTHON)
def security(session: nox.Session) -> None:
    """Run bandit, pip-audit on the locked dependencies, and gitleaks on the git history.

    gitleaks is an external binary. If it is not on PATH the session fails; it is never skipped.

    Args:
        session: The running nox session.
    """
    gitleaks = shutil.which("gitleaks")
    if gitleaks is None:
        session.error(
            "gitleaks is not installed or not on PATH. Install it (see CONTRIBUTING.md) "
            "and run again; "
            "the security session never skips it."
        )
    install_locked(session)
    session.run("bandit", "-c", "pyproject.toml", "-r", *PYTHON_TARGETS)
    with tempfile.TemporaryDirectory() as tmp:
        requirements = Path(tmp) / "requirements-locked.txt"
        session.run(
            "uv",
            "export",
            "--frozen",
            "--all-groups",
            "--no-emit-project",
            "--format",
            "requirements-txt",
            "--output-file",
            str(requirements),
            external=True,
            silent=True,
        )
        session.run(
            "pip-audit",
            "--requirement",
            str(requirements),
            "--require-hashes",
            "--disable-pip",
            "--strict",
            "--progress-spinner",
            "off",
        )
    session.run(gitleaks, "git", "--redact", "--no-banner", "--verbose", ".", external=True)


@nox.session(python=PYTHON)
def regression(session: nox.Session) -> None:
    """Compare every golden file in ``tests/golden/`` with freshly generated results (D6).

    The generator (``changetwin.golden``) runs the golden cases from their saved evidence under all
    three workflows, offline, and the session fails on a malformed golden file, any byte
    difference, a missing golden file or a ``*.json`` file the generator does not produce.

    Args:
        session: The running nox session.
    """
    install_locked(session)
    session.run("python", "-m", "changetwin.golden", "check", GOLDEN_DIR)


@nox.session(python=False)
def web(session: nox.Session) -> None:
    """Install, lint, type check and test the ``web/`` app with npm.

    Until the app exists (Phase 0 task 5) the session fails with a clear message instead of
    skipping.

    Args:
        session: The running nox session.
    """
    if not (WEB_DIR / "package.json").is_file():
        session.error(
            "web/ app not created yet; arrives in Phase 0 task 5 (web/package.json is missing)"
        )
    npm = shutil.which("npm")
    if npm is None:
        session.error("npm is not installed or not on PATH; install Node.js 26 LTS (ADR 0002)")
    session.chdir(WEB_DIR)
    session.run(npm, "ci", external=True)
    session.run(npm, "run", "lint", external=True)
    session.run(npm, "run", "typecheck", external=True)
    session.run(npm, "test", external=True)


@nox.session(python=False)
def verify(session: nox.Session) -> None:
    """Run every local quality gate: lint, typecheck, tests, security, regression and web.

    Args:
        session: The running nox session.
    """
    for name in ("lint", "typecheck", "tests", "security", "regression", "web"):
        session.notify(name)


@nox.session(python=PYTHON)
def integration(session: nox.Session) -> None:
    """Run the tests marked ``integration`` (they need a running Batfish service).

    Installs the ``integration`` dependency group (pybatfish) on top of ``dev``. If pytest
    collects no integration tests (exit code 5), the session fails with a clear message.

    Args:
        session: The running nox session.
    """
    install_locked(session, "integration")
    try:
        session.run("pytest", "-m", "integration", *session.posargs)
    except CommandFailed as exc:
        if exc.return_code == PYTEST_NO_TESTS_COLLECTED:
            session.error(
                "integration: no tests marked 'integration' were collected; "
                "they arrive with the local Batfish in Phase 0 task 7"
            )
        raise


def _parse_reason(posargs: list[str]) -> str | None:
    """Return the ``--reason`` value from the session arguments, or ``None`` if it is missing.

    Args:
        posargs: The arguments given after ``--`` on the nox command line.

    Returns:
        The reason text, or ``None`` when no non-empty ``--reason`` was given.
    """
    parser = argparse.ArgumentParser(
        prog="nox -s update-golden --", add_help=False, exit_on_error=False
    )
    parser.add_argument("--reason")
    try:
        known, _ = parser.parse_known_args(posargs)
    except argparse.ArgumentError:
        return None
    reason: str | None = known.reason
    if reason is None or not reason.strip():
        return None
    return reason


@nox.session(name="update-golden", python=PYTHON)
def update_golden(session: nox.Session) -> None:
    """Regenerate the golden files and record why they changed.

    Usage: ``nox -s update-golden -- --reason "<why>"``. Without a non-empty reason the session
    refuses to run. The generator checks the reason again before writing anything, rewrites
    ``tests/golden/`` from the saved evidence and appends the reason to
    ``docs/golden-changes.md`` marked "user approval: pending". Golden files change only with the
    user's approval (CLAUDE.md).

    Args:
        session: The running nox session.
    """
    reason = _parse_reason(list(session.posargs))
    if reason is None:
        session.error(
            "update-golden refuses to run without a reason: "
            'nox -s update-golden -- --reason "<why>"'
        )
    install_locked(session)
    session.run(
        "python",
        "-m",
        "changetwin.golden",
        "update",
        GOLDEN_DIR,
        "--reason",
        reason,
        "--log",
        GOLDEN_CHANGE_LOG,
    )
