-- ClickHouse DDL captured from the live stack.
-- Captured: 2026-12-19T22:46:01Z
-- ClickHouse: 26.8.70.13
-- SquirrelDB: 26.11.26.075258

-- tsdb_data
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
SETTINGS index_granularity = 8192;

-- tsdb_data_agg_15m
CREATE TABLE prometheus.tsdb_data_agg_15m
(
    `id` UUID,
    `tenant` LowCardinality(String) CODEC(ZSTD(1)),
    `bucket` DateTime CODEC(Delta(4), ZSTD(1)),
    `min` SimpleAggregateFunction(min, Float64) CODEC(ZSTD(1)),
    `max` SimpleAggregateFunction(max, Float64) CODEC(ZSTD(1)),
    `sum` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `count` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `last` AggregateFunction(argMin, Float64, UInt16) CODEC(ZSTD(1)),
    `row_ttl_days` SimpleAggregateFunction(max, UInt16) CODEC(ZSTD(1))
)
ENGINE = AggregatingMergeTree
PARTITION BY toStartOfInterval(bucket, toIntervalDay(7), 'UTC')
ORDER BY (tenant, id, bucket)
TTL bucket + toIntervalDay(row_ttl_days)
SETTINGS index_granularity = 8192;

-- tsdb_tags
CREATE TABLE prometheus.tsdb_tags
(
    `id` UUID DEFAULT reinterpretAsUUID(sipHash128(metric_name, tenant, tags)),
    `metric_name` LowCardinality(String),
    `tenant` LowCardinality(String) CODEC(ZSTD(1)),
    `tags` Map(LowCardinality(String), String),
    `min_time` SimpleAggregateFunction(min, Nullable(DateTime64(3))),
    `max_time` SimpleAggregateFunction(max, Nullable(DateTime64(3))),
    `max_expiration` SimpleAggregateFunction(max, DateTime64(3))
)
ENGINE = AggregatingMergeTree
PRIMARY KEY (tenant, metric_name)
ORDER BY (tenant, metric_name, id, tags)
TTL max_expiration
SETTINGS index_granularity = 8192;
