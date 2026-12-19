#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

CLUSTER="${TALOS_CLUSTER:-talos-local}"
KUBERNETES_VERSION="${KUBERNETES_VERSION:-1.31.1}"
WORKERS="${TALOS_WORKERS:-1}"

log() { printf '[talos-up] %s\n' "$*"; }

if ! command -v kubectl >/dev/null 2>&1; then
  log "kubectl missing; fetching pinned validation tools"
  python3 "$ROOT/scripts/bootstrap_native.py" --validate-only
fi

for tool in docker talosctl kubectl; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "[talos-up] ERROR: $tool is required to create a Talos cluster" >&2
    exit 1
  fi
done
docker info >/dev/null 2>&1 || { echo "[talos-up] ERROR: Docker daemon is not reachable" >&2; exit 1; }

if talosctl cluster show --name "$CLUSTER" >/dev/null 2>&1; then
  log "cluster '$CLUSTER' already exists"
else
  log "creating Talos cluster '$CLUSTER' (Kubernetes $KUBERNETES_VERSION, $WORKERS worker(s))"
  talosctl cluster create \
    --name "$CLUSTER" \
    --kubernetes-version "$KUBERNETES_VERSION" \
    --workers "$WORKERS" \
    --controlplanes 1 \
    --wait \
    --wait-timeout "${TALOS_WAIT_TIMEOUT:-10m}"
fi

log "updating kubeconfig"
talosctl --context "$CLUSTER" kubeconfig --force

log "waiting for nodes to become ready"
kubectl wait --for=condition=Ready nodes --all --timeout="${NODE_READY_TIMEOUT:-300s}"
kubectl get nodes -o wide
log "Talos cluster '$CLUSTER' is ready"
