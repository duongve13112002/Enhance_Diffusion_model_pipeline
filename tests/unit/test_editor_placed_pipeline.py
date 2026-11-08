"""R3-ADD-EDITOR-PLACED (decisions 289a, 291a): one pipeline pass of an editor-placed ADD.

Requirements: R-193, R-050 (no false pass), R-218. Pre-mortem rows 1.5, 6.2, 6.3. The input
is assembled by the real support assembly; the editor, the visual verifier and the exterior
judge are labelled test doubles, and the technical verifier is the real one. None of these
tests is live editor or VLM evidence.
"""

from __future__ import annotations

import hashlib
import io
import json
from typing import Any

import pytest
from PIL import Image

from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStatus,
    SupportStatus,
    editor_placed_settled,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageRole,
    MaskTransport,
    RawCandidateProvenance,
)
from image_correction.editor_placed_exterior import EditorPlacedVerification
from image_correction.reference_multipass import ReferencePass, ReferencePassExecution
from image_correction.result_gate import EDITOR_PLACED_UNVERIFIED_REASON
from image_correction.technical_verifier import (
    TechnicalVerificationRequest,
    verify_raw_candidate,
)
from image_correction.verification_contracts import (
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)
from tests.unit.test_editor_contracts import image_payload
from tests.unit.test_editor_placed_gate import ScriptedJudge, _answer
from tests.unit.test_editor_placed_support import assemble, editor_authority, support_request
from tests.unit.test_support_assembly import SOURCE


def _candidate_png() -> bytes:
    image = Image.open(io.BytesIO(SOURCE)).convert("RGB")
    image.putpixel((4, 4), (200, 30, 30))
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


CANDIDATE = _candidate_png()


def editor_placed_work() -> CorrectionPipelineInput:
    request = support_request(MaskTransport.NONE)
    work, _ = assemble(request, editor_authority(request))
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    return work


class Doubles:
    """Labelled editor, technical and visual doubles that count their calls."""

    def __init__(self, work: CorrectionPipelineInput, *, status: str = "satisfied") -> None:
        self.work = work
        self.status = status
        self.calls: list[str] = []
        self.technical_flag: bool | None = None

    def editor(self, request: EditRequest, _instruction: object) -> EditorResult:
        self.calls.append("editor")
        candidate = image_payload("candidate-1", ImageRole.CANDIDATE, CANDIDATE)
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="provenance-1",
                request_id=request.request_id,
                capability_id=request.capabilities.capability_id,
                raw_candidate_image_id="candidate-1",
                raw_candidate_sha256=candidate.descriptor.sha256,
                raw_candidate_byte_count=len(CANDIDATE),
                raw_candidate_retained=True,
            ),
        )

    def technical(self, request: EditRequest, result: EditorResult) -> Any:
        self.calls.append("technical")
        assert result.candidate is not None
        # The real verifier; the flag defaults to the request kind (override to probe).
        flag = (
            any(item.support_kind.value == "editor_placed" for item in request.regions)
            if self.technical_flag is None
            else self.technical_flag
        )
        values: dict[str, Any] = {
            "preservation_metric": None,
            "source_bytes": request.source.data,
            "candidate_bytes": result.candidate.data,
            "expected_source_sha256": request.source.descriptor.sha256,
            "claimed_candidate_sha256": result.candidate.descriptor.sha256,
            "claimed_candidate_media_type": "image/png",
            "expected_width": 8,
            "expected_height": 8,
            "max_candidate_bytes": 100_000,
            "max_image_pixels": 64,
            "outside_support_mode": "gate",
            "pixel_change_threshold": 0,
            "editor_placed": flag,
        }
        if not flag:
            values["global_edit"] = True
        return verify_raw_candidate(TechnicalVerificationRequest.model_validate(values))

    def visual(
        self, request: EditRequest, result: EditorResult, technical: Any, **_: Any
    ) -> VerificationReport:
        self.calls.append("visual")
        assert result.candidate is not None
        payload = VerificationPayload.validate_payload(
            {
                "schema_version": "0.5",
                "stage": "verify",
                "checks": [
                    {
                        "requirement_id": item.requirement_id,
                        "status": self.status,
                        "evidence": "Injected test evidence.",
                    }
                    for item in self.work.requirements
                ],
                "preservation_checks": [
                    {
                        "preservation_id": item.preservation_id,
                        "status": "passed",
                        "evidence": "Injected test evidence.",
                    }
                    for item in self.work.preservation_goals
                ],
                "new_issues": [],
                "uncertainties": [],
                "recommendation": "accept",
            },
            context=VerificationValidationContext(
                requirements=self.work.requirements,
                preservation_goals=self.work.preservation_goals,
            ),
        )
        return VerificationReport(
            payload=payload,
            provenance=VerificationProvenance(
                independence_scope="model",
                verifier_provider_id="gemini",
                verifier_model_id="judge-model",
                planner_provider_id="qwen-requirement-planner",
                planner_model_id="qwen3.5-2b",
                evidence_source="live_service",
                prompt_revision="V06",
                prompt_sha256="a" * 64,
                source_sha256=request.source.descriptor.sha256,
                candidate_sha256=result.candidate.descriptor.sha256,
            ),
        )

    def pipeline(self, verification: EditorPlacedVerification | None) -> CorrectionPipeline:
        return CorrectionPipeline(
            editor=self.editor,
            technical_verifier=self.technical,
            visual_verifier=self.visual,
            preservation=NATIVE_ONLY_PRESERVATION,
            editor_placed=verification,
        )


def verification(policy: str, judge: ScriptedJudge | None = None) -> EditorPlacedVerification:
    return EditorPlacedVerification(
        policy=policy,  # type: ignore[arg-type]
        timeout_seconds=5.0,
        judge=judge,
    )


def test_without_a_pass_policy_the_editor_is_never_called() -> None:
    work = editor_placed_work()
    doubles = Doubles(work)
    result = doubles.pipeline(None).run(work)
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("editor_placed_policy_unavailable",)
    assert doubles.calls == []


def test_unverified_policy_ends_settled_without_an_exterior_call() -> None:
    work = editor_placed_work()
    doubles = Doubles(work)
    judge = ScriptedJudge(_answer("no_change"))
    result = doubles.pipeline(verification("unverified", judge)).run(work)
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.reason_codes == (EDITOR_PLACED_UNVERIFIED_REASON,)
    assert doubles.calls == ["editor", "technical", "visual"]
    assert judge.calls == []
    assert result.final_decision is not None
    assert result.final_decision.editor_placed_policy == "unverified"
    assert editor_placed_settled(result)
    # The reason must be the only one: an extra open item (either order, with the decision
    # agreeing) is never settled, so it cannot end through G38 (attempt 2, Opus P3).
    for reasons in (
        (EDITOR_PLACED_UNVERIFIED_REASON, "mandatory_visual_failure"),
        ("mandatory_visual_failure", EDITOR_PLACED_UNVERIFIED_REASON),
    ):
        extra = result.model_copy(
            update={
                "reason_codes": reasons,
                "final_decision": result.final_decision.model_copy(
                    update={"reason_codes": reasons}
                ),
            }
        )
        assert not editor_placed_settled(extra)


def test_visual_policy_passes_on_one_bound_no_change_reading() -> None:
    work = editor_placed_work()
    doubles = Doubles(work)
    judge = ScriptedJudge(_answer("no_change"))
    result = doubles.pipeline(verification("visual", judge)).run(work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(judge.calls) == 1
    images = judge.calls[0]["images"]
    assert [item.label for item in images] == ["SOURCE", "CANDIDATE"]
    assert result.final_decision is not None
    assert result.final_decision.editor_placed_policy == "visual"
    assert not editor_placed_settled(result)


@pytest.mark.parametrize(
    ("reply", "status", "reasons"),
    [
        (_answer("changed"), PipelineStatus.NOT_COMPLETED, ("editor_placed_exterior_changed",)),
        (
            "no_change",
            PipelineStatus.NEEDS_REVIEW,
            ("editor_placed_exterior_unverifiable", EDITOR_PLACED_UNVERIFIED_REASON),
        ),
    ],
)
def test_visual_policy_never_passes_without_a_clean_reading(
    reply: object, status: PipelineStatus, reasons: tuple[str, ...]
) -> None:
    work = editor_placed_work()
    judge = ScriptedJudge(reply)
    result = Doubles(work).pipeline(verification("visual", judge)).run(work)
    assert result.status is status
    assert result.reason_codes == reasons
    # One call, no repair (pre-mortem 6.3).
    assert len(judge.calls) == 1


def test_a_violated_requirement_never_consults_the_exterior() -> None:
    work = editor_placed_work()
    judge = ScriptedJudge(_answer("no_change"))
    result = Doubles(work, status="violated").pipeline(verification("visual", judge)).run(work)
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert judge.calls == []


def test_an_expired_deadline_never_calls_the_editor_or_the_judge() -> None:
    # Pre-mortem 6.2 at pipeline level; the judge's own deadline bound is covered in
    # test_editor_placed_gate (editor_placed_exterior_deadline_expired).
    work = editor_placed_work().model_copy(update={"deadline_monotonic": 5.0})
    doubles = Doubles(work)
    judge = ScriptedJudge(_answer("no_change"))
    pipeline = CorrectionPipeline(
        editor=doubles.editor,
        technical_verifier=doubles.technical,
        visual_verifier=doubles.visual,
        preservation=NATIVE_ONLY_PRESERVATION,
        editor_placed=verification("visual", judge),
        monotonic=lambda: 5.0,
    )
    result = pipeline.run(work)
    assert result.status is PipelineStatus.TIMED_OUT
    assert doubles.calls == [] and judge.calls == []


def test_an_unflagged_technical_report_is_a_provenance_mismatch() -> None:
    work = editor_placed_work()
    doubles = Doubles(work)
    doubles.technical_flag = False
    result = doubles.pipeline(verification("unverified")).run(work)
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("technical_provenance_mismatch",)
    assert "visual" not in doubles.calls


def test_the_exterior_request_names_the_planned_additions_as_data() -> None:
    work = editor_placed_work()
    judge = ScriptedJudge(_answer("no_change"))
    Doubles(work).pipeline(verification("visual", judge)).run(work)
    user = json.loads(judge.calls[0]["user_text"])
    assert work.edit_request is not None
    assert user["requested_additions"] == [item.description for item in work.edit_request.regions]
    assert set(user) == {"images", "request_sha256", "requested_additions"}
    # The judge reads the reviewed source, never an earlier candidate (pre-mortem 6.1).
    assert judge.calls[0]["images"][0].sha256 == hashlib.sha256(SOURCE).hexdigest()


def test_a_second_round_verifies_against_the_original_source() -> None:
    # Pre-mortem 6.1 (attempt 2, Opus P3): round 2 edits the round-1 candidate, but the
    # technical report and the exterior judgement still bind the reviewed source, so an
    # earlier round's drift cannot become the new baseline.
    work = editor_placed_work()
    plan = support_request(MaskTransport.NONE).reviewed_plan.plan
    edit = plan.edits[0]
    payload = image_payload("round-1", ImageRole.CANDIDATE, CANDIDATE)
    assert work.edit_request is not None
    previous = type(payload).model_validate(
        {
            "descriptor": payload.descriptor.model_copy(
                update={"size": work.edit_request.source.descriptor.size}
            ),
            "data": CANDIDATE,
        }
    )
    work._reference_pass = ReferencePassExecution(
        ReferencePass(edit.target_entity_ids[0], (edit.id,), (), ()),
        2,
        previous,
        frozenset(),
        (),
    )
    doubles = Doubles(work)
    sent: list[str] = []

    def editor(request: EditRequest, instruction: object) -> EditorResult:
        sent.append(request.source.descriptor.sha256)
        return Doubles.editor(doubles, request, instruction)

    doubles.editor = editor  # type: ignore[method-assign]
    judge = ScriptedJudge(_answer("no_change"))
    result = doubles.pipeline(verification("visual", judge)).run(work)
    original = hashlib.sha256(SOURCE).hexdigest()
    assert sent == [previous.descriptor.sha256] != [original]
    assert result.technical_report is not None
    assert result.technical_report.source_sha256 == original
    assert [call["images"][0].sha256 for call in judge.calls] == [original]
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
