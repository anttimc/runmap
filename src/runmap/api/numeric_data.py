"""Manage numeric artifact access and reuse bounded native routing working sets."""

from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
import json
from pathlib import Path
from threading import RLock, Condition
from time import monotonic
import sqlite3
import struct

from runmap.paths.database import NetworkMetadata, network_metadata
from runmap.paths.exploration import Snap
from runmap.paths.numeric_database import open_numeric_database, numeric_chunk_ids
from runmap.paths.environment_join import open_environment_join
from runmap.paths.signals import open_signals
from runmap.paths.routing_inputs import open_routing_inputs
from runmap.routing.deadlines import check_deadline
from runmap.routing.geometry import projected_points
from runmap.routing.numeric_search import LoadedNumericGraph, NumericEndpoint, load_numeric_graph
from runmap.routing.numeric_store import SharedGraphStore
from runmap.routing.input_store import SharedInputStore
from runmap.routing.prepared_inputs import PreparedRoutingInputs, InputRequirements, endpoint_hill_detail
from runmap.routing.types import Bounds
from runmap.routing.working_memory import WorkingMemory, WorkingSetLimitError
from runmap.routing.artifact_readers import ArtifactReaders
from runmap.routing.loading_coordinator import LoadCoordinator

GraphKey = tuple[Bounds, bool, bool, bool, bool]
PreparationKey = tuple[tuple[int, ...], Bounds | None, bool, bool, bool, bool]
EstimateKey = tuple[tuple[int, ...], bool, bool, bool]


def graph_bytes(graph: LoadedNumericGraph) -> int:
    return graph.native.chunk_bytes + graph.native.index_bytes + graph.environment_bytes + graph.signal_bytes + graph.input_bytes


class NumericRoutingData:
    def __init__(self, path: Path, metadata: NetworkMetadata, cache_bytes: int = 1024**3, *,
                 environment_path: Path | None = None, raster_bundle: Path | None = None,
                 signal_path: Path | None = None, working_bytes: int = 8 * 1024**3) -> None:
        if cache_bytes < 0:
            raise ValueError("Numeric routing cache bytes must be nonnegative")
        self.working_memory = WorkingMemory(working_bytes)
        self.connection = open_numeric_database(path, check_same_thread=False)
        try:
            if network_metadata(self.connection) != metadata:
                raise ValueError("Numeric routing artifact does not match the path database; re-export it")
        except BaseException:
            self.connection.close()
            raise
        self.environment_connection: sqlite3.Connection | None = None
        self.signal_connection: sqlite3.Connection | None = None
        self.input_connection: sqlite3.Connection | None = None
        self.numeric_readers: ArtifactReaders | None = None
        self.input_readers: ArtifactReaders | None = None
        try:
            signal_path = signal_path or path.with_name("signals.sqlite")
            if signal_path.is_file():
                self.signal_connection = open_signals(signal_path, metadata, check_same_thread=False)
            if environment_path is not None:
                if raster_bundle is None:
                    raise ValueError("Environment routing requires a raster bundle")
                manifest = json.loads((raster_bundle / "manifest.json").read_text())
                self.environment_connection = open_environment_join(
                    environment_path, network_dataset_id=metadata.dataset_id,
                    network_feature_identity=metadata.feature_identity,
                    raster_dataset_id=manifest["dataset_id"],
                    raster_sha256=manifest["artifacts"][0]["sha256"])
            input_path = path.with_name("routing-inputs-v2.sqlite")
            if not input_path.is_file():
                input_path = path.with_name("routing-inputs-v1.sqlite")
            if input_path.is_file():
                self.input_connection = open_routing_inputs(input_path, self.connection,
                    self.environment_connection, self.signal_connection)
            if (self.connection.execute("PRAGMA user_version").fetchone()[0] == 3
                    and self.input_connection is None):
                raise ValueError("Topology-only routing requires matching packed inputs")
            self.numeric_readers = ArtifactReaders(path, self.connection)
            if self.input_connection is not None:
                self.input_readers = ArtifactReaders(input_path, self.input_connection)
        except BaseException:
            if self.numeric_readers is not None:
                self.numeric_readers.close()
            if self.input_readers is not None:
                self.input_readers.close()
            if self.input_connection is not None:
                self.input_connection.close()
            if self.signal_connection is not None:
                self.signal_connection.close()
            if self.environment_connection is not None:
                self.environment_connection.close()
            self.connection.close()
            raise
        self.lock = RLock()
        self.input_lock = RLock()
        self.lifecycle = Condition(self.lock)
        self.closed = False
        self.active = 0
        self.cache_bytes = cache_bytes
        self.resident_bytes = 0
        self.graphs: OrderedDict[tuple[Bounds, bool, bool, bool], tuple[LoadedNumericGraph, int]] = OrderedDict()
        self.preparations: LoadCoordinator[PreparationKey, LoadedNumericGraph] = LoadCoordinator(self.lock)
        self.estimates: OrderedDict[EstimateKey, tuple[int, int]] = OrderedDict()
        self.estimate_bytes = 0
        self.estimate_loads: LoadCoordinator[EstimateKey, int] = LoadCoordinator(self.lock)
        self.chunk_store = SharedGraphStore(self.connection, cache_bytes // 2,
                                            external_hills=self.input_connection is not None,
                                            connection_lock=self.lock, cache_lock=self.lock,
                                            on_change=lambda: self._evict_graphs(0), readers=self.numeric_readers)
        self.input_store = (SharedInputStore(self.connection, self.input_connection, cache_bytes // 2,
                            connection_lock=self.input_lock, numeric_lock=self.lock, cache_lock=self.lock,
                            on_change=lambda: self._evict_graphs(0), readers=self.input_readers)
                            if self.input_connection is not None else None)
        self.inputs = PreparedRoutingInputs(self.connection, self.environment_connection,
                                            self.signal_connection, self.input_connection)

    def prepare(self, bounds: Bounds, snaps: tuple[Snap, Snap], deadline: float, *,
                requirements: InputRequirements = InputRequirements(), circular: bool = False
                ) -> tuple[LoadedNumericGraph, NumericEndpoint, NumericEndpoint]:
        graph, endpoints = self._prepare(bounds, snaps, deadline, requirements=requirements, circular=circular)
        return graph, endpoints[0], endpoints[1]

    def prepare_start(self, bounds: Bounds, snap: Snap, deadline: float
                      ) -> tuple[LoadedNumericGraph, NumericEndpoint]:
        graph, endpoints = self._prepare(bounds, (snap,), deadline)
        return graph, endpoints[0]

    def _prepare(self, bounds: Bounds, snaps: tuple[Snap, ...], deadline: float, *,
                 requirements: InputRequirements = InputRequirements(), circular: bool = False
                 ) -> tuple[LoadedNumericGraph, tuple[NumericEndpoint, ...]]:
        with self._operation(deadline):
            return self._prepare_active(bounds, snaps, requirements, deadline, circular=circular)

    def _prepare_active(self, bounds: Bounds, snaps: tuple[Snap, ...], requirements: InputRequirements,
                        deadline: float, *, circular: bool = False) -> tuple[LoadedNumericGraph, tuple[NumericEndpoint, ...]]:
        key = (bounds, requirements.environment, requirements.signals,
               requirements.hills if self.input_store else False, circular)
        with self.lock:
            self._resize_estimates()
            self.chunk_store.resize(max(0, self.cache_bytes // 2 - self.estimate_bytes))
            if self.input_store is not None:
                self.input_store.resize(self.cache_bytes // 2)
            self._evict_graphs(0)
            endpoints = tuple(self._endpoint(snap) for snap in snaps)
            numbers = numeric_chunk_ids(self.connection, bounds, circular=circular)
            cached = self.graphs.get(key)
            if cached is not None:
                self.graphs.move_to_end(key)
            elif self.input_store is not None:
                cached = next((entry for candidate, entry in reversed(self.graphs.items())
                               if candidate[1:] == key[1:] and entry[0].chunk_ids == numbers), None)
        estimate = self._working_estimate(numbers, requirements, deadline)
        lease = self.working_memory.acquire(estimate, deadline)
        try:
            if cached is None:
                preparation_key = numbers, bounds if self.input_store is None else None, *key[1:]

                def retain(prepared: LoadedNumericGraph) -> None:
                    if graph_bytes(prepared) > estimate:
                        raise WorkingSetLimitError("Prepared routing data exceeds its admitted working-set estimate")
                    self._cache_graph((prepared.bounds, *key[1:]), prepared)

                graph = self.preparations.compute(preparation_key,
                    lambda: self._cached_preparation(key, numbers),
                    lambda: self._load_graph(bounds, requirements, deadline, circular=circular), retain, deadline)
            elif cached[0].bounds == bounds:
                graph = cached[0]
            else:
                graph = replace(cached[0], bounds=bounds,
                    native=cached[0].native.reselect(bounds, circular=circular, timeout_seconds=max(0, deadline-monotonic())))
            hill_detail = self._partial_hills(endpoints, requirements, deadline)
            if graph.bounds != bounds:
                graph = replace(graph, bounds=bounds,
                    native=graph.native.reselect(bounds, circular=circular, timeout_seconds=max(0, deadline-monotonic())))
            size = graph_bytes(graph)
            if size > estimate:
                raise WorkingSetLimitError("Prepared routing data exceeds its admitted working-set estimate")
            with self.lock:
                self._cache_graph(key, graph)
            return replace(graph, hill_intervals=hill_detail, lease=lease), endpoints
        except BaseException:
            lease.release()
            raise

    def _cached_preparation(self, key: GraphKey, numbers: tuple[int, ...]) -> LoadedNumericGraph | None:
        cached = self.graphs.get(key)
        if cached is not None:
            self.graphs.move_to_end(key)
            return cached[0]
        if self.input_store is not None:
            for candidate, entry in reversed(self.graphs.items()):
                if candidate[1:] == key[1:] and entry[0].chunk_ids == numbers:
                    self.graphs.move_to_end(candidate)
                    return entry[0]
        return None

    def _cache_graph(self, key: GraphKey, graph: LoadedNumericGraph) -> None:
        size = graph_bytes(graph)
        self._evict_graphs(size if key not in self.graphs else 0)
        if key not in self.graphs and size + self._shared_bytes() <= self.cache_bytes:
            self.graphs[key] = graph, size
            self.resident_bytes += size

    def _working_estimate(self, numbers: tuple[int, ...], requirements: InputRequirements,
                          deadline: float | None = None) -> int:
        key = numbers, requirements.hills, requirements.environment, requirements.signals

        def cached() -> int | None:
            entry = self.estimates.get(key)
            if entry is not None:
                self.estimates.move_to_end(key)
                return entry[0]
            return None

        def retain(size: int) -> None:
            cost = len(numbers) * 40 + 512
            limit = min(self.cache_bytes // 16, 4 * 1024**2)
            if cost <= limit:
                while self.estimates and self.estimate_bytes + cost > limit:
                    self.estimate_bytes -= self.estimates.popitem(last=False)[1][1]
                self.estimates[key] = size, cost
                self.estimate_bytes += cost
                self.chunk_store.resize(max(0, self.cache_bytes // 2 - self.estimate_bytes))
                self._evict_graphs(0)

        return self.estimate_loads.compute(key, cached,
            lambda: self._calculate_estimate(numbers, requirements, deadline), retain, deadline)

    def _resize_estimates(self) -> None:
        limit = min(self.cache_bytes // 16, 4 * 1024**2)
        while self.estimates and self.estimate_bytes > limit:
            self.estimate_bytes -= self.estimates.popitem(last=False)[1][1]

    def _calculate_estimate(self, numbers: tuple[int, ...], requirements: InputRequirements,
                            deadline: float | None = None) -> int:
        # Reserve above decoded data/index sizes before reading large payloads. Search
        # scratch and allocator overhead are allowances, not a process RSS guarantee.
        size = 1024**2
        segment_count = 0
        for number in numbers:
            check_deadline(deadline)
            with self.lock:
                row = self.connection.execute(
                    "SELECT byte_size FROM numeric_chunks WHERE number=?", (number,)).fetchone()
                if row is None:
                    raise ValueError("Numeric routing chunk is missing")
                byte_size = row[0]
                with self.connection.blobopen("numeric_chunks", "payload", number, readonly=True) as blob:
                    header = blob.read(64)
            if not isinstance(header, bytes) or len(header) != 64:
                raise ValueError("Invalid numeric chunk header")
            nodes, segments, arcs, _, _, _ = struct.unpack_from("<6Q", header, 16)
            segment_count += segments
            size += byte_size * 8 + nodes * 256 + segments * 512 + arcs * 128
        if self.input_connection is not None:
            channels = tuple(channel for channel, enabled in ((1, requirements.hills),
                (2, requirements.environment), (3, requirements.signals)) if enabled and channel in self.input_store.channels)
            with self.input_lock:
                version = self.input_connection.execute("PRAGMA user_version").fetchone()[0]
                for number in numbers:
                    for channel in channels:
                        check_deadline(deadline)
                        query = ("SELECT byte_size, substr(payload,1,16) FROM chunks WHERE number=? AND channel=?"
                                 if version == 2 else "SELECT byte_size, NULL FROM chunks WHERE number=? AND channel=?")
                        row = self.input_connection.execute(query, (number, channel)).fetchone()
                        if row is None:
                            raise ValueError("Routing input chunk is missing")
                        stored, header = row
                        if version == 2 and (not isinstance(header, bytes) or len(header) != 16):
                            raise ValueError("Invalid routing input header")
                        raw = struct.unpack_from("<Q", header, 8)[0] if version == 2 else stored
                        size += raw * 8 + stored
        # Legacy sidecars have larger Python allocation traffic than packed records.
        elif requirements.environment or requirements.signals:
            size += segment_count * ((2048 if requirements.environment else 0) + (512 if requirements.signals else 0))
        return size

    def _load_graph(self, bounds: Bounds, requirements: InputRequirements, deadline: float, *,
                    circular: bool = False) -> LoadedNumericGraph:
        legacy = self.input_store is None
        if legacy and (requirements.environment or requirements.signals):
            with self.input_lock:
                return load_numeric_graph(self.connection, bounds, deadline=deadline,
                    environment_connection=self.inputs.environment if requirements.environment else None,
                    signal_connection=self.inputs.signals if requirements.signals else None,
                    chunk_store=self.chunk_store, circular=circular)
        graph = load_numeric_graph(self.connection, bounds, deadline=deadline,
            chunk_store=self.chunk_store, circular=circular)
        if self.input_store is not None:
            chunks = self.input_store.load(bounds, requirements, deadline, circular=circular)
            if chunks:
                graph.native.set_input_chunks(chunks, timeout_seconds=max(0.0, deadline-monotonic()), full_chunks=True)
                graph = replace(graph, input_bytes=graph.native.input_bytes)
        return graph

    @contextmanager
    def _operation(self, deadline: float | None) -> Iterator[None]:
        with self.lifecycle:
            if self.closed:
                raise RuntimeError("Numeric routing data is closed")
            check_deadline(deadline)
            self.active += 1
        try:
            yield
        finally:
            with self.lifecycle:
                self.active -= 1
                self.lifecycle.notify_all()

    def _evict_graphs(self, incoming_bytes: int) -> None:
        graph_budget = self.cache_bytes - self._shared_bytes()
        while self.graphs and self.resident_bytes + incoming_bytes > graph_budget:
            _, (_, removed) = self.graphs.popitem(last=False)
            self.resident_bytes -= removed

    def _shared_bytes(self) -> int:
        return self.estimate_bytes + self.chunk_store.resident_bytes + (self.input_store.resident_bytes if self.input_store else 0)

    def _partial_hills(self, endpoints: tuple[NumericEndpoint, ...],
                       requirements: InputRequirements, deadline: float) -> dict[int, bytes]:
        if not requirements.hills:
            return {}
        segments = tuple(endpoint.segment_id for endpoint in endpoints if endpoint.segment_id is not None)
        if self.input_store is not None:
            return self.input_store.partial_hills(segments, deadline)
        return {endpoint.segment_id: payload for endpoint in endpoints
                if endpoint.segment_id is not None
                and (payload := endpoint_hill_detail(self.inputs, endpoint.segment_id)) is not None}

    @contextmanager
    def input_access(self, deadline: float | None) -> Iterator[PreparedRoutingInputs]:
        with self._operation(deadline):
            if deadline is None:
                acquired = self.input_lock.acquire()
            else:
                acquired = self.input_lock.acquire(timeout=max(0, deadline-monotonic()))
            if not acquired:
                raise TimeoutError("Prepared routing inputs deadline")
            try:
                check_deadline(deadline)
                yield self.inputs
            finally:
                self.input_lock.release()

    def _endpoint(self, snap: Snap) -> NumericEndpoint:
        row = self.connection.execute(
            "SELECT number FROM identities WHERE kind='segment' AND external_id=?", (snap.segment_id,)).fetchone()
        if row is None:
            raise ValueError("Snapped segment is missing from numeric artifact")
        return NumericEndpoint(segment_id=row[0], graph_offset_m=snap.graph_offset_m, chainage_m=snap.chainage_m,
                               point=projected_points([[snap.longitude, snap.latitude]])[0])

    def close(self) -> None:
        with self.lifecycle:
            if self.closed:
                return
            self.closed = True
            while self.active:
                self.lifecycle.wait(.05)
            self.graphs.clear()
            self.estimates.clear()
            self.estimate_bytes = 0
            self.resident_bytes = 0
            self.chunk_store.clear()
            if self.input_store is not None:
                self.input_store.clear()
            if self.numeric_readers is not None:
                self.numeric_readers.close()
            if self.input_readers is not None:
                self.input_readers.close()
            if self.input_connection is not None:
                self.input_connection.close()
            self.connection.close()
            if self.environment_connection is not None:
                self.environment_connection.close()
            if self.signal_connection is not None:
                self.signal_connection.close()
