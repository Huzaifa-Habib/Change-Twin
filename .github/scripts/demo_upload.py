"""One demo upload through the running stack, checked to the result (Phase 3 task 9, decision D3).

Used by the ``compose`` job in ``.github/workflows/compose.yml`` on a fresh runner, after
``docker compose up --wait``. Standard library only, so it needs no install step.

Steps, each one failing the job with a clear message:

1. ``GET /api/networks`` lists the lab network.
2. Two refusals that must never reach Batfish: a zip-slip entry (400 ``upload_rejected``) and an
   unchanged snapshot (422 ``out_of_scope``, issue #5). Neither body may hold a traceback.
3. The demo case's ``old/configs`` and ``new/configs`` are zipped and posted to
   ``/api/uploads/<network>``; the answer is 202 with a run id.
4. ``/api/runs/<run_id>`` is polled until the run ends; it must be ``done`` with all three
   workflows, each naming the run id, each with rules R1 to R6, and the ``changetwin`` verdict of
   ``--rule`` must be ``--expect`` (demo case 1: R1 is UNKNOWN because ``core.cfg`` is missing).

Usage::

    python3 .github/scripts/demo_upload.py http://127.0.0.1:5173 cases/demo/case1 T1 \\
        --rule R1 --expect UNKNOWN
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

POLL_SECONDS = 3.0
OK, ACCEPTED, BAD_REQUEST, UNPROCESSABLE = 200, 202, 400, 422
WORKFLOWS = {"batfish_only", "any_warning", "changetwin"}
RULES = [f"R{i}" for i in range(1, 7)]


def snapshot_zip(folder: Path) -> bytes:
    """Zip ``folder/*`` as ``configs/<name>``."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            archive.writestr(f"configs/{path.name}", path.read_bytes())
    return buffer.getvalue()


def multipart(files: dict[str, bytes]) -> tuple[bytes, str]:
    """Encode files as a multipart/form-data body; return the body and its content type."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, data in files.items():
        head = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{name}.zip"\r\nContent-Type: application/zip\r\n\r\n'
        )
        parts.append(head.encode("ascii") + data + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode("ascii")
    return body, f"multipart/form-data; boundary={boundary}"


def request(url: str, body: bytes | None = None, content_type: str = "") -> tuple[int, dict]:
    """Send a request; return the status and the JSON body (also for error statuses)."""
    headers = {"Accept": "application/json"}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(  # noqa: S310 (the URL is the local stack given by the workflow)
        url, data=body, headers=headers, method="POST" if body is not None else "GET"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:  # noqa: S310
            status, text = response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode("utf-8")
    if "Traceback" in text:
        fail(f"{url}: the answer holds a traceback: {text[:300]}")
    return status, json.loads(text)


def fail(message: str) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    sys.exit(1)


def expect(status: int, body: dict, wanted: int, code: str | None = None) -> None:
    if status != wanted or (code is not None and body.get("error", {}).get("code") != code):
        fail(f"expected {wanted} {code or ''}, got {status}: {json.dumps(body)[:500]}")
    print(f"ok {wanted} {code or ''}".rstrip())


def check_refusals(api: str, network: str, old: bytes) -> None:
    """Two uploads that must be refused before Batfish is asked anything."""
    slip = io.BytesIO()
    with zipfile.ZipFile(slip, "w") as archive:
        archive.writestr("configs/../../evil.cfg", "hostname evil\n")
    url = f"{api}/uploads/{network}"
    status, body = request(url, *multipart({"old": old, "new": slip.getvalue()}))
    expect(status, body, BAD_REQUEST, "upload_rejected")
    status, body = request(url, *multipart({"old": old, "new": old}))
    expect(status, body, UNPROCESSABLE, "out_of_scope")
    print("  ", body["error"]["message"])


def wait_for(api: str, run_id: str, max_wait: float) -> dict:
    """Poll the run until it is no longer running; return its last state."""
    deadline = time.monotonic() + max_wait
    while True:
        status, body = request(f"{api}/runs/{run_id}")
        if status != OK:
            expect(status, body, OK)
        if body["state"] != "running":
            return body
        if time.monotonic() > deadline:
            fail(f"run {run_id} still running after {max_wait:.0f} s")
        time.sleep(POLL_SECONDS)


def check_results(body: dict, run_id: str, rule: str, wanted: str) -> None:
    """The run is done, with three workflows of R1 to R6 and the expected changetwin verdict."""
    if body["state"] != "done":
        fail(f"run ended {body['state']}: {body.get('message')}")
    results = body["results"]
    if set(results) != WORKFLOWS:
        fail(f"workflows {sorted(results)}")
    for workflow, result in results.items():
        if result["case_id"] != run_id:
            fail(f"{workflow} result names case {result['case_id']}")
        rules = [item["rule"] for item in result["rules"]]
        if rules != RULES:
            fail(f"{workflow} rules {rules}")
        letters = "".join(item["verdict"][0] for item in result["rules"])
        print(f"{workflow:<13} {letters}")
    verdicts = {item["rule"]: item["verdict"] for item in results["changetwin"]["rules"]}
    if verdicts[rule] != wanted:
        fail(f"changetwin {rule} is {verdicts[rule]}, expected {wanted}")
    print(f"ok changetwin {rule} {wanted}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("case", type=Path)
    parser.add_argument("network")
    parser.add_argument("--rule", default="R1")
    parser.add_argument("--expect", default="UNKNOWN")
    parser.add_argument("--max-wait", type=float, default=1200.0)
    args = parser.parse_args()
    api = args.base_url.rstrip("/") + "/api"
    old = snapshot_zip(args.case / "old" / "configs")
    new = snapshot_zip(args.case / "new" / "configs")
    status, body = request(f"{api}/networks")
    expect(status, body, OK)
    if args.network not in body["networks"]:
        fail(f"network {args.network} not listed: {body}")
    check_refusals(api, args.network, old)
    status, body = request(f"{api}/uploads/{args.network}", *multipart({"old": old, "new": new}))
    expect(status, body, ACCEPTED)
    run_id = body["run_id"]
    print(f"run {run_id} started")
    check_results(wait_for(api, run_id, args.max_wait), run_id, args.rule, args.expect)


if __name__ == "__main__":
    main()
