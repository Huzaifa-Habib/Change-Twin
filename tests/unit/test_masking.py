"""Unit and property tests for :mod:`changetwin.masking` (no Batfish needed).

The known-line tests are carried over from the masking tests of ``tests/unit/test_evidence.py``,
because the masking moved from ``tools/evidence.py`` into ``changetwin/masking.py`` (PHASE-2
task 3). Hypothesis properties check that masking is idempotent, keeps all spacing, replaces only
whole words with :data:`~changetwin.masking.MASK`, never lets an injected secret survive, and leaves
text without trigger words unchanged. One more property checks that the new module gives exactly
the same output as ``tools/evidence.py`` until that file imports it (PHASE-2 task 13).
"""

from __future__ import annotations

import doctest
import json
import re
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from changetwin import masking
from changetwin.masking import MASK, mask_answer, mask_line, mask_text, mask_value
from tools import evidence

# ------------------------------------------------------------------ known lines


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("enable secret 5 $1$abcd$xyz", "enable secret 5 <masked>"),
        ("enable password cisco", "enable password <masked>"),
        (
            "username admin privilege 15 password 0 Cisco123",
            "username admin privilege 15 password 0 <masked>",
        ),
        ("username ops secret 9 $9$abc", "username ops secret 9 <masked>"),
        (" password 7 0822455D0A16", " password 7 <masked>"),
        ("snmp-server community public RO", "snmp-server community <masked> RO"),
        ("snmp-server community s3cr3t RW 10", "snmp-server community <masked> RW 10"),
        ("snmp-server host 192.0.2.9 public", "snmp-server host 192.0.2.9 <masked>"),
        ("snmp-server host 192.0.2.9 traps public", "snmp-server host 192.0.2.9 traps <masked>"),
        (
            "snmp-server host 192.0.2.9 version 2c public",
            "snmp-server host 192.0.2.9 version 2c <masked>",
        ),
        (
            "snmp-server host 192.0.2.9 informs version 3 auth user1",
            "snmp-server host 192.0.2.9 informs version 3 auth <masked>",
        ),
        (" ip ospf authentication-key 7 0822", " ip ospf authentication-key 7 <masked>"),
        (
            " ip ospf message-digest-key 1 md5 7 0822455D0A16",
            " ip ospf message-digest-key 1 md5 7 <masked>",
        ),
        ("  key-string 7 0822455D0A16", "  key-string 7 <masked>"),
        ("tacacs-server key 7 0822455D", "tacacs-server key 7 <masked>"),
        ("radius-server key SharedKey", "radius-server key <masked>"),
        (" key 7 0822455D0A16", " key 7 <masked>"),
        ("password 7", "password <masked>"),
        ("  password   7   foo\r\n", "  password   7   <masked>\r\n"),
        ("ENABLE SECRET Mixed", "ENABLE SECRET <masked>"),
    ],
)
def test_mask_line_masks_known_secret_forms(line: str, expected: str) -> None:
    masked, count = mask_line(line)
    assert masked == expected
    assert count == 1


@pytest.mark.parametrize(
    "line",
    [
        "service password-encryption",
        "ip access-list extended GUEST_IN",
        " 10 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG",
        "router ospf 1",
        "key chain OSPF-KEYS",
        " key 1",
        " neighbor 192.0.2.1 send-community",
        "password",
        "snmp-server host 192.0.2.9",
        "snmp-server host 192.0.2.9 version 2c",
        "snmp-server host 192.0.2.9 informs version 3 auth",
        "",
        "!\n",
    ],
)
def test_mask_line_leaves_other_lines_unchanged(line: str) -> None:
    assert mask_line(line) == (line, 0)


def test_mask_line_masks_a_keyword_used_as_a_value() -> None:
    assert mask_line("password secret foo") == ("password <masked> <masked>", 2)


def test_mask_line_does_not_count_an_existing_mask() -> None:
    assert mask_line("enable secret 5 <masked>") == ("enable secret 5 <masked>", 0)


def test_mask_text_keeps_line_endings_and_counts_every_line() -> None:
    text = "hostname edge\r\nenable secret 5 abc\nsnmp-server community public RO\n!"
    masked, count = mask_text(text)
    assert masked == (
        "hostname edge\r\nenable secret 5 <masked>\nsnmp-server community <masked> RO\n!"
    )
    assert count == 2  # noqa: PLR2004


def test_mask_text_of_empty_text_is_empty() -> None:
    assert mask_text("") == ("", 0)


def test_module_docstring_example_runs() -> None:
    result = doctest.testmod(masking, raise_on_error=False)
    assert result.attempted > 0
    assert result.failed == 0


def test_public_names() -> None:
    assert MASK == "<masked>"
    assert set(masking.__all__) == {
        "MASK",
        "JsonValue",
        "mask_answer",
        "mask_line",
        "mask_text",
        "mask_value",
    }


# ------------------------------------------------------------------ JSON values and answers


def test_mask_value_masks_nested_strings_only() -> None:
    value: Any = {
        "password": "enable secret 5 abc",
        "rows": [1, 2.5, True, None, "snmp-server community public RO"],
    }
    masked, count = mask_value(value)
    assert masked == {
        "password": "enable secret 5 <masked>",
        "rows": [1, 2.5, True, None, "snmp-server community <masked> RO"],
    }
    assert count == 2  # noqa: PLR2004


def test_mask_answer_masks_rows_only_and_copies() -> None:
    answer: Any = {
        "answerElements": [
            {
                "metadata": {"columnMetadata": [{"description": "the password 7 column"}]},
                "rows": [{"Text": "enable secret 5 abc", "Line": 3}],
            },
            {"class": "no rows here"},
            "not a dict",
        ],
        "question": {"instance": {"description": "snmp community strings"}},
        "status": "SUCCESS",
    }
    original = json.loads(json.dumps(answer))
    masked, count = mask_answer(answer)
    assert count == 1
    assert masked["answerElements"][0]["rows"] == [{"Text": "enable secret 5 <masked>", "Line": 3}]
    assert masked["answerElements"][0]["metadata"] == original["answerElements"][0]["metadata"]
    assert masked["question"] == original["question"]
    assert answer == original


def test_mask_answer_without_elements_is_unchanged() -> None:
    assert mask_answer({"status": "FAILURE"}) == ({"status": "FAILURE"}, 0)


def test_mask_answer_with_non_list_elements_is_unchanged() -> None:
    answer: Any = {"answerElements": {"rows": ["enable secret 5 abc"]}}
    assert mask_answer(answer) == (answer, 0)


# ------------------------------------------------------------------ properties

KEYWORDS = (
    "password",
    "secret",
    "authentication-key",
    "key-string",
    "md5",
    "community",
    "key",
    "snmp-server",
    "host",
    "tacacs-server",
    "radius-server",
    "traps",
    "informs",
    "version",
)
"""Every word the masking rules react to, so that Hypothesis mixes them into random text."""

TRIGGER_WORDS = frozenset(
    {
        "password",
        "secret",
        "authentication-key",
        "key-string",
        "md5",
        "community",
        "key",
        "snmp-server",
    }
)
"""The words without which no rule can fire (lower case; matching is case-insensitive)."""

WORD = st.one_of(
    st.sampled_from(KEYWORDS),
    st.sampled_from(KEYWORDS).map(str.upper),
    st.sampled_from(("7", "0", "5", "3", "2c", "RO", "enable", "username", "ip", "ospf", MASK)),
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs", "Zs", "Zl", "Zp", "Cc")),
        min_size=1,
        max_size=12,
    ),
)
SPACE = st.sampled_from((" ", "  ", "\t", " \t "))
LINE_END = st.sampled_from(("\n", "\r\n", "\r", ""))


@st.composite
def config_line(draw: st.DrawFn) -> str:
    """A random config-like line: optional indent, words from :data:`WORD`, any line ending."""
    words = draw(st.lists(WORD, max_size=8))
    indent = draw(st.sampled_from(("", " ", "  ")))
    spaces = [draw(SPACE) for _ in words]
    body = "".join(space + word for space, word in zip(spaces, words, strict=True)).lstrip()
    return indent + body + draw(LINE_END)


CONFIG_TEXT = st.lists(config_line(), max_size=12).map("".join)
WHITESPACE = re.compile(r"\s+")


@given(CONFIG_TEXT)
def test_masking_is_idempotent(text: str) -> None:
    once, _ = mask_text(text)
    twice, count = mask_text(once)
    assert twice == once
    assert count == 0


@given(CONFIG_TEXT)
def test_masking_keeps_all_spacing_and_line_endings(text: str) -> None:
    masked, _ = mask_text(text)
    assert WHITESPACE.findall(masked) == WHITESPACE.findall(text)
    assert len(masked.splitlines()) == len(text.splitlines())
    assert [line[len(line.rstrip("\r\n")) :] for line in masked.splitlines(keepends=True)] == [
        line[len(line.rstrip("\r\n")) :] for line in text.splitlines(keepends=True)
    ]


@given(CONFIG_TEXT)
def test_masking_only_replaces_whole_words_with_the_mask(text: str) -> None:
    masked, count = mask_text(text)
    assert masked.splitlines(keepends=True) == [
        mask_line(line)[0] for line in text.splitlines(keepends=True)
    ]
    before, after = text.split(), masked.split()
    assert len(before) == len(after)
    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
    assert all(new == MASK for _, new in changed)
    assert count == len(changed)


@given(
    st.lists(
        st.text(
            alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_/!$",
            min_size=1,
            max_size=10,
        ).filter(lambda word: word.lower() not in TRIGGER_WORDS),
        max_size=10,
    ),
    SPACE,
    LINE_END,
)
def test_text_without_trigger_words_is_unchanged(
    words: list[str], space: str, line_end: str
) -> None:
    text = space.join(words) + line_end
    assert mask_text(text) == (text, 0)


SECRET_TEMPLATES = (
    "enable secret {}",
    "enable secret 5 {}",
    "enable password {}",
    "username u password 0 {}",
    "username u privilege 15 secret 9 {}",
    " password 7 {}",
    "snmp-server community {} RO",
    "snmp-server host 192.0.2.1 {}",
    "snmp-server host 192.0.2.1 traps {}",
    "snmp-server host 192.0.2.1 version 2c {}",
    "snmp-server host 192.0.2.1 informs version 3 priv {}",
    " ip ospf authentication-key {}",
    " ip ospf authentication-key 7 {}",
    " ip ospf message-digest-key 1 md5 {}",
    "  key-string 7 {}",
    "tacacs-server key 7 {}",
    "radius-server key {}",
    " key 7 {}",
)
SECRET = st.text(alphabet="ABCDEFabcdef0123456789$!@#%^&*", min_size=2, max_size=24)


@given(st.sampled_from(SECRET_TEMPLATES), SECRET)
def test_injected_secret_never_survives(template: str, secret: str) -> None:
    masked, count = mask_line(template.format(secret))
    assert secret not in masked.split()
    assert count >= 1


@given(CONFIG_TEXT, st.sampled_from(SECRET_TEMPLATES), SECRET, CONFIG_TEXT)
def test_injected_secret_never_survives_inside_other_text(
    before: str, template: str, secret: str, after: str
) -> None:
    text = before + "\n" + template.format(secret) + "\n" + after
    masked, count = mask_text(text)
    secret_line = masked.splitlines()[len((before + "\n").splitlines())]
    assert secret not in secret_line.split()
    assert count >= 1


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | CONFIG_TEXT,
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=20,
)


def _shape(value: Any) -> Any:
    """Replace every string by ``str`` so two values can be compared by shape only."""
    if isinstance(value, str):
        return str
    if isinstance(value, list):
        return [_shape(item) for item in value]
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    return value


@given(JSON_VALUES)
def test_mask_value_keeps_shape_keys_and_non_strings(value: Any) -> None:
    masked, count = mask_value(value)
    assert _shape(masked) == _shape(value)
    assert count == mask_value(json.loads(json.dumps(value)))[1]
    assert mask_value(masked) == (masked, 0)


# ------------------------------------------------------------------ same behaviour as before


@given(CONFIG_TEXT)
def test_same_output_as_tools_evidence_for_text(text: str) -> None:
    assert mask_text(text) == evidence.mask_text(text)
    for line in text.splitlines(keepends=True):
        assert mask_line(line) == evidence.mask_line(line)


@given(JSON_VALUES)
def test_same_output_as_tools_evidence_for_json(value: Any) -> None:
    assert mask_value(value) == evidence.mask_value(value)
    answer = {"answerElements": [{"rows": value, "metadata": value}], "question": value}
    assert mask_answer(answer) == evidence.mask_answer(answer)


def test_same_mask_as_tools_evidence() -> None:
    assert MASK == evidence.MASK
