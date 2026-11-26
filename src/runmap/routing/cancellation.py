"""Propagate one request's cancellation to Python guards and native worker threads."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from runmap import _routing_native

current_cancellation: ContextVar[_routing_native.Cancellation | None] = ContextVar("routing_cancellation", default=None)


class RoutingCancelled(TimeoutError):
    pass


def check_cancelled() -> None:
    token = current_cancellation.get()
    if token is not None and token.is_cancelled:
        raise RoutingCancelled("Run planning was superseded or disconnected")


@contextmanager
def cancellation_scope(token: _routing_native.Cancellation | None) -> Iterator[None]:
    context = current_cancellation.set(token)
    previous = _routing_native.set_cancellation(token)
    try:
        check_cancelled()
        yield
    finally:
        _routing_native.set_cancellation(previous)
        current_cancellation.reset(context)
