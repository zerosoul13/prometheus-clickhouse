#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("RUNTIME_DIR", str(ROOT / ".runtime")))
DL = RUNTIME / "dl"


def log(message: str) -> None:
    print(f"[bootstrap] {message}", flush=True)


def digest_file(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, destination: Path, expected: str, algorithm: str) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if digest_file(destination, algorithm) == expected:
            log(f"cached {destination.relative_to(ROOT)}")
            return destination
        log(f"checksum mismatch for cached {destination.name}; downloading again")
        destination.unlink()
    partial = destination.with_suffix(destination.suffix + ".part")
    log(f"downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "prometheus-clickhouse-bootstrap/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as output:
        shutil.copyfileobj(response, output, length=1024 * 1024)
    actual = digest_file(partial, algorithm)
    if actual != expected:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"{algorithm} mismatch for {url}: expected {expected}, got {actual}")
    partial.replace(destination)
    log(f"verified {destination.name} ({algorithm})")
    return destination


def extract_tar(archive: Path, destination: Path, strip_prefix: str = "", match_prefix: str = "") -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:*") as tar:
        members: list[tarfile.TarInfo] = []
        for member in tar.getmembers():
            if match_prefix and not member.name.startswith(match_prefix):
                continue
            if strip_prefix:
                if not member.name.startswith(strip_prefix):
                    continue
                relative = member.name[len(strip_prefix) :].lstrip("/")
            else:
                relative = member.name.lstrip("/")
            if not relative or relative.startswith("..") or "/../" in f"/{relative}/":
                continue
            member.name = relative
            members.append(member)
        tar.extractall(destination, members=members, filter="data")


def extract_zip(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts:
                raise RuntimeError(f"unsafe zip member: {name}")
        bundle.extractall(destination)
        for info in bundle.infolist():
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                os.chmod(destination / info.filename, mode)


def verify_binary(path: Path, expected: str, label: str) -> None:
    if not path.exists():
        raise RuntimeError(f"missing extracted {label} binary at {path}")
    actual = digest_file(path, "sha256")
    if actual != expected:
        raise RuntimeError(f"binary checksum mismatch for {label}: expected {expected}, got {actual}")
    os.chmod(path, 0o755)
    log(f"verified {label} binary")


def bootstrap(force: bool = False, validate_only: bool = False) -> None:
    versions: dict[str, Any] = json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))
    native = versions["native"]
    DL.mkdir(parents=True, exist_ok=True)

    if not validate_only:
        clickhouse = native["clickhouse"]
        if force or not Path(RUNTIME / "clickhouse/usr/bin/clickhouse").exists():
            archive = download(clickhouse["url"], DL / "clickhouse.tgz", clickhouse["archive_sha512"], "sha512")
            log("extracting ClickHouse")
            target = RUNTIME / "clickhouse"
            if target.exists():
                shutil.rmtree(target)
            extract_tar(archive, target, strip_prefix="clickhouse-common-static-26.8.70.13/")
        verify_binary(RUNTIME / "clickhouse/usr/bin/clickhouse", clickhouse["binary_sha256"], "ClickHouse")

    prometheus = native["prometheus"]
    if force or not Path(RUNTIME / "prometheus/prometheus").exists():
        archive = download(prometheus["url"], DL / "prometheus.tgz", prometheus["archive_sha256"], "sha256")
        log("extracting Prometheus")
        target = RUNTIME / "prometheus"
        if target.exists():
            shutil.rmtree(target)
        extract_tar(archive, target, strip_prefix="prometheus-3.17.0.linux-amd64/")
    verify_binary(RUNTIME / "prometheus/prometheus", prometheus["binary_sha256"], "Prometheus")
    verify_binary(RUNTIME / "prometheus/promtool", prometheus["promtool_sha256"], "promtool")

    if not validate_only:
        grafana = native["grafana"]
        if force or not Path(RUNTIME / "grafana/bin/grafana").exists():
            archive = download(grafana["url"], DL / "grafana.tgz", grafana["archive_sha256"], "sha256")
            log("extracting Grafana")
            target = RUNTIME / "grafana"
            if target.exists():
                shutil.rmtree(target)
            extract_tar(archive, target, strip_prefix="grafana-13.4.0/")
        verify_binary(RUNTIME / "grafana/bin/grafana", grafana["binary_sha256"], "Grafana")

        squirreldb = native["squirreldb"]
        archive = download(squirreldb["url"], DL / "squirreldb.bin", squirreldb["binary_sha256"], "sha256")
        target = RUNTIME / "squirreldb/squirreldb"
        target.parent.mkdir(parents=True, exist_ok=True)
        if force or not target.exists() or digest_file(target, "sha256") != squirreldb["binary_sha256"]:
            shutil.copy2(archive, target)
        verify_binary(target, squirreldb["binary_sha256"], "SquirrelDB")

    kubectl = native["kubectl"]
    archive = download(kubectl["url"], DL / "kubectl", kubectl["binary_sha256"], "sha256")
    target = RUNTIME / "bin/kubectl"
    target.parent.mkdir(parents=True, exist_ok=True)
    if force or not target.exists() or digest_file(target, "sha256") != kubectl["binary_sha256"]:
        shutil.copy2(archive, target)
    verify_binary(target, kubectl["binary_sha256"], "kubectl")

    kubeconform = native["kubeconform"]
    archive = download(kubeconform["url"], DL / "kubeconform.tgz", kubeconform["archive_sha256"], "sha256")
    target = RUNTIME / "bin/kubeconform"
    if force or not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        extract_tar(archive, target.parent, match_prefix="kubeconform")
        os.chmod(target, 0o755)
    verify_binary(target, kubeconform["binary_sha256"], "kubeconform")

    if not validate_only:
        plugin = versions["grafana_plugin"]
        archive = download(plugin["url"], DL / "clickhouse-plugin.zip", plugin["sha256"], "sha256")
        plugin_dir = RUNTIME / "plugins/grafana-clickhouse-datasource"
        if force or not (plugin_dir / "plugin.json").exists():
            log("extracting Grafana ClickHouse plugin")
            if plugin_dir.exists():
                shutil.rmtree(plugin_dir)
            extract_zip(archive, RUNTIME / "plugins")
        if not (plugin_dir / "plugin.json").exists():
            raise RuntimeError(f"Grafana ClickHouse plugin missing after extraction at {plugin_dir}")
        for candidate in plugin_dir.glob("gpx_*"):
            if candidate.is_file():
                os.chmod(candidate, candidate.stat().st_mode | 0o111)
    log("bootstrap complete")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify pinned native binaries for prometheus-clickhouse")
    parser.add_argument("--force", action="store_true", help="Re-download and re-extract every artifact")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Only fetch the tools required by `make validate` (Prometheus/promtool, kubectl, kubeconform)",
    )
    args = parser.parse_args()
    try:
        bootstrap(force=args.force, validate_only=args.validate_only)
    except Exception as exc:  # noqa: BLE001
        print(f"[bootstrap] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
