# Documentation

Start with the [guide](guide.md) for what exists, [goals](goals.md) for why it
exists, and [roadmap](roadmap.md) for outstanding work. Use the
[glossary](glossary.md) for the meaning of code and data terms in Runmap.

For a first read, follow **README → guide → architecture**. For a fresh checkout,
start with [development](development.md), then its preparation recipes. Technical
references define exact contracts; experiment recipes and archived measurements
do not establish current performance or acceptance.

The December 1, 2026 overview review checked these pages against API startup,
routing defaults, frontend controls, and build configuration. It did not repeat
the archived measurements or validate every mathematical derivation.

| Page | Authoritative content |
| --- | --- |
| [Project README](../README.md) | Introduction and quick start |
| [Goals](goals.md) | Intended outcomes, scope, and non-goals |
| [Guide](guide.md) | Existing features, usage, and limitations |
| [Roadmap](roadmap.md) | Outstanding work, priorities, and acceptance criteria |
| [Traffic-light avoidance](traffic-light-avoidance.md) | Crossing evidence attribution, stage approximation limits, and dated source inventory |
| [Environment preferences design](environment-preferences.md) | Existing field meanings, tiled map delivery, segment costs, accepted preference controls, and OSM-only road-noise learning from municipal reference maps |
| [Glossary](glossary.md) | Runmap meanings of network, search, preference, storage, and runtime terms |
| [Architecture](architecture.md) | High-level components, dependencies, data flow, and ownership boundaries |
| [Development](development.md) | Setup, preparation, commands, and configuration |
| [Preparation recipes](development/data-preparation.md) | Elevation, path import, network SQLite export, and traffic-light preparation |
| [Environment setup](development/environment.md) | Pilot and regional acquisition, raster preparation, and shared OSM snapshot commands |
| [Numeric routing setup](development/numeric-routing.md) | Numeric export, packed inputs, cache/admission budgets, circular loading, and Gaussian configuration |
| [Local Suunto setup](development/suunto.md) | Optional importer configuration and local operation storage |
| [Prepared data](reference/prepared-data.md) | OSM snapshots, artifact identity, publication, network schema, and spatial-selection contracts |
| [API reference](reference/api.md) | Endpoint roles, result contracts, search limits, and request/cache lifetimes |
| [Routing runtime](reference/routing-runtime.md) | Graph reuse, loading coordination, preference attachment, and native/reference boundaries |
| [Environment inspector](reference/environment-inspection.md) | Developer pilot inspection and raster interpretation |
| [Numeric routing format](numeric-routing-format.md) | Routing file versions, matching rules, binary layout, and memory ownership |
| [Routing scalability](routing-scalability.md) | How requests reuse data, proposed search improvements, and open route-reshaping decisions |
| [Gaussian routing plan](gaussian-routing-plan.md) | Approximate Cartesian implementation scope and outstanding route-quality/deployment validation |
| [100 ms routing architecture](100ms-routing-architecture.md) | Routing latency target, dated observations, and outstanding performance acceptance |
| [Distance shells](distance-shells.md) | Delivered distance visualization, approximation semantics, methods, and limits |
| [Terrain mathematics](reference/terrain-mathematics.md) | Terrain calculations |
| [Routing mathematics](reference/routing-mathematics.md) | Planner calculations |
| [Loop-length mixtures](reference/loop-length-mixture.md) | MAP polynomial mixture mathematics and implementation; proposed GP uncertainty and adaptive sampling |
| [Routing benchmarks](development/routing-benchmarks.md) | Backend and browser performance reproduction commands |
| [Routing experiments](development/routing-experiments.md) | Landmark, Gaussian-table, and reference-kernel experiment commands |
| [Loop-length experiments](development/loop-experiments.md) | Grid sampling, model fitting, multi-start sweeps, and calibration export commands |
| [Archive](archive/README.md) | Dated plans, experiments, and supporting artifacts |

## Writing clearly

Start with what the reader needs to understand or do. Explain the flow in order:
where data comes from, what happens to it, and what the user receives. Give each
sentence one main idea. Prefer concrete verbs such as “load”, “keep”, and “search”
to abstract phrases about boundaries or ownership.

Use ordinary words where they preserve the meaning. When a code term matters,
keep its exact name, explain it on first use, and link to the [glossary](glossary.md).
Use “arc” for a stored directed connection and “edge” for a search connection;
avoid treating them as interchangeable. Explain “numeric” as the data format and
“native” as the Rust implementation. Keep exact schemas and formulas in their
technical references rather than repeating them in an overview.

Separate current behavior, proposed changes, and dated measurements. State which
cache and measurement boundaries a performance claim uses. Preserve dated archive
reports as historical evidence rather than rewriting their language.

## Maintenance rule

When a feature ships, update its maintained topic page and remove its completed
work from the roadmap in the same change. Archive the implementation plan if it
provides useful history. Completed plans must not remain the primary reference
for current behavior.

- Give each behavior, default, and unresolved task one authoritative home;
  link to it instead of repeating its description across documents.
- Begin long references with a short summary and reading map. Split by reader
  task when setup, experiments, and internals obscure the main flow. Keep dense
  formulas and binary contracts together when a split would make them harder to use.
- Describe module purpose in module docstrings or documentation comments. Keep
  internal code explanations close to the implementation. Architecture covers
  component relationships; contracts and formats belong in technical references.
- Document existing behavior in the guide and technical references. Keep
  planned behavior in the roadmap, distinguishing next steps from optional ideas.
- Track outstanding validation explicitly. Implemented behavior may still need
  local review, runner acceptance, or performance checks.
- Keep goals focused on intended outcomes. Update them when direction or scope
  changes, rather than for routine implementation progress.
- Preserve experiment dates, dataset/model identities, and reproduction details.
  Historical measurements do not establish current correctness or performance.
- Check descriptions against code and configuration. Update links when moving
  documents, and keep dated results with their supporting artifacts.

The numbered documents were consolidated on 2026-10-20. Their original status
text is retained as history under the archive; unfinished historical tasks are
scheduled only when included in the current roadmap.
