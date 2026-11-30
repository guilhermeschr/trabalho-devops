#!/bin/bash
set -e
cd "$(dirname "$0")"
python3 scripts/k8s-local.py up
python3 scripts/k8s-local.py verify
python3 scripts/k8s-local.py show
