"""Retain validated native topology chunks for one opened artifact generation."""

from collections import OrderedDict
from dataclasses import dataclass
from collections.abc import Callable
import sqlite3
from _thread import RLock
from time import monotonic

from runmap import _routing_native
from runmap.paths.numeric_database import numeric_chunk_ids, read_numeric_payload
from runmap.routing.deadlines import check_deadline
from runmap.routing.chunk_loading import prepare_chunks
from runmap.routing.loading_coordinator import LoadCoordinator
from runmap.routing.artifact_readers import ArtifactReaders
from runmap.routing.types import Bounds


@dataclass(frozen=True)
class MergedConnections:
    native: _routing_native.NumericGraph
    chunks: tuple[tuple[int, _routing_native.NumericChunk], ...]
    size: int


class SharedGraphStore:
    """Share chunk loads and merged connections without serializing unrelated work."""

    def __init__(self, connection: sqlite3.Connection, cache_bytes: int, *, external_hills: bool = False,
                 connection_lock: RLock | None = None, cache_lock: RLock | None = None,
                 on_change: Callable[[], None] | None = None, readers: ArtifactReaders | None = None) -> None:
        self.connection = connection
        self.external_hills = external_hills
        self.chunks: OrderedDict[int, _routing_native.NumericChunk] = OrderedDict()
        self.indexes: OrderedDict[tuple[int, ...], MergedConnections] = OrderedDict()
        self.loads: LoadCoordinator[tuple[int, bool], _routing_native.NumericChunk] = LoadCoordinator(cache_lock)
        self.on_change = on_change or (lambda: None)
        self.merges: LoadCoordinator[tuple[int, ...], MergedConnections] = LoadCoordinator()
        self.connection_lock = connection_lock or RLock()
        self.concurrent_reads = connection_lock is not None
        self.readers = readers
        self.resident_bytes = 0
        self.resize(cache_bytes)

    def resize(self, cache_bytes: int) -> None:
        if cache_bytes < 0:
            raise ValueError("Shared graph cache bytes must be nonnegative")
        with self.loads.lock:
            self.cache_bytes = cache_bytes
            self._evict(0)

    def _evict(self, incoming_bytes: int) -> None:
        while self.indexes and self.resident_bytes + incoming_bytes > self.cache_bytes:
            _, removed = self.indexes.popitem(last=False)
            self.resident_bytes -= removed.size
        while self.chunks and self.resident_bytes + incoming_bytes > self.cache_bytes:
            _, removed = self.chunks.popitem(last=False)
            self.resident_bytes -= removed.resident_bytes

    def load(self, bounds: Bounds, deadline: float | None, *,
             verify_checksums: bool = False, circular: bool = False) -> list[_routing_native.NumericChunk]:
        chunks: list[_routing_native.NumericChunk] = []

        def cached(number: int) -> _routing_native.NumericChunk | None:
            check_deadline(deadline)
            with self.loads.lock:
                if verify_checksums:
                    return None
                chunk = self.chunks.get(number)
                if chunk is not None:
                    self.chunks.move_to_end(number)
                return chunk

        def prepare(number: int) -> _routing_native.NumericChunk:
            def produce() -> _routing_native.NumericChunk:
                if self.readers is None:
                    with self.connection_lock:
                        payload = read_numeric_payload(self.connection, number, verify_checksums=verify_checksums).payload
                else:
                    with self.readers.connection(deadline) as connection:
                        payload = read_numeric_payload(connection, number, verify_checksums=verify_checksums).payload
                check_deadline(deadline)
                return _routing_native.NumericChunk(payload,
                    timeout_seconds=None if deadline is None else max(0.0, deadline-monotonic()),
                    external_hills=self.external_hills)

            def retain(chunk: _routing_native.NumericChunk) -> None:
                if number in self.chunks:
                    self.resident_bytes -= self.chunks.pop(number).resident_bytes
                # Replacing an owner invalidates indexes retaining its old allocation.
                for key in tuple(self.indexes):
                    if number in key:
                        self.resident_bytes -= self.indexes.pop(key).size
                if chunk.resident_bytes <= self.cache_bytes:
                    self._evict(chunk.resident_bytes)
                    self.chunks[number] = chunk
                    self.resident_bytes += chunk.resident_bytes
                self.on_change()

            return self.loads.compute((number, verify_checksums), lambda: cached(number), produce, retain, deadline)

        with self.connection_lock:
            numbers = numeric_chunk_ids(self.connection, bounds, circular=circular)
        if not self.concurrent_reads:
            return [prepare(number) for number in numbers]
        for _, chunk in prepare_chunks(numbers, cached, lambda number: number, prepare):
            chunks.append(chunk)
        return chunks

    def graph(self, bounds: Bounds, chunks: list[_routing_native.NumericChunk], distance_scale: float,
              deadline: float | None, *, circular: bool = False) -> _routing_native.NumericGraph:
        with self.connection_lock:
            numbers = numeric_chunk_ids(self.connection, bounds, circular=circular)

        def cached() -> MergedConnections | None:
            with self.loads.lock:
                value = self.indexes.get(numbers)
                if value is not None:
                    self.indexes.move_to_end(numbers)
                return value

        def produce() -> MergedConnections:
            native = _routing_native.NumericGraph.from_chunks(chunks, bounds=bounds, distance_scale=distance_scale,
                timeout_seconds=None if deadline is None else max(0.0, deadline-monotonic()))
            return MergedConnections(native, tuple(zip(numbers, chunks)), native.index_bytes)

        def retain(value: MergedConnections) -> None:
            with self.loads.lock:
                if any(key in self.chunks and self.chunks[key] is not chunk for key, chunk in value.chunks):
                    return
                total = value.size + sum(chunk.resident_bytes for _, chunk in value.chunks)
                if total > self.cache_bytes:
                    return
                incoming = value.size + sum(chunk.resident_bytes for key, chunk in value.chunks if key not in self.chunks)
                if self.resident_bytes + incoming > self.cache_bytes:
                    return
                for key, chunk in value.chunks:
                    if key not in self.chunks:
                        self.chunks[key] = chunk
                        self.resident_bytes += chunk.resident_bytes
                self.indexes[numbers] = value
                self.resident_bytes += value.size
                self._evict(0)
                self.on_change()

        value = self.merges.compute(numbers, cached, produce, retain, deadline)
        return value.native.reselect(bounds, circular=circular,
            timeout_seconds=None if deadline is None else max(0.0, deadline-monotonic()))

    def clear(self) -> None:
        with self.loads.lock:
            self.indexes.clear()
            self.chunks.clear()
            self.resident_bytes = 0
