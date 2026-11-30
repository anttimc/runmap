"""Compare approximate guidance on fixed legs and independently constructed loops."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import random
from time import perf_counter
from typing import TypedDict, Unpack
from unittest.mock import patch

from pydantic import TypeAdapter

from runmap.api.sqlite_data import SQLitePathData
from runmap.api.sqlite_runs import generate_database_run
from runmap.experiments.benchmark_routing_edits import EditScenario, _request, _runtime_metadata
from runmap.routing import numeric_planner
from runmap.routing.environment_costs import EnvironmentWeights
from runmap.routing.heuristic import HeuristicPolicy
from runmap.routing.numeric_search import LoadedNumericGraph, NumericEndpoint, NumericPath, NumericShapeCosts, numeric_shortest_path
from runmap.routing.types import EdgeProfile


class PathArguments(TypedDict, total=False):
    profile: EdgeProfile | None
    hill_weight: float
    shape: NumericShapeCosts | None
    deadline: float | None
    environment_weights: EnvironmentWeights
    signal_weight: float
    signal_arrival: tuple[int, float, float] | None
    heuristic_policy: HeuristicPolicy


def _path_measurement(path: NumericPath, elapsed_ms: float) -> dict[str, object]:
    return dict(cost=path.cost, length_m=float(path.components[:, 0].sum()),
                expanded=path.expanded_nodes, elapsed_ms=elapsed_ms,
                arc_ids=path.arc_ids.tolist())


def compare(database: Path, scenarios: tuple[EditScenario, ...], repeats: int,
            timeout_s: float, *, environment: Path | None = None,
            raster_bundle: Path | None = None) -> dict[str, object]:
    if repeats < 1 or not scenarios or timeout_s <= 0:
        raise ValueError('Specify scenarios, positive repeats, and a positive timeout')
    fixed_legs: list[dict[str, object]] = []
    loops: list[dict[str, object]] = []
    rng = random.Random(20261130)
    policies: list[HeuristicPolicy] = ['baseline', 'gaussian_approximate']
    with closing(SQLitePathData(database, heuristic_policy="baseline", environment_path=environment,
                                environment_raster_bundle=raster_bundle)) as data:
        if data.numeric is None:
            raise ValueError('Gaussian comparison requires numeric routing')

        def checked_path(graph: LoadedNumericGraph, start: NumericEndpoint, destination: NumericEndpoint,
                         **kwargs: Unpack[PathArguments]) -> NumericPath:
            # Untimed control supplies reuse/arrival inputs for later legs.
            control = numeric_shortest_path(graph, start, destination, **kwargs)
            samples: list[dict[str, object]] = []
            for repeat in range(repeats + 1):
                order = list(policies)
                rng.shuffle(order)
                for policy in order:
                    arguments = kwargs.copy()
                    arguments['heuristic_policy'] = policy
                    started = perf_counter()
                    path = numeric_shortest_path(graph, start, destination, **arguments)
                    row = _path_measurement(path, (perf_counter() - started) * 1000)
                    row.update(policy=policy, repeat=repeat)
                    samples.append(row)
            fixed_legs.append(dict(control_cost=control.cost, samples=samples))
            return control

        for scenario in scenarios:
            before = len(fixed_legs)
            with patch.object(numeric_planner, 'numeric_shortest_path', checked_path):
                response = generate_database_run(data, _request(data, scenario), timeout_s=timeout_s)
            for leg in fixed_legs[before:]:
                leg['scenario'] = scenario.name
                leg['request_status'] = response.status
            for repeat in range(repeats + 1):
                order = list(policies)
                rng.shuffle(order)
                for policy in order:
                    data.heuristic_policy = policy
                    started = perf_counter()
                    response = generate_database_run(data, _request(data, scenario), timeout_s=timeout_s)
                    elapsed = (perf_counter() - started) * 1000
                    loops.append(dict(scenario=scenario.name, policy=policy, repeat=repeat,
                        elapsed_ms=elapsed, status=response.status,
                        costs=[[leg.cost for leg in c.legs] for c in response.candidates],
                        expanded=sum(leg.expanded_nodes for c in response.candidates for leg in c.legs),
                        search=None if response.search is None else response.search.model_dump(mode='json')))
            data.heuristic_policy = 'baseline'
    return dict(measured_at=datetime.now(timezone.utc).isoformat(), runtime=_runtime_metadata(),
                database=str(database), seed=20261130, repeats=repeats,
                scenarios=[s.model_dump(mode='json') for s in scenarios],
                fixed_legs=fixed_legs, loops=loops,
                note='Exploratory warm-process comparison; repeat 0 is warmup. Fixed-leg inputs, graph, reuse and arrival are held constant. Fixed-leg comparisons share the request deadline. Full requests build independent loops and may visit different windows. Caches and OS cache are shared, order randomized; no deployment acceptance or universal quality bound.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('scenarios', type=Path)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--environment', type=Path)
    parser.add_argument('--environment-raster-bundle', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    scenarios = tuple(TypeAdapter(list[EditScenario]).validate_json(args.scenarios.read_text()))
    report = compare(args.database, scenarios, args.repeats, args.timeout,
                     environment=args.environment, raster_bundle=args.environment_raster_bundle)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    print(f'Wrote {args.report}')


if __name__ == '__main__':
    main()
