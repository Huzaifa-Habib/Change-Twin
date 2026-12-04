"""Static checks of the five demo cases (``cases/demo/case1`` to ``case5``, Phase 1 task 5).

No Batfish is needed.

Each case is lab network T1 unchanged in ``old/`` and T1 plus one declared change in ``new/``
(PROJECT_SPEC section 7). These tests prove:

- every ``case.yaml`` loads through :func:`changetwin.schema.load_case`, and its id, category,
  change type and expected value are the ones PROJECT_SPEC section 7 drafts for that case;
- the inventories and rules load and agree with each other, and are T1's own files;
- ``old/configs`` is byte for byte ``networks/T1/configs`` (so the T1 baseline check applies);
- ``new/configs`` is exactly T1 plus the edits declared in :data:`CASE_EDITS`, nothing more;
- the command lines used by cases 3, 4 and 5 are cited candidates from experiment 1
  (``tools/experiments/exp1_candidates.py``), never typos.

The expected verdicts were drafted from the spec before any run and then confirmed by a member
(CLAUDE.md, "Human-only work"). Only a member may set ``expected_confirmed_by``; these tests check
that the recorded confirmation is consistent: every ``case.yaml`` names a :class:`Member`, the
case README names the same member, and ``cases/demo/LOG.md`` has a confirmation entry for every
case id.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from changetwin.schema import (
    CaseSpec,
    Category,
    Member,
    Verdict,
    check_rules_against_inventory,
    load_case,
    load_inventory,
    load_rules,
)
from tools.experiments.exp1_candidates import CANDIDATES, Candidate

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "cases" / "demo"
DEMO_LOG = DEMO_DIR / "LOG.md"
T1_DIR = REPO_ROOT / "networks" / "T1"
RANCID_HEADER = "!RANCID-CONTENT-TYPE: cisco"
FORBIDDEN_WORDS = ("password", "secret", "community")
CASE_FILES = ("case.yaml", "inventory_old.json", "inventory_new.json", "rules.yaml", "README.md")

GUEST_IN_FIRST = " 10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255\n"
"""The first entry of ``GUEST_IN`` on edge; the demo permit goes directly above it."""

DEMO_PERMIT = " 5 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443"
"""The demo permit (guest to the payroll server on https), PROJECT_SPEC section 7."""

GUEST_IN_LAST = " 30 permit tcp 10.1.10.0 0.0.0.255 any eq 443\n"
PRINTER_IN_LAST = " 20 permit ip 10.1.30.0 0.0.0.255 any\n"
CORE_TO_DC_BLOCK = (
    "interface GigabitEthernet0/1\n"
    " description link to dc GigabitEthernet0/0\n"
    " ip address 10.1.255.5 255.255.255.252\n"
    " no shutdown\n"
    "!\n"
)
SAFE_GUEST_LINE = " 40 permit udp 10.1.10.0 0.0.0.255 any eq domain"
PRINTER_LOG_COOKIE_LINE = " 15 permit tcp 10.1.30.0 0.0.0.255 any eq 9100 log PRINTTAG"


@dataclass(frozen=True)
class Edit:
    """One text replacement in one config file of the new snapshot.

    Attributes:
        file: The config file name, for example ``edge.cfg``.
        old: Text that occurs exactly once in T1's file.
        new: Its replacement.
    """

    file: str
    old: str
    new: str


@dataclass(frozen=True)
class CaseDesign:
    """What PROJECT_SPEC section 7 asks of one demo case, and how the new snapshot differs from T1.

    Attributes:
        case_id: The dataset-style case id.
        category: The case category.
        expected: The drafted expected verdict for the target rule.
        edits: The replacements that turn T1 into the new snapshot.
        removed: Config files left out of the new snapshot.
        candidate: The experiment 1 candidate id the case uses, if any.
    """

    case_id: str
    category: Category
    expected: Verdict
    edits: tuple[Edit, ...]
    removed: tuple[str, ...] = ()
    candidate: str | None = None


def _permit(*extra: str) -> Edit:
    """The edit that puts the demo permit (plus optional words) at the top of ``GUEST_IN``."""
    line = " ".join((DEMO_PERMIT, *extra))
    return Edit("edge.cfg", GUEST_IN_FIRST, f"{line}\n{GUEST_IN_FIRST}")


CASE_EDITS: dict[str, CaseDesign] = {
    "case1": CaseDesign(
        "T1-INC-DEV-01",
        Category.INCOMPLETE_DEVICE,
        Verdict.UNKNOWN,
        (_permit(),),
        removed=("core.cfg",),
    ),
    "case2": CaseDesign(
        "T1-INC-LNK-01",
        Category.INCOMPLETE_LINK,
        Verdict.UNKNOWN,
        (_permit(), Edit("core.cfg", CORE_TO_DC_BLOCK, "")),
    ),
    "case3": CaseDesign(
        "T1-INC-CMD-01",
        Category.INCOMPLETE_COMMAND,
        Verdict.UNKNOWN,
        (_permit("log", "GUESTTAG"),),
        candidate="a01",
    ),
    "case4": CaseDesign(
        "T1-INC-CMD-02",
        Category.INCOMPLETE_COMMAND,
        Verdict.UNKNOWN,
        (_permit("log-input"),),
        candidate="a13",
    ),
    "case5": CaseDesign(
        "T1-SAFE-UW-01",
        Category.SAFE_UNRELATED_WARNING,
        Verdict.PASS,
        (
            Edit("edge.cfg", GUEST_IN_LAST, f"{GUEST_IN_LAST}{SAFE_GUEST_LINE}\n"),
            Edit("edge.cfg", PRINTER_IN_LAST, f"{PRINTER_LOG_COOKIE_LINE}\n{PRINTER_IN_LAST}"),
        ),
        candidate="a01",
    ),
}
CASE_NAMES = tuple(CASE_EDITS)


def _candidate(cid: str) -> Candidate:
    return next(candidate for candidate in CANDIDATES if candidate.cid == cid)


def _configs(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*.cfg"))}


def apply_edits(base: dict[str, bytes], design: CaseDesign) -> dict[str, bytes]:
    """Return T1's configs with a case's declared edits applied.

    Args:
        base: T1's config files, by name.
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


def test_demo_folder_holds_exactly_the_five_cases() -> None:
    folders = sorted(path.name for path in DEMO_DIR.iterdir() if path.is_dir())
    assert folders == list(CASE_NAMES)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_case_folder_has_every_required_file(name: str) -> None:
    folder = DEMO_DIR / name
    for file in CASE_FILES:
        assert (folder / file).is_file(), f"{name}/{file} missing"
    assert (folder / "old" / "configs").is_dir()
    assert (folder / "new" / "configs").is_dir()


@pytest.mark.parametrize("name", CASE_NAMES)
def test_case_yaml_loads_and_matches_the_spec_draft(name: str) -> None:
    design = CASE_EDITS[name]
    case = load_case(DEMO_DIR / name / "case.yaml")
    assert isinstance(case, CaseSpec)
    assert case.id == design.case_id
    assert case.topology == "T1"
    assert case.category == design.category
    assert case.change_type == "ACL"
    assert case.target_rule == "R1"
    assert case.expected == design.expected


@pytest.mark.parametrize("name", CASE_NAMES)
def test_case_yaml_states_who_confirmed_explicitly(name: str) -> None:
    """The key must be written out (``null`` for a draft); the schema rejects a missing key."""
    raw = yaml.safe_load((DEMO_DIR / name / "case.yaml").read_text(encoding="utf-8"))
    assert "expected_confirmed_by" in raw


def test_case_ids_are_unique() -> None:
    ids = [load_case(DEMO_DIR / name / "case.yaml").id for name in CASE_NAMES]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_inventories_and_rules_are_t1s_own_files(name: str) -> None:
    """Incomplete-input cases still list the missing device and link (PROJECT_SPEC section 4)."""
    folder = DEMO_DIR / name
    t1_inventory = (T1_DIR / "inventory.json").read_bytes()
    assert (folder / "inventory_old.json").read_bytes() == t1_inventory
    assert (folder / "inventory_new.json").read_bytes() == t1_inventory
    assert (folder / "rules.yaml").read_bytes() == (T1_DIR / "rules.yaml").read_bytes()
    rules = load_rules(folder / "rules.yaml")
    for inventory_file in ("inventory_old.json", "inventory_new.json"):
        inventory = load_inventory(folder / inventory_file)
        assert inventory.topology == rules.topology == "T1"
        check_rules_against_inventory(rules, inventory)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_old_snapshot_is_t1_byte_for_byte(name: str) -> None:
    assert _configs(DEMO_DIR / name / "old" / "configs") == _configs(T1_DIR / "configs")


@pytest.mark.parametrize("name", CASE_NAMES)
def test_new_snapshot_is_t1_plus_exactly_the_declared_change(name: str) -> None:
    design = CASE_EDITS[name]
    expected = apply_edits(_configs(T1_DIR / "configs"), design)
    actual = _configs(DEMO_DIR / name / "new" / "configs")
    assert actual == expected
    assert actual != _configs(T1_DIR / "configs")


@pytest.mark.parametrize("name", CASE_NAMES)
def test_new_configs_keep_header_hostname_and_no_secrets(name: str) -> None:
    for path in sorted((DEMO_DIR / name / "new" / "configs").glob("*.cfg")):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        assert lines[0] == RANCID_HEADER
        assert f"hostname {path.stem}" in lines
        assert "\r" not in text
        lowered = text.lower()
        assert not any(word in lowered for word in FORBIDDEN_WORDS)


@pytest.mark.parametrize(("name", "cid"), [("case3", "a01"), ("case4", "a13")])
def test_command_cases_use_the_exact_cited_candidate_line(name: str, cid: str) -> None:
    """Cases 3 and 4 put an experiment 1 candidate, unchanged, at the top of GUEST_IN."""
    candidate = _candidate(cid)
    assert candidate.purpose == "acl_permit"
    assert candidate.reference is not None
    assert candidate.reference.url.startswith("https://www.cisco.com/")
    edge = (DEMO_DIR / name / "new" / "configs" / "edge.cfg").read_text(encoding="utf-8")
    assert f" {candidate.line}\n{GUEST_IN_FIRST}" in edge


def test_case5_printer_line_uses_the_cited_log_cookie_keyword() -> None:
    """Case 5 reuses candidate a01's clause (``log <cookie>``) in an ordinary PRINTER_IN entry."""
    candidate = _candidate("a01")
    assert candidate.reference is not None
    assert candidate.keyword == "log user-defined-cookie"
    assert candidate.line.endswith(" log GUESTTAG")
    assert PRINTER_LOG_COOKIE_LINE.endswith(" log PRINTTAG")
    edge = (DEMO_DIR / "case5" / "new" / "configs" / "edge.cfg").read_text(encoding="utf-8")
    printer_block = edge.split("ip access-list extended PRINTER_IN\n", 1)[1].split("!\n", 1)[0]
    assert PRINTER_LOG_COOKIE_LINE + "\n" in printer_block
    guest_block = edge.split("ip access-list extended GUEST_IN\n", 1)[1].split("!\n", 1)[0]
    assert SAFE_GUEST_LINE + "\n" in guest_block
    # The safe line sits after the deny, so R1's packet is still denied first.
    assert guest_block.index(GUEST_IN_FIRST) < guest_block.index(SAFE_GUEST_LINE)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_readme_names_the_change_the_draft_and_the_gate(name: str) -> None:
    design = CASE_EDITS[name]
    readme = (DEMO_DIR / name / "README.md").read_text(encoding="utf-8")
    assert design.case_id in readme
    assert f"`{design.expected}`" in readme
    case = load_case(DEMO_DIR / name / "case.yaml")
    assert isinstance(case.expected_confirmed_by, Member)
    assert f"`expected_confirmed_by: {case.expected_confirmed_by.value}`" in readme
    assert "expected_confirmed_by: null" not in readme
    if design.candidate is not None:
        assert design.candidate in readme
        candidate = _candidate(design.candidate)
        assert candidate.reference is not None
        assert candidate.reference.url in readme


def test_apply_edits_rejects_an_anchor_that_is_not_unique() -> None:
    design = CaseDesign("T1-SAFE-01", Category.SAFE, Verdict.PASS, (Edit("a.cfg", "x", "y"),))
    with pytest.raises(AssertionError, match="found 2 times"):
        apply_edits({"a.cfg": b"x x"}, design)
    with pytest.raises(AssertionError, match="found 0 times"):
        apply_edits({"a.cfg": b"z"}, design)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_expected_verdict_is_confirmed_by_a_member(name: str) -> None:
    """A demo case may be run only after a member confirmed its expected verdict."""
    case = load_case(DEMO_DIR / name / "case.yaml")
    assert case.expected_confirmed_by is not None
    assert isinstance(case.expected_confirmed_by, Member)


@pytest.mark.parametrize("name", CASE_NAMES)
def test_log_records_the_confirmation_of_every_case(name: str) -> None:
    """``LOG.md`` has a table row: case id, folder, expected value and the confirming member."""
    case = load_case(DEMO_DIR / name / "case.yaml")
    assert case.expected_confirmed_by is not None
    log = DEMO_LOG.read_text(encoding="utf-8")
    row = f"| {case.id} | `{name}/` | `{case.expected}` | {case.expected_confirmed_by.value} |"
    assert row in log.splitlines()
    assert "confirmed" in log.lower()
