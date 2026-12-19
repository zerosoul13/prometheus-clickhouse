# Benchmark results

Generated 2026-12-19T22:37:30Z for run `f87500e669` on `82a8b12b1fa9` (AMD Ryzen 7 5700G with Radeon Graphics, 16 logical CPUs, 31486492672 bytes RAM).

**Summary:** 5 passed, 0 failed out of 5 scenarios.

## Method

- The generator exposes synthetic series over HTTP.
- The pinned Prometheus writer scrapes the generator every 2 seconds and forwards samples with `remote_write` to pinned SquirrelDB, which flushes batches into pinned ClickHouse.
- Query workers issue a fixed PromQL mix (instant selectors, `rate`, `topk`, classic histogram quantiles, label matchers, aggregations, and a range query) through the Prometheus backend, which reads from SquirrelDB via `remote_read`.
- Write throughput uses Prometheus remote-write, SquirrelDB flush, and ClickHouse insert counters measured before and after each scenario window. Those counters include the stack's own scrape targets (Prometheus, SquirrelDB, ClickHouse, Grafana) as well as the synthetic generator workload, so the totals are higher than the configured synthetic series alone. The ClickHouse insert counter covers every table written by SquirrelDB.
- Resource figures come from the native supervisor process table (`/proc` CPU seconds and RSS) sampled every second.
- Storage and compression come from `system.parts` for `prometheus.tsdb_data` after each scenario and are cumulative across the benchmark run.

## Scenario summary

| Scenario | Synthetic / scraped series | Window | Remote write samples/s | Flush points/s | ClickHouse rows/s | Query QPS | Query p50 / p95 / p99 (ms) | Write err | Query err | Total CPU % | Total RSS | Compression | Budget |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| baseline | 50 / 124 | 15s | 1016.6 | 1066.4 | 3173.9 | 14.2 | 19.2 / 26.7 / 39.4 | 0.0000% | 0.0000% | 11.0 | 965.1 MiB | 4.75x | PASS |
| sustained_write | 1000 / 1074 | 15s | 1525.2 | 1525.2 | 4486.3 | 13.1 | 25.0 / 38.7 / 55.0 | 0.0000% | 0.0000% | 19.1 | 989.0 MiB | 5.60x | PASS |
| high_cardinality | 3000 / 3074 | 15s | 2593.3 | 2593.3 | 7579.5 | 11.5 | 28.2 / 71.1 / 80.6 | 0.0000% | 0.0000% | 29.5 | 1007.2 MiB | 4.82x | PASS |
| concurrent_query_mix | 1000 / 1074 | 20s | 1306.8 | 1397.8 | 3892.5 | 75.0 | 39.2 / 128.9 / 161.8 | 0.0000% | 0.0000% | 243.9 | 1026.9 MiB | 6.49x | PASS |
| short_soak | 500 / 574 | 30s | 1235.6 | 1235.6 | 3776.3 | 40.9 | 33.9 / 100.9 / 126.7 | 0.0000% | 0.0000% | 127.3 | 1029.6 MiB | 7.64x | PASS |

## Budget checks

### `baseline`

- `flush_points_per_second`: actual `1066.37`, limit `500` -> PASS.
- `query_p95_ms`: actual `26.694`, limit `1000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `sustained_write`

- `flush_points_per_second`: actual `1525.21`, limit `800` -> PASS.
- `query_p95_ms`: actual `38.7`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `high_cardinality`

- `flush_points_per_second`: actual `2593.3`, limit `1500` -> PASS.
- `query_p95_ms`: actual `71.099`, limit `2000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `concurrent_query_mix`

- `flush_points_per_second`: actual `1397.774`, limit `800` -> PASS.
- `query_p95_ms`: actual `128.868`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.02` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `short_soak`

- `flush_points_per_second`: actual `1235.611`, limit `700` -> PASS.
- `query_p95_ms`: actual `100.897`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

## Environment and limits

- Host: `AMD Ryzen 7 5700G with Radeon Graphics` with 16 logical CPUs and 31486492672 bytes RAM; load average at collection was `[6.04541015625, 3.9052734375, 3.529296875]`.
- Pinned images and native artifacts: `versions.json` (ClickHouse 26.8.70.13, Prometheus v3.17.0, Grafana 13.4.0, SquirrelDB 26.11.26.075258).
- These numbers come from the native pinned-binary stack on a shared 16-core host, not from Talos or Docker Compose. Host load from other processes can affect latency and CPU figures.
- The synthetic generator emits simple gauges, counters, and classic histograms; native histograms, exemplars, and staleness markers are not exercised by this harness.
