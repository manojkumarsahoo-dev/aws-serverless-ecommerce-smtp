"""Order Processing Lambda (runs inside the VPC).

Two entry points:
  * SQS trigger  -> writes the order to RDS MySQL (via RDS Proxy, IAM auth)
  * API GET /api/orders (JWT) -> reads the signed-in user's orders
"""
import json
import os

import boto3
import pymysql

rds = boto3.client("rds")
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id VARCHAR(64) NOT NULL,
  total DECIMAL(10,2) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'PLACED',
  items JSON NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_user (user_id)
)
"""


def get_conn():
    global _conn
    if _conn is not None:
        try:
            _conn.ping(reconnect=False)
            return _conn
        except Exception:
            _conn = None

    host = os.environ["DB_HOST"]
    user = os.environ["DB_USER"]
    token = rds.generate_db_auth_token(
        DBHostname=host, Port=3306, DBUsername=user, Region=os.environ["AWS_REGION"]
    )
    _conn = pymysql.connect(
        host=host,
        user=user,
        password=token,
        database=os.environ["DB_NAME"],
        port=3306,
        ssl={"ca": "/etc/pki/tls/certs/ca-bundle.crt"},
        connect_timeout=5,
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )
    with _conn.cursor() as cur:
        cur.execute(SCHEMA)
    return _conn


def resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=str),
    }


def handle_sqs(event):
    conn = get_conn()
    for record in event["Records"]:
        detail = json.loads(record["body"])["detail"]  # EventBridge envelope
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO orders (user_id, total, items) VALUES (%s, %s, %s)",
                (detail["userId"], detail["total"], json.dumps(detail["items"])),
            )
    return {"processed": len(event["Records"])}


def handler(event, context):
    if "Records" in event and event["Records"][0].get("eventSource") == "aws:sqs":
        return handle_sqs(event)

    user_id = event["requestContext"]["authorizer"]["jwt"]["claims"]["sub"]
    with get_conn().cursor() as cur:
        cur.execute(
            "SELECT id, total, status, items, created_at FROM orders "
            "WHERE user_id=%s ORDER BY id DESC LIMIT 50",
            (user_id,),
        )
        rows = cur.fetchall()
    for r in rows:
        if isinstance(r["items"], str):
            r["items"] = json.loads(r["items"])
    return resp(200, {"user_id": user_id, "orders": rows})
