"""Bounded native run planning with explicit reference dispatch when numeric routing is absent."""

import math
from dataclasses import dataclass
from time import monotonic

from fastapi import HTTPException

from runmap.api import runs
from runmap.api.numeric_runs import (RouteSegments, complete_route_inputs, load_route_segments,
                                    render_numeric_result, route_boundary_points, route_near_boundary)
from runmap.api.runs import (
    CostConfigurationResponse,
    RunRequest,
    RunResponse,
    RunSearchAttempt,
    RunSearchMetadata,
)
from runmap.api.sqlite_data import SQLitePathData
from runmap.api.sqlite_paths import database_snap
from runmap.paths.coverage import near_coverage_boundary
from runmap.paths.database import count_network_segments
from runmap.paths.exploration import Snap
from runmap.routing.cost_settings import prepared_preference_capabilities, resolve_prepared_preferences
from runmap.routing.cost_types import PreferenceSettings
from runmap.routing.deadlines import check_deadline
from runmap.routing.working_memory import WorkingSetLimitError
from runmap.routing.geometry import projected_points
from runmap.routing.numeric_planner import NumericRunResult, numeric_plan_run
from runmap.routing.numeric_search import LoadedNumericGraph
from runmap.routing.prepared_inputs import search_input_requirements
from runmap.routing.profiles import exploration_profile
from runmap.routing.run_types import RunSettings
from runmap.routing.settings import effective_run_settings, resolve_shape_strengths
from runmap.routing.search_region import expand_disk
from runmap.routing.types import Bounds


@dataclass(frozen=True)
class RunAreaLimits:
    max_area_km2: float = 2500
    max_segments: int = 650000
    max_retries: int = 5
    minimum_dimension_m: float = 1000
    boundary_margin_m: float = 100
    circular: bool = False
    initial_distance_factor: float = 1.5


def default_run_limits(*, numeric: bool) -> RunAreaLimits:
    """Use circular native loading while preserving the reference fallback."""
    return RunAreaLimits(circular=numeric, initial_distance_factor=2.2 if numeric else 1.5)


def validate_run_limits(limits: RunAreaLimits) -> None:
    if (not all(math.isfinite(value) and value > 0 for value in (
            limits.max_area_km2, limits.minimum_dimension_m, limits.boundary_margin_m, limits.initial_distance_factor))
            or limits.max_segments <= 0 or limits.max_retries < 0):
        raise ValueError("Invalid run planning area limits")


def generate_database_run(data: SQLitePathData, options: RunRequest, timeout_s: float = 15,
                            limits: RunAreaLimits | None = None) -> RunResponse:
    if limits is None:
        limits = default_run_limits(numeric=data.numeric is not None)
    validate_run_limits(limits)
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("Run deadline must be positive and finite")
    if not runs.RUN_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Run planner is busy; try again shortly")
    try:
        return _generate_run(data, options, monotonic(), timeout_s, limits)
    finally:
        runs.RUN_SLOTS.release()


def _generate_run(data: SQLitePathData, options: RunRequest, started: float,
                   timeout_s: float, limits: RunAreaLimits) -> RunResponse:
    deadline = started + timeout_s
    settings = effective_run_settings(RunSettings(**options.settings.model_dump()), options.mode)
    preferences = PreferenceSettings(**options.preferences.model_dump())
    capabilities = prepared_preference_capabilities(data.metadata.models.hill_model, data.metadata.hill_valid_fraction,
        environment=data.numeric is not None and data.numeric.environment_connection is not None,
        signals=data.signal_connection is not None)
    response = RunResponse(dataset_id=data.dataset_id, mode=options.mode, status="no_eligible_snap", search=RunSearchMetadata(),
        cost_model=CostConfigurationResponse(shape_settings=options.settings.model_copy(update={"avoidance_ratio": settings.avoidance_ratio}),
            shape_strengths=resolve_shape_strengths(settings),
            preferences=resolve_prepared_preferences(preferences, capabilities), capabilities=capabilities,
            hill_model=data.metadata.models.hill_model))
    try:
        response.home = _snap(data, options, True, deadline)
        response.turnaround = _snap(data, options, False, deadline)
        if response.home is None or response.turnaround is None:
            response.elapsed_s = monotonic() - started
            return response
        points = projected_points([[snap.longitude, snap.latitude] for snap in (response.home, response.turnaround)])
        bounds = initial_run_bounds(points, limits.minimum_dimension_m, limits.initial_distance_factor)
        if data.numeric is not None:
            planner = _plan_numeric_windows
        else:
            if limits.circular:
                raise ValueError("Circular run windows require numeric routing")
            from runmap.routing_reference.sqlite_runs import _plan_windows

            planner = _plan_windows
        return planner(data, options, response, settings, preferences, bounds, started, deadline, limits)
    except WorkingSetLimitError:
        response.status = "area_limited"
        response.outcomes = ["area_limited"]
        response.elapsed_s = monotonic() - started
        if response.search is not None:
            response.search.area_limited_reason = "working_memory"
            if response.search.attempts:
                response.search.attempts[-1].reason = "working_memory"
        response.coverage_note = "Planning reached the configured working-memory limit. Try closer endpoints."
        return response
    except TimeoutError:
        if response.search and response.search.attempts:
            response.search.attempts[-1].reason = "deadline"
        return response.model_copy(update={"status": "deadline", "elapsed_s": monotonic() - started})


def _snap(data: SQLitePathData, options: RunRequest, home: bool, deadline: float) -> Snap | None:
    endpoint = options.home if home else options.turnaround
    result = database_snap(data, endpoint.longitude, endpoint.latitude, options.surface,
                           options.avoid_stairs, options.radius_m, endpoint.segment_id, deadline=deadline)
    return Snap(**result["snap"]) if result["snap"] is not None else None


def initial_run_bounds(points: list[tuple[float, float]], minimum_dimension_m: float,
                       distance_factor: float = 1.5) -> Bounds:
    """Center a metric window on the snapped endpoints."""
    xs, ys = zip(*points)
    x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    half_side = max(math.hypot(max(xs) - min(xs), max(ys) - min(ys)) * distance_factor,
                    minimum_dimension_m) / 2
    return x - half_side, y - half_side, x + half_side, y + half_side


def _area_exceeded(bounds: Bounds, maximum_km2: float, *, circular: bool = False) -> bool:
    area = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])
    return area * (math.pi / 4 if circular else 1) > maximum_km2 * 1e6


def _area_limited(response: RunResponse, reason: str, attempt: RunSearchAttempt, started: float) -> RunResponse:
    assert response.search is not None
    attempt.reason = reason
    response.search.area_limited_reason = reason
    response.status = "area_limited"
    response.outcomes = ["area_limited"]
    response.elapsed_s = monotonic() - started
    response.coverage_note = "Planning reached its loaded-area limits. Try closer endpoints or increase the configured planning limits."
    return response


def _complete_numeric_inputs(data: SQLitePathData, result: NumericRunResult, segments: RouteSegments,
                              deadline: float | None) -> NumericRunResult:
    assert data.numeric is not None
    if (data.numeric.inputs.environment is None
            or not any(not path.environment_prepared for candidate in result.candidates for path in candidate.legs)):
        return result
    with data.numeric.input_access(deadline) as inputs:
        return complete_route_inputs(result, segments, inputs, deadline)


def _expanded_numeric_bounds(graph: LoadedNumericGraph, result: NumericRunResult, segments: RouteSegments,
                              snaps: tuple[Snap, Snap], bounds: Bounds, margin: float, *,
                              circular: bool) -> Bounds:
    if circular:
        points = graph.native.node_points([int(n) for n in result.frontier_node_ids])
        if not points:
            points = sorted(set(route_boundary_points(segments, result, snaps, bounds, margin, circular=True)))
        return expand_disk(bounds, points)
    west, south, east, north = bounds
    dx, dy = (east-west)/2, (north-south)/2
    return west-dx, south-dy, east+dx, north+dy


def _plan_numeric_windows(data: SQLitePathData, options: RunRequest, response: RunResponse, settings: RunSettings,
                          preferences: PreferenceSettings, bounds: Bounds, started: float, deadline: float,
                          limits: RunAreaLimits) -> RunResponse:
    assert data.numeric is not None and response.home is not None and response.turnaround is not None
    assert response.search is not None
    snaps = response.home, response.turnaround
    requirements = search_input_requirements(preferences)
    points = projected_points([[s.longitude, s.latitude] for s in snaps])
    for retry in range(limits.max_retries + 1):
        check_deadline(deadline)
        attempt = RunSearchAttempt(bounds_epsg3067=bounds, circular=limits.circular)
        response.search.attempts.append(attempt)
        response.search.retries = retry
        if _area_exceeded(bounds, limits.max_area_km2, circular=limits.circular):
            return _area_limited(response, "maximum_area", attempt, started)
        west, south, east, north = bounds
        with data.pool.connection(deadline=deadline) as connection:
            count = count_network_segments(connection, bounds, limit=limits.max_segments+1, circular=limits.circular)
        attempt.segments = count
        if count > limits.max_segments:
            return _area_limited(response, "maximum_segments", attempt, started)
        graph, home, turnaround = data.numeric.prepare(bounds, snaps, deadline, requirements=requirements, circular=limits.circular)
        attempt.nodes = graph.native.node_count
        result = numeric_plan_run(graph, home, turnaround, points[0], points[1], settings,
            profile=exploration_profile(options.surface, options.avoid_stairs), preferences=preferences,
            heuristic_policy=data.heuristic_policy, deadline=deadline, mode=options.mode)
        expired = "deadline" in result.outcomes
        with data.pool.connection(deadline=None if expired else deadline) as connection:
            segments = load_route_segments(connection, result, None if expired else deadline)
        attempt.reached_frontier = bool(len(result.frontier_node_ids))
        attempt.source_coverage_limited = (any(near_coverage_boundary(data.coverage, s["geometry"])
            for s in segments.records.values()) or near_coverage_boundary(data.coverage,
                [[s.longitude, s.latitude] for s in snaps]))
        if expired:
            attempt.reason = "deadline"
            result = _complete_numeric_inputs(data, result, segments, None)
            return render_numeric_result(response, result, segments, started, hills=preferences.hills != "off")
        check_deadline(deadline)
        margin = max(limits.boundary_margin_m, min(east-west, north-south)*.05)
        attempt.near_boundary = route_near_boundary(segments, result, snaps, bounds, margin, circular=limits.circular)
        reason = "unloaded_connections" if attempt.reached_frontier else ("near_boundary" if attempt.near_boundary else None)
        if reason is None and len(result.candidates) < len(result.outcomes) and graph.native.has_frontier:
            reason = "no_route"
        if reason is None:
            if attempt.source_coverage_limited:
                response.coverage_note = "Routes approach prepared source coverage edges; missing source connections may affect the result."
            result = _complete_numeric_inputs(data, result, segments, deadline)
            return render_numeric_result(response, result, segments, started,
                hills=preferences.hills != "off", deadline=deadline)
        attempt.reason = reason
        if retry == limits.max_retries:
            return _area_limited(response, reason, attempt, started)
        bounds = _expanded_numeric_bounds(graph, result, segments, snaps, bounds, margin,
                                          circular=limits.circular)
        del graph, result, segments
    raise AssertionError("Run planning retry loop did not run")
