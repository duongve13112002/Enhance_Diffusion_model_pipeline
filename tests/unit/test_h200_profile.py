"""CPU contract for the H200 server profile (R3-H200-PROFILE).

Requirements: R-030, R-132, R-134, R-167, R-169, R-180.

Loads ``configs/linux-h200.yaml`` through the real loader and mutates validated payloads.
No model, GPU, network call or credential read is exercised; nothing here qualifies an H200
route, it proves the profile loads, stays unadvertised and refuses every invalid selection.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    OPENAI_IMAGES_RESTRICTED_LICENSES,
    CorrectionSettings,
    ExecutionSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.model_artifacts import APPROVED_VLM_GGUF_IDENTITIES

PROFILE = "configs/linux-h200.yaml"
QWEN_ROUTE = "qwen-image-2.1-images-edit"
KLEIN_ROUTE = "flux2-klein-4b-images-edit"
H200_ROUTES = (QWEN_ROUTE, KLEIN_ROUTE)
ZERO_DIGEST = "0" * 64
KLEIN_9B_LICENSE = "flux-non-commercial-license"
# Pydantic reports a wrong literal by field name and the model validator by sentence.
_LICENSE_REFUSAL = r"license acknowledgement|model_license_acknowledgement"


def _payload(project_root: Path) -> dict[str, Any]:
    settings = load_runtime_settings(PROFILE, project_root).settings
    return settings.model_dump(mode="python")


def _raw_payload(project_root: Path) -> dict[str, Any]:
    """The profile text as written; a dump omits a ``mode: off`` references block."""

    raw: dict[str, Any] = yaml.safe_load((project_root / PROFILE).read_text(encoding="utf-8"))
    return raw


def _set_topology(payload: dict[str, Any], ids: tuple[int, ...]) -> dict[str, Any]:
    """Select ``ids`` for the dispatcher and the managed VLM server together (R-132)."""

    payload["execution"].update(gpu_ids=ids, gpu_count=len(ids), max_gpu_workers=len(ids))
    payload["vision"].update(
        server_strategy="replicated",
        server_gpu_devices=tuple(f"CUDA{index}" for index in ids),
        server_device=None,
    )
    return payload


def _correction(settings: RuntimeSettings) -> CorrectionSettings:
    assert settings.correction is not None
    return settings.correction


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(payload)


def test_profile_loads_and_declares_both_h200_image_routes(project_root: Path) -> None:
    settings = load_runtime_settings(PROFILE, project_root).settings
    routes = settings.editor.openai_images_routes
    for route_id in H200_ROUTES:
        assert route_id in routes
        assert route_id in settings.editor.services
    assert routes[QWEN_ROUTE].model_variant == "qwen-image-2.1"
    assert routes[KLEIN_ROUTE].model_variant == "flux2-klein-4b"


@pytest.mark.parametrize("route_id", H200_ROUTES)
def test_h200_routes_are_unqualified_and_unadvertised(project_root: Path, route_id: str) -> None:
    """Q3: a declared route stays evaluation-only, unordered and placeholder-evidenced."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    route = settings.editor.services[route_id]
    binding = settings.editor.openai_images_routes[route_id]
    assert route.evaluation_only is True
    assert route.production_eligible is False
    assert binding.production_qualification == "none"
    assert binding.capability_evidence_sha256 == ZERO_DIGEST
    assert route_id not in _correction(settings).candidate_policy.ordered_service_ids
    assert binding.model_license_acknowledgement is None


@pytest.mark.parametrize("route_id", H200_ROUTES)
def test_production_eligibility_without_live_qualification_is_refused(
    project_root: Path, route_id: str
) -> None:
    payload = _payload(project_root)
    service = payload["editor"]["services"][route_id]
    service["production_eligible"] = True
    service["evaluation_only"] = False
    with pytest.raises(ValidationError, match="live endpoint qualification"):
        _validate(payload)


def test_reference_limits_are_ten_and_route_caps_stay_declared(project_root: Path) -> None:
    """R-030, R-180: the profile target is ten; each route keeps its own (unproven) cap."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    routes = settings.editor.openai_images_routes
    references = _correction(settings).references
    assert references is not None
    assert references.total_reference_limit == 10
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.retrieval.total_reference_limit == 10
    assert routes[QWEN_ROUTE].max_reference_images == 10
    # vLLM-Omni takes four input images including the source (N030).
    assert routes[KLEIN_ROUTE].max_reference_images == 3
    assert routes["sdxl-images-edit"].max_reference_images == 0


def test_reference_limit_override_is_validated(project_root: Path) -> None:
    payload = _raw_payload(project_root)
    payload["correction"]["references"]["total_reference_limit"] = 6
    references = _correction(_validate(payload)).references
    assert references is not None
    assert references.total_reference_limit == 6
    payload["correction"]["references"]["total_reference_limit"] = 65
    with pytest.raises(ValidationError):
        _validate(payload)
    payload["correction"]["references"]["total_reference_limit"] = 10
    payload["generation_pipeline"]["retrieval"]["per_keyword_max_references"] = 11
    with pytest.raises(ValidationError, match="per-keyword limit exceeds the total limit"):
        _validate(payload)


def _select_klein_9b(payload: dict[str, Any], acknowledgement: str | None) -> dict[str, Any]:
    route = payload["editor"]["openai_images_routes"][KLEIN_ROUTE]
    route["model_variant"] = "flux2-klein-9b"
    route["model"] = "flux.2-klein-9b"
    route["model_license_acknowledgement"] = acknowledgement
    payload["editor"]["services"][KLEIN_ROUTE]["model_id"] = "flux.2-klein-9b"
    return payload


def test_klein_9b_selection_requires_the_exact_license_acknowledgement(
    project_root: Path,
) -> None:
    """R-167, 13a: 9B loads only with ``flux-non-commercial-license`` (Q4)."""

    assert OPENAI_IMAGES_RESTRICTED_LICENSES["flux2-klein-9b"] == KLEIN_9B_LICENSE
    for wrong in (None, "", "apache-2.0", "FLUX-NON-COMMERCIAL-LICENSE", " " + KLEIN_9B_LICENSE):
        with pytest.raises(ValidationError, match=_LICENSE_REFUSAL):
            _validate(_select_klein_9b(_payload(project_root), wrong))
    selected = _validate(_select_klein_9b(_payload(project_root), KLEIN_9B_LICENSE))
    route = selected.editor.openai_images_routes[KLEIN_ROUTE]
    assert route.model_variant == "flux2-klein-9b"
    # Selecting 9B never promotes the route: it stays evaluation-only and unordered.
    assert selected.editor.services[KLEIN_ROUTE].production_eligible is False


def test_klein_4b_refuses_a_foreign_license_acknowledgement(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][KLEIN_ROUTE]["model_license_acknowledgement"] = (
        KLEIN_9B_LICENSE
    )
    with pytest.raises(ValidationError, match=_LICENSE_REFUSAL):
        _validate(payload)


def test_klein_route_model_identity_must_match_its_service(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["editor"]["services"][KLEIN_ROUTE]["model_id"] = "flux.2-klein-9b"
    with pytest.raises(ValidationError, match="model identity changed"):
        _validate(payload)


def test_two_h200_models_cannot_share_one_endpoint(project_root: Path) -> None:
    payload = _payload(project_root)
    routes = payload["editor"]["openai_images_routes"]
    routes[KLEIN_ROUTE]["base_url"] = routes[QWEN_ROUTE]["base_url"]
    with pytest.raises(ValidationError, match="cannot serve two model identities"):
        _validate(payload)


def test_qwen_route_requires_the_remote_key_and_https(project_root: Path) -> None:
    payload = _payload(project_root)
    qwen = payload["editor"]["openai_images_routes"][QWEN_ROUTE]
    qwen["service_api_key_file"] = None
    with pytest.raises(ValidationError):
        _validate(payload)
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][QWEN_ROUTE]["base_url"] = (
        "http://qwen-image-edit.example.invalid:8443/v1"
    )
    with pytest.raises(ValidationError):
        _validate(payload)


_QWEN38 = APPROVED_VLM_GGUF_IDENTITIES["qwen38-27b"]


def _select_qwen38_27b(payload: dict[str, Any]) -> dict[str, Any]:
    """The configuration-only selection of the registered 27B VLM (R-169)."""

    vision = payload["vision"]
    vision.update(
        model_alias=_QWEN38.model_id,
        quantization_variant=_QWEN38.quantization,
        artifact_repository=_QWEN38.repository,
        artifact_revision=_QWEN38.revision,
        gguf_filename=_QWEN38.model_filename,
        gguf_sha256=_QWEN38.model_sha256,
        mmproj_filename=_QWEN38.projector_filename,
        mmproj_sha256=_QWEN38.projector_sha256,
        gguf_model_path=f"./models/{_QWEN38.model_id}/{_QWEN38.model_filename}",
        mmproj_path=f"./models/{_QWEN38.model_id}/{_QWEN38.projector_filename}",
        artifact_manifest_path=f"./models/{_QWEN38.model_id}/.artifact-manifest.json",
    )
    payload["verification"]["model_id"] = _QWEN38.model_id
    for provider in payload["vlm"]["providers"].values():
        provider.update(
            family=_QWEN38.family,
            variant=_QWEN38.variant,
            quantization=_QWEN38.quantization,
            model_id=_QWEN38.model_id,
            artifact_repository=_QWEN38.repository,
            artifact_revision=_QWEN38.revision,
            artifact_hashes={
                "checkpoint": _QWEN38.model_sha256,
                "projector": _QWEN38.projector_sha256,
            },
        )
    return payload


def test_registered_27b_vlm_is_selectable_by_configuration_only(project_root: Path) -> None:
    selected = _validate(_select_qwen38_27b(_payload(project_root)))
    assert selected.verification.model_id == "qwen38-27b"
    assert selected.vlm is not None
    assert all(item.model_id == "qwen38-27b" for item in selected.vlm.providers.values())


def test_unregistered_27b_bf16_vlm_is_refused_fail_closed(project_root: Path) -> None:
    """R-169 gap: Qwen3.5-27B BF16 has no registered identity, so it is never accepted."""

    payload = _select_qwen38_27b(_payload(project_root))
    for provider in payload["vlm"]["providers"].values():
        provider.update(
            variant="27b", format="safetensors", quantization="bf16", model_id="qwen35-27b"
        )
    payload["verification"]["model_id"] = "qwen35-27b"
    with pytest.raises(ValidationError):
        _validate(payload)


def test_vlm_identity_cannot_be_swapped_by_editing_a_hash(project_root: Path) -> None:
    payload = _select_qwen38_27b(_payload(project_root))
    for provider in payload["vlm"]["providers"].values():
        provider["artifact_hashes"] = {"checkpoint": "f" * 64, "projector": "e" * 64}
    with pytest.raises(ValidationError):
        _validate(payload)


def test_profile_gpu_topology_defaults_to_one_h200(project_root: Path) -> None:
    execution = load_runtime_settings(PROFILE, project_root).settings.execution
    assert (execution.gpu_ids, execution.gpu_count, execution.max_gpu_workers) == ((0,), 1, 1)
    assert execution.strategy == "dynamic_queue"


@pytest.mark.parametrize("ids", [(0, 1), (0, 1, 2, 3), (2, 5), tuple(range(8))])
def test_explicit_multi_gpu_topology_loads_without_source_edits(
    project_root: Path, ids: tuple[int, ...]
) -> None:
    payload = _payload(project_root)
    assert _validate(_set_topology(payload, ids)).execution.gpu_ids == ids


def test_execution_ids_without_the_matching_vlm_devices_are_refused(project_root: Path) -> None:
    """A selected GPU the managed VLM would not use fails clearly (R-132)."""

    payload = _payload(project_root)
    payload["execution"].update(gpu_ids=(0, 1), gpu_count=2, max_gpu_workers=2)
    with pytest.raises(ValidationError, match="managed Qwen devices must match execution GPU IDs"):
        _validate(payload)


@pytest.mark.parametrize(
    "execution",
    [
        {"gpu_ids": (0, 1), "gpu_count": 1, "max_gpu_workers": 1},
        {"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 1},
        {"gpu_ids": (0, 0), "gpu_count": 2, "max_gpu_workers": 2},
        {"gpu_ids": (0,), "gpu_count": 1, "max_gpu_workers": 2},
        {"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 0},
    ],
)
def test_topology_that_would_ignore_a_selected_gpu_is_refused(
    project_root: Path, execution: dict[str, Any]
) -> None:
    payload = _payload(project_root)
    payload["execution"].update(execution)
    with pytest.raises(ValidationError):
        _validate(payload)


@given(
    ids=st.lists(st.integers(min_value=0, max_value=63), min_size=1, max_size=16),
    count_delta=st.integers(min_value=-2, max_value=2),
    worker_delta=st.integers(min_value=-2, max_value=2),
)
def test_execution_topology_invariant(ids: list[int], count_delta: int, worker_delta: int) -> None:
    """Accepted iff ids are unique and count and workers both equal their number."""

    count = len(ids) + count_delta
    workers = len(ids) + worker_delta
    unique = len(set(ids)) == len(ids)
    valid = unique and count == len(ids) and workers == count
    kwargs = {"gpu_ids": tuple(ids), "gpu_count": count, "max_gpu_workers": workers}
    if count < 0 or workers < 0:
        with pytest.raises(ValidationError):
            ExecutionSettings.model_validate(kwargs)
    elif valid:
        assert ExecutionSettings.model_validate(kwargs).gpu_ids == tuple(ids)
    else:
        with pytest.raises(ValidationError):
            ExecutionSettings.model_validate(kwargs)


@given(acknowledgement=st.one_of(st.none(), st.text(max_size=48)))
def test_only_the_exact_acknowledgement_selects_klein_9b(acknowledgement: str | None) -> None:
    payload = copy.deepcopy(_PAYLOAD)
    _select_klein_9b(payload, acknowledgement)
    if acknowledgement == KLEIN_9B_LICENSE:
        assert _validate(payload).editor.openai_images_routes[KLEIN_ROUTE].model_variant == (
            "flux2-klein-9b"
        )
    else:
        with pytest.raises(ValidationError):
            _validate(payload)


_PAYLOAD = load_runtime_settings(PROFILE, Path(__file__).resolve().parents[2]).settings.model_dump(
    mode="python"
)


def test_h200_raw_profile_text_never_acknowledges_a_license() -> None:
    raw = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / PROFILE).read_text(encoding="utf-8")
    )
    for route in raw["editor"]["openai_images_routes"].values():
        assert route["model_license_acknowledgement"] is None


def test_same_runtime_cannot_serve_two_model_variants_on_one_endpoint(project_root: Path) -> None:
    """Only the model/variant differ here, so dropping them from the identity is visible."""

    payload = _payload(project_root)
    editor = payload["editor"]
    sibling = copy.deepcopy(editor["openai_images_routes"][KLEIN_ROUTE])
    sibling.update(
        model="flux.2-klein-9b",
        model_variant="flux2-klein-9b",
        model_license_acknowledgement=KLEIN_9B_LICENSE,
    )
    editor["openai_images_routes"]["flux2-klein-9b-images-edit"] = sibling
    sibling_service = copy.deepcopy(editor["services"][KLEIN_ROUTE])
    sibling_service["model_id"] = "flux.2-klein-9b"
    editor["services"]["flux2-klein-9b-images-edit"] = sibling_service
    with pytest.raises(ValidationError, match="cannot serve two model identities"):
        _validate(payload)
