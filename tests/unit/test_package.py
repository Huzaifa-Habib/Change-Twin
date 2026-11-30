"""Tests for the package stubs: changetwin and api."""

import re

import api
import changetwin


def test_changetwin_version_is_semver_like() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", changetwin.__version__)


def test_api_stub_exposes_version() -> None:
    assert api.API_VERSION == "0"
    assert api.__all__ == ["API_VERSION"]
    assert api.__doc__
