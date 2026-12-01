# Cloud continuous deployment (design)

Status: draft for approval (builder check done) · 2026-12-01

## Why

The ParentSense cloud (`cloud/infra/` Terraform, the Lambda archive, and the Guardian Portal) is deployed by hand from `cloud/infra/README.md`. A deploy currently takes these steps, in this order:

1. Sign in with SSO.
2. Build the Lambda archive and merge in the stubs.
3. Run `terraform plan` with a git-ignored `out/dev.tfvars`, then apply.
4. Build the Portal with three values taken from Terraform outputs.
5. Upload it to S3.
6. Look up the CloudFront distribution and invalidate it.

It's slow and error-prone even with Terraform, and only one person can do it. The goal is that **merging to `master` deploys the cloud**.

## Goals

- A merge to `master` that touches the cloud or the Portal deploys them to the `dev` stack without manual steps.
- Plans that only update Lambda code or configuration apply automatically.
- Any other change waits for one click from the user in GitHub. That includes every create, replace or delete, IAM, Cognito, IoT, S3, DynamoDB and EC2.
- After every successful apply, the Portal is built from that stack's outputs, uploaded and invalidated automatically.
- No long-lived AWS keys anywhere. GitHub signs in through OIDC to a role.

## Non-goals

- **The desk (Raspberry Pi) is out of scope; the user decided this.** The Pi backend and Console stay manual (`pi-access` runbook).
- No staging or prod stacks. There is one stage, `dev`. The design shouldn't block adding stages later.
- No AWS CodePipeline or CodeBuild.
- No change to how the Terraform stack itself is structured beyond what CD needs. That includes the Influx AMI fix in §3.5, because without it every plan is gated.

## Anti-goals (failure even if it "works")

- Secrets or personal data appear in **public** logs, artifacts or PR comments. The repo `Ackaraphon1928/FocusGuard-Study-Desk01` is public, so Actions logs and artifacts are readable by anyone. That covers:
  - the desk private key;
  - plan files, which contain sensitive values;
  - `alert_email`;
  - the Gemini credential config;
  - the AWS account ID.
- A merge deletes or replaces live resources without the user seeing the plan first.
- CI and a human apply race on the state. (The S3 lockfile already guards this; CI must also serialize its own runs.)
- The desk's private key is written to disk on a CI runner.

## Constraints and current state

- **Terraform:** ≥ 1.10. The user runs 1.15.x locally. AWS provider ~> 6.0. The S3 backend uses `use_lockfile = true`, and its bucket comes from `cloud/infra/bootstrap/`. Region `ap-southeast-1`.
- **Inputs:** `region`, `stage`, `alert_email`, `monthly_budget_usd`, `desks`, `lambda_zip`, `portal_origin`, `handin_gemini` and `vision_gemini`. After PR #37 merges, the `bedrock_*` inputs are gone.
- **Lambda archive:** `make -C cloud package` (Python 3.12, uv, ARM64 wheels) produces `cloud/dist/lambda.zip`. The deploy step then merges in a placeholder `parentsense_cloud/report` module from `cloud/infra/placeholder.zip` until WP11 ships the real one. After #37 only the report stub remains.
- **Desk key on disk:** `iot.tf` writes each desk's certificate and private key to `cloud/infra/out/<desk>/` with `local_sensitive_file`. On a CI runner this would recreate the files every run and put the key on a shared machine.
- **Missing Portal outputs:** the Portal bucket name and the CloudFront distribution ID aren't Terraform outputs yet. The README derives them by hand.
- **Influx EC2:** the user stops and starts this instance by hand to save credits. There is no `aws_ec2_instance_state` resource, so Terraform doesn't fight that. Keep it that way.
- **CI:** `.github/workflows/ci.yml` runs on push and pull_request, with backend, cloud, contracts, frontend and portal jobs.
- **Repo permissions:** the user has **write**, not admin, on the repo. Creating environments, environment variables and secrets needs a repo admin (the owner), or the owner granting the user admin.
- **AWS sign-in:** today it's SSO profile `parentsense`. Agents never call real AWS; that stays true. Only the GitHub workflow and the user do.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | One pipeline. Build, plan, and apply automatically when the plan is "safe" (Lambda-only updates); otherwise wait for an approval click. Then deploy the Portal. | Terraform stays the only thing that changes AWS, with no drift. Most merges need no click. Needs a small plan-classifier script. |
| B | Same pipeline, but every apply waits for a click. | Simplest and safest, but a click on every merge. |
| C | Deploy Lambda code and the Portal with the AWS CLI on merge; run Terraform only on request. | Fast, but Terraform and live code drift. A later apply reverts code unless Terraform stops managing it. Fragile. |

The user picked **A**. CodePipeline was dropped: it's extra AWS infrastructure to bootstrap and pay for, and CI already runs on GitHub Actions.

## Design

### 1. AWS identity (one-time, applied by the user)

Extend `cloud/infra/bootstrap/`, which the user applies by hand once:

- **The GitHub OIDC provider:** `token.actions.githubusercontent.com`, audience `sts.amazonaws.com`.
- **Role `ps-ci-plan`** (read-only, control plane only):
  - Trust: `sub` = `…:environment:dev-plan`; no PR trust (see "No AWS on PRs").
  - Permissions: a custom policy of `Describe*`/`Get*`/`List*` on the services the stack uses, enough for Terraform refresh. It must not be AWS `ReadOnlyAccess`.
  - An explicit **Deny** on data-plane reads:
    - `s3:GetObject` on the media and Portal buckets;
    - DynamoDB `GetItem`/`BatchGetItem`/`Query`/`Scan`;
    - `ssm:GetParameter*` with decryption;
    - `secretsmanager:GetSecretValue`.
  - Plus read on the state bucket, and put/delete on `*.tflock` for the lockfile.
  - My call, after the builder check: Terraform refresh doesn't need data-plane reads. A plan job runs code from the checked-out ref (`data "external"`), so its role must not be able to read student photos or table data.
- **Role `ps-ci-deploy`** (applies):
  - Trust: `sub` = `repo:Ackaraphon1928/FocusGuard-Study-Desk01:environment:dev-auto` and `…:environment:dev-approve`. The environments only allow deployments from the `master` branch.
  - Permissions: `AdministratorAccess`, capped by a permissions boundary that denies:
    - changes to the bootstrap resources (the OIDC provider, the two CI roles, the state bucket policy);
    - `organizations:*` and `account:*`.
  - Full admin is needed because the stack manages IAM roles, Cognito, IoT and EC2.
- **Bootstrap outputs:** the two role ARNs.

### 2. GitHub setup (one-time, by the repo owner)

Three environments:

- **`dev-plan`**: no reviewers. Holds the variables below.
- **`dev-auto`**: deployment branch `master` only, no reviewers.
- **`dev-approve`**: deployment branch `master` only. Required reviewer: the user. "Prevent self-review" stays off, so the user can approve their own merge.

Variables and secrets, on all three environments (or at repo level where GitHub allows):

| Name | Kind | Value |
|---|---|---|
| `AWS_PLAN_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN` | variable | from the bootstrap outputs |
| `TF_STATE_BUCKET` | variable | the bootstrap state bucket |
| `TF_VAR_portal_origin` | variable | the CloudFront URL |
| `TF_VAR_desks` | variable | e.g. `["desk001"]` |
| `TF_VAR_alert_email` | **secret** | personal email |
| `TF_VAR_handin_gemini`, `TF_VAR_vision_gemini` | **secret** | JSON objects; not secret material, but they reveal project IDs and pool names |
| `AWS_ACCOUNT_ID` | **secret** | used only to `::add-mask::` it in logs |

### 3. Stack changes needed for CI

1. **Desk key off disk.**
   - Remove the `local_sensitive_file` resources `desk_cert` and `desk_key`.
   - Add a sensitive output `desk_credentials` (map of desk → `{certificate_pem, private_key}`).
   - Add a small script, `cloud/infra/scripts/write-desk-credentials.sh <desk>`. The user runs it locally with SSO. It writes `out/<desk>/{certificate.pem.crt (0644), private.pem.key (0600), AmazonRootCA1.pem}`. It's the same layout as today, so the Pi runbook doesn't change.
   - `AmazonRootCA1.pem`: check how it's produced today and keep it.
   - The certificate itself stays in Terraform and isn't replaced. A removed `local_sensitive_file` is a delete in the plan, so this first change needs the approval click.
2. **New outputs** `portal_bucket` and `portal_distribution_id`. The Portal job uses them, and the README section can drop its derivation.
3. **Deploy archive script** `cloud/scripts/build-deploy-archive.sh`:
   - Runs `make -C cloud package`.
   - Adds only the stub modules that don't exist in `cloud/src/parentsense_cloud/`, taken from `cloud/infra/placeholder.zip`. That makes it correct before and after WP11 with no edits.
   - Writes `cloud/infra/out/lambda.zip`.
   - The README's manual steps call the same script.
5. **Influx AMI drift** (`influx.tf`). `ami` comes from the "latest AL2023" SSM parameter, so every new AMI makes the plan replace `aws_instance.influx`. That would gate every deploy, and an approved replace wipes Influx. The user accepts losing Influx data for now, but a gate on every merge would defeat the auto path. Add `lifecycle { ignore_changes = [ami, user_data] }`. To upgrade, the user replaces it deliberately with `terraform apply -replace`. (My call.)
4. **Archive must be reproducible**, or every run would show a "Lambda code changed" update.
   - Set fixed file mtimes before zipping, e.g. `SOURCE_DATE_EPOCH`, `touch -d @0`, `zip -X`, sorted file order.
   - Keep the pip install pinned (it already uses `--frozen`).
   - Acceptance: two builds of the same commit produce byte-identical zips.

### 4. Workflow `.github/workflows/deploy-cloud.yml`

**Triggers:**
- `workflow_run` of `CI` completed with `conclusion == success` on a push to `master`, but only when the commit touches `cloud/**`, `contracts/**`, `portal/**`, or the workflow file itself. `workflow_run` can't filter paths, so a first job checks with `git diff --name-only <before>..<sha>`.
- `workflow_dispatch` with an optional `ref`. It's used to redeploy or roll back by deploying an older commit; the plan classifier still applies.
  - The `ref` must be a commit reachable from `origin/master` (`git merge-base --is-ancestor`). Otherwise the run fails before any AWS step, so an unmerged branch never runs with the deploy role. (My call.)
  - A `workflow_run` deploy checks out that run's own `head_sha`, not master's tip.
  - GitHub keeps only one pending run per concurrency group. If a queued middle run is dropped, the next run's commit already contains it, so nothing is lost. (My call.)

**Concurrency:** `group: deploy-cloud-dev`, `cancel-in-progress: false`.

**Jobs:**

1. **`build`** (no AWS). Builds the deploy archive and uploads it as an artifact. The archive has no secrets.
2. **`plan`** (environment `dev-plan`, role `ps-ci-plan`).
   - It first **fails fast** if any required variable or secret is empty: `TF_VAR_portal_origin`, `TF_VAR_desks`, `TF_VAR_alert_email`, `TF_VAR_handin_gemini`. An empty value would otherwise plan as a quiet "auto" Lambda env change that strips config. `vision_gemini` is optional until the user configures it, so its absence is allowed. (My call.)
   - Runs `terraform init` with backend config from the variables.
   - Runs `terraform plan -out=tfplan -input=false -lock-timeout=5m`, with **stdout suppressed**. Only errors go to the log, filtered.
   - Then `terraform show -json tfplan | classify-plan`.
   - The **job summary** shows only: counts, plus each resource address with its actions.
   - **The plan file is never uploaded as an artifact.**
   - Outputs: `classification` = `none` | `auto` | `approve`, and a `fingerprint` (sha256 of the sorted address+action list).
3. **`apply`**
   - Runs only if the classification isn't `none`.
   - Environment: `dev-auto` when `auto`, `dev-approve` when `approve`. That one choice is the gate. Role `ps-ci-deploy`.
   - Runs `terraform plan -out` again and re-classifies. It **fails** ("plan changed since approval; re-run") in two cases:
     - the new classification is stricter than the environment it's running in;
     - for `approve` runs, the fingerprint differs from the one in the `plan` job, so the click always covers exactly the changes applied. (My call.)
   - Otherwise it applies the plan file.
   - Output, init and errors are filtered the same way as in `plan`.
4. **`portal`**
   - Runs after `apply`, or directly after `plan` when the classification is `none` but `portal/**` changed. Uses role `ps-ci-deploy` via environment `dev-auto`.
   - Reads the outputs with `terraform output -raw`, values masked.
   - Builds the Portal with the three `VITE_*` values.
   - Runs `aws s3 sync dist s3://$portal_bucket --delete`, then `cloudfront create-invalidation --paths '/*'`.

**No AWS on PRs (the user decided this).** PRs keep the existing offline checks only: `terraform fmt -check`, `validate`, `test`, and the classifier's unit tests. The real plan is seen after merge, and anything beyond Lambda-only updates waits for the approval click. That's because three accounts have write access, and a PR plan would run PR code with AWS credentials. `ps-ci-plan` therefore trusts only `environment:dev-plan`, which allows deployments from `master` only.

### 5. Plan classifier `cloud/infra/scripts/classify_plan.py`

It reads `terraform show -json` on stdin, uses the Python stdlib only, and is unit-tested in the `cloud` CI job.

- **`none`:** every `resource_changes[].change.actions` is `["no-op"]` or `["read"]`, and there are no output changes that matter.
- **`auto`:** every non-no-op change is `["update"]` on type `aws_lambda_function`. An `environment` change counts as auto only when it **adds or changes** keys; removing any key, for example losing `GEMINI_*`, is `approve`. (My call.) Changed attributes are limited to:
  - `filename`, `source_code_hash`, `environment`, `last_modified`, `qualified_arn`, `version`, `qualified_invoke_arn`;
  - computed attributes, which the builder lists.
- **`approve`:** anything else, including any `create`, `delete` or replace on any type, and any update to another type. An unknown or unparseable plan is **always `approve`**.

### 6. Logging rules (public repo)

- Never print raw `terraform plan` or `apply` output. Print only the classifier's address/action list.
- On failure, print Terraform's error lines with anything matching an ARN account segment, an email, or a PEM block redacted. `::add-mask::` the account ID as well.
- Set `TF_IN_AUTOMATION=1` and `TF_INPUT=0`. Never set `TF_LOG`.
- Artifacts: only the Lambda zip, which is code only, and the Portal `dist`, which is public anyway.

### 7. Docs

- `cloud/infra/README.md` gets a "Continuous deployment" section covering:
  - the bootstrap apply;
  - what the repo owner configures;
  - how to approve a gated deploy;
  - how to roll back (`workflow_dispatch` with an older `ref`);
  - how to get desk credentials (the new script).
- The manual steps stay documented as the fallback.
- The `dev.tfvars` example drops the values that move into GitHub, and keeps a note that local runs still need them.

## Rollout order

PR #37 (Gemini) merges before this work. The first CI deploy may combine three changes in one gated apply, which the user approves once:
- the `lambda_zip` path change;
- the desk-file deletes;
- the Influx lifecycle change, which is a no-op in AWS.

(My call.)

## Left to the builder

- The exact action versions:
  - `actions/checkout`;
  - `aws-actions/configure-aws-credentials` with `role-to-assume`;
  - `hashicorp/setup-terraform` pinned to 1.15.x, with `terraform_wrapper: false` so output isn't echoed.
- Whether plan needs `ssm:GetParameter` with decrypt for the Influx token, or only metadata.
- The exact computed-attribute allowlist in the classifier, derived from a real Lambda-only plan JSON produced with fixtures (no AWS).
- Job layout details: reusable steps vs. a composite action.
- Terraform tests (`tests/*.tftest.hcl`) for the new outputs and the removed local files.

## Human steps (cannot be done by an agent)

1. Apply the extended bootstrap with SSO.
2. The repo owner creates the three environments, variables and secrets, or grants the user admin. `dev-approve` must have its required reviewer before the first merge.
3. The repo owner protects `master` (PR with an approving review, code owners required, no direct or force pushes, admins included). `.github/CODEOWNERS` covers the workflows, `cloud/infra/`, `cloud/scripts/`, `cloud/Makefile` and `contracts/`. The approval click only protects what the deployed commit's own code enforces.
4. The first CI deploy contains the desk-file removal, so the user approves it in GitHub.
5. Run `write-desk-credentials.sh desk001` once to confirm the Pi files can be regenerated.
