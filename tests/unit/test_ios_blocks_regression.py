"""Regression and functional tests of :mod:`changetwin.ios_blocks` on real repository files.

- **Regression:** the lab networks T1 to T3, the five demo cases and the experiment 2 fixture are
  split into blocks; the block ranges are hand-checked against the files, and every Batfish
  ``parseWarning`` saved in ``evidence/demo/`` (Phase 1 task 6) maps to the block named in the case
  README (for example demo case 3, line 37, ``GUEST_IN``). The Batfish rows are read from the saved
  JSON exactly as Batfish wrote them; nothing is invented.
- **Functional:** demo cases 2 and 3 end to end without Batfish: block diff, warning mapping and a
  patched copy that undoes the change, with the input folder byte-identical afterwards (ADR 0006).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from changetwin.ios_blocks import (
    BlockKind,
    ChangeStatus,
    EditAction,
    LineEdit,
    ParsedConfig,
    diff_snapshots,
    locate,
    parse_config,
    patched_copy,
    read_snapshot,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NETWORKS = REPO_ROOT / "networks"
DEMO = REPO_ROOT / "cases" / "demo"
EVIDENCE = REPO_ROOT / "evidence" / "demo"
EXPERIMENTS = REPO_ROOT / "tests" / "integration" / "fixtures" / "experiments"

GUEST_IN = "ip access-list extended GUEST_IN"
PRINTER_IN = "ip access-list extended PRINTER_IN"


def sha256_tree(root: Path) -> dict[str, str]:
    """Return the SHA-256 of every file under ``root``, keyed by relative POSIX path."""
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def saved_parse_warnings(case: str, side: str) -> list[tuple[str, int]]:
    """Return (Filename, Line) of every saved ``parseWarning`` row of a demo case snapshot."""
    answer = json.loads((EVIDENCE / case / side / "parseWarning.json").read_text(encoding="utf-8"))
    return [
        (row["Filename"], row["Line"])
        for element in answer["answerElements"]
        for row in element["rows"]
    ]


def independent_ranges(config: ParsedConfig, prefix: str) -> list[tuple[int, int]]:
    """An oracle for multi-line blocks: from a header with ``prefix`` to the line before ``!``."""
    texts = [line.text for line in config.lines]
    ranges = []
    for index, text in enumerate(texts):
        if text.startswith(prefix):
            end = index
            while end + 1 < len(texts) and texts[end + 1].startswith((" ", "\t")):
                end += 1
            ranges.append((index + 1, end + 1))
    return ranges


# ---------------------------------------------------------------- lab networks


@pytest.mark.parametrize("network", ["T1", "T2", "T3"])
def test_lab_configs_round_trip_and_split_like_the_oracle(network: str) -> None:
    snapshot = read_snapshot(NETWORKS / network)
    assert snapshot
    for file, config in snapshot.items():
        assert config.text().encode() == (NETWORKS / network / file).read_bytes()
        assert config.lines[0].text == "!RANCID-CONTENT-TYPE: cisco"
        assert config.blocks[-1].name == "end"
        for prefix in ("interface ", "ip access-list ", "router "):
            got = [(b.start, b.end) for b in config.blocks if b.name.startswith(prefix)]
            assert got == independent_ranges(config, prefix), (file, prefix)
        # every ACL applied on an interface is defined by exactly one block
        for block in config.blocks:
            for line in block.lines:
                words = line.text.split()
                if words[:2] == ["ip", "access-group"]:
                    assert len(config.acl_blocks(words[2])) == 1, (file, line)


@pytest.mark.parametrize(
    ("network", "file", "name", "start", "end"),
    [
        ("T1", "configs/edge.cfg", GUEST_IN, 35, 41),
        ("T1", "configs/edge.cfg", PRINTER_IN, 43, 47),
        ("T1", "configs/core.cfg", "interface GigabitEthernet0/1", 17, 20),
        ("T2", "configs/floor1.cfg", GUEST_IN, 35, 41),
        ("T2", "configs/floor1.cfg", PRINTER_IN, 43, 47),
        ("T2", "configs/floor1.cfg", "router ospf 1", 49, 57),
        ("T2", "configs/core1.cfg", "router ospf 1", 43, 51),
        ("T3", "configs/br-acc.cfg", GUEST_IN, 36, 42),
        ("T3", "configs/br-acc.cfg", PRINTER_IN, 44, 48),
        ("T3", "configs/br-acc.cfg", "router ospf 1", 50, 59),
        ("T3", "configs/wan-hq.cfg", "router ospf 1", 24, 28),
    ],
)
def test_hand_checked_block_ranges(
    network: str, file: str, name: str, start: int, end: int
) -> None:
    config = read_snapshot(NETWORKS / network)[file]
    (block,) = config.blocks_named(name)
    assert (block.start, block.end) == (start, end)


@pytest.mark.parametrize(
    ("network", "acl", "routing"),
    [("T1", 2, 26), ("T2", 2, 8), ("T3", 2, 18)],
)
def test_block_kind_counts_per_network(network: str, acl: int, routing: int) -> None:
    blocks = [b for c in read_snapshot(NETWORKS / network).values() for b in c.blocks]
    assert sum(b.kind is BlockKind.ACL for b in blocks) == acl
    assert sum(b.kind is BlockKind.ROUTING for b in blocks) == routing


# ---------------------------------------------------------------- saved Batfish warnings


@pytest.mark.parametrize(
    ("case", "warnings"),
    [
        ("case1", []),
        ("case2", []),
        ("case3", [("configs/edge.cfg", 37, (GUEST_IN,))]),
        ("case4", [("configs/edge.cfg", 37, (GUEST_IN,))]),
        ("case5", [("configs/edge.cfg", 48, (PRINTER_IN,))]),
    ],
)
def test_saved_demo_warnings_map_to_the_case_block(
    case: str, warnings: list[tuple[str, int, tuple[str, ...]]]
) -> None:
    assert saved_parse_warnings(case, "old") == []
    rows = saved_parse_warnings(case, "new")
    assert rows == [(file, line) for file, line, _ in warnings]
    snapshot = read_snapshot(DEMO / case / "new")
    for file, line, names in warnings:
        assert locate(snapshot, file, line).block_names == names


@pytest.mark.parametrize(
    ("line", "names"),
    [
        (15, ("access-list compiled",)),
        (31, ("interface GigabitEthernet0/1",)),
        (39, ("interface GigabitEthernet0/3",)),  # `ip inspect` on 38, warned on 39
        (48, (GUEST_IN,)),
        (77, ("ip route profile",)),
    ],
)
def test_experiment_2_warnings_map_to_their_blocks(line: int, names: tuple[str, ...]) -> None:
    """The five warnings experiment 2 recorded (``docs/batfish_notes.md``), LF and CRLF."""
    snapshot = read_snapshot(EXPERIMENTS / "lines")
    assert locate(snapshot, "configs/edge.cfg", line).block_names == names
    crlf_text = snapshot["configs/edge.cfg"].text().replace("\n", "\r\n")
    assert parse_config(crlf_text).map_line(line).block_names == names


def test_experiment_2_banner_is_one_block() -> None:
    config = read_snapshot(EXPERIMENTS / "lines")["configs/edge.cfg"]
    (banner,) = (b for b in config.blocks if b.kind is BlockKind.BANNER)
    assert (banner.start, banner.end) == (9, 12)


def test_foreign_line_warnings_all_map_to_guest_in() -> None:
    """Experiment 2 ``acl_foreign_line``: warnings on lines 37 to 42 all lie in ``GUEST_IN``."""
    snapshot = read_snapshot(EXPERIMENTS / "acl_foreign_line")
    for line in range(37, 43):
        assert locate(snapshot, "configs/edge.cfg", line).block_names == (GUEST_IN,)


# ---------------------------------------------------------------- functional: demo cases


def test_demo_case_3_diff_mapping_and_undo(tmp_path: Path) -> None:
    case = DEMO / "case3"
    old, new = read_snapshot(case / "old"), read_snapshot(case / "new")
    (file_diff,) = diff_snapshots(old, new)
    assert file_diff.file == "configs/edge.cfg"
    (change,) = file_diff.changes
    assert (change.name, change.kind, change.status) == (
        GUEST_IN,
        BlockKind.ACL,
        ChangeStatus.MODIFIED,
    )
    assert change.removed_lines == ()
    (added,) = change.added_lines
    assert added.number == 37  # noqa: PLR2004
    mapping = locate(new, *saved_parse_warnings("case3", "new")[0])
    assert mapping.block == change.new_blocks[0]

    before = sha256_tree(case)
    undo = LineEdit("configs/edge.cfg", 37, EditAction.REMOVE, expected=added.text)
    with patched_copy(case / "new", [undo], tmp_path) as copy:
        assert sha256_tree(copy) == sha256_tree(case / "old")
    assert not copy.exists()
    assert sha256_tree(case) == before


def test_demo_case_2_block_diff_and_restore(tmp_path: Path) -> None:
    """The removed core-dc interface is one removed block, and restoring it gives the old file."""
    case = DEMO / "case2"
    old, new = read_snapshot(case / "old"), read_snapshot(case / "new")
    diffs = {d.file: d for d in diff_snapshots(old, new)}
    assert sorted(diffs) == ["configs/core.cfg", "configs/edge.cfg"]
    (removed,) = diffs["configs/core.cfg"].changes
    assert removed.status is ChangeStatus.REMOVED
    assert removed.name == "interface GigabitEthernet0/1"
    assert [line.number for line in removed.removed_lines] == [17, 18, 19, 20]

    core_new = new["configs/core.cfg"]
    (anchor,) = core_new.blocks_named("interface GigabitEthernet0/2")
    restore = [
        LineEdit("configs/core.cfg", anchor.start, EditAction.INSERT_BEFORE, line.text)
        for line in [*removed.removed_lines, old["configs/core.cfg"].line(21)]
    ]
    (guest,) = diffs["configs/edge.cfg"].changes
    undo_permit = LineEdit("configs/edge.cfg", guest.added_lines[0].number, EditAction.REMOVE)
    before = sha256_tree(case)
    with patched_copy(case / "new", [*restore, undo_permit], tmp_path) as copy:
        assert sha256_tree(copy) == sha256_tree(case / "old")
    assert sha256_tree(case) == before


def test_demo_case_1_missing_file_is_all_removed() -> None:
    case = DEMO / "case1"
    diffs = {
        d.file: d for d in diff_snapshots(read_snapshot(case / "old"), read_snapshot(case / "new"))
    }
    core = diffs["configs/core.cfg"]
    assert (core.in_old, core.in_new) == (True, False)
    assert {change.status for change in core.changes} == {ChangeStatus.REMOVED}
    assert sum(change.kind is BlockKind.ROUTING for change in core.changes) == 11  # noqa: PLR2004
