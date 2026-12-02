"""Exception classes for the M4 training code.

Every class derives from :class:`changetwin.errors.ChangeTwinError`, so a caller can catch the one
project base class. They live here, not in ``changetwin/errors.py``, because that file is owned by
M5; moving them there is proposed in the Phase 1 task 7 pull request.

Example:
    >>> from ml.errors import ModelIntegrityError
    >>> from changetwin.errors import ChangeTwinError
    >>> issubclass(ModelIntegrityError, ChangeTwinError)
    True
"""

from changetwin.errors import ChangeTwinError

__all__ = ["FeatureRowError", "LeakageError", "ModelIntegrityError", "TrainingError"]


class TrainingError(ChangeTwinError):
    """Training or evaluation cannot go on (for example, too few topologies for the folds)."""


class FeatureRowError(TrainingError):
    """A feature row has the wrong number of features, a bad value or a bad topology name."""


class LeakageError(TrainingError):
    """A row of the held-out topology was found in the training rows of the same fold."""


class ModelIntegrityError(TrainingError):
    """A model file is missing its SHA-256 record, or its SHA-256 does not match the record.

    The model is never unpickled in this case: joblib files are pickles and can run code.
    """
