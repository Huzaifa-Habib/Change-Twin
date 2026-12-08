"""Tests for the package metadata: changetwin and api."""

import re

import api
import changetwin


def test_changetwin_version_is_semver_like() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", changetwin.__version__)


def test_api_package_exposes_version() -> None:
    assert api.API_VERSION == "1"
    assert api.__all__ == ["API_VERSION"]
    assert api.__doc__
