# Coordinated routing loads, 2026-11-26

This follows the [baseline](2026-11-25-routing-baseline.md) and
[indexed-loading change](2026-11-25-routing-loading.md). The
[measurement record](2026-11-26-routing-coordination.json) preserves ten worker
reports, all 450 samples, workloads, commands, source hashes, and validation.

## Delivered behavior

- Native connection indexes are immutable and shared between area selections.
  The topology store retains merged indexes when they fit beside their chunk
  owners. Selection and frontier flags remain local; changed chunk sets still
  require a merge.
- Packed preference lookups cover loaded chunks and can be reused across bounds
  for the same ordered chunk set and enabled channels. Source coverage validation
  prevents expanding a selection beyond partially prepared inputs.
- Identical chunk loads, merges, and preparations coalesce. Unrelated loads use
  bounded independent readers, with short locks for cache accounting. Healthy
  waiters retry if their producer expires or is cancelled.
- Graphs reserve conservative working memory before loading and hold their leases
  through search. Admission metadata is cached within retention. Numeric headers
  use incremental BLOB reads; uncompressed inputs use their stored byte sizes.
- Page sessions and increasing request revisions cancel superseded HTTP runs.
  Disconnects also cancel work. Python guards and native checks share the token;
  loading workers bind it once for their lifetime. HTTP admission bounds active
  and waiting jobs and releases slots after worker cleanup.

Existing artifact formats and planner cost semantics are unchanged. No database
was rewritten. Rebuild the native extension and restart the API to activate the
new interfaces. Existing user services were not stopped or reconfigured.

Current contracts and configuration belong to [development](../../development.md#export-a-sqlite-network-dataset),
[API](../../reference/api.md#errors-outside-run-results),
[numeric format](../../numeric-routing-format.md), and [architecture](../../architecture.md#reusing-graph-data).

## Workloads and scope

Same M5/16 GiB machine, full source identity, optional sources, 128 MiB retention,
15-second planner deadline, and compressed pair as the November 25 follow-up.
The control is the committed `b48381d` implementation and its saved native release.
The verified workers use the final rebuilt loader. Both read the same indexed
compressed pair; the format probes also read the retained raw v2/v1 pair.

- Multistart: 15 first requests, three serial repeats, ten paired batches per
  generation: 160 requests. Pairs combine Leppävaara distance with Espoo mixed.
- Related edits: hills and moved endpoints, three repeats and ten paired batches
  per generation: 56 requests.
- Fixed local routes: three scenarios and ten repeats per generation: 66 requests.
- Raw packed format: hills/mixed first requests and one repeat per generation:
  8 requests.
- Small endpoint moves: twenty positions with three repeats per generation:
  160 requests. The [saved workload](2026-11-26-routing-drag-scenarios.json) moves
  the turnaround in one-microdegree longitude/latitude steps, about 2–3 metres
  overall. This isolates reuse with mostly unchanged chunk sets, not general
  long-distance dragging or browser interaction acceptance.

Only the listed `control-*`/`verified-*` reports are included. Earlier pilots
predate final admission caching, header reads, and native builder optimizations.
The controls preceded the final verified sequence; these are separate workers,
not randomized interleaved trials. OS caches and thermal/power state were
uncontrolled. Three long-run repeats give descriptive medians, not robust tails.
Backend timings include preparation, search, response construction, and JSON;
HTTP admission, active cancellation, and browser rendering were tested separately
and are excluded from these planner timing samples. The user-deferred OS-cold
check remains pending; no cache purge was attempted.

## Results

For the twenty small-move cases, the median of their repeated request medians
falls from **39.2 to 32.1 ms** (18% lower).
Median preparation across those cases falls from **8.10 to
0.62 ms**. The topology store retains two merged connection sets.
This is the clear reuse improvement; it does not represent every endpoint edit.

Related paired throughput is 1.308/1.390 requests/s for
control/new (+6.3%). Fixed local requests remain approximately
6 ms distance-only, 23 ms shaped, and 32 ms hills. Existing raw files return
identical responses; their first-load timings remain more variable.

Long multistart request medians show a remaining cost when complete indexes and
channels cannot fit retention:

| Scenario | Control ms | New ms | Change |
| --- | ---: | ---: | ---: |
| leppavaara_distance | 253 | 336 | +32.5% |
| leppavaara_shaped | 954 | 1032 | +8.2% |
| leppavaara_hills | 1432 | 1521 | +6.2% |
| leppavaara_moved | 1170 | 1202 | +2.8% |
| leppavaara_mixed | 4042 | 4155 | +2.8% |
| helsinki_distance | 197 | 219 | +11.3% |
| helsinki_shaped | 696 | 739 | +6.1% |
| helsinki_hills | 993 | 1037 | +4.5% |
| helsinki_moved | 825 | 845 | +2.3% |
| helsinki_mixed | 2751 | 2800 | +1.8% |
| espoo_distance | 129 | 140 | +8.8% |
| espoo_shaped | 365 | 385 | +5.4% |
| espoo_hills | 559 | 588 | +5.1% |
| espoo_moved | 406 | 415 | +2.3% |
| espoo_mixed | 1509 | 1550 | +2.7% |

For the longest mixed case, median preparation is
1729/
1814 ms for control/new.
Main paired throughput is 1.220/1.170
requests/s. Large uncached requests have modest measured overhead rather than a
general speedup; incremental changed-set reuse and oversized-area loading remain
outstanding. Do not interpret these few samples as a production regression bound.

## Memory, correctness, and cancellation

All 450 responses are complete and match control hashes, including raw/compressed
formats, moved endpoints, repeats, and paired requests. The 15 multistart hashes
also match the original November 25 baseline. Every worker ends with zero active
working reservations; retained bytes stay within 128 MiB. Peak admitted working
allowances across verified workers are 5.46 GiB against the 8 GiB default.
These are conservative graph/search allowances, not measured resident bytes.
Main worker peak RSS is 1100/1097 MiB
for control/new. SQLite caches, active graph references, Python allocation, and OS
cache prevent treating either cache/admission setting as a process RSS cap.

Validation passes: **560 Python tests and 721 subtests, 23 Rust tests, 41 web
tests**, TypeScript/Vite build, formatting, and whitespace checks. Focused tests
prove independent native preparation overlaps, related loads coalesce, a cancelled
leader does not poison a healthy waiter, memory waits cancel, failed preparation
releases reservations, and zero retention still works. They also cover changed
selection/frontier flags over shared indexes, full/partial input coverage,
interruption during native validation, HTTP session supersession/disconnects,
bounded admission and slot recovery, stale revisions, and the actual ASGI route.

Remaining acceptance: actual browser rapid-edit cancellation and latency under
intended deployment load; hard process-level memory limits; cold storage; reuse
across changed chunk sets and oversized working areas. See the
[roadmap](../../roadmap.md#next-routing-responsiveness-and-scaling). Landmark search
and incremental network expansion were not implemented in this loading change.
