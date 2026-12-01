# Distance-only landmark experiment, 2026-11-27

This opt-in experiment follows the [coordinated-loading report](2026-11-26-routing-coordination.md).
The [measurement record](2026-11-27-landmark-routing.json) preserves preparation
identities, source/native hashes, commands, requests, all timing samples, retry
metadata, and untimed same-graph leg comparisons. Normal API routing retains its
geometric heuristic; these results do not select a production landmark count.

## Implementation and scope

- Prepare a nested sequence of at most 32 landmarks by deterministic farthest-point
  sampling on the largest weak component of an undirected relaxed distance graph.
  Compute directed distances both to and from each landmark over the full network.
- Store float32 values and use conservative float64 interval subtraction, including
  preprocessing error allowances. Support partial endpoints, access restrictions,
  nonnegative preferences, signal movement states, and reopening improved labels.
- Validate source/file identities; map immutable tables and attach only local graph
  rows under a separate bounded attachment allowance. The experimental benchmark
  attaches rows on every window attempt; production caching/admission is unchanged.

Current contracts belong to [scalability](../../routing-scalability.md#landmark-experiment),
[format](../../numeric-routing-format.md#experimental-landmark-artifact),
[mathematics](../../reference/routing-mathematics.md), and
[development commands](../../development.md#landmark-routing-experiment).

## Preparation and memory

The capital-area source has **481,967 nodes**. Preparing 32 landmarks
takes 5.03 s for graph/table preparation (final file hashing
and publication are excluded from that timer). Directed float32 values occupy
123,383,680 bytes including the NumPy header; node IDs add
3,855,864 bytes. NumPy 2.5.4 and SciPy
1.18.1 perform offline preparation.

Routing retention is 128 MiB. Attachment has a separate **512 MiB** allowance
for selection, serialization, native copying, and index temporaries. A pilot
at 256 MiB rejected the largest 32-landmark attachment; its incomplete regional
timings are excluded. Mapped pages and process RSS are outside that allowance.
Every subset reads a prefix of the same 32-landmark artifact, so disk file size
and startup checksum work are fixed; attached memory and bound evaluation vary.

## Local complete-request timings

Repeated medians in milliseconds (three repeats per scenario):

| Scenario | Geometry | 8 | 16 | 32 |
| --- | ---: | ---: | ---: | ---: |
| local_distance | 6.45 | 6.48 | 6.86 | 7.23 |
| local_shaped | 22.63 | 22.62 | 23.83 | 25.60 |
| local_hills | 31.47 | 33.13 | 34.69 | 37.77 |

Median attachment time and peak retained table bytes per variant:

| Landmarks | Attachment ms/request | Peak attached bytes |
| --- | ---: | ---: |
| 0 | 0.00 | 0 |
| 8 | 1.31 | 1,636,992 |
| 16 | 1.84 | 3,273,984 |
| 32 | 2.77 | 6,547,968 |

## Regional complete-request timings

Repeated medians in milliseconds (three repeats per scenario):

| Scenario | Geometry | 8 | 16 | 32 |
| --- | ---: | ---: | ---: | ---: |
| leppavaara_distance | 311.82 | 275.38 | 320.38 | 361.45 |
| leppavaara_shaped | 971.97 | 431.15 | 457.54 | 509.91 |
| leppavaara_hills | 1444.45 | 1500.30 | 1547.68 | 1689.12 |
| leppavaara_moved | 1185.75 | 1237.15 | 1290.02 | 1401.03 |
| leppavaara_mixed | 4051.88 | 4023.95 | 4184.25 | 4413.61 |
| helsinki_distance | 204.55 | 199.06 | 200.59 | 217.46 |
| helsinki_shaped | 702.17 | 700.97 | 338.85 | 367.87 |
| helsinki_hills | 998.42 | 1031.58 | 1180.77 | 1250.30 |
| helsinki_moved | 838.94 | 857.50 | 898.97 | 980.07 |
| helsinki_mixed | 2757.32 | 2758.30 | 2831.28 | 3058.84 |
| espoo_distance | 137.99 | 116.54 | 141.36 | 136.94 |
| espoo_shaped | 366.42 | 150.51 | 162.19 | 174.54 |
| espoo_hills | 561.44 | 523.08 | 563.20 | 611.24 |
| espoo_moved | 406.99 | 429.74 | 434.49 | 467.36 |
| espoo_mixed | 1523.17 | 1515.02 | 1589.95 | 1654.99 |

Median attachment time and peak retained table bytes per variant:

| Landmarks | Attachment ms/request | Peak attached bytes |
| --- | ---: | ---: |
| 0 | 0.00 | 0 |
| 8 | 15.55 | 29,939,648 |
| 16 | 18.89 | 59,879,296 |
| 32 | 27.90 | 119,758,592 |

## Interpretation

Eight landmarks is generally the fastest ALT subset in these workloads. Sixteen
improves the Helsinki shaped case; 32 is slower than the smaller subsets despite
additional pruning. Local routes show little complete-request gain and regress
as landmark count rises. This supports comparing active subsets rather than
assuming all prepared landmarks should participate in every search.

The large shaped-case gains include changed window retries, not just faster
search on a fixed graph. Leppävaara and Espoo shaped requests avoid one expansion
with 8 landmarks; Helsinki shaped requests avoid one with 16 or 32. Returned
routes remain identical in these samples. For example, Leppävaara shaped falls
from 972 to 431 ms with 8, and Helsinki shaped falls from 702 to 339 ms with 16.
The longest mixed case remains about four seconds; distance-only ALT does not
resolve its loading and preference-cost work. Production activation and a
universal landmark count are not justified by these results.

Across regional same-graph validation legs, expanded states fall by 10.15%,
11.20%, and 11.85% for 8, 16, and 32 respectively. Each percentage uses its own
matched geometric control: the compared areas differ when retries change.
The small additional pruning explains why larger subsets can cost more than
they save. Regional process peak RSS is 1,820.9 MiB, including all variants and
untimed validation; it is not a per-subset memory comparison.

## Correctness and measurement boundaries

The record contains **288 timed requests** and **328 untimed same-graph leg comparisons**.
Same-graph comparisons match costs in 328/328 cases
(relative tolerance 1e-10, absolute tolerance 1e-5 equivalent metres). Full-request
cost/status comparisons match in 288/288 samples; route hashes match in
288/288 samples. Every sample retains its status and retry details.

Fresh application stores run sequentially in one process, in subset order
0/8/16/32. Repeat 0 is the first request per scenario; reported medians use the
three later sequences. Startup verifies the full mapped files and is reported
separately. Timed requests include snapping, per-area attachment, preparation,
search, retries, selected-route output, and JSON; they exclude HTTP, browser,
and the additional validation pass. OS cache, thermals, and power state are
uncontrolled. Three repeats provide descriptive medians, not robust tails.
Peak RSS is a process high-water mark across variants, not isolated per-variant
resident memory. These are serial local observations, not deployment acceptance.

ALT can change which frontier nodes are visited and therefore heuristic window
retries. Equal-cost path ties can change a subsequent leg’s reuse penalties.
Full-request differences must be distinguished from the same-graph leg checks;
neither proves optimality outside the loaded area.

Validation: **564 Python tests and 749 subtests**, **26 Rust tests**, Clippy
with warnings denied, and whitespace checks. Tests cover directed/disconnected
graphs, nested 8/16/32 tables, rounding boundaries, partial and same-segment
endpoints, policies, hills/environment/shape/reuse/signal costs, identities,
checksums, memory guards, and expired deadlines.

Remaining work: alternate regional placement and held-out routes, independently
weighted cost components, retention of local table rows, production memory/admission
integration, browser/deployment acceptance, and the deferred cold-storage checks.
See the [roadmap](../../roadmap.md#next-routing-responsiveness-and-scaling).
