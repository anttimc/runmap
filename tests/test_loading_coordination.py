"""Concurrent loading preserves leases, independent deadlines, and reusable indexes."""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
import gc
import struct
from threading import Barrier, Event
from time import monotonic
import unittest
from typing import TypeVar
from unittest.mock import patch

from runmap import _routing_native
from runmap.api.numeric_data import NumericRoutingData
from runmap.paths.database import export_network_database, network_metadata, open_network_database
from runmap.paths.numeric_database import export_numeric_database, open_numeric_database
from runmap.routing.cancellation import cancellation_scope, check_cancelled
from runmap.routing.loading_coordinator import LoadCoordinator, wait_for_load
from runmap.routing.numeric_search import load_numeric_graph, numeric_distances, NumericEndpoint
from runmap.routing.numeric_store import SharedGraphStore
from runmap.routing.working_memory import WorkingMemory, WorkingSetLimitError
import test_numeric_store
from test_numeric_store import SMALL, EXPANDED

Value = TypeVar("Value")


class LoadingCoordinationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = test_numeric_store.SharedGraphStoreTests("test_overlapping_windows_load_and_prepare_only_missing_chunks")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        with closing(open_network_database(self.fixture.reference)) as connection:
            metadata = network_metadata(connection)
        self.data = NumericRoutingData(self.fixture.numeric, metadata)
        self.addCleanup(self.data.close)

    def test_unrelated_preparations_reach_native_validation_concurrently(self) -> None:
        barrier = Barrier(2)
        original = _routing_native.NumericChunk

        def prepare(payload: bytes, *, timeout_seconds: float | None = None, external_hills: bool = False) -> _routing_native.NumericChunk:
            barrier.wait(2)
            return original(payload, timeout_seconds=timeout_seconds, external_hills=external_hills)

        with patch("runmap.routing.numeric_store._routing_native.NumericChunk", side_effect=prepare), \
                ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(self.data.prepare_start, bounds, self.fixture.snap, monotonic()+5)
                       for bounds in (SMALL, (375140, 6674990, 375160, 6675010))]
            graphs = [future.result()[0] for future in futures]
        self.assertEqual([graph.chunk_count for graph in graphs], [1, 1])
        self.assertLessEqual(self.data.resident_bytes + self.data._shared_bytes(), self.data.cache_bytes)

    def test_related_preparations_share_one_chunk_read_and_validation(self) -> None:
        started, follower, release = Event(), Event(), Event()
        original = _routing_native.NumericChunk

        def prepare(payload: bytes, *, timeout_seconds: float | None = None, external_hills: bool = False) -> _routing_native.NumericChunk:
            started.set()
            if not release.wait(2):
                raise AssertionError("follower did not arrive")
            return original(payload, timeout_seconds=timeout_seconds, external_hills=external_hills)

        def wait(future: Future[Value], deadline: float | None) -> Value:
            follower.set()
            return wait_for_load(future, deadline)

        with patch("runmap.routing.numeric_store._routing_native.NumericChunk", side_effect=prepare) as native, \
                patch("runmap.routing.loading_coordinator.wait_for_load", side_effect=wait), \
                ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(self.data.prepare_start, SMALL, self.fixture.snap, monotonic()+5)
            self.assertTrue(started.wait(2))
            second = workers.submit(self.data.prepare_start, SMALL, self.fixture.snap, monotonic()+5)
            try:
                self.assertTrue(follower.wait(2))
            finally:
                release.set()
            self.assertEqual(first.result()[0].chunk_count, second.result()[0].chunk_count)
            self.assertEqual(native.call_count, 1)

    def test_changed_bounds_reuse_merge_without_sharing_selection_or_frontier(self) -> None:
        native = _routing_native.NumericGraph
        network = self.fixture.root / "combined-network.sqlite"
        numeric = self.fixture.root / "combined-numeric.sqlite"
        export_network_database(self.fixture.root / "graph.json", network)
        export_numeric_database(network, numeric)
        with closing(open_numeric_database(numeric)) as connection:
            store = SharedGraphStore(connection, 1024**2)
            with patch("runmap.routing.numeric_store._routing_native.NumericGraph", wraps=native) as graph:
                first = load_numeric_graph(connection, SMALL, chunk_store=store)
                second = load_numeric_graph(connection, EXPANDED, chunk_store=store)
                self.assertEqual(graph.from_chunks.call_count, 1)
        start = NumericEndpoint(node_id=self.fixture.nodes["s"])
        self.assertEqual(numeric_distances(first, start).frontier_node_ids.tolist(), [self.fixture.nodes["b"]])
        self.assertEqual(numeric_distances(second, start).frontier_node_ids.tolist(), [])
        self.assertEqual(len(numeric_distances(first, start).node_ids), 2)
        self.assertEqual(len(numeric_distances(second, start).node_ids), 3)
        self.assertIsNot(first.native, second.native)
        self.assertEqual(len(store.indexes), 1)

    def test_active_graph_holds_memory_until_released_and_zero_cache_still_works(self) -> None:
        graph, _ = self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
        size = self.data.working_memory.resident_bytes
        self.assertGreater(size, 0)
        self.data.working_memory.capacity = size
        with self.assertRaises(TimeoutError):
            self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+.03)
        del graph
        gc.collect()
        self.assertEqual(self.data.working_memory.resident_bytes, 0)
        self.data.cache_bytes = 0
        graph, _ = self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
        self.assertFalse(self.data.graphs)
        self.assertFalse(self.data.chunk_store.chunks)
        self.assertFalse(self.data.chunk_store.indexes)
        self.assertFalse(self.data.estimates)
        self.assertEqual(self.data.estimate_bytes, 0)
        self.assertEqual(graph.chunk_count, 1)

    def test_admission_metadata_is_reused_and_charged_within_retention(self) -> None:
        with patch.object(self.data, "_calculate_estimate", wraps=self.data._calculate_estimate) as calculate:
            first, _ = self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
            second, _ = self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
            self.assertEqual(calculate.call_count, 1)
        self.assertGreater(self.data.estimate_bytes, 0)
        self.assertLessEqual(self.data.resident_bytes + self.data._shared_bytes(), self.data.cache_bytes)
        self.assertEqual(first.lease.size, second.lease.size)

    def test_failed_or_oversized_preparation_releases_its_reservation(self) -> None:
        self.data.working_memory.capacity = 1
        with self.assertRaises(WorkingSetLimitError):
            self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
        self.assertEqual(self.data.working_memory.resident_bytes, 0)
        self.data.working_memory.capacity = 1024**3
        with patch.object(self.data, "_load_graph", side_effect=ValueError("bad input")):
            with self.assertRaises(ValueError):
                self.data.prepare_start(SMALL, self.fixture.snap, monotonic()+5)
        self.assertEqual(self.data.working_memory.resident_bytes, 0)


class LoadWaiterTests(unittest.TestCase):
    def test_cancellation_interrupts_native_validation_on_a_worker(self) -> None:
        count = 200000
        payload = struct.pack("<8sIIQqdQQ", b"RUNINP01", 1, 2, 1, 7, float(count), count, 0)
        payload += b"".join(struct.pack("<8d", i, i+1, .5, .1, .2, .1, 1, 1) for i in range(count))
        token = _routing_native.Cancellation()
        started = Event()

        def prepare() -> _routing_native.RoutingInputChunk:
            with cancellation_scope(token):
                started.set()
                return _routing_native.RoutingInputChunk(payload)

        with ThreadPoolExecutor(max_workers=1) as workers:
            future = workers.submit(prepare)
            self.assertTrue(started.wait(2))
            self.assertFalse(future.done())
            token.cancel()
            with self.assertRaises(TimeoutError):
                future.result(timeout=2)

    def test_cancelled_leader_does_not_cancel_healthy_waiter(self) -> None:
        coordinator: LoadCoordinator[int, int] = LoadCoordinator()
        started, waiting, release = Event(), Event(), Event()
        cancelled = _routing_native.Cancellation()

        def leader() -> int:
            with cancellation_scope(cancelled):
                def produce() -> int:
                    started.set()
                    release.wait(2)
                    check_cancelled()
                    return 0
                return coordinator.compute(1, lambda: None, produce, lambda _: None, monotonic()+5)

        def wait(future: Future[Value], deadline: float | None) -> Value:
            waiting.set()
            return wait_for_load(future, deadline)

        with patch("runmap.routing.loading_coordinator.wait_for_load", side_effect=wait), \
                ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(leader)
            self.assertTrue(started.wait(2))
            second = workers.submit(coordinator.compute, 1, lambda: None, lambda: 7, lambda _: None, monotonic()+5)
            try:
                self.assertTrue(waiting.wait(2))
            finally:
                cancelled.cancel()
                release.set()
            with self.assertRaises(TimeoutError):
                first.result()
            self.assertEqual(second.result(), 7)
        self.assertFalse(coordinator.pending)

    def test_native_cancellation_is_scoped_and_restored(self) -> None:
        token = _routing_native.Cancellation()
        token.cancel()
        previous = _routing_native.set_cancellation(token)
        try:
            with self.assertRaises(TimeoutError):
                _routing_native.RoutingInputChunk(b"invalid")
        finally:
            _routing_native.set_cancellation(previous)
        with self.assertRaises(ValueError):
            _routing_native.RoutingInputChunk(b"invalid")

    def test_memory_wait_is_cancelled_without_reserving_more_bytes(self) -> None:
        budget = WorkingMemory(1024)
        lease = budget.acquire(1024, monotonic()+5)
        token = _routing_native.Cancellation()
        waiting = Event()

        def wait() -> None:
            with cancellation_scope(token):
                waiting.set()
                budget.acquire(1, monotonic()+5)

        with ThreadPoolExecutor(max_workers=1) as workers:
            future = workers.submit(wait)
            self.assertTrue(waiting.wait(2))
            token.cancel()
            with self.assertRaises(TimeoutError):
                future.result(timeout=1)
        self.assertEqual(budget.resident_bytes, 1024)
        lease.release()
        self.assertEqual(budget.resident_bytes, 0)
