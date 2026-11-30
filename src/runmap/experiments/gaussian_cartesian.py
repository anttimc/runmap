"""Build fixed-strength Cartesian prototypes and measure deployment tradeoffs."""

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import time

import numpy as np

from runmap.experiments.gaussian_cartesian_lookup import (
    CartesianTable, ContinuousCorrection, choose_continuous_correction, continuous_bound,
    extract_table, goal_radius_correction, interpolate, write_table,
)
from runmap.experiments.gaussian_eikonal import FloatArray, sample_field, solve_field


@dataclass(frozen=True)
class TableMeasurement:
    goal_radius: float
    stride: int
    spacing: float
    shape: tuple[int, int]
    value_bytes: int
    reference_max_abs: float
    reference_p95_abs: float
    coarse_fine_p95_abs: float
    domain_expansion_max_abs: float
    float32_max_abs: float
    raw_mean_gain: float
    adjusted_mean_gain: float
    adjusted_improved_fraction: float
    multiplier: float
    offset: float
    bound_above_reference_max: float
    table_file: str
    table_sha256: str
    corrections: list[ContinuousCorrection]


@dataclass(frozen=True)
class Prototype:
    tables: list[CartesianTable]
    measurements: list[TableMeasurement]
    points: FloatArray
    references: list[FloatArray]
    goals: list[float]


def evaluation_points() -> FloatArray:
    # Avoid commensurate 0.1-spaced queries that hide interpolation error.
    axis = np.linspace(-6, 6, 127)
    x, y = np.meshgrid(axis, axis)
    return np.column_stack((x.ravel(), y.ravel()))


def measure_table(table: CartesianTable, stride: int, points: FloatArray, reference: FloatArray,
                  coarse_reference: FloatArray, domain_error: float, quantization_error: float,
                  output: Path) -> tuple[CartesianTable, TableMeasurement]:
    adjusted, candidates = choose_continuous_correction(table, points)
    raw = interpolate(table, points)[0]
    bound = continuous_bound(adjusted, points)
    geometric = np.hypot(points[:, 0] - table.goal_radius, points[:, 1])
    path = output / f"goal-{table.goal_radius:.6g}-stride-{stride}.bin"
    write_table(adjusted, path)
    error = abs(raw - reference)
    report = TableMeasurement(table.goal_radius, stride, table.spacing, table.values.shape,
                              table.values.nbytes, float(np.max(error)), float(np.percentile(error, 95)),
                              float(np.percentile(abs(coarse_reference - reference), 95)),
                              domain_error, quantization_error,
                              float(np.mean(np.maximum(raw - geometric, 0))),
                              float(np.mean(np.maximum(bound - geometric, 0))),
                              float(np.mean(bound > geometric + 1e-8)),
                              adjusted.multiplier, adjusted.offset,
                              float(np.max(np.maximum(bound - reference, 0))), path.name,
                              hashlib.sha256(path.read_bytes()).hexdigest(), candidates)
    return adjusted, report


def build_prototype(goals: list[float], strength: float, spacing: float, extent: float,
                    output: Path) -> Prototype:
    points = evaluation_points()
    tables: list[CartesianTable] = []
    reports: list[TableMeasurement] = []
    references: list[FloatArray] = []
    for goal in goals:
        started = time.perf_counter()
        fine = solve_field(goal, strength, spacing, extent, alignment_multiple=8)
        coarse = solve_field(goal, strength, 2 * spacing, extent, alignment_multiple=4)
        expanded = solve_field(goal, strength, 2 * spacing, extent + 4, alignment_multiple=4)
        reference = sample_field(fine, points[:, 0], points[:, 1])
        coarse_reference = sample_field(coarse, points[:, 0], points[:, 1])
        expanded_reference = sample_field(expanded, points[:, 0], points[:, 1])
        domain_error = float(np.max(abs(coarse_reference - expanded_reference)))
        for stride in (2, 4, 8):
            table = extract_table(fine, stride)
            half = len(fine.axis) // 2
            original = fine.values[half::stride, ::stride]
            quantization_error = float(np.max(abs(original - table.values.astype(np.float64))))
            adjusted, report = measure_table(table, stride, points, reference, coarse_reference,
                                             domain_error, quantization_error, output)
            tables.append(adjusted)
            reports.append(report)
            print(f"goal={goal:.6g} step={table.spacing:.5g}: "
                  f"{table.values.nbytes / 1024:.0f} KiB, multiplier={adjusted.multiplier:.4f}, "
                  f"mean gain raw={report.raw_mean_gain:.4f} "
                  f"adjusted={report.adjusted_mean_gain:.4f}", flush=True)
        references.append(reference)
        print(f"goal={goal:.6g}: solved and measured in {time.perf_counter()-started:.2f}s", flush=True)
    return Prototype(tables, reports, points, references, goals)


def selection_study(prototype: Prototype, strength: float) -> FloatArray:
    """Compare goal transport losses without solving new fields at request time."""
    goals = np.linspace(min(prototype.goals), max(prototype.goals), 201)
    rows: list[list[float]] = []
    tables = [table for table, report in zip(prototype.tables, prototype.measurements)
              if report.stride == 4]
    bounds = {table.goal_radius: continuous_bound(table, prototype.points) for table in tables}
    for goal in goals:
        table = min(tables, key=lambda candidate: abs(candidate.goal_radius - goal))
        correction = goal_radius_correction(float(goal), table.goal_radius, strength)
        geometric = np.hypot(prototype.points[:, 0] - goal, prototype.points[:, 1])
        gain = np.maximum(bounds[table.goal_radius] - correction - geometric, 0)
        rows.append([float(goal), table.goal_radius, correction, float(np.mean(gain))])
    return np.array(rows)


def run_native_benchmarks(binary: Path, prototype: Prototype, output: Path) -> Path:
    results: list[dict[str, object]] = []
    for table, report in zip(prototype.tables, prototype.measurements):
        completed = subprocess.run([str(binary.resolve()), str((output / report.table_file).resolve())],
                                   check=True, capture_output=True, text=True)
        measurement = json.loads(completed.stdout)
        probe = subprocess.run([str(binary.resolve()), str((output / report.table_file).resolve()),
                                "--probe"], check=True, capture_output=True, text=True)
        records = json.loads(probe.stdout)
        points = np.array([[record["x"], record["y"]] for record in records])
        raw, inside = interpolate(table, points)
        bound = continuous_bound(table, points)
        errors = []
        for index, record in enumerate(records):
            if bool(inside[index]) != (record["raw"] is not None):
                raise ValueError("Native and Python table domains disagree")
            if inside[index]:
                errors.append(abs(float(raw[index]) - record["raw"]))
            errors.append(abs(float(bound[index]) - record["bound"]))
        if max(errors) > 1e-10:
            raise ValueError("Native and Python interpolation disagree")
        measurement.update(goal_radius=report.goal_radius, spacing=report.spacing,
                           table_file=report.table_file, probe_max_abs=max(errors))
        results.append(measurement)
    path = output / "native-benchmark.json"
    path.write_text(json.dumps({
        "status": "microbenchmark_not_full_search", "repeats": 7, "warmup_passes": 1,
        "limitations": "Fixed variant order; warmed working set; no ALT, graph traversal, "
                        "request attachment, contention, or cold-storage measurement",
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "measurements": results}, indent=2) + "\n")
    return path


def write_report(prototype: Prototype, selection: FloatArray, strength: float, spacing: float,
                  extent: float, output: Path, benchmark: Path | None = None) -> None:
    sources = [Path(__file__), Path(__file__).with_name("gaussian_eikonal.py"),
               Path(__file__).with_name("gaussian_cartesian_lookup.py"),
               Path(__file__).with_name("gaussian_cartesian_plots.py"),
               Path("rust/examples/gaussian_lookup.rs")]
    report = {"format": "gaussian-cartesian-prototype-v1",
              "status": "continuous_subsolution_experiment_not_graph_admissible",
              "strength": strength, "requested_reference_spacing": spacing,
              "requested_extent": extent, "expanded_extent": extent + 4,
              "evaluation_domain": "127 by 127 points on [-6,6]^2, equal weight; off-grid queries included",
              "coordinate_frame": "centre at origin; divide by Gaussian scale; goal on +x; abs(y)",
              "machine": platform.platform(), "python": platform.python_version(),
              "numpy": np.__version__,
              "boundary_extension": "minimum with distance to outer rectangle; zero outside",
              "roundoff_policy": "Analytic cell bound with 1e-10 relative margin; not interval-certified",
              "limitations": ["Continuous subsolution argument assumes exact arithmetic",
                              "Runtime coordinate and arithmetic error not formally certified",
                              "No graph length or midpoint quadrature proof",
                              "Only strength 2.05 and exploratory goal radii",
                              "Reference resolution differences are not error certificates"],
              "source_sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in sources},
              "native_benchmark_sha256": hashlib.sha256(benchmark.read_bytes()).hexdigest()
                  if benchmark else None,
              "tables": [asdict(measurement) for measurement in prototype.measurements]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    np.savez_compressed(output / "selection-study.npz", goal_radius=selection[:, 0],
                        selected_radius=selection[:, 1], correction=selection[:, 2], mean_gain=selection[:, 3])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goal-radii", type=float, nargs="+", default=[1, 10/3, 6])
    parser.add_argument("--strength", type=float, default=2.05)
    parser.add_argument("--spacing", type=float, default=.025)
    parser.add_argument("--extent", type=float, default=20)
    parser.add_argument("--output", type=Path, default=Path("artifacts/gaussian-cartesian"))
    parser.add_argument("--benchmark-binary", type=Path)
    args = parser.parse_args()
    goals = sorted(set(args.goal_radii))
    if (not np.all(np.isfinite([*goals, args.strength, args.spacing, args.extent]))
            or min(goals) <= 0 or args.strength < 0 or args.spacing <= 0
            or args.extent <= max(6., max(goals))):
        parser.error("Require finite positive goals/spacing, nonnegative strength, extent > max(6,goals)")
    minimum_step = min(goal / (np.ceil(goal / (args.spacing * 8)) * 8) for goal in goals)
    if (2 * np.ceil((args.extent + 4) / minimum_step) + 17) ** 2 > 6_000_000:
        parser.error("Requested reference grid exceeds the six-million-point prototype limit")
    args.output.mkdir(parents=True, exist_ok=True)
    prototype = build_prototype(goals, args.strength, args.spacing, args.extent, args.output)
    selection = selection_study(prototype, args.strength)
    from runmap.experiments.gaussian_cartesian_plots import plot_prototype
    plot_prototype(prototype, selection, args.output)
    benchmark = run_native_benchmarks(args.benchmark_binary, prototype, args.output) \
        if args.benchmark_binary else None
    if benchmark:
        from runmap.experiments.gaussian_cartesian_plots import plot_native_timing
        plot_native_timing(benchmark, args.output / "native-timing.png")
    write_report(prototype, selection, args.strength, args.spacing, args.extent, args.output, benchmark)
    print(f"Saved Cartesian tables, measurements, and plots to {args.output}")


if __name__ == "__main__":
    main()
