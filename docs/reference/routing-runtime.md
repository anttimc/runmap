# Routing runtime

Python selects and loads a bounded region; Rust searches immutable graph buffers
in the same process. This reference describes data reuse, preference attachment,
and the Python comparison backend. Start with the [architecture](../architecture.md)
for the complete system.

## Routing backend boundaries

Circular numeric run loading keeps region selection in the request/loading
boundary: Python selects chunk envelopes before payload reads and Rust selects
segment envelopes before frontier detection. Shared immutable connections remain
independent of region shape; cached prepared selections include shape in their
identity. Numeric runs default to radius 1.1 times endpoint separation, with 1 GiB
retention per process. Reference planning uses square windows; exploration uses
rectangular windows enclosing the start segment and its distance budget. See
[selection contracts](../numeric-routing-format.md#export-and-read).
The request planner uses native frontier positions to guide a 1.5× radius increase
and bounded center shift; near-boundary route geometry supplies direction when
frontier evidence is absent. The native graph owns coordinate lookup, while the
API owns region growth and limit decisions. Frontend result presentation maps the
structured limit reason to a concise cause and mode-appropriate next action.

Python and Rust run in the same server process. Python chooses the search area,
loads prepared files, and builds the response. Rust searches the graph and
calculates the costs of following its paths. PyO3 connects the two languages.
Planning and distance exploration use the same Rust graph service.

The separate landmark experiment uses `routing/landmark_preparation.py` for
offline relaxed-graph preparation, `routing/landmarks.py` for identity-checked
bounded row selection, and `rust/src/landmarks.rs` for conservative ALT bounds.
`experiments/benchmark_landmarks.py` attaches tables to temporary graph selections
and compares nested subsets without changing the API's default geometric search
or production cache/admission contracts. See [experiment boundaries](../routing-scalability.md#landmark-experiment).

### Reusing graph data

Default Cartesian Gaussian guidance is prepared in `routing_heuristic.rs` and
shared by ordinary and signal-state search. `gaussian_table.rs` validates and
decodes the embedded upper-half-plane slice once per process; requests retain
only a reference and their goal frame. Python forwards an explicit policy, and
the SQLite backend defaults to Gaussian guidance with baseline fallback. Table estimates affect queue
ordering; actual costs remain in `routing_cost.rs`. See
[configuration](../development/numeric-routing.md#native-gaussian-guidance) and
[mathematical behavior](routing-mathematics.md#native-approximate-gaussian-guidance).

The numeric data service keeps two kinds of cache. One reuses a graph already
assembled for exactly the same area. The other, in `routing/numeric_store.py`,
keeps independently loadable graph chunks within a byte budget. When a new area
overlaps an earlier one, it can reuse those chunks and load only the missing ones.
Each store belongs to the dataset version opened by the service.

The chunks contain read-only data and validated connection indexes. A graph keeps
references to the chunks it uses, so cache eviction or database shutdown does not
invalidate an active search. The store also caches merged connections for an
ordered chunk set when they fit beside the chunk owners. Area selections share
these immutable connections and keep their own selected paths and frontier flags.
Changed chunk sets still require a merge.

`routing/loading_coordinator.py` coalesces identical loads and preparations.
Unrelated work proceeds independently through bounded read-only artifact readers;
only cache updates and individual source operations take short locks.
`routing/chunk_loading.py` keeps at most two records pending per preparation.
An independent working-memory reservation stays with the returned graph through
search; failed preparation releases it. Shutdown waits for active source work,
while searches retain their native owners independently.
Concurrent searches have separate state. See [development](../development.md) for
cache budgets and configuration.

### Prepared routing inputs

Hills, environment, and traffic-light signals provide observations prepared before
a request. The request's preference weights turn these observations into costs.
The original rasters and source evidence remain available separately for map
layers and inspection.

| Input | Prepared data | When more detail is needed |
| --- | --- | --- |
| Hills | Totals for each travel direction, with terrain-quality information | When a route starts or ends partway along a segment |
| Environment | Values and support flags over intervals along a segment | When integrating partial traversals or reporting lengths with unknown values |
| Signals | Crossing gates and incoming-to-outgoing movement records | When counting passages through crossings, including between route legs |

The numeric data service opens the sources and checks that they match the active
dataset. `routing/prepared_inputs.py` selects the input groups, called channels,
needed by the request. Hills use complete-segment totals and load partial-segment
detail only when enabled. Environment and signals are attached for search only
when their preferences are enabled. Distance exploration loads no optional search
channels.

With environment preferences Off, the server still reports environment
observations. It reads only the returned route's data after choosing the final
search area, using the same Rust calculation as search. With Signals Off, passage
counts remain absent.

A cached graph is identified by its bounds and loaded channels. Changing a weight
within an enabled channel reuses the observations. Partial hill detail belongs to
the prepared request graph; `NumericEndpoint` contains only a location. Reported
source availability describes the configured, validated sources, even when a
request does not load them. Shape and route-reuse costs depend on the request and
remain part of search.

### Storing preference data separately

Optional `routing-inputs-v1.sqlite` and compressed `routing-inputs-v2.sqlite` files
store all three channels by graph chunk. `routing/input_store.py` caches validated
Rust input chunks and partial hill bytes within a byte budget. Overlapping graphs
share environment interval arrays and hill-total arrays. Active graphs keep their
input data alive after cache eviction.

Preference attachment reads segment lengths from the existing graph index rather
than building another area-wide map. New packed exports and conversions include
covering indexes for startup identity scans while keeping full validation.
Packed channel lookups cover the loaded chunks and can be shared across different
bounds over the same chunk set. Each selection still computes its boundary flags;
cost weights and endpoint detail remain request-local.

Rust reads hill totals directly by chunk and segment position. Packed loading
removes the old hill columns from topology buffers before caching them. A
conversion to topology format 3 also removes those columns and the separate hill
interval table from disk. The paired input file then holds all routing hill data.
Partial hill detail is loaded by segment, avoiding a read for the whole area.
Older datasets still load their sources through the same preparation interface.
See the [numeric format reference](../numeric-routing-format.md#packed-routing-inputs)
for file versions, layouts, and matching rules.

<a id="native-traversal"></a>

### Searching and describing the selected path

During search, Rust calculates the total cost needed to compare paths. It leaves
full diagnostic breakdowns until a path has been selected. Search predecessors
store compact references to base arcs or overlay edges; Rust reconstructs the
full edge records only for the chosen path. Shape calculations belong to the
request. Complete-segment shape calculations use the original geometry without
creating clipped copies.

Python checks that configured environment data matches the network and raster
manifest. With packed inputs, Rust decodes environment intervals directly. With
older inputs, Python passes named values and support records for the selected
area. `environment_fields.py` defines the field names and meanings. The language
interface turns preference names into indexed Rust arrays and returns diagnostics
by field name. All required intervals are in memory before search; search does
not query the environment database for each arc.

The Python reference loader can read the same environment data by segment ID.
It uses the shared Python integration function and caches each directed arc's
result for comparisons with Rust.

### Keeping a Python reference

`routing/` holds shared contracts, policies, geometry, preparation code, and native
adapters. `routing_reference/` holds the Python search and cost implementation.
The reference implementation supports correctness comparisons and compatibility
when a numeric artifact is absent. Both packages ship together, but the API loads
the reference backend only when selected. Shared preparation does not depend on
its search algorithms.

This lets the two implementations evolve while using the same prepared data and
HTTP contracts. Module docstrings explain individual modules;
[development](../development.md#native-integration-kernel) covers builds and backend
selection.

