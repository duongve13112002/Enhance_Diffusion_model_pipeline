"""Deliverable and review-candidate routes: owner only, header equals record, bytes re-hashed."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx
import pytest
from test_correction_jobs_api import (
    api_limits,
    authorize,
    multipart,
    register_route_authorization,
    reviewable_runtime,
    wait_for_state,
)
from test_correction_runtime import gate_invocation, png_bytes

from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_jobs_api import (
    PlanReviewAuthorization,
    create_correction_jobs_app,
)

OWNER = {"x-actor": "actor-1"}
STRANGER = {"x-actor": "actor-2"}
JOB = "deliverable-job"


@asynccontextmanager
async def served_job(project_tmp: Path, *, park: bool = True) -> AsyncIterator[tuple]:
    """A job parked on its candidate review (or at plan review), served by the real app."""

    runtime = reviewable_runtime(project_tmp, [])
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
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        submitted = await client.post(
            "/v1/correction/jobs", files=multipart(png_bytes(), JOB), headers=OWNER
        )
        assert submitted.status_code == 202
        planned = await wait_for_state(client, JOB, {"awaiting_plan_review"})
        if park:
            record = register_route_authorization(runtime, JOB)
            authorized = await client.post(
                f"/v1/correction/jobs/{JOB}/plan-review",
                json={
                    "expected_etag": planned["etag"],
                    "authorization_id": record.authorization_id,
                },
                headers=OWNER,
            )
            assert authorized.status_code == 202
            planned = await wait_for_state(client, JOB, {"awaiting_candidate_review"})
        yield runtime, client, planned


@pytest.mark.asyncio
async def test_owner_reads_the_review_candidate_with_headers_equal_to_the_record(
    project_tmp,
) -> None:
    async with served_job(project_tmp) as (runtime, client, parked):
        stored = runtime.store.current_deliverable(JOB)
        assert stored is not None
        for path in (
            f"/v1/correction/jobs/{JOB}/deliverable",
            f"/v1/correction/jobs/{JOB}/candidates/0",
        ):
            response = await client.get(path, headers=OWNER)
            assert response.status_code == 200, path
            assert hashlib.sha256(response.content).hexdigest() == stored.sha256
            assert response.headers["x-image-status"] == "awaiting_review"
            assert response.headers["x-image-sha256"] == stored.sha256
            assert response.headers["x-image-reason-codes"] == ",".join(stored.label.reason_codes)
            assert "x-image-unmet-requirements" not in response.headers
            # The test double's candidate bytes carry no image signature, so none is claimed.
            assert response.headers["content-type"] == "application/octet-stream"
            assert response.content == runtime.store.read_artifact(stored.artifact_id)
        receipt = parked["deliverable"]
        assert receipt == {
            "kind": "raw_candidate",
            "sha256": stored.sha256,
            "label": "awaiting_review",
            "reason_codes": list(stored.label.reason_codes),
            "unmet_requirement_ids": [],
        }


def test_media_type_comes_from_the_image_signature_only() -> None:
    from image_correction.correction_jobs_api import _sniffed_image_media_type

    assert _sniffed_image_media_type(png_bytes()) == "image/png"
    assert _sniffed_image_media_type(b"\xff\xd8\xff\xe0jpeg") == "image/jpeg"
    assert _sniffed_image_media_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert _sniffed_image_media_type(b"GIF89a") == "application/octet-stream"
    assert _sniffed_image_media_type(b"") == "application/octet-stream"


@pytest.mark.asyncio
async def test_receipt_omits_the_deliverable_while_the_job_has_no_image(project_tmp) -> None:
    async with served_job(project_tmp, park=False) as (_runtime, client, planned):
        assert "deliverable" not in planned
        response = await client.get(f"/v1/correction/jobs/{JOB}/deliverable", headers=OWNER)
        assert response.status_code == 409
        assert response.json() == {"error": "job_has_no_deliverable"}
        assert "x-image-status" not in response.headers
        candidate = await client.get(f"/v1/correction/jobs/{JOB}/candidates/0", headers=OWNER)
        assert candidate.status_code == 409
        assert candidate.json() == {"error": "job_not_awaiting_review"}


@pytest.mark.asyncio
@pytest.mark.parametrize("park", [True, False])
async def test_another_actor_gets_404_on_both_routes(project_tmp, park: bool) -> None:
    async with served_job(project_tmp, park=park) as (_runtime, client, _state):
        missing = await client.get("/v1/correction/jobs/no-such-job/deliverable", headers=OWNER)
        for path in (
            f"/v1/correction/jobs/{JOB}/deliverable",
            f"/v1/correction/jobs/{JOB}/candidates/0",
        ):
            response = await client.get(path, headers=STRANGER)
            assert response.status_code == 404, path
            assert response.json() == {"error": "correction_job_not_found"}
            assert "x-image-status" not in response.headers
            assert response.json() == missing.json()
        unauthenticated = await client.get(f"/v1/correction/jobs/{JOB}/deliverable")
        assert unauthenticated.status_code == 401


@pytest.mark.asyncio
async def test_candidate_route_serves_only_the_parked_candidate(project_tmp) -> None:
    async with served_job(project_tmp) as (_runtime, client, _parked):
        for ordinal in ("1", "7", "-1"):
            response = await client.get(
                f"/v1/correction/jobs/{JOB}/candidates/{ordinal}", headers=OWNER
            )
            assert response.status_code == 404
            assert response.json() == {"error": "candidate_not_found"}
        invalid = await client.get(f"/v1/correction/jobs/{JOB}/candidates/abc", headers=OWNER)
        assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_accepted_job_serves_its_passed_deliverable_and_closes_the_review_route(
    project_tmp,
) -> None:
    async with served_job(project_tmp) as (runtime, client, parked):
        accepted = await client.post(
            f"/v1/correction/jobs/{JOB}/candidate-review",
            json={"expected_etag": parked["etag"], "decision": "accept"},
            headers=OWNER,
        )
        assert accepted.status_code in {200, 202}
        final = await wait_for_state(client, JOB, {"completed"})
        response = await client.get(f"/v1/correction/jobs/{JOB}/deliverable", headers=OWNER)
        stored = runtime.store.current_deliverable(JOB)
        assert stored is not None
        assert response.status_code == 200
        assert response.headers["x-image-status"] == "passed"
        assert response.headers["x-image-reason-codes"] == ""
        assert response.headers["x-image-sha256"] == stored.sha256
        assert hashlib.sha256(response.content).hexdigest() == stored.sha256
        assert final["deliverable"]["label"] == "passed"
        assert final["deliverable"]["unmet_requirement_ids"] == []
        review = await client.get(f"/v1/correction/jobs/{JOB}/candidates/0", headers=OWNER)
        assert review.status_code == 409
        assert review.json() == {"error": "job_not_awaiting_review"}


@pytest.mark.asyncio
async def test_bytes_that_no_longer_hash_to_the_record_are_refused(project_tmp) -> None:
    async with served_job(project_tmp) as (runtime, client, _parked):
        stored = runtime.store.current_deliverable(JOB)
        assert stored is not None
        image = next(
            item
            for item in runtime.store.artifacts_for_job(JOB)
            if item.artifact_id == stored.artifact_id
        )
        assert image.kind is CorrectionArtifactKind.RAW_CANDIDATE
        path = Path(runtime.store.artifact_root) / image.relative_path
        original = path.read_bytes()
        path.write_bytes(original[:-1] + bytes([original[-1] ^ 0xFF]))
        for route in ("deliverable", "candidates/0"):
            response = await client.get(f"/v1/correction/jobs/{JOB}/{route}", headers=OWNER)
            assert response.status_code == 500, route
            assert response.json() == {"error": "deliverable_integrity_failed"}
            assert "x-image-status" not in response.headers


@pytest.mark.asyncio
async def test_a_record_digest_that_differs_from_the_stored_bytes_is_refused(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    async with served_job(project_tmp) as (runtime, client, _parked):
        real = runtime.store.current_deliverable(JOB)
        assert real is not None
        # The artifact row and bytes agree; only the deliverable record names another digest.
        monkeypatch.setattr(
            runtime.store, "current_deliverable", lambda _job_id: replace(real, sha256="0" * 64)
        )
        for route in ("deliverable", "candidates/0"):
            response = await client.get(f"/v1/correction/jobs/{JOB}/{route}", headers=OWNER)
            assert response.status_code == 500, route
            assert response.json() == {"error": "deliverable_integrity_failed"}
            assert "x-image-status" not in response.headers
            assert "x-image-sha256" not in response.headers


@pytest.mark.asyncio
async def test_a_job_that_completed_before_a_cancel_request_still_serves_its_image(
    project_tmp,
) -> None:
    from image_correction.correction_jobs import CorrectionJobConflictError

    async with served_job(project_tmp) as (runtime, client, parked):
        accepted = await client.post(
            f"/v1/correction/jobs/{JOB}/candidate-review",
            json={"expected_etag": parked["etag"], "decision": "accept"},
            headers=OWNER,
        )
        assert accepted.status_code in {200, 202}
        final = await wait_for_state(client, JOB, {"completed"})
        with suppress(CorrectionJobConflictError):
            runtime.store.request_cancel(JOB, expected_etag=str(final["etag"]))
        response = await client.get(f"/v1/correction/jobs/{JOB}/deliverable", headers=OWNER)
        assert response.status_code == 200
        assert response.headers["x-image-status"] == "passed"
        status = await client.get(f"/v1/correction/jobs/{JOB}", headers=OWNER)
        assert status.json()["state"] == "completed"
        assert status.json()["deliverable"]["label"] == "passed"


@pytest.mark.asyncio
async def test_a_revoked_reference_withdraws_the_served_image(project_tmp) -> None:
    async with served_job(project_tmp) as (runtime, client, _parked):
        runtime.store.purge_auto_reference_images(JOB, reason="rights_revoked")
        response = await client.get(f"/v1/correction/jobs/{JOB}/deliverable", headers=OWNER)
        assert response.status_code == 409
        assert response.json() == {"error": "deliverable_revoked"}
        assert "x-image-status" not in response.headers
