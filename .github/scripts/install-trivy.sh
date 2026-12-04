#!/usr/bin/env bash
# Install the pinned Trivy release on a Linux x64 CI runner and put it on PATH (ADR 0010).
#
# Trivy is installed from its release archive, not through aquasecurity/trivy-action, so the exact binary
# is pinned by hash in this file. The archive is checked twice before it is unpacked:
#   1. against the SHA-256 pinned below (recorded on 1 Dec 2026 when this version was chosen), and
#   2. against the checksums file published with the same release.
# A mismatch in either check stops the job. Bump TRIVY_VERSION and TRIVY_SHA256 together in a reviewed
# pull request, and use a release that is at least two weeks old.
set -euo pipefail

TRIVY_VERSION="0.76.2"
TRIVY_SHA256="bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf"

archive="trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
checksums="trivy_${TRIVY_VERSION}_checksums.txt"
base_url="https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}"

workdir="$(mktemp -d)"
bindir="${RUNNER_TEMP:-$(mktemp -d)}/trivy-bin"
mkdir -p "${bindir}"
cd "${workdir}"

curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 -O "${base_url}/${archive}"
curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 -O "${base_url}/${checksums}"

# Check 1: the pinned hash.
echo "${TRIVY_SHA256}  ${archive}" | sha256sum --check --strict -
# Check 2: the published checksums file (exactly one line must name the archive).
published_line="$(grep -E "^[0-9a-f]{64}  ${archive}$" "${checksums}")"
echo "${published_line}" | sha256sum --check --strict -

tar -xzf "${archive}" -C "${bindir}" trivy
chmod 0755 "${bindir}/trivy"
"${bindir}/trivy" --version

if [[ -n "${GITHUB_PATH:-}" ]]; then
  echo "${bindir}" >> "${GITHUB_PATH}"
fi
