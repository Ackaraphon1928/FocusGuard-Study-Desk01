# ParentSense Cloud Infrastructure (`cloud/infra/`)

Terraform configuration for the ParentSense MVP AWS stack. Every resource is named `ps-<stage>-<name>` and tagged with `project = "parentsense"` and `stage = <stage>`.

## Cost & safety overview

- **Budget alarm:** Created in the same apply (`var.monthly_budget_usd`, default **$20/month**) with email notifications at **50% ($10)** and **100% ($20)**.
- **Idle cost:** Everything is pay-per-request or serverless (DynamoDB on-demand, Lambda, HTTP API Gateway, IoT Core, Cognito, S3, CloudFront) **except** the InfluxDB EC2 instance (`t4g.small`, ~$0.017/hr) and its Elastic IP (~$0.005/hr). Stop the EC2 instance between demos to keep idle spend near zero.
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
- `-var="lambda_zip=../dist/lambda.zip"` (once WP06's package is built via `make -C cloud package`)
- `-var="portal_origin=https://<your-cloudfront-domain>"` (set after the first apply so CORS allows your Portal URL)

After applying:
1. Lock CORS on the Portal API and Media bucket to your new CloudFront URL:

```sh
PORTAL_URL=$(terraform output -raw portal_url)
terraform apply -var="alert_email=you@example.com" -var="portal_origin=${PORTAL_URL}"
```

2. Check your email (`alert_email`) and confirm any AWS Budgets notification if prompted.
3. Download the AWS IoT Root CA and copy each desk's certificate bundle onto the Pi (`/etc/parentsense/`):

```sh
curl -fsSL https://www.amazontrust.com/repository/AmazonRootCA1.pem -o out/desk001/AmazonRootCA1.pem
# Then copy cloud/infra/out/desk001/{AmazonRootCA1.pem,certificate.pem.crt,private.pem.key} to /etc/parentsense/ on the Pi
# and set AWS_REGION=ap-southeast-1 (plus the terraform outputs) in backend/.env.
```

4. Verify your first desk exists in IoT Core and view all outputs (without secrets):

```sh
aws iot describe-thing --thing-name desk001 --region ap-southeast-1
terraform output
```

Once WP06 is ready to deploy, build the arm64 Lambda archive (`make -C cloud package`) and re-apply with `-var="lambda_zip=../dist/lambda.zip"`.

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
