"""Checks on ``.trivyignore.yaml`` and the Trivy gate in CI (ADR 0010).

An accepted Trivy finding is the one place where the image-scan gate lets a known vulnerability
through, so the rules for an entry (ADR 0010, "How to handle a Trivy finding") are enforced here
rather than left to review alone:

- only vulnerability entries, one per id, each id a CVE or GHSA identifier;
- every entry is scoped to at least one exact package URL (``pkg:<type>/<name>@<version>``), so
  the same CVE in any other package or version still fails the gate;
- every entry has a statement naming the reviewer and the date it was added, and an
  ``expired_at`` no more than 90 days after that date (after expiry Trivy stops applying the
  entry and the gate fails again);
- the CI job reads this file and the gate flags are unchanged.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
IGNORE_FILE = REPO / ".trivyignore.yaml"
CI_WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"

MAX_EXCEPTION_DAYS = 90
MIN_STATEMENT_LENGTH = 100
ID_PATTERN = re.compile(r"^(CVE-\d{4}-\d{4,}|GHSA(-[23456789cfghjmpqrvwx]{4}){3})$")
EXACT_PURL = re.compile(r"^pkg:[a-z0-9.+-]+/[^@\s]+@[^@\s]+$")
ADDED = re.compile(r"Added: (\d{4}-\d{2}-\d{2})")
REVIEWER = re.compile(r"Reviewer: \S")
GATE_FLAGS = (
    "--scanners vuln",
    "--ignore-unfixed",
    "--severity HIGH,CRITICAL",
    "--exit-code 1",
    "--ignorefile .trivyignore.yaml",
)


def _entries() -> list[dict[str, Any]]:
    data = yaml.safe_load(IGNORE_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    entries = data["vulnerabilities"]
    assert isinstance(entries, list)
    return entries


def test_only_vulnerability_entries() -> None:
    """The file accepts vulnerabilities only, never misconfigurations, secrets or licenses."""
    data = yaml.safe_load(IGNORE_FILE.read_text(encoding="utf-8"))
    assert set(data) == {"vulnerabilities"}


def test_no_plain_text_ignore_file() -> None:
    """Exceptions live in one file; a plain ``.trivyignore`` cannot be scoped to a package."""
    assert not (REPO / ".trivyignore").exists()


def test_ids_are_valid_and_unique() -> None:
    """Each entry names one CVE or GHSA id, and no id appears twice."""
    ids = [entry["id"] for entry in _entries()]
    assert ids, "the file should be deleted rather than left empty"
    assert all(ID_PATTERN.match(i) for i in ids), ids
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("entry", _entries(), ids=lambda e: str(e["id"]))
def test_entry_is_scoped_to_exact_packages(entry: dict[str, Any]) -> None:
    """Without ``purls`` an entry hides the id in every package; each purl names one version."""
    purls = entry.get("purls")
    assert isinstance(purls, list)
    assert purls
    assert all(isinstance(p, str) and EXACT_PURL.match(p) for p in purls), purls


@pytest.mark.parametrize("entry", _entries(), ids=lambda e: str(e["id"]))
def test_entry_has_reason_reviewer_and_bounded_expiry(entry: dict[str, Any]) -> None:
    """The statement gives the reviewer and date added; the expiry is at most 90 days after it."""
    statement = entry.get("statement")
    assert isinstance(statement, str)
    assert len(statement) > MIN_STATEMENT_LENGTH, "explain why the finding is not exploitable"
    assert REVIEWER.search(statement)
    added_match = ADDED.search(statement)
    assert added_match
    added = dt.date.fromisoformat(added_match.group(1))
    expired_at = entry.get("expired_at")
    assert isinstance(expired_at, dt.date), "expired_at must be a yyyy-mm-dd date"
    assert added < expired_at <= added + dt.timedelta(days=MAX_EXCEPTION_DAYS)


def test_ci_gate_reads_the_ignore_file_and_keeps_its_flags() -> None:
    """The image-scan step passes the ignore file and still fails on fixable HIGH and CRITICAL."""
    text = CI_WORKFLOW.read_text(encoding="utf-8")
    start = text.index("trivy image --image-src")
    command = " ".join(text[start : text.index('"${image}"', start)].replace("\\\n", " ").split())
    for flag in GATE_FLAGS:
        assert flag in command, flag
