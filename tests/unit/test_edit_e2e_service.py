"""CPU tests for ``edit_e2e_service.CorrectionEditService`` (decision 305, R-253, R-218).

The composition, dispatcher, store and runtime are labelled test doubles with the call shapes of
``correction_jobs_api.DurableCorrectionDispatcher`` and ``correction_jobs.CorrectionJobStore``;
nothing starts a model or opens a database. The pass is read by the real
``generation_correction.verified_automatic_pass`` over the double's stored records.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from image_correction.automatic_review import AUTOMATIC_DISPOSITION_SCHEMA
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStoreError,
)
from image_correction.correction_jobs_api import CorrectionAuthenticationError
from image_correction.correction_runtime import (
    CorrectionRuntimeAdmissionError,
    CorrectionRuntimeError,
)
from image_correction.edit_e2e_service import (
    CorrectionEditService,
    EditRefusedError,
    EditRequestSettings,
    EditServiceError,
    EditSubmission,
    _finite_timings,
    stored_gate_decision,
)

_MOMENT = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
_State = CorrectionJobState
_Kind = CorrectionArtifactKind
ACTOR = "r3-e2e-driver"
JOB = "run-1-edit-a"


def _png(width: int = 4, height: int = 3, shade: int = 30) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, shade)).save(buffer, format="PNG")
    return buffer.getvalue()


SOURCE = _png()
IMAGE = _png(shade=200)
IMAGE_SHA = hashlib.sha256(IMAGE).hexdigest()


def _durable(
    job_id: str,
    state: _State,
    *,
    actor: str = ACTOR,
    etag: str = "1" * 64,
    mode: str | None = "automatic",
) -> Any:
    """A ``DurableCorrectionJob`` double with the fields the adapter reads."""

    return SimpleNamespace(
        job_id=job_id,
        actor_id=actor,
        state=state,
        reason_code=None,
        version=1,
        etag=etag,
        created_at=_MOMENT,
        updated_at=_MOMENT,
        deadline_at=_MOMENT,
        cancel_requested=False,
        request_sha256="a" * 64,
        candidate_review_mode=mode,
        vlm_backend_sharing=None,
    )


class FakeStore:
    """Test double for the ``CorrectionJobStore`` reads the adapter makes."""

    def __init__(self) -> None:
        self.jobs: dict[str, Any] = {}
        self.records: dict[str, list[Any]] = {}
        self.data: dict[str, bytes] = {}
        self.fail_get = False
        self.fail_records = False
        self.fail_read: set[str] = set()

    def get_job(self, job_id: str) -> Any:
        if self.fail_get:
            raise CorrectionJobStoreError("store unreadable")
        return self.jobs.get(job_id)

    def artifacts_for_job(self, job_id: str) -> list[Any]:
        if self.fail_records:
            raise CorrectionJobStoreError("store unreadable")
        return list(self.records.get(job_id, []))

    def read_artifact(self, artifact_id: str) -> bytes:
        if artifact_id in self.fail_read:
            raise CorrectionJobStoreError("artifact revoked")
        return self.data[artifact_id]

    def add(
        self, job_id: str, kind: _Kind, data: bytes, media_type: str = "application/json"
    ) -> str:
        artifact_id = f"artifact-{len(self.data)}"
        self.data[artifact_id] = data
        digest = hashlib.sha256(data).hexdigest()
        record = SimpleNamespace(
            artifact_id=artifact_id, kind=kind, sha256=digest, media_type=media_type, job_id=job_id
        )
        self.records.setdefault(job_id, []).append(record)
        return artifact_id


class FakeDispatcher:
    """Test double for ``DurableCorrectionDispatcher.submit``, ``stored_view`` and ``cancel``."""

    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.submitted: list[tuple[Any, bytes, str]] = []
        self.submit_error: Exception | None = None
        self.leave_job: _State | None = None
        self.leave_mode: str | None = "automatic"
        self.created = True
        self.cancel_errors: list[Exception] = []
        self.cancel_etags: list[str] = []

    async def submit(self, envelope: Any, source: bytes, actor_id: str, *, edit_entry: bool) -> Any:
        assert edit_entry is True  # decision 562: the Images Edit entry says so
        self.submitted.append((envelope, source, actor_id))
        job_id = envelope.request.request_id
        if self.submit_error is not None:
            if self.leave_job is not None:
                self.store.jobs[job_id] = _durable(job_id, self.leave_job, mode=self.leave_mode)
            raise self.submit_error
        job = _durable(job_id, _State.QUEUED)
        self.store.jobs[job_id] = job
        return SimpleNamespace(created=self.created, job=job)

    def stored_view(self, job_id: str) -> Any:
        return self.store.get_job(job_id)

    async def cancel(self, job_id: str, *, expected_etag: str, actor_id: str) -> Any:
        self.cancel_etags.append(expected_etag)
        if self.cancel_errors:
            error = self.cancel_errors.pop(0)
            if isinstance(error, CorrectionJobConflictError):
                # Another writer moved the row on: a new etag.
                job = self.store.jobs[job_id]
                self.store.jobs[job_id] = replace_job(
                    job, etag=str(len(self.cancel_etags) + 1) * 64
                )
            raise error
        self.store.jobs[job_id] = replace_job(self.store.jobs[job_id], state=_State.CANCELLED)
        return self.store.jobs[job_id]


def replace_job(job: Any, **changes: Any) -> Any:
    return SimpleNamespace(**(vars(job) | changes))


class FakeRuntime:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.closes = 0

    async def close(self) -> None:
        self.closes += 1


class Lifespan:
    """The app's lifespan double: records entry and exit, optionally fails on entry."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.entered = 0
        self.exited = 0

    def __call__(self, _app: Any) -> Any:
        @asynccontextmanager
        async def context() -> AsyncIterator[None]:
            if self.fail:
                raise RuntimeError("recovery refused")
            self.entered += 1
            try:
                yield
            finally:
                self.exited += 1

        return context()


def _service(
    *, max_source_bytes: int = 1_000_000, max_source_pixels: int = 1_000_000, fail: bool = False
) -> tuple[CorrectionEditService, FakeStore, FakeDispatcher, FakeRuntime, Lifespan]:
    store = FakeStore()
    dispatcher = FakeDispatcher(store)
    runtime = FakeRuntime(store)
    lifespan = Lifespan(fail=fail)
    app = SimpleNamespace(
        state=SimpleNamespace(correction_dispatcher=dispatcher),
        router=SimpleNamespace(lifespan_context=lifespan),
    )
    composition = SimpleNamespace(app=app, runtime=runtime)
    service = CorrectionEditService(
        composition, max_source_bytes=max_source_bytes, max_source_pixels=max_source_pixels
    )
    return service, store, dispatcher, runtime, lifespan


def _submission(**changes: Any) -> EditSubmission:
    submission = EditSubmission(
        request_id=JOB,
        prompt="add two more cups",
        source_image_id=JOB,
        source_bytes=SOURCE,
        source_sha256=hashlib.sha256(SOURCE).hexdigest(),
        output_dir="runs/e2e-edit/run-1/edit-a/correction",
        upstream_metadata={"registered_set": "set", "case_id": "edit-a", "source_image": "x"},
        settings=EditRequestSettings(
            provider_profile_id="flux2-klein-images-edit",
            policy=CorrectionPolicy(max_extra_vlm_calls=0, preservation_mode="pixel_exact"),
        ),
    )
    return replace(submission, **changes)


def _submit(service: CorrectionEditService, submission: EditSubmission | None = None) -> Any:
    return asyncio.run(service.submit_edit(actor_id=ACTOR, submission=submission or _submission()))


# --- construction and lifecycle ------------------------------------------------------------


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "8"])
@pytest.mark.parametrize("name", ["max_source_bytes", "max_source_pixels"])
def test_the_source_bounds_must_be_positive_integers(name: str, value: Any) -> None:
    store = FakeStore()
    app = SimpleNamespace(state=SimpleNamespace(correction_dispatcher=FakeDispatcher(store)))
    composition = SimpleNamespace(app=app, runtime=FakeRuntime(store))
    bounds = {"max_source_bytes": 10, "max_source_pixels": 10} | {name: value}
    with pytest.raises(ValueError, match=name):
        CorrectionEditService(composition, **bounds)


def test_start_enters_the_lifespan_and_aclose_leaves_it_and_closes_the_runtime() -> None:
    service, _store, _dispatcher, runtime, lifespan = _service()

    async def scenario() -> None:
        await service.start()
        assert (lifespan.entered, lifespan.exited, runtime.closes) == (1, 0, 0)
        await service.aclose()
        await service.aclose()

    asyncio.run(scenario())
    assert (lifespan.entered, lifespan.exited) == (1, 1)
    assert runtime.closes == 2  # the runtime's own close is idempotent


def test_a_failed_start_closes_the_runtime_and_reraises() -> None:
    service, _store, _dispatcher, runtime, lifespan = _service(fail=True)
    with pytest.raises(RuntimeError, match="recovery refused"):
        asyncio.run(service.start())
    assert runtime.closes == 1 and lifespan.entered == 0


def test_from_resolved_needs_an_enabled_correction_service(monkeypatch: pytest.MonkeyPatch) -> None:
    for correction in (None, SimpleNamespace(service=SimpleNamespace(enabled=False))):
        resolved = SimpleNamespace(settings=SimpleNamespace(correction=correction))
        with pytest.raises(EditServiceError) as caught:
            CorrectionEditService.from_resolved(resolved)  # type: ignore[arg-type]
        assert caught.value.code == "correction_service_disabled"
    _service_double, store, dispatcher, runtime, _lifespan = _service()
    composition = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(correction_dispatcher=dispatcher)),
        runtime=runtime,
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(enabled=True, max_image_bytes=7, max_image_pixels=9)
            )
        )
    )
    monkeypatch.setattr(
        "image_correction.correction_production.correction_production_from_settings",
        lambda value: composition if value is resolved else None,
    )
    service = CorrectionEditService.from_resolved(resolved)  # type: ignore[arg-type]
    # The HTTP submit route's bounds of this profile, not a source default.
    assert (service._max_source_bytes, service._max_source_pixels) == (7, 9)
    assert service._store is store


# --- submission ----------------------------------------------------------------------------


def test_a_submission_sends_the_case_request_once() -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service()
    job = _submit(service)
    assert (job.job_id, job.state, job.etag) == (JOB, _State.QUEUED, "1" * 64)
    ((envelope, source, actor),) = dispatcher.submitted
    request = envelope.request
    assert (source, actor, envelope.idempotency_key) == (SOURCE, ACTOR, JOB)
    assert (envelope.source_media_type, envelope.source_byte_count) == ("image/png", len(SOURCE))
    assert (request.source_size.width, request.source_size.height) == (4, 3)
    assert request.enhanced_prompt is None and request.explicit_reference_ids == ()
    assert request.provider_profile_id == "flux2-klein-images-edit"
    assert request.policy == _submission().settings.policy
    assert "policy" in request.model_fields_set and request.policy.max_extra_vlm_calls == 0
    assert request.output_dir == "runs/e2e-edit/run-1/edit-a/correction"
    assert dict(request.upstream_metadata)["case_id"] == "edit-a"
    # Decision 561: the Images Edit entry types its job as an edit job.
    assert request.edit_job == "edit-v1" and request.edit_instruction is True


@pytest.mark.parametrize(
    ("change", "bounds", "code"),
    [
        ({}, {"max_source_bytes": len(SOURCE) - 1}, "source_too_large"),
        ({"source_sha256": "0" * 64}, {}, "source_digest_mismatch"),
        (
            {
                "source_bytes": b"not an image",
                "source_sha256": hashlib.sha256(b"not an image").hexdigest(),
            },
            {},
            "source_image_invalid",
        ),
        ({}, {"max_source_pixels": 11}, "source_image_invalid"),
        ({"output_dir": "outside/edit-a"}, {}, "edit_request_invalid"),
        ({"upstream_metadata": {}}, {}, "edit_request_invalid"),
        ({"request_id": "-bad"}, {}, "edit_request_invalid"),
    ],
)
def test_an_invalid_submission_is_refused_before_the_dispatcher(
    change: dict[str, Any], bounds: dict[str, int], code: str
) -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service(**bounds)
    with pytest.raises(EditRefusedError) as caught:
        _submit(service, _submission(**change))
    assert caught.value.code == code
    assert dispatcher.submitted == []


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (CorrectionAuthenticationError(403, "correction_job_forbidden"), "edit_job_forbidden"),
        (
            CorrectionRuntimeAdmissionError("correction dispatcher is full"),
            "edit_admission_refused",
        ),
        (CorrectionJobConflictError("stale"), "edit_job_conflict"),
        (CorrectionRuntimeError("refused"), "edit_submission_refused"),
        (CorrectionJobStoreError("refused"), "edit_submission_refused"),
        (ValueError("reserved id"), "edit_submission_refused"),
    ],
)
def test_a_dispatcher_refusal_with_no_job_left_running_is_a_refusal(
    error: Exception, code: str
) -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service()
    dispatcher.submit_error = error
    with pytest.raises(EditRefusedError) as caught:
        _submit(service)
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("left", "mode"),
    [(_State.FAILED, "automatic"), (_State.AWAITING_CANDIDATE_REVIEW, "always_review")],
)
def test_a_refusal_that_left_a_settled_job_is_still_a_refusal(left: _State, mode: str) -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service()
    dispatcher.submit_error = CorrectionRuntimeError("start failed")
    dispatcher.leave_job = left
    dispatcher.leave_mode = mode
    with pytest.raises(EditRefusedError) as caught:
        _submit(service)
    assert caught.value.code == "edit_submission_refused"


@pytest.mark.parametrize(
    "left",
    [
        _State.AWAITING_PLAN_REVIEW,
        _State.AWAITING_ROUTE_AUTHORIZATION,
        _State.AWAITING_CANDIDATE_REVIEW,
    ],
)
def test_a_refusal_that_left_an_automatic_review_pause_is_ambiguous(left: _State) -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service()
    dispatcher.submit_error = CorrectionRuntimeError("start failed")
    dispatcher.leave_job = left
    dispatcher.leave_mode = "automatic"
    with pytest.raises(EditServiceError) as caught:
        _submit(service)
    assert caught.value.code == "edit_submission_ambiguous"


@pytest.mark.parametrize("unreadable", [False, True])
def test_a_refusal_that_may_have_left_a_job_running_is_ambiguous(unreadable: bool) -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    dispatcher.submit_error = CorrectionRuntimeAdmissionError("closing")
    dispatcher.leave_job = _State.CANDIDATE_RUNNING
    if unreadable:
        dispatcher.leave_job = None
        original = dispatcher.submit

        async def failing(*args: Any, **kwargs: Any) -> Any:
            store.fail_get = True
            return await original(*args, **kwargs)

        dispatcher.submit = failing  # type: ignore[method-assign]
    with pytest.raises(EditServiceError) as caught:
        _submit(service)
    assert caught.value.code == "edit_submission_ambiguous"


def test_a_key_the_store_already_holds_is_never_reported_as_this_run() -> None:
    service, _store, dispatcher, _runtime, _lifespan = _service()
    dispatcher.created = False
    with pytest.raises(EditRefusedError) as caught:
        _submit(service)
    assert caught.value.code == "edit_job_exists"


# --- polling and cancel --------------------------------------------------------------------


def test_get_reads_only_this_actors_job() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.PLANNING)
    assert asyncio.run(service.get(ACTOR, JOB)).state is _State.PLANNING
    store.jobs[JOB] = _durable(JOB, _State.PLANNING, actor="someone-else")
    for job_id in (JOB, "absent"):
        with pytest.raises(EditServiceError) as caught:
            asyncio.run(service.get(ACTOR, job_id))
        assert caught.value.code == "edit_job_missing"
    store.fail_get = True
    with pytest.raises(EditServiceError) as caught:
        asyncio.run(service.get(ACTOR, JOB))
    assert caught.value.code == "edit_job_unreadable"


@pytest.mark.parametrize(
    ("state", "mode"),
    [(_State.COMPLETED, "automatic"), (_State.AWAITING_PLAN_REVIEW, "always_review")],
)
def test_cancel_returns_a_settled_job_without_a_cancel(state: _State, mode: str) -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, state, mode=mode)
    assert asyncio.run(service.cancel(ACTOR, JOB)).state is state
    assert dispatcher.cancel_etags == []


def test_cancel_still_cancels_an_automatic_job_in_awaiting_plan_review() -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.AWAITING_PLAN_REVIEW, mode="automatic")
    assert asyncio.run(service.cancel(ACTOR, JOB)).state is _State.CANCELLED
    assert dispatcher.cancel_etags == ["1" * 64]


def test_cancel_retries_with_the_fresh_etag_after_a_conflict() -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.CANDIDATE_RUNNING)
    dispatcher.cancel_errors = [CorrectionJobConflictError("stale")]
    assert asyncio.run(service.cancel(ACTOR, JOB)).state is _State.CANCELLED
    assert dispatcher.cancel_etags == ["1" * 64, "2" * 64]


def test_cancel_gives_up_after_its_bounded_attempts_and_reports_the_row() -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.CANDIDATE_RUNNING)
    dispatcher.cancel_errors = [CorrectionJobConflictError("stale") for _ in range(5)]
    assert asyncio.run(service.cancel(ACTOR, JOB)).state is _State.CANDIDATE_RUNNING
    assert len(dispatcher.cancel_etags) == 3


@pytest.mark.parametrize(
    "error",
    [
        CorrectionJobStoreError("database locked"),
        CorrectionRuntimeError("correction job does not exist"),
        CorrectionAuthenticationError(403, "correction_job_forbidden"),
    ],
)
def test_a_cancel_that_fails_is_a_service_error(error: Exception) -> None:
    service, store, dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.CANDIDATE_RUNNING)
    dispatcher.cancel_errors = [error]
    with pytest.raises(EditServiceError) as caught:
        asyncio.run(service.cancel(ACTOR, JOB))
    assert caught.value.code == "edit_cancel_failed"


# --- outputs -------------------------------------------------------------------------------


def _disposition(job_id: str = JOB, digest: str = IMAGE_SHA, **changes: Any) -> bytes:
    document = {
        "schema": AUTOMATIC_DISPOSITION_SCHEMA,
        "job_id": job_id,
        "review_mode": "automatic",
        "gate_id": "automatic_pass",
        "outcome": "passed_automated_checks",
        "terminal_state": "completed",
        "passed_automated_checks": True,
        "defect_reasons": [],
        "delivered_candidate": {
            "mandatory_violated": 0,
            "mandatory_unverifiable": 0,
            "mandatory_preservation_failed": 0,
            "candidate_sha256": digest,
        },
    } | changes
    return json.dumps(document).encode("utf-8")


TIMINGS = [
    {"scope": "final-1", "stage": "visual_verify", "seconds": 2.5, "outcome": "completed"},
    {"scope": "final-1", "stage": "identity_verify", "seconds": 0.5, "outcome": "completed"},
]


def _completed(store: FakeStore, *, state: _State = _State.COMPLETED) -> None:
    store.jobs[JOB] = _durable(JOB, state)
    store.add(JOB, _Kind.RAW_CANDIDATE, IMAGE, "image/png")
    store.add(JOB, _Kind.FINAL_REPORT, json.dumps({"stage_timings": TIMINGS}).encode("utf-8"))
    store.add(JOB, _Kind.AUTOMATIC_DISPOSITION, _disposition())


def _outputs(service: CorrectionEditService) -> Any:
    return asyncio.run(service.outputs(ACTOR, JOB))


def test_a_stored_automatic_pass_is_the_pass_with_its_image_and_timings() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    _completed(store)
    outputs = _outputs(service)
    assert (outputs.passed, outputs.unverified_reason, outputs.cap_reasons) == (True, None, ())
    assert outputs.delivered_sha256 == IMAGE_SHA and outputs.error is None
    ((image,),) = (outputs.images,)
    assert (image.kind, image.sha256, image.media_type, image.data) == (
        "raw_candidate",
        IMAGE_SHA,
        "image/png",
        IMAGE,
    )
    (report,) = outputs.final_reports
    assert report["stage_timings"] == TIMINGS and report["error"] is None


def test_an_automatic_reference_cap_is_never_a_pass() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    _completed(store)
    planning = {"auto_references": {"cap_reasons": ["reference_budget_capped"]}}
    store.add(JOB, _Kind.PLANNING_EVIDENCE, json.dumps(planning).encode("utf-8"))
    outputs = _outputs(service)
    assert (outputs.passed, outputs.unverified_reason) == (False, "capped")
    assert outputs.cap_reasons == ("reference_budget_capped",)
    assert outputs.delivered_sha256 is None


@pytest.mark.parametrize(
    ("record", "cause"),
    [
        (None, "disposition_missing"),
        (_disposition(job_id="another-job"), "not_an_automatic_pass"),
        (_disposition(passed_automated_checks=False), "not_an_automatic_pass"),
        (_disposition(digest="0" * 64), "delivered_digest_not_stored"),
        ("revoked", "disposition_unreadable"),
    ],
)
def test_a_completed_job_without_its_own_automatic_pass_is_not_a_pass(
    record: bytes | str | None, cause: str
) -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.COMPLETED)
    store.add(JOB, _Kind.RAW_CANDIDATE, IMAGE, "image/png")
    if isinstance(record, bytes):
        store.add(JOB, _Kind.AUTOMATIC_DISPOSITION, record)
    elif record == "revoked":
        store.fail_read.add(store.add(JOB, _Kind.AUTOMATIC_DISPOSITION, _disposition()))
    outputs = _outputs(service)
    assert (outputs.passed, outputs.unverified_reason, outputs.delivered_sha256) == (
        False,
        cause,
        None,
    )


@pytest.mark.parametrize("state", [_State.COMPLETED_UNVERIFIED, _State.NEEDS_REVIEW])
def test_a_job_that_did_not_complete_has_no_pass_and_no_cause(state: _State) -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    _completed(store, state=state)
    outputs = _outputs(service)
    assert (outputs.passed, outputs.unverified_reason) == (False, None)
    assert len(outputs.images) == 1


def test_an_unreadable_final_image_or_report_is_recorded_not_hidden() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.COMPLETED)
    store.fail_read.add(store.add(JOB, _Kind.RAW_CANDIDATE, IMAGE, "image/png"))
    store.add(JOB, _Kind.COMPOSITE_CANDIDATE, IMAGE, "image/png")
    store.fail_read.add(store.add(JOB, _Kind.FINAL_REPORT, b"{}"))
    store.add(JOB, _Kind.FINAL_REPORT, b"[1, 2")
    store.add(JOB, _Kind.AUTOMATIC_DISPOSITION, _disposition())
    outputs = _outputs(service)
    assert outputs.error == "final_image_unreadable"
    assert [image.kind for image in outputs.images] == ["composite_candidate"]
    assert [report["error"] for report in outputs.final_reports] == ["unreadable", "unreadable"]
    assert all(report["stage_timings"] is None for report in outputs.final_reports)
    assert all(report["gate_decision"] is None for report in outputs.final_reports)


@pytest.mark.parametrize("where", ["job", "records"])
def test_an_unreadable_job_row_is_a_service_error(where: str) -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    _completed(store)
    if where == "job":
        store.fail_get = True
    else:
        store.fail_records = True
    with pytest.raises(EditServiceError) as caught:
        _outputs(service)
    assert caught.value.code == "edit_job_unreadable"


def test_outputs_of_another_actors_job_are_never_read() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    _completed(store)
    store.jobs[JOB] = _durable(JOB, _State.COMPLETED, actor="someone-else")
    with pytest.raises(EditServiceError) as caught:
        _outputs(service)
    assert caught.value.code == "edit_job_missing"


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        (TIMINGS, True),
        ([], True),
        (None, False),
        ({"seconds": 1.0}, False),
        ([{"seconds": float("nan")}], False),
        ([{"seconds": float("inf")}], False),
        ([{"seconds": True}], False),
        ([{"seconds": "1.0"}], False),
        ([{"stage": "editor"}], False),
        (["editor"], False),
    ],
)
def test_only_finite_stage_timings_are_kept(value: Any, kept: bool) -> None:
    assert (_finite_timings(value) == value) if kept else _finite_timings(value) is None


# --- the stored result-gate decision --------------------------------------------------------


def _held_report() -> dict[str, Any]:
    """A stored FINAL_REPORT of a candidate the result gate held for review (test fixture)."""

    reasons = ["verifier_uncertainty", "mandatory_requirement_unverifiable"]
    return {
        "status": "needs_review",
        "terminal_stage": "result_gate",
        "reason_codes": reasons,
        "final_decision": {
            "status": "needs_review",
            "reason_codes": reasons,
            "candidate_retained_sha256": IMAGE_SHA,
        },
        "visual_report": {
            "payload": {
                "checks": [
                    {"requirement_id": "req-count", "status": "uncertain", "evidence": "two?"},
                    {"requirement_id": "req-noodle", "status": "satisfied", "evidence": None},
                    {"status": "satisfied"},
                ],
                "preservation_checks": [{"preservation_id": "pres-bg", "status": "preserved"}],
            }
        },
    }


def test_a_held_candidates_stored_gate_decision_is_passed_through_unchanged() -> None:
    service, store, _dispatcher, _runtime, _lifespan = _service()
    store.jobs[JOB] = _durable(JOB, _State.COMPLETED_UNVERIFIED)
    store.add(JOB, _Kind.RAW_CANDIDATE, IMAGE, "image/png")
    store.add(JOB, _Kind.FINAL_REPORT, json.dumps(_held_report()).encode("utf-8"))
    (report,) = _outputs(service).final_reports
    gate = report["gate_decision"]
    reasons = _held_report()["reason_codes"]
    assert gate["status"] == "needs_review" and gate["terminal_stage"] == "result_gate"
    assert gate["reason_codes"] == reasons
    assert gate["final_decision"] == {
        "status": "needs_review",
        "reason_codes": reasons,
        # The fixture report states no advisory ids: unmeasured (None), never an empty list.
        "advisory_check_ids": None,
    }
    stated = _held_report()
    stated["final_decision"]["advisory_check_ids"] = ["optional-1"]
    assert stored_gate_decision(stated)["final_decision"]["advisory_check_ids"] == ["optional-1"]
    # A check without an id is not a verdict; the others keep their stored status and evidence.
    assert gate["requirement_checks"] == [
        {"id": "req-count", "status": "uncertain", "evidence": "two?"},
        {"id": "req-noodle", "status": "satisfied", "evidence": None},
    ]
    assert gate["preservation_checks"] == [
        {"id": "pres-bg", "status": "preserved", "evidence": None}
    ]


@pytest.mark.parametrize("document", [[], "text", 7, None])
def test_a_report_that_is_not_an_object_has_no_gate_decision(document: Any) -> None:
    assert stored_gate_decision(document) is None


def test_a_gate_part_the_report_does_not_hold_is_none_never_invented() -> None:
    gate = stored_gate_decision({"status": 5, "reason_codes": ["ok", 3], "visual_report": []})
    assert gate == {
        "status": None,
        "terminal_stage": None,
        "reason_codes": None,
        "final_decision": None,
        "requirement_checks": None,
        "preservation_checks": None,
    }
