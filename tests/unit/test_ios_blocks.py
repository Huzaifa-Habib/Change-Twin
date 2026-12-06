"""Unit, module and property tests for :mod:`changetwin.ios_blocks` (Phase 2 task 1).

No Batfish is needed. The regression and functional tests on the lab networks, the demo cases and
the saved Batfish evidence are in ``test_ios_blocks_regression.py``.
"""

from __future__ import annotations

import ast
import hashlib
import sys
from pathlib import Path

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from changetwin import ios_blocks
from changetwin.errors import ChangeTwinError, ConfigTextError, PatchError
from changetwin.ios_blocks import (
    Block,
    BlockKind,
    ChangeStatus,
    ConfigLine,
    EditAction,
    LineEdit,
    ParsedConfig,
    apply_edits,
    build_patched_copy,
    diff_configs,
    diff_snapshots,
    locate,
    parse_config,
    patched_copy,
    read_config,
    read_snapshot,
    split_lines,
)

MODULE_FILE = Path(ios_blocks.__file__)

SAMPLE = (
    "!RANCID-CONTENT-TYPE: cisco\n"  # 1
    "!\n"  # 2
    "hostname edge\n"  # 3
    "!\n"  # 4
    "interface GigabitEthernet0/1\n"  # 5
    " description guest\n"  # 6
    " ip access-group GUEST_IN in\n"  # 7
    " no shutdown\n"  # 8
    "!\n"  # 9
    "ip access-list extended GUEST_IN\n"  # 10
    " 10 deny ip any any\n"  # 11
    "!\n"  # 12
    "access-list 10 permit 10.0.0.0 0.255.255.255\n"  # 13
    "access-list 10 deny any\n"  # 14
    "access-list 20 permit any\n"  # 15
    "ip route 0.0.0.0 0.0.0.0 10.0.0.1\n"  # 16
    "ip route 10.1.0.0 255.255.0.0 10.0.0.2\n"  # 17
    "!\n"  # 18
    "router ospf 1\n"  # 19
    " network 10.0.0.0 0.0.0.255 area 0\n"  # 20
    "\n"  # 21
    "end\n"  # 22
)


def spans(config: ParsedConfig) -> list[tuple[str, int, int]]:
    """Return (name, start, end) for every block."""
    return [(block.name, block.start, block.end) for block in config.blocks]


def sha256_tree(root: Path) -> dict[str, str]:
    """Return the SHA-256 of every file under ``root``, keyed by relative POSIX path."""
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def make_snapshot(root: Path, files: dict[str, str]) -> Path:
    """Write a small snapshot folder with the given ``configs/`` files and return it."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return root


# ---------------------------------------------------------------- module and architecture


def test_public_names_exist_and_are_documented() -> None:
    assert ios_blocks.__doc__
    for name in ios_blocks.__all__:
        value = getattr(ios_blocks, name)
        if callable(value):
            assert value.__doc__, f"{name} has no docstring"


def test_module_imports_only_stdlib_and_changetwin_errors() -> None:
    """Architecture: no api/, web/, ml/, tools/ or Batfish import; only stdlib and errors."""
    tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    outside = {
        module
        for module in imported
        if module.split(".")[0] not in sys.stdlib_module_names and module != "__future__"
    }
    assert outside == {"changetwin.errors"}
    for forbidden in ("api", "web", "ml", "tools", "pybatfish"):
        assert all(module.split(".")[0] != forbidden for module in imported)


def test_errors_are_changetwin_errors() -> None:
    assert issubclass(ConfigTextError, ChangeTwinError)
    assert issubclass(PatchError, ChangeTwinError)


# ---------------------------------------------------------------- split_lines


def test_split_lines_lf_crlf_and_no_final_newline() -> None:
    lines = split_lines("a\r\nb\nc")
    assert [(line.number, line.text, line.ending) for line in lines] == [
        (1, "a", "\r\n"),
        (2, "b", "\n"),
        (3, "c", ""),
    ]
    assert "".join(line.raw for line in lines) == "a\r\nb\nc"


def test_split_lines_empty_and_blank_lines() -> None:
    assert split_lines("") == ()
    assert [line.text for line in split_lines("\n\n")] == ["", ""]


@pytest.mark.parametrize("text", ["a\rb\n", "a\n\r", "a\r", "x\r\r\n"])
def test_split_lines_refuses_lone_carriage_return(text: str) -> None:
    with pytest.raises(ConfigTextError, match="carriage return without a line feed"):
        split_lines(text, "configs/x.cfg")


def test_split_lines_does_not_break_on_other_separators() -> None:
    lines = split_lines("a\x0cb\u2028c\x0bd\n")
    assert len(lines) == 1
    assert lines[0].text == "a\x0cb\u2028c\x0bd"


# ---------------------------------------------------------------- block rules


def test_sample_blocks_and_kinds() -> None:
    config = parse_config(SAMPLE, "configs/edge.cfg")
    assert spans(config) == [
        ("hostname edge", 3, 3),
        ("interface GigabitEthernet0/1", 5, 8),
        ("ip access-list extended GUEST_IN", 10, 11),
        ("access-list 10", 13, 14),
        ("access-list 20", 15, 15),
        ("ip route 0.0.0.0 0.0.0.0 10.0.0.1", 16, 16),
        ("ip route 10.1.0.0 255.255.0.0 10.0.0.2", 17, 17),
        ("router ospf 1", 19, 20),
        ("end", 22, 22),
    ]
    assert [block.kind for block in config.blocks] == [
        BlockKind.OTHER,
        BlockKind.INTERFACE,
        BlockKind.ACL,
        BlockKind.ACL,
        BlockKind.ACL,
        BlockKind.ROUTING,
        BlockKind.ROUTING,
        BlockKind.ROUTING,
        BlockKind.OTHER,
    ]
    assert config.text() == SAMPLE


def test_lf_and_crlf_give_the_same_blocks() -> None:
    lf = parse_config(SAMPLE)
    crlf = parse_config(SAMPLE.replace("\n", "\r\n"))
    assert spans(lf) == spans(crlf)
    assert crlf.text() == SAMPLE.replace("\n", "\r\n")


def test_comment_and_blank_lines_belong_to_no_block() -> None:
    config = parse_config(SAMPLE)
    for number in (1, 2, 4, 9, 12, 18, 21):
        assert config.block_at(number) is None


def test_whitespace_only_line_ends_a_block() -> None:
    config = parse_config("interface A\n desc\n   \n desc2\n")
    assert spans(config) == [("interface A", 1, 2)]
    assert config.block_at(4) is None  # an indented line with no open block


def test_indented_bang_stays_inside_the_block() -> None:
    config = parse_config("router bgp 1\n address-family ipv4\n !\n neighbor x\n!\n")
    assert spans(config) == [("router bgp 1", 1, 4)]


def test_tab_indented_line_is_owned() -> None:
    config = parse_config("interface A\n\tno shutdown\n")
    assert spans(config) == [("interface A", 1, 2)]


def test_numbered_acl_lines_merge_only_with_the_same_number_and_no_gap() -> None:
    text = (
        "access-list 10 permit any\n"
        "access-list 10 remark x\n"
        "access-list 11 permit any\n"
        "!\n"
        "access-list 10 deny any\n"
        "ACCESS-LIST   12 permit any\n"
        "access-list compiled\n"
    )
    config = parse_config(text)
    assert spans(config) == [
        ("access-list 10", 1, 2),
        ("access-list 11", 3, 3),
        ("access-list 10", 5, 5),
        ("access-list 12", 6, 6),
        ("access-list compiled", 7, 7),
    ]
    assert [b.acl_name for b in config.blocks] == ["10", "11", "10", "12", None]
    assert [b.start for b in config.acl_blocks("10")] == [1, 5]
    assert config.blocks[4].kind is BlockKind.OTHER


def test_header_whitespace_is_normalised_in_the_name() -> None:
    config = parse_config("ip  access-list   extended  GUEST_IN  \n 10 deny ip any any\n")
    assert config.blocks[0].name == "ip access-list extended GUEST_IN"
    assert config.blocks[0].acl_name == "GUEST_IN"
    assert config.blocks_named("ip access-list extended   GUEST_IN") == config.blocks
    assert config.blocks_named("interface X") == ()


@pytest.mark.parametrize(
    ("header", "kind"),
    [
        ("ip access-list standard MGMT", BlockKind.ACL),
        ("ip access-list extended GUEST_IN", BlockKind.ACL),
        ("ip access-list logging interval 10", BlockKind.OTHER),
        ("ip access-list extended", BlockKind.OTHER),
        ("router ospf 1", BlockKind.ROUTING),
        ("ip route 0.0.0.0 0.0.0.0 1.1.1.1", BlockKind.ROUTING),
        ("ip routing", BlockKind.OTHER),
        ("interface GigabitEthernet0/1", BlockKind.INTERFACE),
        ("interface", BlockKind.OTHER),
        ("banner motd #hi#", BlockKind.BANNER),
        ("hostname edge", BlockKind.OTHER),
        ("end", BlockKind.OTHER),
    ],
)
def test_block_kinds(header: str, kind: BlockKind) -> None:
    assert parse_config(header + "\n").blocks[0].kind is kind


def test_acl_and_interface_names() -> None:
    config = parse_config(SAMPLE)
    by_name = {block.name: block for block in config.blocks}
    assert by_name["interface GigabitEthernet0/1"].interface_name == "GigabitEthernet0/1"
    assert by_name["interface GigabitEthernet0/1"].acl_name is None
    assert by_name["ip access-list extended GUEST_IN"].interface_name is None
    assert by_name["ip access-list extended GUEST_IN"].acl_name == "GUEST_IN"
    assert config.acl_blocks("GUEST_IN") == (by_name["ip access-list extended GUEST_IN"],)
    assert config.acl_blocks("MISSING") == ()


def test_multi_line_banner_is_one_block() -> None:
    text = (
        "hostname r\n"
        "banner motd ^C\n"
        "Authorised users only\n"
        "!not a separator inside a banner\n"
        "\n"
        "interface not a header\n"
        "^C\n"
        " owned by the banner block after it closes\n"
        "!\n"
        "end\n"
    )
    config = parse_config(text)
    assert spans(config) == [("hostname r", 1, 1), ("banner motd ^C", 2, 8), ("end", 10, 10)]
    assert config.blocks[1].kind is BlockKind.BANNER


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("banner login #\nhello\n#\n!\nend\n", [("banner login #", 1, 3), ("end", 5, 5)]),
        (
            "banner exec #one line#\nhostname r\n",
            [("banner exec #one line#", 1, 1), ("hostname r", 2, 2)],
        ),
        ("banner #\nx\n#\n", [("banner #", 1, 3)]),
        ("banner motd\nhostname r\n", [("banner motd", 1, 1), ("hostname r", 2, 2)]),
        ("banner\nhostname r\n", [("banner", 1, 1), ("hostname r", 2, 2)]),
        ("banner motd ^C\nnever closed\nend\n", [("banner motd ^C", 1, 3)]),
        ("banner motd ^Chi^C\nend\n", [("banner motd ^Chi^C", 1, 1), ("end", 2, 2)]),
    ],
)
def test_banner_delimiters(text: str, expected: list[tuple[str, int, int]]) -> None:
    assert spans(parse_config(text)) == expected


def test_empty_config_has_no_blocks() -> None:
    config = parse_config("")
    assert config.blocks == ()
    assert config.lines == ()
    assert config.text() == ""
    assert not config.map_line(1).mapped


def test_line_accessor() -> None:
    config = parse_config(SAMPLE)
    assert config.line(10) == ConfigLine(10, "ip access-list extended GUEST_IN", "\n")
    for bad in (0, 23):
        with pytest.raises(IndexError):
            config.line(bad)


def test_block_contains() -> None:
    block = parse_config(SAMPLE).blocks[1]
    assert block.contains(5)
    assert block.contains(8)
    assert not block.contains(4)
    assert not block.contains(9)


# ---------------------------------------------------------------- line mapping


def test_line_inside_a_block_maps_to_it_only() -> None:
    mapping = parse_config(SAMPLE, "configs/edge.cfg").map_line(7)
    assert mapping.file == "configs/edge.cfg"
    assert mapping.block_names == ("interface GigabitEthernet0/1",)
    assert mapping.previous is None
    assert mapping.mapped


def test_first_line_after_a_block_counts_against_it() -> None:
    """Phase 1 finding 4: the `!` after a block maps to the block before it."""
    mapping = parse_config(SAMPLE).map_line(9)
    assert mapping.block is None
    assert mapping.block_names == ("interface GigabitEthernet0/1",)
    assert mapping.mapped


def test_header_right_after_a_block_counts_against_both() -> None:
    """``ip inspect`` as the last line before the next header: the warning lands on the header."""
    config = parse_config("interface A\n ip inspect FW in\ninterface B\n no shutdown\n")
    mapping = config.map_line(3)
    assert mapping.block_names == ("interface B", "interface A")
    consecutive = parse_config(SAMPLE).map_line(17)
    assert consecutive.block_names == (
        "ip route 10.1.0.0 255.255.0.0 10.0.0.2",
        "ip route 0.0.0.0 0.0.0.0 10.0.0.1",
    )


def test_second_line_after_a_block_is_unmapped() -> None:
    config = parse_config("interface A\n x\n!\n!\n")
    assert config.map_line(3).block_names == ("interface A",)
    assert not config.map_line(4).mapped


@pytest.mark.parametrize("line", [-1, 0, 23, 1000])
def test_lines_outside_the_file_are_unmapped(line: int) -> None:
    assert not parse_config(SAMPLE).map_line(line).mapped


def test_line_one_has_no_previous_block() -> None:
    mapping = parse_config("hostname r\n").map_line(1)
    assert mapping.block_names == ("hostname r",)


def test_locate_uses_batfish_file_names() -> None:
    snapshot = {"configs/edge.cfg": parse_config(SAMPLE, "configs/edge.cfg")}
    assert locate(snapshot, "configs/edge.cfg", 11).block_names == (
        "ip access-list extended GUEST_IN",
    )
    assert locate(snapshot, "configs\\edge.cfg", 11).mapped
    missing = locate(snapshot, "configs/core.cfg", 11)
    assert not missing.mapped
    assert missing.file == "configs/core.cfg"
    assert missing.line == 11  # noqa: PLR2004


# ---------------------------------------------------------------- reading files


def test_read_config_keeps_bytes_and_crlf(tmp_path: Path) -> None:
    raw = b"hostname r\r\nbanner motd #caf\xe9#\r\nend"
    path = tmp_path / "r.cfg"
    path.write_bytes(raw)
    config = read_config(path)
    assert config.name == "r.cfg"
    assert config.text().encode("utf-8", "surrogateescape") == raw
    assert read_config(path, "configs/r.cfg").name == "configs/r.cfg"


def test_read_config_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigTextError, match="not found"):
        read_config(tmp_path / "nope.cfg")


def test_read_config_refuses_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "r.cfg"
    path.write_text("end\n", encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "r.cfg")
    with pytest.raises(ConfigTextError, match="symbolic link"):
        read_config(path)


def test_read_config_refuses_large_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "r.cfg"
    path.write_text("hostname r\n", encoding="utf-8")
    monkeypatch.setattr(ios_blocks, "MAX_CONFIG_BYTES", 5)
    with pytest.raises(ConfigTextError, match="limit"):
        read_config(path)


def test_read_snapshot_keys_and_order(tmp_path: Path) -> None:
    make_snapshot(
        tmp_path,
        {"configs/b.cfg": "hostname b\n", "configs/a.cfg": "hostname a\n", "configs/sub/c.cfg": ""},
    )
    (tmp_path / "hosts").mkdir()
    snapshot = read_snapshot(tmp_path)
    assert list(snapshot) == ["configs/a.cfg", "configs/b.cfg", "configs/sub/c.cfg"]
    assert snapshot["configs/a.cfg"].name == "configs/a.cfg"


def test_read_snapshot_needs_configs_folder(tmp_path: Path) -> None:
    with pytest.raises(ConfigTextError, match="no 'configs' folder"):
        read_snapshot(tmp_path)


def test_read_snapshot_refuses_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_snapshot(tmp_path, {"configs/a.cfg": "end\n", "configs/link.cfg": "end\n"})
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "link.cfg")
    with pytest.raises(ConfigTextError, match=r"link\.cfg: is a symbolic link"):
        read_snapshot(tmp_path)


# ---------------------------------------------------------------- block diff


def test_diff_of_identical_configs_is_empty() -> None:
    config = parse_config(SAMPLE)
    assert diff_configs(config, config) == ()
    assert diff_configs(config, parse_config(SAMPLE.replace("\n", "  \r\n"))) == ()


def test_diff_added_removed_and_modified() -> None:
    old = parse_config("interface A\n x\n!\nip access-list extended L\n 10 deny ip any any\n!\n")
    new = parse_config(
        "ip access-list extended L\n 5 permit ip any any\n 10 deny ip any any\n!\nhostname n\n"
    )
    changes = {change.name: change for change in diff_configs(old, new)}
    assert [c.name for c in diff_configs(old, new)] == [
        "interface A",
        "ip access-list extended L",
        "hostname n",
    ]
    assert changes["interface A"].status is ChangeStatus.REMOVED
    assert [line.number for line in changes["interface A"].removed_lines] == [1, 2]
    assert changes["interface A"].kind is BlockKind.INTERFACE
    modified = changes["ip access-list extended L"]
    assert modified.status is ChangeStatus.MODIFIED
    assert modified.kind is BlockKind.ACL
    assert [(line.number, line.text) for line in modified.added_lines] == [
        (2, " 5 permit ip any any")
    ]
    assert modified.removed_lines == ()
    assert changes["hostname n"].status is ChangeStatus.ADDED
    assert changes["hostname n"].old_blocks == ()


def test_diff_replaced_line_is_removed_and_added() -> None:
    old = parse_config("ip route 1.0.0.0 255.0.0.0 2.2.2.2\nrouter ospf 1\n network a\n")
    new = parse_config("ip route 1.0.0.0 255.0.0.0 2.2.2.2\nrouter ospf 1\n network b\n")
    (change,) = diff_configs(old, new)
    assert change.name == "router ospf 1"
    assert [line.text for line in change.removed_lines] == [" network a"]
    assert [line.text for line in change.added_lines] == [" network b"]


def test_diff_with_a_missing_side() -> None:
    config = parse_config(SAMPLE)
    added = diff_configs(None, config)
    assert {change.status for change in added} == {ChangeStatus.ADDED}
    assert len(added) == len({b.name for b in config.blocks})
    removed = diff_configs(config, None)
    assert {change.status for change in removed} == {ChangeStatus.REMOVED}
    assert diff_configs(None, None) == ()


def test_diff_compares_all_blocks_of_one_name_together() -> None:
    old = parse_config("access-list 10 permit any\n!\naccess-list 10 deny any\n")
    moved = parse_config("access-list 10 permit any\naccess-list 10 deny any\n")
    assert diff_configs(old, moved) == ()


def test_diff_snapshots_files_added_removed_and_unchanged() -> None:
    same = parse_config("hostname a\n", "configs/a.cfg")
    old = {"configs/a.cfg": same, "configs/b.cfg": parse_config("hostname b\n", "configs/b.cfg")}
    new = {"configs/a.cfg": same, "configs/c.cfg": parse_config("", "configs/c.cfg")}
    diffs = diff_snapshots(old, new)
    assert [(d.file, d.in_old, d.in_new, len(d.changes)) for d in diffs] == [
        ("configs/b.cfg", True, False, 1),
        ("configs/c.cfg", False, True, 0),
    ]


# ---------------------------------------------------------------- apply_edits


def test_apply_edits_remove_insert_replace() -> None:
    config = parse_config("a\nb\nc\n")
    edits = [
        LineEdit("f", 2, EditAction.REMOVE, expected="b"),
        LineEdit("f", 1, EditAction.INSERT_BEFORE, "x"),
        LineEdit("f", 1, EditAction.INSERT_BEFORE, "y"),
        LineEdit("f", 3, EditAction.REPLACE, "z", expected="c"),
        LineEdit("f", 4, EditAction.INSERT_BEFORE, "w"),
    ]
    assert apply_edits(config, edits) == "x\ny\na\nz\nw\n"
    assert apply_edits(config, []) == "a\nb\nc\n"


def test_apply_edits_keeps_crlf_and_missing_final_newline() -> None:
    crlf = parse_config("a\r\nb\r\n")
    assert apply_edits(crlf, [LineEdit("f", 2, EditAction.INSERT_BEFORE, "n")]) == "a\r\nn\r\nb\r\n"
    open_end = parse_config("a\nb")
    assert apply_edits(open_end, [LineEdit("f", 2, EditAction.REPLACE, "c")]) == "a\nc"
    assert apply_edits(open_end, [LineEdit("f", 3, EditAction.INSERT_BEFORE, "c")]) == "a\nb\nc\n"
    assert apply_edits(open_end, [LineEdit("f", 2, EditAction.REMOVE)]) == "a\n"


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (LineEdit("f", 0, EditAction.REMOVE), "outside 1..3"),
        (LineEdit("f", 4, EditAction.REMOVE), "outside 1..3"),
        (LineEdit("f", 5, EditAction.INSERT_BEFORE, "x"), "outside 1..4"),
        (LineEdit("f", 1, EditAction.REMOVE, "x"), "takes no text"),
        (LineEdit("f", 1, EditAction.REPLACE), "needs text"),
        (LineEdit("f", 1, EditAction.INSERT_BEFORE), "needs text"),
        (LineEdit("f", 1, EditAction.REPLACE, "x\ny"), "line break"),
        (LineEdit("f", 1, EditAction.INSERT_BEFORE, "x\r"), "line break"),
        (LineEdit("f", 1, EditAction.REMOVE, expected="b"), "not the expected"),
        (LineEdit("f", 4, EditAction.INSERT_BEFORE, "x", expected="c"), "does not exist"),
    ],
)
def test_apply_edits_refuses_bad_edits(edit: LineEdit, message: str) -> None:
    with pytest.raises(PatchError, match=message):
        apply_edits(parse_config("a\nb\nc\n", "configs/x.cfg"), [edit])


def test_apply_edits_refuses_two_changes_to_one_line() -> None:
    edits = [LineEdit("f", 1, EditAction.REMOVE), LineEdit("f", 1, EditAction.REPLACE, "x")]
    with pytest.raises(PatchError, match="twice"):
        apply_edits(parse_config("a\n"), edits)


# ---------------------------------------------------------------- patched copies (ADR 0006)


@pytest.fixture
def snapshot(tmp_path: Path) -> Path:
    """A two-file snapshot outside the work folder."""
    return make_snapshot(
        tmp_path / "input",
        {"configs/edge.cfg": SAMPLE, "configs/core.cfg": "hostname core\r\nend\r\n"},
    )


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """An empty work folder."""
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


def test_patched_copy_applies_edits_and_leaves_input_unchanged(snapshot: Path, work: Path) -> None:
    before = sha256_tree(snapshot)
    edit = LineEdit("configs/edge.cfg", 11, EditAction.REMOVE, expected=" 10 deny ip any any")
    with patched_copy(snapshot, [edit], work) as copy:
        assert copy.parent == work.resolve()
        assert copy.name.startswith("patched-")
        assert sorted(sha256_tree(copy)) == sorted(before)
        patched = (copy / "configs/edge.cfg").read_text(encoding="utf-8")
        assert " 10 deny ip any any" not in patched
        assert patched.count("\n") == SAMPLE.count("\n") - 1
        assert (copy / "configs/core.cfg").read_bytes() == b"hostname core\r\nend\r\n"
    assert not copy.exists()
    assert sha256_tree(snapshot) == before
    assert list(work.iterdir()) == []


def test_patched_copy_without_edits_is_byte_identical(snapshot: Path, work: Path) -> None:
    copy = build_patched_copy(snapshot, [], work)
    try:
        assert sha256_tree(copy) == sha256_tree(snapshot)
    finally:
        ios_blocks.shutil.rmtree(copy)


def test_patched_copy_is_deleted_when_the_with_block_fails(snapshot: Path, work: Path) -> None:
    with pytest.raises(RuntimeError), patched_copy(snapshot, [], work):
        raise RuntimeError("boom")
    assert list(work.iterdir()) == []


@pytest.mark.parametrize(
    "name",
    ["", "/etc/passwd", "C:/x.cfg", "c:x.cfg", "../x.cfg", "configs/../x.cfg", "./configs/x.cfg"],
)
def test_patched_copy_refuses_unsafe_names(snapshot: Path, work: Path, name: str) -> None:
    with pytest.raises(PatchError, match="not a safe"):
        build_patched_copy(snapshot, [LineEdit(name, 1, EditAction.REMOVE)], work)
    assert list(work.iterdir()) == []


def test_patched_copy_refuses_unknown_file_and_cleans_up(snapshot: Path, work: Path) -> None:
    with pytest.raises(PatchError, match="not a file of the snapshot"):
        build_patched_copy(snapshot, [LineEdit("configs/x.cfg", 1, EditAction.REMOVE)], work)
    assert list(work.iterdir()) == []


def test_patched_copy_cleans_up_after_a_bad_edit(snapshot: Path, work: Path) -> None:
    before = sha256_tree(snapshot)
    edit = LineEdit("configs\\edge.cfg", 1, EditAction.REMOVE, expected="wrong")
    with pytest.raises(PatchError, match="not the expected"):
        build_patched_copy(snapshot, [edit], work)
    assert list(work.iterdir()) == []
    assert sha256_tree(snapshot) == before


def test_patched_copy_refuses_work_folder_inside_input(snapshot: Path) -> None:
    inside = snapshot / "tmp"
    inside.mkdir()
    with pytest.raises(PatchError, match="outside the snapshot"):
        build_patched_copy(snapshot, [], inside)
    with pytest.raises(PatchError, match="outside the snapshot"):
        build_patched_copy(snapshot, [], snapshot)
    assert list(inside.iterdir()) == []


def test_patched_copy_needs_existing_folders(snapshot: Path, work: Path) -> None:
    with pytest.raises(PatchError, match="work folder"):
        build_patched_copy(snapshot, [], work / "missing")
    with pytest.raises(PatchError, match="snapshot folder"):
        build_patched_copy(work / "missing", [], work)


def test_patched_copy_refuses_symlinks(
    snapshot: Path, work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "core.cfg")
    with pytest.raises(PatchError, match="symbolic link"):
        build_patched_copy(snapshot, [], work)
    assert list(work.iterdir()) == []


def test_inside_refuses_paths_that_leave_the_root(tmp_path: Path) -> None:
    assert ios_blocks._inside(tmp_path, "configs/a.cfg") == (tmp_path / "configs/a.cfg").resolve()
    with pytest.raises(PatchError, match="outside the patched copy"):
        ios_blocks._inside(tmp_path, "../escape.cfg")


# ---------------------------------------------------------------- Hypothesis properties

HEADERS = (
    "hostname r1",
    "interface GigabitEthernet0/1",
    "interface Loopback0",
    "ip access-list extended GUEST_IN",
    "ip access-list standard 10",
    "router ospf 1",
    "ip route 0.0.0.0 0.0.0.0 10.0.0.1",
    "access-list 10 permit any",
    "access-list 10 deny any",
    "access-list 20 permit any",
    "access-list compiled",
    "banner motd ^C",
    "banner login #one#",
    "end",
)
BODIES = (
    " description x",
    "  ip address 10.0.0.1 255.255.255.0",
    "\tno shutdown",
    " !",
    " 10 deny ip any any",
)
SEPARATORS = ("!", "", " ", "! a comment", "!RANCID-CONTENT-TYPE: cisco")
FREE = ("hello", "^C", "#")

config_line = st.one_of(
    st.sampled_from(HEADERS),
    st.sampled_from(BODIES),
    st.sampled_from(SEPARATORS),
    st.sampled_from(FREE),
)


@st.composite
def config_texts(draw: st.DrawFn) -> str:
    """Draw config text from IOS-like lines with mixed LF/CRLF endings."""
    lines = draw(st.lists(config_line, max_size=40))
    endings = draw(
        st.lists(st.sampled_from(["\n", "\r\n"]), min_size=len(lines), max_size=len(lines))
    )
    text = "".join(line + ending for line, ending in zip(lines, endings, strict=True))
    if lines and draw(st.booleans()):
        text = text.removesuffix(endings[-1])
    return text


def owner_counts(config: ParsedConfig) -> list[int]:
    """Return, per line, how many blocks contain it."""
    return [sum(block.contains(line.number) for block in config.blocks) for line in config.lines]


@given(config_texts())
def test_every_line_is_in_exactly_one_block_or_none(text: str) -> None:
    config = parse_config(text)
    assert set(owner_counts(config)) <= {0, 1}
    for index, block in enumerate(config.blocks):
        numbers = [line.number for line in block.lines]
        assert numbers == list(range(block.start, block.end + 1))  # contiguous
        assert all(config.owners[n - 1] == index for n in numbers)
        assert block.lines == config.lines[block.start - 1 : block.end]
        header = block.lines[0].text
        assert header.strip()
        assert not header[0].isspace()
        assert not header.startswith("!")
    for line, count in zip(config.lines, owner_counts(config), strict=True):
        assert (config.owners[line.number - 1] is None) == (count == 0)


@given(config_texts())
def test_rejoining_gives_the_original(text: str) -> None:
    config = parse_config(text)
    assert config.text() == text
    assert "".join(line.raw for block in config.blocks for line in block.lines) == "".join(
        line.raw for line in config.lines if config.owners[line.number - 1] is not None
    )


@given(config_texts())
def test_line_numbers_are_the_file_line_numbers(text: str) -> None:
    config = parse_config(text)
    expected = text.split("\n")
    if text.endswith("\n") or not text:
        expected = expected[:-1]
    assert [line.number for line in config.lines] == list(range(1, len(expected) + 1))
    assert [line.text for line in config.lines] == [part.removesuffix("\r") for part in expected]


@given(config_texts(), config_texts())
def test_line_numbers_are_stable_when_text_is_appended(prefix: str, suffix: str) -> None:
    head = prefix if prefix.endswith("\n") or not prefix else prefix + "\n"
    head += "!\n"
    whole = parse_config(head + suffix)
    alone = parse_config(head)
    assert whole.lines[: len(alone.lines)] == alone.lines
    # A `!` closes every block (except an open banner), so the head's blocks are unchanged.
    assume(not any(b.kind is BlockKind.BANNER and b.end == len(alone.lines) for b in alone.blocks))
    assert whole.blocks[: len(alone.blocks)] == alone.blocks


@given(config_texts())
def test_lf_and_crlf_give_the_same_blocks_for_any_config(text: str) -> None:
    lf = text.replace("\r\n", "\n")
    crlf = lf.replace("\n", "\r\n")
    assert spans(parse_config(lf)) == spans(parse_config(crlf))


@given(config_texts())
def test_every_block_line_and_the_line_after_map_to_the_block(text: str) -> None:
    config = parse_config(text)
    for block in config.blocks:
        for line in block.lines:
            assert config.map_line(line.number).block is block
        if block.end < len(config.lines):
            assert block in config.map_line(block.end + 1).blocks
    for line in config.lines:
        mapping = config.map_line(line.number)
        assert len(mapping.blocks) == len(set(map(id, mapping.blocks)))


@given(st.text(alphabet=st.characters(codec="utf-8"), max_size=200))
def test_any_text_round_trips_or_is_refused(text: str) -> None:
    lone_cr = "\r" in text.replace("\r\n", "")
    if lone_cr:
        with pytest.raises(ConfigTextError):
            parse_config(text)
    else:
        assert parse_config(text).text() == text


@given(config_texts(), config_texts())
def test_diff_is_symmetric_and_empty_on_itself(old_text: str, new_text: str) -> None:
    old = parse_config(old_text)
    new = parse_config(new_text)
    assert diff_configs(old, old) == ()
    forward = {c.name: c for c in diff_configs(old, new)}
    backward = {c.name: c for c in diff_configs(new, old)}
    assert forward.keys() == backward.keys()
    for name, change in forward.items():
        assert [line.text for line in change.added_lines] == [
            line.text for line in backward[name].removed_lines
        ]
        assert [line.text for line in change.removed_lines] == [
            line.text for line in backward[name].added_lines
        ]


@given(config_texts(), st.data())
def test_removing_a_line_drops_exactly_that_line(text: str, data: st.DataObject) -> None:
    config = parse_config(text)
    assume(config.lines)
    number = data.draw(st.integers(min_value=1, max_value=len(config.lines)))
    patched = parse_config(apply_edits(config, [LineEdit("f", number, EditAction.REMOVE)]))
    kept = [line.text for line in config.lines if line.number != number]
    assert [line.text for line in patched.lines] == kept


def test_block_dataclass_is_frozen() -> None:
    block = Block("hostname r", BlockKind.OTHER, (ConfigLine(1, "hostname r", "\n"),))
    with pytest.raises(AttributeError):
        block.name = "x"  # type: ignore[misc]
