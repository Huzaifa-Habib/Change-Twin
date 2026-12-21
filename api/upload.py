"""Safe extraction of one uploaded snapshot zip (Phase 3 task 9, threat model C03 to C12).

An upload is a pair of zips, ``old`` and ``new``. Each zip holds one snapshot: config files at
``configs/<name>.cfg`` or ``configs/<name>.txt`` and nothing else. :func:`plan_archive` reads
only the zip's central directory and refuses anything that breaks an upload rule;
:func:`extract_snapshot` then writes the planned files into a folder that must not exist yet,
counting the bytes it really inflates, because the sizes in a zip header can lie.

Rules (CLAUDE.md, "Security rules"), each one a :class:`~changetwin.errors.UploadRejectedError`:

- the zip file is at most :data:`MAX_UPLOAD_BYTES` (20 MiB);
- at most :data:`MAX_ENTRIES` (200) entries and :data:`MAX_TOTAL_UNCOMPRESSED` (100 MiB)
  uncompressed in total, each file at most :data:`MAX_FILE_BYTES`, and no file inflating more than
  :data:`MAX_RATIO` times its compressed size (zip bombs);
- only ``.cfg`` and ``.txt`` files directly under ``configs/`` (the one directory entry allowed is
  ``configs/`` itself), with plain names (:data:`NAME_PATTERN`);
- no absolute path, drive letter, backslash, ``..``, empty or ``.`` part, NUL or control character;
- no symlink or other special entry (the Unix mode in ``external_attr``), no encrypted entry, and
  only the ``stored`` and ``deflate`` methods;
- no duplicate names, also when they differ only in letter case (Windows and macOS file systems
  would silently merge them);
- every resolved target stays inside the destination folder (zip slip), and every file is opened
  with exclusive create, so nothing existing is overwritten or followed;
- the destination is a fresh folder: it must not exist before extraction.

Messages name the offending entry with ``repr`` and at most :data:`MAX_NAME_IN_MESSAGE` characters,
so a hostile name cannot add lines or control characters to a log or the web page.

Example:
    >>> import io, zipfile, tempfile
    >>> from pathlib import Path
    >>> buffer = io.BytesIO()
    >>> with zipfile.ZipFile(buffer, "w") as archive:
    ...     archive.writestr("configs/edge.cfg", "hostname edge\\n")
    >>> target = Path(tempfile.mkdtemp()) / "old"
    >>> extract_snapshot(buffer, target)
    ('edge.cfg',)
"""

from __future__ import annotations

import logging
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Final

from changetwin.errors import UploadRejectedError

__all__ = [
    "CONFIGS_DIR",
    "MAX_ENTRIES",
    "MAX_FILE_BYTES",
    "MAX_RATIO",
    "MAX_TOTAL_UNCOMPRESSED",
    "MAX_UPLOAD_BYTES",
    "NAME_PATTERN",
    "PlannedFile",
    "extract_snapshot",
    "plan_archive",
]

LOGGER = logging.getLogger(__name__)

MIB: Final = 1024 * 1024

MAX_UPLOAD_BYTES: Final = 20 * MIB
"""Largest uploaded zip file (CLAUDE.md: at most 20 MB per file)."""

MAX_ENTRIES: Final = 200
"""Most entries in one zip, directories included (CLAUDE.md: 200 zip entries)."""

MAX_TOTAL_UNCOMPRESSED: Final = 100 * MIB
"""Most bytes one zip may inflate to (CLAUDE.md: 100 MB uncompressed in total)."""

MAX_FILE_BYTES: Final = 20 * MIB
"""Largest single extracted file (the per-file rule applies inside the zip too)."""

MAX_RATIO: Final = 200
"""Largest compression ratio of one file. Real IOS configs compress about 5 to 15 times."""

CONFIGS_DIR: Final = "configs"
"""The only directory a snapshot zip may hold."""

NAME_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.(cfg|txt)$"
"""A config file name: plain letters, digits, ``_``, ``.``, ``-``; ends in ``.cfg`` or ``.txt``."""

MAX_NAME_IN_MESSAGE: Final = 80
"""Most characters of an entry name repeated in a message."""

_NAME_RE: Final = re.compile(NAME_PATTERN, re.IGNORECASE)
_WINDOWS_RESERVED: Final = frozenset(
    {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(10)} | {f"lpt{i}" for i in range(10)}
)
_ALLOWED_METHODS: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_ENCRYPTED_FLAG: Final = 0x1
_CHUNK: Final = 64 * 1024


@dataclass(frozen=True)
class PlannedFile:
    """One config file a zip may extract, after every header check passed.

    Attributes:
        info: The zip entry.
        name: The file name inside ``configs/``.
    """

    info: zipfile.ZipInfo
    name: str


def _shown(name: str) -> str:
    """Return an entry name safe to put in a message: ``repr`` of at most 80 characters."""
    return repr(name[:MAX_NAME_IN_MESSAGE])


def _reject(message: str) -> UploadRejectedError:
    """Build the error (one place, so every rejection is logged the same way)."""
    LOGGER.info("upload rejected: %s", message)
    return UploadRejectedError(message)


def _check_path(raw: str) -> PurePosixPath:
    """Refuse absolute paths, drive letters, backslashes, ``..`` and control characters."""
    shown = _shown(raw)
    if not raw:
        raise _reject("the zip has an entry with an empty name")
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):  # noqa: PLR2004 (ASCII controls)
        raise _reject(f"entry {shown}: the name has a control character")
    if "\\" in raw:
        raise _reject(f"entry {shown}: backslashes are not allowed in names")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise _reject(f"entry {shown}: absolute paths are not allowed")
    parts = raw.rstrip("/").split("/")
    if ".." in parts:
        raise _reject(f"entry {shown}: '..' is not allowed in paths")
    if any(part in {"", "."} for part in parts):
        raise _reject(f"entry {shown}: empty or '.' path parts are not allowed")
    return PurePosixPath(*parts)


def _check_kind(info: zipfile.ZipInfo) -> None:
    """Refuse symlinks and other special entries, encrypted entries and unusual methods."""
    shown = _shown(info.filename)
    mode = info.external_attr >> 16
    if mode and stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}:
        kind = "a symlink" if stat.S_ISLNK(mode) else "a special file"
        raise _reject(f"entry {shown}: is {kind}; only regular files are allowed")
    if info.flag_bits & _ENCRYPTED_FLAG:
        raise _reject(f"entry {shown}: encrypted entries are not allowed")
    if info.compress_type not in _ALLOWED_METHODS:
        raise _reject(f"entry {shown}: only stored or deflated entries are allowed")


def _check_sizes(info: zipfile.ZipInfo) -> None:
    """Refuse a file that is too large or inflates too much for its compressed size."""
    shown = _shown(info.filename)
    if info.file_size > MAX_FILE_BYTES:
        raise _reject(f"entry {shown}: larger than {MAX_FILE_BYTES // MIB} MiB")
    if info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise _reject(
            f"entry {shown}: compressed more than {MAX_RATIO} times, which looks like a zip bomb"
        )


def _config_name(path: PurePosixPath, raw: str, is_dir: bool) -> str | None:
    """Return the file name inside ``configs/``, ``None`` for the ``configs/`` entry itself."""
    shown = _shown(raw)
    if is_dir:
        if path.parts == (CONFIGS_DIR,):
            return None
        raise _reject(f"entry {shown}: the only folder allowed is configs/")
    if len(path.parts) != 2 or path.parts[0] != CONFIGS_DIR:  # noqa: PLR2004 (configs/<name>)
        raise _reject(
            f"entry {shown}: files must sit directly in configs/ at the top of the zip "
            "(configs/<device>.cfg)"
        )
    name = path.parts[1]
    if _NAME_RE.fullmatch(name) is None:
        raise _reject(
            f"entry {shown}: only .cfg and .txt files with plain names (letters, digits, "
            "'_', '.', '-') are allowed"
        )
    if name.split(".", maxsplit=1)[0].lower() in _WINDOWS_RESERVED:
        raise _reject(f"entry {shown}: the name is reserved on Windows")
    return name


def plan_archive(archive: zipfile.ZipFile) -> tuple[PlannedFile, ...]:
    """Check every entry of an open zip from its headers only; nothing is inflated or written.

    Args:
        archive: The open zip.

    Returns:
        The config files to extract, in archive order.

    Raises:
        UploadRejectedError: If any upload rule is broken (see the module docstring).
    """
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES:
        raise _reject(f"the zip has {len(entries)} entries; at most {MAX_ENTRIES} are allowed")
    planned: list[PlannedFile] = []
    seen: set[str] = set()
    declared_total = 0
    for info in entries:
        raw = info.filename
        path = _check_path(raw)
        _check_kind(info)
        key = path.as_posix().casefold()
        if key in seen:
            raise _reject(f"entry {_shown(raw)}: the name appears twice (letter case ignored)")
        seen.add(key)
        name = _config_name(path, raw, info.is_dir() or stat.S_ISDIR(info.external_attr >> 16))
        if name is None:
            continue
        _check_sizes(info)
        declared_total += info.file_size
        if declared_total > MAX_TOTAL_UNCOMPRESSED:
            raise _reject(
                f"the zip inflates to more than {MAX_TOTAL_UNCOMPRESSED // MIB} MiB in total"
            )
        planned.append(PlannedFile(info=info, name=name))
    if not planned:
        raise _reject("the zip holds no config files; put them in configs/ (configs/<device>.cfg)")
    return tuple(planned)


def _inside(root: Path, name: str) -> Path:
    """Return ``root/configs/name``, refusing a target that resolves outside ``root``."""
    target = (root / CONFIGS_DIR / name).resolve()
    if not target.is_relative_to(root) or target.parent != root / CONFIGS_DIR:
        raise _reject(f"entry {_shown(name)}: resolves outside the extraction folder")
    return target


def _copy_limited(archive: zipfile.ZipFile, item: PlannedFile, target: Path, budget: int) -> int:
    """Inflate one entry into a new file; stop as soon as it passes its declared size or the budget.

    Returns:
        The bytes written.
    """
    written = 0
    limit = min(item.info.file_size, budget)
    with archive.open(item.info) as source, target.open("xb") as sink:
        while chunk := source.read(_CHUNK):
            written += len(chunk)
            if written > limit:
                raise _reject(
                    f"entry {_shown(item.name)}: inflates to more than its header says or past "
                    f"the {MAX_TOTAL_UNCOMPRESSED // MIB} MiB limit"
                )
            sink.write(chunk)
    return written


def extract_snapshot(source: IO[bytes], destination: Path) -> tuple[str, ...]:
    """Extract one snapshot zip into ``destination/configs/``.

    Args:
        source: The uploaded zip, open for binary reading and seekable.
        destination: The snapshot folder to create. It must not exist yet; its parent must exist.

    Returns:
        The extracted file names, in archive order.

    Raises:
        UploadRejectedError: If the zip breaks an upload rule, is not a valid zip, or the
            destination already exists. Files written before the error stay in ``destination``;
            the caller deletes the whole upload folder.
    """
    source.seek(0, 2)
    size = source.tell()
    source.seek(0)
    if size > MAX_UPLOAD_BYTES:
        raise _reject(f"the zip is larger than {MAX_UPLOAD_BYTES // MIB} MiB")
    try:
        archive = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, EOFError) as exc:
        raise _reject("the file is not a valid zip archive") from exc
    with archive:
        planned = plan_archive(archive)
        try:
            destination.mkdir()
        except FileExistsError as exc:
            raise _reject("the extraction folder already exists; nothing was written") from exc
        root = destination.resolve()
        (root / CONFIGS_DIR).mkdir()
        budget = MAX_TOTAL_UNCOMPRESSED
        try:
            for item in planned:
                budget -= _copy_limited(archive, item, _inside(root, item.name), budget)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, ValueError) as exc:
            raise _reject("the zip is damaged and cannot be read") from exc
    LOGGER.info("extracted %d config files into %s", len(planned), destination.name)
    return tuple(item.name for item in planned)
