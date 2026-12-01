# Measure routing performance

Measure complete backend requests and browser updates separately. Record the
dataset, enabled preferences, retention budget, worker count, and OS-cache state.
The commands below reproduce dated baselines; their paths and budgets describe
those experiments rather than current deployment defaults. See
[numeric routing](numeric-routing.md) for current configuration.

[Development overview](../development.md) · [Documentation index](../README.md)

## Routing performance baselines

Use `benchmark_routing_edits` with a saved scenario array to measure changed
preferences and endpoints. Each entry has a unique `name`, WGS84 `home` and
`turnaround` coordinate pairs, and optional API `preferences` and `settings`.
The [November 25 baseline](../archive/history/2026-11-25-routing-baseline.md) records
the measured scenarios, conditions, artifact identities, and results.

```sh
uv run --offline --no-sync python -m runmap.experiments.benchmark_routing_edits \
  artifacts/hill-fix-2026-11-13/compressed/network.sqlite \
  --scenarios docs/archive/history/2026-11-25-routing-scenarios.json \
  --repeats 10 --concurrency 2 --concurrent-batches 20 \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --report artifacts/routing-baseline/edits.json
```

The command creates a fresh worker. It records startup identity-scan phases,
first-pass and repeated request phases, cache accounting, response fingerprints,
process peak RSS, and empirical percentiles. Sustained concurrency uses paired
requests for the first and last scenarios; `--concurrent-batches` defaults to the
serial repeat count. Concurrent requests disable global phase instrumentation.
All repeated and concurrent responses are compared with their first-pass
fingerprints. Peak RSS is a process high-water mark, not current resident memory.
Use a one-entry scenario file in independent workers to measure first channel
activation. Empty application caches do not establish cold OS storage.
For retention comparisons, run the same ordered settings edits in independent
workers with `--cache-mib 128`, `--cache-mib 512`, and `--cache-mib 1024`.
Keep endpoints and enabled preference channels fixed so changes in request weights
can reuse the same prepared inputs. Compare `numeric_prepare`, payload-read call
counts, retained graphs/indexes, and process peak RSS as well as total latency.
The [November 30 retention experiment](../archive/history/2026-11-30-routing-retention.md)
records this comparison on the maintained-path dataset and current square windows.
`--os-cache-note` records an external storage-cache procedure; the harness does
not reset caches itself. Preserve its actual command, timestamps, and exit status.
The November 25 report distinguishes user-deferred OS-cache-cold checks from
the completed fresh-worker measurements.

For a coverage control from the same source snapshot and unchanged terrain
samples, use a new destination and EPSG:3067 bounds in metres:

```sh
uv run --offline --no-sync python -m runmap.experiments.prepare_routing_benchmark \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/routing-baseline/local-control \
  --bounds 369828 6669508 385828 6685508
```

This re-prepares boundary/access features and publishes new dataset and
measurement identities, followed by a numeric-v2 export. It preserves original
segment records and sampled measurements; it does not invent extra coverage.
Compare interior requests, record their route/traversal fingerprints and lengths,
and check boundary retries before attributing a difference to coverage size.

For browser timing, use the real API and Vite servers above and an isolated Chrome
debugger on port 9234. Headless rendering needs
`--use-angle=swiftshader --enable-unsafe-swiftshader`; record whether software or
hardware rendering was used. Run:

```sh
node web/scripts/benchmark-routing.mjs \
  docs/archive/history/2026-11-25-routing-scenarios.json \
  artifacts/routing-baseline/browser.json 10
```

`RUNMAP_DEBUG_PORT` and `RUNMAP_WEB_ORIGIN` override the debugger and page origins.
The script opens and closes its own tab, exposes the map through the development
module, and uses actual planner controls and HTTP responses. It measures from
control edits and an immediate explicit Generate action until the route source
is loaded and a rendered route feature is present. Header receipt, body receipt
and JSON decoding, and route drawing have cumulative timestamps from the edit.
Byte sizes describe re-encoded decoded JSON rather than transport bytes.
The initial viewport becomes idle before timing. The current UI requires Generate;
human waiting before that action is excluded. Intermediate pins and automatic
regeneration are not exercised. Reports are saved after every sample so failures
retain partial evidence. Fix viewport, network, hardware, worker count, and
percentile before comparing runs; local measurements do not establish general
interaction acceptance.
