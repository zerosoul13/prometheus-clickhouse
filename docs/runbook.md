# Runbook

This runbook covers the native binary stack, Docker Compose, and the Talos/Kubernetes deployment path. For what was verified in the build environment, see [README.md](../README.md) and [results.md](results.md).

## Prerequisites

### Native stack (default when Docker is unavailable)

- Linux x86_64. The pinned native artifacts in [versions.json](../versions.json) are amd64 builds.
- Python 3.13 (tested with 3.13.5), `bash`, `curl`, `tar`, and GNU `make`.
- Outbound network access on first bootstrap to download the pinned binaries and Grafana ClickHouse plugin.
- Several gigabytes of free disk under `.runtime/` for downloads and extracted binaries. `.runtime/` and `.work/` are gitignored.

### Docker Compose

- Docker Engine with Compose v2 and network access to pull the pinned images.
- `make`, `bash`, `curl`, and Python 3.13 for the helper scripts.
- The Compose path is implemented but was not live-tested in the build environment because Docker was unavailable.

### Talos

- Docker with a reachable daemon.
- A recent `talosctl` that supports `talosctl cluster create` with the Docker provider.
- `kubectl` (optional on the host: `make talos-up`, `make deploy`, and `make k8s-down` fetch the pinned `kubectl` 1.31.1 into `.runtime/bin` if it is missing).
- Linux amd64 host; roughly 4 CPUs and 8 GiB RAM available to the local Talos cluster and workloads is a practical starting point. The manifests themselves use the requests and limits described under [Sizing](#sizing).
- The Talos path is implemented and statically validated, but was not live-tested in the build environment because Docker and `talosctl` were unavailable.

## Native workflow

Run from the repository root:

```bash
make bootstrap   # optional: download and verify pinned binaries and plugin
make up          # auto-selects native when Docker is unavailable
make status
make verify
make bench
make down
```

`make up` uses Docker Compose when Docker is installed and its daemon is reachable; otherwise it starts the native supervisor. To force a mode, set `STACK_MODE=native` or `STACK_MODE=compose`.

`make verify` starts the stack if needed, then runs:

1. The golden PromQL comparison against plain Prometheus.
2. The live remote-write/ClickHouse/remote-read probe.
3. Grafana datasource health and every dashboard panel query.
4. ClickHouse schema and TTL capture.

The evidence files are written to `docs/evidence/`:

- [golden-results.md](evidence/golden-results.md) and [golden-results.json](evidence/golden-results.json)
- [verify-results.md](evidence/verify-results.md) and [verify-results.json](evidence/verify-results.json)
- [clickhouse-schema.md](evidence/clickhouse-schema.md), [clickhouse-schema.json](evidence/clickhouse-schema.json), and [clickhouse-schema.sql](evidence/clickhouse-schema.sql)

`make bench` runs all five scenarios and writes `bench/results/latest.json` and `bench/results/latest.md`. `make bench-quick` runs one half-duration baseline scenario. `make evidence` captures the ClickHouse schema without rerunning the other checks.

### Local access and credentials

Local endpoints:

| Service | URL |
| --- | --- |
| Grafana | `http://127.0.0.1:13300` |
| Prometheus backend (PromQL) | `http://127.0.0.1:19090` |
| Prometheus writer (remote-write receiver) | `http://127.0.0.1:19091` |
| Prometheus reference | `http://127.0.0.1:19092` |
| ClickHouse HTTP | `http://127.0.0.1:8123` |
| ClickHouse metrics | `http://127.0.0.1:9363/metrics` |
| SquirrelDB | `http://127.0.0.1:9201` |
| Generator | `http://127.0.0.1:18090/metrics` |

The scripts generate ClickHouse and Grafana admin credentials into `.work/env` with mode `0600`; the file is gitignored. To set your own values before the first start, export `CLICKHOUSE_PASSWORD` and `GRAFANA_ADMIN_PASSWORD`, or edit `.work/env` while the stack is stopped. Never commit `.work/env` or paste its values into issues or logs. [.env.example](../.env.example) documents the variable names with placeholder values only.

In Grafana, open the `Prometheus ClickHouse` folder to find `Prometheus + ClickHouse Backend Health` (16 panels) and `ClickHouse Stored Metrics Exploration` (9 panels). The Prometheus datasource is the default; the ClickHouse datasource uses SQL against the `prometheus` database.

## Docker Compose workflow

```bash
STACK_MODE=compose make up
make verify
make bench
make down
make purge       # also removes Compose volumes
```

Compose uses [compose/docker-compose.yml](../compose/docker-compose.yml) with the same pinned image digests as the other deployment paths. The service hostnames (`clickhouse`, `squirreldb`, `grafana`, `prometheus`, `prometheus-writer`, `generator`) resolve inside the Compose network, so the Prometheus configs under [compose/prometheus](../compose/prometheus/writer.yml) use those names. The helper passes `.work/env` to Compose automatically.

Keep `STACK_MODE=compose` in the environment if you switch back and forth on a Docker host, and use the matching value for `make down`. To remove all local data, use `make purge` while the stack is stopped.

## Talos and Kubernetes workflow

### Create the Talos-local cluster and deploy

```bash
make talos-up
make deploy
make verify
```

`make talos-up` runs [scripts/talos-up.sh](../scripts/talos-up.sh), which creates a cluster named `talos-local` with `talosctl cluster create` (default Kubernetes 1.31.1, one control plane and one worker), updates kubeconfig, and waits for nodes to become `Ready`. Override with `TALOS_CLUSTER`, `KUBERNETES_VERSION`, `TALOS_WORKERS`, `TALOS_WAIT_TIMEOUT`, and `NODE_READY_TIMEOUT`.

`make deploy` runs [scripts/deploy.sh](../scripts/deploy.sh):

1. If `KUBECONFIG` is unset and `talosctl` plus Docker are available, it calls `scripts/talos-up.sh` automatically. If you already have a cluster, set `KUBECONFIG` and it deploys there instead.
2. It creates the `prometheus-clickhouse` namespace and the `prometheus-clickhouse-secrets` Secret from `.work/env` (generating `.work/env` first if needed).
3. It applies `infrastructure/overlays/${OVERLAY:-talos-local}` with `kubectl apply -k`.
4. It waits for the ClickHouse StatefulSet and each Deployment rollout to complete.
5. It runs `kubectl diff -k` and fails if configuration drift remains.
6. It writes `.work/deploy-target` and `.work/evidence/k8s-deploy.txt`.

`make verify` detects the deployment marker and the reachable cluster, then port-forwards ClickHouse, SquirrelDB, generator, Grafana, Prometheus backend, writer, and reference. It runs the same golden suite, live probe, Grafana checks, and schema capture as the native path.

To access Grafana on Kubernetes without an Ingress:

```bash
kubectl -n prometheus-clickhouse port-forward svc/grafana 13300:3000
```

Then open `http://127.0.0.1:13300` and use the Grafana admin credentials from `.work/env`.

### Existing or real Talos cluster

Point `KUBECONFIG` at the cluster and select the `cluster` overlay:

```bash
export KUBECONFIG=/path/to/kubeconfig
OVERLAY=cluster make deploy
make verify
```

When `KUBECONFIG` is set, `deploy.sh` does not create or manage the Talos cluster itself, but it does deploy to the existing cluster: it applies the namespace, Secret, and selected Kustomize overlay, then waits for the rollouts. The `cluster` overlay raises CPU and memory requests and limits while keeping the same configuration and pinned images ([infrastructure/overlays/cluster/kustomization.yaml](../infrastructure/overlays/cluster/kustomization.yaml)).

### Sizing

Base requests are intentionally small for a local cluster: ClickHouse starts at 100m CPU / 256Mi memory with a 2 CPU / 2Gi limit, and SquirrelDB at 25m / 64Mi with 500m / 256Mi limits ([infrastructure/base/clickhouse.yaml](../infrastructure/base/clickhouse.yaml), [infrastructure/base/squirreldb.yaml](../infrastructure/base/squirreldb.yaml)).

The `cluster` overlay raises ClickHouse to 500m / 1Gi requests and 4 CPU / 4Gi limits, Prometheus writer to 250m / 512Mi requests and 2 CPU / 2Gi limits, and gives the backend, reference, SquirrelDB, and Grafana their own larger limits. Plan cluster capacity for the sum of all pods plus room for ClickHouse merges and query spikes.

The base and cluster overlays use `emptyDir` volumes for ClickHouse, Grafana, and Prometheus data so the local Talos cluster works without a storage class. This is not durable storage. For a real cluster, replace those `emptyDir` volumes with PersistentVolumeClaims before relying on the deployment.

## Static validation

Static validation does not require a running stack:

```bash
make validate
```

[scripts/validate.sh](../scripts/validate.sh) fetches the pinned validation tools if missing, compiles Python, checks shell syntax, runs the unit tests, validates every Prometheus config with `promtool check config`, renders both Kustomize overlays, and runs `kubeconform -strict` against Kubernetes 1.31.1. Output is written to [docs/evidence/validation.txt](evidence/validation.txt).

## Troubleshooting

- **Stack health:** run `make status`. For native mode, check `.work/logs/supervisor.log` and per-service logs under `.work/logs/`. For Compose mode, run `make logs` or `make logs SERVICE=clickhouse`.
- **Port conflicts:** the native stack uses ports 8123, 9000, 9363, 9201, 18090, 18099, 19090, 19091, 19092, and 13300. Stop anything else bound to those ports or use Compose/Kubernetes port-forwards instead.
- **First `make verify` takes longer:** a fresh stack needs time for the first scrape and flush, and for rate/histogram metrics to accumulate two samples. The verifier waits up to 45 seconds for the probe to appear in ClickHouse and up to 75 seconds per dashboard panel for fresh metrics.
- **Missing validation tools:** `make validate` runs `python3 scripts/bootstrap_native.py --validate-only` automatically when `promtool`, `kubectl`, or `kubeconform` is missing. `make bootstrap` fetches the full native runtime.
- **Fresh credentials or a secret rotation:** stop the local stack, remove or edit `.work/env` (or re-run with new `CLICKHOUSE_PASSWORD` and `GRAFANA_ADMIN_PASSWORD` values), then start or redeploy. `make deploy` recreates the Kubernetes Secret from `.work/env` on every run.
- **`kubectl diff` fails during deploy:** inspect the diff with `kubectl diff -k infrastructure/overlays/${OVERLAY:-talos-local}`. A non-zero diff means the cluster does not match the committed overlay, for example because a Secret or external controller changed a field.
- **`talos-up` fails:** confirm `docker info` succeeds and `talosctl` is on `PATH`. If the cluster already exists, `talos-up.sh` reuses it and refreshes kubeconfig.
- **No data in a Grafana panel:** check `prometheus-writer` is scraping (`up{job=~".+"}` on the Prometheus backend) and `squirreldb_clickhouse_ready_nodes` is at least 1. Run `make evidence` and inspect `docs/evidence/clickhouse-schema.md` for table and row counts.

## Teardown

```bash
make down        # stop the native supervisor or Compose stack; keeps .work data
make purge       # stop and delete native data under .work, or Compose volumes
make k8s-down    # delete the deployed Kustomize overlay resources
make talos-down  # destroy the talos-local cluster
```

`make down` does not delete Kubernetes resources. If `.work/deploy-target` exists and `kubectl` is available and can reach a cluster, it prints a reminder to run `make k8s-down`. `make talos-down` removes the `talos-local` cluster and deletes `.work/deploy-target` when the cluster is destroyed.

## Fresh-clone check

On a clean checkout with network access and Python 3.13:

```bash
make validate
make bootstrap
make up
make verify
make bench
make down
```

The static validation, live verification, schema capture, and benchmark commands rewrite evidence files under `docs/evidence/` and `bench/results/` with fresh timestamps and probe identifiers. That is expected; commit updated evidence only when you intend to refresh the proof.
