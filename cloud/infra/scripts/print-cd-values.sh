#!/usr/bin/env bash
# Print the non-secret values setup-github-cd.sh asks for, read from AWS and the shared state.
# Works from any directory. Needs AWS access to the account (AWS_PROFILE, default parentsense).
# Read-only: terraform init downloads no state into the repo and changes nothing in AWS.
set -euo pipefail

export AWS_PROFILE="${AWS_PROFILE:-parentsense}"
INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)"; then
  aws sso login --profile "$AWS_PROFILE"
  ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
fi

terraform -chdir="$INFRA_DIR" init -input=false -reconfigure \
  -backend-config="bucket=ps-tfstate-${ACCOUNT_ID}" \
  -backend-config="key=parentsense/dev.tfstate" \
  -backend-config="region=ap-southeast-1" >/dev/null

echo "AWS_PLAN_ROLE_ARN=arn:aws:iam::${ACCOUNT_ID}:role/ps-ci-plan"
echo "AWS_DEPLOY_ROLE_ARN=arn:aws:iam::${ACCOUNT_ID}:role/ps-ci-deploy"
echo "TF_STATE_BUCKET=ps-tfstate-${ACCOUNT_ID}"
echo "TF_VAR_portal_origin=$(terraform -chdir="$INFRA_DIR" output -raw portal_url)"
echo "AWS_ACCOUNT_ID=${ACCOUNT_ID}   # secret"
