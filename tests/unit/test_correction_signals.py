"""``service-signals/1`` wiring of the correction jobs API (S1; requirements R-254, R-255)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_correction_jobs_api import api_limits, authorize, multipart
from test_correction_runtime import composed_runtime, gate_invocation, png_bytes

from image_correction.correction_jobs_api import create_correction_jobs_app
from image_correction.correction_production import CORRECTION_PUBLIC_PATHS
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication

DUMMY_KEY = "test-owned-dummy-key-" + "k" * 24
KEY = {"Authorization": f"Bearer {DUMMY_KEY}", "x-actor": "actor-1"}
RETRY_AFTER_SECONDS = 11


def _context(*, ready_public: bool = False) -> SignalContext:
    return SignalContext(
        SignalPolicy(RETRY_AFTER_SECONDS, False, ready_public), Replication(False, ("JobStore",))
    )


def _app(
    project_tmp: Path,
    runtime: Any,
    *,
    concurrent: int = 2,
    queued: int = 1,
    ready_public: bool = False,
) -> Any:
    context = _context(ready_public=ready_public)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(concurrent=concurrent, queued=queued),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
        signals=context,
    )
    return app, context


def _keyed(app: Any, context: SignalContext) -> Any:
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    return wrap_inbound_app(
        app,
        security,
        bearer=True,
        public_paths=CORRECTION_PUBLIC_PATHS | context.policy.public_paths,
    )


def _client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_admission_cap_reports_saturation_and_refusals_advise_retry(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    release = asyncio.Event()

    async def block(_invocation: object) -> object:
        await release.wait()
        raise RuntimeError("test release")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    app, context = _app(project_tmp, runtime, concurrent=2, queued=1)
    async with (
        app.router.lifespan_context(app),
        _client(app) as client,
    ):
        try:
            idle = (await client.get("/ready")).json()
            assert idle["ready"] is True and idle["saturated"] is False
            assert idle["requests_limit"] == 3 and idle["queue_limit"] == 1
            assert idle["slots_total"] == 2 and idle["unit"] == "requests"
            accepted = [
                await client.post(
                    "/v1/correction/jobs", files=multipart(source, job_id), headers=KEY
                )
                for job_id in ("sig-1", "sig-2", "sig-3")
            ]
            assert [item.status_code for item in accepted] == [202, 202, 202]
            for _ in range(100):
                body = (await client.get("/ready")).json()
                if body["slots_busy"] == 2:
                    break
                await asyncio.sleep(0.005)
            full = await client.get("/ready")
            body = full.json()
            # A full cap is saturated, not unready: the router must stop sending, not restart.
            assert full.status_code == 200 and body["ready"] is True
            assert body["saturated"] is True and body["requests_free"] == 0
            assert body["requests_active"] == 3 and body["queue_depth"] == 1
            assert body["slots_busy"] == 2 and body["queue_free"] == 0
            assert (await client.get("/health")).json() == {"status": "live"}
            assert (await client.get("/health/live")).json() == {"status": "live"}
            refused = await client.post(
                "/v1/correction/jobs", files=multipart(source, "sig-4"), headers=KEY
            )
            assert refused.status_code == 429
            assert refused.json() == {"error": "correction_admission_full"}
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            # Signals did not consume admission: the same three jobs are still the load.
            assert (await client.get("/ready")).json()["requests_active"] == 3
            info = (await client.get("/v1/service-info")).json()
            assert info["service"] == "correction"
            assert info["signals"]["replicable"] is False
            assert info["signals"]["local_stores"] == ["JobStore"]
            assert info["signals"]["capacity"]["requests_active"] == 3
        finally:
            release.set()
    assert context.replication.replicable is False


@pytest.mark.asyncio
async def test_a_failed_job_returns_its_admission_and_the_next_one_is_admitted(
    project_tmp: Path,
) -> None:
    """S1 fix round 1 (class 13): the load is the owned-task registry, so it cannot drift."""

    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    release = asyncio.Event()

    async def block(_invocation: object) -> object:
        await release.wait()
        raise RuntimeError("test failure")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    app, _context_unused = _app(project_tmp, runtime, concurrent=2, queued=0)
    async with (
        app.router.lifespan_context(app),
        _client(app) as client,
    ):
        try:
            first = [
                await client.post("/v1/correction/jobs", files=multipart(source, name), headers=KEY)
                for name in ("ret-0", "ret-1")
            ]
            assert [item.status_code for item in first] == [202, 202]
            assert (await client.get("/ready")).json()["requests_active"] == 2
            refused = await client.post(
                "/v1/correction/jobs", files=multipart(source, "ret-2"), headers=KEY
            )
            assert refused.status_code == 429
            release.set()
            for _ in range(400):
                if (await client.get("/ready")).json()["requests_active"] == 0:
                    break
                await asyncio.sleep(0.01)
            assert (await client.get("/ready")).json()["requests_active"] == 0
            again = await client.post(
                "/v1/correction/jobs", files=multipart(source, "ret-3"), headers=KEY
            )
            assert again.status_code == 202
        finally:
            release.set()


@pytest.mark.asyncio
async def test_closed_dispatcher_is_draining_and_still_answers_signals(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    app, _context_unused = _app(project_tmp, runtime)
    async with _client(app) as client:
        async with app.router.lifespan_context(app):
            assert (await client.get("/ready")).status_code == 200
        # The lifespan closed the dispatcher: not ready (draining), still alive.
        ready = await client.get("/ready")
        assert ready.status_code == 503
        assert ready.json()["ready"] is False and ready.json()["reason"] == "service_draining"
        # Draining is transient: it advises waiting, unlike a state that needs a restart.
        assert ready.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        assert (await client.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_ready_is_keyed_and_health_and_health_live_stay_public(project_tmp: Path) -> None:
    app, context = _app(project_tmp, composed_runtime(project_tmp))
    keyed = _keyed(app, context)
    async with app.router.lifespan_context(app), _client(keyed) as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/health/live")).status_code == 200
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            assert (await client.get("/ready", headers=headers)).status_code == 401
            assert (await client.get("/v1/service-info", headers=headers)).status_code == 401
        assert (await client.get("/ready", headers=KEY)).json()["ready"] is True


@pytest.mark.asyncio
async def test_public_ready_answers_only_the_boolean(project_tmp: Path) -> None:
    app, context = _app(project_tmp, composed_runtime(project_tmp), ready_public=True)
    keyed = _keyed(app, context)
    async with app.router.lifespan_context(app), _client(keyed) as client:
        ready = await client.get("/ready")
        assert ready.status_code == 200 and ready.json() == {"ready": True}
        assert (await client.get("/v1/service-info")).status_code == 401
