# Routing loading improvements, 2026-11-25

This follows the [routing baseline](2026-11-25-routing-baseline.md). The
[complete measurement record](2026-11-25-routing-loading.json) preserves 16 worker
reports, all individual samples, commands, artifact checksums, and code hashes.

## Changes

- Covering indexes separate startup identity scans from payload pages. Checksum
  records use equivalent canonical encoding with less Python overhead. Startup
  still hashes every ordered identity record and verifies paired identities.
- Topology and packed-input stores pipeline at most two records, overlapping
  serialized reads/decompression with independent native validation. Cache updates
  and SQLite access remain on the caller under the dataset preparation lock.
- Native preference attachment reuses the graph's segment/length lookup instead
  of constructing another area-wide length map. Duplicate, missing, and mismatched
  chainage validation remains mandatory.
- The converter can republish an existing compressed pair with indexes without
  recompressing payloads. It verifies stored sizes/checksums before publication.
  Source files and running services remain unchanged.

The indexes add approximately 48.7 MiB to this generation. The prepared pair is
`artifacts/routing-loading-2026-11-25/indexed/`; use the existing network,
environment, signal, and raster sources with it. Runtime setup and publication
instructions are in [development](../../development.md#export-a-sqlite-network-dataset).

## Method and limits

Same M5/16 GiB machine, full source identity, 128 MiB routing retention, scenarios,
planner settings, and optional sources as the baseline. OS caches were
uncontrolled; no purge was attempted. The user-deferred cold-cache check remains
pending. Each worker starts with empty application caches.

The control package uses the pre-change native library and three pre-change
loader modules from `cdea700872285ff5324a9a0413c7955da24d63e7`, with the current
benchmark harness. Its native checksum matches the original baseline. The new
worker uses the rebuilt release library and newly indexed copy of the same pair.
Both artifacts preserve the routing-input and network identities.

The main comparison runs 15 first requests, three ordered repeats (45 requests),
then ten paired batches (20 requests) per generation: 160 requests total.
The indexed run precedes the control. Early indexed first-pass requests overlapped
the focused test suite, so those first-pass times are **excluded from activation
comparisons**. Repeated and paired requests ran after those tests finished.

Twelve separate workers measure hill/mixed activation (three per generation and
channel), each with one repeat: 24 requests. Control/new order alternates between
rounds. Two further full-coverage workers run the three fixed local scenarios
with ten repeats: 66 requests. These give 250 complete requests overall.
The 30-request intermediate pilot is excluded; it predates the final native and
topology-loading changes.

Three repeats per long scenario are descriptive, not reliable tail estimates.
The benchmark includes preparation, search, response construction and JSON;
HTTP/browser latency was not remeasured. This does not establish visible-update
or deployment acceptance.

## Startup and loading

Across six independent fresh workers per generation, startup median falls from
**810 ms to 295 ms** (64% lower).
The single multistart startup observations were 1404/305 ms;
use the independent workers for the comparison.

For the longest mixed case, repeated median preparation falls from
1957 to
1761 ms.
Independent fresh mixed preparation medians are
1992/
1834 ms.

Fresh hill requests range from
1462–
1576 ms for the control and
1425–
2084 ms after the change.
First activation remains variable; the startup improvement is clearer than the
activation result.

## Complete-request repeated medians

| Scenario | Control ms | New ms | Change |
| --- | ---: | ---: | ---: |
| leppavaara_distance | 257 | 295 | +15.1% |
| leppavaara_shaped | 1022 | 1005 | -1.7% |
| leppavaara_hills | 1508 | 1470 | -2.5% |
| leppavaara_moved | 1206 | 1167 | -3.3% |
| leppavaara_mixed | 4444 | 4220 | -5.0% |
| helsinki_distance | 232 | 240 | +3.6% |
| helsinki_shaped | 830 | 708 | -14.8% |
| helsinki_hills | 1080 | 987 | -8.6% |
| helsinki_moved | 856 | 820 | -4.2% |
| helsinki_mixed | 2913 | 2733 | -6.2% |
| espoo_distance | 139 | 128 | -8.0% |
| espoo_shaped | 377 | 372 | -1.2% |
| espoo_hills | 662 | 560 | -15.4% |
| espoo_moved | 418 | 408 | -2.4% |
| espoo_mixed | 1634 | 1535 | -6.0% |

The distance-only Leppävaara end-to-end median rises despite preparation falling
from 163
to 148 ms.
Its unchanged SQLite segment-count phase has medians of
16/
69 ms, showing the
variation outside the loader. The three samples do not establish an end-to-end
improvement for every scenario.

Paired throughput rises from 1.162 to
1.264 requests/s. Whole-worker peak RSS is
1345/1102 MiB for control/new;
these are process high-water marks, not limits. Final local retention is identical
at 67,722,796 bytes. Local repeated medians remain about 6 ms distance-only,
22 ms shaped, and 31 ms hills.

## Validation and remaining work

All 250 responses match the control hashes, including first and concurrent
requests. All 15 multistart hashes also match the archived November 25 baseline.
All responses complete. The 96 focused Python tests and 23 Rust unit tests pass;
formatting and whitespace checks pass. Coverage includes stale/corrupt inputs,
attachment coverage and chainage, failed attachment recovery, partial/reverse
routes, cache eviction, independent search lifetimes, deadlines, bounded pipeline
ordering, and unchanged payloads in indexed republication.

The dataset lock still serializes unrelated requests. Each new area still merges
connection indexes and builds selected channel maps. Two pending records bound
the queue, while active requests retain additional graphs, chunks, and search
state; total in-flight memory admission remains outstanding. First hill activation,
merged index reuse, broader deployment/browser checks, and landmark search remain
in the [roadmap](../../roadmap.md#next-routing-responsiveness-and-scaling).
