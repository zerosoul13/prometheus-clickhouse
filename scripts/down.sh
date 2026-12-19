#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

python3 "$ROOT/scripts/stack.py" down --mode "${STACK_MODE:-auto}"

if [ -f "$ROOT/.work/deploy-target" ] && command -v kubectl >/dev/null 2>&1 && kubectl cluster-info >/dev/null 2>&1; then
  echo "[down] Kubernetes deployment marker exists; run 'make k8s-down' to remove cluster resources"
fi
