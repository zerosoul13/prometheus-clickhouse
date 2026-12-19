# Prometheus with ClickHouse as its metrics backend

This repository proves that Prometheus v3.17.0 can use ClickHouse 26.8.70.13 as its metrics backend. A Prometheus writer sends samples with `remote_write` through SquirrelDB into ClickHouse, and a Prometheus backend answers PromQL queries through `remote_read` from ClickHouse. The repository includes golden query tests against plain Prometheus, reproducible load tests, provisioned Grafana dashboards, and Kustomize manifests for Talos.

## Verification status

| Area | Result | Evidence |
| --- | --- | --- |
| Live write and read path | 52 of 52 checks passed. A probe written through the Prometheus remote-write receiver appeared in ClickHouse and came back as `42.0` through `remote_read`. | [verify-results.md](docs/evidence/verify-results.md) |
| PromQL correctness | 30 of 30 golden cases passed against plain Prometheus on 465 samples with maximum absolute difference 0. | [golden-results.md](docs/evidence/golden-results.md) |
| Grafana provisioning | Both datasources are healthy and all 25 provisioned dashboard panels (16 health, 9 ClickHouse SQL) returned data. | [verify-results.md](docs/evidence/verify-results.md) |
| Load tests | 5 of 5 scenarios passed their budgets with zero write, flush, WAL-drop, and query errors; cumulative `tsdb_data` compression was 7.88x at the end of that run. | [bench/results/latest.md](bench/results/latest.md) |
| ClickHouse schema and retention | Live capture shows 7-day UTC partitions, `DateTime64(3)` timestamps, and `row_ttl_days=30`. | [clickhouse-schema.md](docs/evidence/clickhouse-schema.md) |
| Static validation | 43 unit tests, shell syntax checks, `promtool` checks, Kustomize rendering, and `kubeconform` passed. | [validation.txt](docs/evidence/validation.txt) |
| Clean-checkout replay | A clean export of the repository tree passed validation, 30/30 golden queries, 52/52 live checks, and 5/5 benchmark scenarios. | [fresh-clone-replay.md](docs/evidence/fresh-clone-replay.md) |
| GitHub clone replay | A public clone of `https://github.com/zerosoul13/prometheus-clickhouse` passed validation, 30/30 golden queries, 52/52 live checks, and 5/5 benchmark scenarios. | [remote-clone-replay.md](docs/evidence/remote-clone-replay.md) |
| Docker Compose | Implemented with the same pinned images; not live-tested in this build environment because Docker was unavailable. | [docker-compose.yml](compose/docker-compose.yml) |
| Talos deployment | Implemented with Kustomize overlays and deploy/teardown scripts; statically validated, not live-tested in this build environment because Docker and `talosctl` were unavailable. | [talos-local overlay](infrastructure/overlays/talos-local/kustomization.yaml), [deploy.sh](scripts/deploy.sh) |

Every performance and correctness number in this README links to the committed artifact that produced it. See [docs/results.md](docs/results.md) for the full benchmark methodology and host details.

## Architecture at a glance

```text
generator + stack self-metrics
            |
            v
  Prometheus writer --remote_write--> SquirrelDB --> ClickHouse (prometheus database)
                                        ^               ^
  Prometheus backend --remote_read------+               |
            ^                                          |
  Grafana Prometheus datasource       Grafana ClickHouse datasource (SQL)
```

- **Write path:** `prometheus-writer` scrapes the generator every 2 seconds and stack self-metrics, then sends batches to SquirrelDB (`/api/v1/write`). SquirrelDB indexes labels and flushes to ClickHouse ([prometheus/writer.yml](prometheus/writer.yml)).
- **Read path:** `prometheus-backend` has no scrape jobs and uses `remote_read` against SquirrelDB (`/api/v1/read`) with `read_recent: true` ([prometheus/backend.yml](prometheus/backend.yml)).
- **Adapter:** SquirrelDB 26.11.26.075258 was chosen over `sinkingpoint/prometheus-clickhouse-bridge` and `prom2click` forks after a documented build and runtime spike ([0001-adapter.md](docs/decisions/0001-adapter.md), [adapter-evaluation.json](docs/decisions/evidence/adapter-evaluation.json)).
- **Storage:** SquirrelDB auto-creates `prometheus.tsdb_data`, `prometheus.tsdb_tags`, and `prometheus.tsdb_data_agg_15m`. `tsdb_data` is a MergeTree partitioned in 7-day UTC windows with ordering `(tenant, id, timestamp)` and a per-row TTL driven by `row_ttl_days=30` ([clickhouse-schema.sql](docs/evidence/clickhouse-schema.sql)).
- **Grafana:** provisioning files configure the Prometheus and ClickHouse datasources plus two dashboards: backend health and direct ClickHouse exploration ([datasources.yml](grafana/provisioning/datasources/datasources.yml), [backend-health.json](grafana/dashboards/backend-health.json), [clickhouse-exploration.json](grafana/dashboards/clickhouse-exploration.json)).

Full design details, schema notes, and supported/unsupported PromQL semantics are in [docs/architecture.md](docs/architecture.md).

## Quick start

`make up` uses Docker Compose when Docker is installed and its daemon is reachable; otherwise it uses pinned native binaries. The native path needs no Docker, and the first run downloads and verifies several gigabytes of binaries into the gitignored `.runtime/` directory. Override auto-detection with `STACK_MODE=native` or `STACK_MODE=compose`.

```bash
make bootstrap    # optional; make up bootstraps automatically when needed
make up
make status
make verify
make bench
make down
```

`make verify` runs the golden PromQL suite, the live write/read probe, Grafana datasource and panel checks, and ClickHouse schema capture. `make bench` runs all five load scenarios in about two minutes and writes `bench/results/latest.json` and `bench/results/latest.md`. Use `make bench-quick` for a half-duration baseline check.

Open Grafana at `http://127.0.0.1:13300`. Local ClickHouse and Grafana admin credentials are generated into `.work/env` with mode `0600` and are never committed. See [docs/runbook.md](docs/runbook.md) for all endpoints, credentials handling, Compose usage, and troubleshooting.

### Static validation

```bash
make validate
```

This runs the unit tests, shell syntax checks, Prometheus config validation, Kustomize rendering, and Kubernetes schema validation without starting the stack. Results are written to [docs/evidence/validation.txt](docs/evidence/validation.txt).

### Docker Compose

```bash
STACK_MODE=compose make up
make verify
make bench
make down
```

The Compose file uses the same digest-pinned images as the native and Kubernetes paths ([versions.json](versions.json)). Compose was not live-tested in this environment; see [docs/runbook.md](docs/runbook.md) for the workflow.

### Talos

```bash
make talos-up    # Docker + talosctl required
make deploy
make verify
make k8s-down
make talos-down
```

`make deploy` creates `talos-local` automatically when no `KUBECONFIG` is supplied and `talosctl` plus Docker are available, creates the Kubernetes Secret from `.work/env`, applies the selected overlay, waits for rollouts, and checks `kubectl diff`. To deploy to an existing cluster, export `KUBECONFIG` and run `OVERLAY=cluster make deploy` before `make verify`. The manifest path was statically validated here; the live Talos run remains to be verified on a host with Docker and `talosctl` ([docs/runbook.md](docs/runbook.md)).

## Benchmark headline

All figures below are from [bench/results/latest.md](bench/results/latest.md) (run `b206f14d1a`, 2026-12-19T22:24:40Z) on a shared AMD Ryzen 7 5700G host with 16 logical CPUs and 31,486,492,672 bytes RAM, using the pinned native stack rather than Talos or Compose.

| Scenario | Configured / target series | Window | Flush points/s | Query QPS | Query p95 | Errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `baseline` | 50 / 120 | 15.0s | 1,293.9 | 14.3 | 24.7 ms | 0 |
| `sustained_write` | 1,000 / 1,070 | 15.1s | 1,507.9 | 13.9 | 34.4 ms | 0 |
| `high_cardinality` | 3,000 / 3,070 | 15.1s | 2,572.3 | 12.2 | 60.9 ms | 0 |
| `concurrent_query_mix` | 1,000 / 1,070 | 20.1s | 1,748.6 | 77.5 | 113.0 ms | 0 |
| `short_soak` | 500 / 570 | 30.1s | 1,232.0 | 42.6 | 92.2 ms | 0 |

Write throughput includes the stack's own scrape targets as well as the synthetic generator. Full per-scenario write throughput, ClickHouse insert rate, p50/p95/p99 query latency, CPU, RSS, compression, budgets, and limitations are in [docs/results.md](docs/results.md).

## Repository layout

| Path | Contents |
| --- | --- |
| [compose/](compose/docker-compose.yml) | Docker Compose stack with pinned images |
| [clickhouse/](clickhouse/init.sql) | ClickHouse database init, server config, password-based user config, metrics endpoint |
| [prometheus/](prometheus/writer.yml) | Native Prometheus writer, backend, and reference configs |
| [grafana/](grafana/provisioning/datasources/datasources.yml) | Provisioned datasources and dashboards |
| [infrastructure/](infrastructure/base/kustomization.yaml) | Kustomize base and `talos-local` / `cluster` overlays |
| [bench/](bench/harness/bench.py) | Generator, load-test harness, and committed results |
| [scripts/](scripts/verify.py) | Bootstrap, stack lifecycle, golden tests, verification, schema capture, deploy and teardown |
| [tests/](tests/test_repo_integrity.py) | Unit tests, including digest pinning, config sync, dashboard structure, and secret hygiene |
| [docs/](docs/architecture.md) | Architecture, runbook, results, adapter decision record, and evidence |
| [.github/workflows/ci.yml](.github/workflows/ci.yml) | CI for static validation plus live native verification and a baseline benchmark |

## Limitations and honest boundaries

- **Talos and Compose are not live-tested here.** Docker and `talosctl` were absent from the build environment. Their manifests and scripts were validated statically with `kubectl kustomize`, `kubeconform`, `promtool`, and shell syntax checks ([validation.txt](docs/evidence/validation.txt)).
- **Retention expiry was not time-tested.** The 30-day TTL is verified in the live DDL and row metadata, but the longest benchmark is 30 seconds. ClickHouse applies TTL during merges, so expiry is eventual.
- **Single-node adapter.** SquirrelDB runs as one replica with no Redis configured. High availability, failover, and durable buffering across a restart were not tested.
- **Private network only in this configuration.** SquirrelDB has no authentication or TLS enabled, and there is no Ingress or TLS in the manifests. Keep the stack on a private network.
- **PromQL coverage is bounded by the golden suite.** Native histograms, exemplars, metric metadata, staleness markers, out-of-order writes, and PromQL functions outside the 30 tested cases were not verified.
- **Benchmark scope is short.** Scenarios run for 15 to 30 seconds on a shared host. They are reproducible proof of function and relative behavior, not a long-duration soak or capacity guarantee.
- **Ephemeral Kubernetes storage.** The base and cluster overlays use `emptyDir` so the local Talos cluster works without a storage class. Replace these with PersistentVolumeClaims before relying on them.

## Documentation

- [Architecture](docs/architecture.md): components, data flow, schema, PromQL semantics, Grafana provisioning, Kubernetes layout, security boundaries.
- [Runbook](docs/runbook.md): prerequisites, native/Compose/Talos procedures, sizing, access, troubleshooting, teardown.
- [Results](docs/results.md): benchmark method, numbers, correctness results, host spec, limits.
- [ADR 0001: adapter choice](docs/decisions/0001-adapter.md): SquirrelDB decision and rejected alternatives with spike evidence.
- [Evidence](docs/evidence/): committed verification, golden, schema, and validation artifacts.
