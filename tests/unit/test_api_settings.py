"""Unit tests for ``api/settings.py``: defaults, environment overrides and refusals."""

from pathlib import Path

import pytest

from api.settings import DEFAULT_RESULTS_DIR, Settings, SettingsError

DEFAULT_RATE_LIMIT = 120
DEFAULT_TIMEOUT_SECONDS = 10.0
OVERRIDDEN_RATE_LIMIT = 5


def test_defaults_are_local_and_safe() -> None:
    settings = Settings()
    assert settings.results_dir == DEFAULT_RESULTS_DIR
    assert settings.web_origin == "http://127.0.0.1:5173"
    assert settings.allowed_hosts == ("127.0.0.1", "localhost", "api")
    assert settings.max_body_bytes == 16 * 1024
    assert settings.rate_limit_requests == DEFAULT_RATE_LIMIT
    assert settings.request_timeout_seconds == DEFAULT_TIMEOUT_SECONDS


def test_settings_are_frozen() -> None:
    settings = Settings()
    with pytest.raises(ValueError, match="frozen"):
        settings.web_origin = "http://localhost:1"  # type: ignore[misc]


def test_from_env_reads_prefixed_variables_only(tmp_path: Path) -> None:
    settings = Settings.from_env(
        {
            "CHANGETWIN_API_RESULTS_DIR": str(tmp_path),
            "CHANGETWIN_API_RATE_LIMIT_REQUESTS": "5",
            "CHANGETWIN_API_ALLOWED_HOSTS": " 127.0.0.1 , ,localhost",
            "CHANGETWIN_API_WEB_ORIGIN": "http://localhost:4173",
            "PATH": "ignored",
        }
    )
    assert settings.results_dir == tmp_path
    assert settings.rate_limit_requests == OVERRIDDEN_RATE_LIMIT
    assert settings.allowed_hosts == ("127.0.0.1", "localhost")
    assert settings.web_origin == "http://localhost:4173"


def test_from_env_with_nothing_set_gives_defaults() -> None:
    assert Settings.from_env({}) == Settings()


def test_unknown_variable_is_refused() -> None:
    with pytest.raises(SettingsError, match="unknown setting CHANGETWIN_API_DEBUG"):
        Settings.from_env({"CHANGETWIN_API_DEBUG": "1"})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHANGETWIN_API_WEB_ORIGIN", "http://evil.example"),
        ("CHANGETWIN_API_WEB_ORIGIN", "*"),
        ("CHANGETWIN_API_WEB_ORIGIN", "http://127.0.0.1:5173/path"),
        ("CHANGETWIN_API_RATE_LIMIT_REQUESTS", "0"),
        ("CHANGETWIN_API_MAX_BODY_BYTES", "-1"),
        ("CHANGETWIN_API_REQUEST_TIMEOUT_SECONDS", "0"),
        ("CHANGETWIN_API_ALLOWED_HOSTS", "*"),
        ("CHANGETWIN_API_ALLOWED_HOSTS", "evil host"),
        ("CHANGETWIN_API_ALLOWED_HOSTS", ""),
    ],
)
def test_invalid_value_names_the_variable_not_the_value(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as caught:
        Settings.from_env({name: value})
    assert str(caught.value) == f"invalid setting {name}"
