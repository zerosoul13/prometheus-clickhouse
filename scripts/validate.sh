#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$ROOT/.runtime/bin:$ROOT/.runtime/prometheus:$PATH"

for tool in promtool kubectl kubeconform; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "[validate] $tool missing; fetching pinned validation tools"
    python3 "$ROOT/scripts/bootstrap_native.py" --validate-only
    break
  fi
done

mkdir -p "$ROOT/docs/evidence"
LOG="$ROOT/docs/evidence/validation.txt"
exec > >(tee "$LOG") 2>&1

TMPDIR="$(mktemp -d)"
cleanup() { rm -rf "$TMPDIR"; }
trap cleanup EXIT

echo "# Static validation evidence"
echo "Generated: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo
echo "## Tool versions"
echo "- Python: $(python3 --version)"
echo "- promtool: $(promtool --version 2>&1 | head -n 1)"
echo "- kubectl: $(kubectl version --client 2>/dev/null | head -n 1 || kubectl version --client 2>&1 | head -n 1)"
echo "- kubeconform: $(kubeconform -v 2>&1 | head -n 1)"
echo

echo "## Python compilation"
python3 -m compileall -q scripts bench tests
echo "OK: scripts, bench, and tests compile"
echo

echo "## Shell syntax"
for script in scripts/*.sh; do
  bash -n "$script"
done
echo "OK: $(find scripts -maxdepth 1 -name '*.sh' | wc -l | tr -d ' ') shell scripts pass bash -n"
echo

echo "## Unit tests"
python3 -m unittest discover -s tests -v
echo

echo "## Prometheus config validation"
for config in \
  prometheus/backend.yml \
  prometheus/writer.yml \
  prometheus/reference.yml \
  compose/prometheus/backend.yml \
  compose/prometheus/writer.yml \
  infrastructure/base/config/prometheus-backend.yml \
  infrastructure/base/config/prometheus-writer.yml \
  infrastructure/base/config/prometheus-reference.yml; do
  promtool check config "$config"
done
echo

echo "## Kustomize rendering and Kubernetes schema validation"
kubectl kustomize infrastructure/overlays/talos-local > "$TMPDIR/talos-local.yaml"
kubectl kustomize infrastructure/overlays/cluster > "$TMPDIR/cluster.yaml"
echo "Rendered talos-local overlay: $(grep -c '^kind:' "$TMPDIR/talos-local.yaml") resources"
echo "Rendered cluster overlay: $(grep -c '^kind:' "$TMPDIR/cluster.yaml") resources"
kubeconform -strict -summary -kubernetes-version 1.31.1 "$TMPDIR/talos-local.yaml"
kubeconform -strict -summary -kubernetes-version 1.31.1 "$TMPDIR/cluster.yaml"
echo
echo "**VALIDATION PASSED**"
