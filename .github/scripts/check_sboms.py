"""Check the CycloneDX SBOMs made by the CI ``sbom`` job against the lockfiles (ADR 0010).

An SBOM that is empty, in the wrong format or missing packages would still upload as an artifact and
look fine, so the job runs this check before the upload. It passes only when:

* both files are CycloneDX JSON with a ``specVersion``;
* the Python SBOM lists exactly one component per package in ``uv.lock``, except the project itself;
* the npm SBOM lists exactly one component per package in ``web/package-lock.json`` (the root entry
  ``""`` is the project itself and is not counted).

Usage::

    python -I .github/scripts/check_sboms.py PYTHON_SBOM NPM_SBOM UV_LOCK NPM_LOCK

Exit code 0 when every check passes, 1 when one fails (each failure is printed), 2 on wrong usage.
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any

PROJECT_NAME = "changetwin"
EXPECTED_ARGS = 4


def _components(sbom: dict[str, Any], label: str) -> tuple[list[str], int]:
    """Return the problems found in one SBOM and its component count.

    Args:
        sbom: The parsed CycloneDX JSON document.
        label: A short name for messages, such as ``"python"``.

    Returns:
        A list of problem messages (empty when the format is right) and the number of components.
    """
    problems: list[str] = []
    if sbom.get("bomFormat") != "CycloneDX":
        problems.append(f"{label}: bomFormat is {sbom.get('bomFormat')!r}, expected 'CycloneDX'")
    if not sbom.get("specVersion"):
        problems.append(f"{label}: specVersion is missing")
    components = sbom.get("components")
    if not isinstance(components, list):
        problems.append(f"{label}: components is missing or not a list")
        return problems, 0
    refs = [c.get("bom-ref") for c in components if isinstance(c, dict)]
    if len(set(refs)) != len(components):
        problems.append(f"{label}: components have missing or duplicate bom-ref values")
    return problems, len(components)


def uv_lock_package_count(lock_text: str) -> int:
    """Count the packages in ``uv.lock``, leaving out the project itself.

    Args:
        lock_text: The text of ``uv.lock``.

    Returns:
        The number of ``[[package]]`` entries whose name is not the project name.
    """
    lock = tomllib.loads(lock_text)
    return sum(1 for pkg in lock.get("package", []) if pkg.get("name") != PROJECT_NAME)


def npm_lock_package_count(lock: dict[str, Any]) -> int:
    """Count the packages in an npm lockfile (version 2 or 3), leaving out the root entry.

    Args:
        lock: The parsed ``package-lock.json``.

    Returns:
        The number of entries under ``packages`` other than ``""``.
    """
    return sum(1 for key in lock.get("packages", {}) if key)


def check(
    python_sbom: dict[str, Any],
    npm_sbom: dict[str, Any],
    uv_lock_text: str,
    npm_lock: dict[str, Any],
) -> list[str]:
    """Check both SBOMs against their lockfiles.

    Args:
        python_sbom: The Python CycloneDX document.
        npm_sbom: The npm CycloneDX document.
        uv_lock_text: The text of ``uv.lock``.
        npm_lock: The parsed ``web/package-lock.json``.

    Returns:
        Every problem found; an empty list means both SBOMs are complete.
    """
    problems, py_count = _components(python_sbom, "python")
    npm_problems, npm_count = _components(npm_sbom, "npm")
    problems.extend(npm_problems)
    want_py = uv_lock_package_count(uv_lock_text)
    if py_count != want_py:
        problems.append(f"python: {py_count} components, uv.lock has {want_py} packages")
    want_npm = npm_lock_package_count(npm_lock)
    if npm_count != want_npm:
        problems.append(f"npm: {npm_count} components, package-lock.json has {want_npm} packages")
    return problems


def main(argv: list[str]) -> int:
    """Run the check from the command line.

    Args:
        argv: The four file paths (without the program name).

    Returns:
        The process exit code.
    """
    if len(argv) != EXPECTED_ARGS:
        sys.stderr.write(__doc__ or "")
        return 2
    py_path, npm_path, uv_lock_path, npm_lock_path = (Path(a) for a in argv)
    problems = check(
        json.loads(py_path.read_text(encoding="utf-8")),
        json.loads(npm_path.read_text(encoding="utf-8")),
        uv_lock_path.read_text(encoding="utf-8"),
        json.loads(npm_lock_path.read_text(encoding="utf-8")),
    )
    for problem in problems:
        sys.stderr.write(f"check_sboms: {problem}\n")
    if problems:
        return 1
    sys.stdout.write("check_sboms: both SBOMs match their lockfiles\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
