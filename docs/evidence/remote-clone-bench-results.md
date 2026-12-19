# Benchmark results

Generated 2026-12-19T22:47:56Z for run `da4b65b78b` on `82a8b12b1fa9` (AMD Ryzen 7 5700G with Radeon Graphics, 16 logical CPUs, 31486492672 bytes RAM).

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
| baseline | 50 / 124 | 15s | 943.5 | 1068.1 | 3178.9 | 14.9 | 16.6 / 20.8 / 27.9 | 0.0000% | 0.0000% | 10.8 | 963.2 MiB | 6.67x | PASS |
| sustained_write | 1000 / 1074 | 15s | 1339.8 | 1527.9 | 4492.6 | 13.6 | 21.6 / 33.8 / 42.4 | 0.0000% | 0.0000% | 16.0 | 973.0 MiB | 6.97x | PASS |
| high_cardinality | 3000 / 3074 | 15s | 2590.7 | 2590.7 | 7569.2 | 11.7 | 26.5 / 71.6 / 76.5 | 0.0000% | 0.0000% | 29.9 | 1005.0 MiB | 6.59x | PASS |
| concurrent_query_mix | 1000 / 1074 | 20s | 1302.6 | 1302.6 | 3790.9 | 68.2 | 50.9 / 153.5 / 194.4 | 0.0000% | 0.0000% | 246.3 | 1016.2 MiB | 6.16x | PASS |
| short_soak | 500 / 574 | 30s | 1239.7 | 1317.0 | 3700.4 | 39.8 | 35.8 / 105.4 / 130.8 | 0.0000% | 0.0000% | 122.8 | 1002.1 MiB | 7.58x | PASS |

## Budget checks

### `baseline`

- `flush_points_per_second`: actual `1068.123`, limit `500` -> PASS.
- `query_p95_ms`: actual `20.76`, limit `1000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `sustained_write`

- `flush_points_per_second`: actual `1527.867`, limit `800` -> PASS.
- `query_p95_ms`: actual `33.81`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `high_cardinality`

- `flush_points_per_second`: actual `2590.658`, limit `1500` -> PASS.
- `query_p95_ms`: actual `71.612`, limit `2000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `concurrent_query_mix`

- `flush_points_per_second`: actual `1302.626`, limit `800` -> PASS.
- `query_p95_ms`: actual `153.507`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.02` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `short_soak`

- `flush_points_per_second`: actual `1316.965`, limit `700` -> PASS.
- `query_p95_ms`: actual `105.362`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

## Environment and limits

- Host: `AMD Ryzen 7 5700G with Radeon Graphics` with 16 logical CPUs and 31486492672 bytes RAM; load average at collection was `[6.22900390625, 5.18701171875, 4.36572265625]`.
- Pinned images and native artifacts: `versions.json` (ClickHouse 26.8.70.13, Prometheus v3.17.0, Grafana 13.4.0, SquirrelDB 26.11.26.075258).
- These numbers come from the native pinned-binary stack on a shared 16-core host, not from Talos or Docker Compose. Host load from other processes can affect latency and CPU figures.
- The synthetic generator emits simple gauges, counters, and classic histograms; native histograms, exemplars, and staleness markers are not exercised by this harness.
