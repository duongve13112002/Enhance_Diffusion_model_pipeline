"""R3-POLICY-CHOICES (e): a Gemini model is usable only when approved AND reviewed AND of kind."""

from __future__ import annotations

import ast
import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import GeminiSettings, RuntimeSettings
from image_correction.gemini_editor import GeminiEditorSettings
from image_correction.gemini_flash_lite_planner import GeminiFlashLitePlannerSettings
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_output_resolution,
    require_reviewed_evidence_identity,
    require_reviewed_gemini_model,
)
from tests.support.vlm_backend_profiles import with_gemini_planner

ROOT = Path(__file__).resolve().parents[2]
IMAGE_MODEL = "gemini-3.1-flash-lite-image"
TEXT_MODEL = "gemini-3.1-flash-lite"


def dev_payload() -> dict[str, Any]:
    return copy.deepcopy(yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8")))


def refusal(payload: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(payload)
    return str(caught.value)


def test_the_committed_dev_profile_approves_exactly_what_it_uses() -> None:
    payload = dev_payload()
    assert payload["gemini"]["approved_models"] == [IMAGE_MODEL, TEXT_MODEL]
    RuntimeSettings.model_validate(payload)


def test_gemini_model_id_must_be_both_approved_and_reviewed() -> None:
    payload = dev_payload()
    payload["gemini"]["approved_models"] = [TEXT_MODEL]
    assert "editor.gemini.model" in refusal(payload)
    assert "not in gemini.approved_models" in refusal(payload)

    payload = dev_payload()
    payload["editor"]["gemini"]["model"] = "gemini-9-unreviewed"
    assert "not a reviewed Gemini model" in refusal(payload)

    payload = dev_payload()
    payload["gemini"]["approved_models"].append("gemini-9-unreviewed")
    assert "unreviewed model" in refusal(payload)


def test_a_declared_gemini_model_requires_the_approval_block() -> None:
    payload = dev_payload()
    del payload["gemini"]
    assert "gemini.approved_models is required" in refusal(payload)


def test_gemini_model_kind_mismatch_refused() -> None:
    payload = dev_payload()
    payload["editor"]["gemini"]["model"] = TEXT_MODEL
    assert "is a text model, not a image model" in refusal(payload)

    payload = with_gemini_planner(dev_payload())
    payload["requirement_planner"]["gemini_planner"]["model"] = IMAGE_MODEL
    payload["vlm_backends"]["gemini_planner"]["model_id"] = IMAGE_MODEL
    assert "is a image model, not a text model" in refusal(payload)

    payload = dev_payload()
    payload["vlm_diagnostic"]["model"] = IMAGE_MODEL
    assert "vlm_diagnostic.model" in refusal(payload)


def test_gemini_editor_output_resolution_validated_against_model() -> None:
    payload = dev_payload()
    payload["editor"]["gemini"]["output_resolution"] = 2048
    assert "output_resolution 2048 is not supported" in refusal(payload)
    for bad in (0, True, 1024.0, "1024"):
        payload = dev_payload()
        payload["editor"]["gemini"]["output_resolution"] = bad
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(payload)


def test_the_adapters_refuse_a_model_of_the_wrong_kind_or_size() -> None:
    editor = {
        "reference_manifest_required": False,
        "edit_source_orientation": "preserve_bytes",
        "reference_transfer": {
            "max_edge_px": 32,
            "min_edge_px": 1,
            "max_pixels": 1024,
            "max_transfer_bytes": 1024,
            "max_total_transfer_bytes": 4096,
            "max_original_bytes": 4096,
            "max_decode_pixels": 1024,
            "max_total_decode_pixels": 4096,
            "max_aspect_error": 0.02,
        },
        "max_input_pixels": 1024,
        "model_id": IMAGE_MODEL,
        "secret_path": ".secrets/gemini.api-key",
        "thinking_level": "minimal",
        "output_resolution": 1024,
        "timeout_seconds": 30.0,
        "max_concurrency": 2,
        "max_reference_images": 1,
        "max_input_image_bytes": 1024,
        "max_candidate_bytes": 1024,
        "max_output_pixels": 1024,
        "max_total_input_bytes": 4096,
        "max_safe_transport_attempts": 1,
        "trust_env": False,
    }
    GeminiEditorSettings.model_validate(editor)
    for update in ({"model_id": TEXT_MODEL}, {"output_resolution": 2048}):
        with pytest.raises(ValidationError):
            GeminiEditorSettings.model_validate({**editor, **update})
    planner = {
        "model_id": TEXT_MODEL,
        "secret_path": ".secrets/gemini.api-key",
        "timeout_seconds": 30.0,
        "max_response_bytes": 1024,
        "sampling_temperature": None,
        "response_format_mode": "prompt_only",
        "max_output_tokens": 256,
        "image_transfer": {
            "max_transfer_bytes": 4_194_304,
            "max_edge_px": 1024,
            "min_edge_px": 256,
            "max_aspect_error": 0.01,
        },
        "trust_env": False,
    }
    GeminiFlashLitePlannerSettings.model_validate(planner)
    with pytest.raises(ValidationError):
        GeminiFlashLitePlannerSettings.model_validate({**planner, "model_id": IMAGE_MODEL})


def test_the_approval_list_refuses_repeats_and_an_empty_list() -> None:
    for bad in ([], [IMAGE_MODEL, IMAGE_MODEL]):
        with pytest.raises(ValidationError):
            GeminiSettings.model_validate({"approved_models": bad})
    assert GeminiSettings.model_validate({"approved_models": [TEXT_MODEL]}).approved_models == (
        TEXT_MODEL,
    )


def test_every_reviewed_model_row_is_internally_consistent() -> None:
    for model_id, row in GEMINI_REVIEWED_MODELS.items():
        assert row.model_id == model_id and row.sdk_revision == "google-genai-2.23.0"
        if row.kind is GeminiModelKind.IMAGE:
            assert row.supported_output_resolutions and row.max_input_images >= 1
        else:
            # The text VLM reads images too (decision 475): 3600 is the documented request count.
            assert not row.supported_output_resolutions and row.max_input_images == 3600


def test_reviewed_model_image_capacity() -> None:
    """The VLM adapter bounds a call by the reviewed capacity, so the table pins both rows."""

    assert GEMINI_REVIEWED_MODELS[TEXT_MODEL].max_input_images == 3600
    assert GEMINI_REVIEWED_MODELS[IMAGE_MODEL].max_input_images == 14


def test_no_source_module_but_the_registry_names_a_reviewed_model_or_its_revision() -> None:
    """Item 18: a model is a profile value; only the reviewed registry holds the identities."""

    names = {row.model_id for row in GEMINI_REVIEWED_MODELS.values()} | {
        row.hosted_revision for row in GEMINI_REVIEWED_MODELS.values()
    }
    offenders: list[str] = []
    for path in sorted((ROOT / "src" / "image_correction").glob("*.py")):
        if path.name == "gemini_models.py":
            continue
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in names:
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


@pytest.mark.parametrize("model_id", [IMAGE_MODEL, TEXT_MODEL])
def test_evidence_identity_accepts_only_the_reviewed_row_and_its_revision(model_id: str) -> None:
    row = GEMINI_REVIEWED_MODELS[model_id]
    size = next(iter(row.supported_output_resolutions), None)
    assert (
        require_reviewed_evidence_identity(
            model_id, row.hosted_revision, size, kind=row.kind, what="report"
        )
        is row
    )
    with pytest.raises(ValueError, match="model_revision"):
        require_reviewed_evidence_identity(
            model_id, row.hosted_revision + "-x", size, kind=row.kind, what="report"
        )
    with pytest.raises(ValueError, match="not a reviewed Gemini model"):
        require_reviewed_evidence_identity(
            model_id + "-x", row.hosted_revision, size, kind=row.kind, what="report"
        )
    other = GeminiModelKind.TEXT if row.kind is GeminiModelKind.IMAGE else GeminiModelKind.IMAGE
    with pytest.raises(ValueError, match="model, not a"):
        require_reviewed_evidence_identity(
            model_id, row.hosted_revision, size, kind=other, what="report"
        )
    if size is not None:
        with pytest.raises(ValueError, match="output_resolution"):
            require_reviewed_evidence_identity(
                model_id, row.hosted_revision, size + 1, kind=row.kind, what="report"
            )


@settings(max_examples=60, deadline=None)
@given(
    model_id=st.one_of(st.sampled_from([IMAGE_MODEL, TEXT_MODEL]), st.text(max_size=40)),
    approved=st.lists(st.sampled_from([IMAGE_MODEL, TEXT_MODEL, "other"]), max_size=3),
    kind=st.sampled_from(list(GeminiModelKind)),
)
def test_a_model_passes_only_when_approved_reviewed_and_of_kind(
    model_id: str, approved: list[str], kind: GeminiModelKind
) -> None:
    # Invariant M1: the gate passes iff approved AND reviewed AND the kind matches.
    expected = (
        model_id in approved
        and model_id in GEMINI_REVIEWED_MODELS
        and GEMINI_REVIEWED_MODELS[model_id].kind is kind
    )
    try:
        require_reviewed_gemini_model(model_id, approved=approved, kind=kind, what="x")
    except ValueError:
        assert not expected
    else:
        assert expected


@settings(max_examples=40, deadline=None)
@given(resolution=st.integers(min_value=-5, max_value=5000))
def test_output_resolution_passes_only_for_documented_sizes(resolution: int) -> None:
    model = GEMINI_REVIEWED_MODELS[IMAGE_MODEL]
    try:
        require_output_resolution(model, resolution, "x")
    except ValueError:
        assert resolution not in model.supported_output_resolutions
    else:
        assert resolution in model.supported_output_resolutions
