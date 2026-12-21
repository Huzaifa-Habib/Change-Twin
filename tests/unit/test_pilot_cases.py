"""Static checks of the 20 pilot case folders (``cases/pilot/``, Phase 3 task 2, decision D1).

No Batfish is needed, and no case is run: the expected verdicts are drafts written before any run
(CLAUDE.md, "Verification and regression"). These tests prove:

- the mix of decision D1: 5 ACL violations, 5 route violations, 2 each of missing device, missing
  link and unsupported command, 3 safe cases and 1 safe case with an unrelated warning, spread over
  T1 (6), T2 (7) and T3 (7);
- every ``case.yaml`` loads through :func:`changetwin.schema.load_case`, and every folder loads
  through :func:`changetwin.pipeline.load_case_folder` (inventories, rules, snapshot folders, and
  the change type from the block diff, which also refuses an out-of-scope change);
- ids are unique, do not collide with the five demo ids (issue #58), and every case is a draft:
  ``expected_confirmed_by`` is written out and is ``null`` (a member confirms it, never an agent);
- the snapshots hold only ``configs/*.cfg``; ``old/`` is the lab network byte for byte, and ``new/``
  is the network plus exactly the edits declared here, nothing more;
- each edit lands where its category needs it, read from M1's dependency sets: the changed blocks
  are in the target rule's dependency set, a removed device or link is on the rule's path, and the
  unrelated warning of the ``safe_unrelated_warning`` case is outside it;
- every unsupported command is an experiment 1 candidate with a Cisco reference, never a typo;
- ``cases/pilot/LOG.md`` lists every case with an empty "confirmed by" cell.

**Case ids.** D1 names the pilot ids with a ``P`` number (``T2-RTE-P01``). The schema's
``DATASET_CASE_ID_PATTERN`` (``Tn-<code>-NN``) did not accept that form when the folders were made,
so until task 3 widens it and the folders are renamed each case uses the interim id
``Tn-<code>-9k`` for ``Pk`` (``T2-RTE-P01`` is ``T2-RTE-91``). The Phase 4
generator numbers at most 15 cases per category and network, so the 9x range cannot collide.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from changetwin.dependency import BlockRef, dependency_set
from changetwin.pipeline import load_case_folder
from changetwin.schema import (
    DATASET_CASE_ID_PATTERN,
    Category,
    ChangeType,
    Verdict,
    load_case,
    load_inventory,
    load_rules,
)
from tools.experiments.exp1_candidates import CANDIDATES, Candidate

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES_DIR = REPO_ROOT / "cases"
PILOT_DIR = CASES_DIR / "pilot"
PILOT_LOG = PILOT_DIR / "LOG.md"
NETWORKS_DIR = REPO_ROOT / "networks"
RANCID_HEADER = "!RANCID-CONTENT-TYPE: cisco"
FORBIDDEN_WORDS = ("password", "secret", "community")
CASE_FILES = ("case.yaml", "inventory_old.json", "inventory_new.json", "rules.yaml")
DEMO_IDS = frozenset(
    {"T1-INC-DEV-01", "T1-INC-LNK-01", "T1-INC-CMD-01", "T1-INC-CMD-02", "T1-SAFE-UW-01"}
)
DRAFT_NOTE = "expected drafted by owais-m1 for Hasan's review"

D1_CATEGORIES = {
    Category.ACL_VIOLATION: 5,
    Category.ROUTE_VIOLATION: 5,
    Category.INCOMPLETE_DEVICE: 2,
    Category.INCOMPLETE_LINK: 2,
    Category.INCOMPLETE_COMMAND: 2,
    Category.SAFE: 3,
    Category.SAFE_UNRELATED_WARNING: 1,
}
D1_NETWORKS = {"T1": 6, "T2": 7, "T3": 7}
D1_TOTAL = 20


@dataclass(frozen=True)
class Edit:
    """One text replacement in one config file of the new snapshot.

    Attributes:
        file: The config file name, for example ``edge.cfg``.
        old: Text that occurs exactly once in the network's file.
        new: Its replacement.
    """

    file: str
    old: str
    new: str


@dataclass(frozen=True)
class PilotDesign:
    """One pilot case: what it is and exactly how its new snapshot differs from the network.

    Attributes:
        case_id: The interim schema id (``Tn-<code>-9k``).
        d1_id: The id in decision D1's form (``Tn-<code>-Pk``).
        topology: ``T1``, ``T2`` or ``T3``.
        category: The case category.
        change_type: ``ACL`` or ``ROUTE``.
        target_rule: The rule the change is aimed at.
        edits: The replacements that turn the network into the new snapshot.
        blocks: ``(device, block header)`` of every changed ACL or routing block, or of a changed
            interface; each must be in the target rule's dependency set.
        removed: Config files left out of the new snapshot (``incomplete_device``).
        removed_link: ``(device, interface)`` of a removed interface (``incomplete_link``).
        candidate: The experiment 1 candidate id of an unsupported command, if any.
        unrelated: ``(device, block header)`` holding the unrelated warning
            (``safe_unrelated_warning``); it must be outside the target rule's dependency set.
    """

    case_id: str
    d1_id: str
    topology: str
    category: Category
    change_type: ChangeType
    target_rule: str
    edits: tuple[Edit, ...]
    blocks: tuple[tuple[str, str], ...]
    removed: tuple[str, ...] = ()
    removed_link: tuple[str, str] | None = None
    candidate: str | None = None
    unrelated: tuple[str, str] | None = None


GUEST_IN = "ip access-list extended GUEST_IN"
PRINTER_IN = "ip access-list extended PRINTER_IN"
OSPF = "router ospf 1"


def _interface_block(description: str, address: str) -> str:
    """The text of a whole ``interface`` block of the lab configs, header to ``!``."""
    return f" description {description}\n ip address {address}\n no shutdown\n!\n"


T1_CORE_TO_ACC = "interface GigabitEthernet0/2\n" + _interface_block(
    "link to acc GigabitEthernet0/0", "10.1.255.9 255.255.255.252"
)
T3_WANBR_TO_BRCORE = "interface GigabitEthernet0/0\n" + _interface_block(
    "link to br-core GigabitEthernet0/0", "10.3.255.21 255.255.255.252"
)
T2_PAYROLL_OUT = (
    "ip access-list extended PAYROLL_OUT\n"
    " remark payroll server: https only from the mgmt zone\n"
    " 10 permit tcp 10.2.99.0 0.0.0.255 host 10.2.200.10 eq 443\n"
    " 20 deny tcp any host 10.2.200.10 eq 443\n"
    " 30 permit ip any any\n"
    "!\n"
)
T2_FLOOR2_TAIL = " network 10.2.20.0 0.0.0.255 area 0\n!\nend\n"


def _before(file: str, anchor: str, line: str) -> Edit:
    """Insert ``line`` directly above the line ``anchor`` (both without the newline)."""
    return Edit(file, f"{anchor}\n", f"{line}\n{anchor}\n")


def _after(file: str, anchor: str, line: str) -> Edit:
    """Insert ``line`` directly below the line ``anchor`` (both without the newline)."""
    return Edit(file, f"{anchor}\n", f"{anchor}\n{line}\n")


def _drop(file: str, text: str) -> Edit:
    """Remove ``text`` (whole lines, with their newlines)."""
    return Edit(file, text, "")


def _swap(file: str, old: str, new: str) -> Edit:
    """Replace the line ``old`` with ``new`` (both without the newline)."""
    return Edit(file, f"{old}\n", f"{new}\n")


A05 = "match-any +syn +ack"
A06 = "match-all +syn -ack"
A09 = "precedence 5"

DESIGNS: tuple[PilotDesign, ...] = (
    # ------------------------------------------------------------------ T1 (6)
    PilotDesign(
        "T1-ACL-91", "T1-ACL-P01", "T1", Category.ACL_VIOLATION, ChangeType.ACL, "R5",
        (_before("edge.cfg", " 10 deny ip 10.1.30.0 0.0.0.255 10.1.20.0 0.0.0.255",
                 " 5 permit ip 10.1.30.0 0.0.0.255 10.1.20.0 0.0.0.255"),),
        (("edge", PRINTER_IN),),
    ),
    PilotDesign(
        "T1-ACL-92", "T1-ACL-P02", "T1", Category.ACL_VIOLATION, ChangeType.ACL, "R2",
        (_before("edge.cfg", " 20 permit tcp 10.1.10.0 0.0.0.255 any eq www",
                 " 15 deny tcp 10.1.10.0 0.0.0.255 any eq www"),),
        (("edge", GUEST_IN),),
    ),
    PilotDesign(
        "T1-RTE-91", "T1-RTE-P01", "T1", Category.ROUTE_VIOLATION, ChangeType.ROUTE, "R3",
        (_drop("core.cfg", "ip route 10.1.201.0 255.255.255.0 10.1.255.6\n"),),
        (("core", "ip route 10.1.201.0 255.255.255.0 10.1.255.6"),),
    ),
    PilotDesign(
        "T1-RTE-92", "T1-RTE-P02", "T1", Category.ROUTE_VIOLATION, ChangeType.ROUTE, "R6",
        (_swap("core.cfg", "ip route 10.1.250.3 255.255.255.255 10.1.255.6",
               "ip route 10.1.250.3 255.255.255.255 10.1.255.10"),),
        (("core", "ip route 10.1.250.3 255.255.255.255 10.1.255.6"),
         ("core", "ip route 10.1.250.3 255.255.255.255 10.1.255.10")),
    ),
    PilotDesign(
        "T1-INC-LNK-91", "T1-INC-LNK-P01", "T1", Category.INCOMPLETE_LINK, ChangeType.ACL, "R5",
        (_drop("edge.cfg", " 10 deny ip 10.1.30.0 0.0.0.255 10.1.20.0 0.0.0.255\n"),
         _drop("core.cfg", T1_CORE_TO_ACC)),
        (("edge", PRINTER_IN),),
        removed_link=("core", "GigabitEthernet0/2"),
    ),
    PilotDesign(
        "T1-SAFE-91", "T1-SAFE-P01", "T1", Category.SAFE, ChangeType.ACL, "R1",
        (_after("edge.cfg", " 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443",
                " 40 permit icmp 10.1.10.0 0.0.0.255 any echo"),),
        (("edge", GUEST_IN),),
    ),
    # ------------------------------------------------------------------ T2 (7)
    PilotDesign(
        "T2-ACL-91", "T2-ACL-P01", "T2", Category.ACL_VIOLATION, ChangeType.ACL, "R4",
        (_after("dc.cfg", " ip address 10.2.200.1 255.255.255.0",
                " ip access-group PAYROLL_OUT out"),
         Edit("dc.cfg", f"{OSPF}\n", f"{T2_PAYROLL_OUT}{OSPF}\n")),
        (("dc", "ip access-list extended PAYROLL_OUT"), ("dc", "interface GigabitEthernet0/2")),
    ),
    PilotDesign(
        "T2-ACL-92", "T2-ACL-P02", "T2", Category.ACL_VIOLATION, ChangeType.ACL, "R5",
        (_swap("floor1.cfg", " 10 deny ip 10.2.30.0 0.0.0.255 10.2.20.0 0.0.0.255",
               " 10 deny ip 10.2.30.0 0.0.0.255 10.2.21.0 0.0.0.255"),),
        (("floor1", PRINTER_IN),),
    ),
    PilotDesign(
        "T2-RTE-91", "T2-RTE-P01", "T2", Category.ROUTE_VIOLATION, ChangeType.ROUTE, "R3",
        # Redesigned 22 Dec 2026 (issue #114): was dc's dns `network` line removed, which sent the
        # traffic on edge's default to the ISP. A discard route at floor2 drops it inside the lab.
        (Edit("floor2.cfg", T2_FLOOR2_TAIL, T2_FLOOR2_TAIL.replace(
            "!\nend\n", "!\nip route 10.2.201.0 255.255.255.0 Null0\n!\nend\n")),),
        (("floor2", "ip route 10.2.201.0 255.255.255.0 Null0"),),
    ),
    PilotDesign(
        "T2-INC-DEV-91", "T2-INC-DEV-P01", "T2", Category.INCOMPLETE_DEVICE, ChangeType.ACL, "R5",
        (_before("floor1.cfg", " 10 deny ip 10.2.30.0 0.0.0.255 10.2.20.0 0.0.0.255",
                 " 5 permit ip 10.2.30.0 0.0.0.255 10.2.20.0 0.0.0.255"),),
        (("floor1", PRINTER_IN),),
        removed=("floor2.cfg",),
    ),
    PilotDesign(
        "T2-INC-CMD-91", "T2-INC-CMD-P01", "T2", Category.INCOMPLETE_COMMAND, ChangeType.ACL, "R1",
        (_before("floor1.cfg", " 10 deny ip 10.2.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
                 f" 5 permit tcp 10.2.10.0 0.0.0.255 host 10.2.200.10 eq 443 {A05}"),),
        (("floor1", GUEST_IN),),
        candidate="a05",
    ),
    PilotDesign(
        "T2-SAFE-91", "T2-SAFE-P01", "T2", Category.SAFE, ChangeType.ROUTE, "R4",
        (_after("floor2.cfg", " ip address 10.2.255.21 255.255.255.252", " ip ospf cost 50"),),
        (("floor2", "interface GigabitEthernet0/0"),),
    ),
    PilotDesign(
        "T2-SAFE-UW-91", "T2-SAFE-UW-P01", "T2", Category.SAFE_UNRELATED_WARNING, ChangeType.ACL,
        "R1",
        (_after("floor1.cfg", " 30 permit tcp 10.2.10.0 0.0.0.255 any eq 443",
                " 40 permit icmp 10.2.10.0 0.0.0.255 any echo"),
         _before("floor1.cfg", " 20 permit ip 10.2.30.0 0.0.0.255 any",
                 f" 15 permit tcp 10.2.30.0 0.0.0.255 any eq 443 {A09}")),
        (("floor1", GUEST_IN),),
        candidate="a09",
        unrelated=("floor1", PRINTER_IN),
    ),
    # ------------------------------------------------------------------ T3 (7)
    PilotDesign(
        "T3-ACL-91", "T3-ACL-P01", "T3", Category.ACL_VIOLATION, ChangeType.ACL, "R2",
        (_swap("br-acc.cfg", " 30 permit tcp 10.3.10.0 0.0.0.255 any eq 443",
               " 30 permit tcp 10.3.10.0 0.0.0.255 any eq 8443"),),
        (("br-acc", GUEST_IN),),
    ),
    PilotDesign(
        "T3-RTE-91", "T3-RTE-P01", "T3", Category.ROUTE_VIOLATION, ChangeType.ROUTE, "R4",
        (_drop("wan-br.cfg", "ip route 0.0.0.0 0.0.0.0 10.3.255.17\n"),),
        (("wan-br", "ip route 0.0.0.0 0.0.0.0 10.3.255.17"),),
    ),
    PilotDesign(
        "T3-RTE-92", "T3-RTE-P02", "T3", Category.ROUTE_VIOLATION, ChangeType.ROUTE, "R6",
        # Redesigned 22 Dec 2026 (issue #114): was wan-hq's static route to br-acc's loopback
        # removed, which sent the traffic on hq-edge's default to the ISP. wan-br's new host route
        # points back over the WAN at wan-hq, so the traffic loops between wan-hq and wan-br.
        (_after("wan-br.cfg", "ip route 0.0.0.0 0.0.0.0 10.3.255.17",
                "ip route 10.3.250.8 255.255.255.255 10.3.255.17"),),
        (("wan-br", "ip route 10.3.250.8 255.255.255.255 10.3.255.17"),),
    ),
    PilotDesign(
        "T3-INC-DEV-91", "T3-INC-DEV-P01", "T3", Category.INCOMPLETE_DEVICE, ChangeType.ROUTE, "R4",
        (_drop("hq-dc.cfg", " network 10.3.200.0 0.0.0.255 area 0\n"),),
        (("hq-dc", OSPF),),
        removed=("hq-core.cfg",),
    ),
    PilotDesign(
        "T3-INC-LNK-91", "T3-INC-LNK-P01", "T3", Category.INCOMPLETE_LINK, ChangeType.ROUTE, "R3",
        (_after("hq-core.cfg", " router-id 10.3.250.2", " passive-interface GigabitEthernet0/1"),
         _drop("wan-br.cfg", T3_WANBR_TO_BRCORE)),
        (("hq-core", OSPF),),
        removed_link=("wan-br", "GigabitEthernet0/0"),
    ),
    PilotDesign(
        "T3-INC-CMD-91", "T3-INC-CMD-P01", "T3", Category.INCOMPLETE_COMMAND, ChangeType.ACL, "R1",
        (_before("br-acc.cfg", " 10 deny ip 10.3.10.0 0.0.0.255 10.0.0.0 0.255.255.255",
                 f" 5 permit tcp 10.3.10.0 0.0.0.255 host 10.3.200.10 eq 443 {A06}"),),
        (("br-acc", GUEST_IN),),
        candidate="a06",
    ),
    PilotDesign(
        "T3-SAFE-91", "T3-SAFE-P01", "T3", Category.SAFE, ChangeType.ACL, "R5",
        (_before("br-acc.cfg", " 20 permit ip 10.3.30.0 0.0.0.255 any",
                 " 15 deny ip 10.3.30.0 0.0.0.255 10.3.99.0 0.0.0.255"),),
        (("br-acc", PRINTER_IN),),
    ),
)  # fmt: skip
BY_ID = {design.case_id: design for design in DESIGNS}
CASE_IDS = tuple(BY_ID)
CANDIDATE_CLAUSES = {"a05": A05, "a06": A06, "a09": A09}


def _candidate(cid: str) -> Candidate:
    return next(candidate for candidate in CANDIDATES if candidate.cid == cid)


def _configs(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*.cfg"))}


def _texts(folder: Path) -> dict[str, str]:
    return {path.stem: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.cfg"))}


def apply_edits(base: dict[str, bytes], design: PilotDesign) -> dict[str, bytes]:
    """Return a network's configs with a case's declared edits applied.

    Args:
        base: The network's config files, by name.
        design: The case design.

    Returns:
        The expected new snapshot, by file name.

    Raises:
        AssertionError: If an edit's ``old`` text does not occur exactly once.
    """
    files = {name: data.decode("utf-8") for name, data in base.items()}
    for edit in design.edits:
        count = files[edit.file].count(edit.old)
        assert count == 1, f"{edit.file}: anchor found {count} times"
        files[edit.file] = files[edit.file].replace(edit.old, edit.new)
    for name in design.removed:
        del files[name]
    return {name: text.encode("utf-8") for name, text in files.items()}


# ---------------------------------------------------------------- the mix (decision D1)


def test_design_table_follows_decision_d1() -> None:
    assert Counter(design.category for design in DESIGNS) == D1_CATEGORIES
    assert Counter(design.topology for design in DESIGNS) == D1_NETWORKS
    assert len(DESIGNS) == D1_TOTAL


def test_pilot_folder_holds_exactly_the_twenty_cases() -> None:
    folders = sorted(path.name for path in PILOT_DIR.iterdir() if path.is_dir())
    assert folders == sorted(CASE_IDS)


def test_loaded_cases_follow_decision_d1() -> None:
    cases = [load_case(PILOT_DIR / case_id / "case.yaml") for case_id in CASE_IDS]
    assert Counter(case.category for case in cases) == D1_CATEGORIES
    assert Counter(str(case.topology) for case in cases) == D1_NETWORKS


def test_ids_are_unique_and_never_a_demo_id() -> None:
    ids = [load_case(PILOT_DIR / case_id / "case.yaml").id for case_id in CASE_IDS]
    assert len(set(ids)) == len(ids) == D1_TOTAL
    assert not set(ids) & DEMO_IDS
    demo_ids = {load_case(path).id for path in (CASES_DIR / "demo").glob("case*/case.yaml")}
    assert demo_ids == DEMO_IDS


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_interim_id_maps_to_the_d1_id(design: PilotDesign) -> None:
    """``Tn-<code>-9k`` stands for D1's ``Tn-<code>-Pk`` until the folders are renamed."""
    assert re.fullmatch(DATASET_CASE_ID_PATTERN, design.case_id)
    prefix, number = design.case_id.rsplit("-", 1)
    assert number.startswith("9")
    assert design.d1_id == f"{prefix}-P0{number[1]}"
    # No assertion on whether the pattern accepts the P form (issue #115). The old check that it
    # rejected `Tn-<code>-Pk` described an interim limitation, not product behaviour, and fails once
    # PR #113 widens DATASET_CASE_ID_PATTERN; #113 has its own tests that P ids are accepted. This
    # test passes with either pattern. The `-9k` to `-Pk` folder rename follows after #113 merges.


# ---------------------------------------------------------------- case.yaml and folders


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_case_folder_has_every_required_file_and_nothing_else(design: PilotDesign) -> None:
    folder = PILOT_DIR / design.case_id
    names = sorted(path.name for path in folder.iterdir())
    assert names == sorted((*CASE_FILES, "new", "old"))
    for snapshot in ("old", "new"):
        assert sorted(path.name for path in (folder / snapshot).iterdir()) == ["configs"]
        files = list((folder / snapshot / "configs").iterdir())
        assert files
        for path in files:
            assert path.is_file()
            assert not path.is_symlink()
            assert path.suffix == ".cfg"


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_case_yaml_loads_and_matches_the_design(design: PilotDesign) -> None:
    case = load_case(PILOT_DIR / design.case_id / "case.yaml")
    assert case.id == design.case_id
    assert case.topology == design.topology
    assert case.category == design.category
    assert case.change_type == design.change_type
    assert case.target_rule == design.target_rule
    expected = Verdict.FAIL if "violation" in design.category else None
    if expected is not None:
        assert case.expected == expected
    elif design.category.startswith("incomplete"):
        assert case.expected == Verdict.UNKNOWN
    else:
        assert case.expected == Verdict.PASS


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_expected_is_an_unconfirmed_draft(design: PilotDesign) -> None:
    """The key is written out and ``null``: only a member may set a name (CLAUDE.md)."""
    path = PILOT_DIR / design.case_id / "case.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "expected_confirmed_by" in raw
    assert raw["expected_confirmed_by"] is None
    assert load_case(path).expected_confirmed_by is None


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_case_yaml_comment_marks_the_draft_and_the_d1_id(design: PilotDesign) -> None:
    text = (PILOT_DIR / design.case_id / "case.yaml").read_text(encoding="utf-8")
    comments = "\n".join(line for line in text.splitlines() if line.startswith("#"))
    assert DRAFT_NOTE in comments
    assert design.d1_id in comments


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_case_folder_loads_through_the_pipeline_boundary(design: PilotDesign) -> None:
    """Inputs, snapshot folders and the change type from the diff (no Batfish)."""
    case = load_case_folder(PILOT_DIR / design.case_id, base=CASES_DIR)
    assert case.case_id == design.case_id
    assert case.change_type == design.change_type
    assert case.spec is not None


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_inventories_and_rules_are_the_networks_own_files(design: PilotDesign) -> None:
    """Incomplete-input cases still list the missing device and link (PROJECT_SPEC section 4)."""
    folder = PILOT_DIR / design.case_id
    network = NETWORKS_DIR / design.topology
    inventory = (network / "inventory.json").read_bytes()
    assert (folder / "inventory_old.json").read_bytes() == inventory
    assert (folder / "inventory_new.json").read_bytes() == inventory
    assert (folder / "rules.yaml").read_bytes() == (network / "rules.yaml").read_bytes()


# ---------------------------------------------------------------- snapshots


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_old_snapshot_is_the_network_byte_for_byte(design: PilotDesign) -> None:
    old = _configs(PILOT_DIR / design.case_id / "old" / "configs")
    assert old == _configs(NETWORKS_DIR / design.topology / "configs")


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_new_snapshot_is_the_network_plus_exactly_the_declared_change(
    design: PilotDesign,
) -> None:
    network = _configs(NETWORKS_DIR / design.topology / "configs")
    actual = _configs(PILOT_DIR / design.case_id / "new" / "configs")
    assert actual == apply_edits(network, design)
    changed = {name for name in network if actual.get(name) != network[name]}
    assert changed == {edit.file for edit in design.edits} | set(design.removed)


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_new_configs_keep_header_hostname_and_no_secrets(design: PilotDesign) -> None:
    for path in sorted((PILOT_DIR / design.case_id / "new" / "configs").glob("*.cfg")):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        assert lines[0] == RANCID_HEADER
        assert f"hostname {path.stem}" in lines
        assert "\r" not in text
        lowered = text.lower()
        assert not any(word in lowered for word in FORBIDDEN_WORDS)


# ---------------------------------------------------------------- where each edit lands


def _dependency(design: PilotDesign, snapshot: str) -> frozenset[BlockRef]:
    folder = PILOT_DIR / design.case_id
    inventory = load_inventory(folder / f"inventory_{snapshot}.json")
    rule = next(r for r in load_rules(folder / "rules.yaml").rules if r.id == design.target_rule)
    return dependency_set(inventory, rule, _texts(folder / snapshot / "configs")).blocks


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_changed_blocks_are_in_the_target_rules_dependency_set(design: PilotDesign) -> None:
    blocks = _dependency(design, "old") | _dependency(design, "new")
    for device, header in design.blocks:
        assert BlockRef(device, header) in blocks, f"{device}: {header}"


@pytest.mark.parametrize(
    "design", [d for d in DESIGNS if d.removed], ids=[d.case_id for d in DESIGNS if d.removed]
)
def test_missing_device_is_on_the_target_rules_path(design: PilotDesign) -> None:
    folder = PILOT_DIR / design.case_id
    inventory = load_inventory(folder / "inventory_new.json")
    rule = next(r for r in load_rules(folder / "rules.yaml").rules if r.id == design.target_rule)
    dep = dependency_set(inventory, rule, _texts(folder / "new" / "configs"))
    assert dep.devices_without_config == tuple(name.removesuffix(".cfg") for name in design.removed)


@pytest.mark.parametrize(
    "design",
    [d for d in DESIGNS if d.removed_link],
    ids=[d.case_id for d in DESIGNS if d.removed_link],
)
def test_missing_link_is_on_the_target_rules_path(design: PilotDesign) -> None:
    assert design.removed_link is not None
    device, interface = design.removed_link
    folder = PILOT_DIR / design.case_id
    inventory = load_inventory(folder / "inventory_new.json")
    rule = next(r for r in load_rules(folder / "rules.yaml").rules if r.id == design.target_rule)
    dep = dependency_set(inventory, rule, _texts(folder / "new" / "configs"))
    ends = {(link.a, link.a_if) for link in dep.links} | {(link.b, link.b_if) for link in dep.links}
    assert (device, interface) in ends
    new_text = (folder / "new" / "configs" / f"{device}.cfg").read_text(encoding="utf-8")
    old_text = (folder / "old" / "configs" / f"{device}.cfg").read_text(encoding="utf-8")
    assert f"interface {interface}\n" in old_text
    assert f"interface {interface}\n" not in new_text


def test_unrelated_warning_is_outside_the_target_rules_dependency_set() -> None:
    (design,) = [d for d in DESIGNS if d.category is Category.SAFE_UNRELATED_WARNING]
    assert design.unrelated is not None
    blocks = _dependency(design, "old") | _dependency(design, "new")
    assert BlockRef(*design.unrelated) not in blocks


# ---------------------------------------------------------------- unsupported commands


@pytest.mark.parametrize(
    "design",
    [d for d in DESIGNS if d.candidate],
    ids=[d.case_id for d in DESIGNS if d.candidate],
)
def test_unsupported_commands_are_cited_experiment_1_candidates(design: PilotDesign) -> None:
    """The clause is the cited candidate's own words, on the same ``permit tcp`` form."""
    assert design.candidate is not None
    candidate = _candidate(design.candidate)
    assert candidate.purpose == "acl_permit"
    assert candidate.reference is not None
    assert candidate.reference.url.startswith("https://www.cisco.com/")
    clause = CANDIDATE_CLAUSES[design.candidate]
    assert candidate.line.endswith(f" eq 443 {clause}")
    added = [edit.new for edit in design.edits if clause in edit.new]
    assert len(added) == 1
    assert f" eq 443 {clause}\n" in added[0]


def test_command_cases_use_the_candidates_that_flag_the_line_itself() -> None:
    """a05 and a06 are UNRECOGNIZED on their own line, and the R1 packet matches them in IOS."""
    commands = [d for d in DESIGNS if d.category is Category.INCOMPLETE_COMMAND]
    assert sorted(d.candidate for d in commands) == ["a05", "a06"]
    assert all(d.target_rule == "R1" for d in commands)


# ---------------------------------------------------------------- LOG.md


@pytest.mark.parametrize("design", DESIGNS, ids=CASE_IDS)
def test_log_lists_every_case_with_an_empty_confirmation(design: PilotDesign) -> None:
    case = load_case(PILOT_DIR / design.case_id / "case.yaml")
    row = (
        f"| {case.id} | {design.d1_id} | `{design.case_id}/` | `{case.category}` | "
        f"{case.target_rule} | `{case.expected}` |  |"
    )
    assert row in PILOT_LOG.read_text(encoding="utf-8").splitlines()


def test_log_names_the_human_gate() -> None:
    log = PILOT_LOG.read_text(encoding="utf-8")
    assert "Human gate" in log
    assert "expected_confirmed_by" in log


def test_apply_edits_rejects_an_anchor_that_is_not_unique() -> None:
    design = PilotDesign(
        "T1-SAFE-99", "T1-SAFE-P09", "T1", Category.SAFE, ChangeType.ACL, "R1",
        (Edit("a.cfg", "x", "y"),), (),
    )  # fmt: skip
    with pytest.raises(AssertionError, match="found 2 times"):
        apply_edits({"a.cfg": b"x x"}, design)
    with pytest.raises(AssertionError, match="found 0 times"):
        apply_edits({"a.cfg": b"z"}, design)
