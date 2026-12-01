# Architecture

Runmap prepares elevation and pedestrian-network data offline, then serves a
local map for terrain exploration and run planning. Python owns preparation,
storage, and HTTP delivery. Rust searches routes inside the Python process.
TypeScript displays the results with MapLibre in the browser.

A planning request follows four steps: the browser sends endpoints and
preferences, Python loads a bounded region, Rust searches it, and Python returns
the selected route geometry and diagnostics. Elevation profiles and exports are
requested separately. See the [guide](guide.md) for user behavior and the
[glossary](glossary.md) for network and storage terms.

## System view

```mermaid
flowchart LR
    MML["MML elevation"] --> Prepare["Python preparation CLI"]
    OSM["OSM extract"] --> Prepare
    Prepare --> Terrain["Elevation catalog and raster products"]
    Prepare --> Network["Prepared network.sqlite"]
    Network -->|offline export| Numeric["Numeric routing artifact"]
    Network -->|physical segment projection| EnvJoin["Environment join SQLite"]
    Network --> SignalJoin["Signal passage SQLite"]
    OSM --> EnvRaster
    OSM -->|exact matching source| SignalJoin
    SignalJoin --> API
    EnvRaster["Regional analytical raster"] --> EnvJoin
    EnvRaster --> API
    Terrain --> API["Python / FastAPI"]
    Network --> API
    Numeric --> API
    API <-->|"bounded graph buffers and results"| Rust["Rust routing kernels"]
    Browser["TypeScript / MapLibre"] <-->|"HTTP: tiles and JSON"| API
    Browser --> Basemap["External basemap provider"]
```

Data is downloaded and prepared with command-line tools before the server uses
it. Map requests read local prepared files. Panning does not download new source
data.
Basemap tiles are a separate browser dependency and do not provide the network
used for routing. SQLite is embedded file storage, with no database server.

## Data preparation

The shared OSM pipeline downloads a fixed Finland PBF snapshot and produces
regional environment features and highway JSON with matching source identities.
Overpass acquisition remains an alternative. The interactive server reads
neither the national PBF nor raw environment geometry for ordinary map requests.

Elevation preparation validates rasters, records provenance in a catalog, and
pins source versions in coverage manifests. Smoothing and differentiation
produce terrain products for map rendering and path measurements. Smoothed
height rasters provide route profiles; source elevation provides contours.

Network preparation turns OSM ways into physical path segments and directed
arcs, samples terrain, and prepares access policies and measurements for the
whole extract. Runtime selection preserves those full-network rules.
Separate offline jobs prepare environment intervals along segments and crossing
gates or junction movements for traffic-light avoidance.

The [preparation recipes](development/data-preparation.md) explain the build
order; [prepared data](reference/prepared-data.md) owns provenance, publication,
and matching contracts.

<a id="sqlite-storage-foundation"></a>

## Prepared storage

| Prepared data | Runtime role |
| --- | --- |
| Elevation catalog, coverage manifests, and rasters | Terrain tiles, source contours, and manifest-pinned route heights |
| Network SQLite | Geometry, measurements, policy evidence, snapping, display, and spatial queries |
| Numeric routing SQLite | Compact graph arrays for native search |
| Regional environment TIFF | Tiled environment map layers, independent of routing preferences |
| Environment join SQLite | Optional observations along physical segments for route costs and diagnostics |
| Signal sidecar | Crossing passage records and spatially indexed source points |
| Optional packed routing inputs | Chunked hill, environment, and signal observations; required for topology format 3 |

Readers validate matching dataset and model identities. The default SQLite
backend does not need source graph JSON at request time. JSON remains an export
input and an explicitly selected compatibility backend. File layouts and memory
ownership belong in the [numeric format reference](numeric-routing-format.md).

<a id="api-and-analysis-services"></a>

## API and routing

FastAPI owns dataset services, database connections, and process-local caches.
Terrain and path services are independent: missing path artifacts leave terrain
exploration available. Path endpoints query the network database for map tiles,
snapping, and selected geometry.

Planning and distance exploration share access policies, snapping, and the
numeric graph service. Python selects the search region and loads immutable
chunks; Rust searches them through PyO3. Numeric planning uses circular regions
and directed expansion. Reference planning uses square windows; exploration uses
rectangular windows enclosing the start segment and its distance budget.
Unloaded connections remain distinct from true dead ends and source boundaries.
Expansion is heuristic and can miss a better route outside the loaded region.

Native target searches default to approximate Cartesian Gaussian guidance with
baseline fallback. It changes queue ordering, not actual path costs, and does
not promise minimum-cost routes. Landmark tables remain an opt-in experiment.
The Python reference supports comparisons and planning without a numeric artifact.

Chunk caches reuse overlapping regions; exact-area caches reuse prepared graphs.
Active graphs retain their buffers after eviction. Separate working-memory
admission limits conservative allowances through search; cache and admission
budgets do not cap total process RSS. Search state and costs belong to each
request. HTTP admission, deadlines, and cooperative cancellation bound active work.

See [routing runtime](reference/routing-runtime.md) for loading and preference
boundaries, [API reference](reference/api.md) for requests and result lifetimes,
and [routing mathematics](reference/routing-mathematics.md) for calculations.

## Browser application

The application coordinator shares the start and routing policy between planning
and exploration. Feature controllers own requests and displayed results.
Map-layer visibility is independent of planner activation. Run settings share
the planning panel on desktop and the bottom panel on phones; map settings use
a modal dialog. Named presets store semantic preference levels in browser-local
storage without server persistence.

The browser cancels superseded requests and rejects stale responses. Run requests
carry a page session and increasing revision; the server uses them to cancel
superseded work. Changes mark existing routes out of date until Generate is used.

Distance shading uses cached exploration snapshots. Turnaround shading adds a
reverse distance search and contours an offline-calibrated cubic estimate with
empirical uncertainty. It advises endpoint selection independently of planning;
no model fitting occurs during requests. See [distance shells](distance-shells.md).

Route elevation reads ordered traversals and smoothed height rasters without
rerouting or depending on hill preferences. The browser owns profile caching,
chart interaction, and GPX serialization. The optional local Suunto adapter
invokes a separate importer; durable receipts track creation and selection.
The importer owns authentication and transfer; the Suunto app owns watch sync.
See [Suunto setup](development/suunto.md) and its
[API contract](reference/api.md#local-suunto-export).

Environment layers read regional raster tiles independently of route costs.
A separate [developer inspector](reference/environment-inspection.md) shows pilot
source geometry and raster evidence. Missing environment datasets do not disable
terrain or basic routing.

## Ownership and deployment

Prepared datasets are read-only to the server. Caches and exploration snapshots
belong to one process; snapshots cannot be resolved by another worker or after a
restart. The current local setup uses one worker. Missing terrain derivatives
can still be computed synchronously on request. Vite serves the frontend during
development; FastAPI can serve built assets. Fonts are bundled locally.

Hosting, multi-worker coordination, and wider coverage remain future work.
[Development](development.md) owns configuration, the
[latency reference](100ms-routing-architecture.md) owns performance targets and
measurement boundaries, and the [roadmap](roadmap.md) owns outstanding work.

## Source map

Python locations below are relative to `src/runmap/`.

| Component | Location |
| --- | --- |
| Acquisition and region definitions | `sources/`, `regions.py`, `cli.py` |
| Elevation storage and terrain calculations | `elevation/`, `terrain/` |
| Network preparation and artifact access | `paths/` |
| Shared routing and native adapters | `routing/`, `rust/src/` |
| Python reference algorithms | `routing_reference/` |
| HTTP contracts and dataset services | `api/` |
| Map rendering and interaction | `web/src/` |
| Reproduction and performance experiments | `experiments/` |


## Previous section links

The detailed routing sections now live in the [routing runtime reference](reference/routing-runtime.md).

<a id="routing-backend-boundaries"></a>
<a id="reusing-graph-data"></a>
<a id="prepared-routing-inputs"></a>
<a id="storing-preference-data-separately"></a>
<a id="native-traversal"></a>
<a id="searching-and-describing-the-selected-path"></a>
<a id="keeping-a-python-reference"></a>

See [routing runtime](reference/routing-runtime.md#routing-backend-boundaries).

<a id="optional-local-suunto-export"></a>

See [Suunto setup](development/suunto.md) and the [API contract](reference/api.md#local-suunto-export).
