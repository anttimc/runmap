"""Build and inspect exploratory Gaussian tables, without enabling routing use."""

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import time

import numpy as np

from runmap.experiments.gaussian_eikonal import (
    DistanceField, FloatArray, polar_table, radial_cost, sample_field, solve_field,
)


@dataclass(frozen=True)
class CaseReport:
    goal_radius: float
    strength: float
    fine_spacing: float
    fine_grid_size: int
    fine_seconds: float
    coarse_seconds: float
    expanded_seconds: float
    coarse_fine_max_abs: float
    coarse_fine_p95_abs: float
    domain_expansion_max_abs: float
    radial_exact_max_abs: float
    euclidean_exact_max_abs: float | None
    reflection_max_abs: float
    goal_value: float


@dataclass(frozen=True)
class ReferenceBank:
    goals: list[float]
    strengths: list[float]
    radii: FloatArray
    cosines: FloatArray
    values: FloatArray
    coarse_values: FloatArray
    fields: list[DistanceField]
    reports: list[CaseReport]


def _case_report(fine: DistanceField, fine_table: FloatArray, coarse: FloatArray,
                 expanded: FloatArray, seconds: tuple[float, float, float]) -> CaseReport:
    radial_points = np.linspace(0, fine.axis[-1], 100)
    radial_values = sample_field(fine, radial_points, np.zeros_like(radial_points))
    radial_exact = np.array([radial_cost(float(r), fine.goal_radius, fine.strength)
                             for r in radial_points])
    euclidean_error = None
    if fine.strength == 0:
        x, y = np.meshgrid(fine.axis, fine.axis)
        euclidean_error = float(np.max(abs(fine.values - np.hypot(x - fine.goal_radius, y))))
    difference = abs(fine_table - coarse)
    return CaseReport(fine.goal_radius, fine.strength, fine.spacing, len(fine.axis),
                      *seconds, float(np.max(difference)), float(np.percentile(difference, 95)),
                      float(np.max(abs(coarse - expanded))),
                      float(np.max(abs(radial_values - radial_exact))), euclidean_error,
                      float(np.max(abs(fine.values - fine.values[::-1]))),
                      float(sample_field(fine, np.array([fine.goal_radius]), np.array([0.]))[0]))


def _solve_timed(goal: float, strength: float, spacing: float,
                  extent: float) -> tuple[DistanceField, float]:
    started = time.perf_counter()
    field = solve_field(goal, strength, spacing, extent)
    return field, time.perf_counter() - started


def build_bank(goals: list[float], strengths: list[float], spacing: float,
               extent: float, radii: FloatArray, cosines: FloatArray,
               ) -> ReferenceBank:
    shape = (len(goals), len(strengths), len(radii), len(cosines))
    tables = np.empty(shape, dtype=np.float64)
    coarse_tables = np.empty_like(tables)
    fields: list[DistanceField] = []
    reports: list[CaseReport] = []
    for i, goal in enumerate(goals):
        for j, strength in enumerate(strengths):
            fine, fine_seconds = _solve_timed(goal, strength, spacing, extent)
            coarse, coarse_seconds = _solve_timed(goal, strength, 2 * spacing, extent)
            expanded, expanded_seconds = _solve_timed(goal, strength, 2 * spacing, extent + 2)
            tables[i, j] = polar_table(fine, radii, cosines)
            coarse_tables[i, j] = polar_table(coarse, radii, cosines)
            expanded_table = polar_table(expanded, radii, cosines)
            report = _case_report(fine, tables[i, j], coarse_tables[i, j], expanded_table,
                                  (fine_seconds, coarse_seconds, expanded_seconds))
            reports.append(report)
            fields.append(fine)
            print(f"v={goal:.6g} strength={strength:.6g}: fine {fine_seconds:.2f}s, "
                  f"coarse/fine max {report.coarse_fine_max_abs:.5g}, "
                  f"domain max {report.domain_expansion_max_abs:.3g}", flush=True)
    return ReferenceBank(goals, strengths, radii, cosines, tables, coarse_tables, fields, reports)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goal-radii", type=float, nargs="+", default=[1, 10/3, 6])
    parser.add_argument("--strengths", type=float, nargs="+", default=[0, math.exp(.72), 10])
    parser.add_argument("--spacing", type=float, default=.025)
    parser.add_argument("--extent", type=float, default=8)
    parser.add_argument("--max-radius", type=float, default=6)
    parser.add_argument("--radius-samples", type=int, default=193)
    parser.add_argument("--cosine-samples", type=int, default=257)
    parser.add_argument("--output", type=Path, default=Path("artifacts/gaussian-tables"))
    return parser


def save_bank(bank: ReferenceBank, output: Path, spacing: float, extent: float) -> None:
    """Persist numerical samples with explicit provenance and non-admissible status."""
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "reference-tables.npz"
    np.savez_compressed(archive, radii=bank.radii, cosines=bank.cosines,
                        goal_radii=np.array(bank.goals), strengths=np.array(bank.strengths),
                        values=bank.values, coarse_values=bank.coarse_values,
                        certified_lower_bound=np.array(False),
                        format_version=np.array("gaussian-reference-v1"))
    sources = [Path(__file__), Path(__file__).with_name("gaussian_eikonal.py"),
               Path(__file__).with_name("gaussian_table_plots.py")]
    report = {"status": "exploratory_not_admissible", "method": "first_order_fast_marching",
              "density": "1 + strength * exp(-(x*x+y*y)/2)",
              "source": "https://math.berkeley.edu/~sethian/2006/Papers/sethian.siam_fast.pdf",
              "source_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in sources},
              "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
              "requested_spacing": spacing, "requested_extent": extent,
              "expanded_extent": extent + 2, "max_table_radius": float(bank.radii[-1]),
              "table_shape": list(bank.values.shape), "table_value_dtype": str(bank.values.dtype),
              "table_value_bytes": bank.values.nbytes,
              "limitations": ["Finite-domain first-order numerical solution, not certified",
                              "Bilinear samples include solver and interpolation errors",
                              "Resolution differences are not rigorous error estimates",
                              "Gradient-descent curves are diagnostic, not certified paths",
                              "Exploratory parameter subset; not the full settings range",
                              "No graph length or quadrature admissibility correction"],
              "cases": [asdict(case) for case in bank.reports]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def plot_bank(bank: ReferenceBank, output: Path) -> None:
    from runmap.experiments.gaussian_table_plots import plot_fields, plot_sections, plot_tables
    plot_fields(bank.fields, output / "distance-fields.png")
    plot_tables(bank.radii, bank.cosines, bank.values, bank.goals, bank.strengths,
                output / "polar-tables.png")
    plot_sections(bank.radii, bank.cosines, bank.values, bank.coarse_values,
                  bank.goals, bank.strengths, output / "sections.png")


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    goals = sorted(set(args.goal_radii))
    strengths = sorted(set(args.strengths))
    parameters = [*goals, *strengths, args.spacing, args.extent, args.max_radius]
    if (not all(math.isfinite(value) for value in parameters)
            or min(goals) < 0 or min(strengths) < 0 or args.spacing <= 0
            or args.max_radius <= 0 or args.extent <= max(max(goals), args.max_radius)
            or min(args.radius_samples, args.cosine_samples) < 2):
        parser.error("Invalid parameters: require finite nonnegative goals/strengths, positive "
                     "spacing/radius, >=2 samples, and extent beyond goals and table radius")
    minimum_step = min(goal / max(1, math.ceil(goal / args.spacing)) if goal else args.spacing
                       for goal in goals)
    if (2 * math.ceil(args.extent / minimum_step) + 1) ** 2 > 4_000_000:
        parser.error("Requested grid exceeds the prototype's four-million-point limit")
    radii = np.linspace(0, args.max_radius, args.radius_samples)
    cosines = np.linspace(-1, 1, args.cosine_samples)
    bank = build_bank(goals, strengths, args.spacing, args.extent, radii, cosines)
    save_bank(bank, args.output, args.spacing, args.extent)
    plot_bank(bank, args.output)
    print(f"Saved reference tables, report, and three figures to {args.output}")


if __name__ == "__main__":
    main()
