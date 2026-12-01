# Numeric routing artifacts

The numeric routing database stores the pedestrian graph as integer IDs and typed
arrays. Python loads the relevant chunks, and Rust searches them directly. This
avoids reconstructing Python records for every node and arc during a request.
The database is prepared offline alongside the reference network database. The
server caches loaded data within byte budgets for planning and distance exploration.

“Numeric” describes this data representation; “native” means the compiled Rust
implementation. The [glossary](glossary.md) explains these and other terms. The
[architecture](reference/routing-runtime.md#routing-backend-boundaries) describes the request
flow; this page specifies file versions, layouts, and validation rules supporting
the [100 ms routing goal](100ms-routing-architecture.md).

The [schema visualization](reference/numeric-routing-schema.svg) shows
the legacy schema-2 database tables, indexes, and declared foreign keys. See
[generation instructions](reference/schema-visualization.md) to refresh it.

Read [Export and read](#export-and-read) for matching and selection rules,
[Binary layout](#binary-layout) for graph buffers, and
[Packed routing inputs](#packed-routing-inputs) for optional channels and required
topology-v3 pairing. [Landmarks](#experimental-landmark-artifact) are experimental;
the [Gaussian table](#embedded-gaussian-guidance-table) supports default guidance.
For setup commands, use [numeric routing setup](development/numeric-routing.md).

## Export and read

```sh
uv run python -m runmap.cli paths export-numeric \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite
```

The source must be a current prepared SQLite network. Export processes its spatial
chunks individually, including prepared features; it never loads the complete
JSON graph. The destination must be new. The exporter writes temporary files first and publishes the completed result
without overwriting an existing destination. Failed exports clean up temporary
files.

New exports retain a segment only when at least one supported metadata profile
allows at least one traversal direction. Its arcs, geometry, and hill features
are omitted otherwise; nodes with no retained incident segments and empty chunks
are omitted too. Chunk envelopes and global node incidence are recomputed over
this policy union. Excluded links therefore do not create unloaded frontiers,
while retained links outside a working window still do. Source network data,
coverage, snapping, and inspection remain available independently.

The JSON metadata value `numeric_preprocessing_version` is `"policy-union-v1"`
for these exports. Existing version-2 artifacts remain readable; re-export to a
new destination to obtain the reduction. Source numeric identities are preserved,
including identity rows for omitted records. Those rows do not imply graph
membership: native endpoints must belong to the loaded retained graph.
The [capital-area pruning report](archive/history/49-policy-union-pruning.md)
records size changes, routing/exploration equivalence, and latency limits.

New exports use SQLite schema version 2, separating detailed hill intervals from
the main graph payload. Readers accept schema 1 artifacts with embedded intervals
and schema 2 artifacts with separate detail. The binary chunk layout remains
version 2. Rebuild the native extension before using the new exporter/runtime;
older runtimes reject the new SQLite schema. Re-export to a new destination and
restart the API to obtain the smaller working sets.

The optional `runmap.paths.compact_routing` conversion publishes SQLite schema 3
with binary format 3 and a paired compressed input artifact. It preserves topology
identities, geometry, access masks, bounds, and adjacency; it removes all four hill
columns and the `hill_intervals` table. Routing hill data lives solely in the paired
input artifact. See [conversion instructions](development/numeric-routing.md#export-numeric-routing-and-packed-inputs).
Readers accept schema/format pairs (1, 2), (2, 2), and (3, 3).
Default API discovery prefers `numeric-routing-v3.sqlite`, then version 2.

Version 2 adds explicit node eligibility masks. Arc eligibility alone cannot
represent the reference behavior for a search starting at a blocked node.
Version-1 experimental artifacts must be re-exported into a new filename. This
does not change the reference network database schema.

The artifact is read-only SQLite with a bounded page-cache target. Opening reads
metadata only. `iter_numeric_chunks` selects full chunk envelopes through an
R-tree and wraps the BLOB payloads in NumPy array views. It creates a fixed number
of array descriptors per chunk, without per-node, per-edge, or per-interval Python
records. It does not build a dense regional graph. Consumers must filter
`segment_bounds` for exact window membership; candidate chunks may include other
segments. This conservative candidate behavior retains long crossing segments.

Numeric run planning first queries its disk's square envelope
through the same R-tree, then tests chunk envelopes against the disk before
reading payloads. Rust applies the corresponding segment-envelope test before
computing active nodes and unloaded frontiers. Entire intersecting segments are
retained, including those with both endpoints outside the disk; envelopes can
still produce false positives. No artifact rebuild or new chunk footprint is
required. The default disk radius is 1.1 times snapped endpoint separation.
Exploration and reference routing retain their square windows. Graph cache identities
distinguish circular and square selections; merged connections remain reusable
for identical chunk sets. Packed input channels follow the selected chunk set.
Native node-position lookup returns only requested active frontier nodes for
directed disk expansion, without exporting a regional node-coordinate array.
See [trial commands](development/numeric-routing.md#circular-loading-trial).

`iter_numeric_payloads` supplies the same immutable bytes directly to Rust,
avoiding the intermediate NumPy descriptors when a native graph is loaded.

SQLite materializes a bytes payload per loaded chunk. Array views retain that
immutable bytes owner and remain valid after the cursor or connection closes.
This is direct buffer decoding, not memory mapping or a zero-copy path from disk.
The native shared graph store retains immutable chunk owners and validated
chunk-local indexes in a byte-bounded LRU. Bounds queries first select numeric
chunk identities; only misses fetch payloads. Eviction releases the cache's
reference, while native graphs retain owners for their lifetime. Exploration
snapshots retain independent result buffers. Existing artifacts need no re-export.
The topology budget can also retain merged connection indexes and their chunk
owners, charging each chunk once within that store. Selections over an identical
ordered chunk set share immutable merged connections and recompute their own
selection/frontier state. Packed preference lookups can cover the loaded chunks
and be shared across those selections; endpoint detail and costs remain local.
Reselection cannot expand beyond the coverage of partially prepared inputs.
Changed chunk sets still require merging; this is not incremental traversal over
a persistent global graph index. Active graph admission is separate from retained
cache accounting; see [working memory](development/numeric-routing.md#export-numeric-routing-and-packed-inputs).

## Identity and chunk connections

Metadata copies the source dataset/feature identities, model versions, profiles,
coverage, distance scale, and terrain availability. Numeric artifact schema and
chunk format versions are independent of the reference database schema.

Node IDs are source SQLite node row IDs captured during this export. Segment and
arc IDs are their persisted source numbers. These IDs are stable within the
artifact generation; they are not stable identifiers across unrelated exports or
rebuilds. Resolve descriptive IDs lazily through `identities(kind, number,
external_id)`. Reuse is keyed by dataset and feature identity, not a filename.

Each arc and physical segment belongs to one chunk. Endpoint nodes can occur in
multiple chunks with the same numeric node ID and saved global incidence count.
`node_chunks(node_id, chunk_id)` indexes all chunks incident to a node. This is the
boundary-link contract for native traversal: a loaded chunk's local node
index is not a global node index. Searching across that node must include its
other incident chunks, subject to request bounds and limits. Missing loaded links
must remain distinguishable from source coverage boundaries and true dead ends.

## Binary layout

Signal passages are loaded separately from an optional identity-validated
[`signals.sqlite` sidecar](reference/prepared-data.md#traffic-light-sidecar).
The legacy graph binary layout is version 2; topology-only chunks use version 3.
Without packed inputs, Python passes bounded gate and
movement rows into native maps; their estimated retained bytes count toward the
working-set cache budget. No raw OSM evidence enters a request working set.
Signals On uses movement labels and carries arrival context across run legs;
Signals Off keeps the existing node-label search and compact `EdgeRef` predecessors.
The private binding serializes five base cost components followed by two passage
counts per traversal; the Python adapter exposes separate component/count arrays.


`numeric_chunks` stores a payload, byte count, and SHA-256 per chunk. An unsigned
little-endian header, described by `struct.Struct("<8sI4x6Q")`, contains:

- Eight-byte magic `RUNNUM02` and format version `2`.
- Node, segment, arc, profile, projected point, and hill interval counts.

Header size is 64 bytes. Each following column starts at an offset divisible by
64 relative to the payload. Arrays use little-endian int64/float64 or uint8;
there is no pickle, object dtype, compression, or embedded descriptive JSON.
The ordered layout is defined by `array_layouts` in
`src/runmap/paths/numeric_format.py`:

| Columns | Meaning |
| --- | --- |
| `node_ids`, `node_xy`, `node_degree` | Global numeric identities, projected coordinates, global incidence |
| `node_allowed` | Node eligibility in metadata profile order, including access restrictions |
| `segment_ids`, `segment_nodes`, `segment_bounds` | Global segment identities, local node indices, projected envelopes |
| `geometry_offsets`, `geometry_xy` | Segment polylines as offsets into projected point columns |
| `arc_ids`, `arc_nodes`, `arc_segments`, `arc_lengths`, `arc_reverse` | Global arc identities, local endpoint/segment indices, physical lengths, direction |
| `arc_allowed` | Arc eligibility by metadata profile order, including prepared access/boundary rules |
| `outgoing_offsets`, `outgoing_arcs` | Local-node CSR adjacency referencing local arc indices |
| `incoming_offsets`, `incoming_arcs` | Corresponding reverse-search adjacency |
| `hill_offsets`, `hill_chainage`, `hill_features`, `hill_totals` | Legacy embedded intervals and complete-segment directional totals; schema 2 uses zero offsets and empty interval columns |

Binary format 3 uses magic `RUNNUM03`, version 3, and the same 64-byte header.
Its interval count must be zero. Only the first 19 columns, through
`incoming_arcs`, are serialized, with the same shapes/alignment. No hill offsets,
padding for removed columns, or hill totals follow them. Native legacy readers
retain their old layout; a version-3 buffer without attached hills rejects a
positive hill-cost traversal instead of reading missing columns.

Projected coordinates use EPSG:3067. Forward/backward hill features have shape
`(intervals, 2, 7)` and totals have shape `(segments, 2, 7)`. Feature order is
penalty, ascent, descent, valid length, trusted length, fallback length, total
length. Direction index 0 is forward and 1 is backward. Geometry and hill offset
columns have segment count plus one elements. Arc direction flag 0 is forward;
1 is backward. All geometry remains in physical segment order.

Without prepared hills, interval columns are empty and totals are zero; the
metadata hill model is absent. Consumers must use that availability metadata so
an unavailable observation is not interpreted as measured zero.

With prepared hills in SQLite schema 2, interval columns are also empty, but
directional totals remain populated. Complete-segment traversal reads those
totals. Hills-enabled planning loads detail only for snapped endpoint segments;
distance exploration and hills Off load no interval detail. Detail belongs to the
prepared request graph, not `NumericEndpoint`, which contains only location data.
Legacy graph-cache keys remain independent of endpoints and hill preferences.
Legacy embedded intervals remain usable without conversion.

Hills are one channel of [prepared routing inputs](reference/routing-runtime.md#prepared-routing-inputs),
alongside mapped environment fields and directed signals. Older topology files
also contain hill data for compatibility. Packed inputs load hill totals through
the same interface as other channels; topology format 3 removes the duplicated
totals.

### Separate endpoint intervals

Schema 2 stores `hill_intervals(segment_id, payload, sha256, byte_size, raw_size)`.
The key is the original numeric physical-segment ID. Payloads use lossless zlib
compression (export level 1); the checksum and byte size describe the compressed
BLOB. `raw_size` bounds decompression, which must consume one complete stream
and produce exactly that many bytes. Missing records and corrupt data fail the
request rather than silently making partial traversal free.

Decompressed bytes contain little-endian float64 rows of 16 values (128 bytes):
graph chainage start/end, seven forward features, and seven backward features in
the order above. Raw interval values are preserved exactly. Rust checks finite,
nonnegative values, contiguous increasing spans, and coverage of the original
segment before integrating a partial span. Physical sampled length in the seven
features can differ from graph chainage length; complete traversal is identified
using the original arc length, not sampled length. The prepared request graph
owns immutable detail bytes; native search copies only these small partial-segment
arrays into request-local state before releasing the GIL.

### Packed routing inputs

`routing-inputs-v1.sqlite` is an optional read-only companion to an older numeric
database. It is prepared from numeric hills and validated environment/signal
sidecars. Map rendering and route diagnostics for zero-weight preferences still
use their existing source files. The server looks for the input file beside the
numeric database. Converted datasets use `routing-inputs-v2.sqlite`, which takes
precedence when both filenames exist.

If an input file is present but incompatible, startup fails. Without one,
schema 1/2 databases use the older loading path. Schema 3 requires its paired input
file. Rebuild the native extension before enabling packed inputs.

The v1 companion uses SQLite schema 1 and binary input format 1. These versions
are separate from topology formats 2/3. Its metadata lists available channels and
a SHA-256 identity calculated from:

- The numeric schema and metadata.
- Ordered numeric chunk checksums.
- A streaming digest of separate hill interval IDs, checksums, and raw sizes.
- Configured environment/signal source metadata, including models and raster
  identity.

Changing the configured sources requires a matching export. Export keeps source
read transactions open and publishes the completed file without overwriting an
existing destination. Source files must remain unchanged; as with existing
sidecars, validation trusts their identity metadata.

Compressed storage uses SQLite user version 2 and metadata `format_version=2`;
the decompressed binary input protocol remains version 1. Every `chunks.payload`
and `hill_details.payload` contains `<8sQ` (`RUNZIP01`, decompressed byte count)
followed by one zlib stream, compressed at level 1. Stored checksums and byte sizes
cover the envelope and compressed bytes. Readers bound decompression to the
declared size (at most 64 MiB per record), require exact completion, and reject
trailing streams/data before native validation. Cache accounting charges decoded
native arrays or decoded endpoint bytes, not compressed disk size.

Schema 3 metadata additionally binds `routing_hill_identity` to ordered packed hill
chunk and detail checksums/sizes. The paired input identity is recomputed against
the stripped topology; copying unrelated packed inputs cannot satisfy it. The
converter validates source records and publishes the completed directory together.
Source schema 1/2 artifacts and their v1 companions remain readable unchanged.

Optional covering indexes keep checksum metadata scans off payload table pages:
numeric chunks use `(number, sha256)`, packed chunks use
`(channel, number, sha256, byte_size)`, and hill detail uses
`(segment_id, sha256, byte_size)`. Numeric exports also index separate legacy hill
identity records by `(segment_id, sha256, raw_size)`. New exports/conversions create them;
republishing an existing schema-3/schema-2 pair adds them without rewriting
payloads. Index presence does not alter the format version, source identity, or
validation requirements. Startup still hashes all ordered identity records.

`chunks(number, channel, payload, sha256, byte_size)` uses the topology chunk ID
and channel ID (1 hills, 2 environment, 3 signals) as its key. Every available
channel covers every retained physical segment in that chunk, including empty
signal records. `segment_chunks(segment_id, chunk_id)` retains physical ownership.
`hill_details(segment_id, payload, sha256, byte_size)` stores exact partial hill
rows separately, so enabling hills does not load area-wide interval detail.
Every loaded payload is checked against its byte count and SHA-256. Startup scans
hill checksum metadata for schema 2 without decoding the interval payloads.

Packed chunks start with `<8sIIQ`: magic `RUNINP01`, version 1, channel, and segment
count. Sorted, unique segment records start with `<qdQQ`: numeric ID, original
graph length, first row count, second row count. All integers/floats are little
endian, and there is no alignment padding between records.

| Channel | Following data |
| --- | --- |
| Hills | 14 float64 directional totals; optional first-count rows of 16 float64 partial detail; second count zero. The exporter writes totals-only chunks and puts detail in `hill_details`. |
| Environment | First-count rows of eight float64 values: start/end chainage, greenery/water/traffic/wetland, context support, traffic support. Unknown values use NaN; second count zero. |
| Signals | First-count gate rows `<dQQ` (offset, unresolved flag, direction bits), then second-count movement rows `<qqQ` (node, incoming segment, unresolved). Outgoing segment is the record ID. Incoming segments may lie outside the chunk or area. |

Hill detail BLOBs contain the same raw 16-float64 rows as older decompressed
intervals. Before sharing decoded data, Rust checks shapes, flags, IDs, intervals,
and coverage. When attaching inputs to an area graph, it also checks segment
lengths and required coverage. Hills must cover the same complete chunks as
topology. Matching IDs and lengths lets graphs share one contiguous total array
per chunk.
Normal direction pairs use eight float64 values: seven forward features and the
backward penalty, with reverse ascent/descent exchanged and quality lengths shared.
This representation is used only when the shared values match bit for bit; an
asymmetric chunk retains all 14 source values. This native representation does
not change the binary input protocol or round any values.
Search reads hill totals by chunk and segment position. It keeps a mapping of
positions only when record order differs between topology and inputs. Packed
loading converts older topology buffers to format 3 before caching them, releasing
the embedded hills. Only enabled preferences load their channels. Partial hill
bytes load only for requested endpoint segments. Overlapping graphs share
environment arrays. Signal lookups are assembled for selected outgoing segments
and retain arrivals from outside the window. Active graphs keep their inputs
alive after cache eviction or database closure.

See [preparation and cache budgets](development/numeric-routing.md#export-numeric-routing-and-packed-inputs).

Export validates finite values, dimensions, references, incidence, CSR consistency,
bounds, flags, and IDs, then stores a checksum. Decoding always validates header,
version, and exact payload length before constructing views. Optional checksum
verification detects payload changes. Numerical semantic validation is available
through `validate_numeric_chunk`; normal loading avoids repeating all offline
validation scans. Bounds are conservative source R-tree envelopes.

## Benchmarks

The [separate-interval report](archive/history/51-split-hill-intervals.md) records
current paired storage, complete-request, and exploration-preparation comparisons.

Record the reference request including snapping, JSON serialization, and coarse
phase timings in a fresh worker:

```sh
uv run python -m runmap.experiments.benchmark_run_latency \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  --home 24.795 60.216 --turnaround 24.815 60.225 \
  --hills high --avoidance-ratio .18 --repeats 5 \
  --report artifacts/pathfinding-profile/reference-latency.json
```

The report separates metadata startup, the first request, and repeated requests;
contains p50/p95/p99 summaries and response hashes; and labels nested phases.
It does not clear OS caches or simulate HTTP transport. Few samples are useful
for local comparisons, not production tail-latency claims.

Measure numeric chunk retrieval and view creation independently:

```sh
uv run python -m runmap.experiments.benchmark_numeric_chunks \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite \
  --bounds 374971.5666 6675095.1128 381827.5009 6680883.1673 \
  --repeats 10 --trace-allocations \
  --report artifacts/pathfinding-profile/numeric-buffer-latency.json
```

This reports loaded chunks/bytes, exact selected segment count, first/repeated
buffer-access times, and an optional separate allocation measurement. Chunk
references are released between samples. No application chunk cache is involved.
Buffer-loading times must not be presented as complete planning latency.

An initial local measurement on the version-1 Helsinki artifact selected 44,366 segments
from 221 candidate chunks, reading 47,011,360 payload bytes including hills.
The first buffer load took approximately 140 ms; ten repeated loads had a median
of approximately 50 ms. A separate traced allocation load peaked at approximately
46 MiB. The artifact occupied approximately 738 MiB. OS cache state was
uncontrolled, and no application cache was used. These results establish a
storage baseline; native search, incremental loading, and residency caching are
still required to evaluate the complete 100 ms request target.

## Native traversal milestone

Rebuild the extension after changing the Rust sources using the development
instructions (`uv run --no-sync maturin develop --release --locked --uv` with the
Rust toolchain in PATH).

`load_numeric_graph` in `runmap.routing.numeric_search` loads candidate bytes and
builds a Rust node lookup. The native graph owns references to immutable Python
bytes; native search borrows checked column slices and releases the GIL. There
is no payload copy into per-edge Rust or Python graph records. Rust validates
shape/offset/reference consistency and shares cross-chunk nodes by numeric ID.
Native lookup and search state are numeric Rust allocations, not Python records.

`numeric_distances` supports forward/reverse traversal, distance budgets, partial
segment starts, profile masks, and unloaded-frontier output. `numeric_shortest_path`
adds A*, partial start/destination overlays, complete/partial hill integration,
shape-field integration, and physical-span reuse costs. `numeric_plan_run`
constructs a single outward route for one-way mode or both two-leg side assignments
for round-trip mode under one deadline. Result arrays
are immutable byte-backed NumPy views. Overlay nodes use negative request-local
IDs; reuse a segment endpoint rather than passing an overlay node ID to another
request.

The native graph is immutable and can serve concurrent searches. Each search owns
its distances, predecessors, endpoint overlay, and field cache. There are no
Python callbacks in the visited-edge loop. Equal-cost ties are deterministic by
numeric node identity and can select different routes than the reference's string
identity ties. The experimental planner does not use the reference's special
zero-width reverse-path shortcut. Native-versus-reference validation therefore
compares legality, costs, spans, and observations rather than requiring every
equal-cost arc sequence to match.

Run planning and distance-exploration HTTP endpoints use this layer when a matching artifact is
available. It preserves validation, working-area limits, expansion, and response
rendering, and caches immutable graphs in a byte-accounted LRU per artifact
lifetime. API endpoint overlays pass snapped projected coordinates as well as
chainage so shape integration uses the reference endpoint geometry. The graph
loads selected topology and geometry. Legacy loading retains hill totals; packed
loading keeps hills in separate shared input arrays. Different bounds share resident validated native chunks;
area-wide selection and merged indexes remain separate. Exploration snapshots retain only sparse
reached-node IDs/distances; numeric endpoint metadata for inspected segments is
queried on demand from the source database. Their byte/TTL budget excludes graph
owners because snapshot result bytes remain valid independently of graph-cache
eviction or shutdown. Profiles, partial starts, whole-interval inclusion, and
frontier expansion retain reference semantics. See [API setup](development/numeric-routing.md#export-numeric-routing-and-packed-inputs)
and [complete request timings](100ms-routing-architecture.md).

```sh
uv run python -m runmap.experiments.benchmark_native_routing \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  data/paths/prepared/helsinki-capital-area/numeric-routing-v2.sqlite \
  --hills high --repeats 10 --compare-reference \
  --report artifacts/pathfinding-profile/native-routing-high.json
```

For the representative Leppävaara case on 44,366 selected segments, ten local
native run samples had medians of approximately 5 ms with hills off and 9 ms
with hills high. Both include two side assignments, their outbound/return
searches, shape costs, and reuse costs. The 1 km distance exploration reached
2,251 nodes in approximately 0.24 ms median. Run costs differed from the reference
by less than `1e-9` metres in these two observations.

Payload loading varied from approximately 67 to 165 ms with uncontrolled OS cache
state; native validation/indexing took approximately 10–12 ms, and snapping took
approximately 32–38 ms. The first fixed working set, including snapping,
preparation, and initial native run, took approximately 122–224 ms. These are
primitive measurements, exclude HTTP rendering/serialization and automatic
window expansion, and do not establish a complete 100 ms request guarantee.

## Experimental landmark artifact

The opt-in distance-only ALT experiment publishes a separate directory; it does
not change the numeric database format or enable landmarks in normal API routing.
See [selection and runtime boundaries](routing-scalability.md#landmark-experiment)
and [preparation/comparison commands](development/routing-experiments.md#landmark-routing-experiment).

The `directed-relaxed-distance-f32-v1` artifact contains:

| File | Contract |
| --- | --- |
| `manifest.json` | Model/selection identifiers, source identity, node/landmark counts, ordered landmark global IDs, per-landmark directional preprocessing error allowances, preparation duration, and file byte sizes/SHA-256 checksums |
| `node-ids.npy` | Sorted unique nonnegative global node IDs, little-endian int64, shape `(nodes,)` |
| `distances.npy` | Little-endian float32, C order, shape `(nodes, landmarks, 2)`; direction 0 is landmark-to-node and direction 1 is node-to-landmark |

NumPy files contain no pickled objects. Positive infinity means unreachable;
negative, NaN, and finite values above half the float32 maximum are rejected.
Landmark count is 1–32. Preparation uses float64 Dijkstra distances over the full
relaxed network, rounds tables to float32, and publishes the directory atomically.
The source SHA-256 covers sorted numeric metadata and ordered chunk
`(number, sha256, byte_size)` records. Preparation verifies each source payload;
runtime checks source identity and both complete file checksums before mapping.

The reader selects a nested landmark prefix and copies rows in the native graph's
global-node order. Subset comparisons share the same maximum-size artifact, so
file size and startup checksum work stay fixed while attached bytes and evaluated
bounds vary. A separate attachment budget accounts conservatively for
selection, serialization, native copying, and index temporaries. Runtime maps the
full files read-only; OS page residency is outside that budget. There is no
production cache or admission integration for these experimental tables.

Bounds use float64 arithmetic with intervals expanded to adjacent float32 values,
directional preprocessing error allowances, and arithmetic margins. The
preprocessing allowance enlarges the standard accumulated-addition error bound
using node count and the largest finite landmark distance. Preparation rejects
graphs outside its supported numeric range. Interval subtraction uses the
minuend's lower and subtrahend's upper endpoint. Split endpoint connections extend
intervals conservatively, unreachable terms are skipped, and search supports
reopening improved states. Route costs retain their existing precision.

## Embedded Gaussian guidance table

`rust/data/gaussian-default.bin` is independent of graph and routing-input database
versions. The native package embeds it and decodes it lazily once into immutable
float32 storage shared by all requests. It is an approximate queue estimate,
not a certified lower bound. The adjacent JSON records generator inputs, source
hashes, NumPy version, byte count and SHA-256; hashing is offline.

All numbers are little-endian. Version 1 supports exactly one slice:

| Offset | Type | Meaning |
| --- | --- | --- |
| 0 | 8 bytes | Magic `RMGCT001` |
| 8 | u32 | Format version 1 |
| 12 | u32 | Normalization 1: density `1 + strength * exp(-r²/2)` |
| 16 | u32 | Slice count 1 |
| 20 | u32 | Directory offset 24 |
| 24, 28 | u32 each | Columns, rows |
| 32 | u64 | Payload offset 72 |
| 40, 48 | f64 each | Grid spacing, minimum x |
| 56, 64 | f64 each | Goal radius, Gaussian strength |
| 72 | f32 array | Row-major values, x increasing fastest, y starting at zero |

Current dimensions are 163×82, spacing 0.09803921568627451, x minimum
−7.9411764705882355, reflected y extent 7.9411764705882355, goal radius 10/3,
and strength 2.05. Encoded size is 53,536 bytes; decoded values use 53,464 bytes.
Both representations may remain resident (107,000 bytes plus small metadata and
allocator overhead), globally per process, outside graph-cache and per-request
working-set budgets. No table copy is attached to each graph or movement label.

The decoder rejects wrong identity/version/layout, overflow/truncation/trailing
bytes, unsupported strength/radius, nonfinite or negative values, invalid extents,
asymmetric grid shape, misaligned source, and nonzero source value. Invalid
embedded data returns an activation/search error; unsupported request parameters
use baseline guidance. The experimental `GCTEXP01` file is a different contract.
