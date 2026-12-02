"""Experiment 2: does ``parseWarning.Line`` equal the 1-based line number in the file?

M1's block parser numbers lines from 1 (PROJECT_SPEC section 6) and C3 maps each Batfish warning
to a block by that number, so the two must agree. The fixture
``tests/integration/fixtures/experiments/lines/`` is T1's ``edge.cfg`` with a multi-line banner, a
blank line and five flagged lines from experiment 1 at known places (global, interface, ACL, end
of file, and ``ip inspect``, which experiment 1 showed is reported on the *next* line).

The script loads the fixture twice: as committed (LF line endings) and as a CRLF copy written to a
temporary folder. For every warning it checks that the file line at ``Line`` (1-based) contains
``Text`` (:func:`check_warning_lines`), and for every probe it finds the warning's line relative
to the probe (:func:`probe_offsets`).

Example:
    uv run --group integration python -m tools.experiments.exp2_line_numbers
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.experiments.common import (
    GUEST_IN_FIRST_LINE,
    Edit,
    FixtureSpec,
    fixture_dir,
    format_table,
    line_number_of,
    load_snapshot,
    read_t1_configs,
    records,
    render_fixture,
    run_main,
)

__all__ = [
    "FIXTURE",
    "FOREIGN_FIXTURE",
    "PROBES",
    "LineCheck",
    "check_warning_lines",
    "main",
    "probe_offsets",
    "render_fixture_text",
    "run_variant",
    "to_crlf",
]

LOGGER = logging.getLogger("changetwin.tools.experiments.exp2")

FIXTURE_NAME = "lines"
FILE_NAME = "edge.cfg"

GLOBAL_PROBE = "access-list compiled"
BLOCK_END_PROBE = "ip admission GUEST_AUTH"
INTERFACE_PROBE = "ip ospf lls disable"
ACL_PROBE = "5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG"
NEXT_LINE_PROBE = "ip inspect GUEST_FW in"
LAST_PROBE = "ip route profile"

PROBES: tuple[str, ...] = (
    GLOBAL_PROBE,
    BLOCK_END_PROBE,
    INTERFACE_PROBE,
    ACL_PROBE,
    NEXT_LINE_PROBE,
    LAST_PROBE,
)
"""The flagged lines placed in the fixture, in file order."""

FOREIGN_FIXTURE_NAME = "acl_foreign_line"
FOREIGN_FIXTURE = FixtureSpec(
    FOREIGN_FIXTURE_NAME,
    "edge.cfg with an interface command (`ip ospf lls disable`) as the first line of GUEST_IN.",
    (Edit(FILE_NAME, "insert_before", GUEST_IN_FIRST_LINE, (f" {INTERFACE_PROBE}",)),),
)
"""Reproduces a first run whose fixture had a bug: a non-ACL line inside an ACL."""

FIXTURE = FixtureSpec(
    FIXTURE_NAME,
    "edge.cfg with a banner, a blank line and six flagged lines at known places.",
    (
        Edit(
            FILE_NAME,
            "insert_after",
            "hostname edge",
            (
                "!",
                "banner motd ^C",
                "ChangeTwin lab network T1",
                "Fictional, lab use only",
                "^C",
                "",
            ),
        ),
        Edit(FILE_NAME, "insert_before", "interface Loopback0", (GLOBAL_PROBE, "!")),
        Edit(
            FILE_NAME,
            "insert_after",
            " ip address 10.1.250.1 255.255.255.255",
            (f" {BLOCK_END_PROBE}",),
        ),
        Edit(FILE_NAME, "insert_after", " ip access-group GUEST_IN in", (f" {INTERFACE_PROBE}",)),
        Edit(FILE_NAME, "insert_before", GUEST_IN_FIRST_LINE, (f" {ACL_PROBE}",)),
        Edit(FILE_NAME, "insert_after", " ip access-group PRINTER_IN in", (f" {NEXT_LINE_PROBE}",)),
        Edit(FILE_NAME, "insert_before", "end", (LAST_PROBE, "!")),
    ),
)


@dataclass(frozen=True)
class LineCheck:
    """One ``parseWarning`` row compared with the file.

    Attributes:
        line: ``parseWarning.Line`` as returned.
        text: ``parseWarning.Text`` as returned.
        file_text: The file's line at that 1-based number (stripped), or ``""`` if out of range.
        matches: True when ``text`` is contained in ``file_text``.
    """

    line: int
    text: str
    file_text: str
    matches: bool


def render_fixture_text(base: Mapping[str, str] | None = None) -> str:
    """Return the fixture's ``edge.cfg`` as rendered from T1 (pure apart from reading T1).

    Args:
        base: The T1 config texts; ``None`` reads ``networks/T1/configs``.

    Returns:
        The file text.
    """
    return render_fixture(FIXTURE, read_t1_configs() if base is None else base)[FILE_NAME]


def to_crlf(text: str) -> str:
    """Return ``text`` with every line ending changed to CRLF (pure).

    Args:
        text: LF text.

    Returns:
        The same lines joined with ``\\r\\n``, ending with ``\\r\\n``.
    """
    return "".join(f"{line}\r\n" for line in text.splitlines())


def check_warning_lines(text: str, warnings: Sequence[Mapping[str, object]]) -> list[LineCheck]:
    """Compare each warning's ``Line`` and ``Text`` with the file, taking ``Line`` as 1-based.

    Args:
        text: The file text.
        warnings: ``parseWarning`` rows for this file.

    Returns:
        One check per warning, in the order given.
    """
    lines = text.splitlines()
    checks: list[LineCheck] = []
    for row in warnings:
        number = int(str(row["Line"]))
        warned = str(row["Text"]).strip()
        file_text = lines[number - 1].strip() if 1 <= number <= len(lines) else ""
        checks.append(LineCheck(number, warned, file_text, bool(warned) and warned in file_text))
    return checks


def probe_offsets(text: str, warning_lines: Sequence[int]) -> dict[str, int | None]:
    """For each probe, the offset from its 1-based line to the nearest warning at or after it.

    0 means the warning is on the probe's own line, 1 the next line. ``None`` means no warning
    within the two lines from the probe onwards.

    Args:
        text: The file text.
        warning_lines: The ``Line`` values of the file's warnings.

    Returns:
        Probe text to offset.
    """
    result: dict[str, int | None] = {}
    for probe in PROBES:
        start = line_number_of(text, probe)
        offsets = [line - start for line in warning_lines if 0 <= line - start <= 1]
        result[probe] = min(offsets) if offsets else None
    return result


def run_variant(session: Any, snapshot_dir: Path, name: str) -> tuple[str, list[dict[str, object]]]:
    """Load one variant and return its file text and its ``parseWarning`` rows.

    Args:
        session: A pybatfish session.
        snapshot_dir: The snapshot folder.
        name: The snapshot name.

    Returns:
        The file text (read in binary-safe newline mode) and the warning rows.
    """
    load_snapshot(session, snapshot_dir, name)
    text = (snapshot_dir / "configs" / FILE_NAME).read_bytes().decode("utf-8")
    rows = records(session.q.parseWarning().answer().frame())
    return text, rows


def _guest_in_r2_detail(session: Any) -> str:
    """Ask ``testFilters`` what GUEST_IN does with an R2 packet (guest to the internet host, http).

    Args:
        session: A pybatfish session with the foreign-line snapshot loaded.

    Returns:
        ``Action | Line_Content`` as Batfish returned them.
    """
    from pybatfish.datamodel.flow import HeaderConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps="10.1.10.10", dstIps="198.51.100.10", ipProtocols=["tcp"], dstPorts="80"
    )
    rows = records(
        session.q.testFilters(headers=headers, nodes="edge", filters="GUEST_IN").answer().frame()
    )
    return "; ".join(f"testFilters R2: {row['Action']} | {row['Line_Content']}" for row in rows)


def run(session: Any, args: argparse.Namespace) -> int:
    """Run experiment 2 on the LF fixture and on a CRLF copy, and log the comparison.

    Args:
        session: A pybatfish session.
        args: The parsed arguments (unused).

    Returns:
        0 if every warning matched its 1-based file line, 1 otherwise.
    """
    del args
    lf_dir = fixture_dir(FIXTURE_NAME)
    ok = True
    with tempfile.TemporaryDirectory(prefix="exp2-crlf-") as tmp:
        crlf_dir = Path(tmp) / "snapshot"
        (crlf_dir / "configs").mkdir(parents=True)
        lf_text = (lf_dir / "configs" / FILE_NAME).read_text(encoding="utf-8")
        (crlf_dir / "configs" / FILE_NAME).write_bytes(to_crlf(lf_text).encode("utf-8"))
        for label, folder in (("LF", lf_dir), ("CRLF", crlf_dir)):
            text, rows = run_variant(session, folder, f"exp2-lines-{label.lower()}")
            checks = check_warning_lines(text, rows)
            LOGGER.info(
                "%s parseWarning vs file:\n%s",
                label,
                format_table(
                    [
                        {
                            "Line": c.line,
                            "Text": c.text,
                            "File line (1-based)": c.file_text,
                            "Match": c.matches,
                        }
                        for c in checks
                    ]
                ),
            )
            LOGGER.info(
                "%s probe offsets: %s", label, probe_offsets(text, [c.line for c in checks])
            )
            ok = ok and all(c.matches for c in checks)
    text, rows = run_variant(session, fixture_dir(FOREIGN_FIXTURE_NAME), "exp2-acl-foreign")
    LOGGER.info(
        "%s parseWarning:\n%s",
        FOREIGN_FIXTURE_NAME,
        format_table(
            [
                {"Line": c.line, "Text": c.text, "Match": c.matches}
                for c in check_warning_lines(text, rows)
            ]
        ),
    )
    LOGGER.info("%s %s", FOREIGN_FIXTURE_NAME, _guest_in_r2_detail(session))
    LOGGER.info("every warning matched its 1-based line: %s", ok)
    return 0 if ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run experiment 2 from the command line.

    Args:
        argv: The arguments without the program name.

    Returns:
        The exit code.
    """
    return run_main(__doc__ or "", run, argv)


if __name__ == "__main__":
    sys.exit(main())
