"""Shared pytest configuration: Hypothesis settings profiles.

Two profiles are registered and one is loaded from the ``HYPOTHESIS_PROFILE`` environment variable
(default ``default``):

- ``default``: Hypothesis defaults (100 examples, random seed), except that the per-example
  ``deadline`` is off. A deadline measures wall-clock time, not correctness: the property tests in
  ``tests/unit/test_golden.py`` create a temporary folder for every example, and on a busy Windows
  machine one example once took longer than the default 200 ms. That is a flaky timing failure,
  not a bug. Every property assertion stays the same.
- ``ci``: the same example count, ``deadline=None``, ``derandomize=True`` so a CI run is
  reproducible, and ``print_blob=True`` so a failure prints a blob that replays it locally with
  ``@reproduce_failure``. CI sets ``HYPOTHESIS_PROFILE=ci``.
"""

import os

from hypothesis import settings

PROFILE_ENV_VAR = "HYPOTHESIS_PROFILE"
DEFAULT_PROFILE = "default"
MIN_EXAMPLES = 100

settings.register_profile(DEFAULT_PROFILE, max_examples=MIN_EXAMPLES, deadline=None)
settings.register_profile(
    "ci",
    max_examples=MIN_EXAMPLES,
    deadline=None,
    derandomize=True,
    print_blob=True,
)
settings.load_profile(os.environ.get(PROFILE_ENV_VAR, DEFAULT_PROFILE))
