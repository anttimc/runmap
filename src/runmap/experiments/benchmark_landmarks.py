"""Prepare directed ALT tables and compare nested subsets on complete run requests."""

import argparse
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import resource
import sys
from time import monotonic, perf_counter
from typing import TypedDict, Unpack, cast
from unittest.mock import patch

from pydantic import TypeAdapter

from runmap.api import sqlite_runs
from runmap.api.numeric_data import NumericRoutingData
from runmap.api.sqlite_data import SQLitePathData
from runmap.experiments.benchmark_routing_edits import EditScenario, _request, _runtime_metadata
from runmap.experiments.benchmark_run_latency import measure_phases
from runmap.experiments.latency import latency_summary
from runmap.routing import numeric_planner
from runmap.routing.landmark_preparation import prepare_landmarks
from runmap.routing.landmarks import DEFAULT_WORKING_BYTES, LandmarkArtifact, attach_landmarks, open_landmarks
from runmap.routing.numeric_search import LoadedNumericGraph, NumericEndpoint, NumericPath, NumericShapeCosts, numeric_shortest_path
from runmap.routing.environment_costs import EnvironmentWeights
from runmap.routing.types import EdgeProfile
from runmap.routing.prepared_inputs import InputRequirements
from runmap.paths.exploration import Snap


class PathArguments(TypedDict, total=False):
    profile: EdgeProfile | None
    hill_weight: float
    shape: NumericShapeCosts | None
    deadline: float | None
    environment_weights: EnvironmentWeights
    signal_weight: float
    signal_arrival: tuple[int, float, float] | None


@dataclass(frozen=True)
class BenchmarkSettings:
    repeats: int = 3
    cache_bytes: int = 128 * 1024**2
    max_landmark_bytes: int = DEFAULT_WORKING_BYTES
    timeout_s: float = 30
    environment_path: Path | None = None
    environment_raster_bundle: Path | None = None


@dataclass
class AttachmentMeasurements:
    milliseconds: list[float] = field(default_factory=list)
    sizes: list[int] = field(default_factory=list)


@dataclass
class ControlResults:
    routes: dict[str, str] = field(default_factory=dict)
    costs: dict[str, tuple[str, list[list[float]]]] = field(default_factory=dict)


@contextmanager
def _attached_preparation(artifact: LandmarkArtifact, count: int, settings: BenchmarkSettings
                          ) -> Iterator[AttachmentMeasurements]:
    original = NumericRoutingData.prepare
    measurements = AttachmentMeasurements()

    def prepare(store: NumericRoutingData, bounds: tuple[float, float, float, float],
                snaps: tuple[Snap, Snap], deadline: float, *,
                requirements: InputRequirements = InputRequirements(), circular: bool = False
                ) -> tuple[LoadedNumericGraph, NumericEndpoint, NumericEndpoint]:
        graph, first, last = original(store, bounds, snaps, deadline,
                                      requirements=requirements, circular=circular)
        # Experimental rows stay outside production caches. Measure attachment
        # on every area attempt, including requests reusing graph connections.
        if count:
            started = perf_counter()
            native = graph.native.reselect(graph.bounds, circular=circular,
                                           timeout_seconds=max(0, deadline - monotonic()))
            graph = replace(graph, native=native)
            size = attach_landmarks(graph, artifact, count, max_bytes=settings.max_landmark_bytes, deadline=deadline)
            measurements.milliseconds.append((perf_counter() - started) * 1000)
            measurements.sizes.append(size)
        return graph, first, last

    with patch.object(NumericRoutingData, "prepare", prepare):
        yield measurements


def _equivalent_costs(status: str, costs: list[list[float]], control: tuple[str, list[list[float]]]) -> bool:
    expected_status, expected = control
    return (status == expected_status and len(costs) == len(expected)
        and all(len(a) == len(b) and all(math.isclose(x, y, rel_tol=1e-10, abs_tol=1e-5)
                for x, y in zip(a, b)) for a, b in zip(costs, expected)))


def _sample(data: SQLitePathData, scenario: EditScenario, repeat: int, count: int,
            controls: ControlResults, measurements: AttachmentMeasurements,
            settings: BenchmarkSettings) -> dict[str, object]:
    before = len(measurements.milliseconds)
    with measure_phases() as phases:
        started = perf_counter()
        response = sqlite_runs.generate_database_run(data, _request(data, scenario), timeout_s=settings.timeout_s)
        payload = response.model_dump_json()
        elapsed = (perf_counter() - started) * 1000
    costs = [[leg.cost for leg in candidate.legs] for candidate in response.candidates]
    routes = [[dict(coordinates=leg.coordinates, traversals=[row.model_dump(mode="json") for row in leg.traversals])
               for leg in candidate.legs] for candidate in response.candidates]
    digest = hashlib.sha256(json.dumps(routes, sort_keys=True).encode()).hexdigest()
    if count == 0 and repeat == 0:
        controls.routes[scenario.name] = digest
        controls.costs[scenario.name] = response.status, costs
    return dict(name=scenario.name, repeat=repeat, elapsed_ms=elapsed, status=response.status, costs=costs,
        equivalent_costs=_equivalent_costs(response.status, costs, controls.costs[scenario.name]),
        same_routes=digest == controls.routes[scenario.name], route_sha256=digest,
        expanded_states=sum(leg.expanded_nodes for candidate in response.candidates for leg in candidate.legs),
        search=None if response.search is None else response.search.model_dump(mode="json"),
        phases_ms=phases.milliseconds, attachment_ms=sum(measurements.milliseconds[before:]),
        response_bytes=len(payload.encode()))


def _validate_same_graph(data: SQLitePathData, scenarios: tuple[EditScenario, ...], artifact: LandmarkArtifact,
                         count: int, settings: BenchmarkSettings) -> list[dict[str, object]]:
    """Compare each ALT leg on identical inputs outside all timing samples."""
    comparisons: list[dict[str, object]] = []

    def checked_path(graph: LoadedNumericGraph, start: NumericEndpoint, destination: NumericEndpoint,
                     **kwargs: Unpack[PathArguments]) -> NumericPath:
        actual = numeric_shortest_path(graph, start, destination, **kwargs)
        graph.native.set_landmarks()
        expected = numeric_shortest_path(graph, start, destination, **kwargs)
        attach_landmarks(graph, artifact, count, max_bytes=settings.max_landmark_bytes)
        equivalent = ((actual.cost is None and expected.cost is None)
            or (actual.cost is not None and expected.cost is not None
                and math.isclose(actual.cost, expected.cost, rel_tol=1e-10, abs_tol=1e-5)))
        comparisons.append(dict(equivalent=equivalent, cost=actual.cost, control_cost=expected.cost,
            expanded=actual.expanded_nodes, control_expanded=expected.expanded_nodes))
        if not equivalent:
            raise AssertionError("ALT cost differs from geometric control on the same graph")
        return actual

    with patch.object(numeric_planner, "numeric_shortest_path", checked_path):
        for scenario in scenarios:
            response = sqlite_runs.generate_database_run(data, _request(data, scenario), timeout_s=settings.timeout_s)
            if response.status == "deadline":
                raise AssertionError("Same-graph validation exceeded its deadline")
    return comparisons


def _measure_variant(database: Path, directory: Path, scenarios: tuple[EditScenario, ...], count: int,
                      controls: ControlResults, settings: BenchmarkSettings) -> dict[str, object]:
    startup = perf_counter()
    with closing(SQLitePathData(database, heuristic_policy="baseline", numeric_cache_bytes=settings.cache_bytes,
                                environment_path=settings.environment_path,
                                environment_raster_bundle=settings.environment_raster_bundle)) as data:
        if data.numeric is None:
            raise ValueError("Landmark experiment requires numeric routing")
        artifact = open_landmarks(directory, data.numeric.connection)
        if count > artifact.distances.shape[1]:
            raise ValueError("Benchmark subset exceeds prepared landmark count")
        startup_ms = (perf_counter() - startup) * 1000
        with _attached_preparation(artifact, count, settings) as measurements:
            samples = [_sample(data, scenario, repeat, count, controls, measurements, settings)
                       for repeat in range(settings.repeats + 1) for scenario in scenarios]
            comparisons = _validate_same_graph(data, scenarios, artifact, count, settings) if count else []
    return dict(count=count, startup_ms=startup_ms, samples=samples,
        repeated_summary={scenario.name: latency_summary([cast(float, row["elapsed_ms"]) for row in samples
            if row["name"] == scenario.name and cast(int, row["repeat"]) > 0]) for scenario in scenarios},
        peak_attached_bytes=max(measurements.sizes, default=0), same_graph_comparisons=comparisons)


def benchmark_landmarks(database: Path, directory: Path, scenarios: tuple[EditScenario, ...], *,
                       counts: tuple[int, ...] = (0, 8, 16, 32), repeats: int = 3,
                       cache_bytes: int = 128 * 1024**2, max_landmark_bytes: int = DEFAULT_WORKING_BYTES,
                       timeout_s: float = 30, environment_path: Path | None = None,
                       environment_raster_bundle: Path | None = None,
                       checkpoint: Path | None = None) -> dict[str, object]:
    if (not scenarios or len({s.name for s in scenarios}) != len(scenarios) or repeats < 1
            or not counts or counts[0] != 0 or len(set(counts)) != len(counts)
            or any(count < 0 or count > 32 for count in counts) or cache_bytes < 0
            or max_landmark_bytes <= 0 or not math.isfinite(timeout_s) or timeout_s <= 0):
        raise ValueError("Invalid landmark benchmark settings; include geometric control 0 first")
    settings = BenchmarkSettings(repeats, cache_bytes, max_landmark_bytes, timeout_s,
                                 environment_path, environment_raster_bundle)
    runtime = _runtime_metadata()
    runtime["source_sha256"] = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (Path(__file__), Path(__file__).parents[1] / "routing/landmarks.py",
                     Path(__file__).parents[1] / "routing/landmark_preparation.py")}
    controls = ControlResults()
    manifest = json.loads((directory / "manifest.json").read_text())
    variants: list[dict[str, object]] = []
    report: dict[str, object] = dict(measured_at=datetime.now(timezone.utc).isoformat(), runtime=runtime,
        database=str(database), artifact=str(directory), landmark_manifest=manifest,
        environment_path=None if environment_path is None else str(environment_path),
        environment_raster_bundle=None if environment_raster_bundle is None else str(environment_raster_bundle),
        scenarios=[scenario.model_dump(mode="json") for scenario in scenarios], variants=variants,
        cache_bytes=cache_bytes, max_landmark_attachment_working_bytes=max_landmark_bytes,
        complete=False,
        note="Serial fresh application stores per subset in one process; OS cache uncontrolled. Repeat 0 is first request per scenario. Full planner+JSON timings include retries and per-area landmark reads/attachment, exclude startup, HTTP and browser. Startup verifies and hashes mapped files for every variant. Memory budget covers attachment temporaries separately from routing retention/admission; mapped pages are not an RSS cap. Changed frontier visits can change heuristic window expansion; compare same-graph costs separately from full-request routes. Equal-cost path ties can affect later reuse penalties. Subsets run in listed order; timings are not randomized or deployment acceptance.")
    for count in counts:
        variants.append(_measure_variant(database, directory, scenarios, count, controls, settings))
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report["process_peak_rss_bytes"] = rss if sys.platform == "darwin" else rss * 1024
        report["complete"] = len(variants) == len(counts)
        if checkpoint is not None:
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
            checkpoint.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        print(f"Completed landmark subset {count}", file=sys.stderr)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("numeric", type=Path)
    prepare.add_argument("output", type=Path)
    prepare.add_argument("--maximum", type=int, default=32)
    benchmark = commands.add_parser("compare")
    benchmark.add_argument("database", type=Path)
    benchmark.add_argument("landmarks", type=Path)
    benchmark.add_argument("scenarios", type=Path)
    benchmark.add_argument("--counts", type=int, nargs="+", default=(0, 8, 16, 32))
    benchmark.add_argument("--repeats", type=int, default=3)
    benchmark.add_argument("--cache-mib", type=int, default=128)
    benchmark.add_argument("--landmark-working-mib", type=int, default=DEFAULT_WORKING_BYTES // 1024**2)
    benchmark.add_argument("--timeout", type=float, default=30)
    benchmark.add_argument("--environment", type=Path)
    benchmark.add_argument("--environment-raster-bundle", type=Path)
    benchmark.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        report = prepare_landmarks(args.numeric, args.output, maximum=args.maximum)
    else:
        scenarios = tuple(TypeAdapter(list[EditScenario]).validate_json(args.scenarios.read_text()))
        report = benchmark_landmarks(args.database, args.landmarks, scenarios,
            counts=tuple(args.counts), repeats=args.repeats, cache_bytes=args.cache_mib * 1024**2,
            max_landmark_bytes=args.landmark_working_mib * 1024**2,
            timeout_s=args.timeout, environment_path=args.environment,
            environment_raster_bundle=args.environment_raster_bundle, checkpoint=args.report)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
