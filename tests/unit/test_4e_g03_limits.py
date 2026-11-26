"""R3-T93 4E group G03: source ceilings on user or deployment choices are gone.

Per site: a value above the old ceiling is accepted, an absent or invalid value is refused,
and a persisted record at the old width still reads with an unchanged serialization.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_editor_contracts import request_payload
from test_generation_jobs import build_store, create

from image_correction import generation_jobs
from image_correction.b3_cluster_smoke import EditorProbeSettings, QualificationSettings
from image_correction.config import (
    LocalEditorSettings,
    ReferenceGenerationListenerSettings,
    load_runtime_settings,
)
from image_correction.correction_review_operator import (
    ReviewedForkPacketFile,
    _ReferenceImageFile,
)
from image_correction.editor_contracts import EditorRequest
from image_correction.editor_worker_protocol import minimum_reference_request_frame_bytes
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.generation_registry import (
    GeminiGeneratorSettings,
    GeneratorPromptBudgetSettings,
)
from image_correction.reference_generation import (
    QWEN21_MAX_CONDITION_IMAGES,
    ReferenceBinding,
    ReferenceGenerationClientSettings,
    ReferenceGenerationLimits,
)

ROOT = Path(__file__).resolve().parents[2]
CLIENT_BLOCK = {
    "enabled": True,
    "max_reference_images": 3,
    "max_reference_bytes": 100_000,
    "max_reference_pixels": 4096,
    "max_total_pixels": 100_000,
}


def flux_profile() -> LocalEditorSettings:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    return resolved.settings.editor.local_services["flux2-klein"]


def qwen_profile() -> LocalEditorSettings:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    return resolved.settings.editor.local_services["qwen-image"]


def enabled_variant(local: LocalEditorSettings, **changes: Any) -> dict[str, Any]:
    """The tracked profile with the listener block enabled (generation policy and frame aligned)."""

    values = local.model_dump()
    values["images_generations"] = {
        **values["images_generations"],
        "mode": "qualification",
        "min_side": max(values["images_generations"]["min_side"], local.source_min_side or 0),
    }
    values["worker_max_frame_bytes"] = minimum_reference_request_frame_bytes(
        max_request_body_bytes=local.max_request_body_bytes,
        max_batch_size=local.max_batch_size or 1,
    )
    assert local.reference_generation is not None
    values["reference_generation"] = {
        "enabled": True,
        "max_reference_images": changes.pop("limit", 4),
        "max_total_pixels": changes.pop("total", local.reference_generation.max_total_pixels),
    }
    values.update(changes)
    return values


INVALID_COUNTS = (0, -1, True, None, 1.5, "7")
SHA = "0" * 64
OLD_SEED_CEILING = 2_147_483_647
WIRE_SEED_CEILING = 2**63 - 1


def has_max_length(model: Any, field: str) -> bool:
    return any(type(item).__name__ == "MaxLen" for item in model.model_fields[field].metadata)


# --- b3_cluster_smoke rows 1, 2, 23 ---------------------------------------------------------------


def qualification(**changes: Any) -> QualificationSettings:
    values: dict[str, Any] = {
        "source_path": "runs/x/source.png",
        "source_sha256": SHA,
        "output_directory": "runs/x/out",
        "service_output_directory": "runs/x/service",
        "prompt": "repaint the sleeve",
        "seed": 7,
        "strength": 0.5,
        "rounds": 1,
        "poll_milliseconds": 10,
    }
    values.update(changes)
    return QualificationSettings.model_validate(values)


def probe(**changes: Any) -> EditorProbeSettings:
    values: dict[str, Any] = {
        "request_count": 1,
        "width": 64,
        "height": 64,
        "deadline_seconds": 5.0,
        "prompt": "p",
        "fill": (1, 2, 3),
        "seed": 7,
        "strength": 0.5,
    }
    values.update(changes)
    return EditorProbeSettings.model_validate(values)


@pytest.mark.parametrize("seed", [OLD_SEED_CEILING + 1, 2**40, WIRE_SEED_CEILING])
def test_smoke_seed_follows_the_editor_wire_domain(seed: int) -> None:
    assert qualification(seed=seed).seed == seed
    assert probe(seed=seed).seed == seed


@pytest.mark.parametrize("seed", [WIRE_SEED_CEILING + 1, -1, True, None, 1.5, "7"])
def test_smoke_seed_outside_the_wire_domain_is_refused(seed: Any) -> None:
    with pytest.raises(ValidationError):
        qualification(seed=seed)
    with pytest.raises(ValidationError):
        probe(seed=seed)


def test_smoke_seed_is_required() -> None:
    values = {"prompt": "x"}
    with pytest.raises(ValidationError):
        QualificationSettings.model_validate(values)


@pytest.mark.parametrize("length", [16_385, 100_000])
def test_qualification_prompt_has_no_driver_side_width(length: int) -> None:
    assert len(qualification(prompt="a" * length).prompt) == length


@pytest.mark.parametrize("prompt", ["", None, 5, True])
def test_qualification_prompt_refuses_empty_and_invalid(prompt: Any) -> None:
    with pytest.raises(ValidationError):
        qualification(prompt=prompt)


# --- reference_generation rows 3, 4 and the listener ----------------------------------------------


@pytest.mark.parametrize("count", [QWEN21_MAX_CONDITION_IMAGES + 1, 64, 10_000])
def test_client_reference_count_is_the_profile_value(count: int) -> None:
    block = ReferenceGenerationClientSettings.model_validate(
        {**CLIENT_BLOCK, "max_reference_images": count}
    )
    assert block.max_reference_images == count


@pytest.mark.parametrize("count", INVALID_COUNTS)
def test_client_reference_count_refuses_invalid(count: Any) -> None:
    with pytest.raises(ValidationError):
        ReferenceGenerationClientSettings.model_validate(
            {**CLIENT_BLOCK, "max_reference_images": count}
        )


def test_client_reference_count_is_required() -> None:
    values = {key: value for key, value in CLIENT_BLOCK.items() if key != "max_reference_images"}
    with pytest.raises(ValidationError):
        ReferenceGenerationClientSettings.model_validate(values)


def test_reference_position_and_limits_have_no_wire_ceiling() -> None:
    binding = ReferenceBinding(
        position=64, sha256=SHA, media_type="image/png", width=1, height=1, byte_count=1
    )
    assert binding.position == 64
    assert ReferenceGenerationLimits(64, 1).max_images == 64
    for bad in INVALID_COUNTS[:5]:
        with pytest.raises(ValueError):
            ReferenceGenerationLimits(bad, 1)


@pytest.mark.parametrize("count", INVALID_COUNTS)
def test_listener_reference_count_refuses_invalid(count: Any) -> None:
    with pytest.raises(ValidationError):
        ReferenceGenerationListenerSettings.model_validate(
            {"enabled": True, "max_reference_images": count, "max_total_pixels": 1}
        )


def test_flux_listener_count_above_ten_is_the_operators_choice() -> None:
    local = flux_profile()
    above = LocalEditorSettings.model_validate(enabled_variant(local, limit=11, total=11 * 4096**2))
    assert above.reference_generation is not None
    assert above.reference_generation.max_reference_images == 11


def test_qwen_listener_count_is_refused_above_the_model_card_at_load() -> None:
    local = qwen_profile()
    ok = LocalEditorSettings.model_validate(
        enabled_variant(local, limit=QWEN21_MAX_CONDITION_IMAGES, total=10 * 4096**2)
    )
    assert ok.reference_generation is not None
    with pytest.raises(ValidationError, match="exceeds the Qwen card limit"):
        LocalEditorSettings.model_validate(
            enabled_variant(local, limit=QWEN21_MAX_CONDITION_IMAGES + 1, total=11 * 4096**2)
        )


# --- generation_references rows 13-15 (persisted evidence record) ---------------------------------


def reference_record(**changes: Any) -> GenerationReferenceRecord:
    values: dict[str, Any] = {
        "roster_index": 1,
        "reference_asset_id": "asset-1",
        "reference_version_id": "version-1",
        "blob_id": SHA,
        "media_type": "image/png",
        "width": 8,
        "height": 8,
        "byte_size": 10,
        "record_id": "record-1",
        "keyword_ids": ("kw",),
        "requirement_ids": ("req-1",),
        "subject": "sleeve",
        "reference_role": "component_evidence",
        "binding_strength": "strong",
        "allowed_transfers": ("shape",),
        "fusion": 0.5,
        "raw_cosine": 0.25,
        "rights_policy_id": "policy-1",
        "rights_version_id": "rv-1",
        "rights_payload_sha256": SHA,
        "license_id": "L" * 512,
        "rights_holder": "H" * 1_024,
        "attribution_duties": tuple(f"duty-{index}" for index in range(32)),
    }
    values.update(changes)
    return GenerationReferenceRecord.model_validate(values)


# Digest of the serialization of the old-width record, recorded on HEAD before the change
# (decision 702): the persisted bytes of a record at the old limits must not move.
OLD_WIDTH_RECORD_SHA256 = "42da50b1119ee9337f74d3092281bc0ca112ba424a4da742d3d9d69f61b05e39"


def test_record_at_the_old_widths_serializes_identically() -> None:
    digest = hashlib.sha256(reference_record().model_dump_json().encode()).hexdigest()
    assert digest == OLD_WIDTH_RECORD_SHA256


@pytest.mark.parametrize(
    "changes",
    [
        {"license_id": "L" * 513},
        {"license_id": "L" * 5_000},
        {"rights_holder": "H" * 1_025},
        {"attribution_duties": tuple(f"d{index}" for index in range(33))},
        {"attribution_duties": tuple(f"d{index}" for index in range(200))},
    ],
)
def test_record_rights_copies_keep_the_licence_record_widths(changes: dict[str, Any]) -> None:
    # B1 fix round: the copies feed ``LicenceEntry`` (512/1,024/32), so a wider value is refused
    # at the record, not later when the result records its licence (``test_4e_b1_fix``).
    with pytest.raises(ValidationError):
        reference_record(**changes)


def test_record_rights_fields_stay_required() -> None:
    for name in ("license_id", "rights_holder", "attribution_duties"):
        values = reference_record().model_dump()
        del values[name]
        with pytest.raises(ValidationError):
            GenerationReferenceRecord.model_validate(values)
    assert reference_record(license_id=None, rights_holder=None).license_id is None
    with pytest.raises(ValidationError):
        reference_record(attribution_duties="duty")


# --- generation_registry rows 16-18 ---------------------------------------------------------------


@pytest.mark.parametrize("length", [513, 4_096, 10_000])
def test_tokenizer_path_has_no_width_only_the_models_directory_rule(length: int) -> None:
    path = "models/" + "a" * length
    settings = GeneratorPromptBudgetSettings(
        rule="flux2_klein_4b_chat", tokenizer_path=path, tokenizer_manifest_sha256=SHA
    )
    assert settings.tokenizer_path == path


@pytest.mark.parametrize("path", ["", "models", "other/x", "models/../x", None, 5, True])
def test_tokenizer_path_still_refuses_invalid_and_outside_models(path: Any) -> None:
    with pytest.raises(ValidationError):
        GeneratorPromptBudgetSettings(
            rule="flux2_klein_4b_chat", tokenizer_path=path, tokenizer_manifest_sha256=SHA
        )


def test_gemini_ledger_path_has_no_width_but_stays_required_and_non_empty() -> None:
    assert not has_max_length(GeminiGeneratorSettings, "call_ledger_path")
    field = GeminiGeneratorSettings.model_fields["call_ledger_path"]
    assert field.is_required()
    assert any(getattr(item, "min_length", None) == 1 for item in field.metadata)


# --- correction_review_operator rows 10, 11 -------------------------------------------------------


@pytest.mark.parametrize("length", [4_097, 20_000])
def test_operator_reference_locator_has_no_width(length: int) -> None:
    item = _ReferenceImageFile(reference_asset_id="a", image_id="i", path="p" * length)
    assert len(item.path) == length


@pytest.mark.parametrize("path", ["", None, 5, True])
def test_operator_reference_locator_refuses_empty_and_invalid(path: Any) -> None:
    with pytest.raises(ValidationError):
        _ReferenceImageFile(reference_asset_id="a", image_id="i", path=path)


def test_fork_packet_paths_have_no_width_and_stay_non_empty() -> None:
    for name in ("reference_bundle_path", "child_output_dir"):
        assert not has_max_length(ReviewedForkPacketFile, name)
        field = ReviewedForkPacketFile.model_fields[name]
        assert field.is_required()
        assert any(getattr(item, "min_length", None) == 1 for item in field.metadata)


# --- editor_contracts row 12 ----------------------------------------------------------------------


@pytest.mark.parametrize("count", [512])
def test_preservation_union_at_the_verifier_wire_bound_is_accepted(count: int) -> None:
    # B1 fix round: the union is protocol-bound to the verifier's 512 goals (see
    # ``test_4e_b1_fix``); the widening of this row was reverted, 513 is refused there.
    payload = request_payload()
    first = payload["preservation"][0]  # type: ignore[index]
    ids = tuple(f"preserve-{index}" for index in range(count))
    payload["preservation"] = tuple(
        first.model_copy(update={"preservation_id": item}) for item in ids
    )
    # Every preservation item must be assigned to an edit.
    payload["edits"] = (
        payload["edits"][0].model_copy(update={"preservation_ids": ids}),  # type: ignore[index]
    )
    request = EditorRequest.model_validate(payload)
    assert len(request.preservation) == count


def test_preservation_stays_non_empty_and_the_other_lists_keep_their_cap() -> None:
    payload = request_payload()
    payload["preservation"] = ()
    with pytest.raises(ValidationError):
        EditorRequest.model_validate(payload)
    assert has_max_length(EditorRequest, "requirements")
    assert has_max_length(EditorRequest, "preservation")


# --- generation_jobs rows 20, 21 ------------------------------------------------------------------


def test_store_has_no_artifact_ceiling_constant() -> None:
    assert not hasattr(generation_jobs, "MAX_ARTIFACT_BYTES")
    assert "MAX_ARTIFACT_BYTES" not in generation_jobs.__all__


def test_store_accepts_an_artifact_above_the_old_ceiling_and_refuses_empty(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    data = b"\x00" * (268_435_456 + 1)
    artifact = store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    assert artifact.byte_size == len(data)
    with pytest.raises(ValueError, match="artifact arguments are invalid"):
        store.add_artifact(job.job_id, "candidate", 1, b"", media_type="image/png")
