from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = Path(os.environ.get("RUNTIME_DIR", str(ROOT / ".runtime")))
WORK = Path(os.environ.get("WORK_DIR", str(ROOT / ".work")))

PORTS = {
    "clickhouse_http": 8123,
    "clickhouse_native": 9000,
    "clickhouse_metrics": 9363,
    "squirreldb": 9201,
    "prometheus_backend": 19090,
    "prometheus_writer": 19091,
    "prometheus_reference": 19092,
    "grafana": 13300,
    "generator": 18090,
    "supervisor": 18099,
}

URLS = {
    "clickhouse": f"http://127.0.0.1:{PORTS['clickhouse_http']}",
    "clickhouse_metrics": f"http://127.0.0.1:{PORTS['clickhouse_metrics']}",
    "squirreldb": f"http://127.0.0.1:{PORTS['squirreldb']}",
    "prometheus_backend": f"http://127.0.0.1:{PORTS['prometheus_backend']}",
    "prometheus_writer": f"http://127.0.0.1:{PORTS['prometheus_writer']}",
    "prometheus_reference": f"http://127.0.0.1:{PORTS['prometheus_reference']}",
    "grafana": f"http://127.0.0.1:{PORTS['grafana']}",
    "generator": f"http://127.0.0.1:{PORTS['generator']}",
    "supervisor": f"http://127.0.0.1:{PORTS['supervisor']}",
}


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def now_ms() -> int:
    return int(time.time() * 1000)


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def ensure_local_env() -> dict[str, str]:
    WORK.mkdir(parents=True, exist_ok=True)
    env_path = WORK / "env"
    existing = load_env_file(env_path)
    generated: dict[str, str] = {
        "COMPOSE_PROJECT_NAME": existing.get("COMPOSE_PROJECT_NAME", "prometheus-clickhouse"),
        "CLICKHOUSE_USER": existing.get("CLICKHOUSE_USER", "default"),
        "CLICKHOUSE_DATABASE": existing.get("CLICKHOUSE_DATABASE", "prometheus"),
        "CLICKHOUSE_PASSWORD": existing.get("CLICKHOUSE_PASSWORD") or secrets.token_hex(16),
        "GRAFANA_ADMIN_USER": existing.get("GRAFANA_ADMIN_USER", "admin"),
        "GRAFANA_ADMIN_PASSWORD": existing.get("GRAFANA_ADMIN_PASSWORD") or secrets.token_hex(16),
    }
    for key, value in os.environ.items():
        if key in generated and value:
            generated[key] = value
    lines = [f"{key}={value}" for key, value in generated.items()]
    text = "\n".join(lines) + "\n"
    if not env_path.exists() or env_path.read_text(encoding="utf-8") != text:
        tmp = env_path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(env_path)
    os.chmod(env_path, 0o600)
    return generated


def env_with_local(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update(ensure_local_env())
    if extra:
        env.update(extra)
    return env


def find_tool(name: str) -> str | None:
    for directory in (RUNTIME / "bin", RUNTIME / "prometheus"):
        candidate = directory / name
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which(name)


def tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for(predicate, timeout: float = 60.0, interval: float = 0.25, description: str = "condition") -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            if predicate():
                return
        except Exception as exc:  # noqa: BLE001 - callers use predicates around network calls
            last_error = exc
        time.sleep(interval)
    if last_error:
        raise TimeoutError(f"timed out after {timeout:.0f}s waiting for {description}: {last_error}")
    raise TimeoutError(f"timed out after {timeout:.0f}s waiting for {description}")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except Exception:  # noqa: BLE001
        return None


def write_pid(path: Path, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{pid}\n", encoding="utf-8")


def process_cmdline(pid: int) -> str:
    try:
        return (Path("/proc") / str(pid) / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def stop_process(pid: int, timeout: float = 15.0) -> None:
    if not pid_alive(pid):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not pid_alive(pid):
            return
        time.sleep(0.2)
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def run_command(cmd: list[str], check: bool = True, capture: bool = True, env: dict[str, str] | None = None, cwd: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd or ROOT),
        env=env,
        text=True,
        capture_output=capture,
        check=check,
        timeout=timeout,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_meminfo() -> dict[str, int]:
    result: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                parts = value.strip().split()
                if parts and parts[0].isdigit():
                    result[key] = int(parts[0]) * 1024
    except OSError:
        pass
    return result


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def loadavg() -> list[float]:
    try:
        return list(os.getloadavg())
    except OSError:
        return []


def disk_info(path: Path) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
        return {"total_bytes": usage.total, "free_bytes": usage.free, "used_bytes": usage.used}
    except OSError:
        return {}


def host_info() -> dict[str, Any]:
    meminfo = read_meminfo()
    uname = platform.uname()
    return {
        "hostname": platform.node(),
        "os": uname.system,
        "kernel": uname.release,
        "arch": uname.machine,
        "cpu_model": cpu_model(),
        "logical_cpus": os.cpu_count(),
        "memory_total_bytes": meminfo.get("MemTotal"),
        "python": platform.python_version(),
        "loadavg": loadavg(),
        "disk": disk_info(ROOT),
    }


def json_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_versions() -> dict[str, Any]:
    return json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))


def internal_ports_available() -> dict[str, bool]:
    return {name: not tcp_open("127.0.0.1", port) for name, port in PORTS.items()}


if __name__ == "__main__":
    print(json.dumps(host_info(), indent=2))
    print(f"python={sys.version}")

