from __future__ import annotations

import hashlib
import json
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from prompt_token_fakes import fake_contract
from pydantic import ValidationError
from test_openai_images_editor import expected_reference_projection

from image_correction.config import (
    WEELLM_REVISION,
    EditorSettings,
    OpenAIImagesEditorSettings,
    load_runtime_settings,
)
from image_correction.external_openai_services import (
    MAX_CAPABILITY_EVIDENCE_BYTES,
    OPENAI_IMAGES_EXTENSION_POLICY,
    ExternalServiceConfigurationError,
    load_openai_images_capability_evidence,
    managed_listener_for,
    openai_images_config_from_settings,
)
from image_correction.openai_images_editor import (
    OpenAIImagesEditCapabilityEvidence,
    OpenAIImagesEditConfig,
    managed_listener_budget,
)


def evidence_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "reference_manifest_required": False,
        "evidence_revision": "openai_images_edit_probe_v5",
        "report_sha256": "a" * 64,
        "protocol": "openai_images_edit",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/images/edits",
        "base_url": "https://images.internal.example:8443/v1",
        "data_boundary": "self_hosted",
        "model": "reviewed-image-edit-model",
        "model_variant": "flux2-klein-4b",
        "provider_id": "reviewed-provider",
        "capability_id": "reviewed-capability",
        "backend_id": "reviewed-backend",
        "model_revision": "reviewed-model-revision",
        "runtime_id": "reviewed-runtime",
        "runtime_revision": "reviewed-runtime-revision",
        "mask_transport": "none",
        "mask_encoding": "none",
        "extension_fields_tested": ["seed"],
        "source_size_multiple": 1,
        "qualification_kind": "contract_probe",
        "production_qualified": False,
        "reference_support": "none",
        "max_reference_images": 0,
        "canvas_modes": ["source_size"],
        "fixed_output_size": None,
        "cancellation": "none",
        "idempotency": "none",
        "concurrency_mode": "request_overlap",
        "output_format": "png",
        "source_edit_tested": True,
        "base64_output_tested": True,
        "model_identity_verified": True,
        "mask_empty_full_partial_tested": False,
        "mask_source_canvas_tested": False,
        "observed_reference_images": 0,
        "observed_concurrent_requests": 2,
        "capacity_rejection_observed": False,
        "managed_listener_budget": None,
    }
    payload.update(overrides)
    payload.setdefault(
        "reference_prompt_projection",
        expected_reference_projection(payload["model_variant"], payload["max_reference_images"]),
    )
    flux = str(payload["model_variant"]).startswith("flux2-klein-")
    payload.setdefault(
        "prompt_projection",
        (
            "flux_reference_compact_v2"
            if flux and payload["max_reference_images"]
            else "flux_correction_compact_v1"
            if flux
            else "edit_instruction_v06"
        ),
    )
    payload.setdefault("prompt_contract", fake_contract().model_dump(mode="json") if flux else None)
    return payload


def image_settings(**overrides: Any) -> OpenAIImagesEditorSettings:
    values: dict[str, Any] = {
        "reference_manifest_required": False,
        # Required keys of decisions 1216 and 1217: the source encoding is admitted as sent.
        "edit_source_orientation": "preserve_bytes",
        "reference_transfer": None,
        "protocol": "openai_images_edit",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/images/edits",
        "base_url": "https://images.internal.example:8443/v1",
        "allow_remote_endpoint": True,
        "service_api_key_file": "./.secrets/openai-images-service.api-key",
        "tls_ca_bundle_file": None,
        "data_boundary": "self_hosted",
        "model": "reviewed-image-edit-model",
        "model_variant": "flux2-klein-4b",
        "model_license_acknowledgement": None,
        "provider_id": "reviewed-provider",
        "runtime_id": "reviewed-runtime",
        "runtime_revision": "reviewed-runtime-revision",
        "mask_encoding": "none",
        "extension_fields": [],
        "source_size_multiple": 1,
        "production_qualification": "none",
        "output_format": "png",
        "fixed_output_width": None,
        "fixed_output_height": None,
        "max_reference_images": 0,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 12.5,
        "max_input_image_bytes": 1_024,
        "max_total_input_bytes": 2_048,
        "max_input_pixels": 1_000,
        "max_response_bytes": 4_096,
        "max_candidate_bytes": 1_024,
        "max_output_pixels": 1_000,
        "max_prompt_characters": 16_384,
        "transport_retries": 0,
        "backend_extension_policy": "forbid",
        "capability_evidence_path": "./runs/capability-evidence/openai-images.json",
        "capability_evidence_sha256": "0" * 64,
        # WP12-B2c QA P3-3 and decision 63: no cap and no raw ceiling without references.
        "reference_max_pixels": None,
        "max_raw_reference_pixels": None,
        "reference_size_policy": None,
        # Required key (cd343b60); null like dev.yaml's routes without a reference pixel cap.
        "reference_long_side": None,
        "reference_max_aspect_error": 0.02,
    }
    values.update(overrides)
    if values["data_boundary"] == "third_party" and "reference_transfer" not in overrides:
        # Decision 1217: a hosted binding declares its bounds, a self-hosted one declares null.
        values["reference_transfer"] = {
            "max_edge_px": 32,
            "min_edge_px": 1,
            "max_pixels": 1_000,
            "max_transfer_bytes": 1_024,
            "max_total_transfer_bytes": 2_048,
            "max_original_bytes": 10_000,
            "max_decode_pixels": 10_000,
            "max_total_decode_pixels": 20_000,
            "max_aspect_error": 0.02,
        }
    if "reference_size_policy" not in overrides and values["reference_max_pixels"] is not None:
        # Decision 447: the policy exists exactly with the cap.
        values["reference_size_policy"] = "one_size"
    # Decision 64 and WP12-B2d: a FLUX.2 Klein binding names its approved tokenizer unless
    # the profile runs the managed FLUX listener it targets, which only the profile knows.
    flux = str(values["model_variant"]).startswith("flux2-klein-")
    values.setdefault("prompt_tokenizer_path", FLUX_TOKENIZER if flux else None)
    values.setdefault(
        "prompt_projection", "flux_correction_compact_v1" if flux else "edit_instruction_v06"
    )
    values.setdefault("prompt_contract", fake_contract() if flux else None)
    return OpenAIImagesEditorSettings.model_validate(values)


FLUX_TOKENIZER = "./models/editors/flux2-klein-native-mask/components/tokenizer"


def test_prompt_tokenizer_path_is_a_required_key_valid_only_on_flux() -> None:
    """Decision 64: a required key, and a path only on a FLUX.2 Klein binding.

    Whether a FLUX.2 Klein binding needs one follows the listener it targets, which only
    the profile knows (R2 WP12-B2d; ``test_wp12_b2d_settings.py``), so a standalone binding
    accepts both; ``runtime_id`` decides nothing.
    """

    assert image_settings().prompt_tokenizer_path == FLUX_TOKENIZER
    for runtime_id in ("editor-serve", "reviewed-runtime"):
        with pytest.raises(ValidationError, match="project-local prompt tokenizer"):
            image_settings(runtime_id=runtime_id, prompt_tokenizer_path=None)
    with pytest.raises(ValidationError, match="project-local prompt tokenizer"):
        image_settings(
            data_boundary="third_party",
            model_variant="operator-declared",
            prompt_tokenizer_path=FLUX_TOKENIZER,
        )
    values = image_settings().model_dump(mode="python")
    del values["prompt_tokenizer_path"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        OpenAIImagesEditorSettings.model_validate(values)


def test_raw_reference_ceiling_is_required_with_the_cap_and_bounded() -> None:
    """Decision 63: the ceiling is at least ``reference_max_pixels`` and exists with it.

    Decision 315: the profile chooses how large a raw reference it will decode, so the source
    holds no upper bound (the former 64 MP check is gone).
    """

    capped = image_settings(
        max_reference_images=1,
        prompt_projection="flux_reference_compact_v2",
        reference_max_pixels=1_000,
        max_raw_reference_pixels=16_777_216,
    )
    assert (capped.reference_max_pixels, capped.max_raw_reference_pixels) == (1_000, 16_777_216)
    for updates, message in (
        ({"max_raw_reference_pixels": None}, "required by, and only valid with"),
        ({"max_raw_reference_pixels": 999}, "outside its supported range"),
        ({"max_raw_reference_pixels": 0}, "outside its supported range"),
        ({"max_raw_reference_pixels": -1}, "outside its supported range"),
    ):
        with pytest.raises(ValidationError, match=message):
            image_settings(
                max_reference_images=1,
                prompt_projection="flux_reference_compact_v2",
                reference_max_pixels=1_000,
                **{"max_raw_reference_pixels": 16_777_216, **updates},
            )
    with pytest.raises(ValidationError, match="required by, and only valid with"):
        image_settings(max_raw_reference_pixels=16_777_216)
    for raw_pixels in (67_108_865, 10**12):
        large = image_settings(
            max_reference_images=1,
            prompt_projection="flux_reference_compact_v2",
            reference_max_pixels=1_000,
            max_raw_reference_pixels=raw_pixels,
        )
        assert large.max_raw_reference_pixels == raw_pixels


def test_reference_size_policy_exists_exactly_with_the_cap_and_is_a_known_value() -> None:
    """Decision 447: ``one_size`` and ``per_reference`` are the only values, with the cap only."""

    flux = {
        "max_reference_images": 1,
        "prompt_projection": "flux_reference_compact_v2",
        "reference_max_pixels": 1_000,
        "max_raw_reference_pixels": 16_777_216,
    }
    for policy in ("one_size", "per_reference"):
        assert image_settings(**flux, reference_size_policy=policy).reference_size_policy == policy
    for invalid in (None, "", "uniform", "per-reference"):
        with pytest.raises(ValidationError):
            image_settings(**flux, reference_size_policy=invalid)
    with pytest.raises(ValidationError, match="required by, and only valid with"):
        image_settings(reference_size_policy="per_reference")


@pytest.mark.parametrize(
    "key", ["reference_max_pixels", "max_raw_reference_pixels", "reference_size_policy"]
)
def test_reference_cap_keys_are_required_without_a_source_default(key: str) -> None:
    """QA P3-3 and decision 63: omitting either key fails; neither has a source default."""

    for overrides in (
        {},
        {
            "max_reference_images": 1,
            "prompt_projection": "flux_reference_compact_v2",
            "reference_max_pixels": 1_000,
            "max_raw_reference_pixels": 16_777_216,
            "reference_size_policy": "per_reference",
        },
    ):
        values = image_settings(**overrides).model_dump(mode="python")
        del values[key]
        with pytest.raises(ValidationError, match="explicitly"):
            OpenAIImagesEditorSettings.model_validate(values)
    assert OpenAIImagesEditorSettings.model_fields[key].is_required()
    assert OpenAIImagesEditConfig.model_fields[key].is_required()


def test_openai_images_example_resolves_but_cannot_invent_evidence(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/external-openai-images.example.yaml", project_root)

    assert resolved.credential_paths["openai_images_service"].name == (
        "openai-images-service.api-key"
    )
    with pytest.raises(ExternalServiceConfigurationError, match="could not be loaded"):
        openai_images_config_from_settings(resolved)


def test_openai_images_evidence_load_failure_suppresses_private_path_context(
    project_tmp: Path,
) -> None:
    private_marker = "private-capability-location"
    missing = project_tmp / private_marker / "missing.json"

    with pytest.raises(ExternalServiceConfigurationError) as caught:
        load_openai_images_capability_evidence(missing, expected_sha256="0" * 64)

    rendered = "".join(
        traceback.format_exception(type(caught.value), caught.value, caught.value.__traceback__)
    )
    assert caught.value.__cause__ is None
    assert private_marker not in rendered


def test_openai_images_evidence_is_hash_bound_and_maps_exactly(project_tmp: Path) -> None:
    encoded = json.dumps(evidence_payload(), separators=(",", ":")).encode()
    evidence_path = project_tmp / "evidence.json"
    evidence_path.write_bytes(encoded)
    digest = hashlib.sha256(encoded).hexdigest()
    settings = image_settings(capability_evidence_sha256=digest)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(editor=EditorSettings(openai_images=settings)),
        component_paths={"openai_images_capability_evidence": evidence_path},
    )

    mapped = openai_images_config_from_settings(resolved)  # type: ignore[arg-type]

    assert mapped.capability_evidence.report_sha256 == "a" * 64
    assert mapped.model == "reviewed-image-edit-model"
    assert mapped.max_concurrent_requests == 2
    assert mapped.request_timeout_seconds == 12.5
    assert mapped.fixed_output_size is None
    assert mapped.runtime_id == "reviewed-runtime"
    assert mapped.runtime_revision == "reviewed-runtime-revision"
    assert mapped.mask_encoding == "none"
    assert mapped.extension_fields == frozenset()


def test_openai_images_refuses_another_backend_extension_policy(project_tmp: Path) -> None:
    # Protocol-bound marker: the validator already accepts only "forbid", so model_copy writes
    # the drift past it to prove the client's own fail-closed guard.
    encoded = json.dumps(evidence_payload(), separators=(",", ":")).encode()
    evidence_path = project_tmp / "evidence.json"
    evidence_path.write_bytes(encoded)
    settings = image_settings(capability_evidence_sha256=hashlib.sha256(encoded).hexdigest())

    def resolved_for(binding: OpenAIImagesEditorSettings) -> Any:
        return SimpleNamespace(
            settings=SimpleNamespace(
                editor=SimpleNamespace(openai_images=binding, local=None, local_services={})
            ),
            component_paths={"openai_images_capability_evidence": evidence_path},
        )

    assert settings.backend_extension_policy == OPENAI_IMAGES_EXTENSION_POLICY
    assert openai_images_config_from_settings(resolved_for(settings)).model
    drifted = settings.model_copy(update={"backend_extension_policy": "allow"})
    with pytest.raises(ExternalServiceConfigurationError, match="backend extension policy"):
        openai_images_config_from_settings(resolved_for(drifted))


def test_openai_images_maps_non_default_route_fields_and_rejects_unproven_ones(
    project_tmp: Path,
) -> None:
    third_party = {
        "data_boundary": "third_party",
        "model_variant": "operator-declared",
        "source_size_multiple": 16,
    }
    encoded = json.dumps(evidence_payload(**third_party), separators=(",", ":")).encode()
    evidence_path = project_tmp / "evidence.json"
    evidence_path.write_bytes(encoded)
    digest = hashlib.sha256(encoded).hexdigest()

    def resolved_for(**updates: Any) -> Any:
        values = {**third_party, **updates}
        settings = image_settings(capability_evidence_sha256=digest, **values)
        return SimpleNamespace(
            settings=SimpleNamespace(editor=EditorSettings(openai_images=settings)),
            component_paths={"openai_images_capability_evidence": evidence_path},
        )

    mapped = openai_images_config_from_settings(resolved_for(extension_fields=["seed"]))
    assert mapped.extension_fields == frozenset({"seed"})
    assert mapped.data_boundary == "third_party"
    assert mapped.model_variant == "operator-declared"
    assert mapped.source_size_multiple == 16
    assert mapped.production_qualification == "none"
    for drift in (
        {"data_boundary": "self_hosted", "model_variant": "flux2-klein-4b"},
        {"source_size_multiple": 8},
    ):
        with pytest.raises(ValidationError, match="belongs to another endpoint"):
            openai_images_config_from_settings(resolved_for(**drift))
    with pytest.raises(ValidationError, match="mask encoding disagrees"):
        openai_images_config_from_settings(resolved_for(mask_encoding="openai_alpha"))
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        openai_images_config_from_settings(resolved_for(runtime_id="other-runtime"))
    with pytest.raises(ValidationError, match="belongs to another endpoint"):
        openai_images_config_from_settings(resolved_for(runtime_revision="other-revision"))
    unproven = json.dumps(
        evidence_payload(**third_party, extension_fields_tested=[]), separators=(",", ":")
    ).encode()
    evidence_path.write_bytes(unproven)
    digest = hashlib.sha256(unproven).hexdigest()
    with pytest.raises(ValidationError, match="lacks capability evidence"):
        openai_images_config_from_settings(resolved_for(extension_fields=["seed"]))


@pytest.mark.parametrize(
    "encoded",
    [
        b'{"model":"one","model":"two"}',
        b'{"observed_concurrent_requests":NaN}',
        b"[]",
        b"\xff",
    ],
)
def test_openai_images_evidence_rejects_malformed_json(
    project_tmp: Path,
    encoded: bytes,
) -> None:
    path = project_tmp / "invalid.json"
    path.write_bytes(encoded)

    with pytest.raises(ExternalServiceConfigurationError, match="invalid"):
        load_openai_images_capability_evidence(
            path,
            expected_sha256=hashlib.sha256(encoded).hexdigest(),
        )


def test_openai_images_evidence_rejects_hash_and_size_before_parse(project_tmp: Path) -> None:
    path = project_tmp / "evidence.json"
    encoded = json.dumps(evidence_payload()).encode()
    path.write_bytes(encoded)
    with pytest.raises(ExternalServiceConfigurationError, match="hash"):
        load_openai_images_capability_evidence(path, expected_sha256="0" * 64)

    oversized = b"{" + b" " * MAX_CAPABILITY_EVIDENCE_BYTES
    path.write_bytes(oversized)
    with pytest.raises(ExternalServiceConfigurationError, match="size limit"):
        load_openai_images_capability_evidence(
            path,
            expected_sha256=hashlib.sha256(oversized).hexdigest(),
        )


def test_openai_images_route_fields_are_required_without_defaults() -> None:
    for name in (
        "data_boundary",
        "runtime_id",
        "runtime_revision",
        "mask_encoding",
        "extension_fields",
        "model_variant",
        "model_license_acknowledgement",
        "source_size_multiple",
        "production_qualification",
        # Required since cd343b60: an omitted key is refused, never defaulted.
        "reference_manifest_required",
        "reference_long_side",
        # Required since decisions 1216 and 1217.
        "edit_source_orientation",
        "reference_transfer",
    ):
        values = image_settings().model_dump(mode="python")
        del values[name]
        with pytest.raises(ValidationError, match="every setting explicitly"):
            OpenAIImagesEditorSettings.model_validate(values)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"fixed_output_width": 64}, "configured together"),
        ({"fixed_output_width": 100, "fixed_output_height": 100}, "pixel budget"),
        ({"provider_id": "BAD PROVIDER"}, "provider_id"),
        ({"allow_remote_endpoint": 1}, "valid boolean"),
        ({"capability_evidence_sha256": "A" * 64}, "lowercase"),
        ({"max_total_input_bytes": 512}, "per-image"),
        ({"data_boundary": "cloud"}, "data_boundary"),
        ({"data_boundary": None}, "data_boundary"),
        ({"runtime_id": "BAD RUNTIME"}, "runtime_id"),
        ({"runtime_revision": "-bad"}, "runtime_revision"),
        ({"mask_encoding": "grayscale"}, "mask_encoding"),
        ({"extension_fields": ["guidance"]}, "extension_fields"),
        ({"extension_fields": ["seed", "seed"]}, "must be unique"),
        ({"base_url": "http://images.internal.example:8080/v1"}, "HTTPS"),
        ({"model_variant": "flux2-klein-8b"}, "model_variant"),
        ({"model_variant": "operator-declared"}, "catalogued variant"),
        ({"model_variant": "flux2-klein-9b"}, "license acknowledgement"),
        ({"model_license_acknowledgement": "flux-non-commercial-license"}, "license"),
        ({"source_size_multiple": 0}, "source_size_multiple"),
        ({"source_size_multiple": 32}, "admit one source size multiple"),
        ({"production_qualification": "certified"}, "production_qualification"),
        (
            {"data_boundary": "third_party", "production_qualification": "live_endpoint"},
            "only a self-hosted",
        ),
    ],
)
def test_openai_images_central_schema_cross_field_failures(
    updates: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises((ValueError, ValidationError), match=message):
        image_settings(**updates)


def test_source_size_multiple_has_no_source_ceiling_only_the_pixel_budget_relation() -> None:
    """Decision 315: the former 256 bound is gone; 257 loads once the input budget admits it."""

    accepted = image_settings(source_size_multiple=257, max_input_pixels=257 * 257)
    assert accepted.source_size_multiple == 257
    with pytest.raises(ValidationError, match="admit one source size multiple"):
        image_settings(source_size_multiple=257, max_input_pixels=257 * 257 - 1)


WEELLM_LABEL = f"weellm:{WEELLM_REVISION}"
BUDGET = {
    "backend": "flux2_klein_native_mask",
    # B3 bytes: the VRAM budget excludes the reserve (the former 6.0 GiB minus 1.0 GiB).
    "vram_budget_bytes": 5 << 30,
    "vram_reserve_bytes": 1 << 30,
    "ram_budget_bytes": 16 << 30,
    "weellm_prefetch": False,
    "weellm_cache_to_ram": False,
}


def weellm_payload(**overrides: Any) -> dict[str, Any]:
    """A self-hosted WeeLLM evidence document; the budget is required (R2 WP12-B2)."""

    values: dict[str, Any] = {
        "backend_id": "flux2_klein_native_mask",
        "runtime_revision": WEELLM_LABEL,
        "managed_listener_budget": dict(BUDGET),
    }
    values.update(overrides)
    return evidence_payload(**values)


def test_weellm_evidence_records_the_listener_budget() -> None:
    evidence = OpenAIImagesEditCapabilityEvidence.model_validate(weellm_payload())
    assert evidence.managed_listener_budget is not None
    assert evidence.managed_listener_budget.ram_budget_bytes == 16 << 30


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"evidence_revision": "openai_images_edit_probe_v2"}, "evidence_revision"),
        ({"managed_listener_budget": None}, "requires the listener budget"),
        # The prefix is compared without case, as validate_weellm_runtime_label does.
        (
            {"runtime_revision": "WeeLLM:other", "managed_listener_budget": None},
            "requires the listener budget",
        ),
        ({"runtime_revision": "weellm"}, "requires the listener budget"),
        ({"runtime_revision": "reviewed-runtime-revision"}, "requires the listener budget"),
        ({"backend_id": "qwen_image_2_1"}, "another backend"),
        (
            {"data_boundary": "third_party", "model_variant": "operator-declared"},
            "another backend or data boundary",
        ),
        # cd343b60 (decisions 315, 628-633) replaced the 1 GiB / 1 byte / 4 GiB floors with
        # positive budgets and a nonnegative reserve; the refused values are the new bounds.
        ({"managed_listener_budget": {**BUDGET, "vram_budget_bytes": 0}}, "range"),
        ({"managed_listener_budget": {**BUDGET, "vram_reserve_bytes": -1}}, "range"),
        ({"managed_listener_budget": {**BUDGET, "ram_budget_bytes": 0}}, "range"),
        ({"managed_listener_budget": {**BUDGET, "ram_budget_bytes": 16.0}}, "ram_budget_bytes"),
        # A pre-B3 GB record is refused, not reinterpreted.
        (
            {"managed_listener_budget": {**BUDGET, "weellm_vram_budget_gb": 6.0}},
            "weellm_vram_budget_gb",
        ),
        ({"managed_listener_budget": {**BUDGET, "weellm_cache_to_ram": 1}}, "cache_to_ram"),
        ({"managed_listener_budget": {**BUDGET, "weellm_prefetch": "no"}}, "weellm_prefetch"),
        ({"managed_listener_budget": {**BUDGET, "backend": "sdxl_inpainting"}}, "backend"),
    ],
)
def test_listener_budget_is_required_exactly_for_a_weellm_label(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        OpenAIImagesEditCapabilityEvidence.model_validate(weellm_payload(**overrides))


def test_evidence_without_the_budget_key_fails_closed(project_tmp: Path) -> None:
    payload = evidence_payload()
    del payload["managed_listener_budget"]
    encoded = json.dumps(payload).encode()
    path = project_tmp / "no-budget.json"
    path.write_bytes(encoded)
    with pytest.raises(ExternalServiceConfigurationError, match="invalid"):
        load_openai_images_capability_evidence(
            path, expected_sha256=hashlib.sha256(encoded).hexdigest()
        )


def test_managed_route_refuses_evidence_recorded_with_other_listener_budgets(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The A2 gap: a route to a managed listener checks the budgets it was qualified with.

    The served report re-check that follows (WP12-B2d) has its own tests in
    ``test_images_edit_served_evidence.py``; here it is a recording test double.
    """

    import image_correction.external_openai_services as services_module

    served_checks: list[dict[str, Any]] = []
    monkeypatch.setattr(
        services_module,
        "validate_served_report",
        lambda **arguments: served_checks.append(arguments) or {},
    )

    dev = load_runtime_settings("configs/dev.yaml", project_root)
    editor = dev.settings.editor
    route = "flux2-klein-images-edit"
    binding = editor.openai_images_routes[route]
    listener = editor.local_services["flux2-klein"]
    budget = managed_listener_budget(listener)
    assert budget is not None and budget.backend == "flux2_klein_native_mask"
    assert managed_listener_for(editor, binding.base_url) == listener
    assert managed_listener_for(editor, "http://127.0.0.1:8199/v1") is None
    assert managed_listener_budget(editor.local_services["sdxl"]) is None
    documents = [0]

    def resolved_for(recorded: dict[str, Any]) -> Any:
        payload = weellm_payload(
            base_url=binding.base_url,
            model=binding.model,
            model_variant=binding.model_variant,
            provider_id=binding.provider_id,
            runtime_id=binding.runtime_id,
            runtime_revision=binding.runtime_revision,
            mask_transport="native_mask",
            mask_encoding=binding.mask_encoding,
            source_size_multiple=binding.source_size_multiple,
            qualification_kind="live_endpoint",
            production_qualified=True,
            mask_empty_full_partial_tested=True,
            mask_source_canvas_tested=True,
            managed_listener_budget=recorded,
        )
        encoded = json.dumps(payload).encode()
        documents[0] += 1
        path = project_tmp / f"flux-evidence-{documents[0]}.json"
        path.write_bytes(encoded)
        bound = binding.model_copy(
            update={"capability_evidence_sha256": hashlib.sha256(encoded).hexdigest()}
        )
        routes = {**editor.openai_images_routes, route: bound}
        return SimpleNamespace(
            project_paths=SimpleNamespace(root=project_root),
            settings=SimpleNamespace(
                editor=editor.model_copy(update={"openai_images_routes": routes}),
                # The qualification block is a required profile value: take dev.yaml's.
                qualification=dev.settings.qualification,
            ),
            component_paths={f"openai_images_route:{route}:capability_evidence": path},
        )

    recorded = budget.model_dump(mode="json")
    mapped = openai_images_config_from_settings(resolved_for(recorded), route)
    assert mapped.capability_evidence.managed_listener_budget == budget
    assert mapped.served_by_managed_flux_listener is True
    assert [(check["service_id"], check["listener"]) for check in served_checks] == [
        (route, listener)
    ]
    for change in (
        {"vram_budget_bytes": 4 << 30},
        {"vram_reserve_bytes": 3 << 29},
        {"ram_budget_bytes": 24 << 30},
        {"weellm_prefetch": True},
    ):
        with pytest.raises(ExternalServiceConfigurationError, match="other listener budgets"):
            openai_images_config_from_settings(resolved_for({**recorded, **change}), route)


def test_openai_images_config_from_settings_forwards_glossary(project_tmp: Path) -> None:
    from image_correction.csv_glossary import compile_glossary_pairs

    glossary = compile_glossary_pairs(
        [("trường kỷ", "wooden bench")],
        render_mode="replace",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )
    encoded = json.dumps(evidence_payload(), separators=(",", ":")).encode()
    evidence_path = project_tmp / "glossary-evidence.json"
    evidence_path.write_bytes(encoded)
    settings = image_settings(capability_evidence_sha256=hashlib.sha256(encoded).hexdigest())

    resolved = SimpleNamespace(
        settings=SimpleNamespace(editor=EditorSettings(openai_images=settings)),
        component_paths={"openai_images_capability_evidence": evidence_path},
        glossary=glossary,
    )
    mapped = openai_images_config_from_settings(resolved)  # type: ignore[arg-type]
    assert mapped.glossary is glossary

    bad_resolved = SimpleNamespace(
        settings=SimpleNamespace(editor=EditorSettings(openai_images=settings)),
        component_paths={"openai_images_capability_evidence": evidence_path},
        glossary="invalid-glossary",
    )
    with pytest.raises(ValueError, match="CompiledGlossary"):
        openai_images_config_from_settings(bad_resolved)  # type: ignore[arg-type]
