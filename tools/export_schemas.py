"""Export the JSON Schemas of the data formats to ``docs/schemas/``, or check they are current.

The schemas come from the Pydantic models in :mod:`changetwin.schema`. The output is deterministic:
keys sorted, two-space indent, UTF-8, LF line endings and one trailing newline, so the committed
files change only when a model changes.

Example:
    Write the files::

        uv run python -m tools.export_schemas

    Check that the committed files equal a fresh export (exit code 1 if not)::

        uv run python -m tools.export_schemas --check
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from changetwin.schema import CaseSpec, Inventory, Result, RulesFile, json_schema

__all__ = [
    "DEFAULT_OUT_DIR",
    "EXIT_OK",
    "EXIT_STALE",
    "SCHEMA_MODELS",
    "build_schemas",
    "main",
    "render",
    "stale_files",
    "write_schemas",
]

DEFAULT_OUT_DIR = Path("docs/schemas")
"""Where the schema files live, relative to the repository root."""

SCHEMA_MODELS: Mapping[str, type[BaseModel]] = {
    "inventory.schema.json": Inventory,
    "rules.schema.json": RulesFile,
    "case.schema.json": CaseSpec,
    "result.schema.json": Result,
}
"""File name of each exported schema and the model it comes from."""

EXIT_OK = 0
EXIT_STALE = 1


def render(schema: Mapping[str, Any]) -> str:
    """Render one schema as deterministic JSON text.

    Args:
        schema: A JSON Schema as a mapping.

    Returns:
        The text: sorted keys, two-space indent, non-ASCII kept, one trailing newline.
    """
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build_schemas() -> dict[str, str]:
    """Build the text of every schema file.

    Returns:
        A mapping from file name to file text, in :data:`SCHEMA_MODELS` order.
    """
    return {name: render(json_schema(model)) for name, model in SCHEMA_MODELS.items()}


def stale_files(out_dir: Path, expected: Mapping[str, str]) -> list[str]:
    """List the schema files that are missing or differ from the expected text.

    Args:
        out_dir: The folder holding the committed schema files.
        expected: File name to expected text, from :func:`build_schemas`.

    Returns:
        The names of missing or different files, sorted.
    """
    stale: list[str] = []
    for name, text in expected.items():
        path = out_dir / name
        try:
            current = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            stale.append(name)
            continue
        if current != text:
            stale.append(name)
    return sorted(stale)


def write_schemas(out_dir: Path, schemas: Mapping[str, str]) -> None:
    """Write every schema file with LF line endings.

    Args:
        out_dir: The target folder; it must exist.
        schemas: File name to text, from :func:`build_schemas`.
    """
    for name, text in schemas.items():
        (out_dir / name).write_bytes(text.encode("utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        ``0`` when the files were written or are current, ``1`` when ``--check`` finds a stale or
        missing file (or the output folder does not exist).
    """
    parser = argparse.ArgumentParser(prog="python -m tools.export_schemas", description=__doc__)
    parser.add_argument("--check", action="store_true", help="only check; write nothing")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    if not out_dir.is_dir():
        sys.stderr.write(f"export_schemas: {out_dir.as_posix()} is not a folder\n")
        return EXIT_STALE
    schemas = build_schemas()
    if args.check:
        stale = stale_files(out_dir, schemas)
        if stale:
            sys.stderr.write(
                "export_schemas: out of date: "
                + ", ".join(stale)
                + "; run `uv run python -m tools.export_schemas` and commit the result\n"
            )
            return EXIT_STALE
        sys.stdout.write(f"export_schemas: {len(schemas)} schemas are current\n")
        return EXIT_OK
    write_schemas(out_dir, schemas)
    sys.stdout.write(f"export_schemas: wrote {len(schemas)} schemas to {out_dir.as_posix()}\n")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
