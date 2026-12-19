# GitHub clone replay

On 2026-12-19, `https://github.com/zerosoul13/prometheus-clickhouse` was cloned into a clean directory at commit `918dc2b3cd271940aa1c07a38e87f0cce0ebf11a`. The full native sequence was replayed from that public clone. The native pinned-binary stack was used because Docker and `talosctl` were unavailable on the host.

The cloned commit contained the code, manifests, dashboards, and tests verified below. Subsequent commits added this replay record and its links, and changed the downloader User-Agent in `scripts/bootstrap_native.py` so GitHub Actions can fetch the Grafana plugin; the stack behavior verified here was not changed.

## Commands replayed

```bash
make validate
make bootstrap
make up
make verify
make bench
make down
```

## Results

| Check | Result | Evidence |
| --- | --- | --- |
| Static validation | Passed at 2026-12-19T22:44:22Z: 43 unit tests, 9 shell scripts, 8 Prometheus configs, and both Kustomize overlays (23 resources each) validated. | [remote-clone-validation.txt](remote-clone-validation.txt) |
| Golden PromQL suite | Passed at 2026-12-19T22:45:23Z for run `5b2a128f71`: 30 of 30 cases, 465 of 465 unique ClickHouse rows, maximum absolute difference 0. | [remote-clone-golden-results.md](remote-clone-golden-results.md), [JSON](remote-clone-golden-results.json) |
| Live path and Grafana | Passed at 2026-12-19T22:46:01Z for run `b9c42e3207`: 52 of 52 checks, including a `42.0` write/read round trip, both healthy datasources, and all 25 provisioned dashboard panels returning data. The schema capture found 11 tables and 34,967 `tsdb_data` rows. | [remote-clone-verify-results.md](remote-clone-verify-results.md), [JSON](remote-clone-verify-results.json), [schema](remote-clone-clickhouse-schema.md) |
| Load tests | Passed at 2026-12-19T22:47:56Z for run `da4b65b78b`: 5 of 5 scenarios, zero write/flush/WAL/query errors, 114.18 seconds total, and 7.58x cumulative `tsdb_data` compression across 207,370 rows. | [remote-clone-bench-results.md](remote-clone-bench-results.md), [JSON](remote-clone-bench-results.json) |

## Scope and limits

- The replay ran on the same shared WSL2 host as the primary benchmark; host load and process contention still apply. Host details are in [remote-clone-bench-results.json](remote-clone-bench-results.json).
- The replay used the native pinned-binary stack. Docker Compose and Talos deployment remain statically validated only on this host.
- The replay reused the verified pinned download cache; `make bootstrap` still verified and extracted every binary and the Grafana plugin into the clone.
- The clone contained only files tracked by Git; no local `.work` state or generated credentials were present.
