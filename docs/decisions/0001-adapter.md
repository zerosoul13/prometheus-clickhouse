# 0001: Use SquirrelDB as the Prometheus remote write/read adapter for ClickHouse

- Status: Accepted
- Date: 2026-12-19

## Context

Prometheus v3.17.0 does not ship a ClickHouse storage backend. The supported extension points are the Prometheus remote write and remote read protocols, so this project needs an adapter between Prometheus and ClickHouse.

The adapter must support remote write and remote read, preserve Prometheus label and query semantics well enough for a correctness suite, and create or document a ClickHouse schema with retention controls. It also needs to run as a pinned container or binary in both the local stack and Kubernetes.

## Decision

Use **SquirrelDB 26.11.26.075258** (`bleemeo/squirreldb`) with its ClickHouse backend and **ClickHouse 26.8.70.13**.

- Prometheus writer scrapes metrics and sends `remote_write` to SquirrelDB.
- Prometheus backend answers PromQL through `remote_read` from SquirrelDB.
- SquirrelDB creates and maintains the `prometheus` database tables in ClickHouse and flushes batches from its write-ahead buffer to ClickHouse.
- Pin the adapter image digest in `versions.json`, Compose, and Kubernetes: `bleemeo/squirreldb:26.11.26.075258@sha256:277eef37091105b28e905355d2ee6c96c79127ab074b6bdf5200e1ca71a05764` (see [versions.json](../../versions.json)).
- Configure a 30-day default retention with `SQUIRRELDB_DEFAULT_TIME_TO_LIVE=720h` and a 1-second ClickHouse flush delay with `SQUIRRELDB_CLICKHOUSE_WAL_FLUSH_DELAY=1s`.
- Disable SquirrelDB telemetry in this project (`SQUIRRELDB_TELEMETRY_ENABLED=false`).

## Evidence

The selected adapter was exercised on the live pinned stack:

- Write and read proof: a probe written to the Prometheus remote-write receiver appeared in ClickHouse and came back through Prometheus `remote_read` -> SquirrelDB -> ClickHouse. All 52 live checks passed, including both Grafana datasources and every dashboard panel: [verify-results.md](../evidence/verify-results.md) and [verify-results.json](../evidence/verify-results.json).
- Query correctness: 30 of 30 golden PromQL cases passed against plain Prometheus with maximum absolute difference 0 on 465 samples: [golden-results.md](../evidence/golden-results.md) and [golden-cases.json](../../scripts/golden_cases.json).
- ClickHouse schema and retention: SquirrelDB created `tsdb_data`, `tsdb_tags`, and `tsdb_data_agg_15m`. `tsdb_data` uses 7-day UTC partitions, ordering by `(tenant, id, timestamp)`, `DateTime64(3)` timestamps, and a 30-day row TTL: [clickhouse-schema.md](../evidence/clickhouse-schema.md) and [clickhouse-schema.sql](../evidence/clickhouse-schema.sql).
- Load tests: all five benchmark scenarios passed their throughput, latency, error-rate, and budget checks: [latest.md](../../bench/results/latest.md) and [latest.json](../../bench/results/latest.json).

The structured comparison of alternatives is in [adapter-evaluation.json](evidence/adapter-evaluation.json).

## Alternatives considered

### `sinkingpoint/prometheus-clickhouse-bridge` (commit `1d006c4f`)

Rejected after a native build and runtime spike against ClickHouse 26.8.70.13. The evidence is in [bridge-spike.json](evidence/bridge-spike.json), [bridge-schema-spike.json](evidence/bridge-schema-spike.json), and [bridge-auth-spike.txt](evidence/bridge-auth-spike.txt).

Observed problems:

- The default provision command looks for `./provision.sql`, which is missing, and still exits with status 0. The same silent-success behavior happens when provisioning fails.
- The CLI has no username/password options, so provisioning failed against a password-protected ClickHouse.
- Several shipped schemas fail on write with `No such column tags.key`; split-statements provisioning fails because ClickHouse rejects multi-statements.
- The nested and nested-Gorilla schemas accept writes, but remote read fails with `(tags map) column tags - needs a slice or any`.
- Remote read with a label matcher fails with `have no arg for param ? at last 1 positions`.
- Sub-second samples at `.123` and `.456` both collapse to the same second-resolution `DateTime` value.
- The shipped SQL has no TTL, partitioning, deduplication, or compression policy, and the repository has no tests.

### `clickvisual/prom2click` (commit `fd6497a0`)

Rejected before a runtime spike. It is a library rather than a standalone service: there is no `main` package or Dockerfile, and no DDL, TTL, or partitioning is checked in. It depends on an old Prometheus module (`v0.35.0`), uses second-resolution timestamps, and performs quantile aggregation during remote read rather than returning raw Prometheus samples. See [adapter-evaluation.json](evidence/adapter-evaluation.json).

### `mindis/prom2click` (commit `920296cb`)

Rejected. Its last commit was in 2017, the README states there are no tests, it uses Glide, and its schema requires a `ReplicatedGraphiteMergeTree` rollup configuration. See [adapter-evaluation.json](evidence/adapter-evaluation.json).

### Native Prometheus storage

Rejected as a direct ClickHouse backend. Prometheus 3.17.0 has remote write/read support and a remote-write receiver, but no ClickHouse storage engine. The checked storage-related flags are recorded in [prometheus-storage-flags.txt](evidence/prometheus-storage-flags.txt).

## Consequences and limitations

- The ClickHouse schema is owned and auto-created by SquirrelDB. This project does not ship independent schema migrations; upgrading SquirrelDB may change table definitions.
- The 30-day TTL is configured in DDL and row metadata (`row_ttl_days=30`), but expiration was not time-tested because the benchmark run is much shorter than 30 days. ClickHouse applies TTL during merges, not at the exact second a row expires.
- The deployment runs one SquirrelDB replica with no Redis configured. High availability, failover, and durable buffering across a SquirrelDB restart were not tested.
- SquirrelDB's read/write API is not configured with authentication or TLS in this stack. Keep it on a private network and do not expose it through an ingress.
- The golden suite covers classic Prometheus gauges, counters, histograms, selectors, aggregations, and rate/increase queries. Native histograms, exemplars, metric metadata, staleness markers, out-of-order writes, and PromQL functions outside the suite were not exercised.

## Reproduce

From a clean checkout:

```bash
make bootstrap
make up
make verify
make bench
```

See [docs/runbook.md](../runbook.md) for prerequisites and teardown.
