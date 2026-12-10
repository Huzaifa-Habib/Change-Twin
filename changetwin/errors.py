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


class TrainingError(ChangeTwinError):
    """Severity-model training or evaluation (module M4) cannot go on.

    Example: too few topologies for leave-one-topology-out folds. The subclasses below name the
    failures a caller may need to tell apart.
    """


class FeatureRowError(TrainingError):
    """A feature row has the wrong number of features, a bad value or a bad topology name."""


class LeakageError(TrainingError):
    """A row of the held-out topology was found in the training rows of the same fold."""


class ModelIntegrityError(TrainingError):
    """A model file is missing its SHA-256 record, or its SHA-256 does not match the record.

    The model is never unpickled in this case: joblib files are pickles and can run code.
    """


class UnsafePathError(ChangeTwinError):
    """A path or folder name would leave its base folder or is not an accepted name.

    Examples: a case name that breaks the identifier rule, ``..`` in a path, a symlink, or a path
    that resolves outside the base folder (module M1, ``changetwin/inventory.py``).
    """


class DependencyError(ChangeTwinError):
    """A dependency set cannot be built because a rule and the inventory do not agree.

    Examples: a rule whose source or destination zone, or one of whose destination devices, is not
    in the inventory (module M1, ``changetwin/dependency.py``).
    """


class ConfigTextError(ChangeTwinError):
    """A config file cannot be split into lines and blocks safely (module M1, ``ios_blocks``).

    Examples: a carriage return without a line feed (Batfish's line numbers for it are not
    measured), a file over the 20 MB limit, a symbolic link, or a snapshot without ``configs/``.
    """


class PatchError(ChangeTwinError):
    """A patched copy of a snapshot cannot be built (module M1, ADR 0006).

    Examples: a line edit whose line number is out of range or whose expected text does not match,
    a file name that could leave the copy's folder, or a work folder inside the input folder. The
    input folder is never written, so this error never leaves it changed.
    """


class OutOfScopeChangeError(ChangeTwinError):
    """An upload's change cannot be checked, so it is refused at the input boundary (issue #5).

    Examples: the old and new configs do not differ; the change touches neither ACL nor routing
    configuration; or a changed line is out of scope (NAT, VPN, Wi-Fi, IPv6, a routing protocol
    other than OSPF) or not understood (module M1, ``changetwin/change_type.py``). The message
    never repeats config text beyond a command keyword.
    """


class BatfishError(ChangeTwinError):
    """Base class for the errors of the Batfish client (M2, ``changetwin/batfish_client.py``)."""


class BatfishInputError(BatfishError):
    """A snapshot folder or a network-name prefix given to the Batfish client is not acceptable.

    Examples: the folder does not exist, has no ``configs/`` folder, holds a link, or the prefix
    does not match the allowed pattern. Nothing is sent to Batfish in this case.
    """


class BatfishServiceError(BatfishError):
    """The Batfish service could not be reached, or it failed while loading or answering.

    The message names the step that failed; the details go to the log.
    """


class BatfishAnswerError(BatfishError):
    """A Batfish answer does not have the shape the client relies on.

    Examples: the status is not ``SUCCESS``, a column measured in ``docs/batfish_notes.md`` is
    missing, or a value has the wrong type. The client never guesses a missing value.
    """


class GateError(ChangeTwinError):
    """The coverage gate cannot judge a rule, so it gives no verdict at all (M3, ``gate.py``).

    Examples: the old and new inputs do not belong together (a rule without a dependency set or
    without reachability facts), or a Batfish warning names a file that the result format cannot
    hold. The gate fails closed: it raises this error instead of letting such input pass.
    """


class CliError(ChangeTwinError):
    """A command-line argument, or a file the CLI reads itself, is not acceptable (M3, ``cli.py``).

    Examples: an unknown ``--without`` name, a ``--git-commit`` that is not a hex commit id, or a
    ``docker-compose.yml`` that pins no ``batfish/allinone`` image by digest. The CLI exits with
    code 3 and one plain line.
    """


class PipelineError(ChangeTwinError):
    """A case cannot be run end to end into valid results (M3, ``pipeline.py``).

    Examples: the saved evidence was collected from other input files than the case folder holds,
    ``case.yaml`` names another change type than the diff gives, a Batfish value does not fit the
    result format, or a ``changetwin`` FAIL would have no root cause because it was switched off.
    No result is written then.
    """


class RootCauseError(ChangeTwinError):
    """A root cause, fix or impact list cannot be built from the facts (M3, ``root_cause.py``).

    Examples: the rule is not a ``changetwin`` FAIL whose gate passed (a root cause is built only
    then, Phase 1 finding 3), no failing flow has a trace in both snapshots, or a Batfish value
    (a device, interface, disposition or address) does not fit the result format. The tool never
    guesses: it raises this error instead. A line that cannot be found is not an error; the root
    cause then says why in ``not_found_reason``.
    """


class LintError(ChangeTwinError):
    """Batfish rows given to the advisory ACL lint lack the measured shape (M1, ``acl_lint``).

    Example: a ``filterLineReachability`` row whose ``Sources`` entry is not ``node: acl``. Config
    text never raises it: a line the lint does not understand is listed as not understood instead.
    """
