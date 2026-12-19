#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from lib.common import URLS, ensure_local_env, host_info, iso_now, json_write, load_versions  # noqa: E402
from lib.http import clickhouse_json, parse_prom_text_metrics, parse_prom_text_value, prom_instant, prom_range, request  # noqa: E402


QUERY_MIX = [
    {"id": "rate_total", "kind": "instant", "expr": "sum(rate(bench_requests_total[1m]))"},
    {"id": "topk_workload", "kind": "instant", "expr": "topk(5, bench_workload_value)"},
    {"id": "histogram_p95", "kind": "instant", "expr": "histogram_quantile(0.95, sum by (le) (rate(bench_request_duration_seconds_bucket[1m])))"},
    {"id": "critical_avg", "kind": "instant", "expr": "avg by (service) (bench_workload_value{tier=\"critical\"})"},
    {"id": "label_matcher_sum", "kind": "instant", "expr": "sum by (shard) (bench_workload_value{service=~\"svc-0[0-4]\",shard=~\"1|2\"})"},
    {"id": "series_count", "kind": "instant", "expr": "count(bench_workload_value)"},
    {"id": "range_rate", "kind": "range", "expr": "sum(rate(bench_requests_total[1m]))", "range_seconds": 180, "step_seconds": 30},
]

SCENARIOS = [
    {
        "id": "baseline",
        "description": "Small 50-series workload with one query worker.",
        "generator_profile": "baseline",
        "series": 50,
        "duration_seconds": 15,
        "query_workers": 1,
        "budgets": {"min_flush_points_per_second": 500, "max_query_p95_ms": 1000, "max_query_error_rate": 0.01, "max_write_error_rate": 0.01},
    },
    {
        "id": "sustained_write",
        "description": "Steady 1,000-series scrape and remote-write workload.",
        "generator_profile": "sustained",
        "series": 1000,
        "duration_seconds": 15,
        "query_workers": 1,
        "budgets": {"min_flush_points_per_second": 800, "max_query_p95_ms": 1500, "max_query_error_rate": 0.01, "max_write_error_rate": 0.01},
    },
    {
        "id": "high_cardinality",
        "description": "3,000-series scrape and remote-write workload to stress label cardinality.",
        "generator_profile": "high_cardinality",
        "series": 3000,
        "duration_seconds": 15,
        "query_workers": 1,
        "budgets": {"min_flush_points_per_second": 1500, "max_query_p95_ms": 2000, "max_query_error_rate": 0.01, "max_write_error_rate": 0.01},
    },
    {
        "id": "concurrent_query_mix",
        "description": "1,000-series write load with eight concurrent query workers.",
        "generator_profile": "sustained",
        "series": 1000,
        "duration_seconds": 20,
        "query_workers": 8,
        "budgets": {"min_flush_points_per_second": 800, "max_query_p95_ms": 1500, "max_query_error_rate": 0.02, "max_write_error_rate": 0.01},
    },
    {
        "id": "short_soak",
        "description": "Thirty seconds of 500-series writes with four concurrent query workers.",
        "generator_profile": "soak",
        "series": 500,
        "duration_seconds": 30,
        "query_workers": 4,
        "budgets": {"min_flush_points_per_second": 700, "max_query_p95_ms": 1500, "max_query_error_rate": 0.01, "max_write_error_rate": 0.01},
    },
]


def parse_text_metrics(text: str) -> dict[str, float]:
    return {name: sum(value for _labels, value in rows) for name, rows in parse_prom_text_metrics(text).items()}


def get_metrics(url: str) -> dict[str, float]:
    response = request("GET", url, timeout=15.0)
    if response.status != 200:
        raise RuntimeError(f"GET {url} returned HTTP {response.status}")
    return parse_text_metrics(response.text)


def counter_snapshot() -> dict[str, float]:
    writer = get_metrics(URLS["prometheus_writer"] + "/metrics")
    squirrel = get_metrics(URLS["squirreldb"] + "/metrics")
    clickhouse = get_metrics(URLS["clickhouse_metrics"] + "/metrics")
    return {
        "remote_write_samples_total": writer.get("prometheus_remote_storage_samples_total", 0.0),
        "remote_write_failed_samples_total": writer.get("prometheus_remote_storage_samples_failed_total", 0.0),
        "remote_write_retried_samples_total": writer.get("prometheus_remote_storage_samples_retried_total", 0.0),
        "remote_write_bytes_total": writer.get("prometheus_remote_storage_bytes_total", 0.0),
        "remote_write_pending": writer.get("prometheus_remote_storage_samples_pending", 0.0),
        "flush_points_total": squirrel.get("squirreldb_clickhouse_flush_points_total", 0.0),
        "flush_errors_total": squirrel.get("squirreldb_clickhouse_flush_errors_total", 0.0),
        "wal_dropped_points_total": squirrel.get("squirreldb_clickhouse_wal_dropped_points_total", 0.0),
        "wal_backpressure_total": squirrel.get("squirreldb_clickhouse_wal_backpressure_total", 0.0),
        "wal_length": squirrel.get("squirreldb_clickhouse_wal_length", 0.0),
        "clickhouse_inserted_rows_total": clickhouse.get("ClickHouseProfileEvents_InsertedRows", 0.0),
        "clickhouse_inserted_bytes_total": clickhouse.get("ClickHouseProfileEvents_InsertedBytes", 0.0),
        "clickhouse_queries_total": clickhouse.get("ClickHouseProfileEvents_Query", 0.0),
        "clickhouse_memory_resident_bytes": clickhouse.get("ClickHouseAsyncMetrics_MemoryResident", 0.0),
    }


def storage_snapshot(env: dict[str, str]) -> dict[str, Any]:
    sql = (
        "SELECT sum(rows) AS rows, sum(bytes_on_disk) AS compressed_bytes, "
        "sum(data_uncompressed_bytes) AS uncompressed_bytes, count() AS parts "
        "FROM system.parts WHERE active AND database = 'prometheus' AND table = 'tsdb_data'"
    )
    row = clickhouse_json(URLS["clickhouse"], sql, env["CLICKHOUSE_USER"], env["CLICKHOUSE_PASSWORD"])["data"][0]
    rows = int(row["rows"] or 0)
    compressed = int(row["compressed_bytes"] or 0)
    uncompressed = int(row["uncompressed_bytes"] or 0)
    ratio = uncompressed / compressed if compressed > 0 else 0.0
    return {
        "active_parts": int(row["parts"] or 0),
        "rows": rows,
        "compressed_bytes": compressed,
        "uncompressed_bytes": uncompressed,
        "compression_ratio": round(ratio, 4),
    }


def native_resource_snapshot() -> dict[str, dict[str, float]] | None:
    try:
        response = request("GET", URLS["supervisor"] + "/procs", timeout=3.0)
        if response.status != 200:
            return None
        payload = response.json()
    except Exception:  # noqa: BLE001
        return None
    services: dict[str, dict[str, float]] = {}
    for name, item in payload.get("services", {}).items():
        if not item.get("alive"):
            continue
        services[name] = {
            "cpu_seconds": float(item.get("cpu_seconds") or 0.0),
            "rss_bytes": float(item.get("rss_bytes") or 0.0),
        }
    return services or None


def prometheus_resource_snapshot() -> dict[str, dict[str, float]] | None:
    try:
        cpu = prom_instant(URLS["prometheus_backend"], "sum by (job) (process_cpu_seconds_total)", timeout=5.0)
        rss = prom_instant(URLS["prometheus_backend"], "sum by (job) (process_resident_memory_bytes)", timeout=5.0)
    except Exception:  # noqa: BLE001
        return None
    services: dict[str, dict[str, float]] = {}
    for item in cpu.get("result", []):
        job = item.get("metric", {}).get("job")
        if job:
            services.setdefault(job, {"cpu_seconds": 0.0, "rss_bytes": 0.0})["cpu_seconds"] = float(item["value"][1])
    for item in rss.get("result", []):
        job = item.get("metric", {}).get("job")
        if job:
            services.setdefault(job, {"cpu_seconds": 0.0, "rss_bytes": 0.0})["rss_bytes"] = float(item["value"][1])
    return services or None


def resource_snapshot() -> dict[str, dict[str, float]]:
    snapshot = native_resource_snapshot()
    if snapshot is None:
        snapshot = prometheus_resource_snapshot()
    return snapshot or {}


class ResourceSampler:
    def __init__(self, interval: float = 1.0) -> None:
        self.interval = interval
        self.samples: list[dict[str, dict[str, float]]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            snapshot = resource_snapshot()
            if snapshot:
                self.samples.append(snapshot)
            self._stop.wait(self.interval)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> list[dict[str, dict[str, float]]]:
        self._stop.set()
        self._thread.join(timeout=5.0)
        return self.samples


def summarize_resources(samples: list[dict[str, dict[str, float]]], elapsed: float) -> dict[str, Any]:
    if not samples:
        return {"services": {}, "total_cpu_percent": None, "total_rss_bytes": None, "peak_total_rss_bytes": None}
    first = samples[0]
    last = samples[-1]
    service_names = sorted(set(first) | set(last))
    services: dict[str, Any] = {}
    total_cpu = 0.0
    total_rss = 0.0
    peak_total_rss = 0.0
    for name in service_names:
        start_cpu = float(first.get(name, {}).get("cpu_seconds", 0.0))
        end_cpu = float(last.get(name, {}).get("cpu_seconds", start_cpu))
        rss_values = [float(sample.get(name, {}).get("rss_bytes", 0.0)) for sample in samples if name in sample]
        rss_end = float(last.get(name, {}).get("rss_bytes", 0.0))
        cpu_percent = ((end_cpu - start_cpu) / elapsed * 100.0) if elapsed > 0 else 0.0
        peak_rss = max(rss_values) if rss_values else rss_end
        services[name] = {
            "cpu_percent": round(cpu_percent, 3),
            "rss_bytes": int(rss_end),
            "peak_rss_bytes": int(peak_rss),
        }
        total_cpu += cpu_percent
        total_rss += rss_end
        peak_total_rss += peak_rss
    return {
        "services": services,
        "total_cpu_percent": round(total_cpu, 3),
        "total_rss_bytes": int(total_rss),
        "peak_total_rss_bytes": int(peak_total_rss),
    }


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(quantile * len(ordered)))
    return float(ordered[min(rank - 1, len(ordered) - 1)])


def load_latency_summary(latencies_ms: list[float]) -> dict[str, Any]:
    if not latencies_ms:
        return {"count": 0, "min_ms": 0.0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0}
    return {
        "count": len(latencies_ms),
        "min_ms": round(min(latencies_ms), 3),
        "mean_ms": round(statistics.fmean(latencies_ms), 3),
        "p50_ms": round(percentile(latencies_ms, 0.50), 3),
        "p95_ms": round(percentile(latencies_ms, 0.95), 3),
        "p99_ms": round(percentile(latencies_ms, 0.99), 3),
        "max_ms": round(max(latencies_ms), 3),
    }


def run_query_mix(duration: float, workers: int, pause_seconds: float = 0.05) -> dict[str, Any]:
    stop = threading.Event()
    deadline = time.monotonic() + duration
    records: list[dict[str, Any]] = []
    lock = threading.Lock()

    def worker(worker_id: int) -> None:
        index = worker_id
        while not stop.is_set() and time.monotonic() < deadline:
            case = QUERY_MIX[index % len(QUERY_MIX)]
            index += 1
            started = time.perf_counter()
            ok = False
            error = None
            try:
                if case["kind"] == "instant":
                    prom_instant(URLS["prometheus_backend"], case["expr"], timeout=30.0)
                else:
                    now = time.time()
                    prom_range(
                        URLS["prometheus_backend"],
                        case["expr"],
                        now - float(case["range_seconds"]),
                        now,
                        float(case["step_seconds"]),
                        timeout=30.0,
                    )
                ok = True
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
            latency_ms = (time.perf_counter() - started) * 1000.0
            with lock:
                records.append({"query": case["id"], "kind": case["kind"], "latency_ms": latency_ms, "ok": ok, "error": error})
            if pause_seconds > 0:
                time.sleep(pause_seconds)

    threads = [threading.Thread(target=worker, args=(index,), daemon=True) for index in range(max(1, workers))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ok_records = [record for record in records if record["ok"]]
    errors = [record for record in records if not record["ok"]]
    per_query: dict[str, Any] = {}
    for case in QUERY_MIX:
        case_latencies = [record["latency_ms"] for record in ok_records if record["query"] == case["id"]]
        case_total = sum(1 for record in records if record["query"] == case["id"])
        case_summary = load_latency_summary(case_latencies)
        case_summary["total"] = case_total
        case_summary["errors"] = case_total - len(case_latencies)
        per_query[case["id"]] = case_summary
    total = len(records)
    return {
        "workers": max(1, workers),
        "duration_seconds": round(duration, 2),
        "total_queries": total,
        "successful_queries": len(ok_records),
        "failed_queries": len(errors),
        "error_rate": round(len(errors) / total, 6) if total else 0.0,
        "throughput_qps": round(total / duration, 3) if duration > 0 else 0.0,
        "latency_ms": load_latency_summary([record["latency_ms"] for record in ok_records]),
        "per_query": per_query,
        "sample_errors": [record["error"] for record in errors[:5]],
    }


def set_generator(profile: str, series: int) -> dict[str, Any]:
    return request("POST", URLS["generator"] + "/control", json_body={"profile": profile, "series": series}, timeout=10.0).json()


def wait_for_profile(profile: str, series: int, timeout: float = 45.0) -> dict[str, Any]:
    expected = 51 if profile == "live" else series + 70
    deadline = time.time() + timeout
    last: Any = None
    while time.time() < deadline:
        try:
            data = prom_instant(URLS["prometheus_backend"], "max(generator_target_series)", timeout=15.0)
            vector = data.get("result", [])
            if vector:
                value = float(vector[0]["value"][1])
                last = value
                if int(value) == expected:
                    scraped = 0.0
                    try:
                        scrape_data = prom_instant(URLS["prometheus_backend"], 'scrape_samples_scraped{job="generator"}', timeout=15.0)
                        if scrape_data.get("result"):
                            scraped = float(scrape_data["result"][0]["value"][1])
                    except Exception:  # noqa: BLE001
                        pass
                    return {
                        "observed_target_series": value,
                        "expected_target_series": expected,
                        "observed_scrape_samples": scraped,
                        "wait_seconds": round(timeout - (deadline - time.time()), 2),
                    }
        except Exception as exc:  # noqa: BLE001
            last = {"error": str(exc)}
        time.sleep(0.5)
    raise TimeoutError(f"generator profile {profile}/{series} did not reach the backend (expected {expected}, last {last})")


def run_scenario(scenario: dict[str, Any], env: dict[str, str], index: int, total: int) -> dict[str, Any]:
    print(f"[{index}/{total}] {scenario['id']}: warming up {scenario['generator_profile']} ({scenario['series']} series)", flush=True)
    set_generator(scenario["generator_profile"], scenario["series"])
    warmup = wait_for_profile(scenario["generator_profile"], scenario["series"])
    time.sleep(1.5)
    duration = float(scenario["duration_seconds"])
    print(
        f"[{index}/{total}] {scenario['id']}: measuring {duration:.0f}s with {scenario['query_workers']} query worker(s)",
        flush=True,
    )
    sampler = ResourceSampler()
    sampler.start()
    before = counter_snapshot()
    start = time.perf_counter()
    query_stats = run_query_mix(duration, int(scenario["query_workers"]))
    elapsed = time.perf_counter() - start
    after = counter_snapshot()
    resource_samples = sampler.stop()
    resources = summarize_resources(resource_samples, elapsed)
    storage = storage_snapshot(env)

    remote_write_samples = after["remote_write_samples_total"] - before["remote_write_samples_total"]
    failed_samples = after["remote_write_failed_samples_total"] - before["remote_write_failed_samples_total"]
    flush_points = after["flush_points_total"] - before["flush_points_total"]
    ch_inserted_rows = after["clickhouse_inserted_rows_total"] - before["clickhouse_inserted_rows_total"]
    ch_queries = after["clickhouse_queries_total"] - before["clickhouse_queries_total"]
    flush_errors = after["flush_errors_total"] - before["flush_errors_total"]
    wal_dropped = after["wal_dropped_points_total"] - before["wal_dropped_points_total"]
    write_error_rate = failed_samples / max(remote_write_samples + failed_samples, 1.0)
    budgets = scenario["budgets"]
    checks = {
        "flush_points_per_second": {
            "actual": round(flush_points / elapsed, 3) if elapsed else 0.0,
            "minimum": budgets["min_flush_points_per_second"],
            "passed": (flush_points / elapsed if elapsed else 0.0) >= budgets["min_flush_points_per_second"],
        },
        "query_p95_ms": {
            "actual": query_stats["latency_ms"]["p95_ms"],
            "maximum": budgets["max_query_p95_ms"],
            "passed": query_stats["latency_ms"]["p95_ms"] <= budgets["max_query_p95_ms"],
        },
        "query_error_rate": {
            "actual": query_stats["error_rate"],
            "maximum": budgets["max_query_error_rate"],
            "passed": query_stats["error_rate"] <= budgets["max_query_error_rate"],
        },
        "write_error_rate": {
            "actual": round(write_error_rate, 6),
            "maximum": budgets["max_write_error_rate"],
            "passed": write_error_rate <= budgets["max_write_error_rate"] and flush_errors <= 0 and wal_dropped <= 0,
        },
    }
    return {
        "id": scenario["id"],
        "description": scenario["description"],
        "generator_profile": scenario["generator_profile"],
        "configured_series": scenario["series"],
        "warmup": warmup,
        "duration_seconds": round(elapsed, 3),
        "query_workers": scenario["query_workers"],
        "write": {
            "generator_scraped_series": warmup.get("observed_scrape_samples"),
            "remote_write_samples": remote_write_samples,
            "remote_write_samples_per_second": round(remote_write_samples / elapsed, 3) if elapsed else 0.0,
            "remote_write_failed_samples": failed_samples,
            "remote_write_retried_samples": after["remote_write_retried_samples_total"] - before["remote_write_retried_samples_total"],
            "remote_write_bytes": after["remote_write_bytes_total"] - before["remote_write_bytes_total"],
            "remote_write_pending_end": after["remote_write_pending"],
            "flush_points": flush_points,
            "flush_points_per_second": round(flush_points / elapsed, 3) if elapsed else 0.0,
            "clickhouse_inserted_rows": ch_inserted_rows,
            "clickhouse_inserted_rows_per_second": round(ch_inserted_rows / elapsed, 3) if elapsed else 0.0,
            "clickhouse_queries": ch_queries,
            "flush_errors": flush_errors,
            "wal_dropped_points": wal_dropped,
            "wal_length_start": before["wal_length"],
            "wal_length_end": after["wal_length"],
            "write_error_rate": round(write_error_rate, 6),
        },
        "queries": query_stats,
        "resources": resources,
        "storage": storage,
        "budgets": budgets,
        "checks": checks,
        "passed": all(item["passed"] for item in checks.values()),
    }


def write_markdown(path: Path, payload: dict[str, Any]) -> None:
    summary = payload["summary"]
    lines = [
        "# Benchmark results",
        "",
        f"Generated {payload['generated_at']} for run `{payload['run']}` on `{payload['host']['hostname']}` ({payload['host']['cpu_model']}, {payload['host']['logical_cpus']} logical CPUs, {payload['host']['memory_total_bytes']} bytes RAM).",
        "",
        f"**Summary:** {summary['passed']} passed, {summary['failed']} failed out of {summary['total']} scenarios.",
        "",
        "## Method",
        "",
        "- The generator exposes synthetic series over HTTP.",
        "- The pinned Prometheus writer scrapes the generator every 2 seconds and forwards samples with `remote_write` to pinned SquirrelDB, which flushes batches into pinned ClickHouse.",
        "- Query workers issue a fixed PromQL mix (instant selectors, `rate`, `topk`, classic histogram quantiles, label matchers, aggregations, and a range query) through the Prometheus backend, which reads from SquirrelDB via `remote_read`.",
        "- Write throughput uses Prometheus remote-write, SquirrelDB flush, and ClickHouse insert counters measured before and after each scenario window. Those counters include the stack's own scrape targets (Prometheus, SquirrelDB, ClickHouse, Grafana) as well as the synthetic generator workload, so the totals are higher than the configured synthetic series alone. The ClickHouse insert counter covers every table written by SquirrelDB.",
        "- Resource figures come from the native supervisor process table (`/proc` CPU seconds and RSS) sampled every second.",
        "- Storage and compression come from `system.parts` for `prometheus.tsdb_data` after each scenario and are cumulative across the benchmark run.",
        "",
        "## Scenario summary",
        "",
        "| Scenario | Synthetic / scraped series | Window | Remote write samples/s | Flush points/s | ClickHouse rows/s | Query QPS | Query p50 / p95 / p99 (ms) | Write err | Query err | Total CPU % | Total RSS | Compression | Budget |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for scenario in payload["scenarios"]:
        write = scenario["write"]
        queries = scenario["queries"]
        latency = queries["latency_ms"]
        resources = scenario["resources"]
        storage = scenario["storage"]
        lines.append(
            "| {id} | {series} / {scraped:.0f} | {duration:.0f}s | {rws:.1f} | {fps:.1f} | {crs:.1f} | {qps:.1f} | {p50:.1f} / {p95:.1f} / {p99:.1f} | {werr:.4%} | {qerr:.4%} | {cpu:.1f} | {rss:.1f} MiB | {ratio:.2f}x | {status} |".format(
                id=scenario["id"],
                series=scenario["configured_series"],
                scraped=write.get("generator_scraped_series") or 0.0,
                duration=scenario["duration_seconds"],
                rws=write["remote_write_samples_per_second"],
                fps=write["flush_points_per_second"],
                crs=write["clickhouse_inserted_rows_per_second"],
                qps=queries["throughput_qps"],
                p50=latency["p50_ms"],
                p95=latency["p95_ms"],
                p99=latency["p99_ms"],
                werr=write["write_error_rate"],
                qerr=queries["error_rate"],
                cpu=resources["total_cpu_percent"] or 0.0,
                rss=(resources["total_rss_bytes"] or 0) / (1024 * 1024),
                ratio=storage["compression_ratio"],
                status="PASS" if scenario["passed"] else "FAIL",
            )
        )
    lines.extend(["", "## Budget checks", ""])
    for scenario in payload["scenarios"]:
        lines.append(f"### `{scenario['id']}`")
        lines.append("")
        for name, check in scenario["checks"].items():
            limit = check.get("minimum", check.get("maximum"))
            lines.append(f"- `{name}`: actual `{check['actual']}`, limit `{limit}` -> {'PASS' if check['passed'] else 'FAIL'}.")
        lines.append("")
    lines.extend(
        [
            "## Environment and limits",
            "",
            f"- Host: `{payload['host']['cpu_model']}` with {payload['host']['logical_cpus']} logical CPUs and {payload['host']['memory_total_bytes']} bytes RAM; load average at collection was `{payload['host']['loadavg']}`.",
            f"- Pinned images and native artifacts: `versions.json` (ClickHouse {payload['versions']['images']['clickhouse']['version']}, Prometheus {payload['versions']['images']['prometheus']['version']}, Grafana {payload['versions']['images']['grafana']['version']}, SquirrelDB {payload['versions']['images']['squirreldb']['version']}).",
            "- These numbers come from the native pinned-binary stack on a shared 16-core host, not from Talos or Docker Compose. Host load from other processes can affect latency and CPU figures.",
            "- The synthetic generator emits simple gauges, counters, and classic histograms; native histograms, exemplars, and staleness markers are not exercised by this harness.",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run reproducible load tests against the ClickHouse-backed Prometheus stack")
    parser.add_argument("--out", default="bench/results/latest.json")
    parser.add_argument("--markdown", default=None)
    parser.add_argument("--run-label", default=None)
    parser.add_argument("--scenarios", default=None, help="Comma-separated scenario ids to run")
    parser.add_argument("--duration-scale", type=float, default=1.0)
    parser.add_argument("--no-reset", action="store_true")
    args = parser.parse_args()

    env = ensure_local_env()
    run = args.run_label or uuid.uuid4().hex[:10]
    selected = SCENARIOS
    if args.scenarios:
        wanted = {item.strip() for item in args.scenarios.split(",") if item.strip()}
        selected = [scenario for scenario in SCENARIOS if scenario["id"] in wanted]
        if len(selected) != len(wanted):
            print(f"unknown scenario id in {sorted(wanted)}", file=sys.stderr)
            return 2
    for scenario in selected:
        scenario["duration_seconds"] = max(2, round(float(scenario["duration_seconds"]) * args.duration_scale, 1))

    started = time.time()
    results: list[dict[str, Any]] = []
    try:
        for index, scenario in enumerate(selected, start=1):
            results.append(run_scenario(scenario, env, index, len(selected)))
    finally:
        if not args.no_reset:
            try:
                set_generator("live", 0)
            except Exception as exc:  # noqa: BLE001
                print(f"warning: failed to reset generator to live: {exc}", file=sys.stderr)

    passed = sum(1 for scenario in results if scenario["passed"])
    failed = len(results) - passed
    payload = {
        "schema": 1,
        "generated_at": iso_now(),
        "run": run,
        "duration_seconds": round(time.time() - started, 2),
        "host": host_info(),
        "versions": load_versions(),
        "methodology": {
            "write_path": "generator -> Prometheus writer scrape (2s) -> remote_write -> SquirrelDB -> ClickHouse",
            "read_path": "query workers -> Prometheus backend -> remote_read -> SquirrelDB -> ClickHouse",
            "query_mix": QUERY_MIX,
            "resource_sampling": "native supervisor /procs sampled every 1s; Prometheus process metrics fallback",
        },
        "summary": {"total": len(results), "passed": passed, "failed": failed},
        "scenarios": results,
    }
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    json_write(out_path, payload)
    md_path = Path(args.markdown) if args.markdown else out_path.with_suffix(".md")
    if not md_path.is_absolute():
        md_path = ROOT / md_path
    write_markdown(md_path, payload)
    print(json.dumps({"summary": payload["summary"], "out": str(out_path), "markdown": str(md_path)}, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
