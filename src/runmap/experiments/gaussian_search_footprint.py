"""Capture diagnostic native search footprints for complete benchmark loop requests."""

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Unpack
from unittest.mock import patch

from pydantic import TypeAdapter

from runmap import _routing_native
from runmap.api.runs import RunResponse
from runmap.api.sqlite_data import SQLitePathData
from runmap.api.sqlite_runs import generate_database_run
from runmap.experiments.benchmark_gaussian import PathArguments
from runmap.experiments.benchmark_routing_edits import EditScenario, _request, _runtime_metadata
from runmap.routing import numeric_planner
from runmap.routing.heuristic import HeuristicPolicy
from runmap.routing.numeric_search import LoadedNumericGraph, NumericEndpoint, NumericPath, numeric_shortest_path
from runmap.routing.types import Bounds


@dataclass(frozen=True)
class LegTrace:
    bounds: Bounds
    segments: tuple[int, ...]
    expanded: int
    frontier: tuple[int, ...]
    route_segments: tuple[int, ...]
    cost: float | None


@dataclass(frozen=True)
class PolicyTrace:
    policy: HeuristicPolicy
    legs: tuple[LegTrace, ...]
    response: RunResponse


@dataclass(frozen=True)
class FootprintCase:
    scenario: EditScenario
    traces: tuple[PolicyTrace, PolicyTrace]


def capture(data: SQLitePathData, scenario: EditScenario, policy: HeuristicPolicy) -> PolicyTrace:
    legs: list[LegTrace] = []
    data.heuristic_policy = policy

    def traced_path(graph: LoadedNumericGraph, start: NumericEndpoint, destination: NumericEndpoint,
                    **kwargs: Unpack[PathArguments]) -> NumericPath:
        _routing_native.search_trace_begin()
        try:
            path = numeric_shortest_path(graph, start, destination, **kwargs)
        finally:
            segments = _routing_native.search_trace_finish()
        legs.append(LegTrace(graph.bounds, tuple(segments), path.expanded_nodes,
            tuple(int(n) for n in path.frontier_node_ids), tuple(int(s) for s in path.segment_ids), path.cost))
        return path

    with patch.object(numeric_planner, 'numeric_shortest_path', traced_path):
        response = generate_database_run(data, _request(data, scenario), timeout_s=120)
    if response.status != 'complete':
        raise ValueError(f'{scenario.name}/{policy}: {response.status}; footprint is incomplete')
    if response.search is None or len({leg.bounds for leg in legs}) != len(response.search.attempts):
        raise AssertionError('Captured graph windows do not match reported attempts')
    return PolicyTrace(policy, tuple(legs), response)


def segment_set(trace: PolicyTrace, initial: bool) -> set[int]:
    bounds = trace.legs[0].bounds
    return {segment for leg in trace.legs if not initial or leg.bounds == bounds for segment in leg.segments}


def serialize_trace(trace: PolicyTrace) -> dict[str, object]:
    return dict(policy=trace.policy, legs=[asdict(leg) for leg in trace.legs],
                response=trace.response.model_dump(mode='json'))


def replot(database: Path, output: Path) -> None:
    """Render captured searches again without repeating native requests."""
    from runmap.paths.database import open_network_database
    from runmap.experiments.gaussian_search_footprint_plots import load_geometry, plot_footprints

    report = json.loads((output / 'traces.json').read_text())
    cases = TypeAdapter(list[FootprintCase]).validate_python(report['cases'])
    with closing(open_network_database(database)) as connection:
        for case in cases:
            ids = segment_set(case.traces[0], False) | segment_set(case.traces[1], False)
            geometry = load_geometry(connection, ids)
            plot_footprints(case.scenario.name, case.traces, geometry, output)
            plot_footprints(case.scenario.name, case.traces, geometry, output, initial_only=True)
            print(f'Rendered {case.scenario.name}', flush=True)


def run(database: Path, scenarios: tuple[EditScenario, ...], output: Path,
        environment: Path | None, raster_bundle: Path | None) -> None:
    from runmap.experiments.gaussian_search_footprint_plots import load_geometry, plot_footprints

    if not hasattr(_routing_native, 'search_trace_begin'):
        raise ValueError('Rebuild native extension with features python,pyo3/extension-module,search-tracing')
    output.mkdir(parents=True, exist_ok=True)
    reports: list[dict[str, object]] = []
    with closing(SQLitePathData(database, environment_path=environment,
                                environment_raster_bundle=raster_bundle)) as data:
        if data.numeric is None:
            raise ValueError('Footprints require numeric routing')
        for scenario in scenarios:
            traces = (capture(data, scenario, 'baseline'), capture(data, scenario, 'gaussian_approximate'))
            ids = segment_set(traces[0], False) | segment_set(traces[1], False)
            with data.pool.connection() as connection:
                geometry = load_geometry(connection, ids)
            plot_footprints(scenario.name, traces, geometry, output)
            plot_footprints(scenario.name, traces, geometry, output, initial_only=True)
            row = dict(scenario=scenario.model_dump(mode='json'), traces=[serialize_trace(t) for t in traces])
            reports.append(row)
            print(f'{scenario.name}: ' + ', '.join(f'{t.policy}: {len(segment_set(t, False)):,} segments, '
                  f'{len(t.response.search.attempts)} areas' for t in traces if t.response.search), flush=True)
    report = dict(runtime=_runtime_metadata(), database=str(database), cases=reports,
        definition='Unique physical segments considered for relaxation from expanded states, including candidates skipped before cost evaluation. Full segment geometry is drawn even for partial endpoint edges. Both loop candidates and both legs are combined; directions and repeat visits are collapsed. Diagnostic capture changes timing; no timing conclusions from this run.')
    (output / 'traces.json').write_text(json.dumps(report, indent=2) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('scenarios', type=Path)
    parser.add_argument('--cases', nargs='+', default=['helsinki_shaped', 'helsinki_hills', 'helsinki_mixed'])
    parser.add_argument('--environment', type=Path)
    parser.add_argument('--environment-raster-bundle', type=Path)
    parser.add_argument('--output', type=Path, default=Path('artifacts/gaussian-search-footprints'))
    parser.add_argument('--replot', action='store_true', help='Render saved traces without running searches')
    args = parser.parse_args()
    all_scenarios = TypeAdapter(list[EditScenario]).validate_json(args.scenarios.read_text())
    scenarios = tuple(s for s in all_scenarios if s.name in args.cases)
    if {s.name for s in scenarios} != set(args.cases):
        raise ValueError('Requested case is missing from the scenario file')
    if args.replot:
        replot(args.database, args.output)
    else:
        run(args.database, scenarios, args.output, args.environment, args.environment_raster_bundle)


if __name__ == '__main__':
    main()
