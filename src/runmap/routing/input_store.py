"""Retain immutable native input chunks within one validated artifact generation."""

from collections import OrderedDict
from collections.abc import Callable
import sqlite3
from _thread import RLock
from time import monotonic

from runmap import _routing_native
from runmap.paths.numeric_database import numeric_chunk_ids
from runmap.paths.routing_inputs import input_channels, read_input_payload, read_hill_payload
from runmap.routing.deadlines import check_deadline
from runmap.routing.chunk_loading import prepare_chunks
from runmap.routing.loading_coordinator import LoadCoordinator
from runmap.routing.artifact_readers import ArtifactReaders
from runmap.routing.prepared_inputs import InputRequirements
from runmap.routing.types import Bounds


class SharedInputStore:
    """Coalesce identical channel loads while decoding unrelated chunks concurrently."""

    def __init__(self, numeric: sqlite3.Connection, connection: sqlite3.Connection, cache_bytes: int, *,
                 connection_lock: RLock | None = None, numeric_lock: RLock | None = None,
                 cache_lock: RLock | None = None, on_change: Callable[[], None] | None = None,
                 readers: ArtifactReaders | None = None) -> None:
        self.numeric = numeric
        self.connection = connection
        self.channels = input_channels(connection)
        self.chunks: OrderedDict[tuple[int, int], _routing_native.RoutingInputChunk] = OrderedDict()
        self.hill_details: OrderedDict[int, bytes] = OrderedDict()
        self.loads: LoadCoordinator[tuple[int, int], _routing_native.RoutingInputChunk] = LoadCoordinator(cache_lock)
        self.on_change = on_change or (lambda: None)
        self.details: LoadCoordinator[int, bytes] = LoadCoordinator()
        self.connection_lock = connection_lock or RLock()
        self.numeric_lock = numeric_lock or RLock()
        self.concurrent_reads = connection_lock is not None
        self.readers = readers
        self.resident_bytes = 0
        self.resize(cache_bytes)

    def resize(self, cache_bytes: int) -> None:
        if cache_bytes < 0:
            raise ValueError("Shared input cache bytes must be nonnegative")
        with self.loads.lock:
            self.cache_bytes = cache_bytes
            self._evict(0)

    def _evict(self, incoming_bytes: int) -> None:
        while self.chunks and self.resident_bytes + incoming_bytes > self.cache_bytes:
            _, removed = self.chunks.popitem(last=False)
            self.resident_bytes -= removed.resident_bytes
        while self.hill_details and self.resident_bytes + incoming_bytes > self.cache_bytes:
            _, payload = self.hill_details.popitem(last=False)
            self.resident_bytes -= len(payload) + 128

    def partial_hills(self, segments: tuple[int, ...], deadline: float | None) -> dict[int, bytes]:
        result: dict[int, bytes] = {}
        for segment in dict.fromkeys(segments):
            def cached() -> bytes | None:
                with self.loads.lock:
                    payload = self.hill_details.get(segment)
                    if payload is not None:
                        self.hill_details.move_to_end(segment)
                    return payload

            def produce() -> bytes:
                if self.readers is not None:
                    with self.readers.connection(deadline) as connection:
                        return read_hill_payload(connection, segment)
                with self.connection_lock:
                    return read_hill_payload(self.connection, segment)

            def retain(payload: bytes) -> None:
                size = len(payload) + 128
                with self.loads.lock:
                    if size <= self.cache_bytes:
                        self._evict(size)
                        self.hill_details[segment] = payload
                        self.resident_bytes += size
                    self.on_change()

            result[segment] = self.details.compute(segment, cached, produce, retain, deadline)
        return result

    def load(self, bounds: Bounds, requirements: InputRequirements,
             deadline: float | None, *, circular: bool = False) -> list[_routing_native.RoutingInputChunk]:
        requested = tuple(channel for channel, enabled in (
            (1, requirements.hills), (2, requirements.environment), (3, requirements.signals))
            if enabled and channel in self.channels)
        result: list[_routing_native.RoutingInputChunk] = []
        if not requested:
            return result
        with self.numeric_lock:
            numbers = numeric_chunk_ids(self.numeric, bounds, circular=circular)
        keys = tuple((number, channel) for number in numbers for channel in requested)

        def cached(key: tuple[int, int]) -> _routing_native.RoutingInputChunk | None:
            check_deadline(deadline)
            with self.loads.lock:
                chunk = self.chunks.get(key)
                if chunk is not None:
                    self.chunks.move_to_end(key)
                return chunk

        def prepare(key: tuple[int, int]) -> _routing_native.RoutingInputChunk:
            def produce() -> _routing_native.RoutingInputChunk:
                if self.readers is None:
                    with self.connection_lock:
                        payload = read_input_payload(self.connection, *key)
                else:
                    with self.readers.connection(deadline) as connection:
                        payload = read_input_payload(connection, *key)
                check_deadline(deadline)
                return _routing_native.RoutingInputChunk(payload,
                    timeout_seconds=None if deadline is None else max(0.0, deadline-monotonic()))

            def retain(chunk: _routing_native.RoutingInputChunk) -> None:
                if chunk.resident_bytes <= self.cache_bytes:
                    self._evict(chunk.resident_bytes)
                    self.chunks[key] = chunk
                    self.resident_bytes += chunk.resident_bytes
                self.on_change()

            return self.loads.compute(key, lambda: cached(key), produce, retain, deadline)

        if not self.concurrent_reads:
            return [prepare(key) for key in keys]
        for _, chunk in prepare_chunks(keys, cached, lambda key: key, prepare):
            result.append(chunk)
        return result

    def clear(self) -> None:
        with self.loads.lock:
            self.chunks.clear()
            self.hill_details.clear()
            self.resident_bytes = 0
