"""Typed settings for the ChangeTwin API.

Every value has a safe local default, so the API runs with no configuration at all. A value can be
changed with an environment variable named ``CHANGETWIN_API_<FIELD>`` (for example
``CHANGETWIN_API_RESULTS_DIR``). No setting is a secret, and no ``.env`` file is read or needed
(threat model C31, C32).

Example:
    >>> from api.settings import Settings
    >>> Settings().web_origin
    'http://127.0.0.1:5173'
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from changetwin.errors import ChangeTwinError

__all__ = [
    "DEFAULT_NETWORKS_DIR",
    "DEFAULT_RESULTS_DIR",
    "ENV_PREFIX",
    "Settings",
    "SettingsError",
]

DEFAULT_RESULTS_DIR: Final = Path(__file__).parent / "mock_results"
"""The mock results folder shipped with the API (Phase 2: example data, not real runs)."""

DEFAULT_NETWORKS_DIR: Final = Path(__file__).parents[1] / "networks"
"""The lab networks (``T1``, ``T2``, ``T3``) whose inventory and rules an upload is checked with."""

ENV_PREFIX: Final = "CHANGETWIN_API_"
"""Prefix of the environment variables read by :meth:`Settings.from_env`."""

_ORIGIN_PATTERN: Final = r"^https?://(127\.0\.0\.1|localhost)(:[0-9]{1,5})?$"
_HOST_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$"
_DIGEST_PATTERN: Final = r"^sha256:[0-9a-f]{64}$"
_COMMIT_PATTERN: Final = r"^[0-9a-f]{7,40}$"


class SettingsError(ChangeTwinError):
    """A ``CHANGETWIN_API_*`` environment variable has a value the API cannot use."""


class Settings(BaseModel):
    """Settings of one API instance, validated by Pydantic and frozen after creation.

    Attributes:
        results_dir: Folder holding one sub-folder per case, each with a ``result.json``.
        web_origin: The only origin CORS allows (the local web app). Must be a loopback origin.
        allowed_hosts: Host header values the API answers to (defends against DNS rebinding).
        rate_limit_requests: Requests one client may make per rate-limit window.
        rate_limit_window_seconds: Length of the rate-limit window.
        max_body_bytes: Largest request body accepted. The read-only API expects no body at all.
        request_timeout_seconds: Time after which a request is answered with 504.
        max_listed_cases: Most case folders the list endpoint reads.
        networks_dir: Folder of the lab networks an upload is checked against (Phase 3 task 9).
        runs_dir: Where each run gets its own fresh working folder; ``None`` makes a new temporary
            folder when the app starts.
        batfish_host: Host of the Batfish service (``batfish`` inside Docker Compose).
        batfish_port: Port of the Batfish service.
        batfish_image: Digest of the Batfish image, ``sha256:...``, written into each result;
            ``None`` reads it from the repository's ``docker-compose.yml``.
        git_commit: Commit written into each result; ``None`` reads it from the repository's
            ``.git`` (``0000000`` when there is none, which means "unknown").
        run_timeout_seconds: Time after which a run is stopped and reported as ``timed_out``.
        upload_timeout_seconds: Time limit of the upload request itself (reading and checking the
            zips; the run happens afterwards in the background).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    results_dir: Path = DEFAULT_RESULTS_DIR
    web_origin: str = Field(default="http://127.0.0.1:5173", pattern=_ORIGIN_PATTERN)
    allowed_hosts: tuple[str, ...] = Field(
        default=("127.0.0.1", "localhost", "api"), min_length=1, max_length=16
    )
    rate_limit_requests: int = Field(default=120, ge=1, le=100_000)
    rate_limit_window_seconds: float = Field(default=60.0, gt=0, le=3600)
    max_body_bytes: int = Field(default=16 * 1024, ge=0, le=20 * 1024 * 1024)
    request_timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    max_listed_cases: int = Field(default=1000, ge=1, le=100_000)
    networks_dir: Path = DEFAULT_NETWORKS_DIR
    runs_dir: Path | None = None
    batfish_host: str = Field(default="127.0.0.1", pattern=_HOST_PATTERN)
    batfish_port: int = Field(default=9996, ge=1, le=65535)
    batfish_image: str | None = Field(default=None, pattern=_DIGEST_PATTERN)
    git_commit: str | None = Field(default=None, pattern=_COMMIT_PATTERN)
    run_timeout_seconds: float = Field(default=900.0, gt=0, le=3600)
    upload_timeout_seconds: float = Field(default=60.0, gt=0, le=300)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        """Reject host names with characters a Host header cannot carry, and wildcards."""
        for host in hosts:
            if re.fullmatch(_HOST_PATTERN, host) is None:
                msg = f"not a valid host name: {host[:60]!r}"
                raise ValueError(msg)
        return hosts

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Settings:
        """Build settings from ``CHANGETWIN_API_*`` variables; unset ones keep their default.

        ``CHANGETWIN_API_ALLOWED_HOSTS`` is a comma-separated list.

        Args:
            environ: The environment, usually ``os.environ``.

        Returns:
            The validated settings.

        Raises:
            SettingsError: If a variable is unknown or its value is invalid. The message names the
                variable, never its value.
        """
        values: dict[str, object] = {}
        for key, raw in environ.items():
            if not key.startswith(ENV_PREFIX):
                continue
            field = key.removeprefix(ENV_PREFIX).lower()
            if field not in cls.model_fields:
                msg = f"unknown setting {key}"
                raise SettingsError(msg)
            if field == "allowed_hosts":
                values[field] = tuple(part.strip() for part in raw.split(",") if part.strip())
            else:
                values[field] = raw
        try:
            return cls.model_validate(values)
        except ValidationError as exc:
            names = sorted({ENV_PREFIX + str(err["loc"][0]).upper() for err in exc.errors()})
            msg = "invalid setting " + ", ".join(names)
            raise SettingsError(msg) from exc
