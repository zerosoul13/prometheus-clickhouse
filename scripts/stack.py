#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.common import ROOT, URLS, WORK, ensure_local_env, env_with_local, iso_now, read_pid  # noqa: E402
from lib.http import request  # noqa: E402
from lib.native_stack import HEALTH_URLS, NATIVE_SERVICES, log_tail  # noqa: E402

SUPERVISOR_URL = URLS["supervisor"]


def log(message: str) -> None:
    print(f"[stack] {message}", flush=True)


def detect_mode(requested: str) -> str:
    if requested in ("native", "compose"):
        return requested
    docker = shutil.which("docker")
    if docker:
        compose_check = subprocess.run([docker, "compose", "version"], text=True, capture_output=True)
        daemon_check = subprocess.run([docker, "info"], text=True, capture_output=True)
        if compose_check.returncode == 0 and daemon_check.returncode == 0:
            return "compose"
    return "native"


def compose_base_cmd(env: dict[str, str]) -> list[str]:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("docker is not installed; use STACK_MODE=native or install Docker")
    return [
        docker,
        "compose",
        "--project-name",
        env.get("COMPOSE_PROJECT_NAME", "prometheus-clickhouse"),
        "--env-file",
        str(WORK / "env"),
        "-f",
        str(ROOT / "compose/docker-compose.yml"),
    ]


def supervisor_status() -> dict[str, Any] | None:
    try:
        response = request("GET", SUPERVISOR_URL + "/status", timeout=2.0)
        if response.status == 200:
            return response.json()
    except Exception:  # noqa: BLE001
        return None
    return None


def supervisor_procs() -> dict[str, Any] | None:
    try:
        response = request("GET", SUPERVISOR_URL + "/procs", timeout=2.0)
        if response.status == 200:
            return response.json()
    except Exception:  # noqa: BLE001
        return None
    return None


def wait_native_ready(timeout: float = 180.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] | None = None
    while time.time() < deadline:
        status = supervisor_status()
        if status is not None:
            last = status
            if status.get("ok"):
                return status
            # If the supervisor is up but services aren't started, ask it to start them.
            try:
                if not any(item.get("alive") for item in status.get("services", {}).values()):
                    request("POST", SUPERVISOR_URL + "/up", json_body={}, timeout=180.0)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(0.5)
    raise RuntimeError(f"native stack did not become ready within {timeout:.0f}s; last status: {json.dumps(last)}")


def start_native() -> dict[str, Any]:
    env = env_with_local()
    status = supervisor_status()
    if status is not None:
        if not status.get("ok"):
            response = request("POST", SUPERVISOR_URL + "/up", json_body={}, timeout=180.0)
            if response.status != 200:
                raise RuntimeError(f"supervisor failed to start stack: {response.text}")
        return wait_native_ready()
    if not (ROOT / ".runtime/clickhouse/usr/bin/clickhouse").exists() and not os.environ.get("SKIP_BOOTSTRAP"):
        log("native binaries missing; running scripts/bootstrap_native.sh")
        subprocess.run(["bash", str(ROOT / "scripts/bootstrap_native.sh")], check=True, cwd=str(ROOT), env=env)
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "logs").mkdir(parents=True, exist_ok=True)
    log_path = WORK / "logs/supervisor.log"
    with log_path.open("ab") as out:
        out.write(f"\n--- starting supervisor at {iso_now()} ---\n".encode("utf-8"))
        out.flush()
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "scripts/native_supervisor.py")],
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    (WORK / "run").mkdir(parents=True, exist_ok=True)
    (WORK / "run/supervisor.pid").write_text(f"{process.pid}\n", encoding="utf-8")
    log(f"started native supervisor (pid {process.pid})")
    deadline = time.time() + 180.0
    while time.time() < deadline:
        status = supervisor_status()
        if status is not None:
            if status.get("ok"):
                return status
        elif process.poll() is not None:
            raise RuntimeError(f"native supervisor exited with code {process.returncode}:\n{log_tail(log_path)}")
        time.sleep(0.5)
    raise RuntimeError(f"native stack did not become ready:\n{log_tail(log_path)}")


def stop_native(purge: bool = False) -> None:
    status = supervisor_status()
    if status is not None:
        log("stopping native supervisor and services")
        try:
            request("POST", SUPERVISOR_URL + "/stop", json_body={"purge": purge}, timeout=30.0)
        except Exception as exc:  # noqa: BLE001
            log(f"stop request failed ({exc}); waiting for supervisor to exit")
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if supervisor_status() is None:
                break
            time.sleep(0.25)
    elif purge:
        for subdir in ("clickhouse/data", "squirreldb", "prometheus", "grafana/data"):
            target = WORK / subdir
            if target.exists():
                shutil.rmtree(target)
        log("purged local data under .work (no supervisor was running)")
    else:
        log("native stack is already down")
    for name in ("supervisor", *NATIVE_SERVICES):
        try:
            (WORK / "run" / f"{name}.pid").unlink()
        except FileNotFoundError:
            pass
    log("native stack is down")


def wait_stack_http(mode: str, timeout: float = 240.0) -> None:
    deadline = time.time() + timeout
    remaining = list(HEALTH_URLS)
    while time.time() < deadline:
        next_remaining: list[str] = []
        for service in remaining:
            url = HEALTH_URLS[service]
            try:
                if request("GET", url, timeout=2.0).status != 200:
                    next_remaining.append(service)
            except Exception:  # noqa: BLE001
                next_remaining.append(service)
        remaining = next_remaining
        if not remaining:
            return
        time.sleep(0.5)
    if mode == "compose":
        env = env_with_local()
        logs = subprocess.run(compose_base_cmd(env) + ["logs", "--tail", "40"], text=True, capture_output=True)
        raise RuntimeError(f"compose stack did not become ready; missing={remaining}\n{logs.stdout}\n{logs.stderr}")
    raise RuntimeError(f"native stack did not become ready; missing={remaining}")


def start_compose() -> dict[str, Any]:
    env = env_with_local()
    cmd = compose_base_cmd(env) + ["up", "-d", "--remove-orphans"]
    log("starting Docker Compose stack")
    result = subprocess.run(cmd, cwd=str(ROOT), env=env, text=True)
    if result.returncode != 0:
        raise RuntimeError("docker compose up failed")
    wait_stack_http("compose", timeout=240)
    log("compose stack is up")
    return compose_status()


def stop_compose(purge: bool = False) -> None:
    env = env_with_local()
    cmd = compose_base_cmd(env) + ["down"]
    if purge:
        cmd.append("-v")
    subprocess.run(cmd, cwd=str(ROOT), env=env, text=True, check=True)
    log("compose stack is down")


def compose_status() -> dict[str, Any]:
    services: dict[str, Any] = {}
    for service in NATIVE_SERVICES:
        url = HEALTH_URLS[service]
        http_status: int | None = None
        error: str | None = None
        try:
            http_status = request("GET", url, timeout=2.0).status
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        services[service] = {"url": url, "http_status": http_status, "healthy": http_status == 200, "last_error": error}
    return {"mode": "compose", "ok": all(item["healthy"] for item in services.values()), "services": services}


def status() -> tuple[int, dict[str, Any]]:
    mode = detect_mode(os.environ.get("STACK_MODE", "auto"))
    if mode == "compose":
        payload = compose_status()
        return (0 if payload.get("ok") else 1), payload
    snap = supervisor_status()
    if snap is None:
        return 1, {"mode": "native", "ok": False, "running": False, "services": {}}
    return (0 if snap.get("ok") else 1), {"mode": "native", "running": True, **snap}


def logs(service: str | None) -> int:
    mode = detect_mode(os.environ.get("STACK_MODE", "auto"))
    if mode == "compose":
        env = env_with_local()
        cmd = compose_base_cmd(env) + ["logs", "--tail", "200"] + ([service] if service else [])
        return subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    snap = supervisor_status()
    if snap is not None:
        services = [service] if service else NATIVE_SERVICES
        for name in services:
            try:
                payload = request("GET", f"{SUPERVISOR_URL}/logs?service={name}", timeout=5.0).json()
                print(f"==> {name} <==")
                print(payload.get("log", ""))
            except Exception as exc:  # noqa: BLE001
                print(f"failed to fetch {name} logs: {exc}")
        return 0
    names = [service] if service else NATIVE_SERVICES
    for name in names:
        print(f"==> {name} <==")
        print(log_tail(WORK / "logs" / f"{name}.log", 200))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the prometheus-clickhouse dev stack")
    parser.add_argument("command", choices=["up", "down", "status", "logs", "purge"])
    parser.add_argument("--mode", default=os.environ.get("STACK_MODE", "auto"), choices=["auto", "native", "compose"])
    parser.add_argument("--service", default=None)
    args = parser.parse_args()
    os.environ["STACK_MODE"] = args.mode
    mode = detect_mode(args.mode)
    try:
        if args.command == "up":
            payload = start_compose() if mode == "compose" else start_native()
            print(json.dumps(payload, indent=2))
            return 0 if payload.get("ok") else 1
        if args.command == "down":
            if mode == "compose" and shutil.which("docker"):
                stop_compose(purge=False)
            else:
                stop_native(purge=False)
            return 0
        if args.command == "purge":
            if mode == "compose" and shutil.which("docker"):
                stop_compose(purge=True)
            else:
                stop_native(purge=True)
            return 0
        if args.command == "status":
            code, payload = status()
            print(json.dumps(payload, indent=2))
            return code
        if args.command == "logs":
            return logs(args.service)
    except Exception as exc:  # noqa: BLE001
        print(f"[stack] ERROR: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
