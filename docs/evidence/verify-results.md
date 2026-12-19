# Live stack verification

Generated 2026-12-19T22:28:40Z for probe `1a7ced3ff5`.

**Summary:** 52 passed, 0 failed, 52 checks total.

## Write and read proof

- Prometheus writer remote-write receiver accepted the probe with HTTP 204.
- ClickHouse stored the probe: {'rows': 1, 'max_value': 42.0}.
- Prometheus backend returned the probe via remote_read -> SquirrelDB -> ClickHouse: {'result_type': 'vector', 'value': 42.0, 'labels': {'__name__': 'verify_probe_total', 'verify_run': '1a7ced3ff5'}}.
- Live scrape path check: {'series': 12, 'latest_sample_timestamp': 1797719317.091, 'age_seconds': 2.35}.

## Grafana provisioned resources

- Datasource health: `{"clickhouse": {"health": {"message": "Data source is working", "status": "OK"}, "status_code": 200, "type": "grafana-clickhouse-datasource"}, "configured": ["clickhouse", "prometheus"], "prometheus": {"health": {"details": {"application": "Prometheus", "features": {"rulerApiEnabled": false}}, "message": "Successfully queried the Prometheus API.", "status": "OK"}, "status_code": 200, "type": "prometheus"}}`.
- Provisioned dashboards: prometheus-clickhouse-exploration, prometheus-clickhouse-health.

## Checks

| Check | Result | Details |
| --- | --- | --- |
| `service:clickhouse` | PASS | `{"body": "Ok.\n", "status": 200, "url": "http://127.0.0.1:8123/ping"}` |
| `service:squirreldb` | PASS | `{"body": "Ready\n", "status": 200, "url": "http://127.0.0.1:9201/ready"}` |
| `service:generator` | PASS | `{"body": "{\"status\": \"ok\", \"profile\": \"live\", \"series\": 0}", "status": 200, "url": "http://127.0.0.1:18090/healthz"}` |
| `service:grafana` | PASS | `{"body": "{\n  \"database\": \"ok\",\n  \"version\": \"13.4.0\",\n  \"commit\": \"e360c799eda31299e1a21c9c4054af28750ded35\"\n}", "status": 200, "url": "http://127.0.0.1:13300/api/health"}` |
| `service:prometheus-backend` | PASS | `{"body": "Prometheus Server is Ready.\n", "status": 200, "url": "http://127.0.0.1:19090/-/ready"}` |
| `service:prometheus-writer` | PASS | `{"body": "Prometheus Server is Ready.\n", "status": 200, "url": "http://127.0.0.1:19091/-/ready"}` |
| `service:prometheus-reference` | PASS | `{"body": "Prometheus Server is Ready.\n", "status": 200, "url": "http://127.0.0.1:19092/-/ready"}` |
| `adapter:metrics_before_probe` | PASS | `{"squirreldb_clickhouse_flush_errors_total": 0.0, "squirreldb_clickhouse_flush_points_total": 486190.0, "squirreldb_clickhouse_reachable_nodes": 1.0, "squirreldb_clickhouse_ready_nodes": 1.0, "squirreldb_clickhouse_wal_backpressure_total...` |
| `write:prometheus_remote_write_receiver` | PASS | `{"elapsed_ms": 0.73, "status": 204, "timestamp_ms": 1797719317855, "url": "http://127.0.0.1:19091/api/v1/write"}` |
| `write:clickhouse_row_present` | PASS | `{"max_value": 42.0, "rows": 1}` |
| `read:prometheus_backend_remote_read` | PASS | `{"labels": {"__name__": "verify_probe_total", "verify_run": "1a7ced3ff5"}, "result_type": "vector", "value": 42.0}` |
| `read:prometheus_writer_local_tsdb` | PASS | `{"series": 1, "value": 42.0}` |
| `read:squirreldb_promql` | PASS | `{"payload": {"data": {"result": [{"metric": {"__name__": "verify_probe_total", "verify_run": "1a7ced3ff5"}, "value": [1797719319.4, "42"]}], "resultType": "vector"}, "status": "success"}, "status": 200}` |
| `adapter:clickhouse_nodes_ready` | PASS | `{"reachable_nodes": 1.0, "ready_nodes": 1.0}` |
| `adapter:no_flush_errors_during_verify` | PASS | `{"flush_errors_delta": 0.0, "flush_errors_total": 0.0, "wal_dropped_delta": 0.0}` |
| `adapter:flush_progressed` | PASS | `{"flush_points_delta": 237.0}` |
| `adapter:post_probe_health` | PASS | `{"after": {"squirreldb_clickhouse_flush_errors_total": 0.0, "squirreldb_clickhouse_flush_points_total": 486427.0, "squirreldb_clickhouse_reachable_nodes": 1.0, "squirreldb_clickhouse_ready_nodes": 1.0, "squirreldb_clickhouse_wal_backpres...` |
| `read:scrape_to_clickhouse_path` | PASS | `{"age_seconds": 2.35, "latest_sample_timestamp": 1797719317.091, "series": 12}` |
| `read:scrape_path` | PASS | `{"age_seconds": 2.35, "latest_sample_timestamp": 1797719317.091, "series": 12}` |
| `grafana:datasource:prometheus` | PASS | `{"health": {"details": {"application": "Prometheus", "features": {"rulerApiEnabled": false}}, "message": "Successfully queried the Prometheus API.", "status": "OK"}, "status_code": 200, "type": "prometheus"}` |
| `grafana:datasource:clickhouse` | PASS | `{"health": {"message": "Data source is working", "status": "OK"}, "status_code": 200, "type": "grafana-clickhouse-datasource"}` |
| `grafana:datasources` | PASS | `{"clickhouse": {"health": {"message": "Data source is working", "status": "OK"}, "status_code": 200, "type": "grafana-clickhouse-datasource"}, "configured": ["clickhouse", "prometheus"], "prometheus": {"health": {"details": {"application...` |
| `grafana:dashboard:prometheus-clickhouse-health:provisioned` | PASS | `{"folderId": 4211173126144000, "folderTitle": "Prometheus ClickHouse", "folderUid": "dg7sajltptfcwb", "folderUrl": "/dashboards/f/dg7sajltptfcwb/prometheus-clickhouse", "id": 4211173241507840, "isDeleted": false, "isStarred": false, "org...` |
| `grafana:dashboard:prometheus-clickhouse-health:fetch` | PASS | `{"panels": 16, "title": "Prometheus + ClickHouse Backend Health"}` |
| `grafana:panel:prometheus-clickhouse-health:1` | PASS | `{"panel_id": 1, "targets": [{"error": null, "frames": 6, "non_null_values": 12, "ref_id": "A", "status": 200, "values": 12}], "title": "Service Up", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:2` | PASS | `{"panel_id": 2, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "Demo Request Rate", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:3` | PASS | `{"panel_id": 3, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "Generator Target Series", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:4` | PASS | `{"panel_id": 4, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "Active Series", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:5` | PASS | `{"panel_id": 5, "targets": [{"error": null, "frames": 1, "non_null_values": 56, "ref_id": "A", "status": 200, "values": 56}, {"error": null, "frames": 1, "non_null_values": 56, "ref_id": "B", "status": 200, "values": 56}, {"error": null,...` |
| `grafana:panel:prometheus-clickhouse-health:6` | PASS | `{"panel_id": 6, "targets": [{"error": null, "frames": 1, "non_null_values": 58, "ref_id": "A", "status": 200, "values": 58}, {"error": null, "frames": 1, "non_null_values": 56, "ref_id": "B", "status": 200, "values": 56}, {"error": null,...` |
| `grafana:panel:prometheus-clickhouse-health:7` | PASS | `{"panel_id": 7, "targets": [{"error": null, "frames": 1, "non_null_values": 54, "ref_id": "A", "status": 200, "values": 54}, {"error": null, "frames": 1, "non_null_values": 54, "ref_id": "B", "status": 200, "values": 54}, {"error": null,...` |
| `grafana:panel:prometheus-clickhouse-health:8` | PASS | `{"panel_id": 8, "targets": [{"error": null, "frames": 1, "non_null_values": 54, "ref_id": "A", "status": 200, "values": 54}, {"error": null, "frames": 1, "non_null_values": 54, "ref_id": "B", "status": 200, "values": 54}], "title": "Remo...` |
| `grafana:panel:prometheus-clickhouse-health:9` | PASS | `{"panel_id": 9, "targets": [{"error": null, "frames": 4, "non_null_values": 222, "ref_id": "A", "status": 200, "values": 222}], "title": "Process CPU by Job", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-health:10` | PASS | `{"panel_id": 10, "targets": [{"error": null, "frames": 4, "non_null_values": 230, "ref_id": "A", "status": 200, "values": 230}], "title": "Process RSS by Job", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-health:11` | PASS | `{"panel_id": 11, "targets": [{"error": null, "frames": 1, "non_null_values": 56, "ref_id": "A", "status": 200, "values": 56}], "title": "ClickHouse Memory", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-health:12` | PASS | `{"panel_id": 12, "targets": [{"error": null, "frames": 1, "non_null_values": 56, "ref_id": "A", "status": 200, "values": 56}], "title": "ClickHouse Disk Used", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-health:13` | PASS | `{"panel_id": 13, "targets": [{"error": null, "frames": 1, "non_null_values": 56, "ref_id": "A", "status": 200, "values": 56}], "title": "ClickHouse Table Compression Ratio", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-health:14` | PASS | `{"panel_id": 14, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "SquirrelDB ClickHouse Ready Nodes", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:15` | PASS | `{"panel_id": 15, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "SquirrelDB ClickHouse Reachable Nodes", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-health:16` | PASS | `{"panel_id": 16, "targets": [{"error": null, "frames": 1, "non_null_values": 2, "ref_id": "A", "status": 200, "values": 2}], "title": "SquirrelDB Flush Errors (5m)", "type": "stat"}` |
| `grafana:dashboard:prometheus-clickhouse-exploration:provisioned` | PASS | `{"folderId": 4211173126144000, "folderTitle": "Prometheus ClickHouse", "folderUid": "dg7sajltptfcwb", "folderUrl": "/dashboards/f/dg7sajltptfcwb/prometheus-clickhouse", "id": 4211173337976832, "isDeleted": false, "isStarred": false, "org...` |
| `grafana:dashboard:prometheus-clickhouse-exploration:fetch` | PASS | `{"panels": 9, "title": "ClickHouse Stored Metrics Exploration"}` |
| `grafana:panel:prometheus-clickhouse-exploration:1` | PASS | `{"panel_id": 1, "targets": [{"error": null, "frames": 1, "non_null_values": 1, "ref_id": "A", "status": 200, "values": 1}], "title": "Total Series", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-exploration:2` | PASS | `{"panel_id": 2, "targets": [{"error": null, "frames": 1, "non_null_values": 1, "ref_id": "A", "status": 200, "values": 1}], "title": "Total Samples", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-exploration:3` | PASS | `{"panel_id": 3, "targets": [{"error": null, "frames": 1, "non_null_values": 1, "ref_id": "A", "status": 200, "values": 1}], "title": "Metrics Tracked", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-exploration:4` | PASS | `{"panel_id": 4, "targets": [{"error": null, "frames": 1, "non_null_values": 1, "ref_id": "A", "status": 200, "values": 1}], "title": "Samples Table Size (Compressed)", "type": "stat"}` |
| `grafana:panel:prometheus-clickhouse-exploration:5` | PASS | `{"panel_id": 5, "targets": [{"error": null, "frames": 1, "non_null_values": 80, "ref_id": "A", "status": 200, "values": 80}], "title": "Top Metrics by Cardinality", "type": "table"}` |
| `grafana:panel:prometheus-clickhouse-exploration:6` | PASS | `{"panel_id": 6, "targets": [{"error": null, "frames": 1, "non_null_values": 127, "ref_id": "A", "status": 200, "values": 144}], "title": "Samples per Metric Over Time", "type": "timeseries"}` |
| `grafana:panel:prometheus-clickhouse-exploration:7` | PASS | `{"panel_id": 7, "targets": [{"error": null, "frames": 1, "non_null_values": 15, "ref_id": "A", "status": 200, "values": 15}], "title": "ClickHouse Table Sizes", "type": "table"}` |
| `grafana:panel:prometheus-clickhouse-exploration:8` | PASS | `{"panel_id": 8, "targets": [{"error": null, "frames": 1, "non_null_values": 60, "ref_id": "A", "status": 200, "values": 60}], "title": "Recent Series", "type": "table"}` |
| `grafana:panel:prometheus-clickhouse-exploration:9` | PASS | `{"panel_id": 9, "targets": [{"error": null, "frames": 1, "non_null_values": 28, "ref_id": "A", "status": 200, "values": 28}], "title": "Samples Stored per Minute", "type": "timeseries"}` |
| `grafana:dashboards` | PASS | `{"prometheus-clickhouse-exploration": {"panel_count": 9, "panels": [{"panel_id": 1, "targets": [{"error": null, "frames": 1, "non_null_values": 1, "ref_id": "A", "status": 200, "values": 1}], "title": "Total Series", "type": "stat"}, {"p...` |
