"""Coalesce only identical loads while keeping each waiter's deadline independent."""

from collections.abc import Callable
from concurrent.futures import Future, TimeoutError as FutureTimeout
from _thread import RLock
from typing import Generic, TypeVar

from runmap.routing.deadlines import check_deadline

Key = TypeVar("Key")
Value = TypeVar("Value")


class LoadCoordinator(Generic[Key, Value]):
    def __init__(self, lock: RLock | None = None) -> None:
        self.lock = lock or RLock()
        self.pending: dict[Key, Future[Value]] = {}

    def compute(self, key: Key, cached: Callable[[], Value | None], produce: Callable[[], Value],
                retain: Callable[[Value], None], deadline: float | None) -> Value:
        while True:
            check_deadline(deadline)
            with self.lock:
                value = cached()
                if value is not None:
                    return value
                future = self.pending.get(key)
                leader = future is None
                if future is None:
                    future = Future()
                    self.pending[key] = future
            if leader:
                try:
                    value = produce()
                    check_deadline(deadline)
                    with self.lock:
                        retain(value)
                        future.set_result(value)
                    return value
                except BaseException as error:
                    future.set_exception(error)
                    raise
                finally:
                    with self.lock:
                        self.pending.pop(key, None)
            try:
                return wait_for_load(future, deadline)
            except TimeoutError:
                # A cancelled/expired producer must not poison a healthy waiter.
                check_deadline(deadline)


def wait_for_load(future: Future[Value], deadline: float | None) -> Value:
    while True:
        check_deadline(deadline)
        try:
            return future.result(timeout=.05)
        except FutureTimeout:
            if future.done():
                raise
