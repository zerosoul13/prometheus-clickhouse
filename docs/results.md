# Results

This page summarizes the evidence committed in this repository. All benchmark numbers below come from one run on `2026-12-19T22:24:40Z` (run `b206f14d1a`) on the host described under [Host and method](#host-and-method). The raw records are [bench/results/latest.json](../bench/results/latest.json) and [bench/results/latest.md](../bench/results/latest.md).

A second run from a clean export of the repository tree also passed all 5 benchmark scenarios with zero write, flush, WAL, and query errors, finishing at 7.64x cumulative `tsdb_data` compression. See [fresh-clone-replay.md](evidence/fresh-clone-replay.md) and [fresh-clone-bench-results.md](evidence/fresh-clone-bench-results.md).

A third run from a public GitHub clone (`https://github.com/zerosoul13/prometheus-clickhouse`, commit `918dc2b`) passed the complete sequence from `make validate` through `make bench` and `make down`, finishing at 7.58x cumulative `tsdb_data` compression. See [remote-clone-replay.md](evidence/remote-clone-replay.md) and [remote-clone-bench-results.md](evidence/remote-clone-bench-results.md).

## Pass summary

| Check | Result | Evidence |
| --- | --- | --- |
| Golden PromQL comparison against plain Prometheus | 30/30 cases passed, 465/465 unique ClickHouse rows, max absolute difference 0 | [golden-results.md](evidence/golden-results.md), [golden-results.json](evidence/golden-results.json) |
| Live write/read and Grafana verification | 52/52 checks passed; probe value 42 returned through remote write -> SquirrelDB -> ClickHouse -> remote read | [verify-results.md](evidence/verify-results.md), [verify-results.json](evidence/verify-results.json) |
| Load-test budgets | 5/5 scenarios passed; zero write errors, zero flush errors, zero dropped WAL points, zero query errors | [bench/results/latest.md](../bench/results/latest.md), [bench/results/latest.json](../bench/results/latest.json) |
| ClickHouse schema and retention | SquirrelDB created `tsdb_data`, `tsdb_tags`, and `tsdb_data_agg_15m`; `tsdb_data` uses 7-day UTC partitions and `row_ttl_days=30` | [clickhouse-schema.md](evidence/clickhouse-schema.md), [clickhouse-schema.sql](evidence/clickhouse-schema.sql) |
| Static validation | 43 unit tests, shell syntax checks, promtool config checks, Kustomize rendering, and kubeconform validation passed | [validation.txt](evidence/validation.txt) |
| Clean-checkout replay | Clean export of the repository tree passed validation, 30/30 golden cases, 52/52 live checks, and 5/5 benchmark scenarios | [fresh-clone-replay.md](evidence/fresh-clone-replay.md) |
| GitHub clone replay | Public clone at commit `918dc2b` passed validation, 30/30 golden cases, 52/52 live checks, and 5/5 benchmark scenarios with 7.58x compression in 114.18s | [remote-clone-replay.md](evidence/remote-clone-replay.md), [remote-clone-bench-results.md](evidence/remote-clone-bench-results.md) |

## Benchmark summary

Five scenarios ran sequentially for 15 to 30 seconds each on the pinned native stack. Every scenario passed its minimum flush-rate budget, maximum p95 query latency, maximum query error rate, and maximum write error rate.

| Scenario | Configured / target / scraped series | Window | Remote-write samples/s | Flush points/s | ClickHouse rows/s | Query QPS | Query p50 / p95 / p99 (ms) | Write / query error | Total CPU % | Peak total RSS | Cumulative `tsdb_data` compression |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `baseline` | 50 / 120 / 124 | 15.0s | 999.0 | 1,293.9 | 3,547.2 | 14.3 | 19.1 / 24.7 / 33.4 | 0.0% / 0.0% | 10.7 | 971.5 MiB | 10.23x |
| `sustained_write` | 1,000 / 1,070 / 1,074 | 15.1s | 1,507.9 | 1,507.9 | 4,369.0 | 13.9 | 19.4 / 34.4 / 37.4 | 0.0% / 0.0% | 17.8 | 978.8 MiB | 5.98x |
| `high_cardinality` | 3,000 / 3,070 / 3,074 | 15.1s | 2,572.3 | 2,572.3 | 7,704.0 | 12.2 | 23.9 / 60.9 / 71.2 | 0.0% / 0.0% | 30.1 | 999.5 MiB | 5.63x |
| `concurrent_query_mix` | 1,000 / 1,070 / 1,074 | 20.1s | 1,590.8 | 1,748.6 | 5,191.7 | 77.5 | 38.1 / 113.0 / 145.8 | 0.0% / 0.0% | 253.9 | 1,019.8 MiB | 7.65x |
| `short_soak` | 500 / 570 / 574 | 30.1s | 1,206.9 | 1,232.0 | 3,684.2 | 42.6 | 30.9 / 92.2 / 111.5 | 0.0% / 0.0% | 126.2 | 1,017.1 MiB | 7.88x |

Host and method for this table (see [Host and method](#host-and-method)):

- Host: AMD Ryzen 7 5700G, 16 logical CPUs, 31,486,492,672 bytes RAM, shared Linux 6.18.58.1 WSL2 kernel, load average `[4.58, 3.79, 3.73]` at collection.
- Stack: native pinned binaries (not Talos or Docker Compose), ClickHouse 26.8.70.13, Prometheus v3.17.0, SquirrelDB 26.11.26.075258, Grafana 13.4.0 (see [versions.json](../versions.json)).
- Write path: generator -> Prometheus writer scrape every 2 seconds -> `remote_write` -> SquirrelDB -> ClickHouse.
- Read path: query workers -> Prometheus backend -> `remote_read` -> SquirrelDB -> ClickHouse.
- CPU is the sum of native service CPU usage as a percentage of one core; 253.9% therefore corresponds to about 2.5 cores on a 16-logical-CPU host. Peak total RSS is the sum of each native service's peak RSS during the scenario window.

## Method details

### Write workload and counters

The benchmark harness is [bench/harness/bench.py](../bench/harness/bench.py). Each scenario changes the generator profile and series count, waits until the new profile is visible through the backend, takes before/after counter snapshots, and runs a fixed query mix for the scenario window.

- "Configured series" is the number of `bench_workload_value` gauge series requested from the generator.
- The generator also emits 20 `bench_requests_total` series and 50 classic histogram series (5 services x 10), so the configured target count is `configured + 70`. Each scrape also contains 4 generator self-metrics, which is why scraped samples are 4 higher than target series.
- Remote-write throughput uses the Prometheus writer's `prometheus_remote_storage_samples_total` delta divided by the measured window. This counter includes the stack's own scrape targets (Prometheus, SquirrelDB, ClickHouse, Grafana) as well as the generator, so it is larger than the synthetic workload alone.
- Flush throughput uses SquirrelDB's `squirreldb_clickhouse_flush_points_total` delta divided by the window.
- ClickHouse rows/s uses the server-wide `ClickHouseProfileEvents_InsertedRows` delta divided by the window. It covers inserts across SquirrelDB's tables (`tsdb_data`, `tsdb_tags`, and `tsdb_data_agg_15m`) and any other inserts during the window, not only raw samples.
- Write error rate is failed remote-write samples divided by total attempted samples. The write budget also requires zero flush errors and zero dropped WAL points.

### Query workload

Query workers run this fixed PromQL mix through the Prometheus backend:

1. `sum(rate(bench_requests_total[1m]))`
2. `topk(5, bench_workload_value)`
3. `histogram_quantile(0.95, sum by (le) (rate(bench_request_duration_seconds_bucket[1m])))`
4. `avg by (service) (bench_workload_value{tier="critical"})`
5. `sum by (shard) (bench_workload_value{service=~"svc-0[0-4]",shard=~"1|2"})`
6. `count(bench_workload_value)`
7. A 180-second range query of `sum(rate(bench_requests_total[1m]))` at 30-second steps

Each worker waits 50 ms between queries. The harness records count, error rate, throughput, and min/mean/p50/p95/p99/max latency overall and per query. Error rate is failed queries divided by total queries. The scenario definitions and budgets are in [bench/harness/bench.py](../bench/harness/bench.py).

### Resources and storage

- Resource samples come from the native supervisor process table (`/proc` CPU seconds and RSS) sampled every second. CPU is the delta of process CPU time divided by wall time; RSS is the sum of resident memory across the managed services.
- Storage figures come from `system.parts` for `prometheus.tsdb_data` and are cumulative across the benchmark run. The compression ratio in each row is `sum(data_uncompressed_bytes) / sum(bytes_on_disk)` for active parts at the end of that scenario. The final row shows 251,470 rows and 1,213,318 bytes on disk at 7.88x compression.
- The ClickHouse schema and TTL evidence is captured separately in [evidence/clickhouse-schema.md](evidence/clickhouse-schema.md) and [evidence/clickhouse-schema.json](evidence/clickhouse-schema.json).

## Scenario budgets

| Scenario | Minimum flush points/s | Maximum p95 latency | Maximum query error | Maximum write error |
| --- | ---: | ---: | ---: | ---: |
| `baseline` | 500 | 1000 ms | 1% | 1% |
| `sustained_write` | 800 | 1500 ms | 1% | 1% |
| `high_cardinality` | 1500 | 2000 ms | 1% | 1% |
| `concurrent_query_mix` | 800 | 1500 ms | 2% | 1% |
| `short_soak` | 700 | 1500 ms | 1% | 1% |

All five scenarios passed. The exact observed values and per-query breakdowns are in [bench/results/latest.json](../bench/results/latest.json) and the formatted report is [bench/results/latest.md](../bench/results/latest.md).

## What these results do not show

- The benchmark windows are 15 to 30 seconds. They are not a long-duration soak, capacity plan, or guarantee for larger series counts.
- The host is a shared 16-logical-CPU WSL2 environment. Other host processes affect CPU and latency; the load average at collection was about 3.8 to 4.6.
- The clean-checkout and GitHub clone replays ran on the same shared host and native stack, so they confirm reproducibility rather than independent capacity.
- These results are from the native pinned-binary stack. Docker Compose and Talos deployment were implemented and statically validated, but not live-tested in the build environment because Docker and `talosctl` were unavailable.
- The synthetic workload emits gauges, counters, and classic histograms. Native histograms, exemplars, staleness markers, out-of-order writes, and adapter high availability were not exercised.
- The 30-day TTL is verified as configured in DDL and row metadata, not by waiting 30 days for expiration.

## Host and method

Captured by the harness from the benchmark host in [bench/results/latest.json](../bench/results/latest.json):

- CPU model: AMD Ryzen 7 5700G with Radeon Graphics
- Logical CPUs: 16
- Total memory: 31,486,492,672 bytes
- OS and kernel: Linux 6.18.58.1-microsoft-standard-WSL2, x86_64
- Python: 3.13.5
- Load average at collection: `[4.58349609375, 3.794921875, 3.73193359375]`
- Run duration: 116.73 seconds across five scenarios
- Pinned versions and digests: [versions.json](../versions.json)

To reproduce, run `make bootstrap`, `make up`, and `make bench` on a host with the pinned binaries available, or run `make bench-quick` for a single half-duration baseline scenario. `make bench` writes `bench/results/latest.json` and `bench/results/latest.md`.
