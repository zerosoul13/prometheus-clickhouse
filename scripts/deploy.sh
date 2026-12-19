#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

OVERLAY="${OVERLAY:-talos-local}"
ROLLOUT_TIMEOUT="${ROLLOUT_TIMEOUT:-600s}"

log() { printf '[deploy] %s\n' "$*"; }

if ! command -v kubectl >/dev/null 2>&1; then
  log "kubectl missing; fetching pinned validation tools"
  python3 "$ROOT/scripts/bootstrap_native.py" --validate-only
fi

if ! command -v kubectl >/dev/null 2>&1; then
  echo "[deploy] ERROR: kubectl is required" >&2
  exit 1
fi

if [ -z "${KUBECONFIG:-}" ] && [ "${SKIP_TALOS_UP:-0}" != "1" ]; then
  if command -v talosctl >/dev/null 2>&1 && command -v docker >/dev/null 2>&1; then
    log "no external cluster supplied; ensuring talos-local exists"
    bash "$ROOT/scripts/talos-up.sh"
  else
    echo "[deploy] ERROR: no KUBECONFIG was supplied and talosctl/docker are not both available." >&2
    echo "[deploy] Install Talos prerequisites, or set KUBECONFIG to an existing cluster and run again." >&2
    exit 1
  fi
fi

kubectl cluster-info >/dev/null 2>&1 || { echo "[deploy] ERROR: kubectl cannot reach a cluster" >&2; exit 1; }

python3 - "$ROOT" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "scripts"))
from lib.common import ensure_local_env
ensure_local_env()
PY
set -a
# shellcheck disable=SC1091
. "$ROOT/.work/env"
set +a

if [ -z "${CLICKHOUSE_PASSWORD:-}" ] || [ -z "${GRAFANA_ADMIN_PASSWORD:-}" ]; then
  echo "[deploy] ERROR: CLICKHOUSE_PASSWORD and GRAFANA_ADMIN_PASSWORD must be set (or generated in .work/env)" >&2
  exit 1
fi

log "applying namespace and credentials"
kubectl apply -f "$ROOT/infrastructure/base/namespace.yaml" >/dev/null
kubectl -n prometheus-clickhouse create secret generic prometheus-clickhouse-secrets \
  --from-literal=clickhouse-user="${CLICKHOUSE_USER:-default}" \
  --from-literal=clickhouse-password="${CLICKHOUSE_PASSWORD}" \
  --from-literal=grafana-admin-user="${GRAFANA_ADMIN_USER:-admin}" \
  --from-literal=grafana-admin-password="${GRAFANA_ADMIN_PASSWORD}" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

log "applying overlay '$OVERLAY'"
kubectl apply -k "$ROOT/infrastructure/overlays/$OVERLAY"

log "waiting for workloads"
kubectl -n prometheus-clickhouse rollout status statefulset/clickhouse --timeout="$ROLLOUT_TIMEOUT"
for deployment in squirreldb generator prometheus prometheus-writer prometheus-reference grafana; do
  kubectl -n prometheus-clickhouse rollout status "deployment/$deployment" --timeout="$ROLLOUT_TIMEOUT"
done

log "checking for configuration drift"
kubectl diff -k "$ROOT/infrastructure/overlays/$OVERLAY" >/dev/null

mkdir -p "$ROOT/.work" "$ROOT/.work/evidence"
printf '%s\n' "$OVERLAY" > "$ROOT/.work/deploy-target"
{
  echo "Deployed overlay: $OVERLAY"
  echo "Timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  kubectl -n prometheus-clickhouse get pods -o wide
  echo
  kubectl -n prometheus-clickhouse get svc
} > "$ROOT/.work/evidence/k8s-deploy.txt"

kubectl -n prometheus-clickhouse get pods -o wide
log "deployment complete; run 'make verify' to test the live path"
