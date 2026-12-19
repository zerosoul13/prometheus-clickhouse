#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.common import ROOT, URLS, ensure_local_env, iso_now, json_write, load_versions  # noqa: E402
from lib.http import clickhouse_json, clickhouse_query  # noqa: E402


CORE_TABLES = ("tsdb_data", "tsdb_tags", "tsdb_data_agg_15m")


def capture(env: dict[str, str]) -> dict[str, Any]:
    user = env["CLICKHOUSE_USER"]
    password = env["CLICKHOUSE_PASSWORD"]

    tables_sql = (
        "SELECT database, name, engine, partition_key, sorting_key, primary_key, "
        "total_rows, total_bytes, create_table_query "
        "FROM system.tables WHERE database = 'prometheus' ORDER BY name"
    )
    tables = clickhouse_json(URLS["clickhouse"], tables_sql, user, password)["data"]
    for table in tables:
        if table["name"] in CORE_TABLES:
            table["ddl"] = clickhouse_query(
                URLS["clickhouse"],
                f"SHOW CREATE TABLE prometheus.{table['name']} FORMAT TSVRaw",
                user,
                password,
            ).strip()

    version = clickhouse_json(URLS["clickhouse"], "SELECT version() AS version", user, password)["data"][0]["version"]
    ttl = clickhouse_json(
        URLS["clickhouse"],
        "SELECT min(row_ttl_days) AS min_ttl_days, max(row_ttl_days) AS max_ttl_days FROM prometheus.tsdb_data",
        user,
        password,
    )["data"][0]
    parts = clickhouse_json(
        URLS["clickhouse"],
        "SELECT partition, sum(rows) AS rows, sum(bytes_on_disk) AS bytes_on_disk, "
        "sum(data_uncompressed_bytes) AS uncompressed_bytes "
        "FROM system.parts WHERE database = 'prometheus' AND table = 'tsdb_data' AND active "
        "GROUP BY partition ORDER BY partition",
        user,
        password,
    )["data"]
    total_rows = sum(int(row["rows"]) for row in parts)
    total_bytes = sum(int(row["bytes_on_disk"]) for row in parts)
    uncompressed_bytes = sum(int(row["uncompressed_bytes"]) for row in parts)
    compression_ratio = (uncompressed_bytes / total_bytes) if total_bytes else 0.0

    versions = load_versions()
    return {
        "schema": 1,
        "captured_at": iso_now(),
        "endpoint": URLS["clickhouse"],
        "clickhouse_version": version,
        "squirreldb_version": versions["images"]["squirreldb"]["version"],
        "database": "prometheus",
        "configured_default_ttl": "720h (30 days); per-row row_ttl_days observed in tsdb_data",
        "ttl_probe": ttl,
        "tables": tables,
        "tsdb_data_storage": {
            "parts": parts,
            "total_rows": total_rows,
            "total_bytes_on_disk": total_bytes,
            "total_uncompressed_bytes": uncompressed_bytes,
            "compression_ratio": round(compression_ratio, 3),
        },
    }


def write_sql(path: Path, payload: dict[str, Any]) -> None:
    lines = [
        "-- ClickHouse DDL captured from the live stack.",
        f"-- Captured: {payload['captured_at']}",
        f"-- ClickHouse: {payload['clickhouse_version']}",
        f"-- SquirrelDB: {payload['squirreldb_version']}",
        "",
    ]
    for table in payload["tables"]:
        if "ddl" in table:
            lines.extend([f"-- {table['name']}", table["ddl"] + ";", ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def write_markdown(path: Path, payload: dict[str, Any]) -> None:
    storage = payload["tsdb_data_storage"]
    lines = [
        "# ClickHouse schema and storage evidence",
        "",
        f"Captured {payload['captured_at']} from ClickHouse {payload['clickhouse_version']} with SquirrelDB {payload['squirreldb_version']}.",
        "",
        f"- Database: `{payload['database']}`",
        f"- Configured default TTL: {payload['configured_default_ttl']}",
        f"- Live `row_ttl_days`: min `{payload['ttl_probe']['min_ttl_days']}`, max `{payload['ttl_probe']['max_ttl_days']}`",
        f"- `tsdb_data` rows: {storage['total_rows']}, on disk: {storage['total_bytes_on_disk']} bytes, uncompressed: {storage['total_uncompressed_bytes']} bytes, ratio: {storage['compression_ratio']}x",
        "",
        "## Tables",
        "",
        "| Table | Engine | Partition key | Sorting key | Rows | Bytes on disk |",
        "| --- | --- | --- | --- | ---: | ---: |",
    ]
    for table in payload["tables"]:
        lines.append(
            "| `{name}` | `{engine}` | `{partition}` | `{sort}` | {rows} | {bytes} |".format(
                name=table["name"],
                engine=table["engine"],
                partition=table.get("partition_key") or "",
                sort=table.get("sorting_key") or "",
                rows=table.get("total_rows") if table.get("total_rows") is not None else "",
                bytes=table.get("total_bytes") if table.get("total_bytes") is not None else "",
            )
        )
    lines.extend(
        [
            "",
            "## `tsdb_data` DDL",
            "",
            "```sql",
            next((table["ddl"] for table in payload["tables"] if table["name"] == "tsdb_data"), ""),
            "```",
            "",
            "Full DDL for all core tables is in `docs/evidence/clickhouse-schema.sql`; raw JSON is in `docs/evidence/clickhouse-schema.json`.",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture live ClickHouse schema, TTL, and compression evidence")
    parser.add_argument("--out", default="docs/evidence/clickhouse-schema.json")
    args = parser.parse_args()
    env = ensure_local_env()
    payload = capture(env)
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    json_write(out_path, payload)
    write_sql(out_path.with_suffix(".sql"), payload)
    write_markdown(out_path.with_suffix(".md"), payload)
    print(json.dumps({"out": str(out_path), "tables": len(payload["tables"]), "rows": payload["tsdb_data_storage"]["total_rows"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
