"""HTTP planner admission cancels old edits without leaking worker slots."""

import asyncio
from dataclasses import dataclass, field
from threading import Event
from typing import cast
import unittest

from fastapi import FastAPI, HTTPException, Request

from runmap.api.run_requests import RunRequestCoordinator
from runmap.api.runs import CostConfigurationResponse, RunRequest, RunResponse, SettingsRequest
from runmap.routing.cancellation import check_cancelled
from runmap.routing.cost_settings import prepared_preference_capabilities, resolve_prepared_preferences
from runmap.routing.cost_types import PreferenceSettings, ShapeStrengths
from runmap.api.app import run_route_async
import test_run_api


@dataclass
class BrowserRequest:
    headers: dict[str, str] = field(default_factory=dict)
    disconnected: bool = False

    async def is_disconnected(self) -> bool:
        return self.disconnected


def request(session: str | None = None, revision: int = 1, *, disconnected: bool = False) -> Request:
    headers = {} if session is None else {"x-runmap-session": session, "x-runmap-revision": str(revision)}
    return cast(Request, BrowserRequest(headers, disconnected))


def response() -> RunResponse:
    capabilities = prepared_preference_capabilities(None, None)
    return RunResponse(dataset_id="test", status="no_eligible_snap", cost_model=CostConfigurationResponse(
        shape_settings=SettingsRequest(), shape_strengths=ShapeStrengths(0, 0, 0),
        preferences=resolve_prepared_preferences(PreferenceSettings(), capabilities),
        capabilities=capabilities, hill_model=None))


class RunRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_newer_edit_cancels_running_old_edit_and_preserves_other_sessions(self) -> None:
        coordinator = RunRequestCoordinator()
        started, stopped = Event(), Event()

        def old_work(timeout: float) -> RunResponse:
            started.set()
            try:
                while not stopped.wait(.005):
                    check_cancelled()
            finally:
                stopped.set()
            return response()

        old = asyncio.create_task(coordinator.run(request("browser", 1), old_work, 3))
        self.assertTrue(await asyncio.to_thread(started.wait, 2))
        other = coordinator.register("other-browser", 1)
        result = await coordinator.run(request("browser", 2), lambda _: response(), 3)
        with self.assertRaises(HTTPException) as error:
            await old
        self.assertEqual(error.exception.status_code, 499)
        self.assertTrue(stopped.is_set())
        self.assertFalse(other.is_cancelled)
        coordinator.pending -= 1
        self.assertEqual(coordinator.pending, 0)
        self.assertEqual(result.status, "no_eligible_snap")

    async def test_disconnect_and_coroutine_cancellation_release_slots(self) -> None:
        for disconnect in (True, False):
            coordinator = RunRequestCoordinator()
            started, stopped = Event(), Event()

            def work(timeout: float) -> RunResponse:
                started.set()
                try:
                    while not stopped.wait(.005):
                        check_cancelled()
                finally:
                    stopped.set()
                return response()

            task = asyncio.create_task(coordinator.run(request(disconnected=disconnect), work, 3))
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            if disconnect:
                with self.assertRaises(HTTPException) as error:
                    await task
                self.assertEqual(error.exception.status_code, 499)
            else:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            self.assertTrue(stopped.is_set())
            self.assertEqual(coordinator.pending, 0)
            self.assertEqual((await coordinator.run(request(), lambda _: response(), 3)).status, "no_eligible_snap")

    async def test_admission_is_bounded_and_recovers_after_saturation(self) -> None:
        coordinator = RunRequestCoordinator()
        release = Event()

        def work(timeout: float) -> RunResponse:
            while not release.wait(.005):
                check_cancelled()
            return response()

        tasks = [asyncio.create_task(coordinator.run(request(), work, 3)) for _ in range(4)]
        try:
            for _ in range(20):
                if coordinator.pending == 4:
                    break
                await asyncio.sleep(0)
            self.assertEqual(coordinator.pending, 4)
            with self.assertRaises(HTTPException) as error:
                await coordinator.run(request(), work, 3)
            self.assertEqual(error.exception.status_code, 429)
        finally:
            release.set()
            await asyncio.gather(*tasks)
        self.assertEqual(coordinator.pending, 0)

    async def test_late_revisions_and_invalid_headers_do_not_enter_admission(self) -> None:
        coordinator = RunRequestCoordinator()
        await coordinator.run(request("browser", 3), lambda _: response(), 3)
        with self.assertRaises(HTTPException) as error:
            await coordinator.run(request("browser", 2), lambda _: response(), 3)
        self.assertEqual(error.exception.status_code, 409)
        invalid = cast(Request, BrowserRequest({"x-runmap-session": "browser"}))
        with self.assertRaises(HTTPException) as error:
            await coordinator.run(invalid, lambda _: response(), 3)
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(coordinator.pending, 0)


async def post_run(application: FastAPI, options: RunRequest, headers: dict[str, str]) -> tuple[int, bytes]:
    sent: list[dict[str, object]] = []
    received = False
    completed = asyncio.Event()

    async def receive() -> dict[str, object]:
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": options.model_dump_json().encode(), "more_body": False}
        await completed.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            completed.set()

    scope = {"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/api/paths/run", "query_string": b"", "server": ("test", 80),
             "client": ("test", 1), "root_path": "", "headers": [(b"content-type", b"application/json")]
             + [(key.lower().encode(), value.encode()) for key,value in headers.items()]}
    await application(scope, receive, send)
    status = next(cast(int, message["status"]) for message in sent if message["type"] == "http.response.start")
    body = b"".join(cast(bytes, message["body"]) for message in sent if message["type"] == "http.response.body")
    return status, body


class RunEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_endpoint_uses_session_revisions_without_changing_response_contract(self) -> None:
        fixture = test_run_api.RunApiTests("test_round_trip_serializes_partial_physical_traversals")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        application = FastAPI()
        application.state.paths = fixture.data
        application.state.run_requests = RunRequestCoordinator()
        application.post("/api/paths/run")(run_route_async)
        headers = {"X-Runmap-Session": "browser", "X-Runmap-Revision": "2"}
        status, body = await post_run(application, fixture.options, headers)
        self.assertEqual(status, 200)
        self.assertEqual(RunResponse.model_validate_json(body).status, "complete")
        stale, _ = await post_run(application, fixture.options, headers)
        self.assertEqual(stale, 409)
