# Benchmark results

Generated 2026-12-19T22:24:40Z for run `b206f14d1a` on `82a8b12b1fa9` (AMD Ryzen 7 5700G with Radeon Graphics, 16 logical CPUs, 31486492672 bytes RAM).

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
| baseline | 50 / 124 | 15s | 999.0 | 1293.9 | 3547.2 | 14.3 | 19.1 / 24.7 / 33.4 | 0.0000% | 0.0000% | 10.7 | 961.4 MiB | 10.23x | PASS |
| sustained_write | 1000 / 1074 | 15s | 1507.9 | 1507.9 | 4369.0 | 13.9 | 19.4 / 34.4 / 37.4 | 0.0000% | 0.0000% | 17.8 | 969.8 MiB | 5.98x | PASS |
| high_cardinality | 3000 / 3074 | 15s | 2572.3 | 2572.3 | 7704.0 | 12.2 | 23.9 / 60.9 / 71.2 | 0.0000% | 0.0000% | 30.1 | 997.1 MiB | 5.63x | PASS |
| concurrent_query_mix | 1000 / 1074 | 20s | 1590.8 | 1748.6 | 5191.7 | 77.5 | 38.1 / 113.0 / 145.8 | 0.0000% | 0.0000% | 253.9 | 1003.8 MiB | 7.65x | PASS |
| short_soak | 500 / 574 | 30s | 1206.9 | 1232.0 | 3684.2 | 42.6 | 30.9 / 92.2 / 111.5 | 0.0000% | 0.0000% | 126.2 | 1003.8 MiB | 7.88x | PASS |

## Budget checks

### `baseline`

- `flush_points_per_second`: actual `1293.917`, limit `500` -> PASS.
- `query_p95_ms`: actual `24.724`, limit `1000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `sustained_write`

- `flush_points_per_second`: actual `1507.881`, limit `800` -> PASS.
- `query_p95_ms`: actual `34.444`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `high_cardinality`

- `flush_points_per_second`: actual `2572.325`, limit `1500` -> PASS.
- `query_p95_ms`: actual `60.905`, limit `2000` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `concurrent_query_mix`

- `flush_points_per_second`: actual `1748.561`, limit `800` -> PASS.
- `query_p95_ms`: actual `112.966`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.02` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

### `short_soak`

- `flush_points_per_second`: actual `1231.979`, limit `700` -> PASS.
- `query_p95_ms`: actual `92.171`, limit `1500` -> PASS.
- `query_error_rate`: actual `0.0`, limit `0.01` -> PASS.
- `write_error_rate`: actual `0.0`, limit `0.01` -> PASS.

## Environment and limits

- Host: `AMD Ryzen 7 5700G with Radeon Graphics` with 16 logical CPUs and 31486492672 bytes RAM; load average at collection was `[4.58349609375, 3.794921875, 3.73193359375]`.
- Pinned images and native artifacts: `versions.json` (ClickHouse 26.8.70.13, Prometheus v3.17.0, Grafana 13.4.0, SquirrelDB 26.11.26.075258).
- These numbers come from the native pinned-binary stack on a shared 16-core host, not from Talos or Docker Compose. Host load from other processes can affect latency and CPU figures.
- The synthetic generator emits simple gauges, counters, and classic histograms; native histograms, exemplars, and staleness markers are not exercised by this harness.
