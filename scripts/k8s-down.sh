#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"
OVERLAY="${OVERLAY:-talos-local}"

if ! command -v kubectl >/dev/null 2>&1; then
  echo "[k8s-down] kubectl missing; fetching pinned validation tools"
  python3 "$ROOT/scripts/bootstrap_native.py" --validate-only
fi

if ! command -v kubectl >/dev/null 2>&1; then
  echo "[k8s-down] ERROR: kubectl is required" >&2
  exit 1
fi
if ! kubectl cluster-info >/dev/null 2>&1; then
  echo "[k8s-down] ERROR: kubectl cannot reach a cluster" >&2
  exit 1
fi

kubectl delete -k "$ROOT/infrastructure/overlays/$OVERLAY" --ignore-not-found
rm -f "$ROOT/.work/deploy-target"
echo "[k8s-down] removed overlay '$OVERLAY' resources"
