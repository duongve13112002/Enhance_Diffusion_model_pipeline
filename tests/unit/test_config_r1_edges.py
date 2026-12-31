from __future__ import annotations

from pathlib import Path

import pytest

from image_correction.config import (
    CorrectionCandidatePolicySettings,
    EditorServiceSelectionSettings,
    EditorSettings,
    GeminiEditorSettings,
    GeminiPlannerSettings,
    KnowledgeApiSettings,
    KnowledgeEmbeddingSettings,
    KnowledgeImportSettings,
    KnowledgeSettings,
    OpenAIImagesEditorSettings,
    RuntimeSettings,
    VisionSettings,
    load_runtime_settings,
)
from tests.config_factories import keep_unchanged_off_payload
from tests.support.embedding_service_profile import (
    embedding_service_payload,
    swap_in_managed_knowledge_embedding,
)
from tests.support.resource_profiles import embedding_resource_block
from tests.support.vlm_backend_profiles import with_gemini_planner


def _profile_payload(path: str) -> dict[str, object]:
    root = Path(__file__).resolve().parents[2]
    return load_runtime_settings(path, root).settings.model_dump(mode="python")


def _managed_dev_payload() -> dict[str, object]:
    """``configs/dev.yaml`` with the managed knowledge embedding it carried before decision 426."""

    payload = _profile_payload("configs/dev.yaml")
    swap_in_managed_knowledge_embedding(payload, Path(__file__).resolve().parents[2])
    return payload


def test_knowledge_index_accepts_non_default_build_budget_and_rejects_zero_weight() -> None:
    payload = _profile_payload("configs/dev.yaml")
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    index = knowledge["index"]
    assert isinstance(index, dict)
    index.update(build_timeout_seconds=2_400.5, lexical_weight=0.0, dense_weight=0.8)

    settings = RuntimeSettings.model_validate(payload)

    assert settings.knowledge is not None
    assert settings.knowledge.index.build_timeout_seconds == 2_400.5
    assert settings.knowledge.index.lexical_weight == 0.0
    assert settings.knowledge.index.dense_weight == 0.8

    index["dense_weight"] = 0.0
    with pytest.raises(ValueError, match="at least one knowledge index weight"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("nan"), float("inf")])
def test_knowledge_index_rejects_nonfinite_or_non_positive_build_deadlines(
    timeout: float,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["knowledge"]["index"]["build_timeout_seconds"] = timeout

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("timeout", [86_400.5, 1e9, 1e18])
def test_knowledge_index_build_deadline_has_no_source_ceiling(timeout: float) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["knowledge"]["index"]["build_timeout_seconds"] = timeout

    settings = RuntimeSettings.model_validate(payload)

    assert settings.knowledge is not None
    assert settings.knowledge.index.build_timeout_seconds == timeout


def test_standalone_embedding_api_enforces_cross_component_admission_and_deadlines() -> None:
    payload = embedding_service_payload(Path(__file__).resolve().parents[2])
    service = payload["embedding"]["api"]
    embedding = payload["embedding"]["engine"]
    service.update(
        max_concurrent_requests=3,
        request_timeout_seconds=210.0,
        cleanup_timeout_seconds=9.0,
        server_graceful_shutdown_seconds=12,
        port=8094,
    )
    embedding.update(max_concurrent_requests=3, request_timeout_seconds=180.0)
    payload["scaling"]["drain_deadline_seconds"] = 210

    settings = RuntimeSettings.model_validate(payload)

    assert settings.embedding is not None
    assert settings.embedding.api.port == 8094
    assert settings.embedding.api.request_timeout_seconds == 210.0

    service["max_concurrent_requests"] = 4
    with pytest.raises(ValueError, match="admission exceeds scheduler concurrency"):
        RuntimeSettings.model_validate(payload)

    service["max_concurrent_requests"] = 3
    service["request_timeout_seconds"] = 179.0
    with pytest.raises(ValueError, match="cannot undercut inference deadline"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("managed", [False, True])
def test_knowledge_profile_refuses_an_embedded_http_listener(managed: bool) -> None:
    root = Path(__file__).resolve().parents[2]
    payload = _managed_dev_payload() if managed else _profile_payload("configs/dev.yaml")
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    RuntimeSettings.model_validate(payload)

    standalone = embedding_service_payload(root)
    knowledge["embedding_service"] = standalone["embedding"]["api"]
    with pytest.raises(ValueError, match="standalone embedding service profile"):
        KnowledgeSettings.model_validate(knowledge)
    del knowledge["embedding_service"]
    with pytest.raises(ValueError, match="knowledge profile must declare every setting"):
        RuntimeSettings.model_validate(payload)


def test_knowledge_api_public_limits_cannot_exceed_transport_or_index_contract() -> None:
    payload = _profile_payload("configs/dev.yaml")
    api = payload["knowledge"]["api"]
    api["public_max_payload_bytes"] = 1_024
    api["public_page_size"] = 12
    api["public_retrieval_default_limit"] = 5
    api["public_retrieval_max_limit"] = 12
    # A conflict payload must fit the public payload boundary (D7 curation limits).
    api["curation_limits"]["max_conflict_payload_bytes"] = 1_025
    with pytest.raises(
        ValueError, match="conflict payload limit exceeds the public payload boundary"
    ):
        RuntimeSettings.model_validate(payload)
    api["curation_limits"]["max_conflict_payload_bytes"] = 1_024

    settings = RuntimeSettings.model_validate(payload)

    assert settings.knowledge is not None
    assert settings.knowledge.api.public_page_size == 12
    assert settings.knowledge.api.public_retrieval_max_limit == 12
    assert settings.knowledge.api.curation_limits.max_conflict_payload_bytes == 1_024

    api["public_retrieval_default_limit"] = 13
    with pytest.raises(ValueError, match="retrieval default exceeds its maximum"):
        RuntimeSettings.model_validate(payload)

    api["public_retrieval_default_limit"] = 5
    api["enable_bundles"] = False
    with pytest.raises(ValueError, match="capabilities must be enabled together"):
        RuntimeSettings.model_validate(payload)


def test_external_knowledge_embedding_retries_are_a_profile_value_that_fits_the_deadline() -> None:
    payload = _profile_payload("configs/external-knowledge.example.yaml")
    knowledge = payload["knowledge"]
    assert knowledge["embedding"]["transport_retries"] == 0
    assert knowledge["embedding"]["request_timeout_seconds"] == 60.0
    assert knowledge["api"]["request_timeout_seconds"] == 120.0

    # 2 x 60 s fits the 120 s API deadline exactly; 3 x 60 s does not.
    knowledge["embedding"]["transport_retries"] = 1
    settings = RuntimeSettings.model_validate(payload)
    assert settings.knowledge is not None
    assert settings.knowledge.embedding.transport_retries == 1
    knowledge["embedding"]["transport_retries"] = 2
    with pytest.raises(ValueError, match="exceeds the enclosing knowledge deadline"):
        RuntimeSettings.model_validate(payload)
    knowledge["embedding"]["request_timeout_seconds"] = 40.0
    RuntimeSettings.model_validate(payload)


def test_embedding_retries_without_any_concept_route_are_judged_against_the_api_deadline() -> None:
    # Regression (R3 batch 3): with no concept route the deadline list held one float and
    # ``min`` of a lone float raised a raw TypeError instead of a load decision.
    payload = _profile_payload("configs/external-knowledge.example.yaml")
    knowledge = payload["knowledge"]
    assert knowledge.get("concept_retrieval") is None and knowledge.get("concept_pool") is None
    knowledge["embedding"]["transport_retries"] = 1
    RuntimeSettings.model_validate(payload)
    knowledge["embedding"]["transport_retries"] = 2
    with pytest.raises(ValueError, match="exceeds the enclosing knowledge deadline"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", [-1, 1.0, True, "1", None])
def test_external_knowledge_embedding_retries_refuse_a_missing_or_invalid_value(
    value: object,
) -> None:
    embedding = _profile_payload("configs/external-knowledge.example.yaml")["knowledge"][
        "embedding"
    ]
    embedding["transport_retries"] = value
    with pytest.raises(ValueError, match=r"transport_retries|requires every protocol setting"):
        KnowledgeEmbeddingSettings.model_validate(embedding)
    del embedding["transport_retries"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        KnowledgeEmbeddingSettings.model_validate(embedding)


@pytest.mark.parametrize("model", ["bad\nmodel", "bad\tmodel", "bad\x7fmodel", "bad model"])
def test_external_knowledge_embedding_refuses_an_unbounded_model_identifier(model: str) -> None:
    embedding = _profile_payload("configs/external-knowledge.example.yaml")["knowledge"][
        "embedding"
    ]
    embedding["model"] = model
    with pytest.raises(ValueError):
        KnowledgeEmbeddingSettings.model_validate(embedding)


def test_a_managed_knowledge_embedding_claims_no_transport_retries() -> None:
    embedding = _managed_dev_payload()["knowledge"]["embedding"]
    assert embedding["provider"] == "managed_local" and embedding["transport_retries"] is None
    embedding["transport_retries"] = 0
    with pytest.raises(ValueError, match="cannot claim an external endpoint"):
        KnowledgeEmbeddingSettings.model_validate(embedding)


@pytest.mark.parametrize(
    ("mode", "service_ids", "error"),
    [
        ("single", ("sdxl", "flux"), "exactly one service"),
        ("ordered", ("sdxl", "sdxl"), "must be unique"),
        ("capability_aware", ("../sdxl",), "service ID is invalid"),
    ],
)
def test_candidate_policy_rejects_ambiguous_or_hostile_route_lists(
    mode: str,
    service_ids: tuple[str, ...],
    error: str,
) -> None:
    with pytest.raises(ValueError, match=error):
        CorrectionCandidatePolicySettings(
            mode=mode, ordered_service_ids=service_ids, fallback_service_ids=()
        )


def test_candidate_policy_preserves_explicit_non_default_ordered_route() -> None:
    policy = CorrectionCandidatePolicySettings(
        mode="capability_aware",
        ordered_service_ids=("local-primary", "external-review"),
        fallback_service_ids=(),
    )

    assert policy.mode == "capability_aware"
    assert policy.ordered_service_ids == ("local-primary", "external-review")


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"model_id": "bad model"}, "identity is invalid"),
        ({"resource_domain": "../shared gpu"}, "identity is invalid"),
        ({"evaluation_only": True}, "cannot be production eligible"),
        ({"backend": "gemini"}, "project editor service backend is invalid"),
        ({"base_url": None}, "requires an endpoint"),
        ({"allow_remote_endpoint": True}, "requires a credential"),
        ({"service_api_key_file": ".secrets/dummy"}, "cannot use a remote credential"),
        (
            {"protocol": "gemini_interactions", "backend": "sdxl_inpainting"},
            "Gemini editor route must use its configured hosted boundary",
        ),
        (
            {"protocol": "openai_images_edit", "backend": "external"},
            "OpenAI Images route must use its configured adapter boundary",
        ),
    ],
)
def test_editor_route_rejects_ambiguous_identity_transport_and_eligibility(
    overrides: dict[str, object],
    error: str,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    route = payload["editor"]["services"]["sdxl"]
    route.update(overrides)
    with pytest.raises(ValueError, match=error):
        EditorServiceSelectionSettings.model_validate(route)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        (
            "correction.candidate_policy.ordered_service_ids",
            ["not-registered"],
            "unknown editor service",
        ),
        ("editor.services.flux2-klein-images-edit.enabled", False, "disabled editor service"),
        ("correction.technical_verification", {}, "requires technical verification profiles"),
        ("execution.max_concurrent_requests", 1, "cannot undercut correction admission"),
        ("requirement_planner", None, "requires configured requirement planning"),
    ],
)
def test_correction_composition_rejects_missing_or_incompatible_runtime_binding(
    field: str,
    value: object,
    error: str,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    # Placement has its own validators; these cases isolate correction composition.
    payload["placement_planning"] = None
    payload["correction"]["review"]["automatic_add"]["enabled"] = False
    payload["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    parts = field.split(".")
    parent = payload
    for part in parts[:-1]:
        parent = parent[part]
    parent[parts[-1]] = value
    with pytest.raises(ValueError, match=error):
        RuntimeSettings.model_validate(payload)


def test_editor_service_names_reject_path_like_route_keys() -> None:
    payload = _profile_payload("configs/dev.yaml")
    editor = payload["editor"]
    editor["services"]["../shadow"] = editor["services"].pop("sdxl")
    with pytest.raises(ValueError, match="editor service key is invalid"):
        EditorSettings.model_validate(editor)


def _with_gemini_evaluation_route() -> dict[str, object]:
    payload = _profile_payload("configs/dev.yaml")
    payload["policy"]["allow_cloud"] = True
    payload["editor"]["services"]["gemini-eval"] = {
        "verify_with_diagnostic_support": False,
        "protocol": "gemini_interactions",
        "backend": "gemini",
        "model_id": payload["editor"]["gemini"]["model"],
        "base_url": None,
        "allow_remote_endpoint": False,
        "service_api_key_file": None,
        "tls_ca_bundle_file": None,
        "enabled": True,
        "production_eligible": False,
        "evaluation_only": True,
        "resource_domain": "paid-cloud",
        "gemini_mask_transport": "none",
    }
    return payload


@pytest.mark.parametrize(
    ("mutation", "error"),
    [
        ("missing_adapter", "requires its configured adapter"),
        ("wrong_model", "model identity changed"),
        ("cloud_disallowed", "requires cloud policy approval"),
    ],
)
def test_gemini_candidate_route_requires_matching_explicit_cloud_authority(
    mutation: str,
    error: str,
) -> None:
    payload = _with_gemini_evaluation_route()
    if mutation == "missing_adapter":
        payload["editor"]["gemini"] = None
    elif mutation == "wrong_model":
        payload["editor"]["services"]["gemini-eval"]["model_id"] = "different-image-model"
    else:
        payload["policy"]["allow_cloud"] = False
    with pytest.raises(ValueError, match=error):
        RuntimeSettings.model_validate(payload)


def test_automatic_review_rejects_evaluation_only_route_even_with_cloud_policy() -> None:
    payload = _with_gemini_evaluation_route()
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = ["gemini-eval"]
    payload["correction"]["technical_verification"]["gemini-eval"] = payload["correction"][
        "technical_verification"
    ]["sdxl-images-edit"]
    # native_only isolates the non-production rule from the composite review-evidence rule.
    payload["correction"]["preservation"]["gemini-eval"] = {
        "max_resolution": None,
        "strategy": "native_only",
        "mask_dilation_px": 0,
        "mask_dilation_scope": "all",
        "inner_feather_px": None,
        "png_compress_level": None,
        "max_feather_pixel_passes": None,
        "candidate_color_metadata": None,
        "restore_resample": None,
        "source_resample": None,
        "keep_unchanged": keep_unchanged_off_payload(),
    }
    payload["correction"]["edit_batching"]["max_edits_per_request_by_route"]["gemini-eval"] = 5
    payload["correction"]["review"]["mode"] = "automatic"
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(payload)


def test_correction_service_rejects_occupied_port_and_undercut_planner_deadline() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["service"]["port"] = payload["knowledge"]["api"]["port"]
    with pytest.raises(ValueError, match="port collides"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    # The placement deadline budget is tested with the placement settings.
    payload["placement_planning"] = None
    payload["correction"]["review"]["automatic_add"]["enabled"] = False
    payload["correction"]["service"]["planning_timeout_seconds"] = 1.0
    with pytest.raises(ValueError, match="cannot undercut planner deadline"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("model", "another-embedding-model", "approved artifact"),
        ("snapshot_path", None, "requires every local setting"),
        (
            "endpoints",
            [{"url": "https://embeddings.example/v1"}],
            "cannot claim an external endpoint|need a dispatch block",
        ),
        ("allow_download", False, "Extra inputs"),
        ("device_ids", ["CUDA0", "CUDA0"], r"no longer accepts device_ids .*resources\.gpu_ids"),
        ("worker_count", 2, r"no longer accepts worker_count .*resources\.workers_per_gpu"),
        ("unload_when_idle", True, r"no longer accepts unload_when_idle"),
    ],
)
def test_managed_embedding_profile_rejects_identity_resource_and_provider_drift(
    field: str,
    value: object,
    error: str,
) -> None:
    embedding = _managed_dev_payload()["knowledge"]["embedding"]
    embedding[field] = value
    with pytest.raises(ValueError, match=error):
        KnowledgeEmbeddingSettings.model_validate(embedding)


def test_embedding_aggregate_character_limit_cannot_undercut_one_input() -> None:
    embedding = _managed_dev_payload()["knowledge"]["embedding"]
    embedding["max_input_characters"] = 10_000
    embedding["max_total_characters"] = 9_999
    with pytest.raises(ValueError, match="total character budget cannot be smaller"):
        KnowledgeEmbeddingSettings.model_validate(embedding)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("device_ids", ["CUDA0"], "no longer accepts device_ids"),
        ("resources", embedding_resource_block(()), "cannot claim managed model resources"),
        ("backend_revision", "invalid/revision", "revision must be explicit and bounded"),
        ("capability_evidence_sha256", "X" * 64, "SHA-256 is invalid"),
        # Decision 426: the https example host is not loopback, so the flag stays required.
        ("allow_remote_endpoint", False, "non-loopback base_url requires explicit authorization"),
        ("endpoints", [], "requires every protocol setting|dispatch needs endpoints"),
    ],
)
def test_external_embedding_profile_rejects_ambiguous_local_or_remote_identity(
    field: str,
    value: object,
    error: str,
) -> None:
    embedding = _profile_payload("configs/external-knowledge.example.yaml")["knowledge"][
        "embedding"
    ]
    embedding[field] = value
    with pytest.raises(ValueError, match=error):
        KnowledgeEmbeddingSettings.model_validate(embedding)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("trusted_gateway_required", True, "cannot mint a development curator identity"),
        ("development_actor_id", "bad actor", "development curator identity is invalid"),
        ("cleanup_timeout_seconds", 120.0, "cleanup timeout must be smaller"),
        ("server_graceful_shutdown_seconds", 1, "shutdown must cover"),
        ("max_response_bytes", 1_024, "payload limit exceeds"),
        ("request_timeout_seconds", 1.0, "public request timeout exceeds"),
        ("record_scan_limit", 10, "page size exceeds"),
    ],
)
def test_knowledge_api_profile_rejects_unsafe_public_or_gateway_limits(
    field: str,
    value: object,
    error: str,
) -> None:
    api = _profile_payload("configs/dev.yaml")["knowledge"]["api"]
    api[field] = value
    if field == "request_timeout_seconds":
        api["cleanup_timeout_seconds"] = 0.5
    with pytest.raises(ValueError, match=error):
        KnowledgeApiSettings.model_validate(api)


def test_development_curator_identity_cannot_be_exposed_on_remote_bind() -> None:
    api = _profile_payload("configs/dev.yaml")["knowledge"]["api"]
    api.update(bind_host="0.0.0.0", allow_remote_bind=True)
    # R2 WP12-A1: a remote bind first needs service TLS and an inbound key.
    with pytest.raises(ValueError, match="non-loopback knowledge API bind requires service TLS"):
        KnowledgeApiSettings.model_validate(api)
    api.update(
        inbound_api_key_file="./.secrets/knowledge.api-key",
        tls={
            "mode": "service",
            "certificate_file": "./.secrets/knowledge.crt",
            "private_key_file": "./.secrets/knowledge.key",
            "trusted_proxy_addresses": [],
        },
    )
    with pytest.raises(ValueError, match="development identity requires a plain loopback"):
        KnowledgeApiSettings.model_validate(api)


def test_knowledge_public_index_bound_fails_before_service_start() -> None:
    payload = _managed_dev_payload()
    payload["knowledge"]["index"]["per_requirement_limit"] = 19
    with pytest.raises(ValueError, match="public retrieval maximum exceeds the index result limit"):
        RuntimeSettings.model_validate(payload)


def test_disabled_correction_service_rejects_durable_runtime_composition() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["service"]["enabled"] = False
    with pytest.raises(ValueError, match="configured correction runtime must enable"):
        RuntimeSettings.model_validate(payload)


def test_edit_rounds_are_decoupled_from_routes_and_bound_the_candidate_budget() -> None:
    """Decision 282c: rounds re-edit with one route; each round must fit the stage."""

    payload = _profile_payload("configs/dev.yaml")
    policy = payload["correction"]["candidate_policy"]
    assert list(policy["ordered_service_ids"]) == ["flux2-klein-images-edit"]
    assert payload["execution"]["max_edit_rounds"] == 2
    RuntimeSettings.model_validate(payload)
    # One round no longer has to cover a route count.
    payload["execution"]["max_edit_rounds"] = 1
    RuntimeSettings.model_validate(payload)
    # 300 s support + 3 x 480 s editor deadline + 20 s cleanup exceeds the 1400 s stage.
    payload["execution"]["max_edit_rounds"] = 3
    with pytest.raises(ValueError, match="every edit round's editor"):
        RuntimeSettings.model_validate(payload)
    payload["correction"]["service"]["candidate_timeout_seconds"] = 1_760.0
    payload["correction"]["service"]["job_timeout_seconds"] = 3_000.0
    # S2: the drain covers the longer candidate stage.
    payload["scaling"]["drain_deadline_seconds"] = 1_760
    assert RuntimeSettings.model_validate(payload).execution.max_edit_rounds == 3
    payload["execution"]["max_edit_rounds"] = 2
    del payload["correction"]["technical_verification"]["flux2-klein-images-edit"]
    del payload["correction"]["preservation"]["flux2-klein-images-edit"]
    del payload["correction"]["edit_batching"]["max_edits_per_request_by_route"][
        "flux2-klein-images-edit"
    ]
    with pytest.raises(ValueError, match="lacks technical verification settings"):
        RuntimeSettings.model_validate(payload)


def test_gemini_planner_transport_retries_are_a_counted_profile_value() -> None:
    block = with_gemini_planner(_profile_payload("configs/dev.yaml"))["requirement_planner"][
        "gemini_planner"
    ]
    assert block["transport_retries"] == 0
    block["transport_retries"] = 2
    assert GeminiPlannerSettings.model_validate(block).transport_retries == 2
    for bad in (-1, True, 1.0, "1", None):
        block["transport_retries"] = bad
        with pytest.raises(ValueError, match="transport_retries"):
            GeminiPlannerSettings.model_validate(block)
    del block["transport_retries"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        GeminiPlannerSettings.model_validate(block)


def test_knowledge_import_rejects_duplicate_media_validators() -> None:
    limits = _profile_payload("configs/dev.yaml")["knowledge"]["import_limits"]
    first_media_type = limits["allowed_media_types"][0]
    limits["allowed_media_types"] = [first_media_type, first_media_type]
    with pytest.raises(ValueError, match="media types must be unique"):
        KnowledgeImportSettings.model_validate(limits)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("transport_retries", -1, "transport_retries"),
        ("transport_retries", True, "transport_retries"),
        ("transport_retries", 10**9, "cannot cover one call with its transport_retries"),
        ("max_total_image_bytes", 1, "total image budget cannot be smaller"),
    ],
)
def test_gemini_editor_budget_and_retry_contracts_are_explicit(
    field: str,
    value: object,
    error: str,
) -> None:
    editor = _profile_payload("configs/dev.yaml")["editor"]["gemini"]
    editor[field] = value
    with pytest.raises(ValueError, match=error):
        GeminiEditorSettings.model_validate(editor)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"transport_retries": -1}, "greater than or equal to 0"),
        ({"transport_retries": True}, "valid integer"),
        ({"provider_id": "bad provider"}, "provider_id is invalid"),
        ({"fixed_output_width": 1_024}, "must be configured together"),
        (
            {"fixed_output_width": 4_096, "fixed_output_height": 4_097},
            "geometry exceeds the output pixel budget",
        ),
        ({"max_total_input_bytes": 1}, "total input budget cannot be smaller"),
    ],
)
def test_openai_images_editor_rejects_unsafe_external_identity_or_geometry(
    overrides: dict[str, object],
    error: str,
) -> None:
    editor = _profile_payload("configs/external-openai-images.example.yaml")["editor"][
        "openai_images"
    ]
    editor.update(overrides)
    with pytest.raises(ValueError, match=error):
        OpenAIImagesEditorSettings.model_validate(editor)


def test_vision_and_images_edit_transport_retries_are_required_profile_values() -> None:
    # Decision 369 (Q3): the SDK's documented ``max_retries``; a non-default value is
    # kept on self-hosted bindings and a missing one is refused, never defaulted.
    dev = _profile_payload("configs/dev.yaml")
    route = dev["editor"]["openai_images_routes"]["flux2-klein-images-edit"]
    assert route["data_boundary"] == "self_hosted"
    for model, payload in ((VisionSettings, dev["vision"]), (OpenAIImagesEditorSettings, route)):
        assert model.model_validate({**payload, "transport_retries": 2}).transport_retries == 2
        missing = {key: value for key, value in payload.items() if key != "transport_retries"}
        with pytest.raises(ValueError, match=r"transport_retries|declare every setting"):
            model.model_validate(missing)


def test_a_third_party_images_edit_binding_refuses_sdk_retries() -> None:
    # Safety-bound (review F1): SDK re-sends of a paid third-party call are ambiguous and
    # uncounted, so the shared binding and every route entry refuse transport_retries > 0.
    editor = _profile_payload("configs/external-openai-images.example.yaml")["editor"]
    shared = editor["openai_images"]
    assert shared["data_boundary"] == "third_party" and shared["transport_retries"] == 0
    with pytest.raises(ValueError, match="third-party Images Edit binding cannot set"):
        OpenAIImagesEditorSettings.model_validate({**shared, "transport_retries": 1})
    routed = {
        **editor,
        "openai_images_routes": {"paid-route": {**shared, "transport_retries": 1}},
    }
    with pytest.raises(ValueError, match="third-party Images Edit binding cannot set"):
        EditorSettings.model_validate(routed)
    assert OpenAIImagesEditorSettings.model_validate(shared).transport_retries == 0


@pytest.mark.parametrize("element", [None, 7, True, "../qwen-image-images-edit"])
def test_dev_candidate_order_rejects_invalid_element(element: object) -> None:
    payload = _profile_payload("configs/dev.yaml")
    ordered = list(payload["correction"]["candidate_policy"]["ordered_service_ids"])
    ordered[0] = element
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = ordered
    with pytest.raises(ValueError, match=r"string_type|service ID is invalid"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "route_ids", "error"),
    [
        ("ordered_service_ids", ["flux2-klein-images-edit"] * 2, "must be unique"),
        ("ordered_service_ids", ["unknown-images-edit"], "unknown editor service"),
        ("fallback_service_ids", ["flux2-klein-images-edit"], "repeats an ordered editor"),
        ("fallback_service_ids", ["sdxl-images-edit"] * 2, "must be unique"),
        ("fallback_service_ids", ["unknown-images-edit"], "unknown editor service"),
        ("fallback_service_ids", ["../sdxl-images-edit"], "service ID is invalid"),
        ("fallback_service_ids", [7], "string_type"),
    ],
)
def test_dev_route_chain_rejects_duplicate_unknown_or_invalid_ids(
    field: str, route_ids: list[object], error: str
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["candidate_policy"][field] = route_ids
    with pytest.raises(ValueError, match=error):
        RuntimeSettings.model_validate(payload)


def test_single_candidate_policy_refuses_a_fallback_list() -> None:
    with pytest.raises(ValueError, match="exactly one service"):
        CorrectionCandidatePolicySettings(
            mode="single",
            ordered_service_ids=("local-primary",),
            fallback_service_ids=("local-fallback",),
        )


@pytest.mark.parametrize(
    ("rounds", "error"),
    [
        (0, "greater_than_equal"),
        (-1, "greater_than_equal"),
        (3.0, "int_type"),
        (3.5, "int_type"),
        ("3", "int_type"),
        (True, "int_type"),
        (3, "every edit round's editor"),
    ],
)
def test_dev_edit_rounds_refuse_invalid_or_unbudgeted_values(rounds: object, error: str) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["execution"]["max_edit_rounds"] = rounds
    with pytest.raises(ValueError, match=error):
        RuntimeSettings.model_validate(payload)


def test_dev_non_default_rounds_route_order_and_fallback_are_preserved() -> None:
    payload = _profile_payload("configs/dev.yaml")
    ordered = ("sdxl-images-edit",)
    fallback = ("qwen-image-images-edit", "flux2-klein-images-edit")
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = ordered
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = fallback
    payload["execution"]["max_edit_rounds"] = 1
    # Three ordered candidate stages leave the 4500 s dev job no room for the 720 s
    # multi-kind planning stage (decision 282b), so this override places one kind.
    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    policy = settings.correction.candidate_policy
    assert policy.ordered_service_ids == ordered
    assert policy.fallback_service_ids == fallback
    assert policy.route_chain == (*ordered, *fallback)
    assert settings.execution.max_edit_rounds == 1
    # A populated fallback list is part of the dumped settings (and so the hash).
    dumped = settings.model_dump(mode="json")["correction"]["candidate_policy"]
    assert dumped["fallback_service_ids"] == list(fallback)
