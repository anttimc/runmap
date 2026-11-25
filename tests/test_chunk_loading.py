"""Loading overlaps independent preparation while bounding pending records."""

from threading import Event, get_ident
import unittest

from runmap.routing.chunk_loading import prepare_chunks


class ChunkLoadingTests(unittest.TestCase):
    def test_reads_stay_on_caller_and_pending_preparation_is_bounded(self) -> None:
        caller = get_ident()
        second_started = Event()
        reads: list[int] = []

        def read(key: int) -> int:
            self.assertEqual(get_ident(), caller)
            reads.append(key)
            return key

        def prepare(key: int) -> int:
            self.assertNotEqual(get_ident(), caller)
            if key == 0:
                self.assertTrue(second_started.wait(2))
            elif key == 1:
                second_started.set()
            return key * 10

        chunks = prepare_chunks(range(5), lambda _: None, read, prepare)
        self.assertEqual(next(chunks), (0, 0))
        self.assertEqual(reads, [0, 1])
        self.assertEqual(list(chunks), [(1, 10), (2, 20), (3, 30), (4, 40)])

    def test_hits_skip_work_and_failures_do_not_poison_later_loads(self) -> None:
        def forbidden(key: int) -> int:
            raise AssertionError(key)

        self.assertEqual(list(prepare_chunks([1, 2], lambda key: key * 10, forbidden, forbidden)),
                         [(1, 10), (2, 20)])

        reads: list[int] = []

        def read(key: int) -> int:
            reads.append(key)
            return key

        def failed(key: int) -> int:
            raise TimeoutError("expired")

        with self.assertRaises(TimeoutError):
            list(prepare_chunks(range(10), lambda _: None, read, failed))
        self.assertEqual(reads, [0, 1])
        self.assertEqual(list(prepare_chunks([1], lambda _: None, read, lambda key: key)), [(1, 1)])
