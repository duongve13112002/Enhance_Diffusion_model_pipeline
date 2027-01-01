"""Both correction API paths use real job stores and owned synthetic images."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from generation_leg_rig import JOB, REFERENCES, LegRig, reference_plan
from hypothesis import given, settings
from hypothesis import strategies as st
from path_b_rig import HEIGHT, MASK, SOURCE, WIDTH, Rig
from test_correction_runtime import request
from test_keep_clause_edit import keep, reply, row
from test_planning_dispatch_generation_leg import needs_human

from image_correction import _unplanned_verification as evidence_module
from image_correction._unplanned_verification import (
    UnplannedVerificationError,
    UnplannedVerificationEvidence,
    _planning_outcome,
    build_unplanned_verification_evidence,
)
from image_correction.audit_plan import RequirementKind
from image_correction.audit_service import AuditExecutionError
from image_correction.candidate_coordinator import CandidateExecutionContext
from image_correction.config import GenerationRequestImagesSettings
from image_correction.contracts import CorrectionRequestV06, ImageSize, PromptEvidenceIdentity
from image_correction.correction_gate import _blocked, _with_first_stop
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_jobs_api import (
    CorrectionJobSubmissionEnvelope,
    CorrectionUserMaskPart,
    DurableCorrectionDispatcher,
)
from image_correction.correction_production import _planning_invocation
from image_correction.deliverable_label import REASON_PLANNING_DISPATCH_UNPLANNED_MASK
from image_correction.generation_jobs import (
    GeneratedPicture,
    GenerationJobState,
    GenerationJobStore,
    GenerationStoreLimits,
)
from image_correction.generation_pipeline import RequestImage
from image_correction.generation_planning import planner_evidence
from image_correction.generation_request_images import EditSource, prepare_edit_source
from image_correction.language_fields import attach_language_record
from image_correction.planning_dispatch import STAGE_AUDIT, unplanned_descriptor, unplanned_record
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptDetail,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerDetailItem,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import PlannerServiceDecision, RequirementPlanningResult
from image_correction.user_mask import USER_MASK_ROLE
from tests.config_factories import queue_settings
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.unit.test_generation_correction_adapter import ACTOR, GEN_JOB

PROMPT = "Đặt hai cái đĩa lên góc trống bên trái. Giữ nguyên chiếc thìa. Ánh sáng ấm. No napkin."
MASK_JOB = "planless-verify-mask"
PLANNER_MODEL = "synthetic-edit-planner"
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()


def _attempts(
    ledger: RequirementLedger, *, detail: PlannerAttemptDetail | None = None
) -> RequirementLedger:
    (producer,) = {
        item.source.provider_id for item in ledger.requirements if item.source.provider_id
    }
    indexes = {item.id: index for index, item in enumerate(ledger.requirements)}
    items = tuple(
        PlannerDetailItem(
            index=index,
            segment=0,
            kind=item.kind,
            start=item.source.start,
            end=item.source.end,
            change_kind=item.change_kind,
            requested_edit=item.requested_edit,
            depends_on=tuple(sorted(indexes[value] for value in item.depends_on)),
            negative_target=None
            if item.negative_target is None
            else indexes.get(item.negative_target, item.negative_target),
        )
        for index, item in enumerate(ledger.requirements)
    )
    attempt = PlannerAttemptEvidence(
        provider_id=producer,
        model_id=PLANNER_MODEL,
        runtime_revision="synthetic-revision",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="a" * 64,
        detail=detail
        or PlannerAttemptDetail(
            items=items,
            issues=(),
            uncovered=(),
            item_count=len(items),
            issue_count=0,
            blocking_issue_count=0,
            uncovered_count=0,
        ),
    )
    return ledger.model_copy(update={"planner_attempts": (attempt,)})


def _typed_ledger(
    prompt: str = PROMPT,
    *,
    request_id: str = MASK_JOB,
    provider: ExtractionMethod = ExtractionMethod.LOCAL,
    declared_prompt: PromptEnvelope | None = None,
) -> RequirementLedger:
    target = "hai cái đĩa"
    labels = [
        row("entity", target, change_kind="object_add"),
        row(
            "count",
            target,
            change_kind="count",
            depends_on=[0],
            count_basis="total",
            count_value=2,
            count_unit="single",
            count_quote="hai",
            count_noun_quote="cái đĩa",
        ),
        row("entity", "góc trống bên trái", change_kind="layout"),
        row(
            "relation",
            "lên góc trống bên trái",
            change_kind="object_add",
            depends_on=[0, 2],
            relation_type="on",
            relation_anchor=2,
            relation_anchor_role="free_region",
        ),
        row("entity", "chiếc thìa", 1, change_kind="identity"),
        keep(
            "Giữ nguyên chiếc thìa",
            [4],
            change_kind="object_remove",
            polarity="negative",
            negation_quote="Giữ nguyên",
        ),
        row("global", "Ánh sáng ấm", 2, change_kind="lighting_or_time"),
        row("entity", "napkin", 3),
        row(
            "negative",
            "No napkin",
            3,
            depends_on=[7],
            negative_target=7,
            polarity="negative",
            negation_quote="No",
        ),
    ]
    original = declared_prompt or build_verified_prompt_envelope(
        request_id=request_id, role=PromptRole.ORIGINAL, raw_content=prompt, evidence=None
    )
    payload = decode_planner_reply(reply(labels, prompt.split()[0]), "v15", anchor_roles=True)
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=provider,
        provider_id=provider.value,
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    return _attempts(
        attach_language_record(
            ledger, payload, original, max_quote_characters=256, source_spans=analysis.source_spans
        ),
        detail=analysis.detail,
    )


Builder = Callable[[CandidateExecutionContext], UnplannedVerificationEvidence]


def _capture(
    rig: Rig, builder: Builder
) -> list[UnplannedVerificationEvidence | UnplannedVerificationError]:
    observed: list[UnplannedVerificationEvidence | UnplannedVerificationError] = []

    def execute(context: CandidateExecutionContext):
        before = rig.store.get_job(context.job_id), rig.store.artifacts_for_job(context.job_id)
        try:
            observed.append(builder(context))
        except UnplannedVerificationError as error:
            observed.append(error)
        assert before == (
            rig.store.get_job(context.job_id),
            rig.store.artifacts_for_job(context.job_id),
        )
        return rig.executor.execute(context)

    rig.install((replace(rig.route, execute=execute),))
    return observed


async def _direct_edit(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    ledger: RequirementLedger | None,
    *,
    mask: bytes | None = MASK,
    injected_stop: str | None = None,
    declared_prompt: PromptEnvelope | None = None,
):
    async def stopped(invocation: Any) -> Any:
        # Fault-injection only: persist a contradictory or otherwise malformed planning record.
        assert injected_stop is not None
        return _with_first_stop(
            _blocked(invocation.request.request_id, injected_stop, ledger=ledger), STAGE_AUDIT
        )

    async def planned(_invocation: Any) -> RequirementPlanningResult:
        # Labelled planner-result double. The real gate still validates it before its audit.
        assert ledger is not None
        return RequirementPlanningResult(
            ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
        )

    def audit_failed(_invocation: Any) -> None:
        raise AuditExecutionError("response_validation_failed")

    coordinator = rig.runtime._requirements.coordinator
    if injected_stop is None:
        monkeypatch.setattr(coordinator._planner, "plan", planned)
        monkeypatch.setattr(coordinator._auditor, "audit", audit_failed)
    else:
        monkeypatch.setattr(coordinator, "run", stopped)
    dispatcher = DurableCorrectionDispatcher(
        runtime=rig.runtime,
        planning_factory=lambda submitted, source: _planning_invocation(
            rig.runtime, submitted, source
        ),
        max_concurrent_jobs=1,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    base = request(SOURCE)
    submitted = base.model_copy(
        update={
            "request_id": MASK_JOB,
            "original_prompt": PROMPT,
            "edit_job": "edit-v1",
            "source_size": ImageSize(width=WIDTH, height=HEIGHT),
            "output_dir": f"runs/{MASK_JOB}",
            "policy": base.policy.model_copy(update={"allow_global_edit": mask is None}),
        }
    )
    if declared_prompt is not None:
        identity = PromptEvidenceIdentity(
            prompt_id=declared_prompt.prompt_id,
            role=declared_prompt.role.value,
            sha256=declared_prompt.sha256,
            content_type=declared_prompt.content_type,
            declared_format=declared_prompt.declared_format.value,
            detected_format=declared_prompt.detected_format.value,
            parse_status=declared_prompt.parse_status.value,
            parser_name=declared_prompt.parser_name,
            parser_revision=declared_prompt.parser_revision,
            source_locator_count=len(declared_prompt.source_locators),
            diagnostic_codes=tuple(item.code for item in declared_prompt.diagnostics),
        )
        submitted = CorrectionRequestV06.model_validate(
            {
                **submitted.model_dump(mode="python"),
                "schema_version": "0.6",
                "prompt_evidence": {"original": identity},
            }
        )
    envelope = CorrectionJobSubmissionEnvelope(
        idempotency_key="edit-proof",
        request=submitted,
        source_media_type="image/png",
        source_byte_count=len(SOURCE),
        user_mask=None
        if mask is None
        else CorrectionUserMaskPart(
            role=USER_MASK_ROLE,
            media_type="image/png",
            byte_count=len(mask),
            sha256=hashlib.sha256(mask).hexdigest(),
        ),
    )
    try:
        await dispatcher.submit(envelope, SOURCE, "actor-1", mask, edit_entry=True)
        async with asyncio.timeout(20):
            # A waiting job is idle too, so its start comes first.
            while True:
                row = rig.store.get_job(MASK_JOB)
                if row is not None and row.state not in {
                    CorrectionJobState.SUBMITTED,
                    CorrectionJobState.QUEUED,
                }:
                    break
                await asyncio.sleep(0.01)
        assert await dispatcher.wait_job_idle(MASK_JOB)
        return rig.store.get_job(MASK_JOB)
    finally:
        await dispatcher.close()


def _parent(
    root: Path,
    ledger: RequirementLedger,
    *,
    explicit: bool,
    fault: str = "",
    fitted: EditSource | None = None,
    allow_cloud: bool = False,
    keep_unchanged: bool | None = None,
) -> GenerationJobStore:
    parent_store = GenerationJobStore(
        root,
        root / "parent.sqlite3",
        root / "parent-artifacts",
        GenerationStoreLimits(5_000, 60, 60, 10, "fail", 2, max_resumes_bound=10),
        TEST_SQLITE_POLICY,
    )
    now = datetime.now(UTC)
    request_sha = "b" * 64
    parent, created = parent_store.create_job(
        actor_id="other-actor" if fault == "actor" else ACTOR,
        idempotency_key="linked-proof",
        request_sha256=request_sha,
        config_sha256="c" * 64,
        deadline_at=now + timedelta(minutes=2),
        now=now,
        job_id=GEN_JOB,
    )
    assert created
    parent = parent_store.transition(
        GEN_JOB,
        expected_version=parent.version,
        to_state=GenerationJobState.VERIFYING,
    )
    order = REFERENCES[::-1] if fault == "order" else REFERENCES
    use_scope = not explicit if fault == "scope" else explicit
    source = SOURCE if fitted is None else fitted.data
    source_sha = SOURCE_SHA if fitted is None else fitted.sha256
    parent_store.add_artifact(
        GEN_JOB,
        "candidate",
        1,
        MASK if fault == "source" else source,
        media_type="image/png",
    )
    ledger_sha = "d" * 64 if fault == "ledger" else ledger.sha256
    parent_evidence = planner_evidence(ledger)
    if fault == "response":
        parent_evidence["attempts"][0]["response_sha256"] = "d" * 64
    if fault == "attempt_type":
        parent_evidence["attempts"][0]["index"] = False
    if fault == "trust":
        parent_evidence["trusted"] = False
    if fault == "inventory":
        parent_evidence["requirement_count"] = 0
    if fault == "missing_projection_key":
        del parent_evidence["requirement_provider_ids"]
    parent_evidence["source_image_shown"] = False
    fit_record = {} if fitted is None else {"edit_source": dict(fitted.document)}
    if fault == "fit_size":
        fit_record["edit_source"]["sent_byte_count"] += 1
    elif fault == "fit_type":
        fit_record["edit_source"]["sent_byte_count"] = float(fitted.document["sent_byte_count"])
    parent_store.transition(
        GEN_JOB,
        expected_version=parent.version,
        to_state=GenerationJobState.CORRECTING,
        record_update={
            **fit_record,
            "request": {
                "request_sha256": request_sha,
                "prompt_sha256": ledger.original_prompt_sha256,
                "allow_cloud": allow_cloud,
                "input_image_sha256": SOURCE_SHA,
                "user_reference_count": 2,
                **({"edit_scope": {"kind": "whole_image"}} if use_scope else {}),
                **({} if keep_unchanged is None else {"keep_unchanged": keep_unchanged}),
            },
            "generation": {"source": "input_image"},
            "correction": {
                "status": "running",
                "correction_job_id": JOB,
                "candidate_index": 1,
                "source_sha256": source_sha,
                "ledger_sha256": ledger_sha,
            },
            "original_prompt_sha256": ledger.original_prompt_sha256,
            "ledger_sha256": ledger_sha,
            "planner": {
                "provider_id": "local",
                "model_id": "other-model" if fault == "planner" else PLANNER_MODEL,
            },
            "planner_evidence": parent_evidence,
            "user_references": [
                {"sha256": item.sha256, "media_type": item.media_type} for item in order
            ],
        },
    )
    return parent_store


@pytest.mark.asyncio
async def test_direct_edit_returns_exact_mask_scope_and_typed_obligations(project_tmp, monkeypatch):
    rig = Rig(project_tmp, monkeypatch)
    observed = _capture(
        rig, lambda context: build_unplanned_verification_evidence(rig.runtime, context)
    )
    ledger = _typed_ledger()
    final = await _direct_edit(rig, monkeypatch, ledger)
    assert final is not None and final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    (evidence,) = observed
    assert isinstance(evidence, UnplannedVerificationEvidence), observed
    assert evidence.ledger.sha256 == ledger.sha256 and evidence.descriptor.instruction == PROMPT
    assert evidence.descriptor.scope == "user_mask" and evidence.actor_id == "actor-1"
    assert evidence.descriptor.user_mask_sha256 == hashlib.sha256(MASK).hexdigest()
    assert evidence.user_mask == MASK
    assert evidence.source.data == SOURCE and evidence.references == ()
    by_kind = {item.requirement.kind: item for item in evidence.rows}
    assert by_kind[RequirementKind.COUNT].count.value == 2
    assert by_kind[RequirementKind.RELATION].relation.anchor_role == "free_region"
    assert by_kind[RequirementKind.GLOBAL].requirement.text == "Ánh sáng ấm"
    (protected,) = [item for item in evidence.rows if item.predicate_participants]
    assert "Bound constraint" in protected.text and "chiếc thìa" in protected.text
    assert protected.predicate_participants == protected.requirement.depends_on
    forbidden = by_kind[RequirementKind.NEGATIVE]
    assert "Excluded entity" in forbidden.text and "napkin" in forbidden.text
    assert all(item.requirement.text != "napkin" for item in evidence.rows)
    assert len(rig.editor.calls) == 1
    assert rig.editor.calls[0][0].edits[0].change_instruction == PROMPT


@pytest.mark.asyncio
async def test_direct_edit_retains_an_explicit_whole_image_grant(project_tmp, monkeypatch):
    rig = Rig(project_tmp, monkeypatch, global_edit=True)
    observed = _capture(
        rig, lambda context: build_unplanned_verification_evidence(rig.runtime, context)
    )
    final = await _direct_edit(rig, monkeypatch, _typed_ledger(), mask=None)
    assert final is not None and final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    (evidence,) = observed
    assert isinstance(evidence, UnplannedVerificationEvidence), observed
    assert evidence.descriptor.scope == "global_edit" and evidence.policy.allow_global_edit
    assert evidence.user_mask is None and evidence.parent_job_id is None
    assert len(rig.editor.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("matches", [True, False])
async def test_direct_v06_binds_the_declared_original_prompt_id(project_tmp, monkeypatch, matches):
    rig = Rig(project_tmp, monkeypatch)
    declared = build_prompt_envelope(
        prompt_id="original-submitted-by-user",
        role=PromptRole.ORIGINAL,
        raw_content=PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = _typed_ledger(declared_prompt=declared) if matches else _typed_ledger()
    observed = _capture(
        rig, lambda context: build_unplanned_verification_evidence(rig.runtime, context)
    )
    final = await _direct_edit(
        rig,
        monkeypatch,
        ledger,
        declared_prompt=declared,
        injected_stop=None if matches else "audit_execution_invalid",
    )
    assert final is not None and final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    (evidence,) = observed
    if matches:
        assert isinstance(evidence, UnplannedVerificationEvidence), observed
        assert evidence.ledger.original_prompt_id == declared.prompt_id
    else:
        assert isinstance(evidence, UnplannedVerificationError)
        assert str(evidence) == "unplanned_verification_ledger_unbound"


def test_detail_bindings_keep_a_native_fold_and_deduplicate_matching_rows():
    prompt = "Remove the lantern from the table."
    original = build_verified_prompt_envelope(
        request_id=MASK_JOB, role=PromptRole.ORIGINAL, raw_content=prompt, evidence=None
    )
    lantern = row("entity", "the lantern", change_kind="object_remove")
    labels = [
        lantern,
        row("entity", "the table", change_kind="layout"),
        row(
            "event",
            "Remove",
            change_kind="object_remove",
            requested_edit=True,
            depends_on=[0, 1],
            covered_by=[0, 1, 3],
        ),
        row(
            "negative",
            "the lantern",
            change_kind="object_remove",
            requested_edit=True,
            depends_on=[0],
            negative_target=0,
        ),
        dict(lantern),
    ]
    payload = decode_planner_reply(reply(labels, "from"), "v15", anchor_roles=True)
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert [item.reason for item in ledger.folded_fragments] == ["edit_verb_event"]
    assert analysis.detail.items[4].duplicate_of == 0
    (attempt,) = _attempts(ledger, detail=analysis.detail).planner_attempts
    assert evidence_module._detail_agrees(ledger, attempt, prompt)
    altered_items = list(analysis.detail.items)
    altered_items[2] = altered_items[2].model_copy(update={"covered_by": (0,)})
    altered_detail = analysis.detail.model_copy(update={"items": tuple(altered_items)})
    altered_attempt = attempt.model_copy(update={"detail": altered_detail})
    assert not evidence_module._detail_agrees(ledger, altered_attempt, prompt)


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_linked_edit_requires_a_real_parent_and_keeps_ordered_originals(
    project_tmp, monkeypatch, explicit
):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.ledger = _attempts(rig.ledger)
    parent = _parent(project_tmp, rig.ledger, explicit=explicit)
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime,
            context,
            generation_store=parent,
        ),
    )
    try:
        result = await rig.correct(edit_scope="whole_image" if explicit else None)
        assert result.state == CorrectionJobState.COMPLETED_UNVERIFIED and not result.passed
        (evidence,) = observed
        assert isinstance(evidence, UnplannedVerificationEvidence), observed
        assert evidence.parent_job_id == GEN_JOB and evidence.parent_request_sha256 == "b" * 64
        assert evidence.descriptor.scope == ("global_edit" if explicit else "implied")
        assert evidence.user_mask is None
        assert evidence.references == REFERENCES and not evidence.references_cloud_consented
        assert evidence.planner_attempt.model_id == PLANNER_MODEL
        assert evidence.planner_attempt.runtime_revision == "synthetic-revision"
        parent_job = parent.get_job(GEN_JOB)
        assert parent_job is not None
        assert "runtime_revision" not in parent_job.record["planner_evidence"]["attempts"][0]
        assert len(rig.editor.calls) == 1
    finally:
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("recorded", "sent", "bound"),
    [(True, True, True), (False, False, True), (None, True, False), (True, False, False)],
)
async def test_linked_edit_binds_the_restore_choice_of_its_parent(
    project_tmp, monkeypatch, recorded, sent, bound
):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.ledger = _attempts(rig.ledger)
    parent = _parent(project_tmp, rig.ledger, explicit=True, keep_unchanged=recorded)
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime,
            context,
            generation_store=parent,
        ),
    )
    try:
        await rig.correct(edit_scope="whole_image", keep_unchanged=sent)
        (evidence,) = observed
        if bound:
            assert isinstance(evidence, UnplannedVerificationEvidence), observed
        else:
            assert str(evidence) == "unplanned_verification_parent_unbound"
    finally:
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "actor",
        "missing",
        "ledger",
        "source",
        "order",
        "scope",
        "planner",
        "response",
        "attempt_type",
        "trust",
        "inventory",
        "missing_projection_key",
    ],
)
async def test_linked_edit_refuses_unowned_or_incoherent_parent(project_tmp, monkeypatch, fault):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.ledger = _attempts(rig.ledger)
    parent = (
        None if fault == "missing" else _parent(project_tmp, rig.ledger, explicit=True, fault=fault)
    )
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime,
            context,
            generation_store=parent,
        ),
    )
    try:
        result = await rig.correct(edit_scope="whole_image")
        assert result.state == CorrectionJobState.COMPLETED_UNVERIFIED and not result.passed
        (error,) = observed
        assert isinstance(error, UnplannedVerificationError)
        suffix = "unowned" if fault in {"actor", "missing"} else "unbound"
        assert str(error) == f"unplanned_verification_parent_{suffix}"
        assert len(rig.editor.calls) == 1
    finally:
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["deadline", "no_deadline", "sqlite_first", "sqlite_late"])
async def test_linked_edit_refuses_parent_deadline_and_driver_failures(
    project_tmp, monkeypatch, fault
):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.ledger = _attempts(rig.ledger)
    parent = _parent(project_tmp, rig.ledger, explicit=True)
    original = parent.get_job(GEN_JOB)
    assert original is not None
    now = datetime.now(UTC)
    read = parent.get_job
    calls = 0

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is UTC
            return now

    def read_parent(job_id):
        nonlocal calls, now
        calls += 1
        if (fault == "sqlite_first" and calls == 1) or (fault == "sqlite_late" and calls == 2):
            raise parent._sqlite.OperationalError("synthetic database is locked")
        snapshot = read(job_id)
        if fault == "deadline" and calls == 2:
            now = original.stored_deadline + timedelta(microseconds=1)
        if fault == "no_deadline" and calls == 2:
            assert snapshot is not None
            return replace(snapshot, deadline_at=None)
        return snapshot

    monkeypatch.setattr(evidence_module, "datetime", Clock)
    monkeypatch.setattr(parent, "get_job", read_parent)
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime, context, generation_store=parent
        ),
    )
    try:
        result = await rig.correct(edit_scope="whole_image")
        assert result.state == CorrectionJobState.COMPLETED_UNVERIFIED
        (error,) = observed
        assert isinstance(error, UnplannedVerificationError)
        expected = (
            "parent_unowned" if fault in {"deadline", "no_deadline"} else "evidence_unavailable"
        )
        assert str(error) == f"unplanned_verification_{expected}"
        assert calls == (1 if fault == "sqlite_first" else 2)
        assert read(GEN_JOB) == original and len(rig.editor.calls) == 1
    finally:
        await rig.close()


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (sqlite3.OperationalError, UnplannedVerificationError),
        (sqlite3.IntegrityError, sqlite3.IntegrityError),
    ],
)
def test_only_an_operational_driver_failure_of_the_correction_store_is_unavailable(
    raised, expected
):
    def get_job(_job_id):
        raise raised("synthetic driver failure")

    # Labelled doubles: only the store read is reached.
    runtime = SimpleNamespace(store=SimpleNamespace(get_job=get_job))
    with pytest.raises(expected) as failure:
        build_unplanned_verification_evidence(runtime, SimpleNamespace(job_id=JOB))
    if expected is UnplannedVerificationError:
        assert str(failure.value) == "unplanned_verification_evidence_unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("foreign", [False, True])
async def test_linked_adopted_source_rechecks_exact_generated_proof_for_the_parent(
    project_tmp, monkeypatch, foreign
):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.ledger = _attempts(rig.ledger)
    parent = _parent(project_tmp, rig.ledger, explicit=True)
    now = datetime.now(UTC)
    original_prompt_sha = "f" * 64
    producer, created = parent.create_job(
        actor_id="other-actor" if foreign else ACTOR,
        idempotency_key="producer-proof",
        request_sha256="3" * 64,
        config_sha256="c" * 64,
        deadline_at=now + timedelta(minutes=2),
        now=now,
    )
    assert created
    parent.add_artifact(producer.job_id, "candidate", 0, SOURCE, media_type="image/png")
    parent.transition(
        producer.job_id,
        expected_version=producer.version,
        to_state=GenerationJobState.VERIFYING,
        record_update={
            "request": {"prompt_sha256": original_prompt_sha},
            "generation": {"seed_kind": "seed", "candidates": [{"index": 0, "sha256": SOURCE_SHA}]},
        },
    )
    original = GeneratedPicture(producer.job_id, original_prompt_sha, SOURCE_SHA)
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime,
            context,
            generation_store=parent,
        ),
    )
    try:
        result = await rig.correct(edit_scope="whole_image", generated_source=original)
        assert result.state == CorrectionJobState.COMPLETED_UNVERIFIED
        (evidence,) = observed
        if foreign:
            assert isinstance(evidence, UnplannedVerificationError)
            assert str(evidence) == "unplanned_verification_source_unbound"
        else:
            assert isinstance(evidence, UnplannedVerificationEvidence)
            proof = evidence.generated_source
            assert proof is not None and proof.binds(job_id=JOB, source_sha256=SOURCE_SHA)
            assert proof.generation_job_id == producer.job_id
            assert proof.generation_prompt_sha256 == original_prompt_sha
    finally:
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "opt_in"), [("", False), ("", True), ("fit_size", True), ("fit_type", True)]
)
async def test_linked_edit_uses_the_exact_fitted_source_and_bounds_reference_consent(
    project_tmp,
    monkeypatch,
    fault,
    opt_in,
):
    rig = LegRig(project_tmp, monkeypatch, replies=needs_human)
    rig.runtime._settings = replace(
        rig.runtime._settings, allow_cloud=True, max_source_image_pixels=128 * 128
    )
    rig.ledger = _attempts(rig.ledger)
    fitted = prepare_edit_source(
        SOURCE,
        RequestImage(SOURCE_SHA, "image/png"),
        GenerationRequestImagesSettings(
            edit_source_long_side=128,
            reference_as_canvas="off",
            canvas_roles=(),
            outside_user_mask_change="deliver_unverified",
        ),
        max_decode_pixels=128 * 128,
        max_pixels=128 * 128,
    )
    parent = _parent(
        project_tmp,
        rig.ledger,
        explicit=True,
        fault=fault,
        fitted=fitted,
        allow_cloud=True,
    )
    observed = _capture(
        rig,
        lambda context: build_unplanned_verification_evidence(
            rig.runtime,
            context,
            generation_store=parent,
        ),
    )
    roster = tuple(item.sha256 for item in REFERENCES) if opt_in else ()
    fitted_plan = reference_plan(rig.ledger, REFERENCES).model_copy(
        update={"source_sha256": fitted.sha256}
    )
    try:
        result = await rig.correct(
            edit_scope="whole_image",
            candidate_bytes=fitted.data,
            candidate_sha256=fitted.sha256,
            width=fitted.document["sent_width"],
            height=fitted.document["sent_height"],
            edit_reference_plan=fitted_plan,
            allow_cloud=True,
            user_reference_cloud_sha256s=roster,
        )
        assert result.state == CorrectionJobState.COMPLETED_UNVERIFIED
        (evidence,) = observed
        if fault:
            assert isinstance(evidence, UnplannedVerificationError)
            assert str(evidence) == "unplanned_verification_parent_unbound"
        else:
            assert isinstance(evidence, UnplannedVerificationEvidence), observed
            assert evidence.source.data == fitted.data and fitted.data != SOURCE
            assert evidence.descriptor.source_sha256 == fitted.sha256
            assert evidence.references_cloud_consented is opt_in
    finally:
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("absent", "ledger_unbound"),
        ("coverage", "ledger_untrusted"),
        ("prompt", "ledger_untrusted"),
        ("prompt_owner", "ledger_unbound"),
        ("cloud_producer", "planner_unbound"),
        ("contradictory_stop", "planning_unbound"),
        ("span", "ledger_unbound"),
        ("unrelated_detail", "planner_unbound"),
        ("wrong_detail_edge", "planner_unbound"),
        ("attempt", "planner_unbound"),
        ("no_plan", "planner_unbound"),
        ("two_successes", "planner_unbound"),
        ("route", "dispatch_unbound"),
        ("capability", "dispatch_unbound"),
        ("route_record", "dispatch_unbound"),
        ("cancelled", "attempt_unowned"),
        ("cancelled_during_read", "attempt_unowned"),
        ("ambiguous", "planning_unbound"),
        ("corrupt", "evidence_unavailable"),
    ],
)
async def test_direct_edit_refuses_incomplete_or_stale_proof(project_tmp, monkeypatch, fault, code):
    rig = Rig(project_tmp, monkeypatch)
    ledger = _typed_ledger()
    if fault == "absent":
        ledger = None
    elif fault == "coverage":
        ledger = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    elif fault == "prompt":
        ledger = _typed_ledger(PROMPT.replace("Đặt", "Thêm", 1))
    elif fault == "prompt_owner":
        ledger = _typed_ledger(request_id="another-edit")
    elif fault == "cloud_producer":
        ledger = _typed_ledger(provider=ExtractionMethod.CLAUDE)
    elif fault == "span":
        first, *others = ledger.requirements
        shifted = first.source.model_copy(update={"end": first.source.end + 1})
        ledger = ledger.model_copy(
            update={"requirements": (first.model_copy(update={"source": shifted}), *others)}
        )
    elif fault == "attempt":
        ledger = ledger.model_copy(update={"planner_attempts": ()})
    elif fault == "unrelated_detail":
        (attempt,) = ledger.planner_attempts
        unrelated = PlannerAttemptDetail(
            items=(
                PlannerDetailItem(index=0, segment=0, kind=RequirementKind.ENTITY, start=0, end=1),
            ),
            issues=(),
            uncovered=(),
            item_count=1,
            issue_count=0,
            blocking_issue_count=0,
            uncovered_count=0,
        )
        ledger = ledger.model_copy(
            update={"planner_attempts": (attempt.model_copy(update={"detail": unrelated}),)}
        )
    elif fault == "wrong_detail_edge":
        (attempt,) = ledger.planner_attempts
        assert attempt.detail is not None
        items = list(attempt.detail.items)
        count = next(item for item in items if item.kind is RequirementKind.COUNT)
        items[count.index] = count.model_copy(update={"depends_on": ()})
        modified = attempt.detail.model_copy(update={"items": tuple(items)})
        ledger = ledger.model_copy(
            update={"planner_attempts": (attempt.model_copy(update={"detail": modified}),)}
        )
    elif fault == "no_plan":
        (attempt,) = ledger.planner_attempts
        no_plan = attempt.model_copy(
            update={"detail": None, "no_detail_reason": "no_plan_requested"}
        )
        ledger = ledger.model_copy(update={"planner_attempts": (no_plan,)})
    elif fault == "two_successes":
        (attempt,) = ledger.planner_attempts
        second = attempt.model_copy(
            update={"attempt": PlannerAttemptKind.REPAIR, "response_sha256": "d" * 64}
        )
        ledger = ledger.model_copy(update={"planner_attempts": (attempt, second)})

    def build(context: CandidateExecutionContext) -> UnplannedVerificationEvidence:
        if fault == "route":
            context = replace(context, service_id="another-route")
        elif fault == "capability":
            context = replace(context, capability_id="another-capability")
        elif fault == "route_record":
            context = replace(context, authorization_id="another-record")
        elif fault == "cancelled":
            context = replace(context, cancel_requested=lambda: True)
        elif fault == "cancelled_during_read":
            state = iter((False, True))
            context = replace(context, cancel_requested=lambda: next(state))
        return build_unplanned_verification_evidence(rig.runtime, context)

    if fault in {"ambiguous", "corrupt"}:
        add = rig.store.add_artifact

        def altered(job_id, kind, media_type, data):
            artifact, inserted = add(job_id, kind, media_type, data)
            if kind is CorrectionArtifactKind.PLANNING_EVIDENCE:
                if fault == "ambiguous":
                    add(job_id, kind, media_type, data + b"\n")
                else:
                    path = (rig.store._artifact_root / artifact.relative_path).resolve(strict=True)
                    assert path.is_relative_to(project_tmp)
                    path.write_bytes(data[:-1] + b" ")
            return artifact, inserted

        monkeypatch.setattr(rig.store, "add_artifact", altered)
    observed = _capture(rig, build)
    final = await _direct_edit(
        rig,
        monkeypatch,
        ledger,
        injected_stop="planner_execution_failed"
        if fault == "contradictory_stop"
        else "audit_execution_invalid",
    )
    assert final is not None and final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    (error,) = observed
    assert (
        isinstance(error, UnplannedVerificationError)
        and str(error) == f"unplanned_verification_{code}"
    )
    assert len(rig.editor.calls) == 1


@settings(max_examples=12, database=None)
@given(key=st.sampled_from(("request_id", "status", "ledger")), escaped=st.booleans())
def test_duplicate_first_stop_keys_refuse_even_when_both_values_are_identical(key, escaped):
    descriptor = unplanned_descriptor(
        trigger="audit_execution_invalid",
        request_sha256="a" * 64,
        source=SOURCE,
        instruction=PROMPT,
        user_mask=MASK,
        global_grant=False,
        policy_sha256="b" * 64,
        route_id="route-1",
        capability_id="capability-1",
        unsent_inputs=(),
    )
    record = unplanned_record(
        descriptor,
        first_stop_reasons=("audit_execution_invalid",),
        reason=REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    )
    outcome = _with_first_stop(
        _blocked(MASK_JOB, "audit_execution_invalid", ledger=_typed_ledger()), STAGE_AUDIT
    )
    payload = outcome.model_dump_json()
    assert _planning_outcome(payload.encode(), record, MASK_JOB).ledger == outcome.ledger
    literal = f'"\\u{ord(key[0]):04x}{key[1:]}"' if escaped else json.dumps(key)
    duplicate = literal + ":" + json.dumps(json.loads(payload)[key]) + ","
    with pytest.raises(UnplannedVerificationError, match="unplanned_verification_ledger_unbound"):
        _planning_outcome(("{" + duplicate + payload[1:]).encode(), record, MASK_JOB)
