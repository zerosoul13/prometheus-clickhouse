# Fresh-checkout replay

On 2026-12-19, the repository tree was exported into an empty directory with no `.work` data, local secrets, or previous runtime state. The pinned download cache was reused, but `make bootstrap` verified checksums and extracted every binary and Grafana plugin into the new directory. The native pinned-binary stack was used because Docker and `talosctl` were unavailable on the host.

This replay shows that the repository tree is self-contained apart from downloading pinned artifacts. It was a clean export of the working tree before GitHub publication rather than a remote `git clone`.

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
| Static validation | Passed at 2026-12-19T22:33:53Z: 43 unit tests, 9 shell scripts, 8 Prometheus configs, and both Kustomize overlays (23 resources each) validated. | [fresh-clone-validation.txt](fresh-clone-validation.txt) |
| Golden PromQL suite | Passed at 2026-12-19T22:34:56Z: 30 of 30 cases, 465 of 465 rows, maximum absolute difference 0. | [fresh-clone-golden-results.md](fresh-clone-golden-results.md), [JSON](fresh-clone-golden-results.json) |
| Live path and Grafana | Passed at 2026-12-19T22:35:30Z: 52 of 52 checks, including a `42.0` write/read round trip, both healthy datasources, and all 25 provisioned dashboard panels returning data. Schema capture found 11 tables and 29,171 `tsdb_data` rows. | [fresh-clone-verify-results.md](fresh-clone-verify-results.md), [JSON](fresh-clone-verify-results.json) |
| Load tests | Passed at 2026-12-19T22:37:30Z: 5 of 5 scenarios, zero write/flush/WAL/query errors, 119.4 seconds total, and 7.64x cumulative `tsdb_data` compression. | [fresh-clone-bench-results.md](fresh-clone-bench-results.md), [JSON](fresh-clone-bench-results.json) |

## Scope and limits

- The replay ran on the shared WSL2 host used for the primary benchmark; host load and process contention still apply. See the captured host details in [fresh-clone-bench-results.json](fresh-clone-bench-results.json).
- The replay used the native pinned-binary stack. Docker Compose and Talos deployment remain statically validated only on this host.
- The replay reused the verified pinned download cache, so it did not download the binaries again; `make bootstrap` still checked and extracted them into the clean checkout.
- The clean export contained only files tracked by Git; no local `.work` state or generated credentials were copied into it.
