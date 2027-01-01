"""R3-A3 planning-time stage and gate integration (D13, D17; ATK-FAIL-01/02, ATK-CON-01).

The stage runs the real keyword extraction, the real knowledge client over an
``httpx.MockTransport`` labelled service double, the real audit runner with a scripted
judge double, and the real decision table. The gate tests drive the real
``RequirementAuditCoordinator`` with the existing scripted planner and auditor doubles.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementStatus,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_stage import AutoReferenceStage, AutoReferenceStageResult
from image_correction.config import CorrectionReferenceSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_gate import (
    CorrectionReviewBundle,
    GatedReviewedCorrectionComposer,
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
    _validate_auto_reference_binding,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import (
    RequirementLedger,
)
from image_correction.requirement_planner import (
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.generation_polarity import required_planner, stated_ledger
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
from tests.unit.auto_reference_doubles import NOW, Ref, ScriptedJudge, build_bundle, png
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_client import _settings as knowledge_settings
from tests.unit.test_correction_gate import (
    RecordingComposer,
    ScriptedAuditor,
    _coordinator,
    _gate_invocation,
    _reviewed_request,
)
from tests.unit.test_missing_object_placement import LIMITS, SAT, approved, verdicts
from tests.unit.test_reviewed_ledger_simulation import _settings as planner_settings


def _stage_bundle(*args: Any, **kwargs: Any) -> Any:
    """``build_bundle`` for a stage whose reference settings state k = 2 (decision 740)."""

    return build_bundle(*args, request_k=2, **kwargs)


# The correction path earns authority only from a checked planner item (decisions 576, 589), so
# the fixtures use a ``required`` profile that lists the double's identity and a stated ledger.
PLANNER = required_planner(planner_settings())
SOURCE_PNG = png(5, 8, 8)


def _references(**updates: Any) -> CorrectionReferenceSettings:
    values: dict[str, Any] = {
        "mode": "auto",
        "trigger": "on_vlm_mismatch",
        "total_reference_limit": 2,
        "per_keyword_max_references": 2,
        "max_keywords": 8,
        "max_audit_reference_images": 2,
        "max_identity_reference_images": 2,
        "judge_provider_id": "local",
        "judge_max_calls_per_job": None,
        "negation_judgement": {"mode": "ledger", "timeout_seconds": None},
        "frozen_reuse_unproven_negation": "refuse",
        "catalogue": None,
        "synthesize_mismatch_edits": False,
        "mismatch_edit_operation": "replace",
        "synthesize_absent_add": False,
        "retention_sweep_interval_seconds": 1.0,
        "expiry_safety_margin_seconds": 1.0,
        "use_lease_ttl_seconds": 300.0,
        "multipass": {
            "enabled": False,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 60.0,
        },
        "knowledge": knowledge_settings().model_dump(mode="python"),
    }
    values.update(updates)
    return CorrectionReferenceSettings.model_validate(values)


def _request(**updates: Any) -> CorrectionRequest:
    values: dict[str, Any] = {
        "request_id": "auto-job",
        "original_prompt": "entity:hat, entity:cat",
        "enhanced_prompt": None,
        "source_image_id": "source-1",
        "source_sha256": hashlib.sha256(SOURCE_PNG).hexdigest(),
        "source_size": ImageSize(width=8, height=8),
        "user_selections": {},
        "explicit_reference_ids": (),
        "policy": CorrectionPolicy(max_extra_vlm_calls=1),
        "provider_profile_id": "test-profile",
        "output_dir": "runs/auto-job",
        "upstream_metadata": {"fixture": "auto-stage"},
    }
    values.update(updates)
    return CorrectionRequest(**values)


def _served_ledger(original, enhanced=None):
    """A complete model reply from explicit fixture annotations and a named producer."""
    ledger = annotated_model_ledger(original, enhanced)
    ledger = ledger.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(
                    update={"source": item.source.model_copy(update={"provider_id": "local"})}
                )
                for item in ledger.requirements
            )
        }
    )
    return stated_ledger(ledger)


def _ledger(
    text: str = "entity:hat, entity:cat", *, stated: bool = True
) -> tuple[Any, RequirementLedger]:
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    return original, _served_ledger(original) if stated else annotated_model_ledger(original)


def _source(root: Path, *, under_runs: bool = True) -> LocalImageAttachment:
    folder = root / "runs" / "auto-job" if under_runs else root / "elsewhere"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "source.png"
    path.write_bytes(SOURCE_PNG)
    return LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id="source-1",
            sha256=hashlib.sha256(SOURCE_PNG).hexdigest(),
            width=8,
            height=8,
        ),
        path,
    )


class Harness:
    """The stage with a knowledge-service double built for one ledger."""

    def __init__(
        self,
        root: Path,
        ledger: RequirementLedger,
        *,
        settings: CorrectionReferenceSettings | None = None,
        judge: ScriptedJudge | None = None,
        job_id: str = "auto-job",
        factory_error: bool = False,
    ) -> None:
        hat, cat = (item.id for item in ledger.requirements[:2])
        self.hat, self.cat = hat, cat
        self.ledger = ledger
        self.built = _stage_bundle(
            [
                (hat, "hat", [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)]),
                (cat, "cat", [Ref("cat-1", raw=0.2)]),
            ],
            job_id=job_id,
            ledger_sha256=ledger.sha256,
        )
        self.service = Service(self.built)
        self.judge = judge or ScriptedJudge(default="mismatch")
        self.factory_calls = 0

        def factory():  # type: ignore[no-untyped-def]
            self.factory_calls += 1
            if factory_error:
                raise FileNotFoundError("test-owned missing key")
            return knowledge_client(self.service)

        self.stage = AutoReferenceStage(
            settings=settings or _references(),
            planner_settings=PLANNER,
            client_factory=factory,
            judge=self.judge,
            project_root=root,
            max_source_bytes=1_000_000,
            clock=lambda: NOW,
            model_text_reader=clear_reader(),
        )

    def plan(self, operation: EditOperationKind = EditOperationKind.ATTRIBUTE) -> AuditPlan:
        payload = assemble_audit_plan(
            ledger=self.ledger,
            verdicts=(
                ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Seen."),
                ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Seen."),
            ),
            proposals={
                0: EditProposal(
                    "existing_object",
                    "hat",
                    operation,
                    "Correct the hat.",
                    selection=RegionSelection.ONE,
                )
            },
        )
        payload["edits"][0]["id"] = "edit-hat"
        prompt = ", ".join(item.source.excerpt for item in self.ledger.requirements)
        return AuditPlan.validate_payload(payload, context=_context(prompt))


def _context(prompt: str | None = None) -> AuditPlanValidationContext:
    request = _request()
    return AuditPlanValidationContext(
        original_prompt=prompt or request.original_prompt,
        policy=request.policy,
    )


def _run(
    harness: Harness,
    ledger: RequirementLedger,
    original: Any,
    source: LocalImageAttachment,
    **kwargs: Any,
) -> AutoReferenceStageResult:
    values: dict[str, Any] = {
        "request": _request(),
        "original": original,
        "source": source,
        "explicit_references": False,
        "ledger": ledger,
        "plan": harness.plan(),
        "context": _context(),
        "model_writer": FIXTURE_WRITER,
    }
    values.update(kwargs)
    with reading_job(values["request"].original_prompt):
        return harness.stage.run(**values)


def test_mismatch_trigger_audits_matched_keywords_and_records_the_bundle(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    result = _run(harness, ledger, original, _source(tmp_path))
    evidence = result.evidence
    assert [item.detail for item in evidence.keywords] == [None, None]
    assert [(item.keyword_id, item.query, item.resolution) for item in evidence.keywords] == [
        ("K1", "hat", "matched"),
        ("K2", "cat", "no_match_above_threshold"),
    ]
    assert [
        (item.audit_verdict, item.decision, item.decision_reason, item.edit_ids)
        for item in evidence.keywords
    ] == [
        ("mismatch", "reference_edit", "covered_edit", ("edit-hat",)),
        ("not_audited", "no_reference", "no_match_above_threshold", ()),
    ]
    assert evidence.bundle_sha256 == harness.built.bundle.bundle_sha256
    assert evidence.ledger_sha256 == ledger.sha256 and evidence.cap_reasons == ()
    assert evidence.audit_calls == 1 and len(evidence.audit_response_sha256s) == 1
    # Every candidate reference of the matched keyword is audited before allocation.
    call = harness.judge.calls[0]
    assert [image.label for image in call["images"]] == [
        "SOURCE",
        "REFERENCE K1",
        "REFERENCE K1_reference_2",
    ]
    assert call["images"][0].data == SOURCE_PNG
    assert call["owner_run_id"] == "auto-job.auto-reference-audit"
    assert result.bundle_bytes == harness.service.bundle_bytes
    media_types = {blob_id: media for blob_id, (media, _) in result.blobs.items()}
    assert media_types == dict.fromkeys(harness.built.blobs, "image/png")
    assert all(log.get("closed") for log in harness.service.streams)
    body = json.loads(harness.service.requests[0].content)
    assert [item["query"] for item in body["keywords"]] == ["hat", "cat"]
    # These ENTITY-only fixtures state no ATTRIBUTE facets.
    assert all(item["facets"] == [] for item in body["keywords"])


def test_always_trigger_audits_reference_consistency_for_a_covered_keyword(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger, settings=_references(trigger="always"))
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    assert evidence.keywords[0].decision == "reference_edit"
    assert evidence.keywords[0].audit_verdict == "mismatch"
    assert evidence.keywords[0].reference_consistency == "consistent"
    assert len(harness.judge.calls) == evidence.audit_calls == 1


def test_explicit_references_keep_their_path_d17(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    evidence = _run(harness, ledger, original, _source(tmp_path), explicit_references=True).evidence
    assert evidence.retrieval_failure == "explicit_references_present"
    assert evidence.keywords == () and evidence.cap_reasons == ()
    assert harness.factory_calls == 0 and harness.service.requests == []


def test_unproven_negation_scope_retrieves_nothing(tmp_path: Path) -> None:
    # A caller-typed ledger carries no checked planner item, so no text earns authority.
    original, ledger = _ledger("entity:hat, entity:lacking cat", stated=False)
    harness = Harness(tmp_path, ledger)
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    # Every keyword is excluded one by one (no whole-prompt cue scan any more): the job is capped
    # and no client is built, so nothing is retrieved.
    assert evidence.retrieval_failure == "negation_scope_unproven"
    assert evidence.cap_reasons == ("auto_reference_negation_scope_unproven",)
    assert harness.factory_calls == 0


@pytest.mark.parametrize(
    ("setup", "failure"),
    [
        ("factory_error", "client_setup_failed"),
        ("expired", "bundle_expired"),
        # A retried 503 keeps the service's own body code (decision 738), not the status shape.
        ("unavailable", "unavailable"),
    ],
)
def test_retrieval_failure_is_text_only_and_capped_fail_01(
    tmp_path: Path, setup: str, failure: str
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger, factory_error=setup == "factory_error")
    if setup == "expired":
        harness.service.override = lambda _request: httpx.Response(
            410, json={"error": {"code": "bundle_expired", "message": "x"}}
        )
    elif setup == "unavailable":
        harness.service.override = lambda _request: httpx.Response(
            503, json={"error": {"code": "unavailable", "message": "x"}}
        )
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    assert evidence.retrieval_failure == failure
    assert evidence.bundle_sha256 is None
    assert {(item.resolution, item.decision) for item in evidence.keywords} == {
        ("retrieval_unavailable", "text_only")
    }
    assert evidence.cap_reasons == ("auto_reference_retrieval_unavailable",)
    assert harness.judge.calls == []


def test_a_size_refusal_records_its_numbers_in_the_correction_evidence(tmp_path: Path) -> None:
    """Decision 740: the correction record keeps the two integers, not only the code."""

    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    body = {
        "error": {
            "code": "bundle_exceeds_client_bound",
            "message": "x",
            "details": {"measured_bytes": 3_000_000, "bound_bytes": 1_048_576},
        }
    }
    harness.service.override = lambda _request: httpx.Response(422, json=body)
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    assert evidence.retrieval_failure == "bundle_exceeds_client_bound"
    assert evidence.retrieval_failure_detail is not None
    assert (
        evidence.retrieval_failure_detail.measured_bytes,
        evidence.retrieval_failure_detail.bound_bytes,
    ) == (3_000_000, 1_048_576)
    assert evidence.cap_reasons == ("auto_reference_retrieval_unavailable",)
    # Another failure carries no detail and the key stays out of the dump (digest-neutral).
    other = Harness(tmp_path, ledger)
    other.service.override = lambda _request: httpx.Response(
        503, json={"error": {"code": "unavailable", "message": "x"}}
    )
    plain = _run(other, ledger, original, _source(tmp_path)).evidence
    assert plain.retrieval_failure_detail is None
    assert "retrieval_failure_detail" not in plain.model_dump(mode="json")


def test_a_failure_detail_must_agree_with_its_failure_code(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    harness.service.override = lambda _request: httpx.Response(
        503, json={"error": {"code": "unavailable", "message": "x"}}
    )
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    values = evidence.model_dump(mode="python")
    for failure, detail in (
        ("unavailable", {"bound_bytes": 5}),
        ("bundle_exceeds_client_bound", {"bound_bytes": 5}),
        ("bundle_exceeds_client_bound", {"bound_bytes": 5, "measured_bytes": 5}),
        ("response_too_large", {"bound_bytes": 5, "measured_bytes": 9}),
    ):
        with pytest.raises(ValueError):
            type(evidence).model_validate(
                {**values, "retrieval_failure": failure, "retrieval_failure_detail": detail}
            )


def test_unreadable_source_means_no_audit_call(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    evidence = _run(harness, ledger, original, _source(tmp_path, under_runs=False)).evidence
    assert harness.judge.calls == []
    assert evidence.keywords[0].audit_verdict == "unsupported"
    assert evidence.keywords[0].decision_reason == "audit_unsupported"
    assert evidence.cap_reasons == ("auto_reference_audit_unsupported",)


def test_cancellation_stops_before_retrieval_and_audit(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    evidence = _run(harness, ledger, original, _source(tmp_path), cancelled=lambda: True).evidence
    assert evidence.retrieval_failure == "cancelled"
    assert harness.judge.calls == []


def test_stage_requires_auto_mode_and_a_positive_source_bound(tmp_path: Path) -> None:
    off = CorrectionReferenceSettings.model_validate(
        {**_references().model_dump(mode="python"), "mode": "off", "knowledge": None}
    )
    with pytest.raises(ValueError, match="mode auto"):
        AutoReferenceStage(
            settings=off,
            planner_settings=PLANNER,
            client_factory=lambda: None,  # type: ignore[arg-type,return-value]
            judge=ScriptedJudge(),
            project_root=tmp_path,
            max_source_bytes=1,
        )
    with pytest.raises(ValueError, match="source bound"):
        AutoReferenceStage(
            settings=_references(),
            planner_settings=PLANNER,
            client_factory=lambda: None,  # type: ignore[arg-type,return-value]
            judge=ScriptedJudge(),
            project_root=tmp_path,
            max_source_bytes=0,
        )


# Gate integration: the existing gate fixtures use the prompt "entity:cat", job
# "gate-job" and a source outside runs/, so no audit call can be made.


def _gate_stage(
    tmp_path: Path,
    *,
    trigger: str = "on_vlm_mismatch",
    raw: float = 0.9,
    ledger: RequirementLedger | None = None,
) -> Harness:
    if ledger is None:
        invocation = _gate_invocation(tmp_path)
        ledger = _served_ledger(invocation.planning.original_prompt)
    harness = Harness.__new__(Harness)
    requirement = ledger.requirements[0].id
    harness.built = _stage_bundle(
        [(requirement, "cat", [Ref("cat-1", raw=raw)])],
        job_id="gate-job",
        ledger_sha256=ledger.sha256,
    )
    harness.service = Service(harness.built)
    harness.judge = ScriptedJudge(default="mismatch")
    harness.factory_calls = 0
    harness.stage = AutoReferenceStage(
        settings=_references(trigger=trigger),
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        project_root=tmp_path,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        model_text_reader=clear_reader(),
    )
    return harness


class _ServedPlanner(RequirementPlannerService):
    """A labelled model reply, bound from explicit annotations by the real planner binder."""

    def __init__(self, inner: RequirementPlannerService) -> None:
        self._inner = inner

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        result = await self._inner.plan(invocation)
        ledger = _served_ledger(invocation.original_prompt, invocation.enhanced_prompt)
        assert ledger.status.value == "complete"
        return result.model_copy(
            update={"ledger": ledger, "decision": type(result.decision).COMPLETE}
        )


def _gated(auditor: ScriptedAuditor, stage: AutoReferenceStage) -> RequirementAuditCoordinator:
    class BoundCoordinator(RequirementAuditCoordinator):
        async def run(self, invocation, **kwargs):
            with reading_job(
                invocation.request.original_prompt,
                allow_cloud=invocation.request.policy.allow_cloud is True,
            ):
                return await super().run(invocation, **kwargs)

    base = _coordinator(auditor)
    return BoundCoordinator(
        planner=_ServedPlanner(base._planner), auditor=auditor, auto_references=stage
    )


class ComposedAuditor(ScriptedAuditor):
    """Existing gate double with the real observation assembler's system purpose."""

    def audit(self, invocation):  # type: ignore[no-untyped-def]
        execution = super().audit(invocation)
        payload = execution.plan.model_dump(mode="json")
        for region in payload["regions"]:
            region["purpose"] = "Visible cat selected for the edit."
        for edit in payload["edits"]:
            edit["preserve_content"] = [
                "all image content that the change instruction does not name"
            ]
        plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
        return replace(
            execution,
            plan=plan,
            reconciliation=reconcile_audit_plan(invocation.trusted_requirement_ledger, plan),
            # Labelled receipt metadata; this double is never reported as a live audit.
            qwen_live_receipt=QwenAuditExecutionReceipt(
                request_id=invocation.request.request_id,
                source_sha256=invocation.source_image.manifest.sha256,
                original_prompt_sha256=hashlib.sha256(
                    invocation.request.original_prompt.encode()
                ).hexdigest(),
                plan_sha256=canonical_plan_sha256(plan),
                model_id=FIXTURE_WRITER.model_id,
                response_stage="audit_plan",
                response_sha256=canonical_plan_sha256(plan),
                response_artifact_relative_path="runs/labelled-audit-double.json",
            ),
        )


def _auditable_gate_invocation(tmp_path: Path):  # type: ignore[no-untyped-def]
    invocation = _gate_invocation(tmp_path)
    source = invocation.audit.source_image
    folder = tmp_path / "runs" / "gate-job"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "source.png"
    path.write_bytes(SOURCE_PNG)
    digest = hashlib.sha256(SOURCE_PNG).hexdigest()
    request = invocation.request.model_copy(update={"source_sha256": digest})
    return replace(
        invocation,
        request=request,
        deadline_monotonic=time.monotonic() + 60.0,
        planning=invocation.planning.model_copy(
            update={
                "source_image": invocation.planning.source_image.model_copy(
                    update={"sha256": digest, "data": SOURCE_PNG}
                ),
            }
        ),
        audit=replace(
            invocation.audit,
            request=request,
            source_image=replace(
                source, path=path, manifest=replace(source.manifest, sha256=digest)
            ),
        ),
    )


@pytest.mark.asyncio
async def test_curator_bundle_flag_prevents_all_automatic_retrieval_t6(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path)
    invocation = replace(_gate_invocation(tmp_path), curator_reference_bundle=True)
    assert invocation.request.explicit_reference_ids == ()
    assert invocation.audit.reference_images == ()
    outcome = await _gated(ScriptedAuditor(mode="edit"), harness.stage).run(invocation)
    assert outcome.auto_references is not None
    assert outcome.auto_references.retrieval_failure == "explicit_references_present"
    assert harness.service.requests == []
    assert harness.judge.calls == []


@pytest.mark.asyncio
async def test_no_op_with_an_audited_gap_becomes_review_fail_02(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path)
    outcome = await _gated(ScriptedAuditor(mode="no_op"), harness.stage).run(
        _gate_invocation(tmp_path)
    )
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes[0] == "auto_reference_audit_unsupported"
    assert outcome.auto_references is not None and outcome.auto_reference_payload is not None
    assert outcome.auto_reference_payload.bundle_bytes == harness.service.bundle_bytes
    assert "auto_reference_payload" not in outcome.model_dump(mode="json")


@pytest.mark.asyncio
async def test_no_op_without_a_gap_stays_no_op_with_its_evidence(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, raw=0.2)
    outcome = await _gated(ScriptedAuditor(mode="no_op"), harness.stage).run(
        _gate_invocation(tmp_path)
    )
    assert outcome.status is PreEditorStatus.NO_OP
    assert outcome.auto_references is not None
    assert outcome.auto_references.keywords[0].decision == "no_reference"


@pytest.mark.asyncio
async def test_edit_bundle_carries_the_bound_evidence(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, trigger="always")
    outcome = await _gated(ComposedAuditor(mode="edit"), harness.stage).run(
        _auditable_gate_invocation(tmp_path)
    )
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.auto_references == outcome.auto_references
    assert bundle.auto_references is not None
    keyword = bundle.auto_references.keywords[0]
    assert (keyword.decision, keyword.edit_ids) == ("reference_edit", ("edit-1",))
    dumped = bundle.model_dump(mode="json")
    assert dumped["auto_references"]["bundle_sha256"] == harness.built.bundle.bundle_sha256
    # A review bundle with automatic evidence executes only through a route attempt.
    composer = RecordingComposer()
    with pytest.raises(ValueError, match="route attempt"):
        GatedReviewedCorrectionComposer(composer).compose(
            "execution-1",
            bundle=bundle,
            request=replace(_reviewed_request(bundle), source_bytes=SOURCE_PNG),
        )
    assert composer.calls == 0


@pytest.mark.asyncio
async def test_forged_automatic_evidence_cannot_reach_the_composer(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, trigger="always")
    outcome = await _gated(ComposedAuditor(mode="edit"), harness.stage).run(
        _auditable_gate_invocation(tmp_path)
    )
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.auto_references is not None
    evidence = bundle.auto_references
    keyword = evidence.keywords[0]
    composer = RecordingComposer()
    gate = GatedReviewedCorrectionComposer(composer)
    forged = (
        (evidence.model_copy(update={"ledger_sha256": "f" * 64}), "another ledger"),
        (
            evidence.model_copy(
                update={"keywords": (keyword.model_copy(update={"edit_ids": ("edit-x",)}),)}
            ),
            "edit binding",
        ),
        (
            evidence.model_copy(
                update={"keywords": (keyword.model_copy(update={"requirement_id": "other"}),)}
            ),
            "ENTITY requirements",
        ),
    )
    for item, message in forged:
        with pytest.raises(ValueError, match=message):
            _validate_auto_reference_binding(item, bundle.ledger, bundle.audit_plan)
        with pytest.raises(ValueError, match=message):
            gate.compose(
                "execution-1",
                bundle=bundle.model_copy(update={"auto_references": item}),
                request=replace(_reviewed_request(bundle), source_bytes=SOURCE_PNG),
            )
    assert composer.calls == 0


@pytest.mark.asyncio
async def test_a_stage_error_blocks_the_job(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path)

    class Broken(AutoReferenceStage):
        def run(self, **_kwargs: Any) -> AutoReferenceStageResult:
            raise RuntimeError("test-owned stage failure")

    broken = Broken(
        settings=_references(),
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        project_root=tmp_path,
        max_source_bytes=1_000_000,
    )
    outcome = await _gated(ScriptedAuditor(mode="edit"), broken).run(_gate_invocation(tmp_path))
    assert outcome.status is not PreEditorStatus.AWAITING_REVIEW
    assert outcome.reason_codes == (
        "auto_reference_stage_failed",
        "auto_reference_failure:stage_run:runtime_error",
    )
    assert outcome.review_bundle is None


@pytest.mark.asyncio
async def test_off_mode_outcome_and_bundle_bytes_omit_the_field(tmp_path: Path) -> None:
    outcome = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    bundle = outcome.review_bundle
    assert bundle is not None
    assert "auto_references" not in bundle.model_dump(mode="json")
    assert "auto_references" not in outcome.model_dump(mode="json")
    # The off bytes equal a dump that never knew the field.
    assert bundle.model_dump_json() == bundle.model_dump_json(exclude={"auto_references"})
    # Off, the dump omits exactly the fields the model declares omit-when-empty, so a new
    # optional field cannot leak into the bytes or leave this list stale.
    omit_when_empty = _declared_omittable(CorrectionReviewBundle)
    assert {"auto_references", "region_replan"} <= omit_when_empty
    assert set(CorrectionReviewBundle.model_fields) - set(bundle.model_dump()) == omit_when_empty
    assert bundle.model_dump_json() == bundle.model_dump_json(exclude=omit_when_empty)
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert no_op.status is PreEditorStatus.NO_OP
    assert no_op.auto_references is None and no_op.auto_reference_payload is None
    assert no_op.region_replan is None
    omit_when_empty = _declared_omittable(PreEditorOutcome)
    assert {"auto_references", "auto_reference_payload", "region_replan"} <= omit_when_empty
    omitted = set(PreEditorOutcome.model_fields) - set(no_op.model_dump())
    assert omitted == omit_when_empty
    assert no_op.model_dump_json() == no_op.model_dump_json(exclude=omit_when_empty)


def _declared_omittable(model: type[Any]) -> set[str]:
    """Fields the model leaves out of its dump: ``exclude=True`` or an ``exclude_if`` rule."""

    return {
        name
        for name, info in model.model_fields.items()
        if info.exclude or info.exclude_if is not None
    }


@pytest.mark.asyncio
async def test_runtime_persists_the_exact_bundle_and_blobs_before_the_evidence(
    project_tmp: Path,
) -> None:
    from datetime import UTC, datetime

    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
    from tests.unit.test_correction_runtime import composed_runtime, gate_invocation, png_bytes
    from tests.unit.test_correction_runtime import request as runtime_request

    runtime = composed_runtime(project_tmp, auditor=ComposedAuditor(mode="edit"))
    source = png_bytes()
    correction_request = runtime_request(source)
    invocation = gate_invocation(project_tmp, correction_request, source)
    source_path = project_tmp / "runs" / "runtime-job" / "source.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(source)
    invocation = replace(
        invocation,
        audit=replace(
            invocation.audit, source_image=replace(invocation.audit.source_image, path=source_path)
        ),
    )
    ledger = _served_ledger(invocation.planning.original_prompt)
    built = _stage_bundle(
        [(ledger.requirements[0].id, "cat", [Ref("cat-1"), Ref("cat-2", raw=0.8)])],
        job_id="runtime-job",
        ledger_sha256=ledger.sha256,
    )
    service = Service(built)
    stage = AutoReferenceStage(
        settings=_references(trigger="always"),
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="mismatch"),
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        model_text_reader=clear_reader(),
    )
    # Test-only wiring: the composed runtime's coordinator gains the stage.
    runtime._requirements.coordinator._auto_references = stage
    coordinator = runtime._requirements.coordinator
    coordinator._planner = _ServedPlanner(coordinator._planner)
    try:
        submitted = runtime.submit(
            correction_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="auto-runtime",
            evaluated_at=datetime.now(UTC),
        )
        planned, outcome = await runtime.execute_planning(submitted, invocation)
        assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        assert outcome is not None and outcome.review_bundle is not None
        assert outcome.review_bundle.auto_references is not None
        records = runtime.store.artifacts_for_job(planned.job_id)
        kinds = [item.kind for item in records]
        bundles = [
            item for item in records if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
        ]
        assert len(bundles) == 1
        assert runtime.store.read_artifact(bundles[0].artifact_id) == service.bundle_bytes
        images = {
            item.sha256: item.media_type
            for item in records
            if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
        }
        assert images == dict.fromkeys(built.blobs, "image/png")
        replies = [
            item for item in records if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_REPLY
        ]
        assert len(replies) == 1
        reply = json.loads(runtime.store.read_artifact(replies[0].artifact_id))
        evidence = outcome.review_bundle.auto_references
        assert reply["stage"] == "reference_audit"
        assert reply["sha256"] == hashlib.sha256(reply["content"].encode()).hexdigest()
        assert evidence.audit_response_sha256s == (reply["sha256"],)
        assert json.loads(reply["content"])["verdicts"][0]["verdict"] == "mismatch"
        assert kinds.index(CorrectionArtifactKind.AUTO_REFERENCE_REPLY) < kinds.index(
            CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        # Bundle and blobs land before the evidence that names them.
        assert kinds.index(CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE) < kinds.index(
            CorrectionArtifactKind.PLANNING_EVIDENCE
        )
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_caller_cancellation_waits_for_the_stage_thread(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path)
    entered = asyncio.Event()
    loop = asyncio.get_running_loop()
    seen: dict[str, bool] = {}

    class Slow(AutoReferenceStage):
        def run(self, **kwargs: Any) -> AutoReferenceStageResult:
            loop.call_soon_threadsafe(entered.set)
            cancelled = kwargs["cancelled"]
            while not cancelled():
                pass
            seen["cancel_seen"] = True
            return super().run(**kwargs)

    slow = Slow(
        settings=_references(),
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        project_root=tmp_path,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
    )
    task = asyncio.create_task(
        _gated(ScriptedAuditor(mode="edit"), slow).run(_gate_invocation(tmp_path))
    )
    await asyncio.wait_for(entered.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # The stage saw the cancel flag and finished before cancellation propagated.
    assert seen == {"cancel_seen": True}
    assert all(log.get("closed") for log in harness.service.streams)


@pytest.mark.parametrize("allowed", [True, False])
def test_the_stage_tells_the_placement_transport_the_request_policys_cloud_permission(
    allowed: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.auto_reference_stage as stage_module
    from image_correction.auto_reference_synthesis import (
        PLACEMENT_ALLOW_CLOUD,
        plan_reference_edits,
    )

    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger, settings=_references(max_audit_reference_images=1))
    seen: list[bool] = []
    original_planner = plan_reference_edits

    def capture(*args: Any, **kwargs: Any) -> Any:
        seen.append(PLACEMENT_ALLOW_CLOUD.get())
        return original_planner(*args, **kwargs)

    monkeypatch.setattr(stage_module, "plan_reference_edits", capture)
    policy = CorrectionPolicy(max_extra_vlm_calls=1, allow_cloud=allowed)
    _run(harness, ledger, original, _source(tmp_path), request=_request(policy=policy))

    # Safety-bound: the permission is the request policy's own value while placement plans, and
    # the context variable is back to refusing afterwards.
    assert seen == [allowed]
    assert PLACEMENT_ALLOW_CLOUD.get() is False


def test_audit_splits_reduce_the_placement_repair_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.auto_reference_stage as stage_module

    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger, settings=_references(max_audit_reference_images=1))
    # Placement is not needed for this covered edit, but its repair budget is still
    # constructed after two audit attempts, including a failed attempt.
    harness.stage._placement_limits = LIMITS

    def unused_placement(**_kwargs: Any) -> Any:
        raise AssertionError("the covered edit must not invoke placement")

    harness.stage._placement_transport = unused_placement
    captured: list[int] = []
    from image_correction.auto_reference_synthesis import plan_reference_edits

    original_planner = plan_reference_edits

    def capture(*args: Any, **kwargs: Any) -> Any:
        captured.append(kwargs["placement"].max_extra_calls)
        return original_planner(*args, **kwargs)

    monkeypatch.setattr(stage_module, "plan_reference_edits", capture)
    _run(harness, ledger, original, _source(tmp_path))
    assert captured == [0]
    assert len(harness.judge.calls) == 2


def test_wire_alias_path_b_end_to_end_records_and_verifies_model_identity(
    tmp_path: Path, project_root: Path
) -> None:
    """F1 regression: GGUF wire-alias replies still record canonical model_identity in Path B."""
    from contextlib import nullcontext
    from datetime import timedelta

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.audit_receipt import configured_audit_identity
    from image_correction.auto_reference_artifacts import StoredReply, store_replies
    from image_correction.auto_reference_stage import (
        AutoReferenceStage,
        _cloud_placement_calls,
        _cloud_placement_receipt,
    )
    from image_correction.automatic_placement import accept_automatic_placement
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
    )
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.evaluation_replay import canonical_plan_sha256
    from image_correction.placement_verification import stored_placer_identities
    from image_correction.qwen_client import OwnedRawResponse, QwenValidatedResult
    from image_correction.requirement_runtime import auto_reference_stage_from_settings
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from tests.support.model_text import (
        FIXTURE_WRITER,
        configured_clear_reader,
        enable_fixture_reader,
        reading_job,
    )
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD

    knowledge_cfg = {
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 30.0,
        "total_deadline_seconds": 120.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "cancel_poll_interval_seconds": 0.05,
        "max_bundle_bytes": 8388608,
        "max_blob_bytes": 16777216,
        "max_total_blob_bytes": 67108864,
        "allowed_media_types": ["image/png", "image/jpeg", "image/webp"],
    }
    raw_cfg = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    planner_role = raw_cfg["vlm"]["roles"]["planner"]
    raw_cfg["vlm"]["providers"][planner_role]["model_id"] = "qwen35-2b"
    raw_cfg["vision"]["model_alias"] = "Qwen3.5-2B-Q4_K_M.gguf"
    raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    raw_cfg["correction"]["references"]["mode"] = "auto"
    raw_cfg["correction"]["references"]["synthesize_absent_add"] = True
    raw_cfg["correction"]["references"]["knowledge"] = knowledge_cfg
    raw_cfg["correction"]["references"]["negation_judgement"] = {
        "mode": "vlm",
        "timeout_seconds": 30,
    }
    enable_fixture_reader(raw_cfg)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), project_root)
    assert configured_audit_identity(resolved).model_id == "qwen35-2b"

    original, ledger = _ledger("entity:hat")
    prompt = original.raw_content
    req_id = ledger.requirements[0].id
    correction = resolved.settings.correction
    planner_settings = resolved.settings.requirement_planner
    assert correction is not None and planner_settings is not None
    base_req = _request()
    built = _stage_bundle(
        [(req_id, "hat", [Ref("hat-1", raw=0.9)])],
        job_id=base_req.request_id,
        ledger_sha256=ledger.sha256,
    )
    service = Service(built)
    reply_payload = {
        "object": "hat",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "hat",
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "new_boxes": [[250, 250, 750, 750]],
        "status": "proposed",
    }
    reply_text = json.dumps(reply_payload, sort_keys=True)
    reply_sha = hashlib.sha256(reply_text.encode("utf-8")).hexdigest()

    def wire_alias_transport(**kwargs: Any) -> QwenValidatedResult[Any]:
        parsed = kwargs["validator"](reply_payload)
        raw = OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage="placement",
            content=reply_text,
            sha256=reply_sha,
            utf8_bytes=len(reply_text.encode("utf-8")),
            response_id=None,
            model="Qwen3.5-2B-Q4_K_M.gguf",
            model_identity="qwen35-2b",
            finish_reason="stop",
        )
        return QwenValidatedResult(value=parsed, raw_responses=(raw,), repaired=False)

    stage_from_settings = auto_reference_stage_from_settings(
        resolved,
        planner_settings=planner_settings,
        client_context=lambda: nullcontext(),  # type: ignore[arg-type,return-value]
    )
    stage_refs = _references(trigger="on_vlm_mismatch").model_copy(
        update={"synthesize_absent_add": True}
    )
    stage = AutoReferenceStage(
        settings=stage_refs,
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="absent"),
        project_root=tmp_path,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        model_text_reader=configured_clear_reader(resolved),
        placement_limits=stage_from_settings._placement_limits,
        placement_transport=wire_alias_transport,
        placement_writer_provider_id=stage_from_settings._placement_writer_provider_id,
    )

    from image_correction.observation_audit import PlacementOutcome, assemble_audit_plan

    request = base_req.model_copy(
        update={
            "original_prompt": prompt,
            "enhanced_prompt": None,
            "policy": approved(placement_approval="review_required", max_extra_vlm_calls=1),
        }
    )
    context = AuditPlanValidationContext(original_prompt=prompt, policy=request.policy)
    stopped_plan = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger,
            verdicts=verdicts(SAT),
            proposals={},
            placements=PlacementOutcome(),
        ),
        context=context,
    )
    with reading_job(prompt):
        result = stage.run(
            request=request,
            original=original,
            source=_source(tmp_path),
            explicit_references=False,
            ledger=ledger,
            plan=stopped_plan,
            context=context,
            model_writer=FIXTURE_WRITER,
        )

    assert result.evidence.retrieval_failure is None, result.evidence
    assert result.evidence.cap_reasons == (), (
        result.evidence.keywords[0].decision,
        result.evidence.keywords[0].decision_reason,
        result.evidence.keywords[0].detail,
        result.evidence.keywords[0].audit_verdict,
        request.policy,
        result.evidence.cap_reasons,
    )
    assert result.evidence.keywords[0].decision == "reference_edit", result.evidence.keywords
    assert result.placement_receipt is not None, result.evidence
    assert result.placement_receipt.model_id == "qwen35-2b"
    assert result.placement_answerers == ("qwen35-2b",)
    assert result.placement_proposal is not None

    store_dir = tmp_path / "store"
    store_dir.mkdir()
    store = CorrectionJobStore(
        tmp_path,
        store_dir / "jobs.sqlite3",
        store_dir / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=1000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    req_sha = correction_request_sha256(request, source_bytes=SOURCE_PNG, reference_bundle=None)
    job, _ = store.create_job(
        request.request_id,
        actor_id="wire-actor",
        idempotency_key="wire-idem",
        request_sha256=req_sha,
        candidate_review_mode="automatic",
        deadline_at=NOW + timedelta(minutes=5),
    )
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        job = store.transition(job.job_id, state, expected_etag=job.etag)
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request.model_dump_json().encode("utf-8"),
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_PNG)
    assert result.bundle_bytes is not None
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
        "application/json",
        result.bundle_bytes,
    )
    for media_type, blob_bytes in result.blobs.values():
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, media_type, blob_bytes
        )
    store_replies(store, job.job_id, (StoredReply("placement", reply_sha, reply_text),))
    outcome = PreEditorOutcome(
        status=PreEditorStatus.NEEDS_REVIEW,
        reason_codes=("placement_acceptance_required",),
        request_id=request.request_id,
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=canonical_plan_sha256(stopped_plan),
        placement_proposal=result.placement_proposal,
        placement_receipt=result.placement_receipt,
        placement_prompt_sha256=result.placement_prompt_sha256,
        placement_answerers=result.placement_answerers,
        placement_response_sha256s=result.evidence.placement_response_sha256s,
        auto_references=result.evidence,
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        outcome.model_dump_json().encode("utf-8"),
    )
    config_sha = runtime_config_sha256(resolved)
    registry = ReviewedExecutionRegistry(
        store, config_sha256=config_sha, resolved=resolved, now=lambda: NOW
    )
    routes = correction.candidate_policy.route_chain
    bundle = accept_automatic_placement(
        store=store,
        registry=registry,
        request=request,
        job=job,
        outcome=outcome,
        planning=resolved.settings.placement_planning,
        guard=resolved.settings.placement_semantic_guard,
        limits=correction.review.automatic_add,
        config_sha256=config_sha,
        service_id=routes[0],
        capability_id="cap-wire",
        editor_seed=correction.review.placement_editor_seed,
    )
    assert bundle.auto_references == result.evidence
    resolved_placement = registry.resolve_placement(job.job_id, actor_id=job.actor_id)
    assert resolved_placement is not None
    assert stored_placer_identities(
        store, job.job_id, route_index=0, service_id=routes[0]
    ).placers == frozenset({("local", "qwen35-2b")})

    cloud_reply = OwnedRawResponse(
        owner_run_id="wire-alias-job.cloud",
        stage="placement",
        content=reply_text,
        sha256=reply_sha,
        utf8_bytes=len(reply_text.encode("utf-8")),
        response_id="msg-1",
        model="claude-wire-alias",
        model_identity="claude-haiku-5-5",
        finish_reason="stop",
        provider_id="claude",
        request_sha256="a" * 64,
        call_id_sha256="b" * 64,
        prompt_revision="obs-v1",
        identity_verified=True,
    )
    cloud_receipt = _cloud_placement_receipt(
        request=request,
        ledger=ledger,
        plan=stopped_plan,
        provider="claude",
        # Labelled: this check is about the model names, so the call shows no picture.
        calls=_cloud_placement_calls((cloud_reply,), cast(Any, SimpleNamespace(images=()))),
    )
    assert cloud_receipt.model_id == "claude-haiku-5-5"
    assert cloud_receipt.calls[0].answering_model_id == "claude-haiku-5-5"


@pytest.mark.asyncio
async def test_two_kind_path_a_with_auto_reference_stage_from_settings_under_max_one(
    tmp_path: Path, project_root: Path
) -> None:
    """F2 regression: auto_reference_stage_from_settings propagates automatic/ordinal limits."""
    from contextlib import contextmanager, nullcontext
    from dataclasses import replace

    from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
    from image_correction.audit_service import QwenAuditService
    from image_correction.auto_reference_stage import AutoReferenceStage
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.correction_gate import PreEditorStatus, RequirementAuditCoordinator
    from image_correction.paths import ProjectPaths
    from image_correction.qwen_client import QwenClient
    from image_correction.requirement_planner import RequirementPlannerService
    from image_correction.requirement_runtime import (
        auto_reference_stage_from_settings,
        placement_limits_from_settings,
    )
    from image_correction.vlm_prompts import VlmPromptRenderer
    from tests.config_factories import TestQwenClientConfig as QwenClientConfig
    from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
    from tests.support.model_text import (
        configured_clear_reader,
        enable_fixture_reader,
        reading_job,
    )
    from tests.unit.reviewed_placement_fixtures import TEST_GUARD
    from tests.unit.test_observation_audit import ScriptedTransport

    knowledge_cfg = {
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 30.0,
        "total_deadline_seconds": 120.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "cancel_poll_interval_seconds": 0.05,
        "max_bundle_bytes": 8388608,
        "max_blob_bytes": 16777216,
        "max_total_blob_bytes": 67108864,
        "allowed_media_types": ["image/png", "image/jpeg", "image/webp"],
    }
    raw_cfg = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    assert raw_cfg["placement_planning"]["max_placements_per_audit"] == 1
    raw_cfg["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    raw_cfg["correction"]["references"]["mode"] = "auto"
    raw_cfg["correction"]["references"]["synthesize_absent_add"] = True
    raw_cfg["correction"]["references"]["knowledge"] = knowledge_cfg
    raw_cfg["correction"]["references"]["negation_judgement"] = {
        "mode": "vlm",
        "timeout_seconds": 30,
    }
    raw_cfg["correction"]["review"]["mode"] = "automatic"
    raw_cfg["correction"]["review"]["automatic_add"]["enabled"] = True
    raw_cfg["correction"]["review"]["automatic_add"]["ordinal_requests"] = True
    enable_fixture_reader(raw_cfg)

    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw_cfg), project_root)
    planner_settings = resolved.settings.requirement_planner
    assert planner_settings is not None
    stage_from_settings = auto_reference_stage_from_settings(
        resolved,
        planner_settings=planner_settings,
        client_context=lambda: nullcontext(),  # type: ignore[arg-type,return-value]
    )
    assert resolved.settings.correction is not None
    expected_auditor_limits = placement_limits_from_settings(
        resolved.settings.placement_planning,
        resolved.settings.placement_semantic_guard,
        ordinal_requests=True,
        automatic=True,
        planning_budget_seconds=resolved.settings.correction.service.planning_timeout_seconds,
    )
    assert stage_from_settings._placement_limits is not None
    assert stage_from_settings._placement_limits == expected_auditor_limits
    assert stage_from_settings._placement_limits.max_placements_per_audit == 1
    assert stage_from_settings._placement_limits.automatic is True
    assert stage_from_settings._placement_limits.ordinal_requests is True

    # Non-default profile override must propagate rather than pinning True in source (dec. 315).
    raw_off = {**raw_cfg, "correction": json.loads(json.dumps(raw_cfg["correction"]))}
    raw_off["correction"]["review"]["automatic_add"]["enabled"] = False
    raw_off["correction"]["review"]["automatic_add"]["ordinal_requests"] = False
    resolved_off = resolve_runtime_settings(RuntimeSettings.model_validate(raw_off), project_root)
    planner_off = resolved_off.settings.requirement_planner
    assert planner_off is not None
    off_limits = auto_reference_stage_from_settings(
        resolved_off,
        planner_settings=planner_off,
        client_context=lambda: nullcontext(),  # type: ignore[arg-type,return-value]
    )._placement_limits
    assert off_limits is not None
    assert off_limits.automatic is False
    assert off_limits.ordinal_requests is False

    original_env, ledger = _ledger("entity:hat, entity:scarf")
    prompt = original_env.raw_content
    r_hat, r_scarf = ledger.requirements
    base_invocation = _auditable_gate_invocation(tmp_path)
    built = _stage_bundle(
        [
            (r_hat.id, "hat", [Ref("hat-1", raw=0.9)]),
            (r_scarf.id, "scarf", [Ref("scarf-1", raw=0.9)]),
        ],
        job_id=base_invocation.request.request_id,
        ledger_sha256=ledger.sha256,
    )
    service = Service(built)
    limits = stage_from_settings._placement_limits
    policy = approved(placement_approval="review_required", max_extra_vlm_calls=2)
    observed = {
        "r0": {"requirement": "hat", "evidence": "No hat.", "answer": "no - missing"},
        "r1": {"requirement": "scarf", "evidence": "No scarf.", "answer": "no - missing"},
    }
    proposed = {
        "r0": {
            "requirement": "hat",
            "instruction": "Add a hat.",
            "action": "add_missing_object",
            "target": "hat",
            "selection": "one",
        },
        "r1": {
            "requirement": "scarf",
            "instruction": "Add a scarf.",
            "action": "add_missing_object",
            "target": "scarf",
            "selection": "one",
        },
    }
    reply_hat = {
        "object": "hat",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "hat",
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "keep": {"k0": {"item": "scarf", "boxes": []}},
        "new_boxes": [[100, 100, 300, 300]],
        "status": "proposed",
    }
    reply_scarf = {
        "object": "scarf",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "scarf",
        "visible_count": 0,
        "existing_boxes": [],
        "scene_objects": [],
        "keep": {"k0": {"item": "hat", "boxes": []}},
        "new_boxes": [[400, 400, 650, 650]],
        "status": "proposed",
    }
    transport = ScriptedTransport(
        [
            json.dumps(observed),
            json.dumps(proposed),
            json.dumps({"kind_0": reply_hat, "kind_1": reply_scarf}),
        ]
    )

    @contextmanager
    def audit_ctx() -> Any:
        with QwenClient(
            project_root=tmp_path,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"
            ),
            transport=transport,
        ) as client:
            yield client

    auditor = QwenAuditService(
        paths=ProjectPaths(tmp_path),
        renderer=VlmPromptRenderer(project_root),
        client_context=audit_ctx,
        protocol="observation_first_v1",
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        placement=limits,
    )

    request = base_invocation.request.model_copy(
        update={"original_prompt": prompt, "enhanced_prompt": None, "policy": policy}
    )
    invocation = replace(
        base_invocation,
        request=request,
        planning=base_invocation.planning.model_copy(
            update={"original_prompt": original_env, "enhanced_prompt": None}
        ),
        audit=replace(base_invocation.audit, request=request),
    )

    class _TwoKindPlanner(RequirementPlannerService):
        def __init__(self, inner: RequirementPlannerService) -> None:
            self._inner = inner

        async def plan(self, planner_invocation: Any) -> Any:
            result = await self._inner.plan(planner_invocation)
            return result.model_copy(
                update={"ledger": ledger, "decision": type(result.decision).COMPLETE}
            )

    correction = resolved.settings.correction
    assert correction is not None
    stage_refs = correction.references.model_copy(
        update={
            "knowledge": _references().knowledge,
            "negation_judgement": _references().negation_judgement,
            "frozen_reuse_unproven_negation": _references().frozen_reuse_unproven_negation,
        }
    )
    stage = AutoReferenceStage(
        settings=stage_refs,
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="absent"),
        project_root=tmp_path,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        model_text_reader=configured_clear_reader(resolved),
        placement_limits=limits,
        placement_transport=stage_from_settings._placement_transport,
        placement_writer_provider_id=stage_from_settings._placement_writer_provider_id,
    )
    coordinator = RequirementAuditCoordinator(
        planner=_TwoKindPlanner(_coordinator(ScriptedAuditor(mode="edit"))._planner),
        auditor=auditor,  # type: ignore[arg-type]
        auto_references=stage,
    )
    with reading_job(prompt):
        outcome = await coordinator.run(invocation)

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.auto_references is not None, outcome
    assert [
        (item.decision, item.decision_reason, item.edit_ids)
        for item in outcome.auto_references.keywords
    ] == [
        ("reference_edit", "covered_edit", ("edit_add_0",)),
        ("reference_edit", "covered_edit", ("edit_add_1",)),
    ]
    assert outcome.placement_proposal is not None
    context = AuditPlanValidationContext(original_prompt=prompt, policy=policy)
    synthesized_plan = PlacementPlanData.validate_payload(
        outcome.placement_proposal.candidate_plan_payload,
        context=context,
    )
    assert [(edit.id, edit.requirement_ids) for edit in synthesized_plan.edits] == [
        ("edit_add_0", (r_hat.id,)),
        ("edit_add_1", (r_scarf.id,)),
    ]
    assert outcome.auto_references.cap_reasons == ()
