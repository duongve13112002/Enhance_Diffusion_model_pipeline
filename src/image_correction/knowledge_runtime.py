"""Configuration-to-runtime assembly for the knowledge and retrieval services."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from image_correction.config import (
    KnowledgeApiSettings,
    KnowledgeAutoBundleSettings,
    KnowledgeConceptPoolSettings,
    KnowledgeConceptRetrievalSettings,
    KnowledgeEmbeddingSettings,
    KnowledgeImageChannelSettings,
    ManagedEmbeddingApiSettings,
    ResolvedRuntimeSettings,
    outbound_ca_forbidden_secret_root,
)
from image_correction.embedding_families import (
    MISTRAL_EMBEDDING_FAMILY,
    EmbeddingFamily,
    MistralImageSettings,
    validate_reserved_embedding_model,
)
from image_correction.image_vector_cache import ImageVectorSettings, resolve_cache_directory
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStoreLimits
from image_correction.managed_embeddings import (
    ManagedEmbeddingModel,
    ManagedEmbeddingRevision,
    ManagedEmbeddingSettings,
)
from image_correction.openai_embeddings import (
    EmbeddingProbeEvidence,
    EmbeddingRoleProbeEvidence,
    MistralRoleProbeEvidence,
    OpenAIEmbeddingConfig,
    _unique_service_info_fields,
)
from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle
from image_correction.reference_bundles import ReferenceBundleSettings
from image_correction.reference_representatives import ReferenceSelectionSettings
from image_correction.reference_retrieval import HybridRetrievalSettings
from image_correction.safe_artifact_io import (
    ProjectArtifactSizeError,
    read_bounded_project_file,
)

MAX_EMBEDDING_EVIDENCE_BYTES = 1_048_576

ExternalEmbeddingEvidence = (
    EmbeddingProbeEvidence | EmbeddingRoleProbeEvidence | MistralRoleProbeEvidence
)
# The only evidence schema that qualifies each extension policy (allowlist). Plain v2
# evidence proves the plain call; only role evidence proves the role-header contract.
_EVIDENCE_BY_POLICY: dict[str, type[EmbeddingProbeEvidence] | type[EmbeddingRoleProbeEvidence]] = {
    "forbid": EmbeddingProbeEvidence,
    "input_kind_header_v1": EmbeddingRoleProbeEvidence,
}


class KnowledgeRuntimeConfigurationError(ValueError):
    """A validated profile cannot be assembled without changing its meaning."""


@dataclass(frozen=True, slots=True)
class ExternalEmbeddingRuntime:
    config: OpenAIEmbeddingConfig
    project_root: Path
    # The Qwen query instruction when the client owns the prompts; None when the server
    # applies them by role (``prompt_owner == "server"``, R3-E2 PM decision 1).
    instruction: str | None
    credential_configured_path: str
    capability_evidence_path: Path
    capability_evidence_sha256: str
    backend_revision: str
    close_timeout_seconds: float
    max_queue_requests: int
    max_total_characters: int
    # Required, like the profile schema; the assembler passes both explicitly.
    family: EmbeddingFamily
    prompt_owner: Literal["client", "server"]
    mistral_image: MistralImageSettings | None = None
    mistral_role_parity_atol: float | None = None

    def __post_init__(self) -> None:
        validate_reserved_embedding_model(self.family, self.config.model)
        # One owner per path (PM decision 1): the client formats only Qwen queries with
        # its instruction; the server owns every prompt under the role header.
        if self.prompt_owner == "client":
            if self.family != "qwen3_embedding" or self.instruction is None:
                raise KnowledgeRuntimeConfigurationError(
                    "client-owned embedding prompts need qwen3_embedding and an instruction"
                )
            if self.config.backend_extension_policy != "forbid":
                raise KnowledgeRuntimeConfigurationError(
                    "client-owned embedding prompts require the forbid extension policy"
                )
        elif self.prompt_owner == "server":
            if self.instruction is not None:
                raise KnowledgeRuntimeConfigurationError(
                    "server-owned embedding prompts take no client instruction"
                )
            if self.config.backend_extension_policy != "input_kind_header_v1":
                raise KnowledgeRuntimeConfigurationError(
                    "server-owned embedding prompts require the input_kind_header_v1 policy"
                )
        else:
            raise KnowledgeRuntimeConfigurationError("embedding prompt owner is invalid")


@dataclass(frozen=True, slots=True)
class ImageChannelRuntime:
    """The image channel's settings and the embedding image bounds its vectors depend on."""

    settings: KnowledgeImageChannelSettings
    image_max_soft_tokens: int | None
    max_image_bytes: int
    max_image_pixels: int
    allowed_media_types: frozenset[str]


@dataclass(frozen=True, slots=True)
class KnowledgeRuntimeSettings:
    database_path: Path
    blob_root: Path
    import_limits: KnowledgeImportLimits
    store_limits: KnowledgeStoreLimits
    managed_embedding: ManagedEmbeddingSettings | None
    external_embedding: ExternalEmbeddingRuntime | None
    build_timeout_seconds: float
    max_snapshot_file_bytes: int
    retrieval: HybridRetrievalSettings
    bundle: ReferenceBundleSettings
    api: KnowledgeApiSettings
    # R3-A2: the validated automatic-bundle section, consumed as one unit.
    auto_bundle: KnowledgeAutoBundleSettings
    # R3-CONCEPT-WIRING: the concept-retrieval route (None: no route) and its resolved
    # in-project catalogue directory.
    concept_retrieval: KnowledgeConceptRetrievalSettings | None = None
    concept_catalogue_directory: Path | None = None
    # R3-ROUTE-A W1: the experimental concept-pool route (None: no route).
    concept_pool: KnowledgeConceptPoolSettings | None = None
    # Decision 558: None keeps the text channel alone.
    image_channel: ImageChannelRuntime | None = None
    image_vectors: ImageVectorSettings | None = None
    reference_selection: ReferenceSelectionSettings | None = None


def build_managed_embedding_settings(
    embedding: KnowledgeEmbeddingSettings,
    *,
    project_root: Path,
    snapshot_path: Path,
    cache_path: Path,
    temp_path: Path,
) -> ManagedEmbeddingSettings:
    """The runtime model of one managed embedding binding (knowledge test path or embed-serve)."""

    if embedding.provider != "managed_local" or embedding.resources is None:
        raise KnowledgeRuntimeConfigurationError("managed embedding resources are unavailable")
    # The profile validated (family, model, revision) against the approved identity;
    # ManagedEmbeddingSettings re-validates the same contract, so the casts only
    # narrow the static type.
    return ManagedEmbeddingSettings(
        provider="managed_local",
        family=embedding.family,
        model=cast(ManagedEmbeddingModel, embedding.model),
        revision=cast(ManagedEmbeddingRevision, embedding.revision),
        project_root=project_root,
        snapshot_path=snapshot_path,
        # Safety-bound offline load (section 6): the profile has no download key.
        allow_download=False,
        dimensions=embedding.dimensions,
        instruction=embedding.instruction,
        query_prompt_name=embedding.query_prompt_name,
        document_prompt_name=embedding.document_prompt_name,
        modalities=embedding.modalities,
        image_max_soft_tokens=embedding.image_max_soft_tokens,
        max_images_per_input=embedding.max_images_per_input,
        max_image_bytes=embedding.max_image_bytes,
        max_image_pixels=embedding.max_image_pixels,
        allowed_image_media_types=embedding.allowed_image_media_types,
        resources=embedding.resources,
        dtype=_required(embedding.dtype, "managed embedding dtype"),
        allow_tf32=embedding.allow_tf32,
        attention_implementation=embedding.attention_implementation,
        mistral_manifest_path=embedding.mistral_manifest_path,
        mistral_image=embedding.mistral_image,
        mistral_oom_split_limit=embedding.mistral_oom_split_limit,
        max_length_tokens=_required(
            embedding.max_length_tokens,
            "managed embedding token limit",
        ),
        max_batch_inputs=embedding.max_batch_inputs,
        max_concurrent_requests=embedding.max_concurrent_requests,
        max_queue_requests=embedding.max_queue_requests,
        max_input_characters=embedding.max_input_characters,
        max_total_characters=embedding.max_total_characters,
        request_timeout_seconds=embedding.request_timeout_seconds,
        close_timeout_seconds=embedding.close_timeout_seconds,
        backend_close_timeout_seconds=_required(
            embedding.backend_close_timeout_seconds,
            "managed embedding backend close timeout",
        ),
        batch_window_seconds=_required(
            embedding.batch_window_seconds,
            "managed embedding batch window",
        ),
        idle_ram_tolerance_bytes=_required(
            embedding.idle_ram_tolerance_bytes,
            "managed embedding idle RAM tolerance",
        ),
        resource_probe_timeout_seconds=_required(
            embedding.resource_probe_timeout_seconds,
            "managed embedding resource probe timeout",
        ),
        cache_path=cache_path,
        temp_path=temp_path,
    )


def assemble_embedding_service_settings(
    resolved: ResolvedRuntimeSettings,
) -> tuple[ManagedEmbeddingSettings, ManagedEmbeddingApiSettings]:
    """The runtime binding and listener of the standalone ``embedding`` section."""

    service = resolved.settings.embedding
    components = resolved.component_paths
    if service is None or any(
        name not in components
        for name in ("embedding_snapshot", "embedding_cache", "embedding_temp")
    ):
        raise KnowledgeRuntimeConfigurationError("embedding service settings are unavailable")
    return (
        build_managed_embedding_settings(
            service.engine,
            project_root=resolved.project_paths.root,
            snapshot_path=components["embedding_snapshot"],
            cache_path=components["embedding_cache"],
            temp_path=components["embedding_temp"],
        ),
        service.api,
    )


def assemble_knowledge_runtime_settings(
    resolved: ResolvedRuntimeSettings,
) -> KnowledgeRuntimeSettings:
    """Consume every knowledge operational setting without starting services."""

    knowledge = resolved.settings.knowledge
    if knowledge is None or not knowledge.enabled:
        raise KnowledgeRuntimeConfigurationError("knowledge service is not enabled")
    components = resolved.component_paths
    required_paths = ("knowledge_database", "knowledge_blob_root", "knowledge_index")
    if any(name not in components for name in required_paths):
        raise KnowledgeRuntimeConfigurationError("resolved knowledge paths are incomplete")

    import_limits = KnowledgeImportLimits.model_validate(
        knowledge.import_limits.model_dump(mode="python")
    )
    store_limits = KnowledgeStoreLimits(
        sqlite_policy=knowledge.store.sqlite_policy,
        busy_timeout_ms=knowledge.store.busy_timeout_ms,
        max_records_per_transaction=knowledge.store.max_records_per_transaction,
        max_read_records=knowledge.store.max_read_records,
        scan_page_rows=knowledge.store.scan_page_rows,
        scan_page_bytes=knowledge.store.scan_page_bytes,
        scan_timeout_seconds=knowledge.store.scan_timeout_seconds,
        max_read_connections=knowledge.store.max_read_connections,
        max_write_connections=knowledge.store.max_write_connections,
    )
    embedding = knowledge.embedding
    managed: ManagedEmbeddingSettings | None = None
    external: ExternalEmbeddingRuntime | None = None
    retrieval_revision: str
    if embedding.provider == "managed_local":
        managed = build_managed_embedding_settings(
            embedding,
            project_root=resolved.project_paths.root,
            snapshot_path=components["knowledge_embedding_snapshot"],
            cache_path=components["knowledge_embedding_cache"],
            temp_path=components["knowledge_embedding_temp"],
        )
        retrieval_revision = managed.revision
    else:
        credential_path = resolved.credential_paths.get("knowledge_embedding_service")
        evidence_path = components.get("knowledge_embedding_capability_evidence")
        if credential_path is None or evidence_path is None:
            raise KnowledgeRuntimeConfigurationError(
                "external embedding credential or capability evidence path is unavailable"
            )
        external = ExternalEmbeddingRuntime(
            config=OpenAIEmbeddingConfig(
                protocol="openai_embeddings",
                protocol_revision=_required(
                    embedding.protocol_revision,
                    "external embedding protocol revision",
                ),
                endpoint_route=_required(
                    embedding.endpoint_route,
                    "external embedding endpoint route",
                ),
                base_url=_required(
                    embedding.endpoints[0].url if embedding.endpoints else None,
                    "external embedding base URL",
                ),
                endpoints=tuple(entry.url for entry in embedding.endpoints),
                dispatch=embedding.dispatch,
                model=embedding.model,
                dimensions=embedding.dimensions,
                encoding_format=_required(
                    embedding.encoding_format,
                    "external embedding encoding format",
                ),
                max_batch_size=embedding.max_batch_inputs,
                max_concurrent_requests=embedding.max_concurrent_requests,
                request_timeout_seconds=embedding.request_timeout_seconds,
                max_input_characters=embedding.max_input_characters,
                max_response_bytes=_required(
                    embedding.max_response_bytes,
                    "external embedding response limit",
                ),
                transport_retries=_required(
                    embedding.transport_retries,
                    "external embedding retry policy",
                ),
                backend_extension_policy=_required(
                    embedding.backend_extension_policy,
                    "external embedding extension policy",
                ),
                tls_ca_bundle=_external_ca_bundle(resolved, embedding.tls_ca_bundle_file),
            ),
            project_root=resolved.project_paths.root,
            family=embedding.family,
            instruction=embedding.instruction,
            prompt_owner=_required(embedding.prompt_owner, "external embedding prompt owner"),
            credential_configured_path=_required(
                embedding.service_api_key_file,
                "external embedding credential configuration",
            ),
            capability_evidence_path=evidence_path,
            capability_evidence_sha256=_required(
                embedding.capability_evidence_sha256,
                "external embedding evidence digest",
            ),
            backend_revision=_required(
                embedding.backend_revision,
                "external embedding backend revision",
            ),
            close_timeout_seconds=embedding.close_timeout_seconds,
            max_queue_requests=embedding.max_queue_requests,
            max_total_characters=embedding.max_total_characters,
            mistral_image=embedding.mistral_image,
            mistral_role_parity_atol=embedding.mistral_role_parity_atol,
        )
        retrieval_revision = external.backend_revision

    retrieval = HybridRetrievalSettings(
        sqlite_policy=knowledge.store.sqlite_policy,
        project_root=resolved.project_paths.root,
        snapshot_path=components["knowledge_index"],
        embedding_model=embedding.model,
        embedding_revision=retrieval_revision,
        dimensions=embedding.dimensions,
        lexical_backend=knowledge.index.lexical_backend,
        text_projection=knowledge.index.text_projection,
        lexical_form=knowledge.index.lexical_form,
        lexical_column_weights=dict(knowledge.index.lexical_column_weights),
        rights_class_uses=dict(knowledge.index.rights_class_uses),
        dense_backend=knowledge.index.dense_backend,
        fusion_algorithm=knowledge.index.fusion_algorithm,
        lexical_weight=knowledge.index.lexical_weight,
        dense_weight=knowledge.index.dense_weight,
        candidate_limit=knowledge.index.candidate_limit,
        per_requirement_limit=knowledge.index.per_requirement_limit,
        max_query_characters=knowledge.index.max_query_characters,
        sqlite_timeout_seconds=knowledge.index.sqlite_timeout_seconds,
    )
    bundle = ReferenceBundleSettings.model_validate(knowledge.bundle.model_dump(mode="python"))
    image_channel: ImageChannelRuntime | None = None
    if knowledge.image_channel is not None:
        channel = knowledge.image_channel
        image_channel = ImageChannelRuntime(
            settings=channel,
            image_max_soft_tokens=channel.image_max_soft_tokens,
            max_image_bytes=channel.max_image_bytes,
            max_image_pixels=channel.max_image_pixels,
            allowed_media_types=frozenset(channel.allowed_media_types),
        )
    if knowledge.image_vectors is not None:
        try:
            resolve_cache_directory(
                resolved.project_paths.root, knowledge.image_vectors.cache_directory
            )
        except (ValueError, OSError) as error:
            raise KnowledgeRuntimeConfigurationError(
                "knowledge.image_vectors.cache_directory is not a safe project directory"
            ) from error
    return KnowledgeRuntimeSettings(
        database_path=components["knowledge_database"],
        blob_root=components["knowledge_blob_root"],
        import_limits=import_limits,
        store_limits=store_limits,
        managed_embedding=managed,
        external_embedding=external,
        build_timeout_seconds=knowledge.index.build_timeout_seconds,
        max_snapshot_file_bytes=knowledge.index.max_snapshot_file_bytes,
        retrieval=retrieval,
        bundle=bundle,
        api=knowledge.api,
        auto_bundle=knowledge.auto_bundle,
        concept_retrieval=knowledge.concept_retrieval,
        concept_catalogue_directory=components.get("knowledge_concept_catalogue"),
        concept_pool=knowledge.concept_pool,
        image_channel=image_channel,
        image_vectors=knowledge.image_vectors,
        reference_selection=knowledge.reference_selection,
    )


def load_external_embedding_capability_evidence(
    runtime: ExternalEmbeddingRuntime,
) -> ExternalEmbeddingEvidence:
    """Load one bounded hash-bound probe without exposing its credential.

    The configured extension policy selects the only schema that may qualify it, and the
    evidence must name the exact configured service identity.
    """

    evidence_type = _evidence_type(runtime)
    if evidence_type is None:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding extension policy has no qualifying evidence schema"
        )
    try:
        encoded = read_bounded_project_file(
            runtime.capability_evidence_path,
            max_bytes=MAX_EMBEDDING_EVIDENCE_BYTES,
            project_root=runtime.project_root,
        )
    except ProjectArtifactSizeError as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence exceeds its size limit"
        ) from error
    except (OSError, ValueError) as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence could not be read safely"
        ) from error
    if hashlib.sha256(encoded).hexdigest() != runtime.capability_evidence_sha256:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence hash does not match configuration"
        )
    try:
        if evidence_type is MistralRoleProbeEvidence:
            evidence: ExternalEmbeddingEvidence = MistralRoleProbeEvidence.model_validate(
                loads_bounded(
                    encoded,
                    max_depth=MAX_STORED_JSON_DEPTH,
                    object_pairs_hook=_unique_service_info_fields,
                )
            )
        else:
            evidence = validate_json_bounded(
                evidence_type, encoded, max_depth=MAX_STORED_JSON_DEPTH
            )
    except ValueError as error:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence is invalid for the configured extension policy"
        ) from error
    verify_external_embedding_capability_evidence(runtime, evidence)
    return evidence


def verify_external_embedding_capability_evidence(
    runtime: ExternalEmbeddingRuntime,
    evidence: ExternalEmbeddingEvidence,
) -> None:
    """Refuse evidence that does not qualify exactly this policy and service identity.

    Role-header use (server-owned prompts) is admitted only from role evidence; plain
    evidence admits only the plain client-owned call.
    """

    config = runtime.config
    # ``ExternalEmbeddingRuntime`` already ties the prompt owner to the policy, so the
    # policy's evidence type also fixes who owns the prompts.
    expected_type = _evidence_type(runtime)
    if expected_type is None or type(evidence) is not expected_type:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence does not qualify the configured "
            "extension policy"
        )
    if (
        evidence.protocol != config.protocol
        or evidence.protocol_revision != config.protocol_revision
        or evidence.endpoint_route != config.endpoint_route
        or evidence.base_url != config.base_url
        or evidence.model != config.model
        or evidence.backend_revision != runtime.backend_revision
        or evidence.dimensions != config.dimensions
        or evidence.encoding_format != config.encoding_format
        or (
            isinstance(evidence, (EmbeddingRoleProbeEvidence, MistralRoleProbeEvidence))
            and evidence.backend_extension_policy != config.backend_extension_policy
        )
        or (
            isinstance(evidence, MistralRoleProbeEvidence)
            and (
                evidence.identity.mistral_image != runtime.mistral_image
                or evidence.parity_atol != runtime.mistral_role_parity_atol
            )
        )
    ):
        raise KnowledgeRuntimeConfigurationError(
            "external embedding capability evidence does not match configuration"
        )


def _evidence_type(runtime: ExternalEmbeddingRuntime) -> type[ExternalEmbeddingEvidence] | None:
    policy = runtime.config.backend_extension_policy
    if runtime.family == MISTRAL_EMBEDDING_FAMILY:
        return MistralRoleProbeEvidence if policy == "input_kind_header_v1" else None
    return _EVIDENCE_BY_POLICY.get(policy)


def _required[T](value: T | None, label: str) -> T:
    if value is None:
        raise KnowledgeRuntimeConfigurationError(f"{label} is unavailable")
    return value


def _external_ca_bundle(resolved: ResolvedRuntimeSettings, configured: str | None) -> Path | None:
    """Resolve the external embedding CA bundle with a redacted configuration error."""

    if configured is None:
        return None
    try:
        return resolve_ca_bundle(
            resolved.project_paths,
            configured,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
    except OutboundTlsError as error:
        raise KnowledgeRuntimeConfigurationError(str(error)) from None


__all__ = [
    "ExternalEmbeddingEvidence",
    "ExternalEmbeddingRuntime",
    "KnowledgeRuntimeConfigurationError",
    "KnowledgeRuntimeSettings",
    "assemble_knowledge_runtime_settings",
    "load_external_embedding_capability_evidence",
    "verify_external_embedding_capability_evidence",
]
