"""CPU contracts: real assembly/pipeline/compositor; labelled admission/editor/VLM doubles."""

from __future__ import annotations

import hashlib
import io
import json
import time
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from PIL import Image

import image_correction.reference_pass_execution as reference_execution
import image_correction.support_assembly as assembly
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, EditOperationKind
from image_correction.candidate_coordinator import _result_summary
from image_correction.candidate_text import (
    FrozenTextPlan,
    ScopedText,
    TextMark,
    TextOutcome,
    TextRead,
    TextReads,
    judge_candidate_text,
)
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
)
from image_correction.correction_pipeline import (
    CorrectionPipelineResult,
    PipelineStatus,
    SupportStatus,
)
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageDescriptor,
    ImagePayload,
    ImageRole,
    RawCandidateProvenance,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.reference_dispatch import observe_edit_dispatch
from image_correction.reference_pass_execution import _sequential_add, run_reference_passes
from image_correction.references import BindingDecision, BindingStrength
from image_correction.support_assembly import ReferenceImageEvidence
from image_correction.text_check import TextExpectation
from image_correction.user_supplied_references import (
    USER_REFERENCES_OVER_REFERENCE_LIMIT,
    UserSuppliedReference,
)
from image_correction.verification_contracts import (
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)
from tests.unit.test_auto_reference_stage import _references
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_support_assembly import (
    PROMPT,
    SOURCE,
    SOURCE_SHA,
    _capabilities,
    _png,
    _reference_binding,
    _request,
)


def support_request() -> Any:
    base = _request(
        "placement",
        reference=True,
        reference_subject="cup",
        capabilities=_capabilities(references=ReferenceSupport.MULTIPLE).model_copy(
            update={"max_reference_images": 1, "reference_support": ReferenceSupport.SINGLE}
        ),
    )
    payload = base.reviewed_plan.plan.model_dump(mode="json")
    payload["requirements"].append({**payload["requirements"][0], "id": "q2", "text": "A bowl."})
    payload["regions"][0]["box_xyxy_norm"] = [0.0, 0.0, 0.375, 0.375]
    payload["regions"].append(
        {**payload["regions"][0], "id": "r-second", "box_xyxy_norm": [0.625, 0.625, 1.0, 1.0]}
    )
    payload["edits"].append(
        {
            **payload["edits"][0],
            "id": "ed2",
            "requirement_ids": ["q2"],
            "region_ids": ["r-second"],
            "reference_ids": ["ref2"],
            "change_instruction": "Add the bowl.",
        }
    )
    context = AuditPlanValidationContext(
        original_prompt=PROMPT,
        policy=base.policy,
        reference_ids=frozenset({"ref1", "ref2"}),
        reference_requirement_allowlist={"ref1": frozenset({"q1"}), "ref2": frozenset({"q2"})},
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=base.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(plan)}
        ),
    )
    binding = _reference_binding(BindingDecision.ACCEPTED).model_copy(
        update={"binding_strength": BindingStrength.MUST_MATCH}
    )
    second = binding.model_copy(
        update={
            "binding_id": "binding-2",
            "requirement_id": "q2",
            "reference_asset_id": "ref2",
            "reference_version_id": "ref-version-2",
        }
    )
    assert base.evidence is not None
    evidence = replace(
        base.evidence,
        plan_sha256=replay.provenance.plan_sha256,
        approved_placement_region_ids=frozenset({"r-placement", "r-second"}),
        reference_bindings=(binding, second),
        reference_images={
            "ref1": ReferenceImageEvidence("ref1", "reference-image-1", _png((80, 90, 100))),
            "ref2": ReferenceImageEvidence("ref2", "reference-image-2", _png((80, 90, 100))),
        },
    )
    return replace(base, reviewed_plan=replay, evidence=evidence)


class EditorDouble:
    def __init__(
        self, *, drift: Any = False, fail_second: Any = False, cancelled: Any = None
    ) -> None:
        self.requests: list[Any] = []
        self.drift, self.fail_second, self.cancelled = drift, fail_second, cancelled

    def __call__(self, request: Any, instruction: Any) -> Any:
        self.requests.append(request)
        if self.fail_second and len(self.requests) == 2:
            raise TimeoutError("labelled editor-double timeout")
        with Image.open(io.BytesIO(request.source.data)) as opened:
            pixels = opened.convert("RGB")
        self.paint(pixels, request)
        if self.drift:
            pixels.putpixel((4, 0), (200, 200, 200))
        out = io.BytesIO()
        pixels.save(out, format="PNG")
        data = out.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        image_id = f"raw-{len(self.requests)}"
        candidate = ImagePayload(
            descriptor=ImageDescriptor.model_validate(
                {
                    "image_id": image_id,
                    "role": ImageRole.CANDIDATE,
                    "sha256": digest,
                    "media_type": "image/png",
                    "size": {"width": 8, "height": 8},
                    "byte_count": len(data),
                }
            ),
            data=data,
        )
        if self.cancelled is not None:
            self.cancelled[0] = True
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id=f"prov-{len(self.requests)}",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                source_sha256=request.source.descriptor.sha256,
                raw_candidate_image_id=image_id,
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
                reference_inputs=reference_input_manifest(request),
            ),
        )

    def paint(self, pixels: Any, request: Any) -> None:
        if request.edits[0].edit_id == "ed1":
            pixels.paste((200, 20, 30), (0, 0, 3, 3))
        else:
            pixels.paste((10, 200, 30), (5, 5, 8, 8))


class VisualDouble:
    # Requirement -> (pixel, channel) that must read 200; any other requirement reads (6, 6) green.
    PIXELS: ClassVar[dict[str, tuple[tuple[int, int], int]]] = {"q1": ((1, 1), 0)}

    def __init__(self, *, unknown: Any = False, fail_whole: Any = False) -> None:
        self.calls: list[Any] = []
        self.requests: list[Any] = []
        self.errors: list[Any] = []
        self.whole_reference_ids: tuple[str, ...] = ()
        self.whole_reference_scopes: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
        self.unknown, self.fail_whole = unknown, fail_whole

    def __call__(
        self,
        request: Any,
        result: Any,
        technical: Any,
        *,
        final_candidate: Any = None,
        pending_requirement_ids: Any = frozenset(),
        verification_suffix: Any = "",
        verification_reference_inputs: Any = None,
        verification_region_inputs: Any = None,
        deadline_monotonic: Any = None,
    ) -> Any:
        self.calls.append((request.source.descriptor.sha256, verification_suffix))
        assert request.request_id == result.request_id
        self.requests.append(request)
        if verification_region_inputs is not None:
            self.whole_regions = verification_region_inputs
        if verification_suffix.startswith("whole"):
            self.whole_reference_ids = tuple(
                item.reference_id for item in verification_reference_inputs
            )
            self.whole_reference_scopes = {
                item.reference_id: (item.requirement_ids, item.edit_ids)
                for item in verification_reference_inputs
            }
        candidate = final_candidate or result.candidate
        checks: list[Any] = []
        with Image.open(io.BytesIO(candidate.data)) as image:
            for requirement in request.requirements:
                applicable = requirement.requirement_id not in pending_requirement_ids
                pixel, channel = self.PIXELS.get(requirement.requirement_id, ((6, 6), 1))
                matched = cast(tuple[int, ...], image.getpixel(pixel))[channel] == 200
                status = (
                    "not_applicable" if not applicable else "satisfied" if matched else "violated"
                )
                if self.unknown and applicable:
                    status = "unverifiable"
                if (
                    self.fail_whole
                    and verification_suffix.startswith("whole")
                    and requirement.requirement_id == "q1"
                ):
                    status = "violated"
                checks.append(
                    {
                        "requirement_id": requirement.requirement_id,
                        "status": status,
                        "evidence": "Labelled pixel-check double.",
                    }
                )
        context = VerificationValidationContext.model_validate(
            {
                "requirements": tuple(
                    {
                        "requirement_id": item.requirement_id,
                        "mandatory": item.mandatory,
                        "applicable": item.requirement_id not in pending_requirement_ids,
                    }
                    for item in request.requirements
                ),
                "preservation_goals": tuple(
                    {"preservation_id": item.preservation_id, "mandatory": item.mandatory}
                    for item in request.preservation
                ),
            }
        )
        payload_data = {
            "schema_version": "0.5",
            "stage": "verify",
            "checks": checks,
            "preservation_checks": [
                {
                    "preservation_id": item.preservation_id,
                    "status": "passed",
                    "evidence": "Labelled preservation double.",
                }
                for item in request.preservation
            ],
            "new_issues": [],
            "uncertainties": [],
            "recommendation": "accept",
        }
        try:
            payload = VerificationPayload.validate_payload(payload_data, context=context)
        except ValueError as error:
            self.errors.append(str(error))
            raise
        return VerificationReport(
            payload=payload,
            provenance=VerificationProvenance.model_validate(
                {
                    "independence_scope": "model",
                    "verifier_provider_id": "gemini",
                    "verifier_model_id": "test-model",
                    "planner_provider_id": "qwen-requirement-planner",
                    "planner_model_id": "qwen3.5-2b",
                    "evidence_source": "live_service",
                    "prompt_revision": "V06",
                    "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(),
                    "source_sha256": request.source.descriptor.sha256,
                    "candidate_sha256": candidate.descriptor.sha256,
                }
            ),
        )


def execute(
    monkeypatch: Any,
    *,
    editor: Any = None,
    visual: Any = None,
    composite: Any = True,
    refuse_admission: Any = False,
    cancel_at_second: bool = False,
    support_override: Any = None,
    references_override: Any = None,
    registry_override: Any = None,
    # Test-controlled budget: the pipeline compares each pass window with the real monotonic
    # clock, so a short window makes the outcome depend on runner speed. The defaults leave
    # every window effectively unbounded; timeout tests pass their own values.
    deadline_seconds: float = 3600.0,
    pass_timeout_seconds: float = 60.0,
    allow_single: bool = False,
    automatic_add: Any = None,
    edit_rounds: int = 1,
    edit_batching: Any = None,
    on_select_source: Callable[[float], None] | None = None,
    text_plan_sha256: str | None = None,
) -> Any:
    support = support_override or support_request()
    admissions: list[Any] = []
    real_preflight = assembly._preflight

    def admission(request: Any, strategy: Any, *, placement_authority: Any = None) -> Any:
        admissions.append(request.reviewed_plan.plan)
        if request.capabilities is None:
            return real_preflight(request, strategy, placement_authority=placement_authority)
        if refuse_admission:
            return assembly._SupportFailure(SupportStatus.UNSUPPORTED, "placement_not_permitted")
        return None

    # Labelled approval double. Other A3 tests exercise the real F4 registry gate.
    monkeypatch.setattr(assembly, "_preflight", admission)
    original_edit_request = assembly._edit_request

    def strict_edit_request(*args: Any, **kwargs: Any) -> Any:
        try:
            return original_edit_request(*args, **kwargs)
        except ValueError as error:
            raise AssertionError(
                f"synthetic pass fixture must produce a valid request: {error}"
            ) from error

    monkeypatch.setattr(assembly, "_edit_request", strict_edit_request)
    editor, visual = editor or EditorDouble(), visual or VisualDouble()
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION

    strategy = replace(_strategy(), max_image_pixels=64) if composite else NATIVE_ONLY_PRESERVATION
    # Test-only explicit mode: "gate" reproduces the always-gated outside-support check
    # these leakage assertions were written against. The composite final keeps its own
    # zero-tolerance gate; native-only and composite routes stay distinct.
    profile = TechnicalVerificationProfile(
        preservation_metric=None,
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        max_candidate_bytes=1 << 20,
        max_image_pixels=64,
        preservation=strategy,
        outside_support_mode="gate",
    )
    route = CorrectionEditorRoute(
        capabilities=support.capabilities,
        editor=editor,
        technical_profile=profile,
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=True,
    )
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda _: route,
        text_plan_sha256=text_plan_sha256,
        host_contact_base_fraction=None,
    )
    references = references_override or _references(
        mode="off",
        knowledge=None,
        multipass={
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": pass_timeout_seconds,
        },
    )
    resolved: Any = SimpleNamespace(
        settings=SimpleNamespace(
            # Test-only: no ``edit_batching`` block (the default) keeps the legacy multipass path.
            correction=SimpleNamespace(
                references=references,
                review=SimpleNamespace(automatic_add=automatic_add),
                edit_batching=edit_batching,
                preservation={
                    "route": SimpleNamespace(
                        strategy="deterministic_composite" if composite else "native_only"
                    )
                },
            ),
            execution=SimpleNamespace(max_edit_rounds=edit_rounds),
        )
    )
    authorization: Any = SimpleNamespace(
        authorization_id="authorization",
        job_id=support.job_id,
        actor_id="test-reviewer",
        support_request=support,
    )

    class ArtifactStoreDouble:
        """Test-owned in-memory artifact recording, not a durable service claim."""

        def __init__(self) -> None:
            self.records: list[Any] = []
            self.bound = False
            self.remaining: int | None = None  # None once bound: an unlimited allowance
            self.extra_spent = 0
            self.claims: set[str] = set()

        def bind_multipass_vlm_budget(self, job_id: str, *, extra_calls: int | None) -> None:
            if not self.bound:
                self.bound, self.remaining = True, extra_calls

        def claim_multipass_vlm_call(self, job_id: str, call_id: str) -> None:
            assert self.bound
            if call_id in self.claims:
                if self.remaining is not None:
                    if self.remaining == 0:
                        raise TimeoutError("multipass shared VLM budget exhausted")
                    self.remaining -= 1
                self.extra_spent += 1
            self.claims.add(call_id)

        def add_artifact(self, job_id: Any, kind: Any, media_type: Any, data: Any) -> Any:
            self.records.append((job_id, kind, media_type, data))
            return SimpleNamespace(artifact_id=hashlib.sha256(data).hexdigest()), True

    registry: Any = registry_override or SimpleNamespace(
        resolve_placement=lambda *args, **kwargs: None, store=ArtifactStoreDouble()
    )
    editor.artifact_store = registry.store
    sources: list[Any] = []
    cancellation = [False]

    def select_source(source: bytes, deadline: float) -> None:
        sources.append(hashlib.sha256(source).hexdigest())
        if cancel_at_second and len(sources) == 2:
            cancellation[0] = True
        if on_select_source is not None:
            on_select_source(deadline)

    result = run_reference_passes(
        composer=composer,
        registry=registry,
        authorization=authorization,
        resolved=resolved,
        support=support,
        service_id="route",
        visual=visual,
        deadline_monotonic=time.monotonic() + deadline_seconds,
        cancelled=lambda: cancellation[0],
        select_transport_source=select_source,
    )
    assert result is not None or allow_single
    return result, editor, visual, admissions, sources


def test_multipass_text_obligations_reach_the_exact_verified_final(monkeypatch: Any) -> None:
    digest = "a" * 64
    result, editor, _, _, _ = execute(monkeypatch, text_plan_sha256=digest)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(editor.requests) == 2 and result.multipass_whole_verified
    plan = FrozenTextPlan(
        (
            ScopedText(TextExpectation("present", "OPEN"), ("q1",), None, False, True),
            ScopedText(TextExpectation("present", "EXIT"), ("q2",), None, False, True),
        ),
        digest,
        "text_scope_unverified",
    )
    receipt = result.text_scope
    candidate = result.final_candidate
    assert receipt is not None and candidate is not None
    bound = receipt.bind(
        plan,
        source_sha256=SOURCE_SHA,
        candidate=candidate.data,
        candidate_sha256=candidate.descriptor.sha256,
    )
    assert bound.problem is None
    assert tuple(item.region for item in bound.obligations) == ((0, 0, 3, 3), (5, 5, 8, 8))
    assert result.multipass[0].text_scope.regions == {"q1": (0, 0, 3, 3)}
    assert result.multipass[1].text_scope.regions == {"q2": (5, 5, 8, 8)}
    reads = TextReads(
        candidate.descriptor.sha256,
        (8, 8),
        (TextRead("local-reader", (TextMark("EXIT", (5, 5, 7, 7)),)),),
    )
    # A final OCR reply must still account for the text obligation from the first pass.
    evidence = judge_candidate_text(bound, reads, candidate_sha256=reads.sha256, quorum=1)
    assert evidence.outcome is TextOutcome.UNVERIFIED
    both = replace(
        reads,
        rows=(TextRead("local-reader", (TextMark("OPEN", (0, 0, 2, 2)), *reads.rows[0].marks)),),
    )
    evidence = judge_candidate_text(bound, both, candidate_sha256=reads.sha256, quorum=1)
    assert evidence.outcome is TextOutcome.PASSED
    assert (
        receipt.bind(
            plan,
            source_sha256=SOURCE_SHA,
            candidate=candidate.data + b"tamper",
            candidate_sha256=candidate.descriptor.sha256,
        )
        is plan
    )


def test_two_object_chain_original_preservation_raw_provenance_and_whole_verification(
    monkeypatch: Any,
) -> None:
    result, editor, visual, admissions, sources = execute(monkeypatch)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, (
        result.reason_codes,
        visual.errors,
    )
    assert len(editor.requests) == len(result.multipass) == 2
    assert all(len(plan.edits) == 2 for plan in admissions)
    assert editor.requests[0].source.descriptor.sha256 == SOURCE_SHA
    assert (
        editor.requests[1].source.descriptor.sha256
        == result.multipass[0].final_candidate.descriptor.sha256
    )
    assert sources[:2] == [SOURCE_SHA, result.multipass[0].final_candidate.descriptor.sha256]
    assert [[item.reference_id for item in request.references] for request in editor.requests] == [
        ["ref1"],
        ["ref2"],
    ]
    assert len(visual.calls) == 3 and all(source == SOURCE_SHA for source, _ in visual.calls)
    assert visual.whole_reference_ids == ("ref1", "ref2")
    assert result.multipass_whole_verified and len(result.multipass_final_verifications) == 2
    for item in result.multipass:
        assert item.technical_report.source_sha256 == SOURCE_SHA
        assert (
            item.editor_result.provenance.source_sha256
            == item.compiled_instruction.images[0].descriptor.sha256
        )
    with (
        Image.open(io.BytesIO(SOURCE)) as source,
        Image.open(io.BytesIO(result.final_candidate.data)) as final,
    ):
        assert source.getpixel((4, 0)) == final.getpixel((4, 0))
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    tampered = result.multipass[1].model_copy(
        update={
            "technical_report": result.multipass[1].technical_report.model_copy(
                update={"source_sha256": "e" * 64}
            )
        }
    )
    with pytest.raises(ValueError, match="preservation source differs"):
        CorrectionPipelineResult(**(fields | {"multipass": (result.multipass[0], tampered)}))


@pytest.mark.parametrize("composite", [True, False])
def test_original_preservation_detects_or_reconstitutes_raw_background_drift(
    monkeypatch: Any, composite: Any
) -> None:
    result, editor, _, _, _ = execute(
        monkeypatch, editor=EditorDouble(drift=True), composite=composite
    )
    if composite:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
        assert (
            result.multipass[0].editor_result.candidate.data
            != result.multipass[0].composite.final.data
        )
    else:
        assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
        assert len(editor.requests) == 1
        assert "technical_candidate_rejected" in result.reason_codes
        assert any(
            check.check_id.value == "outside_support_changes" and check.status.value == "failed"
            for check in result.technical_report.checks
        )
        assert "technical_verifier_failed" not in result.reason_codes


def _two_reference_route() -> Any:
    support = support_request()
    assert support.capabilities is not None
    capabilities = support.capabilities.model_copy(
        update={"max_reference_images": 2, "reference_support": ReferenceSupport.MULTIPLE}
    )
    return replace(support, capabilities=capabilities)


def _automatic_add(mode: str, *, enabled: bool = True) -> Any:
    return SimpleNamespace(enabled=enabled, multi_kind_mode=mode)


@pytest.mark.parametrize(
    "automatic_add",
    [None, _automatic_add("one_pass"), _automatic_add("sequential", enabled=False)],
)
def test_fitting_references_keep_one_edit_unless_sequential_add(
    monkeypatch: Any, automatic_add: Any
) -> None:
    result, editor, *_ = execute(
        monkeypatch,
        support_override=_two_reference_route(),
        automatic_add=automatic_add,
        allow_single=True,
    )
    assert result is None and not editor.requests


def test_sequential_add_runs_one_object_pass_per_kind_and_verifies_the_whole(
    monkeypatch: Any,
) -> None:
    """Decision 282b sequential mode: object passes although every reference fits one call."""

    result, editor, visual, admissions, _ = execute(
        monkeypatch,
        support_override=_two_reference_route(),
        automatic_add=_automatic_add("sequential"),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == len(result.multipass) == 2
    assert all(len(plan.edits) == 2 for plan in admissions)
    assert result.multipass_whole_verified and len(visual.calls) == 3


def _with_user_references(count: int = 1, *, route: Any = None, required: bool = True) -> Any:
    items = []
    for index in range(count):
        data = _png((7 + 10 * index, 8, 9))
        items.append(
            UserSuppliedReference(
                sha256=hashlib.sha256(data).hexdigest(),
                media_type="image/png",
                subject="red coat",
                data=data,
                required=required,
            )
        )
    return replace(route or _two_reference_route(), user_references=tuple(items))


def _with_user_reference() -> Any:
    return _with_user_references(1)


def pass_reports(editor: Any) -> list[dict[str, Any]]:
    return [
        json.loads(row[3])
        for row in editor.artifact_store.records
        if row[1].value == "final_report" and b"multipass-pass-v1" in row[3]
    ]


def test_a_two_pass_edit_sends_the_user_reference_in_both_passes_first(
    monkeypatch: Any,
) -> None:
    # Decision 506 (E1c C10): the job's user reference is bound to the whole job, so every pass
    # sends it first; the plan references fill what is left of the route's reference cap.
    support = _with_user_reference()
    user_id = support.user_references[0].reference_id
    result, editor, visual, *_ = execute(
        monkeypatch, support_override=support, automatic_add=_automatic_add("sequential")
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert [[item.reference_id for item in request.references] for request in editor.requests] == [
        [user_id, "ref1"],
        [user_id, "ref2"],
    ]
    assert editor.requests[0].references[0].role.value == "illustration"
    # The whole-request check sees the user reference once, then each plan reference.
    assert visual.whole_reference_ids == (user_id, "ref1", "ref2")
    assert result.multipass_whole_verified
    documents = [item for item in pass_reports(editor) if item["phase"] in {"pass", "whole"}]
    assert {item["phase"] for item in documents} == {"pass", "whole"}
    assert all(item["user_reference_ids"] == [user_id] for item in documents)


def test_the_whole_check_binds_a_shared_user_reference_to_every_pass_it_guided(
    monkeypatch: Any,
) -> None:
    # Review 1 F2: the dedupe by reference id merges the requirement and edit ids of each pass
    # (stable order) instead of keeping the last pass's; a plan reference keeps its one pass.
    support = _with_user_reference()
    user_id = support.user_references[0].reference_id
    result, editor, visual, *_ = execute(
        monkeypatch, support_override=support, automatic_add=_automatic_add("sequential")
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    first, second = (request.edits for request in editor.requests)
    scopes = visual.whole_reference_scopes
    assert scopes[user_id][0] == ("q1", "q2")
    assert scopes[user_id][1] == (first[0].edit_id, second[0].edit_id)
    assert scopes["ref1"][0] == ("q1",) and scopes["ref2"][0] == ("q2",)
    assert result.multipass_whole_verified


def test_merging_references_keeps_first_seen_order_and_a_lone_binding_unchanged() -> None:
    from image_correction.reference_pass_execution import _merged_references

    class Binding:
        def __init__(self, reference_id: str, **ids: tuple[str, ...]) -> None:
            self.reference_id = reference_id
            self.requirement_ids = ids.get("requirement_ids", ())
            self.edit_ids = ids.get("edit_ids", ())
            self.region_ids = ids.get("region_ids", ())

        def model_copy(self, *, update: dict[str, Any]) -> Binding:
            copy = Binding(self.reference_id)
            copy.__dict__.update(self.__dict__ | update)
            return copy

    a = Binding("a", requirement_ids=("q2", "q1"), edit_ids=("e1",), region_ids=("r1",))
    b = Binding("b", requirement_ids=("q3",), edit_ids=("e2",))
    again = Binding("a", requirement_ids=("q1", "q4"), edit_ids=("e2",), region_ids=("r1", "r2"))
    merged = _merged_references(cast(Any, [a, b, again]))
    assert [item.reference_id for item in merged] == ["a", "b"]
    assert merged[0].requirement_ids == ("q2", "q1", "q4")
    assert merged[0].edit_ids == ("e1", "e2") and merged[0].region_ids == ("r1", "r2")
    assert merged[1] is b


def test_the_user_reference_never_binds_to_a_requirement_in_a_pass(monkeypatch: Any) -> None:
    support = _with_user_reference()
    user_id = support.user_references[0].reference_id
    result, editor, *_ = execute(
        monkeypatch, support_override=support, automatic_add=_automatic_add("sequential")
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    for request in editor.requests:
        assert user_id not in {value for edit in request.edits for value in edit.requirement_ids}
        assert all(
            edit.reference_ids[0] == user_id and edit.reference_ids.count(user_id) == 1
            for edit in request.edits
        )


def test_user_references_that_fill_the_route_refuse_the_chain_labelled_before_any_call(
    monkeypatch: Any,
) -> None:
    # Two user references on a one-reference route cannot share any pass with a plan reference.
    route = _two_reference_route()
    single = route.capabilities.model_copy(
        update={"max_reference_images": 1, "reference_support": ReferenceSupport.SINGLE}
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=_with_user_references(2, route=replace(route, capabilities=single)),
        automatic_add=_automatic_add("sequential"),
    )
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == (USER_REFERENCES_OVER_REFERENCE_LIMIT,)
    assert not editor.requests


def test_user_references_that_leave_no_slot_for_a_plan_reference_refuse_labelled(
    monkeypatch: Any,
) -> None:
    # One user reference on a one-reference route fits, but no pass can add its plan reference.
    route = _two_reference_route()
    single = route.capabilities.model_copy(
        update={"max_reference_images": 1, "reference_support": ReferenceSupport.SINGLE}
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=_with_user_references(1, route=replace(route, capabilities=single)),
        automatic_add=_automatic_add("sequential"),
    )
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("multipass_route_has_no_reference_capacity",)
    assert not editor.requests


def test_an_editor_that_takes_no_references_refuses_the_chain_and_sends_none(
    monkeypatch: Any,
) -> None:
    route = _two_reference_route()
    none = route.capabilities.model_copy(
        update={"max_reference_images": 0, "reference_support": ReferenceSupport.NONE}
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=_with_user_references(1, route=replace(route, capabilities=none)),
        automatic_add=_automatic_add("sequential"),
    )
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("references_unsupported",)
    assert not editor.requests


def test_the_multi_pass_refusal_of_user_references_is_gone() -> None:
    import pathlib

    import image_correction
    import image_correction.user_supplied_references as module

    assert not hasattr(module, "USER_REFERENCES_WITH_PASSES_UNSUPPORTED")
    root = pathlib.Path(image_correction.__file__).parent
    assert not [
        path.name
        for path in root.glob("*.py")
        if "user_references_with_reference_passes_unsupported" in path.read_text(encoding="utf-8")
    ]


def test_a_user_reference_that_fits_beside_the_plan_references_keeps_one_request(
    monkeypatch: Any,
) -> None:
    # A three-slot route holds the user reference and both plan references in one request.
    route = _two_reference_route()
    three = route.capabilities.model_copy(update={"max_reference_images": 3})
    result, editor, *_ = execute(
        monkeypatch,
        support_override=_with_user_references(1, route=replace(route, capabilities=three)),
        allow_single=True,
    )
    assert result is None and not editor.requests


def test_a_user_reference_that_takes_a_slot_the_plan_references_need_forces_passes(
    monkeypatch: Any,
) -> None:
    # On the two-slot route the user reference leaves one slot, so the two plan references no
    # longer fit one request and the chain runs (the single-pass path would refuse the limit).
    result, editor, *_ = execute(monkeypatch, support_override=_with_user_reference())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 2


def test_sequential_add_refuses_a_plan_with_a_non_add_edit(monkeypatch: Any) -> None:
    support = _two_reference_route()
    payload = support.reviewed_plan.plan.model_dump(mode="json")
    assert {edit["operation"] for edit in payload["edits"]} == {"add"}
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                review=SimpleNamespace(automatic_add=_automatic_add("sequential"))
            )
        )
    )
    plan = support.reviewed_plan.plan
    assert _sequential_add(cast(Any, resolved), plan)
    relation = plan.model_copy(
        update={
            "edits": (
                plan.edits[0].model_copy(update={"operation": EditOperationKind.RELATION}),
                plan.edits[1],
            )
        }
    )
    assert not _sequential_add(cast(Any, resolved), relation)
    assert not _sequential_add(
        cast(Any, resolved), plan.model_copy(update={"edits": plan.edits[:1]})
    )
    no_correction = SimpleNamespace(settings=SimpleNamespace(correction=None))
    assert not _sequential_add(cast(Any, no_correction), plan)


def test_unverifiable_intermediate_halts_chain(monkeypatch: Any) -> None:
    result, editor, _, _, _ = execute(monkeypatch, visual=VisualDouble(unknown=True))
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS and len(editor.requests) == 1
    assert not result.multipass_whole_verified
    assert result.final_candidate is not None
    assert "multipass_partial_candidate" in result.reason_codes


def test_middle_timeout_never_returns_completed_partial_edit(monkeypatch: Any) -> None:
    result, editor, _, _, _ = execute(monkeypatch, editor=EditorDouble(fail_second=True))
    assert result.status is PipelineStatus.TIMED_OUT and len(editor.requests) == 2
    assert len(result.multipass) == 2 and not result.multipass_whole_verified
    assert any(row[1].value == "raw_candidate" for row in editor.artifact_store.records)
    assert any(row[1].value == "final_report" for row in editor.artifact_store.records)


def test_partial_chain_reports_each_actual_dispatch_once(monkeypatch: Any) -> None:
    class RecordingEditor(EditorDouble):
        def __call__(self, request: Any, instruction: Any) -> Any:
            observe_edit_dispatch(
                request.references, source_sha256=request.source.descriptor.sha256
            )
            return super().__call__(request, instruction)

    result, editor, _, _, _ = execute(monkeypatch, editor=RecordingEditor(fail_second=True))
    assert len(editor.requests) == len(result.multipass) == 2
    summary = _result_summary(result, composite_artifact_id=None)
    payload = cast(dict[str, Any], summary["reference_payload"])
    assert payload["dispatches"] == 2
    assert payload["sent"] == 0 and payload["user_sent"] == 2
    receipts = cast(list[dict[str, Any]], summary["reference_dispatch_receipts"])
    assert len({item["event_id"] for item in receipts}) == 2
    assert {receipt["source_sha256"] for receipt in receipts} == {
        request.source.descriptor.sha256 for request in editor.requests
    }
    for receipt in receipts:
        assert "source_original_sha256" in receipt
        assert all("original_sha256" in row for row in receipt["user"])
    passes = cast(list[dict[str, Any]], summary["multipass"])
    assert [row["reference_payload"]["dispatches"] for row in passes] == [1, 1]


@pytest.mark.parametrize(("target_pass", "remaining"), [(1, 0.0), (2, -1.0), (1, 0.25), (1, 5.0)])
def test_pass_support_budget_is_checked_after_source_selection(
    monkeypatch: pytest.MonkeyPatch, target_pass: int, remaining: float
) -> None:
    clock = SimpleNamespace(monotonic=time.monotonic)
    monkeypatch.setattr(reference_execution, "time", clock)
    selected_deadlines: list[float] = []
    prepared_timeouts: list[float] = []
    prepare = reference_execution.prepare_auto_reference_support

    def select_source(deadline: float) -> None:
        selected_deadlines.append(deadline)
        if len(selected_deadlines) == target_pass:
            clock.monotonic = lambda: deadline - remaining

    def record_support(**kwargs: Any) -> Any:
        prepared_timeouts.append(kwargs["support"].sam_timeout_seconds)
        clock.monotonic = time.monotonic
        return prepare(**kwargs)

    monkeypatch.setattr(reference_execution, "prepare_auto_reference_support", record_support)
    support = replace(support_request(), sam_timeout_seconds=2.0)
    result, editor, visual, _, _ = execute(
        monkeypatch, support_override=support, on_select_source=select_source
    )
    if remaining > 0:
        assert prepared_timeouts == [min(support.sam_timeout_seconds, remaining), 2.0]
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    else:
        assert len(selected_deadlines) == target_pass
        assert (
            len(prepared_timeouts) == len(editor.requests) == len(visual.calls) == target_pass - 1
        )
        reasons = ("multipass_deadline_budget_unavailable",)
        if target_pass == 1:
            assert result.status is PipelineStatus.UNSUPPORTED
            assert result.reason_codes == reasons
            assert not result.multipass and result.final_candidate is None
        else:
            assert result.status is PipelineStatus.TIMED_OUT
            assert result.reason_codes == (*reasons, "multipass_partial_candidate")
            (completed_pass,) = result.multipass
            assert result.final_candidate == completed_pass.final_candidate
        assert not result.multipass_whole_verified


def test_cancellation_between_passes_stops_before_second_editor(monkeypatch: Any) -> None:
    result, editor, _, _, _ = execute(monkeypatch, cancel_at_second=True)
    assert result.status is PipelineStatus.CANCELLED and len(editor.requests) == 1
    assert not result.multipass_whole_verified


def test_intermediate_source_hash_tamper_fails_closed(monkeypatch: Any) -> None:
    result, _, _, _, _ = execute(monkeypatch)
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    compiled = result.multipass[1].compiled_instruction
    first = compiled.images[0]
    wrong_image = first.descriptor.model_copy(update={"sha256": "f" * 64})
    wrong_first = replace(first, descriptor=wrong_image)
    wrong = replace(compiled, images=(wrong_first, *compiled.images[1:]))
    tampered = result.multipass[1].model_copy(update={"compiled_instruction": wrong})
    with pytest.raises(ValueError, match="source chain differs"):
        CorrectionPipelineResult(**(fields | {"multipass": (result.multipass[0], tampered)}))


@pytest.mark.parametrize("kind,text", [("count", "Exactly one cup."), ("negative", "No rug.")])
def test_whole_request_rechecks_quantity_and_negation(
    monkeypatch: Any, kind: str, text: str
) -> None:
    support = support_request()
    original = support.reviewed_plan.plan
    global_requirement = original.requirements[0].model_copy(
        update={
            "id": "q-global",
            "kind": original.requirements[0].kind.__class__(kind),
            "text": text,
            "depends_on": (),
            "status": original.requirements[0].status.__class__("satisfied"),
            "observation_type": original.requirements[0].observation_type.__class__("visible"),
        }
    )
    plan = original.model_copy(
        update={"requirements": (*original.requirements, global_requirement)}
    )
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=support.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(plan)}
        ),
    )
    assert support.evidence is not None
    support = replace(
        support,
        reviewed_plan=replay,
        evidence=replace(support.evidence, plan_sha256=replay.provenance.plan_sha256),
    )

    class WholeViolationDouble(VisualDouble):
        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            result = super().__call__(*args, **kwargs)
            checks = tuple(
                check.model_copy(update={"status": check.status.__class__("violated")})
                if check.requirement_id == "q-global"
                and kwargs.get("verification_suffix", "").startswith("whole")
                else check.model_copy(update={"status": check.status.__class__("satisfied")})
                if check.requirement_id == "q-global"
                and check.requirement_id not in kwargs.get("pending_requirement_ids", ())
                else check
                for check in result.payload.checks
            )
            return result.model_copy(
                update={"payload": result.payload.model_copy(update={"checks": checks})}
            )

    result, editor, _, _, _ = execute(
        monkeypatch, visual=WholeViolationDouble(), support_override=support
    )
    assert len(editor.requests) == 2 and result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert "mandatory_requirement_failed" in result.reason_codes


def test_final_whole_request_identity_count_negation_failure_never_passes(monkeypatch: Any) -> None:
    result, _, visual, _, _ = execute(monkeypatch, visual=VisualDouble(fail_whole=True))
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(result.multipass) == 2 and len(visual.calls) == 3
    assert not result.multipass_whole_verified


def test_full_plan_admission_refusal_stops_before_any_editor(monkeypatch: Any) -> None:
    result, editor, _, admissions, _ = execute(monkeypatch, refuse_admission=True)
    assert result.status is PipelineStatus.UNSUPPORTED and not editor.requests
    assert len(admissions) == 1 and len(admissions[0].edits) == 2


def test_same_canvas_and_encoded_hash_are_required_for_next_source() -> None:
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.reference_multipass import retarget_pass_source
    from image_correction.support_assembly import (
        _source_payload,
        assemble_correction_pipeline_input,
    )
    from tests.unit.test_support_assembly import SamExecutor, _approved, _mask

    request = _approved(_request(), SamExecutor((_mask((1, 1, 5, 6)),)))
    work = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        sam_executor=SamExecutor((_mask((1, 1, 5, 6)),)),
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is not None
    source = _source_payload(request)
    bad_geometry = source.model_copy(
        update={
            "descriptor": source.descriptor.model_copy(
                update={"size": source.descriptor.size.model_copy(update={"width": 7})}
            )
        }
    )
    with pytest.raises(ValueError, match="geometry_changed"):
        retarget_pass_source(work.edit_request, bad_geometry)
    bad_hash = source.model_copy(update={"data": _png((0, 0, 0))})
    with pytest.raises(ValueError, match="descriptor"):
        retarget_pass_source(work.edit_request, bad_hash)


def test_later_pass_rechecks_real_reference_horizon_and_lease_material(tmp_path: Any) -> None:
    from datetime import timedelta

    from image_correction.correction_jobs import AutoReferenceRevokedError
    from image_correction.reference_multipass import ReferencePass
    from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support

    original_support = _support()
    stored = Stored(tmp_path, original_support)
    support, first = _prepare(stored, original_support, _resolved())
    assert first is not None and first.bindings
    scope = ReferencePass(
        "q1", tuple(edit.id for edit in support.reviewed_plan.plan.edits), tuple(first.images), ()
    )
    scoped, second = _prepare(stored, original_support, _resolved(), reference_pass=scope)
    assert second is not None and second.use is not first.use
    assert scoped.auto_reference_use is second.use
    expiry = stored.built.bundle.expires_at
    stored.registry._now = lambda: expiry - timedelta(seconds=30)
    try:
        _, expired = _prepare(stored, original_support, _resolved(), reference_pass=scope)
    except AutoReferenceRevokedError:
        return
    assert expired is not None and not expired.bindings
    assert all(
        item.outcome == "dropped_bundle_ttl_insufficient" for item in expired.overlay.allocations
    )


def test_whole_verification_admits_same_authority_carriers_without_expanding_editor_scope(
    tmp_path: Any,
) -> None:
    from image_correction.correction_jobs import AutoReferenceRevokedError
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.reference_multipass import ReferencePass
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support

    support = _support()
    stored = Stored(tmp_path, support)
    _, full = _prepare(stored, support, _resolved())
    ids = tuple(full.images)
    edit_ids = tuple(edit.id for edit in support.reviewed_plan.plan.edits)
    first_support, first = _prepare(
        stored, support, _resolved(), reference_pass=ReferencePass("q1", edit_ids, (ids[0],), ())
    )
    _, second = _prepare(
        stored, support, _resolved(), reference_pass=ReferencePass("q1", edit_ids, (ids[1],), ())
    )
    second_image = second.images[ids[1]].image
    with pytest.raises(AutoReferenceRevokedError, match="outside the allocation"):
        stored.registry.validate_auto_reference_image(first.use, second_image)
    stored.registry.bind_auto_reference_whole_verification(first.use, (first, second))
    stored.registry.validate_auto_reference_image(first.use, second_image)
    work = assemble_correction_pipeline_input(
        first_support,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is not None
    stored.registry.validate_auto_reference_request(first.use, work.edit_request)
    other_reference = work.edit_request.references[0].model_copy(
        update={"reference_id": ids[1], "image": second_image}
    )
    changed = work.edit_request.model_copy(update={"references": (other_reference,)})
    with pytest.raises(AutoReferenceRevokedError, match="scope differs"):
        stored.registry.validate_auto_reference_request(first.use, changed)


@pytest.mark.parametrize("timeout,expected", [(0.25, 0.25), (9.0, 5.0)])
def test_sync_inline_vlm_timeout_override_is_bounded(
    tmp_path: Any, timeout: float, expected: float
) -> None:
    from image_correction.qwen_client import InlineImageAttachment, QwenClient
    from tests.config_factories import TestQwenClientConfig
    from tests.unit.test_qwen_client import FakeTransport, _response

    transport = FakeTransport([_response('{"ok":true}')])
    image = InlineImageAttachment("SOURCE", "source-1", SOURCE_SHA, "image/png", 8, 8, SOURCE)
    with QwenClient(
        project_root=tmp_path,
        config=TestQwenClientConfig(
            base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local", timeout_seconds=5.0
        ),
        transport=transport,
    ) as client:
        client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(image,),
            owner_run_id="pass-test",
            stage="verify",
            response_schema={"type": "object"},
            timeout_seconds=timeout,
        )
    assert transport.calls[0]["timeout_seconds"] == expected and transport.closed


@pytest.mark.parametrize("timeout", [True, 0.0, -1.0, float("inf"), float("nan")])
def test_invalid_inline_vlm_timeout_refuses_before_transport(tmp_path: Any, timeout: Any) -> None:
    from image_correction.qwen_client import InlineImageAttachment, QwenClient
    from tests.config_factories import TestQwenClientConfig
    from tests.unit.test_qwen_client import FakeTransport

    transport = FakeTransport()
    image = InlineImageAttachment("SOURCE", "source-1", SOURCE_SHA, "image/png", 8, 8, SOURCE)
    with (
        QwenClient(
            project_root=tmp_path,
            config=TestQwenClientConfig(
                base_url="http://127.0.0.1:8080/v1",
                expected_model="qwen-local",
                timeout_seconds=5.0,
            ),
            transport=transport,
        ) as client,
        pytest.raises(ValueError, match="timeout"),
    ):
        client.request_inline_completion(
            system_text="Return JSON.",
            user_text="Inspect SOURCE.",
            images=(image,),
            owner_run_id="pass-test",
            stage="verify",
            response_schema={"type": "object"},
            timeout_seconds=timeout,
        )
    assert not transport.calls and transport.closed


@pytest.mark.parametrize("failed_calls", [False, True])
def test_enabled_stage_binds_remaining_extra_budget_including_failed_calls(
    tmp_path: Any, failed_calls: bool
) -> None:
    from tests.unit.auto_reference_doubles import ScriptedJudge
    from tests.unit.test_auto_reference_stage import Harness, _ledger, _run, _source

    original, ledger = _ledger()
    references = _references(
        multipass={
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 1.0,
        }
    )
    judge = ScriptedJudge(default="mismatch", fail=failed_calls)
    harness = Harness(tmp_path, ledger, settings=references, judge=judge)
    evidence = _run(harness, ledger, original, _source(tmp_path)).evidence
    assert judge.calls
    assert evidence.execution_extra_vlm_calls_remaining == max(0, 1 - max(0, len(judge.calls) - 1))


@pytest.mark.parametrize("failed_calls", [False, True])
def test_an_unlimited_policy_records_the_marker_and_still_spends_calls(
    tmp_path: Any, failed_calls: bool
) -> None:
    from image_correction.contracts import CorrectionPolicy
    from tests.unit.auto_reference_doubles import ScriptedJudge
    from tests.unit.test_auto_reference_stage import Harness, _ledger, _request, _run, _source

    original, ledger = _ledger()
    references = _references(
        multipass={
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 1.0,
        }
    )
    judge = ScriptedJudge(default="mismatch", fail=failed_calls)
    harness = Harness(tmp_path, ledger, settings=references, judge=judge)
    request = _request(policy=CorrectionPolicy(extra_vlm_calls_unlimited=True))
    evidence = _run(harness, ledger, original, _source(tmp_path), request=request).evidence
    # Decision 457: no remainder exists, so the marker is bound; the audit still ran, counted.
    assert judge.calls
    assert evidence.execution_extra_vlm_calls_remaining is None
    assert evidence.execution_extra_vlm_calls_unlimited is True
    assert evidence.audit_calls == len(evidence.audit_response_sha256s)


def test_an_unresolved_policy_is_refused_by_the_stage_and_never_audits(tmp_path: Any) -> None:
    from image_correction.contracts import EXTRA_VLM_CALLS_UNRESOLVED, CorrectionPolicy
    from tests.unit.auto_reference_doubles import ScriptedJudge
    from tests.unit.test_auto_reference_stage import Harness, _ledger, _request, _run, _source

    original, ledger = _ledger()
    references = _references(
        multipass={
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 1.0,
        }
    )
    judge = ScriptedJudge(default="mismatch")
    harness = Harness(tmp_path, ledger, settings=references, judge=judge)
    request = _request(policy=CorrectionPolicy())
    evidence = _run(harness, ledger, original, _source(tmp_path), request=request).evidence
    # No optional call, and no remainder or marker: the pass execution then refuses it too.
    assert not judge.calls
    assert evidence.retrieval_failure == EXTRA_VLM_CALLS_UNRESOLVED
    assert evidence.execution_extra_vlm_calls_remaining is None
    assert evidence.execution_extra_vlm_calls_unlimited is False


def test_a_spent_pass_window_never_yields_a_whole_verification(monkeypatch: Any) -> None:
    # The pass window is a real-clock bound: an editor that outlasts it (a lower bound, so a
    # slower runner only widens the margin) stops the chain before any whole verification.
    # This is why the other tests set a window no runner can exhaust instead of a short one.
    class SlowEditor(EditorDouble):
        def __call__(self, request: Any, instruction: Any) -> Any:
            time.sleep(0.4)
            return super().__call__(request, instruction)

    result, *_ = execute(
        monkeypatch, editor=SlowEditor(), pass_timeout_seconds=0.1, allow_single=True
    )
    assert result is not None
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert not result.multipass_final_verifications and not result.multipass_whole_verified


def test_whole_reference_hash_tamper_fails_closed(monkeypatch: Any) -> None:
    result, *_ = execute(monkeypatch)
    assert result.multipass_final_verifications, result.reason_codes
    checked = result.multipass_final_verifications[0]
    manifest = checked.multipass_verification_reference_inputs
    tampered = checked.model_copy(
        update={
            "multipass_verification_reference_inputs": (
                manifest[0].model_copy(update={"sha256": "e" * 64}),
                *manifest[1:],
            )
        }
    )
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields["multipass_final_verifications"] = (
        tampered,
        *result.multipass_final_verifications[1:],
    )
    with pytest.raises(ValueError, match="whole verification"):
        CorrectionPipelineResult(**fields)
