# ParentSense Cloud Infrastructure (`cloud/infra/`)

Terraform configuration for the ParentSense MVP AWS stack. Every resource is named `ps-<stage>-<name>` and tagged with `project = "parentsense"` and `stage = <stage>`.

## Cost & safety overview

- **Budget alarm:** Created in the same apply (`var.monthly_budget_usd`, default **$20/month**) with email notifications at **50% ($10)** and **100% ($20)**.
- **Idle cost.** Stop the InfluxDB `t4g.small` between demos to avoid EC2 compute charges. The EBS volume and Elastic IP still accrue charges while it is stopped. [AWS EC2 billing by instance state](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html#lifecycle-billing)
- **No expensive networking:** No NAT Gateway, no VPC Lambdas, no Timestream.
- **Secrets:** Device certificates and private keys are written to `cloud/infra/out/<thing>/` (git-ignored). Never commit `out/` or `*.tfstate*`.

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
- Variable `github_repo` (default `Ackaraphon1928/FocusGuard-Study-Desk01`): the repository the trust policies name. Wildcards are rejected.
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

To build the archive again, run this from the repository root. It writes `cloud/infra/out/lambda.zip`, adds the stub modules that have no real handler yet (currently `report`), and produces identical bytes for identical inputs.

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

### Deploy the Portal

The Guardian Portal (`portal/`) is a static app. Build it with the Terraform outputs as `VITE_*` values, copy it to the Portal S3 bucket, then invalidate CloudFront. Do this after WP05 is applied and the Portal API (WP06) is deployed, and after `TF_VAR_portal_origin` was applied once so the API allows the Portal's origin (see "Deploy WP06 to the existing dev stack").

The build bakes in three public settings. They are not secrets, but keep them out of git: `portal/.env.example` holds placeholders only, and `.env*` files are ignored.

| Build variable | Terraform output |
|---|---|
| `VITE_PORTAL_API_URL` | `portal_api_url` |
| `VITE_COGNITO_USER_POOL_ID` | `cognito_user_pool_id` |
| `VITE_COGNITO_CLIENT_ID` | `cognito_client_id` |

Terraform has no output for the Portal bucket or the CloudFront distribution. The bucket is `ps-<stage>-portal-<account_id>` (`portal_hosting.tf`), and the distribution is the one whose domain is the host of `portal_url`.

From the already initialized `cloud/infra/` directory, with the same AWS profile and region as the other steps:

```bash
export AWS_PROFILE=parentsense AWS_REGION=ap-southeast-1 AWS_DEFAULT_REGION=ap-southeast-1
aws sts get-caller-identity   # confirm the account before uploading anything
STAGE=dev
ROOT=$(git rev-parse --show-toplevel)

# 1. Build with the stack's outputs
export VITE_PORTAL_API_URL=$(terraform output -raw portal_api_url)
export VITE_COGNITO_USER_POOL_ID=$(terraform output -raw cognito_user_pool_id)
export VITE_COGNITO_CLIENT_ID=$(terraform output -raw cognito_client_id)
npm --prefix "$ROOT/portal" ci
npm --prefix "$ROOT/portal" run build

# 2. Upload (this removes files the new build no longer has)
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
PORTAL_BUCKET="ps-${STAGE}-portal-${ACCOUNT_ID}"
aws s3 sync "$ROOT/portal/dist" "s3://${PORTAL_BUCKET}" --delete

# 3. Invalidate CloudFront so the new index.html is served
PORTAL_HOST=$(terraform output -raw portal_url | sed 's#^https://##')
DIST_ID=$(aws cloudfront list-distributions \
  --query "DistributionList.Items[?DomainName=='${PORTAL_HOST}'].Id | [0]" --output text)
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
