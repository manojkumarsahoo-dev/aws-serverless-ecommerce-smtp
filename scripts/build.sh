#!/usr/bin/env bash
# Packages Lambda dependencies. Must run BEFORE terraform plan/apply.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf build
mkdir -p build/orders
pip install -r app/orders/requirements.txt -t build/orders --upgrade --quiet
cp app/orders/handler.py build/orders/
echo "Build OK -> build/orders"
