#!/usr/bin/env bash
# Print every container image named in a compose file, one per line, and fail unless each one is pinned
# by digest (ADR 0010, docs/threat_model.md C22 and C40).
#
# Usage: bash .github/scripts/compose-images.sh [compose-file]   (default: docker-compose.yml)
#
# The CI image-scan job scans exactly the images this prints, so the scan reads the same file Docker
# Compose reads and the two cannot drift apart. A tag-only image (no @sha256:<64 hex>), or a file with
# no image at all, is an error: there would be nothing fixed to scan.
set -euo pipefail

compose_file="${1:-docker-compose.yml}"

if [[ ! -f "${compose_file}" ]]; then
  echo "compose-images: file not found: ${compose_file}" >&2
  exit 2
fi

# `image:` keys, ignoring comment lines; strip optional quotes and any trailing comment.
mapfile -t images < <(
  grep -E '^[[:space:]]*image:[[:space:]]*' "${compose_file}" \
    | sed -E 's/^[[:space:]]*image:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^["'\'']//; s/["'\'']$//'
)

if [[ "${#images[@]}" -eq 0 ]]; then
  echo "compose-images: no image found in ${compose_file}" >&2
  exit 1
fi

status=0
for image in "${images[@]}"; do
  if [[ ! "${image}" =~ ^[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$ ]]; then
    echo "compose-images: not pinned by digest: ${image}" >&2
    status=1
  fi
done
if [[ "${status}" -ne 0 ]]; then
  exit "${status}"
fi

printf '%s\n' "${images[@]}"
