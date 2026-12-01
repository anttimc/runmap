# Run loop-length experiments

Sample routes, fit loop-length models, and export the runtime turnaround
calibration. These are offline experiments; normal map requests use the prepared
calibration without fitting a model. See [mixture mathematics](../reference/loop-length-mixture.md)
and [turnaround display](../distance-shells.md#estimated-turnaround-region) for contracts.

[Development overview](../development.md) · [Documentation index](../README.md)

## Loop-length parameter grid

Sample the existing round-trip planner over turnaround position and loop width:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_length_grid \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-length-grid/leppavaara-north \
  --home 24.795 60.216 --bearing 0 \
  --forward 300 2500 --lateral -1500 1500 --grid 20 20 \
  --widths 0 0.06 0.12 0.18 0.24 0.30 0.36 0.42
```

The matching numeric artifact must be beside the network database; version 3
also requires its paired packed inputs.
Use a fresh output directory; existing samples are never overwritten. A pilot
can use `--grid 3 3 --widths 0 0.18 0.42`. Defaults match the full command above.
This is an offline experiment, not an automatic route recommendation feature.

Turnaround coordinates form a rectangular grid in EPSG:3067. Bearing is clockwise
from projected grid north; forward distance follows the bearing, and positive
lateral distance goes left. Requested positions are snapped using the production
API, with a default 50 m radius. Each of the 400 positions is evaluated at eight
widths, giving 3,200 evaluations. Width is the existing `avoidance_ratio`, not a
geometric width in metres. Both side assignments are retained; zero width has
one candidate. Other shape settings retain their application defaults.

`--hills off|low|high`, `--surface all|surfaced`, `--allow-stairs`, `--snap-radius`,
and `--timeout` control fixed preferences and per-evaluation limits. Defaults
are hills Off, all surfaces, stairs avoided, and a 15 s deadline. Widths must
increase strictly and satisfy the planner's shape-setting limits. Widths at the
same position run consecutively to share the bounded native working-set cache.
Timings include in-process snapping, preparation, routing, and response geometry;
they exclude dataset load, serialization, plotting, HTTP, and browser work.

The output directory contains:

- `manifest.json`: grid/settings, dataset/model identities, source revision and
  source digest, machine, limits, completion state, and timing summary.
- `samples.jsonl.gz`: one API response per evaluation, including snapped endpoints,
  outcomes, search diagnostics, cost configuration, route geometry, traversal
  identity, lengths, and preference observations. Planner `ValueError` failures
  have a null response and an explicit exception type/message instead.
- `observations.csv`: one row per candidate, or an explicit empty-candidate row
  for failed evaluations. Physical distance and optimization cost are separate.
- `summary.json`: evaluation and spatial-position coverage, length range, route
  fingerprints, neighboring spatial length changes, width decreases, planner
  error messages, timing percentiles, and plotting-source identity.
- `length-surfaces`, `outcomes`, `width-sweeps`, and `route-examples`, each as PNG
  and SVG. Length panels share a color scale and show both side assignments.

Only evaluations with status `complete` contribute to length surfaces and
length-change summaries. Partial candidates remain in the raw records/CSV.
Missing snaps, unreachable routes, deadlines, area limits, and planner errors
have distinct outcome colors. Grey length cells indicate missing complete results.
Zero-width length is shared across both side panels for comparison, without
inventing a second sampled candidate. Heatmap cells show samples; they do not
establish traversability or continuity between turnaround positions. Width curves
connect sampled values without fitting a proxy. The six sweep positions span
the spatial grid; when a width increase reduces length by more than 1 m, the
largest such decrease replaces one representative sweep. Route fingerprints identify
ordered partial traversals, so different snapped endpoints can have different
hashes even when routes largely follow the same corridor.

Rebuild plots and CSV/summary from completed saved samples without routing again:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.plot_loop_length_grid \
  artifacts/loop-length-grid/leppavaara-north
```

Interrupted runs retain `complete: false`; rerun into a fresh directory. Sampling
uses the production planner's bounded-area expansion heuristic and does not prove
globally optimal loops. A single location and fixed preference preset do not
establish predictor accuracy or generalization to other networks.
The [2026-10-28 report](../archive/history/54-loop-length-grid.md) preserves the first
full grid's measurements and plots, including its explicit 3 s deadline override.

## Loop-length baseline fits

Fit small polynomial baselines and compare residuals on the completed grid:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length \
  artifacts/loop-length-grid/leppavaara-north \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-length-fit/leppavaara-north
```

The input is the raw compressed grid plus its completed manifest; the database
and matching numeric artifact must have the same dataset identity. Use a fresh
analysis directory. Only completed evaluations supply length labels, retaining
both sides and counting the zero-width candidate once. Saved grid files are not
modified. Preferences and the direction frame come from the grid manifest.

Two unpenalized Dijkstra searches compute outward and return distances at each
snapped turnaround under the original surface/stair policy. Reverse endpoint
interpolation reverses the segment's allowed directions. The feature search
budget is the largest observed feasible leg plus 100 m; this sets computation
extent, while the features themselves are independently computed shortest
distances. Bounds use the prepared projected-distance lower bound, and a reached
loaded frontier rejects the feature computation. Zero-width label agreement is
reported as an independent check, not used to construct the features.

Six ordinary least-squares models compare proportional and affine radial trends,
angular terms, network-distance scaling, an anchored network baseline, and an
affine radial trend with network-detour interactions. Width is normalized by
0.18. Models are pooled across side assignments, have no monotonicity or positivity
constraints, and are intended for the sampled domain. Exact basis terms, units,
and full-data coefficients are saved in `report.json`.

Validation leaves one spatial block out at a time. All widths and sides at each
position stay together; training excludes a buffer around the block. Defaults
are `--block-size 5 --buffer 1`, yielding sixteen folds on the 20 × 20 grid.
Full-data fits are reported separately from held-out predictions. Model
comparison is exploratory; it is not a separate untouched final test set or
validation across starts/preferences.

Outputs include `network-features.json`, `predictions.csv` with fitted and
held-out predictions, and `report.json` with provenance, coefficients, metrics,
per-width errors, spatial residual correlation, largest errors, and feature
preparation timings. PNG/SVG figures show prediction comparison, held-out
residual maps, residuals versus inputs, and error versus width. Residuals mean
actual minus predicted length; maps average side assignments without fabricating
missing labels. The [first fit report](../archive/history/55-loop-length-baselines.md)
preserves measured results and interpretation.
The [Pasila repetition](../archive/history/56-pasila-loop-length.md) uses the same
grid and validation settings at a second start, with locally refitted models.

## Loop-length MAP mixtures

Fit a Bayesian MAP mixture of polynomial experts from a completed baseline
analysis, reusing its independently computed network features and actual labels:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length_mixture \
  artifacts/loop-length-fit/leppavaara-north-2026-10-28-final \
  artifacts/loop-length-mixture/leppavaara-north-v1 \
  --components 1 2 3 4 --restarts 4
```

Use a fresh output directory. The input must contain `report.json` and the
baseline `predictions.csv`; only `network_affine` rows are read, and original
length labels are used rather than baseline predictions. No planner calls or
network searches are needed. NumPy and SciPy supply the fitting operations;
no new dependencies are required. See the
[mathematical reference](../reference/loop-length-mixture.md) for basis definitions,
priors, MAP updates, and the distinction between mixture spread and posterior
parameter uncertainty.

The defaults compare K=1–4 with four seeded restarts, at most 300 EM iterations,
relative objective tolerance 1e-6, and seed 0. `--block-size 5 --buffer 1` retains
the baseline spatial grouping of all widths and sides at each position.
Scalers are fitted separately in each training fold. Priors are configurable
through `--coefficient-sd-m`, `--intercept-sd-m`, `--gate-sd`, `--variance-shape`,
and `--variance-scale-m2`; their initial values are documented in the reference.

`report.json` saves input identity and hash, priors, training scalers, parameters,
objective histories, convergence, effective component counts, full-data and
fold-specific fits, held-out soft/hard error metrics, conditional log density,
per-width/side soft errors, and the refitted global baseline comparison.
`predictions.csv` saves each held-out observation's mean, hard prediction,
mixture variance, component weights, log density, and fold. Comparisons are
exploratory; inspect nonconverged fits and poorly occupied experts. Parameter
uncertainty, interval calibration, and adaptive target-length sampling remain
outstanding validation and implementation work.
The [2026-10-29 comparison](../archive/history/57-loop-length-mixture.md) preserves
the first one- through four-expert results with three seeded restarts.

To compare a nonlinear gate while keeping the expert basis fixed:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_length_mixture \
  artifacts/loop-length-fit/leppavaara-north-2026-10-28-final \
  artifacts/loop-length-mixture/leppavaara-rbf \
  --components 4 --restarts 3 --gate rbf \
  --rbf-count 16 --rbf-length-scale 0.8 --plot-widths 0.12 0.36
```

`--gate linear` remains the default. The RBF gate adds radial features over
training-standardized forward/lateral coordinates and width; scaling and
farthest-point center selection are fitted independently in each training fold.
The report includes the fitted centers and length scale. Both gate options now
write PNG/SVG category and maximum-gate-probability maps at `--plot-widths`
(default 0.12 and 0.36, which must exist in the input). Matplotlib from the
experiments extra supplies plotting. Maps show the same full-data model across
both side assignments and selected widths; component labels are arbitrary
across fits. Missing successful observations remain grey. The probability maps
show input-only gate probabilities, not length-conditioned responsibilities or
posterior parameter uncertainty. Report schema version 2 records these contracts.
The [2026-10-30 RBF comparison](../archive/history/58-rbf-loop-length-gate.md)
preserves held-out results and category maps for two length scales and the
linear comparison.


## Multi-start loop-width sweep

Sample physical route length against width while holding requested turnaround
radius and bearing fixed:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_width_sweep \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-width-sweep/<fresh-run-name>
```

Defaults: five starts (Leppävaara, Pasila, Keskuspuisto, Lauttasaari, Viikki),
requested projected radii 1,500 and 3,000 m, twelve equally spaced bearings,
widths 0/0.06/0.12/0.18/0.24/0.30/0.36/0.42/0.50/0.60, and a 3 s planner
deadline. Hills are off, all surfaces allowed, stairs avoided, and snap radius
is 50 m. `--bearings`, `--radii`, `--widths`, and `--timeout` override sampling.
Width lists must increase strictly from zero. Starts are explicit experimental
coordinates in `DEFAULT_STARTS`; they are not automatically moved to nicer paths.
The output directory must not already exist. Sampling defaults to one worker and
shares bounded graph caches across widths, releasing them between starts.
`--workers 2` uses the two planner admission slots with ordered output. The
manifest records concurrency; parallel wall times are not isolated latency
measurements. `--max-area-km2` and `--max-segments` override only the experiment's
search limits and are recorded in the manifest; runtime defaults stay unchanged.

Outputs: full `samples.jsonl.gz`, a manifest with dataset/source/configuration
identity and raw-file digest, `matched.csv`, `report.json`, and three PNG/SVG
figures. To repeat only analysis and plotting:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.plot_loop_width_sweep \
  artifacts/loop-width-sweep/<completed-run-name>
```

Analysis requires a complete manifest and matching raw digest/count. It retains
only positions with complete results at every width, both nonzero-width side
assignments, and identical endpoint snaps across widths. Orientations are averaged
per position before reporting means, population SD, and 10th–90th percentiles
across positions. Pooled statistics weight retained positions equally, so starts
with more retained bearings contribute more. Spread is not a confidence interval.
Failed searches remain outcomes, not fabricated lengths. Sparse surviving cohorts
and excluded difficult directions limit generalization.

The zero-width physical length supplies the unpenalized round-trip baseline with
hills off. The ellipse comparator adds the former geometric width allowance using exact
snapped projected separation; this isolates estimator behavior from map-grid
interpolation. No fitted replacement is installed by this command. The
[first multi-start report](../archive/history/59-multi-start-loop-width.md) preserves
observations and figures.

### Anchored empirical width polynomials

Extend the directional sweep to longer turnaround distances and fit candidates:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.loop_width_sweep \
  data/paths/prepared/helsinki-capital-area/network.sqlite \
  artifacts/loop-width-sweep/<fresh-extended-run> \
  --radii 1500 3000 5000 10000 --timeout 15 \
  --max-area-km2 10000 --max-segments 1200000 --workers 2
uv run --extra web --extra experiments python -m runmap.experiments.fit_loop_width \
  artifacts/loop-width-sweep/<completed-extended-run> \
  artifacts/loop-width-fit/<fresh-fit-run>
```

The example deliberately enlarges offline search coverage: production area limits
can censor 10 km turnarounds at wide settings and leave no all-width matched
cohort. It does not change the app's limits. The extension reruns all radii with
one deadline and loaded native binary; the
manifest records the binary SHA-256 as well as dataset/source identity. Raw
responses retain geometry; analysis releases it while reading to bound memory.
Four-radius overview plots use a 2 × 2 layout.

The fitting command uses the sweep's all-width matched cohorts, with both route
orientations averaged per turnaround. It compares degrees 2, 3 and 4 in three
families, all anchored to the zero-width baseline:

- Width only: `L = b + r P(q)`.
- Network detour: `L = b + r [P(q) + (b/r - 2) Q(q)]`.
- Detour and radius: add `r (r/10000) S(q)` to the preceding expression.

Here `q = width/0.6`, `r` is snapped projected separation in metres, `b` is the
hills-Off zero-width distance, and each polynomial has no constant term.
Weighted least squares minimizes error in `(L-b)/r`. Each represented
start/radius cell has equal total weight. No outlier clipping or robust loss is
used; sparse constrained starts, including Lauttasaari, remain in the fit.
Failed planner searches are censored rather than assigned length labels.

Validation leaves out each entire start, then independently each entire requested
radius, grouping all bearings, widths and orientations. Model selection uses
start/radius-balanced relative RMSE at nonzero widths in whole-start holdout.
Zero-width observations remain exact anchors but are excluded from reported error
metrics. The comparison is exploratory model selection, not an untouched final
test. It does not prove target-distance contour success or individual-route
quality. Dense-width diagnostics report predictions below the shortest baseline
or decreasing width response; constraints are not imposed on the fit.

The fresh output directory contains `fit.json` (coefficients, source digest,
full-data and grouped-validation metrics, physical diagnostics),
`predictions.csv`, and PNG/SVG fitted-curve and validation comparisons. The
command does not change the runtime turnaround model.
The [extended measurement report](../archive/history/60-extended-width-polynomials.md)
records the larger-window experiment, matched cohorts, coefficients, validation
scores, and the tradeoff between a simple cubic and the richer numerical winner.

### Export runtime turnaround calibration

The app ships the simple cubic's coefficients and width-dependent empirical
residual knots as a data-only Python module, independent of experiment libraries.
To reproduce the current calibration from the preserved raw sweep:

```sh
uv run --extra web --extra experiments python -m runmap.experiments.calibrate_turnaround \
  artifacts/loop-width-sweep/multi-start-wide-window-2026-11-02 \
  artifacts/loop-width-fit/<fresh-calibration-report>.json \
  --python-output src/runmap/routing/turnaround_calibration.py
```

The report path must be fresh. `--python-output` explicitly replaces the generated
module; omit it when only producing a comparison report. The exporter refits the
simple cubic with the same equal-cell loss and whole-start holdout, then adds
both individual route orientations to its residual calibration. Quantile bounds
are in route metres per metre of snapped direct separation. The runtime
interpolates the knots and scales them by separation; there is no online fitting
or extra route search. Nominal 80% spread is empirical, not an independent
coverage guarantee. Model and calibration version names must change when shipped
coefficients or residual data change, so response caches remain distinct.
See [routing mathematics](../reference/routing-mathematics.md#turnaround-region-estimate)
for the mean, interval, map-region semantics, and calibration domain.
