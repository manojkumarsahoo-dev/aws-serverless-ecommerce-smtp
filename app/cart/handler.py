"""Shopping Cart Lambda (JWT-protected): cart CRUD + checkout event to EventBridge."""
import json
import os
import time
from decimal import Decimal

import boto3

table = boto3.resource("dynamodb").Table(os.environ["CART_TABLE"])
events = boto3.client("events")
BUS = os.environ["EVENT_BUS_NAME"]
CART_TTL_SECONDS = 7 * 24 * 3600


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
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    user_id, email = claims["sub"], claims.get("email")
    method, path = event["requestContext"]["http"]["method"], event["rawPath"]

    if method == "GET":
        item = table.get_item(Key={"user_id": user_id}).get("Item")
        return resp(200, {"items": (item or {}).get("items", [])})

    if method == "PUT":
        body = json.loads(event.get("body") or "{}", parse_float=Decimal)
        items = body.get("items", [])
        table.put_item(
            Item={"user_id": user_id, "items": items, "ttl": int(time.time()) + CART_TTL_SECONDS}
        )
        return resp(200, {"items": items})

    if method == "POST" and path.endswith("/checkout"):
        item = table.get_item(Key={"user_id": user_id}).get("Item")
        items = (item or {}).get("items", [])
        if not items:
            return resp(400, {"message": "Cart is empty"})
        total = sum(Decimal(str(i["price"])) * int(i["qty"]) for i in items)
        events.put_events(
            Entries=[
                {
                    "EventBusName": BUS,
                    "Source": "shop.cart",
                    "DetailType": "CheckoutRequested",
                    "Detail": json.dumps(
                        {"userId": user_id, "email": email, "items": items, "total": total},
                        default=_default,
                    ),
                }
            ]
        )
        table.delete_item(Key={"user_id": user_id})
        return resp(202, {"message": "Order accepted - confirmation email on its way", "total": total})

    return resp(405, {"message": "Method not allowed"})
