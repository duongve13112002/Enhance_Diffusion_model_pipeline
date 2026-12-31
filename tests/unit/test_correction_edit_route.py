"""R-267: the HTTP Images Edit entry of the correction service and its read-only details route.

The edit route is the generic submit route with ``edit_entry=True``: same authorization, parts,
bounds and error shapes, and the request must carry the ``edit-v1`` marker. The details route
only projects what a job already stored; every unreadable part is ``null``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_correction_jobs_api import (
    api_limits,
    authorize,
    metadata,
    multipart,
    reviewable_runtime,
    wait_for_state,
)
from test_correction_runtime import gate_invocation, png_bytes
from test_correction_runtime import request as correction_request

from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_jobs_api import (
    JOB_DETAILS_SCHEMA,
    PlanReviewAuthorization,
    _details_checks,
    _details_timings,
    _details_verdict,
    create_correction_jobs_app,
)
from image_correction.keep_unchanged import KeepUnchangedOverrideError

OWNER = {"x-actor": "actor-1"}
STRANGER = {"x-actor": "actor-2"}


def edit_parts(source: bytes, job_id: str, *, marked: bool) -> dict[str, tuple[str, bytes, str]]:
    parts = multipart(source, job_id)
    if marked:
        document = json.loads(metadata(source, job_id))
        document["request"]["edit_job"] = "edit-v1"
        parts["metadata"] = (
            "metadata.json",
            json.dumps(document).encode(),
            "application/json",
        )
    return parts


@asynccontextmanager
async def served(
    project_tmp: Path, *, refusing_routes: tuple[str, ...] = (), composites: bool = False
) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    runtime = reviewable_runtime(project_tmp, [])
    runtime._settings = replace(
        runtime._settings,
        keep_unchanged_refusing_routes=refusing_routes,
        composites_every_local_edit=composites,
        allow_global_edit=composites,
    )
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
        yield runtime, client


@pytest.mark.asyncio
@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize(
    ("choice", "refusing_routes", "error"),
    [
        ({}, ("fallback",), None),
        ({"keep_unchanged": False}, (), None),
        ({"keep_unchanged": True}, (), None),
        ({"keep_unchanged": False}, ("fallback",), "keep_unchanged_override_refused"),
        ({"keep_unchanged": True}, ("fallback",), "keep_unchanged_override_refused"),
        ({"keep_unchanged": "false"}, (), "correction_submission_invalid"),
        ({"keep_unchanged": 0}, (), "correction_submission_invalid"),
        ({"keep_unchanged": None}, (), "correction_submission_invalid"),
    ],
)
async def test_edit_entries_validate_and_store_the_restore_choice(
    project_tmp: Path,
    marked: bool,
    choice: dict[str, object],
    refusing_routes: tuple[str, ...],
    error: str | None,
) -> None:
    job_id = "restore-choice"
    parts = edit_parts(png_bytes(), job_id, marked=marked)
    request = json.loads(parts["metadata"][1])
    request["request"]["policy"].update(choice)
    parts["metadata"] = ("metadata.json", json.dumps(request).encode(), "application/json")
    path = "/v1/correction/edit-jobs" if marked else "/v1/correction/jobs"
    async with served(project_tmp, refusing_routes=refusing_routes) as (runtime, client):
        response = await client.post(path, files=parts, headers=OWNER)
        if error is not None:
            assert response.status_code == 422
            assert response.json() == {"error": error}
            assert runtime.store.get_job(job_id) is None
        else:
            assert response.status_code == 202
            await wait_for_state(client, job_id, {"awaiting_plan_review"})
            stored = next(
                item
                for item in runtime.store.artifacts_for_job(job_id)
                if item.kind is CorrectionArtifactKind.REQUEST
            )
            policy = json.loads(runtime.store.read_artifact(stored.artifact_id))["policy"]
            assert {key: policy[key] for key in policy if key == "keep_unchanged"} == choice


@pytest.mark.asyncio
@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize(
    ("choice", "allow_global_edit", "refused"),
    [
        (False, False, True),
        # The plan may still make this a whole-picture edit, which can be delivered as painted.
        (False, True, False),
        (True, False, False),
        (None, False, False),
    ],
)
async def test_off_is_refused_at_submission_where_every_route_composites_the_edit(
    project_tmp: Path,
    marked: bool,
    choice: bool | None,
    allow_global_edit: bool,
    refused: bool,
) -> None:
    job_id = "restore-off"
    parts = edit_parts(png_bytes(), job_id, marked=marked)
    document = json.loads(parts["metadata"][1])
    document["request"]["policy"]["allow_global_edit"] = allow_global_edit
    if choice is not None:
        document["request"]["policy"]["keep_unchanged"] = choice
    parts["metadata"] = ("metadata.json", json.dumps(document).encode(), "application/json")
    path = "/v1/correction/edit-jobs" if marked else "/v1/correction/jobs"
    async with served(project_tmp, composites=True) as (runtime, client):
        response = await client.post(path, files=parts, headers=OWNER)
        if refused:
            assert response.status_code == 422
            assert response.json() == {"error": "keep_unchanged_off_refused_by_composite"}
            assert runtime.store.get_job(job_id) is None
        else:
            assert response.status_code == 202, response.text
            await wait_for_state(client, job_id, {"awaiting_plan_review"})


@pytest.mark.parametrize(
    ("mask", "allow_global_edit", "refused"),
    [(True, True, True), (True, False, True), (False, True, False), (False, False, True)],
)
def test_a_user_mask_makes_an_edit_local_when_off_is_checked(
    project_tmp: Path, mask: bool, allow_global_edit: bool, refused: bool
) -> None:
    runtime = reviewable_runtime(project_tmp, [])
    runtime._settings = replace(runtime._settings, composites_every_local_edit=True)
    base = correction_request(png_bytes())
    policy = base.policy.model_copy(
        update={"keep_unchanged": False, "allow_global_edit": allow_global_edit}
    )
    request = base.model_copy(update={"policy": policy})
    if refused:
        with pytest.raises(KeepUnchangedOverrideError) as caught:
            runtime._require_restore_override(request, has_user_mask=mask)
        assert caught.value.code == "keep_unchanged_off_refused_by_composite"
    else:
        runtime._require_restore_override(request, has_user_mask=mask)


@pytest.mark.asyncio
async def test_edit_route_admits_a_marked_request_and_types_the_stored_job(project_tmp) -> None:
    async with served(project_tmp) as (runtime, client):
        response = await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-1", marked=True),
            headers=OWNER,
        )
        assert response.status_code == 202
        assert response.json()["job_id"] == "edit-job-1"
        again = await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-1", marked=True),
            headers=OWNER,
        )
        # The same idempotency key answers the same job, as the generic route does.
        assert again.status_code == 200
        # The request artifact is stored when the queued job is started.
        await wait_for_state(client, "edit-job-1", {"awaiting_plan_review"})
        stored = next(
            item
            for item in runtime.store.artifacts_for_job("edit-job-1")
            if item.kind is CorrectionArtifactKind.REQUEST
        )
        assert json.loads(runtime.store.read_artifact(stored.artifact_id))["edit_job"] == "edit-v1"


@pytest.mark.asyncio
async def test_each_entry_refuses_the_other_entrys_request_type(project_tmp) -> None:
    async with served(project_tmp) as (runtime, client):
        unmarked_on_edit = await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-2", marked=False),
            headers=OWNER,
        )
        marked_on_generic = await client.post(
            "/v1/correction/jobs",
            files=edit_parts(png_bytes(), "edit-job-3", marked=True),
            headers=OWNER,
        )
        for response in (unmarked_on_edit, marked_on_generic):
            assert response.status_code == 422
            assert response.json() == {"error": "correction_submission_invalid"}
        assert runtime.store.get_job("edit-job-2") is None
        assert runtime.store.get_job("edit-job-3") is None


@pytest.mark.asyncio
async def test_edit_route_keeps_the_generic_authorization_and_part_refusals(project_tmp) -> None:
    async with served(project_tmp) as (runtime, client):
        missing_actor = await client.post(
            "/v1/correction/edit-jobs", files=edit_parts(png_bytes(), "edit-job-4", marked=True)
        )
        assert missing_actor.status_code == 401
        assert missing_actor.json() == {"error": "correction_authentication_required"}
        parts = edit_parts(png_bytes(), "edit-job-5", marked=True)
        parts["extra"] = ("extra.bin", b"x", "application/octet-stream")
        extra = await client.post("/v1/correction/edit-jobs", files=parts, headers=OWNER)
        assert extra.status_code == 422
        assert extra.json() == {"error": "correction_submission_invalid"}
        deep = b'{"sentinel":' + b"[" * 33 + b"0" + b"]" * 33 + b"}"
        refused = await client.post(
            "/v1/correction/edit-jobs",
            files={
                "metadata": ("metadata.json", deep, "application/json"),
                "source": ("source.png", png_bytes(), "image/png"),
            },
            headers=OWNER,
        )
        assert refused.status_code == 422
        assert "sentinel" not in refused.text
        assert runtime.store.get_job("edit-job-4") is None
        assert runtime.store.get_job("edit-job-5") is None


@pytest.mark.asyncio
async def test_edit_job_is_owned_by_its_actor_on_every_read_route(project_tmp) -> None:
    async with served(project_tmp) as (_runtime, client):
        await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-6", marked=True),
            headers=OWNER,
        )
        for suffix in ("", "/details", "/deliverable"):
            response = await client.get(f"/v1/correction/jobs/edit-job-6{suffix}", headers=STRANGER)
            assert response.status_code == 403 or response.json() == {
                "error": "correction_job_not_found"
            }, suffix
            assert response.status_code in {403, 404}


@pytest.mark.asyncio
async def test_details_route_is_null_for_a_job_without_a_stored_result(project_tmp) -> None:
    async with served(project_tmp) as (_runtime, client):
        await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-7", marked=True),
            headers=OWNER,
        )
        await wait_for_state(client, "edit-job-7", {"awaiting_plan_review"})
        response = await client.get("/v1/correction/jobs/edit-job-7/details", headers=OWNER)
        assert response.status_code == 200
        document = response.json()
        assert document == {
            "schema": JOB_DETAILS_SCHEMA,
            "job_id": "edit-job-7",
            "state": "awaiting_plan_review",
            "verdict": None,
            "requirements": None,
            "preservation": None,
            "stage_timings": None,
        }
        assert (await client.get("/v1/correction/jobs/nope/details", headers=OWNER)).json() == {
            "error": "correction_job_not_found"
        }
        unauthenticated = await client.get("/v1/correction/jobs/edit-job-7/details")
        assert unauthenticated.status_code == 401


@pytest.mark.asyncio
async def test_receipt_bytes_do_not_carry_the_details_fields(project_tmp) -> None:
    async with served(project_tmp) as (_runtime, client):
        await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-8", marked=True),
            headers=OWNER,
        )
        receipt = await wait_for_state(client, "edit-job-8", {"awaiting_plan_review"})
        assert not {"verdict", "requirements", "preservation", "stage_timings"} & set(receipt)


class _Records:
    """Labelled store double: one artifact list and its bytes."""

    def __init__(self, documents: list[tuple[CorrectionArtifactKind, bytes]]) -> None:
        self._documents = documents

    def artifacts_for_job(self, _job_id: str) -> list[Any]:
        return [
            type("A", (), {"kind": kind, "artifact_id": str(index)})()
            for index, (kind, _data) in enumerate(self._documents)
        ]

    def read_artifact(self, artifact_id: str) -> bytes:
        return self._documents[int(artifact_id)][1]


def _job(job_id: str = "j1", state: str = "completed") -> Any:
    from image_correction.correction_jobs import CorrectionJobState

    return type("J", (), {"job_id": job_id, "state": CorrectionJobState(state)})()


def _disposition(**override: Any) -> bytes:
    from image_correction.automatic_review import AUTOMATIC_DISPOSITION_SCHEMA

    document = {
        "schema": AUTOMATIC_DISPOSITION_SCHEMA,
        "job_id": "j1",
        "outcome": "delivered",
        "passed_automated_checks": True,
        "reason_codes": ["a"],
        "defect_reasons": [],
        "verifier_relation": {"trusted": True},
        **override,
    }
    return json.dumps(document).encode()


def test_verdict_projects_the_stored_disposition_and_refuses_a_foreign_one() -> None:
    kind = CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    verdict = _details_verdict(_Records([(kind, _disposition())]), _job())  # type: ignore[arg-type]
    assert verdict == {
        "outcome": "delivered",
        "terminal_state": "completed",
        "passed_automated_checks": True,
        "reason_codes": ["a"],
        "defect_reasons": [],
        "verifier_relation": {"trusted": True},
    }
    for foreign in (_disposition(job_id="other"), _disposition(schema="x"), b"[]", b"{"):
        records: Any = _Records([(kind, foreign)])
        assert _details_verdict(records, _job()) is None
    empty: Any = _Records([])
    assert _details_verdict(empty, _job()) is None
    # A pass flag is true only for the literal true.
    weak = _details_verdict(
        _Records([(kind, _disposition(passed_automated_checks="yes"))]),  # type: ignore[arg-type]
        _job(),
    )
    assert weak is not None
    assert weak["passed_automated_checks"] is False


def test_checks_and_timings_are_read_only_when_well_formed() -> None:
    summary = {
        "visual_report": {
            "payload": {"checks": [{"requirement_id": "r1"}], "preservation_checks": [1]}
        }
    }
    assert _details_checks(summary) == ([{"requirement_id": "r1"}], [1])
    assert _details_checks({"visual_report": None}) == ([], [])
    assert _details_checks({"visual_report": {"payload": {"checks": "x"}}}) == ([], [])
    assert _details_timings([{"seconds": 1.5}, {"seconds": 2}]) == [
        {"seconds": 1.5},
        {"seconds": 2},
    ]
    for bad in ("x", [{"seconds": float("nan")}], [{"seconds": True}], [{}], [1], None):
        assert _details_timings(bad) is None


@pytest.mark.asyncio
async def test_details_of_a_parked_candidate_read_the_stored_report(project_tmp) -> None:
    from test_correction_jobs_api import register_route_authorization

    async with served(project_tmp) as (runtime, client):
        await client.post(
            "/v1/correction/edit-jobs",
            files=edit_parts(png_bytes(), "edit-job-9", marked=True),
            headers=OWNER,
        )
        planned = await wait_for_state(client, "edit-job-9", {"awaiting_plan_review"})
        record = register_route_authorization(runtime, "edit-job-9")
        accepted = await client.post(
            "/v1/correction/jobs/edit-job-9/plan-review",
            json={"expected_etag": planned["etag"], "authorization_id": record.authorization_id},
            headers=OWNER,
        )
        assert accepted.status_code == 202
        await wait_for_state(client, "edit-job-9", {"awaiting_candidate_review"})
        document = (
            await client.get("/v1/correction/jobs/edit-job-9/details", headers=OWNER)
        ).json()
        stored = runtime.store.current_deliverable("edit-job-9")
        assert stored is not None
        candidates = runtime.store.candidates_for_job("edit-job-9")
        report = runtime.store.read_artifact(candidates[0].result_artifact_id)
        assert hashlib.sha256(report).hexdigest() == candidates[0].result_sha256
        assert document["schema"] == JOB_DETAILS_SCHEMA
        assert document["state"] == "awaiting_candidate_review"
        # The report is read; the double stores no verifier checks, so the lists are empty
        # (a read list), not null (an unreadable one).
        assert document["requirements"] is not None
        assert document["preservation"] is not None
