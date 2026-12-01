# Directed disk expansion and limit messages — 2026-12-01

Numeric run retries now grow radius by 1.5× and shift the center toward reached frontier nodes. The bounded shift retains the previous disk and grows on every side. This replaces symmetric radius doubling while preserving the initial 1.1× endpoint-separation radius, 1 GiB retention, and existing area/segment/memory/retry limits. The reference square fallback and exploration keep their existing expansion rules.

The UI distinguishes excessive region area, too many source paths, working-memory admission, and exhausted expansion attempts. It suggests reducing loop width or moving endpoints closer for round trips, and closer endpoints for one-way routes. Missing or unknown reason fields receive a generic planning-limit message. Status remains in the existing live status element.

## Shift amount

For each reached frontier, take its unit direction from the current center. Shift by one quarter of the old radius times the mean direction, then multiply radius by 1.5. Opposing directions cancel and distant endpoints of whole crossing segments do not dominate through distance. When no frontier was reached, traversed near-boundary route points supply direction. With no directional evidence the center stays fixed. The shift is at most 0.25r, so the expanded disk contains the previous disk with a buffer of at least 0.25r on its least-expanded side. See the [mathematical contract](../../reference/routing-mathematics.md).

| Case | Old radius | New radius | Actual center shift |
| --- | ---: | ---: | ---: |
| leppavaara_wide | 14.91 km | 22.36 km | 0.29 km |
| leppavaara_shorter_wide | 13.46 km | 20.19 km | 0.58 km |
| helsinki | 10.83 km | 16.24 km | 2.66 km |
| espoo | 9.12 km | 13.67 km | 2.21 km |

The two wide Leppävaara requests previously failed after doubling: one exceeded 2,500 km² and the other exceeded 650,000 source segments. Both now complete after one expansion with costs identical to their successful square controls. Nine existing mixed-preference settings cases also complete with matching larger-window control costs. Their exact scenarios and native/runtime identity are in the [measurement JSON](2026-12-01-directed-expansion.json). These are cost checks, not a proof of global optimality or route-quality acceptance.

## Expansion timing and reads

Each of four profile cases uses an independent process, one first request and three repeated identical requests, with 1 GiB retention and the same November 30 maintained-path dataset, uncompressed inputs, and Gaussian guidance as the [circular loading trial](2026-12-01-circular-loading.md). OS caches are uncontrolled. First expansion follows preparation/search of the initial disk, so part of the expanded data is already cached. Coarse instrumentation is enabled; timings are descriptive local measurements, excluding HTTP/browser work.

| Case | Center calculation, repeated median | First expanded-graph preparation | Repeated expanded-graph preparation, median |
| --- | ---: | ---: | ---: |
| leppavaara_wide | 0.126 ms | 2.25 s | 176 ms |
| leppavaara_shorter_wide | 0.165 ms | 1.31 s | 173 ms |
| helsinki | 0.055 ms | 1.20 s | 145 ms |
| espoo | 0.016 ms | 0.81 s | 88 ms |

Center calculation includes native coordinate lookup and disk arithmetic. Expanded-graph preparation includes region/chunk selection, cache access, payload decoding on misses, connection/index preparation and input attachment. The planner then reruns its candidate searches; that search time is outside the preparation column. First-request timing is not cold-storage acceptance.

| Case | Initial chunks | Expanded chunks | Added chunks / topology payload reads on first expansion | Input payload reads on first expansion |
| --- | ---: | ---: | ---: | ---: |
| leppavaara_wide | 2457 | 3233 | 776 | 2328 |
| leppavaara_shorter_wide | 2246 | 3046 | 800 | 2400 |
| helsinki | 1762 | 2383 | 621 | 1863 |
| espoo | 1006 | 1644 | 638 | 1914 |

In these profiles every first-expansion payload read belongs to an added chunk: cached initial data is reused. Each added spatial chunk has three enabled input channels. Repeated expansions read zero topology and input payloads. Metadata selection still queries the entire expanded disk, and changed chunk sets need merged connections/indexes; this is not persistent incremental graph traversal.

A geometric-difference query could identify added chunk IDs, but the previous chunk owners/indexes must still be retained or recoverable. Excluding the old disk alone after eviction would omit data needed for search. Spatial chunk envelopes also cross both regions; operate on selected chunk identities rather than dropping every chunk intersecting the old area. The existing cache-miss contract already avoids retained payload rereads, so ring selection alone would not eliminate graph assembly or search.

## Validation and reproduction

All 27 diagnostic/profile requests complete and match their respective control leg costs. The profile windows satisfy radius ratio 1.5, center shift at most 0.25r, and containment. Unit/integration tests cover directional and opposing frontiers, crossing segments, active-node coordinate lookup, actual shifted retries, and message fallbacks/mode-specific advice. The full suite passes 593 Python tests plus 808 subtests (one optional trace test skipped), 42 web tests, and 29 Rust tests. The production web build, Clippy with warnings denied, formatting, and whitespace checks pass.

To reproduce a profile, write one of the preserved worker `scenarios` arrays to a JSON file and run the [circular-loading benchmark](../../development.md#circular-loading-trial) with `--variant disk1.1 --cache-mib 1024 --repeats 3 --timeout-s 60` and the matching environment/raster arguments. Reports now include per-attempt `preparation_ms`, payload-read `phase_calls`, and `expansion_ms` for coordinate lookup and geometry. Preserve first/repeated cache states and compare costs with the supplied controls. The original circular-trial report preserves its historical symmetric-doubling measurements. Concurrency, cold-storage performance, browser latency, held-out routes and source-edge behavior remain outstanding.
