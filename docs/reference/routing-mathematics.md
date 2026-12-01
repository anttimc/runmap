# Run planner: cost calculation

The search compares routes using length plus preference penalties. A lower cost
is better under those settings; it is not a prediction of running time. The
[glossary](../glossary.md) explains arcs, traversals, weights, and shape fields
before the formulas below define their calculations.

Read [geometry and settings](#1-geometry-and-settings),
[shape penalties](#2-loop-shape-penalties), [hills](#3-hill-penalty),
[environment costs](#prepared-environment-cost-function), and
[signal passages](#traffic-light-passages) for the objective. Approximate
[Gaussian guidance](#native-approximate-gaussian-guidance) orders search;
the [turnaround estimate](#turnaround-region-estimate) is a separate advisory model.
Offline continuous-field and Cartesian prototypes are labeled separately below.

Numeric run planning defaults to a disk centered at the midpoint of the snapped
endpoints, with radius 1.1 times their separation (minimum diameter 1,000 m). For an envelope $[w,e] \times [s,n]$, center $(c_x,c_y)$ and
radius $r$, retain the envelope when
$\max(w-c_x,0,c_x-e)^2 + \max(s-c_y,0,c_y-n)^2 \le r^2$.
The same conservative test selects chunks before payload reads and segments
before frontier incidence is computed. A selected segment remains whole, so the
disk is a loading/selection region rather than a strict clip of its geometry.
Near-boundary detection uses route points with radial distance at least
$r-\text{margin}$. On expansion, collect the reached frontier node positions
(or traversed near-boundary route points when no frontier was reached). For their
nonzero unit directions $u_i=(p_i-c)/\lVert p_i-c\rVert$, use
$c'=c+(r/4)\operatorname{mean}(u_i)$ and $r'=1.5r$.
With no directions, keep the center. Opposing directions cancel; a single-sided
frontier shifts the center by at most $r/4$. Since
$\lVert c'-c\rVert+r\le1.25r<r'$, the new disk contains the previous disk and
leaves growth on every side, preserving both endpoints and previously selected
segments. Far endpoints of whole crossing segments do not dominate direction
through their distance. These rules remain heuristic;
avoiding the frontier does not prove that no cheaper route exists outside the
disk. Reference routing retains square loading; see the
[loading configuration](../development/numeric-routing.md#circular-loading-trial).

The current cost-model identifier is `distance-preferences-v1`. The hill model
is `minetti-excess-uphill-preference-v4`, with weight table
`minetti-excess-equivalent-metres-v4`. These identify separate contracts: a
stable composition can contain a revised feature model. Native search evaluates
costs in `rust/src/routing_cost.rs`, using prepared hill features from
`routing/hills.py` and shared settings from `routing/settings.py`. Python
reference costs and request preparation live in `routing_reference/costs.py`
and `routing_reference/cost_preparation.py`. That planner uses the scalar Rust
adapter in `routing/fields.py`; the comparison Python integrator is in
`routing_reference/fields.py`.
See the [API reference](api.md#work-and-result-lifetimes) for request/cache
lifetimes and the [guide](../guide.md) for controls and result interpretation. This model is
separate from the CLI anchor-baseline experiment.

## Prepared environment cost function

`routing/environment_costs.py` defines the versioned
`mapped-context-environment-cost-v1` calculation for the prepared G/W/T/H
segment join. Native numeric search now uses the same calculation when a
validated join is configured and nonzero weights are passed to the numeric
planner. Public requests resolve Off/Low/High to versioned weights when the
prepared join is available. The Python reference planner accepts the same bounded intervals
and weights, caches each arc's cost, and reports the same component breakdown.
Each weight is a finite nonnegative, dimensionless multiplier and defaults to
zero (Off). The level tables are described below.

For a traversal span measured in stored graph chainage, the four penalty
densities are $w_g(1-G)$, $w_w(1-W)$, $w_tT$, and $w_hH$. Integrating each density
over graph metres produces equivalent penalty metres; their sum can be added to
the existing route objective without lowering its distance bound. The same
physical-segment intervals apply in either direction. A partial traversal clips
each interval by chainage; repeated passages add the same cost again.

A field is supported only when its cell value and general context-support flag
are present and the flag equals one. Traffic also requires its separate
traffic-context support flag to equal one. Unsupported or NoData metres receive
the maximum unit penalty of one for every enabled field. The result separately
reports unknown graph metres per field, including fields whose weight is Off;
zero score and unknown are therefore distinguishable. This is a conservative
cost policy for the prototype, not a claim that unknown areas have maximum
real-world exposure. Invalid weights, values outside [0, 1], noncontiguous
intervals, and out-of-range traversal spans are rejected.

The planner supports a directed one-way route from start to destination and a
round trip from start through a turnaround and back. Round trips minimize route
distance plus penalties for loop shape, repeated paths and hills:

$$
\boxed{C(P)=L(P)+C_{\mathrm{centre}}(P)+C_{\mathrm{side}}(P)
+C_{\mathrm{reuse}}(P)+C_{\mathrm{hills}}(P).}
$$

All terms are measured in metres or equivalent penalty metres. A longer path
wins when its penalty savings exceed its additional distance. There is no fixed
target distance. Access rules, surface selection and stair avoidance determine
which paths are eligible before scoring.
The shared [path policy](prepared-data.md#published-graph-and-measurements)
includes wooden surfaces and pedestrian-accessible cycleways with unpaved or missing surfaces in
**Paved & maintained paths**; surface material labels remain unchanged.

One-way mode minimizes $C_{\mathrm{one\ way}}(P)=L(P)+C_{\mathrm{hills}}(P)$
with one directed search. Effective loop width is zero, so centre, side, and reuse
strengths are zero regardless of saved round-trip settings. Hill preferences,
access rules, and surface/stair policies still apply. A return connection is not
required. Zero-width round-trip mode still requires both outward and return paths.

## 1. Geometry and settings

Coordinates are projected into EPSG:3067, in metres. Define:

| Symbol | Meaning | Default |
| --- | --- | ---: |
| $H,T$ | Snapped start and turnaround positions (destination for one way) | User selected |
| $D=\lVert T-H\rVert$ | Straight-line separation | Derived |
| $M=(H+T)/2$ | Midpoint | Derived |
| $a$ | Loop avoidance ratio | 0.18 |
| $\rho$ | Centre radius ratio | 0.15 |
| $\tau$ | Side transition ratio | 0.05 |
| $s_0$ | Side strength | 2 |
| $u_0$ | Reuse strength | 4 |
| $w$ | Hill weight | Off: 0; Low: 1; High: 6 |

The spatial scales are $R=\rho D$ and $B=\tau D$.
$L(P)$ sums stored graph lengths. Integrals use horizontal distance $ds$ along
the projected path geometry; these two length measures can differ slightly.

## 2. Loop-shape penalties

### Strengths

Shape penalties increase smoothly with the loop avoidance ratio:

$$
t=\min(1,a/0.18),\qquad \eta=t^2(3-2t),
$$

$$
k_c=\eta\exp\left(\frac{a^2}{2\rho^2}\right),
\qquad k_s=\eta s_0,\qquad k_u=\eta u_0.
$$

At the defaults, $k_c\approx2.0544$, $k_s=2$ and $k_u=4$.
Disabling centre avoidance sets $k_c=0$. Setting loop width to zero ($a=0$)
sets all three strengths to zero; hill avoidance remains active.

### Centre avoidance

$$
C_{\mathrm{centre}}(P)
=k_c\int_P\exp\left(-\frac{\lVert x-M\rVert^2}{2R^2}\right)ds.
$$

This discourages paths near the midpoint. The penalty decreases smoothly with
distance from it. Crossing the centre remains legal.

### Continuous centre-distance experiment (offline)

The optional `experiments.gaussian_tables` experiment solves a normalized
continuous cost field with goal $g=(v,0)$:

$$
U(z)=\inf_{\gamma:z\to g}\int_\gamma
\left(1+\lambda e^{-\|w\|^2/2}\right)ds,
\qquad U(g)=0.
$$

Its eikonal equation is

$$
\|\nabla U(z)\|=1+\lambda e^{-\|z\|^2/2}.
$$

The experiment uses a first-order upwind fast-marching solve on a finite
Cartesian square. Let $a,b$ be the smallest accepted neighbor values on the two
coordinate axes, ordered so $a\le b$. With local density $n$ and spacing $h$,
the update is

$$
U_{\mathrm{new}}=
\begin{cases}
a+hn,& b-a\ge hn,\\
\dfrac{a+b+\sqrt{2(hn)^2-(b-a)^2}}{2},&b-a<hn.
\end{cases}
$$

If only one axis has an accepted neighbor, use the one-axis update. A priority
queue accepts grid nodes in increasing tentative cost order. This is an eikonal
discretization, rather than shortest paths restricted to a fixed set of grid
directions. See [Sethian's method reference](https://math.berkeley.edu/~sethian/2006/Papers/sethian.siam_fast.pdf).

The initial experiment bilinearly samples each field at $z=(uc,u\sqrt{1-c^2})$
to study node radius $u$ and angle cosine $c$. Rotational symmetry
makes goal radius $v$ and relative strength $\lambda$ the remaining parameters.
For current midpoint geometry, $v=1/(2\rho)$, independent of endpoint separation.
Both legs share a slice with the goal direction reversed.

These numerical tables are not admissible heuristics. Finite-domain error,
first-order discretization, and interpolation remain separate from certification
against continuous and implemented graph costs. No production search uses them.
See [reproduction instructions](../development/routing-experiments.md#gaussian-distance-tables) and
the [dated results](../archive/history/2026-11-30-gaussian-tables.md).

### Cartesian lookup prototype (offline)

The subsequent `experiments.gaussian_cartesian` prototype fixes relative strength
at 2.05 and retains a rectangular Cartesian half-field. Let $e$ point from the
Gaussian centre to the actual goal and let $e_\perp$ be perpendicular to it.
For node position $p$, the lookup coordinates are

$$
x=\frac{(p-M)\cdot e}{R},\qquad
y=\frac{|(p-M)\cdot e_\perp|}{R}.
$$

Translation, rotation, and normalization are linear operations; reflection uses
an absolute value. Runtime coordinate conversion needs no square root, cosine,
or inverse trigonometric function. The existing geometric bound still needs its
own distance calculation. Reversing $e$ reuses the slice for the return leg.

Direct decimation retains both the centre and goal as grid nodes. Each lookup
bilinearly interpolates four float32 values using float64 arithmetic. Bounds
below apply to the stored values, including their quantization.

The prototype also constructs an ideal continuous subsolution. Write $F$ for
the raw piecewise bilinear interpolant and choose an offset $\delta\ge F(g)$.
For each cell $C$ whose maximum corner value exceeds $\delta$, compute an upper
bound $m_C$ on $\|\nabla F\|$ and a lower bound $n_C$ on the cost density. A
bilinear cell's gradient norm is bounded by its four corner gradient norms;
the radial density minimum occurs at the farthest corner. Choose

$$
\alpha=\min\left(1,\min_{C\text{ active},\,m_C>0}\frac{n_C}{m_C}\right),
\qquad H_0=\max(0,\alpha(F-\delta)).
$$

Inactive cells have $H_0=0$. For a full reflected rectangle $D$, extend the
bound globally using

$$
H(z)=
\begin{cases}
\min(H_0(z),\operatorname{dist}(z,\partial D)),&z\in D,\\
0,&z\notin D.
\end{cases}
$$

Distance to the outer boundary has gradient norm at most one, below the cost
density. The symmetry axis is not an outer boundary. This produces a continuous
function with $H(g)=0$ and $\|\nabla H\|\le n$ almost everywhere. Integration
along any path proves $H\le U$ in exact arithmetic. This argument does not
require the original numerical samples to underestimate $U$.

The implementation uses explicit gradient/density bounds with a relative 1e-10
margin. It is not an interval-certified floating-point proof. Graph/projected
length differences, midpoint quadrature, and runtime coordinate error remain
unresolved before production use.

For actual normalized goal radius $v$ and stored radius $v_j$, the prototype
studies the triangle-inequality correction

$$
\Delta=|v-v_j|\left(1+2.05e^{-\min(v,v_j)^2/2}\right),
\qquad h(z)=\max(0,H_j(z)-\Delta).
$$

The connecting segment is radial with cost at most $\Delta$. Selection runs once
per request; corrected bounds can be combined with existing bounds by maximum.
No production search currently attaches these experimental tables. See
[reproduction](../development/routing-experiments.md#cartesian-gaussian-lookup-prototype) and
[measurements and deployment decisions](../archive/history/2026-11-30-gaussian-cartesian.md).

### Native approximate Gaussian guidance

The default native policy `gaussian_approximate` uses raw Cartesian estimates for
queue ordering in both ordinary and signal-movement A*. It does not claim a
lower bound or minimum-cost result, and omits the continuous correction above.
Baseline geometric/ALT guidance remains an explicit control and automatic
fallback. For eligible requests:

$$h(v)=\max\{h_{\mathrm{base}}(v), R\,T(x(v),|y(v)|)\}.$$

The table uses strength 2.05, unit distance density, and goal radius $10/3$.
The frame uses the actual overlay goal and the midpoint/radius of shape fields.
Preparation requires relative goal-radius agreement within $10^{-6}$ and actual
centre strength at least 2.05. Disabled/weaker fields and other radii use baseline;
outside the stored rectangle, only that node falls back. Table rows cover only
nonnegative y. Bilinear interpolation reads four float32 values using float64
arithmetic; frame preparation and shared loading occur outside node evaluation.
The actual goal always has estimate zero. All-destination queries use baseline.

Actual path costs, budgets, access/turn constraints, deadlines and cancellation
retain their definitions. Improved states can reopen; search stops on goal pop.
An overestimate can therefore return a higher-cost legal path. No approximate
estimate prunes against actual-cost budgets or proves infeasibility. Window
expansion remains heuristic and can change when different frontier nodes are
visited. Sequential outbound/return construction retains its existing objective.

See [configuration](../development/numeric-routing.md#native-gaussian-guidance),
[format](../numeric-routing-format.md#embedded-gaussian-guidance-table), and
[remaining validation](../gaussian-routing-plan.md).

### Side preference

Let $v=T-H$. The signed distance from the home-to-turnaround line is

$$
y(x)=\frac{v_x(x_y-H_y)-v_y(x_x-H_x)}{D}.
$$

Positive $y$ means left of $H\to T$. This reference direction stays fixed on
both legs. For preferred side $\sigma=+1$ (left) or $\sigma=-1$ (right),

$$
C_{\mathrm{side}}(P;\sigma)
=k_s\int_P\frac{1-\sigma\tanh(y(x)/B)}{2}\,ds.
$$

The penalty density approaches zero on the preferred side and $k_s$ on the
opposite side. It is $k_s/2$ on the dividing line.

### Reuse

Let $U$ be the set of segments used by the outbound path. For the return path,

$$
C_{\mathrm{reuse}}(P;U)
=k_u\sum_{e\in P}L_g(e)\,\mathbf{1}\{\operatorname{segment}(e)\in U\},
$$

where $L_g(e)$ is the stored graph length of traversal $e$ and the indicator
is one for a reused segment, zero otherwise. Reuse is penalized in either
traversal direction. Segments are split at the endpoint pins before routing.
The outbound search has no reuse penalty.

## 3. Hill penalty

### Running-energy curve

Let $i=\Delta z/\Delta s$ be signed rise divided by horizontal run: a 5% climb
has $i=0.05$.

The base curve is the running fit from Figure 1 of Minetti et al. (2002),
*Energy cost of walking and running at extreme uphill and downhill slopes*,
[doi:10.1152/japplphysiol.01177.2001](https://doi.org/10.1152/japplphysiol.01177.2001)
([paper PDF](https://runscribe.com/wp-content/uploads/power/Minetti2002.pdf)):

$$
E(i)=155.4i^5-30.4i^4-43.3i^3+46.3i^2+19.5i+3.6.
$$

Energy is in J/kg per metre travelled. The fitted range is $[-0.45,0.45]$.
Outside it, use tangent continuation:

$$
b=\min(0.45,\max(-0.45,i)),\qquad
\widetilde E(i)=E(b)+E'(b)(i-b).
$$

This equals the polynomial inside the range and continues without an upper cap.

### Preference for gentle climbs

Normalize by flat energy and adjust uphill excess:

$$
q(i)=\frac{\widetilde E(i)}{3.6},\qquad
q_{\mathrm{pref}}(i)=
\begin{cases}
1+(q(i)-1)(i/0.05)^2,&i>0,\\
q(i),&i\le0.
\end{cases}
$$

The multiplier softens climbs below 5% and increasingly penalizes steeper climbs.
At 10%, uphill energy excess is multiplied by four; at 20%, by sixteen.

Convert horizontal run to sloping distance, then keep only excess above flat:

$$
r(i)=q_{\mathrm{pref}}(i)\sqrt{1+i^2},\qquad
\boxed{p(i)=\max(0,r(i)-1).}
$$

The hill cost is

$$
\boxed{C_{\mathrm{hills}}(P)=w\int_P p(i(s))\,ds.}
$$

Flat terrain and moderate descents add zero hill penalty. Uphill and sufficiently
steep downhill add positive penalties. Downhill cannot cancel uphill penalties.
Increasing $w$ changes the slope penalty while leaving the distance cost unchanged.

The uphill adjustment, geometric conversion, subtraction of flat effort,
clipping, preset weights and tangent continuation are application choices.
The underlying polynomial comes from the paper.

### Uncertain terrain

Missing measurements, bridges and tunnels use a direction-independent fallback:

$$
p_{?}=\max\left(0,
\frac{\widetilde E(0.20)}{3.6}\sqrt{1+0.20^2}-1\right)
\approx1.5514.
$$

This is unadjusted +20% energy excess, without the uphill multiplier. Per 100 m,
it adds approximately 155.14 penalty metres at Low or 930.84 at High. It is an
uncertainty allowance, not an estimated actual slope.

### Integration

Each terrain interval has a constant measured grade. Its contribution is
$w\ell p(i)$, where $\ell$ is its projected length. Partial traversals receive
the fraction overlapped in stored graph chainage. Uncertain intervals use
$p_{?}$ in place of $p(i)$.

Reverse traversal negates the grade and recalculates the penalty. Climbs and
descents within a segment are evaluated separately.

## 4. Worked example

Two climbs both gain 5 m. Assume graph and projected lengths agree and all shape
and reuse costs are equal:

| Alternative | Length | Grade | Distance + hills, Low | Distance + hills, High |
| --- | ---: | ---: | ---: | ---: |
| Shorter climb | 100 m | 5% | 130.31 | 281.84 |
| Milder climb | 140 m | 3.57143% | 155.05 | 230.29 |

For the 5% climb, $r\approx1.30307$, so High gives

$$
100+6\times100\times(1.30307-1)\approx281.84.
$$

Low chooses the shorter climb. High accepts 40 extra metres for the milder slope.

## 5. Selecting the route

One-way mode returns one candidate containing the lowest-cost outward path.
Round-trip mode returns two-leg candidates. For each side assignment, the planner:

1. Searches for a low-cost outbound path with one preferred side.
2. Searches for a low-cost return path with the opposite preferred side and a
   reuse penalty for the selected outbound segments.
3. Reports the two paths as a candidate loop; its cost is their summed cost.

Nonzero loop width produces two side assignments using four independent directed
searches. Side preferences are soft, so the candidates may coincide.

The legs are optimized sequentially. The outbound search does not anticipate
return cost, so this procedure does not guarantee the globally cheapest loop.
At zero width there is one candidate. Its legs are searched independently when
hills are active; with hills Off, legal retracing can supply the return path.

Each completed leg is searched using A*. Default Gaussian guidance accepts
approximate optimization; baseline guidance remains available for minimum-cost
comparisons on the loaded graph. All penalties are nonnegative, so
cost is at least graph distance. If the current node's accumulated cost is
already at least the best known cost of a neighbor, native traversal skips that
edge's cost evaluation: adding a nonnegative edge cost cannot improve the
neighbor. Traversal computes only the scalar objective; selected paths use the
same component functions to produce full diagnostics, including unknown
environment lengths when their preference weights are zero.

Production search combines a safe scaled geometric bound with default
[approximate Gaussian guidance](#native-approximate-gaussian-guidance) when eligible. The separate
[distance-only ALT experiment](../routing-scalability.md#landmark-experiment)
also prepares distances to/from up to 32 landmarks on a directed relaxed graph.
For node $v$, target $t$, and landmark $L$, its bound is the maximum of zero and
the valid finite terms $d(L,t)-d(L,v)$ and $d(v,L)-d(t,L)$, maximized across the
selected landmark prefix and combined with the geometric bound by maximum.
The relaxed graph ignores access restrictions and nonnegative preferences;
its costs cannot exceed the corresponding request traversal costs.
Float32 storage uses conservative interval subtraction, including preprocessing
error allowances; endpoint splits extend intervals along directed connections.
Rounding and unreachable-term omission can break consistency, so improved
states may reopen. Signal movement labels share the node's distance lower bound.
The bound does not establish optimality outside the selected working area:
frontier retries remain heuristic and can change when fewer frontier nodes are visited.
Independent weighted cost-component tables remain a proposed follow-up.

Spatial integrals use midpoint sampling. The
spacing limit is $h=\min(10\,\mathrm{m},R/4,B/4)$. Each straight piece of projected
geometry of length $\ell$ uses $n=\max(2,\lceil\ell/h\rceil)$ equally spaced
midpoint samples, so the actual step is $\ell/n$. The Python reference uses the
same rule. The [dated sampling comparison](../archive/history/2026-11-02-integration-comparison.md)
records the speed and numerical-error measurements behind this choice.
Hill and prepared environment integrals use physical chainage intervals.
Traffic-light passages add discrete movement costs as described below.

## 6. Observations and validation

Hill preparation validates graph/measurement identity and contiguous chainage,
then prepares forward and reverse interval responses once per dataset load.
Request caching keys directional features by directed arc. Missing profiles use
projected geometry length and the same uncertainty fallback as invalid intervals.
Numerically valid bridge/tunnel samples can contribute estimated ascent/descent,
but remain untrusted for hill energy. Report valid and trusted coverage and
fallback distance separately. Missing samples invent no height change; entirely
unmeasured traversals have null ascent/descent. With hills Off, integration is
skipped and terrain observations remain null.

Selected-leg cost breakdowns use the same component functions and fixed reuse
context as the search. Their artificial scores are distinct from raw observations
and physical distance. Unsupported non-Off signal/environment requests are
rejected rather than silently receiving zero cost.

`tests/test_hills.py`, `test_costs.py`, `test_run_planner.py`, and `test_run_api.py`
cover directional/partial integration, fallback, finite lower-bounded costs,
request caches, capabilities, and A* agreement with separate Dijkstra searches.
They do not establish surveyed path grades or local runner acceptance. Dated
[hill calibration reports](../archive/history/32-hill-routing.md) preserve earlier
models and selected examples; their identities must match before comparisons.

## Traffic-light passages

For a directed walk $P$, add $w_s(N_r(P)+N_u(P))$ to the existing objective.
$N_r$ counts resolved mapped-stage occurrences; $N_u$ counts unresolved candidate
occurrences. Model `signal-detour-metres-v1` sets Off=0, Low=60, High=180 equivalent
metres per occurrence. These initial detour budgets require local calibration;
they do not predict waiting seconds. All penalties remain finite and nonnegative,
preserving the distance heuristic's lower bound and unavoidable connectivity.

Prepared gates use physical graph chainage and direction masks. A traversal
charges a gate strictly inside its span. Ending on a gate defers the charge;
departing on the same segment in the same direction charges once if the prior
traversal arrived at the gate. Starting there without an arrival, touching it,
or reversing on it adds no charge. A later crossing in either allowed direction
is another occurrence. Gates survive partial endpoint splits without rescaling.

Junction movements charge by `(via node, incoming segment, outgoing segment)`.
Connections involving road and path links at an explicitly signaled crossing
receive the unresolved fallback when the crossing movement cannot be resolved.
The attribution retains these even when a canonical gate covers a connected
crossing way; excluding them would make uncertain movements free shortcuts.
Search labels therefore retain arrival segment/direction when signals are active.
Python reference labels use incoming arcs, while Rust uses incoming physical
movements. Each retains enough context to distinguish future costs. Signals Off
continues using the existing node-only search. Arc costs remain independently
cached; passage costs are evaluated against the current arrival.

Within a Signals On leg, immediate reversal of the incoming physical segment is
pruned. Such a spur cannot change which side of the crossing the runner approached
from. The first expansion of a leg may reverse the arrival supplied by the prior
leg, preserving requested turnaround behavior. This rule prevents two-edge loops
from laundering arrival-dependent costs; it does not claim complete real-world
crossing attribution or globally optimal loop assembly.

The outbound final traversal initializes return-leg arrival context. Signal
preferences disable the reference zero-width retracing shortcut; both legs are
searched and their passage costs reconstructed with the same evaluator. This
preserves the existing sequential, heuristic loop objective. Cost breakdowns
report `signals`; observations report resolved and unresolved counts separately.
With Signals Off, observations are null and signal costs zero. Distance-only
exploration continues to ignore signal costs.

Attribution is a mapped-stage approximation. See
[evidence and attribution](../traffic-light-avoidance.md#evidence-and-attribution)
for grouping rules and limitations. `tests/test_signals.py` compares native costs
with reference movement search and a zero-heuristic Dijkstra oracle, and covers
split gates, direction, leg seams, repeated/unavoidable passages, uncertain
evidence, source identity, and sidecar-backed API results.

## Turnaround region estimate

The advisory map layer uses distance-only directed searches with the selected
surface/stair policy. For start $H$ and a sampled turnaround $T$, define
$b(T)=d(H,T)+d(T,H)$ and projected separation $r=\|T-H\|$. The return search
runs on reversed arcs; partial-segment distances reverse direction permissions
as well. Distinct positions without both legal legs are excluded.

For width $w\in[0,0.6]$, let $q=w/0.6$. The deployed mean is the simple
empirical cubic, anchored to the unpenalized round trip:

$$
\widehat L=b+r(2.293494214q-1.665533791q^2+3.411922003q^3).
$$

At zero width, $\widehat L=b$. The correction is nonnegative and increasing over
the supported width range. Full-precision coefficients ship in
`routing/turnaround_calibration.py`; the
[fit comparison](../archive/history/60-extended-width-polynomials.md) records
whole-start and whole-radius validation, including constrained Lauttasaari cases.

For uncertainty, use whole-start held-out predictions of this same cubic.
At each sampled width, compute $(L_{\rm actual}-\widehat L_{\rm held})/r$
for both individual route orientations. Each start/radius cell has equal total
weight, split equally between orientations. Weighted midpoint-CDF quantiles at
0.1 and 0.9 give residual bounds $e_{10}(w),e_{90}(w)$, enlarged to include zero.
Interpolate bounds linearly between the ten width knots. The predicted-length
interval is

$$
[\max(b,\widehat L+r e_{10}),\;\max(b,\widehat L+r e_{90})].
$$

The dark core is $0.95d\le\widehat L\le1.05d$. The light fringe contains
additional locations where this interval overlaps $[0.95d,1.05d]$. Both are
masked wherever $b>1.05d$. At zero width both residual bounds are zero, so no
fringe is emitted. The
[calibration record](../archive/history/61-cubic-turnaround-calibration.json)
preserves coefficients, width knots, weights, per-width counts/empirical coverage,
and source hashes. Its nominal 80% spread is not an independently validated
coverage guarantee: it is conditional on successful all-width cases at five
starts, with hills Off, all surfaces, stairs avoided and 1.5–10 km separations.
Other preferences and distances are unvalidated extrapolations.

The implementation samples network geometry at at most 25 m spacing and builds
a nearest-sample baseline grid. At grid cell centres, projected separation supplies
the cubic correction and residual allowance. The contour score maps the core to
0–1 and the asymmetric fringe to 1–2; it is not itself a distance or probability.
A snapshot must cover at least 115% of the target in each direction; the frontend
rounds that budget up to whole kilometres. This conservative search extent also
covers candidates in directed networks with unequal outward and return legs.

Environment routing controls: `environment_greenery`, `environment_water`,
`environment_traffic`, and `environment_wetland` accept Off/Low/High. Traffic uses
0/0.25/4.0 dimensionless weights (`environment-traffic-levels-v2`); other fields
use 0/0.25/1.0 (`environment-levels-v1`). At exposure 0.3, traffic High adds 120
equivalent metres per 100 graph metres, versus 30 at the previous weight.
Unsupported context also receives the stronger maximum penalty.
The stronger setting remains provisional pending saved-route calibration. Controls are
capability gated on the configured native environment join and default to Off.
Route details show equivalent metre contributions and unknown metres per field.
Regional calibration and latency acceptance remain outstanding.
