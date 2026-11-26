"""Shared deadline guard for request preparation and routing work."""

from time import monotonic
from runmap.routing.cancellation import check_cancelled


def check_deadline(deadline: float | None) -> None:
    check_cancelled()
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError("Run planning exceeded its deadline")
