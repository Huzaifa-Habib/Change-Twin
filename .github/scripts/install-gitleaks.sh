#!/usr/bin/env bash
# Install the pinned gitleaks release on a Linux x64 CI runner and put it on PATH.
#
# The archive is checked twice before it is unpacked:
#   1. against the SHA-256 pinned below (recorded when this version was chosen), and
#   2. against the checksums file published with the same release.
# A mismatch in either check stops the job. Bump GITLEAKS_VERSION and GITLEAKS_SHA256 together in a
# reviewed pull request, and keep the version equal to the one in CONTRIBUTING.md.
set -euo pipefail

GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"

archive="gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
checksums="gitleaks_${GITLEAKS_VERSION}_checksums.txt"
base_url="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}"

workdir="$(mktemp -d)"
bindir="${RUNNER_TEMP:-$(mktemp -d)}/gitleaks-bin"
mkdir -p "${bindir}"
cd "${workdir}"

curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 -O "${base_url}/${archive}"
curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 -O "${base_url}/${checksums}"

# Check 1: the pinned hash.
echo "${GITLEAKS_SHA256}  ${archive}" | sha256sum --check --strict -
# Check 2: the published checksums file (exactly one line must name the archive).
published_line="$(grep -E "^[0-9a-f]{64}  ${archive}$" "${checksums}")"
echo "${published_line}" | sha256sum --check --strict -

tar -xzf "${archive}" -C "${bindir}" gitleaks
chmod 0755 "${bindir}/gitleaks"
"${bindir}/gitleaks" version

if [[ -n "${GITHUB_PATH:-}" ]]; then
  echo "${bindir}" >> "${GITHUB_PATH}"
fi
