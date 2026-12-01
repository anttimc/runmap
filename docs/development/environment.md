# Prepare environment data

Use the shared Finland snapshot pipeline for matching regional environment and
network sources. The smaller Overpass pilot supports developer inspection.
Map rasters and routing segment joins are separate outputs; neither is required
for terrain-only use.

[Development overview](../development.md) · [Documentation index](../README.md)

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
The [environment experiment](../environment-preferences.md) defines later stages.

Run offline acquisition checks with:

```sh
uv run --extra environment python -m unittest discover -s tests \
  -p 'test_environment_acquisition.py' -v
```

### Inspect environment source geometry

The **Environment data inspector (developer tool)** is available directly at
`/environment.html`; it is not linked from the main running map.
After acquiring the pilot, run the usual API and frontend servers (see
[server commands below](../development.md#native-integration-kernel)) and open `http://localhost:5173/environment.html`.
The page is also included in `pnpm --dir web build` and served by FastAPI at
`/environment.html` when `web/dist` exists. It loads independently of terrain
and path configuration. Source-layer controls and overlap inspection are
described in the [guide](../reference/environment-inspection.md#environment-data-inspector-developer-tool).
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

Defaults: [baseline configuration](../../config/environment/baseline-v3.json) and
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
See the [field contract](../reference/prepared-data.md#environment-raster-bundles).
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
[regional artifact contract](../reference/prepared-data.md#regional-environment-bundles)
for diagnostic limits and the [tile API](../reference/api.md#environment-map-tiles).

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
[join contract](../reference/prepared-data.md#segment-projection-artifact).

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
