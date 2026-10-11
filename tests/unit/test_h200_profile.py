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
    canonical_service_endpoint,
    load_runtime_settings,
)
from image_correction.model_artifacts import APPROVED_VLM_GGUF_IDENTITIES

PROFILE = "configs/linux-h200.yaml"
KLEIN_ROUTE = "flux2-klein-4b-images-edit"
KLEIN_SERVICE = "flux2-klein"
SDXL_ROUTE = "sdxl-images-edit"
QWEN_GENERATOR = "qwen-image-2.1"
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
    topology = {"gpu_ids": ids, "gpu_count": len(ids), "max_gpu_workers": len(ids)}
    payload["segmentation"].update(topology)
    payload["editor"]["local"].update(topology)
    local = payload["editor"]["local"]
    local["max_concurrent_requests"] = max(local["max_concurrent_requests"], len(ids))
    for service in payload["editor"]["local_services"].values():
        service.update(topology)
        service["max_concurrent_requests"] = max(service["max_concurrent_requests"], len(ids))
    embedding = payload["knowledge"]["embedding"]
    embedding.update(device_ids=tuple(f"CUDA{index}" for index in ids), worker_count=len(ids))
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


def test_profile_loads_and_declares_only_the_klein_h200_image_route(project_root: Path) -> None:
    """No Qwen edit route is committed: its runtime is the operator's choice (task file)."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    routes = settings.editor.openai_images_routes
    assert KLEIN_ROUTE in routes
    assert KLEIN_ROUTE in settings.editor.services
    assert routes[KLEIN_ROUTE].model_variant == "flux2-klein-4b"
    assert not [name for name in routes if "qwen" in name]
    assert not [name for name in settings.editor.services if "qwen" in name]


def test_klein_route_is_unqualified_and_unadvertised(project_root: Path) -> None:
    """Q3: a declared route stays evaluation-only, unordered and placeholder-evidenced."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    route = settings.editor.services[KLEIN_ROUTE]
    binding = settings.editor.openai_images_routes[KLEIN_ROUTE]
    assert route.evaluation_only is True
    assert route.production_eligible is False
    assert binding.production_qualification == "none"
    assert binding.capability_evidence_sha256 == ZERO_DIGEST
    assert KLEIN_ROUTE not in _correction(settings).candidate_policy.ordered_service_ids
    assert binding.model_license_acknowledgement is None


def test_production_eligibility_without_live_qualification_is_refused(project_root: Path) -> None:
    payload = _payload(project_root)
    service = payload["editor"]["services"][KLEIN_ROUTE]
    service["production_eligible"] = True
    service["evaluation_only"] = False
    with pytest.raises(ValidationError, match="live endpoint qualification"):
        _validate(payload)


def test_zero_digest_live_endpoint_claim_is_only_the_base_sdxl_placeholder(
    project_root: Path,
) -> None:
    """Guard (attempt 2, fix 6): one committed route claims ``live_endpoint`` on a zero digest.

    ``sdxl-images-edit`` predates this task; no evidence file hashes to the all-zero digest,
    so evidence verification refuses it when the route is used. The schema does not refuse
    the combination (the base profile would stop loading), so this test pins the set: no
    H200 route may claim live qualification on a placeholder digest.
    """

    settings = load_runtime_settings(PROFILE, project_root).settings
    claimed = {
        route_id
        for route_id, binding in settings.editor.openai_images_routes.items()
        if binding.production_qualification == "live_endpoint"
        and binding.capability_evidence_sha256 == ZERO_DIGEST
    }
    assert claimed == {SDXL_ROUTE}


def test_reference_limits_are_ten_and_route_caps_stay_declared(project_root: Path) -> None:
    """R-030, R-180: the profile target is ten; each route keeps its own (unproven) cap."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    routes = settings.editor.openai_images_routes
    references = _correction(settings).references
    assert references is not None
    assert references.total_reference_limit == 10
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.retrieval.total_reference_limit == 10
    # vLLM-Omni takes four input images including the source (N030).
    assert routes[KLEIN_ROUTE].max_reference_images == 3
    assert routes[SDXL_ROUTE].max_reference_images == 0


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


def test_generation_retrieval_total_reference_limit_override_is_validated(
    project_root: Path,
) -> None:
    """Fix 5: the generation total is a validated, overridable setting, not a source default."""

    payload = _raw_payload(project_root)
    retrieval = payload["generation_pipeline"]["retrieval"]
    assert retrieval["total_reference_limit"] == 10
    retrieval["total_reference_limit"] = 6
    selected = _validate(payload).generation_pipeline
    assert selected is not None
    assert selected.retrieval.total_reference_limit == 6
    for refused in (0, 65):
        retrieval["total_reference_limit"] = refused
        with pytest.raises(ValidationError):
            _validate(payload)


def test_klein_route_cap_timeout_and_concurrency_accept_non_default_values(
    project_root: Path,
) -> None:
    """Fix 5: cap, timeout and concurrency are overrides with bounds, not hidden defaults."""

    payload = _payload(project_root)
    route = payload["editor"]["openai_images_routes"][KLEIN_ROUTE]
    route.update(max_reference_images=2, max_concurrent_requests=2, request_timeout_seconds=300.0)
    selected = _validate(payload).editor.openai_images_routes[KLEIN_ROUTE]
    assert (selected.max_reference_images, selected.max_concurrent_requests) == (2, 2)
    assert selected.request_timeout_seconds == 300.0
    for field, refused in (
        ("max_reference_images", 65),
        ("max_concurrent_requests", 0),
        ("request_timeout_seconds", 0.0),
    ):
        mutated = _payload(project_root)
        mutated["editor"]["openai_images_routes"][KLEIN_ROUTE][field] = refused
        with pytest.raises(ValidationError):
            _validate(mutated)


@pytest.mark.parametrize(
    "field",
    [
        "max_input_image_bytes",
        "max_total_input_bytes",
        "max_response_bytes",
        "max_candidate_bytes",
        "max_prompt_characters",
    ],
)
def test_klein_route_byte_limits_are_validated_and_overridable(
    project_root: Path, field: str
) -> None:
    payload = _payload(project_root)
    route = payload["editor"]["openai_images_routes"][KLEIN_ROUTE]
    halved = route[field] // 2
    route[field] = halved
    assert getattr(_validate(payload).editor.openai_images_routes[KLEIN_ROUTE], field) == halved
    route[field] = 0
    with pytest.raises(ValidationError):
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


def test_klein_route_requires_the_remote_key_and_https(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][KLEIN_ROUTE]["service_api_key_file"] = None
    with pytest.raises(ValidationError):
        _validate(payload)
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][KLEIN_ROUTE]["base_url"] = (
        "http://flux2-klein-edit.example.invalid:8443/v1"
    )
    with pytest.raises(ValidationError):
        _validate(payload)


def _add_sibling_route(payload: dict[str, Any], base_url: str, **route_fields: Any) -> None:
    """Copy the Klein route and service as a second route on ``base_url``."""

    editor = payload["editor"]
    sibling = copy.deepcopy(editor["openai_images_routes"][KLEIN_ROUTE])
    sibling.update(base_url=base_url, **route_fields)
    editor["openai_images_routes"]["sibling-images-edit"] = sibling
    sibling_service = copy.deepcopy(editor["services"][KLEIN_ROUTE])
    sibling_service["model_id"] = sibling["model"]
    editor["services"]["sibling-images-edit"] = sibling_service


_SIBLING_9B = {
    "model": "flux.2-klein-9b",
    "model_variant": "flux2-klein-9b",
    "model_license_acknowledgement": KLEIN_9B_LICENSE,
}
_KLEIN_URL = "https://flux2-klein-edit.example.invalid:8443/v1"


@pytest.mark.parametrize(
    "base_url",
    [
        _KLEIN_URL,
        _KLEIN_URL + "/",
        "HTTPS://FLUX2-KLEIN-EDIT.EXAMPLE.INVALID:8443/v1",
        "https://flux2-klein-edit.example.invalid.:8443/v1/",
    ],
)
def test_two_model_identities_cannot_share_one_editor_endpoint_by_spelling(
    project_root: Path, base_url: str
) -> None:
    """Fix 4: case, trailing slash and trailing dot do not make a second endpoint."""

    payload = _payload(project_root)
    _add_sibling_route(payload, base_url, **_SIBLING_9B)
    with pytest.raises(ValidationError, match="cannot serve two model identities"):
        _validate(payload)


def test_a_distinct_port_or_host_is_a_distinct_endpoint(project_root: Path) -> None:
    for other in (
        "https://flux2-klein-edit.example.invalid:9443/v1",
        "https://flux2-klein-edit-2.example.invalid:8443/v1",
    ):
        payload = _payload(project_root)
        _add_sibling_route(
            payload, other, service_api_key_file="./.secrets/sibling-images.api-key", **_SIBLING_9B
        )
        assert "sibling-images-edit" in _validate(payload).editor.openai_images_routes


def test_the_same_identity_may_repeat_on_one_endpoint(project_root: Path) -> None:
    payload = _payload(project_root)
    model = payload["editor"]["openai_images_routes"][KLEIN_ROUTE]["model"]
    _add_sibling_route(payload, _KLEIN_URL + "/", model=model)
    assert "sibling-images-edit" in _validate(payload).editor.openai_images_routes


_FLUX_GENERATOR = "flux2-klein"
_ROUTE_SPELLINGS = [
    "https://flux2-klein-edit.example.invalid:8443/v1",
    "https://flux2-klein-edit.example.invalid:8443/v1/",
    "HTTPS://FLUX2-KLEIN-EDIT.EXAMPLE.INVALID:8443/v1",
    "https://flux2-klein-edit.example.invalid.:8443/v1",
]


def _generator_on(
    settings: RuntimeSettings, base_url: str, *, mode: str, route_model: str | None = None
) -> RuntimeSettings:
    """A copy whose Klein generator sits on ``base_url``; ``model_copy`` skips validation.

    The managed-listener checks of the loader would refuse a loopback generator pointed at
    an external route, so the cross-schema validator is exercised on the copied settings.
    """

    pipeline = settings.generation_pipeline
    assert pipeline is not None
    generator = pipeline.generators[_FLUX_GENERATOR]
    client = generator.client  # type: ignore[union-attr]
    assert client is not None
    request = client.request.model_copy(update={"mode": mode})
    client = client.model_copy(update={"base_url": base_url, "request": request})
    generators = {
        **pipeline.generators,
        _FLUX_GENERATOR: generator.model_copy(update={"client": client}),
    }
    updated = settings.model_copy(
        update={"generation_pipeline": pipeline.model_copy(update={"generators": generators})}
    )
    if route_model is not None:
        route = updated.editor.openai_images_routes[KLEIN_ROUTE].model_copy(
            update={"model": route_model}
        )
        routes = {**updated.editor.openai_images_routes, KLEIN_ROUTE: route}
        editor = updated.editor.model_copy(update={"openai_images_routes": routes})
        updated = updated.model_copy(update={"editor": editor})
    return updated


def _check_endpoints(settings: RuntimeSettings) -> None:
    decorator = RuntimeSettings.__pydantic_decorators__.model_validators[
        "validate_image_service_endpoints_are_distinct"
    ]
    decorator.func(settings)


@pytest.mark.parametrize("base_url", _ROUTE_SPELLINGS)
def test_editor_route_cannot_name_another_model_on_a_generator_endpoint(
    project_root: Path, base_url: str
) -> None:
    """Fix 4: generator routes join the identity check, whatever the URL spelling."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    with pytest.raises(ValueError, match="share one image service endpoint"):
        _check_endpoints(_generator_on(settings, base_url, mode="qualification"))


def test_disabled_generator_claims_no_endpoint(project_root: Path) -> None:
    """A disabled generator is not bound to its listener, as in the registry contract."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    _check_endpoints(_generator_on(settings, _ROUTE_SPELLINGS[0], mode="disabled"))


def test_generator_and_editor_route_of_one_model_share_one_endpoint(project_root: Path) -> None:
    """Images Generations and Images Edit of one served model are one legitimate service."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None
    client = pipeline.generators[_FLUX_GENERATOR].client  # type: ignore[union-attr]
    assert client is not None
    model = client.identity["model"]
    for spelled in _ROUTE_SPELLINGS:
        _check_endpoints(_generator_on(settings, spelled, mode="qualification", route_model=model))


def test_qwen_vllm_omni_generator_cannot_be_enabled_so_no_qwen_edit_route_is_declared(
    project_root: Path,
) -> None:
    """Fix 1: the R-245 prompt-budget refusal is why the profile has no Qwen edit route."""

    payload = _payload(project_root)
    payload["generation_pipeline"]["generators"][QWEN_GENERATOR]["client"]["request"]["mode"] = (
        "qualification"
    )
    with pytest.raises(ValidationError, match="generator_prompt_budget_unsupported"):
        _validate(payload)


_HOSTS = ["flux.example.invalid", "FLUX.Example.INVALID", "flux.example.invalid."]
_LOOPBACKS = ["localhost", "LOCALHOST", "127.0.0.1", "127.1.2.3", "[::1]", "[::ffff:127.0.0.1]"]


@given(
    host=st.sampled_from(_HOSTS),
    scheme=st.sampled_from(["https", "HTTPS", "Https"]),
    slash=st.sampled_from(["", "/", "//"]),
    explicit_port=st.booleans(),
)
def test_canonical_endpoint_is_stable_under_url_spelling(
    host: str, scheme: str, slash: str, explicit_port: bool
) -> None:
    port = ":443" if explicit_port else ""
    reference = canonical_service_endpoint("https://flux.example.invalid/v1")
    assert canonical_service_endpoint(f"{scheme}://{host}{port}/v1{slash}") == reference


@given(
    alias=st.sampled_from(_LOOPBACKS),
    other=st.sampled_from(_LOOPBACKS),
    port=st.integers(min_value=1, max_value=65535),
)
def test_every_loopback_alias_is_one_endpoint(alias: str, other: str, port: int) -> None:
    assert canonical_service_endpoint(f"http://{alias}:{port}/v1") == canonical_service_endpoint(
        f"http://{other}:{port}/v1/"
    )


@given(port=st.integers(1, 65535), other=st.integers(1, 65535))
def test_different_ports_or_hosts_are_different_endpoints(port: int, other: int) -> None:
    first = canonical_service_endpoint(f"https://a.example.invalid:{port}/v1")
    same_host = canonical_service_endpoint(f"https://a.example.invalid:{other}/v1")
    assert (first == same_host) == (port == other)
    assert first != canonical_service_endpoint(f"https://b.example.invalid:{port}/v1")


def test_loopback_is_not_confused_with_a_public_address() -> None:
    assert canonical_service_endpoint("http://127.0.0.1:80/v1") != canonical_service_endpoint(
        "http://203.0.113.1:80/v1"
    )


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


def test_klein_local_service_selects_exactly_the_one_h200_gpu(project_root: Path) -> None:
    """Fix 3: the managed Klein service shares the single selected host GPU (host lease)."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    local = settings.editor.local_services[KLEIN_SERVICE]
    assert (local.gpu_ids, local.gpu_count, local.max_gpu_workers) == ((0,), 1, 1)
    assert local.gpu_sharing is not None
    assert local.gpu_sharing.mode == "host_lease"
    assert settings.editor.services[KLEIN_SERVICE].resource_domain == "gpu-0-flux2"
    assert settings.editor.local is not None
    assert settings.editor.local.gpu_ids == settings.execution.gpu_ids
    assert settings.segmentation is not None
    assert settings.segmentation.gpu_ids == settings.execution.gpu_ids


_GPU_SECTIONS = [
    ("segmentation", lambda payload: payload["segmentation"]),
    ("editor.local", lambda payload: payload["editor"]["local"]),
    ("editor.local_services", lambda payload: payload["editor"]["local_services"][KLEIN_SERVICE]),
]


@pytest.mark.parametrize(("name", "section"), _GPU_SECTIONS, ids=[n for n, _ in _GPU_SECTIONS])
def test_managed_section_outside_the_host_gpus_is_refused(
    project_root: Path, name: str, section: Any
) -> None:
    """Fix 3: no managed section may name a GPU the host topology does not select."""

    payload = _payload(project_root)
    section(payload).update(gpu_ids=(1,), gpu_count=1, max_gpu_workers=1)
    local = payload["editor"]["local"]
    for mirror in payload["editor"]["local_services"].values():
        # ``editor.local`` may mirror a ``local_services`` entry on one listener URL.
        if name == "editor.local" and mirror["base_url"] == local["base_url"]:
            mirror.update(gpu_ids=(1,), gpu_count=1, max_gpu_workers=1)
    with pytest.raises(ValidationError, match=r"outside execution.gpu_ids"):
        _validate(payload)


def test_embedding_outside_the_host_gpus_is_refused(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["knowledge"]["embedding"]["device_ids"] = ("CUDA1",)
    with pytest.raises(ValidationError, match=r"outside execution.gpu_ids"):
        _validate(payload)


@pytest.mark.parametrize("ids", [(0, 1), (2, 5), tuple(range(8))])
def test_every_managed_section_follows_an_explicit_multi_gpu_selection(
    project_root: Path, ids: tuple[int, ...]
) -> None:
    """No configured GPU is silently ignored: all sections accept the full host list."""

    settings = _validate(_set_topology(_payload(project_root), ids))
    assert settings.editor.local_services[KLEIN_SERVICE].gpu_ids == ids
    assert settings.segmentation is not None
    assert settings.segmentation.gpu_ids == ids


@given(
    host=st.lists(st.integers(0, 7), min_size=1, max_size=8, unique=True),
    section=st.lists(st.integers(0, 7), min_size=1, max_size=8, unique=True),
)
def test_editor_service_gpus_must_be_a_subset_of_the_host_gpus(
    host: list[int], section: list[int]
) -> None:
    payload = copy.deepcopy(_PAYLOAD)
    _set_topology(payload, tuple(host))
    klein = payload["editor"]["local_services"][KLEIN_SERVICE]
    klein.update(gpu_ids=tuple(section), gpu_count=len(section), max_gpu_workers=len(section))
    klein["max_concurrent_requests"] = max(klein["max_concurrent_requests"], len(section))
    if set(section) <= set(host):
        assert _validate(payload).editor.local_services[KLEIN_SERVICE].gpu_ids == tuple(section)
    else:
        with pytest.raises(ValidationError, match=r"outside execution.gpu_ids"):
            _validate(payload)


def test_standalone_service_profile_is_exempt_from_the_host_gpu_subset(project_root: Path) -> None:
    """A service profile runs on its own host, so its GPU list is its own (fix 3).

    ``model_copy`` skips the loader's role checks; only the host-subset validator is called.
    """

    settings = load_runtime_settings(PROFILE, project_root).settings
    klein = settings.editor.local_services[KLEIN_SERVICE].model_copy(
        update={"gpu_ids": (3,), "gpu_count": 1, "max_gpu_workers": 1}
    )
    editor = settings.editor.model_copy(update={"local_services": {KLEIN_SERVICE: klein}})
    validator = RuntimeSettings.__pydantic_decorators__.model_validators[
        "validate_managed_gpu_sections_fit_the_host"
    ].func
    single_host = settings.model_copy(update={"editor": editor})
    with pytest.raises(ValueError, match=r"outside execution\.gpu_ids"):
        validator(single_host)
    standalone = single_host.model_copy(update={"service_profile": "editor"})
    assert validator(standalone) is standalone
