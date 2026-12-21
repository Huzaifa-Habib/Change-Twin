# ADR 0010: Scan the container image, publish SBOMs and run OpenSSF Scorecard in CI

- **Status:** Accepted
- **Date:** 2026-12-01
- **Approval:** Approved by the user as part of the Phase 1 plan (task 9, "added on approval, 1 Dec 2026").
  No scope change: CLAUDE.md already requires a Trivy image scan; this ADR records how it and two related
  checks are built.

## Context
CLAUDE.md ("Security rules", supply chain) asks for lockfiles, `pip-audit`, `npm audit --audit-level=high`,
Dependabot, a Trivy image scan, and GitHub Actions pinned to full commit SHAs with least-privilege
`permissions:`. After Phase 0 everything was in CI except the Trivy scan (threat model C40, planned for
Phase 3). Two more gaps were found when planning Phase 1:
- Nobody could say exactly which packages, at which versions, a given build was made from, except by reading
  two lockfiles by hand. A software bill of materials (SBOM) answers that in a standard format.
- Nothing checked the repository's own security settings (branch protection, token permissions, pinned
  dependencies) from the outside.

Facts checked on 1 Dec 2026 (each with `gh api`, never from memory):
- Trivy releases: v0.77.0 (published 1 Dec 2026, the same day) and v0.76.2 (5 Nov 2026). The release
  archive `trivy_0.76.2_Linux-64bit.tar.gz` has SHA-256
  `bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf`, which matches the release's
  `trivy_0.76.2_checksums.txt` and a local `sha256sum` of the downloaded file.
- `ossf/scorecard-action` v2.6.0 is commit `23f22cd43608bae7a1f1fa2603d7314dee9538a5`;
  `actions/upload-artifact` v7.0.2 is `cf430e030ddbb5b0abf93d22962f4752f3646cd9`;
  `github/codeql-action` v4.39.5 is `915412ff23e8b7659517e607487dbeae018f2934`. The first two are the same
  SHAs used by the official example workflow (`ossf/scorecard`, `.github/workflows/scorecard-analysis.yml`).
- uv 0.13.10 can write CycloneDX 1.5 straight from `uv.lock` (`uv export --format cyclonedx1.5`, marked
  experimental). npm 11.7.0 has `npm sbom --sbom-format cyclonedx`, which works from the lockfile alone with
  `--package-lock-only`. A local run gave 66 Python components (the 67 packages in `uv.lock` minus the
  project) and 371 npm components (the 371 packages in `web/package-lock.json`).
- The Batfish image `batfish/allinone@sha256:54cb0ed9...` is large (a Java bundle and Python packages). A local
  Trivy run with the default 5-minute timeout failed with `context deadline exceeded`.

Options considered for Trivy:
1. `aquasecurity/trivy-action` pinned to a SHA. The action downloads Trivy itself at run time, so the SHA pins
   the wrapper, not the scanner binary. Trivy's own advisory GHSA-69fq-xp46-6x23 (published 21 Mar 2026,
   read with `gh api` on 1 Dec 2026) reports that on 19 Mar 2026 an attacker force-pushed 76 of 77
   `trivy-action` tags and published a malicious Trivy v0.69.4 release. Users who referenced a binary or image
   by a fixed hash were not affected. Trivy 0.76.2 is also later than the fixed versions of the 2026 advisories
   GHSA-mcj4-mphf-j9ff (fixed in 0.71.1) and GHSA-8rc5-4fr6-64pw (fixed in 0.72.0).
2. **The Trivy release binary, pinned by SHA-256 and checked against the release checksums file** (the
   same pattern as `.github/scripts/install-gitleaks.sh`). Chosen: the exact scanner binary is fixed in the
   repository, and no third-party action runs.

Options considered for the Python SBOM: `uv export --format requirements.txt` followed by `cyclonedx-py`, or
uv's own CycloneDX export. We chose uv's own export: it reads `uv.lock` directly (with hashes), adds no new
tool to the supply chain, and is pinned by `UV_VERSION`. Because it is experimental, CI checks its output
against the lockfile on every run (below), so a format change cannot pass silently.

## Decision
We will run three supply-chain checks in GitHub Actions, in addition to the Phase 0 ones.

**1. `image-scan` job (`.github/workflows/ci.yml`, every pull request and push to `main`).**
- `.github/scripts/install-trivy.sh` installs Trivy 0.76.2 after two SHA-256 checks (pinned hash and the
  release checksums file). A version bump changes the version and the hash together in a reviewed PR, and uses
  a release at least two weeks old.
- `.github/scripts/compose-images.sh` reads every `image:` in `docker-compose.yml` and fails unless each is
  pinned as `name@sha256:<64 hex>`. The job scans exactly that list, so the scanned digest and the digest
  `docker compose up` runs cannot drift apart. The job first self-tests the reader: a tag-only image must be
  rejected.
- The gate is `trivy image --image-src remote --platform linux/amd64 --scanners vuln --ignore-unfixed
  --severity HIGH,CRITICAL --exit-code 1 --timeout 20m`: the job fails on any HIGH or CRITICAL
  vulnerability that has a fixed version.

**2. `sbom` job (`ci.yml`).** It writes `sbom/python.cdx.json` (`uv export --locked --preview-features
sbom-export --format cyclonedx1.5 --all-groups`) and `sbom/npm.cdx.json` (`npm sbom --sbom-format cyclonedx
--sbom-type application --package-lock-only`), then runs `.github/scripts/check_sboms.py`, which fails unless
both are CycloneDX JSON with a `specVersion`, unique `bom-ref`s, and exactly one component per lockfile
package. The two files are uploaded as the artifact `sbom-cyclonedx` (30 days) with
`actions/upload-artifact` pinned to a SHA.

**3. `.github/workflows/scorecard.yml`.** OpenSSF Scorecard, following the official example linked from the
`ossf/scorecard-action` README: on push to `main`, weekly (Mondays 03:30 UTC) and on manual dispatch, with
`permissions: read-all` at the top level and only `security-events: write` (SARIF upload to code scanning)
and `id-token: write` (signing results published with `publish_results: true`) on the one job. The job uses
only the README's approved actions and no `run` steps, as the publishing rules require.

**Pinning.** Every `uses:` in `.github/workflows/` is a 40-hex commit SHA with a `# vX.Y.Z` comment, resolved
with `gh api repos/<owner>/<repo>/commits/<tag>`. Dependabot's `github-actions` ecosystem updates SHA and
comment together.

### How to handle a Trivy finding
1. **A new HIGH or CRITICAL finding with a fix fails the job.** First choice: bump the image digest (a
   Dependabot `docker-compose` PR or a manual bump by Hasan, who owns the Batfish compose file), re-run
   `nox -s integration`, and record the new version in `docs/batfish_notes.md`.
2. **If no fixed image exists yet**, a finding may be accepted only in `.trivyignore.yaml` (Trivy's YAML
   ignore format, passed to the gate with `--ignorefile .trivyignore.yaml`), one entry per CVE. Each entry
   has: `purls` naming the exact package and version (so the same CVE in any other package or version still
   fails the gate; `paths` is added as well when Trivy reports a file path for the finding); a comment and a
   `statement` giving why it is not exploitable in our use, with the evidence checked in the image itself;
   the reviewer and the date added; and an `expired_at` date no more than 90 days after that, after which
   Trivy stops applying the entry and the gate fails again. `tests/unit/test_trivyignore.py` enforces these
   rules and checks that the CI command still carries the gate flags. A plain `.trivyignore` is not used,
   because it cannot be scoped to a package.
3. Never remove `--exit-code 1`, lower the severity, or drop `--ignore-unfixed` to make the job pass
   (CLAUDE.md: never weaken a check).

### Findings at adoption
The first run of the gate (CI run 46721770282 on PR #35, 1 Dec 2026), and a local run of the same command
with Trivy 0.76.2 on Windows, both exit with code 1 on
`batfish/allinone@sha256:54cb0ed94fd9a3c1ca0985f73e5be479e955cee9b9f6a6799b66be3364fd8e5c` (ubuntu 26.04). Both
runs found the same **1,290 fixable findings: 1,220 HIGH and 70 CRITICAL**.

| Layer | Package | HIGH | CRITICAL | Used by the running Batfish service? |
|---|---|---|---|---|
| ubuntu | `linux-libc-dev` (kernel headers) | 1,161 | 64 | No. These are headers for compiling; a container uses the host's kernel. |
| ubuntu | `openjdk-25-jre-headless` | 1 | 0 | **Yes**: the JVM that runs Batfish. |
| ubuntu | `openssl`, `libssl3t64`, `openssl-provider-legacy` | 3 | 0 | Not analysed. Batfish serves plain HTTP on 127.0.0.1:9996, but whether any running code loads OpenSSL was not checked. |
| ubuntu | `apt`, `libapt-pkg7.0`, `libbrotli1` | 3 | 0 | No (`apt` is not run in a read-only container). |
| jar | `jackson-databind`, `jackson-core`, `guava`, `lz4-java` (inside `allinone-bundle.jar`) | 7 | 0 | **Yes**: these libraries are loaded by the Batfish process (whether the vulnerable code paths are reached was not analysed). |
| python | `pillow`, `certifi`, `tornado`, `urllib3`, `soupsieve`, `jupyterlab`, `notebook`, `nbconvert` | 33 | 6 | No. They belong to the bundled Jupyter server, which our compose `entrypoint` does not start. |
| go | `stdlib` in `usr/bin/pebble` | 12 | 0 | No (not started). |

The pinned digest is the newest Batfish release: on 1 Dec 2026, Docker Hub's `latest` and `2026.08.27.3685`
tags both point to this digest, and the only newer tags are `test-*` builds. There is no fixed release to
bump to.

**Newer test build (checked 2 Dec 2026).** The same gate (Trivy 0.76.2, same flags, run locally on Windows)
was run on the newest Docker Hub build, `batfish/allinone:test-2026.12.02.3951`
(index `sha256:a399e6dbb7cc91c020d0cd1dd0b04cb4e7fdb948643fd477b1fd95cfe67e159b`, pushed 2 Dec 2026). It
exits with code 1 on **one** fixable finding: `CVE-2025-47273` (HIGH, `setuptools` 70.3.0, fixed in 78.1.1,
Python layer). The 1,225 kernel-header findings and the JVM, OpenSSL, Jackson/Guava/lz4 and Go `pebble`
findings above are not reported in that build. This is a `test-*` build, not a release.

**Image bump (PR #48, merged 4 Dec 2026).** Hasan moved `docker-compose.yml` to that test build
(`batfish/allinone@sha256:a399e6db...`), with `nox -s integration` and the evidence in `docs/batfish_notes.md`
("Batfish test build test-2026.12.02.3951"). This follows rule 1 above. The 1,290 findings of the release
image are no longer in the scanned image.

**The remaining finding: CVE-2025-47273 in `setuptools` 70.3.0 (one entry in `.trivyignore.yaml`).**
Checked in the image on 4 Dec 2026 by `huzaifa-m5` (a throwaway `docker run --rm --network none --entrypoint
sh` of the pinned digest; the running Batfish container was not touched), confirming hasan-m2-m3's notes:
- The only file in the image that names `setuptools` 70.3.0 is pip 26.3's own SBOM,
  `/opt/venv/lib/python3.14/site-packages/pip/_vendor/bom.cdx.json`. pip's `vendor.txt` lists
  `setuptools==70.3.0` because pip vendors `pkg_resources` from it; that folder holds only `LICENSE` and
  `__init__.py`.
- The installed setuptools is **84.2.1** (`setuptools-84.2.1.dist-info`; `import setuptools` in
  `/opt/venv/bin/python` prints 84.2.1), later than the fixed 78.1.1. Trivy lists it with no finding.
- There is no `package_index.py` (the module the CVE is in) anywhere in the image.

Trivy 0.76.2 reports the 70.3.0 package under its aggregated `Python` target with no file path (JSON run
with `--list-all-pkgs`), so a `paths` scope cannot match it. The entry is scoped to the exact purl
`pkg:pypi/setuptools@70.3.0` and expires on 2027-01-31; it is to be reviewed when the next official Batfish
release is published, or on that date, whichever is first. With the entry, the unchanged gate exits 0 on
the pinned image; with ignore loading disabled (`--ignorefile ""`) it still exits 1 on this one finding.

**Status: exception approved by the lead, Huzaifa, on 4 Dec 2026** (recorded in the entry's reviewer field before
PR #35 was merged). The gate flags are unchanged.

**Image bump (10 Dec 2026, `m2/batfish-image-2026-12-08`).** After the Trivy DB update of 9 Dec 2026 the gate
failed on the pinned `test-2026.12.02.3951` with 9 fixable HIGH findings in the ubuntu layer (CVE-2026-143951 in
`dbus`, `dbus-bin`, `dbus-daemon`, `dbus-session-bus-common`, `dbus-system-bus-common`, `libdbus-1-3`, fixed in
1.16.2-2ubuntu4.1; CVE-2026-136270 in `libc-bin`, `libc-gconv-modules-extra`, `libc6`, fixed in
2.43-2ubuntu2.8). Following rule 1, Hasan's agent moved `docker-compose.yml` to the newest Docker Hub build on 9 Dec 2026,
`test-2026.12.08.3965` (index `sha256:0d0fa270b04855894d1581769467e82aefc935927d872c0a807d11b277c459fa`). The
unchanged gate, run locally with Trivy 0.76.2 on 10 Dec 2026, exits 1 on the old pin (`Total: 9 (HIGH: 9,
CRITICAL: 0)`) and 0 on the new one; with `--ignorefile ""` it exits 1 on
CVE-2025-47273 (`setuptools` 70.3.0) only, so the existing `.trivyignore.yaml` entry is still needed; the entry
itself (id, package URL, expiry, statement) is unchanged and only its comment now names the new image. Its three facts were re-checked in the new image. Evidence: `docs/batfish_notes.md`, "Batfish test
build `test-2026.12.08.3965`". No new ignore entry was added.

**Image bump (21 Dec 2026, `m2/batfish-2026-12-20`).** CI job `image-scan` failed on every pull request (for
example run 50821981173, PR #102) on the pinned `test-2026.12.08.3965` with 7 fixable HIGH findings: CVE-2026-150246
in `login.defs` and `passwd` (ubuntu layer, installed `1:4.17.4-2ubuntu3.1`, fixed `1:4.17.4-2ubuntu3.2`), and
CVE-2026-97044, CVE-2026-97048, CVE-2026-97049, CVE-2026-97050 and CVE-2026-97053 in the Go `stdlib` `v1.27.3` of
`usr/bin/pebble` (fixed in 1.27.5). Following rule 1, Hasan's agent moved `docker-compose.yml` to the newest Docker
Hub build, `test-2026.12.20.3993` (index
`sha256:d4e9691bbae02cc5759ba7dbbac77c8153bf8dc958eebb2bde206860ada78f32`). Trivy was not run locally this time
(no local pull: too little disk and memory); the CI `image-scan` job of the bump pull request is the check, and its
result is recorded in `docs/batfish_notes.md`, "Batfish test build `test-2026.12.20.3993`". The
`.trivyignore.yaml` entry for CVE-2025-47273 is unchanged except its comment. The new image fixed the ubuntu
finding, but the 5 Go `stdlib` findings in `usr/bin/pebble` remained, and no Batfish build with Go 1.27.5 existed.
**Exception approved by the lead (Huzaifa) in the Claude Code session on 21 Dec 2026:** 5 entries in
`.trivyignore.yaml` (CVE-2026-97044, CVE-2026-97048, CVE-2026-97049, CVE-2026-97050, CVE-2026-97053), each scoped to
`pkg:golang/stdlib@v1.27.3` and the path `usr/bin/pebble`, expiring 2027-01-31. Reason: `pebble` is the base
image's service manager, not started by our compose entrypoint; Batfish is bound to 127.0.0.1 and receives no
outside traffic. Re-check rule: when a Batfish build with Go >= 1.27.5 is published, re-pin and drop the entries;
on expiry the gate fails again and the exception must be re-decided.

## Consequences
- The scanner, the image digest and every action are fixed in the repository; a change to any of them is a
  reviewed diff.
- `image-scan` downloads the Batfish image layers and the Trivy database on every run, which adds several
  minutes to CI. Accepted for now; a cache can be added later if CI time becomes a problem.
- New CVEs are found only when CI runs (every PR and push to `main`). An unchanged image can become "failing"
  overnight; that is the point, and the handling rules above apply.
- The Python SBOM depends on an experimental uv feature. If a uv upgrade changes it, `check_sboms.py` fails
  and the fallback is `cyclonedx-py` on a `uv export --format requirements.txt` file.
- Scorecard runs only on `main`, so this PR cannot show its first run; the coordinator checks the first run
  after merge. Its score is information, not a gate.
- From Phase 3 the app images (`api`, `web`) join `docker-compose.yml`; the same job scans them with no
  change, and they must be digest-pinned or the reader fails.

## Addendum (13 Dec 2026): `integration` job (`.github/workflows/integration.yml`)
Not a supply-chain check, but it runs the pinned Batfish image, so it is recorded next to `image-scan`. Added
because the lead's laptop has too little memory to run Batfish beside other work, and phase close needs real
`nox -s integration` output.

- **Triggers:** manual (`workflow_dispatch`), weekly (Mondays 04:30 UTC), and pull requests that change
  `changetwin/batfish_client.py`, `changetwin/root_cause.py`, `changetwin/pipeline.py`, `tools/evidence.py`,
  `docker-compose.yml`, `tests/integration/**`, `uv.lock` (the pybatfish pin), `noxfile.py` or the workflow.
  Other pull requests are covered offline by `nox -s regression`.
- **One source of truth:** Batfish is started with `docker compose up --detach --wait batfish`, so the digest,
  entrypoint, user, read-only root, tmpfs and healthcheck are those of `docker-compose.yml`. The job first runs
  `compose-images.sh` (every image pinned by digest), then fails unless the running container's image is the
  compose digest and the pulled image's `RepoDigests` carries it.
- **No silent pass:** the job fails if the JUnit report shows no test, or any skip, failure or error.
- **Memory:** no JVM override. Compose sets no `mem_limit` and `-XX:MaxRAMPercentage=80`; the `ubuntu-24.04`
  runner has 16 GB.
- **Output:** the log and JUnit report are uploaded as `integration-results` (7 days). On failure the job prints
  `docker compose logs batfish`; it always runs `docker compose down --volumes`.
- **Security:** actions pinned to the same SHAs as `ci.yml`, `permissions: contents: read`, no secrets,
  `pull_request` (never `pull_request_target`), a `concurrency` group, `timeout-minutes: 45`, and no event text
  in `run:` steps.
