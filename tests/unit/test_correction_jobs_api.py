"""Durable correction HTTP ownership, dispatch, recovery, and failure tests."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from test_candidate_coordinator import passed_result
from test_correction_runtime import (
    candidate_settings,
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
    runtime_settings,
)

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewDecision,
    CandidateRoute,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
)
from image_correction.correction_jobs_api import (
    CorrectionAuthenticationError,
    CorrectionJobsApiLimits,
    CorrectionJobSubmissionEnvelope,
    DurableCorrectionDispatcher,
    PlanReviewAuthorization,
    _OwnedRequestOperations,
    create_correction_jobs_app,
)
from image_correction.correction_runtime import (
    CorrectionRuntimeAdmissionError,
    CorrectionRuntimeError,
)
from image_correction.deterministic_composite import PreservationStrategyName
from tests.config_factories import (
    make_correction_api_limits,
    make_correction_app,
    queue_settings,
)


def api_limits(*, concurrent: int = 2, **queue: object) -> CorrectionJobsApiLimits:
    return CorrectionJobsApiLimits(
        multipart=make_correction_api_limits(
            max_metadata_bytes=100_000,
            max_image_bytes=100_000,
            max_total_body_bytes=300_000,
            max_image_pixels=1_000,
            max_parts=3,
            max_deadline_seconds=10.0,
            cleanup_timeout_seconds=0.5,
        ),
        max_response_bytes=10_000,
        max_concurrent_jobs=concurrent,
        queue=queue_settings(**queue),
        request_timeout_seconds=2.0,
        shutdown_timeout_seconds=1.0,
        allowed_origins=("http://127.0.0.1:5173",),
        trusted_gateway_required=False,
        development_actor_id="actor-1",
    )


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"multipart": None}, "multipart limits"),
        ({"max_response_bytes": 0}, "max_response_bytes"),
        ({"max_concurrent_jobs": 1}, "permit overlap"),
        ({"queue": None}, "queue settings"),
        ({"request_timeout_seconds": 0}, "must be positive"),
        ({"shutdown_timeout_seconds": True}, "must be positive"),
        ({"allowed_origins": ["http://localhost"]}, "allowed origins"),
        ({"trusted_gateway_required": 1}, "gateway mode"),
        ({"trusted_gateway_required": True}, "authentication mode"),
        ({"allowed_origins": ("*",)}, "origin is invalid"),
        ({"allowed_origins": ("http://example.com",)}, "must be loopback"),
        ({"allowed_origins": ("http://localhost/path",)}, "origin is invalid"),
    ],
)
def test_api_limits_reject_invalid_operational_overrides(
    override: dict[str, object], message: str
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        replace(api_limits(), **override)


def authorize(request_: object) -> str:
    actor = request_.headers.get("x-actor")  # type: ignore[attr-defined]
    if actor is None:
        raise CorrectionAuthenticationError(401, "correction_authentication_required")
    return actor


@pytest.mark.asyncio
async def test_service_app_factories_expose_no_documentation_routes(project_tmp: Path) -> None:
    """QA P3-2: generated OpenAPI and documentation pages are not served by any service app."""

    from image_correction.api import create_app

    jobs = create_correction_jobs_app(
        runtime=composed_runtime(project_tmp),
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    for app in (jobs, create_app(), make_correction_app()):
        assert (app.docs_url, app.redoc_url, app.openapi_url) == (None, None, None)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
                response = await client.get(path, headers={"x-actor": "actor-1"})
                assert response.status_code == 404, (path, response.status_code)


def metadata(source: bytes, job_id: str) -> bytes:
    correction_request = request(source).model_copy(
        update={"request_id": job_id, "output_dir": f"runs/{job_id}"}
    )
    return (
        CorrectionJobSubmissionEnvelope(
            idempotency_key=f"submit-{job_id}",
            request=correction_request,
            source_media_type="image/png",
            source_byte_count=len(source),
        )
        .model_dump_json()
        .encode()
    )


@pytest.mark.asyncio
async def test_deep_submission_refuses_422_before_any_store_write(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    before = runtime.store._max_seen_generation
    payload = b'{"sentinel-r3-private":' + b"[" * 33 + b"0" + b"]" * 33 + b"}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/correction/jobs",
            headers={"x-actor": "actor-1"},
            files={
                "metadata": ("metadata.json", payload, "application/json"),
                "source": ("source.png", png_bytes(), "image/png"),
            },
        )
    assert response.status_code == 422
    assert response.json() == {"error": "correction_submission_invalid"}
    assert "sentinel-r3-private" not in response.text
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_authorization_import_depth_uses_request_limit_before_importer(
    project_tmp: Path,
) -> None:
    from test_correction_jobs import create_job

    runtime = composed_runtime(project_tmp)
    create_job(runtime.store)
    calls: list[object] = []
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *args: (calls.append(args) or "unused", False),
        authorize_request=authorize,
    )
    before = runtime.store._max_seen_generation
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/correction/jobs/job-1/reviewed-authorizations",
            content=b"[" * 33 + b"0" + b"]" * 33,
            headers={
                "x-actor": "actor-1",
                "Idempotency-Key": "r3-deep-import",
                "content-type": (
                    "application/vnd.image-correction.reviewed-authorization+json;version=1"
                ),
            },
        )
    assert response.status_code == 422
    assert response.json() == {"error": "reviewed_authorization_invalid"}
    assert calls == []
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_deep_stored_request_uses_integrity_422_in_plan_review(project_tmp: Path) -> None:
    from image_correction.correction_jobs import CorrectionJobIntegrityError

    runtime = composed_runtime(project_tmp)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise CorrectionJobIntegrityError("correction recovery artifact nesting is invalid")

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=refuse,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    # An actual depth refusal is proven in the runtime-family regression; this labelled
    # typed integrity-error double isolates route mapping from unrelated authorization setup.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/correction/jobs/job-1/plan-review",
            headers={"x-actor": "actor-1"},
            json={"authorization_id": "auth-1", "expected_etag": "a" * 64},
        )
    assert response.status_code == 422
    assert response.json() == {"error": "plan_review_invalid"}


def multipart(source: bytes, job_id: str) -> dict[str, tuple[str, bytes, str]]:
    return {
        "metadata": ("metadata.json", metadata(source, job_id), "application/json"),
        "source": ("source.png", source, "image/png"),
    }


def register_route_authorization(runtime, job_id: str) -> CorrectionAuthorizationRecord:
    job = runtime.store.get_job(job_id)
    assert job is not None
    review = next(
        item
        for item in runtime.store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    payload, _ = runtime.store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        # Test-only: just enough plan structure for the shared I1 content predicate to
        # read an ordinary, non-introducing edit (unreadable plans require a count).
        b'{"reviewed":"test-only","support_request":{"reviewed_plan":{"plan":'
        b'{"entities":[],"regions":[],"edits":[{"operation":"attribute",'
        b'"target_entity_ids":[],"region_ids":[]}]}}}}',
    )
    record = CorrectionAuthorizationRecord(
        authorization_id=f"route-authorization-{job_id}",
        job_id=job.job_id,
        actor_id=job.actor_id,
        service_id="sdxl",
        capability_id="sdxl-capability",
        request_sha256=job.request_sha256,
        review_bundle_sha256=review.sha256,
        config_sha256=runtime_settings().config_sha256,
        payload_artifact_id=payload.artifact_id,
        etag="f" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        created_at=datetime.now(UTC),
    )
    runtime.store.register_authorization(record, idempotency_key=f"route-review-{job_id}")
    return record


def reviewed_dispatcher(runtime, project_tmp: Path) -> DurableCorrectionDispatcher:
    return DurableCorrectionDispatcher(
        runtime=runtime,
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=0.5,
    )


def reviewable_runtime(project_tmp: Path, calls: list[str]):
    runtime = composed_runtime(project_tmp)
    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="test-editor-domain",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=lambda _job_id: True,
                execute=lambda context: (
                    calls.append(context.authorization_id) or passed_result(context.job_id)
                ),
                cancel_and_cleanup=lambda _job_id: None,
            ),
        ),
        settings=candidate_settings(),
    )
    return runtime


@pytest.mark.asyncio
async def test_owned_requests_overlap_without_a_count_limit_and_are_retained_until_close() -> None:
    operations = _OwnedRequestOperations(shutdown_timeout_seconds=0.01)
    started = asyncio.Event()
    release = asyncio.Event()
    rejected_started = False

    async def held() -> str:
        started.set()
        await release.wait()
        return "complete"

    async def must_not_start() -> None:
        nonlocal rejected_started
        rejected_started = True

    loop = asyncio.get_running_loop()
    first = asyncio.create_task(operations.run(held(), deadline_monotonic=loop.time() + 2.0))
    await asyncio.wait_for(started.wait(), timeout=1.0)

    async def answered(value: int) -> int:
        return value

    # Fifty more finish while the first is still held: none waits for it and none is refused.
    replies = [
        await operations.run(answered(value), deadline_monotonic=loop.time() + 1.0)
        for value in range(50)
    ]
    assert replies == list(range(50)) and not first.done()
    release.set()
    assert await asyncio.wait_for(first, timeout=1.0) == "complete"
    await operations.close()
    with pytest.raises(CorrectionRuntimeAdmissionError, match="closing"):
        await operations.run(must_not_start(), deadline_monotonic=loop.time() + 1.0)
    assert rejected_started is False


@pytest.mark.asyncio
async def test_owned_request_expired_deadline_does_not_start_operation() -> None:
    operations = _OwnedRequestOperations(shutdown_timeout_seconds=0.01)
    started = asyncio.Event()

    async def must_not_start() -> None:
        started.set()

    with pytest.raises(TimeoutError):
        await operations.run(
            must_not_start(),
            deadline_monotonic=asyncio.get_running_loop().time() - 1.0,
        )
    await operations.close()
    assert not started.is_set()


def without_clock(receipt: dict[str, object]) -> dict[str, object]:
    """A receipt without its running clock, so two reads of an unchanged job are equal."""

    queue = receipt["queue"]
    assert isinstance(queue, dict)
    return receipt | {"queue": {k: v for k, v in queue.items() if k != "working_seconds"}}


async def wait_for_state(
    client: httpx.AsyncClient,
    job_id: str,
    states: set[str],
) -> dict[str, object]:
    for _ in range(100):
        response = await client.get(
            f"/v1/correction/jobs/{job_id}",
            headers={"x-actor": "actor-1"},
        )
        payload = response.json()
        if payload.get("state") in states:
            return payload
        await asyncio.sleep(0.01)
    raise AssertionError(f"correction job {job_id} did not reach {states}")


@pytest.mark.asyncio
async def test_api_idempotent_dispatch_owner_isolation_and_cancel(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    factory_calls = 0
    imported: list[tuple[bytes, str, str, str]] = []

    def factory(submission, source_bytes):
        nonlocal factory_calls
        factory_calls += 1
        return gate_invocation(project_tmp, submission.planning_request, source_bytes)

    def import_reviewed(payload, key, actor_id, job_id):
        imported.append((payload, key, actor_id, job_id))
        return "authorization-1", True

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=factory,
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=import_reviewed,
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        first, repeated = await asyncio.gather(
            client.post(
                "/v1/correction/jobs",
                files=multipart(source, "api-job"),
                headers={"x-actor": "actor-1"},
            ),
            client.post(
                "/v1/correction/jobs",
                files=multipart(source, "api-job"),
                headers={"x-actor": "actor-1"},
            ),
        )
        assert {first.status_code, repeated.status_code}.issubset({200, 202})
        planned = await wait_for_state(client, "api-job", {"awaiting_plan_review"})
        assert factory_calls == 1

        bundle = await client.get(
            "/v1/correction/jobs/api-job/plan-review-bundle",
            headers={"x-actor": "actor-1"},
        )
        assert bundle.status_code == 200
        assert bundle.headers["etag"]
        preflight = await client.options(
            "/v1/correction/jobs/api-job/reviewed-authorizations",
            headers={
                "origin": "http://127.0.0.1:5173",
                "access-control-request-method": "POST",
                "access-control-request-headers": "content-type,idempotency-key",
            },
        )
        assert preflight.status_code == 200
        assert "idempotency-key" in preflight.headers["access-control-allow-headers"].casefold()
        imported_response = await client.post(
            "/v1/correction/jobs/api-job/reviewed-authorizations",
            content=b'{"manifest":"reviewed"}',
            headers={
                "x-actor": "actor-1",
                "idempotency-key": "import-api-job",
                "content-type": (
                    "application/vnd.image-correction.reviewed-authorization+json;version=1"
                ),
            },
        )
        assert imported_response.status_code == 201
        assert imported_response.json() == {
            "authorization_id": "authorization-1",
            "created": True,
        }
        assert imported == [(b'{"manifest":"reviewed"}', "import-api-job", "actor-1", "api-job")]

        forbidden = await client.get(
            "/v1/correction/jobs/api-job",
            headers={"x-actor": "actor-2"},
        )
        assert forbidden.status_code == 403
        unauthenticated = await client.get("/v1/correction/jobs/api-job")
        assert unauthenticated.status_code == 401

        cancelled = await client.post(
            "/v1/correction/jobs/api-job/cancel",
            json={"expected_etag": planned["etag"]},
            headers={"x-actor": "actor-1"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] == "cancelled"


@pytest.mark.asyncio
async def test_api_missing_jobs_and_invalid_review_inputs_fail_closed(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    headers = {"x-actor": "actor-1"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        live = await client.get("/health/live")
        assert live.json() == {"status": "live"}
        missing = await client.get("/v1/correction/jobs/missing", headers=headers)
        assert (missing.status_code, missing.json()["error"]) == (404, "correction_job_not_found")
        missing_bundle = await client.get(
            "/v1/correction/jobs/missing/plan-review-bundle", headers=headers
        )
        assert (missing_bundle.status_code, missing_bundle.json()["error"]) == (
            404,
            "correction_job_not_found",
        )
        missing_import = await client.post(
            "/v1/correction/jobs/missing/reviewed-authorizations", headers=headers
        )
        assert (missing_import.status_code, missing_import.json()["error"]) == (
            404,
            "correction_job_not_found",
        )
        missing_cancel = await client.post(
            "/v1/correction/jobs/missing/cancel",
            json={"expected_etag": "a" * 64},
            headers=headers,
        )
        assert (missing_cancel.status_code, missing_cancel.json()["error"]) == (
            409,
            "correction_cancel_conflict",
        )
        missing_review = await client.post(
            "/v1/correction/jobs/missing/candidate-review",
            json={"expected_etag": "a" * 64, "decision": "accept"},
            headers=headers,
        )
        assert (missing_review.status_code, missing_review.json()["error"]) == (
            409,
            "candidate_review_conflict",
        )

        accepted = await client.post(
            "/v1/correction/jobs",
            files=multipart(source, "invalid-review-job"),
            headers=headers,
        )
        assert accepted.status_code == 202
        planned = await wait_for_state(client, "invalid-review-job", {"awaiting_plan_review"})
        id_ = "/v1/correction/jobs/invalid-review-job"
        unknown_authorization = await client.post(
            f"{id_}/plan-review",
            json={"expected_etag": planned["etag"], "authorization_id": "missing"},
            headers=headers,
        )
        assert (unknown_authorization.status_code, unknown_authorization.json()["error"]) == (
            404,
            "plan_review_authorization_not_found",
        )
        for invalid_headers in (
            headers,
            {**headers, "content-type": "application/json", "idempotency-key": "import-1"},
            {
                **headers,
                "content-type": "application/vnd.image-correction."
                "reviewed-authorization+json;version=1",
            },
        ):
            rejected = await client.post(
                f"{id_}/reviewed-authorizations",
                content=b'{"manifest":"reviewed"}',
                headers=invalid_headers,
            )
            assert (rejected.status_code, rejected.json()["error"]) == (
                422,
                "reviewed_authorization_invalid",
            )
        duplicate_json = await client.post(
            f"{id_}/cancel",
            content=b'{"expected_etag":"a","expected_etag":"b"}',
            headers={**headers, "content-type": "application/json"},
        )
        assert (duplicate_json.status_code, duplicate_json.json()["error"]) == (
            422,
            "correction_cancel_invalid",
        )
        preserved = await client.get(id_, headers=headers)
        assert preserved.json()["state"] == "awaiting_plan_review"


@pytest.mark.asyncio
async def test_api_other_actor_cannot_read_or_mutate_existing_job(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    imported: list[bytes] = []

    def import_reviewed(payload, *_args):  # type: ignore[no-untyped-def]
        imported.append(payload)
        return "authorization-1", True

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda authorization_id, _actor_id: PlanReviewAuthorization(
            authorization_id=authorization_id
        ),
        review_importer=import_reviewed,
        authorize_request=authorize,
    )
    owner = {"x-actor": "actor-1"}
    outsider = {"x-actor": "actor-2"}
    job_id = "owned-api-job"
    url = f"/v1/correction/jobs/{job_id}"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        submitted = await client.post(
            "/v1/correction/jobs", files=multipart(source, job_id), headers=owner
        )
        assert submitted.status_code == 202
        planned = await wait_for_state(client, job_id, {"awaiting_plan_review"})
        record = register_route_authorization(runtime, job_id)
        attempts = (
            await client.post(
                "/v1/correction/jobs", files=multipart(source, job_id), headers=outsider
            ),
            await client.get(url, headers=outsider),
            await client.get(f"{url}/plan-review-bundle", headers=outsider),
            await client.post(
                f"{url}/reviewed-authorizations",
                content=b'{"manifest":"reviewed"}',
                headers={
                    **outsider,
                    "idempotency-key": "outsider-import",
                    "content-type": (
                        "application/vnd.image-correction.reviewed-authorization+json;version=1"
                    ),
                },
            ),
            await client.post(
                f"{url}/plan-review",
                json={
                    "expected_etag": planned["etag"],
                    "authorization_id": record.authorization_id,
                },
                headers=outsider,
            ),
            await client.post(
                f"{url}/candidate-review",
                json={"expected_etag": planned["etag"], "decision": "accept"},
                headers=outsider,
            ),
            await client.post(
                f"{url}/cancel", json={"expected_etag": planned["etag"]}, headers=outsider
            ),
        )
        assert [(item.status_code, item.json()) for item in attempts] == [
            (403, {"error": "correction_job_forbidden"})
        ] * len(attempts)
        assert imported == []
        still_planned = await client.get(url, headers=owner)
        assert still_planned.status_code == 200
        assert without_clock(still_planned.json()) == without_clock(planned)


@pytest.mark.asyncio
async def test_api_stale_etags_do_not_advance_plan_candidate_or_cancel(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    runtime = reviewable_runtime(project_tmp, calls)
    source = png_bytes()
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda authorization_id, _actor_id: PlanReviewAuthorization(
            authorization_id=authorization_id
        ),
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    headers = {"x-actor": "actor-1"}
    job_id = "stale-api-job"
    url = f"/v1/correction/jobs/{job_id}"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        submitted = await client.post(
            "/v1/correction/jobs", files=multipart(source, job_id), headers=headers
        )
        assert submitted.status_code == 202
        planned = await wait_for_state(client, job_id, {"awaiting_plan_review"})
        assert submitted.json()["etag"] != planned["etag"]
        record = register_route_authorization(runtime, job_id)

        stale_cancel = await client.post(
            f"{url}/cancel", json={"expected_etag": submitted.json()["etag"]}, headers=headers
        )
        stale_plan = await client.post(
            f"{url}/plan-review",
            json={
                "expected_etag": submitted.json()["etag"],
                "authorization_id": record.authorization_id,
            },
            headers=headers,
        )
        assert (stale_cancel.status_code, stale_cancel.json()) == (
            409,
            {"error": "correction_cancel_conflict"},
        )
        assert (stale_plan.status_code, stale_plan.json()) == (
            409,
            {"error": "plan_review_conflict"},
        )
        unchanged = await client.get(url, headers=headers)
        assert without_clock(unchanged.json()) == without_clock(planned)
        assert calls == []

        authorized = await client.post(
            f"{url}/plan-review",
            json={"expected_etag": planned["etag"], "authorization_id": record.authorization_id},
            headers=headers,
        )
        assert authorized.status_code == 202
        candidate = await wait_for_state(client, job_id, {"awaiting_candidate_review"})
        assert calls == [record.authorization_id]
        stale_review = await client.post(
            f"{url}/candidate-review",
            json={"expected_etag": planned["etag"], "decision": "accept"},
            headers=headers,
        )
        assert (stale_review.status_code, stale_review.json()) == (
            409,
            {"error": "candidate_review_conflict"},
        )
        still_candidate = await client.get(url, headers=headers)
        assert without_clock(still_candidate.json()) == without_clock(candidate)

        accepted = await client.post(
            f"{url}/candidate-review",
            json={"expected_etag": candidate["etag"], "decision": "accept"},
            headers=headers,
        )
        assert accepted.status_code == 200
        assert accepted.json()["state"] == "completed"
        assert calls == [record.authorization_id]


@pytest.mark.parametrize(
    "malformation",
    ("source_count", "duplicate_json", "extra_part", "metadata_type", "source_type"),
)
@pytest.mark.asyncio
async def test_api_malformed_submission_creates_no_durable_job(
    project_tmp: Path, malformation: str
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    job_id = f"malformed-{malformation}"
    encoded_metadata = metadata(source, job_id)
    if malformation == "source_count":
        payload = json.loads(encoded_metadata)
        payload["source_byte_count"] += 1
        encoded_metadata = json.dumps(payload).encode()
    elif malformation == "duplicate_json":
        encoded_metadata = encoded_metadata[:-1] + b',"source_byte_count":1}'
    files = [
        (
            "metadata",
            (
                "metadata.json",
                encoded_metadata,
                "text/plain" if malformation == "metadata_type" else "application/json",
            ),
        ),
        (
            "source",
            (
                "source.png",
                source,
                "text/plain" if malformation == "source_type" else "image/png",
            ),
        ),
    ]
    if malformation == "extra_part":
        files.append(("other", ("other.bin", b"unexpected", "application/octet-stream")))
    planning_calls = 0

    def planning_factory(submission, source_bytes):  # type: ignore[no-untyped-def]
        nonlocal planning_calls
        planning_calls += 1
        return gate_invocation(project_tmp, submission.planning_request, source_bytes)

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=planning_factory,
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        rejected = await client.post(
            "/v1/correction/jobs", files=files, headers={"x-actor": "actor-1"}
        )
        assert (rejected.status_code, rejected.json()) == (
            422,
            {"error": "correction_submission_invalid"},
        )
        assert runtime.store.get_job(job_id) is None
        assert planning_calls == 0


@pytest.mark.parametrize(
    ("decision", "expected_state", "expected_reason"),
    [
        ("accept", "completed", "candidate_accepted_by_review"),
        ("reject", "needs_review", "candidate_routes_exhausted"),
    ],
)
@pytest.mark.asyncio
async def test_api_review_authorization_runs_candidate_then_human_decides(
    project_tmp: Path,
    decision: str,
    expected_state: str,
    expected_reason: str,
) -> None:
    runtime = composed_runtime(project_tmp)
    candidate_calls: list[str] = []
    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="test-editor-domain",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=lambda _job_id: True,
                execute=lambda context: (
                    candidate_calls.append(context.authorization_id)
                    or passed_result(context.job_id)
                ),
                cancel_and_cleanup=lambda _job_id: None,
            ),
        ),
        settings=candidate_settings(),
    )
    source = png_bytes()
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda authorization_id, _actor_id: PlanReviewAuthorization(
            authorization_id=authorization_id
        ),
        review_importer=lambda *_args: ("route-authorization", True),
        authorize_request=authorize,
    )
    headers = {"x-actor": "actor-1"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        submitted = await client.post(
            "/v1/correction/jobs",
            files=multipart(source, "reviewed-candidate-job"),
            headers=headers,
        )
        assert submitted.status_code == 202
        planned = await wait_for_state(client, "reviewed-candidate-job", {"awaiting_plan_review"})
        record = register_route_authorization(runtime, "reviewed-candidate-job")
        authorized = await client.post(
            "/v1/correction/jobs/reviewed-candidate-job/plan-review",
            json={
                "expected_etag": planned["etag"],
                "authorization_id": record.authorization_id,
            },
            headers=headers,
        )
        assert authorized.status_code == 202
        paused = await wait_for_state(
            client, "reviewed-candidate-job", {"awaiting_candidate_review"}
        )
        assert candidate_calls == [record.authorization_id]
        accepted = await client.post(
            "/v1/correction/jobs/reviewed-candidate-job/candidate-review",
            json={"expected_etag": paused["etag"], "decision": decision},
            headers=headers,
        )
        assert accepted.status_code in {200, 202}
        final = await wait_for_state(client, "reviewed-candidate-job", {expected_state})
        assert final["reason_code"] == expected_reason
        assert candidate_calls == [record.authorization_id]


@pytest.mark.parametrize("fail_state_read", [False, True])
@pytest.mark.asyncio
async def test_plan_review_handoff_waits_for_previous_owner_without_losing_capacity(
    project_tmp: Path,
    fail_state_read: bool,
    monkeypatch,
) -> None:
    calls: list[str] = []
    runtime = reviewable_runtime(project_tmp, calls)
    original_planning = runtime.execute_planning
    planning_paused = asyncio.Event()
    release_planning = asyncio.Event()

    async def held_planning(submission, invocation):  # type: ignore[no-untyped-def]
        result = await original_planning(submission, invocation)
        planning_paused.set()
        await release_planning.wait()
        return result

    runtime.execute_planning = held_planning  # type: ignore[method-assign]
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    source = png_bytes()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
        metadata(source, "handoff-plan-job")
    )
    try:
        await dispatcher.submit(envelope, source, "actor-1")
        await asyncio.wait_for(planning_paused.wait(), timeout=2.0)
        planned = runtime.store.get_job("handoff-plan-job")
        assert planned is not None and planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        record = register_route_authorization(runtime, planned.job_id)
        queued = await dispatcher.authorize_candidates(
            planned.job_id,
            authorization=PlanReviewAuthorization(authorization_id=record.authorization_id),
            expected_etag=planned.etag,
            actor_id="actor-1",
        )
        assert queued.state is CorrectionJobState.CANDIDATE_QUEUED
        assert len(dispatcher._tasks) == 1
        assert len(dispatcher._pending_starts) == 1
        with pytest.raises(CorrectionRuntimeError, match="ETag is stale"):
            await dispatcher.authorize_candidates(
                planned.job_id,
                authorization=PlanReviewAuthorization(authorization_id=record.authorization_id),
                expected_etag=planned.etag,
                actor_id="actor-1",
            )
        assert len(dispatcher._pending_starts) == 1
        original_get_job = runtime.store.get_job
        state_read_failed = threading.Event()
        if fail_state_read:
            inject_failure = True

            def transient_read_failure(job_id: str):
                nonlocal inject_failure
                if inject_failure:
                    inject_failure = False
                    state_read_failed.set()
                    raise OSError("test-only transient SQLite read failure")
                return original_get_job(job_id)

            monkeypatch.setattr(runtime.store, "get_job", transient_read_failure)
        release_planning.set()
        if fail_state_read:
            assert await asyncio.to_thread(state_read_failed.wait, 2.0)
        # Bound the wait by wall time, not loop turns: the handoff runs on worker threads.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            current = original_get_job(planned.job_id)
            if (
                current is not None
                and current.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
            ):
                break
            await asyncio.sleep(0.005)
        else:
            raise AssertionError("pending candidate did not start after planning owner exited")
        assert calls == [record.authorization_id]
    finally:
        release_planning.set()
        await dispatcher.close()
    assert dispatcher._pending_starts == {}
    assert dispatcher._tasks == {}


@pytest.mark.asyncio
async def test_candidate_reject_handoff_starts_exhaustion_after_previous_owner_exits(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    runtime = reviewable_runtime(project_tmp, calls)
    original_run = runtime.run_candidates
    first_paused = asyncio.Event()
    release_first = asyncio.Event()
    second_finished = asyncio.Event()
    runs = 0

    async def held_first_candidate(job_id, *, expected_etag):  # type: ignore[no-untyped-def]
        nonlocal runs
        result = await original_run(job_id, expected_etag=expected_etag)
        runs += 1
        if runs == 1:
            first_paused.set()
            await release_first.wait()
        else:
            second_finished.set()
        return result

    runtime.run_candidates = held_first_candidate  # type: ignore[method-assign]
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    source = png_bytes()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
        metadata(source, "handoff-reject-job")
    )
    try:
        await dispatcher.submit(envelope, source, "actor-1")
        # Bound the wait by wall time, not loop turns: planning runs on a worker thread.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            planned = runtime.store.get_job("handoff-reject-job")
            if planned is not None and planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW:
                break
            await asyncio.sleep(0.005)
        else:
            raise AssertionError("planning did not pause for review")
        record = register_route_authorization(runtime, planned.job_id)
        await dispatcher.authorize_candidates(
            planned.job_id,
            authorization=PlanReviewAuthorization(authorization_id=record.authorization_id),
            expected_etag=planned.etag,
            actor_id="actor-1",
        )
        await asyncio.wait_for(first_paused.wait(), timeout=2.0)
        paused = runtime.store.get_job(planned.job_id)
        assert paused is not None and paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        rejected = await dispatcher.review_candidate(
            planned.job_id,
            decision=CandidateReviewDecision.REJECT,
            expected_etag=paused.etag,
            actor_id="actor-1",
        )
        assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED
        assert len(dispatcher._tasks) == 1
        assert len(dispatcher._pending_starts) == 1
        release_first.set()
        await asyncio.wait_for(second_finished.wait(), timeout=2.0)
        final = runtime.store.get_job(planned.job_id)
        assert final is not None and final.state is CorrectionJobState.NEEDS_REVIEW
        assert final.reason_code == "candidate_routes_exhausted"
        assert calls == [record.authorization_id]
    finally:
        release_first.set()
        await dispatcher.close()
    assert dispatcher._pending_starts == {}
    assert dispatcher._tasks == {}


@pytest.mark.parametrize(
    ("action", "fail_state_read"),
    [("cancel", False), ("cancel", True), ("shutdown", False)],
)
@pytest.mark.asyncio
async def test_pending_handoff_is_discarded_on_cancel_or_shutdown(
    project_tmp: Path, action: str, fail_state_read: bool, monkeypatch
) -> None:
    calls: list[str] = []
    runtime = reviewable_runtime(project_tmp, calls)
    original_planning = runtime.execute_planning
    planning_paused = asyncio.Event()
    release_planning = asyncio.Event()

    async def held_planning(submission, invocation):  # type: ignore[no-untyped-def]
        result = await original_planning(submission, invocation)
        planning_paused.set()
        await release_planning.wait()
        return result

    runtime.execute_planning = held_planning  # type: ignore[method-assign]
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    source = png_bytes()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
        metadata(source, f"handoff-{action}-job")
    )
    try:
        await dispatcher.submit(envelope, source, "actor-1")
        await asyncio.wait_for(planning_paused.wait(), timeout=2.0)
        job = runtime.store.get_job(envelope.request.request_id)
        assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        record = register_route_authorization(runtime, job.job_id)
        queued = await dispatcher.authorize_candidates(
            job.job_id,
            authorization=PlanReviewAuthorization(authorization_id=record.authorization_id),
            expected_etag=job.etag,
            actor_id="actor-1",
        )
        assert queued.state is CorrectionJobState.CANDIDATE_QUEUED
        assert len(dispatcher._pending_starts) == 1
        predecessor = dispatcher._tasks[job.job_id]
        if action == "cancel":
            cancelled = await dispatcher.cancel(
                job.job_id,
                expected_etag=queued.etag,
                actor_id="actor-1",
            )
            assert cancelled.state is CorrectionJobState.CANCELLED
            if fail_state_read:
                original_get_job = runtime.store.get_job
                inject_failure = True

                def transient_read_failure(job_id: str):
                    nonlocal inject_failure
                    if inject_failure:
                        inject_failure = False
                        raise OSError("test-only transient SQLite read failure")
                    return original_get_job(job_id)

                monkeypatch.setattr(runtime.store, "get_job", transient_read_failure)
            release_planning.set()
            await asyncio.wait_for(predecessor, timeout=2.0)
            successor = dispatcher._tasks.get(job.job_id)
            if successor is not None:
                await asyncio.wait_for(successor, timeout=2.0)
        else:
            await asyncio.wait_for(dispatcher.close(), timeout=2.0)
        assert dispatcher._pending_starts == {}
        assert dispatcher._tasks == {}
        assert calls == []
        current = runtime.store.get_job(job.job_id)
        assert current is not None
        assert current.state is (
            CorrectionJobState.CANCELLED
            if action == "cancel"
            else CorrectionJobState.CANDIDATE_QUEUED
        )
    finally:
        release_planning.set()
        await dispatcher.close()


@pytest.mark.asyncio
async def test_api_background_failure_is_durable_not_orphaned(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()

    async def fail(_invocation: object) -> object:
        raise RuntimeError("test-only failure")

    runtime._requirements.coordinator.run = fail  # type: ignore[method-assign]
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        accepted = await client.post(
            "/v1/correction/jobs",
            files=multipart(source, "failed-job"),
            headers={"x-actor": "actor-1"},
        )
        assert accepted.status_code == 202
        failed = await wait_for_state(client, "failed-job", {"needs_review"})
        assert failed["reason_code"] == "planning_outcome_ambiguous"


@pytest.mark.asyncio
async def test_api_accepts_past_its_slots_and_keeps_the_rest_in_line(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    release = asyncio.Event()

    async def block(_invocation: object) -> object:
        await release.wait()
        raise RuntimeError("test release")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(concurrent=2),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        responses = []
        for job_id in ("capacity-1", "capacity-2", "capacity-3"):
            responses.append(
                await client.post(
                    "/v1/correction/jobs",
                    files=multipart(source, job_id),
                    headers={"x-actor": "actor-1"},
                )
            )
        assert [item.status_code for item in responses] == [202, 202, 202]
        third = responses[-1].json()
        assert third["state"] == "queued" and third["queue"]["phase"] == "waiting"
        assert runtime.store.get_job("capacity-3") is None
        release.set()
        await wait_for_state(client, "capacity-3", {"needs_review"})


@pytest.mark.asyncio
async def test_api_runs_only_configured_active_jobs_and_drains_durable_queue(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    releases = {job_id: asyncio.Event() for job_id in ("slot-1", "slot-2", "slot-3")}
    started: list[str] = []

    async def block(invocation) -> object:
        job_id = invocation.request.request_id
        started.append(job_id)
        await releases[job_id].wait()
        raise RuntimeError("test release")

    runtime._requirements.coordinator.run = block  # type: ignore[method-assign]
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(concurrent=2),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        responses = [
            await client.post(
                "/v1/correction/jobs",
                files=multipart(source, job_id),
                headers={"x-actor": "actor-1"},
            )
            for job_id in releases
        ]
        assert [item.status_code for item in responses] == [202, 202, 202]
        for _ in range(100):
            if len(started) == 2:
                break
            await asyncio.sleep(0.005)
        assert started == ["slot-1", "slot-2"]
        # It waits in the queue: no store row, no image in memory, a place in line.
        assert runtime.store.get_job("slot-3") is None
        waiting = await client.get("/v1/correction/jobs/slot-3", headers={"x-actor": "actor-1"})
        assert waiting.json()["state"] == "queued" and waiting.json()["queue"]["position"] == 1

        releases["slot-1"].set()
        for _ in range(100):
            if "slot-3" in started:
                break
            await asyncio.sleep(0.005)
        assert started == ["slot-1", "slot-2", "slot-3"]
        releases["slot-2"].set()
        releases["slot-3"].set()


@pytest.mark.asyncio
async def test_api_restart_resumes_only_safe_queued_work(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": "restart-job", "output_dir": "runs/restart-job"}
    )
    runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-restart-job",
        evaluated_at=datetime.now(UTC),
    )
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        resumed = await wait_for_state(
            client,
            "restart-job",
            {CorrectionJobState.AWAITING_PLAN_REVIEW.value},
        )
        assert resumed["state"] == CorrectionJobState.AWAITING_PLAN_REVIEW.value


@pytest.mark.asyncio
async def test_api_request_deadline_wraps_the_complete_endpoint(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": "slow-import", "output_dir": "runs/slow-import"}
    )
    runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-slow-import",
        evaluated_at=datetime.now(UTC),
    )
    started_import = threading.Event()
    finished = threading.Event()
    release_import = threading.Event()

    def slow_import(*_args):  # type: ignore[no-untyped-def]
        started_import.set()
        try:
            assert release_import.wait(timeout=15.0)
        finally:
            finished.set()
        return "authorization-1", True

    app = create_correction_jobs_app(
        runtime=runtime,
        limits=replace(api_limits(), request_timeout_seconds=1.0),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=slow_import,
        authorize_request=authorize,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        try:
            async with asyncio.timeout(10.0):
                response = await client.post(
                    "/v1/correction/jobs/slow-import/reviewed-authorizations",
                    content=b'{"manifest":"reviewed"}',
                    headers={
                        "x-actor": "actor-1",
                        "idempotency-key": "slow-import-1",
                        "content-type": (
                            "application/vnd.image-correction.reviewed-authorization+json;version=1"
                        ),
                    },
                )
            # Prove the HTTP response precedes the worker's release even on a loaded CI host.
            assert started_import.is_set()
            assert response.status_code == 408
            assert response.json() == {"error": "correction_request_timeout"}
            assert not finished.is_set()
        finally:
            release_import.set()
    assert finished.is_set()


@pytest.mark.asyncio
async def test_api_request_deadline_cancels_slow_async_body(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": "slow-body", "output_dir": "runs/slow-body"}
    )
    submitted = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-slow-body",
        evaluated_at=datetime.now(UTC),
    )
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=replace(api_limits(), request_timeout_seconds=0.05),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )

    async def slow_body():  # type: ignore[no-untyped-def]
        await asyncio.sleep(0.2)
        yield json.dumps({"expected_etag": submitted.job.etag}).encode()

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        started = time.perf_counter()
        response = await client.post(
            "/v1/correction/jobs/slow-body/cancel",
            content=slow_body(),
            headers={"x-actor": "actor-1", "content-type": "application/json"},
        )
        elapsed = time.perf_counter() - started

    assert response.status_code == 408
    assert elapsed < 0.15


@pytest.mark.asyncio
async def test_dispatcher_shutdown_drains_timed_out_blocking_submission(
    project_tmp: Path,
    monkeypatch,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    started = threading.Event()
    release = threading.Event()
    original_prepare = runtime.prepare

    def slow_prepare(*args, **kwargs):  # type: ignore[no-untyped-def]
        started.set()
        assert release.wait(timeout=2.0)
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(runtime, "prepare", slow_prepare)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=replace(
            api_limits(),
            request_timeout_seconds=0.1,
            shutdown_timeout_seconds=0.02,
        ),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    lifespan = app.router.lifespan_context(app)
    await lifespan.__aenter__()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            began = time.perf_counter()
            response = await client.post(
                "/v1/correction/jobs",
                files=multipart(source, "shutdown-drain"),
                headers={"x-actor": "actor-1"},
            )
            assert response.status_code == 408
            assert time.perf_counter() - began < 0.2
            assert started.is_set()
        closing = asyncio.create_task(lifespan.__aexit__(None, None, None))
        await asyncio.sleep(0.05)
        assert not closing.done()
        release.set()
        await closing
    finally:
        release.set()


@pytest.mark.asyncio
async def test_dispatcher_repeated_cancel_drains_planning_cleanup_before_exit(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    planning_started = asyncio.Event()
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()

    async def blocking_gate(_invocation):  # type: ignore[no-untyped-def]
        planning_started.set()
        try:
            await asyncio.Future()
        finally:
            cleanup_started.set()
            await release_cleanup.wait()

    runtime._requirements.coordinator.run = blocking_gate  # type: ignore[method-assign]
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=replace(api_limits(), shutdown_timeout_seconds=0.02),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp,
            submission.planning_request,
            source_bytes,
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    lifespan = app.router.lifespan_context(app)
    await lifespan.__aenter__()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/v1/correction/jobs",
                files=multipart(source, "planning-shutdown-drain"),
                headers={"x-actor": "actor-1"},
            )
            assert response.status_code == 202
            await planning_started.wait()
        closing = asyncio.create_task(lifespan.__aexit__(None, None, None))
        await cleanup_started.wait()
        closing.cancel()
        await asyncio.sleep(0)
        closing.cancel()
        await asyncio.sleep(0.05)
        assert not closing.done()
        release_cleanup.set()
        with pytest.raises(asyncio.CancelledError):
            await closing
        durable = runtime.store.get_job("planning-shutdown-drain")
        assert durable is not None
        assert durable.state is CorrectionJobState.NEEDS_REVIEW
        assert durable.reason_code == "planning_outcome_ambiguous"
    finally:
        release_cleanup.set()
