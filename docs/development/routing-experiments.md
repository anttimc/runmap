# Run routing experiments

These opt-in experiments compare landmark bounds, continuous Gaussian tables,
and reference kernels. They do not change production defaults. Configure the
implemented Gaussian guidance using the [numeric routing recipes](numeric-routing.md#native-gaussian-guidance).
Outstanding validation belongs in the [roadmap](../roadmap.md).

[Development overview](../development.md) · [Documentation index](../README.md)

## Landmark routing experiment

The opt-in landmark experiment does not attach tables to normal API routing,
which defaults to Gaussian guidance with geometric fallback.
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
The [scalability proposal](../routing-scalability.md#landmark-experiment) explains
selection, changed frontier visits, and the later cost-component experiments;
the [format reference](../numeric-routing-format.md#experimental-landmark-artifact)
defines the separate artifact.

Add `--environment data/paths/prepared/helsinki-capital-area/environment-join.sqlite`
and `--environment-raster-bundle data/environment/prepared/helsinki-capital-area-v3`
to both `profile_native` captures to include shape round trips with traffic high
and an environment-off control on the same joined graph. Both arguments are
required together; join source identities are validated. The original workloads
keep their graph without environment data. See the
[environment profile results](../archive/history/2026-11-10-native-routing-profile.md#environment-penalty-extension)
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
processes over multiple rounds. See the [incremental hot-loop report](../archive/history/2026-11-10-native-search-hot-loop.md)
for measured workloads, retained changes, and rejected experiments.

For sampling experiments, the optional Cargo `integration-experiment` feature
builds a standalone Rust example that varies quadrature spacing and minimum
sample counts without changing routing defaults or rebuilding the Python
extension. The [dated integration comparison](../archive/history/2026-11-02-integration-comparison.md#reproduction)
contains commands, numerical-error definitions, and visual results.

For the application routing path, start with
[`routing/numeric_planner.py`](../../src/runmap/routing/numeric_planner.py) and
[`routing/numeric_search.py`](../../src/runmap/routing/numeric_search.py), then read
[`rust/src/native_graph.rs`](../../rust/src/native_graph.rs) and the native search/cost
modules. Shared settings live in `routing/settings.py`, API contracts in
`api/runs.py`, and graph preparation in `routing/graph.py`. The Python planner,
cost evaluator, exploration search, and fallback API adapters live in the
[`routing_reference` package](../../src/runmap/routing_reference/__init__.py).
See [backend boundaries](../reference/routing-runtime.md#routing-backend-boundaries) before adding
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


## Gaussian distance tables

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
[mathematical definition](../reference/routing-mathematics.md#continuous-centre-distance-experiment-offline)
and [dated results](../archive/history/2026-11-30-gaussian-tables.md).

```sh
uv run python -m unittest discover -s tests -p 'test_gaussian_eikonal.py'
```

## Cartesian Gaussian lookup prototype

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

The [continuous subsolution derivation](../reference/routing-mathematics.md#cartesian-lookup-prototype-offline)
and [experiment report](../archive/history/2026-11-30-gaussian-cartesian.md) distinguish
the exact-arithmetic argument from floating-point and graph-cost certification
still needed for deployment.


## Other experiments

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
The [first Rust report](../archive/history/33-rust-integration-kernel.md) records the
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
[integer-index report](../archive/history/34-integer-search-index.md) for scope and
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

Publish selected dated evidence in the [archive](../archive/README.md), keeping
reports and supporting images together. Do not overwrite historical evidence
to imply that it validates the current model.
