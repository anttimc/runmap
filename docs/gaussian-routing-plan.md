# Rust Gaussian search guidance: implementation plan

Status: Rust implementation enabled by default after local review, 2026-11-30.
Broader quality/performance validation remains outstanding.
The user accepts approximate route optimization and prioritizes
latency, memory, and useful loop shape over an exact minimum-cost guarantee.

This changes the earlier deployment assumption: certification of a Gaussian
lower bound is no longer a prerequisite for an opt-in application experiment.
Use the table as an **estimate of remaining cost**, not a promised lower bound.
The [Cartesian experiment](archive/history/2026-11-30-gaussian-cartesian.md)
remains evidence for representation and isolated timings, not full-search gains.

## Search behavior and approximation

The current ordinary and signal-movement Rust searches prioritize `g + h`,
discard stale queue entries, reopen improved labels, and stop when the goal is
popped. Costs and cost-budget checks use actual edge/movement costs.

| Heuristic property | Result on the same finite loaded graph |
| --- | --- |
| Always below true remaining cost; zero at goal | Minimum-cost result with the existing reopening behavior, even if inconsistent |
| Coarse but conservative | Same optimality property; may expand more states |
| Sometimes above true remaining cost | Valid feasible path can be returned at greater cost; no general quality guarantee |
| Discontinuous across cells or fallback boundaries | Can increase reopening and queue work; does not make an otherwise legal path illegal |

For example, let `s→a→t` cost 1+1 and direct `s→t` cost 3. An estimate of 10 at
`a` makes the current search pop the direct goal first and return cost 3 instead
of 2. Reopening does not help because the search has already stopped.

With finite nonnegative estimates, nonnegative edge costs, no deadline, and no
heuristic-based pruning, overestimation alone does not remove reachable paths
from this finite search. It can change speed and route choice substantially.
Deadlines and bounded-area expansion remain separate sources of incompleteness.

Small measured interpolation error is not automatically a bound on returned
route quality: the solver approximation, parameter selection, and graph versus
continuous cost model also matter. Conversely, large underestimation is not a
correctness problem for minimum-cost A*, but can make it slow.

The conventional alternative is weighted A* using an admissible baseline:
`priority = g + w * h_base`. With reopening and the usual finite-search
assumptions, it provides a factor-w cost guarantee for an individual fixed-graph
search. See [Thayer and Ruml](https://www.cs.unh.edu/~ruml/papers/optimistic-icaps-08.pdf).
Applying a weight to an arbitrary approximate Gaussian estimate does not inherit
that guarantee.

## Initial policy

The implemented policies are `baseline` and `gaussian_approximate`. The backend,
Python planner and native target API default to `gaussian_approximate`; use
`RUNMAP_ROUTING_HEURISTIC=baseline` for the control. Unsupported requests fall
back to baseline. No technical controls were added to the map UI. See the maintained
[behavior](reference/routing-mathematics.md#native-approximate-gaussian-guidance),
[binary contract](numeric-routing-format.md#embedded-gaussian-guidance-table),
and [commands](development/numeric-routing.md#native-gaussian-guidance).

The approximate policy uses the raw numerical Cartesian field, without the
prototype's global multiplier, source offset, boundary-distance cap, or rigorous
goal-transport subtraction. Those corrections were designed to protect a lower
bound and discarded substantial guidance. Keep the corrected prototype as an
experimental comparator; do not delete its measured historical reports.

For eligible requests:

```text
h_base = max(existing scaled geometric bound, available ALT bounds)
h_table = Gaussian scale × bilinear sample from selected normalized slice
h = max(h_base, h_table)
priority = actual cost so far + h
```

Return zero at the actual destination before lookup. Estimates must be finite
and nonnegative. Keep actual routing costs and all access, turn, signal, reuse,
hill, surface, and environment rules unchanged.

Use approximate estimates only for queue ordering. Never use them to prove
infeasibility, prune against a cost budget, decide that an unloaded region cannot
help, or certify a solution-quality bound. Preserve current deadline and
cancellation handling. All-destination distance queries retain their existing
search; there is no fixed goal to guide them toward.

### Optional bounded-quality alternative

Do not implement a second queue or an anytime algorithm initially. If later
needed, an inexpensive alternative is

```text
h = max(h_base, min(h_table, w × h_base))
```

Since this is at most `w × h_base`, it inherits a factor-w bound on an individual
fixed-graph search when the baseline is admissible and reopening is retained.
That is a mathematical consequence of the heuristic cap, not a claim that the
table is accurate. It limits available Gaussian guidance, so benchmark plain
weighted baseline search alongside it. It is an optional follow-up, not a gate
for the approximate prototype.

## Table representation and initial choices

Store **only the upper half-plane**, including the x-axis:

```text
x: negative and positive displacement along the centre-to-goal direction
y: absolute perpendicular displacement, starting at zero
```

The request frame translates by Gaussian centre, rotates to put the actual goal
on +x, and divides by Gaussian scale. Precompute scaled basis vectors, bounds,
and reciprocal grid spacing once. Node evaluation uses dot products, an absolute
value, integer indexing, and table reads. No node-radius square root, angle,
root finding, integration, or Python callback is needed for this conversion.
The geometric control still computes its own distance.

Initial candidates:

| Choice | Starting point | Comparison |
| --- | --- | --- |
| Relative Gaussian strength | 2.05 | Retain application-derived strengths unchanged |
| Goal radius | Exact default slice at 10/3 | Add slices based on measured nondefault use |
| Grid spacing | Approximately 0.1 scales | Compare 0.05 and 0.2 |
| Stored domain | Approximately x in [-8,8], y in [0,8] | Compare extents 6, 8, and 12 |
| Storage/arithmetic | float32 / float64 | Quantized integer storage deferred |
| Interpolation | Bilinear, four reads | Nearest neighbor only if measurements justify it |
| Outside domain | Existing baseline | Try boundary blending only if queue work regresses |

The earlier approximately 328 KiB middle-resolution default slice stored a
half-field extending to ±20. Cropping near ±8 would reduce it to roughly
54 KiB, depending on alignment. The finest cropped candidate would be roughly
210 KiB. These are layout estimates, not measured full-search footprints.
Without the boundary-distance correction, the runtime grid need not retain
that large outer domain. Offline solving must still use enough padding to
compute the retained region well.

Bilinear lookup already measured in a few nanoseconds in warmed batches, so
coarser spacing and smaller domains are higher-priority comparisons than saving
three reads at the expense of much rougher nearest-neighbor guidance. The
optimum is the smallest/faster candidate that performs well in actual searches,
not the most accurate interpolation.

## Eligibility and goal-radius coverage

Initially attach the default slice only when the normalized goal radius matches
10/3 within relative tolerance 1e-6 and the application centre coefficient is
at least 2.05 under the experiment's unit-baseline normalization. Nondefault
radius ratios and weaker/disabled centre penalties fall back to the baseline.
This is a clear first rollout scope rather than an inaccurate match to unrelated
settings. The estimate is still approximate; eligibility does not certify it.

Compute the centre and Gaussian scale from shape settings, but derive the goal
direction and radius from the **actual overlay destination coordinates**.
Do not assume the outward goal is always the field's turnaround endpoint.
The two normal loop legs share table data; reverse the goal direction for the
return frame. Keep their actual reuse and signal-arrival settings distinct.

After the initial default experiment, prepare a denser goal-radius bank and
compare nearest-slice selection with two-slice interpolation. No conservative
transport subtraction is required in approximate mode, but mismatched radius
can still harm search quality. Nearest selection costs one slice lookup;
two-slice interpolation costs eight reads per node. Avoid constructing a blended
scratch table per request until attachment measurements justify it.

The API supports normalized radii from 0.5 to 25. Do not silently claim full
coverage from the three experimental slices. Include slice distance and fallback
reason in internal benchmark diagnostics. Stronger actual centre penalties can
use the fixed weaker slice initially; assess whether it guides them adequately.

## Rust components and data ownership

Use data-only structs and module-level functions:

- `rust/src/gaussian_table.rs`: immutable bank/slice descriptors, versioned decode
  and validation, slice selection, and bilinear sampling. Store rows in increasing
  y then increasing x. Metadata specifies strength, goal radius, spacing, minimum
  x, dimensions, offsets, and normalization identity.
- `rust/src/routing_heuristic.rs`: policy enum, request-owned `PreparedHeuristic`
  containing the current scale/ALT context and optional Gaussian frame. Provide
  focused preparation and evaluation functions. Derive the goal from the overlay.
- `rust/src/chunk_search.rs`: replace duplicated heuristic setup in ordinary and
  signal searches with the shared prepared context; call the same evaluator
  from both relaxation paths. Preserve reopening and stale-entry checks.
- `rust/src/native_graph.rs` and `src/runmap/_routing_native.pyi`: add an explicit
  policy keyword to target-directed search, defaulting to Gaussian guidance. Parse policy
  before search and reject unknown values.
- `src/runmap/routing/numeric_search.py` and the application request-preparation
  path: pass the internal option explicitly. Do not put table operations in
  Python's per-node path or overwrite saved runner preferences.

Do not attach geometry-independent table data to every loaded graph or duplicate
it per signal state. A prepared frame is specific to a search goal; the bank is
shared across graphs, requests, and both loop legs. Start without a per-node
heuristic cache; add one only if repeated evaluations justify its memory cost.

### Packaging and loading

For the first small bank, include a versioned generated binary in the native
package using `include_bytes!`, then decode once into shared immutable float32
storage. A `OnceLock`/`Arc` lifecycle is appropriate for this process-wide data;
it does not require a behavioral table class. Account for both embedded encoded
bytes and decoded storage if both remain resident.

The implementation phase must specify the binary contract before adding data:
distinct application magic/version, little-endian dimensions/scalars/float32
payload, slice directory, byte offsets, normalization and strength identity,
and reproducible generator/hash metadata. Do not reinterpret the experimental
`GCTEXP01` multiplier/offset fields as a production policy.

Validate shape, lengths, finite/nonnegative values, ranges, offsets, and model
identity once. Malformed embedded data must fail feature activation explicitly;
unsupported request parameters use the documented baseline fallback. No file
reads, hashing, allocation, or table construction during node evaluation.
Consider an external mapped bank only if broader coverage warrants its delivery
and lifecycle complexity.

## Implementation sequence and reviewable deliverables

Initial delivery includes the compact 163×82 raw slice, shared validated native
loading, both A* paths, explicit native/Python/backend policy settings, fallbacks,
and tests for reflection, boundaries, malformed data, split endpoints, return
legs, signals, deadlines, and deliberate suboptimal termination. The comparison
harness measures baseline/approximate fixed legs and independent complete loops
with randomized order. The [initial report](archive/history/2026-11-30-gaussian-rust.md)
records local and Helsinki observations. The numbered sequence below retains the
broader review design; oracle/weighted/corrected controls, reopening-specific
fixtures, candidate resolution/domain comparisons, held-out acceptance, and
deployment load validation are still follow-up work.

1. **Compact artifact and sampler.** Extend offline preparation to crop/export
   the raw upper half-plane. Record generator parameters and hashes. Deliver
   the versioned default artifact, Rust decoder, bilinear sampler, and symmetry,
   boundary, exact-goal, and malformed-artifact tests.
2. **Shared heuristic context.** Add the explicit policy and prepare its frame
   once from shape settings plus overlay destination. Wire both search engines
   and Python bindings. Gaussian guidance is now the default after local review; retain baseline overrides.
3. **Search behavior tests.** Include a small graph where an overestimate returns
   a valid higher-cost path, a case requiring reopening, signal-movement states,
   split endpoints, return-frame reflection, fallback parameters, actual-cost
   budgets, cancellation, and all-destination queries. Exact tests retain their
   baseline expectations; approximate tests validate their distinct contract.
4. **Same-graph quality/performance harness.** Compare baseline, raw compact
   candidates, the existing corrected prototype, and weighted-baseline controls
   at weights 1.05 and 1.1. Use zero-heuristic search as an untimed cost oracle for
   manageable fixed-graph cases. Hold costs, reuse spans, initial signal arrival,
   and loaded graph identical for individual-leg comparisons.
5. **Full loop and request evaluation.** Measure both complete-loop cost and
   geometry after each policy constructs its own outbound and return legs.
   Outbound changes alter return reuse/arrival costs, so per-leg guarantees do
   not imply a bound on the sequential loop. Include changed frontier visits,
   retry count, attachment, serialization, memory pressure, and tail latency.
6. **Choose and roll out.** Select resolution/domain from measured cost-quality,
   expansion, reopening, queue size, and total latency tradeoffs. Default activation is complete; keep a baseline override for regression analysis.
   Update the maintained behavior, setup, API, mathematical, and architecture
   references when implementation changes those contracts.

Use `uv` for preparation and Python tests, and Cargo for native tests. Extend the
existing experiment modules rather than introducing an independent solver.

## Acceptance policy

Legality, correct cost reporting, finite estimates, functioning deadlines, and
memory accounting are hard requirements. Minimum-cost equality is not a
requirement of `gaussian_approximate`.

Report actual weighted cost increase and physical length change separately,
including p50/p95/max, alongside representative route-shape comparisons. Compare
timeout/failure rates and expansions/reopens as well as median/p95 latency.
Cover multiple starts, directions, route scales, widths, connectivity patterns,
signals, and hill/environment preferences. Separate cold startup and warm runs,
and use fixed and randomized candidate orders to detect benchmark bias.

Initial review targets, not theoretical promises: at most 1% p95 weighted-cost
increase and 5% worst-case increase on held-out fixed-graph cases, alongside a
material end-to-end latency improvement. Inspect outliers and complete-loop
changes separately. Revise these empirical targets deliberately if runner
acceptance favors a different speed/shape tradeoff; do not infer a universal
5% guarantee from passing a finite test set.

If a formal quality bound later becomes a product requirement, use the capped
or weighted-baseline policy, or a proven bounded-suboptimal search algorithm.
Do not restore a numerical lower-bound certification project merely to permit
the already-authorized approximate experiment.
