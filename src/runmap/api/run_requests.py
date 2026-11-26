"""Bound HTTP planner admission and cancel disconnected or superseded edits."""

import asyncio
import math
from collections import OrderedDict
from collections.abc import Callable
from time import monotonic

from fastapi import HTTPException, Request

from runmap import _routing_native
from runmap.api.runs import RunResponse
from runmap.routing.cancellation import RoutingCancelled, cancellation_scope


class RunRequestCoordinator:
    def __init__(self) -> None:
        self.slots = asyncio.Semaphore(2)
        self.pending = 0
        self.sessions: OrderedDict[str, tuple[int, _routing_native.Cancellation]] = OrderedDict()
        self.active: dict[str, tuple[int, _routing_native.Cancellation]] = {}

    def register(self, session: str | None, revision: int) -> _routing_native.Cancellation:
        previous = (self.active.get(session) or self.sessions.get(session)) if session else None
        if previous is not None and revision <= previous[0]:
            raise HTTPException(409, "A newer run has already been requested")
        if self.pending >= 4:
            raise HTTPException(429, "Run planner is busy; try again shortly")
        token = _routing_native.Cancellation()
        if previous is not None:
            previous[1].cancel()
        if session:
            self.sessions[session] = revision, token
            self.active[session] = revision, token
            self.sessions.move_to_end(session)
            while len(self.sessions) > 64:
                self.sessions.popitem(last=False)
        self.pending += 1
        return token

    async def run(self, request: Request, execute: Callable[[float], RunResponse], timeout: float) -> RunResponse:
        if not math.isfinite(timeout) or timeout <= 0:
            raise HTTPException(400, "Run deadline must be positive and finite")
        session, revision = request_identity(request)
        token = self.register(session, revision)
        deadline = monotonic() + timeout
        task = asyncio.create_task(self._execute(token, execute, deadline))
        try:
            while not task.done():
                await asyncio.wait((task,), timeout=.05)
                if not task.done() and await request.is_disconnected():
                    token.cancel()
            result = await task
            if token.is_cancelled:
                raise HTTPException(499, "Run request was cancelled")
            return result
        except RoutingCancelled as error:
            raise HTTPException(499, "Run request was cancelled") from error
        except asyncio.CancelledError:
            token.cancel()
            while not task.done():
                try:
                    await asyncio.shield(task)
                except (Exception, asyncio.CancelledError):
                    pass
            if not task.cancelled():
                task.exception()
            raise
        finally:
            self.pending -= 1
            if session and self.active.get(session, (0, None))[1] is token:
                self.active.pop(session)

    async def _execute(self, token: _routing_native.Cancellation, execute: Callable[[float], RunResponse],
                       deadline: float) -> RunResponse:
        while True:
            if token.is_cancelled:
                raise HTTPException(499, "Run request was superseded")
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise HTTPException(429, "Run planner admission deadline")
            try:
                await asyncio.wait_for(self.slots.acquire(), timeout=min(.05, remaining))
                break
            except TimeoutError:
                continue

        def work() -> RunResponse:
            with cancellation_scope(token):
                return execute(max(.001, deadline-monotonic()))

        try:
            return await asyncio.to_thread(work)
        finally:
            self.slots.release()


def request_identity(request: Request) -> tuple[str | None, int]:
    session = request.headers.get("x-runmap-session")
    revision = request.headers.get("x-runmap-revision")
    if session is None and revision is None:
        return None, 0
    if not session or len(session) > 128 or revision is None or not revision.isascii() or not revision.isdecimal() or len(revision) > 16:
        raise HTTPException(400, "Invalid run request session or revision")
    return session, int(revision)
