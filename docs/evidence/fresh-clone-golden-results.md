# Golden PromQL correctness results

Generated 2026-12-19T22:34:56Z for run `e193324396`.

- Reference: plain Prometheus at `http://127.0.0.1:19092` (local TSDB).
- Subject: ClickHouse-backed Prometheus at `http://127.0.0.1:19090` (remote read -> SquirrelDB -> ClickHouse).
- Dataset: 15 series, 31 samples per series, 465 samples at 10s resolution ending 1797719610.
- Tolerance: max(1e-06, 1e-06 * max(|reference|, |subject|)).

**Summary:** 30 passed, 0 failed, 0 excluded out of 30 cases.

| Case | Kind | Result | Series (ref/subject) | Max abs diff |
| --- | --- | --- | --- | --- |
| `instant_selector_all` | instant | PASS | 3/3 | 0 |
| `instant_exact_match` | instant | PASS | 1/1 | 0 |
| `instant_neq_match` | instant | PASS | 2/2 | 0 |
| `instant_regex_match` | instant | PASS | 2/2 | 0 |
| `instant_neg_regex_match` | instant | PASS | 2/2 | 0 |
| `range_selector` | range | PASS | 2/2 | 0 |
| `rate_counter_1m` | instant | PASS | 3/3 | 0 |
| `rate_counter_with_reset_5m` | instant | PASS | 3/3 | 0 |
| `increase_counter_2m` | instant | PASS | 3/3 | 0 |
| `increase_grouped_by_service` | instant | PASS | 2/2 | 0 |
| `sum_aggregation` | instant | PASS | 1/1 | 0 |
| `sum_by_service` | instant | PASS | 2/2 | 0 |
| `avg_aggregation` | instant | PASS | 1/1 | 0 |
| `count_aggregation` | instant | PASS | 1/1 | 0 |
| `min_max_binary` | instant | PASS | 1/1 | 0 |
| `topk_2` | instant | PASS | 2/2 | 0 |
| `comparison_filter` | instant | PASS | 2/2 | 0 |
| `histogram_quantile_90` | instant | PASS | 1/1 | 0 |
| `histogram_quantile_50` | instant | PASS | 1/1 | 0 |
| `histogram_count_rate` | instant | PASS | 1/1 | 0 |
| `offset_1m` | instant | PASS | 3/3 | 0 |
| `arithmetic_selector` | instant | PASS | 3/3 | 0 |
| `label_replace_local` | instant | PASS | 3/3 | 0 |
| `timestamp_selector` | instant | PASS | 3/3 | 0 |
| `last_over_time_30s` | instant | PASS | 3/3 | 0 |
| `avg_over_time_1m` | instant | PASS | 3/3 | 0 |
| `delta_gauge_2m` | instant | PASS | 3/3 | 0 |
| `vector_matching_division` | instant | PASS | 1/1 | 0 |
| `range_sum_rate` | range | PASS | 1/1 | 0 |
| `absent_missing_metric` | instant | PASS | 1/1 | 0 |
