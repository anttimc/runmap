# Initial native Gaussian guidance experiment — 2026-11-30

This dated experiment implements opt-in approximate Cartesian queue guidance in
both Rust A* paths. Baseline remains the activation default. See maintained
[behavior](../../reference/routing-mathematics.md#native-approximate-gaussian-guidance),
[configuration](../../development.md#native-gaussian-guidance), and
[remaining validation](../../gaussian-routing-plan.md).

The embedded default slice stores only y≥0, at strength 2.05 and normalized goal
radius 10/3. Its 163×82 float32 grid has spacing 0.09803921568627451 and extent
7.9411764705882355. It was cropped from a padded ±20 fast-marching solve at
spacing 0.024509803921568627. Encoded data uses 53,536 bytes, decoded values
53,464 bytes, both shared per process. Four-read bilinear sampling uses float64
arithmetic and no per-node allocation, angle calculation, root finding, or
integration. Unsupported parameters and outside nodes fall back to baseline.

The [measurement JSON](2026-11-30-gaussian-rust.json) records machine/native
identity, scenarios, randomized order seed, fixed-leg samples, and complete-loop
samples. Repeated arc arrays are represented by hashes in this archive; raw
local output remains under ignored `artifacts/gaussian-rust/`.

## Measurements

macOS arm64, CPython 3.14.6, release native build; prepared Helsinki capital-area
network with matching packed inputs, signals, and environment joins. One process
and graph caches were shared by both policies. Seed 20261130 randomized policy
order; repeat 0 was warmup and three later requests supplied each median.
No HTTP/browser work, cold-process startup, or controlled OS-cache measurement
is included. Full request timings include API planning/response model construction
and area attempts, but exclude JSON serialization. The fixed-leg wrapper runs
both policies on identical loaded graphs, cost settings, reuse spans and initial
signal arrival, then returns the baseline path to the surrounding planner.
Complete-loop rows let each policy construct its own outbound and return paths.

| Scenario | Baseline median ms | Approximate median ms | Baseline expanded states | Approximate expanded states |
| --- | ---: | ---: | ---: | ---: |
| Local distance only | 6.04 | 6.08 | 2,363 | 2,363 |
| Local shaped | 22.49 | 20.76 | 10,781 | 8,594 |
| Local hills | 31.31 | 30.77 | 18,770 | 17,461 |
| Helsinki distance only | 161.65 | 155.49 | 82,477 | 82,477 |
| Helsinki shaped | 718.16 | 272.53 | 286,463 | 200,165 |
| Helsinki hills | 926.61 | 878.04 | 396,505 | 350,408 |
| Helsinki moved endpoint | 888.77 | 840.42 | 397,317 | 353,030 |
| Helsinki mixed preferences | 3,196.12 | 3,109.79 | 997,663 | 896,010 |

All sampled fixed-leg costs and complete-loop leg costs matched baseline, and
all complete requests succeeded. This does not establish an optimality or
cost-increase bound. The distance-only controls did not activate a Gaussian
slice; their timing differences illustrate measurement variability and cache
sensitivity. The large shaped-case speed change deserves independent replication
before treating it as a deployment expectation. Hills/mixed costs dominate some
searches and reduce the benefit from weaker Gaussian guidance.

The subsequent [footprint capture](2026-11-30-gaussian-search-footprints.md)
shows that these response-level expanded counts cover only final area attempts.
For the shaped case, baseline retries once while Gaussian guidance does not;
including discarded attempts gives 572,559 versus 200,165 expanded states.

## Verification and limits

Native tests cover reflection, boundary sampling, exact source, shared table
identity, malformed artifacts, frame rotation and return direction, and unsupported
parameters. Python tests cover split endpoints, loop forwarding, actual integrated
costs, signal arrival/costs, deadlines, and backend opt-in validation. A synthetic
network with deliberately short stored lengths relative to projected geometry
makes the table overestimate graph costs: approximate A* returns a legal direct
path with higher actual cost than baseline's detour. This is an intentional test
of the approximate contract.

These are exploratory local scenarios, not a held-out quality suite. Weighted
baseline controls, an independent zero-heuristic oracle, explicit reopening
fixtures, other resolutions/domains and goal radii, concurrency, cold-process
cost, memory-pressure behavior, and runner acceptance remain outstanding. No
production default was changed. Historical continuous subsolution corrections
are retained in their original prototype; they are not used by this policy.
