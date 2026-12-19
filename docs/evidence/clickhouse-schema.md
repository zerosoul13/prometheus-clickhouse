# ClickHouse schema and storage evidence

Captured 2026-12-19T22:28:40Z from ClickHouse 26.8.70.13 with SquirrelDB 26.11.26.075258.

- Database: `prometheus`
- Configured default TTL: 720h (30 days); per-row row_ttl_days observed in tsdb_data
- Live `row_ttl_days`: min `30`, max `30`
- `tsdb_data` rows: 486427, on disk: 1434192 bytes, uncompressed: 18486427 bytes, ratio: 12.89x

## Tables

| Table | Engine | Partition key | Sorting key | Rows | Bytes on disk |
| --- | --- | --- | --- | ---: | ---: |
| `datapoint_input` | `Null` | `` | `` | 0 | 0 |
| `mutable_label_names` | `ReplacingMergeTree` | `` | `tenant, name` | 0 | 0 |
| `mutable_label_values` | `ReplacingMergeTree` | `` | `tenant, name, value` | 0 | 0 |
| `mv_datapoint_agg_15m` | `MaterializedView` | `` | `` |  |  |
| `mv_datapoint_data` | `MaterializedView` | `` | `` |  |  |
| `state` | `ReplacingMergeTree` | `` | `(name)` | 0 | 0 |
| `telemetry_cluster_id` | `ReplacingMergeTree` | `` | `k` | 0 | 0 |
| `telemetry_node_ids` | `ReplacingMergeTree` | `` | `telemetry_id` | 0 | 0 |
| `tsdb_data` | `MergeTree` | `toStartOfInterval(timestamp, toIntervalDay(7), 'UTC')` | `tenant, id, timestamp` | 486427 | 1434192 |
| `tsdb_data_agg_15m` | `AggregatingMergeTree` | `toStartOfInterval(bucket, toIntervalDay(7), 'UTC')` | `tenant, id, bucket` | 13676 | 425571 |
| `tsdb_tags` | `AggregatingMergeTree` | `` | `tenant, metric_name, id, tags` | 13510 | 445507 |

## `tsdb_data` DDL

```sql
CREATE TABLE prometheus.tsdb_data
(
    `id` UUID,
    `tenant` LowCardinality(String) CODEC(ZSTD(1)),
    `timestamp` DateTime64(3) CODEC(Delta(8), ZSTD(1)),
    `value` Float64 CODEC(ZSTD(1)),
    `row_ttl_days` LowCardinality(UInt16) CODEC(ZSTD(1)),
    `insert_hour` DateTime CODEC(Delta(4), ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toStartOfInterval(timestamp, toIntervalDay(7), 'UTC')
ORDER BY (tenant, id, timestamp)
TTL toDateTime(timestamp) + toIntervalDay(row_ttl_days)
SETTINGS index_granularity = 8192
```

Full DDL for all core tables is in `docs/evidence/clickhouse-schema.sql`; raw JSON is in `docs/evidence/clickhouse-schema.json`.
