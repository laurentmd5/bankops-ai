#!/usr/bin/env bash
# Cost-control teardown helper for BankOps AI AWS lab (never run blindly in production).
set -euo pipefail

cd "$(dirname "$0")/../terraform/aws"
echo "Planning full destruction of BankOps AI AWS lab resources..."
terraform plan -destroy
echo "Review the plan above, then run: terraform destroy"
