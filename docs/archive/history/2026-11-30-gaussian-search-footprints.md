# Gaussian search footprints — 2026-11-30

The native diagnostic trace confirms that avoiding a loaded-area retry is the
largest observed benefit for the large Helsinki shaped loop. Baseline reaches
24 frontier nodes in the initial window; Gaussian guidance reaches none and
finishes there. Both policies return the same leg costs in all three cases.
Hills and mixed preferences still cause a retry under both policies.

| Case | Baseline → Gaussian area expansions | Unique examined segments, all attempts | Expanded states, all attempts |
| --- | --- | ---: | ---: |
| Helsinki shaped | 1 → 0 | 185,814 → 139,879 | 572,559 → 200,165 |
| Helsinki hills | 1 → 1 | 245,125 → 231,477 | 764,165 → 680,074 |
| Helsinki mixed | 1 → 1 | 250,681 → 233,816 | 1,942,614 → 1,763,919 |

For the shaped case, cumulative state expansions fall by 65%. The initial
selection contains 278,860 segments. Baseline then repeats planning with an
expanded selection containing 500,699 segments. Its two attempts expand
286,096 and 286,463 states respectively; Gaussian expands 200,165 states once.
The previous [timing report](2026-11-30-gaussian-rust.md) used API leg counts,
which describe only the final attempt and omit discarded attempts. This explains
why its 30% final-attempt state reduction understated the complete-request gain.
The new capture is instrumented; its timings are not performance measurements.

## Read the plots

Orange is baseline, blue is Gaussian guidance, and green is the final loop route
(two candidates and both legs). Difference panels show common segments in grey
and segments examined only by one policy in its color. H is home; T is turnaround.
Rectangles are loaded query windows, not strict geometry clips: selected segments
may extend beyond them. Full figures show initial areas above and the union of
all attempts below, with matched scales within each row.

“Examined” means a traversable edge was considered for relaxation from an
expanded state, including candidates skipped before cost evaluation. Physical
segments are deduplicated across directions, legs, candidates, and retries. A
whole segment is drawn even if the actual edge uses a partial endpoint span.
Expanded-state counts retain repeated work, including reopened/movement labels.
These are independent complete loop requests; changed outbound choices can in
general change return-leg costs, even though costs matched in these samples.

### Helsinki shaped

Gaussian guidance removes the central and outer bands of unnecessary search.
Baseline touches the northern boundary and retries; the second attempt examines
almost the same footprint again, adding only 532 new physical segments.

![Initial Helsinki shaped comparison](../../../artifacts/gaussian-search-footprints/helsinki_shaped-initial.png)

[All attempts PNG](../../../artifacts/gaussian-search-footprints/helsinki_shaped.png) ·
[PDF](../../../artifacts/gaussian-search-footprints/helsinki_shaped.pdf)

### Helsinki hills

Both policies reach 203 frontier nodes in the first attempt and expand the query
window. Gaussian guidance still reduces examined segments and cumulative work.

![Initial Helsinki hills comparison](../../../artifacts/gaussian-search-footprints/helsinki_hills-initial.png)

[All attempts PNG](../../../artifacts/gaussian-search-footprints/helsinki_hills.png) ·
[PDF](../../../artifacts/gaussian-search-footprints/helsinki_hills.pdf)

### Helsinki mixed preferences

The first-attempt frontier count drops from 215 to 185, but both policies still
need the expanded window. The Gaussian term captures a smaller fraction of the
remaining cost when hill, environment and signal preferences contribute.

![Initial Helsinki mixed comparison](../../../artifacts/gaussian-search-footprints/helsinki_mixed-initial.png)

[All attempts PNG](../../../artifacts/gaussian-search-footprints/helsinki_mixed.png) ·
[PDF](../../../artifacts/gaussian-search-footprints/helsinki_mixed.pdf)

## Reproduction and limits

See [capture commands](../../development.md#visualize-searched-segments). Cases
are `helsinki_shaped`, `helsinki_hills`, and `helsinki_mixed` from the existing
large-loop benchmark scenario set. The same prepared Helsinki capital-area
network, packed inputs, signals, environment join and raster bundle were used as
in the earlier benchmark. The ignored raw `traces.json` includes native/runtime
identity, exact scenarios, per-leg segment IDs, graph windows, frontier IDs,
state counts, costs and complete API responses. Figures remain local generated
artifacts; rerun the command when reviewing this document in another checkout.
A compact [summary JSON](2026-11-30-gaussian-search-footprints.json) preserves the
measurements and hashes of the generated artifacts.

Avoiding frontier visits is an empirical property of these searches, not proof
that no route outside the first area could be better. Existing area-expansion
rules remain heuristic, and the Gaussian policy accepts approximate optimization.
