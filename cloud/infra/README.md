# ParentSense Cloud Infrastructure (`cloud/infra/`)

Terraform configuration for the ParentSense MVP AWS stack. Every resource is named `ps-<stage>-<name>` and tagged with `project = "parentsense"` and `stage = <stage>`.

## Cost & safety overview

- **Budget alarm:** Created in the same apply (`var.monthly_budget_usd`, default **$20/month**) with email notifications at **50% ($10)** and **100% ($20)**.
- **Idle cost.** Stop the InfluxDB `t4g.small` between demos to avoid EC2 compute charges. The EBS volume and Elastic IP still accrue charges while it is stopped. [AWS EC2 billing by instance state](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html#lifecycle-billing)
- **No expensive networking:** No NAT Gateway, no VPC Lambdas, no Timestream.
- **Secrets:** Device certificates and private keys live in Terraform state and the sensitive `desk_credentials` output. `scripts/write-desk-credentials.sh` writes them to `cloud/infra/out/<desk>/` (git-ignored) on request. Never commit `out/` or `*.tfstate*`.

## Prerequisites

- Terraform `>= 1.10` (uses S3 native state locking via `use_lockfile = true`, no DynamoDB lock table needed)
- AWS CLI v2 configured with short-lived credentials (e.g., `aws login` or `aws sso login`)
- Verify which AWS account you are signed into before running any `apply`:

```sh
aws sts get-caller-identity
```

## Offline checks (no AWS credentials needed)

Run from `cloud/infra/`:

```sh
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform test
```

## 1. One-time bootstrap (create the remote state bucket)

This creates one private, encrypted, versioned S3 bucket `ps-tfstate-<account_id>` to store Terraform's state file safely.

```sh
cd cloud/infra/bootstrap
terraform init
terraform plan
terraform apply
```

Note the `state_bucket` output (it will be `ps-tfstate-<your-account-id>`).

The same bootstrap stack also creates the CI identity that GitHub Actions uses (no long-lived AWS keys). It is **applied by hand, once**, by a human; CI never manages it, and the deploy role is denied any change to it.

- A GitHub OIDC provider (`token.actions.githubusercontent.com`, audience `sts.amazonaws.com`). An account can hold only one per issuer, so if `apply` reports it already exists, `terraform import aws_iam_openid_connect_provider.github arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com` first.
- `ps-ci-plan`: read-only role for `terraform plan`, assumable only from the `dev-plan` GitHub environment. It reads infrastructure metadata and Terraform state, but is explicitly denied object reads on the media and Portal buckets, DynamoDB item reads, the account's SSM parameters, and Secrets Manager values.
- `ps-ci-deploy`: `AdministratorAccess` capped by the permissions boundary `ps-ci-deploy-boundary`, assumable only from the `dev-auto` and `dev-approve` environments. The boundary denies changes to the two CI roles, the OIDC provider, the boundary itself and the state bucket policy, and denies `organizations:*` and `account:*`.
- Variable `github_repo` (default `Okumans@69581854/FocusGuard-Study-Desk01@1431665392`): the repository the trust policies name, exactly as GitHub writes it in the OIDC `sub` claim. This repo uses GitHub's immutable subject (`owner@owner_id/name@repo_id`), so a rename or transfer does not break the trust; `gh api repos/OWNER/REPO/actions/oidc/customization/sub` shows the prefix. Wildcards are rejected.
- Outputs `ci_plan_role_arn` and `ci_deploy_role_arn`: copy them into the GitHub variables `AWS_PLAN_ROLE_ARN` and `AWS_DEPLOY_ROLE_ARN`.

```sh
terraform output ci_plan_role_arn
terraform output ci_deploy_role_arn
```

Offline tests for the bootstrap stack (no AWS credentials): `cd cloud/infra/bootstrap && terraform init -backend=false && terraform test`.

## 2. Initialize the main stack

From `cloud/infra/`, connect Terraform to the state bucket you just created (set `STAGE=dev` for development or `prod` for production):

```sh
cd cloud/infra
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
STAGE=dev
REGION=ap-southeast-1

terraform init \
  -backend-config="bucket=ps-tfstate-${ACCOUNT_ID}" \
  -backend-config="key=parentsense/${STAGE}.tfstate" \
  -backend-config="region=${REGION}"
```

## 3. Plan and apply

Always run `terraform plan` first and read the resource summary before applying.

```sh
terraform plan -var="alert_email=you@example.com"
terraform apply -var="alert_email=you@example.com"
```

Optional overrides:
- `-var="stage=dev"` (`dev` or `prod`, default `dev`)
- `-var="region=ap-southeast-1"` (default `ap-southeast-1`)
- `-var="monthly_budget_usd=20"` (default `20`)
- `-var="desks=[\"desk001\"]"` (default `["desk001"]`)
- `-var="lambda_zip=out/lambda.zip"` (after preparing the WP06 deployment package below)
- `-var="portal_origin=https://<your-cloudfront-domain>"` (set after the first apply so CORS allows your Portal URL)

After applying:
1. Lock CORS on the Portal API and Media bucket to your new CloudFront URL:

```sh
PORTAL_URL=$(terraform output -raw portal_url)
terraform apply -var="alert_email=you@example.com" -var="portal_origin=${PORTAL_URL}"
```

2. Check your email (`alert_email`) and confirm any AWS Budgets notification if prompted.
3. Write each desk's certificate bundle and download the AWS IoT Root CA. The private keys live only in Terraform state and the sensitive `desk_credentials` output; this script writes them to `out/<desk>/` with `0600` permissions and never prints them:

```sh
scripts/write-desk-credentials.sh desk001
# Then copy cloud/infra/out/desk001/{AmazonRootCA1.pem,certificate.pem.crt,private.pem.key} to /etc/parentsense/ on the Pi
# and set AWS_REGION=ap-southeast-1 (plus the terraform outputs) in backend/.env.
```

4. Verify your first desk exists in IoT Core and view all outputs (without secrets):

```sh
aws iot describe-thing --thing-name desk001 --region ap-southeast-1
terraform output
```

### Deploy WP06 to the existing dev stack

Terraform uses the same archive for all seven functions. The source archive includes the WP06 Portal, Device, Ingest, and Pairing handlers, the WP09 Vision handler, and the WP10 Hand-in handler. The build adds the Report stub so that function still has a handler.

To build the archive again, run this from the repository root. It writes `cloud/infra/out/lambda.zip`, adds a stub for any Lambda module that has no real handler (none today), and produces identical bytes for identical inputs.

```sh
make -C cloud deploy-archive
unzip -tq cloud/infra/out/lambda.zip
```

From the already initialized `cloud/infra/` directory for dev, verify the account and plan the update. Use the same budget alert email used for the original stack.

```bash
export AWS_PROFILE=parentsense AWS_REGION=ap-southeast-1 AWS_DEFAULT_REGION=ap-southeast-1
aws sts get-caller-identity
read -r -p 'Existing budget alert email: ' TF_VAR_alert_email
TF_VAR_portal_origin=$(terraform output -raw portal_url)
export TF_VAR_alert_email TF_VAR_portal_origin
export TF_VAR_lambda_zip=out/lambda.zip
terraform plan
```

Expect in-place Lambda code updates and, if still pending, CORS updates for the CloudFront origin. Investigate unexpected changes, replacements, or deletes before applying. Run `terraform apply` in the same shell after reviewing the plan. Keep the deployment archive selected in future applies so the Lambda code stays deployed.

### Configure Gemini for hand-ins and activity checks

Use a Google Cloud project with the Vertex AI API enabled. Configure AWS Workload Identity Federation with a dedicated Google service account per checker. Restrict each provider to its Lambda execution role (`ps-<stage>-lambda-handin_check` or `ps-<stage>-lambda-vision_check`). Grant the Google identity access to invoke Gemini and generate its AWS credential configuration with `gcloud iam workload-identity-pools create-cred-config … --aws`. [Google Cloud federation guide](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-other-clouds)

Set `handin_gemini` and `vision_gemini` in your deployment variables. Each contains the Google Cloud `project_id` and the generated JSON as the string `aws_credentials_config`. The existing dev hand-in var file still works. Add the activity configuration only after verifying that the Google Cloud project's processing locations and retention settings meet the desk-image privacy rules. Leave request and response logging disabled. Calls with missing Gemini configuration yield an unclear result.

The report Lambda reuses `handin_gemini` unless you set `report_gemini`, but Google Cloud still admits only the roles named in the providers, so a human must add `ps-<stage>-lambda-report` to the workload identity provider's condition and the service-account binding, otherwise its Gemini calls are refused and reports fall back to the template.

### Verify the Portal API and health ingest

Use a fresh test email you control to check Cognito sign-in and the Portal API. The expected result is HTTP 200 with an empty `households` list. Run this in Bash with `jq` installed.

```bash
POOL_ID=$(terraform output -raw cognito_user_pool_id)
CLIENT_ID=$(terraform output -raw cognito_client_id)
PORTAL_API=$(terraform output -raw portal_api_url)
read -r -p 'Test email: ' SMOKE_EMAIL
aws cognito-idp admin-create-user \
  --user-pool-id "$POOL_ID" --username "$SMOKE_EMAIL" \
  --user-attributes "Name=email,Value=$SMOKE_EMAIL" --message-action SUPPRESS

read -r -s -p 'Test password: ' SMOKE_PASSWORD
printf '\n'
printf '%s' "$SMOKE_PASSWORD" |
  jq -Rs --arg pool "$POOL_ID" --arg user "$SMOKE_EMAIL" \
    '{UserPoolId: $pool, Username: $user, Password: ., Permanent: true}' |
  aws cognito-idp admin-set-user-password --cli-input-json file:///dev/stdin
ID_TOKEN=$(
  printf '%s' "$SMOKE_PASSWORD" |
    jq -Rs --arg client "$CLIENT_ID" --arg user "$SMOKE_EMAIL" \
      '{ClientId: $client, AuthFlow: "USER_PASSWORD_AUTH", AuthParameters: {USERNAME: $user, PASSWORD: .}}' |
    aws cognito-idp initiate-auth --cli-input-json file:///dev/stdin \
      --query AuthenticationResult.IdToken --output text
)
unset SMOKE_PASSWORD
curl -fsS -H "Authorization: Bearer $ID_TOKEN" "$PORTAL_API/v1/me"
```

For the ingest check, use a dev test desk already registered by the pairing Lambda. Ingest looks up its record in DynamoDB. To read device status through the Portal API, repeat the sign-in above with a guardian in that desk's paired household and store the result in `GUARDIAN_ID_TOKEN`. Pause the test desk's ordinary health reports if you need to distinguish the synthetic event.

```bash
TEST_DESK=desk001
HEALTH_TS=$(date -u +%Y-%m-%dT%H:%M:%SZ)
IOT_ENDPOINT=$(terraform output -raw iot_endpoint)
HEALTH_PAYLOAD=$(jq -n --arg id "$(uuidgen --random)" --arg desk "$TEST_DESK" --arg ts "$HEALTH_TS" '{
  event_id: $id, thing_id: $desk, ts: $ts, source: "simulator", clock_synced: true,
  online: true, versions: {}, pi_temperature_c: null, outbox_depth: 0,
  locked: false, chair_link: "offline"
}')
aws iot-data publish --endpoint-url "https://$IOT_ENDPOINT" \
  --topic "parentsense/v1/$TEST_DESK/health" --qos 1 \
  --cli-binary-format raw-in-base64-out --payload "$HEALTH_PAYLOAD"
# Allow a few seconds for ingest before checking status.
curl -fsS -H "Authorization: Bearer $GUARDIAN_ID_TOKEN" "$PORTAL_API/v1/devices/$TEST_DESK/status"
```

Check that `last_seen` matches the published UTC timestamp and `online` is true. The health check writes to DynamoDB and can run with InfluxDB stopped. Run `unset ID_TOKEN GUARDIAN_ID_TOKEN` after checking.

### Continuous deployment

Merging to `master` deploys the `dev` stack. The workflow is `.github/workflows/deploy-cloud.yml` ("Deploy cloud"). It uses OIDC roles, so no AWS keys are stored in GitHub. It does not touch the desk (Raspberry Pi) or the Console; those stay manual. The manual steps in this README remain the fallback.

#### What runs

It starts after the `Checks` workflow succeeds on a push to `master`, or when someone starts it by hand (see "Roll back or redeploy"). A push that changes nothing under `cloud/`, `contracts/` or `portal/`, and not the workflow file, is skipped.

| Job | Environment and role | What it does |
|---|---|---|
| `gate` | none | Decides which commit to deploy and whether to deploy at all. |
| `build` | none | Builds `cloud/infra/out/lambda.zip` with `make -C cloud deploy-archive`. |
| `plan` | `dev-plan`, role `ps-ci-plan` | Plans with a read-only role. The classifier prints a table of resource addresses and actions in the run summary. |
| `apply` | `dev-auto` or `dev-approve`, role `ps-ci-deploy` | Plans again with the deploy role, checks the plan did not change, and applies that plan. |
| `portal-config` | `dev-auto`, role `ps-ci-deploy` | Reads the three public Portal settings from the stack outputs. |
| `portal-build` | none, no AWS | Builds the Portal with those settings. |
| `portal-publish` | `dev-auto`, role `ps-ci-deploy` | Syncs the build to the Portal bucket and invalidates CloudFront. |

`plan` and `apply` share the concurrency group `deploy-cloud-dev`, so two state changes never overlap. `portal-publish` has its own group, `deploy-cloud-dev-portal`. If a plan has no changes, `apply` is skipped and the Portal is still published.

The log is public, so no step prints Terraform plan, apply or output text. Terraform runs through `scripts/tf-quiet.sh`, which discards stdout and prints only a redacted error if the command fails.

#### What applies by itself and what waits

`cloud/infra/scripts/classify_plan.py` reads the plan and gives one verdict.

| Verdict | When | What happens |
|---|---|---|
| `none` | The plan has no resource or output changes. | `apply` is skipped. |
| `auto` | Every resource change is an in-place update of a Lambda function that touches only code, version or environment, and removes no environment variable. A plan that changes only outputs is also `auto`: outputs touch no live resource, and applying them puts new outputs into state for the Portal jobs. | `apply` runs in `dev-auto` with no click. |
| `approve` | Anything else. | `apply` waits in `dev-approve` for a reviewer. |

`approve` covers every create, replace and delete. It also covers IAM, Cognito, IoT, S3, DynamoDB and EC2, `removed` (forget) blocks, imports and moves, Lambda settings such as memory or role, and removing a Lambda environment variable. An errored or unparseable plan is also `approve`.

If the plan contains something the classifier does not know, the summary table shows one row, `<plan has unsupported content>`, and the verdict is `approve`. Look at the plan top-level key that caused it. If it is safe, add the key to `KNOWN_PLAN_KEYS` in `scripts/classify_plan.py`. That list was written without a real plan to compare against, so the first real run may trip it.

To approve a run:

1. Open the run in the Actions tab and read the table in the `plan` job's summary.
2. When `apply` shows "Waiting", choose "Review deployments", tick `dev-approve` and choose "Approve and deploy".

An approval only applies the plan you read. After approval, `apply` plans again and compares the set of changes (addresses and actions) with the one you approved. If they differ, or the new plan is riskier, the job fails with "Plan changed since approval". Start a new run and read the new plan: Actions, "Deploy cloud", "Run workflow" (deploys the branch tip), or "Re-run all jobs" on the failed run (deploys the same commit again). Both rebuild the archive, plan again and check again. Do not use "Re-run failed jobs": it reruns only `apply`, which compares against the old `plan` job's outputs, so it fails the same way every time.

A deploy that is waiting for approval holds the `deploy-cloud-dev` group. Later deploys queue behind it (GitHub keeps only the newest pending one) and do not start until the waiting one is approved, rejected or times out. If the waiting plan is stale, choose "Reject" on it to release the group.

#### One-time setup

Order matters. Do these steps before the workflow reaches `master`, because GitHub creates a missing environment with no protection rules.

1. **Apply the bootstrap by hand.** Do this with SSO, as in step 1 above. Read the `ci_plan_role_arn`, `ci_deploy_role_arn` and `state_bucket` outputs.
2. **Create the environments.** The repo owner does this; the user has write access only. Settings, Environments:

   | Environment | Deployment branches | Required reviewers |
   |---|---|---|
   | `dev-plan` | `master` only | none |
   | `dev-auto` | `master` only | none |
   | `dev-approve` | `master` only | the user (required before the first merge); leave "Prevent self-review" off so they can approve their own merge |

   The master-only rule on all three is what stops a manual run of the workflow from another branch from reaching AWS. The roles also trust only these environment names.
3. **Add variables and secrets.** Set them on the environments, not at repo level, so other workflows cannot read them.

   | Name | Kind | Set on | Value |
   |---|---|---|---|
   | `AWS_PLAN_ROLE_ARN` | variable | `dev-plan` | bootstrap output `ci_plan_role_arn` |
   | `AWS_DEPLOY_ROLE_ARN` | variable | `dev-auto`, `dev-approve` | bootstrap output `ci_deploy_role_arn` |
   | `TF_STATE_BUCKET` | variable | all three | bootstrap output `state_bucket` |
   | `TF_VAR_portal_origin` | variable | all three | `terraform output -raw portal_url` |
   | `TF_VAR_desks` | variable | all three | for example `["desk001"]` |
   | `TF_VAR_alert_email` | secret | all three | the budget alert email |
   | `TF_VAR_handin_gemini` | secret | all three | JSON object with `project_id` and `aws_credentials_config` |
   | `TF_VAR_vision_gemini` | secret, optional | all three | same shape; leave unset to skip |
   | `AWS_ACCOUNT_ID` | secret | all three | the account ID; used only to mask it in logs |

   `plan` and `apply` stop with an error if `AWS_ACCOUNT_ID`, `TF_VAR_portal_origin`, `TF_VAR_desks`, `TF_VAR_alert_email` or `TF_VAR_handin_gemini` is empty. An empty value would otherwise plan as a change that strips configuration. An empty optional secret counts as unset.
4. **Protect `master` and set code owners.** Do this before the first merge, and set the `dev-approve` reviewer (step 2) first: the workflow cannot check that a reviewer exists. Settings, Branches, add a rule for `master` (or a ruleset) with:
   - require a pull request before merging, with at least 1 approving review;
   - require review from Code Owners (`.github/CODEOWNERS` makes `Ackaraphon1928` and `Okumans` the owners of `.github/workflows/`, `cloud/infra/`, `cloud/scripts/`, `cloud/Makefile` and `contracts/`);
   - require the `Checks` workflow to pass;
   - block force pushes and deletion, and apply the rules to administrators too ("Do not allow bypassing the above settings").

   Why: the approval click only protects what the deployed commit's own code enforces. The classifier, the Terraform code (which runs inside `terraform plan`), `cloud/Makefile` and the workflow all come from the commit being deployed. Whoever can push or merge to `master` without review can ship a change that makes the classifier print `auto`, or runs code under the deploy role in the `dev-auto` apply, with no click. Review of these paths is what closes that gap. The author of a pull request cannot approve it, so a change by one owner needs the other.
5. **Merge.** Prefer merge commits (squash is fine too). The path filter looks only at the pushed commit's first-parent diff, so a rebase-merge of several commits can skip a deploy. If a deploy is skipped, run it by hand with "Run workflow".

#### The first deploy needs approval

The first run has changes the classifier will not auto-apply:

- The `removed` blocks in `iot.tf` make Terraform forget `local_sensitive_file.desk_cert` and `desk_key`. The desk key files are no longer written by Terraform; the files already on your disk stay.
- `aws_instance.influx` now ignores `ami` and `user_data`, so new AMIs no longer replace it.
- The Lambda archive path may change, which updates the functions.

Read the table, then approve it. Afterwards, check that the Pi files can still be made from state. Run this from `cloud/infra` after `terraform init` (SSO sign-in; needs `jq` and `curl`):

```sh
scripts/write-desk-credentials.sh desk001
```

It writes `out/desk001/{certificate.pem.crt,private.pem.key,AmazonRootCA1.pem}` and never prints the key. To compare with the files on the Pi, move the old `out/desk001/` aside first.

#### Roll back or redeploy

Actions, "Deploy cloud", "Run workflow". Leave "Use workflow from" on `master`, and put an older commit of `master` in `ref`. Leave `ref` empty to redeploy the branch tip. A `ref` that is not on `master` fails before any AWS step. The same classifier applies: a rollback that changes more than Lambda code waits for approval, and it cannot undo deleted data.

#### Local runs

Local runs, and the manual steps in this README, still use your git-ignored `out/dev.tfvars` and an SSO profile. Remove `bedrock_vision_model_id` from it, because Bedrock is gone and Gemini is in use. The state lock stops a local apply and a CI apply from running at once; the CI plan waits up to five minutes for it.

#### Risks

- **The plan role can read Terraform state.** State contains the desk private keys. The `dev-plan` environment is master-only for this reason. It also runs Terraform code from the commit being deployed, so protect `master` (setup step 4).
- **The deploy role is admin behind a boundary.** The boundary protects the CI roles, the OIDC provider and the state bucket policy. The role could still create a new unbounded role. The controls are the master-only environments, the approval click and the protection of `master` (setup step 4), so keep the reviewer list short.
- **Redaction is best-effort.** Error output from failed runs has the account ID, email addresses and PEM blocks removed. Other text is not scrubbed.
- **The repo is public.** Actions logs are readable by anyone. Environment variables (not secrets) are not masked, so they are visible in logs if a step prints them. That is why the email and Gemini settings are secrets, and only the portal URL, desk names, role ARNs and state bucket name are variables. The account ID is masked from the first step of each AWS job.

### Deploy the Portal

The Guardian Portal (`portal/`) is a static app. Build it with the Terraform outputs as `VITE_*` values, copy it to the Portal S3 bucket, then invalidate CloudFront. Do this after WP05 is applied and the Portal API (WP06) is deployed, and after `TF_VAR_portal_origin` was applied once so the API allows the Portal's origin (see "Deploy WP06 to the existing dev stack").

The build bakes in three public settings. They are not secrets, but keep them out of git: `portal/.env.example` holds placeholders only, and `.env*` files are ignored.

| Build variable | Terraform output |
|---|---|
| `VITE_PORTAL_API_URL` | `portal_api_url` |
| `VITE_COGNITO_USER_POOL_ID` | `cognito_user_pool_id` |
| `VITE_COGNITO_CLIENT_ID` | `cognito_client_id` |

The upload needs two more outputs, `portal_bucket` and `portal_distribution_id`. The deploy workflow does the same steps for you (see "Continuous deployment"); use this section when you publish by hand.

From the already initialized `cloud/infra/` directory, with the same AWS profile and region as the other steps:

```bash
export AWS_PROFILE=parentsense AWS_REGION=ap-southeast-1 AWS_DEFAULT_REGION=ap-southeast-1
aws sts get-caller-identity   # confirm the account before uploading anything
ROOT=$(git rev-parse --show-toplevel)

# 1. Build with the stack's outputs
export VITE_PORTAL_API_URL=$(terraform output -raw portal_api_url)
export VITE_COGNITO_USER_POOL_ID=$(terraform output -raw cognito_user_pool_id)
export VITE_COGNITO_CLIENT_ID=$(terraform output -raw cognito_client_id)
npm --prefix "$ROOT/portal" ci
npm --prefix "$ROOT/portal" run build

# 2. Upload (this removes files the new build no longer has)
PORTAL_BUCKET=$(terraform output -raw portal_bucket)
aws s3 sync "$ROOT/portal/dist" "s3://${PORTAL_BUCKET}" --delete

# 3. Invalidate CloudFront so the new index.html is served
DIST_ID=$(terraform output -raw portal_distribution_id)
aws cloudfront create-invalidation --distribution-id "$DIST_ID" --paths '/*'
unset VITE_PORTAL_API_URL VITE_COGNITO_USER_POOL_ID VITE_COGNITO_CLIENT_ID
```

CloudFront answers unknown paths with `index.html` (403 and 404 are mapped to it), so deep links such as `/assignments/<id>/live` work after a reload.

Check the deploy by opening `terraform output -raw portal_url`, creating an account (Cognito emails a confirmation code), and setting up a household. The milestone M2 run is a human step that needs the Pi from WP07: pair the desk, create an assignment in the Portal, see it on the Console, start it, watch it live in the Portal, finish it and open the report. Write down what happened.

## 4. Stopping and starting the InfluxDB EC2 instance (save credits)

Between development sessions or demos, stop the InfluxDB instance (its Elastic IP keeps the URL stable when you start it again):

```sh
INSTANCE_ID=$(aws ec2 describe-instances \
  --filters "Name=tag:Name,Values=ps-dev-influx" "Name=instance-state-name,Values=running,stopped" \
  --query "Reservations[0].Instances[0].InstanceId" --output text)

# Stop when not in use
aws ec2 stop-instances --instance-ids "$INSTANCE_ID"

# Start again before testing or demoing
aws ec2 start-instances --instance-ids "$INSTANCE_ID"
```

## 5. Teardown (destroy everything)

To remove all stack resources when finished with the project:

```sh
cd cloud/infra
terraform destroy -var="alert_email=you@example.com"
```

Only remove `cloud/infra/bootstrap/` **after** the main stack has been destroyed (you will need to empty the versioned state bucket first).
