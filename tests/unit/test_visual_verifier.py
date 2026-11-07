"""No-network tests for bounded live-Qwen and reviewed-Luna visual verification."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json

import pytest
from PIL import Image
from pydantic import ValidationError

from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.verification_contracts import VerificationEvidenceSource
from image_correction.visual_verifier import (
    ReviewedLunaReplay,
    VerificationPreservationInput,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
    VisualVerifierSettings,
    import_reviewed_luna_replay,
)


def image_bytes(color: str) -> bytes:
    image = Image.new("RGB", (5, 3), color)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def image_payload(image_id: str, role: ImageRole, color: str) -> ImagePayload:
    data = image_bytes(color)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=5, height=3),
            byte_count=len(data),
        ),
        data=data,
    )


def verification_request(*, planner_model: str = "qwen-model") -> VisualVerificationRequest:
    return VisualVerificationRequest(
        request_id="verify-1",
        original_prompt="A person wearing a cap with the approved emblem.",
        requirements=(
            VerificationRequirementInput(
                requirement_id="requirement-1",
                kind="entity",
                text="The cap has the approved emblem.",
                mandatory=True,
            ),
            VerificationRequirementInput(
                requirement_id="requirement-2",
                kind="entity",
                text="An optional hidden detail is out of scope.",
                mandatory=False,
                applicable=False,
            ),
        ),
        preservation_goals=(
            VerificationPreservationInput(
                preservation_id="preserve-1",
                text="Preserve the person's identity and background.",
                mandatory=True,
            ),
        ),
        applicable_knowledge={"standard-1": "Approved emblem geometry only."},
        region_scope_summary={"region-1": "Visible cap emblem area."},
        source=image_payload("source-image", ImageRole.SOURCE, "black"),
        candidate=image_payload("candidate-image", ImageRole.CANDIDATE, "red"),
        references=(
            VerificationReference(
                reference_id="reference-1",
                image=image_payload("reference-image", ImageRole.REFERENCE, "blue"),
                role_description="Identity evidence for the approved emblem only.",
                requirement_ids=("requirement-1",),
            ),
        ),
        planner_provider_id="qwen",
        planner_model_id=planner_model,
    )


def valid_output() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [
            {
                "requirement_id": "requirement-1",
                "status": "satisfied",
                "evidence": "The emblem is visible on the cap.",
            },
            {
                "requirement_id": "requirement-2",
                "status": "not_applicable",
                "evidence": "The frozen applicability condition is false.",
            },
        ],
        "preservation_checks": [
            {
                "preservation_id": "preserve-1",
                "status": "passed",
                "evidence": "Identity and background remain visually consistent.",
            }
        ],
        "new_issues": [],
        "uncertainties": [],
        "recommendation": "accept",
    }


class RecordingTransport:
    def __init__(self, response: object, *, delay: float = 0.0) -> None:
        self.response = response
        self.delay = delay
        self.calls: list[VisualVerifierCall] = []

    async def __call__(self, call: VisualVerifierCall) -> object:
        self.calls.append(call)
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.response


def verifier(
    transport: RecordingTransport,
    *,
    settings: VisualVerifierSettings | None = None,
) -> VisualVerifier:
    return VisualVerifier(
        ".",
        settings
        or VisualVerifierSettings(
            verifier_provider_id="local",
            timeout_seconds=90.0,
            independence_scope="model",
            protocol="full_payload_v06",
            verifier_model_id="qwen-model",
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        ),
        transport,
    )


@pytest.mark.asyncio
async def test_live_qwen_builds_exact_ordered_v06_call_without_mutating_images() -> None:
    request = verification_request()
    before = (
        request.source.data,
        request.candidate.data,
        request.references[0].image.data,
    )
    transport = RecordingTransport(valid_output())
    instance = verifier(transport)

    report = await instance.verify_live(request)

    assert report.payload.recommendation == "accept"
    assert report.provenance.evidence_source is VerificationEvidenceSource.LIVE_SERVICE
    assert report.provenance.verifier_provider_id == "local"
    assert not report.provenance.is_independent_from_planner
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert call.evidence_source == "local_live"
    assert [item.label for item in call.images] == [
        "SOURCE",
        "CANDIDATE",
        "REFERENCE:reference-1",
    ]
    assert [item.order for item in call.images] == [0, 1, 2]
    assert [item.data for item in call.images] == list(before)
    assert before == (
        request.source.data,
        request.candidate.data,
        request.references[0].image.data,
    )
    assert "visual analysis component" in call.system_text
    assert "Evaluate CANDIDATE" in call.system_text
    assert "Identity evidence for the approved emblem only." in call.user_text
    assert "requirement-1" in call.user_text and "preserve-1" in call.user_text
    assert "{{" not in call.user_text and "provenance" not in call.response_schema["properties"]
    assert call.prompt_sha256 == report.provenance.prompt_sha256
    assert call.images[0].sha256 == request.source.descriptor.sha256
    assert call.images[1].sha256 == request.candidate.descriptor.sha256
    assert request.original_prompt not in repr(call)
    assert repr(request.source.data) not in repr(call.images[0])


@pytest.mark.asyncio
async def test_different_same_provider_model_is_independent() -> None:
    request = verification_request(planner_model="planner-model")
    transport = RecordingTransport(valid_output())
    report = await verifier(transport).verify_live(request)
    assert report.provenance.is_independent_from_planner
    assert report.provenance.relation == "same_provider_different_model"
    assert report.payload.recommendation == "accept"


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["not json", [], {"stage": "verify"}])
async def test_malformed_or_missing_output_is_rejected(raw: object) -> None:
    request = verification_request()
    with pytest.raises(VisualVerifierError) as error:
        await verifier(RecordingTransport(raw)).verify_live(request)
    assert error.value.code == "visual_verifier_output_invalid"


@pytest.mark.asyncio
async def test_duplicate_json_keys_and_duplicate_or_missing_ids_are_rejected() -> None:
    request = verification_request()
    duplicate_key = '{"schema_version":"0.5","schema_version":"0.5"}'
    with pytest.raises(VisualVerifierError):
        await verifier(RecordingTransport(duplicate_key)).verify_live(request)

    duplicate_id = valid_output()
    checks = duplicate_id["checks"]  # type: ignore[index]
    duplicate_id["checks"] = [checks[0], checks[0]]
    with pytest.raises(VisualVerifierError):
        await verifier(RecordingTransport(duplicate_id)).verify_live(request)

    missing_id = valid_output()
    missing_id["preservation_checks"] = []
    with pytest.raises(VisualVerifierError):
        await verifier(RecordingTransport(missing_id)).verify_live(request)


@pytest.mark.asyncio
async def test_string_json_is_bounded_and_validated() -> None:
    request = verification_request()
    raw = json.dumps(valid_output(), separators=(",", ":"))
    report = await verifier(RecordingTransport(raw)).verify_live(request)
    assert report.payload.stage == "verify"

    small = VisualVerifierSettings(
        verifier_provider_id="local",
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="full_payload_v06",
        verifier_model_id="qwen-model",
        max_response_bytes=8,
        max_prompt_bytes=294912,
        max_images=66,
    )
    with pytest.raises(VisualVerifierError) as error:
        await verifier(RecordingTransport(raw), settings=small).verify_live(request)
    assert error.value.code == "visual_verifier_output_invalid"


@pytest.mark.asyncio
async def test_timeout_is_redacted_and_cancellation_propagates() -> None:
    request = verification_request()
    timeout_settings = VisualVerifierSettings(
        verifier_provider_id="local",
        independence_scope="model",
        protocol="full_payload_v06",
        verifier_model_id="qwen-model",
        timeout_seconds=0.01,
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
    )
    with pytest.raises(VisualVerifierError) as error:
        await verifier(
            RecordingTransport(valid_output(), delay=0.1),
            settings=timeout_settings,
        ).verify_live(request)
    assert error.value.code == "visual_verifier_timeout"

    started = asyncio.Event()

    async def waiting(_: VisualVerifierCall) -> object:
        started.set()
        await asyncio.Event().wait()
        return valid_output()

    task = asyncio.create_task(
        VisualVerifier(
            ".",
            VisualVerifierSettings(
                verifier_provider_id="local",
                timeout_seconds=90.0,
                independence_scope="model",
                protocol="full_payload_v06",
                verifier_model_id="qwen-model",
                max_response_bytes=1048576,
                max_prompt_bytes=294912,
                max_images=66,
            ),
            waiting,
        ).verify_live(request)
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_image_hash_and_header_fail_before_transport_and_no_original_byte_budget() -> None:
    request = verification_request()
    transport = RecordingTransport(valid_output())
    # The verifier holds no original-byte budget: the provider client bounds the fitted bytes.
    assert "max_image_bytes" not in VisualVerifierSettings.model_fields
    assert "max_total_image_bytes" not in VisualVerifierSettings.model_fields
    await verifier(transport).verify_live(request)
    assert transport.calls

    transport = RecordingTransport(valid_output())
    corrupt_source = request.source.model_copy(update={"data": b"corrupt"})
    corrupted = request.model_copy(update={"source": corrupt_source})
    with pytest.raises(VisualVerifierError) as error:
        await verifier(transport).verify_live(corrupted)
    assert error.value.code == "visual_image_hash_mismatch"
    assert not transport.calls


def test_reference_assignments_and_image_roles_are_strict() -> None:
    request = verification_request()
    bad_assignment = request.references[0].model_copy(update={"requirement_ids": ("unknown",)})
    with pytest.raises(ValidationError, match="unknown verification requirement"):
        VisualVerificationRequest.model_validate(
            {**request.model_dump(), "references": (bad_assignment,)}
        )

    wrong_role = request.references[0].model_copy(update={"image": request.source})
    with pytest.raises(ValidationError, match="reference-role"):
        VisualVerificationRequest.model_validate(
            {**request.model_dump(), "references": (wrong_role,)}
        )


def test_reviewed_luna_replay_is_hash_bound_and_never_calls_live_transport() -> None:
    request = verification_request()
    transport = RecordingTransport(RuntimeError("must not run"))
    instance = verifier(transport)
    call = instance.build_call(request)
    replay = ReviewedLunaReplay(
        evidence_source="luna_agent_simulation",
        reviewer_id="reviewer-1",
        reviewed=True,
        prompt_sha256=call.prompt_sha256,
        image_manifest_sha256=call.image_manifest_sha256,
        source_sha256=request.source.descriptor.sha256,
        candidate_sha256=request.candidate.descriptor.sha256,
        payload=valid_output(),
    )

    report = import_reviewed_luna_replay(
        verifier=instance,
        request=request,
        replay=replay,
    )

    assert report.provenance.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION
    assert report.provenance.replay_reviewed
    assert not report.provenance.is_independent_from_planner
    assert not transport.calls

    stale = replay.model_copy(update={"candidate_sha256": "f" * 64})
    with pytest.raises(VisualVerifierError) as error:
        import_reviewed_luna_replay(verifier=instance, request=request, replay=stale)
    assert error.value.code == "luna_replay_binding_mismatch"

    with pytest.raises(ValidationError, match="explicit review"):
        ReviewedLunaReplay(
            evidence_source="luna_agent_simulation",
            reviewer_id="reviewer-1",
            reviewed=False,
            prompt_sha256=call.prompt_sha256,
            image_manifest_sha256=call.image_manifest_sha256,
            source_sha256=request.source.descriptor.sha256,
            candidate_sha256=request.candidate.descriptor.sha256,
            payload=valid_output(),
        )
