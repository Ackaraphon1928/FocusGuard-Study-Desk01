#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
device_client_ruff_cache=$(mktemp -d)
trap 'rm -rf -- "$device_client_ruff_cache"' EXIT
RUFF_CACHE_DIR="$device_client_ruff_cache" uv run --project backend --locked openapi-python-client generate \
    --path cloud/openapi/device.json \
    --meta none \
    --output-path backend/parentsense/cloud/device_client \
    --overwrite --fail-on-warning
