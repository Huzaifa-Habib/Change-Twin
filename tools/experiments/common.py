"""Shared helpers for the Phase 1 Batfish experiments (owner Hasan, M2).

The module has two halves:

- **Pure helpers** (no Batfish, no pybatfish): the fixture builder (:class:`Edit`,
  :class:`FixtureSpec`, :func:`render_fixture`), line-number search (:func:`line_number_of`),
  the T1 rule flows (:data:`T1_FLOWS`), trace summaries (:func:`summarise_trace`) and table
  formatting. These are unit-tested in ``tests/unit/test_experiments.py``.
- **The Batfish I/O edge** (:func:`open_session`, :func:`experiment_session`,
  :func:`load_snapshot`, :func:`records`, :func:`tool_versions`), which imports pybatfish only when
  called. Every run works in its own uniquely named Batfish network, deleted at the end (issue #41).

Every fixture under ``tests/integration/fixtures/experiments/`` is a modified copy of lab
network T1. Each one is described here as data (the T1 files plus a list of edits) so a unit test
can prove the committed files equal "T1 plus exactly these edits", and nothing else.

Example:
    Rewrite every experiment fixture from ``networks/T1`` (only needed after a T1 change)::

        uv run python -m tools.experiments.common --write-fixtures
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from changetwin.errors import ChangeTwinError
from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    NetworkNameError,
    format_table,
    temporary_network,
    validate_snapshot_dir,
)

__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_NETWORK_PREFIX",
    "DEFAULT_PORT",
    "DEMO_PERMIT",
    "FIXTURES",
    "FIXTURES_DIR",
    "GUEST_IN_FIRST_LINE",
    "REPO_ROOT",
    "T1_CONFIGS",
    "T1_FLOWS",
    "T1_LOOPBACKS",
    "Edit",
    "ExperimentError",
    "FixtureSpec",
    "FlowResult",
    "RuleFlow",
    "TraceSummary",
    "all_fixture_specs",
    "dispositions",
    "experiment_session",
    "fixture_dir",
    "format_table",
    "line_number_of",
    "load_snapshot",
    "open_session",
    "read_t1_configs",
    "records",
    "render_fixture",
    "run_main",
    "run_reachability",
    "sorted_unique",
    "summarise_trace",
    "tool_versions",
    "write_all_fixtures",
    "write_fixture",
]

LOGGER = logging.getLogger("changetwin.tools.experiments")

REPO_ROOT = Path(__file__).resolve().parents[2]
T1_CONFIGS = REPO_ROOT / "networks" / "T1" / "configs"
FIXTURES_DIR = REPO_ROOT / "tests" / "integration" / "fixtures" / "experiments"
DEFAULT_NETWORK_PREFIX = "changetwin-experiments"
"""Prefix of the per-run Batfish network (``--network-prefix``); a random suffix is added."""

DEMO_PERMIT = " 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
"""The demo-case permit (PROJECT_SPEC section 7): guest to the payroll server on https."""

GUEST_IN_FIRST_LINE = " 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"
"""The first entry of ``GUEST_IN`` on edge in T1; the demo permit goes above it."""


class ExperimentError(ChangeTwinError):
    """An experiment fixture or input is inconsistent (for example an edit anchor is missing)."""


EditOp = Literal["insert_before", "insert_after", "replace", "drop_file"]


@dataclass(frozen=True)
class Edit:
    """One edit applied to a copy of a T1 config file.

    Attributes:
        file: The config file name, for example ``edge.cfg``.
        op: ``insert_before``/``insert_after`` add ``lines`` next to the anchor line,
            ``replace`` swaps the anchor line for ``lines``, ``drop_file`` leaves the file out.
        anchor: The exact text of one line in the file (unused for ``drop_file``). It must occur
            exactly once, so an edit can never land in the wrong place silently.
        lines: The lines to add, without line endings.
    """

    file: str
    op: EditOp
    anchor: str = ""
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class FixtureSpec:
    """A fixture snapshot: the T1 configs plus a list of edits, and optional renamed files.

    Attributes:
        name: The fixture folder name under ``tests/integration/fixtures/experiments/``.
        purpose: One sentence saying what the fixture tests.
        edits: The edits, applied in order.
        hostname: When set, only ``source_file`` is kept, written as ``<hostname>.cfg`` with its
            ``hostname`` line changed (used for one-file-per-candidate snapshots).
        source_file: The T1 file used with ``hostname``.
    """

    name: str
    purpose: str
    edits: tuple[Edit, ...] = ()
    hostname: str | None = None
    source_file: str = "edge.cfg"


def _anchor_index(lines: Sequence[str], anchor: str, file: str) -> int:
    """Return the index of the single line equal to ``anchor``.

    Args:
        lines: The file's lines.
        anchor: The exact line text to find.
        file: The file name, for the error message.

    Returns:
        The 0-based index of the anchor line.

    Raises:
        ExperimentError: If the anchor occurs zero times or more than once.
    """
    hits = [index for index, line in enumerate(lines) if line == anchor]
    if len(hits) != 1:
        raise ExperimentError(f"{file}: anchor {anchor!r} found {len(hits)} times, expected 1")
    return hits[0]


def render_fixture(spec: FixtureSpec, base: Mapping[str, str]) -> dict[str, str]:
    """Apply a fixture's edits to the base config texts (pure).

    Args:
        spec: The fixture description.
        base: File name to text, normally :func:`read_t1_configs`.

    Returns:
        File name to text of the fixture's ``configs/`` folder. Every text ends with one newline.

    Raises:
        ExperimentError: If an edit names a missing file or an anchor that is not unique.
    """
    files: dict[str, list[str]] = {name: text.splitlines() for name, text in base.items()}
    for edit in spec.edits:
        if edit.file not in files:
            raise ExperimentError(f"{spec.name}: edit on missing file {edit.file}")
        if edit.op == "drop_file":
            del files[edit.file]
            continue
        lines = files[edit.file]
        index = _anchor_index(lines, edit.anchor, edit.file)
        if edit.op == "insert_before":
            lines[index:index] = edit.lines
        elif edit.op == "insert_after":
            lines[index + 1 : index + 1] = edit.lines
        else:
            lines[index : index + 1] = edit.lines
    if spec.hostname is not None:
        if spec.source_file not in files:
            raise ExperimentError(f"{spec.name}: source file {spec.source_file} is missing")
        lines = files[spec.source_file]
        old_host = spec.source_file.removesuffix(".cfg")
        index = _anchor_index(lines, f"hostname {old_host}", spec.source_file)
        lines[index] = f"hostname {spec.hostname}"
        files = {f"{spec.hostname}.cfg": lines}
    return {name: "\n".join(lines) + "\n" for name, lines in sorted(files.items())}


def read_t1_configs(configs_dir: Path = T1_CONFIGS) -> dict[str, str]:
    """Read every ``*.cfg`` file of T1.

    Args:
        configs_dir: The T1 ``configs/`` folder.

    Returns:
        File name to text.
    """
    return {
        path.name: path.read_text(encoding="utf-8") for path in sorted(configs_dir.glob("*.cfg"))
    }


def fixture_dir(name: str) -> Path:
    """Return the folder of a committed fixture snapshot.

    Args:
        name: The fixture name.

    Returns:
        ``tests/integration/fixtures/experiments/<name>``.
    """
    return FIXTURES_DIR / name


def write_fixture(files: Mapping[str, str], dest: Path) -> None:
    """Write a rendered fixture to ``dest/configs/``, removing stale ``.cfg`` files first.

    Args:
        files: File name to text, from :func:`render_fixture`.
        dest: The snapshot folder.
    """
    configs = dest / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    for stale in configs.glob("*.cfg"):
        if stale.name not in files:
            stale.unlink()
    for name, text in files.items():
        (configs / name).write_text(text, encoding="utf-8", newline="\n")


def _permit_edit(*extra: str) -> Edit:
    """Return the edit that puts the demo permit (plus optional extra text) at the top of GUEST_IN.

    Args:
        extra: Words appended to the permit line.

    Returns:
        The edit.
    """
    line = " ".join((DEMO_PERMIT, *extra))
    return Edit("edge.cfg", "insert_before", GUEST_IN_FIRST_LINE, (line,))


DROP_CORE = Edit("core.cfg", "drop_file")

UNDEFINED_ACL_EDIT = Edit(
    "core.cfg",
    "insert_after",
    " description link to dc GigabitEthernet0/0",
    (" ip access-group PAYROLL_GUARD out",),
)
"""Applies an ACL that is never defined on core's interface towards dc (R1 and R4 path)."""

GUEST_IN_R2_WWW = " 20 permit tcp 10.1.10.0 0.0.0.255 any eq www"
"""The R2 http permit in ``GUEST_IN`` on edge (T1)."""

DENY_WWW = " 15 deny tcp 10.1.10.0 0.0.0.255 any eq www"
"""An ACL change that breaks ALLOW rule R2 (guest http to the internet)."""

CORE_PAYROLL_ROUTE = "ip route 10.1.200.0 255.255.255.0 10.1.255.6"
"""Core's static route to the payroll subnet via dc (T1; on the R1 and R4 paths)."""

CORE_PAYROLL_NULL = "ip route 10.1.200.0 255.255.255.0 Null0"
"""A route change that breaks ALLOW rule R4 (staff to payroll)."""

PRINTER_IN_PERMIT = " 20 permit ip 10.1.30.0 0.0.0.255 any"
"""The last entry of ``PRINTER_IN`` on edge (T1)."""

PRINTER_DNS_DENY = " 15 deny udp 10.1.30.0 0.0.0.255 10.1.201.0 0.0.0.255 eq domain"
"""Blocks printer-to-DNS traffic, which no rule R1 to R6 names (ADR 0007's side-effect example)."""

SHADOWED_PERMIT = " 15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
"""A permit placed below ``GUEST_IN`` line 10, which already denies all of its packets."""

SHADOWING_DENY = " 5 deny ip 10.1.10.0 0.0.0.255 any"
"""A deny placed above every ``GUEST_IN`` entry; it matches every packet the later lines match."""

GUEST_IN_R2_HTTPS = " 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443"
"""The R2 https permit in ``GUEST_IN`` on edge (T1)."""

HTTPS_ANY_TOP = " 5 permit tcp 10.1.10.0 0.0.0.255 any eq 443"
"""The R2 https permit moved above the R1 deny: it lets guest https reach payroll (R1 FAIL), and
after the move R2's https traffic passes only through it, so removing it breaks R2 (ADR 0006)."""

FIXTURES: tuple[FixtureSpec, ...] = (
    FixtureSpec(
        "permit",
        "T1 with the demo permit (guest to payroll, https) at the top of GUEST_IN.",
        (_permit_edit(),),
    ),
    FixtureSpec("no_core", "T1 with core.cfg left out (nothing else changed).", (DROP_CORE,)),
    FixtureSpec(
        "permit_no_core",
        "T1 with the demo permit and core.cfg left out (demo case 1 shape).",
        (_permit_edit(), DROP_CORE),
    ),
    FixtureSpec(
        "undefined_acl",
        "T1 with ACL PAYROLL_GUARD applied outbound on core Gi0/1 but never defined.",
        (UNDEFINED_ACL_EDIT,),
    ),
    FixtureSpec(
        "permit_log_cookie",
        "T1 with the demo permit written with a log cookie (`log GUESTTAG`).",
        (_permit_edit("log", "GUESTTAG"),),
    ),
    # ---- Phase 2 task 4 (experiments 8 to 10, and the batfish_client integration tests)
    FixtureSpec(
        "deny_www",
        "T1 with a deny for guest http above the R2 permit in GUEST_IN (an ACL FAIL of ALLOW R2).",
        (Edit("edge.cfg", "insert_before", GUEST_IN_R2_WWW, (DENY_WWW,)),),
    ),
    FixtureSpec(
        "route_null",
        "T1 with core's payroll route sent to Null0 (a route FAIL of ALLOW R4).",
        (Edit("core.cfg", "replace", CORE_PAYROLL_ROUTE, (CORE_PAYROLL_NULL,)),),
    ),
    FixtureSpec(
        "route_removed",
        "T1 with core's payroll route removed (a route FAIL of ALLOW R4).",
        (Edit("core.cfg", "replace", CORE_PAYROLL_ROUTE, ()),),
    ),
    FixtureSpec(
        "printer_dns_deny",
        "T1 with a printer-to-DNS deny in PRINTER_IN (a side effect outside R1 to R6, ADR 0007).",
        (Edit("edge.cfg", "insert_before", PRINTER_IN_PERMIT, (PRINTER_DNS_DENY,)),),
    ),
    FixtureSpec(
        "shadowed_line",
        "T1 with a guest-to-payroll permit added below the deny that covers it (ADR 0013 item 9).",
        (Edit("edge.cfg", "insert_after", GUEST_IN_FIRST_LINE, (SHADOWED_PERMIT,)),),
    ),
    FixtureSpec(
        "shadowing_line",
        "T1 with a guest deny-any added above every GUEST_IN entry (ADR 0013 item 9).",
        (Edit("edge.cfg", "insert_before", GUEST_IN_FIRST_LINE, (SHADOWING_DENY,)),),
    ),
    # ---- Phase 2 issue #92 (ADR 0006 acceptance: a fix that breaks another rule)
    FixtureSpec(
        "https_moved_up",
        "T1 with GUEST_IN's https permit moved above the R1 deny (R1 FAIL; its fix breaks R2).",
        (
            Edit("edge.cfg", "insert_before", GUEST_IN_FIRST_LINE, (HTTPS_ANY_TOP,)),
            Edit("edge.cfg", "replace", GUEST_IN_R2_HTTPS, ()),
        ),
    ),
)
"""Fixtures shared by experiments 3 to 10. Experiments 1 and 2 add their own."""


@dataclass(frozen=True)
class RuleFlow:
    """The packets of one T1 rule, as given in PROJECT_SPEC section 3 and ``networks/T1/README.md``.

    Attributes:
        rule: The rule id, ``R1`` to ``R6``.
        expect: ``DENY`` or ``ALLOW``.
        start: The Batfish start location, ``@enter(node[interface])`` of the source zone.
        src_ips: The source zone subnet.
        dst_ips: The destination address(es), comma-separated as Batfish accepts them.
        applications: Batfish application names; empty means all traffic.
    """

    rule: str
    expect: Literal["DENY", "ALLOW"]
    start: str
    src_ips: str
    dst_ips: str
    applications: tuple[str, ...] = ()


T1_LOOPBACKS = "10.1.250.1,10.1.250.2,10.1.250.3,10.1.250.4,10.1.250.5"

T1_FLOWS: tuple[RuleFlow, ...] = (
    RuleFlow(
        "R1", "DENY", "@enter(edge[GigabitEthernet0/1])", "10.1.10.0/24", "10.1.200.10", ("https",)
    ),
    RuleFlow(
        "R2",
        "ALLOW",
        "@enter(edge[GigabitEthernet0/1])",
        "10.1.10.0/24",
        "198.51.100.10",
        ("http", "https"),
    ),
    RuleFlow(
        "R3", "ALLOW", "@enter(acc[GigabitEthernet0/1])", "10.1.20.0/24", "10.1.201.53", ("dns",)
    ),
    RuleFlow(
        "R4", "ALLOW", "@enter(acc[GigabitEthernet0/1])", "10.1.20.0/24", "10.1.200.10", ("https",)
    ),
    RuleFlow("R5", "DENY", "@enter(edge[GigabitEthernet0/3])", "10.1.30.0/24", "10.1.20.0/24"),
    RuleFlow(
        "R6", "ALLOW", "@enter(mgmt[GigabitEthernet0/1])", "10.1.99.0/24", T1_LOOPBACKS, ("ssh",)
    ),
)
"""R1 to R6 for T1. ``networks/T1/rules.yaml`` does not exist yet (Phase 1 task 1)."""


@dataclass(frozen=True)
class TraceSummary:
    """A short, order-free description of one Batfish trace.

    Attributes:
        disposition: The trace disposition, for example ``DENIED_IN``.
        nodes: The node of each hop, in order.
    """

    disposition: str
    nodes: tuple[str, ...]

    @property
    def hops(self) -> int:
        """The number of hops (devices visited)."""
        return len(self.nodes)


@dataclass(frozen=True)
class FlowResult:
    """One ``reachability`` row: the example flow and its traces.

    Attributes:
        flow: The flow as Batfish prints it.
        trace_count: ``TraceCount`` as returned.
        traces: Every trace in ``Traces``, summarised.
    """

    flow: str
    trace_count: int
    traces: tuple[TraceSummary, ...]


def dispositions(results: Iterable[FlowResult]) -> tuple[str, ...]:
    """Return every trace disposition in the results, sorted, each once (pure).

    Args:
        results: Reachability rows.

    Returns:
        The sorted unique dispositions.
    """
    return sorted_unique(trace.disposition for result in results for trace in result.traces)


def summarise_trace(trace: Any) -> TraceSummary:
    """Summarise a pybatfish ``Trace`` (or any object with ``disposition`` and ``hops``).

    Args:
        trace: An object with ``disposition`` and ``hops``; each hop has ``node`` (a string or an
            object with ``hostname``).

    Returns:
        The summary.
    """
    nodes = []
    for hop in trace.hops:
        node = hop.node
        nodes.append(str(getattr(node, "hostname", node)))
    return TraceSummary(str(trace.disposition), tuple(nodes))


def line_number_of(text: str, needle: str, *, occurrence: int = 1) -> int:
    """Return the 1-based number of the ``occurrence``-th line whose stripped text is ``needle``.

    Lines are split the way Python's ``str.splitlines`` splits them, so ``\\n`` and ``\\r\\n``
    endings give the same numbers.

    Args:
        text: The file text.
        needle: The line to find, compared after stripping surrounding whitespace.
        occurrence: Which match to return (1 = first).

    Returns:
        The 1-based line number.

    Raises:
        ExperimentError: If there are fewer than ``occurrence`` matching lines.
    """
    wanted = needle.strip()
    seen = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == wanted:
            seen += 1
            if seen == occurrence:
                return number
    raise ExperimentError(f"line {needle!r} occurs {seen} times, wanted occurrence {occurrence}")


def sorted_unique(values: Iterable[str]) -> tuple[str, ...]:
    """Return the values sorted, each once.

    Args:
        values: Any strings.

    Returns:
        The sorted unique values.
    """
    return tuple(sorted(set(values)))


# ------------------------------------------------------------------ Batfish I/O edge


def open_session(host: str, port: int) -> Any:
    """Open a pybatfish session (no network chosen yet; see :func:`experiment_session`).

    Args:
        host: The Batfish host.
        port: The Batfish port.

    Returns:
        The pybatfish ``Session``.
    """
    from pybatfish.client.session import Session  # noqa: PLC0415

    logging.getLogger("pybatfish").setLevel(logging.WARNING)
    return Session(host=host, port=port)


@contextmanager
def experiment_session(host: str, port: int, prefix: str = DEFAULT_NETWORK_PREFIX) -> Iterator[Any]:
    """Open a session on a new, uniquely named network and delete the network afterwards.

    Args:
        host: The Batfish host.
        port: The Batfish port.
        prefix: The network-name prefix; a random suffix is added
            (:func:`tools.batfish_smoke.unique_network_name`).

    Yields:
        The pybatfish ``Session``, already set to the new network.

    Raises:
        NetworkNameError: If the prefix is invalid.
    """
    session = open_session(host, port)
    with temporary_network(session, prefix) as name:
        LOGGER.info("network: %s", name)
        yield session


def load_snapshot(session: Any, snapshot_dir: Path, name: str) -> str:
    """Upload a snapshot folder that lies inside the repository or a temporary folder.

    Args:
        session: A pybatfish session.
        snapshot_dir: The folder with ``configs/``.
        name: The snapshot name.

    Returns:
        The snapshot name.
    """
    base = REPO_ROOT if snapshot_dir.resolve().is_relative_to(REPO_ROOT) else snapshot_dir.parent
    checked = validate_snapshot_dir(snapshot_dir, base)
    session.init_snapshot(str(checked), name=name, overwrite=True)
    return name


def records(frame: Any) -> list[dict[str, object]]:
    """Turn a pandas frame from Batfish into a list of plain dicts, unchanged.

    Args:
        frame: The answer frame.

    Returns:
        One dict per row with the column names Batfish used.
    """
    return [
        {str(key): value for key, value in row.items()} for row in frame.to_dict(orient="records")
    ]


def tool_versions(session: Any) -> dict[str, str]:
    """Return the Batfish service version and the pybatfish version.

    Args:
        session: A pybatfish session.

    Returns:
        ``{"Batfish": ..., "pybatfish": ...}`` as the service and package report them.
    """
    import pybatfish  # noqa: PLC0415

    versions = session.get_component_versions()
    return {"Batfish": str(versions.get("Batfish")), "pybatfish": str(pybatfish.__version__)}


def run_main(
    description: str,
    body: Callable[[Any, argparse.Namespace], int],
    argv: Sequence[str] | None,
    configure: Callable[[argparse.ArgumentParser], None] | None = None,
) -> int:
    """Parse the common options, open a session and run one experiment body.

    Args:
        description: The ``--help`` text.
        body: The experiment, called with the session and the parsed arguments; returns an exit
            code.
        argv: The arguments without the program name.
        configure: Optional hook to add experiment-specific options.

    Returns:
        The exit code from ``body``, 2 for an invalid ``--network-prefix``, or 3 if Batfish
        failed.
    """
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--network-prefix",
        default=DEFAULT_NETWORK_PREFIX,
        help="prefix of the per-run Batfish network; a random suffix is added and the network "
        "is deleted at the end",
    )
    if configure is not None:
        configure(parser)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    from pybatfish.exception import BatfishException  # noqa: PLC0415

    try:
        with experiment_session(args.host, args.port, args.network_prefix) as session:
            LOGGER.info("versions: %s", tool_versions(session))
            return body(session, args)
    except NetworkNameError as exc:
        LOGGER.error("%s", exc)
        return 2
    except (OSError, BatfishException) as exc:
        LOGGER.error("Batfish at %s:%d failed: %s", args.host, args.port, exc)
        return 3


def all_fixture_specs() -> list[FixtureSpec]:
    """Return every fixture spec: the shared ones and those of experiments 1 and 2.

    The experiment modules are imported here, not at the top, because they import this module.

    Returns:
        The specs, shared ones first.
    """
    from tools.experiments import exp1_candidates, exp2_line_numbers  # noqa: PLC0415

    return [
        *FIXTURES,
        *exp1_candidates.fixture_specs(),
        exp2_line_numbers.FIXTURE,
        exp2_line_numbers.FOREIGN_FIXTURE,
    ]


def run_reachability(session: Any, snapshot: str, flow: RuleFlow, action: str) -> list[FlowResult]:
    """Run ``reachability`` for one rule's packets and one action set.

    Args:
        session: A pybatfish session.
        snapshot: The snapshot name.
        flow: The rule's packets.
        action: ``SUCCESS`` or ``FAILURE`` (any Batfish DispositionSpec text).

    Returns:
        One result per returned row, with every trace summarised.
    """
    from pybatfish.datamodel.flow import HeaderConstraints, PathConstraints  # noqa: PLC0415

    headers = HeaderConstraints(
        srcIps=flow.src_ips,
        dstIps=flow.dst_ips,
        applications=list(flow.applications) or None,
    )
    frame = (
        session.q.reachability(
            pathConstraints=PathConstraints(startLocation=flow.start),
            headers=headers,
            actions=action,
        )
        .answer(snapshot=snapshot)
        .frame()
    )
    return [
        FlowResult(
            str(row.Flow),
            int(row.TraceCount),
            tuple(summarise_trace(trace) for trace in row.Traces),
        )
        for row in frame.itertuples()
    ]


def write_all_fixtures() -> list[Path]:
    """Render and write every fixture from the current T1 configs.

    Returns:
        The fixture folders written.
    """
    base = read_t1_configs()
    written: list[Path] = []
    grouped: dict[str, dict[str, str]] = {}
    for spec in all_fixture_specs():
        folder = spec.name.split("/")[0]
        grouped.setdefault(folder, {}).update(render_fixture(spec, base))
    for folder, files in grouped.items():
        write_fixture(files, fixture_dir(folder))
        written.append(fixture_dir(folder))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    """Write the experiment fixtures (``--write-fixtures``).

    Args:
        argv: The arguments without the program name.

    Returns:
        0 on success, 2 when no action was asked for.
    """
    parser = argparse.ArgumentParser(description="Experiment fixture tools.")
    parser.add_argument("--write-fixtures", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    if not args.write_fixtures:
        parser.print_usage()
        return 2
    for folder in write_all_fixtures():
        LOGGER.info("wrote %s", folder.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
