"""Architecture tests: import boundaries and banned calls, checked with :mod:`ast`.

The rules are data, so later phases extend them by adding rows, not code:

- :data:`IMPORT_BOUNDARIES`: a package must not import certain top-level modules. An exception is
  allowed only for a file named in :data:`IMPORT_EXCEPTIONS` (M2's
  ``changetwin/batfish_client.py`` for ``pybatfish``).
- :data:`ALLOWED_IMPORTS_ONLY`: a file may import only the listed modules plus the standard library.
- :data:`ALLOWED_CHANGETWIN_MODULES`: the only ``changetwin`` modules a package may import (``api/``
  uses the formats and errors, never engine internals), plus :data:`EXTRA_CHANGETWIN_MODULES` for
  one named file (``api/runner.py`` drives the pipeline from Phase 3 task 9).
- :data:`BANNED_CALLS`: calls that must never appear in the listed packages.
- :data:`FORBIDDEN_PATH_SEGMENTS`: folder names a package must not name in a string literal (so
  ``ml/`` cannot open ``cases/``, where case specs and, from Phase 4, label sheets live).
- :data:`JOBLIB_LOAD_ALLOWED`: the only files that may call ``joblib.load`` (it unpickles); each
  must check the model's SHA-256 first (CLAUDE.md, security rules).

Each checker also runs on small bad snippets, so a broken checker cannot pass silently.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]

IMPORT_BOUNDARIES: dict[str, frozenset[str]] = {
    "changetwin": frozenset({"api", "web", "tools", "ml", "pybatfish"}),
    "ml": frozenset({"api", "web", "tools", "pybatfish"}),
    "api": frozenset({"ml", "web", "tools", "pybatfish"}),
}
"""Package folder -> top-level modules it must not import."""

ALLOWED_CHANGETWIN_MODULES: dict[str, frozenset[str]] = {
    "api": frozenset({"changetwin.schema", "changetwin.errors"}),
}
"""Package folder -> the only ``changetwin`` modules it may import (Phase 2 task 7)."""

EXTRA_CHANGETWIN_MODULES: dict[str, frozenset[str]] = {
    # Phase 3 task 9: the one API file that drives the engine, through the pipeline's public entry
    # points, exactly as the command line does (load_case_folder, run_case, BatfishSource,
    # write_results; compose_image and read_git_commit for the result stamp).
    "api/runner.py": frozenset(
        {"changetwin.pipeline", "changetwin.batfish_client", "changetwin.cli"}
    ),
}
"""File -> more ``changetwin`` modules that one file may import on top of its package's list."""

IMPORT_EXCEPTIONS: dict[str, frozenset[str]] = {
    # The M2 edge; tests/unit/test_batfish_client.py checks the imports sit in its edge functions.
    "pybatfish": frozenset({"changetwin/batfish_client.py"}),
}
"""Forbidden module -> repository-relative files that may still import it."""

ALLOWED_IMPORTS_ONLY: dict[str, frozenset[str]] = {
    "changetwin/schema.py": frozenset({"pydantic", "yaml", "changetwin.errors"}),
    "changetwin/masking.py": frozenset(),
    "changetwin/inventory.py": frozenset({"changetwin.errors", "changetwin.schema"}),
    "changetwin/dependency.py": frozenset({"networkx", "changetwin.errors", "changetwin.schema"}),
    "changetwin/acl_lint.py": frozenset(
        {"pydantic", "changetwin.errors", "changetwin.ios_blocks", "changetwin.schema"}
    ),
    "changetwin/hint_facts.py": frozenset(
        {"changetwin.errors", "changetwin.inventory", "changetwin.ios_blocks", "changetwin.schema"}
    ),
    "changetwin/root_cause.py": frozenset(
        {
            "pydantic",
            "changetwin.batfish_client",
            "changetwin.errors",
            "changetwin.gate",
            "changetwin.ios_blocks",
            "changetwin.schema",
            "changetwin.verdict",
        }
    ),
}
"""File -> the only non-standard-library modules it may import."""

SCANNED_PACKAGES: tuple[str, ...] = ("changetwin", "api", "ml")
"""Packages checked for banned calls."""

FORBIDDEN_PATH_SEGMENTS: dict[str, frozenset[str]] = {
    "ml": frozenset({"cases"}),
}
"""Package folder -> path segments its string literals must not contain (docstrings aside)."""

JOBLIB_LOAD_ALLOWED: frozenset[str] = frozenset({"ml/train.py"})
"""Files that may call ``joblib.load``; ``changetwin/ranking.py`` joins in Phase 4."""

CHANGETWIN_LAYERS: tuple[frozenset[str], ...] = (
    frozenset({"errors", "schema", "masking"}),  # formats and shared helpers
    frozenset(  # M1 input and inventory, plus the M4/M5 leaf modules that use only the formats
        {
            "ios_blocks",
            "inventory",
            "dependency",
            "change_type",
            "acl_lint",
            "features",
            "hint_facts",
        }
    ),
    frozenset({"batfish_client"}),  # M2
    frozenset({"gate", "verdict", "root_cause"}),  # M3 engine
    frozenset({"pipeline"}),  # M3: runs a case end to end
    frozenset({"cli", "golden"}),  # M3 command line and M5 golden generator, on top
)
"""``changetwin`` modules by layer (M1 -> M2 -> M3): each imports only its own or lower layers."""

PATH_SEPARATORS = re.compile(r"[/\\]")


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


def changetwin_module_findings(source: str, file: str, allowed: frozenset[str]) -> list[Finding]:
    """Flag every ``changetwin`` module imported by ``file`` that is not in ``allowed``.

    ``from changetwin import x`` counts as importing ``changetwin.x``; a bare ``import changetwin``
    is flagged, because it gives access to every module.
    """
    modules: list[tuple[int, str]] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "changetwin":
            modules.extend((node.lineno, f"changetwin.{alias.name}") for alias in node.names)
    plain = [(line, module) for line, module in imported_modules(tree) if module != "changetwin"]
    bare = [
        (node.lineno, alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "changetwin"
    ]
    return [
        Finding(file, line, f"imports '{module}', not in its allowed list")
        for line, module in [*modules, *plain, *bare]
        if _top(module) == "changetwin" and module not in allowed
    ]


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


def _docstring_ids(tree: ast.AST) -> set[int]:
    """Return the ids of the docstring constants of the module, its classes and functions."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            ids.add(id(node.body[0].value))
    return ids


def forbidden_path_findings(source: str, file: str, segments: frozenset[str]) -> list[Finding]:
    tree = ast.parse(source)
    docstrings = _docstring_ids(tree)
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            parts = {part.strip() for part in PATH_SEPARATORS.split(node.value)}
            findings.extend(
                Finding(file, node.lineno, f"names the '{segment}' folder")
                for segment in sorted(parts & segments)
            )
    return findings


def joblib_load_findings(source: str, file: str) -> list[Finding]:
    if file in JOBLIB_LOAD_ALLOWED:
        return []
    findings = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and _dotted(node.func) == "joblib.load":
            findings.append(Finding(file, node.lineno, "calls joblib.load outside allowed files"))
        elif isinstance(node, ast.ImportFrom) and node.module == "joblib":
            findings.extend(
                Finding(file, node.lineno, "imports joblib.load outside the allowed files")
                for alias in node.names
                if alias.name in {"load", "*"}
            )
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


@pytest.mark.parametrize("package", sorted(ALLOWED_CHANGETWIN_MODULES))
def test_allowed_changetwin_modules(package: str) -> None:
    files = python_files(package)
    assert files, f"{package}/ has no Python files"
    findings = [
        finding
        for path in files
        for finding in changetwin_module_findings(
            path.read_text(encoding="utf-8"),
            rel(path),
            ALLOWED_CHANGETWIN_MODULES[package]
            | EXTRA_CHANGETWIN_MODULES.get(rel(path), frozenset()),
        )
    ]
    assert not findings, "\n".join(map(str, findings))


def test_extra_changetwin_modules_name_existing_files() -> None:
    for file in EXTRA_CHANGETWIN_MODULES:
        assert (ROOT / file).is_file(), file


@pytest.mark.parametrize("file", ["api/app.py", "api/upload.py", "api/jobs.py", "api/store.py"])
def test_only_the_runner_drives_the_engine(file: str) -> None:
    source = (ROOT / file).read_text(encoding="utf-8")
    assert not changetwin_module_findings(source, file, ALLOWED_CHANGETWIN_MODULES["api"])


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


@pytest.mark.parametrize("package", sorted(FORBIDDEN_PATH_SEGMENTS))
def test_no_forbidden_paths(package: str) -> None:
    files = python_files(package)
    assert files, f"{package}/ has no Python files"
    findings = [
        finding
        for path in files
        for finding in forbidden_path_findings(
            path.read_text(encoding="utf-8"), rel(path), FORBIDDEN_PATH_SEGMENTS[package]
        )
    ]
    assert not findings, "\n".join(map(str, findings))


@pytest.mark.parametrize("package", SCANNED_PACKAGES)
def test_joblib_load_only_in_allowed_files(package: str) -> None:
    findings = [
        finding
        for path in python_files(package)
        for finding in joblib_load_findings(path.read_text(encoding="utf-8"), rel(path))
    ]
    assert not findings, "\n".join(map(str, findings))


def _layer_of(module: str) -> int | None:
    for index, layer in enumerate(CHANGETWIN_LAYERS):
        if module in layer:
            return index
    return None


def layer_findings(source: str, file: str, module: str) -> list[Finding]:
    """Flag every ``changetwin`` module ``file`` imports from a higher layer (or no layer)."""
    own = _layer_of(module)
    findings: list[Finding] = []
    tree = ast.parse(source)
    imported = list(imported_modules(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "changetwin":
            imported.extend((node.lineno, f"changetwin.{alias.name}") for alias in node.names)
    for line, name in imported:
        parts = name.split(".")
        if parts[0] != "changetwin" or len(parts) < 2:  # noqa: PLR2004
            continue
        target = _layer_of(parts[1])
        if own is None or target is None or target > own:
            findings.append(Finding(file, line, f"imports '{name}' from a higher or unknown layer"))
    return findings


def test_every_changetwin_module_has_a_layer() -> None:
    modules = {path.stem for path in (ROOT / "changetwin").glob("*.py")} - {"__init__"}
    placed = set().union(*CHANGETWIN_LAYERS)
    assert modules == placed, (
        f"unplaced: {sorted(modules - placed)}; gone: {sorted(placed - modules)}"
    )


def test_changetwin_layers_point_down() -> None:
    findings = [
        finding
        for path in sorted((ROOT / "changetwin").glob("*.py"))
        if path.stem != "__init__"
        for finding in layer_findings(path.read_text(encoding="utf-8"), rel(path), path.stem)
    ]
    assert not findings, "\n".join(map(str, findings))


@pytest.mark.parametrize(
    ("module", "snippet"),
    [
        ("batfish_client", "from changetwin.gate import gate_rule\n"),
        ("gate", "from changetwin import pipeline\n"),
        ("pipeline", "import changetwin.cli\n"),
        ("inventory", "from changetwin.batfish_client import Flow\n"),
        ("unplaced", "from changetwin.errors import ChangeTwinError\n"),
        ("gate", "from changetwin.unknown import x\n"),
    ],
)
def test_layer_checker_catches(module: str, snippet: str) -> None:
    assert layer_findings(snippet, "x.py", module)


def test_layer_checker_allows_down_and_sideways() -> None:
    snippet = "from changetwin.gate import x\nfrom changetwin import verdict, errors\nimport os\n"
    assert layer_findings(snippet, "x.py", "root_cause") == []


def test_exception_lists_name_real_files() -> None:
    for module, files in IMPORT_EXCEPTIONS.items():
        for file in files:
            assert (ROOT / file).is_file(), f"exception for {module} names a missing file: {file}"
    for file in JOBLIB_LOAD_ALLOWED:
        assert (ROOT / file).is_file(), f"JOBLIB_LOAD_ALLOWED names a missing file: {file}"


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


@pytest.mark.parametrize(
    "snippet",
    [
        "import api",
        "from tools.export_schemas import main",
        "import web",
        "from pybatfish.client.session import Session",
    ],
)
def test_import_boundary_checker_catches_ml(snippet: str) -> None:
    assert import_boundary_findings(snippet, "ml/x.py", "ml")


@pytest.mark.parametrize(
    "snippet",
    [
        "import ml.train",
        "from tools.evidence import main",
        "from pybatfish.client.session import Session",
        "import web",
    ],
)
def test_import_boundary_checker_catches_api(snippet: str) -> None:
    assert import_boundary_findings(snippet, "api/x.py", "api")


@pytest.mark.parametrize(
    ("snippet", "bad"),
    [
        ("from changetwin.schema import Result", False),
        ("from changetwin.errors import ChangeTwinError", False),
        ("import changetwin.schema", False),
        ("from changetwin import schema, errors", False),
        ("import fastapi\nfrom api.store import ResultStore", False),
        ("import changetwin", True),
        ("from changetwin.golden import load_golden_dir", True),
        ("from changetwin import gate", True),
        ("import changetwin.batfish_client", True),
        ("import importlib\nimportlib.import_module('changetwin.pipeline')", True),
    ],
)
def test_changetwin_module_checker(snippet: str, bad: bool) -> None:
    allowed = ALLOWED_CHANGETWIN_MODULES["api"]
    assert bool(changetwin_module_findings(snippet, "api/x.py", allowed)) is bad


def test_import_boundary_checker_lets_ml_use_changetwin() -> None:
    snippet = "from changetwin.schema import Priority\nimport sklearn"
    assert not import_boundary_findings(snippet, "ml/x.py", "ml")


@pytest.mark.parametrize(
    "snippet",
    [
        "Path('cases')",
        "ROOT / 'cases' / 'demo'",
        "open('cases/demo/case1/case.yaml')",
        r"Path('..\\cases\\T1')",
        "x = f'{root}/cases/{group}'",
        "def f():\n    '''Docstring.'''\n    return Path('cases/T1')",
    ],
)
def test_forbidden_path_checker_catches(snippet: str) -> None:
    assert forbidden_path_findings(snippet, "ml/x.py", frozenset({"cases"}))


@pytest.mark.parametrize(
    "snippet",
    [
        "'''Never reads cases/ (module docstring).'''",
        "def f():\n    '''Never writes under cases/.'''",
        "class C:\n    '''Rows are not cases/.'''",
        "logger.info('test cases are fine as words')",
        "Path('showcases/x')",
        "Path('ml/models')",
    ],
)
def test_forbidden_path_checker_allows(snippet: str) -> None:
    assert not forbidden_path_findings(snippet, "ml/x.py", frozenset({"cases"}))


@pytest.mark.parametrize(
    "snippet",
    ["joblib.load(path)", "from joblib import load", "from joblib import *"],
)
def test_joblib_load_checker_catches(snippet: str) -> None:
    assert joblib_load_findings(snippet, "changetwin/x.py")


@pytest.mark.parametrize(
    ("snippet", "file"),
    [
        ("joblib.load(path)", "ml/train.py"),
        ("joblib.dump(model, path)", "ml/x.py"),
        ("from joblib import dump", "ml/x.py"),
    ],
)
def test_joblib_load_checker_allows(snippet: str, file: str) -> None:
    assert not joblib_load_findings(snippet, file)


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


MASKING_FORBIDDEN_TOPS: tuple[str, ...] = ("tools", "api", "web", "ml", "pybatfish")
"""What ``changetwin/masking.py`` must never import (PHASE-2 task 3); it stays stdlib-only."""


def test_masking_imports_only_the_standard_library() -> None:
    file = "changetwin/masking.py"
    source = (ROOT / file).read_text(encoding="utf-8")
    tops = {_top(module) for _, module in imported_modules(ast.parse(source))}
    assert not tops & set(MASKING_FORBIDDEN_TOPS), sorted(tops & set(MASKING_FORBIDDEN_TOPS))
    assert not allowed_only_findings(source, file, ALLOWED_IMPORTS_ONLY[file])


@pytest.mark.parametrize("top", MASKING_FORBIDDEN_TOPS)
def test_allowed_only_checker_catches_masking_importing(top: str) -> None:
    allowed = ALLOWED_IMPORTS_ONLY["changetwin/masking.py"]
    for snippet in (f"import {top}", f"from {top}.x import y", f"__import__('{top}')"):
        assert allowed_only_findings(snippet, "changetwin/masking.py", allowed), snippet


def test_finding_text() -> None:
    assert str(Finding("changetwin/x.py", 3, "eval()")) == "changetwin/x.py:3: eval()"
