#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


PROFILE_DEFAULT_SERIES = {
    "live": 51,
    "baseline": 50,
    "sustained": 1000,
    "high_cardinality": 3000,
    "soak": 500,
}

STATE_LOCK = threading.Lock()
STATE: dict[str, Any] = {
    "profile": os.environ.get("GENERATOR_PROFILE", "live"),
    "series": int(os.environ.get("GENERATOR_SERIES", "0") or 0),
    "started_at": time.time(),
    "generation": 1,
    "scrapes": 0,
}
if STATE["series"] <= 0:
    STATE["series"] = PROFILE_DEFAULT_SERIES.get(STATE["profile"], 51)


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _fmt_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    body = ",".join(f'{key}="{_escape_label(str(value))}"' for key, value in labels.items())
    return "{" + body + "}"


def _emit(lines: list[str], name: str, labels: dict[str, str], value: float) -> None:
    if not math.isfinite(value):
        return
    lines.append(f"{name}{_fmt_labels(labels)} {value:.12g}")


def render_live(elapsed: float, scrapes: int) -> str:
    lines = [
        "# HELP demo_requests_total Synthetic request counter for the ClickHouse-backed Prometheus demo.",
        "# TYPE demo_requests_total counter",
    ]
    services = ["checkout", "catalog", "payments"]
    methods = ["GET", "POST"]
    statuses = ["200", "500"]
    for service_index, service in enumerate(services):
        for method_index, method in enumerate(methods):
            for status_index, status in enumerate(statuses):
                rate = 3.5 + service_index * 2.0 + method_index * 0.7 + status_index * 0.05
                value = 1000.0 + int(elapsed * rate) + (service_index * 100 + method_index * 10 + status_index)
                _emit(lines, "demo_requests_total", {"service": service, "method": method, "status": status}, value)
    lines.extend([
        "# HELP demo_request_duration_seconds Synthetic request duration histogram.",
        "# TYPE demo_request_duration_seconds histogram",
    ])
    bucket_bounds = [0.05, 0.1, 0.25, 0.5, 1.0, 2.5]
    for service_index, service in enumerate(services):
        total = max(1, int(elapsed * (7.0 + service_index * 2.0)) + 20)
        running = 0
        for bucket_index, bound in enumerate(bucket_bounds):
            share = 0.55 + bucket_index * 0.07
            running = min(total, int(total * min(share, 0.995)))
            _emit(lines, "demo_request_duration_seconds_bucket", {"service": service, "le": f"{bound:g}"}, float(running))
        _emit(lines, "demo_request_duration_seconds_bucket", {"service": service, "le": "+Inf"}, float(total))
        _emit(lines, "demo_request_duration_seconds_sum", {"service": service}, total * (0.11 + service_index * 0.02) + elapsed * 0.01)
        _emit(lines, "demo_request_duration_seconds_count", {"service": service}, float(total))
    lines.extend([
        "# HELP demo_queue_depth Synthetic queue depth gauge.",
        "# TYPE demo_queue_depth gauge",
    ])
    for service_index, service in enumerate(services):
        for region_index, region in enumerate(["us-east", "eu-west"]):
            value = 25.0 + service_index * 11.0 + region_index * 7.0 + 8.0 * math.sin(elapsed / 9.0 + service_index)
            _emit(lines, "demo_queue_depth", {"service": service, "region": region}, value)
    lines.extend([
        "# HELP demo_memory_bytes Synthetic resident memory gauge.",
        "# TYPE demo_memory_bytes gauge",
    ])
    for service_index, service in enumerate(services):
        value = (120.0 + service_index * 45.0) * 1024 * 1024 + 2e6 * math.sin(elapsed / 20.0 + service_index)
        _emit(lines, "demo_memory_bytes", {"service": service}, value)
    lines.extend([
        "# HELP demo_up Synthetic service availability gauge.",
        "# TYPE demo_up gauge",
    ])
    for service in services:
        _emit(lines, "demo_up", {"service": service}, 1.0)
    return "\n".join(lines) + "\n"


def render_bench(elapsed: float, series_count: int, scrapes: int) -> str:
    lines = [
        "# HELP bench_workload_value Synthetic gauge workload for backend load tests.",
        "# TYPE bench_workload_value gauge",
    ]
    for index in range(series_count):
        service = f"svc-{index % 20:02d}"
        shard = str(index % 10)
        tier = "critical" if index % 5 == 0 else "standard"
        value = 100.0 + index * 0.125 + 12.0 * math.sin(elapsed / 12.0 + index / 11.0)
        _emit(lines, "bench_workload_value", {"series": str(index), "service": service, "shard": shard, "tier": tier}, value)
    lines.extend([
        "# HELP bench_requests_total Synthetic monotonic request counter for rate queries.",
        "# TYPE bench_requests_total counter",
    ])
    for service_index in range(20):
        service = f"svc-{service_index:02d}"
        value = 500.0 + elapsed * (8.0 + service_index * 0.4) + service_index
        _emit(lines, "bench_requests_total", {"service": service}, value)
    lines.extend([
        "# HELP bench_request_duration_seconds Synthetic classic histogram for quantile queries.",
        "# TYPE bench_request_duration_seconds histogram",
    ])
    bucket_bounds = [0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0]
    for service_index in range(5):
        service = f"svc-{service_index:02d}"
        total = max(1, int(elapsed * (10.0 + service_index * 2.0)) + 50)
        for bucket_index, bound in enumerate(bucket_bounds):
            value = min(total, int(total * min(0.55 + bucket_index * 0.065, 0.995)))
            _emit(lines, "bench_request_duration_seconds_bucket", {"service": service, "le": f"{bound:g}"}, float(value))
        _emit(lines, "bench_request_duration_seconds_bucket", {"service": service, "le": "+Inf"}, float(total))
        _emit(lines, "bench_request_duration_seconds_sum", {"service": service}, total * (0.14 + service_index * 0.015))
        _emit(lines, "bench_request_duration_seconds_count", {"service": service}, float(total))
    return "\n".join(lines) + "\n"


def render_metrics() -> str:
    with STATE_LOCK:
        profile = str(STATE["profile"])
        series_count = int(STATE["series"])
        started_at = float(STATE["started_at"])
        scrapes = int(STATE["scrapes"]) + 1
        STATE["scrapes"] = scrapes
        generation = int(STATE["generation"])
    elapsed = max(0.0, time.time() - started_at)
    if profile == "live":
        body = render_live(elapsed, scrapes)
        emitted = 51
    else:
        body = render_bench(elapsed, series_count, scrapes)
        emitted = series_count + 20 + 5 * 10
    extra = [
        "# HELP generator_scrapes_total Number of times this generator served /metrics.",
        "# TYPE generator_scrapes_total counter",
        f"generator_scrapes_total {scrapes}",
        "# HELP generator_uptime_seconds Seconds since the generator profile was last reset.",
        "# TYPE generator_uptime_seconds gauge",
        f"generator_uptime_seconds {elapsed:.6f}",
        "# HELP generator_target_series Configured synthetic series count for the active profile.",
        "# TYPE generator_target_series gauge",
        f"generator_target_series {emitted}",
        "# HELP generator_generation Counter incremented on every profile change.",
        "# TYPE generator_generation counter",
        f"generator_generation {generation}",
    ]
    return body + "\n".join(extra) + "\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "prometheus-clickhouse-generator/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            with STATE_LOCK:
                payload = {"status": "ok", "profile": STATE["profile"], "series": STATE["series"]}
            self._send(200, json.dumps(payload).encode("utf-8"), "application/json")
            return
        if path == "/control":
            with STATE_LOCK:
                payload = dict(STATE)
                payload["elapsed_seconds"] = max(0.0, time.time() - float(STATE["started_at"]))
            self._send(200, json.dumps(payload).encode("utf-8"), "application/json")
            return
        if path in ("/metrics", "/"):
            self._send(200, render_metrics().encode("utf-8"), "text/plain; version=0.0.4; charset=utf-8")
            return
        self._send(404, b"not found\n", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path != "/control":
            self._send(404, b"not found\n", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, b"invalid json\n", "text/plain; charset=utf-8")
            return
        with STATE_LOCK:
            profile = str(payload.get("profile", STATE["profile"]))
            default_series = PROFILE_DEFAULT_SERIES.get(profile, 50)
            series = int(payload.get("series", default_series))
            if series < 0 or series > 100000:
                self._send(400, b"series must be between 0 and 100000\n", "text/plain; charset=utf-8")
                return
            STATE["profile"] = profile
            STATE["series"] = series
            STATE["started_at"] = time.time()
            STATE["scrapes"] = 0
            STATE["generation"] = int(STATE["generation"]) + 1
            response = dict(STATE)
        self._send(200, json.dumps(response).encode("utf-8"), "application/json")


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic Prometheus metrics generator")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True

    def shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    print(f"generator listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

