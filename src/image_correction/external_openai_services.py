"""Factories for explicitly configured external OpenAI-compatible services."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from image_correction.config import (
    FLUX_IMAGES_MODEL_VARIANTS,
    OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY,
    EditorSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    managed_flux_listener_serves,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
)
from image_correction.contracts import ImageSize
from image_correction.flux_prompt_tokens import (
    FluxPromptTokenCounter,
    FluxPromptTokenizerError,
    FluxPromptTokenizerUnapprovedError,
    load_flux_prompt_token_counter,
)
from image_correction.images_edit_served_evidence import (
    ServedReportError,
    require_evidence_security_mode,
    validate_loopback_external_served_report,
    validate_served_report,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingConfig,
)
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    OpenAIImagesEditCapabilityEvidence,
    OpenAIImagesEditConfig,
    OpenAIImagesEditorAdapter,
    managed_listener_budget,
)
from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle
from image_correction.qwen_client import (
    CredentialProvider,
    ProjectSecretCredentialProvider,
    validate_base_url,
)
from image_correction.qwen_prompt_tokens import (
    QwenPromptCounter,
    QwenPromptError,
    load_qwen_prompt_counter,
)

from .image_generation_client import AsyncImageGenerationClient

MAX_CAPABILITY_EVIDENCE_BYTES = 262_144
# Protocol-bound: the only backend extension policy the Images Edit client implements.
OPENAI_IMAGES_EXTENSION_POLICY = "forbid"


class ExternalServiceConfigurationError(ValueError):
    """Raised when an external-service profile cannot be bound safely."""


def embedding_config_from_settings(
    resolved: ResolvedRuntimeSettings,
) -> OpenAIEmbeddingConfig:
    """Map the selected external embedding profile without opening its credential."""

    if getattr(resolved.settings, "loopback_test_security", None) is not None:
        project_service_secret_loader(resolved)
    settings = resolved.settings.retrieval
    if settings.backend != "openai_embeddings":
        raise ExternalServiceConfigurationError("external embeddings are not configured")
    required = {
        "external_protocol": settings.external_protocol,
        "protocol_revision": settings.protocol_revision,
        "endpoint_route": settings.endpoint_route,
        "base_url": settings.base_url,
        "embedding_model": settings.embedding_model,
        "encoding_format": settings.encoding_format,
        "max_batch_size": settings.max_batch_size,
        "max_concurrent_requests": settings.max_concurrent_requests,
        "request_timeout_seconds": settings.request_timeout_seconds,
        "max_input_characters": settings.max_input_characters,
        "max_response_bytes": settings.max_response_bytes,
        "transport_retries": settings.transport_retries,
        "backend_extension_policy": settings.backend_extension_policy,
    }
    if any(value is None for value in required.values()):
        raise ExternalServiceConfigurationError("external embedding profile is incomplete")
    assert settings.external_protocol is not None
    assert settings.protocol_revision is not None
    assert settings.endpoint_route is not None
    assert settings.base_url is not None
    assert settings.embedding_model is not None
    assert settings.encoding_format is not None
    assert settings.max_batch_size is not None
    assert settings.max_concurrent_requests is not None
    assert settings.request_timeout_seconds is not None
    assert settings.max_input_characters is not None
    assert settings.max_response_bytes is not None
    assert settings.transport_retries is not None
    assert settings.backend_extension_policy is not None
    return OpenAIEmbeddingConfig(
        protocol=settings.external_protocol,
        protocol_revision=settings.protocol_revision,
        endpoint_route=settings.endpoint_route,
        base_url=settings.base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
        encoding_format=settings.encoding_format,
        max_batch_size=settings.max_batch_size,
        max_concurrent_requests=settings.max_concurrent_requests,
        request_timeout_seconds=settings.request_timeout_seconds,
        max_input_characters=settings.max_input_characters,
        max_response_bytes=settings.max_response_bytes,
        transport_retries=settings.transport_retries,
        backend_extension_policy=settings.backend_extension_policy,
        tls_ca_bundle=_ca_bundle(resolved, settings.tls_ca_bundle_file),
    )


def _ca_bundle(resolved: ResolvedRuntimeSettings, configured: str | None) -> Path | None:
    """Resolve one binding's CA bundle with a redacted configuration error."""

    if configured is None:
        return None
    try:
        return resolve_ca_bundle(
            resolved.project_paths,
            configured,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except OutboundTlsError as error:
        raise ExternalServiceConfigurationError(str(error)) from None


def embedding_client_from_settings(
    resolved: ResolvedRuntimeSettings,
) -> OpenAIEmbeddingClient:
    """Create a synchronous external embedding client with lazy secret loading."""

    settings = resolved.settings.retrieval
    if settings.service_api_key_file is None:
        raise ExternalServiceConfigurationError("embedding credential path is missing")
    credential = ProjectSecretCredentialProvider(
        project_service_secret_loader(resolved),
        settings.service_api_key_file,
        resolved,
    )
    return OpenAIEmbeddingClient(embedding_config_from_settings(resolved), credential)


def async_embedding_client_from_settings(
    resolved: ResolvedRuntimeSettings,
) -> AsyncOpenAIEmbeddingClient:
    """Create an asynchronous external embedding client with lazy secret loading."""

    settings = resolved.settings.retrieval
    if settings.service_api_key_file is None:
        raise ExternalServiceConfigurationError("embedding credential path is missing")
    credential = ProjectSecretCredentialProvider(
        project_service_secret_loader(resolved),
        settings.service_api_key_file,
        resolved,
    )
    return AsyncOpenAIEmbeddingClient(embedding_config_from_settings(resolved), credential)


def _openai_images_binding(
    resolved: ResolvedRuntimeSettings, service_id: str | None
) -> tuple[OpenAIImagesEditorSettings, str]:
    """Return one Images Edit binding and the component key of its evidence file.

    ``service_id=None`` selects the shared ``editor.openai_images`` binding; a route ID
    selects that route's ``editor.openai_images_routes`` entry, or the shared binding
    when the route has none (``EditorSettings.openai_images_for_route``).
    """

    editor = resolved.settings.editor
    if service_id is None:
        settings = editor.openai_images
    else:
        settings = editor.openai_images_for_route(service_id)
    if settings is None:
        raise ExternalServiceConfigurationError("OpenAI Images Edit is not configured")
    if service_id is not None and service_id in editor.openai_images_routes:
        return settings, f"openai_images_route:{service_id}:capability_evidence"
    return settings, "openai_images_capability_evidence"


def openai_images_credential_provider(
    resolved: ResolvedRuntimeSettings, settings: OpenAIImagesEditorSettings
) -> CredentialProvider:
    """Return the lazy credential of one binding; a keyless loopback sends a placeholder."""

    if getattr(resolved.settings, "loopback_test_security", None) is not None and settings not in (
        resolved.settings.editor.openai_images,
        *resolved.settings.editor.openai_images_routes.values(),
    ):
        raise ExternalServiceConfigurationError("loopback test editor binding lacks context")
    loader = project_service_secret_loader(resolved)
    if settings.service_api_key_file is None:
        # Validation admits a null key file only for a loopback binding (allow_remote false).
        return lambda: OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY
    return ProjectSecretCredentialProvider(
        loader,
        settings.service_api_key_file,
        resolved,
    )


def openai_images_config_from_settings(
    resolved: ResolvedRuntimeSettings,
    service_id: str | None = None,
) -> OpenAIImagesEditConfig:
    """Bind a reviewed evidence file to one Images Edit profile (shared or per route)."""

    if getattr(resolved.settings, "loopback_test_security", None) is not None:
        project_service_secret_loader(resolved)
    settings, evidence_key = _openai_images_binding(resolved, service_id)
    evidence_path = resolved.component_paths.get(evidence_key)
    if evidence_path is None:
        raise ExternalServiceConfigurationError("capability evidence path was not resolved")
    evidence = load_openai_images_capability_evidence(
        evidence_path,
        expected_sha256=settings.capability_evidence_sha256,
    )
    # Mode isolation in both directions for every binding, managed or external: the
    # digest-bound evidence names its test mode, so a normal external runtime that has no
    # project report cannot compose B3 evidence and a B3 profile cannot compose normal evidence.
    try:
        require_evidence_security_mode(
            evidence,
            test_mode=getattr(resolved.settings, "loopback_test_security", None) is not None,
        )
    except ServedReportError as error:
        raise ExternalServiceConfigurationError(
            f"OpenAI Images Edit capability evidence crosses test and normal modes: {error}"
        ) from None
    editor = resolved.settings.editor
    listener = managed_listener_for(editor, settings.base_url)
    if listener is not None and evidence.managed_listener_budget != managed_listener_budget(
        listener
    ):
        # R2 WP12-B2: the endpoint was qualified with other streaming budgets than the
        # listener this profile would run, so its evidence does not describe it.
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit capability evidence was recorded with other listener budgets"
        )
    if listener is not None:
        # R2 WP12-B2d: a managed endpoint's evidence is only as current as the served
        # report it binds; that report must describe the current code and settings.
        try:
            validate_served_report(
                project_paths=resolved.project_paths,
                evidence_path=evidence_path,
                evidence=evidence,
                editor=editor,
                service_id=service_id,
                binding=settings,
                listener=listener,
                credential_context=resolved,
            )
        except ServedReportError as error:
            raise ExternalServiceConfigurationError(
                f"OpenAI Images Edit served qualification report is stale or invalid: {error}"
            ) from None
    elif getattr(resolved.settings, "loopback_test_security", None) is not None:
        # B3 correction profiles use external bindings exclusively. They still must
        # consume the producer's report, using their own scoped outbound key and CA.
        try:
            validate_loopback_external_served_report(
                resolved=resolved,
                evidence_path=evidence_path,
                evidence=evidence,
                service_id=service_id,
                binding=settings,
            )
        except ServedReportError as error:
            raise ExternalServiceConfigurationError(
                f"OpenAI Images Edit served qualification report is stale or invalid: {error}"
            ) from None
    if settings.backend_extension_policy != OPENAI_IMAGES_EXTENSION_POLICY:
        # Protocol-bound wire marker: this client sends no backend extension beyond the declared
        # extension_fields, so a binding written for another extension policy is refused.
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit binding names a backend extension policy this client lacks"
        )
    fixed_size = None
    if settings.fixed_output_width is not None:
        assert settings.fixed_output_height is not None
        fixed_size = ImageSize(
            width=settings.fixed_output_width,
            height=settings.fixed_output_height,
        )
    return OpenAIImagesEditConfig(
        protocol=settings.protocol,
        protocol_revision=settings.protocol_revision,
        endpoint_route=settings.endpoint_route,
        base_url=settings.base_url,
        data_boundary=settings.data_boundary,
        model=settings.model,
        model_variant=settings.model_variant,
        provider_id=settings.provider_id,
        runtime_id=settings.runtime_id,
        runtime_revision=settings.runtime_revision,
        mask_encoding=settings.mask_encoding,
        extension_fields=frozenset(settings.extension_fields),
        prompt_projection=settings.prompt_projection,
        flux_prompt_contract=settings.flux_prompt_contract,
        qwen_prompt_contract=settings.qwen_prompt_contract,
        reference_tag_style=settings.reference_tag_style,
        source_size_multiple=settings.source_size_multiple,
        production_qualification=settings.production_qualification,
        output_format=settings.output_format,
        fixed_output_size=fixed_size,
        max_reference_images=settings.max_reference_images,
        reference_max_pixels=settings.reference_max_pixels,
        reference_max_aspect_error=settings.reference_max_aspect_error,
        max_raw_reference_pixels=settings.max_raw_reference_pixels,
        max_concurrent_requests=settings.max_concurrent_requests,
        request_timeout_seconds=settings.request_timeout_seconds,
        max_input_image_bytes=settings.max_input_image_bytes,
        max_total_input_bytes=settings.max_total_input_bytes,
        max_input_pixels=settings.max_input_pixels,
        max_response_bytes=settings.max_response_bytes,
        max_candidate_bytes=settings.max_candidate_bytes,
        max_output_pixels=settings.max_output_pixels,
        max_prompt_characters=settings.max_prompt_characters,
        transport_retries=settings.transport_retries,
        backend_extension_policy=settings.backend_extension_policy,
        capability_evidence=evidence,
        tls_ca_bundle=_ca_bundle(resolved, settings.tls_ca_bundle_file),
        served_by_managed_flux_listener=managed_flux_listener_serves(settings, listener),
    )


def managed_listener_for(editor: EditorSettings, base_url: str) -> LocalEditorSettings | None:
    """Return the profile's managed ``editor-serve`` behind ``base_url``, if it defines one.

    Profile validation already allows at most one managed block per listener URL; an
    endpoint on another host, or one this profile does not run, returns None.
    """

    target = validate_base_url(base_url, allow_remote_endpoint=True)
    for local in (editor.local, *editor.local_services.values()):
        if local is None or local.deployment_mode != "managed_local" or not local.base_url:
            continue
        if validate_base_url(local.base_url, allow_remote_endpoint=True) == target:
            return local
    return None


def openai_images_prompt_token_counter(
    resolved: ResolvedRuntimeSettings,
    service_id: str | None = None,
) -> FluxPromptTokenCounter | QwenPromptCounter | None:
    """Load the verified prompt counter a FLUX.2 Klein or Qwen-Image binding requires.

    Decision 64 and R2 WP12-B2d (QA P3-2): the guard follows the model identity. Every
    FLUX.2 Klein binding gets the counter of the approved tokenizer artifact unless it
    provably targets this profile's managed FLUX.2 Klein listener, which counts and refuses
    by itself; its ``runtime_id`` label alone exempts nothing. P3 adds the Qwen-Image-2.1
    counter of the verified processor file set, bound by ``qwen_prompt_contract``. A missing
    or changed artifact, or a variant with no approved tokenizer manifest, is a setup error.
    Nothing is estimated and the check is never skipped.
    """

    settings, _ = _openai_images_binding(resolved, service_id)
    qwen = settings.model_variant == "qwen-image-2.1"
    if settings.model_variant not in FLUX_IMAGES_MODEL_VARIANTS and not qwen:
        return None
    if (
        settings.prompt_tokenizer_path is None
        or (settings.qwen_prompt_contract if qwen else settings.flux_prompt_contract) is None
    ):
        # Configuration refuses this; the check is repeated so no relabelled binding
        # reaches a FLUX.2 Klein or Qwen-Image runtime unguarded.
        family = "Qwen-Image-2.1" if qwen else "FLUX.2 Klein"
        contract = "qwen_prompt_contract" if qwen else "flux_prompt_contract"
        raise ExternalServiceConfigurationError(
            f"a {family} binding requires prompt_tokenizer_path and {contract}"
        )
    key = (
        f"openai_images_route:{service_id}:prompt_tokenizer"
        if service_id is not None and service_id in resolved.settings.editor.openai_images_routes
        else "openai_images_prompt_tokenizer"
    )
    tokenizer_path = resolved.component_paths.get(key)
    if tokenizer_path is None:
        raise ExternalServiceConfigurationError("prompt tokenizer path was not resolved")
    if qwen:
        assert settings.qwen_prompt_contract is not None
        try:
            return load_qwen_prompt_counter(
                resolved.project_paths,
                tokenizer_path=tokenizer_path,
                contract=settings.qwen_prompt_contract,
            )
        except QwenPromptError as error:
            raise ExternalServiceConfigurationError(
                "the approved Qwen prompt processor is not set up at prompt_tokenizer_path"
            ) from error
    assert settings.flux_prompt_contract is not None
    try:
        return load_flux_prompt_token_counter(
            resolved.project_paths,
            model_variant=settings.model_variant,
            tokenizer_path=tokenizer_path,
            limit=settings.flux_prompt_contract.max_tokens,
        )
    except FluxPromptTokenizerUnapprovedError as error:
        # QA P3-3: no file the operator installs can fix this, so none is suggested.
        raise ExternalServiceConfigurationError(
            f"the FLUX.2 Klein prompt tokenizer cannot be set up: no approved tokenizer "
            f"manifest exists for model variant {settings.model_variant}"
        ) from error
    except FluxPromptTokenizerError as error:
        raise ExternalServiceConfigurationError(
            "the FLUX.2 Klein prompt tokenizer is not set up: install the approved "
            "tokenizer files at the configured prompt_tokenizer_path"
        ) from error


def openai_images_editor_from_settings(
    resolved: ResolvedRuntimeSettings,
    service_id: str | None = None,
) -> OpenAIImagesEditorAdapter:
    """Create a synchronous evidence-bound Images Edit adapter."""

    settings, _ = _openai_images_binding(resolved, service_id)
    return OpenAIImagesEditorAdapter(
        openai_images_config_from_settings(resolved, service_id),
        openai_images_credential_provider(resolved, settings),
        prompt_token_counter=openai_images_prompt_token_counter(resolved, service_id),
    )


def async_openai_images_editor_from_settings(
    resolved: ResolvedRuntimeSettings,
    service_id: str | None = None,
) -> AsyncOpenAIImagesEditorAdapter:
    """Create an asynchronous evidence-bound Images Edit adapter."""

    settings, _ = _openai_images_binding(resolved, service_id)
    return AsyncOpenAIImagesEditorAdapter(
        openai_images_config_from_settings(resolved, service_id),
        openai_images_credential_provider(resolved, settings),
        prompt_token_counter=openai_images_prompt_token_counter(resolved, service_id),
    )


def load_openai_images_capability_evidence(
    path: Path,
    *,
    expected_sha256: str,
) -> OpenAIImagesEditCapabilityEvidence:
    """Load one bounded, unique-key, hash-bound capability evidence document."""

    try:
        with path.open("rb") as handle:
            encoded = handle.read(MAX_CAPABILITY_EVIDENCE_BYTES + 1)
    except OSError:
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit capability evidence could not be loaded"
        ) from None
    if len(encoded) > MAX_CAPABILITY_EVIDENCE_BYTES:
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit capability evidence exceeds its size limit"
        )
    if hashlib.sha256(encoded).hexdigest() != expected_sha256:
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit capability evidence hash does not match configuration"
        )
    try:
        payload = loads_bounded(
            encoded.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        if not isinstance(payload, dict):
            raise ValueError("capability evidence root must be an object")
        return OpenAIImagesEditCapabilityEvidence.model_validate(payload)
    except (UnicodeError, ValueError, ValidationError, RecursionError):
        raise ExternalServiceConfigurationError(
            "OpenAI Images Edit capability evidence is invalid"
        ) from None


def _unique_object(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_json_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


def create_async_openai_images_generation_client(
    resolved: ResolvedRuntimeSettings,
    *,
    generator_id: str | None = None,
    managed_clients: Any = None,
) -> AsyncImageGenerationClient:
    """Pipeline factory for the independently qualified Images Generations client."""
    return AsyncImageGenerationClient.from_resolved(
        resolved, generator_id=generator_id, managed_clients=managed_clients
    )
