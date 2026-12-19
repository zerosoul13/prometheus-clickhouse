#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

MODE="${VERIFY_MODE:-auto}"
if [ "$MODE" = "auto" ]; then
  if [ -f "$ROOT/.work/deploy-target" ] && command -v kubectl >/dev/null 2>&1 && kubectl cluster-info >/dev/null 2>&1; then
    MODE="k8s"
  else
    MODE="local"
  fi
fi

PF_PIDS=()
cleanup() {
  for pid in "${PF_PIDS[@]:-}"; do
    if [ -n "$pid" ]; then
      kill "$pid" >/dev/null 2>&1 || true
      wait "$pid" >/dev/null 2>&1 || true
    fi
  done
}
trap cleanup EXIT

wait_http() {
  local name="$1" url="$2" attempts="${3:-120}"
  local index
  for index in $(seq 1 "$attempts"); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "[verify] ERROR: timed out waiting for $name at $url" >&2
  return 1
}

start_forward() {
  local service="$1"
  shift
  kubectl -n prometheus-clickhouse port-forward --address 127.0.0.1 "svc/$service" "$@" \
    >"$ROOT/.work/port-forward-$service.log" 2>&1 &
  PF_PIDS+=("$!")
}

if [ "$MODE" = "k8s" ]; then
  if [ "${SKIP_TALOS_UP:-0}" != "1" ]; then
    if command -v kubectl >/dev/null 2>&1 && kubectl -n prometheus-clickhouse get deployment grafana >/dev/null 2>&1; then
      :
    else
      echo "[verify] ERROR: no prometheus-clickhouse deployment found in the current cluster" >&2
      exit 1
    fi
  fi
  mkdir -p "$ROOT/.work"
  start_forward clickhouse 8123:8123 9000:9000 9363:9363
  start_forward squirreldb 9201:9201
  start_forward generator 18090:8080
  start_forward grafana 13300:3000
  start_forward prometheus 19090:9090
  start_forward prometheus-writer 19091:9090
  start_forward prometheus-reference 19092:9090
  wait_http clickhouse http://127.0.0.1:8123/ping 120
  wait_http squirreldb http://127.0.0.1:9201/ready 120
  wait_http generator http://127.0.0.1:18090/healthz 120
  wait_http grafana http://127.0.0.1:13300/api/health 180
  wait_http prometheus-backend http://127.0.0.1:19090/-/ready 180
  wait_http prometheus-writer http://127.0.0.1:19091/-/ready 120
  wait_http prometheus-reference http://127.0.0.1:19092/-/ready 120
elif [ "$MODE" = "local" ]; then
  python3 "$ROOT/scripts/stack.py" up
else
  echo "[verify] ERROR: VERIFY_MODE must be auto, local, or k8s" >&2
  exit 1
fi

python3 "$ROOT/scripts/golden.py" --out "$ROOT/docs/evidence/golden-results.json"
python3 "$ROOT/scripts/verify.py" --out "$ROOT/docs/evidence/verify-results.json"
python3 "$ROOT/scripts/evidence_schema.py" --out "$ROOT/docs/evidence/clickhouse-schema.json"
