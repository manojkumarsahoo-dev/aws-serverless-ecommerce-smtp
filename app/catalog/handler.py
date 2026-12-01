"""Product Catalog Lambda: DynamoDB lookups, category filter (GSI) and name search."""
import json
import os
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key

table = boto3.resource("dynamodb").Table(os.environ["PRODUCTS_TABLE"])


def _default(o):
    if isinstance(o, Decimal):
        return float(o)
    raise TypeError(f"Not serializable: {type(o)}")


def resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_default),
    }


def handler(event, context):
    params = event.get("queryStringParameters") or {}
    product_id = (event.get("pathParameters") or {}).get("id")

    if product_id:
        item = table.get_item(Key={"product_id": product_id}).get("Item")
        return resp(200, item) if item else resp(404, {"message": "Product not found"})

    category = params.get("category")
    q = (params.get("q") or "").strip().lower()

    if category:  # fast path: query the category GSI
        kwargs = {
            "IndexName": "category-index",
            "KeyConditionExpression": Key("category").eq(category),
        }
        if q:
            kwargs["FilterExpression"] = Attr("name_lower").contains(q)
        items = table.query(**kwargs).get("Items", [])
    else:  # small catalogue: scan with optional name filter
        kwargs = {}
        if q:
            kwargs["FilterExpression"] = Attr("name_lower").contains(q)
        items = table.scan(**kwargs).get("Items", [])

    return resp(200, {"count": len(items), "items": items})
