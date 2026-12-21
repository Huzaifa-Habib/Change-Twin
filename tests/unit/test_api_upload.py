"""Abuse and property tests for the upload extractor (``api/upload.py``, threat model C03 to C12).

Each upload rule has at least one hostile zip built here with :mod:`zipfile` (headers are edited
where a normal writer would refuse): oversize file, too many entries, zip bombs by ratio and by
total, a header that lies about the size, zip slip, absolute paths, drive letters, symlink and
special entries, wrong extensions, files outside ``configs/``, duplicate names (also by letter
case), encrypted entries, unusual methods, a damaged archive and an existing destination.
Hypothesis checks that any entry list either extracts exactly the planned files inside the target
folder or is refused with :class:`UploadRejectedError`, never anything else, and that arbitrary
bytes never crash the extractor.
"""

from __future__ import annotations

import contextlib
import io
import stat
import tempfile
import warnings
import zipfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from api import upload
from api.upload import (
    MAX_ENTRIES,
    MAX_FILE_BYTES,
    MAX_UPLOAD_BYTES,
    NAME_PATTERN,
    extract_snapshot,
    plan_archive,
)
from changetwin.errors import UploadRejectedError

MIB = 1024 * 1024
BUDGET_LEFT = 10
CONFIG = b"hostname edge\n!\ninterface Gi0/0\n ip address 10.0.0.1 255.255.255.0\n!\nend\n"


def make_zip(
    entries: list[tuple[str, bytes]] | list[tuple[zipfile.ZipInfo, bytes]],
    method: int = zipfile.ZIP_DEFLATED,
) -> io.BytesIO:
    """A zip with the given entries (names or ready ZipInfo objects), rewound."""
    buffer = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buffer, "w", compression=method) as archive:
        # Duplicate names are written on purpose; zipfile only warns about them.
        warnings.filterwarnings("ignore", "Duplicate name", UserWarning)
        for name, data in entries:
            archive.writestr(name, data)
    buffer.seek(0)
    return buffer


def info(name: str, mode: int | None = None, method: int = 0) -> zipfile.ZipInfo:
    """A ZipInfo with a Unix mode and method chosen by the test."""
    item = zipfile.ZipInfo(name)
    if mode is not None:
        item.external_attr = mode << 16
    item.compress_type = method
    return item


def reject_message(source: io.BytesIO, tmp_path: Path) -> str:
    with pytest.raises(UploadRejectedError) as caught:
        extract_snapshot(source, tmp_path / "old")
    return str(caught.value)


def test_valid_snapshot_is_extracted(tmp_path: Path) -> None:
    source = make_zip(
        [("configs/", b""), ("configs/edge.cfg", CONFIG), ("configs/core.txt", CONFIG)]
    )
    names = extract_snapshot(source, tmp_path / "old")
    assert names == ("edge.cfg", "core.txt")
    assert (tmp_path / "old" / "configs" / "edge.cfg").read_bytes() == CONFIG
    assert sorted(p.name for p in (tmp_path / "old" / "configs").iterdir()) == [
        "core.txt",
        "edge.cfg",
    ]


def test_stored_entries_are_accepted(tmp_path: Path) -> None:
    source = make_zip([("configs/edge.cfg", CONFIG)], method=zipfile.ZIP_STORED)
    assert extract_snapshot(source, tmp_path / "old") == ("edge.cfg",)


# ---------------------------------------------------------------- size limits (C03, C04, C05)


def test_zip_file_over_20_mib_is_refused(tmp_path: Path) -> None:
    source = io.BytesIO(b"0" * (MAX_UPLOAD_BYTES + 1))
    assert "larger than 20 MiB" in reject_message(source, tmp_path)
    assert not (tmp_path / "old").exists()


def test_more_than_200_entries_are_refused(tmp_path: Path) -> None:
    entries = [(f"configs/r{i}.cfg", b"x") for i in range(MAX_ENTRIES + 1)]
    assert "201 entries; at most 200" in reject_message(make_zip(entries), tmp_path)
    assert not (tmp_path / "old").exists()


def test_exactly_200_entries_are_accepted(tmp_path: Path) -> None:
    entries = [(f"configs/r{i}.cfg", CONFIG) for i in range(MAX_ENTRIES)]
    assert len(extract_snapshot(make_zip(entries), tmp_path / "old")) == MAX_ENTRIES


def test_zip_bomb_by_ratio_is_refused_from_the_header(tmp_path: Path) -> None:
    source = make_zip([("configs/bomb.cfg", b"\0" * (5 * MIB))])
    assert "looks like a zip bomb" in reject_message(source, tmp_path)
    assert not (tmp_path / "old").exists()


def forged_sizes(count: int, file_size: int, compress_size: int) -> io.BytesIO:
    """A zip whose central directory claims sizes the data does not have."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for i in range(count):
            archive.writestr(f"configs/r{i}.cfg", CONFIG)
        for item in archive.infolist():
            item.file_size = file_size
            item.compress_size = compress_size
    buffer.seek(0)
    return buffer


def test_zip_bomb_by_total_is_refused_from_the_header(tmp_path: Path) -> None:
    # Six files of 18 MiB at a ratio of 18: each one passes, together they pass 100 MiB.
    source = forged_sizes(6, 18 * MIB, MIB)
    assert "more than 100 MiB in total" in reject_message(source, tmp_path)
    assert not (tmp_path / "old").exists()


def test_single_file_over_20_mib_is_refused(tmp_path: Path) -> None:
    source = forged_sizes(1, MAX_FILE_BYTES + 1, MIB)
    assert "larger than 20 MiB" in reject_message(source, tmp_path)


def test_header_that_understates_the_size_is_caught_while_inflating(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("configs/edge.cfg", CONFIG)
        archive.infolist()[0].file_size = 5
    buffer.seek(0)
    message = reject_message(buffer, tmp_path)
    assert "damaged" in message or "more than its header says" in message


def test_inflating_past_the_remaining_budget_stops_the_copy(tmp_path: Path) -> None:
    # The running count is the second line of defence after the header check: with only 10 bytes
    # of the 100 MiB budget left, copying a 70-byte file stops at once.
    archive = zipfile.ZipFile(make_zip([("configs/a.cfg", CONFIG)]))
    (item,) = plan_archive(archive)
    target = tmp_path / "a.cfg"
    with pytest.raises(UploadRejectedError, match="past the 100 MiB limit"):
        upload._copy_limited(archive, item, target, BUDGET_LEFT)
    assert target.stat().st_size <= BUDGET_LEFT


# ---------------------------------------------------------------- paths (C07, C08, C11)


@pytest.mark.parametrize(
    "name",
    [
        "/etc/passwd.cfg",
        "/configs/edge.cfg",
        "C:/Windows/x.cfg",
        "c:configs/x.cfg",
        "configs/../../evil.cfg",
        "../configs/edge.cfg",
        "configs/../edge.cfg",
        "..\\..\\evil.cfg",
        "configs/./edge.cfg",
        "configs//edge.cfg",
        "configs/edge.cfg\x01",
        "configs/ed\nge.cfg",
    ],
    ids=repr,
)
def test_unsafe_paths_are_refused(tmp_path: Path, name: str) -> None:
    reject_message(make_zip([(name, CONFIG)]), tmp_path)
    assert not (tmp_path / "evil.cfg").exists()
    assert not (tmp_path / "old").exists()


def test_message_quotes_and_shortens_a_hostile_name(tmp_path: Path) -> None:
    name = "../" + "A" * 300 + ".cfg"
    message = reject_message(make_zip([(name, CONFIG)]), tmp_path)
    assert "A" * 81 not in message
    assert "'../AAA" in message


def test_resolved_target_outside_the_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Defence in depth: even if a name passed every header check, the resolved path is checked.
    real = upload._config_name

    def lets_traversal_through(path: object, raw: str, is_dir: bool) -> str | None:
        name = real(path, raw, is_dir)  # type: ignore[arg-type]
        return "../../escaped.cfg" if name else name

    monkeypatch.setattr(upload, "_config_name", lets_traversal_through)
    message = reject_message(make_zip([("configs/edge.cfg", CONFIG)]), tmp_path)
    assert "resolves outside" in message
    assert not (tmp_path / "escaped.cfg").exists()


# ---------------------------------------------------------------- kinds (C09) and names


@pytest.mark.parametrize(
    ("mode", "kind"),
    [
        (stat.S_IFLNK | 0o777, "a symlink"),
        (stat.S_IFIFO | 0o644, "a special file"),
        (stat.S_IFCHR | 0o644, "a special file"),
        (stat.S_IFBLK | 0o644, "a special file"),
        (stat.S_IFSOCK | 0o644, "a special file"),
    ],
)
def test_symlinks_and_special_entries_are_refused(tmp_path: Path, mode: int, kind: str) -> None:
    source = make_zip([(info("configs/edge.cfg", mode=mode), b"/etc/passwd")])
    assert kind in reject_message(source, tmp_path)


def test_symlinked_configs_folder_entry_is_refused(tmp_path: Path) -> None:
    source = make_zip(
        [(info("configs", mode=stat.S_IFLNK | 0o777), b"/etc"), ("configs/edge.cfg", CONFIG)]
    )
    assert "a symlink" in reject_message(source, tmp_path)


def test_regular_file_mode_is_accepted(tmp_path: Path) -> None:
    source = make_zip([(info("configs/edge.cfg", mode=stat.S_IFREG | 0o644, method=8), CONFIG)])
    assert extract_snapshot(source, tmp_path / "old") == ("edge.cfg",)


@pytest.mark.parametrize(
    "name",
    [
        "configs/edge.exe",
        "configs/edge.cfg.sh",
        "configs/edge",
        "configs/.hidden.cfg",
        "configs/-edge.cfg",
        "configs/ed ge.cfg",
        "configs/edgé.cfg",
        "configs/a:b.cfg",
        "configs/CON.cfg",
        "configs/nul.txt",
        "configs/lpt1.cfg",
        "configs/" + "a" * 101 + ".cfg",
    ],
)
def test_wrong_extensions_and_names_are_refused(tmp_path: Path, name: str) -> None:
    reject_message(make_zip([(name, CONFIG)]), tmp_path)


@pytest.mark.parametrize(
    "name",
    ["edge.cfg", "old/configs/edge.cfg", "configs/sub/edge.cfg", "inventory.json", "configs"],
)
def test_files_outside_configs_are_refused(tmp_path: Path, name: str) -> None:
    message = reject_message(make_zip([(name, CONFIG)]), tmp_path)
    assert "configs/" in message


@pytest.mark.parametrize("name", ["other/", "configs/sub/", "configs/../"])
def test_other_folders_are_refused(tmp_path: Path, name: str) -> None:
    reject_message(make_zip([(name, b""), ("configs/edge.cfg", CONFIG)]), tmp_path)


def test_directory_by_mode_without_slash_is_refused(tmp_path: Path) -> None:
    source = make_zip([(info("other", mode=stat.S_IFDIR | 0o755), b""), ("configs/a.cfg", CONFIG)])
    assert "only folder allowed" in reject_message(source, tmp_path)


@pytest.mark.parametrize(
    "names",
    [
        ("configs/edge.cfg", "configs/edge.cfg"),
        ("configs/edge.cfg", "configs/EDGE.cfg"),
        ("configs/edge.cfg", "configs/Edge.CFG"),
        ("configs/", "configs/"),
    ],
)
def test_duplicate_names_are_refused(tmp_path: Path, names: tuple[str, str]) -> None:
    entries = [(name, CONFIG) for name in names]
    assert "appears twice" in reject_message(make_zip(entries), tmp_path)
    assert not (tmp_path / "old").exists()


def test_encrypted_entry_is_refused(tmp_path: Path) -> None:
    # zipfile clears the flag while writing, so it is set in the central directory afterwards.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("configs/edge.cfg", CONFIG)
        archive.infolist()[0].flag_bits |= 0x1
    buffer.seek(0)
    assert "encrypted" in reject_message(buffer, tmp_path)


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_unusual_methods_are_refused(tmp_path: Path, method: int) -> None:
    source = make_zip([("configs/edge.cfg", CONFIG)], method=method)
    assert "stored or deflated" in reject_message(source, tmp_path)


def test_empty_name_is_refused() -> None:
    archive = zipfile.ZipFile(make_zip([("configs/edge.cfg", CONFIG)]))
    archive.infolist()[0].filename = ""
    with pytest.raises(UploadRejectedError, match="empty name"):
        plan_archive(archive)


# ---------------------------------------------------------------- archive and folder (C12)


@pytest.mark.parametrize(
    "data", [b"", b"not a zip", b"PK\x03\x04broken", b"PK\x05\x06" + b"\0" * 18]
)
def test_not_a_zip_is_refused(tmp_path: Path, data: bytes) -> None:
    message = reject_message(io.BytesIO(data), tmp_path)
    assert "not a valid zip" in message or "no config files" in message


def test_zip_without_config_files_is_refused(tmp_path: Path) -> None:
    assert "no config files" in reject_message(make_zip([("configs/", b"")]), tmp_path)


def test_damaged_data_is_refused(tmp_path: Path) -> None:
    raw = bytearray(make_zip([("configs/edge.cfg", CONFIG * 50)]).getvalue())
    start = raw.index(b"configs/edge.cfg") + len("configs/edge.cfg")
    raw[start : start + 20] = b"\xff" * 20
    assert "damaged" in reject_message(io.BytesIO(bytes(raw)), tmp_path)


def test_existing_destination_is_refused_and_left_alone(tmp_path: Path) -> None:
    target = tmp_path / "old"
    target.mkdir()
    (target / "keep.txt").write_text("planted", encoding="utf-8")
    with pytest.raises(UploadRejectedError, match="already exists"):
        extract_snapshot(make_zip([("configs/edge.cfg", CONFIG)]), target)
    assert sorted(p.name for p in target.iterdir()) == ["keep.txt"]


def test_nothing_is_written_when_a_late_entry_is_bad(tmp_path: Path) -> None:
    source = make_zip([("configs/edge.cfg", CONFIG), ("../evil.cfg", CONFIG)])
    reject_message(source, tmp_path)
    assert not (tmp_path / "old").exists()
    assert not (tmp_path / "evil.cfg").exists()


# ---------------------------------------------------------------- properties (Hypothesis)

_PIECES = st.sampled_from(
    ["configs", "..", ".", "", "edge.cfg", "a.txt", "C:", "\\", "x.exe", "CON.cfg", "/"]
)
_NAMES = st.one_of(
    st.text(max_size=40),
    st.lists(_PIECES, min_size=1, max_size=4).map("/".join),
    st.from_regex(NAME_PATTERN, fullmatch=True).map(lambda name: f"configs/{name}"),
)


@given(entries=st.lists(st.tuples(_NAMES, st.binary(max_size=64)), min_size=1, max_size=6))
def test_any_entries_extract_inside_the_folder_or_are_refused(
    entries: list[tuple[str, bytes]],
) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        target = root / "snap" / "old"
        target.parent.mkdir()
        try:
            source = make_zip(entries)
        except ValueError:  # zipfile itself refuses some names (for example a NUL)
            return
        try:
            names = extract_snapshot(source, target)
        except UploadRejectedError:
            names = ()
        written = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
        assert written == sorted(f"snap/old/configs/{name}" for name in names)
        for name in names:
            assert name.lower().endswith((".cfg", ".txt"))


@given(
    files=st.dictionaries(
        st.from_regex(NAME_PATTERN, fullmatch=True).filter(
            lambda n: n.split(".")[0].lower() not in upload._WINDOWS_RESERVED
        ),
        st.binary(max_size=256),
        min_size=1,
        max_size=8,
    )
)
def test_valid_snapshots_round_trip(files: dict[str, bytes]) -> None:
    folded = {name.casefold() for name in files}
    entries = [(f"configs/{name}", data) for name, data in files.items()]
    with tempfile.TemporaryDirectory() as raw:
        target = Path(raw) / "old"
        if len(folded) != len(files):
            with pytest.raises(UploadRejectedError, match="appears twice"):
                extract_snapshot(make_zip(entries), target)
            return
        assert extract_snapshot(make_zip(entries), target) == tuple(files)
        for name, data in files.items():
            assert (target / "configs" / name).read_bytes() == data


@given(data=st.binary(max_size=512))
def test_arbitrary_bytes_never_crash_the_extractor(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as raw, contextlib.suppress(UploadRejectedError):
        extract_snapshot(io.BytesIO(data), Path(raw) / "old")
