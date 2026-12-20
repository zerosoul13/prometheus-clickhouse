# Architecture

This project puts ClickHouse behind Prometheus using the Prometheus remote write and remote read protocols. SquirrelDB is the adapter between the two systems, and Grafana reads from both Prometheus (PromQL) and ClickHouse (SQL).

## Components and ports

All components use the versions and digest-pinned images recorded in [versions.json](../versions.json). Local native and Compose endpoints use the same ports; the native ports are defined in [scripts/lib/common.py](../scripts/lib/common.py), and [compose/docker-compose.yml](../compose/docker-compose.yml) maps the same values explicitly.

| Component | Version | Local address | Role |
| --- | --- | --- | --- |
| ClickHouse | 26.8.70.13 | `http://127.0.0.1:8123`, native `9000`, metrics `9363` | Stores samples, metric/tag index, and aggregate tables in the `prometheus` database. |
| SquirrelDB | 26.11.26.075258 | `http://127.0.0.1:9201` | Receives Prometheus `remote_write`, flushes to ClickHouse, and serves `remote_read` and the Prometheus API. |
| Prometheus writer | v3.17.0 | `http://127.0.0.1:19091` | Scrapes the generator and stack self-metrics and forwards samples with `remote_write`. |
| Prometheus backend | v3.17.0 | `http://127.0.0.1:19090` | Answers PromQL queries by reading from SquirrelDB with `remote_read`; it has no scrape jobs. |
| Prometheus reference | v3.17.0 | `http://127.0.0.1:19092` | Plain Prometheus with a local TSDB, used as the control in the golden PromQL comparison. |
| Generator | Python 3.13 | `http://127.0.0.1:18090` | Exposes synthetic metrics for the live demo and benchmark profiles. |
| Grafana | 13.4.0 | `http://127.0.0.1:13300` | Provisions Prometheus and ClickHouse datasources plus two dashboards. |

The native supervisor listens on `127.0.0.1:18099` and manages the local processes. Compose and Kubernetes replace localhost addresses with service DNS names in their Prometheus configs.

## Write path

1. The generator's live profile exposes 51 application series (request counters, classic histograms, and gauges) plus 4 generator self-metrics, for 55 scraped series total ([generator.py](../bench/harness/generator.py)).
2. `prometheus-writer` scrapes the generator every 2 seconds and stack self-metrics (Prometheus writer/backend, SquirrelDB, ClickHouse, Grafana) on their configured intervals. The native and Compose configs are [prometheus/writer.yml](../prometheus/writer.yml) and [compose/prometheus/writer.yml](../compose/prometheus/writer.yml).
3. The writer sends batches with `remote_write` to SquirrelDB at `/api/v1/write`. Queue settings allow up to 50 shards and 5,000 samples per send, with a 2-second batch deadline.
4. SquirrelDB indexes labels, buffers points, and flushes them to ClickHouse with a 1-second flush delay and a 30-day default time-to-live (`SQUIRRELDB_DEFAULT_TIME_TO_LIVE=720h`). The environment variables are set in [compose/docker-compose.yml](../compose/docker-compose.yml) and [infrastructure/base/squirreldb.yaml](../infrastructure/base/squirreldb.yaml).
5. ClickHouse stores the data in the `prometheus` database. The database is created by [clickhouse/init.sql](../clickhouse/init.sql); SquirrelDB creates and maintains the tables.

The live verification writes a unique `verify_probe_total{verify_run="..."}` sample with value `42` through the Prometheus remote-write receiver, waits for the row in `prometheus.tsdb_data`, and then reads it back through the backend. That is recorded in [verify-results.md](evidence/verify-results.md).

## Read path

1. Grafana's default Prometheus datasource points at `prometheus-backend` (`prometheus:9090` in Compose and Kubernetes).
2. `prometheus-backend` has an empty `scrape_configs` list and one `remote_read` endpoint pointing at SquirrelDB (`/api/v1/read`) with `read_recent: true`. See [prometheus/backend.yml](../prometheus/backend.yml) and [compose/prometheus/backend.yml](../compose/prometheus/backend.yml).
3. SquirrelDB translates the remote-read request into ClickHouse queries against `prometheus.tsdb_data` and `prometheus.tsdb_tags`. Prometheus evaluates PromQL over the returned samples.
4. The same live probe returns value `42.0` from the backend after a round trip through SquirrelDB and ClickHouse ([verify-results.md](evidence/verify-results.md)).

## Query correctness method

The golden suite writes a fixed synthetic dataset to two independent stores:

- Plain Prometheus reference (`prometheus-reference`, local TSDB) through its remote-write receiver.
- SquirrelDB (`/api/v1/write`), which flushes to ClickHouse, queried through `prometheus-backend` over `remote_read`.

The dataset is 15 series with 31 samples each (465 samples, 10-second resolution) and includes a counter with a reset, gauges, and a classic histogram. The harness evaluates each PromQL expression at the same evaluation timestamp against both systems and compares label sets, timestamps, and values with tolerance `max(1e-6, 1e-6 * max(|reference|, |subject|))`. The implementation is in [scripts/golden.py](../scripts/golden.py) and the cases are in [scripts/golden_cases.json](../scripts/golden_cases.json).

The current run passed 30 of 30 cases with maximum absolute difference 0 over 465 of 465 unique rows; see [golden-results.md](evidence/golden-results.md) and [golden-results.json](evidence/golden-results.json).

### Supported and verified PromQL semantics

The golden suite verifies these behaviors on the fixed dataset:

- Instant and range selectors, exact/negative/regex/negative-regex label matchers, and `offset`.
- `rate` with and without a counter reset, `increase`, `delta`, `last_over_time`, and `avg_over_time`.
- `sum`, `sum by`, `avg`, `count`, `min`, `max`, `topk`, comparison filters, scalar arithmetic, binary vector matching, and `label_replace`.
- Classic histogram `histogram_quantile` and histogram count rate.
- `timestamp`, a range query (`sum(rate(...))` with 30-second steps), and `absent` on a missing metric.

### Not verified in this repository

The golden suite does not cover native histograms, exemplars, metric metadata, staleness markers, out-of-order writes, remote-write v2, delete APIs, or PromQL functions outside the cases above. Do not assume those semantics match plain Prometheus until they have tests and evidence.

## ClickHouse schema and retention

SquirrelDB auto-creates the `prometheus` tables. The live capture is in [clickhouse-schema.md](evidence/clickhouse-schema.md), [clickhouse-schema.sql](evidence/clickhouse-schema.sql), and [clickhouse-schema.json](evidence/clickhouse-schema.json).

Core tables:

- `tsdb_data` - raw samples. MergeTree, partition key `toStartOfInterval(timestamp, toIntervalDay(7), 'UTC')`, sorting key `(tenant, id, timestamp)`, `DateTime64(3)` timestamps with Delta and ZSTD compression, and `TTL toDateTime(timestamp) + toIntervalDay(row_ttl_days)`.
- `tsdb_tags` - metric name and label index. AggregatingMergeTree ordered by `(tenant, metric_name, id, tags)`.
- `tsdb_data_agg_15m` - 15-minute aggregate table. AggregatingMergeTree ordered by `(tenant, id, bucket)`. Whether and when SquirrelDB chooses this table for a given query range was not separately benchmarked.

Retention is configured at the adapter (`720h`, 30 days). The live `tsdb_data` rows carried `row_ttl_days=30`. ClickHouse applies MergeTree TTL during merges, so expiration is eventual rather than exact at the 30-day boundary. The 30-day expiry itself was not time-tested; only the DDL and live row metadata were verified.

## Grafana provisioning

Grafana is provisioned from files, with no manual clicks required:

- Datasources ([datasources.yml](../grafana/provisioning/datasources/datasources.yml)): Prometheus (`uid: prometheus`) points at the Prometheus backend, and the Grafana ClickHouse plugin (`uid: clickhouse`, plugin 4.26.0) connects to ClickHouse HTTP with credentials from environment variables or a Kubernetes Secret.
- Dashboard provider ([dashboards.yml](../grafana/provisioning/dashboards/dashboards.yml)): loads JSON dashboards from `GRAFANA_DASHBOARDS_PATH`.
- Backend-health dashboard ([backend-health.json](../grafana/dashboards/backend-health.json)): 16 panels covering service health, demo request rate, active series, remote-write and ClickHouse insert throughput, adapter WAL/errors, remote-read latency, ClickHouse query rate, CPU, memory, disk usage, compression, and SquirrelDB node health.
- ClickHouse exploration dashboard ([clickhouse-exploration.json](../grafana/dashboards/clickhouse-exploration.json)): 9 SQL panels covering series and sample counts, tracked metrics, compressed table size, top metrics by cardinality, samples per metric over time, table sizes, recent series, and samples stored per minute.

The live check confirms both datasource health endpoints return `OK` and every one of the 25 dashboard panels returns non-null data; see [verify-results.md](evidence/verify-results.md). The backend-health dashboard shows 16 panels and the exploration dashboard shows 9 panels in the verification JSON.

## Kubernetes and Talos layout

The Kubernetes manifests live under [infrastructure/base](../infrastructure/base/kustomization.yaml) with overlays for [talos-local](../infrastructure/overlays/talos-local/kustomization.yaml) and [cluster](../infrastructure/overlays/cluster/kustomization.yaml). The base defines a `prometheus-clickhouse` namespace, one ClickHouse StatefulSet, Deployments for SquirrelDB, generator, Prometheus backend/writer/reference, and Grafana, plus Services for each component.

Kustomize `configMapGenerator` builds the ConfigMaps from files under `infrastructure/base/config/`. Those files are deployment copies of the source configs. A unit test enforces byte equality for ClickHouse configs, Grafana provisioning and dashboards, Compose Prometheus configs, the reference Prometheus config, and the generator script ([tests/test_repo_integrity.py](../tests/test_repo_integrity.py)). Update both the source and the copy when changing those files.

The Talos-local overlay uses the base sizing and `emptyDir` volumes so it runs on a fresh local Talos cluster without a storage provisioner. The `cluster` overlay raises resource requests and limits for ClickHouse, SquirrelDB, Prometheus writer, Prometheus backend, Prometheus reference, and Grafana, but still uses `emptyDir`; replace those volumes with PersistentVolumeClaims for durable data in a real cluster.

Deployment and verification flow:

- [scripts/talos-up.sh](../scripts/talos-up.sh) creates a local Talos cluster with `talosctl cluster create` (default name `talos-local`, Kubernetes 1.31.1, one control plane and one worker) and updates kubeconfig.
- [scripts/deploy.sh](../scripts/deploy.sh) ensures the cluster exists when no `KUBECONFIG` is supplied, creates the `prometheus-clickhouse-secrets` Secret from `.work/env`, applies the selected overlay, waits for rollouts, and checks `kubectl diff -k` for drift.
- [scripts/verify.sh](../scripts/verify.sh) detects the Kubernetes deployment marker and runs the same golden, live probe, Grafana panel, and schema checks through `kubectl port-forward`.
- [scripts/k8s-down.sh](../scripts/k8s-down.sh) removes the overlay resources; [scripts/talos-down.sh](../scripts/talos-down.sh) destroys the local cluster.

## Security and operational boundaries

- Local secrets are generated into `.work/env` with mode `0600` and are gitignored. They are passed to containers as environment variables and to Kubernetes as a Secret created at deploy time. No passwords are committed.
- ClickHouse requires the generated password through `users.xml` (`from_env`) and the `CLICKHOUSE_PASSWORD` environment variable. Grafana uses the generated admin password.
- SquirrelDB's remote write/read API has no authentication or TLS configured in this stack. Expose it only on a private network.
- There is no Ingress, TLS termination, network policy, or external authentication in the manifests. Use `kubectl port-forward` for review access, as the verification script does.
- SquirrelDB runs as a single replica with no Redis configured. High availability, replication, failover, and durable buffering across adapter restarts were not tested.
- The manifests were validated statically with `kubectl kustomize` and `kubeconform`; live Compose and Talos deployment were not executed in the build environment because Docker and `talosctl` were unavailable. See [validation.txt](evidence/validation.txt).
