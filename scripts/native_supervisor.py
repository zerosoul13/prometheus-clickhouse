#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.common import PORTS, ROOT, WORK, ensure_local_env  # noqa: E402
from lib.native_stack import NativeStack, log  # noqa: E402


class SupervisorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], stack: NativeStack):
        self.stack = stack
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server: SupervisorServer

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    def _send(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except Exception:  # noqa: BLE001
            return {}

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/status", "/healthz"):
            status = self.server.stack.service_status()
            ok = all(item["healthy"] for item in status.values())
            self._send(200 if ok or path == "/status" else 503, {"ok": ok, "supervisor_pid": os.getpid(), "services": status})
            return
        if path == "/procs":
            self._send(200, self.server.stack.procs())
            return
        if path == "/logs":
            service = ""
            if "?" in self.path:
                from urllib.parse import parse_qs, urlparse

                service = parse_qs(urlparse(self.path).query).get("service", [""])[0]
            self._send(200, {"service": service, "log": self.server.stack.service_log(service)})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        payload = self._read_json()
        if path == "/up":
            try:
                self.server.stack.start_all()
                self._send(200, {"ok": True, "services": self.server.stack.service_status()})
            except Exception as exc:  # noqa: BLE001
                self._send(500, {"ok": False, "error": str(exc)})
            return
        if path == "/stop":
            self._send(200, {"ok": True, "stopping": True})
            threading.Thread(target=self._shutdown_later, args=(bool(payload.get("purge")),), daemon=True).start()
            return
        self._send(404, {"error": "not found"})

    def _shutdown_later(self, purge: bool) -> None:
        self.server.stack.stop_all(purge=purge)
        self.server.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description="Native stack supervisor for prometheus-clickhouse")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=PORTS["supervisor"])
    parser.add_argument("--no-start", action="store_true")
    args = parser.parse_args()
    ensure_local_env()
    WORK.mkdir(parents=True, exist_ok=True)
    stack = NativeStack()
    server = SupervisorServer((args.host, args.port), stack)
    (WORK / "run").mkdir(parents=True, exist_ok=True)
    (WORK / "run/supervisor.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")

    def handle_signal(_signum: int, _frame: Any) -> None:
        threading.Thread(target=lambda: (stack.stop_all(), server.shutdown()), daemon=True).start()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    log(f"supervisor listening on http://{args.host}:{args.port} (pid {os.getpid()})")
    if not args.no_start:
        try:
            stack.start_all()
        except Exception as exc:  # noqa: BLE001
            log(f"startup failed: {exc}")
            print(json.dumps(stack.service_status(), indent=2), file=sys.stderr)
            return 1
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
