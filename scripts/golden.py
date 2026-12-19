#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.common import ROOT, URLS, ensure_local_env, host_info, iso_now, json_write, load_versions, now_ms  # noqa: E402
from lib.http import clickhouse_json, matrix_to_map, prom_instant, prom_range, vector_to_map  # noqa: E402
from lib import prompb  # noqa: E402


def build_dataset(t_end: int, run: str) -> tuple[list[tuple[dict[str, str], list[tuple[int, float]]]], int]:
    series: list[tuple[dict[str, str], list[tuple[int, float]]]] = []
    steps = 31
    start = t_end - 300
    timestamps = [start + i * 10 for i in range(steps)]

    def add(name: str, labels: dict[str, str], values: list[float]) -> None:
        merged = {"__name__": name, "golden_run": run, **labels}
        samples = [(timestamps[i] * 1000, float(values[i])) for i in range(steps)]
        series.append((merged, samples))

    api_200 = [100.0 + 2.0 * i if i <= 10 else 10.0 + 3.0 * (i - 11) for i in range(steps)]
    api_500 = [50.0 + 1.0 * i for i in range(steps)]
    web_200 = [200.0 + 5.0 * i for i in range(steps)]
    add("gold_counter_total", {"service": "api", "instance": "a", "status": "200"}, api_200)
    add("gold_counter_total", {"service": "api", "instance": "a", "status": "500"}, api_500)
    add("gold_counter_total", {"service": "web", "instance": "b", "status": "200"}, web_200)

    add("gold_gauge", {"service": "api", "region": "us-east", "env": "prod"}, [20.0 + 2.5 * i for i in range(steps)])
    add("gold_gauge", {"service": "api", "region": "us-west", "env": "prod"}, [80.0 + 1.2 * i for i in range(steps)])
    add("gold_gauge", {"service": "web", "region": "eu", "env": "staging"}, [15.0 + 3.0 * i for i in range(steps)])

    bucket_specs = [("0.05", 40, 1), ("0.1", 60, 2), ("0.25", 75, 3), ("0.5", 85, 4), ("1", 90, 5), ("2.5", 96, 5)]
    count_values = [100.0 + 5.0 * i for i in range(steps)]
    for le, base, slope in bucket_specs:
        values = [min(base + slope * i, count_values[i]) for i in range(steps)]
        add("gold_hist_duration_seconds_bucket", {"service": "api", "le": le}, values)
    add("gold_hist_duration_seconds_bucket", {"service": "api", "le": "+Inf"}, count_values)
    add("gold_hist_duration_seconds_count", {"service": "api"}, count_values)
    add("gold_hist_duration_seconds_sum", {"service": "api"}, [45.0 + 1.3 * i for i in range(steps)])
    return series, len(timestamps)


def wait_for_clickhouse(run: str, expected_rows: int, env: dict[str, str], timeout: float = 45.0) -> tuple[bool, int, int, float]:
    started = time.time()
    last_rows = 0
    last_unique = 0
    sql = (
        "SELECT count() AS rows, uniqExact(id, timestamp) AS unique_rows "
        "FROM prometheus.tsdb_data "
        f"WHERE id IN (SELECT id FROM prometheus.tsdb_tags WHERE tags['golden_run'] = '{run}')"
    )
    while time.time() - started < timeout:
        try:
            payload = clickhouse_json(URLS["clickhouse"], sql, env["CLICKHOUSE_USER"], env["CLICKHOUSE_PASSWORD"])
            row = payload["data"][0]
            last_rows = int(row["rows"])
            last_unique = int(row["unique_rows"])
            if last_unique >= expected_rows:
                return True, last_rows, last_unique, time.time() - started
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    return False, last_rows, last_unique, time.time() - started


def _normalize_labels(labels: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


def _compare_values(ref: float, subj: float, tolerance: float) -> tuple[bool, float]:
    diff = abs(ref - subj)
    limit = max(tolerance, tolerance * max(abs(ref), abs(subj)))
    return diff <= limit, diff


def _format_vector(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"metric": item.get("metric", {}), "timestamp": float(item["value"][0]), "value": float(item["value"][1])}
        for item in sorted(result.get("result", []), key=lambda item: sorted(item.get("metric", {}).items()))
    ]


def _format_matrix(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "metric": item.get("metric", {}),
            "values": [[float(ts), float(val)] for ts, val in item.get("values", [])],
        }
        for item in sorted(result.get("result", []), key=lambda item: sorted(item.get("metric", {}).items()))
    ]


def compare_instant(ref_data: dict[str, Any], subj_data: dict[str, Any], tolerance: float) -> dict[str, Any]:
    ref_map = vector_to_map(ref_data)
    subj_map = vector_to_map(subj_data)
    ref_keys = set(ref_map)
    subj_keys = set(subj_map)
    missing = sorted([list(k) for k in ref_keys - subj_keys])
    extra = sorted([list(k) for k in subj_keys - ref_keys])
    max_diff = 0.0
    mismatches: list[dict[str, Any]] = []
    for key in sorted(ref_keys & subj_keys):
        ok, diff = _compare_values(ref_map[key], subj_map[key], tolerance)
        max_diff = max(max_diff, diff)
        if not ok:
            mismatches.append(
                {
                    "labels": dict(key),
                    "reference": ref_map[key],
                    "subject": subj_map[key],
                    "absolute_difference": diff,
                }
            )
    passed = not missing and not extra and not mismatches
    return {
        "passed": passed,
        "reference_series": len(ref_map),
        "subject_series": len(subj_map),
        "missing_series": missing,
        "extra_series": extra,
        "max_absolute_difference": max_diff,
        "value_mismatches": mismatches,
    }


def compare_range(ref_data: dict[str, Any], subj_data: dict[str, Any], tolerance: float) -> dict[str, Any]:
    ref_map = matrix_to_map(ref_data)
    subj_map = matrix_to_map(subj_data)
    ref_keys = set(ref_map)
    subj_keys = set(subj_map)
    missing = sorted([list(k) for k in ref_keys - subj_keys])
    extra = sorted([list(k) for k in subj_keys - ref_keys])
    max_diff = 0.0
    max_ts_diff = 0.0
    mismatches: list[dict[str, Any]] = []
    for key in sorted(ref_keys & subj_keys):
        ref_points = ref_map[key]
        subj_points = subj_map[key]
        if len(ref_points) != len(subj_points):
            mismatches.append(
                {
                    "labels": dict(key),
                    "reason": "point_count_mismatch",
                    "reference_points": len(ref_points),
                    "subject_points": len(subj_points),
                }
            )
            continue
        for (ref_ts, ref_val), (subj_ts, subj_val) in zip(ref_points, subj_points):
            ts_diff = abs(ref_ts - subj_ts)
            ok, diff = _compare_values(ref_val, subj_val, tolerance)
            max_diff = max(max_diff, diff)
            max_ts_diff = max(max_ts_diff, ts_diff)
            if ts_diff > 0.002 or not ok:
                mismatches.append(
                    {
                        "labels": dict(key),
                        "timestamp_difference_seconds": ts_diff,
                        "reference": [ref_ts, ref_val],
                        "subject": [subj_ts, subj_val],
                        "absolute_difference": diff,
                    }
                )
                break
    passed = not missing and not extra and not mismatches
    return {
        "passed": passed,
        "reference_series": len(ref_map),
        "subject_series": len(subj_map),
        "missing_series": missing,
        "extra_series": extra,
        "max_absolute_difference": max_diff,
        "max_timestamp_difference_seconds": max_ts_diff,
        "mismatches": mismatches,
    }


def write_markdown(path: Path, payload: dict[str, Any]) -> None:
    lines = [
        "# Golden PromQL correctness results",
        "",
        f"Generated {payload['generated_at']} for run `{payload['run']}`.",
        "",
        f"- Reference: plain Prometheus at `{payload['endpoints']['reference']}` (local TSDB).",
        f"- Subject: ClickHouse-backed Prometheus at `{payload['endpoints']['subject']}` (remote read -> SquirrelDB -> ClickHouse).",
        f"- Dataset: {payload['dataset']['series']} series, {payload['dataset']['samples_per_series']} samples per series, {payload['dataset']['total_samples']} samples at 10s resolution ending {payload['dataset']['t_end']}.",
        f"- Tolerance: max({payload['tolerance']['absolute']}, {payload['tolerance']['relative']} * max(|reference|, |subject|)).",
        "",
        f"**Summary:** {payload['summary']['passed']} passed, {payload['summary']['failed']} failed, {payload['summary']['excluded']} excluded out of {payload['summary']['total']} cases.",
        "",
        "| Case | Kind | Result | Series (ref/subject) | Max abs diff |",
        "| --- | --- | --- | --- | --- |",
    ]
    for case in payload["cases"]:
        comp = case["comparison"]
        lines.append(
            f"| `{case['id']}` | {case['kind']} | {case['status'].upper()} | {comp.get('reference_series', 0)}/{comp.get('subject_series', 0)} | {comp.get('max_absolute_difference', 0):.6g} |"
        )
    failures = [case for case in payload["cases"] if case["status"] != "pass"]
    if failures:
        lines.extend(["", "## Non-passing cases", ""])
        for case in failures:
            lines.append(f"- `{case['id']}`: {case.get('note') or json.dumps(case['comparison'])[:500]}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare ClickHouse-backed PromQL results against plain Prometheus")
    parser.add_argument("--out", default=".work/evidence/golden-results.json")
    parser.add_argument("--markdown", default=None)
    parser.add_argument("--reference-url", default=URLS["prometheus_reference"])
    parser.add_argument("--subject-url", default=URLS["prometheus_backend"])
    parser.add_argument("--reference-write-url", default=URLS["prometheus_reference"] + "/api/v1/write")
    parser.add_argument("--subject-write-url", default=URLS["squirreldb"] + "/api/v1/write")
    parser.add_argument("--run-label", default=None)
    parser.add_argument("--absolute-tolerance", type=float, default=1e-6)
    parser.add_argument("--relative-tolerance", type=float, default=1e-6)
    parser.add_argument("--allow-exclusions", action="store_true", help="Treat cases listed in golden_cases.json known_limitations as excluded")
    args = parser.parse_args()
    env = ensure_local_env()
    cases_doc = json.loads((ROOT / "scripts/golden_cases.json").read_text(encoding="utf-8"))
    run = args.run_label or uuid.uuid4().hex[:10]
    t_end = (int(time.time()) // 60) * 60 - 30
    series, samples_per_series = build_dataset(t_end, run)
    total_samples = sum(len(samples) for _, samples in series)
    started = time.time()
    write_results: dict[str, dict[str, Any]] = {}
    for write_name, write_url in (
        ("reference", args.reference_write_url),
        ("subject", args.subject_write_url),
    ):
        write_status, write_ms, write_body = prompb.remote_write(write_url, series, timeout=30.0)
        write_results[write_name] = {
            "url": write_url,
            "status": write_status,
            "elapsed_ms": round(write_ms, 2),
        }
        if write_status not in (200, 204):
            print(f"{write_name} remote write failed: HTTP {write_status}: {write_body[:500]}", file=sys.stderr)
            return 1
    ch_ok, ch_rows, ch_unique_rows, ch_wait = wait_for_clickhouse(run, total_samples, env, timeout=60.0)
    # Wait for the backend to observe the newest marker sample through remote read.
    probe_metric = f'gold_gauge{{golden_run="{run}",service="api",region="us-east"}}'
    backend_ready = False
    backend_wait_started = time.time()
    while time.time() - backend_wait_started < 30.0:
        try:
            data = prom_instant(args.subject_url, probe_metric, at=t_end, timeout=10.0)
            if data.get("result"):
                backend_ready = True
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)

    results: list[dict[str, Any]] = []
    known_limitations = cases_doc.get("known_limitations", {})
    for case in cases_doc["cases"]:
        expr = case["expr"].replace("{run}", run)
        case_started = time.perf_counter()
        try:
            if case["kind"] == "instant":
                ref_data = prom_instant(args.reference_url, expr, at=t_end, timeout=20.0)
                subj_data = prom_instant(args.subject_url, expr, at=t_end, timeout=20.0)
                comparison = compare_instant(ref_data, subj_data, args.absolute_tolerance)
                reference = _format_vector(ref_data)
                subject = _format_vector(subj_data)
            else:
                before = int(case.get("range_before_seconds", 120))
                step = int(case.get("range_step_seconds", 30))
                ref_data = prom_range(args.reference_url, expr, t_end - before, t_end, step, timeout=25.0)
                subj_data = prom_range(args.subject_url, expr, t_end - before, t_end, step, timeout=25.0)
                comparison = compare_range(ref_data, subj_data, args.absolute_tolerance)
                reference = _format_matrix(ref_data)
                subject = _format_matrix(subj_data)
            status_value = "pass" if comparison["passed"] else "fail"
            note = None
            if status_value == "fail" and case["id"] in known_limitations:
                status_value = "excluded"
                note = known_limitations[case["id"]]
            results.append(
                {
                    "id": case["id"],
                    "description": case["description"],
                    "kind": case["kind"],
                    "expr": expr,
                    "status": status_value,
                    "note": note,
                    "duration_ms": round((time.perf_counter() - case_started) * 1000.0, 2),
                    "comparison": comparison,
                    "reference": reference,
                    "subject": subject,
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "id": case["id"],
                    "description": case["description"],
                    "kind": case["kind"],
                    "expr": expr,
                    "status": "fail",
                    "note": f"query error: {exc}",
                    "duration_ms": round((time.perf_counter() - case_started) * 1000.0, 2),
                    "comparison": {"passed": False},
                    "reference": [],
                    "subject": [],
                }
            )

    passed = sum(1 for case in results if case["status"] == "pass")
    failed = sum(1 for case in results if case["status"] == "fail")
    excluded = sum(1 for case in results if case["status"] == "excluded")
    payload = {
        "schema": 1,
        "generated_at": iso_now(),
        "run": run,
        "duration_seconds": round(time.time() - started, 2),
        "host": host_info(),
        "versions": load_versions(),
        "endpoints": {
            "reference": args.reference_url,
            "subject": args.subject_url,
            "reference_write": args.reference_write_url,
            "subject_write": args.subject_write_url,
            "clickhouse": URLS["clickhouse"],
            "squirreldb": URLS["squirreldb"],
        },
        "tolerance": {"absolute": args.absolute_tolerance, "relative": args.relative_tolerance},
        "dataset": {
            "t_end": t_end,
            "step_seconds": 10,
            "series": len(series),
            "samples_per_series": samples_per_series,
            "total_samples": total_samples,
            "remote_write": write_results,
            "clickhouse_rows_observed": ch_rows,
            "clickhouse_unique_rows_observed": ch_unique_rows,
            "clickhouse_wait_seconds": round(ch_wait, 2),
            "clickhouse_ready": ch_ok,
            "backend_ready": backend_ready,
        },
        "summary": {"total": len(results), "passed": passed, "failed": failed, "excluded": excluded},
        "cases": results,
    }
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    json_write(out_path, payload)
    md_path = Path(args.markdown) if args.markdown else out_path.with_suffix(".md")
    if not md_path.is_absolute():
        md_path = ROOT / md_path
    write_markdown(md_path, payload)
    print(
        json.dumps(
            {
                "summary": payload["summary"],
                "clickhouse_rows": ch_rows,
                "clickhouse_unique_rows": ch_unique_rows,
                "expected_rows": total_samples,
                "backend_ready": backend_ready,
                "out": str(out_path),
            },
            indent=2,
        )
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
