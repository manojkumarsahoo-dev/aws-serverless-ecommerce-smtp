# ShopNova — Serverless E-Commerce Architecture on AWS (`us-east-1`)

Terraform + GitHub Actions implementation of a serverless e-commerce platform on AWS, adapted for cost control, zero hardcoded secrets, and event-driven resilience.

---

## Key Adaptations

* **Region:** Enforced to `us-east-1` via Terraform validation.
* **Database & Connection Pooling:** Uses **Amazon RDS for MySQL** behind **RDS Proxy** with IAM authentication instead of Aurora Serverless.
* **Catalog Search:** Uses **Amazon DynamoDB** (`category-index` GSI + Lambda filtering) instead of Amazon OpenSearch Service.
* **Notifications:** Uses **EventBridge + SQS (with DLQ) + Notifier Lambda + external SMTP** with credentials stored in **SSM Parameter Store (`SecureString`)**.

---

## Architecture Flow

* **Edge & Delivery:** `Users` -> `AWS WAF` -> `Amazon CloudFront`
  * Default route (`/*`) -> Private `Amazon S3` bucket (via Origin Access Control)
  * API route (`/api/*`) -> `Amazon API Gateway (HTTP API)` with Cognito JWT authorizer on protected routes
* **Catalog & Cart:**
  * `GET /api/products` -> `Lambda: catalog` -> `DynamoDB (products + category-index)`
  * Cart routes -> `Lambda: cart` -> `DynamoDB (cart, 7-day TTL)` -> emits `CheckoutRequested` event to `Amazon EventBridge`
* **Orders & Email:**
  * `EventBridge` -> `SQS Queue (+ DLQ)` -> `Lambda: orders (in VPC)` -> `RDS Proxy (IAM Auth)` -> `RDS MySQL`
  * `EventBridge` -> `Lambda: notifier` -> reads SMTP secret from `SSM Parameter Store` -> sends receipt via external `SMTP` server
* **CI/CD & Observability:**
  * `GitHub Actions` runs `terraform apply`, seeds products, syncs `frontend/` to S3, and invalidates CloudFront
  * `CloudWatch Alarms + SNS` alert on Lambda errors, DLQ messages, API 5xx responses, and RDS CPU

---

## Service Summary

| Layer | Service | Notes |
| :--- | :--- | :--- |
| Edge | AWS WAF + CloudFront | Managed rules + rate limit (`1,000 req / 5 min / IP`); private S3 via OAC |
| API | API Gateway HTTP API | Throttling (`50 rps` / `100 burst`); Cognito JWT auth for cart and orders |
| Auth | Amazon Cognito | Email sign-up/login; passes user `sub` and email claims |
| Catalog | Lambda + DynamoDB | `category-index` GSI + query filtering |
| Cart | Lambda + DynamoDB | 7-day TTL; publishes `CheckoutRequested` to EventBridge |
| Orders | SQS + Lambda (VPC) + RDS Proxy + MySQL | Retries 3x before DLQ; IAM auth token via `boto3`; no NAT Gateway needed |
| Email | EventBridge + Lambda + SSM + SMTP | `smtplib` over TLS/SSL; SMTP password stored in SSM `SecureString` |
| Monitoring | CloudWatch + SNS | Alarms for Lambda errors, DLQ depth, API 5xx, and RDS CPU |
| IaC / CI/CD | Terraform + GitHub Actions | Automated `plan`/`apply`, DB seeding, S3 sync, and CDN invalidation |

---

## Repository Layout

```text
.github/workflows/   deploy.yml, pr-plan.yml, destroy.yml
app/catalog/         Product catalog Lambda
app/cart/            Shopping cart & EventBridge publisher Lambda
app/orders/          VPC order processor Lambda (+ requirements.txt for pymysql)
app/notifier/        SMTP order confirmation Lambda
data/products.json   Seed catalog items
frontend/            Static ShopNova web UI
scripts/             build.sh and seed_products.py
terraform/           Terraform modules and configuration
