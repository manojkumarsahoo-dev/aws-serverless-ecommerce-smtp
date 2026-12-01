# ShopNova — Serverless E-Commerce Architecture on AWS (`us-east-1`)

Terraform + GitHub Actions implementation of an **Optimized Serverless E-Commerce Architecture on AWS**, adapted for cost efficiency, zero hardcoded secrets, and event-driven resilience.

---

## Key Adaptations from Reference Blueprint

* **Region Lock (`us-east-1` only):** Enforced via Terraform variable validation so CloudFront, global WAFv2, and regional services stay aligned in a single stack.
* **Database & Connection Pooling:** Uses **Amazon RDS for MySQL** behind **RDS Proxy** with IAM authentication instead of Amazon Aurora Serverless.
* **Catalog Search:** Uses **Amazon DynamoDB** (`category-index` GSI + Lambda query filtering) instead of Amazon OpenSearch Service.
* **Decoupled Notifications:** Uses **EventBridge + SQS (with Dead-Letter Queue) + Notifier Lambda + external SMTP** with credentials stored in **SSM Parameter Store (`SecureString`)**.

---

## Architecture Flow

* **Edge & Delivery:** `Users` -> `AWS WAF` -> `Amazon CloudFront`
  * Default traffic (`/*`) -> Private `Amazon S3` bucket via Origin Access Control (OAC)
  * API traffic (`/api/*`) -> `Amazon API Gateway (HTTP API)` protected by a Cognito JWT authorizer on cart and order routes
* **Catalog & Cart:**
  * `GET /api/products` -> `Lambda: catalog` -> `DynamoDB (products + category-index)`
  * Cart routes -> `Lambda: cart` -> `DynamoDB (cart, 7-day TTL)` -> emits `CheckoutRequested` event to `Amazon EventBridge`
* **Orders & Email:**
  * `EventBridge` -> `SQS Queue (+ DLQ)` -> `Lambda: orders (in VPC)` -> `RDS Proxy (IAM Auth)` -> `RDS MySQL`
  * `EventBridge` -> `Lambda: notifier` -> fetches SMTP password from `SSM Parameter Store` at cold start -> sends confirmation email via external `SMTP` server
* **CI/CD & Observability:**
  * `GitHub Actions` runs `terraform apply`, seeds products, syncs `frontend/` to S3, and invalidates CloudFront
  * `CloudWatch Alarms + SNS` alert on Lambda errors, SQS DLQ depth, API 5xx responses, and RDS CPU

---

## Service Summary

| Layer | Service | Notes |
| :--- | :--- | :--- |
| Edge | AWS WAF + CloudFront | Managed rules + `1,000 req / 5 min / IP` rate limit; private S3 via OAC; single domain avoids CORS |
| API | API Gateway HTTP API | Throttling `50 rps` / `100 burst`; Cognito JWT authorizer protects cart and orders |
| Auth | Amazon Cognito | Email sign-up/login; passes user `sub` and email claims to Lambdas |
| Catalog | Lambda + DynamoDB | `category-index` GSI + filtered scan on `name_lower` for small catalogs |
| Cart | Lambda + DynamoDB | 7-day TTL; checkout emits `CheckoutRequested` to EventBridge |
| Orders | SQS + Lambda (VPC) + RDS Proxy + MySQL | Retries 3 times before DLQ; IAM auth token via `boto3`; no DB password in Lambda; no NAT Gateway required |
| Email | EventBridge + Lambda + SSM + SMTP | `smtplib` (STARTTLS/SSL); SMTP password stored as SSM `SecureString` |
| Monitoring | CloudWatch + SNS | Alarms (Lambda errors, DLQ, API 5xx, RDS CPU) emailed to you + dashboard |
| IaC / CI/CD | Terraform + GitHub Actions | Build Lambda package, `terraform init/validate/plan/apply`, seed DB, sync S3, invalidate CloudFront |

---

## Repository Layout

```text
terraform/        all infrastructure (VPC, RDS, Proxy, Lambda, API GW, CloudFront, WAF ...)
app/catalog       product catalog Lambda
app/cart          cart Lambda
app/orders        order Lambda (+ requirements.txt for pymysql)
app/notifier      SMTP order confirmation Lambda
frontend/         static ShopNova UI
data/products.json  seed data
scripts/          build.sh (packages Lambda), seed_products.py
.github/workflows deploy.yml, pr-plan.yml, destroy.yml
