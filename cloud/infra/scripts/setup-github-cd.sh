#!/usr/bin/env bash
# Set up the GitHub side of "Deploy cloud" (README "Continuous deployment", setup steps 2-4):
# the three environments, their variables and secrets, and protection on master.
#
# Run it as a repo admin with `gh` signed in (gh auth login). Safe to re-run: every step
# overwrites with the same values.
#
#   cloud/infra/scripts/setup-github-cd.sh            # everything
#   cloud/infra/scripts/setup-github-cd.sh --no-protect   # skip the master branch rule
#
# Values come from environment variables of the same name; anything unset is asked for.
# Secrets are read without echo and passed to gh on stdin, never on the command line.
# TF_VAR_handin_gemini and TF_VAR_vision_gemini may be left empty: they are skipped, and a
# deploy stops at its first check until TF_VAR_handin_gemini is set.
set -euo pipefail

REPO="${REPO:-Ackaraphon1928/FocusGuard-Study-Desk01}"
REVIEWER="${REVIEWER:-Okumans}"     # required reviewer on dev-approve
ENVS=(dev-plan dev-auto dev-approve)
CHECKS=(backend cloud contracts frontend portal infra)   # job names of the "Checks" workflow

protect=1
[[ "${1:-}" == "--no-protect" ]] && protect=0

die() { echo "error: $*" >&2; exit 1; }

# ask NAME PROMPT [secret]: keep $NAME if set, otherwise read it from the terminal.
ask() {
  local name=$1 prompt=$2 secret=${3:-}
  if [[ -n "${!name:-}" ]]; then return; fi
  if [[ -n $secret ]]; then
    IFS= read -rsp "$prompt: " "${name?}"; echo >&2
  else
    IFS= read -rp "$prompt: " "${name?}"
  fi
}

[[ "$(gh api "repos/$REPO" --jq .permissions.admin)" == "true" ]] \
  || die "you need admin on $REPO (Settings is owner-only); ask the owner to run this"

echo "Values (the user gets the role ARNs and bucket from: terraform -chdir=cloud/infra/bootstrap output)"
ask AWS_PLAN_ROLE_ARN   "AWS_PLAN_ROLE_ARN (bootstrap output ci_plan_role_arn)"
ask AWS_DEPLOY_ROLE_ARN "AWS_DEPLOY_ROLE_ARN (bootstrap output ci_deploy_role_arn)"
ask TF_STATE_BUCKET     "TF_STATE_BUCKET (bootstrap output state_bucket)"
ask TF_VAR_portal_origin "TF_VAR_portal_origin (cloud/infra output portal_url)"
: "${TF_VAR_desks:=[\"desk001\"]}"
ask AWS_ACCOUNT_ID       "AWS_ACCOUNT_ID (secret)" secret
ask TF_VAR_alert_email   "TF_VAR_alert_email (secret)" secret
ask TF_VAR_handin_gemini "TF_VAR_handin_gemini JSON (secret, empty = skip for now)" secret
ask TF_VAR_vision_gemini "TF_VAR_vision_gemini JSON (secret, optional, empty = skip)" secret

for required in AWS_PLAN_ROLE_ARN AWS_DEPLOY_ROLE_ARN TF_STATE_BUCKET TF_VAR_portal_origin \
                AWS_ACCOUNT_ID TF_VAR_alert_email; do
  [[ -n "${!required}" ]] || die "$required is empty"
done

# 1. Environments: master only; dev-approve needs the reviewer (self-review allowed).
reviewer_id="$(gh api "users/$REVIEWER" --jq .id)"
branch_rule='"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}'
for env in "${ENVS[@]}"; do
  if [[ $env == dev-approve ]]; then
    body="{\"reviewers\":[{\"type\":\"User\",\"id\":$reviewer_id}],\"prevent_self_review\":false,$branch_rule}"
  else
    body="{$branch_rule}"
  fi
  gh api -X PUT "repos/$REPO/environments/$env" --input - <<<"$body" >/dev/null
  if ! gh api "repos/$REPO/environments/$env/deployment-branch-policies" \
       --jq '.branch_policies[] | select(.name == "master" and .type == "branch") | .id' | grep -q .; then
    gh api -X POST "repos/$REPO/environments/$env/deployment-branch-policies" \
      -f name=master -f type=branch >/dev/null
  fi
  if [[ $env == dev-approve ]]; then echo "environment $env: master only, reviewer $REVIEWER"
  else echo "environment $env: master only"; fi
done

# 2. Variables (not secret) and secrets, on the environments only.
setvar() { local name=$1; shift; for env in "$@"; do gh variable set "$name" --repo "$REPO" --env "$env" --body "${!name}"; done; }
setsecret() {
  local name=$1; shift
  if [[ -z "${!name}" ]]; then echo "secret $name: skipped (empty)"; return; fi
  for env in "$@"; do printf '%s' "${!name}" | gh secret set "$name" --repo "$REPO" --env "$env"; done
}
setvar AWS_PLAN_ROLE_ARN dev-plan
setvar AWS_DEPLOY_ROLE_ARN dev-auto dev-approve
for name in TF_STATE_BUCKET TF_VAR_portal_origin TF_VAR_desks; do setvar "$name" "${ENVS[@]}"; done
for name in AWS_ACCOUNT_ID TF_VAR_alert_email TF_VAR_handin_gemini TF_VAR_vision_gemini; do
  setsecret "$name" "${ENVS[@]}"
done

# 3. Protect master: reviewed PRs with code-owner review, Checks green, no force push or
#    deletion, admins included. Open PRs need master merged in once the "infra" job exists there.
if (( protect )); then
  checks=""
  for c in "${CHECKS[@]}"; do checks+="${checks:+,}{\"context\":\"$c\"}"; done
  gh api -X PUT "repos/$REPO/branches/master/protection" --input - >/dev/null <<EOF
{"required_status_checks":{"strict":false,"checks":[$checks]},
 "enforce_admins":true,
 "required_pull_request_reviews":{"required_approving_review_count":1,"require_code_owner_reviews":true},
 "restrictions":null,"allow_force_pushes":false,"allow_deletions":false}
EOF
  echo "master: protected (PR + 1 approval + code owners, checks: ${CHECKS[*]})"
fi

echo "Done. Check Settings > Environments once, then merge."
