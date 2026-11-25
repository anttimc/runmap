"""Overlap serialized artifact reads with bounded, independent native preparation."""

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

Key = TypeVar("Key")
Record = TypeVar("Record")
Chunk = TypeVar("Chunk")


def prepare_chunks(keys: Iterable[Key], cached: Callable[[Key], Chunk | None],
                   read: Callable[[Key], Record], prepare: Callable[[Record], Chunk]
                   ) -> Iterator[tuple[Key, Chunk]]:
    """Keep at most two pending records; SQLite and cache mutation stay on the caller."""
    pending: deque[tuple[Key, Future[Chunk]]] = deque()
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="routing-chunk") as workers:
        try:
            for key in keys:
                chunk = cached(key)
                future: Future[Chunk]
                if chunk is None:
                    future = workers.submit(prepare, read(key))
                else:
                    future = Future()
                    future.set_result(chunk)
                pending.append((key, future))
                if len(pending) == 2:
                    number, ready = pending.popleft()
                    yield number, ready.result()
            while pending:
                number, ready = pending.popleft()
                yield number, ready.result()
        finally:
            for _, future in pending:
                future.cancel()
