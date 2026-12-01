"""Seed the DynamoDB products table from data/products.json.
Usage: PRODUCTS_TABLE=<table> AWS_REGION=us-east-1 python scripts/seed_products.py
"""
import json
import os
from decimal import Decimal
from pathlib import Path

import boto3

table = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "us-east-1")).Table(
    os.environ["PRODUCTS_TABLE"]
)
products = json.loads(
    (Path(__file__).parent.parent / "data" / "products.json").read_text(), parse_float=Decimal
)
with table.batch_writer() as batch:
    for p in products:
        p["name_lower"] = p["name"].lower()
        batch.put_item(Item=p)
print(f"Seeded {len(products)} products")
