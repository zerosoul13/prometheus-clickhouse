#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"
CLUSTER="${TALOS_CLUSTER:-talos-local}"

if ! command -v talosctl >/dev/null 2>&1; then
  echo "[talos-down] ERROR: talosctl is required" >&2
  exit 1
fi

if talosctl cluster show --name "$CLUSTER" >/dev/null 2>&1; then
  talosctl cluster destroy --name "$CLUSTER"
  rm -f "$ROOT/.work/deploy-target"
  echo "[talos-down] cluster '$CLUSTER' destroyed"
else
  echo "[talos-down] cluster '$CLUSTER' does not exist"
fi
