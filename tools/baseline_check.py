"""Baseline rule check: every lab network must satisfy all six rules before any change is made.

For each network folder (``networks/T1``, ``networks/T2``, ``networks/T3``) the tool

1. validates the inputs: the network name, the folder (it must stay inside the networks folder),
   ``inventory.json`` and ``rules.yaml`` (through :mod:`changetwin.schema`), and that every
   inventory device has exactly one ``configs/<device>.cfg`` file;
2. loads the snapshot into Batfish and checks that every file ``PASSED`` parsing;
3. checks that ``layer3Edges`` equals the inventory's links, in both directions, with nothing extra;
4. runs ``reachability`` for every rule with ``actions=SUCCESS`` and with ``actions=FAILURE`` and
   applies the "ok" definition of PROJECT_SPEC section 6 (:func:`traffic_ok`).

It prints one table per network and exits non-zero on any failure.

**How "ok" is read from ``reachability``** (``docs/batfish_notes.md``, Phase 1 experiment 4):
``reachability`` returns example flows, not one row per destination (R6 lists five loopbacks and
returned one SUCCESS row). So "every destination reachable" for an ALLOW rule is tested as **no
FAILURE row**, and "any destination reachable" for a DENY rule as **at least one SUCCESS row**.
A rule *holds* in a baseline when ALLOW traffic is ok and DENY traffic is not ok. Two extra
baseline conditions make a rule fail even when the ok test alone would pass:

- both actions returned no rows, so Batfish analysed no traffic for the rule at all;
- a trace ends in ``INSUFFICIENT_INFO``, so Batfish could not finish the analysis (experiment 5).

The module has a pure part (input validation, flow building, the ok logic, edge comparison, the
report table), unit-tested in ``tests/unit/test_baseline_check.py``, and a Batfish I/O edge
(:class:`BatfishBackend`), which imports pybatfish only when used. Every run works in its own
uniquely named Batfish network that is deleted at the end
(:func:`tools.batfish_smoke.temporary_network`).

Example:
    Start Batfish with ``docker compose up -d``, then run::

        uv run --group integration python -m tools.baseline_check            # T1, T2 and T3
        uv run --group integration python -m tools.baseline_check T2
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from changetwin.errors import ChangeTwinError
from changetwin.schema import (
    Expect,
    Inventory,
    Rule,
    RulesFile,
    check_rules_against_inventory,
    is_valid_identifier,
    load_inventory,
    load_rules,
)
from tools.batfish_smoke import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    NETWORK_PREFIX_PATTERN,
    SnapshotPathError,
    format_table,
    judge_parse_status,
    temporary_network,
    validate_snapshot_dir,
)
from tools.experiments.common import FlowResult, RuleFlow, run_reachability

__all__ = [
    "ACTIONS",
    "DEFAULT_NETWORKS",
    "EXIT_BAD_INPUT",
    "EXIT_FAILED",
    "EXIT_OK",
    "EXIT_SERVICE_ERROR",
    "INSUFFICIENT_INFO",
    "NETWORKS_DIR",
    "NETWORK_PREFIX",
    "Backend",
    "BaselineInputError",
    "BatfishBackend",
    "BatfishServiceError",
    "Edge",
    "NetworkInputs",
    "NetworkReport",
    "RuleCheck",
    "check_network",
    "compare_edges",
    "device_file_problems",
    "expected_edges",
    "format_report",
    "judge_rule",
    "load_network",
    "main",
    "resolve_network_dir",
    "rule_flow",
    "traffic_ok",
]

LOGGER = logging.getLogger("changetwin.tools.baseline_check")

REPO_ROOT = Path(__file__).resolve().parent.parent
NETWORKS_DIR = REPO_ROOT / "networks"
DEFAULT_NETWORKS = ("T1", "T2", "T3")
NETWORK_PREFIX = "changetwin-baseline"
"""Prefix of the per-run Batfish network; a random suffix is added and the network is deleted."""

ACTIONS = ("SUCCESS", "FAILURE")
INSUFFICIENT_INFO = "INSUFFICIENT_INFO"
CONFIG_SUFFIX = ".cfg"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_SERVICE_ERROR = 3

Interface = tuple[str, str]
"""``(hostname, interface name)`` as Batfish reports it."""
Edge = tuple[Interface, Interface]
"""A directed layer-3 edge: ``(local interface, remote interface)``."""


class BaselineInputError(ChangeTwinError):
    """A network name, folder or input file was rejected before anything was sent to Batfish."""


class BatfishServiceError(ChangeTwinError):
    """Batfish could not be reached or returned an error during the check."""


# ------------------------------------------------------------------ inputs (pure apart from reads)


@dataclass(frozen=True)
class NetworkInputs:
    """The validated inputs of one lab network.

    Attributes:
        name: The network name, equal to the folder name and to the files' ``topology``.
        folder: The resolved network folder (inside the networks folder).
        inventory: The validated ``inventory.json``.
        rules: The validated ``rules.yaml``.
        config_files: The names of the ``*.cfg`` files in ``configs/``, sorted.
    """

    name: str
    folder: Path
    inventory: Inventory
    rules: RulesFile
    config_files: tuple[str, ...]


def resolve_network_dir(networks_dir: Path, name: str) -> Path:
    """Return the folder of one network, refusing names and paths that could escape.

    Args:
        networks_dir: The folder that holds the networks (normally ``networks/``).
        name: The network name, for example ``T1``.

    Returns:
        The resolved network folder; it is a direct child of ``networks_dir`` and has ``configs/``.

    Raises:
        BaselineInputError: If the name does not match ``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$``, if the
            folder resolves anywhere but directly inside ``networks_dir`` (for example through a
            link), or if it is missing or has no ``configs/`` subfolder.
    """
    if not is_valid_identifier(name):
        raise BaselineInputError(
            f"network name {name!r} must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,63}}$"
        )
    base = networks_dir.resolve()
    try:
        folder = validate_snapshot_dir(base / name, base)
    except SnapshotPathError as exc:
        raise BaselineInputError(str(exc)) from exc
    if folder.parent != base:
        raise BaselineInputError(f"network folder {name} resolves to {folder}, outside {base}")
    return folder


def device_file_problems(devices: Iterable[str], config_files: Iterable[str]) -> list[str]:
    """Compare the inventory's devices with the config file names (pure).

    A missing file is not a parse problem in Batfish (experiment 5: ``fileParseStatus`` simply
    lists fewer files), so it has to be checked here.

    Args:
        devices: The inventory's device names.
        config_files: The file names in ``configs/``.

    Returns:
        One plain-text problem per missing or unexpected file; empty when they match exactly.
    """
    expected = {f"{device}{CONFIG_SUFFIX}" for device in devices}
    present = set(config_files)
    problems = [
        f"configs/{name}: missing (device in inventory)" for name in sorted(expected - present)
    ]
    problems.extend(
        f"configs/{name}: not a device in the inventory" for name in sorted(present - expected)
    )
    return problems


def _config_files(folder: Path) -> tuple[str, ...]:
    """List the ``*.cfg`` files of a network, refusing links and files that resolve elsewhere.

    Args:
        folder: The resolved network folder.

    Returns:
        The sorted file names.

    Raises:
        BaselineInputError: If an entry is a link or resolves outside ``configs/``.
    """
    configs = folder / "configs"
    names: list[str] = []
    for path in sorted(configs.glob(f"*{CONFIG_SUFFIX}")):
        if path.is_symlink() or path.resolve().parent != configs.resolve():
            raise BaselineInputError(f"{path.name}: links and outside files are not accepted")
        names.append(path.name)
    return tuple(names)


def load_network(networks_dir: Path, name: str) -> NetworkInputs:
    """Validate and load one network's inventory, rules and file list (no Batfish).

    Args:
        networks_dir: The folder that holds the networks.
        name: The network name.

    Returns:
        The validated inputs.

    Raises:
        BaselineInputError: If the name or folder is rejected, a file is invalid, or the inventory,
            rules and folder disagree on the topology.
    """
    folder = resolve_network_dir(networks_dir, name)
    try:
        inventory = load_inventory(folder / "inventory.json")
        rules = load_rules(folder / "rules.yaml")
        check_rules_against_inventory(rules, inventory)
    except ChangeTwinError as exc:
        raise BaselineInputError(f"{name}: {exc}") from exc
    if not (inventory.topology == rules.topology == name):
        raise BaselineInputError(
            f"{name}: folder, inventory ({inventory.topology}) and rules ({rules.topology}) "
            "must name the same topology"
        )
    return NetworkInputs(name, folder, inventory, rules, _config_files(folder))


def rule_flow(rule: Rule, inventory: Inventory) -> RuleFlow:
    """Build the ``reachability`` packets of one rule (pure).

    The traffic starts by entering the source zone's interface on the zone's device, with the
    zone's subnet as source addresses; the destinations are the rule's ``dst_ips``; ``apps: []``
    means all traffic.

    Args:
        rule: The rule.
        inventory: The inventory that defines the rule's source zone.

    Returns:
        The packets, in the form :func:`tools.experiments.common.run_reachability` takes.

    Raises:
        BaselineInputError: If the source zone is not in the inventory.
    """
    zones = {zone.name: zone for zone in inventory.zones}
    if rule.src not in zones:
        raise BaselineInputError(f"{rule.id}: source zone {rule.src} is not in the inventory")
    zone = zones[rule.src]
    return RuleFlow(
        rule=str(rule.id),
        expect="DENY" if rule.expect == Expect.DENY else "ALLOW",
        start=f"@enter({zone.device}[{zone.interface}])",
        src_ips=str(zone.cidr),
        dst_ips=",".join(str(ip) for ip in rule.dst_ips),
        applications=tuple(str(app) for app in rule.apps),
    )


# ------------------------------------------------------------------ rule judgement (pure)


def traffic_ok(
    expect: Expect, success: Sequence[FlowResult], failure: Sequence[FlowResult]
) -> bool:
    """Apply PROJECT_SPEC section 6: did the rule's traffic get through? (pure)

    "ok" means any destination for DENY and every destination for ALLOW. Because
    ``reachability`` returns example flows (experiment 4), ALLOW is ok when there is **no FAILURE
    row**, and DENY is ok when there is **at least one SUCCESS row**.

    Args:
        expect: The rule's expectation.
        success: The rows returned with ``actions=SUCCESS``.
        failure: The rows returned with ``actions=FAILURE``.

    Returns:
        True if the traffic got through in the sense above.
    """
    if expect == Expect.DENY:
        return bool(success)
    return not failure


@dataclass(frozen=True)
class RuleCheck:
    """The baseline judgement on one rule.

    Attributes:
        rule: The rule id.
        name: The rule name.
        expect: ``ALLOW`` or ``DENY``.
        success_rows: Rows returned with ``actions=SUCCESS``.
        failure_rows: Rows returned with ``actions=FAILURE``.
        dispositions: Every trace disposition seen with either action, sorted, each once.
        ok: The result of :func:`traffic_ok`.
        reasons: Why the rule does not hold; empty when it holds.
    """

    rule: str
    name: str
    expect: Expect
    success_rows: int
    failure_rows: int
    dispositions: tuple[str, ...]
    ok: bool
    reasons: tuple[str, ...]

    @property
    def holds(self) -> bool:
        """True when the rule holds in the baseline (no reason against it)."""
        return not self.reasons


def _dispositions(results: Iterable[FlowResult]) -> tuple[str, ...]:
    """Every trace disposition in the rows, sorted, each once (pure).

    Args:
        results: Reachability rows.

    Returns:
        The sorted unique dispositions.
    """
    return tuple(sorted({trace.disposition for result in results for trace in result.traces}))


def judge_rule(
    rule: Rule, success: Sequence[FlowResult], failure: Sequence[FlowResult]
) -> RuleCheck:
    """Decide whether one rule holds in a baseline snapshot (pure).

    A rule holds when ALLOW traffic is ok or DENY traffic is not ok (:func:`traffic_ok`), Batfish
    returned at least one row, and no trace ends in ``INSUFFICIENT_INFO``.

    Args:
        rule: The rule.
        success: The rows returned with ``actions=SUCCESS``.
        failure: The rows returned with ``actions=FAILURE``.

    Returns:
        The judgement with every reason against the rule.
    """
    ok = traffic_ok(rule.expect, success, failure)
    seen = _dispositions((*success, *failure))
    reasons: list[str] = []
    if not success and not failure:
        reasons.append("reachability returned no rows for either action")
    elif rule.expect == Expect.ALLOW and not ok:
        reasons.append(f"ALLOW rule: {len(failure)} FAILURE row(s), expected none")
    elif rule.expect == Expect.DENY and ok:
        reasons.append(f"DENY rule: {len(success)} SUCCESS row(s), expected none")
    if INSUFFICIENT_INFO in seen:
        reasons.append(f"a trace ends in {INSUFFICIENT_INFO}")
    return RuleCheck(
        rule=str(rule.id),
        name=str(rule.name),
        expect=rule.expect,
        success_rows=len(success),
        failure_rows=len(failure),
        dispositions=seen,
        ok=ok,
        reasons=tuple(reasons),
    )


# ------------------------------------------------------------------ layer-3 edges (pure)


def expected_edges(inventory: Inventory) -> set[Edge]:
    """Return every inventory link as two directed edges, the way ``layer3Edges`` lists them (pure).

    Args:
        inventory: The inventory.

    Returns:
        The directed edges.
    """
    edges: set[Edge] = set()
    for link in inventory.links:
        edges.add(((link.a, link.a_if), (link.b, link.b_if)))
        edges.add(((link.b, link.b_if), (link.a, link.a_if)))
    return edges


def compare_edges(seen: Iterable[Edge], expected: Iterable[Edge]) -> list[str]:
    """Compare Batfish's ``layer3Edges`` with the expected edges (pure).

    Args:
        seen: The edges Batfish returned.
        expected: The edges from :func:`expected_edges`.

    Returns:
        One problem per missing or extra edge; empty when the sets are equal.
    """
    seen_set, expected_set = set(seen), set(expected)

    def text(edge: Edge) -> str:
        (a, a_if), (b, b_if) = edge
        return f"{a}[{a_if}] -> {b}[{b_if}]"

    problems = [f"layer3Edges is missing {text(edge)}" for edge in sorted(expected_set - seen_set)]
    problems.extend(
        f"layer3Edges has {text(edge)}, not in the inventory"
        for edge in sorted(seen_set - expected_set)
    )
    return problems


# ------------------------------------------------------------------ network report


@dataclass(frozen=True)
class NetworkReport:
    """The baseline result for one network.

    Attributes:
        name: The network name.
        problems: Problems outside the rules: missing or extra files, files that did not pass
            parsing, and layer-3 edge differences.
        rules: One judgement per rule, in the order of ``rules.yaml``.
    """

    name: str
    problems: tuple[str, ...]
    rules: tuple[RuleCheck, ...]

    @property
    def ok(self) -> bool:
        """True when there are no problems and every rule holds."""
        return not self.problems and all(rule.holds for rule in self.rules)


class Backend(Protocol):
    """The Batfish questions the check needs; :class:`BatfishBackend` is the real one."""

    def load(self, folder: Path, snapshot: str) -> None:
        """Load the snapshot folder under the given snapshot name."""

    def parse_status(self, snapshot: str) -> list[dict[str, object]]:
        """Return the ``fileParseStatus`` rows unchanged."""

    def layer3_edges(self, snapshot: str) -> set[Edge]:
        """Return the ``layer3Edges`` rows as directed edges."""

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> list[FlowResult]:
        """Return the ``reachability`` rows for one rule and one action."""


def check_network(backend: Backend, inputs: NetworkInputs) -> NetworkReport:
    """Run the whole baseline check on one network.

    Args:
        backend: The Batfish questions (real or, in unit tests, canned).
        inputs: The validated inputs from :func:`load_network`.

    Returns:
        The report; nothing Batfish returned is changed.
    """
    snapshot = f"baseline-{inputs.name.lower()}"
    problems = device_file_problems(inputs.inventory.devices, inputs.config_files)
    backend.load(inputs.folder, snapshot)
    problems.extend(judge_parse_status(backend.parse_status(snapshot)).reasons)
    problems.extend(compare_edges(backend.layer3_edges(snapshot), expected_edges(inputs.inventory)))
    checks = []
    for rule in inputs.rules.rules:
        flow = rule_flow(rule, inputs.inventory)
        success = backend.reachability(snapshot, flow, "SUCCESS")
        failure = backend.reachability(snapshot, flow, "FAILURE")
        checks.append(judge_rule(rule, success, failure))
    return NetworkReport(inputs.name, tuple(problems), tuple(checks))


def format_report(report: NetworkReport) -> str:
    """Format one network's report as plain text: the rule table, then every problem (pure).

    Args:
        report: The report.

    Returns:
        The text, ending with ``<name>: OK`` or ``<name>: FAILED``.
    """
    rows: list[Mapping[str, object]] = [
        {
            "Rule": check.rule,
            "Name": check.name,
            "Expect": str(check.expect),
            "SUCCESS_rows": check.success_rows,
            "FAILURE_rows": check.failure_rows,
            "Dispositions": ",".join(check.dispositions) or "-",
            "ok": "yes" if check.ok else "no",
            "Holds": "yes" if check.holds else "NO",
        }
        for check in report.rules
    ]
    lines = [f"baseline {report.name}:", format_table(rows)]
    lines.extend(f"  {check.rule}: {reason}" for check in report.rules for reason in check.reasons)
    lines.extend(f"  {problem}" for problem in report.problems)
    lines.append(f"{report.name}: {'OK' if report.ok else 'FAILED'}")
    return "\n".join(lines)


# ------------------------------------------------------------------ Batfish I/O edge


class BatfishBackend:
    """The real :class:`Backend`: a pybatfish session already set to a network."""

    def __init__(self, session: Any) -> None:
        """Wrap a pybatfish session.

        Args:
            session: A pybatfish ``Session`` with its network set.
        """
        self._session = session

    def load(self, folder: Path, snapshot: str) -> None:
        """Load a snapshot folder (already validated by :func:`resolve_network_dir`).

        Args:
            folder: The network folder with ``configs/``.
            snapshot: The snapshot name.
        """
        self._session.init_snapshot(str(folder), name=snapshot, overwrite=True)

    def parse_status(self, snapshot: str) -> list[dict[str, object]]:
        """Return ``fileParseStatus`` as one dict per row, unchanged.

        Args:
            snapshot: The snapshot name.

        Returns:
            The rows.
        """
        frame = self._session.q.fileParseStatus().answer(snapshot=snapshot).frame()
        return [
            {str(key): value for key, value in row.items()}
            for row in frame.to_dict(orient="records")
        ]

    def layer3_edges(self, snapshot: str) -> set[Edge]:
        """Return ``layer3Edges`` as directed ``(hostname, interface)`` pairs.

        Args:
            snapshot: The snapshot name.

        Returns:
            The edges.
        """
        frame = self._session.q.layer3Edges().answer(snapshot=snapshot).frame()
        return {
            (
                (str(row.Interface.hostname), str(row.Interface.interface)),
                (str(row.Remote_Interface.hostname), str(row.Remote_Interface.interface)),
            )
            for row in frame.itertuples()
        }

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> list[FlowResult]:
        """Run ``reachability`` for one rule and one action.

        Args:
            snapshot: The snapshot name.
            flow: The rule's packets.
            action: ``SUCCESS`` or ``FAILURE``.

        Returns:
            One result per returned row.
        """
        return run_reachability(self._session, snapshot, flow, action)


def _tool_versions(session: Any) -> str:
    """Return the Batfish service and pybatfish versions as one line.

    Args:
        session: A pybatfish session.

    Returns:
        ``Batfish <version>, pybatfish <version>``.
    """
    import pybatfish  # noqa: PLC0415

    versions = session.get_component_versions()
    return f"Batfish {versions.get('Batfish')}, pybatfish {pybatfish.__version__}"


def _run_with_batfish(
    inputs: Sequence[NetworkInputs], host: str, port: int, prefix: str
) -> list[NetworkReport]:
    """Open a session in a temporary network and check every network.

    Args:
        inputs: The validated networks.
        host: The Batfish host.
        port: The Batfish port.
        prefix: The per-run network-name prefix (already validated).

    Returns:
        One report per network.

    Raises:
        BatfishServiceError: If Batfish could not be reached or returned an error.
    """
    from pybatfish.client.session import Session  # noqa: PLC0415
    from pybatfish.exception import BatfishException  # noqa: PLC0415

    logging.getLogger("pybatfish").setLevel(logging.WARNING)
    try:
        session = Session(host=host, port=port)
        with temporary_network(session, prefix) as network:
            LOGGER.info("versions: %s; network: %s", _tool_versions(session), network)
            backend = BatfishBackend(session)
            return [check_network(backend, item) for item in inputs]
    except (OSError, BatfishException) as exc:
        # requests' ConnectionError and HTTPError derive from OSError.
        raise BatfishServiceError(f"Batfish at {host}:{port} failed: {exc}") from exc


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser for :func:`main`.
    """
    parser = argparse.ArgumentParser(
        description="Check that every baseline network satisfies all six rules in Batfish."
    )
    parser.add_argument(
        "networks",
        nargs="*",
        default=list(DEFAULT_NETWORKS),
        help="network names (default: T1 T2 T3)",
    )
    parser.add_argument(
        "--networks-dir",
        type=Path,
        default=NETWORKS_DIR,
        help="folder that holds the networks (default: networks/)",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Batfish host (default 127.0.0.1)")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Batfish port (default 9996)"
    )
    parser.add_argument(
        "--network-prefix",
        default=NETWORK_PREFIX,
        help="prefix of the per-run Batfish network; a random suffix is added",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the baseline check and return the exit code.

    Exit codes: 0 every network is OK; 1 a rule does not hold, a file is missing or did not pass,
    or the edges differ; 2 an input was rejected (nothing is sent to Batfish); 3 Batfish could not
    be reached or returned an error.

    Args:
        argv: The arguments without the program name; ``None`` means ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    try:
        if not NETWORK_PREFIX_PATTERN.fullmatch(args.network_prefix):
            raise BaselineInputError(
                f"network prefix {args.network_prefix!r} must be 1-48 characters of "
                "[A-Za-z0-9_-], starting with a letter or digit"
            )
        inputs = [load_network(args.networks_dir, name) for name in args.networks]
    except BaselineInputError as exc:
        LOGGER.error("baseline: %s", exc)
        return EXIT_BAD_INPUT

    try:
        reports = _run_with_batfish(inputs, args.host, args.port, args.network_prefix)
    except BatfishServiceError as exc:
        LOGGER.error("baseline: %s", exc)
        return EXIT_SERVICE_ERROR

    for report in reports:
        LOGGER.info("%s", format_report(report))
    failed = [report.name for report in reports if not report.ok]
    if failed:
        LOGGER.error("baseline: FAILED in %s", ", ".join(failed))
        return EXIT_FAILED
    LOGGER.info("baseline: OK, all rules hold in %s", ", ".join(r.name for r in reports))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
