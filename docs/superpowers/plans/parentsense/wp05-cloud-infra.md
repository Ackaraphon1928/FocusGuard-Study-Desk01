# WP05 Cloud Infrastructure (Terraform) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Agents write and test the Terraform offline; **only the human with the AWS account runs `terraform apply`**.

**Goal:** Every AWS resource the MVP needs exists from one `terraform apply`, costs little at rest, and can be torn down.

**Architecture:** `cloud/infra/` is one Terraform root module split by concern into files. A separate `cloud/infra/bootstrap/` creates the state bucket. Lambda functions are created with a placeholder zip; WP06 builds the real package (`cloud/dist/lambda.zip`) and Terraform picks it up via `var.lambda_zip`. Tests use `terraform test` with `mock_provider "aws"`, so they run without credentials.

**Tech Stack:** Terraform ≥ 1.10 (S3 native state locking, `mock_provider`), AWS provider `~> 6.0`, `tflint` optional.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §4 diagram, §9.1 (device policy), §9.2 (device APIs, IAM via the IoT credentials provider), §10 (components), §8.3 (images). Index: Frozen interfaces (Terraform outputs, DynamoDB tables).

**Owns:** `cloud/infra/**`, `cloud/infra/README.md`, `.gitignore` entries for `cloud/infra/out/`, `*.tfstate*`, `.terraform/`.

**Checks:** from `cloud/infra/`: `terraform fmt -check -recursive`, `terraform init -backend=false && terraform validate`, `terraform test`.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Every resource: `tags = local.tags` with `project = "parentsense"` and `stage = var.stage` (`dev` or `prod`, default `dev`), via the provider's `default_tags`.
- Name every resource `ps-${var.stage}-<name>`.
- No resource that bills hourly while idle except the InfluxDB EC2 instance (stoppable) and its Elastic IP. No NAT gateway, no VPC Lambdas, no Timestream.
- S3: block all public access, SSE-S3, lifecycle expiry **30 days** on prefixes `handins/` and `evidence/`.
- Secrets (InfluxDB token, device private keys) never in Git. Device certificates are written to `cloud/infra/out/<thing>/` (git-ignored).

## Review Focus

- A forgotten running stack drains the credits: the budget alarm exists in the same apply and emails at 50 % and 100 % of `var.monthly_budget_usd` (default `20`). Pinned in Task 1.

---

### Task 1: Bootstrap, providers and the budget

**Files:**
- Create: `cloud/infra/bootstrap/main.tf` (state bucket `ps-tfstate-<account_id>` with versioning and SSE), `cloud/infra/{versions.tf,providers.tf,variables.tf,locals.tf,budget.tf,outputs.tf}`, `cloud/infra/tests/budget.tftest.hcl`, `cloud/infra/README.md` (one-time bootstrap, `terraform init -backend-config=...`, apply, stop/start the InfluxDB instance, destroy)
- Backend: `backend "s3" { use_lockfile = true }`, key `parentsense/${stage}.tfstate`, configured with `-backend-config`.

**Interfaces:**
- Produces: variables `region` (default `us-east-1`), `stage` (`dev`), `alert_email` (required), `monthly_budget_usd` (20), `desks` (list of thing names, default `["desk001"]`), `lambda_zip` (default `"placeholder.zip"`), `portal_origin` (default `""`, filled after the first apply); `local.tags`.

- [ ] **Step 1: Write the failing test** `budget.tftest.hcl` (`mock_provider "aws" {}`, `command = plan`): assert one `aws_budgets_budget` with `limit_amount == "20"` and two notifications at thresholds `50` and `100` sent to `var.alert_email`.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement** the files.
- [ ] **Step 4: Run** `fmt`, `validate`, `test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(infra): bootstrap Terraform state and the budget alarm`

### Task 2: IoT Core: things, certificates, policy, credentials provider

**Files:**
- Create: `cloud/infra/iot.tf`, `cloud/infra/tests/iot.tftest.hcl`

**Interfaces:**
- Produces: per desk `aws_iot_thing`, `aws_iot_certificate` (active), `aws_iot_thing_principal_attachment`, a `local_sensitive_file` for the certificate and key under `out/<thing>/` plus `AmazonRootCA1.pem` (download step documented in the README); one `aws_iot_policy` using policy variables (`${iot:Connection.Thing.ThingName}`) that allows: connect as the thing name; publish to `parentsense/v1/${thing}/*` except `cmd` and `handin/result`; subscribe and receive on `parentsense/v1/${thing}/cmd` and `…/handin/result`; publish/subscribe on `$aws/things/${thing}/shadow/name/settings/*` and `…/assignments/*`. An IAM role `ps-<stage>-device` with an `aws_iot_role_alias` `ps-<stage>-device-alias` (credentials provider) allowed to call `execute-api:Invoke` only on `arn:…:<device_api_id>/*/*/v1/devices/${credentials-iot:ThingName}/*`. Outputs `iot_endpoint` (data `aws_iot_endpoint` `iot:Data-ATS`), `iot_credentials_endpoint` (`iot:CredentialProvider`), `iot_role_alias`.

- [ ] **Step 1: Write the failing test**: plan with `desks = ["desk001", "desk002"]` creates two things and two certificates; the policy document JSON contains `parentsense/v1/${iot:Connection.Thing.ThingName}/cmd` only under subscribe/receive, not publish.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(infra): add IoT things, the device policy and the credentials provider`

### Task 3: Data: DynamoDB tables and the media bucket

**Files:**
- Create: `cloud/infra/dynamodb.tf`, `cloud/infra/s3.tf`, `cloud/infra/tests/data.tftest.hcl`

**Interfaces:**
- Produces: the 14 tables from the index's DynamoDB table list, exact keys and GSIs, `billing_mode = "PAY_PER_REQUEST"`, TTL attribute `expires_at` on `pairing_codes`, `commands`, `ingest_dedupe`; output `table_names` (map from logical name to table name). Bucket `ps-<stage>-media-<account_id>` with public access block, SSE-S3, lifecycle rules expiring `handins/` and `evidence/` after 30 days, CORS allowing `GET` from `var.portal_origin` and `PUT` from any origin for presigned uploads; output `media_bucket`.

- [ ] **Step 1: Write the failing test**: 14 tables; `pairing_codes` TTL enabled on `expires_at`; `assignments` has GSI `by_id`; the bucket lifecycle has two rules with `expiration.days == 30`; public access block has all four flags true.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(infra): add DynamoDB tables and the media bucket`

### Task 4: InfluxDB on EC2

**Files:**
- Create: `cloud/infra/influx.tf`, `cloud/infra/templates/influx-user-data.sh.tftpl`, `cloud/infra/tests/influx.tftest.hcl`

**Interfaces:**
- Produces: one `t4g.small` instance (Amazon Linux 2023 arm64 AMI from SSM parameter), 20 GB gp3 root volume, an Elastic IP, a security group allowing TCP 443 from anywhere and nothing else (SSH via SSM Session Manager, instance role with `AmazonSSMManagedInstanceCore`). User data installs Docker and runs `influxdb:2` (bound to localhost, initial org `parentsense`, bucket `desk`, retention 30 days) and `caddy:2` serving `https://<eip-with-dashes>.sslip.io` as a reverse proxy to InfluxDB (automatic TLS, no domain needed). The admin token is generated at first boot and written to SSM Parameter Store SecureString `/ps/<stage>/influx/token`. Outputs `influx_url` (`https://<eip-with-dashes>.sslip.io`) and `influx_token_parameter`.
- README section: `aws ec2 stop-instances` / `start-instances` commands; the Elastic IP keeps the URL stable.

- [ ] **Step 1: Write the failing test**: the security group has exactly one ingress rule (443/tcp); instance type `t4g.small`; user data contains `influxdb:2` and `caddy:2`; no NAT gateway or VPC endpoint resources exist in the plan.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(infra): run InfluxDB v2 behind Caddy on a stoppable EC2 instance`

### Task 5: Identity, APIs, Lambdas and IoT rules

**Files:**
- Create: `cloud/infra/cognito.tf`, `cloud/infra/lambda.tf`, `cloud/infra/api.tf`, `cloud/infra/iot_rules.tf`, `cloud/infra/placeholder.zip` (tiny handler returning 501), `cloud/infra/tests/api.tftest.hcl`

**Interfaces:**
- Produces:
  - Cognito user pool (email sign-in, email verification, password policy default), app client without secret, SRP auth; outputs `cognito_user_pool_id`, `cognito_client_id`.
  - Five Lambdas, Python 3.12, arm64, from `var.lambda_zip`, handlers fixed: `parentsense_cloud.portal.handler.handler` (`portal_api`), `parentsense_cloud.device.handler.handler` (`device_api`), `parentsense_cloud.ingest.handler.handler` (`ingest`), `parentsense_cloud.pairing.handler.handler` (`pairing`), `parentsense_cloud.vision.handler.handler` (`vision_check`, timeout 30 s). Reserved for WP10/WP11, created here: `parentsense_cloud.handin.handler.handler` (`handin_check`, 60 s, 1024 MB), `parentsense_cloud.report.handler.handler` (`report`, 60 s). Common env: `STAGE`, `TABLE_<NAME>` for each table, `MEDIA_BUCKET`, `INFLUX_URL`, `INFLUX_TOKEN_PARAMETER`, `IOT_DATA_ENDPOINT`, `BEDROCK_REGION`, `BEDROCK_VISION_MODEL_ID` and `BEDROCK_TEXT_MODEL_ID` (variables, default empty). One IAM role per function, least privilege (tables it uses, `iot:UpdateThingShadow`/`GetThingShadow`/`Publish` where needed, `bedrock:InvokeModel` for vision, hand-in and report, `ssm:GetParameter` on the token).
  - HTTP API `ps-<stage>-portal` with a JWT authorizer (issuer = the user pool, audience = the app client) on `ANY /v1/{proxy+}` → `portal_api`, CORS for `var.portal_origin`; output `portal_api_url`.
  - HTTP API `ps-<stage>-device` with IAM authorization on `ANY /v1/devices/{proxy+}` → `device_api` and `POST /v1/devices/{thingId}/vision-check` → `vision_check`; output `device_api_url`.
  - IoT topic rules: `SELECT *, topic(3) AS thing_id, topic(4) AS topic_name FROM 'parentsense/v1/+/+'` → `ingest` (topics `chair`, `environment`, `posture`, `activity`, `assignment`, `session`, `health`; the `cmd` topics are excluded with a `WHERE topic(4) NOT IN ('cmd')` clause and `cmd/ack` arrives as `parentsense/v1/+/cmd/ack` handled by a second rule to `ingest`); `SELECT state.reported.pairing AS pairing, topic(3) AS thing_id FROM '$aws/things/+/shadow/name/settings/update/accepted' WHERE isUndefined(state.reported.pairing) = false` → `pairing`; S3 event `ObjectCreated` on `handins/` → `handin_check`.

- [ ] **Step 1: Write the failing test**: seven Lambdas with the handler names above and `architectures == ["arm64"]`; the portal route uses a `JWT` authorizer and the device routes `AWS_IAM`; the ingest rule SQL selects from `parentsense/v1/+/+`; no Lambda has a `vpc_config`.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(infra): add Cognito, the portal and device APIs, Lambdas and IoT rules`

### Task 6: Portal hosting and the first apply

**Files:**
- Create: `cloud/infra/portal_hosting.tf`, `cloud/infra/tests/hosting.tftest.hcl`
- Modify: `cloud/infra/README.md`

**Interfaces:**
- Produces: bucket `ps-<stage>-portal-<account_id>` (private, origin access control), CloudFront distribution with default root `index.html`, SPA fallback (403/404 → `/index.html`, 200), `PriceClass_100`; output `portal_url`.

- [ ] **Step 1: Write the failing test**: the distribution has a custom error response mapping 404 to `/index.html` with 200; the bucket isn't public.
- [ ] **Step 2: Run** `terraform test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** checks. Expected: PASS.
- [ ] **Step 5 (human with AWS credentials):** run the bootstrap, then `terraform apply -var alert_email=<your email>`; set `portal_origin` to the `portal_url` output and apply again; copy `out/desk001/` to the Pi's `/etc/parentsense/`; confirm the budget email subscription. Record `terraform output` (without secrets) in the PR. Expected: apply succeeds; `aws iot describe-thing --thing-name desk001` works.
- [ ] **Step 6: Commit** `feat(infra): host the Portal on S3 and CloudFront`
