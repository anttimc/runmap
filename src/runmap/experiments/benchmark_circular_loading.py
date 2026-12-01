"""Compare circular loading and larger-window controls in isolated workers."""

import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter
from typing import Literal
from unittest.mock import patch

from pydantic import TypeAdapter

from runmap.api import sqlite_runs
from runmap.api.numeric_runs import RouteSegments
from runmap.api.numeric_data import NumericRoutingData
from runmap.api.sqlite_data import SQLitePathData
from runmap.api.sqlite_runs import RunAreaLimits, generate_database_run
from runmap.experiments.benchmark_routing_edits import (
    EditBenchmarkSettings, EditScenario, _cache_state, _open_data, _peak_rss_bytes,
    _request, _runtime_metadata,
)
from runmap.experiments.benchmark_run_latency import measure_phases
from runmap.paths.exploration import Snap
from runmap.routing.numeric_search import LoadedNumericGraph, NumericEndpoint
from runmap.routing.numeric_planner import NumericRunResult
from runmap.routing.prepared_inputs import InputRequirements
from runmap.routing.types import Bounds


Variant = Literal["square", "disk1", "disk1.1", "control"]


def variant_limits(variant: Variant) -> RunAreaLimits:
    if variant == "square":
        return RunAreaLimits()
    if variant == "control":
        return RunAreaLimits(initial_distance_factor=3.3, max_segments=1000000, max_area_km2=10000)
    return RunAreaLimits(circular=True, initial_distance_factor=2 if variant == "disk1" else 2.2)


def measure_sample(data: SQLitePathData, scenario: EditScenario, limits: RunAreaLimits,
                   repeat: int, timeout_s: float) -> dict[str, object]:
    attempts: list[dict[str, object]] = []
    expansion_ms: list[float] = []
    original = NumericRoutingData.prepare
    original_expansion = sqlite_runs._expanded_numeric_bounds

    def expand(graph: LoadedNumericGraph, result: NumericRunResult, segments: RouteSegments,
               snaps: tuple[Snap, Snap], bounds: Bounds, margin: float, *, circular: bool) -> Bounds:
        started = perf_counter()
        grown = original_expansion(graph, result, segments, snaps, bounds, margin, circular=circular)
        expansion_ms.append((perf_counter() - started) * 1000)
        return grown

    def prepare(store: NumericRoutingData, bounds: Bounds, snaps: tuple[Snap, Snap], deadline: float, *,
                requirements: InputRequirements = InputRequirements(), circular: bool = False
                ) -> tuple[LoadedNumericGraph, NumericEndpoint, NumericEndpoint]:
        calls_before = phases.calls.copy()
        started = perf_counter()
        graph, start, end = original(store, bounds, snaps, deadline,
                                     requirements=requirements, circular=circular)
        attempts.append(dict(chunks=graph.chunk_count, topology_payload_bytes=graph.buffer_bytes,
                             native_input_bytes=graph.native.input_bytes, selected_segments=graph.native.segment_count,
                             preparation_ms=(perf_counter() - started) * 1000,
                             phase_calls={key: count-calls_before.get(key, 0) for key, count in phases.calls.items()
                                          if count > calls_before.get(key, 0)}))
        return graph, start, end

    before = _cache_state(data)
    with patch.object(NumericRoutingData, "prepare", prepare), patch.object(
            sqlite_runs, "_expanded_numeric_bounds", expand), measure_phases() as phases:
        started = perf_counter()
        response = generate_database_run(data, _request(data, scenario), timeout_s=timeout_s, limits=limits)
        payload = response.model_dump_json()
        elapsed_ms = (perf_counter() - started) * 1000
    routes = [[dict(coordinates=leg.coordinates,
                    traversals=[t.model_dump(mode="json") for t in leg.traversals])
               for leg in candidate.legs] for candidate in response.candidates]
    return dict(name=scenario.name, repeat=repeat, elapsed_ms=elapsed_ms, status=response.status,
                costs=[[leg.cost for leg in candidate.legs] for candidate in response.candidates],
                route_sha256=hashlib.sha256(json.dumps(routes, sort_keys=True).encode()).hexdigest(),
                phases_ms=phases.milliseconds, phase_calls=phases.calls, loaded_attempts=attempts,
                expansion_ms=expansion_ms,
                search=None if response.search is None else response.search.model_dump(mode="json"),
                cache_before=before, cache_after=_cache_state(data), response_bytes=len(payload.encode()))


def measure_worker(database: Path, scenarios: tuple[EditScenario, ...], variant: Variant,
                   settings: EditBenchmarkSettings) -> dict[str, object]:
    data, startup_ms, startup_phases = _open_data(database, settings)
    with closing(data):
        samples: list[dict[str, object]] = []
        for repeat in range(settings.repeats + 1):
            for scenario in scenarios:
                sample = measure_sample(data, scenario, variant_limits(variant), repeat, settings.timeout_s)
                samples.append(sample)
                print(f"{variant} {scenario.name} pass {repeat}: {sample['status']} "
                      f"{sample['elapsed_ms']:.0f} ms", file=sys.stderr, flush=True)
        return dict(measured_at=datetime.now(timezone.utc).isoformat(), runtime=_runtime_metadata(),
                    database=str(database), feature_identity=data.metadata.feature_identity,
                    heuristic_policy=data.heuristic_policy, variant=variant, limits=asdict(variant_limits(variant)),
                    cache_budget_bytes=settings.cache_bytes, startup_ms=startup_ms,
                    startup_phases_ms=startup_phases, scenarios=[s.model_dump(mode="json") for s in scenarios],
                    samples=samples, final_cache=_cache_state(data), peak_rss_bytes=_peak_rss_bytes(),
                    note="Fresh worker per area/variant; first sweep repeat=0. Serial edits with retained caches. "
                         "OS caches uncontrolled. Includes JSON serialization; excludes HTTP/browser. "
                         "Phase timers overlap and nest. Gaussian guidance and area retries are approximate; "
                         "larger-window controls provide sampled quality evidence, not an optimality guarantee.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--variant", choices=("square", "disk1", "disk1.1", "control"), required=True)
    parser.add_argument("--cache-mib", type=int, default=1024)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout-s", type=float, default=60)
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--environment-raster-bundle", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    scenarios = tuple(TypeAdapter(list[EditScenario]).validate_json(args.scenarios.read_text()))
    if args.repeats < 1 or args.cache_mib < 0 or not scenarios:
        parser.error("Require positive repeats, nonnegative cache size, and scenarios")
    report = measure_worker(args.database, scenarios, args.variant, EditBenchmarkSettings(
        cache_bytes=args.cache_mib * 1024**2, repeats=args.repeats, timeout_s=args.timeout_s,
        environment_path=args.environment, environment_raster_bundle=args.environment_raster_bundle))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
