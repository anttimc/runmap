"""Connect prepared numeric graphs and directed search requests to the Rust library."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
import sqlite3
from time import monotonic, perf_counter

import numpy as np
from numpy.typing import NDArray

from runmap import _routing_native
from runmap.environment_fields import EnvironmentField, EnvironmentValues, EnvironmentSupport
from runmap.paths.database import NetworkMetadata, network_metadata
from runmap.paths.numeric_database import iter_numeric_payloads
from runmap.paths.numeric_database import numeric_chunk_ids
from runmap.routing.working_memory import WorkingLease
from runmap.paths.numeric_hills import read_hill_intervals
from runmap.paths.environment_join import read_environment_segments
from runmap.paths.signals import read_signals
from runmap.routing.environment_costs import EnvironmentWeights
from runmap.routing.heuristic import HeuristicPolicy
from runmap.routing.settings import resolve_shape_strengths
from runmap.routing.deadlines import check_deadline
from runmap.routing.run_types import RunSettings
from runmap.routing.profiles import exploration_profile
from runmap.routing.numeric_store import SharedGraphStore
from runmap.routing.types import Bounds, EdgeProfile


Point = tuple[float, float]
ShapeArguments = tuple[Point, Point, float, float, float, float, float, float, bool]


@dataclass(frozen=True)
class LoadedNumericGraph:
    native: _routing_native.NumericGraph
    metadata: NetworkMetadata
    bounds: Bounds
    chunk_count: int
    buffer_bytes: int
    payload_load_ms: float
    index_prepare_ms: float
    environment_bytes: int = 0
    signal_bytes: int = 0
    input_bytes: int = 0
    hill_intervals: Mapping[int, bytes] = field(default_factory=dict)
    chunk_ids: tuple[int, ...] = ()
    lease: WorkingLease | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class NumericEndpoint:
    node_id: int | None = None
    segment_id: int | None = None
    graph_offset_m: float = 0.0
    chainage_m: float | None = None
    point: Point | None = None


@dataclass(frozen=True)
class NumericShapeCosts:
    home: Point
    turnaround: Point
    settings: RunSettings
    penalize_right: bool
    used_segment_ids: tuple[int, ...] = ()
    used_spans: tuple[tuple[int, float, float], ...] = ()


@dataclass(frozen=True)
class NumericDistances:
    node_ids: NDArray[np.int64]
    values: NDArray[np.float64]
    frontier_node_ids: NDArray[np.int64]
    expanded_nodes: int
    start_node_id: int


@dataclass(frozen=True)
class NumericPath:
    cost: float | None
    expanded_nodes: int
    arc_ids: NDArray[np.int64]
    segment_ids: NDArray[np.int64]
    start_m: NDArray[np.float64]
    end_m: NDArray[np.float64]
    components: NDArray[np.float64]
    hill_features: NDArray[np.float64]
    environment_costs: dict[EnvironmentField, NDArray[np.float64]]
    environment_unknown_m: dict[EnvironmentField, NDArray[np.float64]]
    frontier_node_ids: NDArray[np.int64]
    start_node_id: int
    destination_node_id: int
    environment_prepared: bool = False
    signal_counts: NDArray[np.float64] | None = None
    signal_weight: float = 0.0


def _remaining(deadline: float | None) -> float | None:
    check_deadline(deadline)
    return None if deadline is None else max(0.0, deadline - monotonic())


def _attach_environment(native: _routing_native.NumericGraph, connection: sqlite3.Connection,
                        deadline: float | None) -> int:
    """Retain bounded intervals from an identity-validated join connection."""
    numbers = np.frombuffer(native.selected_segment_ids(), dtype="<i8").tolist()
    if set(native.environment_fields()) != set(EnvironmentField):
        raise ValueError("Python and native environment fields differ; rebuild the native extension")
    segments = read_environment_segments(connection, numbers, deadline=deadline)
    check_deadline(deadline)
    native.set_environment_intervals(list(segments.items()))
    check_deadline(deadline)
    # Two chainage values, named measurements/support, and the existing 16-byte allowance.
    interval_bytes = 8 * (2 + len(EnvironmentValues._fields) + len(EnvironmentSupport._fields)) + 16
    return sum(len(intervals) for intervals in segments.values()) * interval_bytes


def load_numeric_graph(connection: sqlite3.Connection, bounds: Bounds, *,
                       deadline: float | None = None, verify_checksums: bool = False,
                       environment_connection: sqlite3.Connection | None = None,
                       signal_connection: sqlite3.Connection | None = None,
                       chunk_store: SharedGraphStore | None = None,
                       hill_segments: tuple[int, ...] = (), circular: bool = False) -> LoadedNumericGraph:
    if chunk_store is not None:
        with chunk_store.connection_lock:
            metadata = network_metadata(connection)
            chunk_ids = numeric_chunk_ids(connection, bounds, circular=circular)
    else:
        metadata = network_metadata(connection)
        chunk_ids = numeric_chunk_ids(connection, bounds, circular=circular)
    started = perf_counter()
    if chunk_store is not None and chunk_store.connection is not connection:
        raise ValueError("Shared graph store belongs to a different artifact connection")
    payloads: list[bytes] = []
    chunks: list[_routing_native.NumericChunk] = []
    if chunk_store is None:
        for stored in iter_numeric_payloads(connection, bounds, verify_checksums=verify_checksums, circular=circular):
            check_deadline(deadline)
            payloads.append(stored.payload)
    else:
        chunks = chunk_store.load(bounds, deadline, verify_checksums=verify_checksums, circular=circular)
    payload_ms = (perf_counter()-started)*1000
    started = perf_counter()
    if chunk_store is None:
        native = _routing_native.NumericGraph(payloads, bounds=bounds, distance_scale=metadata.distance_scale,
                                              timeout_seconds=_remaining(deadline))
    else:
        native = chunk_store.graph(bounds, chunks, metadata.distance_scale, deadline, circular=circular)
    if circular and chunk_store is None:
        native = native.reselect(bounds, circular=True, timeout_seconds=_remaining(deadline))
    environment_bytes = 0
    if environment_connection is not None:
        environment_bytes = _attach_environment(native, environment_connection, deadline)
    signal_bytes = 0
    if signal_connection is not None:
        numbers = np.frombuffer(native.selected_segment_ids(), dtype="<i8").tolist()
        signals = read_signals(signal_connection, numbers, deadline=deadline)
        gates = [(g.segment, g.offset_m, g.unresolved, g.directions) for rows in signals.gates.values() for g in rows]
        turns = [(t.node, t.incoming, t.outgoing, t.unresolved) for t in signals.turns.values()]
        native.set_signals(gates, turns)
        signal_bytes = len(gates) * 64 + len(turns) * 96
        check_deadline(deadline)
    index_ms = (perf_counter()-started)*1000
    chunk_count = len(payloads) if chunk_store is None else len(chunks)
    buffer_bytes = sum(map(len, payloads)) if chunk_store is None else sum(c.payload_bytes for c in chunks)
    return LoadedNumericGraph(native, metadata, bounds, chunk_count, buffer_bytes, payload_ms, index_ms,
                              environment_bytes, signal_bytes, hill_intervals=legacy_hill_detail(connection, hill_segments),
                              chunk_ids=chunk_ids)


def legacy_hill_detail(connection: sqlite3.Connection, segments: tuple[int, ...]) -> dict[int, bytes]:
    """Adapt older artifacts without attaching cost inputs to endpoint locations."""
    return {segment: payload for segment in dict.fromkeys(segments)
            if (payload := read_hill_intervals(connection, segment)) is not None}


def _segment_endpoint(endpoint: NumericEndpoint) -> tuple[int, float, float | None] | None:
    if endpoint.segment_id is None:
        return None
    return endpoint.segment_id, endpoint.graph_offset_m, endpoint.chainage_m


def _profile_index(graph: LoadedNumericGraph, profile: EdgeProfile | None) -> int:
    profile = profile or exploration_profile(avoid_stairs=False)
    try:
        return graph.metadata.models.profiles.index(profile)
    except ValueError as error:
        raise ValueError("Native routing requires a persisted routing profile") from error


def numeric_distances(graph: LoadedNumericGraph, start: NumericEndpoint, maximum_m: float = math.inf, *,
                      profile: EdgeProfile | None = None, reverse: bool = False,
                      deadline: float | None = None) -> NumericDistances:
    nodes, values, frontier, expanded, start_id = graph.native.distances(
        start.node_id, start_segment=_segment_endpoint(start), profile=_profile_index(graph, profile),
        maximum=maximum_m, reverse=reverse, timeout_seconds=_remaining(deadline))
    return NumericDistances(np.frombuffer(nodes, dtype="<i8"), np.frombuffer(values, dtype="<f8"),
                            np.frombuffer(frontier, dtype="<i8"), expanded, start_id)


def _shape_arguments(shape: NumericShapeCosts | None) -> ShapeArguments | None:
    if shape is None:
        return None
    strengths = resolve_shape_strengths(shape.settings)
    separation = math.dist(shape.home, shape.turnaround)
    if not all(math.isfinite(v) for v in (*shape.home, *shape.turnaround)) or separation < 0.01:
        raise ValueError("Home and turnaround must be spatially distinct")
    if shape.settings.avoidance_ratio == 0:
        return None
    settings = shape.settings
    spacing = min(10.0, separation * min(settings.radius_ratio, settings.transition_ratio) / 4)
    return (shape.home, shape.turnaround, separation * settings.radius_ratio,
            separation * settings.transition_ratio, spacing,
            strengths.centre, strengths.side, strengths.reuse, shape.penalize_right)


def numeric_shortest_path(graph: LoadedNumericGraph, start: NumericEndpoint, destination: NumericEndpoint, *,
                          profile: EdgeProfile | None = None, hill_weight: float = 0.0,
                          shape: NumericShapeCosts | None = None, deadline: float | None = None,
                          environment_weights: EnvironmentWeights = EnvironmentWeights(),
                          heuristic_policy: HeuristicPolicy = "gaussian_approximate",
                          signal_weight: float = 0.0,
                          signal_arrival: tuple[int, float, float] | None = None) -> NumericPath:
    if hill_weight > 0 and graph.metadata.models.hill_model is None:
        raise ValueError("Hill features are unavailable")
    intervals = graph.hill_intervals if hill_weight > 0 else {}
    result = graph.native.shortest_path(start.node_id, destination.node_id,
        start_segment=_segment_endpoint(start), destination_segment=_segment_endpoint(destination),
        start_point=start.point, destination_point=destination.point,
        profile=_profile_index(graph, profile), hill_weight=hill_weight,
        environment_weights={field.value: getattr(environment_weights, field) for field in EnvironmentField},
        shape=_shape_arguments(shape), heuristic_policy=heuristic_policy,
        used_segments=() if shape is None else shape.used_segment_ids,
        used_spans=() if shape is None else shape.used_spans, hill_intervals=list(intervals.items()),
        signal_weight=signal_weight, signal_arrival=signal_arrival,
        timeout_seconds=_remaining(deadline))
    cost, expanded, arcs, segments, starts, ends, components, hills, environment, frontier, start_id, destination_id = result
    costs = {EnvironmentField(name): np.frombuffer(penalties, dtype="<f8")
             for name, (penalties, _) in environment.items()}
    unknown = {EnvironmentField(name): np.frombuffer(lengths, dtype="<f8")
               for name, (_, lengths) in environment.items()}
    return NumericPath(cost, expanded, np.frombuffer(arcs, dtype="<i8"), np.frombuffer(segments, dtype="<i8"),
                       np.frombuffer(starts, dtype="<f8"), np.frombuffer(ends, dtype="<f8"),
                       np.frombuffer(components, dtype="<f8").reshape(-1, 7)[:, :5],
                       np.frombuffer(hills, dtype="<f8").reshape(-1, 7),
                       costs, unknown,
                       np.frombuffer(frontier, dtype="<i8"), start_id, destination_id,
                       graph.native.environment_prepared,
                       np.frombuffer(components, dtype="<f8").reshape(-1, 7)[:, 5:] if signal_weight else None,
                       signal_weight)
