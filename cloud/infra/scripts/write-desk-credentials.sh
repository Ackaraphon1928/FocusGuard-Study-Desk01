#!/usr/bin/env bash
# Write one desk's IoT credentials to out/<desk>/ from the Terraform output.
# Run from cloud/infra on an initialized stack: scripts/write-desk-credentials.sh desk001
# Key material goes straight to files and is never echoed.
set -euo pipefail
umask 077

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
  echo "usage: $0 <desk>" >&2
  exit 2
fi
desk="$1"
dir="out/${desk}"

creds="$(terraform output -json desk_credentials)"
if ! jq -e --arg d "$desk" 'has($d)' <<<"$creds" >/dev/null; then
  echo "unknown desk: ${desk}" >&2
  exit 1
fi

mkdir -p "$dir"
jq -r --arg d "$desk" '.[$d].certificate_pem' <<<"$creds" >"${dir}/certificate.pem.crt"
jq -r --arg d "$desk" '.[$d].private_key' <<<"$creds" >"${dir}/private.pem.key"
chmod 0644 "${dir}/certificate.pem.crt"
chmod 0600 "${dir}/private.pem.key"
curl -fsSL https://www.amazontrust.com/repository/AmazonRootCA1.pem -o "${dir}/AmazonRootCA1.pem"
chmod 0644 "${dir}/AmazonRootCA1.pem"
echo "wrote ${dir}/{certificate.pem.crt,private.pem.key,AmazonRootCA1.pem}"
