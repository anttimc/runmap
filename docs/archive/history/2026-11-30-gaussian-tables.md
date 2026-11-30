# Gaussian distance tables: first offline experiment

2026-11-30. Exploratory continuous distances, not production A* heuristics.
Current equations are maintained in
[Routing mathematics](../../reference/routing-mathematics.md#continuous-centre-distance-experiment-offline);
commands are maintained in [Development](../../development.md#gaussian-distance-tables).

## What was prepared

Nine radius–cosine slices cover normalized goal radii 1, 10/3, and 6, each at
Gaussian strengths 0, exp(0.72) ≈ 2.05443, and 10. The middle radius and strength
match the current default shape parameters under unit baseline density.
Physical endpoint separation does not affect these normalized slices.

Each slice has 193 node-radius samples on [0, 6] and 257 cosine samples on
[-1, 1]. The bank array order is `(goal_radius, strength, node_radius, cosine)`.
The fine float64 bank occupies 3,571,272 bytes before compression; the archive
also contains a coarse bank and axes. This is a small exploratory subset, not
coverage of all supported radius ratios and strengths.

Generated review artifacts:

- [Distance fields and illustrative paths](../../../artifacts/gaussian-tables/distance-fields.png)
- [Radius–cosine tables](../../../artifacts/gaussian-tables/polar-tables.png)
- [Angular sections and resolution comparison](../../../artifacts/gaussian-tables/sections.png)
- [Numerical tables](../../../artifacts/gaussian-tables/reference-tables.npz)
- [Machine-readable report](../../../artifacts/gaussian-tables/report.json)
- [Preserved measurement report](2026-11-30-gaussian-tables.json)

Generated `artifacts/` files are local, ignored build outputs. The preserved JSON
records the measured run, source hashes, and archive hash; source code and this
report remain in the repository.

## Numerical shortest-distance method

Fix the normalized goal at $g=(v,0)$ and use density

$$
n(z)=1+\lambda\exp(-\|z\|^2/2).
$$

The desired value is

$$
U(z)=\inf_{\gamma:z\to g}\int_\gamma n(w)\,ds.
$$

Dynamic programming gives the eikonal equation

$$
\|\nabla U(z)\|=n(z),\qquad U(g)=0.
$$

One first-order fast-marching solve computes a distance field for all grid
nodes. A priority queue expands outward from the goal; each local update solves
the causal upwind quadratic using the cheapest accepted neighbor on each axis.
This follows [Sethian's fast-marching method](https://math.berkeley.edu/~sethian/2006/Papers/sethian.siam_fast.pdf).
There is no iterative geodesic root search per table entry. The method can
represent routes on either side of the Gaussian without choosing a detour
branch in advance. The discrete result still has numerical error.

The solve uses Cartesian coordinates because they avoid the singularity at
zero radius and angular metric factors in a polar PDE. Grid source alignment
is exact: spacing is adjusted downward so both the centre and goal are nodes.
After solving, query the upper half-plane at

$$
x=uc,\qquad y=u\sqrt{1-c^2}
$$

to form the desired two-dimensional table by bilinear spatial interpolation.
Reflection symmetry covers the lower half-plane. No `acos` is needed for this
sampling or a future radius–cosine lookup.

The fine Cartesian spacing is at most 0.025 Gaussian scales, and the coarse
spacing is at most 0.05. The base square extends to at least ±8 scales. A third
solve retains the coarse spacing and extends the square to at least ±10.
These domain comparisons are empirical checks, not a proof that the boundary
never matters for untested parameters.

## First measurements

The following are absolute differences in normalized cost. Multiply by Gaussian
scale (and baseline coefficient if using that normalization) to express physical
equivalent distance. Coarse/fine differences measure sensitivity, not certified
errors relative to the true continuous minimum.

| Goal radius | Strength | Maximum coarse/fine difference |
| ---: | ---: | ---: |
| 1 | 0 | 0.03226 |
| 1 | 2.05443 | 0.04560 |
| 1 | 10 | 0.14899 |
| 3.33333 | 0 | 0.03354 |
| 3.33333 | 2.05443 | 0.04810 |
| 3.33333 | 10 | 0.12024 |
| 6 | 0 | 0.03446 |
| 6 | 2.05443 | 0.04241 |
| 6 | 10 | 0.11952 |

At zero strength, the exact answer is Euclidean distance. The maximum error over
the full fine Cartesian squares is approximately 0.049 scales. The earlier
0.05-spacing trial had approximately 0.086 scales maximum error, so refinement
reduces this visible first-order discretization effect. Do not attribute the
nonzero zero-strength polar plots to a Gaussian penalty.

The expanded-domain comparison differs by less than 3e-14 scales over the
sampled table domain in this batch. Reflection errors are zero, and the
interpolated Cartesian field at each exact goal is zero. The polar radius axis
does not necessarily contain the goal radius; a subsequent interpolation on
that table need not reproduce zero exactly.

The exact same-ray radial integral provides another independent comparison:

$$
U((r,0))=
\left|r-v+\lambda\sqrt{\frac{\pi}{2}}
\left[\operatorname{erf}\left(\frac{r}{\sqrt2}\right)
-\operatorname{erf}\left(\frac{v}{\sqrt2}\right)\right]\right|,
\qquad r\ge0.
$$

The radial path attains the lower bound obtained from total radial variation.
A separate centred-goal test has this exact radial solution in every direction
and confirms error reduction under refinement of a nonuniform cost field.

## Reading the plots

The spatial figures show density as background color, numerical distance
contours in blue, the goal as a red star, and gradient-descent curves in green.
Curves are traced from points slightly away from the opposite axis so exact
reflection symmetry does not hold descent on a nondifferentiable ridge.
They are diagnostic curves, not certified globally optimal paths.

The radius–cosine figures show numerical weighted distance minus exact
straight-line distance. Panels use individual color scales. The zero-strength
column exposes solver/interpolation error. Increasing strength produces the
expected larger excess cost near the centre and behind the Gaussian.

The angular sections use the sampled node radius nearest each goal radius.
They compare distance versus angle and the coarse/fine difference. This helps
identify whether cosine endpoint refinement is needed before runtime table
resolution is selected.

## Remaining work

1. Improve or certify numerical accuracy, particularly near point goals, the
   opposite-axis ridge, and high-density regions. Consider higher-order or
   factored eikonal solves if first-order refinement is too expensive.
2. Cross-check nonradial solutions against an independent geodesic or path
   optimization method; radial/exact-zero checks do not cover every detour.
3. Establish one-sided continuous lower values and conservative interpolation.
   Mesh refinement alone does not provide an admissibility certificate.
4. Connect the continuous relaxation to stored graph lengths and the implemented
   sampled Gaussian integral, including partial endpoint traversals.
5. Choose goal-radius/strength coverage and conservative slice selection from
   tightness, storage, and request-latency measurements.
6. Implement and benchmark native lookup only after those correctness steps.

The archive explicitly stores `certified_lower_bound = false`. Production search
does not load it. Runtime integration and performance acceptance remain planned.
