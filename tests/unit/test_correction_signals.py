"""``service-signals/1`` wiring of the correction jobs API (S1; requirements R-254, R-255)."""

from __future__ import annotations

import asyncio
import threading
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_automatic_dispatch import automatic_runtime
from test_candidate_coordinator import passed_result
from test_correction_jobs_api import api_limits, authorize, multipart
from test_correction_runtime import composed_runtime, gate_invocation, png_bytes

from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import create_correction_jobs_app
from image_correction.correction_production import CORRECTION_PUBLIC_PATHS
from image_correction.generation_jobs_api import ROUTE_PREFIX, mount_generation_routes
from image_correction.generation_jobs_api import _stops_work as generation_stops_work
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_drain import DRAIN_CLOSE_FAILED, DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_jobs_api import actor_from_header, limits, post

DUMMY_KEY = "test-owned-dummy-key-" + "k" * 24
KEY = {"Authorization": f"Bearer {DUMMY_KEY}", "x-actor": "actor-1"}
RETRY_AFTER_SECONDS = 11


def _context(*, ready_public: bool = False, drain: DrainController | None = None) -> SignalContext:
    return SignalContext(
        SignalPolicy(RETRY_AFTER_SECONDS, False, ready_public),
        Replication(False, ("JobStore",)),
        drain,
    )


def _app(
    project_tmp: Path,
    runtime: Any,
    *,
    concurrent: int = 2,
    ready_public: bool = False,
    drain: DrainController | None = None,
) -> Any:
    context = _context(ready_public=ready_public, drain=drain)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(concurrent=concurrent),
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
async def test_busy_slots_report_saturation_and_further_jobs_wait_in_line(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    release = asyncio.Event()

    async def block(_invocation: object) -> object:
        await release.wait()
        raise RuntimeError("test release")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    app, context = _app(project_tmp, runtime, concurrent=2)
    async with (
        app.router.lifespan_context(app),
        _client(app) as client,
    ):
        try:
            idle = (await client.get("/ready")).json()
            assert idle["ready"] is True and idle["saturated"] is False
            # The real capacity: two job slots, and a line without a count limit (0).
            assert idle["requests_limit"] == 2 and idle["queue_limit"] == 0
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
                if body["slots_busy"] == 2 and body["queue_depth"] == 1:
                    break
                await asyncio.sleep(0.005)
            full = await client.get("/ready")
            body = full.json()
            # Busy slots are saturated, not unready: the router must not restart the service.
            assert full.status_code == 200 and body["ready"] is True
            assert body["saturated"] is True and body["requests_free"] == 0
            assert body["requests_active"] == 2 and body["queue_depth"] == 1
            assert body["slots_busy"] == 2 and body["queue_free"] == 0
            assert (await client.get("/health")).json() == {"status": "live"}
            assert (await client.get("/health/live")).json() == {"status": "live"}
            fourth = await client.post(
                "/v1/correction/jobs", files=multipart(source, "sig-4"), headers=KEY
            )
            assert fourth.status_code == 202 and fourth.json()["queue"]["position"] == 2
            # The line grew; the running load did not.
            grown = (await client.get("/ready")).json()
            assert grown["requests_active"] == 2 and grown["queue_depth"] == 2
            info = (await client.get("/v1/service-info")).json()
            assert info["service"] == "correction"
            assert info["signals"]["replicable"] is False
            assert info["signals"]["local_stores"] == ["JobStore"]
            assert info["signals"]["capacity"]["requests_active"] == 2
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
    app, _context_unused = _app(project_tmp, runtime, concurrent=2)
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
            for _ in range(400):
                if (await client.get("/ready")).json()["requests_active"] == 2:
                    break
                await asyncio.sleep(0.01)
            assert (await client.get("/ready")).json()["requests_active"] == 2
            waiting = await client.post(
                "/v1/correction/jobs", files=multipart(source, "ret-2"), headers=KEY
            )
            assert waiting.status_code == 202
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


async def _finished(drain: DrainController) -> None:
    while not drain.finished:
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_shared_listener_drains_a_generation_runner_before_closing(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    drain = DrainController(deadline_seconds=2)
    app, context = _app(project_tmp, runtime, drain=drain)
    generation, stages, _ = make_service(project_tmp / "generation")
    entered = asyncio.Event()

    async def hold_plan(_context: object) -> None:
        entered.set()
        await asyncio.Event().wait()

    stages.on_plan = hold_plan
    mount_generation_routes(
        app, service=generation, limits=limits(), authorize_request=actor_from_header, identity={}
    )
    headers = {**KEY, "x-test-actor": "owner"}
    async with app.router.lifespan_context(app), _client(_keyed(app, context)) as client:
        accepted = await post(client, {"prompt": PROMPT_TAGS}, headers=headers)
        assert accepted.status_code == 202, accepted.text
        await asyncio.wait_for(entered.wait(), 5)
        assert (await client.post("/v1/drain", headers=headers)).status_code == 202
        await asyncio.sleep(0)
        assert drain.state == "draining", "drain ignored the admitted generation runner"
        refused = await post(client, {"prompt": PROMPT_TAGS}, headers=headers)
        assert refused.status_code == 503
        assert refused.json() == {"error": "service_draining"}
        cancel_path = f"{ROUTE_PREFIX}/{accepted.json()['job_id']}/cancel"
        for invalid_path in (
            f"{ROUTE_PREFIX}/invalid!/cancel",
            f"{ROUTE_PREFIX}/{accepted.json()['job_id']}/extra/cancel",
            f"{cancel_path}/",
        ):
            rejected = await client.post(invalid_path, headers=headers, follow_redirects=False)
            assert rejected.status_code == 503, invalid_path
            assert rejected.json() == {"error": "service_draining"}
        # Reads are admitted by the listener, but GET cannot use the cancel route.
        assert not generation_stops_work({"method": "GET", "path": cancel_path})
        assert (await client.get(cancel_path, headers=headers)).status_code == 405
        assert drain.state == "draining"
        assert (await client.post(cancel_path)).status_code == 401
        cancelled = await client.post(cancel_path, headers=headers)
        assert cancelled.status_code == 200, cancelled.text
        await asyncio.wait_for(_finished(drain), 5)
        assert drain.state == "closed" and stages.closed


@pytest.mark.parametrize("close_fails", [False, True])
async def test_generation_close_at_the_drain_deadline_preserves_ownership(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, close_fails: bool
) -> None:
    runtime = composed_runtime(project_tmp)
    drain = DrainController(deadline_seconds=0)
    app, context = _app(project_tmp, runtime, drain=drain)
    generation, stages, store = make_service(project_tmp / "generation")
    entered, cancelled = asyncio.Event(), asyncio.Event()
    close_calls = 0

    async def hold(_context: object) -> None:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def close() -> None:
        nonlocal close_calls
        close_calls += 1
        assert cancelled.is_set()
        assert not app.state.correction_dispatcher.released
        if close_fails:
            raise RuntimeError("generation close test failure")

    stages.on_plan = hold
    monkeypatch.setattr(stages, "aclose", close)
    mount_generation_routes(
        app, service=generation, limits=limits(), authorize_request=actor_from_header, identity={}
    )
    headers = {**KEY, "x-test-actor": "owner"}
    expected = pytest.raises(RuntimeError, match="generation close test failure")
    with expected if close_fails else nullcontext():
        async with app.router.lifespan_context(app), _client(_keyed(app, context)) as client:
            accepted = await post(client, {"prompt": PROMPT_TAGS}, headers=headers)
            assert accepted.status_code == 202
            job_id = accepted.json()["job_id"]
            await asyncio.wait_for(entered.wait(), 5)
            assert (await client.post("/v1/drain", headers=headers)).status_code == 202
            await asyncio.wait_for(_finished(drain), 5)
            assert drain.state == ("failed" if close_fails else "closed")
            assert drain.failure_code == (DRAIN_CLOSE_FAILED if close_fails else None)
    assert close_calls == 1
    assert app.state.correction_dispatcher.released
    assert generation.released is not close_fails
    settled = store.get_job(job_id)
    assert settled is not None and settled.state.value == "failed"


@pytest.mark.asyncio
async def test_a_drain_at_its_deadline_leaves_a_running_job_to_recovery_never_completed(
    project_tmp: Path,
) -> None:
    """S2 Q3: a job still running at the deadline is cancelled into the interrupted path."""
    runtime = composed_runtime(project_tmp)
    entered = asyncio.Event()

    async def block(_invocation: object) -> object:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    drain = DrainController(deadline_seconds=0)
    app, context = _app(project_tmp, runtime, drain=drain)
    keyed = _keyed(app, context)
    async with app.router.lifespan_context(app), _client(keyed) as client:
        accepted = await client.post(
            "/v1/correction/jobs", files=multipart(png_bytes(), "drain-1"), headers=KEY
        )
        assert accepted.status_code == 202
        await asyncio.wait_for(entered.wait(), 10)
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            assert (await client.post("/v1/drain", headers=headers)).status_code == 401
        assert drain.state == "serving"
        started = await client.post("/v1/drain", headers=KEY)
        assert started.status_code == 202 and started.json()["deadline_seconds"] == 0
        # New work is refused in correction's string shape, with the profile's Retry-After.
        refused = await client.post(
            "/v1/correction/jobs", files=multipart(png_bytes(), "drain-2"), headers=KEY
        )
        assert refused.status_code == 503
        assert refused.json() == {"error": "service_draining"}
        assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        await asyncio.wait_for(_finished(drain), 10)
        # The dispatcher closed, released its tasks and the store lock: a proven drain.
        assert drain.state == "closed" and drain.failure_code is None
        assert (await client.get("/ready", headers=KEY)).json()["reason"] == "service_closed"
    # A planning step cancelled by the drain is settled by the cancelled-planning path at once.
    settled = runtime.store.get_job("drain-1")
    assert settled is not None and settled.state is CorrectionJobState.NEEDS_REVIEW
    assert runtime.store.get_job("drain-2") is None


@pytest.mark.asyncio
async def test_a_candidate_step_cut_by_the_drain_deadline_fails_closed_never_completed(
    project_tmp: Path,
) -> None:
    """S2 Q3: the editor result arriving after the drain cancelled the job is discarded and the
    cancellation settles the job as an ambiguous outcome, in process; a restart's
    ``recover_interrupted`` (the hard-stop path) finds nothing left to recover."""
    entered = threading.Event()
    release = threading.Event()
    calls: list[str] = []

    def held(context: Any) -> Any:
        calls.append(context.authorization_id)
        entered.set()
        release.wait(10)
        return passed_result(context.job_id)

    runtime = automatic_runtime(project_tmp, calls, execute=held)
    drain = DrainController(deadline_seconds=0)
    app, context = _app(project_tmp, runtime, drain=drain)
    async with app.router.lifespan_context(app), _client(_keyed(app, context)) as client:
        try:
            accepted = await client.post(
                "/v1/correction/jobs", files=multipart(png_bytes(), "cut-1"), headers=KEY
            )
            assert accepted.status_code == 202
            assert await asyncio.to_thread(entered.wait, 10)
            assert (await client.post("/v1/drain", headers=KEY)).status_code == 202
            # The dispatcher marks itself closing and cancels its job tasks in one step.
            dispatcher = app.state.correction_dispatcher
            for _ in range(1000):
                if dispatcher._closing:
                    break
                await asyncio.sleep(0.01)
            assert dispatcher._closing
        finally:
            # The editor thread is non-abandonable: it ends, then the cancellation lands.
            release.set()
        await asyncio.wait_for(_finished(drain), 10)
        assert drain.state == "closed"
    assert calls == ["route-authorization-cut-1"]
    settled = runtime.store.get_job("cut-1")
    assert settled is not None and settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "candidate_outcome_ambiguous"
    assert all(item.job_id != "cut-1" for item in runtime.store.recover_interrupted())


@pytest.mark.asyncio
async def test_reads_stay_served_while_a_correction_drain_waits(project_tmp: Path) -> None:
    """S2 Q2: job reads are admitted during the drain; only work-creating requests refused."""
    runtime = composed_runtime(project_tmp)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def block(_invocation: object) -> object:
        entered.set()
        await release.wait()
        raise RuntimeError("test release")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    drain = DrainController(deadline_seconds=60)
    app, context = _app(project_tmp, runtime, drain=drain)
    async with app.router.lifespan_context(app), _client(_keyed(app, context)) as client:
        try:
            await client.post(
                "/v1/correction/jobs", files=multipart(png_bytes(), "read-1"), headers=KEY
            )
            await asyncio.wait_for(entered.wait(), 10)
            assert (await client.post("/v1/drain", headers=KEY)).status_code == 202
            # The running job keeps the drain waiting: reads answer, writes are refused.
            read = await client.get("/v1/correction/jobs/read-1", headers=KEY)
            assert read.status_code == 200 and read.json()["job_id"] == "read-1"
            etag = read.json()["etag"]
            # Work-creating and work-resuming POSTs are refused with the transient code (the
            # knowledge client retries a 503 inside its budget), each with Retry-After.
            for path, files, body in (
                ("/v1/correction/jobs", multipart(png_bytes(), "read-2"), None),
                ("/v1/correction/jobs/read-1/plan-review", None, {"expected_etag": etag}),
                ("/v1/correction/jobs/read-1/candidate-review", None, {"expected_etag": etag}),
                ("/v1/correction/jobs/read-1/support-preview", None, {"expected_etag": etag}),
                ("/v1/correction/jobs/read-1/reviewed-authorizations", None, {}),
            ):
                refused = await client.post(path, files=files, json=body, headers=KEY)
                assert refused.status_code == 503, path
                assert refused.json() == {"error": "service_draining"}, path
                assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS), path
            # Revoke withdraws image rights: it answers its own result, never the drain refusal.
            revoke = await client.post(
                "/v1/correction/jobs/read-1/automatic-references/revoke",
                json={"expected_etag": etag},
                headers=KEY,
            )
            assert revoke.status_code in {204, 409}, revoke.text
            # Cancel stops the running job: admitted while draining, and waited for.
            cancel = await client.post(
                "/v1/correction/jobs/read-1/cancel", json={"expected_etag": etag}, headers=KEY
            )
            assert cancel.status_code in {200, 202}, cancel.text
            assert cancel.json()["job_id"] == "read-1"
            assert drain.state in {"draining", "closing", "closed"}
        finally:
            release.set()
        await asyncio.wait_for(_finished(drain), 10)
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_public_ready_answers_only_the_boolean(project_tmp: Path) -> None:
    app, context = _app(project_tmp, composed_runtime(project_tmp), ready_public=True)
    keyed = _keyed(app, context)
    async with app.router.lifespan_context(app), _client(keyed) as client:
        ready = await client.get("/ready")
        assert ready.status_code == 200 and ready.json() == {"ready": True}
        assert (await client.get("/v1/service-info")).status_code == 401


_JOB = "/v1/correction/jobs/job-1"


@pytest.mark.parametrize(
    ("method", "path", "admitted"),
    [
        ("POST", f"{_JOB}/cancel", True),
        ("POST", f"{_JOB}/automatic-references/revoke", True),
        ("POST", f"{_JOB}/cancel/", False),
        ("POST", f"{_JOB}/cancel/extra", False),
        ("POST", f"{_JOB}/cancel/extra/more", False),
        ("POST", f"{_JOB}/Cancel", False),
        ("POST", f"{_JOB}/CANCEL", False),
        ("POST", f"{_JOB}/automatic-references/revoke/", False),
        ("POST", f"{_JOB}/automatic-references/revoke/x", False),
        ("POST", f"{_JOB}/automatic-references", False),
        ("POST", f"{_JOB}/automatic-references/Revoke", False),
        ("POST", f"{_JOB}/plan-review", False),
        ("POST", f"{_JOB}/candidate-review", False),
        ("POST", "/V1/correction/jobs/job-1/cancel", False),
        ("POST", "/v1/correction/jobs//cancel", False),
        ("POST", "/v1/correction/jobs/a/b/cancel", False),
        ("POST", "/prefix/v1/correction/jobs/job-1/cancel", False),
        ("POST", "/v1/correction/jobs/job-1/cancel\n", False),
        ("POST", "/v1/correction/jobs/job-1/cancel;x", False),
        ("POST", "/v1/correction/jobs/job-1/cancel?x", False),
        ("POST", "/v1/correction/jobs", False),
        ("GET", f"{_JOB}/cancel", False),
        ("DELETE", f"{_JOB}/cancel", False),
        ("PUT", f"{_JOB}/cancel", False),
        ("OPTIONS", f"{_JOB}/cancel", False),
        ("post", f"{_JOB}/cancel", False),
        (None, f"{_JOB}/cancel", False),
        ("POST", None, False),
        ("POST", b"/v1/correction/jobs/job-1/cancel", False),
    ],
)
def test_the_work_stopping_allowlist_matches_the_whole_path_and_only_post(
    method: Any, path: Any, admitted: bool
) -> None:
    # S2 review N1: a prefix match (``match`` instead of ``fullmatch``) would admit
    # ``cancel/extra`` through the drain gate and leave the router to answer 404.
    from image_correction.correction_jobs_api import _stops_work

    scope = {"type": "http", "method": method, "path": path}
    assert _stops_work(scope) is admitted  # type: ignore[arg-type]


def test_a_scope_without_a_method_or_path_is_not_a_stop_request() -> None:
    from image_correction.correction_jobs_api import _stops_work

    assert _stops_work({"type": "http"}) is False  # type: ignore[typeddict-item]


@pytest.mark.asyncio
@pytest.mark.parametrize("digest", ["c" * 64, None])
async def test_service_info_reports_the_served_profile_digest_or_null(
    project_tmp: Path, digest: str | None
) -> None:
    """R-267: a client binds a run to the profile that serves it; a service given no digest says
    ``null`` and the binding client refuses it."""

    runtime = composed_runtime(project_tmp)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(concurrent=2),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
        signals=_context(),
        config_sha256=digest,
    )
    async with app.router.lifespan_context(app), _client(app) as client:
        info = (await client.get("/v1/service-info")).json()
    assert info["service"] == "correction"
    assert info["config_sha256"] == digest
