#!/bin/bash
set -e
cd "$(dirname "$0")"
python3 scripts/inventory-local.py up
python3 scripts/inventory-local.py verify
python3 scripts/inventory-local.py show
