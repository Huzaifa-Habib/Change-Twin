"""Unit tests for ``.github/scripts/check_sboms.py``, the CI SBOM completeness check (ADR 0010)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / ".github" / "scripts" / "check_sboms.py"

UV_LOCK = """
version = 1
requires-python = ">=3.12, <3.13"

[[package]]
name = "changetwin"
version = "0.0.0"

[[package]]
name = "pydantic"
version = "2.14.4"

[[package]]
name = "pyyaml"
version = "6.0.4"
"""

NPM_LOCK: dict[str, Any] = {
    "lockfileVersion": 3,
    "packages": {"": {"name": "web"}, "node_modules/react": {}, "node_modules/react-dom": {}},
}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_sboms", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    return _load()


def _sbom(names: list[str]) -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "components": [{"bom-ref": f"{n}@1", "name": n} for n in names],
    }


LOCKED_PACKAGES = 2  # pydantic and pyyaml; react and react-dom
USAGE_ERROR = 2


def test_counts_skip_project_and_root(mod: ModuleType) -> None:
    assert mod.uv_lock_package_count(UV_LOCK) == LOCKED_PACKAGES
    assert mod.npm_lock_package_count(NPM_LOCK) == LOCKED_PACKAGES


def test_complete_sboms_pass(mod: ModuleType) -> None:
    problems = mod.check(
        _sbom(["pydantic", "pyyaml"]), _sbom(["react", "react-dom"]), UV_LOCK, NPM_LOCK
    )
    assert problems == []


def test_missing_python_package_fails(mod: ModuleType) -> None:
    problems = mod.check(_sbom(["pydantic"]), _sbom(["react", "react-dom"]), UV_LOCK, NPM_LOCK)
    assert problems == ["python: 1 components, uv.lock has 2 packages"]


def test_missing_npm_package_fails(mod: ModuleType) -> None:
    problems = mod.check(_sbom(["pydantic", "pyyaml"]), _sbom(["react"]), UV_LOCK, NPM_LOCK)
    assert problems == ["npm: 1 components, package-lock.json has 2 packages"]


def test_wrong_format_and_missing_spec_fail(mod: ModuleType) -> None:
    bad = {"bomFormat": "SPDX", "components": [{"bom-ref": "a"}, {"bom-ref": "b"}]}
    problems = mod.check(bad, _sbom(["react", "react-dom"]), UV_LOCK, NPM_LOCK)
    assert "python: bomFormat is 'SPDX', expected 'CycloneDX'" in problems
    assert "python: specVersion is missing" in problems


def test_missing_components_fails(mod: ModuleType) -> None:
    bad = {"bomFormat": "CycloneDX", "specVersion": "1.5"}
    problems = mod.check(_sbom(["pydantic", "pyyaml"]), bad, UV_LOCK, NPM_LOCK)
    assert "npm: components is missing or not a list" in problems
    assert "npm: 0 components, package-lock.json has 2 packages" in problems


def test_duplicate_bom_refs_fail(mod: ModuleType) -> None:
    dup = _sbom(["pydantic", "pydantic"])
    problems = mod.check(dup, _sbom(["react", "react-dom"]), UV_LOCK, NPM_LOCK)
    assert problems == ["python: components have missing or duplicate bom-ref values"]


def test_main_exit_codes(mod: ModuleType, tmp_path: Path) -> None:
    py = tmp_path / "python.cdx.json"
    npm = tmp_path / "npm.cdx.json"
    uv_lock = tmp_path / "uv.lock"
    npm_lock = tmp_path / "package-lock.json"
    py.write_text(json.dumps(_sbom(["pydantic", "pyyaml"])), encoding="utf-8")
    npm.write_text(json.dumps(_sbom(["react", "react-dom"])), encoding="utf-8")
    uv_lock.write_text(UV_LOCK, encoding="utf-8")
    npm_lock.write_text(json.dumps(NPM_LOCK), encoding="utf-8")
    args = [str(py), str(npm), str(uv_lock), str(npm_lock)]
    assert mod.main(args) == 0
    npm.write_text(json.dumps(_sbom(["react"])), encoding="utf-8")
    assert mod.main(args) == 1
    assert mod.main(args[:2]) == USAGE_ERROR


def test_real_lockfiles_are_readable(mod: ModuleType) -> None:
    """The counters accept the committed lockfiles (guards against a lock format change)."""
    assert mod.uv_lock_package_count((REPO / "uv.lock").read_text(encoding="utf-8")) > 0
    web_lock = json.loads((REPO / "web" / "package-lock.json").read_text(encoding="utf-8"))
    assert mod.npm_lock_package_count(web_lock) > 0
