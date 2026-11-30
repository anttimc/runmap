# Cartesian Gaussian lookup prototype

2026-11-30. Fixed strength 2.05; exploratory continuous bounds and isolated native
timings. Production routing is unchanged. This follows the
[initial numerical tables](2026-11-30-gaussian-tables.md).

The maintained [mathematical reference](../../reference/routing-mathematics.md#cartesian-lookup-prototype-offline)
contains the coordinate transform and continuous subsolution proof. The
[development guide](../../development.md#cartesian-gaussian-lookup-prototype)
owns reproduction commands, artifact layout, and experiment options.

## Prepared prototype

Three normalized goal radii (1, 10/3, and 6) each have three Cartesian resolutions,
approximately 0.05, 0.1, and 0.2 Gaussian scales. Strength is exactly 2.05,
slightly weaker than the application's default coefficient of approximately
2.05443 under unit baseline density. The application coefficient is not changed.

The tables retain the upper half of the Cartesian solver field directly.
Coordinates are centred on the Gaussian, divided by Gaussian scale, rotated
so the actual goal lies on +x, and reflected using absolute y. The request frame
and reciprocal cell spacing are precomputed. Each native lookup performs fixed
arithmetic and four float32 table reads, with float64 interpolation.

The full reflected domain extends to at least ±20 scales. Goal and centre
alignment is preserved under decimation. The larger domain allows a simple,
globally valid continuous boundary treatment while preserving useful gain in
the measurement area. It is not a chosen production domain.

Review artifacts:

- [Cartesian fields and retained gains](../../../artifacts/gaussian-cartesian/cartesian-fields.png)
- [Resolution, size, and gain](../../../artifacts/gaussian-cartesian/resolution-tradeoffs.png)
- [Goal-radius selection losses](../../../artifacts/gaussian-cartesian/goal-selection.png)
- [Native lookup timings](../../../artifacts/gaussian-cartesian/native-timing.png)
- [Preserved numerical measurements](2026-11-30-gaussian-cartesian.json)
- [Preserved native measurements](2026-11-30-gaussian-cartesian-native.json)

Local generated binaries and figures are under `artifacts/gaussian-cartesian/`.
They are ignored build outputs. The preserved JSON records source and binary
hashes for this run.

## Continuous correction

The raw numerical field is not assumed to be a lower bound. The prototype
instead constructs a piecewise continuous function whose gradient is bounded
by the continuous travel-cost density.

An offset makes the function zero near the point goal, suppressing its numerical
singularity. A global multiplier enforces the gradient constraint in every
potentially positive bilinear cell. Taking a minimum with distance to the outer
rectangle boundary makes extension by zero outside the table continuous. The
reflection axis is not treated as an outer boundary. Six offset candidates are
compared offline, maximizing average retained gain on the evaluation grid.

In exact arithmetic, the gradient constraint and zero goal value imply a lower
bound on the continuous path cost by integration along any path. Thus this
construction does not require one-sided fast-marching errors.

The implementation computes explicit cell bounds with a relative 1e-10 margin.
That is an engineering margin, not a formal interval certificate for all
floating-point operations. Graph costs and runtime coordinate error are not yet
covered. The binary is an experimental benchmark format; production search has
no loader for it.

## Measurements

Measurements use a 127 × 127 equal-weight query grid over [-6,6]², including
points between lookup nodes. Costs are normalized by Gaussian scale. These
queries represent a spatial inspection grid, not the distribution of actual
A* expansions.

| Goal radius | Spacing | Table KiB | Multiplier | Mean raw gain | Mean corrected gain |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.05 | 1255 | 0.8820 | 1.8767 | 0.7415 |
| 1 | 0.10 | 315 | 0.8241 | 1.8769 | 0.4830 |
| 1 | 0.20 | 79 | 0.7750 | 1.8776 | 0.1972 |
| 3.33333 | 0.0490 | 1305 | 0.9417 | 0.5676 | 0.1995 |
| 3.33333 | 0.0980 | 328 | 0.8653 | 0.5678 | 0.1180 |
| 3.33333 | 0.1961 | 82 | 0.7896 | 0.5686 | 0.0418 |
| 6 | 0.05 | 1255 | 0.9445 | 0.3764 | 0.0985 |
| 6 | 0.10 | 315 | 0.8944 | 0.3765 | 0.0494 |
| 6 | 0.20 | 79 | 0.8134 | 0.3772 | 0.0151 |

Gain is the positive improvement over exact Euclidean distance after taking the
maximum of the geometric and table bounds. The raw gain includes numerical error
and is not a valid heuristic result. Table sizes exclude the 64-byte header.

At the default goal radius, the opposite endpoint is at (-10/3,0). Its Euclidean
distance is 6.66667 normalized units. Raw lookup gives 9.19605; corrected values
are 8.28757, 7.78654, and 6.94888 for the three respective resolutions. The finest
continuous bound improves on Euclidean distance by approximately 24% at this
specific point. This does not establish the application's graph-cost bound.

The raw lookup's 95th-percentile absolute difference from the fine numerical
reference is approximately 0.00016–0.00017 for the finest slices, 0.00074–0.00085
for the middle slices, and 0.0031–0.0034 for the coarsest. The corresponding
coarse/fine solver differences are approximately 0.037–0.043 at the 95th
percentile. These are sensitivity measurements, not error certificates.

The float32 quantization error is below 2e-6 normalized units across all table
entries. Enlarging the coarse solve to at least ±24 scales changes evaluation
values by less than 1.1e-14. Corrected bounds do not exceed the fine reference at
any measured query; that empirical comparison is separate from the mathematical
gradient argument.

### Native lookup

A standalone release-mode Rust example measures geometric distance, maximum of
geometry with raw lookup, and maximum of geometry with the corrected lookup.
It transforms physical-coordinate queries into the request frame and includes
normalization, reflection, indexing, interpolation, boundary handling, scaling,
and combination with geometric distance.

The corrected combination measures approximately 3.5–3.7 ns per node in the
recorded warmed batches on local macOS arm64. The measurement has one warmup
pass and seven timed passes, using 262,144 deterministic spatial queries.
Compiler batching/vectorization, fixed variant order, warmed caches, and CPU
state affect these numbers. The baseline uses a direct square-root distance;
this is not a benchmark of the application's complete heuristic function.
There is no actual A*, ALT, graph access, request attachment, cold I/O, or
contention in this microbenchmark. No full-request speedup is claimed.

Python/native probe differences are below 3e-15 normalized units for each slice,
including goal, centre, reflected coordinates, boundaries, and outside queries.
Eleven Python tests and one Rust example test pass, covering frame invariance,
exact radial/Euclidean metrics, refinement, source alignment, goal transport,
boundary extension, and interpolation.

## Deployment implications

1. **Cartesian is the proposed representation.** It removes polar-coordinate
   singularities and uneven cosine sampling, with no radius square root in
   coordinate conversion. Four-corner lookup is fast in isolation.
2. **Use the finest tested spacing as the next comparison baseline.** At the
   default goal radius it costs approximately 1.27 MiB and retains substantially
   more gain than the smaller slices. Similar warmed lookup times do not prove
   similar behavior under production memory contention.
3. **Improve correction tightness before spending heavily on solver refinement.**
   Global scaling and offset discard much more useful gain than spatial lookup
   interpolation. Investigate locally constrained interpolants or tighter cell
   gradient/density bounds without adding per-node iteration.
4. **Sparse radius slices need more work.** Selecting the nearest of 1, 10/3,
   and 6 with a conservative radial transport subtraction often removes most
   extra gain between slices. Choose denser coverage, a stronger parameter
   interpolation proof, or a first rollout targeting the default radius ratio.
   Current API radius ratios imply normalized goal radii from 0.5 to 25; this
   experiment does not cover them all.
5. **A fixed strength must remain a relaxation.** Unit-baseline strength 2.05 is
   weaker than default, but not all width settings. Skip unsupported strengths
   initially, or prove a conservative whole-metric rescaling. Do not use a
   stronger table as a lower bound for a weaker application penalty.
6. **Finish graph and floating-point correctness.** Establish stored-length
   versus projected-length bounds, account for midpoint integration, and certify
   runtime conversion/interpolation margins. Ideal continuous admissibility
   does not establish graph admissibility.
7. **Define artifact delivery and fallback.** A production loader needs format
   versioning, normalization/parameter identity, integrity validation, ownership,
   and memory accounting. Attach once per request and share both loop legs;
   preserve existing bounds outside table/parameter coverage.
8. **Measure actual searches before enabling.** Require same-loaded-graph cost
   agreement with zero-heuristic search, then compare expansions and complete
   request latency including attachment, ALT combination, retries, and memory
   pressure. Bounded-area expansion can change with different frontier visits.

No application parameters, route objective, or production search behavior were
changed by this prototype.
