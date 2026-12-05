"""Integration test: regenerate demo case 1's evidence on the real Batfish (Phase 1 task 6).

Needs ``docker compose up -d`` (service ``batfish`` on 127.0.0.1:9996); run with
``nox -s integration``. The run works in its own uniquely named Batfish network, deleted
afterwards (:func:`tools.batfish_smoke.temporary_network`).

The fresh evidence is written to a temporary folder and compared with the copy committed
under ``evidence/demo/case1/``, ignoring only the volatile fields
(:func:`tools.evidence.compare_evidence`: the run time, the tool versions, the output hashes
in ``manifest.json``, and each question's random ``instanceName``).
Nothing Batfish returns is edited.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import evidence as ev
from tools.batfish_smoke import DEFAULT_HOST, DEFAULT_PORT

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SAVED = REPO_ROOT / "evidence" / "demo" / "case1"


def test_case1_evidence_regenerates_identically(tmp_path: Path) -> None:
    inputs = ev.load_case_inputs(REPO_ROOT / "cases", "demo", "case1")
    out = ev.resolve_output_dir(tmp_path, "demo", "case1")
    image = ev.image_from_compose(REPO_ROOT / "docker-compose.yml")
    service = ev.BatfishService(DEFAULT_HOST, DEFAULT_PORT, "changetwin-evidence-it")

    [manifest] = ev.run_cases([(inputs, out)], image, service)

    assert ev.compare_evidence(SAVED, out) == []
    saved_manifest = json.loads((SAVED / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["versions"] == saved_manifest["versions"]
    assert manifest["inputs"] == saved_manifest["inputs"]


def test_unreachable_batfish_is_a_service_error(tmp_path: Path) -> None:
    inputs = ev.load_case_inputs(REPO_ROOT / "cases", "demo", "case1")
    out = ev.resolve_output_dir(tmp_path, "demo", "case1")
    service = ev.BatfishService(DEFAULT_HOST, 9, "changetwin-evidence-it")
    with pytest.raises(ev.BatfishServiceError, match=r"127\.0\.0\.1:9 failed"):
        ev.run_cases([(inputs, out)], "img@sha256:00", service)
    assert not out.exists()
