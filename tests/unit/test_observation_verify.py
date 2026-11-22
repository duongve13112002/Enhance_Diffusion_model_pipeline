"""Observation-first candidate verification: schema, mapping, recommendation and wiring."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.config import VerificationSettings, load_runtime_settings
from image_correction.observation_verify import (
    OBSERVATION_VERIFY_REVISION,
    OTHER_KEY,
    ObservationVerifyError,
    assemble_verification_payload,
    verification_schema,
)
from image_correction.verification_contracts import VerificationPayload
from image_correction.visual_verifier import (
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.config_factories import managed_vision_settings, verification_settings
from tests.unit.test_visual_verifier import RecordingTransport, verification_request, verifier

REQUIREMENTS = (
    ("req-1", "twilight lighting", True, True, "global"),
    ("req-2", "red umbrella", False, True, "attribute"),
    ("req-3", "hidden detail", True, False, "entity"),
)
PRESERVATION = (("keep-1", "lakeside house", True),)


def reply(*answers: str, damage: str = "no other damage") -> dict[str, Any]:
    requirement_answers = iter(answers[:2])
    value: dict[str, Any] = {
        "r0": {"requirement": "twilight lighting", "evidence": "Sky is dusky.", "answer": ""},
        "r1": {"requirement": "red umbrella", "evidence": "Umbrella is red.", "answer": ""},
        "p0": {
            "requirement": "keep as in SOURCE: lakeside house",
            "evidence": "The house is unchanged.",
            "answer": answers[2],
        },
        OTHER_KEY: {"evidence": "Nothing else changed.", "answer": damage},
    }
    value["r0"]["answer"] = next(requirement_answers)
    value["r1"]["answer"] = next(requirement_answers)
    return value


def assemble(value: dict[str, Any]) -> dict[str, Any]:
    return assemble_verification_payload(
        value, requirements=REQUIREMENTS, preservation_goals=PRESERVATION
    )


def test_schema_asks_only_applicable_items_with_fixed_text_and_legal_answers() -> None:
    schema = verification_schema(
        tuple((text, applicable, kind) for _, text, _, applicable, kind in REQUIREMENTS),
        tuple(text for _, text, _ in PRESERVATION),
    )

    assert schema["required"] == ["r0", "r1", "p0", OTHER_KEY]
    first = schema["properties"]["r0"]
    assert first["required"] == ["requirement", "evidence", "answer"]
    assert first["properties"]["requirement"]["const"] == "twilight lighting"
    assert "no - shown but different" in first["properties"]["answer"]["enum"]
    keep = schema["properties"]["p0"]["properties"]
    assert keep["requirement"]["const"] == "keep as in SOURCE: lakeside house"
    assert keep["answer"]["enum"][0] == "yes - still the same"
    evidence = first["properties"]["evidence"]["pattern"]
    assert re.fullmatch(evidence, "The sky is dusky orange.")
    assert not re.fullmatch(evidence, 'ends "early')
    with pytest.raises(ObservationVerifyError):
        verification_schema((), ())


@pytest.mark.parametrize(
    ("answers", "damage", "recommendation"),
    [
        (("yes - clearly shown", "yes - clearly shown", "yes - still the same"), None, "accept"),
        (
            ("no - shown but different", "yes - clearly shown", "yes - still the same"),
            None,
            "reject",
        ),
        (("yes - clearly shown", "yes - clearly shown", "no - changed or removed"), None, "reject"),
        (("yes - clearly shown", "no - missing", "yes - still the same"), None, "review"),
        (
            ("cannot tell - hidden or unclear", "yes - clearly shown", "yes - still the same"),
            None,
            "review",
        ),
        (
            ("yes - clearly shown", "yes - clearly shown", "yes - still the same"),
            "yes - something else was damaged",
            "review",
        ),
    ],
)
def test_application_derives_the_recommendation_from_observations(
    answers: tuple[str, str, str], damage: str | None, recommendation: str
) -> None:
    value = reply(*answers, **({"damage": damage} if damage else {}))
    payload = assemble(value)

    assert payload["recommendation"] == recommendation
    assert [item["requirement_id"] for item in payload["checks"]] == ["req-1", "req-2", "req-3"]
    assert payload["checks"][2]["status"] == "not_applicable"
    assert payload["preservation_checks"][0]["preservation_id"] == "keep-1"
    if damage:
        assert payload["new_issues"][0]["severity"] == "uncertain"
    if "cannot tell" in answers[0]:
        assert payload["uncertainties"] == ["Requirement req-1 could not be verified."]


def test_assembled_payload_passes_the_unchanged_verification_contract() -> None:
    request = verification_request()
    value = {
        "r0": {
            "requirement": request.requirements[0].text,
            "evidence": "The emblem is visible on the cap.",
            "answer": "yes - clearly shown",
        },
        "p0": {
            "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
            "evidence": "Identity and background are unchanged.",
            "answer": "yes - still the same",
        },
        OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
    }
    payload = assemble_verification_payload(
        value,
        requirements=tuple(
            (item.requirement_id, item.text, item.mandatory, item.applicable, item.kind)
            for item in request.requirements
        ),
        preservation_goals=tuple(
            (item.preservation_id, item.text, item.mandatory) for item in request.preservation_goals
        ),
    )
    validated = VerificationPayload.validate_payload(payload, context=request.validation_context())
    assert validated.recommendation.value == "accept"


def test_drifted_missing_or_invented_answers_are_rejected() -> None:
    base = ("yes - clearly shown", "yes - clearly shown", "yes - still the same")
    drifted = reply(*base)
    drifted["r0"]["requirement"] = "daylight"
    with pytest.raises(ObservationVerifyError, match="restate"):
        assemble(drifted)
    invented = reply(*base)
    invented["r1"]["answer"] = "accept"
    with pytest.raises(ObservationVerifyError, match="not allowed"):
        assemble(invented)
    missing = reply(*base)
    del missing["p0"]
    with pytest.raises(ObservationVerifyError, match="keys"):
        assemble(missing)
    blank = reply(*base)
    blank["r0"]["evidence"] = "   "
    with pytest.raises(ObservationVerifyError, match="evidence"):
        assemble(blank)
    damage = reply(*base, damage="maybe")
    with pytest.raises(ObservationVerifyError, match="damage"):
        assemble(damage)


@pytest.mark.parametrize(
    ("answer", "status", "recommendation"),
    [
        ("yes - forbidden item absent", "satisfied", "accept"),
        ("no - forbidden item present", "violated", "reject"),
    ],
)
def test_no_spoon_maps_absence_to_satisfied_and_presence_to_violated(
    answer: str, status: str, recommendation: str
) -> None:
    requirements = (("no-spoon", "no spoon", True, True, RequirementKind.NEGATIVE),)
    schema = verification_schema((("no spoon", True, RequirementKind.NEGATIVE),), ())
    assert "no - missing" not in schema["properties"]["r0"]["properties"]["answer"]["enum"]
    payload = assemble_verification_payload(
        {
            "r0": {
                "requirement": "no spoon",
                "evidence": "The image was inspected for a spoon.",
                "answer": answer,
            },
            OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
        },
        requirements=requirements,
        preservation_goals=(),
    )
    assert payload["checks"][0]["status"] == status
    assert payload["recommendation"] == recommendation


def _observation_settings(**changes: Any) -> VisualVerifierSettings:
    fields = {"max_response_bytes": 262_144, "max_prompt_bytes": 262_144, "max_images": 4}
    fields.update(changes)
    return VisualVerifierSettings(
        verifier_provider_id="local",
        timeout_seconds=90.0,
        independence_scope="model",
        protocol="observation_first_v1",
        verifier_model_id="qwen-model",
        **fields,
    )


@pytest.mark.asyncio
async def test_live_observation_call_sends_grammar_and_records_its_revision() -> None:
    request = verification_request()
    schema_reply = {
        "r0": {
            "requirement": request.requirements[0].text,
            "evidence": "The emblem is missing from the cap.",
            "answer": "no - missing",
        },
        "p0": {
            "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
            "evidence": "Identity and background are unchanged.",
            "answer": "yes - still the same",
        },
        OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
    }
    transport = RecordingTransport(json.dumps(schema_reply))

    report = await verifier(transport, settings=_observation_settings()).verify_live(request)

    call = transport.calls[0]
    assert list(call.response_schema["properties"]) == ["r0", "p0", OTHER_KEY]
    assert [image.label for image in call.images][:2] == ["SOURCE", "CANDIDATE"]
    assert json.loads(call.user_text)["protocol_revision"] == OBSERVATION_VERIFY_REVISION
    assert report.provenance.prompt_revision == OBSERVATION_VERIFY_REVISION
    assert report.payload.recommendation.value == "reject"


@pytest.mark.asyncio
async def test_invalid_observation_reply_fails_closed_with_a_redacted_code() -> None:
    transport = RecordingTransport(json.dumps({"checks": [], "recommendation": "accept"}))
    with pytest.raises(VisualVerifierError) as error:
        await verifier(transport, settings=_observation_settings()).verify_live(
            verification_request()
        )
    assert error.value.code == "visual_verifier_output_invalid"


def test_verification_protocol_is_explicit_validated_and_overridable(project_root: Path) -> None:
    assert VerificationSettings.model_validate(verification_settings()).protocol == (
        "observation_first_v1"
    )
    assert (
        VerificationSettings.model_validate(
            verification_settings(protocol="full_payload_v06")
        ).protocol
        == "full_payload_v06"
    )
    with pytest.raises(ValidationError):
        VerificationSettings.model_validate(verification_settings(protocol="model_decides"))
    with pytest.raises(ValidationError, match="protocol"):
        VerificationSettings.model_validate(
            {key: value for key, value in verification_settings().items() if key != "protocol"}
        )
    with pytest.raises(ValidationError):
        VisualVerifierSettings(  # type: ignore[call-arg]
            independence_scope="model",
            verifier_provider_id="local",
            verifier_model_id="qwen-model",
            timeout_seconds=90.0,
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        )
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    assert resolved.settings.verification.protocol == "observation_first_v1"
    # The retired vision key is refused with a pointer to its new owner.
    with pytest.raises(ValidationError, match=r"verification\.protocol"):
        managed_vision_settings(verification_protocol="observation_first_v1")
