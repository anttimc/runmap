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

## Preparation order

A fresh checkout has no prepared data. Follow these steps in order:

1. [Prepare elevation and paths, then export `network.sqlite`](development/data-preparation.md).
2. [Export numeric routing](development/numeric-routing.md) for native planning and distance layers.
3. Optionally [prepare environment data](development/environment.md) and
   [traffic-light passages](development/data-preparation.md#prepare-traffic-light-passages).
   Add packed routing inputs only after their source datasets exist.
4. Start the API and frontend from separate terminals:

```sh
uv run --extra web python -m uvicorn runmap.api.app:app --reload
pnpm --dir web dev
```

Open the Vite URL. Restart the API after changing prepared artifacts or rebuilding
the native extension. Terrain exploration can run without path artifacts.

## Task recipes

| Task | Recipe |
| --- | --- |
| Prepare terrain and network data | [data preparation](development/data-preparation.md) |
| Prepare environment data | [environment](development/environment.md) |
| Configure numeric routing | [numeric routing](development/numeric-routing.md) |
| Measure routing performance | [routing benchmarks](development/routing-benchmarks.md) |
| Run routing experiments | [routing experiments](development/routing-experiments.md) |
| Run loop-length experiments | [loop experiments](development/loop-experiments.md) |
| Configure local Suunto export | [suunto](development/suunto.md) |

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
| `RUNMAP_ROUTING_WORKING_BYTES` | 8,589,934,592 bytes (8 GiB) of conservative active graph/search allowances per dataset; independent of retention and total RSS |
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

## Previous section links

The long development guide was split by task. These anchors keep older reports
linked to the relevant recipe; maintained documents link directly to the new pages.

<a id="prepare-elevation"></a>
<a id="prepare-paths"></a>
<a id="export-a-sqlite-network-dataset"></a>
<a id="prepare-traffic-light-passages"></a>
<a id="sources-and-attribution"></a>

See [Prepare terrain and network data](development/data-preparation.md).

<a id="acquire-environment-pilot-data"></a>
<a id="inspect-environment-source-geometry"></a>
<a id="prepare-environment-rasters"></a>
<a id="capital-area-environment-layers"></a>
<a id="shared-finland-osm-snapshot-pipeline"></a>

See [Prepare environment data](development/environment.md).

<a id="export-numeric-routing-and-packed-inputs"></a>
<a id="circular-loading-trial"></a>
<a id="native-gaussian-guidance"></a>
<a id="visualize-searched-segments"></a>

See [Configure numeric routing](development/numeric-routing.md).

<a id="routing-performance-baselines"></a>

See [Measure routing performance](development/routing-benchmarks.md).

<a id="landmark-routing-experiment"></a>
<a id="gaussian-distance-tables"></a>
<a id="cartesian-gaussian-lookup-prototype"></a>
<a id="other-experiments"></a>
<a id="experiments-and-reports"></a>

See [Run routing experiments](development/routing-experiments.md).

<a id="loop-length-parameter-grid"></a>
<a id="loop-length-baseline-fits"></a>
<a id="loop-length-map-mixtures"></a>
<a id="multi-start-loop-width-sweep"></a>
<a id="anchored-empirical-width-polynomials"></a>
<a id="export-runtime-turnaround-calibration"></a>

See [Run loop-length experiments](development/loop-experiments.md).

<a id="local-suunto-integration"></a>

See [Configure local Suunto export](development/suunto.md).
