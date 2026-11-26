"""CPU-only tests for correction request contracts."""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from image_correction.contracts import (
    CorrectionPolicy,
    CorrectionRequest,
    CorrectionRequestV06,
    ImageSize,
)

SHA = "a" * 64


def valid_request(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "request_id": "req-1",
        "original_prompt": "  A lantern beside the lake.  \n",
        "source_image_id": "image-42",
        "source_sha256": SHA,
        "source_size": {"width": 1024, "height": 768},
        "user_selections": {},
        "explicit_reference_ids": ["ref-1"],
        "policy": {},
        "provider_profile_id": "local-default",
        "output_dir": "runs/req-1",
        "upstream_metadata": {"generator_run_id": "generation-7"},
    }
    payload.update(overrides)
    return payload


def test_wire_request_preserves_original_prompt_exactly() -> None:
    request = CorrectionRequest.model_validate(valid_request())

    assert request.schema_version == "0.5"
    assert request.original_prompt == "  A lantern beside the lake.  \n"
    assert request.enhanced_prompt is None
    assert request.enhanced_prompt_is_authoritative is False
    assert request.generated_image.source_size == ImageSize(width=1024, height=768)
    assert request.original_prompt not in repr(request)


def test_enhanced_prompt_is_optional_and_never_authoritative() -> None:
    request = CorrectionRequest.model_validate(
        valid_request(enhanced_prompt="  richer but non-binding caption  ")
    )

    assert request.enhanced_prompt == "  richer but non-binding caption  "
    assert request.enhanced_prompt_is_authoritative is False


@pytest.mark.parametrize(
    "missing_field",
    [
        "original_prompt",
        "source_image_id",
        "source_sha256",
        "source_size",
        "upstream_metadata",
    ],
)
def test_mandatory_prompt_and_image_registry_fields_are_required(missing_field: str) -> None:
    payload = valid_request()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(payload)


def test_empty_registry_metadata_and_blank_prompt_are_rejected() -> None:
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(upstream_metadata={}))
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(original_prompt=" \n\t"))


def test_unknown_wire_fields_and_duplicate_reference_ids_are_rejected() -> None:
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(untrusted_path="outside"))
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(explicit_reference_ids=["ref-1", "ref-1"]))


@pytest.mark.parametrize(
    "output_dir",
    [
        "C:/outside",
        "../runs/job",
        "outputs/job",
        "runs",
        "runs/job:bad",
        "runs/job.",
        "runs/CON",
        "runs/CON.txt",
    ],
)
def test_output_directory_must_be_run_specific_and_project_relative(output_dir: str) -> None:
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(output_dir=output_dir))


def test_policy_defaults_do_not_grant_cloud_or_edit_expansion() -> None:
    policy = CorrectionPolicy()

    assert policy.allow_cloud is False
    assert policy.allow_pose_change is False
    assert policy.allow_layout_change is False
    assert policy.allow_global_edit is False
    assert policy.reference_asset_paste is False
    assert policy.generated_region_reinsert is False
    for name in ("reference_asset_paste", "generated_region_reinsert"):
        with pytest.raises(ValidationError, match="never allowed"):
            CorrectionPolicy.model_validate({name: True})


def test_wire_version_and_sha_are_strict() -> None:
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(schema_version="0.6"))
    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(valid_request(source_sha256="A" * 64))


def test_prompt_budget_is_the_profile_and_explicit_reference_bound_is_the_wire() -> None:
    # Decision 731: the record holds no source prompt ceiling; ``correction.service.
    # max_prompt_characters`` refuses an over-budget prompt at ``CorrectionRuntime.submit`` and
    # the HTTP door answers it 422 (``test_correction_prompt_budget`` and ``..._door``).
    for name in ("original_prompt", "enhanced_prompt"):
        request = CorrectionRequest.model_validate(valid_request(**{name: "x" * 65_537}))
        assert len(getattr(request, name)) == 65_537
    with pytest.raises(ValidationError, match="max_reference_images"):
        CorrectionRequest.model_validate(
            valid_request(
                explicit_reference_ids=["ref-1", "ref-2"],
                policy={"max_reference_images": 1},
            )
        )


def test_contract_collections_are_deeply_immutable() -> None:
    payload = valid_request(
        user_selections={"region": {"points": [1, 2]}},
        upstream_metadata={"generator": {"revision": "one"}},
    )
    request = CorrectionRequest.model_validate(payload)

    with pytest.raises(AttributeError):
        request.explicit_reference_ids.append("ref-2")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        request.user_selections["new"] = True  # type: ignore[index]
    with pytest.raises(TypeError):
        request.user_selections["region"]["new"] = True  # type: ignore[index]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("allow_cloud", "yes"),
        ("allow_global_edit", 1),
        ("require_same_size", 1),
        ("reference_asset_paste", 0),
        ("generated_region_reinsert", 0),
        ("max_reference_images", True),
    ],
)
def test_policy_rejects_type_coercion(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        CorrectionPolicy.model_validate({field: value})


def test_image_size_rejects_boolean_dimensions() -> None:
    with pytest.raises(ValidationError):
        ImageSize(width=True, height=512)


def _prompt_evidence(raw: str, *, role: str, prompt_id: str) -> dict[str, object]:
    return {
        "prompt_id": prompt_id,
        "role": role,
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "content_type": "text/plain",
        "declared_format": "natural_language",
        "detected_format": "natural_language",
        "parse_status": "parsed",
        "parser_name": "image_correction.safe_prompt_parser",
        "parser_revision": "prompt-envelope-v1",
        "source_locator_count": 1,
        "diagnostic_codes": [],
    }


def test_wire_schema_06_binds_redacted_prompt_and_optional_bundle_identity() -> None:
    original = "Twilight over Hoan Kiem Lake"
    payload = valid_request(
        schema_version="0.6",
        original_prompt=original,
        prompt_evidence={"original": _prompt_evidence(original, role="original", prompt_id="p-1")},
        reference_bundle={
            "bundle_id": "bundle-1",
            "snapshot_id": "snapshot-1",
            "sha256": "b" * 64,
            "knowledge_contract": "knowledge-v1",
            "frozen": True,
        },
    )

    request = CorrectionRequestV06.model_validate(payload)

    assert request.schema_version == "0.6"
    assert request.reference_bundle is not None
    assert request.reference_bundle.frozen is True


def test_wire_schema_06_rejects_prompt_evidence_mismatch_and_v05_stays_unchanged() -> None:
    original = "Twilight over Hoan Kiem Lake"
    payload = valid_request(
        schema_version="0.6",
        original_prompt=original,
        prompt_evidence={"original": _prompt_evidence("wrong", role="original", prompt_id="p-1")},
    )
    with pytest.raises(ValidationError, match="hash does not match"):
        CorrectionRequestV06.model_validate(payload)

    with pytest.raises(ValidationError):
        CorrectionRequest.model_validate(payload)


def test_wire_schema_06_requires_matching_enhanced_prompt_evidence() -> None:
    original = "lake"
    enhanced = "lake at twilight"
    payload = valid_request(
        schema_version="0.6",
        original_prompt=original,
        enhanced_prompt=enhanced,
        prompt_evidence={"original": _prompt_evidence(original, role="original", prompt_id="p-1")},
    )
    with pytest.raises(ValidationError, match="requires enhanced prompt evidence"):
        CorrectionRequestV06.model_validate(payload)
