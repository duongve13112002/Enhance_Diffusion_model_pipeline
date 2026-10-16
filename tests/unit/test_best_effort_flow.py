"""R3-ALWAYS-IMAGE B3b-2: the plan-less best-effort edit (E5, E7, E8) end to end.

Requirements: R-261, R-258; decisions 375, 376, 378, 382, 384, 388, 397, 402. A real durable store,
coordinator and runtime drive every case; the only doubles are labelled: the route's plan-less
editor call (``Editor``, a recorder that also stands for a transport spy), the planned editor
(``unexpected``) and the pipeline result of a SAM outage. Fail-closed invariants: a best-effort
result is never ``passed``; a masked job never runs a mask-free route; no cloud route runs without
``allow_cloud`` and budget; a refusal keeps the old terminal; a failed editor leaves no image.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from test_automatic_mode import disposition, visited_states
from test_candidate_coordinator import (
    _authorization_payload,
    job_store,
    passed_result,
    settings,
)
from test_correction_gate import ScriptedAuditor
from test_correction_jobs_api import metadata, reviewed_dispatcher
from test_correction_runtime import candidate_settings, composed_runtime, png_bytes, request

from image_correction import best_effort_edit as effort
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewMode,
    CandidateRoute,
)
from image_correction.contracts import ImageSize
from image_correction.correction_gate import _blocked
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
    CorrectionJobStore,
    DurableCorrectionJob,
    correction_request_digest,
)
from image_correction.correction_jobs_api import CorrectionJobSubmissionEnvelope
from image_correction.correction_pipeline import PipelineStage, PipelineStatus
from image_correction.deliverable_label import (
    LABEL_NOT_EDITED,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    REASON_EDITOR_MASK_REQUIRED,
    REASON_MASK_FREE_BEST_EFFORT,
    REASON_USER_MASK_BEST_EFFORT,
    REASON_USER_MASK_SOFT_GUIDE,
)
from image_correction.deterministic_composite import PreservationStrategyName
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    RawCandidateProvenance,
)

State = CorrectionJobState
SOURCE = png_bytes()
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()
CANDIDATE_COLOR = (200, 30, 30)


def mask_bytes() -> bytes:
    image = Image.new("L", (8, 8), 0)
    image.paste(255, (0, 0, 4, 8))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


MASK = mask_bytes()


def candidate_png(size: tuple[int, int] = (8, 8)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, CANDIDATE_COLOR).save(out, format="PNG")
    return out.getvalue()


def completed_result(data: bytes, size: tuple[int, int] = (8, 8)) -> EditorResult:
    digest = hashlib.sha256(data).hexdigest()
    return EditorResult(
        request_id="best-effort",
        capability_id="sdxl-capability",
        status=EditorResultStatus.COMPLETED,
        candidate=ImagePayload(
            descriptor=ImageDescriptor(
                image_id="candidate-1",
                role=ImageRole.CANDIDATE,
                sha256=digest,
                media_type=ImageMediaType.PNG,
                size=ImageSize(width=size[0], height=size[1]),
                byte_count=len(data),
            ),
            data=data,
        ),
        provenance=RawCandidateProvenance(
            provenance_id="provenance-1",
            request_id="best-effort",
            capability_id="sdxl-capability",
            raw_candidate_image_id="candidate-1",
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(data),
            raw_candidate_retained=True,
        ),
    )


def stored(store: CorrectionJobStore, job_id: str, kind: CorrectionArtifactKind) -> bytes | None:
    found = [item for item in store.artifacts_for_job(job_id) if item.kind is kind]
    return store.read_artifact(found[-1].artifact_id) if found else None


class Editor:
    """Labelled double of a route's plan-less editor call; it records every call it receives.

    It reads the job's stored source and mask the way the real executor does, so its output
    names exactly those bytes unless ``mode`` makes it lie.
    """

    def __init__(self, store: CorrectionJobStore, mode: str = "ok") -> None:
        self.store = store
        self.mode = mode
        self.contexts: list[effort.BestEffortContext] = []
        self.seen_masks: list[bytes | None] = []
        self.permissions: list[tuple[bool, bool]] = []

    def __call__(self, context: effort.BestEffortContext) -> effort.BestEffortOutput:
        self.contexts.append(context)
        if self.mode == "raise":
            raise RuntimeError("labelled editor failure")
        source = stored(self.store, context.job_id, CorrectionArtifactKind.SOURCE_IMAGE)
        mask = stored(self.store, context.job_id, CorrectionArtifactKind.USER_MASK)
        self.seen_masks.append(mask)
        assert source is not None
        if self.mode == "unsupported":
            result = EditorResult(
                request_id="best-effort",
                capability_id="sdxl-capability",
                status=EditorResultStatus.UNSUPPORTED,
                reason_codes=("labelled_unsupported",),
            )
        elif self.mode == "wrong_size":
            result = completed_result(candidate_png((4, 4)), (4, 4))
        else:
            result = completed_result(candidate_png())
        request_bytes = stored(self.store, context.job_id, CorrectionArtifactKind.REQUEST)
        assert request_bytes is not None
        facts = effort.request_facts(request_bytes)
        assert facts is not None
        self.permissions.append((facts.allow_pose_change, facts.allow_layout_change))
        return effort.BestEffortOutput(
            result=result,
            source_sha256=(
                "f" * 64 if self.mode == "wrong_source" else hashlib.sha256(source).hexdigest()
            ),
            source_size=ImageSize(width=8, height=8),
            user_mask_sha256=(
                "e" * 64
                if self.mode == "wrong_mask"
                else None
                if mask is None
                else hashlib.sha256(mask).hexdigest()
            ),
            instruction_sha256=None,
            # Like the real executor: the permissions the instruction is built with are the
            # stored request's own; ``wrong_pose`` is a labelled lie the coordinator must catch.
            allow_pose_change=facts.allow_pose_change != (self.mode == "wrong_pose"),
            allow_layout_change=facts.allow_layout_change,
        )

    @property
    def calls(self) -> int:
        return len(self.contexts)


class Planned:
    """Counts runs of the planned editor; best-effort must never reach it."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, context: Any) -> Any:
        self.calls += 1
        raise AssertionError("the planned editor must not run for a plan-less edit")


def make_route(
    editor: Editor | None,
    *,
    service_id: str = "sdxl",
    mask_free: bool = True,
    soft_mask: bool = False,
    cloud: bool = False,
    production: bool = True,
    planned: Any = None,
) -> CandidateRoute:
    return CandidateRoute(
        service_id=service_id,
        capability_id=f"{service_id}-capability",
        production_eligible=production,
        evaluation_only=not production,
        resource_domain="test-editor-domain",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
        supports=lambda _job_id: True,
        execute=planned or Planned(),
        cancel_and_cleanup=lambda _job_id: None,
        mask_free=mask_free,
        soft_mask=soft_mask,
        best_effort=editor,
        cloud_boundary=cloud,
    )


def make_coordinator(
    store: CorrectionJobStore,
    routes: tuple[CandidateRoute, ...],
    *,
    enabled: bool = True,
    **changes: Any,
) -> CandidateCoordinator:
    base = settings(
        *(item.service_id for item in routes), review_mode=CandidateReviewMode.AUTOMATIC
    )
    return CandidateCoordinator(
        store=store, routes=routes, settings=replace(base, best_effort_edit=enabled, **changes)
    )


def request_document(**policy: Any) -> dict[str, Any]:
    return {
        "policy": {"allow_cloud": False, "preservation_mode": "semantic", **policy},
        "explicit_reference_ids": [],
    }


def planning_evidence(*codes: str) -> bytes:
    return json.dumps(
        {"status": "needs_review", "reason_codes": list(codes), "placement_proposal": None}
    ).encode()


def make_job(
    store: CorrectionJobStore,
    job_id: str,
    *,
    mask: bytes | None = None,
    document: dict[str, Any] | None = None,
    stage: str = "planning",
    evidence_codes: tuple[str, ...] = ("planner_incomplete",),
) -> DurableCorrectionJob:
    """An automatic job at ``planning`` (E5) or ``queued_authorized`` (a planned job, E7)."""

    request_bytes = json.dumps(document or request_document()).encode()
    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=correction_request_digest(request_bytes, SOURCE, b"", mask or b""),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        candidate_review_mode="automatic",
    )[0]
    store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "application/json", request_bytes)
    store.add_artifact(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    if mask is not None:
        store.add_artifact(job_id, CorrectionArtifactKind.USER_MASK, "image/png", mask)
    if stage == "planning":
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            planning_evidence(*evidence_codes),
        )
    path = [State.QUEUED, State.PLANNING]
    if stage == "queued_authorized":
        path += [State.AWAITING_PLAN_REVIEW, State.CANDIDATE_QUEUED]
    for state in path:
        job = store.transition(job_id, state, expected_etag=job.etag)
    if stage == "queued_authorized":
        artifact, _ = store.add_artifact(
            job_id,
            CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
            "application/json",
            _authorization_payload("sdxl"),
        )
        store.register_authorization(
            CorrectionAuthorizationRecord(
                authorization_id=f"auth-{job_id}",
                job_id=job_id,
                actor_id="actor-1",
                service_id="sdxl",
                capability_id="sdxl-capability",
                request_sha256=job.request_sha256,
                review_bundle_sha256="a" * 64,
                config_sha256="b" * 64,
                payload_artifact_id=artifact.artifact_id,
                etag="c" * 64,
                expires_at=None,
                created_at=datetime.now(UTC),
            ),
            idempotency_key=f"auth-{job_id}",
        )
    return job


def sam_down(codes: tuple[str, ...] = ("sam_executor_unavailable",)) -> Any:
    def execute(context: Any) -> Any:
        return passed_result(context.job_id).model_copy(
            update={
                "status": PipelineStatus.NEEDS_REVIEW,
                "terminal_stage": PipelineStage.SUPPORT,
                "reason_codes": codes,
                "editor_result": None,
            }
        )

    return execute


def delivered(store: CorrectionJobStore, job_id: str) -> tuple[Any, bytes]:
    found = store.read_deliverable(job_id)
    assert found is not None, "the job serves no image"
    return found


def assert_no_image(store: CorrectionJobStore, job_id: str) -> None:
    assert store.current_deliverable(job_id) is None
    assert store.read_deliverable(job_id) is None


def assert_unverified_candidate(
    store: CorrectionJobStore, job_id: str, reasons: tuple[str, ...]
) -> None:
    record, data = delivered(store, job_id)
    assert record.label.label == LABEL_UNVERIFIED and record.label.reason_codes == reasons
    assert record.label.label != LABEL_PASSED and not record.label.is_pass
    assert data == candidate_png() and data != SOURCE
    (attempt,) = store.candidates_for_job(job_id)
    assert attempt.reviewable is False and attempt.production_eligible is True
    assert attempt.evaluation_only is False
    final = store.get_job(job_id)
    assert final is not None and final.state is State.COMPLETED_UNVERIFIED
    assert final.state is not State.COMPLETED
    record_of_disposition = disposition(store, job_id)
    assert record_of_disposition["gate_id"] == effort.BEST_EFFORT_GATE
    assert record_of_disposition["passed_automated_checks"] is False
    assert record_of_disposition["outcome"] == "completed_unverified"


# --- E5: the planner returns no trusted plan -----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger", sorted(effort.PLANNING_TRIGGERS))
async def test_e5_no_trusted_plan_runs_the_editor_best_effort(
    project_tmp: Path, trigger: str
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e5", evidence_codes=(trigger,))
    editor, planned = Editor(store), Planned()
    coordinator = make_coordinator(store, (make_route(editor, planned=planned),))
    queued, refusal = coordinator.settle_without_plan(job.job_id, (trigger,))
    assert refusal == () and queued is not None
    assert (
        queued.state is State.CANDIDATE_QUEUED and queued.reason_code == effort.BEST_EFFORT_QUEUED
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert final.reason_code == REASON_MASK_FREE_BEST_EFFORT
    assert_unverified_candidate(store, job.job_id, (REASON_MASK_FREE_BEST_EFFORT,))
    assert disposition(store, job.job_id)["reason_codes"][:2] == [
        REASON_MASK_FREE_BEST_EFFORT,
        trigger,
    ]
    assert editor.calls == 1 and planned.calls == 0
    assert editor.seen_masks == [None]
    assert "needs_review" not in visited_states(store, job.job_id)


@pytest.mark.asyncio
async def test_e5_runs_regardless_of_the_global_edit_permission(project_tmp: Path) -> None:
    """Decision 378: a mask-free best-effort edit does not read ``allow_global_edit``."""

    store = job_store(project_tmp)
    for allowed in (False, True):
        job = make_job(store, f"e5-global-{allowed}")
        editor = Editor(store)
        coordinator = make_coordinator(store, (make_route(editor),), allow_global_edit=allowed)
        queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
        assert queued is not None
        final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
        assert final.state is State.COMPLETED_UNVERIFIED and editor.calls == 1


def test_e5_off_keeps_the_refusal_and_queues_nothing(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e5-off")
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),), enabled=False)
    assert coordinator.settle_without_plan(job.job_id, ("planner_incomplete",)) == (None, ())
    current = store.get_job(job.job_id)
    assert current is not None and current.state is State.PLANNING and editor.calls == 0


@pytest.mark.parametrize(
    "codes",
    [
        ("planning_requires_review",),
        ("planner_incomplete", "add_count_unestablished"),
        ("global_edit_not_permitted",),
        ("sam_executor_unavailable",),
        (),
    ],
)
def test_e5_a_reason_outside_the_allowlist_keeps_the_refusal(
    project_tmp: Path, codes: tuple[str, ...]
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e5-other")
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),))
    assert coordinator.settle_without_plan(job.job_id, codes) == (None, ())
    current = store.get_job(job.job_id)
    assert current is not None and current.state is State.PLANNING and editor.calls == 0


@pytest.mark.parametrize(
    ("document", "reason"),
    [
        ({**request_document(), "explicit_reference_ids": ["ref-1"]}, effort.REFUSED_REFERENCES),
        (
            {**request_document(), "reference_bundle": {"bundle_id": "b"}},
            effort.REFUSED_REFERENCES,
        ),
        (request_document(preservation_mode="pixel_exact"), effort.REFUSED_NOT_SEMANTIC),
        ({"policy": {"allow_cloud": "maybe"}}, effort.REFUSED_REQUEST_UNREADABLE),
    ],
)
def test_e5_a_request_a_plan_less_edit_cannot_serve_keeps_the_refusal_by_name(
    project_tmp: Path, document: dict[str, Any], reason: str
) -> None:
    """Q2: references, a non-semantic request or an unreadable one get no best-effort."""

    store = job_store(project_tmp)
    job = make_job(store, "e5-refused", document=document)
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),))
    assert coordinator.settle_without_plan(job.job_id, ("planner_incomplete",)) == (None, (reason,))
    assert editor.calls == 0


def test_e5_a_masked_job_with_only_a_mask_free_route_keeps_the_refusal(project_tmp: Path) -> None:
    """Decision 384: a masked job never runs a mask-free route."""

    store = job_store(project_tmp)
    job = make_job(store, "e5-masked-free", mask=MASK)
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, mask_free=True),))
    assert coordinator.settle_without_plan(job.job_id, ("planner_incomplete",)) == (
        None,
        (effort.REFUSED_NO_ROUTE,),
    )
    assert editor.calls == 0


# --- E8: SDXL with and without a user mask -------------------------------------------------------


@pytest.mark.asyncio
async def test_e8_sdxl_without_mask_returns_the_source(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e8-free")
    editor, planned = Editor(store), Planned()
    coordinator = make_coordinator(store, (make_route(editor, mask_free=False, planned=planned),))
    settled, refusal = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert refusal == () and settled is not None
    assert settled.state is State.COMPLETED_UNVERIFIED
    assert settled.reason_code == REASON_EDITOR_MASK_REQUIRED
    record, data = delivered(store, job.job_id)
    assert data == SOURCE and record.kind == "source"
    assert record.label.label == LABEL_NOT_EDITED
    assert record.label.reason_codes == (REASON_EDITOR_MASK_REQUIRED,)
    assert editor.calls == 0 and planned.calls == 0
    assert store.candidates_for_job(job.job_id) == ()
    assert disposition(store, job.job_id)["gate_id"] == effort.BEST_EFFORT_GATE


@pytest.mark.asyncio
async def test_e8_sdxl_with_user_mask_gets_exactly_that_mask(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e8-masked", mask=MASK)
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, mask_free=False),))
    queued, refusal = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert refusal == () and queued is not None and queued.state is State.CANDIDATE_QUEUED
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(store, job.job_id, (REASON_USER_MASK_BEST_EFFORT,))
    # The route saw the request's mask (its stored bytes), and the result names that mask.
    assert editor.seen_masks == [MASK]
    summary = json.loads(
        store.read_artifact(store.candidates_for_job(job.job_id)[0].result_artifact_id)
    )
    assert summary["best_effort"]["user_mask_sha256"] == hashlib.sha256(MASK).hexdigest()


@pytest.mark.asyncio
async def test_e8_a_soft_guide_route_adds_the_soft_guide_fact_from_the_stored_record(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e8-soft", mask=MASK)
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, mask_free=False, soft_mask=True),))
    queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert queued is not None
    await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    record, _ = delivered(store, job.job_id)
    assert record.label.label == LABEL_UNVERIFIED
    assert record.label.reason_codes == (REASON_USER_MASK_BEST_EFFORT, REASON_USER_MASK_SOFT_GUIDE)
    (attempt,) = store.candidates_for_job(job.job_id)
    assert REASON_USER_MASK_SOFT_GUIDE in attempt.reason_codes


@pytest.mark.asyncio
async def test_a_masked_job_prefers_the_hard_mask_route_and_skips_the_mask_free_one(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "masked-order", mask=MASK)
    free, hard = Editor(store), Editor(store)
    coordinator = make_coordinator(
        store,
        (
            make_route(free, service_id="free", mask_free=True),
            make_route(hard, service_id="hard", mask_free=False),
        ),
    )
    queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert queued is not None
    await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert free.calls == 0 and hard.calls == 1
    (attempt,) = store.candidates_for_job(job.job_id)
    assert attempt.service_id == "hard"


# --- E7: the VLM, SAM or a cloud route is not available ------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(effort.SUPPORT_TRIGGERS))
async def test_e7_sam_down_mask_free_route_runs(project_tmp: Path, code: str) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-sam", stage="queued_authorized")
    editor = Editor(store)
    planned_calls: list[str] = []

    def failing_support(context: Any) -> Any:
        planned_calls.append(context.job_id)
        return sam_down((code,))(context)

    coordinator = make_coordinator(store, (make_route(editor, planned=failing_support),))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(store, job.job_id, (REASON_MASK_FREE_BEST_EFFORT,))
    assert planned_calls == [job.job_id] and editor.calls == 1
    assert disposition(store, job.job_id)["reason_codes"][:2] == [
        REASON_MASK_FREE_BEST_EFFORT,
        code,
    ]


@pytest.mark.asyncio
async def test_e7_sam_down_with_a_user_mask_runs_the_hard_mask_route(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-sam-masked", stage="queued_authorized", mask=MASK)
    editor = Editor(store)
    coordinator = make_coordinator(
        store, (make_route(editor, mask_free=False, planned=sam_down()),)
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(store, job.job_id, (REASON_USER_MASK_BEST_EFFORT,))
    assert editor.seen_masks == [MASK]


@pytest.mark.asyncio
async def test_e7_sam_down_for_a_masked_job_never_runs_a_mask_free_route(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-sam-masked-free", stage="queued_authorized", mask=MASK)
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, mask_free=True, planned=sam_down()),))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert editor.calls == 0
    assert final.state is not State.COMPLETED_UNVERIFIED or final.reason_code != (
        REASON_MASK_FREE_BEST_EFFORT
    )
    assert REASON_MASK_FREE_BEST_EFFORT not in json.dumps(
        [item.reason_codes for item in store.candidates_for_job(job.job_id)]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code", ["support_evidence_missing", "global_edit_not_permitted", "placement_not_permitted"]
)
async def test_e7_a_support_reason_outside_the_allowlist_keeps_the_old_exit(
    project_tmp: Path, code: str
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-other", stage="queued_authorized")
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, planned=sam_down((code,))),))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert editor.calls == 0
    assert final.state.is_terminal and final.state is not State.COMPLETED_UNVERIFIED


@pytest.mark.asyncio
async def test_e7_sam_down_with_the_setting_off_keeps_the_old_exit(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-off", stage="queued_authorized")
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor, planned=sam_down()),), enabled=False)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert editor.calls == 0
    assert final.state.is_terminal and final.state is not State.COMPLETED_UNVERIFIED
    assert not store.candidates_for_job(job.job_id) or REASON_MASK_FREE_BEST_EFFORT not in {
        code for item in store.candidates_for_job(job.job_id) for code in item.reason_codes
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "refusal"),
    [
        ("masked_hard_route_without_a_hook", effort.REFUSED_NO_ROUTE),
        ("route_without_a_hook", effort.REFUSED_NO_ROUTE),
        ("cloud_route_without_allow_cloud", effort.REFUSED_CLOUD),
    ],
)
async def test_e7_sam_down_with_no_runnable_route_names_the_refusal_in_the_old_record(
    project_tmp: Path, scenario: str, refusal: str
) -> None:
    """Known gap closed: E7 records its best-effort refusal reason as E5 and E8 do."""

    store = job_store(project_tmp)
    masked = scenario == "masked_hard_route_without_a_hook"
    mask = MASK if masked else None
    job = make_job(
        store,
        "e7-named",
        stage="queued_authorized",
        mask=mask,
        document=request_document(allow_cloud=False),
    )
    editor = Editor(store)
    route = make_route(
        None if scenario.endswith("without_a_hook") else editor,
        mask_free=not masked,
        cloud=scenario == "cloud_route_without_allow_cloud",
        planned=sam_down(("sam_execution_failed",)),
    )
    coordinator = make_coordinator(store, (route,))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert editor.calls == 0 and final.state.is_terminal
    assert final.state is not State.COMPLETED_UNVERIFIED
    assert_no_image(store, job.job_id)
    record = disposition(store, job.job_id)
    assert record["gate_id"] in {"G23", "G34"}
    assert "sam_execution_failed" in record["reason_codes"]
    assert refusal in record["reason_codes"]


@pytest.mark.asyncio
async def test_e7_sam_down_with_the_setting_off_names_no_best_effort_reason(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "e7-off-named", stage="queued_authorized", mask=MASK)
    coordinator = make_coordinator(
        store,
        (make_route(Editor(store), planned=sam_down(("sam_execution_failed",))),),
        enabled=False,
    )
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert not any(
        str(code).startswith("best_effort_")
        for code in disposition(store, job.job_id)["reason_codes"]
    )


def test_a_placement_job_gets_no_best_effort_and_the_refusal_is_named(project_tmp: Path) -> None:
    """``REFUSED_PLACEMENT``: a plan-less edit cannot add an object (SAM cannot ground it)."""

    store = job_store(project_tmp)
    job = make_job(store, "placement")
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
    )
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),))
    assert coordinator.settle_without_plan(job.job_id, ("planner_incomplete",)) == (
        None,
        (effort.REFUSED_PLACEMENT,),
    )
    current = store.get_job(job.job_id)
    assert current is not None and current.state is State.PLANNING and editor.calls == 0


# --- decision 409: pose and layout permissions ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        ({"allow_pose_change": True, "allow_layout_change": True}, (True, True)),
        ({"allow_pose_change": False, "allow_layout_change": True}, (False, True)),
        ({"allow_pose_change": True, "allow_layout_change": False}, (True, False)),
        ({"allow_pose_change": False, "allow_layout_change": False}, (False, False)),
        # A missing flag is the request model's default (``False``: keep it).
        ({}, (False, False)),
        ({"allow_pose_change": True}, (True, False)),
        ({"allow_layout_change": True}, (False, True)),
    ],
)
@pytest.mark.parametrize("planning", [True, False])
async def test_a_plan_less_edit_honours_the_pose_and_layout_permissions_and_stays_unverified(
    project_tmp: Path, policy: dict[str, bool], expected: tuple[bool, bool], planning: bool
) -> None:
    store = job_store(project_tmp)
    job = make_job(
        store,
        "perm",
        stage="planning" if planning else "queued_authorized",
        document=request_document(**policy),
    )
    editor = Editor(store)
    route = make_route(editor, planned=None if planning else sam_down())
    coordinator = make_coordinator(store, (route,))
    if planning:
        queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
        assert queued is not None
        final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    else:
        final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(store, job.job_id, (REASON_MASK_FREE_BEST_EFFORT,))
    assert editor.permissions == [expected]
    summary = json.loads(
        store.read_artifact(store.candidates_for_job(job.job_id)[0].result_artifact_id)
    )
    assert (
        summary["best_effort"]["allow_pose_change"],
        summary["best_effort"]["allow_layout_change"],
    ) == expected


@pytest.mark.parametrize("key", ["allow_pose_change", "allow_layout_change"])
@pytest.mark.parametrize("value", ["yes", 1, None])
def test_a_non_boolean_pose_or_layout_flag_refuses_the_plan_less_edit(
    project_tmp: Path, key: str, value: Any
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "perm-bad", document=request_document(**{key: value}))
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),))
    assert coordinator.settle_without_plan(job.job_id, ("planner_incomplete",)) == (
        None,
        (effort.REFUSED_REQUEST_UNREADABLE,),
    )
    assert editor.calls == 0


# --- the cloud gate ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("allow_cloud", "ran"), [(False, False), (True, True)])
async def test_e7_cloud_route_needs_allow_cloud_and_budget(
    project_tmp: Path, allow_cloud: bool, ran: bool
) -> None:
    """The transport spy (the route's editor call) sees no call without ``allow_cloud``.

    The call budget is the coordinator's own setting, which refuses a zero budget at
    construction (``test_a_zero_cloud_budget_is_refused_before_any_route_choice``).
    """

    store = job_store(project_tmp)
    job = make_job(
        store,
        "e7-cloud",
        document=request_document(allow_cloud=allow_cloud),
    )
    spy = Editor(store)
    coordinator = make_coordinator(store, (make_route(spy, cloud=True),))
    result, refusal = coordinator.settle_without_plan(job.job_id, ("audit_execution_failed",))
    if ran:
        assert result is not None and refusal == ()
        final = await coordinator.run_until_pause(job.job_id, expected_etag=result.etag)
        assert final.state is State.COMPLETED_UNVERIFIED and spy.calls == 1
        assert_unverified_candidate(store, job.job_id, (REASON_MASK_FREE_BEST_EFFORT,))
    else:
        assert result is None and refusal != ()
        assert spy.calls == 0


def test_a_zero_cloud_budget_is_refused_before_any_route_choice(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    with pytest.raises(ValueError, match="logical-call count"):
        make_coordinator(
            store, (make_route(Editor(store), cloud=True),), max_editor_logical_calls=0
        )


@pytest.mark.asyncio
async def test_e7_a_gemini_only_chain_keeps_the_refusal_with_zero_cloud_calls(
    project_tmp: Path,
) -> None:
    """Q1: Gemini is evaluation-only, so it never serves a best-effort edit (N034 item 6)."""

    store = job_store(project_tmp)
    job = make_job(store, "e7-gemini", document=request_document(allow_cloud=True))
    spy = Editor(store)
    planned = Planned()
    gemini = make_route(spy, production=False, cloud=True, planned=planned)
    coordinator = make_coordinator(store, (gemini,), max_editor_logical_calls=1)
    assert coordinator.settle_without_plan(job.job_id, ("audit_execution_failed",)) == (
        None,
        (effort.REFUSED_NO_ROUTE,),
    )
    assert spy.calls == 0 and planned.calls == 0


# --- failures: no image, no retry ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("raise", effort.FAILED_EDITOR),
        ("unsupported", effort.FAILED_EDITOR),
        ("wrong_size", effort.FAILED_CANDIDATE),
        ("wrong_source", effort.FAILED_CANDIDATE),
        ("wrong_mask", effort.FAILED_CANDIDATE),
        ("wrong_pose", effort.FAILED_CANDIDATE),
    ],
)
async def test_an_editor_failure_or_unbound_result_ends_failed_with_no_image(
    project_tmp: Path, mode: str, reason: str
) -> None:
    """Q4: nothing is retried, nothing unchecked is served."""

    store = job_store(project_tmp)
    job = make_job(store, f"fail-{mode}")
    editor = Editor(store, mode=mode)
    coordinator = make_coordinator(store, (make_route(editor),))
    queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert queued is not None
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert final.state is State.FAILED and final.reason_code == reason
    assert editor.calls == 1
    assert_no_image(store, job.job_id)
    assert store.candidates_for_job(job.job_id) == ()
    record = disposition(store, job.job_id)
    assert record["gate_id"] == effort.BEST_EFFORT_GATE and record["outcome"] == "hard_refusal"
    assert record["passed_automated_checks"] is False


@pytest.mark.asyncio
async def test_a_cancel_request_before_the_run_cancels_without_a_call(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "cancelled")
    editor = Editor(store)
    coordinator = make_coordinator(store, (make_route(editor),))
    queued, _ = coordinator.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert queued is not None
    cancelling = store.request_cancel(job.job_id, expected_etag=queued.etag)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=cancelling.etag)
    assert final.state is State.CANCELLED and editor.calls == 0
    assert_no_image(store, job.job_id)


@pytest.mark.asyncio
async def test_a_queued_best_effort_job_with_the_setting_off_is_not_run(project_tmp: Path) -> None:
    """A restart with the setting turned off falls back to the planned path, never the edit."""

    store = job_store(project_tmp)
    job = make_job(store, "off-after-queue")
    editor = Editor(store)
    on = make_coordinator(store, (make_route(editor),))
    queued, _ = on.settle_without_plan(job.job_id, ("planner_incomplete",))
    assert queued is not None
    off = make_coordinator(store, (make_route(editor),), enabled=False)
    final = await off.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert editor.calls == 0
    assert final.state.is_terminal and final.state is not State.COMPLETED_UNVERIFIED
    assert_no_image(store, job.job_id)


# --- the real runtime and dispatcher -------------------------------------------------------------


def effort_runtime(
    project_tmp: Path,
    *,
    enabled: bool = True,
    auditor: ScriptedAuditor | None = None,
    mask_free: bool = True,
    mode: str = "ok",
) -> tuple[Any, Editor, Planned]:
    runtime = composed_runtime(project_tmp, auditor=auditor)
    editor, planned = Editor(runtime.store, mode=mode), Planned()
    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(make_route(editor, mask_free=mask_free, planned=planned),),
        settings=replace(
            candidate_settings(),
            review_mode=CandidateReviewMode.AUTOMATIC,
            best_effort_edit=enabled,
        ),
    )
    runtime._automatic_authorizer = None
    return runtime, editor, planned


async def run_dispatched(
    runtime: Any, project_tmp: Path, job_id: str, user_mask: bytes | None = None
) -> DurableCorrectionJob:
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    document = json.loads(metadata(SOURCE, job_id))
    if user_mask is not None:
        document["user_mask"] = {
            "role": "mask",
            "media_type": "image/png",
            "byte_count": len(user_mask),
            "sha256": hashlib.sha256(user_mask).hexdigest(),
        }
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(json.dumps(document))
    try:
        await dispatcher.submit(envelope, SOURCE, "actor-1", user_mask)
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            job = runtime.store.get_job(job_id)
            if job is not None and job.state.is_terminal:
                return job
            await asyncio.sleep(0.01)
        raise AssertionError("the automatic job did not reach a terminal state")
    finally:
        await dispatcher.close()


@pytest.mark.asyncio
async def test_e7_vlm_down_mask_free_route_runs(project_tmp: Path) -> None:
    runtime, editor, planned = effort_runtime(project_tmp, auditor=ScriptedAuditor(mode="fail"))
    final = await run_dispatched(runtime, project_tmp, "vlm-down")
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(runtime.store, "vlm-down", (REASON_MASK_FREE_BEST_EFFORT,))
    record = disposition(runtime.store, "vlm-down")
    assert record["reason_codes"][:2] == [REASON_MASK_FREE_BEST_EFFORT, "audit_execution_failed"]
    assert editor.calls == 1 and planned.calls == 0
    assert not {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"} & set(
        visited_states(runtime.store, "vlm-down")
    )
    await runtime.close()


@pytest.mark.asyncio
async def test_e7_vlm_down_with_a_user_mask_runs_the_hard_mask_route(project_tmp: Path) -> None:
    runtime, editor, _ = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=False
    )
    final = await run_dispatched(runtime, project_tmp, "vlm-down-masked", user_mask=MASK)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(runtime.store, "vlm-down-masked", (REASON_USER_MASK_BEST_EFFORT,))
    assert editor.seen_masks == [MASK]
    await runtime.close()


@pytest.mark.asyncio
async def test_e8_through_the_dispatcher_returns_the_source_without_a_mask(
    project_tmp: Path,
) -> None:
    runtime, editor, _ = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=False
    )
    final = await run_dispatched(runtime, project_tmp, "sdxl-no-mask")
    assert final.state is State.COMPLETED_UNVERIFIED
    record, data = delivered(runtime.store, "sdxl-no-mask")
    assert (record.label.label, record.label.reason_codes) == (
        LABEL_NOT_EDITED,
        (REASON_EDITOR_MASK_REQUIRED,),
    )
    assert data == SOURCE and editor.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_best_effort_off_keeps_g01(project_tmp: Path) -> None:
    runtime, editor, _ = effort_runtime(
        project_tmp, enabled=False, auditor=ScriptedAuditor(mode="fail")
    )
    final = await run_dispatched(runtime, project_tmp, "setting-off")
    assert final.state is State.FAILED and final.reason_code == "planning_requires_review"
    record = disposition(runtime.store, "setting-off")
    assert record["gate_id"] == "G01"
    assert record["reason_codes"] == ["planning_requires_review"]
    assert editor.calls == 0
    assert_no_image(runtime.store, "setting-off")
    await runtime.close()


@pytest.mark.asyncio
async def test_a_refused_best_effort_names_its_reason_in_the_unchanged_g01_record(
    project_tmp: Path,
) -> None:
    """Q2/Q5: the refusal reason joins the disposition; the job outcome is the old G01."""

    runtime, editor, _ = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=True
    )
    final = await run_dispatched(runtime, project_tmp, "masked-free-only", user_mask=MASK)
    assert final.state is State.FAILED and final.reason_code == "planning_requires_review"
    record = disposition(runtime.store, "masked-free-only")
    assert record["gate_id"] == "G01"
    assert record["reason_codes"] == ["planning_requires_review", effort.REFUSED_NO_ROUTE]
    assert editor.calls == 0
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger", sorted(effort.PLANNING_TRIGGERS))
async def test_the_real_runtime_queues_the_best_effort_job_for_a_blocked_planning_outcome(
    project_tmp: Path, trigger: str
) -> None:
    runtime, editor, planned = effort_runtime(project_tmp)
    submission = runtime.submit(
        request(SOURCE),
        actor_id="actor-1",
        source_bytes=SOURCE,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"e5-{trigger}",
        evaluated_at=datetime.now(UTC),
    )
    job = runtime.store.transition(
        submission.job.job_id, State.PLANNING, expected_etag=submission.job.etag
    )
    settled = runtime._persist_planning_outcome(job.job_id, _blocked("runtime-job", trigger))
    assert settled.state is State.CANDIDATE_QUEUED
    assert settled.reason_code == effort.BEST_EFFORT_QUEUED
    final = await runtime.run_candidates(job.job_id, expected_etag=settled.etag)
    assert final.state is State.COMPLETED_UNVERIFIED
    assert_unverified_candidate(runtime.store, job.job_id, (REASON_MASK_FREE_BEST_EFFORT,))
    assert editor.calls == 1 and planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_the_real_runtime_keeps_g01_for_a_stop_outside_the_allowlist(
    project_tmp: Path,
) -> None:
    runtime, editor, _ = effort_runtime(project_tmp)
    submission = runtime.submit(
        request(SOURCE),
        actor_id="actor-1",
        source_bytes=SOURCE,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="outside-allowlist",
        evaluated_at=datetime.now(UTC),
    )
    job = runtime.store.transition(
        submission.job.job_id, State.PLANNING, expected_etag=submission.job.etag
    )
    settled = runtime._persist_planning_outcome(
        job.job_id, _blocked("runtime-job", "planner_incomplete", "global_edit_not_permitted")
    )
    assert settled.state is State.FAILED and settled.reason_code == "planning_requires_review"
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G01"
    assert editor.calls == 0
    await runtime.close()
