# Circular loading with 1 GiB retention — 2026-12-01

A disk of radius 1.1 times endpoint separation reduces repeated mixed-preference request medians by 45–46% relative to the existing square in these three settings sweeps. It avoids all retries in Leppävaara and retries only at the strongest tested center penalty in Helsinki and Espoo. Radius 1.0 is insufficient: two Leppävaara settings hit the segment limit on expansion, and Helsinki/Espoo retain their retries.

All 136 completed requests return the same route fingerprints and integrated leg costs as their corresponding larger-window controls (maximum absolute leg-cost difference: 0.0). Eight radius-1.0 Leppävaara requests return `area_limited` at the ordinary 650,000-segment limit. No defaults change: circular loading is an opt-in programmatic trial, and normal HTTP planning still uses square windows with the configured cache budget.

## Repeated-edit latency

Each worker runs center-avoidance ratios 0.18, 0.24, and 0.30 in order, followed by three repeated sweeps. Endpoints, Gaussian guidance, all enabled hill/environment/signal channels, and the 1 GiB retention budget stay fixed. Each area/variant starts in a fresh process. Times include complete backend planning and JSON serialization, excluding startup, HTTP, and browser work.

| Area | Region | Completed repeated requests | Total median | Preparation median | Retries at 0.18 / 0.24 / 0.30 |
| --- | --- | ---: | ---: | ---: | --- |
| Leppavaara | Square, side 1.5d | 9/9 | 2.46 s | 0.27 s | 1 / 1 / 1 |
| Leppavaara | Disk, radius d | 3/9 | 1.28 s | 0.14 s | 0 / 1* / 1* |
| Leppavaara | Disk, radius 1.1d | 9/9 | 1.34 s | 0.15 s | 0 / 0 / 0 |
| Leppavaara | Control square, side 3.3d | 9/9 | 1.43 s | 0.17 s | 0 / 0 / 0 |
| Helsinki | Square, side 1.5d | 9/9 | 1.63 s | 0.21 s | 1 / 1 / 1 |
| Helsinki | Disk, radius d | 9/9 | 1.86 s | 0.25 s | 1 / 1 / 1 |
| Helsinki | Disk, radius 1.1d | 9/9 | 0.88 s | 0.09 s | 0 / 0 / 1 |
| Helsinki | Control square, side 3.3d | 9/9 | 0.88 s | 0.14 s | 0 / 0 / 0 |
| Espoo | Square, side 1.5d | 9/9 | 0.91 s | 0.13 s | 1 / 1 / 1 |
| Espoo | Disk, radius d | 9/9 | 1.01 s | 0.15 s | 1 / 1 / 1 |
| Espoo | Disk, radius 1.1d | 9/9 | 0.49 s | 0.05 s | 0 / 0 / 1 |
| Espoo | Control square, side 3.3d | 9/9 | 0.38 s | 0.00 s | 0 / 0 / 0 |

`d` is snapped endpoint separation. Medians pool nine repeated requests over three settings; the incomplete radius-d variant reports its three successful requests only and cannot be compared as a successful full sweep. A starred retry ends at the segment limit before decoding the expanded graph.

The pooled medians hide a penalty-dependent boundary:

| Area | Center avoidance | Existing square median | Radius-1.1d disk median | Disk retries |
| --- | ---: | ---: | ---: | ---: |
| Leppavaara | 0.18 | 2.38 s | 1.28 s | 0 |
| Leppavaara | 0.24 | 2.46 s | 1.34 s | 0 |
| Leppavaara | 0.30 | 3.07 s | 1.45 s | 0 |
| Helsinki | 0.18 | 1.59 s | 0.84 s | 0 |
| Helsinki | 0.24 | 1.63 s | 0.87 s | 0 |
| Helsinki | 0.30 | 1.71 s | 2.09 s | 1 |
| Espoo | 0.18 | 0.84 s | 0.43 s | 0 |
| Espoo | 0.24 | 0.88 s | 0.43 s | 0 |
| Espoo | 0.30 | 0.91 s | 1.08 s | 1 |

At avoidance 0.30, Helsinki and Espoo are slower with the radius-1.1d disk because they still retry and the doubled disk is larger than the old expanded square. Their larger-square controls finish without retries in 0.96 s and 0.42 s respectively. The experiment supports a larger initial area, but does not establish one radius that stays responsive throughout center-penalty adjustments. Smaller expansion steps, stronger-penalty initial sizing, or retaining the successful expanded region across edits remain follow-up options.

## First load, chunk selection, and memory

| Area | Region | First request | Initial chunks | Stored topology selected | Retained topology buffers | Peak process RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Leppavaara | Square, side 1.5d | 7.30 s | 1,891 | 155.5 MiB | 110.7 MiB | 1189 MiB |
| Leppavaara | Disk, radius 1.1d | 3.44 s | 2,457 | 196.3 MiB | 139.9 MiB | 1105 MiB |
| Leppavaara | Control square, side 3.3d | 4.01 s | 3,415 | 241.5 MiB | 172.3 MiB | 1080 MiB |
| Helsinki | Square, side 1.5d | 3.91 s | 1,255 | 104.6 MiB | 74.4 MiB | 1211 MiB |
| Helsinki | Disk, radius 1.1d | 2.24 s | 1,762 | 146.2 MiB | 104.1 MiB | 1030 MiB |
| Helsinki | Control square, side 3.3d | 2.91 s | 2,524 | 196.6 MiB | 140.2 MiB | 1122 MiB |
| Espoo | Square, side 1.5d | 2.65 s | 719 | 61.6 MiB | 43.9 MiB | 681 MiB |
| Espoo | Disk, radius 1.1d | 1.26 s | 1,006 | 84.2 MiB | 60.1 MiB | 822 MiB |
| Espoo | Control square, side 3.3d | 1.82 s | 1,928 | 148.1 MiB | 105.6 MiB | 686 MiB |

Initial chunk/payload columns describe only the first area attempt. First request includes every attempt for avoidance 0.18, with empty application caches and uncontrolled OS caches; subsequent first-sweep settings already benefit from retained data. Topology sizes omit preference channels and indexes. Stored topology includes legacy hill columns; the loader discards those columns when packed hill inputs are available, leaving smaller retained topology buffers. Selected stored bytes describe candidate payload volume, not actual cache-miss reads. Raw `topology_payload_bytes` records the retained topology buffers. Peak RSS includes startup, initial/repeated sweeps, temporary allocations and allocator retention; it is not the final cache size. The larger-square control is faster than the disk in Espoo partly because the complete prepared area graph fits retention, avoiding repeated selection/input attachment. Raw reports preserve graph/index/input retention counts.

## Implementation and checks

Circular selection queries the existing square R-tree envelope and rejects chunk envelopes outside the disk before payload reads. Native selection applies the same nearest-envelope-distance test to segments before incidence/frontier calculation. Whole intersecting segments remain available, including long crossings with both endpoints outside. Input channels follow the selected chunks; graph cache identities distinguish disk and square selections. Native reselection prevents expanding partially prepared disk inputs into an uncovered square, while full-chunk inputs retain their ordinary reuse contract.

Area admission measures disk area, source-segment admission uses the disk-envelope predicate, boundary proximity is radial, and retries double radius. Attempt metadata exposes `circular` alongside the disk envelope. No new artifact format or preprocessing is needed. Implementation details and commands are in the [development guide](../../development.md#circular-loading-trial), [numeric selection contract](../../numeric-routing-format.md#export-and-read), and [API metadata](../../reference/api.md#bounded-search-areas).

Validation: 590 Python tests and 807 subtests pass, with one optional trace-build test skipped. All 29 Rust tests pass; Clippy with warnings denied and Rust formatting checks pass. New tests cover corner exclusion, tangency, full crossings, Python/native selection agreement, radial area sizing, retry/limit behavior, square/disk cache separation, and partial/full input coverage. The archived reports preserve native/runtime identity; current query results and native topology-only normalization were audited against recorded chunk counts and retained payload sizes after behavior-preserving query factoring/formatting.

## Reproduction and limits

Use the current November 30 maintained-path network, `numeric-routing-v2.sqlite`, uncompressed `routing-inputs-v1.sqlite`, matching environment join/raster bundle, and signals. These are the same artifact generation as the [retention comparison](2026-11-30-routing-retention.md). Extract the three scenario files using that report’s reproduction snippet; no scenario settings changed. Rebuild the release native extension, then run each area with each variant in a separate process. Example:

```sh
uv run \
  --no-sync python -m runmap.experiments.benchmark_circular_loading data/paths/prepared/helsinki-capital-area/network.sqlite \
  --scenarios artifacts/retention-2026-11-30/helsinki-scenarios.json \
  --variant disk1.1 \
  --cache-mib 1024 \
  --repeats 3 \
  --timeout-s 60 \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --report artifacts/circular-2026-12-01/helsinki-disk1.1.json
```

The [measurement JSON](2026-12-01-circular-loading.json) contains all 12 worker reports and commands, exact scenarios, integrated leg costs, per-attempt chunks, phase/read counts, cache states, limits and quality checks. Variants run in square/disk1/disk1.1/control order, areas in Leppävaara/Helsinki/Espoo order; OS caches are not reset, and order is not randomized. Coarse phase timers nest and overlap. Larger-square controls raise area/segment admission to 10,000 km²/1,000,000 segments; all other variants retain ordinary 2,500 km²/650,000-segment limits, with an 8 GiB active working allowance. Equal sampled routes do not establish global optimality: Gaussian guidance and frontier-driven expansion remain approximate. Concurrent users, cold-storage performance, deployment memory, held-out routes and browser responsiveness remain unvalidated.
