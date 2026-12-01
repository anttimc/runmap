# Prepare terrain and network data

Prepare elevation, import paths, and export the network database before adding
numeric routing or optional preference datasets. Commands run from the repository
root. See [numeric routing](numeric-routing.md) for the next export step and
[environment preparation](environment.md) for regional layers and segment joins.

[Development overview](../development.md) · [Documentation index](../README.md)

## Prepare elevation

Source data and generated artifacts are ignored by Git. Copy
[.env.example](../../.env.example) to `.env` and supply an MML API key for acquisition.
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
[prepared data](../reference/prepared-data.md#elevation-products) for grids and artifact identities.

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
the JSON loader. Distance shells require the matching numeric artifact. After exporting the
network below, follow [numeric routing setup](numeric-routing.md) to create it.


## Export a SQLite network dataset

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
[prepared routing inputs](../reference/routing-runtime.md#prepared-routing-inputs).

The default local capital-area generation was rebuilt and activated with policy
v3 on 2026-11-30. Its previous generation is retained at
`data/paths/prepared/helsinki-capital-area-policy-v1-backup-2026-11-30/`.
The [rebuild record](../archive/history/2026-11-30-maintained-path-policy.json)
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
See the [migration roadmap](../roadmap.md#next-sqlite-storage-and-bounded-network-loading)
for planner area expansion.

Add `--explore-budget-km 3` to compare exploration preparation and start-distance
inspection in the SQLite/JSON reader subprocesses. Numeric SQLite readers also
measure both shell methods. The probe
checks output hashes, includes reader RSS, and reports selected local graph size
and snapshot cache ownership. SQLite preparation includes loading its bounded working set; numeric snapshots
retain only sparse distances. Warm samples in this delivery probe reuse the
snapshot cache. JSON preparation follows whole-dataset initialization and static-delivery work.
Those startup costs are reported separately. See the
[exploration report](../archive/history/47-sqlite-exploration.md).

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
described in the [loading configuration](numeric-routing.md#circular-loading-trial). The reference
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
[planner report](../archive/history/48-sqlite-runs.md) for results and limitations.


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
[storage contracts](../reference/prepared-data.md#traffic-light-sidecar) and
[attribution limits](../traffic-light-avoidance.md).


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
