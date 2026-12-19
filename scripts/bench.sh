#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

if ! curl -fsS http://127.0.0.1:19090/-/ready >/dev/null 2>&1 || ! curl -fsS http://127.0.0.1:9201/ready >/dev/null 2>&1; then
  echo "[bench] local stack is not ready on 127.0.0.1:19090/9201; starting it"
  python3 "$ROOT/scripts/stack.py" up
fi

exec python3 "$ROOT/bench/harness/bench.py" --out "$ROOT/bench/results/latest.json" "$@"
