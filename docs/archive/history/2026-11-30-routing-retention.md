# Routing retention across center-penalty edits — 2026-11-30

Increasing retention to 1 GiB eliminates repeated topology and preference payload reads in all three measured mixed-preference cases. Median numeric preparation falls from 1.12–2.57 seconds at 128 MiB to 0.12–0.26 seconds at 1 GiB. Search remains the largest repeated-request phase. This is a cache-size experiment on existing square windows; circular selection and larger initial areas are not implemented or measured here.

## Repeated edits

Each cell summarizes nine requests: center-avoidance ratios 0.18, 0.24, and 0.30, in that order, repeated three times after one initial sweep. All other settings, endpoints, and enabled channels stay fixed. These are pooled medians over a settings sweep, not percentiles for a single fixed request. Times include snapping, area checks, preparation, both search attempts, rendering and JSON serialization; startup, HTTP and browser work are excluded.

| Area | Retention budget | Total median | Preparation median | Search median | Input payload reads/request, median |
| --- | ---: | ---: | ---: | ---: | ---: |
| Leppavaara | 128 MiB | 5.10 s | 2.57 s | 2.01 s | 15,456 |
| Leppavaara | 512 MiB | 4.59 s | 2.23 s | 2.03 s | 15,456 |
| Leppavaara | 1024 MiB | 2.41 s | 0.26 s | 2.00 s | 0 |
| Helsinki | 128 MiB | 3.14 s | 1.71 s | 1.31 s | 10,905 |
| Helsinki | 512 MiB | 2.59 s | 1.08 s | 1.31 s | 6,969 |
| Helsinki | 1024 MiB | 1.65 s | 0.21 s | 1.32 s | 0 |
| Espoo | 128 MiB | 1.86 s | 1.12 s | 0.65 s | 7,422 |
| Espoo | 512 MiB | 0.84 s | 0.12 s | 0.64 s | 0 |
| Espoo | 1024 MiB | 0.85 s | 0.12 s | 0.65 s | 0 |

At 512 MiB, Espoo retains the reusable data, while Helsinki and Leppävaara still reread preference payloads. At 1 GiB, all repeated samples have zero topology and input payload-read calls. Enabling a previously unused channel, moving endpoints to new chunks, or eviction by other requests can still require loading.

All 108 requests complete. Full route and response fingerprints match both across repeated sweeps and across budgets for each of the nine settings scenarios. Every request still expands once: the cache avoids rereads, but this experiment does not remove repeated planning. The active working-memory allowance remains 8 GiB.

## Retained data and memory

| Area | Budget | Final accounted retention | Retained area graphs | Merged indexes | Process peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Leppavaara | 128 MiB | 128 MiB | 0 | 0 | 1509 MiB |
| Leppavaara | 512 MiB | 503 MiB | 0 | 1 | 1224 MiB |
| Leppavaara | 1024 MiB | 758 MiB | 0 | 2 | 1354 MiB |
| Helsinki | 128 MiB | 128 MiB | 0 | 0 | 935 MiB |
| Helsinki | 512 MiB | 448 MiB | 0 | 1 | 917 MiB |
| Helsinki | 1024 MiB | 593 MiB | 0 | 2 | 922 MiB |
| Espoo | 128 MiB | 128 MiB | 0 | 0 | 691 MiB |
| Espoo | 512 MiB | 425 MiB | 0 | 2 | 677 MiB |
| Espoo | 1024 MiB | 858 MiB | 1 | 2 | 679 MiB |

Leppävaara and Helsinki retain no complete area graphs even at 1 GiB. Chunks, packed preference inputs, and merged indexes provide the observed improvement; request preparation still selects segments and attaches native input lookups. Accounting conservatively charges shared allocations in multiple places, so retained accounted bytes are not unique heap bytes. Peak RSS is a fresh worker high-water mark including startup and first-pass work, not current retained memory. A larger budget did not consistently increase RSS in this sample; allocator churn and transient allocations also matter.

A 1 GiB budget is the useful next configuration to validate for these larger mixed-preference workloads. This experiment changes no API defaults. Multiple processes each have their own cache, and deployment/concurrent-user/browser acceptance remains outstanding.

## Dataset and measurement boundaries

Each area/budget pair runs serially in a fresh process with empty application caches. Budgets run in order 128, 512, 1024 MiB, and areas in order Leppävaara, Helsinki, Espoo. OS caches are uncontrolled, and the order is not randomized. Repeated medians establish warm-process reuse, not cold-storage latency or production percentiles. Coarse phase instrumentation is enabled; nested and overlapping worker phase times must not be summed.

The experiment uses the November 30 maintained-path dataset also used for the [Gaussian footprint report](2026-11-30-gaussian-search-footprints.md), the current Gaussian approximate heuristic, `numeric-routing-v2.sqlite`, and uncompressed `routing-inputs-v1.sqlite`. The older November 25 compact generation is incompatible with the current feature model. Absolute timings and memory thresholds here therefore do not establish the behavior of a compact schema-3/compressed schema-2 pair. The report preserves runtime/native hashes, feature/input identities, source hashes, first-pass samples, all repeated samples, cache contents, and the exact commands.

## Reproduction

Extract the three scenario files from the archived [measurement JSON](2026-11-30-routing-retention.json):

```sh
uv run --no-sync python - <<'PY'
import json
from pathlib import Path
report = json.loads(Path("docs/archive/history/2026-11-30-routing-retention.json").read_text())
root = Path("artifacts/retention-2026-11-30")
root.mkdir(parents=True, exist_ok=True)
for area, scenarios in report["scenarios"].items():
    (root / f"{area}-scenarios.json").write_text(json.dumps(scenarios, indent=2) + "\n")
PY
```

Then run each area in a fresh worker for each budget (the benchmark CLI creates the worker). Example:

```sh
uv run \
  --no-sync python -m runmap.experiments.benchmark_routing_edits data/paths/prepared/helsinki-capital-area/network.sqlite \
  --scenarios artifacts/retention-2026-11-30/leppavaara-scenarios.json \
  --cache-mib 128 \
  --repeats 3 \
  --timeout-s 60 \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --report artifacts/retention-2026-11-30/leppavaara-128.json
```

Repeat with `--cache-mib 512` and `--cache-mib 1024`, changing the report filename, and with the Helsinki and Espoo scenario files. See [retention configuration](../../development.md#export-a-sqlite-network-dataset) and [benchmark boundaries](../../development.md#routing-performance-baselines).
