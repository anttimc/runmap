# Routing storage cleanup — 2026-11-25

The user requested removal of unused legacy SQLite files after the
[routing baseline](2026-11-25-routing-baseline.md). Cleanup removed 16 database
paths representing 14 unique files, plus two obsolete prototype symlinks.
Unique logical file sizes total 14.99 GiB; filesystem available space increased
by 15.06 GiB during deletion. Hard-linked names are counted once.

The [cleanup manifest](2026-11-25-routing-storage-cleanup.json) preserves every
deleted path, size, allocation, inode/link count, and SHA-256, together with
protected paths and post-cleanup validation. No candidate had an open handle.
No active source-code/configuration reference selected these obsolete files.

## Removed generations

- The schema-2 network backup and the network/numeric pair in
  `data/paths/tertiary-rebuild/previous-20261025-123736`.
- Historical numeric-v1, pre-policy-union, policy-union, separate-hill, and
  split-hill generations in the main prepared-data directory. All hard-linked
  names of the obsolete policy-union and split-hill files were removed.
- Old pre-movement and intermediate signal-map databases. The current signal
  database and its active hard-linked alias were retained.
- The uncompressed compact prototype in
  `artifacts/hill-fix-2026-11-13/compact`, including its two source symlinks;
  the now-empty prototype directory was removed.
- The packed-input backup from before the identity fix.
- Numeric-v2 and uncompressed packed-input conversion intermediates for the
  November 25 regional coverage control. Its compressed generation and source
  network/graph/measurement files remain available.

## Retained data

The default application still uses numeric-v2 with raw packed inputs. Cleanup
does not switch it to the optional compressed generation.

| Main prepared file | Approximate size | Role |
| --- | ---: | --- |
| `network.sqlite` | 5.0 GiB | Shared network, geometry, inspection, and route output |
| `numeric-routing-v2.sqlite` | 611 MiB | Active default numeric routing |
| `routing-inputs-v1.sqlite` | 869 MiB | Active default packed observations |
| `environment-join.sqlite` | 293 MiB | Matching environment source |
| `signals.sqlite` | 11 MiB | Matching signal source |

Current hard-linked rebuild aliases of the active network/numeric files remain;
they do not duplicate storage. The active `signals-map-movements-v2.sqlite`
alias also remains because running workers have it open.

The full compressed pair remains under
`artifacts/hill-fix-2026-11-13/compressed`: approximately 313 MiB of topology and
317 MiB of compressed inputs. The regional compressed pair also remains.
Benchmark captures, reports, scenarios, prepared graphs, terrain measurements,
and acquisition sources were preserved. Dated reports describe their original
measurement state; this manifest records which historical binaries were later
removed.

Default v2/raw, full compressed, and regional compressed datasets were reopened
after cleanup. Each completed the saved local distance request with the same
complete-response fingerprint as its November 25 baseline.

## Recreating regional conversion inputs

The installed regional compressed pair does not require its old converter
inputs. To recreate those inputs from its retained source network, use:

```sh
uv run --offline --no-sync python -m runmap.cli paths export-numeric \
  artifacts/routing-baseline-2026-11-25/coverage-16km/network.sqlite \
  artifacts/routing-baseline-2026-11-25/coverage-16km/numeric-routing-v2.sqlite
uv run --offline --no-sync python -m runmap.paths.routing_inputs \
  artifacts/routing-baseline-2026-11-25/coverage-16km/numeric-routing-v2.sqlite \
  artifacts/routing-baseline-2026-11-25/coverage-16km/routing-inputs-v1.sqlite
```

These destinations must be absent. This reproduces the hill-only control;
environment and signal sources remain unconfigured. Use the recorded matching
models/code when reproducing historical measurements.
