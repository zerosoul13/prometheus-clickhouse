#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import prompb  # noqa: E402
from lib.common import ROOT, URLS, ensure_local_env, host_info, iso_now, json_write, load_versions, now_ms  # noqa: E402
from lib.http import clickhouse_json, parse_prom_text_metrics, parse_prom_text_value, prom_instant, request  # noqa: E402


DASHBOARD_UIDS = ["prometheus-clickhouse-health", "prometheus-clickhouse-exploration"]


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, passed: bool, details: Any = None) -> bool:
        self.items.append({"name": name, "passed": bool(passed), "details": details})
        return bool(passed)

    def run(self, name: str, func) -> Any:
        try:
            result = func()
            self.add(name, True, result)
            return result
        except Exception as exc:  # noqa: BLE001
            self.add(name, False, {"error": str(exc)})
            return None

    @property
    def failures(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item["passed"]]


def service_checks(checks: Checks) -> dict[str, Any]:
    endpoints = {
        "clickhouse": (URLS["clickhouse"] + "/ping", "Ok."),
        "squirreldb": (URLS["squirreldb"] + "/ready", None),
        "generator": (URLS["generator"] + "/healthz", None),
        "grafana": (URLS["grafana"] + "/api/health", None),
        "prometheus-backend": (URLS["prometheus_backend"] + "/-/ready", None),
        "prometheus-writer": (URLS["prometheus_writer"] + "/-/ready", None),
        "prometheus-reference": (URLS["prometheus_reference"] + "/-/ready", None),
    }
    results: dict[str, Any] = {}
    for name, (url, expected_body) in endpoints.items():
        try:
            response = request("GET", url, timeout=5.0)
            body_ok = expected_body is None or expected_body in response.text
            passed = response.status == 200 and body_ok
            detail = {"url": url, "status": response.status, "body": response.text[:160]}
            results[name] = detail
            checks.add(f"service:{name}", passed, detail)
        except Exception as exc:  # noqa: BLE001
            results[name] = {"url": url, "error": str(exc)}
            checks.add(f"service:{name}", False, results[name])
    return results


def wait_for_value(predicate, timeout: float = 45.0, interval: float = 0.5):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = predicate()
            if last:
                return last
        except Exception as exc:  # noqa: BLE001
            last = {"error": str(exc)}
        time.sleep(interval)
    return last


def extract_metric_value(text: str, name: str) -> float:
    value = parse_prom_text_value(text, name)
    return float(value) if value is not None else 0.0


def squirreldb_metrics() -> dict[str, float]:
    response = request("GET", URLS["squirreldb"] + "/metrics", timeout=15.0)
    if response.status != 200:
        raise RuntimeError(f"SquirrelDB metrics returned HTTP {response.status}")
    metrics = parse_prom_text_metrics(response.text)
    names = [
        "squirreldb_clickhouse_reachable_nodes",
        "squirreldb_clickhouse_ready_nodes",
        "squirreldb_clickhouse_wal_length",
        "squirreldb_clickhouse_flush_points_total",
        "squirreldb_clickhouse_flush_errors_total",
        "squirreldb_clickhouse_wal_dropped_points_total",
        "squirreldb_clickhouse_wal_backpressure_total",
    ]
    return {name: sum(value for _labels, value in metrics.get(name, [])) for name in names}


def frame_stats(frames: list[dict[str, Any]]) -> dict[str, Any]:
    values_found = 0
    non_null = 0
    for frame in frames:
        for column in frame.get("data", {}).get("values", []):
            values_found += len(column)
            non_null += sum(1 for value in column if value is not None)
    return {"frames": len(frames), "values": values_found, "non_null_values": non_null}


def verify_grafana_datasources(checks: Checks, env: dict[str, str]) -> dict[str, Any]:
    auth = (env["GRAFANA_ADMIN_USER"], env["GRAFANA_ADMIN_PASSWORD"])
    listing = request("GET", URLS["grafana"] + "/api/datasources", auth=auth, timeout=10.0)
    if listing.status != 200:
        raise RuntimeError(f"Grafana datasource listing returned HTTP {listing.status}: {listing.text[:300]}")
    configured = {item.get("uid"): item for item in listing.json()}
    results: dict[str, Any] = {"configured": sorted(uid for uid in configured if uid)}
    for uid, expected_type in (("prometheus", "prometheus"), ("clickhouse", "grafana-clickhouse-datasource")):
        response = request("GET", URLS["grafana"] + f"/api/datasources/uid/{uid}/health", auth=auth, timeout=20.0)
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            payload = {"raw": response.text[:300]}
        passed = response.status == 200 and payload.get("status") == "OK" and configured.get(uid, {}).get("type") == expected_type
        results[uid] = {"status_code": response.status, "health": payload, "type": configured.get(uid, {}).get("type")}
        checks.add(f"grafana:datasource:{uid}", passed, results[uid])
    return results


def verify_dashboards(checks: Checks, env: dict[str, str]) -> dict[str, Any]:
    auth = (env["GRAFANA_ADMIN_USER"], env["GRAFANA_ADMIN_PASSWORD"])
    search = request("GET", URLS["grafana"] + "/api/search?type=dash-db", auth=auth, timeout=10.0)
    if search.status != 200:
        raise RuntimeError(f"Grafana dashboard search returned HTTP {search.status}")
    found = {item.get("uid"): item for item in search.json()}
    results: dict[str, Any] = {}
    for uid in DASHBOARD_UIDS:
        dashboard_result: dict[str, Any] = {"provisioned": uid in found, "panels": []}
        results[uid] = dashboard_result
        checks.add(f"grafana:dashboard:{uid}:provisioned", uid in found, found.get(uid))
        if uid not in found:
            continue
        response = request("GET", URLS["grafana"] + f"/api/dashboards/uid/{uid}", auth=auth, timeout=15.0)
        if response.status != 200:
            checks.add(f"grafana:dashboard:{uid}:fetch", False, {"status": response.status, "body": response.text[:300]})
            continue
        dashboard = response.json().get("dashboard", {})
        dashboard_result["title"] = dashboard.get("title")
        panels = [panel for panel in dashboard.get("panels", []) if panel.get("type") != "row"]
        dashboard_result["panel_count"] = len(panels)
        checks.add(f"grafana:dashboard:{uid}:fetch", bool(panels), {"title": dashboard.get("title"), "panels": len(panels)})
        for panel in panels:
            panel_id = panel.get("id")
            panel_title = panel.get("title", f"panel-{panel_id}")
            targets = panel.get("targets", [])
            queries: list[dict[str, Any]] = []
            for index, target in enumerate(targets):
                query = {
                    key: target[key]
                    for key in ("expr", "legendFormat", "range", "instant", "format", "queryType", "rawSql", "editorMode")
                    if key in target
                }
                query.update(
                    {
                        "refId": target.get("refId", chr(65 + index)),
                        "datasource": target.get("datasource", panel.get("datasource")),
                        "intervalMs": 15000,
                        "maxDataPoints": 1000,
                    }
                )
                queries.append(query)
            body = {"queries": queries, "from": "now-30m", "to": "now"}
            deadline = time.time() + 75.0
            while True:
                query_response = request("POST", URLS["grafana"] + "/api/ds/query", json_body=body, auth=auth, timeout=45.0)
                if query_response.status != 200:
                    detail = {"panel_id": panel_id, "title": panel_title, "status": query_response.status, "body": query_response.text[:400]}
                    dashboard_result["panels"].append(detail)
                    checks.add(f"grafana:panel:{uid}:{panel_id}", False, detail)
                    target_results = None
                    break
                payload = query_response.json()
                target_results = []
                hard_error = False
                panel_ok = True
                for query in queries:
                    ref_id = query["refId"]
                    result = payload.get("results", {}).get(ref_id, {})
                    stats = frame_stats(result.get("frames", []))
                    target_ok = result.get("status") == 200 and not result.get("error") and stats["non_null_values"] > 0
                    if result.get("status") != 200 or result.get("error"):
                        hard_error = True
                    panel_ok = panel_ok and target_ok
                    target_results.append(
                        {
                            "ref_id": ref_id,
                            "status": result.get("status"),
                            "error": result.get("error"),
                            **stats,
                        }
                    )
                if panel_ok or hard_error or time.time() >= deadline:
                    break
                time.sleep(2.0)
            if target_results is None:
                continue
            detail = {"panel_id": panel_id, "title": panel_title, "type": panel.get("type"), "targets": target_results}
            dashboard_result["panels"].append(detail)
            checks.add(f"grafana:panel:{uid}:{panel_id}", panel_ok, detail)
    return results


def verify_write_read(checks: Checks, env: dict[str, str], run: str) -> dict[str, Any]:
    result: dict[str, Any] = {"run": run}
    timestamp_ms = now_ms()
    series = [({"__name__": "verify_probe_total", "verify_run": run}, [(timestamp_ms, 42.0)])]
    write_status, write_elapsed_ms, write_body = prompb.remote_write(
        URLS["prometheus_writer"] + "/api/v1/write", series, timeout=20.0
    )
    result["remote_write"] = {
        "url": URLS["prometheus_writer"] + "/api/v1/write",
        "status": write_status,
        "elapsed_ms": round(write_elapsed_ms, 2),
        "timestamp_ms": timestamp_ms,
    }
    checks.add("write:prometheus_remote_write_receiver", write_status in (200, 204), result["remote_write"])

    probe_expr = f'verify_probe_total{{verify_run="{run}"}}'
    sql = (
        "SELECT count() AS rows, max(d.value) AS max_value "
        "FROM prometheus.tsdb_data AS d "
        f"WHERE d.id IN (SELECT DISTINCT id FROM prometheus.tsdb_tags WHERE tags['verify_run'] = '{run}')"
    )

    def clickhouse_row() -> dict[str, Any] | None:
        payload = clickhouse_json(URLS["clickhouse"], sql, env["CLICKHOUSE_USER"], env["CLICKHOUSE_PASSWORD"], timeout=15.0)
        row = payload["data"][0]
        if int(row["rows"]) >= 1 and float(row["max_value"]) == 42.0:
            return {"rows": int(row["rows"]), "max_value": float(row["max_value"])}
        return None

    ch_result = wait_for_value(clickhouse_row, timeout=45.0, interval=0.5)
    result["clickhouse"] = ch_result if isinstance(ch_result, dict) and "rows" in ch_result else {"error": str(ch_result)}
    checks.add("write:clickhouse_row_present", isinstance(ch_result, dict) and ch_result.get("rows", 0) >= 1, result["clickhouse"])

    def backend_query() -> dict[str, Any] | None:
        data = prom_instant(URLS["prometheus_backend"], probe_expr, timeout=15.0)
        vector = data.get("result", [])
        if vector and float(vector[0]["value"][1]) == 42.0:
            return {"result_type": data.get("resultType"), "value": float(vector[0]["value"][1]), "labels": vector[0].get("metric", {})}
        return None

    backend_result = wait_for_value(backend_query, timeout=45.0, interval=0.5)
    result["backend_remote_read"] = backend_result if isinstance(backend_result, dict) and "value" in backend_result else {"error": str(backend_result)}
    checks.add(
        "read:prometheus_backend_remote_read",
        isinstance(backend_result, dict) and backend_result.get("value") == 42.0,
        result["backend_remote_read"],
    )

    writer_data = prom_instant(URLS["prometheus_writer"], probe_expr, timeout=15.0)
    writer_vector = writer_data.get("result", [])
    writer_ok = bool(writer_vector) and float(writer_vector[0]["value"][1]) == 42.0
    result["writer_local_query"] = {
        "value": float(writer_vector[0]["value"][1]) if writer_vector else None,
        "series": len(writer_vector),
    }
    checks.add("read:prometheus_writer_local_tsdb", writer_ok, result["writer_local_query"])

    query_url = URLS["squirreldb"] + "/api/v1/query?" + urllib.parse.urlencode({"query": probe_expr})
    squirreldb_response = request("GET", query_url, timeout=15.0)
    try:
        squirrel_payload = squirreldb_response.json()
    except Exception:  # noqa: BLE001
        squirrel_payload = {"raw": squirreldb_response.text[:300]}
    result["squirreldb_query"] = {
        "status": squirreldb_response.status,
        "payload": squirrel_payload,
    }
    squirreldb_ok = False
    if squirreldb_response.status == 200 and squirrel_payload.get("status") == "success":
        vectors = squirrel_payload.get("data", {}).get("result", [])
        squirreldb_ok = bool(vectors)
    checks.add("read:squirreldb_promql", squirreldb_ok, result["squirreldb_query"])
    return result


def verify_scrape_path(checks: Checks) -> dict[str, Any]:
    deadline = time.time() + 90.0
    result: list[dict[str, Any]] = []
    while time.time() < deadline:
        try:
            data = prom_instant(URLS["prometheus_backend"], "timestamp(demo_requests_total)", timeout=15.0)
            result = data.get("result", [])
        except Exception:  # noqa: BLE001
            result = []
        if result:
            break
        time.sleep(0.5)
    if not result:
        detail = {"series": 0, "latest_sample_timestamp": None, "age_seconds": None}
        checks.add("read:scrape_to_clickhouse_path", False, detail)
        return detail
    latest = max(float(item["value"][1]) for item in result)
    age = max(0.0, time.time() - latest)
    detail = {"series": len(result), "latest_sample_timestamp": latest, "age_seconds": round(age, 2)}
    checks.add("read:scrape_to_clickhouse_path", age <= 60.0, detail)
    return detail


def verify_squirreldb_health(checks: Checks, before: dict[str, float]) -> dict[str, Any]:
    after = squirreldb_metrics()
    flush_delta = after["squirreldb_clickhouse_flush_points_total"] - before["squirreldb_clickhouse_flush_points_total"]
    errors_delta = after["squirreldb_clickhouse_flush_errors_total"] - before["squirreldb_clickhouse_flush_errors_total"]
    dropped_delta = after["squirreldb_clickhouse_wal_dropped_points_total"] - before["squirreldb_clickhouse_wal_dropped_points_total"]
    result = {
        "before": before,
        "after": after,
        "flush_points_delta": flush_delta,
        "flush_errors_delta": errors_delta,
        "wal_dropped_delta": dropped_delta,
    }
    checks.add(
        "adapter:clickhouse_nodes_ready",
        after["squirreldb_clickhouse_ready_nodes"] >= 1 and after["squirreldb_clickhouse_reachable_nodes"] >= 1,
        {
            "ready_nodes": after["squirreldb_clickhouse_ready_nodes"],
            "reachable_nodes": after["squirreldb_clickhouse_reachable_nodes"],
        },
    )
    checks.add(
        "adapter:no_flush_errors_during_verify",
        errors_delta <= 0 and dropped_delta <= 0 and after["squirreldb_clickhouse_flush_errors_total"] == 0,
        {"flush_errors_total": after["squirreldb_clickhouse_flush_errors_total"], "flush_errors_delta": errors_delta, "wal_dropped_delta": dropped_delta},
    )
    checks.add("adapter:flush_progressed", flush_delta > 0, {"flush_points_delta": flush_delta})
    return result


def write_markdown(path: Path, payload: dict[str, Any]) -> None:
    summary = payload["summary"]
    lines = [
        "# Live stack verification",
        "",
        f"Generated {payload['generated_at']} for probe `{payload['probe']['run']}`.",
        "",
        f"**Summary:** {summary['passed']} passed, {summary['failed']} failed, {summary['total']} checks total.",
        "",
        "## Write and read proof",
        "",
        f"- Prometheus writer remote-write receiver accepted the probe with HTTP {payload['probe'].get('remote_write', {}).get('status')}.",
        f"- ClickHouse stored the probe: {payload['probe'].get('clickhouse')}.",
        f"- Prometheus backend returned the probe via remote_read -> SquirrelDB -> ClickHouse: {payload['probe'].get('backend_remote_read')}.",
        f"- Live scrape path check: {payload.get('scrape_path')}.",
        "",
        "## Grafana provisioned resources",
        "",
        f"- Datasource health: `{json.dumps(payload.get('datasources'), sort_keys=True)}`.",
        f"- Provisioned dashboards: {', '.join(sorted(payload.get('dashboards', {}).keys()))}.",
        "",
        "## Checks",
        "",
        "| Check | Result | Details |",
        "| --- | --- | --- |",
    ]
    for item in payload["checks"]:
        detail = json.dumps(item.get("details"), sort_keys=True)
        if len(detail) > 240:
            detail = detail[:237] + "..."
        lines.append(f"| `{item['name']}` | {'PASS' if item['passed'] else 'FAIL'} | `{detail.replace('|', '/')}` |")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the live ClickHouse-backed Prometheus stack and Grafana dashboards")
    parser.add_argument("--out", default="docs/evidence/verify-results.json")
    parser.add_argument("--markdown", default=None)
    parser.add_argument("--run-label", default=None)
    args = parser.parse_args()

    env = ensure_local_env()
    run = args.run_label or uuid.uuid4().hex[:10]
    started = time.time()
    checks = Checks()
    services = service_checks(checks)
    before_metrics = checks.run("adapter:metrics_before_probe", squirreldb_metrics) or {
        "squirreldb_clickhouse_reachable_nodes": 0.0,
        "squirreldb_clickhouse_ready_nodes": 0.0,
        "squirreldb_clickhouse_wal_length": 0.0,
        "squirreldb_clickhouse_flush_points_total": 0.0,
        "squirreldb_clickhouse_flush_errors_total": 0.0,
        "squirreldb_clickhouse_wal_dropped_points_total": 0.0,
        "squirreldb_clickhouse_wal_backpressure_total": 0.0,
    }
    probe = verify_write_read(checks, env, run)
    adapter = checks.run("adapter:post_probe_health", lambda: verify_squirreldb_health(checks, before_metrics)) or {}
    scrape_path = checks.run("read:scrape_path", lambda: verify_scrape_path(checks)) or {}
    datasources = checks.run("grafana:datasources", lambda: verify_grafana_datasources(checks, env)) or {}
    dashboards = checks.run("grafana:dashboards", lambda: verify_dashboards(checks, env)) or {}

    passed = sum(1 for item in checks.items if item["passed"])
    failed = len(checks.items) - passed
    payload = {
        "schema": 1,
        "generated_at": iso_now(),
        "run": run,
        "duration_seconds": round(time.time() - started, 2),
        "host": host_info(),
        "versions": load_versions(),
        "endpoints": URLS,
        "services": services,
        "probe": probe,
        "adapter": adapter,
        "scrape_path": scrape_path,
        "datasources": datasources,
        "dashboards": dashboards,
        "summary": {"total": len(checks.items), "passed": passed, "failed": failed},
        "checks": checks.items,
    }
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    json_write(out_path, payload)
    md_path = Path(args.markdown) if args.markdown else out_path.with_suffix(".md")
    if not md_path.is_absolute():
        md_path = ROOT / md_path
    write_markdown(md_path, payload)
    print(json.dumps({"summary": payload["summary"], "failed_checks": [item["name"] for item in checks.failures], "out": str(out_path)}, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
