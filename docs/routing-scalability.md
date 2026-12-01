# Routing scalability and route reshaping

Runmap needs to stay responsive as routes get longer and prepared coverage grows.
The main approach is to reuse prepared data between requests, then reduce the
work needed to search it. Shared graph chunks and optional packed preference
inputs and an opt-in distance-only landmark experiment are implemented. Further
loading improvements, production landmark integration, and route pins remain
proposals. Outstanding tasks live in the [roadmap](roadmap.md).

The design direction was reviewed on 2026-11-12. The [glossary](glossary.md)
explains the network, storage, and search terms used below.

## Interaction target

For runs up to 40 km, aim to show a revised route within one second of a settings
change or release of a dragged route pin. This is the user-agreed target, not
current measured performance. The second includes waiting to submit work, server
processing, network transfer, and browser drawing. Route pins are not implemented;
their detailed interaction design is deferred while scaling is the focus.

Measure edits using cached data, first requests in a new area, and first requests
after server startup separately. Before declaring success, choose the hardware,
number of simultaneous requests, network conditions, and latency percentile to
use. The 100 ms server target supports this goal but does not replace it.

<a id="proposed-architectural-boundaries"></a>

## Architectural direction

Keep preparation and API delivery in Python, with Rust search inside the same
process. Start by improving which data is shared and how long it stays available.
These changes can be tested without creating a separate routing service.

| Part | Responsibility and remaining direction |
| --- | --- |
| Offline preparation | Publish matching versions of connections, preference observations, path geometry, and experimental landmark tables |
| Shared graph store | Keep read-only chunks and connection indexes, coordinate loads, and limit cached bytes |
| Per-request Rust search | Keep temporary endpoint/pin connections, costs, best-known paths, queue, deadline, and cancellation state; read shared graph data |
| API orchestration | Validate requests, limit active work, build selected-route results, and report timings and limits |
| Browser coordinator | Submit the latest settings, replace outdated requests, and measure time until the route is drawn |

A request should first reuse as much prepared data as possible. Shared chunks
already avoid repeated decoding and validation. Matching chunk sets share merged
connection indexes. The next step is
to extend reuse across changed chunk sets and oversized areas. Keep data
from different dataset versions separate. Active searches must keep their chunks
alive, even after cache eviction. Limit temporary working memory as well as caches.

Requests load only the preference channels a search needs. Hills, environment, and
signals already share a [preparation interface](reference/routing-runtime.md#prepared-routing-inputs)
and can use compact files organized by chunk. Changing weights within an enabled
channel reuses the observations. Read route diagnostics and display geometry for the
selected route where possible. Search still needs geometry for snapping and exact
shape-cost calculations; that geometry cannot be deferred until display.

Data loading should eventually follow the search's needs. Start with the existing
retries over larger windows, reusing chunks between attempts. Then test whether
search can expand its area and safely keep earlier work. This requires valid
cost bounds at the boundary. Rust must be able to obtain missing chunks without
calling Python for every edge. Production use of landmark data needs the same
loading and memory limits.

Outdated run requests now use page revisions and cooperative cancellation during
preparation and traversal. Admission bounds executing/waiting runs, and superseded
pending edits stop under their own cancellation token without cancelling other
clients. Shared chunk loads coalesce while unrelated loads proceed. Validate
cancellation latency and reserved-resource release under deployment load, including
rapid edits during source reads, index assembly, and search.

Finally, keep result construction proportional to the selected route. Read its
segments in batches, reuse decoded geometry, and measure response building and
browser drawing. Prepare elevation and exports separately where the route display
does not need them. Any delay used to group rapid edits counts toward the second.

Prove the design on one machine with a documented memory budget before scaling
hosting. Publish prepared datasets separately from the serving process. Keep
routing data local to workers and send requests to workers likely to have the
needed regional data. Multiple workers need a policy for their separate caches
and exploration snapshots. More workers help simultaneous users, but do not
necessarily speed up one request. Before public scaling, increase prepared
coverage while keeping local requests fixed and check that memory stays bounded.

## Evidence and current boundaries

A longer route and a larger prepared dataset create different challenges. A local
run should load local data even if the prepared dataset covers all of Finland.

Today, `api/sqlite_runs.py` selects a circular region for numeric planning and a
square for the reference backend. Numeric retries grow the radius by 1.5× and
shift toward reached frontiers or near-boundary route points. These checks are
heuristic: they do not prove that no better route exists outside the loaded area.
Native target searches default to approximate Cartesian Gaussian guidance, with
geometric/available ALT baseline fallback. Approximate guidance is not a promised
lower bound. When signals are enabled, search also remembers how it arrived at a
node so it can charge the correct crossing movement. See the
[runtime reference](reference/routing-runtime.md) for current loading behavior.

`api/numeric_data.py` caches exact-area graphs and uses the byte-limited shared
chunk cache in `routing/numeric_store.py`. New areas load and prepare only missing
chunks. Rust retains validated connections, sorted node and arc IDs, segment
lengths, and safe scales for the geometric lower bound. Active graphs keep these
read-only buffers alive after eviction or shutdown.

Merged connection indexes can be retained alongside chunk owners for identical
ordered chunk sets. New selections share those connections while computing their
own selected paths and frontier flags; changed chunk sets still require a merge.
Missing chunks use independent bounded SQLite readers and a two-record pipeline.
Identical pending chunks, merges, and preparations coalesce, while unrelated work
continues without a dataset-wide preparation lock. Short cache locks preserve
accounting and LRU order. A cancelled/expired producer does not poison a healthy
waiter, which retries under its own deadline.
With the optional [packed input file](numeric-routing-format.md#packed-routing-inputs),
overlapping graphs share validated input chunks, environment interval arrays,
and hill-total arrays. Rust addresses hill totals directly by chunk and segment.
Packed topology buffers omit the older hill columns. A format-3 conversion also
removes duplicated hills from disk, leaving them in the paired compressed input
file. Environment and signal attachment reuses the graph's segment and length
lookup, avoiding a second area-wide length map. Packed lookups cover the loaded
chunks and can be reused across bounds over the same chunk set and enabled
channels. This does not retain oversized sets beyond the cache budget. Without
packed inputs, enabled channels use the older per-area loading path.

Tests cover overlapping areas, concurrent preparation, eviction, deadlines, and
route equivalence. Graphs too large for the exact-area cache can still reuse
chunks that fit the shared cache. See [cache accounting](development/numeric-routing.md#export-numeric-routing-and-packed-inputs)
for what the budgets include.

Active graphs separately reserve conservative working-memory allowances before
payload loading, holding their leases through search. HTTP run admission bounds
executing and waiting work, cancels superseded page revisions, and observes
disconnects. Python guards and native checks share a cancellation token. These
limits do not cap process RSS or the OS page cache; deployment limits still need
measurement with the intended hardware and workload.

The dated measurements show why both preparation and search matter:

- The [November 12 report](archive/history/2026-11-12-shared-store-measurements.md)
  covers longer-route edits, cache sizes, and two simultaneous requests. Loading
  optional inputs for the whole area was the largest uncached cost. A fully
  cached 39.63 km mixed-preference request still spent about 2.1 s planning.
- The [conditional-input follow-up](archive/history/2026-11-12-conditional-routing-inputs.md)
  checks response equality and measures the change to load zero-weight environment
  observations only for the returned route. The earlier report predates this change.
- The [November 11 distance-only profile](archive/history/2026-11-11-distance-search-profile.md)
  records about 9 ms planning but seconds of preparation for a 19.6 km round trip.
  The [longer-run measurements](100ms-routing-architecture.md#longer-run-validation)
  also show substantial search time when shape costs are enabled.

These workloads expose different costs. Measure a new request before choosing
what to optimize. Full browser interaction acceptance remains outstanding.

The [November 25 baseline](archive/history/2026-11-25-routing-baseline.md)
extends this evidence to three starts, independent fresh workers, paired batches,
and real browser rendering. Regional/full preparations from the same snapshot
produce identical local route/traversal geometry and retain the same routing
bytes despite 2.5× source coverage. Startup identity scanning still grows with
coverage. Compressed inputs reduce mixed-preference latency and peak RSS, but
first hill activation under cache pressure and longer-run search remain costly.
Browser measurements use explicit Generate and software rendering; hardware,
mobile, and deployment acceptance remain separate. The user deferred OS-cache-cold
checks after macOS required local administrator authentication.

New packed exports and conversions add covering indexes for identity scans;
startup continues to validate every checksum/size record. Existing compressed
pairs can be republished with these indexes without rewriting payloads. See
[preparation commands](development/numeric-routing.md#export-numeric-routing-and-packed-inputs).
The [November 25 loading follow-up](archive/history/2026-11-25-routing-loading.md)
records 250 matching responses, fresh-worker startup medians of 810/295 ms, and
about 10% lower repeated preparation time for the longest mixed case. First hill
activation remains variable; complete-request timings include work outside the
loader, and deployment/browser acceptance remains outstanding.

The [November 26 coordination follow-up](archive/history/2026-11-26-routing-coordination.md)
measures same-set index/channel reuse, independent reads, working-memory admission,
and request cancellation. Small moved-endpoint preparation is much faster, while
large areas exceeding retention still incur loading/coordination costs. The
report preserves the control/new samples and separates these cases from general
deployment and visible-update acceptance.

The [November 30 retention experiment](archive/history/2026-11-30-routing-retention.md)
compares center-penalty edits on the rebuilt dataset with uncompressed packed
inputs and Gaussian guidance. Raising retention from 128 MiB to 1 GiB eliminates
repeated payload reads in all three mixed-preference cases; median preparation
falls from 1.12–2.57 seconds to 0.12–0.26 seconds. Search and one area expansion
remain. These measurements use square windows and do not establish circular
loading performance or deployment memory limits. The API now defaults to 1 GiB
retention; the historical measurements retain their original budgets.

## Proposed sequence

The [December 1 circular loading trial](archive/history/2026-12-01-circular-loading.md)
compares disk radii `d` and `1.1d` against square windows
with 1 GiB retention. Radius `1.1d` reduces repeated mixed-preference sweep medians
by about 45–46%, with all completed routes matching larger-window controls. The
strongest penalty still triggers retries in Helsinki and Espoo; radius `d` also
hits the segment limit in two Leppävaara settings. Validate stronger-penalty sizing
and expansion steps on broader workloads. Numeric routing now defaults to the
`1.1d` disk with 1 GiB retention; reference routing retains square windows.

The [directed expansion follow-up](archive/history/2026-12-01-directed-expansion.md)
replaces disk doubling with 1.5× radius growth and a bounded shift toward frontier
pressure. Both previously failing wide loops and nine settings cases complete
with matching control costs. Repeated expanded-graph preparation is 88–176 ms in
four local profiles with retained data; all payload reads during their first
expansion belong to added chunks. Changed chunk sets still require graph assembly.

1. Measure representative longer runs with real preferences. Separate loading,
   search, retries, response serialization, and browser latency. Include moved
   endpoints, cached and uncached data, simultaneous requests, and larger coverage
   at a fixed route size.
2. Extend connection/channel reuse to changed chunk sets and oversized areas.
   Same-set reuse, independent reads, active-graph admission, and superseded-edit
   cancellation are implemented. Validate deployment memory/concurrency limits;
   a larger whole-graph cache alone will not resolve the remaining assembly costs.
3. Evaluate the opt-in distance-only landmark experiment. Compare nested subsets
   against the current heuristic and Python reference, including full latency and
   memory, before choosing deployment defaults or adding cost components.
4. Test expansion guided by cost bounds or loading chunks as needed. Keep true
   source boundaries distinct from unloaded connections, preserve deadlines, and
   report when limits prevent completion.

## Gaussian Cartesian guidance

The default [Rust implementation](gaussian-routing-plan.md) uses an
approximate remaining-cost estimate from a normalized, rotated Cartesian table.
Only the upper half-plane is stored, reflecting nodes with absolute y. The
initial candidate is a compact float32 grid near 0.1-scale spacing at Gaussian
strength 2.05, with bilinear lookup and the default normalized goal radius.

The user accepts approximate optimization; exact minimum-cost equality and
certification of the Gaussian field are not prerequisites for the experiment.
Keep the current geometric/ALT policy as a control and fallback. Existing Rust
search reopens improved states but stops when the goal is popped, so an
overestimating table can return a higher-cost route. Use it only for queue
ordering, while retaining actual edge/movement costs, budgets, eligibility,
deadlines, and cancellation. The backend, Python planner and native target API
default to `gaussian_approximate`. Select `RUNMAP_ROUTING_HEURISTIC=baseline`
for the control. Unsupported shape settings retain baseline guidance.

The plan defines native modules and bindings, packaged immutable data, compact
domain/resolution comparisons, and same-graph/full-loop cost-quality and latency
checks. The [Cartesian measurements](archive/history/2026-11-30-gaussian-cartesian.md)
provide isolated lookup evidence, not deployment acceptance.

## Landmark experiment

The opt-in ALT experiment prepares distances to and from selected nodes,
called landmarks. Triangle inequalities then give a lower bound on the distance
still to travel. The approach is described in Goldberg and Harrelson's
[2004 report](https://www.microsoft.com/en-us/research/wp-content/uploads/2004/07/tr-2004-24.pdf)
and [conference version](https://www.microsoft.com/en-us/research/wp-content/uploads/2005/01/soda05.pdf).
The experiment is implemented separately from production routing, which uses
Gaussian guidance with geometric fallback and no production landmark tables.
The starting scope agreed on 2026-11-26 is distance-only
ALT with float32 tables, followed by experiments with independent hill and
environment cost components. See the [experiment commands](development/routing-experiments.md#landmark-routing-experiment).

Preparation selects at most 32 landmarks using deterministic network-distance
farthest-point sampling on an undirected relaxation of the largest weakly
connected component. Start from its smallest global node ID, choose the farthest
node, then repeatedly maximize distance to the nearest selected landmark.
Break ties by global node ID. Directed tables cover all nodes; components without
useful landmark reachability fall back to geometry. This initial placement does
not allocate landmarks to smaller components or optimize regional query coverage.
Compare nested prefixes of 8, 16, and 32 with the geometric control (count 0);
the same preparation supplies every prefix. Smaller fixtures cap the count at
the main component's node count.

Preparation builds a distance-only graph that includes every connection a
supported request could use. Its arc costs must never exceed the corresponding
request costs. This is the relaxed graph: requests may add restrictions or
nonnegative penalties without invalidating its lower bounds. Check the condition
for every cost term and temporary endpoint connection. The experiment ignores
access and node restrictions, retains arc directions, and uses the minimum
parallel cost. It also relaxes permitted directional length discrepancies to the
minimum physical-segment length. Temporary endpoint bounds extend those base
distances over directed split arcs while retaining the relaxed full arcs.

For node v, target t, and landmark L, take valid finite terms from
`max(0, d(L,t) - d(L,v), d(v,L) - d(t,L))`, then take the maximum across landmarks.
Combine it with the existing safe geometric bound. Only finite terms participate;
never subtract infinities. Both ordinary and signal-movement searches use the
node bound and support reopening improved states. Conservative rounding and
skipped unreachable terms need not preserve heuristic consistency.
A distance-only bound may give little help when preference or shape penalties
dominate the total cost.

Store tables by stable global node ID, with identities for the dataset, topology,
and cost model. Prepare them over the full network, not a request rectangle, and
limit the rows loaded at runtime. The experimental reader verifies file checksums
at startup, maps the tables read-only, and attaches only the loaded graph's rows.
Its separate working-memory allowance accounts for row selection, serialization,
and native copying; it is not a process RSS limit or production admission policy.
The benchmark records attachment time, table and attached bytes, expanded search
states, startup, and full request latency. Bound-evaluation time is currently
included in search time rather than instrumented separately.

Search can visit fewer frontier nodes with ALT, changing the existing heuristic
window retries. The benchmark therefore records full-request cost/route equality
and retry metadata separately from untimed leg comparisons on the identical graph
and request costs. Equal-cost path ties may also change a later leg's reuse cost.
These comparisons do not prove optimality outside the loaded graph.

### Storage precision

The experiment uses float32 table values, with preprocessing calculations and
runtime bound arithmetic in float64. Encoding must preserve conservative bounds despite
rounding: recover an interval containing each original distance and subtract the
upper endpoint of the subtrahend from the lower endpoint of the minuend. Simply
rounding both distances downward is insufficient. Account for preprocessing
arithmetic error as well as storage quantization, and validate admissibility and
search-state reopening where consistency is not established. Actual route-cost
calculations retain their existing precision.

For 16 landmarks and both directions, float32 values require 128 bytes per node
per component, before indexes and compression. Six components would require
768 bytes per node. Limit runtime reads and retained bytes rather than loading
all tables for the full dataset.

Consider block-scaled uint16 distance encoding later if table storage or read
cost warrants it. Specify scales, conservative quantization intervals, overflow,
and unreachable-value handling before comparing its memory and pruning against
float32. Float16 is not the starting format.

### Cost-component follow-up

First benchmark distance-only ALT against explicit baseline geometric guidance. Then
experiment with separate tables for the unweighted hill penalty and each of the
four environment penalties, using the same landmarks. Each table contains
shortest-path costs for that component alone on the relaxed graph, in both
directions. Preserve directional hills, missing-environment penalties, and the
identities of the corresponding feature and cost models.

Construct each component's ALT bound independently, taking its maximum across
landmarks before combining components with the request's nonnegative weights:

`h = max(h_geometric, h_distance + w_hill * h_hill + sum(w_i * h_environment_i))`.

Every feasible remaining path must pay at least each component bound, so their
weighted sum is a lower bound. It is not generally the exact shortest-path cost
under the combined weights: the independently cheapest components may require
different paths. Do not combine independent landmark distances before applying
ALT subtraction; that does not generally produce a valid metric for ALT.
Request-specific shape and reuse penalties can be omitted from the lower bound
because they are nonnegative.

Pure penalty bounds may be weak or zero when a longer path avoids that penalty.
Measure each component's additional pruning, preparation/read cost, table bytes,
and complete request latency before retaining it. Selected blended-profile
tables are a later experiment if independent components are too weak; their
runtime applicability needs a separate lower-bound justification.

Landmark tables alone neither remove bounded-region loading nor prove that an
unloaded detour cannot improve a route. Such a proof needs valid bounds for every
possible exit and continuation, compared with the cost of a known complete route.

Searching from both ends with ALT is a later option. It would need correct stopping
rules and reverse crossing costs. Hierarchical routing is another option if
measurements justify it, but reusable shortcuts are harder when shape, preference,
and reuse costs change per request. Neither option is committed. A target-directed
landmark search also does not directly speed up distance shading to all destinations.

## Dragging a route to a pin

The next route-shaping direction is to drag a point on a displayed route to a new
pin and reroute through it. This is not implemented. Preserve travel order,
including which occurrence was dragged when the route uses a stretch more than
once. Support moving and removing pins, with keyboard and touch equivalents.

First decide how much the route may change:

- Preserve its shape by keeping unaffected sections or penalizing departure from
  the previous route.
- Limit added length, in metres or as a percentage of the original route.
- Limit the increase in cost under the original preferences.

These choices produce different results. A very different route may have the same
length and cost, and a required pin may make a strict budget impossible. Compare
routes using the original settings. A new penalty for leaving the old route is an
extra objective. Decide whether limits are required or advisory, and what to show
when no route can meet them.

For round trips, changing one leg can affect reuse penalties and signal movements
across legs. Preserve those rules and decide whether the original shape field
stays fixed. Finding the best path for each individual search does not prove that
the complete loop is globally best.
