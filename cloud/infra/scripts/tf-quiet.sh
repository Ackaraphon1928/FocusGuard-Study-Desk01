#!/usr/bin/env bash
# Run a Terraform command without ever printing its stdout, for a public CI log.
# usage: tf-quiet.sh <terraform subcommand> [args...]   (run from cloud/infra)
# stdout is discarded: plan and apply text lists resource attributes. If the
# command fails, its stderr is scrubbed by classify_plan.py (account IDs, emails,
# PEM blocks) and printed, and the exit code is kept. A successful run prints
# nothing, so stderr warnings are dropped too.
set -uo pipefail

if [ "$#" -lt 1 ]; then
  echo "usage: $0 <terraform subcommand> [args...]" >&2
  exit 2
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
errfile="$(mktemp)"
trap 'rm -f "$errfile"' EXIT

# An optional variable that is empty (an unset GitHub secret) means "not set".
# Terraform would reject an empty string as an object value.
for name in $(compgen -e); do
  case "$name" in
    TF_VAR_*) [ -n "${!name}" ] || unset "$name" ;;
  esac
done

subcommand="$1"
shift
status=0
terraform "$subcommand" -no-color "$@" >/dev/null 2>"$errfile" || status=$?

if [ "$status" -ne 0 ]; then
  redact_args=()
  if [ -n "${AWS_ACCOUNT_ID:-}" ]; then
    redact_args=(--account-id "$AWS_ACCOUNT_ID")
  fi
  python3 "$script_dir/classify_plan.py" redact "${redact_args[@]}" <"$errfile" >&2 ||
    echo "tf-quiet: could not scrub the Terraform error, so it is withheld" >&2
fi
exit "$status"
