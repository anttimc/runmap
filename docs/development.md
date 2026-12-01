# Development and data preparation

For the meaning of native, numeric, artifacts, sidecars, and cache terms, see
the [glossary](glossary.md). The [architecture](architecture.md) explains how the
prepared files reach a routing request.

Run commands from the repository root. Python commands use uv; frontend commands
use pnpm. Python 3.11+ is required by [pyproject.toml](../pyproject.toml).
Node.js must be on PATH; the previously recorded frontend toolchain was Node.js
24.21.0 and pnpm 12.9.1. The frontend declares its package manager in
[package.json](../web/package.json), with resolved dependencies in the pnpm lockfile.

The integration extension requires Rust on PATH before installing from source.
The current local toolchain is Rust 1.99.1, PyO3 0.30.1, and Maturin 1.15.0;
the crate declares Rust 1.85 as its minimum. Only the current local toolchain has
been verified so far. Cargo and uv lockfiles record dependencies.

## Install and run

```sh
uv sync --extra web --extra experiments
pnpm --dir web install
```

The web extra includes the API, image, and geometry dependencies; experiments
adds Matplotlib. The archived [inspection requirements](archive/requirements-inspection.txt)
record a historical inspection environment and are not the application setup procedure.

## Acquire environment pilot data

The optional `environment` extra adds OSMnx for acquiring spatial features,
including assembled woodland/water polygons and road context independent of
pedestrian eligibility. It is not required by the interactive server.

```sh
uv run --extra environment python -m runmap.sources.environment \
  config/environment/leppavaara-pilot.json --dry-run
uv run --extra environment python -m runmap.sources.environment \
  config/environment/leppavaara-pilot.json
```

The configured core is a 6 × 6 km EPSG:3067 square within the existing capital-area
coverage, with a 300 m halo. Bounds plus halo are limited to a 10 km span per
request. Tags are a union: woodland, water, wetlands/coastlines, all highway
features, parks/nature reserves, and buildings. Tree points/rows are not included.
The densified projected envelope is transformed into an enclosing WGS84 box;
the downloaded footprint can exceed the projected core and halo.

Default output is `data/environment/raw/leppavaara-pilot/` (Git-ignored):

- `request.json`: validated core bounds, halo, and tag selectors.
- `raw-overpass/*.json`: OSMnx's cached Overpass responses with original OSM
  objects, member references, and available OSM base timestamps.
- `features.geojson`: assembled WGS84 features with `osm_type`, `osm_id`, and
  available source tags; absent tag properties are omitted. Original response
  tags remain in the raw cache.
- `manifest.json`: completion marker, source/output checksums, source times,
  provider/licence, OSMnx version/settings, geometry counts, and known limitations.

An interrupted run may be retried with the same request and output directory;
OSMnx reuses successful cached responses. A completed manifest prevents overwrite.
For a fresh acquisition, pass `--output data/environment/raw/<new-run-name>`.
The publication time is not the source time of cached objects. Do not run two
acquisitions into the same directory concurrently.

This is pilot source gathering, not certified complete polygon coverage. A
bounding-box Overpass query can miss enclosing polygons without selected member
vertices. Assembly validity, missing relation members, coastline closure, and
real-world mapping completeness need independent review before producing fields
or training labels. Coastlines are line evidence, not assembled ocean polygons.
The manifest reports invalid output geometry but does not automatically repair it.
The [environment experiment](environment-preferences.md) defines later stages.

Run offline acquisition checks with:

```sh
uv run --extra environment python -m unittest discover -s tests \
  -p 'test_environment_acquisition.py' -v
```

### Inspect environment source geometry

The **Environment data inspector (developer tool)** is available directly at
`/environment.html`; it is not linked from the main running map.
After acquiring the pilot, run the usual API and frontend servers (see
[server commands below](#native-integration-kernel)) and open `http://localhost:5173/environment.html`.
The page is also included in `pnpm --dir web build` and served by FastAPI at
`/environment.html` when `web/dist` exists. It loads independently of terrain
and path configuration. Source-layer controls and overlap inspection are
described in the [guide](guide.md#environment-data-inspector-developer-tool).
Without the pilot, the inspector displays a missing-data page with a setup link
and a return link to Runmap. The setup link opens this repository's development
guide on GitHub, so it also works when serving only the built frontend.

`RUNMAP_ENVIRONMENT_DIRECTORY` selects one completed acquisition directory;
the default is `data/environment/raw/leppavaara-pilot/` relative to the project
root. The API exposes only its manifest and fixed `features.geojson`, never the
raw Overpass cache. The configuration embeds the export checksum in the feature
URL; a changed manifest returns 409 until the page reloads. Keep published
acquisitions immutable and switch directories for a fresh source snapshot.

The bounded pilot uses one full GeoJSON source with gzip transport, rather than
vector tiles. MapLibre rendering uses zero configured simplification tolerance;
rendering still clips geometry into internal tiles. Clicks list rendered objects
and source tags, not analytical geometry intersections. Geographic completeness
and delivery performance remain review tasks before expanding the region.

Run source acquisition and inspection checks with:

```sh
uv run --extra web --extra environment python -m unittest discover -s tests \
  -p 'test_environment_*.py' -v
```

### Prepare environment rasters

Generate the first mapped-context baseline from a completed acquisition:

```sh
uv run --extra web --extra environment python -m runmap.environment.prepare \
  data/environment/raw/leppavaara-pilot
```

Defaults: [baseline configuration](../config/environment/baseline-v3.json) and
`data/environment/prepared/leppavaara-baseline-v3/`. `--config` and `--output`
select alternatives. Output directories must not already exist; use a fresh
directory for each preparation attempt. The source export checksum must match
its acquisition manifest. The retained halo must cover all configured radii.
All pilot versions fix the analysis grid at 10 m, coverage samples at 2 m, aligned metric
bounds, and at most one million context cells.

Schemas 2 and 3 use the reference-car intensity and line/point spreading in `road_noise`.
`road_weights` are relative intensity factors in this version; the dB floor and
full-scale values control discomfort normalization. Each road class must specify
finite attenuation exponent in [1, 2]: 1 for ideal line spreading, 2 for point
spreading, and the current motorway/trunk default 1.5 for intermediate attenuation.
Positive finite reference values and increasing display
levels are validated. `road_radius_m` retains a minimum processing-context/halo
requirement; it does not truncate the acoustic curve. Full acoustic context may
extend beyond that halo and has its own support flag.

For historical linear preparation, explicitly pass
`--config config/environment/baseline-v1.json --output <fresh-directory>`.
Schema 3 adds greenery from woodland plus within-polygon park/reserve coverage.
`park_greenery_weight` and `reserve_greenery_weight` default to 0.5 in the current
configuration and must be in [0, 1), below woodland's fixed weight 1.
`include_all_water_polygons: true` expands water proximity to all mapped water
areas. Park/reserve and non-lake-water review hatching is removed for v3;
limited road context remains hatched. Older woodland and distance bands remain
available as diagnostics. V1/v2 configurations and bundles are preserved; pass
their config and a fresh output path to reproduce those rules. The API defaults
to v3, with v1/v2 still selectable via `RUNMAP_ENVIRONMENT_RASTER_DIRECTORY`.

The bundle contains a multiband `fields.tif`, projected `evidence.json`, six
georeferenced PNG previews, and a completion manifest with source/configuration,
implementation/dependency identity, source dates, artifact checksums, and runtime.
See the [field contract](reference/prepared-data.md#environment-raster-bundles).
Preparation requires the web extra for PNG export and the environment extra
for source geometry dependencies; no PyTorch installation is needed.

Restart the API after code changes and reload `/environment.html`.
`RUNMAP_ENVIRONMENT_RASTER_DIRECTORY` selects the prepared bundle; the default
is the path above relative to the project root. It must match the source selected
by `RUNMAP_ENVIRONMENT_DIRECTORY`. Source-only operation remains available when
rasters are absent or mismatched. The API uses bounded raster-cell reads and
caches evidence from at most two immutable pilot bundles.

The pilot uses whole-image previews warped offline into Web Mercator, preserving
the EPSG:3067 analysis grid in the TIFF. The main map instead uses
[regional environment tiles](#capital-area-environment-layers). Tests are included
in the environment wildcard command above and `pnpm --dir web test`.

## Native integration kernel

Install the compiler and Cargo with [Rustup](https://rust-lang.org/tools/install/)
before the initial `uv sync`. This session installed Rustup's minimal stable
toolchain without modifying shell startup files. In a new shell, expose it with:

```sh
source "$HOME/.cargo/env"
rustc --version
cargo --version
```

`uv sync --extra web --extra experiments` builds the native extension as part of
installing the project. The default development dependency group supplies
Maturin. After editing Rust source, explicitly rebuild the optimized extension:

```sh
uv run --no-sync maturin develop --release --locked --uv
```

Maturin compiles and installs the mixed Python/Rust package; PyO3 supplies the
bindings between Python objects and Rust values. `pyproject.toml` points to
`rust/Cargo.toml` and names the extension `runmap._routing_native`. Python sources
remain under `src/runmap`. Cargo's `python` feature enables only the binding layer,
so pure Rust tests do not need a Python interpreter. The `abi3-py311` setting
targets CPython's stable extension ABI starting at Python 3.11; runtime validation
across supported Python versions remains outstanding. See the
[Maturin layout documentation](https://www.maturin.rs/project_layout.html) and
[PyO3 guide](https://pyo3.rs/v0.30.1/).

Start reading at [the scalar kernel](../rust/src/fields.rs), then
[the binding](../rust/src/bindings.rs), and finally
[the Python wrapper](../src/runmap/routing/fields.py). The kernel takes a borrowed
slice of coordinate pairs and returns three `f64` values. Settings are plain
data; numerical operations are functions. Empty/single-point geometries return
zero integrals; invalid coordinates/scales raise `ValueError`, and deadline
expiry raises `TimeoutError`. The Python reference is available explicitly as
`runmap.routing_reference.fields.integrate_fields_python`. A missing compiled
extension is an installation error, not a reason to silently benchmark Python instead.

```sh
uv run --no-sync python -c 'from runmap.routing.fields import integrate_fields; print(integrate_fields([(0., 0.), (100., 0.)], (0., 0.), (100., 0.), 15., 5.))'
```

Compiled extensions and `rust/target/` are ignored by Git. Restart the backend
after rebuilding; an already running process retains its loaded native library.

Native routing profiling is available through the optional Cargo `profiling`
feature. It adds thread-local exclusive phase timers and Rust allocation-request
counters; normal builds compile those spans away. Use separate normal, timing,
and allocation passes rather than treating instrumented timings as production
latency. The [dated native profile](archive/history/2026-11-02-native-routing-profile.md#reproduction)
contains build/run commands and visual-report generation. Restore the normal
extension after profiling. This measures fixed-area routing primitives; use
`benchmark_run_latency` for complete request handling.

### Landmark routing experiment

The opt-in experiment leaves normal API routing on its geometric heuristic.
Rebuild the native extension first. Prepare distance-only tables over the entire
numeric artifact, then compare nested subsets on saved edit scenarios:

```sh
uv run --no-sync python -m runmap.experiments.benchmark_landmarks prepare \
  artifacts/routing-loading-2026-11-25/indexed/numeric-routing-v3.sqlite \
  artifacts/landmarks/capital-area --maximum 32
uv run --no-sync python -m runmap.experiments.benchmark_landmarks compare \
  artifacts/routing-loading-2026-11-25/indexed/network.sqlite \
  artifacts/landmarks/capital-area \
  docs/archive/history/2026-11-25-routing-scenarios.json \
  --counts 0 8 16 32 --repeats 3 \
  --environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite \
  --environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3 \
  --report artifacts/landmarks/regional.json
```

Use matching numeric/network/packed generations and optional sources. Environment
join and raster arguments are required together when the packed artifact includes
that source, even for an environment-Off control. `prepare` refuses an existing
output directory, accepts a maximum of 1–32, and may prepare fewer landmarks for
small disconnected fixtures. Comparison counts must start with geometric control
0 and cannot exceed the prepared count. Use `--counts 0 32 16 8` for a reversed
subset order, or smaller counts for fixtures. Local scenarios are also available
in `2026-11-25-routing-local-scenarios.json` beside the regional workload.

This landmark benchmark defaults to 128 MiB retention; the API defaults to 1 GiB.
`--landmark-working-mib` separately
limits attachment temporaries (default 512 MiB); it does not cap mapped file pages,
process RSS, or combined production admission. `--cache-mib` and `--timeout`
configure the experiment's routing retention and planner deadline. Each subset
opens a fresh application store in the same process. Startup includes full file
checksum verification, while timed requests include local row reads and native
attachment on every window attempt, search, retries, result construction, and JSON.
The benchmark records first and repeated samples and performs additional untimed
same-graph leg comparisons. It excludes HTTP/browser work; OS cache is uncontrolled.
The [scalability proposal](routing-scalability.md#landmark-experiment) explains
selection, changed frontier visits, and the later cost-component experiments;
the [format reference](numeric-routing-format.md#experimental-landmark-artifact)
defines the separate artifact.

Add `--environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite`
and `--environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3`
to both `profile_native` captures to include shape round trips with traffic high
and an environment-off control on the same joined graph. Both arguments are
required together; join source identities are validated. The original workloads
keep their graph without environment data. See the
[environment profile results](archive/history/2026-11-10-native-routing-profile.md#environment-penalty-extension)
for the measured scope and reproduction command.

For an uninstrumented comparison of native builds, preserve each release library
before rebuilding and load it in a separate process:

```sh
uv run --no-sync maturin build --release --locked --out artifacts/search-wheels
cp rust/target/release/lib_routing_native.dylib artifacts/search-baseline.so
uv run --no-sync python -m runmap.experiments.benchmark_search_hot_loop \
  --native artifacts/search-baseline.so --repeats 100 \
  --report artifacts/search-baseline.json
```

The library path above is for macOS; use the corresponding shared library on
other platforms. The benchmark requires the local Helsinki network, numeric
artifact, environment join, and `helsinki-capital-area-v3` raster bundle. It
warms each workload, excludes graph preparation and result fingerprinting from
timings, and hashes every result field. Alternate baseline and candidate
processes over multiple rounds. See the [incremental hot-loop report](archive/history/2026-11-10-native-search-hot-loop.md)
for measured workloads, retained changes, and rejected experiments.

For sampling experiments, the optional Cargo `integration-experiment` feature
builds a standalone Rust example that varies quadrature spacing and minimum
sample counts without changing routing defaults or rebuilding the Python
extension. The [dated integration comparison](archive/history/2026-11-02-integration-comparison.md#reproduction)
contains commands, numerical-error definitions, and visual results.

For the application routing path, start with
[`routing/numeric_planner.py`](../src/runmap/routing/numeric_planner.py) and
[`routing/numeric_search.py`](../src/runmap/routing/numeric_search.py), then read
[`rust/src/native_graph.rs`](../rust/src/native_graph.rs) and the native search/cost
modules. Shared settings live in `routing/settings.py`, API contracts in
`api/runs.py`, and graph preparation in `routing/graph.py`. The Python planner,
cost evaluator, exploration search, and fallback API adapters live in the
[`routing_reference` package](../src/runmap/routing_reference/__init__.py).
See [backend boundaries](architecture.md#routing-backend-boundaries) before adding
imports across these packages. Both ship together; no new extra or backend setting
is required. Existing internal imports of moved reference functions must use
`runmap.routing_reference` rather than their former `runmap.routing` modules.

With terrain prepared as below, start the backend:

```sh
uv run --extra web python -m uvicorn runmap.api.app:app --reload
```

In a second terminal:

```sh
pnpm --dir web dev
```

Vite proxies `/api` to port 8000. For a production-style local server, build with
`pnpm --dir web build` and run Uvicorn without `--reload`; FastAPI serves
`web/dist` when present. Use one API worker because exploration snapshots and
their identifiers are process-local.

## Prepare elevation

Source data and generated artifacts are ignored by Git. Copy
[.env.example](../.env.example) to `.env` and supply an MML API key for acquisition.
The `MML_API_KEY` environment variable takes precedence. Prepared local data
does not require a key during application use.

```sh
uv run --extra web python -m runmap.cli region list
uv run --extra web python -m runmap.cli region prepare leppavaara --dry-run
uv run --extra web python -m runmap.cli region prepare leppavaara
uv run --extra web python -m runmap.cli region precompute leppavaara --wavelength-m 40
```

Preparation downloads missing source tiles, validates their structure and finite
coverage, converts them to COGs, and activates an immutable coverage manifest
under `data/elevation/`. Ready source tiles are reused. Precompute builds the
default derived terrain; other advertised presets are generated on demand.
Precompute also writes float32 `.height.tif` siblings for route elevation profiles.
Rerun the precompute command above for an existing installation to add these
files. Use the region/manifest and wavelength associated with the path dataset;
profiles do not substitute the current background terrain source. No path or
numeric routing rebuild is required. The single-raster terrain override does not
supply manifest-pinned route heights.
The dry run lists required tiles without downloading them. See
[prepared data](reference/prepared-data.md#elevation-products) for grids and artifact identities.

## Prepare paths

Tertiary roads are included alongside residential streets and paths, subject to
the existing pedestrian-access restrictions. OSM's tertiary classification
describes a connecting road's transport role and does not imply a pedestrian ban.

Prepare elevation and its default derivative first, then acquire and prepare the
configured OSM network:

```sh
uv run --extra web python -m runmap.cli paths prepare helsinki-capital-area --dry-run
uv run --extra web python -m runmap.cli paths prepare helsinki-capital-area
```

Cached acquisition queries must match the current highway selection. If a cached
extract predates a selection change (such as adding tertiary roads), move its
JSON file and `.json.json` provenance sidecar aside and rerun preparation to
download a fresh extract. Explicit `--input` bypasses this query check for offline
rebuilds; an older extract cannot supply road classes it never downloaded.

Rebuild from an existing local extract without downloading again:

```sh
uv run --extra web python -m runmap.cli paths prepare helsinki-capital-area \
  --input data/paths/raw/helsinki-capital-area/osm-network-boundaries-none.json
```

Use the actual cached extract filename if different. Outputs under
`data/paths/prepared/helsinki-capital-area/` include `graph.json`, content-addressed
measurements, `segments.geojson`, and `inspection.json`. `--without-terrain`
supports topology inspection but does not supply the measurements required by
the web path service. Restart the backend after replacing prepared artifacts.

The default capital-area network uses the existing elevation region's full
40 × 40 km EPSG:3067 footprint `[360000, 6660000, 400000, 6700000]`, rather than
municipal boundaries. It reuses the prepared 40 m terrain product without new
elevation downloads. OSM acquisition includes complete ways intersecting its
WGS84 bounding box; portions outside terrain coverage retain missing-terrain
flags. The original `leppavaara-flat-10k` experiment remains available for small
benchmarks and the anchor baseline. To run the app with that smaller dataset, set
`RUNMAP_PATH_GRAPH=data/paths/prepared/leppavaara-flat-10k/graph.json` and export
its sibling `network.sqlite` as described below. For a JSON reference deployment,
also set `RUNMAP_PATH_BACKEND=json`; setting the graph path alone does not enable
the JSON loader. Distance shells require the matching numeric artifact.

### Export a SQLite network dataset

Run planning and distance exploration use the [numeric routing artifact](numeric-routing-format.md) when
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
`RUNMAP_NUMERIC_DATABASE` takes precedence. Without a numeric artifact, both use the existing local SQLite backend.
Existing binary version-2 numeric artifacts work without re-export. New exports
omit segments forbidden by every supported policy and store detailed hill
intervals separately in SQLite schema 2. Rebuild the native extension, re-export
to a new destination, and select it with `RUNMAP_NUMERIC_DATABASE` to obtain the
smaller routing working sets. Restart the API after changing the artifact. See
[preprocessing and identity details](numeric-routing-format.md#export-and-read).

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
the same [preparation interface](architecture.md#prepared-routing-inputs).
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
See the [packed format contract](numeric-routing-format.md#packed-routing-inputs).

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
The [November 25 loading follow-up](archive/history/2026-11-25-routing-loading.md)
records the indexed pair, reproduction details, and control/new measurements.

Packed search loads bytes directly into validated native channel chunks, avoiding
per-interval Python records. Overlapping graphs share environment vectors and hill
totals in contiguous chunk arrays, addressed directly by chunk and segment during
search. Symmetric forward/reverse quality lengths and ascent/descent values are
stored once without changing floating-point values; asymmetric source vectors
retain their full representation. Hill attachment validates chunk membership and lengths once; it retains
an index permutation only when topology order differs from packed order. The input
store also caches partial hill bytes by segment. Signal maps and environment
lookups are still assembled per area. Loading remains serialized, and retained cache
budgets do not bound in-flight allocations or total RSS.
The original [packed-input measurements](archive/history/2026-11-13-packed-routing-inputs.md)
record the earlier hill regression; the
[compact-storage follow-up](archive/history/2026-11-13-compact-hill-inputs.md)
records the revised representation and remaining latency limits. Packed artifacts
remain optional pending broader workload and deployment acceptance.

The [November 25 storage cleanup](archive/history/2026-11-25-routing-storage-cleanup.md)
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
The [ordered-edit benchmark](archive/history/2026-11-12-shared-store-measurements.md#reproduction)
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

#### Circular loading trial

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
The [directed expansion follow-up](archive/history/2026-12-01-directed-expansion.md)
records current shifted 1.5× growth and cache reuse; the original trial below
preserves its earlier symmetric-doubling measurements.
The [December 1 measurements](archive/history/2026-12-01-circular-loading.md)
record the three mixed-preference settings sweeps and larger-window controls;
radius `1.1 × separation` reduces the pooled medians but still retries at the
strongest tested penalty in Helsinki and Espoo.

#### Routing performance baselines

Use `benchmark_routing_edits` with a saved scenario array to measure changed
preferences and endpoints. Each entry has a unique `name`, WGS84 `home` and
`turnaround` coordinate pairs, and optional API `preferences` and `settings`.
The [November 25 baseline](archive/history/2026-11-25-routing-baseline.md) records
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
The [November 30 retention experiment](archive/history/2026-11-30-routing-retention.md)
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

The storage layer can convert an existing prepared graph without new
downloads or SpatiaLite:

```sh
uv run python -m runmap.cli paths export-sqlite \
  data/paths/prepared/helsinki-capital-area/graph.json \
  data/paths/prepared/helsinki-capital-area/network.sqlite
```

The output path must be new. Failed imports do not publish a partial database;
existing databases are never overwritten. Terrain sidecars are optional for
topology experiments and validated when present. Conversion still loads the
existing JSON in memory, so allow comparable offline preparation resources.
Export also computes full-network classifications, policy directions, projected
geometry, flat thresholds, and hill features. SQLite must include R-tree support;
no additional Python dependency is needed. The current format is schema version 3.
Re-export older databases into a new filename; there is no in-place migration.
Model-setting changes also require re-export, and readers reject stale features.
The `public-pedestrian-v3` policy broadens **Paved & maintained paths** to wooden
surfaces and pedestrian-accessible cycleways with missing or `unpaved` surfaces.
Existing `graph.json` and terrain measurements already contain the required tags:
this policy change does not require downloading OSM, rebuilding graph topology,
or recalculating terrain. Databases prepared with policy v1 or v2 must be
re-exported from that graph; regenerate dependent signals, environment
joins, numeric routing, and packed routing inputs against the new feature
identity before serving them together. See
[prepared routing inputs](architecture.md#prepared-routing-inputs).

The default local capital-area generation was rebuilt and activated with policy
v3 on 2026-11-30. Its previous generation is retained at
`data/paths/prepared/helsinki-capital-area-policy-v1-backup-2026-11-30/`.
The [rebuild record](archive/history/2026-11-30-maintained-path-policy.json)
identifies the unchanged graph and measurements, new feature identity,
reviewed paths, and live API checks.

Programmatic readers use `open_network_database`, `network_metadata`, and
`query_network` from `runmap.paths.database`. Bounds are `(west, south, east,
north)` in EPSG:3067 metres. Close the returned connection explicitly (for example,
with `contextlib.closing`); its transaction context manager does not close it.
Queries return complete envelope candidates and frontier-node markers; callers
apply precise geometry and policy checks. Measurements can be omitted for
topology-only reads.

Additional selective readers are `query_display_intervals` (individual measurement
intervals and prepared display attributes), `query_segment_features` (classification,
policies, projected geometry, and directional hill features), and
`query_projected_nodes` (endpoint coordinates). Each takes the same projected bounds.
Display queries hide classified building-access intervals by default; pass
`hide_building_access=False` to inspect them. Metadata exposes feature/model
identities, full source coverage, heuristic scale, and hill coverage fractions.
Queries do not rebuild these properties from the selected local graph or read
the original JSON files.

`load_local_network(connection, bounds, profile=None)` from
`runmap.paths.local_network` returns a packed local routing graph with shared
measurement/hill ordering, original dataset identity, saved classifications, and
separate frontier/source-coverage markers. The default profile allows stairs;
pass `exploration_profile(surface, avoid_stairs)` for another persisted policy.
Only the four exported profiles are accepted. Its dense indices belong to this
window: use stable IDs when relating results from different windows. Loading a
window does not establish route completeness or automatically expand its bounds.
Pass `include_terrain=False` for topology-only request preparation without decoding
measurement or hill stores. SQLite exploration uses this mode automatically.

To reproduce the initial storage probe (temporary database, warm OS cache):

```sh
uv run python -m runmap.experiments.benchmark_database \
  data/paths/prepared/leppavaara-flat-10k/graph.json \
  --bounds 374750 6674750 375250 6675250 \
  --report data/experiments/sqlite-features.json
```

It records offline export time/peak process RSS, database size, open time, and
first/repeated display/segment-feature reads. It does not measure API latency
or a cold disk cache.

Add `--local` to the same probe to load packed local graphs in separate fresh
reader processes at 1x, 3x, and 6x the supplied box dimensions. It records
open/query/packing latency, selected topology/sample counts, frontier counts,
peak reader RSS, and a 1 km node-distance search. Peak reader memory excludes
offline export but includes imports and temporary decoding buffers. OS cache is
warm after export; these are individual observations, not latency percentiles or
proof that a box contains a complete route.

The API defaults to `network.sqlite` beside `RUNMAP_PATH_GRAPH`.
For a differently named or located database, set `RUNMAP_PATH_DATABASE`.
Once the database is selected, every path endpoint works without the original
graph JSON or measurement sidecar. Startup reads metadata only; exploration and
run planning load bounded local graphs. Planning also loads saved hill features
for the selected segments, without raw measurement arrays. Snapshots
retain distance buffers under the configured byte/TTL limit;
the viewport does not determine search legality.
Topology is persisted in spatial chunks grouped by 1 km cells, with at most 256
complete segments per chunk. Each chunk includes endpoint records, directed arcs,
and global endpoint incidence counts. An R-tree indexes the full segment envelopes,
so long segments crossing a request window are retained even when their endpoints
and owning cell are outside it. Run planning and distance exploration share the
same chunk loader within each backend. Numeric requests pass immutable binary
buffers directly to native indexing and traversal. The reference backend decodes
candidate JSON chunks one at a time and assembles a local Python graph.
Global incidence counts distinguish unloaded connections from true dead ends.
Prepared policies and hills remain in the indexed feature tables. Local requests
read only their selected policy and omit the unused saved projected geometry.
The reference backend skips hill feature loading when unused. Legacy numeric buffers
include hill arrays; packed loading and topology format 3 exclude them from retained
topology. Distance exploration loads no packed hill channel. Run coverage checks inspect candidate route segments
rather than every segment in each attempted window.

Restart after changing the selected dataset. A missing database leaves path services
unavailable; startup never automatically loads the entire JSON graph.
For explicit legacy comparisons only, set `RUNMAP_PATH_BACKEND=json`.

Earlier exports must be re-exported into a new file to build the spatial chunks;
the reader reports this requirement.
Use `RUNMAP_PATH_DATABASE` to select the new filename if `network.sqlite` exists.

To compare delivery in separate fresh SQLite/JSON reader processes, add `--api`
to the storage probe and include the web dependencies:

```sh
uv run --extra web python -m runmap.experiments.benchmark_database \
  data/paths/prepared/leppavaara-flat-10k/graph.json \
  --bounds 374750 6674750 375250 6675250 --api \
  --report data/experiments/sqlite-delivery.json
```

This measures dataset initialization, direct config/viewport/inspection/snap/tile
delivery, and reader peak RSS. HTTP transport and cold OS caches are excluded.
See the [migration roadmap](roadmap.md#next-sqlite-storage-and-bounded-network-loading)
for planner area expansion.

Add `--explore-budget-km 3` to compare exploration preparation and start-distance
inspection in the SQLite/JSON reader subprocesses. Numeric SQLite readers also
measure both shell methods. The probe
checks output hashes, includes reader RSS, and reports selected local graph size
and snapshot cache ownership. SQLite preparation includes loading its bounded working set; numeric snapshots
retain only sparse distances. Warm samples in this delivery probe reuse the
snapshot cache. JSON preparation follows whole-dataset initialization and static-delivery work.
Those startup costs are reported separately. See the
[exploration report](archive/history/47-sqlite-exploration.md).

SQLite exploration returns HTTP 422 with `status=area_limited`, attempted bounds,
retry count, and `reason=maximum_area`, `maximum_segments`, or
`unloaded_connections` when the configured limits prevent a complete budgeted
search. Request a smaller budget or adjust deployment limits. Deadline failures
return HTTP 504; busy connection leases return HTTP 503. SQL progress handlers
and lease waits share the preparation deadline. Source-coverage flags remain
separate from unloaded local connections.

Tile reads select ordered interval IDs, fetch records in batches of 512, and
release the connection before processing each batch. Parallel map tiles can
share the pool while interval styling and MVT encoding run. This prevents slow
tile processing from holding database leases through the five-second wait limit;
it does not set a latency bound for large low-zoom tile output.

Numeric SQLite run planning uses the circular region and directed 1.5× expansion
described in the [loading configuration](#circular-loading-trial). The reference
SQLite fallback uses a midpoint square with side 1.5 times endpoint separation,
subject to the 1,000 m minimum dimension, and doubles both dimensions on retry.
Retries occur when a candidate reaches the boundary band, search visits an
unloaded frontier, or an incomplete assignment leaves unloaded connections. The
boundary band is `max(RUNMAP_RUN_BOUNDARY_MARGIN_M, 5% of the query diameter)`
for numeric disks and 5% of the shorter box dimension for square windows.
Every retry reruns all candidate legs under the original request deadline.
`RunResponse.search` records attempts, counts, retry reasons, boundary involvement,
and source coverage flags. Exhaustion returns HTTP 200 with
`status=area_limited`, `search.area_limited_reason`, and no provisional routes;
it remains distinct from `unreachable`, `deadline`, or `no_eligible_snap`.
Area expansion is heuristic and does not promise whole-dataset optimality.

To reproduce saved-route parity and separate reader memory/timing measurements:

```sh
uv run --extra web python -m runmap.experiments.benchmark_sqlite_runs \
  data/paths/prepared/leppavaara-flat-10k/graph.json \
  --report data/experiments/sqlite-runs.json
```

This exports a temporary database and runs SQLite/JSON readers in fresh processes
for three saved routes with hills off/high. The JSON reference loads its whole
graph once; SQLite reloads a local graph per request/expansion. Output hashes
compare snapped endpoints, candidate geometry/traversals, costs, observations,
and configuration, excluding search expansion counts and timing. See the
[planner report](archive/history/48-sqlite-runs.md) for results and limitations.

## Prepare traffic-light passages

Rebuild the native extension after updating the routing code, then prepare the
optional sidecar from the exact JSON source recorded in the network metadata:

```sh
uv run maturin develop --release
uv run python -m runmap.cli paths export-signals \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  data/paths/raw/helsinki-capital-area/osm-network-boundaries-none.json \
  data/paths/prepared/helsinki-capital-area/signals.sqlite
```

The command verifies source identity, compiles passages over the full network,
and refuses to overwrite an existing output. Use a new destination to inspect
a replacement generation, then activate it as `signals.sqlite` beside the network
while the service is stopped. Restart the API and reload the browser to refresh
capabilities. Numeric routing and terrain artifacts do not need rebuilding for
this sidecar-only operation. The service loads bounded signal maps automatically;
without the file the control supports Off only. The source must match the
network's SHA-256; the newer local PBF is not a substitute for an older source.

Current exports use sidecar schema 2 and passage model
`directed-signal-passages-v2`. Re-export earlier model-v1 sidecars to obtain the
mixed-junction correction and spatial source points for the Environment map
control. A native rebuild is also required for the immediate-retracing fix.
The original network and numeric graph formats remain unchanged.

New graph imports also retain node/way crossing metadata. Re-exporting those
graphs changes their identity and requires matching dependent artifacts. See
[storage contracts](reference/prepared-data.md#traffic-light-sidecar) and
[attribution limits](traffic-light-avoidance.md).

## Configuration

Region definitions live in `config/regions/`; path/baseline settings live in
`config/routing-experiments/`. Private region definitions can live in the ignored
`config/regions.local/` directory. The current server has no private-region
authorization layer; do not expose a deployment containing private coverage.

| Variable | Default / purpose |
| --- | --- |
| `MML_API_KEY` | Acquisition credential; also read from `.env` by the CLI |
| `RUNMAP_REGION_ID` | `leppavaara` |
| `RUNMAP_REGION_DIRECTORY` | Project `config/regions` |
| `RUNMAP_DATA_ROOT` | Project `data/elevation` for the API |
| `RUNMAP_CATALOG_PATH` | `catalog.sqlite` under the elevation root |
| `RUNMAP_ELEVATION_PATH` | Optional complete single-band raster; overrides named-region terrain |
| `RUNMAP_PATH_GRAPH` | Project `data/paths/prepared/helsinki-capital-area/graph.json` |
| `RUNMAP_PATH_DATABASE` | Prepared SQLite path; defaults to sibling `network.sqlite` |
| `RUNMAP_PATH_BACKEND` | `sqlite`; `json` explicitly enables the legacy full graph loader |
| `RUNMAP_PATH_DATABASE_CONNECTIONS` | 2 exclusively leased read-only connections per worker |
| `RUNMAP_PATH_DATABASE_CACHE_KIB` | 16,384 KiB page-cache target per connection; excludes decoded responses, tile caches, and OS caches |
| `RUNMAP_NUMERIC_DATABASE` | Optional numeric artifact override; otherwise prefer sibling `numeric-routing-v3.sqlite`, then `numeric-routing-v2.sqlite` |
| `RUNMAP_NUMERIC_CACHE_BYTES` | 1,073,741,824 accounted bytes (1 GiB) of retained numeric working sets per process |
| `RUNMAP_ROUTING_HEURISTIC` | `gaussian_approximate` (default) or `baseline` queue guidance for numeric target searches |
| `RUNMAP_RUN_DEADLINE` | 15 seconds per planner request |
| `RUNMAP_RUN_MAX_AREA_KM2` | 5,000 km² maximum run-planning query area |
| `RUNMAP_RUN_MAX_SEGMENTS` | 750,000 complete candidate segments per planning query |
| `RUNMAP_RUN_MAX_RETRIES` | 5 retries; numeric disks grow radius by 1.5× and shift toward boundary pressure; reference squares double both dimensions |
| `RUNMAP_RUN_MIN_DIMENSION_M` | 1,000 m minimum initial disk diameter, or reference box width/height |
| `RUNMAP_RUN_BOUNDARY_MARGIN_M` | 100 m minimum candidate proximity band; also at least 5% of the disk diameter or shorter reference box dimension |
| `RUNMAP_PATH_PREPARATION_DEADLINE` | 10 seconds per exploration snapshot preparation |
| `RUNMAP_PATH_SEARCH_MAX_AREA_KM2` | 10,000 km² maximum projected exploration query area |
| `RUNMAP_PATH_SEARCH_MAX_SEGMENTS` | 650,000 complete candidate segments per exploration query |
| `RUNMAP_PATH_SEARCH_MAX_RETRIES` | 2 retries; double both box dimensions after a reached frontier |
| `RUNMAP_PATH_TILE_CACHE_BYTES` | 67,108,864 bytes |
| `RUNMAP_PATH_TILE_INPUT_CACHE_BYTES` | 67,108,864 bytes of compact immutable gradient display samples; zero disables retention |
| `RUNMAP_PATH_SNAPSHOT_CACHE_BYTES` | 134,217,728 bytes |
| `RUNMAP_PATH_TILE_TTL` | 900 seconds |
| `RUNMAP_PATH_SNAPSHOT_TTL` | 900 seconds |
| `VITE_MAP_STYLE_URL` | Optional replacement MapLibre style, selected at development/build time |
| `VITE_OSM_VECTOR_TILEJSON_URL` | Optional replacement Shortbread-compatible vector endpoint |

CLI root/config overrides are options before their subcommand; inspect, for
example, `uv run --extra web python -m runmap.cli region --help`. There is no
implemented `RUNMAP_PUBLIC_ACQUISITION` switch or automatic source-refresh job.

## Verification

For the first Rust checkout, install the formatting/linting components with
`rustup component add rustfmt clippy`. Then run:

```sh
cargo fmt --manifest-path rust/Cargo.toml -- --check
cargo test --manifest-path rust/Cargo.toml --locked
cargo clippy --manifest-path rust/Cargo.toml --locked --all-targets -- -D warnings
uv run --no-sync cargo clippy --manifest-path rust/Cargo.toml --locked --all-targets --features python -- -D warnings
uv run --extra web --extra experiments --with pytest python -m pytest tests
pnpm --dir web build
pnpm --dir web test
pnpm --dir web format:check
```

The Python field tests compare the native implementation with scalar midpoint
calculations and the prior Python integrator, including narrow/wide fields and
deadline expiry during a long native call. Rebuild Rust before running Python
checks after native edits; uv does not detect every Rust source change itself.

The Python suite covers terrain, graph/policy behavior, measurements, exploration,
tiles/caches, routing costs, and API contracts. Routing boundary tests also block
reference imports in a fresh process while exporting artifacts and exercising
native one-way/round-trip plans, hill preferences, distance inspection, and shells.
The frontend build includes
TypeScript checking, including unused declarations and parameters. The frontend
tests use Node's built-in test runner with TypeScript stripping; use the
recorded Node 24 toolchain. Use `pnpm --dir web format` to apply
Prettier to frontend TypeScript, HTML, CSS, scripts, tests, and configuration.
Browser/local-runner acceptance remains separate in the
[roadmap](roadmap.md). For an already synchronized environment, use
`uv run --offline --no-sync python …` to avoid dependency resolution.

The planner browser smoke check uses Vite on 5173, the API on 8000, and a separate
headless Chrome debugger on 9232. For headless MapLibre rendering, start Chrome
with `--use-angle=swiftshader --enable-unsafe-swiftshader` and an isolated temporary
user-data directory. Then run from the repository root:

```sh
node web/scripts/check-run-planning.mjs
```

It checks route-type transitions, independent layers, Orientation, Off, Clear,
late responses, failure messages, and mobile layout. Route responses are controlled
fixtures; map startup, snapping, and layers use the local API. Screenshots and
observations default to `/private/tmp/runmap-planning-check`; pass another directory
as the first argument. Use real routes separately for local runner acceptance and
latency measurements.

The shared-settings check uses the same Vite and API servers and defaults to a
Chrome debugger on 9233 (`RUNMAP_DEBUG_PORT` overrides it):

```sh
node web/scripts/check-run-settings.mjs
```

It checks automatic preset application on selection, persistence across reloads,
shared one-way/round-trip settings, new-preset naming and cancellation, explicit
saving of edits, keyboard help, Back to plan and Escape navigation, and desktop/mobile
panel bounds. It opens a temporary
tab and restores the original preset storage afterward. Screenshots default to
`/private/tmp/runmap-settings-check`; an optional first argument changes that path.
`RUNMAP_WEB_ORIGIN` overrides the default `http://127.0.0.1:5173`.

## Experiments and reports

### Gaussian distance tables

Build numerical reference tables for the continuous centre-avoidance field:

```sh
uv run --extra experiments python -m runmap.experiments.gaussian_tables
```

Defaults solve goal radii 1, 10/3, and 6, with strengths 0, exp(0.72), and 10.
Distances are normalized by Gaussian scale and baseline density is one. The
fine Cartesian grid spacing is at most 0.025 scales, adjusted to place both the
centre and the point goal exactly on grid nodes. Coarse spacing is approximately
twice that. The square domain extends to at least ±8 scales; a separate coarse
solve extends it to ±10 to check domain sensitivity.

The output `artifacts/gaussian-tables/` contains `reference-tables.npz`,
`report.json`, and three PNG figures: `distance-fields.png`, `polar-tables.png`,
and `sections.png`. The archive axes are goal radius, strength, node radius,
and cosine of angle to the goal; its shape is 3 × 3 × 193 × 257 by default.
The report includes source/archive hashes, timing, exact radial and zero-strength
checks, reflection symmetry, and coarse/fine/domain comparisons.

Use `--goal-radii`, `--strengths`, `--spacing`, `--extent`, `--max-radius`,
`--radius-samples`, `--cosine-samples`, and `--output` to change the experiment.
Each run replaces its generated files in the selected output directory; use a
different `--output` to retain a comparison. The prototype limits individual
fine grids to four million points. No OSM data or native routing build is needed.

These are first-order fast-marching reference values, not certified A* lower
bounds. The zero-strength plots deliberately expose discretization error.
Gradient-descent curves are illustrative. This experiment does not change
production routing, cover the full supported parameter range, or establish
graph-length/quadrature admissibility. See the
[mathematical definition](reference/routing-mathematics.md#continuous-centre-distance-experiment-offline)
and [dated results](archive/history/2026-11-30-gaussian-tables.md).

```sh
uv run python -m unittest discover -s tests -p 'test_gaussian_eikonal.py'
```

### Cartesian Gaussian lookup prototype

Build fixed-strength Cartesian half-plane tables and optional Rust lookup timings:

```sh
source "$HOME/.cargo/env"
cargo build --manifest-path rust/Cargo.toml --offline --release --example gaussian_lookup
uv run --extra experiments python -m runmap.experiments.gaussian_cartesian \
  --benchmark-binary rust/target/release/examples/gaussian_lookup
```

The first line is needed only when Cargo is absent from the shell's PATH; use
your own Rust environment path on another machine. Omitting `--benchmark-binary`
builds tables and figures without Rust. No native Python extension rebuild or
OSM dataset is required. Normal application routing is unchanged.

Defaults use strength 2.05, goal radii 1, 10/3, and 6, and requested reference
spacing 0.025 on a square extending to at least ±20 Gaussian scales. Alignment
preserves the point goal and centre under strides 2, 4, and 8; each runtime
slice directly retains the upper half-plane as row-major float32 values.
Separate coarse and expanded-domain solves check sensitivity. The evaluation
grid has 127 × 127 points on [-6,6]², including queries between table nodes.

Use `--strength`, `--goal-radii`, `--spacing`, `--extent`, and `--output` to change
the experiment. The default output is `artifacts/gaussian-cartesian/`; a run
replaces its generated files. Select another output directory to retain a trial.
Very large reference grids are rejected by a six-million-point prototype guard.

Each `goal-*-stride-*.bin` is a standalone benchmark artifact: 8-byte magic
`GCTEXP01`, little-endian uint32 x/y counts, six float64 values (spacing, minimum
x, goal radius, strength, multiplier, offset), then row-major float32 values.
The 64-byte header is followed by y rows from zero upwards and increasing x.
The prototype loader validates sizes and finite values; this is not the
production routing format or an accepted deployment contract.

`report.json` records source/table hashes, correction choices, memory, numerical
differences, and remaining correctness limitations. The optional
`native-benchmark.json` records seven measured passes after one warmup pass,
plus Python/Rust probe agreement; its hash is linked from `report.json` when run.
Only use a benchmark whose hash matches the current report. A later run without
`--benchmark-binary` does not refresh previous benchmark files.

Figures are `cartesian-fields.png`, `resolution-tradeoffs.png`, `goal-selection.png`,
and, with native timings, `native-timing.png`. The native example compares direct
geometric distance with raw-table and corrected-table combinations in warmed
batches. It excludes actual A*, ALT, contention, attachment, and cold I/O; it is
not a full-request speedup measurement.

```sh
uv run python -m unittest discover -s tests -p 'test_gaussian*.py'
cargo test --manifest-path rust/Cargo.toml --offline --example gaussian_lookup
```

The [continuous subsolution derivation](reference/routing-mathematics.md#cartesian-lookup-prototype-offline)
and [experiment report](archive/history/2026-11-30-gaussian-cartesian.md) distinguish
the exact-arithmetic argument from floating-point and graph-cost certification
still needed for deployment.

### Loop-length parameter grid

Sample the existing round-trip planner over turnaround position and loop width:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_length_grid \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-length-grid/leppavaara-north \
  --home 24.795 60.216 --bearing 0 \
  --forward 300 2500 --lateral -1500 1500 --grid 20 20 \
  --widths 0 0.06 0.12 0.18 0.24 0.30 0.36 0.42
```

The matching numeric artifact must be beside the network database; version 3
also requires its paired packed inputs.
Use a fresh output directory; existing samples are never overwritten. A pilot
can use `--grid 3 3 --widths 0 0.18 0.42`. Defaults match the full command above.
This is an offline experiment, not an automatic route recommendation feature.

Turnaround coordinates form a rectangular grid in EPSG:3067. Bearing is clockwise
from projected grid north; forward distance follows the bearing, and positive
lateral distance goes left. Requested positions are snapped using the production
API, with a default 50 m radius. Each of the 400 positions is evaluated at eight
widths, giving 3,200 evaluations. Width is the existing `avoidance_ratio`, not a
geometric width in metres. Both side assignments are retained; zero width has
one candidate. Other shape settings retain their application defaults.

`--hills off|low|high`, `--surface all|surfaced`, `--allow-stairs`, `--snap-radius`,
and `--timeout` control fixed preferences and per-evaluation limits. Defaults
are hills Off, all surfaces, stairs avoided, and a 15 s deadline. Widths must
increase strictly and satisfy the planner's shape-setting limits. Widths at the
same position run consecutively to share the bounded native working-set cache.
Timings include in-process snapping, preparation, routing, and response geometry;
they exclude dataset load, serialization, plotting, HTTP, and browser work.

The output directory contains:

- `manifest.json`: grid/settings, dataset/model identities, source revision and
  source digest, machine, limits, completion state, and timing summary.
- `samples.jsonl.gz`: one API response per evaluation, including snapped endpoints,
  outcomes, search diagnostics, cost configuration, route geometry, traversal
  identity, lengths, and preference observations. Planner `ValueError` failures
  have a null response and an explicit exception type/message instead.
- `observations.csv`: one row per candidate, or an explicit empty-candidate row
  for failed evaluations. Physical distance and optimization cost are separate.
- `summary.json`: evaluation and spatial-position coverage, length range, route
  fingerprints, neighboring spatial length changes, width decreases, planner
  error messages, timing percentiles, and plotting-source identity.
- `length-surfaces`, `outcomes`, `width-sweeps`, and `route-examples`, each as PNG
  and SVG. Length panels share a color scale and show both side assignments.

Only evaluations with status `complete` contribute to length surfaces and
length-change summaries. Partial candidates remain in the raw records/CSV.
Missing snaps, unreachable routes, deadlines, area limits, and planner errors
have distinct outcome colors. Grey length cells indicate missing complete results.
Zero-width length is shared across both side panels for comparison, without
inventing a second sampled candidate. Heatmap cells show samples; they do not
establish traversability or continuity between turnaround positions. Width curves
connect sampled values without fitting a proxy. The six sweep positions span
the spatial grid; when a width increase reduces length by more than 1 m, the
largest such decrease replaces one representative sweep. Route fingerprints identify
ordered partial traversals, so different snapped endpoints can have different
hashes even when routes largely follow the same corridor.

Rebuild plots and CSV/summary from completed saved samples without routing again:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.plot_loop_length_grid \
  artifacts/loop-length-grid/leppavaara-north
```

Interrupted runs retain `complete: false`; rerun into a fresh directory. Sampling
uses the production planner's bounded-area expansion heuristic and does not prove
globally optimal loops. A single location and fixed preference preset do not
establish predictor accuracy or generalization to other networks.
The [2026-10-28 report](archive/history/54-loop-length-grid.md) preserves the first
full grid's measurements and plots, including its explicit 3 s deadline override.

### Loop-length baseline fits

Fit small polynomial baselines and compare residuals on the completed grid:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length \
  artifacts/loop-length-grid/leppavaara-north \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-length-fit/leppavaara-north
```

The input is the raw compressed grid plus its completed manifest; the database
and matching numeric artifact must have the same dataset identity. Use a fresh
analysis directory. Only completed evaluations supply length labels, retaining
both sides and counting the zero-width candidate once. Saved grid files are not
modified. Preferences and the direction frame come from the grid manifest.

Two unpenalized Dijkstra searches compute outward and return distances at each
snapped turnaround under the original surface/stair policy. Reverse endpoint
interpolation reverses the segment's allowed directions. The feature search
budget is the largest observed feasible leg plus 100 m; this sets computation
extent, while the features themselves are independently computed shortest
distances. Bounds use the prepared projected-distance lower bound, and a reached
loaded frontier rejects the feature computation. Zero-width label agreement is
reported as an independent check, not used to construct the features.

Six ordinary least-squares models compare proportional and affine radial trends,
angular terms, network-distance scaling, an anchored network baseline, and an
affine radial trend with network-detour interactions. Width is normalized by
0.18. Models are pooled across side assignments, have no monotonicity or positivity
constraints, and are intended for the sampled domain. Exact basis terms, units,
and full-data coefficients are saved in `report.json`.

Validation leaves one spatial block out at a time. All widths and sides at each
position stay together; training excludes a buffer around the block. Defaults
are `--block-size 5 --buffer 1`, yielding sixteen folds on the 20 × 20 grid.
Full-data fits are reported separately from held-out predictions. Model
comparison is exploratory; it is not a separate untouched final test set or
validation across starts/preferences.

Outputs include `network-features.json`, `predictions.csv` with fitted and
held-out predictions, and `report.json` with provenance, coefficients, metrics,
per-width errors, spatial residual correlation, largest errors, and feature
preparation timings. PNG/SVG figures show prediction comparison, held-out
residual maps, residuals versus inputs, and error versus width. Residuals mean
actual minus predicted length; maps average side assignments without fabricating
missing labels. The [first fit report](archive/history/55-loop-length-baselines.md)
preserves measured results and interpretation.
The [Pasila repetition](archive/history/56-pasila-loop-length.md) uses the same
grid and validation settings at a second start, with locally refitted models.

### Loop-length MAP mixtures

Fit a Bayesian MAP mixture of polynomial experts from a completed baseline
analysis, reusing its independently computed network features and actual labels:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length_mixture \
  artifacts/loop-length-fit/leppavaara-north-2026-10-28-final \
  artifacts/loop-length-mixture/leppavaara-north-v1 \
  --components 1 2 3 4 --restarts 4
```

Use a fresh output directory. The input must contain `report.json` and the
baseline `predictions.csv`; only `network_affine` rows are read, and original
length labels are used rather than baseline predictions. No planner calls or
network searches are needed. NumPy and SciPy supply the fitting operations;
no new dependencies are required. See the
[mathematical reference](reference/loop-length-mixture.md) for basis definitions,
priors, MAP updates, and the distinction between mixture spread and posterior
parameter uncertainty.

The defaults compare K=1–4 with four seeded restarts, at most 300 EM iterations,
relative objective tolerance 1e-6, and seed 0. `--block-size 5 --buffer 1` retains
the baseline spatial grouping of all widths and sides at each position.
Scalers are fitted separately in each training fold. Priors are configurable
through `--coefficient-sd-m`, `--intercept-sd-m`, `--gate-sd`, `--variance-shape`,
and `--variance-scale-m2`; their initial values are documented in the reference.

`report.json` saves input identity and hash, priors, training scalers, parameters,
objective histories, convergence, effective component counts, full-data and
fold-specific fits, held-out soft/hard error metrics, conditional log density,
per-width/side soft errors, and the refitted global baseline comparison.
`predictions.csv` saves each held-out observation's mean, hard prediction,
mixture variance, component weights, log density, and fold. Comparisons are
exploratory; inspect nonconverged fits and poorly occupied experts. Parameter
uncertainty, interval calibration, and adaptive target-length sampling remain
outstanding validation and implementation work.
The [2026-10-29 comparison](archive/history/57-loop-length-mixture.md) preserves
the first one- through four-expert results with three seeded restarts.

To compare a nonlinear gate while keeping the expert basis fixed:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length_mixture \
  artifacts/loop-length-fit/leppavaara-north-2026-10-28-final \
  artifacts/loop-length-mixture/leppavaara-rbf \
  --components 4 --restarts 3 --gate rbf \
  --rbf-count 16 --rbf-length-scale 0.8 --plot-widths 0.12 0.36
```

`--gate linear` remains the default. The RBF gate adds radial features over
training-standardized forward/lateral coordinates and width; scaling and
farthest-point center selection are fitted independently in each training fold.
The report includes the fitted centers and length scale. Both gate options now
write PNG/SVG category and maximum-gate-probability maps at `--plot-widths`
(default 0.12 and 0.36, which must exist in the input). Matplotlib from the
experiments extra supplies plotting. Maps show the same full-data model across
both side assignments and selected widths; component labels are arbitrary
across fits. Missing successful observations remain grey. The probability maps
show input-only gate probabilities, not length-conditioned responsibilities or
posterior parameter uncertainty. Report schema version 2 records these contracts.
The [2026-10-30 RBF comparison](archive/history/58-rbf-loop-length-gate.md)
preserves held-out results and category maps for two length scales and the
linear comparison.

### Other experiments

The CLI anchor baseline remains a separate experiment, with its own distance,
ascent, stairs, and overlap settings:

```sh
uv run --extra web python -m runmap.cli routes baseline leppavaara-flat-10k
uv run --extra experiments python -m runmap.experiments.smooth_loops
uv run --extra experiments python -m runmap.experiments.smooth_loop_obstacles
uv run --extra experiments python -m runmap.experiments.plot_hill_penalties
```

Compare the release-built Rust integrator with the Python reference on the real
profile route, including conversion overhead and fresh per-request field caches:

```sh
uv run --extra web python -m runmap.experiments.benchmark_integration \
  --repeats 20 --output artifacts/pathfinding-profile/first-rust/integration-benchmark.json
```

This reports median/p95 integration and planner times and checks both legs' paths
and costs. It excludes dataset loading, snapping, HTTP delivery, and rendering.
The [first Rust report](archive/history/33-rust-integration-kernel.md) records the
initial result; wider interaction and concurrency checks remain in the roadmap.

Benchmark the Python A* integer index against the retained string-indexed baseline:

```sh
uv run --extra web python -m runmap.experiments.benchmark_integer_ids \
  --repeats 20 --output artifacts/pathfinding-profile/integer-ids/benchmark.json
```

Both searches remain Python. Complete-route comparisons use the same integrator
on both sides, with an additional profile using Python integration explicitly.
Both planners now prepare shared integer feature IDs; the string-search reference
adapts indexed callbacks at its boundary. Its historical measurements predate
this callback migration and are not directly comparable to current timings.
The benchmark alternates implementations, verifies paths/costs/expansion counts,
includes endpoint-overlay preparation, and reports isolated length-only search,
index preparation time, and retained allocations. See the
[integer-index report](archive/history/34-integer-search-index.md) for scope and
the initial measured tradeoffs.

Baseline results go under `data/routes/prepared/`; synthetic results and hill
plots go under `data/experiments/`. For scripts taking explicit report paths,
create a fresh output directory and retain the model/dataset identity:

```sh
mkdir -p data/experiments/review
uv run --extra web python -m runmap.experiments.audit_routing_preferences \
  data/paths/prepared/leppavaara-flat-10k/graph.json \
  data/experiments/review/preferences-audit.json
uv run --extra web python -m runmap.experiments.benchmark_hill_preferences \
  data/paths/prepared/leppavaara-flat-10k/graph.json \
  data/experiments/review/hills.json
```

`benchmark_path_tiles` and `benchmark_building_access` similarly take graph and
output paths. The browser tile benchmark requires API/Vite and Chrome remote
debugging on port 9225:

```sh
node web/scripts/benchmark-path-tiles.mjs data/experiments/review/path-tiles-browser.json
```

Publish selected dated evidence in the [archive](archive/README.md), keeping
reports and supporting images together. Do not overwrite historical evidence
to imply that it validates the current model.

## Sources and attribution

Acquisition preserves provider, retrieval time, bounds, checksums, and source
provenance. Keep MML Elevation model 2 m attribution and its recorded CC BY 4.0
license metadata with published derivatives; OSM has separate contributor/ODbL
attribution. The default basemap uses OSM Shortbread vector tiles. Provider
terms and production hosting suitability must be checked before publication;
no public deployment is part of the current setup.

Source references: [MML dataset](https://www.maanmittauslaitos.fi/en/maps-and-spatial-data/datasets-and-interfaces/product-descriptions/elevation-model-2-m),
[OSM attribution](https://www.openstreetmap.org/copyright), and
[OSM vector tile policy](https://operations.osmfoundation.org/policies/vector/).

## Multi-start loop-width sweep

Sample physical route length against width while holding requested turnaround
radius and bearing fixed:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_width_sweep \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-width-sweep/<fresh-run-name>
```

Defaults: five starts (Leppävaara, Pasila, Keskuspuisto, Lauttasaari, Viikki),
requested projected radii 1,500 and 3,000 m, twelve equally spaced bearings,
widths 0/0.06/0.12/0.18/0.24/0.30/0.36/0.42/0.50/0.60, and a 3 s planner
deadline. Hills are off, all surfaces allowed, stairs avoided, and snap radius
is 50 m. `--bearings`, `--radii`, `--widths`, and `--timeout` override sampling.
Width lists must increase strictly from zero. Starts are explicit experimental
coordinates in `DEFAULT_STARTS`; they are not automatically moved to nicer paths.
The output directory must not already exist. Sampling defaults to one worker and
shares bounded graph caches across widths, releasing them between starts.
`--workers 2` uses the two planner admission slots with ordered output. The
manifest records concurrency; parallel wall times are not isolated latency
measurements. `--max-area-km2` and `--max-segments` override only the experiment's
search limits and are recorded in the manifest; runtime defaults stay unchanged.

Outputs: full `samples.jsonl.gz`, a manifest with dataset/source/configuration
identity and raw-file digest, `matched.csv`, `report.json`, and three PNG/SVG
figures. To repeat only analysis and plotting:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.plot_loop_width_sweep \
  artifacts/loop-width-sweep/<completed-run-name>
```

Analysis requires a complete manifest and matching raw digest/count. It retains
only positions with complete results at every width, both nonzero-width side
assignments, and identical endpoint snaps across widths. Orientations are averaged
per position before reporting means, population SD, and 10th–90th percentiles
across positions. Pooled statistics weight retained positions equally, so starts
with more retained bearings contribute more. Spread is not a confidence interval.
Failed searches remain outcomes, not fabricated lengths. Sparse surviving cohorts
and excluded difficult directions limit generalization.

The zero-width physical length supplies the unpenalized round-trip baseline with
hills off. The ellipse comparator adds the former geometric width allowance using exact
snapped projected separation; this isolates estimator behavior from map-grid
interpolation. No fitted replacement is installed by this command. The
[first multi-start report](archive/history/59-multi-start-loop-width.md) preserves
observations and figures.

### Anchored empirical width polynomials

Extend the directional sweep to longer turnaround distances and fit candidates:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_width_sweep \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-width-sweep/<fresh-extended-run> \
  --radii 1500 3000 5000 10000 --timeout 15 \
  --max-area-km2 10000 --max-segments 1200000 --workers 2
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_width \
  artifacts/loop-width-sweep/<completed-extended-run> \
  artifacts/loop-width-fit/<fresh-fit-run>
```

The example deliberately enlarges offline search coverage: production area limits
can censor 10 km turnarounds at wide settings and leave no all-width matched
cohort. It does not change the app's limits. The extension reruns all radii with
one deadline and loaded native binary; the
manifest records the binary SHA-256 as well as dataset/source identity. Raw
responses retain geometry; analysis releases it while reading to bound memory.
Four-radius overview plots use a 2 × 2 layout.

The fitting command uses the sweep's all-width matched cohorts, with both route
orientations averaged per turnaround. It compares degrees 2, 3 and 4 in three
families, all anchored to the zero-width baseline:

- Width only: `L = b + r P(q)`.
- Network detour: `L = b + r [P(q) + (b/r - 2) Q(q)]`.
- Detour and radius: add `r (r/10000) S(q)` to the preceding expression.

Here `q = width/0.6`, `r` is snapped projected separation in metres, `b` is the
hills-Off zero-width distance, and each polynomial has no constant term.
Weighted least squares minimizes error in `(L-b)/r`. Each represented
start/radius cell has equal total weight. No outlier clipping or robust loss is
used; sparse constrained starts, including Lauttasaari, remain in the fit.
Failed planner searches are censored rather than assigned length labels.

Validation leaves out each entire start, then independently each entire requested
radius, grouping all bearings, widths and orientations. Model selection uses
start/radius-balanced relative RMSE at nonzero widths in whole-start holdout.
Zero-width observations remain exact anchors but are excluded from reported error
metrics. The comparison is exploratory model selection, not an untouched final
test. It does not prove target-distance contour success or individual-route
quality. Dense-width diagnostics report predictions below the shortest baseline
or decreasing width response; constraints are not imposed on the fit.

The fresh output directory contains `fit.json` (coefficients, source digest,
full-data and grouped-validation metrics, physical diagnostics),
`predictions.csv`, and PNG/SVG fitted-curve and validation comparisons. The
command does not change the runtime turnaround model.
The [extended measurement report](archive/history/60-extended-width-polynomials.md)
records the larger-window experiment, matched cohorts, coefficients, validation
scores, and the tradeoff between a simple cubic and the richer numerical winner.

### Export runtime turnaround calibration

The app ships the simple cubic's coefficients and width-dependent empirical
residual knots as a data-only Python module, independent of experiment libraries.
To reproduce the current calibration from the preserved raw sweep:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.calibrate_turnaround \
  artifacts/loop-width-sweep/multi-start-wide-window-2026-11-02 \
  artifacts/loop-width-fit/<fresh-calibration-report>.json \
  --python-output src/runmap/routing/turnaround_calibration.py
```

The report path must be fresh. `--python-output` explicitly replaces the generated
module; omit it when only producing a comparison report. The exporter refits the
simple cubic with the same equal-cell loss and whole-start holdout, then adds
both individual route orientations to its residual calibration. Quantile bounds
are in route metres per metre of snapped direct separation. The runtime
interpolates the knots and scales them by separation; there is no online fitting
or extra route search. Nominal 80% spread is empirical, not an independent
coverage guarantee. Model and calibration version names must change when shipped
coefficients or residual data change, so response caches remain distinct.
See [routing mathematics](reference/routing-mathematics.md#turnaround-region-estimate)
for the mean, interval, map-region semantics, and calibration domain.

## Capital-area environment layers

The main map uses an independent regional bundle. Its default footprint matches
`helsinki-capital-area` routing and terrain: EPSG:3067
`[360000, 6660000, 400000, 6700000]`, with a 1000 m source halo.
The default bundle was prepared from the
[shared Finland PBF](#shared-finland-osm-snapshot-pipeline). An Overpass-based
regional acquisition remains available as an alternative:

```sh
uv run --extra environment python -m runmap.sources.environment \
  config/environment/helsinki-capital-area.json --dry-run
uv run --extra environment python -m runmap.sources.environment \
  config/environment/helsinki-capital-area.json
uv run --extra web --extra environment python -m runmap.environment.regional \
  data/environment/raw/helsinki-capital-area
```

Schema 2 acquisition permits a bounded 50 km span including halo and subdivides
Overpass queries to at most 64 km² before OSMnx's projection/subdivision handling.
It retains the same raw-cache/resume and completed-directory protection as the
pilot. `RUNMAP_OVERPASS_URL` can select an alternative service; the manifest
records the endpoint used. Public-provider capacity can prevent acquisition;
a failed download is not prepared coverage. Repeating acquisition reuses retained
responses. Buildings are omitted from this score-only extract; source selectors
are recorded in the configuration.

Regional preparation writes a tiled multiband TIFF in 4 km windows, with context
derived from the configured field radii and road display-floor distance. It never
allocates a region-sized 2 m coverage-sampling array. Source objects and their
spatial index remain resident during offline preparation. A fresh output directory
is required; only a final manifest publishes a complete bundle. Defaults are
baseline v3 and `data/environment/prepared/helsinki-capital-area-v3`.

`RUNMAP_ENVIRONMENT_TILE_DIRECTORY` selects the main-map bundle independently of
the pilot inspection paths. Missing bundles disable only environment layers.
Restart the API after selecting another bundle. Interactive requests never
acquire OSM data or prepare analytical fields. See the
[regional artifact contract](reference/prepared-data.md#regional-environment-bundles)
for diagnostic limits and the [tile API](reference/api.md#environment-map-tiles).

Project the four analytical score bands and two context-support bands onto the
prepared network's physical segments with a fresh output path:

```sh
uv run python -m runmap.paths.environment_join \
  data/paths/geofabrik-2026-11-05/prepared/helsinki-capital-area/network.sqlite \
  data/environment/prepared/helsinki-capital-area-v3 \
  data/environment/joins/helsinki-capital-area-v3/geofabrik-2026-11-05.sqlite
```

The command verifies the raster against its completion manifest and publishes
the join database only after every segment is projected. The join stores network
and raster identities; use a new destination when either source changes. SQL
readers can select segment numbers in bounded batches and integrate partial
traversals by graph chainage. To attach it to native numeric routing, set
`RUNMAP_ENVIRONMENT_JOIN_DATABASE` to this SQLite path. Set
`RUNMAP_ENVIRONMENT_JOIN_RASTER_DIRECTORY` to the matching raster bundle if it
differs from `data/environment/prepared/helsinki-capital-area-v3`. The network,
numeric artifact, and join must have the same network identity. Startup rejects
a mismatched join. Enabled preferences load their selected search-area intervals;
when environment weights are Off, only returned-route diagnostic detail is read.
Preferences default to Off, so this configuration alone does not change route
choices. See the
[join contract](reference/prepared-data.md#segment-projection-artifact).

For programmatic route comparisons, pass `EnvironmentWeights` through
`numeric_plan_run(..., environment_weights=...)`. The numeric graph must have
been loaded with the validated join connection. For the reference planner, pass
that connection to `load_local_network(..., environment_connection=...)`, then
call `plan_run(..., environment=local.environment, environment_weights=...)`.
Both planners retain the existing distance/hill/shape terms and report the four
environment components separately. These explicit weights are experimental;
public Off/Low/High weight levels have not been selected.

## Shared Finland OSM snapshot pipeline

For repeatable offline processing, download the complete Finland PBF once from
Geofabrik. This acquisition path does not use Overpass. Install the optional
`osm` extra for Pyosmium, retaining other extras needed by the application:

```sh
uv sync --extra web --extra environment --extra experiments --extra osm
uv run --extra osm python -m runmap.sources.geofabrik \
  --output data/osm/raw/finland-2026-11-05
uv run --extra osm python -m runmap.sources.pbf \
  data/osm/raw/finland-2026-11-05/finland.osm.pbf \
  config/environment/helsinki-capital-area.json \
  --output data/osm/extracted/helsinki-capital-area-2026-11-05
```

Choose fresh output names for subsequent snapshots. The download resolves
`finland-latest.osm.pbf` to a dated provider URL before transferring data, saves
that URL and provider MD5, streams into a `.part` file, checks the MD5, and records
SHA-256 before publishing `manifest.json`. An interrupted transfer reuses its
pinned URL and requests a byte-range resume; if the server ignores the range,
the partial file is restarted. Completed snapshots cannot be overwritten.
A checksum failure leaves an unpublished partial file; investigate or choose a
fresh directory rather than treating it as usable source data.

The PBF remains the complete, unfiltered provider Finland extract. Local
processing assembles full ways and multipolygons before spatial selection,
including enclosing polygons without vertices in the requested region. Polygon
holes are retained. The node-location index lives in a temporary disk file under
the extraction directory and is removed after processing. Allow several GB of
working disk space. The importer streams the national source, while retained
features and routing references scale with the selected region. Tagged but
unassembled multipolygon and invalid-geometry diagnostics describe the entire
source, not an independently confirmed regional completeness mask.

The resulting directory contains:

- `environment/`: `request.json`, WGS84 `features.geojson`, and the acquisition
  manifest required by regional raster preparation. Selection includes the halo.
- `network.json` and `network.json.json`: highway ways intersecting the core,
  with every referenced node and its tags, including vertices outside the core.
  The format is compatible with existing path preparation. All highway classes
  are retained here; existing graph rules decide pedestrian eligibility.
- `manifest.json`: shared PBF identity, source timestamp, dependency/implementation
  identities, output identities, diagnostics, and import time.

Continue with the existing processing pipelines:

```sh
uv run --extra web --extra osm python -m runmap.environment.regional \
  data/osm/extracted/helsinki-capital-area-2026-11-05/environment
uv run --extra web python -m runmap.cli paths \
  --data-root data/paths/geofabrik-2026-11-05 prepare helsinki-capital-area \
  --input data/osm/extracted/helsinki-capital-area-2026-11-05/network.json
uv run --extra web python -m runmap.cli paths export-sqlite \
  data/paths/geofabrik-2026-11-05/prepared/helsinki-capital-area/graph.json \
  data/paths/geofabrik-2026-11-05/prepared/helsinki-capital-area/network.sqlite
uv run python -m runmap.cli paths export-numeric \
  data/paths/geofabrik-2026-11-05/prepared/helsinki-capital-area/network.sqlite \
  data/paths/geofabrik-2026-11-05/prepared/helsinki-capital-area/network.numeric.sqlite
```

The separate path data root preserves the existing prepared routing dataset.
Path preparation verifies the PBF-export sidecar checksum and experiment bounds,
and carries the PBF checksum, timestamp, provider URL, and importer identity into
graph provenance. Existing explicit Overpass JSON inputs remain supported.
Select the newly prepared database through the existing API configuration only
when ready to review it. The raster default is already the capital-area bundle;
its API needs no raw source file after successful preparation.

Validate snapshot download/resume, multipolygon selection, complete highway
references, and downstream provenance with:

```sh
uv run --extra web --extra osm python -m unittest discover -s tests -p 'test_osm_pbf.py' -v
```

PBF-specific tests skip when the optional `osm` extra is unavailable; the downloader
checks do not need Pyosmium.

The API also discovers `environment-join.sqlite` beside the selected network
database. Prepare it against that exact network and the configured raster bundle:

```sh
uv run python -m runmap.paths.environment_join \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  data/environment/prepared/helsinki-capital-area-v3 \
  data/paths/prepared/helsinki-capital-area/environment-join.sqlite
```

Restart the API after publishing the join. Explicit
`RUNMAP_ENVIRONMENT_JOIN_DATABASE` overrides sibling discovery.

## Local Suunto integration

Suunto export is optional and disabled by default. Install the separate
`suunto-route-import` repository and its pinned dependencies using its README
(Node.js 24+ and pnpm). Configure its private `.env` with `SUUNTO_EMAIL` and
`SUUNTO_PASSWORD`; keep that file mode `600`. Runmap does not read these values
into the browser or persist Suunto sessions.

Start the backend with an absolute importer checkout path:

```sh
RUNMAP_SUUNTO_IMPORTER=/absolute/path/to/suunto-route-import \
  uv run --extra web python -m uvicorn runmap.api.app:app --reload
```

`RUNMAP_SUUNTO_NODE` optionally selects a Node executable (default `node`).
`RUNMAP_SUUNTO_STORAGE` optionally selects durable private operation storage
(default `data/private/suunto` under the Runmap checkout). Keep storage on a local
filesystem with POSIX file locking; the integration currently targets macOS/Linux.
New operation directories use mode `700`, and GPX/metadata/results use `600`.
Retain receipts for uncertain writes and protect backups: receipts contain private
route/account data. No automatic retention cleanup is performed.

Runmap invokes its own `integrations/suunto/runner.mjs`, loading the sibling's
TypeScript modules through its installed `tsx` loader. It does not parse CLI log
messages or modify the sibling repository. The adapter depends on that checkout's
current internal module interfaces; rerun the integration checks after updating
it. Node loads the sibling `.env` directly. Credentials never enter command-line
arguments or frontend build variables.

Only loopback clients/hosts are accepted. Browser origins must match the backend
or the standard local Vite origin at port 5173. Suunto writes require the
`X-Runmap-Action: suunto` header. Do not expose this single-account bridge through
a public reverse proxy; hosted use requires per-user authentication and isolation.

Requests wait up to 90 seconds for the importer. Durable operation IDs and receipts
support recovery after interruption; writes are never retried automatically. The
subprocess inherits the operation lock so an API restart does not allow selection
while an earlier child process is still running.

Offline validation:

```sh
uv run --extra web python -m unittest discover -s tests -p 'test_suunto.py' -v
pnpm --dir web test
pnpm --dir web build
```

These checks do not authenticate or create real routes. The user confirmed the
live Runmap workflow and successful watch sync on 2026-11-11. Selection recovery,
elevation display, and keyboard/touch review remain explicit acceptance checks.

### Native Gaussian guidance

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
See [eligibility and mathematics](reference/routing-mathematics.md#native-approximate-gaussian-guidance).

Generate the packaged slice from a padded fine-grid solve, then rebuild:

```sh
uv run python -m runmap.experiments.prepare_gaussian_table
uv run --no-sync maturin develop --release --locked --uv
```

The generator writes `rust/data/gaussian-default.bin` and its provenance JSON.
The [binary contract](numeric-routing-format.md#embedded-gaussian-guidance-table)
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

#### Visualize searched segments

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
