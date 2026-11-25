# Routing baseline — 2026-11-25

This report extends the [compact-hill measurements](2026-11-13-compact-hill-inputs.md)
with multiple starts, sustained paired requests, first channel activation,
coverage controls, and real browser requests. Measurements and acceptance are
separate: the one-second visible-update target remains an acceptance criterion,
not a description of current behavior.

## Conditions

Measurements use an Apple M5 MacBook Air with ten CPU cores and 16 GiB RAM,
macOS 26.6.2 ARM64, the installed release native extension, a 128 MiB routing
retention budget, and one Python worker. Serial and paired backend runs are
separate. The intended comparison percentile is empirical p95; p50 and p99 are
also retained. Ten serial repetitions and twenty paired batches characterize
these local cases, not a production latency distribution.

Requests recompute routes; exact-response cache hits are not used. Backend
timings include response JSON serialization and exclude HTTP and drawing.
Phase measurements are nested and must not be summed. Only the first request
in an ordered sequence starts with empty application caches. Worker startup,
first requests, first activation after other channels, and repeated edits are
reported separately. OS cache state is uncontrolled unless an individual run
records an explicit successful cache-reset procedure.

The scenarios cover Leppävaara, Helsinki, and Espoo, with distance-only, shaped,
hills High, moved endpoint, and mixed-preference requests. Mixed requests enable
hills, signals, greenery, water, and traffic Low. All candidates and their lengths
are recorded: some Leppävaara hill candidates exceed 40 km and must not be used
to claim acceptance for the up-to-40-km target. The moved endpoint is not an
implemented intermediate route pin.

Raw captures and preparation products are retained under
[`artifacts/routing-baseline-2026-11-25`](../../../artifacts/routing-baseline-2026-11-25).
The [consolidated JSON](2026-11-25-routing-baseline.json) preserves individual
samples, phase timings, request/cache states, memory, fingerprints, browser
conditions, and the separate first-worker cases. Unchanged request bodies are
deduplicated by scenario name. No planner implementation or original prepared
source was changed during these measurements.


## Repeated edits and visible updates

All values are milliseconds. Backend rows have ten serial samples after one
ordered first pass. Browser rows have ten samples after a separate first pass,
using the same requests with real HTTP and no mocked route responses.

| Request | Legacy backend p50 | Compressed backend p50 | Browser p50 | Browser p95 |
| --- | ---: | ---: | ---: | ---: |
| leppavaara distance | 611 | 315 | 514 | 631 |
| leppavaara shaped | 1,083 | 1,024 | 1,359 | 1,471 |
| leppavaara hills | 1,281 | 1,492 | 1,790 | 1,973 |
| leppavaara moved | 1,233 | 1,193 | 1,481 | 1,771 |
| leppavaara mixed | 15,339 deadline | 4,390 | 4,697 | 5,003 |
| helsinki distance | 501 | 253 | 518 | 638 |
| helsinki shaped | 860 | 777 | 1,066 | 1,137 |
| helsinki hills | 882 | 1,045 | 1,294 | 1,438 |
| helsinki moved | 878 | 843 | 1,156 | 1,274 |
| helsinki mixed | 14,135 | 2,936 | 3,213 | 3,359 |
| espoo distance | 307 | 158 | 256 | 311 |
| espoo shaped | 600 | 446 | 632 | 672 |
| espoo hills | 488 | 586 | 841 | 907 |
| espoo moved | 466 | 415 | 676 | 1,007 |
| espoo mixed | 9,232 | 1,604 | 1,988 | 2,187 |

The legacy Leppävaara mixed request consistently reaches its 15-second deadline;
its timing is a failure observation, not completed-route latency. All other
serial requests and all paired concurrent requests complete. The 14 completed
legacy first-pass responses match the compressed responses exactly, excluding
elapsed time. Repeated and concurrent fingerprints remain stable in both formats.
The mixed-case median improvements are about 5.8× in Espoo and 4.8× in Helsinki.

Under pressure from multiple starts and mixed channels, the repeated hills-High
activation rows are 17–20% slower with compressed inputs than legacy. Moved
endpoint edits that immediately reuse those hills are faster with compressed
inputs. This distinction matters: “repeated” does not imply that every channel
chunk remains cached. In Leppävaara, compressed hill preparation takes 643 ms
versus 452 ms for legacy, including 153 ms reading/decompressing input payloads
and 42 ms validating native input chunks. Search itself is similar, 610/620 ms.

The compressed Leppävaara mixed request spends about 1,949 ms preparing and
2,132 ms searching. Helsinki is 1,419/1,377 ms and Espoo 902/619 ms. Improving
loading alone cannot deliver the target for these longer mixed requests.

### Browser boundary

Chrome 158.0.8127.90 runs headless with SwiftShader, a 1440×1000 CSS-pixel
viewport at device scale 1, and no network throttling. Vite runs on port 5174 and
proxies the single benchmark API worker on 18525. Existing development servers
are not stopped or reconfigured. A six-request pilot against the default API
validates the browser driver and is excluded from these results. The final
isolated worker receives no route requests before its first pass.
Other host activity and CPU frequency are not
controlled. The initial viewport becomes idle before timing begins.

The benchmark changes actual controls and immediately clicks Generate. It stops
only after the new route source is loaded and a route feature is present in a
MapLibre render. Header receipt, body receipt/JSON decoding, and rendered-route
timestamps are cumulative from the edit. JSON byte sizes are re-encoded decoded
bodies, not transport byte counts. Human delay before Generate, physical screen
scanout, automatic regeneration, intermediate pins, and hardware-GPU/mobile
acceptance are outside this measurement.

All 165 browser requests complete, have stable per-scenario fingerprints, and
render route features. No uncaught browser exceptions are recorded. Only five
of the 15 repeated cases have empirical p95 below one second. Two Leppävaara
hill scenarios include candidates longer than 40 km; excluding them leaves five
of 13 entirely within-target cases below one second. In particular, the 38.54 km
shaped and 39.63 km mixed workloads miss the target. The first visible
Leppävaara distance-only response takes 1,883 ms; it is a first-area observation,
not an OS-cache-cold result. Software rendering and ten samples do not establish
production percentiles or normal-desktop acceptance.

## Sustained paired requests and memory

Twenty paired batches compare Leppävaara distance-only with Espoo mixed
preferences. Each pair begins together; the next pair waits for both requests.
This is a bounded closed-loop contention test, not an open-loop load test.

| Metric | Legacy | Compressed |
| --- | ---: | ---: |
| Paired requests completed | 40/40 | 40/40 |
| Total paired-batch time | 186.45 s | 35.22 s |
| Throughput, including harness overhead | 0.215 requests/s | 1.136 requests/s |
| Distance-only p95 | 2,787 ms | 655 ms |
| Mixed-preference p95 | 9,573 ms | 1,864 ms |
| Whole-worker peak RSS | 2,529 MiB | 1,127 MiB |

The RSS row covers the entire ordered/paired worker, not just concurrency.
Both retain a 128 MiB routing-cache budget. This bounds accounted retention,
not total or in-flight RSS. Concurrent samples disable global phase patches;
their fingerprinting overhead is outside per-request latency but inside batch
throughput. These short sustained runs do not establish a long-running memory
plateau, cancellation behavior, admission limits, or deployment capacity.

## Independent fresh workers

Each entry below summarizes three independent workers. Startup is data opening
and validation, separate from first-request latency; process import/startup is
not included in that column. Each first request is followed by one repeated
request. OS storage caches are uncontrolled.

| Format | Median startup, hills probe | First hills request range | First mixed request range |
| --- | ---: | ---: | ---: |
| Legacy | 4 ms | 1,272–1,761 ms | 15,290–15,296 ms deadline |
| Topology 2 + raw inputs | 849 ms | 1,594–3,311 ms | 4,950–5,218 ms |
| Topology 3 + compressed inputs | 843 ms | 1,462–2,107 ms | 4,467–4,909 ms |


Compressed and raw packed probe responses match exactly in both channels;
completed legacy hill probes match them too. Packed startup is dominated by
identity scanning: one compressed worker records 808 ms in `packed_hill_identity`
and 28 ms in `input_identity`; one raw worker records 808 ms in `input_identity`.
In the ordered multi-start run, first hill activation after distance/shape edits
is 1,678 ms, separate from the 1,387 ms startup of that worker. None of these
numbers establishes cold-storage acceptance.

## Fixed local requests as coverage grows

The smaller control is a new preparation of a 16×16 km extract using the same
source segment records and unchanged terrain samples. Its dataset/measurement
identities and boundary/access classifications are re-prepared. Both controls
use topology 3 and compressed hills. The full artifact additionally contains
configured environment/signals, whose preferences are Off in these requests;
its selected-route diagnostics and response metadata can consequently differ.
This comparison checks identical activated routing costs, geometry, and working
sets, rather than equality of dataset-specific complete responses.

Three fresh workers per coverage each execute distance-only, shaped, and hills
High, followed by ten repetitions. All route/traversal fingerprints and candidate
distances match across coverage sizes. The routes are approximately 3.82 km,
5.26 km, and 5.87–5.98 km, comfortably inside the smaller source boundary.

| Metric | Regional extract | Capital area |
| --- | ---: | ---: |
| Source network segments | 261,625 | 655,699 |
| Median data startup | 338 ms | 804 ms |
| Warm distance-only median range across workers | 5–6 ms | 6–7 ms |
| Warm shaped median range | 20–22 ms | 23 ms |
| Warm hills median range | 28–31 ms | 32 ms |
| Retained routing data, every worker | 67,722,796 bytes | 67,722,796 bytes |
| Maximum worker peak RSS | 164 MiB | 168 MiB |

The activated working set is independent of the 2.5× coverage increase in this
local test. Startup identity scanning still grows with total coverage. This
supports bounded local loading, not a guarantee for all-Finland coverage or
arbitrary request sizes. The 609,933 hill-detail owners in the original compact
report must not be confused with total source segments.

## OS-cache-cold validation

**Deferred by the user.** No cache reset succeeded. The user initially approved
three system-wide macOS filesystem cache purges, then deferred this check after
the process required local administrator authentication. Direct purge returned
“Operation not permitted”; non-interactive sudo returned “a password is required”.
Cold-cache results must not be inferred from fresh-worker or first-channel timings.

The prepared [three-run launcher](../../../artifacts/routing-baseline-2026-11-25/run-cold.py)
records each reset's command, timestamps, output, and exit status before starting
a fresh worker. If this check is resumed, run in a local terminal from the repository root:

```sh
sudo -v && UV_CACHE_DIR=/private/tmp/runmap-uv-cache uv run --offline --no-sync python \
  artifacts/routing-baseline-2026-11-25/run-cold.py
```

Each worker executes the saved five-edit Leppävaara sequence and one repeated
pass. Only its first request follows the OS reset; later edits exercise first
channel activation and reuse. Even a successful purge does not clear SSD
controller caches. Preserve that boundary when incorporating the results.

## Reproduction and decision

The baseline uses revision `cdea700` plus benchmark/reporting changes, CPython
3.14.6, SQLite 3.53.4, and the unchanged release native SHA-256
`eab241158c58de582a49cc8972c051600b9ccdecda15ff9a01e10dcb2fc3922a`.
The source dataset is
`2f8b220e40a1cf1c40b733db19b1be939e7e93ca064e52c3c110f29f824034b5`,
with feature identity
`54d3377ce4c981966caa15f603987010c8b570ab6ff6365517c71fbbee9df3f8`.
The compact artifacts are the unchanged generation from the
[November 13 follow-up](2026-11-13-compact-hill-inputs.md).

The capture contains 644 backend samples: 627 complete responses and 17 legacy
deadline outcomes, plus 165 complete browser samples. Eight benchmark unit tests
pass, including coverage/sample preservation, first-pass equivalence, invalid
measurement settings, and concurrent instrumentation cleanup. Browser requests
normalize to the same 15 backend inputs. Script syntax/formatting and this
report's file links/anchors pass checks. Source hashes and these validation
results are preserved in the consolidated JSON.

Use the [saved multi-start scenarios](2026-11-25-routing-scenarios.json),
[local scenarios](2026-11-25-routing-local-scenarios.json), and
[current benchmark commands](../../development.md#routing-performance-baselines).
For format controls, substitute the legacy directory or original numeric-v2/raw
input directory while keeping environment/raster sources, requests, limits,
cache budget, repeat count, and concurrency fixed. Use a one-entry scenario file
and three independent workers for first-activation probes. Raw captures retain
the actual commands in `followup-commands.json`.

To recreate the regional compact control, first use the preparation command in
the development guide. Then export its hill-only packed inputs and compact them
with the same modules used for the full generation:

```sh
uv run --offline --no-sync python -m runmap.paths.routing_inputs \
  artifacts/routing-baseline/local-control/numeric-routing-v2.sqlite \
  artifacts/routing-baseline/local-control/routing-inputs-v1.sqlite
uv run --offline --no-sync python -m runmap.paths.compact_routing \
  artifacts/routing-baseline/local-control/numeric-routing-v2.sqlite \
  artifacts/routing-baseline/local-control/routing-inputs-v1.sqlite \
  artifacts/routing-baseline/local-control/compressed
ln -s ../network.sqlite artifacts/routing-baseline/local-control/compressed/network.sqlite
```

Keep its network file discoverable as described in the numeric export guide,
and leave environment/signal sources unconfigured for this hill-only control.
The source files are preserved; output destinations must be new.

This establishes the local warm/first-worker, format, coverage, and browser
baseline. OS-cache-cold validation is user-deferred. The visible-update target and
general 100 ms backend target are not achieved. Keep packed inputs optional:
future changes need to address first activation, global identity scanning,
per-area assembly, search cost, and deployment acceptance against this control.
