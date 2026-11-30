"""Exception classes for ChangeTwin.

Every error that ChangeTwin raises on purpose derives from :class:`ChangeTwinError`, so callers
(the CLI and the API) can catch one base class, log the details and show the user a helpful
message without a stack trace. The list is kept small on purpose: add a subclass only when a
caller needs to tell that failure apart.

Example:
    >>> from changetwin.errors import ChangeTwinError, SchemaError
    >>> try:
    ...     raise SchemaError("inventory.json: link device 'core2' is not in devices")
    ... except ChangeTwinError as exc:
    ...     str(exc)
    "inventory.json: link device 'core2' is not in devices"
"""

__all__ = [
    "ChangeTwinError",
    "GoldenFileError",
    "SchemaError",
    "UploadRejectedError",
]


class ChangeTwinError(Exception):
    """Base class for every error ChangeTwin raises on purpose.

    The message must be safe to show to the user: plain text, no stack trace and no secrets.
    """


class SchemaError(ChangeTwinError):
    """An input file (inventory, rules, case or result) does not match its data format.

    Raised at the input boundary after Pydantic validation fails, with a message that names the file
    and the field.
    """


class GoldenFileError(ChangeTwinError):
    """A file in ``tests/golden/`` is malformed, has the wrong shape or is not a golden case file.

    The regression check fails on this error instead of skipping the file.
    """


class UploadRejectedError(ChangeTwinError):
    """An uploaded file or zip archive breaks an upload rule from ``docs/threat_model.md``.

    Examples: a file over 20 MB, more than 200 zip entries, an absolute path, ``..``, a symlink,
    a duplicate name, or a path that resolves outside the extraction folder (zip slip).
    """
