# 🛒 ShopNova — Serverless E-Commerce Architecture on AWS

![AWS](https://img.shields.io/badge/AWS-us--east--1-FF9900?style=for-the-badge&logo=amazonaws&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-%3E%3D1.10-7B42BC?style=for-the-badge&logo=terraform&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub_Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white)

A production-minded, Infrastructure-as-Code (**Terraform + GitHub Actions**) implementation of an **Optimized Serverless E-Commerce Architecture on AWS**, engineered for **zero-secret database/SMTP posture**, **event-driven resilience**, and **cost efficiency**.

---

## 🎯 Architectural Adaptations from Reference Blueprint

Rather than blindly deploying expensive managed clusters, this implementation adapts the standard AWS reference diagram into a practical, cost-conscious production pattern:

* **Region Lock (`us-east-1` only):** Enforced via Terraform variable validation so CloudFront, global WAFv2, and regional services deploy cleanly in a single stack.
* **Amazon Aurora Serverless ➔ Amazon RDS for MySQL + RDS Proxy:** Uses IAM database authentication via RDS Proxy (zero hardcoded DB passwords in Lambda) while keeping relational ACID guarantees predictable.
* **Amazon OpenSearch Service ➔ DynamoDB GSI + Lambda Filtering:** Eliminates idle search cluster costs by indexing categories with a `category-index` GSI and lightweight Lambda query filtering.
* **Decoupled SMTP Notifications:** Uses EventBridge + SQS (with Dead-Letter Queue) and an external SMTP provider backed by **SSM Parameter Store (`SecureString`)**.

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    Users([👤 Users])
    GHA([⚙️ GitHub Actions<br/>terraform apply & S3 sync])

    Users -.->|Sign-up / JWT Login| Cognito[🔐 Amazon Cognito]
    Users --> WAF[🛡️ AWS WAF]
    WAF --> CF[🌐 Amazon CloudFront]
    GHA -.->|Deploy Frontend & IaC| CF

    CF -->|Default /*| S3[(🪣 S3 Frontend<br/>Private + OAC)]
    CF -->|/api/*| APIGW[🚪 API Gateway<br/>HTTP API + JWT Auth]

    APIGW --> CatLambda[λ Catalog]
    CatLambda --> DDBProd[(🗄️ DynamoDB<br/>products + category-index)]

    APIGW --> CartLambda[λ Cart]
    CartLambda --> DDBCart[(🗄️ DynamoDB<br/>cart · 7d TTL)]
    CartLambda -->|CheckoutRequested| EB[⚡ EventBridge Bus]

    EB --> SQS[📨 SQS Queue + DLQ]
    SQS --> OrdLambda[λ Orders<br/>Private VPC Subnets]
    OrdLambda -->|IAM Auth| Proxy[🔌 RDS Proxy]
    Proxy --> RDS[(🐬 RDS MySQL)]

    EB --> NotifLambda[λ Notifier]
    SSM[(🔑 SSM Parameter Store<br/>SMTP Credentials)] -.-> NotifLambda
    NotifLambda -->|STARTTLS / SSL| SMTP([✉️ External SMTP Server])

    subgraph Observability [📊 Monitoring & Incident Alerting]
        CW[CloudWatch Alarms<br/>Lambda · DLQ · 5xx · RDS CPU] --> SNS[Amazon SNS] --> Admin([🚨 Ops Email])
    end
