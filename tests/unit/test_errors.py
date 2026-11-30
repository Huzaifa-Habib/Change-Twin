"""Tests for changetwin.errors."""

import pytest

from changetwin import errors
from changetwin.errors import ChangeTwinError, GoldenFileError, SchemaError, UploadRejectedError

SUBCLASSES = [SchemaError, GoldenFileError, UploadRejectedError]


@pytest.mark.parametrize("error_class", SUBCLASSES)
def test_subclasses_derive_from_base(error_class: type[ChangeTwinError]) -> None:
    assert issubclass(error_class, ChangeTwinError)
    assert issubclass(error_class, Exception)


@pytest.mark.parametrize("error_class", SUBCLASSES)
def test_caught_by_base_class_with_message_kept(error_class: type[ChangeTwinError]) -> None:
    with pytest.raises(ChangeTwinError, match="core2 is not in devices"):
        raise error_class("inventory.json: core2 is not in devices")


def test_base_is_not_caught_as_subclass() -> None:
    with pytest.raises(ChangeTwinError) as info:
        raise ChangeTwinError("generic")
    assert not isinstance(info.value, SchemaError)


def test_subclasses_are_distinct() -> None:
    assert len(set(SUBCLASSES)) == len(SUBCLASSES)
    for first in SUBCLASSES:
        for second in SUBCLASSES:
            if first is not second:
                assert not issubclass(first, second)


def test_public_names_match_all() -> None:
    assert sorted(errors.__all__) == sorted(
        ["ChangeTwinError", "GoldenFileError", "SchemaError", "UploadRejectedError"]
    )
    for name in errors.__all__:
        assert getattr(errors, name).__doc__
