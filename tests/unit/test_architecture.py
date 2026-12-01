"""Architecture tests: import boundaries and banned calls, checked with :mod:`ast`.

The rules are data, so later phases extend them by adding rows, not code:

- :data:`IMPORT_BOUNDARIES`: a package must not import certain top-level modules. An exception is
  allowed only for a file named in :data:`IMPORT_EXCEPTIONS` (empty for now; M2's
  ``changetwin/batfish_client.py`` is the expected first entry for ``pybatfish``).
- :data:`ALLOWED_IMPORTS_ONLY`: a file may import only the listed modules plus the standard library.
- :data:`BANNED_CALLS`: calls that must never appear in the listed packages.

Each checker also runs on small bad snippets, so a broken checker cannot pass silently.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]

IMPORT_BOUNDARIES: dict[str, frozenset[str]] = {
    "changetwin": frozenset({"api", "web", "tools", "pybatfish"}),
}
"""Package folder -> top-level modules it must not import."""

IMPORT_EXCEPTIONS: dict[str, frozenset[str]] = {
    "pybatfish": frozenset(),
}
"""Forbidden module -> repository-relative files that may still import it."""

ALLOWED_IMPORTS_ONLY: dict[str, frozenset[str]] = {
    "changetwin/schema.py": frozenset({"pydantic", "yaml", "changetwin.errors"}),
}
"""File -> the only non-standard-library modules it may import."""

SCANNED_PACKAGES: tuple[str, ...] = ("changetwin", "api")
"""Packages checked for banned calls."""


@dataclass(frozen=True)
class Finding:
    """One rule violation: where it is and what it is."""

    file: str
    line: int
    what: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.what}"


def _dotted(node: ast.expr) -> str:
    """Return ``a.b.c`` for a Name/Attribute chain, or ``""``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def imported_modules(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """Yield ``(line, module)`` for every import, including ``__import__``/``import_module``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                yield node.lineno, node.module
        elif (
            isinstance(node, ast.Call)
            and _dotted(node.func)
            in {
                "__import__",
                "importlib.import_module",
                "import_module",
            }
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            yield node.lineno, str(node.args[0].value)


def _shell_true(call: ast.Call) -> bool:
    return any(
        kw.arg == "shell" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False)
        for kw in call.keywords
    )


BANNED_CALLS: dict[str, Callable[[ast.Call], bool]] = {
    "eval()": lambda call: _dotted(call.func) in {"eval", "builtins.eval"},
    "exec()": lambda call: _dotted(call.func) in {"exec", "builtins.exec"},
    "compile()": lambda call: _dotted(call.func) in {"compile", "builtins.compile"},
    "print()": lambda call: _dotted(call.func) in {"print", "builtins.print"},
    "yaml.load() (use yaml.safe_load)": lambda call: (
        _dotted(call.func)
        in {
            "yaml.load",
            "yaml.load_all",
            "yaml.unsafe_load",
            "yaml.full_load",
            "yaml.full_load_all",
        }
    ),
    "subprocess with shell=True": lambda call: (
        _dotted(call.func).startswith("subprocess.") and _shell_true(call)
    ),
    "os.system()/os.popen()": lambda call: _dotted(call.func) in {"os.system", "os.popen"},
    "pickle/marshal load": lambda call: (
        _dotted(call.func).split(".")[0] in {"pickle", "cPickle", "marshal", "dill", "shelve"}
    ),
}
"""Name -> predicate on an :class:`ast.Call` node."""

BANNED_IMPORTS: frozenset[str] = frozenset({"pickle", "cPickle", "marshal", "dill", "shelve"})
"""Modules that must not be imported at all in the scanned packages (unpickling risk)."""


def _top(module: str) -> str:
    return module.split(".", maxsplit=1)[0]


def import_boundary_findings(source: str, file: str, package: str) -> list[Finding]:
    forbidden = IMPORT_BOUNDARIES[package]
    findings = []
    for line, module in imported_modules(ast.parse(source)):
        top = _top(module)
        if top in forbidden and file not in IMPORT_EXCEPTIONS.get(top, frozenset()):
            findings.append(Finding(file, line, f"imports '{module}' ({package}/ must not)"))
    return findings


def allowed_only_findings(source: str, file: str, allowed: frozenset[str]) -> list[Finding]:
    findings = []
    for line, module in imported_modules(ast.parse(source)):
        if _top(module) in sys.stdlib_module_names or module == "__future__":
            continue
        if module in allowed or _top(module) in allowed:
            continue
        findings.append(Finding(file, line, f"imports '{module}', outside its allowed list"))
    return findings


def banned_call_findings(source: str, file: str) -> list[Finding]:
    tree = ast.parse(source)
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            findings.extend(
                Finding(file, node.lineno, name)
                for name, matches in BANNED_CALLS.items()
                if matches(node)
            )
    for line, module in imported_modules(tree):
        if _top(module) in BANNED_IMPORTS:
            findings.append(Finding(file, line, f"imports '{module}'"))
    return findings


def python_files(package: str) -> list[Path]:
    return sorted((ROOT / package).rglob("*.py"))


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- the real code


@pytest.mark.parametrize("package", sorted(IMPORT_BOUNDARIES))
def test_import_boundaries(package: str) -> None:
    files = python_files(package)
    assert files, f"{package}/ has no Python files"
    findings = [
        finding
        for path in files
        for finding in import_boundary_findings(
            path.read_text(encoding="utf-8"), rel(path), package
        )
    ]
    assert not findings, "\n".join(map(str, findings))


@pytest.mark.parametrize("file", sorted(ALLOWED_IMPORTS_ONLY))
def test_allowed_imports_only(file: str) -> None:
    source = (ROOT / file).read_text(encoding="utf-8")
    findings = allowed_only_findings(source, file, ALLOWED_IMPORTS_ONLY[file])
    assert not findings, "\n".join(map(str, findings))


@pytest.mark.parametrize("package", SCANNED_PACKAGES)
def test_no_banned_calls(package: str) -> None:
    files = python_files(package)
    assert files, f"{package}/ has no Python files"
    findings = [
        finding
        for path in files
        for finding in banned_call_findings(path.read_text(encoding="utf-8"), rel(path))
    ]
    assert not findings, "\n".join(map(str, findings))


def test_exception_lists_name_real_files() -> None:
    for module, files in IMPORT_EXCEPTIONS.items():
        for file in files:
            assert (ROOT / file).is_file(), f"exception for {module} names a missing file: {file}"


# ---------------------------------------------------------------- the checkers themselves


@pytest.mark.parametrize(
    "snippet",
    [
        "import api",
        "from api.routes import app",
        "import tools.export_schemas",
        "from pybatfish.client.session import Session",
        "import web",
        "__import__('pybatfish')",
        "import importlib\nimportlib.import_module('api')",
    ],
)
def test_import_boundary_checker_catches(snippet: str) -> None:
    assert import_boundary_findings(snippet, "changetwin/x.py", "changetwin")


def test_import_boundary_checker_honours_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(IMPORT_EXCEPTIONS, "pybatfish", frozenset({"changetwin/batfish_client.py"}))
    snippet = "from pybatfish.client.session import Session"
    assert not import_boundary_findings(snippet, "changetwin/batfish_client.py", "changetwin")
    assert import_boundary_findings(snippet, "changetwin/gate.py", "changetwin")


def test_import_boundary_checker_allows_own_package() -> None:
    assert not import_boundary_findings(
        "from changetwin.errors import SchemaError\nimport apix", "changetwin/x.py", "changetwin"
    )


@pytest.mark.parametrize(
    ("snippet", "bad"),
    [
        ("import json\nimport yaml\nfrom pydantic import BaseModel", False),
        ("from changetwin.errors import SchemaError", False),
        ("from __future__ import annotations", False),
        ("import numpy", True),
        ("from changetwin.golden import load_golden_dir", True),
        ("import requests", True),
    ],
)
def test_allowed_only_checker(snippet: str, bad: bool) -> None:
    allowed = ALLOWED_IMPORTS_ONLY["changetwin/schema.py"]
    assert bool(allowed_only_findings(snippet, "changetwin/schema.py", allowed)) is bad


@pytest.mark.parametrize(
    "snippet",
    [
        "eval('1')",
        "exec('x = 1')",
        "builtins.eval('1')",
        "compile('1', 'f', 'eval')",
        "print('hi')",
        "yaml.load(text)",
        "yaml.load(text, Loader=yaml.SafeLoader)",
        "yaml.unsafe_load(text)",
        "yaml.full_load(text)",
        "subprocess.run('ls', shell=True)",
        "subprocess.Popen(cmd, shell=flag)",
        "os.system('ls')",
        "pickle.loads(data)",
        "import pickle",
        "from marshal import loads",
    ],
)
def test_banned_call_checker_catches(snippet: str) -> None:
    assert banned_call_findings(snippet, "x.py")


@pytest.mark.parametrize(
    "snippet",
    [
        "yaml.safe_load(text)",
        "subprocess.run(['ls'], check=True)",
        "subprocess.run(['ls'], shell=False)",
        "sys.stdout.write('x')",
        "model.evaluate()",
        "logger.info('print me')",
    ],
)
def test_banned_call_checker_allows(snippet: str) -> None:
    assert not banned_call_findings(snippet, "x.py")


def test_finding_text() -> None:
    assert str(Finding("changetwin/x.py", 3, "eval()")) == "changetwin/x.py:3: eval()"
