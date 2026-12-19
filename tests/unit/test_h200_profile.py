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
    RuntimeSettings,
    canonical_service_endpoint,
    load_runtime_settings,
    served_model_key,
)
from image_correction.generation_acceptance import judge_candidate
from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID, APPROVED_VLM_GGUF_IDENTITIES
from image_correction.verification_contracts import (
    VerificationEvidenceSource,
    VerificationProvenance,
    verification_relation,
    verification_trust,
)
from tests.config_factories import make_execution_settings
from tests.support.embedding_service_profile import swap_in_managed_knowledge_embedding
from tests.unit.generation_acceptance_doubles import (
    INDEX_SEED,
    JOB_ID,
    LISTED_GATE,
    generation_candidate,
    make_report,
    tags_ledger,
)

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


def _select_embedding_gpus(payload: dict[str, Any], ids: tuple[int, ...]) -> None:
    """Point ``knowledge.embedding.resources`` at ``ids`` (svcres B1, e8394184).

    The shared resources block replaced ``device_ids``/``worker_count``; its per-GPU VRAM
    budget keys must equal ``gpu_ids`` and the ids must be unique and ascending, so the
    selection is sorted and each selected GPU reuses the profile's budget.
    """

    if payload["knowledge"]["embedding"]["resources"] is None:
        # The tracked H200 profile binds the external loopback service (decision 426); the
        # host-GPU check covers a managed binding, so one is swapped in from a managed profile.
        swap_in_managed_knowledge_embedding(payload, Path(__file__).resolve().parents[2])
    resources = payload["knowledge"]["embedding"]["resources"]
    budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
    ordered = tuple(sorted(ids))
    resources.update(gpu_ids=ordered, gpu_vram_budget_bytes=dict.fromkeys(ordered, budget))


def _select_resource_gpus(section: dict[str, Any], ids: tuple[int, ...]) -> None:
    """Put a B3 ``resources`` block on ``ids``; each GPU reuses the section's budget."""

    resources = section["resources"]
    budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
    ordered = tuple(sorted(ids))
    resources.update(gpu_ids=ordered, gpu_vram_budget_bytes=dict.fromkeys(ordered, budget))


def _set_topology(payload: dict[str, Any], ids: tuple[int, ...]) -> dict[str, Any]:
    """Select ``ids`` for the dispatcher and the managed VLM server together (R-132)."""

    payload["execution"].update(gpu_ids=ids, max_gpu_workers=len(ids))
    _select_resource_gpus(payload["segmentation"], ids)
    local = payload["editor"]["local"]
    _select_resource_gpus(local, ids)
    local["max_concurrent_requests"] = max(local["max_concurrent_requests"], len(ids))
    for service in payload["editor"]["local_services"].values():
        _select_resource_gpus(service, ids)
        service["max_concurrent_requests"] = max(service["max_concurrent_requests"], len(ids))
    _select_embedding_gpus(payload, ids)
    payload["vision"]["server_strategy"] = "replicated"
    _select_resource_gpus(payload["vision"], ids)
    return payload


def _correction(settings: RuntimeSettings) -> CorrectionSettings:
    assert settings.correction is not None
    return settings.correction


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(payload)


def test_profile_declares_the_klein_and_qwen_h200_image_routes(project_root: Path) -> None:
    """User decision 271: Qwen-Image-2.1 (external SGLang) and Klein 4B, both unqualified."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    routes = settings.editor.openai_images_routes
    assert {KLEIN_ROUTE, "qwen-image-2.1-images-edit"} <= set(routes)
    assert {KLEIN_ROUTE, "qwen-image-2.1-images-edit"} <= set(settings.editor.services)
    assert routes[KLEIN_ROUTE].model_variant == "flux2-klein-4b"
    assert routes["qwen-image-2.1-images-edit"].model_variant == "qwen-image-2.1"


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
    payload["correction"]["references"]["total_reference_limit"] = -1
    with pytest.raises(ValidationError):
        _validate(payload)
    # Decision 315: no source ceiling, so 65 and more load.
    payload["correction"]["references"]["total_reference_limit"] = 65
    references = _correction(_validate(payload)).references
    assert references is not None and references.total_reference_limit == 65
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
    for refused in (0, -1):
        retrieval["total_reference_limit"] = refused
        with pytest.raises(ValidationError):
            _validate(payload)
    retrieval["total_reference_limit"] = 65  # decision 315: no source ceiling
    selected = _validate(payload).generation_pipeline
    assert selected is not None
    assert selected.retrieval.total_reference_limit == 65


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
        ("max_reference_images", -1),
        ("max_concurrent_requests", 0),
        ("request_timeout_seconds", 0.0),
        ("request_timeout_seconds", float("nan")),
    ):
        mutated = _payload(project_root)
        mutated["editor"]["openai_images_routes"][KLEIN_ROUTE][field] = refused
        with pytest.raises(ValidationError):
            _validate(mutated)
    # Decision 315: the route cap and deadline have no source ceiling.
    large = _payload(project_root)
    large_route = large["editor"]["openai_images_routes"][KLEIN_ROUTE]
    large_route.update(max_reference_images=65, request_timeout_seconds=1e9)
    selected_large = _validate(large).editor.openai_images_routes[KLEIN_ROUTE]
    assert (selected_large.max_reference_images, selected_large.request_timeout_seconds) == (
        65,
        1e9,
    )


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


QWEN_ROUTE = "qwen-image-2.1-images-edit"
QWEN_URL = "https://qwen-image.example.invalid:8443/v1"
SGLANG_REVISION = "sglang:0.5.21"
QWEN_SNAPSHOT = "b3179ad355be050328e483a9dfdd9e60cd62adfa"


def _qwen_client(payload: dict[str, Any]) -> dict[str, Any]:
    client: dict[str, Any] = payload["generation_pipeline"]["generators"][QWEN_GENERATOR]["client"]
    return client


def _enable_qwen_generator(payload: dict[str, Any]) -> dict[str, Any]:
    _qwen_client(payload)["request"]["mode"] = "qualification"
    return payload


def test_qwen_edit_route_is_the_external_sglang_service_and_unqualified(
    project_root: Path,
) -> None:
    """User decision 271: Qwen-Image-2.1 edits run on external SGLang Diffusion, unqualified."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    binding = settings.editor.openai_images_routes[QWEN_ROUTE]
    service = settings.editor.services[QWEN_ROUTE]
    assert (binding.provider_id, binding.runtime_id, binding.runtime_revision) == (
        "self-hosted-sglang-diffusion",
        "sglang-diffusion",
        SGLANG_REVISION,
    )
    assert binding.prompt_contract is not None
    assert binding.prompt_contract.tokenizer.revision == QWEN_SNAPSHOT
    assert binding.model_license_acknowledgement is None
    assert binding.production_qualification == "none"
    assert binding.capability_evidence_sha256 == ZERO_DIGEST
    assert binding.allow_remote_endpoint is True
    assert service.evaluation_only is True
    assert service.production_eligible is False


def test_no_h200_route_is_in_any_candidate_order(project_root: Path) -> None:
    """Decision 271: both routes stay outside every order until live qualification."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    ordered = set(_correction(settings).candidate_policy.ordered_service_ids)
    assert not ordered & {QWEN_ROUTE, KLEIN_ROUTE}
    for name in (QWEN_ROUTE, KLEIN_ROUTE):
        service = settings.editor.services[name]
        assert service.evaluation_only and not service.production_eligible
    # Each remote service is its own resource domain (separate hosts, no shared lease).
    domains = {
        name: settings.editor.services[name].resource_domain for name in (QWEN_ROUTE, KLEIN_ROUTE)
    }
    assert domains == {QWEN_ROUTE: "remote-qwen-image", KLEIN_ROUTE: "remote-flux2-klein"}


def test_qwen_generator_and_edit_route_are_one_sglang_service(project_root: Path) -> None:
    """Decision 271: one service, so the same URL, key, runtime and model snapshot."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    binding = settings.editor.openai_images_routes[QWEN_ROUTE]
    assert settings.generation_pipeline is not None
    generators = settings.generation_pipeline.generators
    client = generators[QWEN_GENERATOR].client  # type: ignore[union-attr]
    assert client is not None
    assert client.base_url == binding.base_url == QWEN_URL
    assert canonical_service_endpoint(client.base_url) == canonical_service_endpoint(
        binding.base_url
    )
    assert binding.service_api_key_file is not None
    assert binding.service_api_key_file.removeprefix("./") == client.service_api_key_file
    assert client.runtime == "sglang_diffusion"
    assert client.identity["runtime_revision"] == binding.runtime_revision == SGLANG_REVISION
    assert client.identity["model_revision"] == QWEN_SNAPSHOT
    assert binding.prompt_contract is not None
    assert binding.prompt_contract.tokenizer.revision == client.identity["model_revision"]
    assert served_model_key(client.identity["model"]) == served_model_key(binding.model)
    assert client.request.mode == "disabled"
    assert client.reference_generation is not None
    assert client.reference_generation.enabled is False


def test_qwen_reference_caps_are_the_sglang_documented_two(project_root: Path) -> None:
    """Decision 271: SGLang documents no cap; the smallest documented figure is two (N081)."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    assert settings.editor.openai_images_routes[QWEN_ROUTE].max_reference_images == 2
    assert settings.generation_pipeline is not None
    generators = settings.generation_pipeline.generators
    client = generators[QWEN_GENERATOR].client  # type: ignore[union-attr]
    assert client is not None and client.reference_generation is not None
    assert client.reference_generation.max_reference_images == 2
    references = _correction(settings).references
    assert references is not None and references.total_reference_limit == 10


def test_qwen_generator_can_be_enabled_on_the_shared_sglang_service(project_root: Path) -> None:
    """The traced (qwen_image21_raw, sglang_diffusion) budget route admits the generator, and
    the shared-endpoint check accepts the route and the enabled generator together."""

    selected = _validate(_enable_qwen_generator(_payload(project_root)))
    assert selected.generation_pipeline is not None
    assert selected.generation_pipeline.generators[QWEN_GENERATOR].enabled is True
    _check_endpoints(selected)


def test_enabled_qwen_generator_cannot_share_the_service_with_another_model(
    project_root: Path,
) -> None:
    payload = _enable_qwen_generator(_payload(project_root))
    payload["editor"]["openai_images_routes"][KLEIN_ROUTE]["base_url"] = (
        "HTTPS://QWEN-IMAGE.EXAMPLE.INVALID:8443/v1/"
    )
    with pytest.raises(ValidationError, match=r"cannot serve two model identities|share one image"):
        _validate(payload)


def test_qwen_generator_on_vllm_omni_cannot_be_enabled(project_root: Path) -> None:
    """The vLLM-Omni Qwen prompt template is untraced (R-245): only the SGLang pair is traced."""

    payload = _enable_qwen_generator(_payload(project_root))
    _qwen_client(payload)["runtime"] = "vllm_omni"
    with pytest.raises(ValidationError, match="generator_prompt_budget_unsupported"):
        _validate(payload)


@pytest.mark.parametrize("runtime_revision", ["unqualified-runtime-revision", "sglang:0.5.9"])
def test_qwen_edit_route_refuses_an_unpinned_sglang_runtime_revision(
    project_root: Path, runtime_revision: str
) -> None:
    """The SGLang prompt algorithm is bound to the released 0.5.21 source; nothing else loads."""

    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][QWEN_ROUTE]["runtime_revision"] = runtime_revision
    with pytest.raises(ValidationError):
        _validate(payload)


@pytest.mark.parametrize("missing", ["provider_id", "model", "model_revision", "runtime_revision"])
def test_qwen_generator_identity_requires_every_pin(project_root: Path, missing: str) -> None:
    """A pin is a required configuration value: dropping one fails validation."""

    payload = _payload(project_root)
    del _qwen_client(payload)["identity"][missing]
    with pytest.raises(ValidationError, match="generation identity incomplete"):
        _validate(payload)


def test_qwen_route_cap_timeout_and_concurrency_accept_non_default_values(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    route = payload["editor"]["openai_images_routes"][QWEN_ROUTE]
    route.update(max_reference_images=1, max_concurrent_requests=1, request_timeout_seconds=600.0)
    selected = _validate(payload).editor.openai_images_routes[QWEN_ROUTE]
    assert (selected.max_reference_images, selected.max_concurrent_requests) == (1, 1)
    assert selected.request_timeout_seconds == 600.0
    for field, refused in (
        ("max_reference_images", -1),
        ("max_concurrent_requests", 0),
        ("request_timeout_seconds", 0.0),
        ("request_timeout_seconds", float("nan")),
    ):
        mutated = _payload(project_root)
        mutated["editor"]["openai_images_routes"][QWEN_ROUTE][field] = refused
        with pytest.raises(ValidationError):
            _validate(mutated)
    # Decision 315: the route cap and deadline have no source ceiling.
    large = _payload(project_root)
    large["editor"]["openai_images_routes"][QWEN_ROUTE].update(
        max_reference_images=65, request_timeout_seconds=1e9
    )
    selected_large = _validate(large).editor.openai_images_routes[QWEN_ROUTE]
    assert (selected_large.max_reference_images, selected_large.request_timeout_seconds) == (
        65,
        1e9,
    )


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
def test_qwen_route_byte_limits_are_validated_and_overridable(
    project_root: Path, field: str
) -> None:
    payload = _payload(project_root)
    route = payload["editor"]["openai_images_routes"][QWEN_ROUTE]
    halved = route[field] // 2
    route[field] = halved
    assert getattr(_validate(payload).editor.openai_images_routes[QWEN_ROUTE], field) == halved
    route[field] = 0
    with pytest.raises(ValidationError):
        _validate(payload)


def test_qwen_generator_reference_cap_and_limits_are_overridable(project_root: Path) -> None:
    payload = _payload(project_root)
    reference = _qwen_client(payload)["reference_generation"]
    reference["max_reference_images"] = 1
    reference["max_reference_bytes"] = 8388608
    selected = _validate(payload).generation_pipeline
    assert selected is not None
    loaded = selected.generators[QWEN_GENERATOR].client  # type: ignore[union-attr]
    assert loaded is not None and loaded.reference_generation is not None
    assert loaded.reference_generation.max_reference_images == 1
    for refused in (0, -1):
        reference["max_reference_images"] = refused
        with pytest.raises(ValidationError):
            _validate(payload)
    # R3-T93 4E G03: no source wire ceiling; the served listener refuses above its own limit.
    reference["max_reference_images"] = 65
    loaded_above = _validate(payload).generation_pipeline
    assert loaded_above is not None


def test_qwen_route_requires_the_remote_key_and_https(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][QWEN_ROUTE]["service_api_key_file"] = None
    with pytest.raises(ValidationError):
        _validate(payload)
    payload = _payload(project_root)
    payload["editor"]["openai_images_routes"][QWEN_ROUTE]["base_url"] = (
        "http://qwen-image.example.invalid:8443/v1"
    )
    with pytest.raises(ValidationError):
        _validate(payload)


def test_qwen_route_model_identity_must_match_its_service(project_root: Path) -> None:
    payload = _payload(project_root)
    payload["editor"]["services"][QWEN_ROUTE]["model_id"] = "flux.2-klein-4b"
    with pytest.raises(ValidationError, match="model identity changed"):
        _validate(payload)


def test_qwen_production_eligibility_without_live_qualification_is_refused(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    service = payload["editor"]["services"][QWEN_ROUTE]
    service.update(production_eligible=True, evaluation_only=False)
    with pytest.raises(ValidationError, match="live endpoint qualification"):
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


def test_profile_commits_the_registered_27b_vlm_pair(project_root: Path) -> None:
    """Decision 218: the server VLM is the registered Qwen3.8-27B GGUF pair at its Hub commit."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    vision = settings.vision
    assert (vision.model_alias, vision.artifact_repository, vision.artifact_revision) == (
        _QWEN38.model_id,
        _QWEN38.repository,
        _QWEN38.revision,
    )
    assert (vision.gguf_filename, vision.gguf_sha256) == (
        _QWEN38.model_filename,
        _QWEN38.model_sha256,
    )
    assert (vision.mmproj_filename, vision.mmproj_sha256) == (
        _QWEN38.projector_filename,
        _QWEN38.projector_sha256,
    )
    assert vision.quantization_variant == _QWEN38.quantization
    assert vision.resources is not None
    assert vision.resources.gpu_vram_budget_bytes == {0: 45_000_000_000}
    assert settings.verification.model_id == _QWEN38.model_id
    assert settings.vlm is not None
    for provider in settings.vlm.providers.values():
        assert (provider.model_id, provider.artifact_revision) == (
            _QWEN38.model_id,
            _QWEN38.revision,
        )
        assert provider.artifact_hashes == {
            "checkpoint": _QWEN38.model_sha256,
            "projector": _QWEN38.projector_sha256,
        }


def test_one_27b_model_planning_and_verifying_is_same_model_and_trusted_by_decision_483(
    project_root: Path,
) -> None:
    """Decision 483 (supersedes the scope ``model`` of batch A): trust_all, label kept (R-261)."""

    settings = load_runtime_settings(PROFILE, project_root).settings
    verification = settings.verification
    assert verification.independence_scope == "trust_all"
    assert settings.vlm is not None
    planner_models = {provider.model_id for provider in settings.vlm.providers.values()}
    assert planner_models == {verification.model_id}
    relation = verification_relation(
        "local", next(iter(planner_models)), verification.provider_id, verification.model_id
    )
    assert relation == "same_model"
    assert verification_trust(relation, verification.independence_scope) is True


def test_the_same_model_label_reaches_the_edit_and_generation_records(
    project_root: Path,
) -> None:
    """Decision 483: trust_all never relabels planner==verifier as independent evidence."""

    verification = load_runtime_settings(PROFILE, project_root).settings.verification
    scope = verification.independence_scope
    model = verification.model_id
    edit = VerificationProvenance.model_validate(
        {
            "independence_scope": scope,
            "verifier_provider_id": verification.provider_id,
            "verifier_model_id": model,
            "planner_provider_id": verification.provider_id,
            "planner_model_id": model,
            "evidence_source": VerificationEvidenceSource.LIVE_SERVICE,
            "prompt_revision": "OBSERVATION_VERIFY_V11",
            "prompt_sha256": "a" * 64,
            "source_sha256": "b" * 64,
            "candidate_sha256": "c" * 64,
        }
    )
    dumped = edit.model_dump(mode="json")
    assert (dumped["relation"], dumped["independence_scope"]) == ("same_model", "trust_all")
    assert edit.is_trusted_verifier is True
    assert edit.is_independent_from_planner is False
    prompt, ledger = tags_ledger()
    candidate = generation_candidate(0, "#000000", seed=INDEX_SEED)
    report = make_report(
        ledger,
        candidate,
        original_prompt=prompt,
        independence_scope=scope,
        planner_model=model,
        verifier_model=model,
    )
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        report=report,
        count_gate=LISTED_GATE,
    )
    assert verdict.passed
    assert verdict.verification is not None
    provenance = verdict.verification.provenance.model_dump(mode="json")
    assert (provenance["relation"], provenance["independence_scope"]) == (
        "same_model",
        "trust_all",
    )


def test_the_registered_2b_vlm_stays_selectable_by_configuration_only(project_root: Path) -> None:
    """Non-default override: the 8 GB identity still loads on the H200 profile (R-169)."""

    two_b = APPROVED_VLM_GGUF_IDENTITIES[APPROVED_QWEN_MODEL_ID]
    payload = _payload(project_root)
    payload["vision"].update(
        model_alias=two_b.model_id,
        artifact_repository=two_b.repository,
        artifact_revision=two_b.revision,
        gguf_filename=two_b.model_filename,
        gguf_sha256=two_b.model_sha256,
        mmproj_filename=two_b.projector_filename,
        mmproj_sha256=two_b.projector_sha256,
        gguf_model_path=f"./models/{two_b.model_id}/{two_b.model_filename}",
        mmproj_path=f"./models/{two_b.model_id}/{two_b.projector_filename}",
        artifact_manifest_path=f"./models/{two_b.model_id}/.artifact-manifest.json",
    )
    payload["verification"]["model_id"] = two_b.model_id
    # Decision 1011: the local backend definitions name the same registered model.
    for backend in payload["vlm_backends"].values():
        if backend["provider"] == "local":
            backend["model_id"] = two_b.model_id
    # Decision 659: the count block's own local VLM follows the vision identity too.
    payload["count_verification"]["local_vlm"]["model_id"] = two_b.model_id
    for provider in payload["vlm"]["providers"].values():
        provider.update(
            family=two_b.family,
            variant=two_b.variant,
            model_id=two_b.model_id,
            artifact_repository=two_b.repository,
            artifact_revision=two_b.revision,
            artifact_hashes={"checkpoint": two_b.model_sha256, "projector": two_b.projector_sha256},
        )
    assert _validate(payload).verification.model_id == two_b.model_id


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("mmproj_sha256", "e" * 64),
        ("gguf_sha256", "f" * 64),
        ("artifact_revision", "0" * 40),
        ("mmproj_filename", "mmproj-BF16.gguf"),
    ],
)
def test_the_27b_vision_pair_refuses_a_value_that_is_not_the_registered_artifact(
    project_root: Path, field: str, value: str
) -> None:
    payload = _payload(project_root)
    payload["vision"][field] = value
    with pytest.raises(ValidationError):
        _validate(payload)


def test_the_profile_refuses_a_missing_independence_scope_and_a_split_vlm_identity(
    project_root: Path,
) -> None:
    missing = _payload(project_root)
    del missing["verification"]["independence_scope"]
    with pytest.raises(ValidationError, match=r"independence_scope"):
        _validate(missing)
    split = _payload(project_root)
    split["verification"]["model_id"] = APPROVED_QWEN_MODEL_ID
    with pytest.raises(ValidationError):
        _validate(split)


def test_profile_gpu_topology_defaults_to_one_h200(project_root: Path) -> None:
    execution = load_runtime_settings(PROFILE, project_root).settings.execution
    assert (execution.gpu_ids, execution.max_gpu_workers) == ((0,), 1)


@pytest.mark.parametrize("ids", [(0, 1), (0, 1, 2, 3), (2, 5), tuple(range(8))])
def test_explicit_multi_gpu_topology_loads_without_source_edits(
    project_root: Path, ids: tuple[int, ...]
) -> None:
    payload = _payload(project_root)
    assert _validate(_set_topology(payload, ids)).execution.gpu_ids == ids


def test_execution_ids_without_the_matching_vlm_devices_are_refused(project_root: Path) -> None:
    """A selected GPU the managed VLM would not use fails clearly (R-132)."""

    payload = _payload(project_root)
    payload["execution"].update(gpu_ids=(0, 1), max_gpu_workers=2)
    with pytest.raises(ValidationError, match="managed Qwen devices must match execution GPU IDs"):
        _validate(payload)


@pytest.mark.parametrize(
    "execution",
    [
        {"gpu_ids": (0, 1), "max_gpu_workers": 1},
        {"gpu_ids": (0, 0), "max_gpu_workers": 2},
        {"gpu_ids": (0,), "max_gpu_workers": 2},
        {"gpu_ids": (0, 1), "max_gpu_workers": 0},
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
    worker_delta=st.integers(min_value=-2, max_value=2),
)
def test_execution_topology_invariant(ids: list[int], worker_delta: int) -> None:
    """Accepted iff ids are unique and the worker count equals their number."""

    workers = len(ids) + worker_delta
    unique = len(set(ids)) == len(ids)
    valid = unique and workers == len(ids)
    kwargs = {"gpu_ids": tuple(ids), "max_gpu_workers": workers}
    if workers < 0:
        with pytest.raises(ValidationError):
            make_execution_settings(**kwargs)
    elif valid:
        assert make_execution_settings(**kwargs).gpu_ids == tuple(ids)
    else:
        with pytest.raises(ValidationError):
            make_execution_settings(**kwargs)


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
    _select_resource_gpus(section(payload), (1,))
    local = payload["editor"]["local"]
    for mirror in payload["editor"]["local_services"].values():
        # ``editor.local`` may mirror a ``local_services`` entry on one listener URL.
        if name == "editor.local" and mirror["base_url"] == local["base_url"]:
            _select_resource_gpus(mirror, (1,))
    with pytest.raises(ValidationError, match=r"outside execution.gpu_ids"):
        _validate(payload)


def test_embedding_outside_the_host_gpus_is_refused(project_root: Path) -> None:
    payload = _payload(project_root)
    _select_embedding_gpus(payload, (1,))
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
    _select_resource_gpus(klein, tuple(section))
    klein["max_concurrent_requests"] = max(klein["max_concurrent_requests"], len(section))
    if set(section) <= set(host):
        selected = _validate(payload).editor.local_services[KLEIN_SERVICE].gpu_ids
        assert selected == tuple(sorted(section))
    else:
        with pytest.raises(ValidationError, match=r"outside execution.gpu_ids"):
            _validate(payload)


def test_standalone_service_profile_is_exempt_from_the_host_gpu_subset(project_root: Path) -> None:
    """A service profile runs on its own host, so its GPU list is its own (fix 3).

    ``model_copy`` skips the loader's role checks; only the host-subset validator is called.
    """

    settings = load_runtime_settings(PROFILE, project_root).settings
    current = settings.editor.local_services[KLEIN_SERVICE]
    assert current.resources is not None and current.vram_budget_bytes is not None
    on_gpu_3 = current.resources.model_copy(
        update={"gpu_ids": (3,), "gpu_vram_budget_bytes": {3: current.vram_budget_bytes}}
    )
    klein = current.model_copy(update={"resources": on_gpu_3})
    editor = settings.editor.model_copy(update={"local_services": {KLEIN_SERVICE: klein}})
    validator = RuntimeSettings.__pydantic_decorators__.model_validators[
        "validate_managed_gpu_sections_fit_the_host"
    ].func
    single_host = settings.model_copy(update={"editor": editor})
    with pytest.raises(ValueError, match=r"outside execution\.gpu_ids"):
        validator(single_host)
    standalone = single_host.model_copy(update={"service_profile": "editor"})
    assert validator(standalone) is standalone
