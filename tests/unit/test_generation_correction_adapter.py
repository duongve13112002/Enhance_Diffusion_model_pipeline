"""GEN-CORRECT: the in-process adapter, the entry wiring and the end-to-end no-retrieval proof.

Labelled doubles: a fake job store, a stub correction runtime that runs the REAL gate and
automatic reference stage (with spies on the planner and the knowledge client) and a fake
dispatcher for the lifecycle cases. Nothing is a live service, model or network call.
Pre-mortem rows: ATK-COR-BIND-01/02/04, EXP-01, SPY-01/02/03, LIFE-01/02 and the dual-output
rule (the adapter never decides a generation verdict).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_receipt import GeneratedSourceProof
from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.automatic_review import AUTOMATIC_DISPOSITION_SCHEMA
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.config import GenerationCorrectionSettings
from image_correction.contracts import CorrectionRequest
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    PreEditorStatus,
    PriorGenerationMaterial,
    RequirementAuditCoordinator,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStoreError,
)
from image_correction.correction_jobs_api import (
    IN_PROCESS_JOB_ID,
    DurableCorrectionDispatcher,
)
from image_correction.correction_production import _planning_invocation
from image_correction.deliverable_label import DeliverableLabel
from image_correction.generation_correction import (
    GenerationCorrectionError,
    InProcessGenerationCorrector,
    correction_job_id,
)
from image_correction.generation_jobs import GeneratedPicture
from image_correction.generation_pipeline import CorrectionHandoff, StageFailureError
from image_correction.generation_references import (
    AllocationOutcome,
    GenerationAllocationRecord,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_SHA256,
    EditReferencePlan,
    PlannedEditReference,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlanningInvocation,
)
from image_correction.user_supplied_references import (
    USER_REFERENCE_DIGESTS_KEY,
    USER_REFERENCE_MODE_KEY,
    USER_REFERENCE_SUBJECTS_KEY,
    UserSuppliedReference,
    declared_user_references,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import (
    EmptyQueue,
    change_kind_ceiling_payload,
    generation_correction_payload,
    make_requirement_planner_service,
    queue_settings,
)
from tests.support.generation_polarity import stated_ledger
from tests.support.generation_reference_send import encode, gradient
from tests.unit.auto_reference_doubles import NOW, Ref, ScriptedJudge, build_bundle
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import (
    PLANNER,
    SOURCE_PNG,
    _references,
)
from tests.unit.test_correction_gate import ScriptedAuditor, _coordinator
from tests.unit.test_correction_gate_prior import FailingPlanner, generation_ledger
from tests.unit.test_r3_prov_238 import edit_entry

GEN_JOB = "gen-0123456789abcdef01234567"
ACTOR = "actor-1"
SOURCE_SHA = hashlib.sha256(SOURCE_PNG).hexdigest()


def settings(**updates: Any) -> GenerationCorrectionSettings:
    values = generation_correction_payload(
        mode="after_generation", provider_profile_id="profile-1", **updates
    )
    return GenerationCorrectionSettings.model_validate(values)


@dataclass
class Job:
    state: CorrectionJobState
    reason_code: str | None = None
    etag: str = "e" * 64
    actor_id: str = ACTOR
    job_id: str = ""  # read only by the partial-result reader of a completed_unverified job


EMPTY_REPORT_ID = "candidate-report"
EMPTY_REPORT = b"{}"


class FakeStore:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self.artifacts: dict[str, list[Any]] = {}
        self.blobs: dict[str, bytes] = {}
        self.deliverables: dict[str, Any] = {}
        self.report = EMPTY_REPORT

    def current_deliverable(self, job_id: str) -> Any:
        return self.deliverables.get(job_id)

    def delivered_restoration(self, job_id: str) -> None:
        """The stored report of this double carries no restore record."""

    def waiting_queue(self, _settings: Any) -> EmptyQueue:
        return EmptyQueue()

    def get_job(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def artifacts_for_job(self, job_id: str) -> tuple[Any, ...]:
        return tuple(self.artifacts.get(job_id, ()))

    def candidates_for_job(self, job_id: str) -> tuple[Any, ...]:
        # R-238: the delivered candidate's stored report, an edit that sent no duty reference.
        return (
            SimpleNamespace(
                ordinal=0,
                result_artifact_id=EMPTY_REPORT_ID,
                result_sha256=hashlib.sha256(self.report).hexdigest(),
                reason_codes=(),
            ),
        )

    def read_artifact(self, artifact_id: str) -> bytes:
        if artifact_id == EMPTY_REPORT_ID:
            return self.report
        return self.blobs[artifact_id]

    def add(
        self, job_id: str, kind: CorrectionArtifactKind, data: bytes, sha: str | None = None
    ) -> None:
        artifact_id = f"{job_id}-{kind.value}-{len(self.blobs)}"
        self.blobs[artifact_id] = data
        digest = sha or hashlib.sha256(data).hexdigest()
        self.artifacts.setdefault(job_id, []).append(
            SimpleNamespace(
                artifact_id=artifact_id, kind=kind, sha256=digest, media_type="image/png"
            )
        )


def disposition_document(own_job_id: str, sha: str, **overrides: Any) -> bytes:
    """The correction job's own automatic-pass record (``automatic_review.write_disposition``)."""

    delivered = {
        "candidate_sha256": sha,
        "result_sha256": sha,
        "mandatory_violated": 0,
        "mandatory_unverifiable": 0,
        "mandatory_preservation_failed": 0,
    }
    delivered.update(overrides.pop("delivered", {}))
    document: dict[str, Any] = {
        "schema": AUTOMATIC_DISPOSITION_SCHEMA,
        "job_id": own_job_id,
        "review_mode": "automatic",
        "gate_id": "automatic_pass",
        "outcome": "passed_automated_checks",
        "terminal_state": "completed",
        "passed_automated_checks": True,
        "defect_reasons": [],
        "delivered_candidate": delivered,
    }
    document.update(overrides)
    return json.dumps(document).encode()


class FakeDispatcher:
    """Records submissions and cancels; the job's state is scripted by the test."""

    def __init__(
        self,
        store: FakeStore,
        *,
        final: CorrectionJobState | None,
        disposition: dict[str, Any] | bool | None = True,
    ) -> None:
        self.store = store
        self.final = final
        # True: a valid automatic-pass record; a dict: overrides; None/False: no record.
        self.disposition = disposition
        self.submitted: list[tuple[Any, bytes, str, Any]] = []
        self.user_references: tuple[Any, ...] = ()
        self.cancels: list[str] = []
        self.idle_waits: list[str] = []

    async def submit_in_process(
        self,
        envelope: Any,
        source: bytes,
        actor: str,
        *,
        prior: Any,
        user_references: tuple[Any, ...] = (),
    ) -> Any:
        self.submitted.append((envelope, source, actor, prior))
        self.user_references = user_references
        job_id = envelope.request.request_id
        self.store.jobs[job_id] = Job(CorrectionJobState.QUEUED)
        self.store.add(job_id, CorrectionArtifactKind.SOURCE_IMAGE, source)
        if self.final is not None:
            self.store.jobs[job_id] = Job(self.final, reason_code="fake")
            self.store.add(job_id, CorrectionArtifactKind.RAW_CANDIDATE, b"corrected")
            if self.disposition:
                overrides = self.disposition if isinstance(self.disposition, dict) else {}
                self.store.add(
                    job_id,
                    CorrectionArtifactKind.AUTOMATIC_DISPOSITION,
                    disposition_document(
                        job_id, hashlib.sha256(b"corrected").hexdigest(), **overrides
                    ),
                )
        return SimpleNamespace(job=SimpleNamespace(job_id=job_id))

    async def wait_job_idle(self, job_id: str) -> bool:
        self.idle_waits.append(job_id)
        return True

    async def cancel(self, job_id: str, *, expected_etag: str, actor_id: str) -> Any:
        self.cancels.append(job_id)
        self.store.jobs[job_id] = Job(CorrectionJobState.CANCELLED)
        return self.store.jobs[job_id]


def handoff(**updates: Any) -> CorrectionHandoff:
    ledger = generation_ledger()
    values: dict[str, Any] = {
        "job_id": GEN_JOB,
        "actor_id": ACTOR,
        "original_prompt": "entity:cat",
        "candidate_index": 1,
        "candidate_sha256": SOURCE_SHA,
        "candidate_bytes": SOURCE_PNG,
        "media_type": "image/png",
        "width": 8,
        "height": 8,
        "ledger": ledger,
        "bundle": None,
        "service_bundle_bytes": None,
        "reference_blobs": {},
        "allow_cloud": False,
        "generator_identity": {"model_id": "m"},
        "attested_violations": (),
    }
    values.update(updates)
    return CorrectionHandoff(**values)


@pytest.mark.asyncio
async def test_edit_reference_plan_reaches_production_gate_at_construction(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_correction_runtime import composed_runtime

    ledger = generation_ledger().model_copy(update={"edit_job": "edit-v1"})
    references = tuple(
        UserSuppliedReference(
            sha256=hashlib.sha256(data).hexdigest(),
            media_type="image/png",
            subject=f"test reference {index}",
            data=data,
        )
        for index, data in enumerate((encode(gradient(8, 8)), encode(gradient(8, 16))), start=1)
    )
    rows = tuple(
        PlannedEditReference(
            reference_id=reference.reference_id,
            automatic=False,
            original_sha256=reference.sha256,
            requirement_ids=(),
            sent_sha256=reference.sha256,
            sent_width=8,
            sent_height=height,
            sent_byte_count=len(reference.data),
        )
        for reference, height in zip(references, (8, 16), strict=True)
    )
    plan = EditReferencePlan(
        source_sha256=SOURCE_SHA,
        ledger_sha256=ledger.sha256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id="profile-1",
        references=rows,
    )
    correction_settings = settings(max_reference_images=2)
    auditor = ScriptedAuditor(mode="no_op")
    runtime = composed_runtime(
        project_tmp,
        auditor=auditor,
        change_kind_ceiling=correction_settings.permissions.change_kind_ceiling,
    )
    runtime._candidates._settings = replace(
        runtime._candidates._settings, review_mode=CandidateReviewMode.AUTOMATIC
    )

    async def forbid_planner(*_args: object, **_kwargs: object) -> None:
        pytest.fail("the generation ledger must reach the gate without a second planner")

    monkeypatch.setattr(runtime._requirements.planner, "plan", forbid_planner)
    built: list[Any] = []

    def planning(*args: Any, **kwargs: Any) -> Any:
        built.append(_planning_invocation(runtime, *args, **kwargs))
        return built[-1]

    dispatcher = DurableCorrectionDispatcher(
        runtime=runtime,
        planning_factory=planning,
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    corrector = InProcessGenerationCorrector(
        dispatcher=dispatcher,
        store=runtime.store,
        settings=correction_settings,
        output_root="runs/generation",
        poll_seconds=0.01,
    )
    job_id = correction_job_id(GEN_JOB)
    try:
        outcome = await asyncio.wait_for(
            corrector.correct(
                handoff(
                    ledger=ledger,
                    user_references=references,
                    edit_reference_plan=plan,
                    edit_instruction=True,
                    generated_source=GeneratedPicture(GEN_JOB, "c" * 64, SOURCE_SHA),
                )
            ),
            timeout=30,
        )
        # The scripted auditor has no comparison receipt. It cannot attest that
        # the source already satisfies an edit that depends on the two samples.
        assert outcome.state == CorrectionJobState.FAILED.value
        assert outcome.reason_code == "audit_comparison_binding_mismatch"
        assert auditor.bound_ledgers == [ledger]
        (planning,) = [
            item
            for item in runtime.store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        raw_evidence = loads_bounded(
            runtime.store.read_artifact(planning.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
        # The production evidence readers reconstruct the SkipValidation ledger first.
        stored_ledger = RequirementLedger.model_validate(raw_evidence["ledger"])
        evidence = PreEditorOutcome.model_validate({**raw_evidence, "ledger": stored_ledger})
        assert evidence.status is PreEditorStatus.NEEDS_REVIEW
        assert evidence.reason_codes == ("audit_comparison_binding_mismatch",)
        assert evidence.ledger_sha256 == ledger.sha256
        # Decision 1175: the proof of the generated SOURCE outlives planning in this evidence.
        assert evidence.generated_source == GeneratedSourceProof(
            job_id, SOURCE_SHA, GEN_JOB, "c" * 64
        )
        # The audit got the same proof and asks the runtime's generation service about it.
        (invocation,) = built
        asked = invocation.audit.generated_source
        assert asked.proof == evidence.generated_source
        assert asked.current() is False
        runtime.generated_source_check = lambda found: found == asked.proof
        assert asked.current() is True
        assert stored_ledger == ledger and stored_ledger.edit_job == "edit-v1"
        assets = runtime.load_request_assets(job_id, cloud_editor=False, evaluated_at=NOW)
        assert assets.user_references == references
        assert assets.request.edit_job == "edit-v1"
        assert assets.request.upstream_metadata[EDIT_REFERENCE_PLAN_SHA256] == plan.sha256
        assert outcome.source_sha256 == SOURCE_SHA and outcome.ledger_sha256 == ledger.sha256
        assert not outcome.passed
        assert await dispatcher.wait_job_idle(job_id)
        assert dispatcher._priors == {}
    finally:
        await corrector.aclose()
        await dispatcher.close()


def adapter(dispatcher: Any, store: FakeStore, **config: Any) -> InProcessGenerationCorrector:
    return InProcessGenerationCorrector(
        dispatcher=dispatcher,
        store=store,  # type: ignore[arg-type]
        settings=settings(**config),
        output_root="runs/generation",
        poll_seconds=0.01,
    )


def frozen_allocations(
    built: Any, outcome: AllocationOutcome
) -> tuple[GenerationAllocationRecord, ...]:
    """One allocation record per service-bundle member, without picture parts."""

    return tuple(
        GenerationAllocationRecord(
            keyword_id=f"G{index}",
            requirement_id=keyword.requirement_id,
            record_id=entry.record_id,
            reference_asset_id=entry.binding.reference_asset_id,
            blob_id=entry.blob.blob_id,
            rank=entry.rank,
            fusion=entry.scores.fusion,
            raw_cosine=entry.scores.raw_cosine,
            outcome=outcome,
        )
        for index, keyword in enumerate(built.bundle.keywords, start=1)
        for entry in keyword.entries
    )


def frozen_service(ledger: Any, **overrides: Any) -> tuple[Any, Any]:
    """A generation-principal service bundle and the generation-bundle stand-in naming it."""

    cat = ledger.requirements[0].id
    built = build_bundle(
        [(cat, "cat", [Ref("cat-1", raw=0.9)])],
        job_id=overrides.pop("job_id", GEN_JOB),
        ledger_sha256=overrides.pop("ledger_sha256", ledger.sha256),
        principal_id=GENERATION_PRINCIPAL_ID,
        **overrides,
    )
    bundle = SimpleNamespace(
        sha256="9" * 64,
        service_bundle_id=built.bundle.bundle_id,
        service_bundle_sha256=built.bundle.bundle_sha256,
        request_sha256=built.bundle.request_sha256,
        # R3-REF-VERIFY: verification off (no record), unless a test sets one.
        reference_verification=None,
        route_a=(),
        catalogue_binding=False,
        # R3-MERGED-VLM: no merged concept record unless a test sets one.
        merged_concepts=None,
        # No picture was sent, so every member was dropped; a test that sets references says "sent".
        references=(),
        allocations=frozen_allocations(built, "dropped_by_cap"),
    )
    return built, bundle


# --- request building ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_proof_of_other_bytes_is_refused_and_never_restamped() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    foreign = GeneratedPicture(GEN_JOB, "c" * 64, "d" * 64)
    with pytest.raises(GenerationCorrectionError, match="generated_source_binding_mismatch"):
        await adapter(dispatcher, store).correct(handoff(generated_source=foreign))
    assert dispatcher.submitted == []


@pytest.mark.asyncio
async def test_the_request_binds_the_candidate_the_policy_and_the_reserved_job_id() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    corrector = adapter(
        dispatcher,
        store,
        preservation_mode="pixel_exact",
        max_edit_rounds=2,
        max_reference_images=3,
    )
    outcome = await corrector.correct(handoff(allow_cloud=True))
    envelope, source, actor, prior = dispatcher.submitted[0]
    request: CorrectionRequest = envelope.request
    assert request.request_id == correction_job_id(GEN_JOB)
    assert IN_PROCESS_JOB_ID.fullmatch(request.request_id)
    assert source == SOURCE_PNG and actor == ACTOR
    assert request.source_sha256 == SOURCE_SHA and request.enhanced_prompt is None
    assert (request.source_size.width, request.source_size.height) == (8, 8)
    assert request.policy.allow_cloud is True and request.policy.preservation_mode == "pixel_exact"
    assert request.policy.max_edit_rounds == 2 and request.policy.max_reference_images == 3
    assert request.policy.allow_global_edit is False and request.policy.allow_pose_change is False
    assert (
        request.policy.allow_partial_result is False and request.provider_profile_id == "profile-1"
    )
    assert request.output_dir == f"runs/generation/{GEN_JOB}/correction"
    assert request.upstream_metadata["ledger_sha256"] == handoff().ledger.sha256
    assert request.upstream_metadata["generator_model_id"] == "m"
    assert request.generated_image.source_sha256 == SOURCE_SHA
    assert prior.ledger is handoff().ledger or prior.ledger.sha256 == handoff().ledger.sha256
    assert prior.generated_source is None
    assert outcome.source_sha256 == SOURCE_SHA and outcome.passed is True
    assert outcome.result_sha256 == hashlib.sha256(b"corrected").hexdigest()


@pytest.mark.asyncio
async def test_user_references_are_declared_in_the_request_and_handed_to_the_dispatcher() -> None:
    # E1c (decision 497): the request digest binds the references' order, digests and subjects.
    first = UserSuppliedReference(
        sha256=hashlib.sha256(b"ref-one").hexdigest(),
        media_type="image/png",
        subject="red coat",
        data=b"ref-one",
    )
    second = UserSuppliedReference(
        sha256=hashlib.sha256(b"ref-two").hexdigest(),
        media_type="image/jpeg",
        subject="reference provided with the request",
        data=b"ref-two",
    )
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    await adapter(dispatcher, store).correct(handoff(user_references=(first, second)))
    metadata = dispatcher.submitted[0][0].request.upstream_metadata
    assert declared_user_references(metadata) == (
        (first.sha256, "red coat"),
        (second.sha256, "reference provided with the request"),
    )
    assert dispatcher.user_references == (first, second)
    assert dispatcher.submitted[0][0].request.explicit_reference_ids == ()


@pytest.mark.asyncio
async def test_a_job_without_user_references_declares_none_and_hands_none_over() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    await adapter(dispatcher, store).correct(handoff())
    metadata = dispatcher.submitted[0][0].request.upstream_metadata
    assert USER_REFERENCE_DIGESTS_KEY not in metadata
    assert USER_REFERENCE_SUBJECTS_KEY not in metadata
    assert dispatcher.user_references == ()


@pytest.mark.asyncio
async def test_the_request_asks_only_for_the_permissions_the_profile_states() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    corrector = adapter(
        dispatcher,
        store,
        permissions={
            "pose_change": True,
            "layout_change": True,
            "global_edit": False,
            "partial_result": False,
            "change_kind_ceiling": change_kind_ceiling_payload(pose=True, layout=True),
        },
    )
    await corrector.correct(handoff())
    policy = dispatcher.submitted[0][0].request.policy
    assert (policy.allow_pose_change, policy.allow_layout_change) == (True, True)
    assert policy.allow_global_edit is False and policy.allow_partial_result is False


@pytest.mark.asyncio
async def test_the_request_asks_for_a_partial_result_only_when_the_profile_states_it() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    corrector = adapter(
        dispatcher,
        store,
        permissions={
            "pose_change": False,
            "layout_change": False,
            "global_edit": False,
            "partial_result": True,
            "change_kind_ceiling": change_kind_ceiling_payload(),
        },
    )
    await corrector.correct(handoff())
    policy = dispatcher.submitted[0][0].request.policy
    assert policy.allow_partial_result is True and policy.allow_global_edit is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured", "count", "unlimited"), [(3, 3, False), (0, 0, False), (None, None, True)]
)
async def test_the_request_carries_the_profile_extra_call_limit_and_an_explicit_null_is_unlimited(
    configured: int | None, count: int | None, unlimited: bool
) -> None:
    # Decision 476: a count is sent as is; an explicit null is the explicit unlimited flag, never
    # the unset value that would follow the deployment cap.
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    await adapter(dispatcher, store, max_extra_vlm_calls=configured).correct(handoff())
    policy = dispatcher.submitted[0][0].request.policy
    assert (policy.max_extra_vlm_calls, policy.extra_vlm_calls_unlimited) == (count, unlimited)
    assert policy.extra_vlm_calls_limit() == count


@pytest.mark.asyncio
async def test_bind04_bytes_that_do_not_match_their_digest_are_never_submitted() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    with pytest.raises(GenerationCorrectionError, match="source_byte_hash_mismatch"):
        await adapter(dispatcher, store).correct(handoff(candidate_bytes=SOURCE_PNG + b"x"))
    assert dispatcher.submitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("other_job", "frozen_bundle_binding_mismatch"),
        ("other_ledger", "frozen_bundle_binding_mismatch"),
        ("no_material", "frozen_bundle_material_missing"),
        ("other_bundle_id", "frozen_bundle_binding_mismatch"),
    ],
)
async def test_bind02_a_foreign_or_incomplete_frozen_bundle_is_never_submitted(
    case: str, code: str
) -> None:
    ledger = generation_ledger()
    options: dict[str, Any] = {}
    if case == "other_job":
        options["job_id"] = "gen-ffffffffffffffffffffffff"
    if case == "other_ledger":
        options["ledger_sha256"] = "f" * 64
    built, bundle = frozen_service(ledger, **options)
    if case == "other_bundle_id":
        bundle.service_bundle_id = "another-bundle"
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    material = None if case == "no_material" else built.bundle_bytes
    with pytest.raises(GenerationCorrectionError, match=code):
        await adapter(dispatcher, store).correct(
            handoff(ledger=ledger, bundle=bundle, service_bundle_bytes=material)
        )
    assert dispatcher.submitted == []


@pytest.mark.asyncio
async def test_a_withheld_frozen_bundle_reaches_the_correction_as_no_bundle() -> None:
    """R3-REF-VERIFY F1: the pipeline withheld the bundle, so the correction gets none and
    echoes none; the reason travels in the metadata."""

    ledger = generation_ledger()
    built, bundle = frozen_service(ledger)
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    withheld = handoff(
        ledger=ledger,
        bundle=bundle,
        service_bundle_bytes=None,
        frozen_bundle_withheld="frozen_member_unverified",
    )
    assert withheld.frozen_service_ids == (None, None)
    await adapter(dispatcher, store).correct(withheld)
    envelope, _source, _actor, prior = dispatcher.submitted[0]
    assert prior.frozen_bundle.retrieved is None
    metadata = envelope.request.upstream_metadata
    assert metadata["bundle_id"] is None and metadata["bundle_sha256"] is None
    assert metadata["frozen_bundle_withheld"] == "frozen_member_unverified"
    assert built.bundle.bundle_id not in json.dumps(dict(metadata))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["unavailable", "member_not_kept"])
async def test_a_frozen_bundle_with_an_unkept_member_is_never_submitted(case: str) -> None:
    """Defence in depth behind the pipeline's withheld rule (F1)."""

    ledger = generation_ledger()
    built, bundle = frozen_service(ledger)
    bundle.reference_verification = SimpleNamespace(
        status="unavailable" if case == "unavailable" else "verified"
    )
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    with pytest.raises(GenerationCorrectionError, match="frozen_bundle_unverified"):
        await adapter(dispatcher, store).correct(
            handoff(ledger=ledger, bundle=bundle, service_bundle_bytes=built.bundle_bytes)
        )
    assert dispatcher.submitted == []
    # Every member kept: the frozen bundle is reused.
    bundle.reference_verification = SimpleNamespace(status="verified")
    bundle.allocations = frozen_allocations(built, "sent")
    bundle.references = tuple(
        SimpleNamespace(
            requirement_ids=(keyword.requirement_id,),
            record_id=entry.record_id,
            reference_asset_id=entry.binding.reference_asset_id,
            blob_id=entry.blob.blob_id,
        )
        for keyword in built.bundle.keywords
        for entry in keyword.entries
    )
    await adapter(dispatcher, store).correct(
        handoff(
            ledger=ledger,
            bundle=bundle,
            service_bundle_bytes=built.bundle_bytes,
            reference_blobs=dict(built.blobs),
        )
    )
    assert dispatcher.submitted[0][3].frozen_bundle.retrieved is not None


def test_a_profile_without_correction_cannot_build_the_adapter() -> None:
    off = GenerationCorrectionSettings.model_validate(generation_correction_payload())
    with pytest.raises(StageFailureError, match="correction_not_wired"):
        InProcessGenerationCorrector(
            dispatcher=object(),  # type: ignore[arg-type]
            store=object(),  # type: ignore[arg-type]
            settings=off,
            output_root="runs/x",
        )


# --- what counts as a pass --------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "disposition"),
    [
        ("no_record", None),
        ("human_review", {"review_mode": "human"}),
        ("not_the_pass_gate", {"gate_id": "automatic_exit"}),
        ("not_passed", {"passed_automated_checks": False}),
        ("not_completed_record", {"terminal_state": "completed_unverified"}),
        ("other_job", {"job_id": "gen-ffffffffffffffffffffffff-correction"}),
        ("other_schema", {"schema": "other-v1"}),
        ("defects", {"defect_reasons": ["mandatory_requirement_violated"]}),
        ("violated", {"delivered": {"mandatory_violated": 1}}),
        ("unverifiable", {"delivered": {"mandatory_unverifiable": 1}}),
        ("preservation", {"delivered": {"mandatory_preservation_failed": 1}}),
        ("foreign_digest", {"delivered": {"candidate_sha256": "f" * 64}}),
        ("no_delivered", {"delivered_candidate": None}),
    ],
)
async def test_a_completed_state_alone_is_never_a_pass(
    case: str, disposition: dict[str, Any] | None
) -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED, disposition=disposition)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.state == "completed" and outcome.passed is False, case


@pytest.mark.asyncio
async def test_a_recorded_automatic_pass_names_the_delivered_digest() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.passed is True
    assert outcome.result_sha256 == hashlib.sha256(b"corrected").hexdigest()


def stored_deliverable(
    store: FakeStore,
    label: DeliverableLabel,
    *,
    kind: str = "raw_candidate",
    sha: str | None = None,
) -> str:
    digest = sha or hashlib.sha256(b"corrected").hexdigest()
    store.deliverables[f"{GEN_JOB}-correction"] = SimpleNamespace(
        kind=kind, sha256=digest, label=label, candidate_index=0
    )
    return digest


UNVERIFIED_LABEL = DeliverableLabel("unverified", ("review_pending",))


@pytest.mark.asyncio
async def test_the_correction_offers_the_image_and_label_its_own_store_bound() -> None:
    """R3-ALWAYS-IMAGE B1 (decision 384(3)): the offer is the store's record, verbatim."""

    store = FakeStore()
    dispatcher = FakeDispatcher(
        store, final=CorrectionJobState.COMPLETED_UNVERIFIED, disposition=None
    )
    stored = stored_deliverable(store, UNVERIFIED_LABEL)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.delivered_sha256 == stored
    assert outcome.delivered_label == UNVERIFIED_LABEL.record()
    assert outcome.passed is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "state", "kind", "sha"),
    [
        ("source_is_not_a_correction_image", CorrectionJobState.COMPLETED, "source", None),
        ("digest_is_not_a_stored_final", CorrectionJobState.COMPLETED, "raw_candidate", "f" * 64),
        ("failed_job", CorrectionJobState.FAILED, "raw_candidate", None),
        ("cancelled_job", CorrectionJobState.CANCELLED, "raw_candidate", None),
    ],
)
async def test_the_correction_offers_nothing_it_cannot_serve_or_did_not_deliver(
    case: str, state: CorrectionJobState, kind: str, sha: str | None
) -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=state)
    stored_deliverable(store, UNVERIFIED_LABEL, kind=kind, sha=sha)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert (outcome.delivered_sha256, outcome.delivered_label) == (None, None), case


@pytest.mark.asyncio
async def test_a_correction_without_a_stored_deliverable_offers_nothing() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.passed is True and outcome.delivered_sha256 is None
    # R-238: a claimed pass whose edited deliverable is not stored cannot say what it used.
    assert outcome.licence == () and outcome.licence_unreadable is True


@pytest.mark.asyncio
async def test_a_stored_deliverable_gives_the_outcome_its_licence_entries() -> None:
    store = FakeStore()
    store.report = json.dumps({"auto_references": {"licence": [edit_entry("a", "va")]}}).encode()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    stored_deliverable(store, UNVERIFIED_LABEL)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.licence_unreadable is False
    assert [item["rights_version_id"] for item in outcome.licence] == ["va"]


@pytest.mark.asyncio
async def test_a_corrupt_stored_licence_list_is_flagged_on_the_outcome() -> None:
    store = FakeStore()
    store.report = json.dumps({"auto_references": {"licence": [123]}}).encode()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    stored_deliverable(store, UNVERIFIED_LABEL)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.licence == () and outcome.licence_unreadable is True


@pytest.mark.asyncio
async def test_an_unreadable_deliverable_record_offers_nothing() -> None:
    store = FakeStore()

    def unreadable(_job_id: str) -> Any:
        raise CorrectionJobStoreError("deliverable_record_invalid")

    store.current_deliverable = unreadable  # type: ignore[method-assign]
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert (outcome.delivered_sha256, outcome.delivered_label) == (None, None)


@pytest.mark.asyncio
async def test_an_automatic_pass_that_carries_a_cap_is_not_a_pass() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    submit = dispatcher.submit_in_process

    async def with_cap(envelope: Any, source: bytes, actor: str, *, prior: Any, **rest: Any) -> Any:
        result = await submit(envelope, source, actor, prior=prior, **rest)
        evidence = {"auto_references": {"cap_reasons": ["bundle_expired"]}}
        store.add(
            envelope.request.request_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            json.dumps(evidence).encode(),
        )
        return result

    dispatcher.submit_in_process = with_cap  # type: ignore[method-assign]
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.cap_reasons == ("bundle_expired",) and outcome.passed is False


@pytest.mark.asyncio
async def test_a_generated_candidates_set_is_optional_and_a_route_record_reaches_the_outcome() -> (
    None
):
    # Decision 497 for a generated candidate: the references are declared optional (the mode is
    # part of the digest-bound request), and the reason a route left them out is reported beside
    # the verdict, which it does not change.
    reference = UserSuppliedReference(
        sha256=hashlib.sha256(b"ref-one").hexdigest(),
        media_type="image/png",
        subject="red coat",
        data=b"ref-one",
        required=False,
    )
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    submit = dispatcher.submit_in_process

    async def with_record(
        envelope: Any, source: bytes, actor: str, *, prior: Any, **rest: Any
    ) -> Any:
        result = await submit(envelope, source, actor, prior=prior, **rest)
        body = json.dumps({"sent": False, "reason": "editor_takes_no_references"}).encode()
        store.add(
            envelope.request.request_id, CorrectionArtifactKind.USER_REFERENCE_DISPOSITION, body
        )
        return result

    dispatcher.submit_in_process = with_record  # type: ignore[method-assign]
    outcome = await adapter(dispatcher, store).correct(handoff(user_references=(reference,)))
    metadata = dispatcher.submitted[0][0].request.upstream_metadata
    assert metadata[USER_REFERENCE_MODE_KEY] == "optional"
    assert outcome.user_references_not_sent == "editor_takes_no_references"


@pytest.mark.asyncio
async def test_a_job_whose_references_were_sent_reports_none_left_out() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.user_references_not_sent is None


# --- lifecycle -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_job_paused_for_a_person_is_reported_and_not_waited_on_or_cancelled() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.AWAITING_PLAN_REVIEW)
    corrector = adapter(dispatcher, store)
    outcome = await asyncio.wait_for(corrector.correct(handoff()), timeout=5)
    assert outcome.state == "awaiting_plan_review" and outcome.passed is False
    await corrector.release(GEN_JOB)
    assert dispatcher.cancels == []


@pytest.mark.asyncio
async def test_life01_cancelling_the_wait_cancels_the_running_correction_job() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    corrector = adapter(dispatcher, store)
    task = asyncio.ensure_future(corrector.correct(handoff()))
    for _ in range(100):
        if dispatcher.submitted:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert dispatcher.cancels == [correction_job_id(GEN_JOB)]
    await corrector.release(GEN_JOB)
    assert dispatcher.cancels == [correction_job_id(GEN_JOB)]


@pytest.mark.asyncio
async def test_release_cancels_a_job_that_is_still_running_and_never_raises() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    corrector = adapter(dispatcher, store)
    task = asyncio.ensure_future(corrector.correct(handoff()))
    for _ in range(100):
        if dispatcher.submitted:
            break
        await asyncio.sleep(0.01)
    await corrector.release(GEN_JOB)
    assert dispatcher.cancels == [correction_job_id(GEN_JOB)]
    outcome = await asyncio.wait_for(task, timeout=5)
    assert outcome.state == "cancelled"
    await corrector.release("gen-unknown")


# --- end to end through the real dispatcher, gate and stage ----------------------------------


class GateRuntime:
    """A stub durable runtime whose planning step runs the real gate and records its outcome."""

    def __init__(
        self, store: FakeStore, coordinator: RequirementAuditCoordinator, root: Path
    ) -> None:
        self.store = store
        self.coordinator = coordinator
        self.root = root
        self.outcomes: list[Any] = []

    def submit(self, request: Any, **kwargs: Any) -> Any:
        self.store.jobs[request.request_id] = Job(CorrectionJobState.QUEUED)
        self.store.add(
            request.request_id, CorrectionArtifactKind.SOURCE_IMAGE, kwargs["source_bytes"]
        )
        job = SimpleNamespace(job_id=request.request_id, state=CorrectionJobState.QUEUED)
        return SimpleNamespace(job=job, created=True, planning_request=request)

    async def execute_planning(self, submission: Any, invocation: CorrectionGateInvocation) -> Any:
        outcome = await self.coordinator.run(invocation)
        self.outcomes.append(outcome)
        job_id = submission.job.job_id
        state = {
            PreEditorStatus.NO_OP: CorrectionJobState.COMPLETED,
            PreEditorStatus.NEEDS_REVIEW: CorrectionJobState.NEEDS_REVIEW,
        }.get(outcome.status, CorrectionJobState.AWAITING_PLAN_REVIEW)
        if (
            outcome.auto_reference_payload is not None
            and outcome.auto_reference_payload.bundle_bytes
        ):
            self.store.add(
                job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
                outcome.auto_reference_payload.bundle_bytes,
            )
        if outcome.auto_references is not None:
            self.store.add(
                job_id,
                CorrectionArtifactKind.PLANNING_EVIDENCE,
                json.dumps(
                    {"auto_references": outcome.auto_references.model_dump(mode="json")}
                ).encode(),
            )
        self.store.jobs[job_id] = Job(state)
        return SimpleNamespace(job_id=job_id, state=state, candidate_review_mode=None), None

    def record_background_failure(self, job_id: str) -> None:
        raise AssertionError("no background failure expected")


def invocation_for(
    root: Path,
    submission: Any,
    source: bytes,
    *,
    prior: PriorGenerationMaterial | None = None,
) -> CorrectionGateInvocation:
    request = submission.planning_request
    folder = root / "runs" / "e2e"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "source.png"
    path.write_bytes(source)
    original = build_prompt_envelope(
        prompt_id="correction-original",
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        declared_format=PromptFormat.TAGS,
    )
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type="image/png",
            width=8,
            height=8,
            data=source,
        ),
    )
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            width=8,
            height=8,
        ),
        path,
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request, source_image=attachment, change_kind_ceiling=UNGATED_CHANGE_KINDS
        ),
        prior=prior,
    )


def end_to_end(
    root: Path, clock_now: Any = NOW, *, proven: bool = True, reuse_policy: str = "refuse"
) -> tuple[Any, ...]:
    ledger = generation_ledger()
    if proven:
        ledger = stated_ledger(ledger)
    built, bundle = frozen_service(ledger)
    service = Service(built)
    calls: list[int] = []

    def factory() -> Any:
        calls.append(1)
        return knowledge_client(service)

    stage = AutoReferenceStage(
        settings=_references(trigger="always", frozen_reuse_unproven_negation=reuse_policy),
        planner_settings=PLANNER,
        client_factory=factory,
        judge=ScriptedJudge(default="mismatch"),
        project_root=root,
        max_source_bytes=1_000_000,
        clock=lambda: clock_now,
    )
    base = _coordinator(ScriptedAuditor(mode="no_op"))
    FailingPlanner.calls = 0
    planner = make_requirement_planner_service(
        FailingPlanner,
        include_source_image=False,
        primary=base._planner._primary,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    coordinator = RequirementAuditCoordinator(
        planner=planner, auditor=ScriptedAuditor(mode="no_op"), auto_references=stage
    )
    store = FakeStore()
    runtime = GateRuntime(store, coordinator, root)
    dispatcher = DurableCorrectionDispatcher(
        runtime=runtime,  # type: ignore[arg-type]
        planning_factory=partial(invocation_for, root),
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    corrector = adapter(dispatcher, store)
    return corrector, runtime, service, calls, ledger, built, bundle


@pytest.mark.asyncio
async def test_spy01_spy02_spy03_correction_never_plans_retrieves_or_downloads(
    tmp_path: Path,
) -> None:
    corrector, runtime, service, calls, ledger, built, bundle = end_to_end(tmp_path)
    outcome = await asyncio.wait_for(
        corrector.correct(
            handoff(
                ledger=ledger,
                bundle=bundle,
                service_bundle_bytes=built.bundle_bytes,
                reference_blobs=dict(built.blobs),
            )
        ),
        timeout=30,
    )
    assert FailingPlanner.calls == 0 and calls == [] and service.requests == []
    gate = runtime.outcomes[0]
    assert gate.ledger_sha256 == ledger.sha256
    assert gate.auto_references is not None
    assert gate.auto_references.bundle_sha256 == built.bundle.bundle_sha256
    assert gate.auto_references.retrieval_failure is None
    assert not outcome.frozen_reused_under_unproven_negation
    # The same bundle id/digest and ledger digest appear on the correction side.
    assert outcome.bundle_id == bundle.service_bundle_id == built.bundle.bundle_id
    assert outcome.bundle_sha256 == bundle.service_bundle_sha256
    assert outcome.ledger_sha256 == ledger.sha256 and outcome.source_sha256 == SOURCE_SHA


@pytest.mark.asyncio
async def test_exp01_an_expired_bundle_is_text_only_capped_and_not_retrieved(
    tmp_path: Path,
) -> None:
    from datetime import timedelta

    ledger = stated_ledger(generation_ledger())
    built, _ = frozen_service(ledger)
    later = built.bundle.expires_at + timedelta(seconds=1)
    corrector, runtime, service, calls, ledger, built, bundle = end_to_end(
        tmp_path, clock_now=later
    )
    outcome = await asyncio.wait_for(
        corrector.correct(
            handoff(
                ledger=ledger,
                bundle=bundle,
                service_bundle_bytes=built.bundle_bytes,
                reference_blobs=dict(built.blobs),
            )
        ),
        timeout=30,
    )
    gate = runtime.outcomes[0]
    assert FailingPlanner.calls == 0 and calls == [] and service.requests == []
    assert gate.auto_references is not None
    assert gate.auto_references.retrieval_failure == "frozen_bundle_expired"
    assert "bundle_expired" in gate.auto_references.cap_reasons
    assert gate.status is PreEditorStatus.NEEDS_REVIEW and outcome.passed is False
    assert not outcome.frozen_reused_under_unproven_negation


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("proven", "bundle_present", "reason", "label"),
    [
        (False, True, None, True),
        (False, False, "frozen_bundle_absent", False),
        (True, True, None, False),
    ],
)
async def test_frozen_opt_in_label_follows_verified_durable_reuse(
    tmp_path: Path, proven: bool, bundle_present: bool, reason: str | None, label: bool
) -> None:
    corrector, runtime, service, calls, ledger, built, bundle = end_to_end(
        tmp_path, proven=proven, reuse_policy="allow"
    )
    material = (
        {}
        if not bundle_present
        else {
            "bundle": bundle,
            "service_bundle_bytes": built.bundle_bytes,
            "reference_blobs": dict(built.blobs),
        }
    )
    job_handoff = handoff(ledger=ledger, **material)
    outcome = await asyncio.wait_for(corrector.correct(job_handoff), timeout=30)
    evidence = runtime.outcomes[0].auto_references
    assert evidence.retrieval_failure == reason and not calls and not service.requests
    assert evidence.frozen_reused_under_unproven_negation is label
    assert outcome.frozen_reused_under_unproven_negation is label
    if label:
        from image_correction.generation_pipeline import GenerationPipelineService

        assert "auto_reference_negation_scope_unproven" in outcome.cap_reasons
        assert not outcome.passed
        record = GenerationPipelineService._correction_record(job_handoff, outcome)
        assert record["frozen_reused_under_unproven_negation"] is True


# --- entry wiring ----------------------------------------------------------------------------


def entry_context(correction: Any, state: Any) -> Any:
    pipeline = SimpleNamespace(
        correction=correction, store=SimpleNamespace(artifact_root="runs\\gen/./jobs")
    )
    return SimpleNamespace(
        resolved=SimpleNamespace(settings=SimpleNamespace(generation_pipeline=pipeline)),
        app=SimpleNamespace(state=state),
    )


def test_the_entry_builds_no_corrector_while_correction_is_off_or_absent() -> None:
    from image_correction.generation_entry import _corrector

    off = GenerationCorrectionSettings.model_validate(generation_correction_payload())
    assert _corrector(entry_context(off, SimpleNamespace())) is None
    assert _corrector(entry_context(None, SimpleNamespace())) is None


def test_the_entry_builds_the_adapter_over_the_apps_own_dispatcher_and_store() -> None:
    from image_correction.generation_entry import _corrector

    store = FakeStore()
    state = SimpleNamespace(
        correction_dispatcher=FakeDispatcher(store, final=None),
        correction_runtime=SimpleNamespace(store=store),
    )
    built = _corrector(entry_context(settings(), state))
    assert isinstance(built, InProcessGenerationCorrector)
    assert built._output_root == "runs/gen/jobs"
    assert built._store is store  # type: ignore[comparison-overlap]
    assert built._dispatcher is state.correction_dispatcher


def test_the_entry_fails_closed_when_the_correction_service_is_not_mounted() -> None:
    from image_correction.correction_production import CorrectionProductionError
    from image_correction.generation_entry import _corrector

    with pytest.raises(CorrectionProductionError, match="correction_not_wired"):
        _corrector(entry_context(settings(), SimpleNamespace()))


# --- precise causes, unreadable cap records, abandon and drain ---------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("disposition", "cause"),
    [
        (None, "disposition_missing"),
        ({"review_mode": "human"}, "not_an_automatic_pass"),
        # ``result_sha256`` of a ranking record is the final report's digest, not an image.
        ({"delivered": {"candidate_sha256": None}}, "delivered_digest_missing"),
        ({"delivered": {"candidate_sha256": "f" * 64}}, "delivered_digest_not_stored"),
    ],
)
async def test_an_unproven_completion_names_its_cause(
    disposition: dict[str, Any] | None, cause: str
) -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED, disposition=disposition)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.passed is False and outcome.unverified_reason == cause


@pytest.mark.asyncio
async def test_an_unreadable_cap_record_counts_as_capped() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.COMPLETED)
    submit = dispatcher.submit_in_process

    async def with_garbage(
        envelope: Any, source: bytes, actor: str, *, prior: Any, **rest: Any
    ) -> Any:
        result = await submit(envelope, source, actor, prior=prior, **rest)
        store.add(
            envelope.request.request_id, CorrectionArtifactKind.PLANNING_EVIDENCE, b"{not json"
        )
        return result

    dispatcher.submit_in_process = with_garbage  # type: ignore[method-assign]
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.cap_reasons == ("cap_record_unreadable",)
    assert outcome.passed is False and outcome.unverified_reason == "capped"


@pytest.mark.asyncio
async def test_abandon_stops_a_running_child_from_the_actor_in_its_own_row() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    child = correction_job_id(GEN_JOB)
    store.jobs[child] = Job(CorrectionJobState.CANDIDATE_RUNNING, actor_id="actor-from-row")
    corrector = adapter(dispatcher, store)
    await corrector.abandon(GEN_JOB)
    assert dispatcher.cancels == [child] and dispatcher.idle_waits == [child]


@pytest.mark.asyncio
@pytest.mark.parametrize("row", ["missing", "terminal"])
async def test_abandon_leaves_a_missing_or_finished_child_alone(row: str) -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    if row == "terminal":
        store.jobs[correction_job_id(GEN_JOB)] = Job(CorrectionJobState.COMPLETED)
    await adapter(dispatcher, store).abandon(GEN_JOB)
    assert dispatcher.cancels == [] and dispatcher.idle_waits == []


async def started(corrector: InProcessGenerationCorrector, dispatcher: FakeDispatcher) -> Any:
    task = asyncio.ensure_future(corrector.correct(handoff()))
    for _ in range(100):
        if dispatcher.submitted:
            break
        await asyncio.sleep(0.01)
    return task


@pytest.mark.asyncio
async def test_release_waits_until_the_child_is_idle() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    corrector = adapter(dispatcher, store)
    task = await started(corrector, dispatcher)
    await corrector.release(GEN_JOB)
    assert dispatcher.idle_waits == [correction_job_id(GEN_JOB)]
    await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_aclose_cancels_and_drains_every_tracked_child() -> None:
    store = FakeStore()
    dispatcher = FakeDispatcher(store, final=None)
    corrector = adapter(dispatcher, store)
    task = await started(corrector, dispatcher)
    await corrector.aclose()
    assert dispatcher.cancels == [correction_job_id(GEN_JOB)]
    assert dispatcher.idle_waits == [correction_job_id(GEN_JOB)]
    assert corrector._actors == {}
    outcome = await asyncio.wait_for(task, timeout=5)
    assert outcome.state == "cancelled"
    await corrector.aclose()
    assert dispatcher.cancels == [correction_job_id(GEN_JOB)]


def test_the_link_to_the_child_is_the_reserved_id() -> None:
    corrector = adapter(FakeDispatcher(FakeStore(), final=None), FakeStore())
    assert corrector.job_id_for(GEN_JOB) == correction_job_id(GEN_JOB)
    assert IN_PROCESS_JOB_ID.fullmatch(corrector.job_id_for(GEN_JOB))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", [CorrectionArtifactKind.COMPOSITE_CANDIDATE, CorrectionArtifactKind.RAW_CANDIDATE]
)
async def test_result_bytes_serves_the_artifact_the_record_names_by_digest(
    kind: CorrectionArtifactKind,
) -> None:
    store = FakeStore()
    job = correction_job_id(GEN_JOB)
    store.add(job, CorrectionArtifactKind.SOURCE_IMAGE, b"source")
    store.add(job, kind, b"corrected")
    corrector = adapter(FakeDispatcher(store, final=None), store)
    data, media_type = await corrector.result_bytes(job, hashlib.sha256(b"corrected").hexdigest())
    assert (data, media_type) == (b"corrected", "image/png")


@pytest.mark.asyncio
@pytest.mark.parametrize("digest_of", [b"source", b"other"])
async def test_result_bytes_refuses_a_digest_that_is_not_a_result_artifact(
    digest_of: bytes,
) -> None:
    store = FakeStore()
    job = correction_job_id(GEN_JOB)
    store.add(job, CorrectionArtifactKind.SOURCE_IMAGE, b"source")
    store.add(job, CorrectionArtifactKind.RAW_CANDIDATE, b"corrected")
    corrector = adapter(FakeDispatcher(store, final=None), store)
    with pytest.raises(GenerationCorrectionError) as caught:
        await corrector.result_bytes(job, hashlib.sha256(digest_of).hexdigest())
    assert caught.value.code == "correction_result_missing"


@pytest.mark.asyncio
async def test_result_bytes_refuses_another_jobs_artifact() -> None:
    store = FakeStore()
    store.add("gen-other-correction", CorrectionArtifactKind.RAW_CANDIDATE, b"corrected")
    corrector = adapter(FakeDispatcher(store, final=None), store)
    with pytest.raises(GenerationCorrectionError):
        await corrector.result_bytes(
            correction_job_id(GEN_JOB), hashlib.sha256(b"corrected").hexdigest()
        )
