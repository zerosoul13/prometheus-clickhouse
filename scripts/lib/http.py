from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.text)


def request(
    method: str,
    url: str,
    *,
    data: bytes | None = None,
    json_body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    auth: tuple[str, str] | None = None,
) -> HttpResponse:
    req_headers = dict(headers or {})
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    if auth is not None:
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode("utf-8")).decode("ascii")
        req_headers.setdefault("Authorization", f"Basic {token}")
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return HttpResponse(
                status=response.status,
                headers={k.lower(): v for k, v in response.headers.items()},
                body=response.read(),
            )
    except urllib.error.HTTPError as exc:
        return HttpResponse(
            status=exc.code,
            headers={k.lower(): v for k, v in exc.headers.items()},
            body=exc.read(),
        )


def get_json(url: str, *, timeout: float = 15.0, auth: tuple[str, str] | None = None, headers: dict[str, str] | None = None) -> Any:
    response = request("GET", url, timeout=timeout, auth=auth, headers=headers)
    if response.status >= 400:
        raise RuntimeError(f"GET {url} returned HTTP {response.status}: {response.text[:400]}")
    return response.json()


def post_json(url: str, payload: Any, *, timeout: float = 15.0, auth: tuple[str, str] | None = None, headers: dict[str, str] | None = None) -> Any:
    response = request("POST", url, json_body=payload, timeout=timeout, auth=auth, headers=headers)
    if response.status >= 400:
        raise RuntimeError(f"POST {url} returned HTTP {response.status}: {response.text[:400]}")
    return response.json()


def clickhouse_query(url: str, sql: str, user: str, password: str, *, database: str | None = None, timeout: float = 30.0) -> str:
    params = {"query": sql}
    if database:
        params["database"] = database
    full_url = f"{url}/?{urllib.parse.urlencode(params)}"
    response = request(
        "POST",
        full_url,
        data=b"",
        headers={"X-ClickHouse-User": user, "X-ClickHouse-Key": password},
        timeout=timeout,
    )
    if response.status >= 400:
        raise RuntimeError(f"ClickHouse query failed ({response.status}): {response.text[:600]}")
    return response.text


def clickhouse_json(url: str, sql: str, user: str, password: str, *, database: str | None = None, timeout: float = 30.0) -> dict[str, Any]:
    query = sql.rstrip().rstrip(";") + " FORMAT JSON"
    return json.loads(clickhouse_query(url, query, user, password, database=database, timeout=timeout))


def prom_instant(base: str, expr: str, *, at: float | int | str | None = None, timeout: float = 15.0) -> dict[str, Any]:
    params: dict[str, str] = {"query": expr}
    if at is not None:
        params["time"] = str(at)
    url = f"{base.rstrip('/')}/api/v1/query?{urllib.parse.urlencode(params)}"
    payload = get_json(url, timeout=timeout)
    if payload.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {payload}")
    return payload["data"]


def prom_range(base: str, expr: str, start: float | int, end: float | int, step: float | int | str, *, timeout: float = 20.0) -> dict[str, Any]:
    params = {"query": expr, "start": str(start), "end": str(end), "step": str(step)}
    url = f"{base.rstrip('/')}/api/v1/query_range?{urllib.parse.urlencode(params)}"
    payload = get_json(url, timeout=timeout)
    if payload.get("status") != "success":
        raise RuntimeError(f"Prometheus range query failed: {payload}")
    return payload["data"]


def vector_to_map(data: dict[str, Any]) -> dict[tuple[tuple[str, str], ...], float]:
    if data.get("resultType") != "vector":
        raise ValueError(f"expected vector result, got {data.get('resultType')}")
    result: dict[tuple[tuple[str, str], ...], float] = {}
    for item in data.get("result", []):
        metric = tuple(sorted((str(k), str(v)) for k, v in item.get("metric", {}).items()))
        result[metric] = float(item["value"][1])
    return result


def matrix_to_map(data: dict[str, Any]) -> dict[tuple[tuple[str, str], ...], list[tuple[float, float]]]:
    if data.get("resultType") != "matrix":
        raise ValueError(f"expected matrix result, got {data.get('resultType')}")
    result: dict[tuple[tuple[str, str], ...], list[tuple[float, float]]] = {}
    for item in data.get("result", []):
        metric = tuple(sorted((str(k), str(v)) for k, v in item.get("metric", {}).items()))
        result[metric] = [(float(ts), float(val)) for ts, val in item.get("values", [])]
    return result


def parse_prom_text_metrics(text: str) -> dict[str, list[tuple[dict[str, str], float]]]:
    metrics: dict[str, list[tuple[dict[str, str], float]]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        head, value_text = parts
        try:
            value = float(value_text)
        except ValueError:
            continue
        if "{" in head:
            name, labels_text = head.split("{", 1)
            labels_text = labels_text.rsplit("}", 1)[0]
            labels: dict[str, str] = {}
            for pair in labels_text.split(","):
                if "=" not in pair:
                    continue
                key, val = pair.split("=", 1)
                labels[key.strip()] = val.strip().strip('"')
        else:
            name, labels = head, {}
        metrics.setdefault(name, []).append((labels, value))
    return metrics


def parse_prom_text_value(text: str, metric_name: str, labels: dict[str, str] | None = None) -> float | None:
    parsed = parse_prom_text_metrics(text).get(metric_name, [])
    for found_labels, value in parsed:
        if labels is None or all(found_labels.get(k) == v for k, v in labels.items()):
            return value
    return None

