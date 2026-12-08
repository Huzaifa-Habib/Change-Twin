"""Read-only access to stored ``result.json`` files, with the path checks of threat model C13, C14.

The results folder holds one sub-folder per case, named by its case id, each with a
``result.json``::

    <results_dir>/T1-INC-DEV-01/result.json

A case id is untrusted input (it comes from the URL). Before any file is opened it must match
:data:`changetwin.schema.ID_PATTERN`, neither the case folder nor the file may be a symlink, and
the resolved file must lie inside the resolved results folder.

Example:
    >>> from api.settings import DEFAULT_RESULTS_DIR
    >>> store = ResultStore(DEFAULT_RESULTS_DIR, max_listed=1000)
    >>> store.list_case_ids()
    ('T1-INC-DEV-01',)
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from changetwin.errors import ChangeTwinError, SchemaError
from changetwin.schema import Result, is_valid_identifier, load_result

__all__ = [
    "RESULT_FILE",
    "InvalidCaseIdError",
    "ResultNotFoundError",
    "ResultStore",
    "StoredResultError",
]

RESULT_FILE: Final = "result.json"
"""Name of the result file inside each case folder."""

logger = logging.getLogger(__name__)


class InvalidCaseIdError(ChangeTwinError):
    """A case id does not match ``ID_PATTERN`` (the API answers 400)."""


class ResultNotFoundError(ChangeTwinError):
    """No usable result exists for a valid case id (the API answers 404).

    This covers a missing folder or file and a folder or file that is a symlink or resolves
    outside the results folder: the client learns only that there is no result.
    """


class StoredResultError(ChangeTwinError):
    """A stored ``result.json`` is not a valid result for its case (the API answers 500)."""


class ResultStore:
    """Lists and loads the results in one folder.

    Args:
        results_dir: The results folder. It need not exist yet; a missing folder lists nothing.
        max_listed: The most case folders :meth:`list_case_ids` returns.
    """

    def __init__(self, results_dir: Path, *, max_listed: int) -> None:
        self._base = results_dir
        self._max_listed = max_listed

    def _resolved_base(self) -> Path | None:
        """Return the resolved results folder, or ``None`` if it is missing or a symlink."""
        if self._base.is_symlink():
            logger.warning("results folder %s is a symlink; it is not read", self._base)
            return None
        try:
            base = self._base.resolve(strict=True)
        except OSError:
            return None
        return base if base.is_dir() else None

    def _checked_file(self, base: Path, case_id: str) -> Path | None:
        """Return the case's result file if every path check passes, else ``None``."""
        folder = base / case_id
        candidate = folder / RESULT_FILE
        if folder.is_symlink() or folder.is_junction() or candidate.is_symlink():
            logger.warning("case %s: symlink in the results folder refused", case_id)
            return None
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            return None
        if not resolved.is_relative_to(base) or resolved.parent != base / case_id:
            logger.warning("case %s: resolves outside the results folder; refused", case_id)
            return None
        return resolved if resolved.is_file() else None

    def list_case_ids(self) -> tuple[str, ...]:
        """List the case ids that have a stored result, sorted.

        Folders whose name is not a valid case id, symlinks, and folders without a regular
        ``result.json`` are left out. The files are not parsed here.

        Returns:
            At most ``max_listed`` case ids.
        """
        base = self._resolved_base()
        if base is None:
            return ()
        found: list[str] = []
        for entry in sorted(base.iterdir(), key=lambda path: path.name):
            if len(found) >= self._max_listed:
                logger.warning("results folder holds more than %d cases; list cut", len(found))
                break
            if not is_valid_identifier(entry.name) or entry.is_symlink() or not entry.is_dir():
                continue
            if self._checked_file(base, entry.name) is not None:
                found.append(entry.name)
        return tuple(found)

    def load(self, case_id: str) -> Result:
        """Load and validate one stored result.

        Args:
            case_id: The untrusted case id from the request.

        Returns:
            The result, validated by :func:`changetwin.schema.load_result`.

        Raises:
            InvalidCaseIdError: If ``case_id`` does not match ``ID_PATTERN``.
            ResultNotFoundError: If there is no usable result file for the case.
            StoredResultError: If the file is not a valid result or names another case.
        """
        if not is_valid_identifier(case_id):
            msg = "case id does not match the id pattern"
            raise InvalidCaseIdError(msg)
        base = self._resolved_base()
        path = None if base is None else self._checked_file(base, case_id)
        if path is None:
            msg = f"no stored result for case {case_id}"
            raise ResultNotFoundError(msg)
        try:
            result = load_result(path)
        except SchemaError as exc:
            msg = f"the stored result for case {case_id} is not a valid result"
            raise StoredResultError(msg) from exc
        if result.case_id != case_id:
            msg = f"the stored result in folder {case_id} names case {result.case_id}"
            raise StoredResultError(msg)
        return result
