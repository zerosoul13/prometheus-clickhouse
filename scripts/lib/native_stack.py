from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .common import (
    ROOT,
    RUNTIME,
    URLS,
    WORK,
    env_with_local,
    iso_now,
    pid_alive,
    process_cmdline,
    read_pid,
    stop_process,
    wait_for,
    write_pid,
)
from .http import request

NATIVE_SERVICES = [
    "clickhouse",
    "squirreldb",
    "generator",
    "grafana",
    "prometheus-backend",
    "prometheus-writer",
    "prometheus-reference",
]
HEALTH_URLS = {
    "clickhouse": URLS["clickhouse"] + "/ping",
    "squirreldb": URLS["squirreldb"] + "/ready",
    "generator": URLS["generator"] + "/healthz",
    "grafana": URLS["grafana"] + "/api/health",
    "prometheus-backend": URLS["prometheus_backend"] + "/-/ready",
    "prometheus-writer": URLS["prometheus_writer"] + "/-/ready",
    "prometheus-reference": URLS["prometheus_reference"] + "/-/ready",
}


def log(message: str) -> None:
    print(f"[{iso_now()}] [native] {message}", flush=True)


def log_tail(path: Path, lines: int = 40) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])
    except OSError:
        return "(no log)"


def check_binary(path: Path, name: str) -> str:
    if path.exists() and os.access(path, os.X_OK):
        return str(path)
    raise RuntimeError(f"missing native binary {name} at {path}; run `make bootstrap` first")


def render_clickhouse_config() -> Path:
    etc = WORK / "clickhouse/etc"
    etc.mkdir(parents=True, exist_ok=True)
    config_text = (ROOT / "clickhouse/config.xml").read_text(encoding="utf-8")
    config_text = config_text.replace("/var/log/clickhouse-server", str(WORK / "clickhouse/logs"))
    config_text = config_text.replace("/var/lib/clickhouse", str(WORK / "clickhouse/data"))
    config_text = config_text.replace("<listen_host>0.0.0.0</listen_host>", "<listen_host>127.0.0.1</listen_host>")
    config_text = config_text.replace("/etc/clickhouse-server/users.xml", str(etc / "users.xml"))
    output = etc / "config.xml"
    output.write_text(config_text, encoding="utf-8")
    shutil.copy2(ROOT / "clickhouse/users.xml", etc / "users.xml")
    for subdir in ("data", "logs", "tmp", "user_files", "format_schemas"):
        (WORK / "clickhouse" / subdir).mkdir(parents=True, exist_ok=True)
    return output


def apply_database_init(env: dict[str, str]) -> None:
    sql = (ROOT / "clickhouse/init.sql").read_text(encoding="utf-8")
    response = request(
        "POST",
        URLS["clickhouse"] + "/",
        data=sql.encode("utf-8"),
        headers={"X-ClickHouse-User": env.get("CLICKHOUSE_USER", "default"), "X-ClickHouse-Key": env["CLICKHOUSE_PASSWORD"]},
        timeout=15.0,
    )
    if response.status >= 400:
        raise RuntimeError(f"ClickHouse init failed ({response.status}): {response.text}")


def _proc_metrics(pid: int) -> dict[str, Any]:
    result: dict[str, Any] = {"pid": pid, "alive": pid_alive(pid)}
    if not result["alive"]:
        return result
    try:
        stat = (Path("/proc") / str(pid) / "stat").read_text(encoding="utf-8")
        close_paren = stat.rfind(")")
        fields = stat[close_paren + 2 :].split()
        utime_ticks = int(fields[11])
        stime_ticks = int(fields[12])
        rss_pages = int(fields[21])
        clock_ticks = os.sysconf("SC_CLK_TCK")
        page_size = os.sysconf("SC_PAGE_SIZE")
        result["cpu_seconds"] = (utime_ticks + stime_ticks) / clock_ticks
        result["rss_bytes"] = rss_pages * page_size
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    try:
        result["cmdline"] = process_cmdline(pid)[:240]
    except Exception:  # noqa: BLE001
        pass
    return result


@dataclass
class ServiceHandle:
    name: str
    process: subprocess.Popen | None = None
    log_path: Path | None = None
    started_at: float | None = None
    last_error: str | None = None

    @property
    def pid(self) -> int | None:
        if self.process is not None and self.process.poll() is None:
            return self.process.pid
        return None


class NativeStack:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.handles: dict[str, ServiceHandle] = {name: ServiceHandle(name) for name in NATIVE_SERVICES}

    def _start(self, service: str, cmd: list[str], env: dict[str, str]) -> ServiceHandle:
        with self.lock:
            handle = self.handles[service]
            if handle.pid is not None:
                return handle
            log_path = WORK / "logs" / f"{service}.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("ab") as out:
                out.write(f"\n--- starting {service} at {iso_now()} ---\n".encode("utf-8"))
                out.flush()
                process = subprocess.Popen(
                    cmd,
                    cwd=str(ROOT),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            handle.process = process
            handle.log_path = log_path
            handle.started_at = time.time()
            handle.last_error = None
            write_pid(WORK / "run" / f"{service}.pid", process.pid)
            log(f"started {service} (pid {process.pid})")
            return handle

    def _wait_ready(self, service: str, timeout: float = 90.0) -> None:
        url = HEALTH_URLS[service]
        handle = self.handles[service]
        log_path = WORK / "logs" / f"{service}.log"

        def healthy() -> bool:
            if handle.process is None or handle.process.poll() is not None:
                raise RuntimeError(f"{service} exited during startup:\n{log_tail(log_path)}")
            response = request("GET", url, timeout=2.0)
            return response.status == 200

        try:
            wait_for(healthy, timeout=timeout, interval=0.3, description=f"{service} at {url}")
        except TimeoutError as exc:
            handle.last_error = str(exc)
            raise RuntimeError(f"{service} did not become ready at {url}:\n{log_tail(log_path)}") from None
        log(f"{service} ready at {url}")

    def start_all(self) -> None:
        env = env_with_local()
        if not (RUNTIME / "clickhouse/usr/bin/clickhouse").exists() or not (RUNTIME / "squirreldb/squirreldb").exists():
            raise RuntimeError("native binaries are missing; run scripts/bootstrap_native.sh")
        clickhouse = check_binary(RUNTIME / "clickhouse/usr/bin/clickhouse", "clickhouse")
        prometheus = check_binary(RUNTIME / "prometheus/prometheus", "prometheus")
        grafana = check_binary(RUNTIME / "grafana/bin/grafana", "grafana")
        squirreldb = check_binary(RUNTIME / "squirreldb/squirreldb", "squirreldb")
        plugin_dir = RUNTIME / "plugins/grafana-clickhouse-datasource"
        if not (plugin_dir / "plugin.json").exists():
            raise RuntimeError(f"Grafana ClickHouse plugin missing at {plugin_dir}; run `make bootstrap`")
        for directory in (
            WORK / "run",
            WORK / "logs",
            WORK / "squirreldb",
            WORK / "prometheus/backend/data",
            WORK / "prometheus/writer/data",
            WORK / "prometheus/reference/data",
            WORK / "grafana/data",
            WORK / "grafana/logs",
        ):
            directory.mkdir(parents=True, exist_ok=True)

        ch_config = render_clickhouse_config()
        ch_env = env.copy()
        self._start("clickhouse", [clickhouse, "server", "--config-file", str(ch_config)], ch_env)
        self._wait_ready("clickhouse", timeout=90)
        apply_database_init(env)

        sq_env = env.copy()
        sq_env.update(
            {
                "SQUIRRELDB_BACKEND": "clickhouse",
                "SQUIRRELDB_CLICKHOUSE_ADDRESSES": "127.0.0.1:9000",
                "SQUIRRELDB_CLICKHOUSE_DATABASE": env.get("CLICKHOUSE_DATABASE", "prometheus"),
                "SQUIRRELDB_CLICKHOUSE_USERNAME": env.get("CLICKHOUSE_USER", "default"),
                "SQUIRRELDB_CLICKHOUSE_PASSWORD": env["CLICKHOUSE_PASSWORD"],
                "SQUIRRELDB_LISTEN_ADDRESS": "127.0.0.1:9201",
                "SQUIRRELDB_DEFAULT_TIME_TO_LIVE": "720h",
                "SQUIRRELDB_TELEMETRY_ENABLED": "false",
                "SQUIRRELDB_CLICKHOUSE_WAL_FLUSH_DELAY": "1s",
            }
        )
        self._start("squirreldb", [squirreldb], sq_env)
        self._wait_ready("squirreldb", timeout=90)

        gen_env = env.copy()
        gen_env["PYTHONUNBUFFERED"] = "1"
        self._start(
            "generator",
            [sys.executable, str(ROOT / "bench/harness/generator.py"), "--host", "127.0.0.1", "--port", str(URLS["generator"].rsplit(":", 1)[1])],
            gen_env,
        )
        self._wait_ready("generator", timeout=30)

        grafana_env = env.copy()
        grafana_env.update(
            {
                "GF_SECURITY_ADMIN_USER": env.get("GRAFANA_ADMIN_USER", "admin"),
                "GF_SECURITY_ADMIN_PASSWORD": env["GRAFANA_ADMIN_PASSWORD"],
                "GF_USERS_ALLOW_SIGN_UP": "false",
                "GF_AUTH_ANONYMOUS_ENABLED": "false",
                "GF_PATHS_DATA": str(WORK / "grafana/data"),
                "GF_PATHS_LOGS": str(WORK / "grafana/logs"),
                "GF_PATHS_PLUGINS": str(RUNTIME / "plugins"),
                "GF_PATHS_PROVISIONING": str(ROOT / "grafana/provisioning"),
                "GF_SERVER_HTTP_ADDR": "127.0.0.1",
                "GF_SERVER_HTTP_PORT": URLS["grafana"].rsplit(":", 1)[1],
                "GF_ANALYTICS_REPORTING_ENABLED": "false",
                "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
                "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES": "false",
                "GF_METRICS_ENABLED": "true",
                "PROMETHEUS_URL": URLS["prometheus_backend"],
                "CLICKHOUSE_DS_HOST": "127.0.0.1",
                "CLICKHOUSE_DS_PORT": URLS["clickhouse"].rsplit(":", 1)[1],
                "CLICKHOUSE_USER": env.get("CLICKHOUSE_USER", "default"),
                "CLICKHOUSE_PASSWORD": env["CLICKHOUSE_PASSWORD"],
                "CLICKHOUSE_DATABASE": env.get("CLICKHOUSE_DATABASE", "prometheus"),
                "GRAFANA_DASHBOARDS_PATH": str(ROOT / "grafana/dashboards"),
            }
        )
        self._start("grafana", [grafana, "server", "--homepath", str(RUNTIME / "grafana")], grafana_env)
        self._wait_ready("grafana", timeout=90)

        self._start(
            "prometheus-backend",
            [
                prometheus,
                f"--config.file={ROOT / 'prometheus/backend.yml'}",
                f"--storage.tsdb.path={WORK / 'prometheus/backend/data'}",
                "--storage.tsdb.retention.time=1h",
                f"--web.listen-address=127.0.0.1:{URLS['prometheus_backend'].rsplit(':', 1)[1]}",
                "--web.enable-lifecycle",
            ],
            env.copy(),
        )
        self._wait_ready("prometheus-backend", timeout=60)

        self._start(
            "prometheus-writer",
            [
                prometheus,
                f"--config.file={ROOT / 'prometheus/writer.yml'}",
                f"--storage.tsdb.path={WORK / 'prometheus/writer/data'}",
                "--storage.tsdb.retention.time=6h",
                f"--web.listen-address=127.0.0.1:{URLS['prometheus_writer'].rsplit(':', 1)[1]}",
                "--web.enable-lifecycle",
                "--web.enable-remote-write-receiver",
            ],
            env.copy(),
        )
        self._wait_ready("prometheus-writer", timeout=60)

        self._start(
            "prometheus-reference",
            [
                prometheus,
                f"--config.file={ROOT / 'prometheus/reference.yml'}",
                f"--storage.tsdb.path={WORK / 'prometheus/reference/data'}",
                "--storage.tsdb.retention.time=1h",
                f"--web.listen-address=127.0.0.1:{URLS['prometheus_reference'].rsplit(':', 1)[1]}",
                "--web.enable-lifecycle",
                "--web.enable-remote-write-receiver",
            ],
            env.copy(),
        )
        self._wait_ready("prometheus-reference", timeout=60)
        log("native stack is up")

    def stop_all(self, purge: bool = False) -> None:
        with self.lock:
            for service in reversed(NATIVE_SERVICES):
                handle = self.handles[service]
                pid = handle.pid if handle.process is not None else read_pid(WORK / "run" / f"{service}.pid")
                if pid is not None and pid_alive(pid):
                    log(f"stopping {service} (pid {pid})")
                    stop_process(pid)
                handle.process = None
                try:
                    (WORK / "run" / f"{service}.pid").unlink()
                except FileNotFoundError:
                    pass
            if purge:
                for subdir in ("clickhouse/data", "squirreldb", "prometheus", "grafana/data"):
                    target = WORK / subdir
                    if target.exists():
                        shutil.rmtree(target)
                log("purged local data under .work")
            log("native stack is down")

    def service_status(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for service in NATIVE_SERVICES:
            handle = self.handles[service]
            url = HEALTH_URLS[service]
            http_status: int | None = None
            error: str | None = None
            try:
                http_status = request("GET", url, timeout=2.0).status
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
            pid = handle.pid
            result[service] = {
                "pid": pid,
                "alive": pid is not None,
                "started_at": handle.started_at,
                "url": url,
                "http_status": http_status,
                "healthy": http_status == 200,
                "last_error": handle.last_error or error,
            }
        return result

    def procs(self) -> dict[str, Any]:
        services: dict[str, Any] = {}
        for service in NATIVE_SERVICES:
            handle = self.handles[service]
            if handle.process is not None:
                metrics = _proc_metrics(handle.process.pid)
                metrics["started_at"] = handle.started_at
                services[service] = metrics
        return {"timestamp": time.time(), "services": services}

    def service_log(self, service: str) -> str:
        if service not in NATIVE_SERVICES:
            return f"unknown service {service}"
        return log_tail(WORK / "logs" / f"{service}.log", 300)

