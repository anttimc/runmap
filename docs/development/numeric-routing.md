# Configure numeric routing

Export a numeric artifact from an existing network database, optionally add
packed preference inputs, and restart the API. Version 3 is a converted topology
generation and requires its paired inputs. Cache budgets, circular loading, and
Gaussian guidance are configured below; measurements have their own
[benchmark recipes](routing-benchmarks.md).

[Development overview](../development.md) · [Documentation index](../README.md)

## Export numeric routing and packed inputs

Run planning and distance exploration use the [numeric routing artifact](../numeric-routing-format.md) when
`numeric-routing-v3.sqlite` or `numeric-routing-v2.sqlite` is present beside `network.sqlite`, or when
`RUNMAP_NUMERIC_DATABASE` names it explicitly. Export it once from the matching
prepared network, then restart the API:

```sh
uv run python -m runmap.cli paths export-numeric \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite
```

Startup validates metadata without loading graph chunks. A mismatched or explicitly
configured missing artifact fails startup; re-export after replacing the source
network. Default discovery prefers version 3 when both filenames exist; an explicit
`RUNMAP_NUMERIC_DATABASE` takes precedence. Without a numeric artifact, run planning uses the local SQLite/Python reference
backend; the public distance-shell controls are disabled.
Existing binary version-2 numeric artifacts work without re-export. New exports
omit segments forbidden by every supported policy and store detailed hill
intervals separately in SQLite schema 2. Rebuild the native extension, re-export
to a new destination, and select it with `RUNMAP_NUMERIC_DATABASE` to obtain the
smaller routing working sets. Restart the API after changing the artifact. See
[preprocessing and identity details](../numeric-routing-format.md#export-and-read).

`RUNMAP_NUMERIC_CACHE_BYTES` defaults to 1073741824 (1 GiB) per API process.
The shared topology cache can keep up to half this budget. With packed inputs,
the input store can keep up to another half. Exact-area graphs use the remaining
accounted capacity. Graph accounting includes retained chunk buffers, allocated
Rust indexes, and allowances for environment and signal data. Shared data is
conservatively charged in both stores and area graphs. Set the budget to zero to
disable retention.

Admission-size metadata is cached lazily for immutable chunk/channel sets, up to
the smaller of 4 MiB or one sixteenth of the retention budget. It is charged
against the topology half of that budget and disabled when retention is zero;
repeated edits do not rescan payload headers just to reserve working memory.

A cached area graph records which search channels it contains. A graph prepared
with a channel Off cannot serve a request that needs it On. Changing the actual
weight within an enabled channel reuses the graph; weights belong to the request.

This budget limits accounted cache bytes, not total process memory (RSS). Active
requests can keep evicted graphs alive, SQLite has its own page caches, and each
search needs working memory. `RUNMAP_ROUTING_WORKING_BYTES` independently defaults
to 8589934592 (8 GiB) of conservative admitted graph/search allowances per dataset.
Before payload loading, the loader estimates topology, decoded channels, indexes,
and scratch space from bounded headers and record sizes. A graph holds its lease
through search; retries release the previous graph before admitting the next.
Oversized individual areas return `area_limited` with reason `working_memory`;
waiting for capacity uses the request deadline and cancellation state. This is an
accounted working-set limit, not an RSS or OS-cache guarantee.
Two planning slots limit simultaneous searches; HTTP admission allows two more
waiting requests and rejects further work with 429. Queue time uses the same
planning deadline.
Graphs keep their buffers alive independently of database connections. All caches
belong to one opened dataset version and are cleared on shutdown. Request costs
and temporary endpoint connections are never cached.

When the working area changes, the service first selects chunk IDs without
reading their binary payloads. Cached chunks reuse validated connections, sorted
node and arc IDs, segment lengths, and the safe scale used by the distance lower
bound. Only missing chunks are read and prepared. Merged connection indexes are
reused for identical ordered chunk sets when they fit in the topology budget;
index admission preserves resident chunk owners. New rectangles compute their
selected-segment and frontier flags over those shared connections. Changed chunk
sets still require a merge. Packed channel lookups can be shared by different
bounds over the same chunk set and enabled channels.

Missing topology and packed-input chunks use a two-record preparation pipeline.
Each numeric/input artifact has two independently leased read-only handles with
2 MiB SQLite page-cache targets. Unrelated reads and validations can overlap;
identical pending chunks, merges, and preparations coalesce. Short cache locks
keep LRU accounting consistent. A cancelled or expired producer does not poison
healthy waiters, which retry under their own deadlines. The pipeline keeps result
order stable and joins running work before returning a failure. Native searches
and loaders poll the request cancellation token. Rebuild the extension and restart
the API to use the new native interfaces; existing artifacts require no conversion.

Without packed inputs, enabled environment and signal channels load for each
area. With those preferences Off, planning skips the loads. After choosing the
final window, the server reads environment observations and unknown lengths only
for the returned route. Signals Off reports no passage counts. Older loading
uses embedded hill totals; packed loading removes these from cached topology and
loads hill totals only when enabled. Partial endpoints load hill detail through
the same [preparation interface](../reference/routing-runtime.md#prepared-routing-inputs).
Selected-route diagnostics and legacy sidecar loading share a source lock;
packed artifact readers and unrelated native work continue independently. Existing
artifacts need no re-export to keep the older loading path.

To enable packed inputs, prepare a new artifact from the numeric database and
the same optional sources configured for the API:

```sh
uv run --no-sync python -m runmap.paths.routing_inputs \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite \
  data/paths/prepared/helsinki-capital-area/routing-inputs-v1.sqlite \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --signals data/paths/prepared/helsinki-capital-area/signals.sqlite
```

Omit `--environment` or `--signals` when those sources are not configured/present.
Hills are included according to numeric metadata. The exporter refuses overwrite;
prepare a new generation separately and replace artifacts only while the service
is stopped. Restart to discover `routing-inputs-v2.sqlite` (preferred) or
`routing-inputs-v1.sqlite` beside the selected
numeric database. A mismatched present artifact fails startup. Runtime still needs
configured source sidecars for identity checks, display, and selected-route diagnostics.
See the [packed format contract](../numeric-routing-format.md#packed-routing-inputs).

To remove the duplicate source hill storage and compress independently loaded input
chunks, convert an existing matching pair to a new generation directory:

```sh
uv run --no-sync python -m runmap.paths.compact_routing \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite \
  data/paths/prepared/helsinki-capital-area/routing-inputs-v1.sqlite \
  data/paths/prepared/helsinki-capital-area-compact \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --signals data/paths/prepared/helsinki-capital-area/signals.sqlite
```

This publishes `numeric-routing-v3.sqlite` and `routing-inputs-v2.sqlite` together
by renaming a completed staging directory. The output directory must not exist.
Select the new numeric file with `RUNMAP_NUMERIC_DATABASE`; retain the existing
network, raster bundle, and configured environment/signal sources. Keep both new
files together: topology-only generations require their matching packed inputs.
The converter checks source integrity, preserves numeric identities, strips all
hill columns/detail from topology, compresses input records, and rebinds the
pair's identity. It does not replace source artifacts or change the base
`export-numeric` command, which still produces a version-2 conversion source.

New packed exports and conversions include covering indexes for startup identity
scans. Validation still hashes every ordered checksum/size record, checks the
paired generation, and verifies payload checksums on load. Existing files remain
compatible. To add these indexes to an existing compressed pair, run the same
converter with its `numeric-routing-v3.sqlite` and `routing-inputs-v2.sqlite` as
inputs and a new output directory. That path verifies stored payload sizes and
checksums, copies the pair without decoding or recompressing payloads, and
preserves the dataset and routing-input identities.
Keep the original pair until validation of the new generation is complete.
The [November 25 loading follow-up](../archive/history/2026-11-25-routing-loading.md)
records the indexed pair, reproduction details, and control/new measurements.

Packed search loads bytes directly into validated native channel chunks, avoiding
per-interval Python records. Overlapping graphs share environment vectors and hill
totals in contiguous chunk arrays, addressed directly by chunk and segment during
search. Symmetric forward/reverse quality lengths and ascent/descent values are
stored once without changing floating-point values; asymmetric source vectors
retain their full representation. Hill attachment validates chunk membership and lengths once; it retains
an index permutation only when topology order differs from packed order. The input
store also caches partial hill bytes by segment. Signal maps and environment
lookups are attached through the prepared-input interface; packed lookups can be
shared for matching chunk sets and channels. Independent artifact reads and
validations can overlap. Working-memory admission accounts for active graph/search
allowances separately from retention; neither budget caps total RSS.
The original [packed-input measurements](../archive/history/2026-11-13-packed-routing-inputs.md)
record the earlier hill regression; the
[compact-storage follow-up](../archive/history/2026-11-13-compact-hill-inputs.md)
records the revised representation and remaining latency limits. Packed artifacts
remain optional pending broader workload and deployment acceptance.

The [November 25 storage cleanup](../archive/history/2026-11-25-routing-storage-cleanup.md)
records removed historical generations and converter intermediates, with checksums
and retained-file validation. The default numeric-v2/raw inputs and current full/
regional compressed pairs remain available. A compressed generation needs its
paired input file and shared network/environment/signal sources, but not its old
numeric-v2/raw conversion inputs. The cleanup record includes commands to recreate
the removed regional conversion inputs from the retained network.

For loads using the shared store, `payload_load_ms` includes preparation of native
chunk misses; `index_prepare_ms` measures area assembly and optional cost attachment.
Complete-request benchmarks separately report `route_input_diagnostics` for the
deferred zero-weight route observations.
The [ordered-edit benchmark](../archive/history/2026-11-12-shared-store-measurements.md#reproduction)
records cache states, chunk misses, nested preparation phases, and optional
two-request contention. It measures endpoint edits, not the planned intermediate
pin interaction; HTTP and browser rendering are excluded.
No full graph is loaded at startup, and no per-edge Python graph is constructed
on the numeric search path. Only selected route segments are decoded for run
output. Exploration snapshots retain sparse reached-node IDs and distances,
independent of the graph cache. Display and inspection queries read numeric
endpoint IDs alongside the requested intervals, without a Python routing graph.
The snapshot byte/TTL budget charges these independent buffers; graph-cache
eviction does not invalidate a snapshot.

## Circular loading trial

Numeric run planning defaults to a disk centered between the snapped endpoints,
with radius `1.1 × separation`, and 1 GiB routing retention per API process. The
1,000 m minimum dimension applies to the disk diameter. Retries grow the radius by
1.5× and move the center toward reached frontiers (or near-boundary route points
when no frontier was reached), bounded to a quarter of the old radius. The new
disk contains the previous disk with additional space on every side;
area admission uses disk area, segment admission filters segment envelopes, and
route-boundary checks use radial distance. Whole intersecting segments can extend
outside the disk. The reference SQLite fallback retains square windows with side
`1.5 × separation`. Exploration keeps its existing bounds calculation.

`default_run_limits(numeric=True)` supplies the numeric defaults. For programmatic
comparisons, `RunAreaLimits(circular=True, initial_distance_factor=2.2)` reproduces
them, factor `2` gives radius `1.0 × separation`, and `RunAreaLimits()` explicitly
selects the previous square behavior. Geometry is not an HTTP request option.
`RUNMAP_NUMERIC_CACHE_BYTES` overrides retention; restart the API after changing it.

Run each geometry in a separate process with the same ordered scenario file:

```sh
uv run --no-sync python -m runmap.experiments.benchmark_circular_loading \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  --scenarios artifacts/retention-2026-11-30/helsinki-scenarios.json \
  --variant disk1 --cache-mib 1024 --repeats 3 --timeout-s 60 \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --report artifacts/circular-loading/helsinki-disk1.json
```

Compare `square`, `disk1`, `disk1.1`, and `control`. The control starts with a square
of side `3.3 × separation`, allowing up to 1,000,000 segments and 10,000 km²; other
variants preserve ordinary area/segment limits. All use the same configured
retention, heuristic, endpoints, and preference channels. Repeat zero is the first
settings sweep; later sweeps measure retained reuse. Reports include actual chunk
counts and topology payload bytes per attempt, phase/read counts, integrated leg
costs, route fingerprints, cache accounting, and fresh-worker peak RSS. Compare
quality with the larger-window control as well as elapsed time. Trials use coarse
instrumentation and uncontrolled OS caches, excluding HTTP/browser work.
Per-attempt `preparation_ms` and payload-read `phase_calls` separate expansion
loading from `expansion_ms` (native frontier coordinate lookup and disk arithmetic).
The [directed expansion follow-up](../archive/history/2026-12-01-directed-expansion.md)
records current shifted 1.5× growth and cache reuse; the original trial below
preserves its earlier symmetric-doubling measurements.
The [December 1 measurements](../archive/history/2026-12-01-circular-loading.md)
record the three mixed-preference settings sweeps and larger-window controls;
radius `1.1 × separation` reduces the pooled medians but still retries at the
strongest tested penalty in Helsinki and Espoo.


## Native Gaussian guidance

The native library uses a compact raw upper-half-plane table for approximate
Gaussian queue ordering by default. To select baseline geometric/ALT guidance
for comparison, set:

```sh
RUNMAP_ROUTING_HEURISTIC=baseline uv run --extra web python -m uvicorn runmap.api.app:app
```

Unset the option or use `gaussian_approximate` to use the default. Unknown policies fail configuration
validation. This option applies to target-directed numeric routing; the JSON
reference backend and all-destination queries retain their existing behavior.
The native `NumericGraph.shortest_path`, Python `numeric_shortest_path`, and
`numeric_plan_run` also accept `heuristic_policy` explicitly. It is not a saved
runner preference or an HTTP request field. Minimum-cost equality is not promised
in approximate mode; actual routing costs and constraints remain unchanged.
See [eligibility and mathematics](../reference/routing-mathematics.md#native-approximate-gaussian-guidance).

Generate the packaged slice from a padded fine-grid solve, then rebuild:

```sh
uv run python -m runmap.experiments.prepare_gaussian_table
uv run --no-sync maturin develop --release --locked --uv
```

The generator writes `rust/data/gaussian-default.bin` and its provenance JSON.
The [binary contract](../numeric-routing-format.md#embedded-gaussian-guidance-table)
includes its shared memory footprint. To compare fixed graph legs and independent
complete loops, use the existing edit-scenario JSON schema:

```sh
uv run python -m runmap.experiments.benchmark_gaussian \
  data/paths/prepared/helsinki-capital-area/network.sqlite scenarios.json \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --repeats 3 --report artifacts/gaussian-rust/comparison.json
```

Environment arguments must match the dataset's packed-input identity; omit them
only for datasets prepared without environment joins. Repeat 0 is warmup; later
samples use randomized policy order with shared process/OS caches. Fixed-leg
comparisons freeze graph, costs, reuse and arrival inputs and return the baseline
leg to the surrounding planner. Full requests construct their own loop legs and
may expand different windows. These exploratory comparisons do not replace
held-out quality, cold-start, concurrency, and deployment acceptance.

### Visualize searched segments

`experiments.gaussian_search_footprint` records physical segment IDs considered
for relaxation from expanded states. Both loop candidates and both legs are
combined. It uses a diagnostic native build with thread-local capture; tracing
is compiled away in normal builds. The capture includes candidate edges skipped
before cost evaluation and draws entire segment geometry for partial edges.
It is not a trace of only improved labels or only the returned path.

Install experiment dependencies before the diagnostic build. Use `--no-sync`
after building so uv does not replace that extension with its normal build:

```sh
uv sync --extra experiments --extra web
uv run --no-sync maturin develop --release --locked --uv \
  --features python,pyo3/extension-module,search-tracing
uv run --no-sync python -m runmap.experiments.gaussian_search_footprint \
  data/paths/prepared/helsinki-capital-area/network.sqlite scenarios.json \
  --cases helsinki_shaped helsinki_hills helsinki_mixed \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3
```

The default output is `artifacts/gaussian-search-footprints/`: raw `traces.json`,
PNG/PDF comparisons of initial and cumulative footprints, and smaller
`*-initial.png` figures. Add `--replot` to render saved traces without rerunning
requests; no diagnostic build is needed for replay. Traces can be large and their
capture distorts timings. Query rectangles show spatial selections, which can
retain whole segments crossing the boundary. Cumulative expanded-state counts
include discarded area attempts; API leg counts cover the returned final attempt.
Restore the normal native build after capture:

```sh
uv run --no-sync maturin develop --release --locked --uv
```
