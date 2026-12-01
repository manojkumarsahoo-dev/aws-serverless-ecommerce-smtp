# ShopNova – Optimized Serverless E-Commerce on AWS (us-east-1)

Terraform + GitHub Actions implementation of the "Optimized Serverless E-Commerce Architecture on AWS" diagram, adapted to:

- **Region:** `us-east-1` only (enforced by a Terraform validation rule)
- **Aurora Serverless → Amazon RDS for MySQL** (behind **RDS Proxy**)
- **OpenSearch → DynamoDB GSI + Lambda filtering** (no search cluster, no extra cost)

## Architecture

```mermaid
flowchart LR
  U[Users] --> WAF[AWS WAF] --> CF[CloudFront]
  CF -->|default| S3[(S3 frontend)]
  CF -->|/api/*| APIGW[API Gateway HTTP API]
  APIGW --> CAT[Lambda: catalog]
  APIGW --> CART[Lambda: cart]
  APIGW --> ORD[Lambda: orders in VPC]
  CAT --> DDBP[(DynamoDB products + category GSI)]
  CART --> DDBC[(DynamoDB cart)]
  CART -->|CheckoutRequested| EB[EventBridge bus]
  EB --> SQS[SQS queue + DLQ]
  EB --> NOTIF[Lambda: notifier] --> SMTP[SMTP server email]
  U -. login .-> COG[Cognito]
  SQS --> ORD
  ORD --> PROXY[RDS Proxy] --> RDS[(RDS MySQL)]
  GH[GitHub Actions] -->|terraform apply, S3 sync| CF
```

| Layer | Service | Notes |
|---|---|---|
| Edge | WAF + CloudFront | WAF managed rules + 1000 req/5min/IP limit; S3 via OAC |
| API | API Gateway HTTP API | Throttling 50 rps / burst 100 |
| Catalog | Lambda + DynamoDB | `category-index` GSI replaces OpenSearch |
| Cart | Lambda + DynamoDB | TTL 7 days; checkout emits an EventBridge event |
| Orders | Lambda (VPC) + SQS + RDS MySQL | IAM auth through RDS Proxy, no DB password in Lambda |
| Frontend | S3 | Private bucket, served only through CloudFront |
| Login | Amazon Cognito + auth Lambda | Email login; sign-up uses our own email OTP (5 min, newest code only, 5 tries); JWT authorizer protects cart and orders |
| Emails | SMTP (any provider) + notifier Lambda | Order confirmation sent to the signed-in user's email; SMTP password kept in SSM Parameter Store |
| Monitoring | CloudWatch + SNS | Alarms (Lambda errors, DLQ, API 5xx, RDS CPU) emailed to you + dashboard |

## Repo layout

```
terraform/        all infrastructure (VPC, RDS, Proxy, Lambda, API GW, CloudFront, WAF ...)
app/catalog       product catalog Lambda
app/cart          cart Lambda
app/orders        order Lambda (+ requirements.txt for pymysql)
frontend/         static ShopNova UI
data/products.json  seed data
scripts/          build.sh (packages Lambda), seed_products.py
.github/workflows deploy.yml, pr-plan.yml, destroy.yml
```

## Prerequisites

- An AWS account and an admin-capable user for the one-time setup
- A GitHub account and this repo pushed to GitHub
- (Optional, for local checks) AWS CLI v2, Terraform >= 1.10, Python 3.12

> **Cost warning:** Cognito, SES, SNS and CloudWatch add only cents at demo traffic. RDS Proxy costs roughly **$22/month** (2 vCPU minimum) and RDS `db.t4g.micro` about $12/month. Everything else is near zero at demo traffic. Run the **Destroy** workflow when you are done.

---

## Step-by-step setup

### Step 1 – Push the code to GitHub

```bash
cd serverless-ecommerce-aws
git init
git add .
git commit -m "Initial commit: serverless e-commerce on AWS"
git branch -M main
git remote add origin https://github.com/<your-username>/serverless-ecommerce-aws.git
git push -u origin main
```

The first push will start the **Deploy** workflow and fail until Steps 2–4 are done. That is expected; re-run it afterwards.

### Step 2 – Create the AWS access keys for GitHub Actions (Option A, simplest)

1. AWS Console → **IAM → Users → Create user** → name `github-actions-shopnova`.
2. **Attach policies directly** → `AdministratorAccess` (fine for a learning project; see "Tighten permissions" below).
3. Open the user → **Security credentials → Create access key** → use case **Command Line Interface (CLI)** → create.
4. Copy the **Access key ID** and **Secret access key** (shown only once).

### Step 3 – Create the Terraform state bucket (one time, us-east-1)

Pick a globally unique name, for example `shopnova-tfstate-<your-account-id>`.

```bash
aws configure                 # enter the keys from Step 2, region us-east-1
export TF_STATE_BUCKET=shopnova-tfstate-<your-account-id>

aws s3api create-bucket --bucket $TF_STATE_BUCKET --region us-east-1
aws s3api put-bucket-versioning --bucket $TF_STATE_BUCKET \
  --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket $TF_STATE_BUCKET \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```

(No `--create-bucket-configuration` for us-east-1. State locking uses the S3 native lock file, so no DynamoDB lock table is needed.)

### Step 4 – Add GitHub secrets

Repo → **Settings → Secrets and variables → Actions → New repository secret**. Add exactly these four:

| Secret name | Value |
|---|---|
| `AWS_ACCESS_KEY_ID` | access key ID from Step 2 |
| `AWS_SECRET_ACCESS_KEY` | secret access key from Step 2 |
| `TF_STATE_BUCKET` | the bucket name from Step 3 |
| `SMTP_PASSWORD` | SMTP password (Gmail: a 16-character **App Password**; SES: the generated SMTP password) |

Everything non-secret (alarm email, SMTP host, port, username, From address) lives in `terraform/terraform.tfvars`. Edit that file and commit it before deploying. Only the SMTP password is a secret.

### Step 5 – Run the deployment

1. Repo → **Actions → Deploy → Run workflow** (or push any commit to `main`).
2. The pipeline does, in order: build Lambda package → `terraform init` → `validate` → `plan` → `apply` → seed DynamoDB products → sync `frontend/` to S3 → invalidate CloudFront.
3. First run takes about **15–20 minutes** (CloudFront, RDS and RDS Proxy are the slow parts).
4. Open the run **Summary** to see the **Site URL** (`https://dxxxx.cloudfront.net`).

### Step 6 – One-time email setup (alarms)

After the first successful deploy, AWS sends an **SNS subscription confirmation** to `alarm_email` in `terraform/terraform.tfvars` – click **Confirm subscription**, otherwise you get no alarm mails.

Order emails go out through your SMTP server, so there is nothing to verify in AWS. Provider notes:

- **Gmail:** enable 2-step verification, create an **App Password**, use `smtp.gmail.com`, port `587`, your Gmail address as username and `SMTP_FROM_EMAIL`.
- **Amazon SES SMTP:** SES → **SMTP settings → Create SMTP credentials**; host `email-smtp.us-east-1.amazonaws.com`, port `587`. The From address must be a verified SES identity, and in the sandbox recipients must be verified too.
- **Others (Brevo, Mailgun, SendGrid ...):** use the host, port and credentials from their SMTP page.

### Step 7 – Verify

Open the Site URL, then:

1. **Create account** with an email (any real inbox you can read) → enter the code Cognito emails you → **Log in**.
2. Add products to the cart → **Checkout**.
3. Within a few seconds you receive the **order confirmation email**, and the order appears under **My orders** (stored in RDS MySQL).

API checks from a terminal (public endpoints need no login):

```bash
SITE=https://dxxxx.cloudfront.net
curl "$SITE/api/products"
curl "$SITE/api/products?category=electronics"
curl "$SITE/api/products?q=lamp"
curl "$SITE/api/cart"          # -> 401 Unauthorized without a token (expected)
```

### Step 8 – Destroy when finished

Actions → **Destroy** → Run workflow → type `destroy`. (CloudFront deletion takes several minutes.) Afterwards you can delete the state bucket and the IAM user manually.

---

## Option B – GitHub OIDC instead of long-lived keys (recommended for real projects)

1. IAM → **Identity providers → Add provider** → OpenID Connect, URL `https://token.actions.githubusercontent.com`, audience `sts.amazonaws.com`.
2. IAM → **Roles → Create role → Web identity** → pick that provider → audience `sts.amazonaws.com`. Use this trust policy (replace the placeholders):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::<ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"},
      "StringLike": {"token.actions.githubusercontent.com:sub": "repo:<github-user>/serverless-ecommerce-aws:ref:refs/heads/main"}
    }
  }]
}
```

3. Attach `AdministratorAccess` (or the tighter policy below) to the role and save the role ARN as secret `AWS_ROLE_ARN`.
4. In `deploy.yml`: uncomment the `permissions:` block, delete the two `aws-*-key` lines and add `role-to-assume: ${{ secrets.AWS_ROLE_ARN }}`. Delete `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` secrets afterwards. (`pr-plan.yml` and `destroy.yml` need the same change; the PR workflow also needs a trust-policy `sub` of `repo:<user>/<repo>:pull_request`.)

## Tighten permissions (optional)

`AdministratorAccess` is the quickest way to get started. Once it works, replace it with a policy covering: `ec2:*` (VPC), `rds:*`, `lambda:*`, `apigateway:*`, `dynamodb:*`, `s3:*`, `cloudfront:*`, `wafv2:*`, `events:*`, `sqs:*`, `secretsmanager:*`, `logs:*`, and `iam:*` scoped to roles prefixed `shopnova-*`.

## How the key design choices work

- **Search without OpenSearch:** products live in DynamoDB. Category browsing uses the `category-index` GSI; name search is a filtered scan on `name_lower`, which is fine for a small catalogue. For a large catalogue, add Meilisearch/Typesense on Fargate later.
- **RDS MySQL + RDS Proxy:** the Order Lambda is attached to two private subnets (us-east-1a/b). It connects to the proxy with an **IAM auth token** (generated locally by boto3), so no database password is stored in Lambda. The proxy itself reads the DB credentials from Secrets Manager. Table `orders` is created automatically on first connection.
- **No NAT gateway:** the VPC has no internet route. The order Lambda only needs RDS Proxy; SQS triggers are handled by the Lambda service outside the VPC. DynamoDB and S3 gateway endpoints are included (free).
- **Login:** the browser signs up/logs in directly against Cognito and sends the ID token as `Authorization: Bearer ...`. API Gateway validates it; Lambdas read the user id (`sub`) and email from the token claims.
- **Checkout flow:** `POST /api/cart/checkout` → Cart Lambda publishes `CheckoutRequested` to the EventBridge bus → rule → SQS → Order Lambda inserts into MySQL. Failures retry 3 times, then go to the DLQ. The same event also triggers the notifier Lambda, which emails the confirmation through your SMTP server (`smtplib`, STARTTLS/SSL). The SMTP password is stored as an SSM SecureString and read by the Lambda at cold start. The notifier Lambda is outside the VPC, so it reaches the internet directly (the VPC has no NAT, but only the orders Lambda lives there).
- **Single domain:** CloudFront serves the frontend from S3 and forwards `/api/*` to API Gateway, so the browser needs no CORS configuration.

- **Email OTP:** Cognito's own sign-up code lasts 24 hours and cannot be changed, so public self sign-up is turned off (`allow_admin_create_user_only`). `POST /api/auth/register` creates a *disabled* Cognito user and emails a 6-digit code (hash stored in DynamoDB `shopnova-dev-otp`). Requesting a new code overwrites the old one, so older codes stop working. Codes expire after 5 minutes, allow 5 wrong tries, and need 30 s between sends; the three auth routes are also capped at 2 req/s in API Gateway. Extra anti-abuse rules: `+` aliases are rejected, Gmail dots are ignored (one mailbox = one account), disposable-mail domains are blocked, each IP may register 5 accounts per hour, and `signup_allowed_domains` in `terraform.tfvars` can limit sign-up to chosen domains. Each code is also tied to the browser that requested it (a one-time token returned with the request), so the code does not work from a different browser or device. A correct code enables the user.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Error: No valid credential sources` in Actions | Check the secret names are exactly `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` |
| `Failed to get existing workspaces` / bucket error on init | `TF_STATE_BUCKET` secret is wrong or the bucket is not in us-east-1 |
| `source_dir ... build/orders does not exist` | `scripts/build.sh` did not run; run it before `terraform plan` locally |
| RDS Proxy creation fails for the instance class | Set `db_instance_class` to `db.t4g.small` in `terraform/variables.tf` |
| `/api/orders/...` returns 502 or times out | Check CloudWatch log group `/aws/lambda/shopnova-dev-orders`. Usual causes: proxy not yet `available`, or TLS CA path; the CA bundle path `/etc/pki/tls/certs/ca-bundle.crt` is for the Python 3.12 (Amazon Linux 2023) runtime |
| `Access denied` on DB connect | The `rds-db:connect` ARN uses the proxy ID and DB user `admin`; do not change `db_username` without re-applying |
| No confirmation email | Check log group `/aws/lambda/shopnova-dev-notifier`: `SMTPAuthenticationError` = wrong username/password (Gmail needs an App Password); `SMTPSenderRefused` = From address not allowed by provider; timeout = wrong host/port |
| `401 Unauthorized` in the UI | Token expired or missing; log out and log in again |
| Cognito `USER_PASSWORD_AUTH` not enabled | Re-run Deploy; the client enables it in `cognito.tf` |
| Orders never appear | Check the SQS queue and DLQ in the console; the Lambda logs show the insert error |
| WAF error about scope/region | Region must be `us-east-1` (already enforced) |
| `NoSuchCachePolicy` on CloudFront | Use the `data "aws_cloudfront_cache_policy"` lookups already in `cloudfront.tf` instead of hard-coded policy IDs |
| `Permission denied` on `build.sh` | Workflows call `bash scripts/build.sh`; run it the same way locally |
| Stale frontend after deploy | The workflow invalidates `/*`; hard-refresh the browser |

## Local commands (optional)

```bash
bash scripts/build.sh
cd terraform
terraform init -backend-config="bucket=$TF_STATE_BUCKET" \
               -backend-config="key=shopnova/dev/terraform.tfstate" \
               -backend-config="region=us-east-1"
terraform fmt -recursive
terraform validate
terraform plan
```

After the first successful run you may commit `terraform/.terraform.lock.hcl` to pin provider versions.
