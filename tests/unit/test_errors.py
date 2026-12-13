"""Tests for changetwin.errors."""

import pytest

from changetwin import errors
from changetwin.errors import (
    BatfishAnswerError,
    BatfishError,
    BatfishInputError,
    BatfishServiceError,
    ChangeTwinError,
    CliError,
    ConfigTextError,
    DependencyError,
    FeatureRowError,
    GateError,
    GoldenFileError,
    LeakageError,
    LintError,
    ModelIntegrityError,
    OutOfScopeChangeError,
    PatchError,
    PipelineError,
    RootCauseError,
    SchemaError,
    TrainingError,
    UnsafePathError,
    UploadRejectedError,
)

SUBCLASSES = [
    SchemaError,
    GoldenFileError,
    UploadRejectedError,
    TrainingError,
    UnsafePathError,
    DependencyError,
    ConfigTextError,
    PatchError,
    RootCauseError,
    PipelineError,
    CliError,
    OutOfScopeChangeError,
    GateError,
    LintError,
]
TRAINING_SUBCLASSES = [FeatureRowError, LeakageError, ModelIntegrityError]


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
        [
            "BatfishAnswerError",
            "BatfishError",
            "BatfishInputError",
            "BatfishServiceError",
            "ChangeTwinError",
            "CliError",
            "ConfigTextError",
            "DependencyError",
            "FeatureRowError",
            "GateError",
            "GoldenFileError",
            "LeakageError",
            "LintError",
            "ModelIntegrityError",
            "OutOfScopeChangeError",
            "PatchError",
            "PipelineError",
            "RootCauseError",
            "SchemaError",
            "TrainingError",
            "UnsafePathError",
            "UploadRejectedError",
        ]
    )
    for name in errors.__all__:
        assert getattr(errors, name).__doc__


@pytest.mark.parametrize("error_class", TRAINING_SUBCLASSES)
def test_training_subclasses_derive_from_training_error(error_class: type[TrainingError]) -> None:
    assert issubclass(error_class, TrainingError)
    assert issubclass(error_class, ChangeTwinError)
    with pytest.raises(TrainingError, match="held-out row SYN-A-3"):
        raise error_class("held-out row SYN-A-3")


def test_training_subclasses_are_distinct_and_not_other_errors() -> None:
    assert len(set(TRAINING_SUBCLASSES)) == len(TRAINING_SUBCLASSES)
    for first in TRAINING_SUBCLASSES:
        for other in [SchemaError, GoldenFileError, UploadRejectedError]:
            assert not issubclass(first, other)
        for second in TRAINING_SUBCLASSES:
            if first is not second:
                assert not issubclass(first, second)
    assert not issubclass(TrainingError, FeatureRowError)


BATFISH_SUBCLASSES = [BatfishInputError, BatfishServiceError, BatfishAnswerError]


@pytest.mark.parametrize("error_class", BATFISH_SUBCLASSES)
def test_batfish_errors_derive_from_batfish_error(error_class: type[BatfishError]) -> None:
    assert issubclass(error_class, BatfishError)
    assert issubclass(error_class, ChangeTwinError)
    with pytest.raises(BatfishError, match="layer3Edges"):
        raise error_class("layer3Edges: column Interface is missing")


def test_batfish_errors_are_distinct_and_not_other_errors() -> None:
    assert not issubclass(BatfishError, SchemaError)
    for first in BATFISH_SUBCLASSES:
        for other in [SchemaError, GoldenFileError, UploadRejectedError, TrainingError]:
            assert not issubclass(first, other)
        for second in BATFISH_SUBCLASSES:
            if first is not second:
                assert not issubclass(first, second)
