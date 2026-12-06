"""Masking of passwords and community strings in evidence and report copies (M1, pure).

ChangeTwin shares two kinds of copies of the input: the evidence saved for a case (raw Batfish
answers, ``change.diff``) and the report. Threat model control C34 says passwords and community
strings are masked in those copies. Control C35 says the opposite for the analysis: **the files
given to Batfish are never masked**, because a masked line can itself cause a parse warning and so
change the verdict. Call these functions only on a copy that leaves the engine, never on a config
before it is loaded into Batfish.

A secret is replaced by :data:`MASK`; every other character, including all whitespace and line
endings, is kept exactly. The rules cover the Cisco IOS forms used in the lab networks:

- ``password``, ``secret``, ``authentication-key``, ``key-string`` and ``md5``: the next word is
  the secret, after an optional one-digit encryption type (``enable secret 5 <hash>``,
  ``username u password 0 <pw>``, ``ip ospf message-digest-key 1 md5 7 <key>``);
- ``community``: the next word (``snmp-server community <s> RO``);
- ``snmp-server host <addr> [traps|informs] [version <v> [<level>]] <community>``;
- ``tacacs-server key``/``radius-server key`` and the ``key <type> <value>`` line of a server block.

Keywords are matched as whole words, case-insensitively, in the original words, so
``password secret foo`` masks both ``secret`` and ``foo``. Masking is idempotent: a value that is
already :data:`MASK` is neither changed nor counted.

This module was moved here from ``tools/evidence.py`` (PHASE-2 task 3) with the same behaviour; it
imports only the standard library. It is not named ``secrets.py`` because the repository's
secret-file guards (``.gitignore`` and the ``forbid-secret-files`` pre-commit hook) block that name.

Example:
    >>> from changetwin.masking import mask_line, mask_text
    >>> mask_line("enable secret 5 $1$abcd$xyz")
    ('enable secret 5 <masked>', 1)
    >>> mask_text("hostname edge\\nsnmp-server community public RO\\n")
    ('hostname edge\\nsnmp-server community <masked> RO\\n', 1)
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Final

__all__ = [
    "MASK",
    "JsonValue",
    "mask_answer",
    "mask_line",
    "mask_text",
    "mask_value",
]

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
"""A value parsed from JSON (dict, list, str, int, float, bool or None)."""

MASK: Final = "<masked>"
"""What a password or community string is replaced with in an evidence or report copy."""

_VALUE_AFTER: Final = frozenset({"password", "secret", "authentication-key", "key-string", "md5"})
"""Keywords whose next value (after an optional one-digit encryption type) is a secret."""
_COMMUNITY: Final = "community"
_SERVER_KEY: Final = frozenset({"tacacs-server", "radius-server"})
_SNMP_HOST_FLAGS: Final = frozenset({"informs", "traps"})
_SNMP_HOST_PREFIX: Final = ("snmp-server", "host")
_SNMP_HOST_FIRST_OPTION: Final = 3
"""Index of the first word after ``snmp-server host <addr>``."""
_SNMP_V3: Final = "3"
_SERVER_BLOCK_KEY_WORDS: Final = 3
"""A server block's key line has exactly three words: ``key <type> <value>``."""
_ENCRYPTION_TYPE: Final = re.compile(r"^[0-9]$")
_TOKEN_SPLIT: Final = re.compile(r"(\s+)")


def _secret_after(words: Sequence[str], index: int) -> int | None:
    """Return the index of the secret that follows keyword ``index``, skipping a type digit.

    ``password 7 0822455D0A16`` has the type ``7`` before the value; ``password 7`` alone has only
    one word after the keyword, and that word is taken as the value.

    Args:
        words: The line's words.
        index: The index of the keyword.

    Returns:
        The index of the secret value, or ``None`` when no word follows the keyword.
    """
    following = index + 1
    if following >= len(words):
        return None
    if _ENCRYPTION_TYPE.fullmatch(words[following]) and following + 1 < len(words):
        return following + 1
    return following


def _snmp_host_community(words: Sequence[str]) -> int | None:
    """Return the community index of ``snmp-server host <addr> [traps] [version v] <community>``.

    Args:
        words: The line's words, lower-cased.

    Returns:
        The index of the community string, or ``None`` if the line has none.
    """
    if tuple(words[:2]) != _SNMP_HOST_PREFIX:
        return None
    index = _SNMP_HOST_FIRST_OPTION
    if index < len(words) and words[index] in _SNMP_HOST_FLAGS:
        index += 1
    if index < len(words) and words[index] == "version":
        index += 2
        if words[index - 1 : index] == [_SNMP_V3]:
            index += 1
    return index if index < len(words) else None


def _is_key_keyword(words: Sequence[str], index: int) -> bool:
    """Tell whether ``words[index]`` is ``key`` introducing a server key.

    Two forms count: ``tacacs-server key ...``/``radius-server key ...``, and the three-word line
    ``key <type> <value>`` inside a server block. A plain ``key 1`` in a key chain does not count.

    Args:
        words: The line's words, lower-cased.
        index: The index of the word to test.

    Returns:
        ``True`` when the word after it (after an optional type digit) is a secret.
    """
    if words[index] != "key":
        return False
    if index > 0 and words[index - 1] in _SERVER_KEY:
        return True
    return (
        index == 0
        and len(words) == _SERVER_BLOCK_KEY_WORDS
        and _ENCRYPTION_TYPE.fullmatch(words[1]) is not None
    )


def _secret_indexes(words: Sequence[str]) -> set[int]:
    """Return the indexes of every word on one line that is a password or community string.

    Each keyword is checked in the original words, so ``password secret foo`` masks both
    ``secret`` and ``foo``.

    Args:
        words: The line's words (any case).

    Returns:
        The indexes to mask.
    """
    lower = [word.lower() for word in words]
    found: set[int] = set()
    for index, word in enumerate(lower):
        target: int | None = None
        if word in _VALUE_AFTER or _is_key_keyword(lower, index):
            target = _secret_after(lower, index)
        elif word == _COMMUNITY:
            target = index + 1 if index + 1 < len(lower) else None
        if target is not None:
            found.add(target)
    host = _snmp_host_community(lower)
    if host is not None:
        found.add(host)
    return found


def mask_line(line: str) -> tuple[str, int]:
    """Mask the passwords and community strings on one line, keeping its spacing.

    Args:
        line: One line, with or without its line ending.

    Returns:
        The masked line and the number of values replaced (a value that already is :data:`MASK`
        is not counted, so masking twice changes nothing and counts nothing).
    """
    parts = _TOKEN_SPLIT.split(line)
    word_positions = [i for i, part in enumerate(parts) if part and not part.isspace()]
    words = [parts[i] for i in word_positions]
    replaced = 0
    for index in _secret_indexes(words):
        position = word_positions[index]
        if parts[position] != MASK:
            parts[position] = MASK
            replaced += 1
    return "".join(parts), replaced


def mask_text(text: str) -> tuple[str, int]:
    """Mask every line of a text, keeping its line endings exactly.

    Args:
        text: Any text, for example a config file copy or a diff.

    Returns:
        The masked text and the number of values replaced.
    """
    total = 0
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        masked, count = mask_line(line)
        lines.append(masked)
        total += count
    return "".join(lines), total


def mask_value(value: JsonValue) -> tuple[JsonValue, int]:
    """Mask every string in a JSON value; numbers, booleans, nulls and keys stay as they are.

    Args:
        value: A value parsed from JSON.

    Returns:
        A new value of the same shape, and the number of values replaced.
    """
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        total = 0
        items: list[JsonValue] = []
        for item in value:
            masked, count = mask_value(item)
            items.append(masked)
            total += count
        return items, total
    if isinstance(value, dict):
        total = 0
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            masked, count = mask_value(item)
            result[key] = masked
            total += count
        return result, total
    return value, 0


def mask_answer(answer: Mapping[str, JsonValue]) -> tuple[dict[str, JsonValue], int]:
    """Mask the row data of a raw Batfish answer; the answer's own metadata stays as returned.

    Only ``answerElements[i].rows`` hold text taken from the configs (``Text``, ``Line_Text``,
    traces). The question, column descriptions and summary are Batfish's own text and are never
    changed, so a description that happens to contain a word such as ``key`` is not altered.

    Args:
        answer: A raw answer as returned by the Batfish service.

    Returns:
        A copy with every string inside the rows masked, and the number of values replaced. The
        given answer is not changed.
    """
    copy: dict[str, JsonValue] = json.loads(json.dumps(answer))
    total = 0
    elements = copy.get("answerElements")
    if isinstance(elements, list):
        for element in elements:
            if isinstance(element, dict) and "rows" in element:
                element["rows"], count = mask_value(element["rows"])
                total += count
    return copy, total
