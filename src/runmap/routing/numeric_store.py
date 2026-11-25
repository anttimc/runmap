"""Retain validated native topology chunks for one opened artifact generation."""

from collections import OrderedDict
import sqlite3
from time import monotonic

from runmap import _routing_native
from runmap.paths.numeric_database import numeric_chunk_ids, read_numeric_payload
from runmap.routing.deadlines import check_deadline
from runmap.routing.chunk_loading import prepare_chunks
from runmap.routing.types import Bounds


class SharedGraphStore:
    """Coordinate chunk ownership under the numeric data owner's preparation lock."""

    def __init__(self, connection: sqlite3.Connection, cache_bytes: int, *, external_hills: bool = False) -> None:
        self.connection = connection
        self.external_hills = external_hills
        self.chunks: OrderedDict[int, _routing_native.NumericChunk] = OrderedDict()
        self.resident_bytes = 0
        self.resize(cache_bytes)

    def resize(self, cache_bytes: int) -> None:
        if cache_bytes < 0:
            raise ValueError("Shared graph cache bytes must be nonnegative")
        self.cache_bytes = cache_bytes
        self._evict(0)

    def _evict(self, incoming_bytes: int) -> None:
        while self.chunks and self.resident_bytes + incoming_bytes > self.cache_bytes:
            _, removed = self.chunks.popitem(last=False)
            self.resident_bytes -= removed.resident_bytes

    def load(self, bounds: Bounds, deadline: float | None, *,
             verify_checksums: bool = False) -> list[_routing_native.NumericChunk]:
        chunks: list[_routing_native.NumericChunk] = []

        def cached(number: int) -> _routing_native.NumericChunk | None:
            check_deadline(deadline)
            chunk = self.chunks.get(number)
            if chunk is not None and verify_checksums:
                self.resident_bytes -= self.chunks.pop(number).resident_bytes
                return None
            if chunk is not None:
                self.chunks.move_to_end(number)
            return chunk

        def read(number: int) -> bytes:
            check_deadline(deadline)
            return read_numeric_payload(self.connection, number, verify_checksums=verify_checksums).payload

        def prepare(payload: bytes) -> _routing_native.NumericChunk:
            check_deadline(deadline)
            return _routing_native.NumericChunk(
                payload, timeout_seconds=None if deadline is None else max(0.0, deadline - monotonic()),
                external_hills=self.external_hills)

        for number, chunk in prepare_chunks(numeric_chunk_ids(self.connection, bounds), cached, read, prepare):
            check_deadline(deadline)
            if number not in self.chunks and chunk.resident_bytes <= self.cache_bytes:
                self._evict(chunk.resident_bytes)
                self.chunks[number] = chunk
                self.resident_bytes += chunk.resident_bytes
            chunks.append(chunk)
        return chunks

    def clear(self) -> None:
        self.chunks.clear()
        self.resident_bytes = 0
