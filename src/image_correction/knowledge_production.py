"""Concrete knowledge index, retrieval and frozen-bundle production service."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import struct
import time
import uuid
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from image_correction.auto_reference_negation_judge import NegationJudgeError
from image_correction.concept_catalog import (
    SEMANTIC_PROJECTIONS,
    CatalogueCoverage,
    CatalogueKey,
    ConceptCatalogue,
    ConceptCatalogueError,
    build_concept_catalogue,
)
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.config import KnowledgeAutoBundleSettings
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.curator_retrieval import (
    CuratorContext,
    CuratorFreezeRequest,
    CuratorGrant,
    CuratorRetrievalRequest,
    CuratorRetrievalResult,
    RetrievalReceipt,
)
from image_correction.embedding_families import (
    IMAGE_EMBEDDING_FAMILIES,
    MISTRAL_EMBEDDING_FAMILY,
    QWEN3_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
    EmbeddingRunIdentity,
    qwen3_prompt_identity,
    qwen3_vl_image_preprocessing,
    qwen3_vl_prompt_identity,
)
from image_correction.gpu_lease import GPU_LEASE_CONFLICT_CODE, GPU_LEASE_CONFLICT_STATUS
from image_correction.image_vector_cache import (
    IMAGE_VECTOR_FAMILIES,
    ImageVectorCache,
    ImageVectorSettings,
    resolve_cache_directory,
)
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.knowledge_api import (
    INDEX_BUILD_FAILURE_CODES,
    BundleFreezeRequest,
    IndexStatus,
    KnowledgeApiError,
    ReaderBudgetTransition,
    RetrievalRequest,
    _run_owned_thread,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_CONTRACT_VERSION,
    AUTO_BUNDLE_ID_PATTERN,
    AUTO_BUNDLE_REPRESENTATIVE_VERSION,
    AUTO_THRESHOLD_SET_VERSION,
    BLOB_ID_PATTERN,
    BUNDLE_EXCEEDS_CLIENT_BOUND,
    FACET_POLICY,
    MULTIPLICITY_POLICY,
    PER_KEYWORD_LIMIT_EXCEEDED,
    QUERY_NORMALIZATION,
    QUERY_UNICODE_VERSION,
    AutoBundleBlob,
    AutoBundleEntry,
    AutoBundleError,
    AutoBundleRequest,
    AutoKeywordResolution,
    AutoReferenceBundle,
    AutoReferenceBundleV5,
    AutoSelectionPolicy,
    AutoThresholdSet,
    BlobVerdict,
    BlobVerifier,
    FrozenPictureSelection,
    NormalizedKeyword,
    PictureConceptMatch,
    ScoredRepresentative,
    SnapshotAuthorization,
    auto_bundle_request_sha256,
    build_auto_reference_bundle,
    canonical_bundle_response_bytes,
    destination_vlm_use,
    editor_class_permits,
    may_send_to_cloud,
    normalize_auto_bundle_request,
    picture_assertion_sha256,
    picture_concept_matches,
    resolve_keyword,
    resolve_representative_keywords,
    rights_valid_after,
    snapshot_authorization,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    ConflictPayload,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    KnowledgeRecordKind,
    ReviewState,
    RightsPolicyPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
)
from image_correction.knowledge_import import (
    KnowledgeImagePixelBoundError,
    KnowledgeImportError,
    RasterMediaType,
    validate_raster_image,
)
from image_correction.knowledge_index import (
    ActivatedKnowledgeIndex,
    IndexEmbeddingRequest,
    KnowledgeCandidateEvidence,
    KnowledgeIndexError,
    KnowledgeRequirementEvaluator,
    PreparedKnowledgeIndex,
    RequirementApplicabilityContext,
    finalize_knowledge_index_build,
    prepare_knowledge_index_build,
    stamp_prepared_knowledge_index,
)
from image_correction.knowledge_runtime import (
    ExternalEmbeddingEvidence,
    ExternalEmbeddingRuntime,
    ImageChannelRuntime,
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    load_external_embedding_capability_evidence,
    verify_external_embedding_capability_evidence,
)
from image_correction.knowledge_store import (
    KnowledgeBlobTooLargeError,
    KnowledgeBlobUnavailableError,
    KnowledgeStore,
    KnowledgeStoredJsonError,
    KnowledgeStoreError,
    KnowledgeStoreLimitError,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    managed_embedding_health_reason,
)
from image_correction.model_text_contract import (
    StoreTransferSetupError,
    require_store_reader_policy,
    store_batch_answers,
)
from image_correction.model_text_reader import ModelTextReader, ModelTextReadingError
from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    EmbeddingRoleProbeEvidence,
    MistralRoleProbeEvidence,
    OpenAIEmbeddingError,
    embedding_error_code,
)
from image_correction.qwen_embedding_backend import (
    TransformersQwenEmbeddingBackendFactory,
    format_qwen_embedding_query,
)
from image_correction.reference_bundles import (
    FrozenReferenceBundle,
    build_frozen_reference_bundle,
)
from image_correction.reference_image_channel import (
    ImageChannelThresholds,
    apply_image_channel,
    image_channel_digest,
)
from image_correction.reference_representatives import ImageProjection, select_representatives
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    HybridRetrievalSettings,
    HybridRetrievalTimeoutError,
    RequirementRetrievalResult,
    RetrievalRecord,
    RetrievalSnapshot,
    RetrievalSnapshotDescriptor,
    ScoredRetrievalRecord,
    _raw_cosine,
    rights_class_uses_sha256,
)
from image_correction.references import (
    BindingDecision,
    EdgeType,
    ReferenceAsset,
    ReferenceBindingCandidate,
    ReferenceConcept,
    ReferenceRole,
    RightsAction,
    StoreReaderPolicy,
    StoreTransferBatch,
    StoreTransferSource,
)
from image_correction.requirement_ledger import LedgerRequirement
from image_correction.resources import wait_non_abandonable_task
from image_correction.rights_classes import (
    RightsClassUse,
    canonical_rights_class_uses,
    license_class_permits,
)
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.secrets import LoadedSecret
from image_correction.service_signal_front import TRANSIENT_503_CODES
from image_correction.wait_limits import bounded_offset, milliseconds_to_seconds

_STATE_VERSION: Literal["knowledge-production-state-v1"] = "knowledge-production-state-v1"
# v2 adds the bound text projection (N076); v3 adds the bound lexical form and rights-class use
# digest (R3-KB-IMPORT). An older manifest is refused and rebuilt.
_SNAPSHOT_VERSION: Literal["knowledge-production-snapshot-v3"] = "knowledge-production-snapshot-v3"
# Descriptor fields a manifest binds to the configuration; a missing or unknown value of one
# means the index was built by an older or other build and must be rebuilt, never converted.
_BOUND_DESCRIPTOR_FIELDS = ("text_projection", "lexical_form", "rights_class_uses_sha256")
_BUNDLE_OPERATION_VERSION: Literal["knowledge-bundle-operation-v1"] = (
    "knowledge-bundle-operation-v1"
)
_ACTIVE_POINTER_VERSION: Literal["knowledge-active-pointer-v1"] = "knowledge-active-pointer-v1"
_AUTO_BUNDLE_OPERATION_VERSION: Literal["knowledge-auto-bundle-operation-v2"] = (
    "knowledge-auto-bundle-operation-v2"
)
_AUTO_BUNDLE_FILE_VERSION: Literal["knowledge-auto-bundle-file-v1"] = (
    "knowledge-auto-bundle-file-v1"
)
# Protocol-bound allowlists: bundle and blob ids are matched, never treated as paths.
_AUTO_BUNDLE_ID = re.compile(AUTO_BUNDLE_ID_PATTERN)
_BLOB_ID = re.compile(BLOB_ID_PATTERN)
# Parser-bound: one serialized drop record (record id, reason and reason codes).
_AUTO_BUNDLE_DROP_MAX_BYTES = 8_192
_STATE_MAX_BYTES = 65_536
_ACTIVE_POINTER_MAX_BYTES = 32_768
_BUNDLE_OPERATION_MAX_BYTES = 16_384
_SNAPSHOT_FILE_BASE_BYTES = 65_536
_SNAPSHOT_RECORD_METADATA_BYTES = 262_144
_MILLISECONDS_PER_SECOND = 1_000


def _timeout_at_monotonic(deadline: float) -> asyncio.Timeout:
    """Bound a block by a `time.monotonic` deadline, whatever clock the loop runs on.

    `asyncio.timeout_at` reads `loop.time()`, which is not guaranteed to share the
    `time.monotonic` origin the request deadlines are derived from.
    """

    return asyncio.timeout(max(0.0, deadline - time.monotonic()))


logger = logging.getLogger(__name__)
# Protocol-bound: explicit timeout causes can be relayed even if the upstream status differs.
_EMBEDDING_TIMEOUT_CODES = frozenset({"embedding_timeout", "managed_embedding_timeout"})
# Protocol-bound: the managed worker codes that mean the embedding service could not serve
# (the same set the embedding server answers with 503).
_UNAVAILABLE_EMBEDDING_CODES = frozenset(
    {
        "managed_embedding_overloaded",
        "managed_embedding_backend_unavailable",
        "managed_embedding_closed",
        "managed_embedding_failed",
        "managed_embedding_cleanup_failed",
    }
)


def _index_build_failure_code(error: Exception) -> str:
    if isinstance(error, ExceptionGroup):
        codes = {_index_build_failure_code(item) for item in error.exceptions}
        return codes.pop() if len(codes) == 1 else "index_build_multiple_failures"
    if isinstance(error, TimeoutError):
        return "index_build_timeout"
    if isinstance(error, StoreTransferSetupError):
        return "store_transfer_reader_policy_stale"
    if isinstance(error, KnowledgeIndexError):
        return "index_projection_invalid"
    if isinstance(error, OpenAIEmbeddingError):
        for code in (error.cause, error.remote_code):
            if code in INDEX_BUILD_FAILURE_CODES and code is not None:
                return code
    if (
        isinstance(
            error,
            (
                KnowledgeApiError,
                ModelTextReadingError,
                OpenAIEmbeddingError,
                ManagedEmbeddingError,
                NegationJudgeError,
            ),
        )
        and error.code in INDEX_BUILD_FAILURE_CODES
    ):
        return error.code
    return "index_build_failed"


def _embedding_refusal(error: Exception) -> KnowledgeApiError | None:
    """The specific knowledge failure of a refused embedding, or ``None`` (leave it as raised).

    Gateway and availability statuses have a fixed fallback. Other server failures
    need an explicit transient cause.
    Without a reply, only the client's explicit timeout and admission refusal are mapped.
    """

    if isinstance(error, OpenAIEmbeddingError):
        status = error.status_code
        if status is None:
            if error.code == "embedding_timeout":
                mapped, code = 504, "embedding_timeout"
            elif error.code == "embedding_overloaded":
                mapped, code = 503, "embedding_overloaded"
            else:
                return None
        elif status in (502, 503, 504):
            mapped = 504 if status == 504 else 503
            fallback = "embedding_timeout" if mapped == 504 else "embedding_unavailable"
            code = (
                embedding_error_code(error.cause)
                or embedding_error_code(error.remote_code)
                or fallback
            )
        elif 500 <= status < 600:
            cause = embedding_error_code(error.cause)
            if cause is None:
                return None
            if cause in _EMBEDDING_TIMEOUT_CODES:
                mapped, code = 504, cause
            elif cause in TRANSIENT_503_CODES:
                mapped, code = 503, cause
            else:
                return None
        else:
            return None
    elif isinstance(error, ManagedEmbeddingError):
        if error.code == "managed_embedding_timeout":
            mapped = 504
        elif error.code in _UNAVAILABLE_EMBEDDING_CODES:
            mapped = 503
        else:
            return None
        code = error.cause or error.code
    else:
        return None
    logger.warning("knowledge_embedding_refused status=%s code=%s", mapped, code)
    return KnowledgeApiError(mapped, code, "The embedding service could not serve the request.")


class ProductionEmbeddingRuntime(Protocol):
    """Provider-neutral async embedding boundary owned by the production service."""

    @property
    def supports_bounded_cancellation(self) -> bool: ...

    async def embed(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult: ...

    async def close(self) -> None: ...


class ImageEmbeddingRuntime(Protocol):
    """The optional image side of a production embedding runtime (decision 558).

    Only a role-qualified external service of an image-capable family implements it; the
    in-process managed runtime does not, and an image channel on it is refused.
    """

    @property
    def supports_images(self) -> bool: ...

    async def embed_images(
        self,
        images: Sequence[tuple[str, bytes]],
        *,
        max_image_bytes: int,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult: ...


class ProductionSecretLoader(Protocol):
    """Opaque credential loader injected from the resolved project boundary."""

    def load(self, configured_path: str | Path) -> LoadedSecret: ...


class _ManagedEmbeddingRuntime:
    def __init__(self, service: ManagedEmbeddingService, backend_factory: object = None) -> None:
        self._service = service
        self._backend_factory = backend_factory

    @property
    def supports_bounded_cancellation(self) -> bool:
        return True

    def health_reason(self) -> str | None:
        """The in-process embedding's public 503 reason, mirroring ``embed-serve``."""

        return managed_embedding_health_reason(self._service, self._backend_factory)

    async def service_info(self) -> EmbeddingRunIdentity:
        settings = self._service.settings
        if settings.instruction is None:
            raise KnowledgeRuntimeConfigurationError("Qwen prompt instruction is unavailable")
        if settings.family == QWEN3_VL_EMBEDDING_FAMILY:
            return EmbeddingRunIdentity.model_validate(
                qwen3_vl_prompt_identity(
                    instruction=settings.instruction,
                    dtype=settings.dtype,
                    allow_tf32=settings.allow_tf32,
                    max_length_tokens=settings.max_length_tokens,
                    dimensions=settings.dimensions,
                    modalities=settings.modalities,
                ).as_dict()
            )
        return EmbeddingRunIdentity.model_validate(
            qwen3_prompt_identity(
                instruction=settings.instruction,
                dtype=settings.dtype,
                allow_tf32=settings.allow_tf32,
                max_length_tokens=settings.max_length_tokens,
                dimensions=settings.dimensions,
            ).as_dict()
        )

    async def embed_bound(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult:
        identity = await self.service_info()
        result = await self.embed(input_texts, input_kind=input_kind)
        return replace(result, identity_sha256=identity.sha256())

    async def embed(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult:
        try:
            return await self._service.embed(input_texts, input_kind=input_kind)
        except ManagedEmbeddingError as error:
            if error.code != GPU_LEASE_CONFLICT_CODE:
                refusal = _embedding_refusal(error)
                if refusal is None:
                    raise
                raise refusal from None
            # QA P3-5: the documented dedicated-GPU conflict status, not a generic 500.
            raise KnowledgeApiError(
                GPU_LEASE_CONFLICT_STATUS,
                GPU_LEASE_CONFLICT_CODE,
                "A dedicated GPU is held by another process.",
            ) from None

    async def close(self) -> None:
        await self._service.close()


class _ExternalEmbeddingRuntime:
    """Consume the external client without claiming local model/device ownership."""

    def __init__(
        self,
        settings: ExternalEmbeddingRuntime,
        instruction: str | None,
        client_factory: Callable[[], AsyncOpenAIEmbeddingClient],
        *,
        supports_bounded_cancellation: bool,
        capability_evidence: ExternalEmbeddingEvidence | None = None,
    ) -> None:
        # Exactly one prompt owner per path (R3-E2 PM decision 1): the client formats the
        # Qwen query envelope, or the server applies every prompt from the role header.
        if settings.prompt_owner == "client" and instruction is None:
            raise KnowledgeRuntimeConfigurationError(
                "client-owned embedding prompts require the Qwen instruction"
            )
        if settings.prompt_owner == "server" and instruction is not None:
            raise KnowledgeRuntimeConfigurationError(
                "server-owned embedding prompts take no client instruction"
            )
        # The role header is used only on the strength of role evidence bound to this exact
        # service; without it (or with plain evidence) the server-owned path is refused.
        if capability_evidence is not None:
            verify_external_embedding_capability_evidence(settings, capability_evidence)
        role_qualified = isinstance(
            capability_evidence, (EmbeddingRoleProbeEvidence, MistralRoleProbeEvidence)
        )
        if settings.prompt_owner == "server" and not role_qualified:
            raise KnowledgeRuntimeConfigurationError(
                "server-owned embedding prompts need role-qualified capability evidence"
            )
        self._server_owned = role_qualified
        self.mistral_identity = (
            capability_evidence.identity
            if isinstance(capability_evidence, MistralRoleProbeEvidence)
            else None
        )
        self._settings = settings
        self._instruction = instruction
        self._client_factory = client_factory
        self._client: AsyncOpenAIEmbeddingClient | None = None
        self._client_lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(settings.config.max_concurrent_requests)
        self._admission_lock = asyncio.Lock()
        self._waiting = 0
        self._closed = False
        self._supports_bounded_cancellation = supports_bounded_cancellation
        self._close_task: asyncio.Task[None] | None = None

    @property
    def supports_bounded_cancellation(self) -> bool:
        return self._supports_bounded_cancellation

    async def embed(
        self,
        input_texts: Sequence[str],
        *,
        input_kind: Literal["query", "document"],
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        if self._closed:
            raise KnowledgeApiError(503, "embedding_closed", "Embedding runtime is closed.")
        texts = tuple(input_texts)
        if sum(len(item) for item in texts) > self._settings.max_total_characters:
            raise KnowledgeApiError(
                422,
                "embedding_input_too_large",
                "Embedding input exceeds the configured aggregate character limit.",
            )
        server_owned = self._server_owned
        if server_owned:
            # The server prefixes by role; formatting here too would double the prompt.
            prepared = texts
        elif input_kind == "query":
            assert self._instruction is not None
            prepared = tuple(format_qwen_embedding_query(self._instruction, item) for item in texts)
        else:
            prepared = texts
        async with self._admitted() as deadline:
            client = await self._get_client()
            try:
                async with asyncio.timeout_at(deadline):
                    if server_owned:
                        if bind_identity or self.mistral_identity is not None:
                            result = await client.embed(
                                prepared, input_kind=input_kind, bind_identity=True
                            )
                            return self._verify_mistral_result(result)
                        return await client.embed(prepared, input_kind=input_kind)
                    return await client.embed(prepared)
            except TimeoutError:
                raise KnowledgeApiError(
                    504, "embedding_timeout", "Embedding request reached its deadline."
                ) from None
            except OpenAIEmbeddingError as error:
                refusal = _embedding_refusal(error)
                if refusal is None:
                    raise
                raise refusal from None

    @property
    def supports_images(self) -> bool:
        """Images need the role-qualified, server-prompted wire of an image-capable family."""

        return self._server_owned and self._settings.family in IMAGE_EMBEDDING_FAMILIES

    async def embed_images(
        self,
        images: Sequence[tuple[str, bytes]],
        *,
        max_image_bytes: int,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        """Embed approved reference images through the same admission as text batches."""

        if self._closed:
            raise KnowledgeApiError(503, "embedding_closed", "Embedding runtime is closed.")
        if not self.supports_images:
            raise KnowledgeRuntimeConfigurationError(
                "image embedding needs a role-qualified service of an image-capable family"
            )
        async with self._admitted() as deadline:
            client = await self._get_client()
            try:
                async with asyncio.timeout_at(deadline):
                    result = await client.embed_images(
                        images,
                        max_image_bytes=max_image_bytes,
                        bind_identity=bind_identity or self.mistral_identity is not None,
                    )
                    return self._verify_mistral_result(result)
            except TimeoutError:
                raise KnowledgeApiError(
                    504, "embedding_timeout", "Embedding request reached its deadline."
                ) from None
            except OpenAIEmbeddingError as error:
                refusal = _embedding_refusal(error)
                if refusal is None:
                    raise
                raise refusal from None

    def _verify_mistral_result(self, result: EmbeddingBatchResult) -> EmbeddingBatchResult:
        if (
            self.mistral_identity is not None
            and result.identity_sha256 != self.mistral_identity.sha256()
        ):
            raise KnowledgeApiError(
                409,
                "embedding_identity_mismatch",
                "Mistral response differs from its capability evidence.",
            )
        return result

    @asynccontextmanager
    async def _admitted(self) -> AsyncIterator[float]:
        """Hold one concurrency slot, bounded by the queue size and the request deadline."""

        async with self._admission_lock:
            if self._waiting >= self._settings.max_queue_requests:
                raise KnowledgeApiError(
                    503, "embedding_overloaded", "Embedding admission queue is full."
                )
            self._waiting += 1
        acquired = False
        deadline = asyncio.get_running_loop().time() + self._settings.config.request_timeout_seconds
        try:
            try:
                await asyncio.wait_for(
                    self._semaphore.acquire(),
                    timeout=max(0.0, deadline - asyncio.get_running_loop().time()),
                )
            except TimeoutError:
                raise KnowledgeApiError(
                    504, "embedding_timeout", "Embedding admission reached its deadline."
                ) from None
            acquired = True
        finally:
            async with self._admission_lock:
                self._waiting -= 1
        try:
            yield deadline
        finally:
            if acquired:
                self._semaphore.release()

    async def close(self) -> None:
        self._closed = True
        async with self._client_lock:
            client = self._client
            if client is not None and (self._close_task is None or self._close_task.done()):
                self._close_task = asyncio.create_task(client.close())
            close_task = self._close_task
        if client is None:
            return
        assert close_task is not None
        try:
            await asyncio.wait_for(
                asyncio.shield(close_task),
                timeout=self._settings.close_timeout_seconds,
            )
        except TimeoutError:
            close_task.cancel()
            await self._drain_close_task(close_task)
            raise KnowledgeApiError(
                504, "embedding_close_timeout", "Embedding runtime did not close in time."
            ) from None
        except asyncio.CancelledError:
            close_task.cancel()
            await self._drain_close_task(close_task)
            raise

    @staticmethod
    async def _drain_close_task(close_task: asyncio.Task[None]) -> None:
        current = asyncio.current_task()
        while not close_task.done():
            if current is not None and current.cancelling():
                current.uncancel()
            try:
                await asyncio.shield(close_task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        with suppress(asyncio.CancelledError, Exception):
            close_task.result()

    async def service_info(self) -> EmbeddingRunIdentity:
        # Client-owned prompts cannot be attested by this server's service-info.
        if self._settings.prompt_owner != "server":
            raise KnowledgeRuntimeConfigurationError(
                "digest v2 requires server-owned external embedding prompts"
            )
        identity = await (await self._get_client()).service_info()
        if self.mistral_identity is not None and identity != self.mistral_identity:
            raise KnowledgeRuntimeConfigurationError("Mistral capability evidence is stale")
        return identity

    async def image_preprocessing(self) -> dict[str, object]:
        """The pixel pipeline the image-serving service echoes (Qwen3-VL family)."""

        return await (await self._get_client()).image_preprocessing()

    async def embed_bound(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult:
        if self._settings.prompt_owner != "server":
            raise KnowledgeRuntimeConfigurationError("digest v2 requires server-owned prompts")
        return await self.embed(input_texts, input_kind=input_kind, bind_identity=True)

    async def _get_client(self) -> AsyncOpenAIEmbeddingClient:
        async with self._client_lock:
            if self._closed:
                raise KnowledgeApiError(503, "embedding_closed", "Embedding runtime is closed.")
            if self._client is None:
                self._client = self._client_factory()
            return self._client


class ExternalEmbeddingClientFactory(Protocol):
    @property
    def supports_bounded_cancellation(self) -> bool: ...

    def __call__(
        self,
        settings: ExternalEmbeddingRuntime,
    ) -> AsyncOpenAIEmbeddingClient: ...


def compose_production_embedding_runtime(
    runtime: KnowledgeRuntimeSettings,
    *,
    managed_backend_factory: ManagedEmbeddingBackendFactory | None = None,
    external_client_factory: ExternalEmbeddingClientFactory | None = None,
    secret_loader: ProductionSecretLoader | None = None,
) -> ProductionEmbeddingRuntime:
    """Select exactly one configured provider and never fall back between providers."""

    if runtime.managed_embedding is not None:
        if runtime.external_embedding is not None:
            raise KnowledgeRuntimeConfigurationError("embedding providers are not disjoint")
        managed_family = runtime.managed_embedding.family
        if managed_family not in (QWEN3_EMBEDDING_FAMILY, QWEN3_VL_EMBEDDING_FAMILY):
            # embeddinggemma2 needs transformers 5.19.0 from .venv-embedding-gemma2, which
            # the knowledge service's .venv cannot host (decision 160a). It runs only as
            # its own embed-serve, reached through the external provider.
            raise KnowledgeRuntimeConfigurationError(
                "the in-process managed embedding supports only qwen3_embedding and "
                "qwen3_vl_embedding; run embeddinggemma2 as embed-serve and reach it "
                "through openai_embeddings"
            )
        if managed_family == QWEN3_VL_EMBEDDING_FAMILY and (
            "image" in runtime.managed_embedding.modalities
        ):
            # Text retrieval runs in-process (decision 560); the image channel needs the
            # image-capable embed-serve reached through openai_embeddings.
            raise KnowledgeRuntimeConfigurationError(
                "the in-process qwen3_vl_embedding serves text only; run embed-serve for images"
            )
        backend_factory: ManagedEmbeddingBackendFactory
        if managed_backend_factory is not None:
            backend_factory = managed_backend_factory
        elif managed_family == QWEN3_VL_EMBEDDING_FAMILY:
            # The backend module imports torch and transformers only when a worker loads.
            from image_correction.qwen3_vl_embedding_backend import (
                TransformersQwen3VLEmbeddingBackendFactory,
            )

            backend_factory = TransformersQwen3VLEmbeddingBackendFactory()
        else:
            backend_factory = TransformersQwenEmbeddingBackendFactory()
        service = ManagedEmbeddingService(runtime.managed_embedding, backend_factory)
        return _ManagedEmbeddingRuntime(service, backend_factory)
    external = runtime.external_embedding
    if external is None:
        raise KnowledgeRuntimeConfigurationError("knowledge embedding provider is unavailable")
    if secret_loader is None:
        raise KnowledgeRuntimeConfigurationError(
            "external embedding requires the project secret loader"
        )
    evidence = load_external_embedding_capability_evidence(external)

    def client_factory() -> AsyncOpenAIEmbeddingClient:
        if external_client_factory is not None:
            return external_client_factory(external)
        return AsyncOpenAIEmbeddingClient(
            external.config,
            lambda: secret_loader.load(external.credential_configured_path).value,
        )

    cancellation_supported = external_client_factory is None or bool(
        getattr(external_client_factory, "supports_bounded_cancellation", False)
    )
    return _ExternalEmbeddingRuntime(
        external,
        external.instruction,
        client_factory,
        supports_bounded_cancellation=cancellation_supported,
        capability_evidence=evidence,
    )


class _PersistedEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    domain: KnowledgeDomain
    asset_id: str
    subject_ids: frozenset[str]
    facets: tuple[tuple[str, FacetValue], ...]
    assertion_facts: frozenset[str]


class _PersistedSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["knowledge-production-snapshot-v3"] = _SNAPSHOT_VERSION
    descriptor: RetrievalSnapshotDescriptor
    records: tuple[RetrievalRecord, ...]
    evidence: Mapping[str, _PersistedEvidence]
    # Absence marks a legacy/unbound index, never implicit Qwen evidence.
    embedding_identity: EmbeddingRunIdentity | None = None
    # Assets the build left out because their rights class does not permit ``text_index``.
    skipped_rights_class: int = Field(ge=0)
    transfer_reader_policy: StoreReaderPolicy | None = None
    image_projection: ImageProjection | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def _validate_transition_proof(snapshot: _PersistedSnapshot, policy: StoreReaderPolicy) -> None:
    if snapshot.transfer_reader_policy != policy:
        raise StoreTransferSetupError("store_transfer_reader_policy_stale")
    batches: tuple[StoreTransferBatch, ...] | None = None
    expected: set[StoreTransferSource] = set()
    for record in snapshot.records:
        candidate = record.candidate
        proof = candidate.store_transfer_proof
        if proof is None:
            raise ValueError("maintenance requires complete store transfer proof")
        if batches is None:
            batches = proof.batches
        elif batches != proof.batches:
            raise ValueError("store transfer proof batches differ across records")
        for role, phrases in (
            ("allowed", candidate.transfer_policy.allowed_properties),
            ("prohibited", candidate.transfer_policy.prohibited_properties),
        ):
            for phrase in phrases:
                expected.add(
                    StoreTransferSource(
                        record_id=proof.record_id,
                        payload_sha256=proof.payload_sha256,
                        transfer_role=cast(Literal["allowed", "prohibited"], role),
                        phrase_sha256=_digest_text(phrase),
                    )
                )
    all_batches = batches or ()
    if len(all_batches) > policy.max_calls:
        raise ValueError("store transfer proof exceeds its pinned call cap")
    sources: set[StoreTransferSource] = set()
    for batch in all_batches:
        require_store_reader_policy(batch.policy, policy, has_phrases=True)
        store_batch_answers(batch)
        if sources.intersection(batch.sources):
            raise ValueError("store transfer proof repeats a source across batches")
        sources.update(batch.sources)
    if sources != expected:
        raise ValueError("store transfer proof does not cover the snapshot sources")


class _ProductionState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["knowledge-production-state-v1"] = _STATE_VERSION
    build_id: str | None = None
    build_key_sha256: str | None = None
    build_actor_id: str | None = None
    activated_by: str | None = None
    state: Literal["idle", "building", "ready", "failed"] = "idle"
    active_revision: str | None = None
    candidate_revision: str | None = None
    indexed_records: int = Field(default=0, ge=0)
    # Assets of the reported index left out by the rights-class map (0 in a state written
    # before the count existed, like ``indexed_records``).
    skipped_rights_class: int = Field(default=0, ge=0)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    failure_code: str | None = None
    candidate_database_path: Path | None = None
    candidate_manifest_path: Path | None = None
    candidate_database_size_bytes: int | None = Field(default=None, ge=1)
    candidate_manifest_size_bytes: int | None = Field(default=None, ge=1)
    candidate_manifest_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class _BundleOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["knowledge-bundle-operation-v1"] = _BUNDLE_OPERATION_VERSION
    request_sha256: str
    bundle_id: str
    actor_id: str


_CURATOR_BUNDLE_ID = re.compile(r"bundle-[0-9a-f]{24}")


class _CuratorBundleOwner(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    actor_id: RegistryId
    bundle_sha256: Sha256Digest


class _AutoBundleOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    # v2: the idempotency key is (principal, job, ledger, destination), decision D2.
    contract_version: Literal["knowledge-auto-bundle-operation-v2"] = _AUTO_BUNDLE_OPERATION_VERSION
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bundle_id: str = Field(pattern=AUTO_BUNDLE_ID_PATTERN)
    principal_id: str = Field(min_length=1, max_length=128)
    destination: Literal["local", "cloud"]


class _AutoBundleFile(BaseModel):
    """The exact size and digest of one stored bundle file, written at freeze time.

    A stored bundle is read with the bound it was frozen with, so a later change to the
    profile's keyword or per-keyword limits never makes an existing bundle unreadable.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["knowledge-auto-bundle-file-v1"] = _AUTO_BUNDLE_FILE_VERSION
    bundle_id: str = Field(pattern=AUTO_BUNDLE_ID_PATTERN)
    byte_size: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _SnapshotRebuildRequiredError(RuntimeError):
    """A persisted snapshot predates the manifest version or binds another index setting."""

    def __init__(self, built: str, configured: str) -> None:
        super().__init__(built)
        self.built = built
        self.configured = configured


class _ActiveSnapshotPointer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    contract_version: Literal["knowledge-active-pointer-v1"] = _ACTIVE_POINTER_VERSION
    snapshot_id: str
    database_path: Path
    manifest_path: Path
    database_size_bytes: int = Field(ge=1)
    manifest_size_bytes: int = Field(ge=1)
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class KnowledgeProductionPaths:
    """Protocol-defined sidecars derived from the configured index snapshot path."""

    state: Path
    active_manifest: Path
    bundles: Path
    bundle_operations: Path
    # R3-A2: automatic bundles and their (job, ledger) idempotency records.
    auto_bundles: Path
    auto_bundle_operations: Path

    @classmethod
    def from_snapshot_path(cls, snapshot_path: Path) -> KnowledgeProductionPaths:
        name = snapshot_path.name
        return cls(
            state=snapshot_path.with_name(f".{name}.production-state.json"),
            active_manifest=snapshot_path.with_name(f".{name}.active-manifest.json"),
            bundles=snapshot_path.with_name(f".{name}.bundles"),
            bundle_operations=snapshot_path.with_name(f".{name}.bundle-operations"),
            auto_bundles=snapshot_path.with_name(f".{name}.auto-bundles"),
            auto_bundle_operations=snapshot_path.with_name(f".{name}.auto-bundle-operations"),
        )


@dataclass(frozen=True, slots=True)
class _PinnedDirectoryLineage:
    path: Path
    identity: os.stat_result


class ConcreteKnowledgeProductionService:
    """Durable composition of store projection, embeddings, retrieval and bundles."""

    def __init__(
        self,
        *,
        store: KnowledgeStore,
        runtime: KnowledgeRuntimeSettings,
        embeddings: ProductionEmbeddingRuntime,
        now: Callable[[], datetime] | None = None,
        pool_bindings: PoolBindingRegistry | None = None,
        transfer_reader_policy: StoreReaderPolicy | None = None,
        transfer_reader_factory: Callable[[], ModelTextReader] | None = None,
        curator_context: CuratorContext | None = None,
        reader_budget_transition: ReaderBudgetTransition | None = None,
    ) -> None:
        """``pool_bindings`` is the record of ok concept-pool results a request-v3 ``concept_id``
        is checked against (None: the route is off and a v3 concept keyword is refused)."""

        self._store = store
        self._runtime = runtime
        self._embeddings = embeddings
        self._pool_bindings = pool_bindings
        self._transfer_reader_policy = transfer_reader_policy
        self._transfer_reader_factory = transfer_reader_factory
        self._curator_context = curator_context
        self._reader_budget_transition = reader_budget_transition
        self._transition_pointer: _ActiveSnapshotPointer | None = None
        if not embeddings.supports_bounded_cancellation:
            raise KnowledgeRuntimeConfigurationError(
                "knowledge production requires bounded embedding cancellation"
            )
        self._now = now or (lambda: datetime.now(UTC))
        self._paths = KnowledgeProductionPaths.from_snapshot_path(runtime.retrieval.snapshot_path)
        _validate_production_paths(runtime, self._paths)
        self._path_identity_failure: str | None = None
        self._directory_lineages = _pin_production_directories(runtime, self._paths)
        self._lock = asyncio.Lock()
        self._catalogue_lock = asyncio.Lock()
        self._catalogue: tuple[CatalogueKey, ConceptCatalogue] | None = None
        self._bundle_lock = asyncio.Lock()
        # R3-A2: one lock per in-flight (principal, job, ledger) key, so identical
        # retries serialize while independent jobs freeze concurrently.
        self._auto_bundle_locks: dict[str, asyncio.Lock] = {}
        self._auto_bundle_lock_users: dict[str, int] = {}
        self._build_task: asyncio.Task[None] | None = None
        self._retrieval_tasks: set[asyncio.Task[object]] = set()
        self._close_task: asyncio.Task[None] | None = None
        self._closed = False
        try:
            self._state = self._load_state()
            self._active = self._load_active_snapshot()
        except KnowledgeStoredJsonError as error:
            # Startup reports corrupt persisted state as a setup failure (the CLI's
            # structured exit 2); request-time reads keep their 422 integrity mapping.
            raise KnowledgeRuntimeConfigurationError(
                "persisted knowledge production state could not be restored"
            ) from error
        if (
            self._active is not None
            and self._state.active_revision != self._active.snapshot.descriptor.snapshot_id
        ):
            self._state = self._state.model_copy(
                update={
                    "state": "idle",
                    "active_revision": self._active.snapshot.descriptor.snapshot_id,
                    "indexed_records": self._active.snapshot.descriptor.record_count,
                    "skipped_rights_class": self._active.skipped_rights_class,
                    "candidate_revision": None,
                    "candidate_database_path": None,
                    "candidate_manifest_path": None,
                    "candidate_database_size_bytes": None,
                    "candidate_manifest_size_bytes": None,
                    "candidate_manifest_sha256": None,
                }
            )
            self._write_state()
        self._close_timeout_seconds = (
            runtime.managed_embedding.close_timeout_seconds
            if runtime.managed_embedding is not None
            else runtime.external_embedding.close_timeout_seconds
            if runtime.external_embedding is not None
            else 0.0
        )

    async def get_index_status(self) -> IndexStatus:
        active = self._active
        coverage = await self.catalogue_coverage(build=True)
        async with self._lock:
            if self._active is not active:
                coverage = None
            return self._status().model_copy(update={"catalogue_coverage": coverage})

    def index_maintenance(self) -> bool:
        return self._transition_pointer is not None

    def _verify_transition_pointer(self) -> None:
        if (
            self._transition_pointer is not None
            and self._read_owned_model(
                self._paths.active_manifest,
                _ActiveSnapshotPointer,
                max_bytes=_ACTIVE_POINTER_MAX_BYTES,
            )
            != self._transition_pointer
        ):
            raise KnowledgeApiError(
                409, "index_transition_pointer_changed", "The pinned active index changed."
            )

    async def catalogue_key(self) -> CatalogueKey | None:
        """Identify the activated index and the current generation of this pinned store."""
        active = self._active
        if active is None or self._closed:
            return None
        generation = await _run_owned_thread(self._store_generation)
        if self._active is not active or self._closed:
            return None
        return active.snapshot.descriptor.snapshot_id, generation

    def _store_generation(self) -> int:
        with self._store.read_snapshot() as snapshot:
            return snapshot.commit_generation()

    def _cached_catalogue(self, key: CatalogueKey) -> ConceptCatalogue | None:
        cached = self._catalogue
        if cached is None or cached[0] != key:
            return None
        catalogue = cached[1]
        horizon = catalogue.rights_horizon
        return catalogue if horizon is None or self._now() < horizon else None

    async def load_concept_catalogue(self, key: CatalogueKey) -> ConceptCatalogue:
        """Project live approved facts through exact membership in the captured index."""
        async with self._catalogue_lock:
            cached = self._cached_catalogue(key)
            if cached is not None:
                return cached
            active = self._active
            if active is None or active.snapshot.descriptor.snapshot_id != key[0]:
                raise ConceptCatalogueError("the active index changed during catalogue build")
            catalogue = await _run_owned_thread(self._project_live_catalogue, active, key[1])
            if self._active is not active or await self.catalogue_key() != key:
                raise ConceptCatalogueError("the catalogue inputs changed during build")
            self._catalogue = key, catalogue
            return catalogue

    def _project_live_catalogue(
        self, active: ActivatedKnowledgeIndex, generation: int
    ) -> ConceptCatalogue:
        selection = self._runtime.reference_selection
        projection = active.image_projection if selection is not None else None
        descriptor = active.snapshot.descriptor
        if selection is not None and (
            projection is None
            or projection.selection_sha256 != selection.sha256()
            or projection.sha256() != descriptor.image_projection_sha256
        ):
            raise ConceptCatalogueError(
                "the active index does not bind the configured representatives"
            )
        with self._store.read_snapshot() as snapshot:
            if snapshot.commit_generation() != generation:
                raise ConceptCatalogueError("the knowledge store advanced during catalogue build")
            heads = snapshot.list_current()
        membership = {
            (item.reference_asset_id, item.reference_version_id, item.reference_sha256)
            for row in active.snapshot.records
            if (item := row.candidate) is not None
        }
        return build_concept_catalogue(
            heads,
            text_projection=self._runtime.retrieval.text_projection,
            evaluated_at=self._now(),
            rights_class_uses=self._runtime.retrieval.rights_class_uses,
            indexed_assets=membership,
            representative_projection=projection,
            representative_snapshot_id=descriptor.snapshot_id if projection is not None else None,
        )

    async def catalogue_coverage(self, *, build: bool = False) -> CatalogueCoverage | None:
        """Return current coverage. Public health only reads already projected data."""
        if self._runtime.retrieval.text_projection not in SEMANTIC_PROJECTIONS:
            return None
        try:
            async with asyncio.timeout(
                milliseconds_to_seconds(self._runtime.api.public_request_timeout_ms)
            ):
                key = await self.catalogue_key()
                if key is None:
                    return None
                catalogue = (
                    await self.load_concept_catalogue(key) if build else self._cached_catalogue(key)
                )
                return None if catalogue is None else catalogue.coverage
        except (ConceptCatalogueError, KnowledgeStoreError, TimeoutError):
            return None

    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        if self._transfer_reader_policy is None:
            raise KnowledgeApiError(
                409,
                "store_transfer_reader_off_or_missing",
                "Configure Reader 2 before stamping an index.",
            )
        if self._transfer_reader_factory is None:
            raise KnowledgeApiError(
                409,
                "store_transfer_reader_unavailable",
                "The configured Reader 2 identity can verify existing receipts.",
            )
        key_sha256 = _digest_text(idempotency_key)
        async with self._lock:
            if self._closed:
                raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")
            self._verify_transition_pointer()
            if self._state.build_key_sha256 == key_sha256:
                if self._state.build_actor_id != actor_id:
                    raise KnowledgeApiError(
                        409,
                        "idempotency_conflict",
                        "Idempotency key belongs to another authenticated actor.",
                    )
                return self._status()
            if self._state.state == "building":
                raise KnowledgeApiError(409, "index_build_in_progress", "An index build is active.")
            if self._state.state == "ready":
                raise KnowledgeApiError(
                    409, "index_candidate_pending", "The ready index candidate must be activated."
                )
            build_id = f"build-{uuid.uuid4().hex}"
            started_at = self._now()
            self._state = _ProductionState(
                build_id=build_id,
                build_key_sha256=key_sha256,
                build_actor_id=actor_id,
                state="building",
                active_revision=self._state.active_revision,
                indexed_records=0,
                started_at=started_at,
            )
            self._write_state()
            build_deadline = asyncio.get_running_loop().time() + self._runtime.build_timeout_seconds
            self._build_task = asyncio.create_task(self._run_build(build_id, build_deadline))
            return self._status()

    async def activate_index(
        self, *, build_id: str, actor_id: str, expected_etag: str
    ) -> IndexStatus:
        async with self._lock:
            self._require_open()
            if self._state.state != "ready" or self._state.build_id != build_id:
                raise KnowledgeApiError(409, "index_build_not_ready", "Index build is not ready.")
            if expected_etag != self._status().etag:
                raise KnowledgeApiError(409, "index_etag_mismatch", "Index status changed.")
            candidate = await _run_owned_index_stage(self._load_candidate_snapshot)
            self._verify_transition_pointer()
            candidate_database = self._required_candidate_database()
            candidate_manifest = self._state.candidate_manifest_path
            if candidate_manifest is None:
                raise KnowledgeApiError(
                    409, "index_candidate_missing", "Index candidate is missing."
                )
            pointer = _ActiveSnapshotPointer(
                snapshot_id=candidate.snapshot.descriptor.snapshot_id,
                database_path=candidate_database,
                manifest_path=candidate_manifest,
                database_size_bytes=self._required_candidate_database_size(),
                manifest_size_bytes=self._required_candidate_manifest_size(),
                manifest_sha256=self._required_candidate_manifest_sha256(),
            )
            self._write_json(
                self._paths.active_manifest,
                pointer.model_dump(mode="json"),
            )
            self._active = candidate
            self._state = _ProductionState(
                build_id=self._state.build_id,
                build_key_sha256=self._state.build_key_sha256,
                build_actor_id=self._state.build_actor_id,
                activated_by=actor_id,
                state="idle",
                active_revision=candidate.snapshot.descriptor.snapshot_id,
                indexed_records=candidate.snapshot.descriptor.record_count,
                skipped_rights_class=candidate.skipped_rights_class,
            )
            self._write_state()
            self._transition_pointer = None
            return self._status()

    async def retrieve_for_curator(
        self, request: CuratorRetrievalRequest, *, actor_id: str
    ) -> CuratorRetrievalResult:
        context = self._curator_context
        grant = (
            None
            if context is None
            else context.grant(actor_id, request.requirement_id, self._now())
        )
        trusted = RetrievalRequest(
            requirementId=request.requirement_id,
            query=request.query,
            language=request.language,
            domain=request.domain,
            limit=request.limit,
            ledger=None if grant is None else grant.ledger,
            applicabilityContext=None if grant is None else grant.applicability,
        )
        result = await self.retrieve(trusted)
        if context is None or context.grant(actor_id, request.requirement_id, self._now()) is None:
            raise KnowledgeApiError(
                422,
                "trusted_retrieval_context_required",
                "The reviewed requirement grant is unavailable.",
            )
        token = context.issue(actor_id, request, result)
        if token is None:
            raise KnowledgeApiError(
                429, "curator_receipt_capacity", "Curator retrieval receipt capacity is full."
            )
        return CuratorRetrievalResult(
            snapshot_id=result.snapshot_id,
            requirement_id=result.requirement_id,
            query_text=result.query_text,
            candidates=result.candidates,
            retrieval_receipt=token,
        )

    async def retrieve(self, request: RetrievalRequest) -> RequirementRetrievalResult:
        current = asyncio.current_task()
        async with self._lock:
            if self._closed:
                raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")
            self._require_serving_policy()
            active = self._active
            if current is not None:
                self._retrieval_tasks.add(current)
        try:
            return await self._retrieve_active(request, active)
        finally:
            if current is not None:
                self._retrieval_tasks.discard(current)

    async def _retrieve_active(
        self,
        request: RetrievalRequest,
        active: ActivatedKnowledgeIndex | None,
    ) -> RequirementRetrievalResult:
        deadline = time.monotonic() + milliseconds_to_seconds(
            self._runtime.api.public_request_timeout_ms
        )
        if active is None:
            raise KnowledgeApiError(409, "index_not_active", "No knowledge index is active.")
        requirement, context = _validated_retrieval_context(request)
        context = context.model_copy(update={"evaluated_at": self._now()})
        try:
            async with _timeout_at_monotonic(deadline):
                if self._uses_mistral():
                    identity = await self._require_embedding_identity()
                    if active.embedding_identity != identity:
                        raise KnowledgeApiError(
                            409,
                            "embedding_identity_mismatch",
                            "The active index uses another embedding identity.",
                        )
                    embedding = await self._embed_identity_bound(
                        (request.query,), identity, input_kind="query"
                    )
                else:
                    embedding = await self._embeddings.embed((request.query,), input_kind="query")
        except TimeoutError:
            raise KnowledgeApiError(
                504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
            ) from None
        _validate_embedding_result(
            embedding,
            model=self._runtime.retrieval.embedding_model,
            dimensions=self._runtime.retrieval.dimensions,
            expected_count=1,
        )
        evaluator = KnowledgeRequirementEvaluator(active.evidence, lambda _: context)
        try:
            result = await active.retriever.retrieve_async(
                requirement,
                embedding.vectors[0],
                deadline_monotonic=deadline,
                candidate_evaluator=evaluator,
            )
        except HybridRetrievalTimeoutError:
            raise KnowledgeApiError(
                504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
            ) from None
        except Exception:
            raise KnowledgeApiError(
                500, "retrieval_failed", "Knowledge retrieval failed."
            ) from None
        return result.model_copy(update={"candidates": result.candidates[: request.limit]})

    def _require_live_curator_receipt(
        self, actor_id: str, token: str
    ) -> tuple[RetrievalReceipt, CuratorGrant]:
        if self._closed:
            raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")
        context = self._curator_context
        if context is None:
            raise KnowledgeApiError(
                422, "trusted_bundle_context_required", "Bundle freezing requires a reviewed grant."
            )
        receipt = context.receipt(actor_id, token)
        grant = (
            None
            if receipt is None
            else context.grant(actor_id, receipt.request.requirement_id, self._now())
        )
        if receipt is None or grant is None:
            raise KnowledgeApiError(
                409,
                "retrieval_receipt_unavailable",
                "Run a new retrieval before freezing a bundle.",
            )
        active = self._active
        if active is None or active.snapshot.descriptor.snapshot_id != receipt.snapshot_id:
            raise KnowledgeApiError(
                409, "retrieval_result_changed", "The active trusted snapshot changed."
            )
        return receipt, grant

    async def freeze_for_curator(
        self, request: CuratorFreezeRequest, *, actor_id: str, idempotency_key: str
    ) -> FrozenReferenceBundle:
        async with self._bundle_lock:
            self._require_serving_policy()
            receipt, grant = self._require_live_curator_receipt(actor_id, request.retrieval_receipt)
            trusted = RetrievalRequest(
                **receipt.request.model_dump(by_alias=True),
                ledger=grant.ledger,
                applicabilityContext=grant.applicability,
            )
            bundle = await self._freeze_bundle_serialized(
                BundleFreezeRequest(
                    mapping_version="curator-mapping-v1",
                    retrieval_result=receipt.retrieval_result(),
                    selected_record_ids=request.selected_record_ids,
                    retrieval_request=trusted,
                    ledger=grant.ledger,
                ),
                actor_id=actor_id,
                idempotency_key=idempotency_key,
                curator_receipt=request.retrieval_receipt,
            )
            path = self._curator_bundle_owner_path(actor_id, bundle.bundle_id)
            owner = _CuratorBundleOwner(actor_id=actor_id, bundle_sha256=bundle.bundle_sha256)
            # Publish ownership after the bundle and operation. A retry can finish this write.
            existing_owner = self._read_owned_model(
                path, _CuratorBundleOwner, max_bytes=_BUNDLE_OPERATION_MAX_BYTES
            )
            if existing_owner != owner:
                self._write_json(path, owner.model_dump(mode="json"))
            return bundle

    async def freeze_bundle(
        self,
        request: BundleFreezeRequest,
        *,
        actor_id: str,
        idempotency_key: str,
    ) -> FrozenReferenceBundle:
        async with self._bundle_lock:
            return await self._freeze_bundle_serialized(
                request,
                actor_id=actor_id,
                idempotency_key=idempotency_key,
            )

    async def get_bundle(self, bundle_id: str) -> FrozenReferenceBundle | None:
        self._require_serving_policy()
        if _CURATOR_BUNDLE_ID.fullmatch(bundle_id) is None:
            return None
        bundle = self._read_owned_model(
            self._paths.bundles / f"{bundle_id}.json",
            FrozenReferenceBundle,
            max_bytes=self._bundle_file_max_bytes(),
        )
        return bundle if bundle is not None and bundle.bundle_id == bundle_id else None

    def _curator_bundle_owner_path(self, actor_id: str, bundle_id: str) -> Path:
        return self._paths.bundles / f"{bundle_id}.{_digest_text(actor_id)}.owner.json"

    async def get_curator_bundle(
        self, bundle_id: str, *, actor_id: str
    ) -> FrozenReferenceBundle | None:
        self._require_serving_policy()
        if _CURATOR_BUNDLE_ID.fullmatch(bundle_id) is None:
            return None
        owner = self._read_owned_model(
            self._curator_bundle_owner_path(actor_id, bundle_id),
            _CuratorBundleOwner,
            max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
        )
        if owner is not None:
            if owner.actor_id != actor_id:
                return None
            expected_sha256 = owner.bundle_sha256
        else:
            context = self._curator_context
            legacy = None if context is None else context.legacy_bundle(actor_id, bundle_id)
            if legacy is None:
                return None
            operation = self._read_owned_model(
                self._bundle_operation_path(legacy.operation_key),
                _BundleOperation,
                max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
            )
            if (
                operation is None
                or operation.actor_id != actor_id
                or operation.bundle_id != bundle_id
            ):
                return None
            expected_sha256 = legacy.bundle_sha256
        bundle = await self.get_bundle(bundle_id)
        return bundle if bundle is not None and bundle.bundle_sha256 == expected_sha256 else None

    async def _freeze_bundle_serialized(
        self,
        request: BundleFreezeRequest,
        *,
        actor_id: str,
        idempotency_key: str,
        curator_receipt: str | None = None,
    ) -> FrozenReferenceBundle:
        self._require_serving_policy()
        retrieval_request = request.retrieval_request
        ledger = request.ledger
        if retrieval_request is None or ledger is None:
            raise KnowledgeApiError(
                422,
                "trusted_bundle_context_required",
                "Bundle freezing requires the trusted ledger and applicability context.",
            )
        if retrieval_request.ledger != ledger:
            raise KnowledgeApiError(
                422, "bundle_ledger_mismatch", "Bundle ledger does not match retrieval."
            )
        _validated_retrieval_context(retrieval_request)
        fingerprint = {"actor_id": actor_id, "request": request.model_dump(mode="python")}
        if curator_receipt is None:
            operation_path = self._bundle_operation_path(idempotency_key)
        else:
            fingerprint["retrieval_receipt"] = curator_receipt
            operation_key = _canonical_sha256([actor_id, idempotency_key])
            operation_path = self._paths.bundle_operations / f"curator-{operation_key}.json"
        request_sha256 = _canonical_sha256(fingerprint)
        existing_operation = self._read_owned_model(
            operation_path,
            _BundleOperation,
            max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
        )
        if existing_operation is not None:
            if (
                existing_operation.actor_id != actor_id
                or existing_operation.request_sha256 != request_sha256
            ):
                raise KnowledgeApiError(
                    409, "idempotency_conflict", "Idempotency key was already used."
                )
            existing = await self.get_bundle(existing_operation.bundle_id)
            if existing is None:
                raise KnowledgeApiError(
                    500, "bundle_ledger_inconsistent", "Bundle operation is incomplete."
                )
            if curator_receipt is not None:
                now = self._now()
                if existing.expires_at <= now:
                    raise KnowledgeApiError(409, "bundle_expired", "The frozen bundle expired.")
                await self._check_curator_selection(
                    request.retrieval_result, request.selected_record_ids, now
                )
                self._require_live_curator_receipt(actor_id, curator_receipt)
            return existing
        recomputed = await self.retrieve(retrieval_request)
        if recomputed != request.retrieval_result:
            raise KnowledgeApiError(
                409,
                "retrieval_result_changed",
                "Retrieval result does not match the active trusted snapshot.",
            )
        selected_ids = set(request.selected_record_ids)
        if len(selected_ids) != len(request.selected_record_ids):
            raise KnowledgeApiError(
                422, "bundle_selection_invalid", "Bundle selection contains duplicates."
            )
        if len(selected_ids) > min(
            self._runtime.bundle.max_entries,
            self._runtime.bundle.max_entries_per_requirement,
        ):
            raise KnowledgeApiError(
                422,
                "bundle_selection_limit_exceeded",
                "Bundle selection exceeds its configured requirement or total limit.",
            )
        candidates = tuple(item for item in recomputed.candidates if item.record_id in selected_ids)
        if len(candidates) != len(selected_ids):
            raise KnowledgeApiError(
                422, "bundle_selection_invalid", "Bundle selection is not in retrieval output."
            )
        if any(item.binding.decision is not BindingDecision.ACCEPTED for item in candidates):
            raise KnowledgeApiError(
                422,
                "bundle_selection_not_accepted",
                "Bundle selection contains evidence that did not pass deterministic gates.",
            )
        # Every frozen entry reaches the local verifier, so a curator-selected record whose
        # rights class does not permit ``local_vlm`` is refused and counted, never dropped
        # silently; the freeze below narrows the editor and cloud projections per use.
        class_uses = self._runtime.retrieval.rights_class_uses
        class_denied = sum(
            not license_class_permits(
                item.rights_policy.license_id, RightsClassUse.LOCAL_VLM, class_uses
            )
            for item in candidates
        )
        if class_denied:
            raise KnowledgeApiError(
                422,
                "bundle_selection_rights_class",
                f"{class_denied} selected record(s) have a rights class that does not permit "
                "the local verifier.",
            )
        evaluated_at = self._now()
        # The curator bundle refuses rights expired at freeze time, so the current
        # rights must still be valid then (R3-A2 T1).
        await self._check_curator_selection(recomputed, selected_ids, evaluated_at)
        if curator_receipt is not None:
            self._require_live_curator_receipt(actor_id, curator_receipt)
        selected_result = recomputed.model_copy(update={"candidates": candidates})
        try:
            bundle = build_frozen_reference_bundle(
                self._runtime.bundle,
                ledger,
                (selected_result,),
                evaluated_at=evaluated_at,
                rights_class_uses=class_uses,
            )
        except Exception:
            raise KnowledgeApiError(
                422, "bundle_freeze_failed", "Bundle could not be frozen."
            ) from None
        self._write_json(
            self._paths.bundles / f"{bundle.bundle_id}.json",
            bundle.model_dump(mode="json"),
        )
        self._write_json(
            operation_path,
            _BundleOperation(
                request_sha256=request_sha256,
                bundle_id=bundle.bundle_id,
                actor_id=actor_id,
            ).model_dump(mode="json"),
        )
        return bundle

    async def _check_curator_selection(
        self,
        result: RequirementRetrievalResult,
        selected_ids: Collection[str],
        evaluated_at: datetime,
    ) -> None:
        active = self._active
        if active is None or active.snapshot.descriptor.snapshot_id != result.snapshot_id:
            raise KnowledgeApiError(
                409, "retrieval_result_changed", "The active trusted snapshot changed."
            )
        selections = tuple(
            _snapshot_selection(active.retriever.record_by_id(item.record_id), item.candidate)
            for item in result.candidates
            if item.record_id in selected_ids
        )
        await self._require_current_selection(selections, rights_horizon=evaluated_at)
        if self._active is not active:
            raise KnowledgeApiError(
                409, "retrieval_result_changed", "The active trusted snapshot changed."
            )

    async def _require_current_selection(
        self,
        selections: Sequence[_SnapshotSelection],
        *,
        rights_horizon: datetime,
    ) -> dict[str, str | None]:
        """Fail closed when selected snapshot evidence is no longer the current store head.

        Shared by the curator freeze and the automatic route: an open DRAFT conflict on
        any touched record is 409 ``open_conflict``; a non-ACTIVE, non-APPROVED, revised
        or missing asset, assertion, rights or transfer-policy head is 409
        ``evidence_not_current``, and so are current rights that expire at or before
        ``rights_horizon`` (R3-A2 T1). Applicability (facet) records are not
        rechecked: a revision there is tolerated by design (CON-01, residual T1-r).
        """

        if not selections:
            return {}
        return await _run_owned_thread(self._check_current_selection, selections, rights_horizon)

    def _check_current_selection(
        self, selections: Sequence[_SnapshotSelection], rights_horizon: datetime
    ) -> dict[str, str | None]:
        touched_ids = {selection.asset.asset_id for selection in selections}
        descriptions: dict[str, str | None] = {}
        for selection in selections:
            touched_ids.update(selection.asset.assertion_ids)
            touched_ids.update(item.concept_id for item in selection.depicted)
            touched_ids.add(selection.authorization.rights_policy_id)
            touched_ids.add(selection.authorization.transfer_policy_id)
        for selection in selections:
            if selection.candidate.source_assertion_id is not None:
                touched_ids.add(selection.candidate.source_assertion_id)
            for gate in selection.candidate.applicability_gates:
                touched_ids.update(gate.evidence_assertion_ids)
        scan_limit = self._runtime.api.record_scan_limit
        if len(touched_ids) > scan_limit:
            raise KnowledgeStoreLimitError("knowledge snapshot exceeds the complete scan bound")
        with self._store.read_snapshot() as snapshot:
            by_id = {
                record_id: snapshot.get_current(record_id) for record_id in sorted(touched_ids)
            }
            with closing(snapshot.iter_current(kind=KnowledgeRecordKind.CONFLICT)) as conflicts:
                if any(
                    isinstance(record.payload, ConflictPayload)
                    and record.lifecycle_state is KnowledgeLifecycleState.DRAFT
                    and touched_ids.intersection(record.payload.member_record_ids)
                    for record in conflicts
                ):
                    raise KnowledgeApiError(
                        409, "open_conflict", "Selected evidence has an open conflict."
                    )
        for selection in selections:
            asset = selection.asset
            authorization = selection.authorization
            asset_head = by_id.get(asset.asset_id)
            if not _asset_head_current(
                asset_head, version_id=asset.version_id, sha256=asset.sha256
            ) or not _authorization_current(
                asset_head,
                by_id.get(authorization.rights_policy_id),
                by_id.get(authorization.transfer_policy_id),
                authorization,
                rights_horizon=rights_horizon,
            ):
                raise KnowledgeApiError(
                    409, "evidence_not_current", "Selected evidence is not current."
                )
            for shown in selection.depicted:
                head = by_id.get(shown.concept_id)
                if (
                    head is None
                    or not isinstance(head.payload, ConceptPayload)
                    or head.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                    or head.review.state is not ReviewState.APPROVED
                    or head.payload.concept.model_copy(update={"description": None}) != shown
                ):
                    raise KnowledgeApiError(
                        409, "evidence_not_current", "Selected depicted concept is not current."
                    )
                descriptions[shown.concept_id] = head.payload.concept.description
            for assertion_id in asset.assertion_ids:
                assertion = by_id.get(assertion_id)
                if (
                    assertion is None
                    or not isinstance(assertion.payload, AssertionPayload)
                    or assertion.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                    or assertion.review.state is not ReviewState.APPROVED
                    # A revised assertion (new nested version or content) no longer matches
                    # the immutable snapshot copy the bundle would be derived from.
                    or loads_bounded(
                        canonical_json_bytes(assertion.payload.assertion.model_dump(mode="python")),
                        max_depth=MAX_STORED_JSON_DEPTH,
                    )
                    != selection.assertions.get(assertion_id)
                ):
                    raise KnowledgeApiError(
                        409, "evidence_not_current", "Selected evidence is not current."
                    )
        return descriptions

    async def freeze_auto_bundle(
        self,
        request: AutoBundleRequest,
        *,
        principal_id: str,
    ) -> AutoReferenceBundle:
        """Resolve every keyword against one pinned snapshot and freeze one READY bundle.

        Idempotent per (principal, job id, ledger sha256, destination), decision D2: the
        identical normalized request returns the stored bundle while it is unexpired,
        410 ``bundle_expired`` after that (never a refreeze under the same key), and any
        other content is 409.
        """

        settings = self._require_auto_bundles_enabled()
        if request.destination == "cloud" and not self._runtime.bundle.cloud_projection_enabled:
            raise KnowledgeApiError(
                422,
                "cloud_projection_disabled",
                "Cloud reference projection is disabled by the service profile.",
            )
        try:
            keywords = normalize_auto_bundle_request(
                request,
                max_keywords=settings.max_keywords,
                max_query_characters=self._runtime.retrieval.max_query_characters,
            )
        except AutoBundleError as error:
            raise _auto_api_error(error) from None
        request_sha256 = auto_bundle_request_sha256(principal_id, request, keywords)
        operation_key = _canonical_sha256(
            {
                "principal_id": principal_id,
                "job_id": request.job_id,
                "ledger_sha256": request.ledger_sha256,
                "destination": request.destination,
            }
        )
        operation_path = self._paths.auto_bundle_operations / f"{operation_key}.json"
        async with (
            self._auto_bundle_key_lock(operation_key),
            self._admitted_request() as active,
        ):
            existing = self._read_owned_model(
                operation_path,
                _AutoBundleOperation,
                max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
            )
            if existing is not None:
                if (
                    existing.request_sha256 != request_sha256
                    or existing.principal_id != principal_id
                    or existing.destination != request.destination
                ):
                    raise KnowledgeApiError(
                        409,
                        "idempotency_conflict",
                        "This job, ledger and destination already have another automatic bundle.",
                    )
                stored = self._load_auto_bundle(existing.bundle_id)
                if (
                    stored is None
                    or stored.owner_principal != principal_id
                    or stored.request_sha256 != request_sha256
                ):
                    raise KnowledgeApiError(
                        500,
                        "auto_bundle_ledger_inconsistent",
                        "Automatic bundle operation is incomplete.",
                    )
                self._require_unexpired(stored)
                return stored
            # ATK-CON-01: one snapshot is captured at admission and every keyword uses it.
            bundle = await self._freeze_auto_bundle_active(
                request,
                keywords,
                active,
                principal_id=principal_id,
                request_sha256=request_sha256,
            )
            if self._active is not active and any(keyword.concept_id for keyword in keywords):
                raise KnowledgeApiError(
                    409, "concept_binding_stale", "The active index changed during bundle freeze."
                )
            byte_size, sha256 = self._write_json(
                self._auto_bundle_path(bundle.bundle_id), bundle.model_dump(mode="json")
            )
            self._write_json(
                self._auto_bundle_file_path(bundle.bundle_id),
                _AutoBundleFile(
                    bundle_id=bundle.bundle_id, byte_size=byte_size, sha256=sha256
                ).model_dump(mode="json"),
            )
            self._write_json(
                operation_path,
                _AutoBundleOperation(
                    request_sha256=request_sha256,
                    bundle_id=bundle.bundle_id,
                    principal_id=principal_id,
                    destination=request.destination,
                ).model_dump(mode="json"),
            )
            return bundle

    async def get_auto_bundle(
        self, bundle_id: str, *, principal_id: str
    ) -> AutoReferenceBundle | None:
        """Return an unexpired bundle only to the principal that owns it.

        Another principal's, a malformed or a missing bundle is None (404); an expired
        owned bundle is 410 ``bundle_expired``; a closed service is 503.
        """

        self._require_serving_policy()
        self._require_auto_bundles_enabled()
        self._require_open()
        return self._owned_auto_bundle(bundle_id, principal_id)

    async def read_auto_bundle_blob(
        self,
        bundle_id: str,
        blob_id: str,
        *,
        principal_id: str,
    ) -> tuple[bytes, AutoBundleBlob]:
        """Serve one member blob of an owned, unexpired bundle after full re-validation.

        Before any byte is served, the current serving bounds of the profile, the current
        asset head and the current rights and transfer-policy heads are rechecked (the
        latter must still equal the payloads frozen into the entry, and a cloud bundle
        needs current cloud rights); the blob is then read, hash-checked and decoded
        within the public request deadline.
        """

        settings = self._require_auto_bundles_enabled()
        if _BLOB_ID.fullmatch(blob_id) is None:
            raise KnowledgeApiError(404, "blob_not_found", "Reference blob was not found.")
        async with self._admitted_request():
            deadline = time.monotonic() + milliseconds_to_seconds(
                self._runtime.api.public_request_timeout_ms
            )
            bundle = self._owned_auto_bundle(bundle_id, principal_id)
            if bundle is None:
                raise KnowledgeApiError(404, "bundle_not_found", "Reference bundle was not found.")
            entry = next(
                (
                    item
                    for keyword in bundle.keywords
                    for item in keyword.entries
                    if item.blob.blob_id == blob_id
                ),
                None,
            )
            if entry is None:
                raise KnowledgeApiError(404, "blob_not_found", "Reference blob was not found.")
            blob = entry.blob
            max_image_pixels = self._runtime.import_limits.max_image_pixels
            # Serving bounds are the current profile (decision D7: the byte and the
            # pixel bound apply alike), and so is the cloud projection switch.
            if (
                blob.media_type not in settings.blobs.allowed_media_types
                or blob.byte_size > settings.blobs.max_blob_bytes
                or blob.width * blob.height > max_image_pixels
                or (
                    bundle.destination == "cloud"
                    and not self._runtime.bundle.cloud_projection_enabled
                )
            ):
                raise KnowledgeApiError(
                    409,
                    "blob_unavailable",
                    "Reference blob is outside the current serving bounds.",
                )
            asset_id = entry.binding.reference_asset_id

            def read_heads() -> tuple[
                KnowledgeRecord | None, KnowledgeRecord | None, KnowledgeRecord | None
            ]:
                # One WAL read snapshot, so the three heads are mutually consistent.
                with self._store.read_snapshot() as snapshot:
                    return (
                        snapshot.get_current(asset_id),
                        snapshot.get_current(entry.rights.policy_id),
                        snapshot.get_current(entry.transfer.policy_id),
                    )

            def check_picture_bindings() -> None:
                with self._store.read_snapshot() as snapshot:
                    for keyword in bundle.keywords:
                        for bound in keyword.entries:
                            if bound.blob.blob_id != blob_id:
                                continue
                            head = snapshot.get_current(bound.binding.reference_asset_id)
                            self._require_entry_authorization_current(
                                bundle,
                                bound,
                                head,
                                snapshot.get_current(bound.rights.policy_id),
                                snapshot.get_current(bound.transfer.policy_id),
                            )
                            match = bound.concept_match
                            assert match is not None
                            assertion = snapshot.get_current(match.assertion_id)
                            concept = snapshot.get_current(match.matched.concept_id)
                            if (
                                head is None
                                or not isinstance(head.payload, AssetPayload)
                                or match.assertion_id not in head.payload.asset.assertion_ids
                                or (
                                    match.item_alone
                                    and head.payload.asset.item_alone_concept_id
                                    != match.matched.concept_id
                                )
                                or assertion is None
                                or not isinstance(assertion.payload, AssertionPayload)
                                or assertion.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                                or assertion.review.state is not ReviewState.APPROVED
                                or assertion.payload.assertion.withdrawn
                                or assertion.payload.assertion.subject_id
                                != match.matched.concept_id
                                or picture_assertion_sha256(assertion.payload.assertion)
                                != match.assertion_sha256
                                or concept is None
                                or not isinstance(concept.payload, ConceptPayload)
                                or concept.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                                or concept.review.state is not ReviewState.APPROVED
                                or concept.payload.concept.description != match.description
                                or concept.payload.concept.preferred_label != match.matched.name
                            ):
                                raise KnowledgeApiError(
                                    409, "evidence_not_current", "Picture evidence is not current."
                                )

            def read_and_decode() -> tuple[bytes, int, int, str]:
                data = self._store.read_blob(blob_id, max_bytes=settings.blobs.max_blob_bytes)
                if time.monotonic() >= deadline:
                    raise TimeoutError
                raster = validate_raster_image(data, max_image_pixels=max_image_pixels)
                return data, raster.width, raster.height, raster.media_type

            try:
                async with _timeout_at_monotonic(deadline):
                    if bundle.picture_selection is not None:
                        await _run_owned_thread(check_picture_bindings)
                    else:
                        asset_head, rights_head, transfer_head = await _run_owned_thread(read_heads)
                        self._require_entry_authorization_current(
                            bundle, entry, asset_head, rights_head, transfer_head
                        )
                    data, width, height, media_type = await _run_owned_thread(read_and_decode)
            except TimeoutError:
                raise KnowledgeApiError(
                    504, "blob_read_timeout", "Reference blob reading reached its deadline."
                ) from None
            except KnowledgeBlobUnavailableError:
                raise KnowledgeApiError(
                    409, "blob_unavailable", "Reference blob is unavailable."
                ) from None
            except KnowledgeImagePixelBoundError:
                raise KnowledgeApiError(
                    409,
                    "blob_unavailable",
                    "Reference blob is outside the current serving bounds.",
                ) from None
            except KnowledgeImportError:
                raise KnowledgeApiError(
                    409, "blob_integrity_failed", "Reference blob failed validation."
                ) from None
            if (media_type, width, height, len(data)) != (
                blob.media_type,
                blob.width,
                blob.height,
                blob.byte_size,
            ):
                raise KnowledgeApiError(
                    409, "blob_integrity_failed", "Reference blob does not match its bundle."
                )
            return data, blob

    def _require_entry_authorization_current(
        self,
        bundle: AutoReferenceBundle,
        entry: AutoBundleEntry,
        asset_head: KnowledgeRecord | None,
        rights_head: KnowledgeRecord | None,
        transfer_head: KnowledgeRecord | None,
    ) -> None:
        """A withdrawn, revoked, revised or expired asset, rights or transfer record, or a
        cloud bundle whose current rights no longer grant cloud transfer, stops serving
        before bundle expiry (R3-A2 T1)."""

        authorization = SnapshotAuthorization(
            rights_policy_id=entry.rights.policy_id,
            rights_payload_sha256=entry.rights.payload_sha256,
            transfer_policy_id=entry.transfer.policy_id,
            transfer_payload_sha256=entry.transfer.payload_sha256,
        )
        current = _asset_head_current(
            asset_head,
            version_id=entry.binding.reference_version_id,
            sha256=entry.blob.blob_id,
        ) and _authorization_current(
            asset_head,
            rights_head,
            transfer_head,
            authorization,
            rights_horizon=self._now(),
        )
        if current and bundle.destination == "cloud":
            current = (
                rights_head is not None
                and isinstance(rights_head.payload, RightsPolicyPayload)
                and may_send_to_cloud(
                    rights_head.payload.rights_policy,
                    require_retention=(
                        bundle.threshold_set.cloud_retention_required
                        or self._runtime.bundle.require_cloud_retention_permission
                    ),
                )
            )
        if not current:
            raise KnowledgeApiError(
                409, "evidence_not_current", "Reference evidence is not current."
            )
        # Narrowing the class map revokes at once (decision 498): the frozen bundle was built
        # under an older map, so the live map is checked again against the live licence id.
        if not (
            rights_head is not None
            and isinstance(rights_head.payload, RightsPolicyPayload)
            and self._class_still_permits(
                bundle, entry, rights_head.payload.rights_policy.license_id
            )
        ):
            raise KnowledgeApiError(
                409,
                "evidence_not_current",
                "Reference rights class no longer permits this use.",
            )

    def _class_still_permits(
        self, bundle: AutoReferenceBundle, entry: AutoBundleEntry, license_id: str | None
    ) -> bool:
        """The build-time class checks (verifier, then editor when required) on the live map."""

        uses = self._runtime.retrieval.rights_class_uses
        if not license_class_permits(license_id, destination_vlm_use(bundle.destination), uses):
            return False
        if RightsAction.USE_AS_EDITOR_INPUT in entry.candidate.required_rights_actions:
            return editor_class_permits(license_id, bundle.destination, uses)
        return True

    async def _freeze_auto_bundle_active(
        self,
        request: AutoBundleRequest,
        keywords: Sequence[NormalizedKeyword],
        active: ActivatedKnowledgeIndex | None,
        *,
        principal_id: str,
        request_sha256: str,
    ) -> AutoReferenceBundle:
        settings = self._runtime.auto_bundle
        retrieval = self._runtime.retrieval
        deadline = time.monotonic() + milliseconds_to_seconds(
            self._runtime.api.public_request_timeout_ms
        )
        if active is None:
            raise KnowledgeApiError(409, "index_not_active", "No knowledge index is active.")
        # A fresh freeze only (a stored bundle replays unchanged): a request k above the
        # profile's k is refused before any embedding work, never clamped (decision 315); a
        # smaller k governs the selection and the threshold set (decision 740).
        if request.per_keyword_max_references > settings.per_keyword_max_references:
            raise KnowledgeApiError(
                422,
                PER_KEYWORD_LIMIT_EXCEEDED,
                "The request asks for more references per keyword than the service allows.",
                details={
                    "requested": request.per_keyword_max_references,
                    "limit": settings.per_keyword_max_references,
                },
            )
        # Zero-cost checks first: a concept keyword is refused before any embedding work unless
        # the service itself recorded the pool result that offered it.
        bound_assets = self._bound_concept_assets(
            request,
            keywords,
            principal_id=principal_id,
            snapshot_id=active.snapshot.descriptor.snapshot_id,
        )
        reference_selection = self._runtime.reference_selection
        if reference_selection is None and request.total_reference_limit is not None:
            raise KnowledgeApiError(
                422,
                "representative_selection_disabled",
                "The request's total picture limit requires representative selection.",
            )
        if reference_selection is not None and (
            active.image_projection is None
            or active.image_projection.selection_sha256 != reference_selection.sha256()
        ):
            raise KnowledgeApiError(
                409, "concept_binding_stale", "The active index has no matching representatives."
            )
        evaluated_at = self._now()
        texts = tuple(keyword.query_text for keyword in keywords)
        try:
            async with _timeout_at_monotonic(deadline):
                identity = await self._require_embedding_identity()
                if active.embedding_identity != identity:
                    raise KnowledgeApiError(
                        409,
                        "embedding_identity_mismatch",
                        "The active index has no matching embedding run identity.",
                    )
                # One embedding call for every keyword of the request.
                embedding = await self._embed_identity_bound(texts, identity, input_kind="query")
                if await self._require_embedding_identity() != identity:
                    raise KnowledgeApiError(
                        409,
                        "embedding_identity_mismatch",
                        "Embedding identity changed during scoring.",
                    )
        except TimeoutError:
            raise KnowledgeApiError(
                504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
            ) from None
        _validate_embedding_result(
            embedding,
            model=retrieval.embedding_model,
            dimensions=retrieval.dimensions,
            expected_count=len(texts),
        )
        descriptor = active.snapshot.descriptor
        if (descriptor.embedding_model, descriptor.embedding_revision, descriptor.dimensions) != (
            retrieval.embedding_model,
            retrieval.embedding_revision,
            retrieval.dimensions,
        ):
            # ATK-ID-02: query vectors are comparable only with the indexed identity.
            raise KnowledgeApiError(
                409,
                "embedding_identity_mismatch",
                "The active index was built with another embedding identity.",
            )
        image_thresholds = self._image_channel_thresholds(descriptor)
        snapshot_id = active.snapshot.descriptor.snapshot_id
        policy = AutoSelectionPolicy(
            min_dense_cosine=settings.min_dense_cosine,
            per_keyword_max_references=request.per_keyword_max_references,
            reserve_per_keyword=request.reserve_per_keyword,
            candidate_window=(
                retrieval.candidate_limit
                if reference_selection is None
                else reference_selection.representatives_per_concept
            ),
            min_rights_validity_seconds=settings.min_rights_validity_seconds,
            destination=request.destination,
            require_cloud_retention=self._runtime.bundle.require_cloud_retention_permission,
            allowed_media_types=frozenset(settings.blobs.allowed_media_types),
            rights_class_uses=retrieval.rights_class_uses,
        )
        verifier = self._auto_blob_verifier(deadline)
        reserve_verifier = self._auto_reserve_verifier(verifier)
        picture_selection: FrozenPictureSelection | None = None
        try:
            # The request deadline covers scoring, gating, blob reading and decoding and
            # the store currentness recheck, not only the embedding call (R3-A2 T7).
            async with _timeout_at_monotonic(deadline):
                if reference_selection is None:
                    resolutions = await self._resolve_auto_keywords(
                        keywords,
                        embedding.vectors,
                        active,
                        policy=policy,
                        evaluated_at=evaluated_at,
                        verifier=verifier,
                        reserve_verifier=reserve_verifier,
                        deadline=deadline,
                        bound_assets=bound_assets,
                        image_thresholds=image_thresholds,
                    )
                else:
                    scored, names = await _run_owned_thread(
                        self._score_representatives,
                        keywords,
                        embedding.vectors,
                        active,
                        bound_assets,
                        image_thresholds=image_thresholds,
                        deadline=deadline,
                    )
                    resolutions, picture_selection = await _run_owned_thread(
                        resolve_representative_keywords,
                        keywords,
                        scored,
                        concept_names=names,
                        evidence=active.evidence,
                        policy=policy,
                        settings=reference_selection,
                        total_limit=request.total_reference_limit
                        or len(keywords) * policy.per_keyword_max_references,
                        prefer_item_alone=request.prefer_item_alone,
                        evaluated_at=evaluated_at,
                        verifier=verifier,
                        reserve_verifier=reserve_verifier,
                    )
                selections: list[_SnapshotSelection] = []
                for resolution in resolutions:
                    for entry in resolution.entries:
                        document = active.retriever.record_by_id(entry.record_id)
                        candidate = entry.candidate
                        if document is not None:
                            candidate = candidate.model_copy(
                                update={
                                    "applicability_gates": document.candidate.applicability_gates
                                }
                            )
                        selections.append(
                            _snapshot_selection(
                                document,
                                candidate,
                                check_depicted=entry.concept_match is not None,
                            )
                        )
                if selections:
                    # Current rights must outlive the same horizon the selection used.
                    descriptions = await self._require_current_selection(
                        selections,
                        rights_horizon=evaluated_at
                        + timedelta(seconds=bounded_offset(settings.min_rights_validity_seconds)),
                    )
                    if picture_selection is not None:
                        resolutions = [
                            word.model_copy(
                                update={
                                    "entries": tuple(
                                        entry.model_copy(
                                            update={
                                                "concept_match": entry.concept_match.model_copy(
                                                    update={
                                                        "description": descriptions[
                                                            entry.concept_match.matched.concept_id
                                                        ]
                                                    },
                                                )
                                            }
                                        )
                                        if entry.concept_match is not None
                                        else entry
                                        for entry in word.entries
                                    )
                                }
                            )
                            for word in resolutions
                        ]
        except TimeoutError:
            raise KnowledgeApiError(
                504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
            ) from None
        except AutoBundleError as error:
            raise _auto_api_error(error) from None
        except (HybridRetrievalError, ValueError):
            raise KnowledgeApiError(
                500, "retrieval_failed", "Knowledge retrieval failed."
            ) from None
        threshold_set = AutoThresholdSet(
            version=AUTO_THRESHOLD_SET_VERSION,
            min_dense_cosine=settings.min_dense_cosine,
            per_keyword_max_references=request.per_keyword_max_references,
            reserve_per_keyword=request.reserve_per_keyword,
            candidate_window=policy.candidate_window,
            min_rights_validity_seconds=settings.min_rights_validity_seconds,
            max_blob_bytes=settings.blobs.max_blob_bytes,
            allowed_media_types=tuple(sorted(set(settings.blobs.allowed_media_types))),
            cloud_retention_required=self._runtime.bundle.require_cloud_retention_permission,
            fusion_algorithm=retrieval.fusion_algorithm,
            lexical_weight=retrieval.lexical_weight,
            dense_weight=retrieval.dense_weight,
            embedding_model=retrieval.embedding_model,
            embedding_revision=identity.revision,
            dimensions=retrieval.dimensions,
            embedding_identity=identity,
            record_text_form=retrieval.text_projection,
            lexical_form=retrieval.lexical_form,
            lexical_column_weights=dict(retrieval.lexical_column_weights),
            rights_class_uses={
                name: tuple(uses)
                for name, uses in canonical_rights_class_uses(retrieval.rights_class_uses).items()
            },
            query_normalization=QUERY_NORMALIZATION,
            unicode_version=QUERY_UNICODE_VERSION,
            facet_policy=FACET_POLICY,
            multiplicity_policy=MULTIPLICITY_POLICY,
            image_channel=image_thresholds,
        )
        try:
            bundle = build_auto_reference_bundle(
                owner_principal=principal_id,
                job_id=request.job_id,
                ledger_sha256=request.ledger_sha256,
                request_sha256=request_sha256,
                destination=request.destination,
                snapshot_id=snapshot_id,
                threshold_set=threshold_set,
                frozen_at=evaluated_at,
                max_age_seconds=settings.max_age_seconds,
                keywords=resolutions,
                transfer_reader_policy=active.transfer_reader_policy,
                picture_selection=picture_selection,
            )
        except (ValueError, ValidationError):
            raise KnowledgeApiError(
                500, "auto_bundle_freeze_failed", "Automatic bundle could not be frozen."
            ) from None
        # The client states the byte budget it enforces; the response is measured as the exact
        # canonical bytes the route serves (headers excluded). A bigger bundle is refused with
        # both integers, never trimmed, before anything is stored, so a refusal publishes no
        # operation and a retry with a larger budget is a new request.
        measured = len(canonical_bundle_response_bytes(bundle))
        if measured > request.max_bundle_bytes:
            raise KnowledgeApiError(
                422,
                BUNDLE_EXCEEDS_CLIENT_BOUND,
                "The automatic bundle exceeds the byte budget stated in the request.",
                details={"measured_bytes": measured, "bound_bytes": request.max_bundle_bytes},
            )
        # A bundle the API could never return is refused at freeze time instead of replaying
        # as an error forever. Each bound is compared with the bytes it limits: the route
        # serves the canonical bytes (the server response cap), the store writes the JSON-mode
        # form (the storage bound, and the stored-bytes check of the loader).
        if measured > self._runtime.api.max_response_bytes:
            raise KnowledgeApiError(
                500,
                "auto_bundle_too_large",
                "Automatic bundle exceeds the configured response bound.",
            )
        encoded_size = len(_encode_json(bundle.model_dump(mode="json")))
        if encoded_size > min(
            self._auto_bundle_file_max_bytes(), self._runtime.api.max_response_bytes
        ):
            raise KnowledgeApiError(
                500,
                "auto_bundle_too_large",
                "Automatic bundle exceeds its configured storage or response bound.",
            )
        return bundle

    def _score_representatives(
        self,
        keywords: Sequence[NormalizedKeyword],
        vectors: Sequence[tuple[float, ...]],
        active: ActivatedKnowledgeIndex,
        bound_assets: Mapping[str, frozenset[str]],
        *,
        image_thresholds: ImageChannelThresholds | None,
        deadline: float,
    ) -> tuple[dict[str, list[ScoredRepresentative]], dict[str, str]]:
        projection = active.image_projection
        assert projection is not None
        records: dict[str, RetrievalRecord | None] = {}
        matches: dict[str, dict[str, PictureConceptMatch]] = {}
        names: dict[str, str] = {}
        scored: dict[str, list[ScoredRepresentative]] = {}
        for keyword, vector in zip(keywords, vectors, strict=True):
            concept = keyword.concept_id
            if concept is None:
                continue
            options: list[ScoredRepresentative] = []
            allowed = bound_assets[keyword.requirement_id]
            for rank, asset_id in enumerate(projection.representatives.get(concept, ()), start=1):
                if time.monotonic() >= deadline:
                    raise TimeoutError
                if asset_id not in allowed:
                    continue
                if asset_id not in records:
                    records[asset_id] = next(
                        (
                            record
                            for role in sorted(ReferenceRole)
                            if (record := active.retriever.record_by_id(f"{asset_id}:{role.value}"))
                            is not None
                        ),
                        None,
                    )
                record = records[asset_id]
                if record is None:
                    # Image indexing and text indexing have independent rights.
                    continue
                if asset_id not in matches:
                    matches[asset_id] = picture_concept_matches(record)
                match = matches[asset_id].get(concept)
                if match is None:
                    raise AutoBundleError(
                        409,
                        "concept_binding_stale",
                        "A representative does not depict its concept.",
                    )
                names[concept] = match.matched.name
                cosine = _raw_cosine(vector, record.vector)
                dense = (cosine + 1.0) / 2.0
                # Representative scoring uses bounded query-to-text cosine with no lexical pass.
                options.append(
                    ScoredRepresentative(
                        ScoredRetrievalRecord(record, 0.0, cosine, dense, dense), match, rank
                    )
                )
            if image_thresholds is not None:
                image_scored = apply_image_channel(
                    tuple(option.scored for option in options), vector, image_thresholds
                )
                options = [
                    replace(option, scored=item)
                    for option, item in zip(options, image_scored, strict=True)
                ]
            scored[keyword.requirement_id] = options
        missing_names = {
            keyword.concept_id
            for keyword in keywords
            if keyword.concept_id is not None and keyword.concept_id not in names
        }
        if missing_names:
            with self._store.read_snapshot() as snapshot:
                for concept in sorted(missing_names):
                    head = snapshot.get_current(concept)
                    if (
                        head is None
                        or not isinstance(head.payload, ConceptPayload)
                        or head.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                        or head.review.state is not ReviewState.APPROVED
                    ):
                        raise AutoBundleError(
                            409,
                            "concept_binding_stale",
                            "A selected concept is no longer approved.",
                        )
                    names[concept] = head.payload.concept.preferred_label
        return scored, names

    async def _resolve_auto_keywords(
        self,
        keywords: Sequence[NormalizedKeyword],
        vectors: Sequence[tuple[float, ...]],
        active: ActivatedKnowledgeIndex,
        *,
        policy: AutoSelectionPolicy,
        evaluated_at: datetime,
        verifier: BlobVerifier,
        reserve_verifier: BlobVerifier,
        deadline: float,
        bound_assets: Mapping[str, frozenset[str]],
        image_thresholds: ImageChannelThresholds | None = None,
    ) -> list[AutoKeywordResolution]:
        snapshot_id = active.snapshot.descriptor.snapshot_id
        resolutions: list[AutoKeywordResolution] = []
        for keyword, vector in zip(keywords, vectors, strict=True):
            try:
                scored = await active.retriever.score_records_async(
                    keyword.query_text,
                    vector,
                    deadline_monotonic=deadline,
                )
            except HybridRetrievalTimeoutError:
                raise KnowledgeApiError(
                    504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
                ) from None
            except HybridRetrievalError:
                raise KnowledgeApiError(
                    500, "retrieval_failed", "Knowledge retrieval failed."
                ) from None
            if scored.snapshot_id != snapshot_id:
                raise KnowledgeApiError(
                    500, "retrieval_failed", "Knowledge retrieval left its pinned snapshot."
                )
            candidates = scored.records
            if image_thresholds is not None:
                try:
                    # The text query vector is also the image query: one space, two orders.
                    candidates = await _run_owned_thread(
                        apply_image_channel, candidates, vector, image_thresholds
                    )
                except ValueError:
                    raise KnowledgeApiError(
                        500, "retrieval_failed", "Knowledge retrieval failed."
                    ) from None
            try:
                resolution = await _run_owned_thread(
                    resolve_keyword,
                    keyword,
                    candidates,
                    evidence=active.evidence,
                    policy=policy,
                    evaluated_at=evaluated_at,
                    blob_verdict=verifier,
                    allowed_assets=bound_assets.get(keyword.requirement_id),
                    reserve_verdict=reserve_verifier,
                )
            except AutoBundleError as error:
                raise _auto_api_error(error) from None
            resolutions.append(resolution)
            if time.monotonic() >= deadline:
                raise KnowledgeApiError(
                    504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
                )
        return resolutions

    def _bound_concept_assets(
        self,
        request: AutoBundleRequest,
        keywords: Sequence[NormalizedKeyword],
        *,
        principal_id: str,
        snapshot_id: str,
    ) -> dict[str, frozenset[str]]:
        """The asset ids each concept keyword may emit, from the pool results this service
        recorded for ``principal_id`` (never from the client).

        A concept keyword is refused unless the record holds that pool digest for this principal,
        job and keyword text, scored on the active snapshot, with the concept in its pool. The
        refusal is the whole request: no keyword falls back to the cosine route.
        """

        bound: dict[str, frozenset[str]] = {}
        for keyword in keywords:
            if keyword.concept_id is None or keyword.pool_sha256 is None:
                continue
            registry = self._pool_bindings
            if registry is None:
                raise KnowledgeApiError(
                    503, "concept_pool_disabled", "The concept pool is disabled by the profile."
                )
            binding = registry.lookup(principal_id, keyword.pool_sha256)
            if binding is None:
                raise KnowledgeApiError(
                    409,
                    "concept_binding_unknown",
                    f"Keyword {keyword.requirement_id} names a concept pool result that "
                    "this service did not record for the caller or has forgotten.",
                )
            if (
                binding.job_id != request.job_id
                or binding.query_sha256
                != hashlib.sha256(keyword.query_text.encode("utf-8")).hexdigest()
            ):
                raise KnowledgeApiError(
                    409,
                    "concept_binding_mismatch",
                    f"Keyword {keyword.requirement_id} names a concept pool result of "
                    "another job or another text.",
                )
            if binding.snapshot_id != snapshot_id:
                raise KnowledgeApiError(
                    409,
                    "concept_binding_stale",
                    f"Keyword {keyword.requirement_id} names a concept pool result of "
                    "another index revision.",
                )
            assets = binding.concepts.get(keyword.concept_id)
            if assets is None:
                raise KnowledgeApiError(
                    409,
                    "concept_not_in_pool",
                    f"Keyword {keyword.requirement_id} names a concept its pool result "
                    "does not hold.",
                )
            bound[keyword.requirement_id] = frozenset(assets)
        return bound

    def _auto_reserve_metadata(self, record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        sha256 = record.candidate.reference_sha256
        metadata = self._store.blob_raster_metadata(sha256)
        if metadata is None:
            return "blob_metadata_unavailable"
        media_type, width, height, byte_size = metadata
        if media_type != asset.content_type:
            return "blob_metadata_unavailable"
        if byte_size > self._runtime.auto_bundle.blobs.max_blob_bytes:
            return "blob_exceeds_byte_bound"
        if width * height > self._runtime.import_limits.max_image_pixels:
            return "blob_exceeds_pixel_bound"
        return AutoBundleBlob(
            blob_id=sha256,
            media_type=cast(RasterMediaType, media_type),
            width=width,
            height=height,
            byte_size=byte_size,
        )

    def _auto_reserve_verifier(self, verifier: BlobVerifier) -> BlobVerifier:
        """The reserve view of a candidate (decision 477, refon).

        A blob with an import-time raster row is judged from that row alone and never opened
        (``_auto_reserve_metadata``). A legacy blob imported before the row existed has none, and
        dropping it would leave the reserve empty for every concept of such a corpus (the lr779
        vn-01 refill found ``refill_none_available`` for this reason). Its bytes are then verified
        once with the request's own primary verifier (read, hash and raster check; the verdict is
        cached per digest). A blob that is missing, corrupt or of another media type is dropped as
        ``blob_metadata_unavailable`` (fail closed, never a request failure), and the request
        deadline error still propagates.
        """

        def reserve(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
            if self._store.blob_raster_metadata(record.candidate.reference_sha256) is not None:
                return self._auto_reserve_metadata(record, asset)
            try:
                return verifier(record, asset)
            except AutoBundleError as error:
                if error.code != "blob_integrity_failed":
                    raise
                return "blob_metadata_unavailable"

        return reserve

    def _auto_blob_verifier(self, deadline: float) -> BlobVerifier:
        """Read, hash-check and decode-check each fetched blob once per request.

        A blob over the byte or the pixel bound is a size verdict that drops only its
        candidate; a missing, corrupt or mislabelled blob fails the request with 409
        (decision D7). The worker thread stops at the request deadline.
        """

        blobs = self._runtime.auto_bundle.blobs
        max_image_pixels = self._runtime.import_limits.max_image_pixels
        verdicts: dict[str, BlobVerdict] = {}

        def require_time() -> None:
            if time.monotonic() >= deadline:
                raise AutoBundleError(
                    504, "retrieval_timeout", "Knowledge retrieval reached its deadline."
                )

        def verify(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
            sha256 = record.candidate.reference_sha256
            cached = verdicts.get(sha256)
            if cached is not None:
                return cached
            require_time()
            verdict: BlobVerdict
            try:
                data = self._store.read_blob(sha256, max_bytes=blobs.max_blob_bytes)
            except KnowledgeBlobTooLargeError:
                verdict = "blob_exceeds_byte_bound"
            except KnowledgeBlobUnavailableError:
                raise AutoBundleError(
                    409, "blob_integrity_failed", "A selected reference blob is unavailable."
                ) from None
            else:
                require_time()
                try:
                    raster = validate_raster_image(data, max_image_pixels=max_image_pixels)
                except KnowledgeImagePixelBoundError:
                    raster = None
                except KnowledgeImportError:
                    raise AutoBundleError(
                        409, "blob_integrity_failed", "A selected reference blob is not a raster."
                    ) from None
                if raster is None:
                    verdict = "blob_exceeds_pixel_bound"
                elif raster.media_type != asset.content_type:
                    raise AutoBundleError(
                        409,
                        "blob_integrity_failed",
                        "A selected reference blob does not match its declared media type.",
                    )
                else:
                    verdict = AutoBundleBlob(
                        blob_id=sha256,
                        media_type=raster.media_type,
                        width=raster.width,
                        height=raster.height,
                        byte_size=len(data),
                    )
            verdicts[sha256] = verdict
            return verdict

        return verify

    def _require_auto_bundles_enabled(self) -> KnowledgeAutoBundleSettings:
        settings = self._runtime.auto_bundle
        if not settings.enabled:
            raise KnowledgeApiError(
                503, "auto_bundles_disabled", "Automatic reference bundles are disabled."
            )
        return settings

    def _require_open(self) -> None:
        if self._closed:
            raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")

    def _require_serving_policy(self) -> None:
        if self.index_maintenance():
            raise KnowledgeApiError(
                503, "index_maintenance", "Knowledge index maintenance is active."
            )

    @asynccontextmanager
    async def _admitted_request(self) -> AsyncIterator[ActivatedKnowledgeIndex | None]:
        """Admit one auto-bundle request: refuse a closed service, capture the active
        snapshot, and register the task so ``close`` cancels and drains it."""

        current = asyncio.current_task()
        async with self._lock:
            self._require_open()
            self._require_serving_policy()
            active = self._active
            if current is not None:
                self._retrieval_tasks.add(current)
        try:
            yield active
        finally:
            if current is not None:
                self._retrieval_tasks.discard(current)

    def _require_unexpired(self, bundle: AutoReferenceBundle) -> None:
        if self._now() >= bundle.expires_at:
            raise KnowledgeApiError(410, "bundle_expired", "Reference bundle has expired.")

    def _owned_auto_bundle(self, bundle_id: str, principal_id: str) -> AutoReferenceBundle | None:
        if _AUTO_BUNDLE_ID.fullmatch(bundle_id) is None:
            return None
        bundle = self._load_auto_bundle(bundle_id)
        if bundle is None or bundle.owner_principal != principal_id:
            return None
        self._require_unexpired(bundle)
        return bundle

    def _auto_bundle_path(self, bundle_id: str) -> Path:
        return self._paths.auto_bundles / f"{bundle_id}.json"

    def _auto_bundle_file_path(self, bundle_id: str) -> Path:
        return self._paths.auto_bundles / f"{bundle_id}.file.json"

    def _load_auto_bundle(self, bundle_id: str) -> AutoReferenceBundle | None:
        """Read a stored bundle with the exact size and digest recorded at freeze time.

        A missing record is None. A record above the current API response bound could
        never be served, so it is refused like a damaged one. A record frozen under another
        contract version answers ``bundle_contract_version_unsupported`` (409) and is not parsed.
        """

        bundle: AutoReferenceBundle | None = None
        version: str | None = None
        try:
            stored = self._read_owned_model(
                self._auto_bundle_file_path(bundle_id),
                _AutoBundleFile,
                max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
            )
            if stored is None:
                return None
            if (
                stored.bundle_id != bundle_id
                or stored.byte_size > self._runtime.api.max_response_bytes
            ):
                raise ValueError("stored automatic bundle record does not match")
            try:
                encoded = self._read_owned_bytes(
                    self._auto_bundle_path(bundle_id),
                    max_bytes=stored.byte_size,
                    expected_bytes=stored.byte_size,
                    expected_sha256=stored.sha256,
                )
            except FileNotFoundError:
                return None
            version = _stored_contract_version(encoded)
            if version is None or version == AUTO_BUNDLE_CONTRACT_VERSION:
                bundle = validate_json_bounded(
                    AutoReferenceBundle, encoded, max_depth=MAX_STORED_JSON_DEPTH
                )
            elif version == AUTO_BUNDLE_REPRESENTATIVE_VERSION:
                bundle = validate_json_bounded(
                    AutoReferenceBundleV5, encoded, max_depth=MAX_STORED_JSON_DEPTH
                )
        except (OSError, ValueError, KnowledgeStoredJsonError, JsonDepthError, JsonEncodingError):
            # ValueError covers ValidationError, a size or digest mismatch and a changed
            # directory identity; none of them may serve the stored bytes.
            raise KnowledgeApiError(
                500, "auto_bundle_invalid", "Stored automatic bundle failed validation."
            ) from None
        if version is not None and version not in {
            AUTO_BUNDLE_CONTRACT_VERSION,
            AUTO_BUNDLE_REPRESENTATIVE_VERSION,
        }:
            # An operation frozen under another contract is never parsed, served or re-frozen
            # under the same key; the files stay as evidence (decision 740).
            raise KnowledgeApiError(
                409,
                "bundle_contract_version_unsupported",
                "The stored automatic bundle was frozen under another contract version.",
            )
        if bundle is not None and bundle.bundle_id != bundle_id:
            raise KnowledgeApiError(
                500, "auto_bundle_invalid", "Stored automatic bundle failed validation."
            )
        return bundle

    @asynccontextmanager
    async def _auto_bundle_key_lock(self, key: str) -> AsyncIterator[None]:
        lock = self._auto_bundle_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._auto_bundle_locks[key] = lock
        self._auto_bundle_lock_users[key] = self._auto_bundle_lock_users.get(key, 0) + 1
        try:
            async with lock:
                yield
        finally:
            remaining = self._auto_bundle_lock_users[key] - 1
            if remaining:
                self._auto_bundle_lock_users[key] = remaining
            else:
                del self._auto_bundle_lock_users[key]
                del self._auto_bundle_locks[key]

    async def _embed_identity_bound(
        self,
        texts: Sequence[str],
        identity: EmbeddingRunIdentity,
        *,
        input_kind: Literal["query", "document"],
    ) -> EmbeddingBatchResult:
        operation = getattr(self._embeddings, "embed_bound", None)
        if not callable(operation):
            raise KnowledgeApiError(
                502,
                "embedding_identity_unavailable",
                "Per-batch embedding identity is unavailable.",
            )
        result = await operation(texts, input_kind=input_kind)
        if (
            not isinstance(result, EmbeddingBatchResult)
            or result.identity_sha256 != identity.sha256()
        ):
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding batch identity failed validation."
            )
        return result

    async def _require_embedding_identity(self) -> EmbeddingRunIdentity:
        """No inference from model names, profile defaults or historical evidence."""

        try:
            operation = getattr(self._embeddings, "service_info", None)
            if not callable(operation):
                raise ValueError("embedding service-info is unavailable")
            observed = await operation()
            if not isinstance(observed, EmbeddingRunIdentity):
                raise ValueError("embedding run identity is untyped")
            identity = EmbeddingRunIdentity.model_validate(observed.model_dump(mode="python"))
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            raise
        except Exception:
            raise KnowledgeApiError(
                502, "embedding_identity_unavailable", "Embedding run identity is unavailable."
            ) from None
        managed = self._runtime.managed_embedding
        external = self._runtime.external_embedding
        family = managed.family if managed is not None else external.family if external else None
        retrieval = self._runtime.retrieval
        if (identity.family, identity.model, identity.dimensions) != (
            family,
            retrieval.embedding_model,
            retrieval.dimensions,
        ):
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding identity disagrees with the profile."
            )
        if managed is not None:
            if managed.instruction is None:
                raise KnowledgeRuntimeConfigurationError("Qwen instruction is unavailable")
            expected = EmbeddingRunIdentity.model_validate(
                qwen3_prompt_identity(
                    instruction=managed.instruction,
                    dtype=managed.dtype,
                    allow_tf32=managed.allow_tf32,
                    max_length_tokens=managed.max_length_tokens,
                    dimensions=managed.dimensions,
                ).as_dict()
            )
            if identity != expected:
                raise KnowledgeApiError(
                    409,
                    "embedding_identity_mismatch",
                    "Embedding identity disagrees with settings.",
                )
        return identity

    def _uses_mistral(self) -> bool:
        external = self._runtime.external_embedding
        return external is not None and external.family == MISTRAL_EMBEDDING_FAMILY

    async def close(self) -> None:
        async with self._lock:
            if self._close_task is None:
                self._closed = True
                self._close_task = asyncio.create_task(self._run_close())
                self._close_task.add_done_callback(self._observe_close_completion)
            close_task = self._close_task
        try:
            done, _pending = await asyncio.wait((close_task,), timeout=self._close_timeout_seconds)
        except asyncio.CancelledError:
            await self._drain_close_task(close_task)
            raise
        if not done:
            raise KnowledgeApiError(
                500,
                "production_cancellation_contract_broken",
                "A production dependency violated its bounded cancellation contract.",
            )
        await self._drain_close_task(close_task)

    @staticmethod
    def _observe_close_completion(task: asyncio.Task[None]) -> None:
        if not task.cancelled():
            task.exception()

    async def _run_close(self) -> None:
        async with self._lock:
            build_task = self._build_task
            build_id = self._state.build_id
            retrieval_tasks = tuple(self._retrieval_tasks)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._close_timeout_seconds
        cancellation_timeout = False
        owned_error: BaseException | None = None
        try:
            owned_tasks: list[asyncio.Task[object]] = list(retrieval_tasks)
            if build_task is not None and not build_task.done():
                build_task.cancel()
                owned_tasks.append(build_task)
            for task in retrieval_tasks:
                task.cancel()
            if owned_tasks:

                async def drain_owned() -> list[object]:
                    return await asyncio.gather(*owned_tasks, return_exceptions=True)

                drain_task = asyncio.create_task(drain_owned())
                result = await wait_non_abandonable_task(drain_task)
                cancellation_timeout = loop.time() >= deadline
                for item in result:
                    if isinstance(item, BaseException) and not isinstance(
                        item, asyncio.CancelledError
                    ):
                        owned_error = item
                        break
                if build_task is not None and build_id is not None:
                    await self._record_build_failure(build_id, "index_build_cancelled")
        except BaseException as error:
            owned_error = error
        async with self._lock:
            self._active = None
            for task in retrieval_tasks:
                if task.done():
                    self._retrieval_tasks.discard(task)
        provider_timeout = max(0.0, deadline - loop.time())
        if cancellation_timeout and provider_timeout == 0.0:
            provider_timeout = self._close_timeout_seconds
        try:
            await asyncio.wait_for(self._embeddings.close(), timeout=provider_timeout)
        except TimeoutError:
            cancellation_timeout = True
        except BaseException as error:
            if owned_error is None:
                owned_error = error
        if cancellation_timeout:
            raise KnowledgeApiError(
                500,
                "production_cancellation_contract_broken",
                "A production dependency violated its bounded cancellation contract.",
            ) from None
        if owned_error is not None:
            raise owned_error

    @staticmethod
    async def _drain_close_task(close_task: asyncio.Task[None]) -> None:
        current = asyncio.current_task()
        cancelled = False
        while not close_task.done():
            try:
                await asyncio.shield(close_task)
            except asyncio.CancelledError:
                cancelled = True
                if current is not None:
                    while current.cancelling():
                        current.uncancel()
                continue
        if cancelled:
            with suppress(asyncio.CancelledError, Exception):
                close_task.result()
            raise asyncio.CancelledError
        close_task.result()

    async def _run_build(self, build_id: str, deadline_monotonic: float) -> None:
        candidate_database = self._runtime.retrieval.snapshot_path.with_name(
            f".{self._runtime.retrieval.snapshot_path.name}.{build_id}.candidate"
        )
        candidate_manifest = candidate_database.with_suffix(candidate_database.suffix + ".json")
        settings = self._runtime.retrieval.model_copy(update={"snapshot_path": candidate_database})

        try:
            async with asyncio.timeout_at(deadline_monotonic):
                await self._build_candidate(
                    build_id,
                    candidate_database,
                    candidate_manifest,
                    settings,
                    deadline_monotonic,
                )
        except TimeoutError:
            await self._settle_failed_build(
                build_id,
                candidate_database,
                candidate_manifest,
                "index_build_timeout",
            )
        except asyncio.CancelledError:
            await self._settle_failed_build(
                build_id,
                candidate_database,
                candidate_manifest,
                "index_build_cancelled",
            )
        except Exception as error:
            await self._settle_failed_build(
                build_id,
                candidate_database,
                candidate_manifest,
                _index_build_failure_code(error),
            )

    async def _build_candidate(
        self,
        build_id: str,
        candidate_database: Path,
        candidate_manifest: Path,
        settings: HybridRetrievalSettings,
        deadline_monotonic: float,
    ) -> None:
        self._validate_owned_path_lineage(candidate_database)
        self._validate_owned_path_lineage(candidate_manifest)
        picture_arguments = (
            {} if self._runtime.image_vectors is None else {"include_pictures": True}
        )
        prepared = await _run_owned_index_stage(
            lambda: prepare_knowledge_index_build(
                self._store,
                settings,
                max_records=None,
                evaluated_at=self._now(),
                **picture_arguments,
            )
        )
        factory = self._transfer_reader_factory
        transfer_policy = self._transfer_reader_policy
        if factory is None or transfer_policy is None:
            raise KnowledgeRuntimeConfigurationError("store_transfer_reader_off_or_missing")
        prepared = await _run_owned_index_stage(
            lambda: stamp_prepared_knowledge_index(
                prepared,
                factory(),
                allow_cloud=transfer_policy.allow_cloud,
                owner_run_id=build_id,
                remaining_seconds=lambda: deadline_monotonic - time.monotonic(),
                cancelled=lambda: self._closed,
            )
        )
        require_store_reader_policy(
            prepared.transfer_reader_policy,
            self._transfer_reader_policy,
            has_phrases=bool(prepared.documents),
        )
        identity = (
            await self._require_embedding_identity()
            if self._runtime.auto_bundle.enabled
            or self._uses_mistral()
            or self._runtime.image_vectors is not None
            else None
        )
        # A projected text is shorter than the evidence document stored beside it, so the
        # embedding service no longer bounds that document; keep the bound the legacy
        # single-text form implied. In the legacy form both strings are one and the
        # embedding service enforces the limit itself.
        evidence_limit = self._embedding_max_input_characters()
        if any(
            item.evidence_document != item.searchable_text
            and len(item.evidence_document) > evidence_limit
            for item in prepared.documents
        ):
            raise KnowledgeIndexError("knowledge snapshot document exceeds the input bound")
        image_projection, cached_vectors = await self._build_image_projection(prepared, identity)
        vectors = await self._embed_document_chunks(prepared.embedding_request, identity)
        if identity is not None and await self._require_embedding_identity() != identity:
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding identity changed during indexing."
            )
        image_channel = (
            await self._embed_reference_images(prepared, identity)
            if image_projection is None
            else await self._embed_reference_images(prepared, identity, cached_vectors)
        )
        if image_channel is not None and await self._require_embedding_identity() != identity:
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding identity changed during indexing."
            )
        built, database_size, manifest_size, manifest_sha256 = await _run_owned_index_stage(
            lambda: self._finalize_build_files(
                prepared,
                settings,
                vectors,
                candidate_database,
                candidate_manifest,
                identity,
                image_channel,
                image_projection,
            )
        )
        async with self._lock:
            if self._state.build_id != build_id:
                raise KnowledgeRuntimeConfigurationError(
                    "knowledge build identity changed before publication"
                )
            ready_state = self._state.model_copy(
                update={
                    "state": "ready",
                    "candidate_revision": built.snapshot.descriptor.snapshot_id,
                    "indexed_records": built.snapshot.descriptor.record_count,
                    "skipped_rights_class": built.skipped_rights_class,
                    "finished_at": self._now(),
                    "candidate_database_path": candidate_database,
                    "candidate_manifest_path": candidate_manifest,
                    "candidate_database_size_bytes": database_size,
                    "candidate_manifest_size_bytes": manifest_size,
                    "candidate_manifest_sha256": manifest_sha256,
                }
            )
            self._write_json(
                self._paths.state,
                ready_state.model_dump(mode="json"),
            )
            self._state = ready_state

    def _finalize_build_files(
        self,
        prepared: PreparedKnowledgeIndex,
        settings: HybridRetrievalSettings,
        vectors: tuple[tuple[float, ...], ...],
        candidate_database: Path,
        candidate_manifest: Path,
        identity: EmbeddingRunIdentity | None,
        image_channel: tuple[dict[str, tuple[float, ...]], str] | None = None,
        image_projection: ImageProjection | None = None,
    ) -> tuple[ActivatedKnowledgeIndex, int, int, str]:
        image_arguments: dict[str, object] = {}
        if image_channel is not None:
            image_arguments.update(
                image_vectors=image_channel[0], image_channel_sha256=image_channel[1]
            )
        if image_projection is not None:
            image_arguments["image_projection"] = image_projection
        built = finalize_knowledge_index_build(
            prepared,
            settings,
            vectors,
            requirement_context_resolver=None,
            **image_arguments,  # type: ignore[arg-type]
        )
        built = replace(built, embedding_identity=identity)
        self._validate_owned_path_lineage(candidate_database)
        database_size = candidate_database.stat().st_size
        self._validate_owned_path_lineage(candidate_database)
        if database_size > self._runtime.max_snapshot_file_bytes:
            raise KnowledgeIndexError("knowledge snapshot database exceeds its byte budget")
        manifest_size, manifest_sha256 = self._write_snapshot_manifest(candidate_manifest, built)
        if manifest_size > self._runtime.max_snapshot_file_bytes:
            raise KnowledgeIndexError("knowledge snapshot manifest exceeds its byte budget")
        return built, database_size, manifest_size, manifest_sha256

    async def _settle_failed_build(
        self,
        build_id: str,
        candidate_database: Path,
        candidate_manifest: Path,
        failure_code: str,
    ) -> None:
        async def settle() -> None:
            try:
                await _run_owned_index_stage(
                    lambda: self._remove_failed_build_files(
                        candidate_database,
                        candidate_manifest,
                    )
                )
            except Exception:
                await self._record_build_failure(build_id, "index_build_cleanup_failed")
                raise
            await self._record_build_failure(build_id, failure_code)

        task = asyncio.create_task(settle(), name=f"knowledge-index-settle:{build_id}")
        await wait_non_abandonable_task(task)

    def _remove_failed_build_files(
        self,
        candidate_database: Path,
        candidate_manifest: Path,
    ) -> None:
        for path in (candidate_manifest, candidate_database):
            self._validate_candidate_path(path)
            try:
                owned = _require_safe_artifact_path(
                    path,
                    project_root=self._runtime.retrieval.project_root,
                    must_exist=True,
                )
            except FileNotFoundError:
                continue
            owned.unlink()

    async def _record_build_failure(self, build_id: str, failure_code: str) -> None:
        async with self._lock:
            if self._state.build_id == build_id and self._state.state == "building":
                self._state = self._state.model_copy(
                    update={
                        "state": "failed",
                        "finished_at": self._now(),
                        "failure_code": failure_code,
                    }
                )
                self._write_state()

    async def _build_image_projection(
        self, prepared: PreparedKnowledgeIndex, identity: EmbeddingRunIdentity | None
    ) -> tuple[ImageProjection | None, dict[str, tuple[float, ...]]]:
        settings = self._runtime.image_vectors
        if settings is None:
            return None, {}
        images = self._image_runtime(identity)
        assert identity is not None
        if identity.family not in IMAGE_VECTOR_FAMILIES:
            raise KnowledgeRuntimeConfigurationError(
                "image vector caching requires attested image preprocessing"
            )
        preprocessing = await _require_channel_preprocessing(
            images, identity, settings.image_max_soft_tokens
        )
        binding = _canonical_sha256(
            (identity.sha256(), settings.image_max_soft_tokens, preprocessing)
        )
        root = self._runtime.retrieval.project_root
        cache = ImageVectorCache(
            resolve_cache_directory(root, settings.cache_directory),
            project_root=root,
            binding_sha256=binding,
            dimensions=identity.dimensions,
        )
        digests = sorted({picture.picture_sha256 for picture in prepared.pictures})
        vectors = await _run_owned_index_stage(
            lambda: {sha: vector for sha in digests if (vector := cache.read(sha)) is not None}
        )
        if len(digests) - len(vectors) > settings.max_new_images_per_build:
            raise KnowledgeIndexError(
                "image vectors exceed knowledge.image_vectors.max_new_images_per_build"
            )
        refreshed = frozenset(digests).difference(vectors)
        pending = iter(digests)

        async def consume() -> None:
            for sha in pending:
                media_type, data = await _run_owned_thread(
                    self._read_reference_image, sha, settings
                )
                if sha in vectors:
                    continue
                vector = await self._embed_image(
                    images, identity, media_type, data, max_bytes=settings.max_image_bytes
                )
                await _require_channel_preprocessing(
                    images, identity, settings.image_max_soft_tokens
                )
                await _run_owned_thread(cache.write, sha, vector)
                vectors[sha] = vector

        _, concurrency, _, _ = self._embedding_dispatch_limits()
        async with asyncio.TaskGroup() as tasks:
            for _ in range(min(concurrency, len(digests))):
                tasks.create_task(consume())
        if await self._require_embedding_identity() != identity:
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding identity changed during indexing."
            )
        await _require_channel_preprocessing(images, identity, settings.image_max_soft_tokens)
        selection = self._runtime.reference_selection
        previous = None if self._active is None else self._active.image_projection
        if previous is not None and previous.embedding_sha256 != binding:
            previous = None

        def finalize_projection() -> ImageProjection:
            vector_digest = hashlib.sha256()
            for sha in digests:
                vector_digest.update(bytes.fromhex(sha))
                vector_digest.update(struct.pack(f"<{identity.dimensions}d", *vectors[sha]))
            return ImageProjection(
                embedding_sha256=binding,
                selection_sha256=None if selection is None else selection.sha256(),
                pictures=prepared.pictures,
                vectors_sha256=vector_digest.hexdigest(),
                representatives=(
                    {}
                    if selection is None
                    else select_representatives(
                        prepared.pictures,
                        vectors,
                        selection,
                        previous=previous,
                        refreshed=refreshed,
                    )
                ),
            )

        return await _run_owned_index_stage(finalize_projection), vectors

    def _image_runtime(self, identity: EmbeddingRunIdentity | None) -> ImageEmbeddingRuntime:
        """The image side of the embedding service, shared by the channel and the vector cache.

        The cache's narrower family rule stays in ``_build_image_projection``: the image channel
        also serves a family whose preprocessing is not attested (EmbeddingGemma 2).
        """

        images = cast(ImageEmbeddingRuntime, self._embeddings)
        if (
            identity is None
            or "image" not in identity.modalities
            or not getattr(images, "supports_images", False)
        ):
            raise KnowledgeRuntimeConfigurationError(
                "the configured embedding service does not attest the image modality"
            )
        return images

    async def _embed_image(
        self,
        images: ImageEmbeddingRuntime,
        identity: EmbeddingRunIdentity,
        media_type: str,
        data: bytes,
        *,
        max_bytes: int,
    ) -> tuple[float, ...]:
        if await self._require_embedding_identity() != identity:
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding index identity drifted."
            )
        result = await images.embed_images(
            ((media_type, data),), max_image_bytes=max_bytes, bind_identity=True
        )
        if result.identity_sha256 != identity.sha256():
            raise KnowledgeApiError(
                409, "embedding_identity_mismatch", "Embedding batch identity failed validation."
            )
        _validate_embedding_result(
            result, model=identity.model, dimensions=identity.dimensions, expected_count=1
        )
        return result.vectors[0]

    async def _embed_reference_images(
        self,
        prepared: PreparedKnowledgeIndex,
        identity: EmbeddingRunIdentity | None,
        cached: Mapping[str, tuple[float, ...]] | None = None,
    ) -> tuple[dict[str, tuple[float, ...]], str] | None:
        """Embed each approved, image-indexable reference once; None when the channel is off.

        Returns the record-id to image-vector map and the digest that binds it. Records of one
        asset (one per role) share its pixels, hence its vector. One image per request keeps
        each request within the service's byte bound; concurrency follows the text path.
        """

        channel = self._runtime.image_channel
        if channel is None:
            return None
        images = self._image_runtime(identity)
        assert identity is not None
        expected_preprocessing = await _require_channel_preprocessing(
            images, identity, channel.image_max_soft_tokens
        )
        records_by_sha: dict[str, list[str]] = {}
        picture_ids = {picture.record_id for picture in prepared.pictures}
        for document in prepared.documents:
            if document.image_permitted and (
                cached is None or document.candidate.reference_asset_id in picture_ids
            ):
                records_by_sha.setdefault(document.candidate.reference_sha256, []).append(
                    document.record_id
                )
        if not records_by_sha:
            raise KnowledgeIndexError(
                "no approved asset permits image_index; the image channel has nothing to embed"
            )
        if len(records_by_sha) > channel.settings.max_images_per_build:
            raise KnowledgeIndexError(
                "image channel exceeds knowledge.image_channel.max_images_per_build"
            )
        _, max_concurrent_requests, _, _ = self._embedding_dispatch_limits()
        pending = iter(sorted(records_by_sha))
        vectors_by_sha: dict[str, tuple[float, ...]] = {}

        async def consume() -> None:
            for sha256 in pending:
                media_type, data = await _run_owned_thread(
                    self._read_reference_image, sha256, channel
                )
                vectors_by_sha[sha256] = (
                    cached[sha256]
                    if cached is not None
                    else await self._embed_image(
                        images, identity, media_type, data, max_bytes=channel.max_image_bytes
                    )
                )

        async with asyncio.TaskGroup() as tasks:
            for _ in range(min(max_concurrent_requests, len(records_by_sha))):
                tasks.create_task(consume())
        if set(vectors_by_sha) != set(records_by_sha):
            raise KnowledgeApiError(
                500,
                "embedding_result_incomplete",
                "Image embedding dispatch did not produce every result.",
            )
        image_vectors = {
            record_id: vectors_by_sha[sha256]
            for sha256, record_ids in records_by_sha.items()
            for record_id in record_ids
        }
        digest = image_channel_digest(
            identity_sha256=identity.sha256(),
            image_max_soft_tokens=channel.image_max_soft_tokens,
            preprocessing=expected_preprocessing,
            assets=(
                (record_id, sha256)
                for sha256, record_ids in records_by_sha.items()
                for record_id in record_ids
            ),
        )
        return image_vectors, digest

    def _read_reference_image(
        self, sha256: str, channel: ImageChannelRuntime | ImageVectorSettings
    ) -> tuple[str, bytes]:
        """Read one stored blob under the embedding image bounds; a violation fails the build."""

        try:
            data = self._store.read_blob(sha256, max_bytes=channel.max_image_bytes)
            raster = validate_raster_image(data, max_image_pixels=channel.max_image_pixels)
        except (KnowledgeBlobTooLargeError, KnowledgeBlobUnavailableError, KnowledgeImportError):
            raise KnowledgeIndexError(
                "a reference image is outside the embedding image bounds or unavailable"
            ) from None
        if raster.media_type not in channel.allowed_media_types:
            raise KnowledgeIndexError("a reference image media type is not embeddable")
        return raster.media_type, data

    async def _embed_document_chunks(
        self, request: IndexEmbeddingRequest, identity: EmbeddingRunIdentity | None = None
    ) -> tuple[tuple[float, ...], ...]:
        (
            max_batch_inputs,
            max_concurrent_requests,
            max_queue_requests,
            max_total_characters,
        ) = self._embedding_dispatch_limits()
        chunks = _chunk_embedding_inputs(
            request.texts,
            max_batch_inputs=max_batch_inputs,
            max_total_characters=max_total_characters,
        )
        queue: asyncio.Queue[tuple[int, tuple[str, ...]] | None] = asyncio.Queue(
            maxsize=max_queue_requests
        )
        results: list[tuple[tuple[float, ...], ...] | None] = [None] * len(chunks)
        worker_count = min(max_concurrent_requests, len(chunks))

        async def produce() -> None:
            for index, chunk in enumerate(chunks):
                await queue.put((index, chunk))
            for _ in range(worker_count):
                await queue.put(None)

        async def consume() -> None:
            while True:
                item = await queue.get()
                try:
                    if item is None:
                        return
                    index, chunk = item
                    if (
                        identity is not None
                        and await self._require_embedding_identity() != identity
                    ):
                        raise KnowledgeApiError(
                            409, "embedding_identity_mismatch", "Embedding index identity drifted."
                        )
                    result = (
                        await self._embeddings.embed(chunk, input_kind="document")
                        if identity is None
                        else await self._embed_identity_bound(
                            chunk, identity, input_kind="document"
                        )
                    )
                    if (
                        identity is not None
                        and await self._require_embedding_identity() != identity
                    ):
                        raise KnowledgeApiError(
                            409, "embedding_identity_mismatch", "Embedding index identity drifted."
                        )
                    _validate_embedding_result(
                        result,
                        model=request.model,
                        dimensions=request.dimensions,
                        expected_count=len(chunk),
                    )
                    results[index] = result.vectors
                finally:
                    queue.task_done()

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(produce())
            for _ in range(worker_count):
                tasks.create_task(consume())
        if any(result is None for result in results):
            raise KnowledgeApiError(
                500,
                "embedding_result_incomplete",
                "Embedding chunk dispatch did not produce every result.",
            )
        return tuple(vector for result in results if result is not None for vector in result)

    def _embedding_dispatch_limits(self) -> tuple[int, int, int, int]:
        managed = self._runtime.managed_embedding
        if managed is not None:
            return (
                managed.max_batch_inputs,
                managed.max_concurrent_requests,
                managed.max_queue_requests,
                managed.max_total_characters,
            )
        external = self._runtime.external_embedding
        if external is None:
            raise KnowledgeRuntimeConfigurationError("embedding provider is unavailable")
        return (
            external.config.max_batch_size,
            external.config.max_concurrent_requests,
            external.max_queue_requests,
            external.max_total_characters,
        )

    def _status(self) -> IndexStatus:
        state = self._state
        payload = {
            "buildId": state.build_id,
            "state": state.state,
            "activeRevision": state.active_revision,
            "candidateRevision": state.candidate_revision,
            "indexedRecords": state.indexed_records,
            "skippedRightsClass": state.skipped_rights_class,
            "startedAt": state.started_at,
            "finishedAt": state.finished_at,
            "failureCode": state.failure_code
            if state.failure_code in INDEX_BUILD_FAILURE_CODES
            else None,
        }
        return IndexStatus.model_validate({**payload, "etag": f'"{_canonical_sha256(payload)}"'})

    def _load_state(self) -> _ProductionState:
        state = self._read_owned_model(
            self._paths.state,
            _ProductionState,
            max_bytes=_STATE_MAX_BYTES,
        )
        if state is None:
            return _ProductionState()
        if state.state == "building":
            state = state.model_copy(
                update={
                    "state": "failed",
                    "finished_at": self._now(),
                    "failure_code": "index_build_interrupted",
                }
            )
            self._write_json(
                self._paths.state,
                state.model_dump(mode="json"),
            )
        return state

    def _load_active_snapshot(self) -> ActivatedKnowledgeIndex | None:
        try:
            pointer = self._read_owned_model(
                self._paths.active_manifest,
                _ActiveSnapshotPointer,
                max_bytes=_ACTIVE_POINTER_MAX_BYTES,
            )
            if pointer is None:
                if self._reader_budget_transition is not None:
                    raise KnowledgeRuntimeConfigurationError("index_transition_source_missing")
                return None
            expected_policy = self._transfer_reader_policy
            transition = self._reader_budget_transition
            if transition is not None:
                if (
                    pointer.snapshot_id != transition.snapshot_id
                    or self._state.active_revision != pointer.snapshot_id
                    or expected_policy is None
                    or not 0 < transition.previous_max_calls < expected_policy.max_calls
                ):
                    raise KnowledgeRuntimeConfigurationError("index_transition_source_mismatch")
                expected_policy = expected_policy.model_copy(
                    update={"max_calls": transition.previous_max_calls}
                )
            self._validate_candidate_path(pointer.manifest_path)
            self._validate_candidate_path(pointer.database_path)
            active = self._read_snapshot_manifest(
                pointer.manifest_path,
                pointer.database_path,
                database_size_bytes=pointer.database_size_bytes,
                manifest_size_bytes=pointer.manifest_size_bytes,
                manifest_sha256=pointer.manifest_sha256,
                expected_reader_policy=expected_policy,
                require_transition_proof=transition is not None,
            )
            if active.snapshot.descriptor.snapshot_id != pointer.snapshot_id:
                raise ValueError("active pointer snapshot identity mismatch")
            if transition is not None:
                self._transition_pointer = pointer
                return None
            return active
        except KnowledgeStoredJsonError:
            raise
        except KnowledgeRuntimeConfigurationError:
            raise
        except StoreTransferSetupError as error:
            raise KnowledgeRuntimeConfigurationError(str(error)) from None
        except _SnapshotRebuildRequiredError as error:
            raise KnowledgeRuntimeConfigurationError(
                f"active knowledge snapshot was built as {error.built} but "
                f"{error.configured}; an index is never converted. "
                "Rebuild: set a new knowledge.index.snapshot_path, start the service, then "
                "POST /index/builds and activate the build (docs/knowledge-platform.md, "
                "Changing the index text projection)"
            ) from None
        except Exception as error:
            raise KnowledgeRuntimeConfigurationError(
                "active knowledge snapshot could not be restored"
            ) from error

    def _load_candidate_snapshot(self) -> ActivatedKnowledgeIndex:
        path = self._state.candidate_manifest_path
        database = self._state.candidate_database_path
        if path is None or database is None:
            raise KnowledgeApiError(409, "index_candidate_missing", "Index candidate is missing.")
        self._validate_candidate_path(path)
        self._validate_candidate_path(database)
        try:
            return self._read_snapshot_manifest(
                path,
                database,
                database_size_bytes=self._required_candidate_database_size(),
                manifest_size_bytes=self._required_candidate_manifest_size(),
                manifest_sha256=self._required_candidate_manifest_sha256(),
                expected_reader_policy=self._transfer_reader_policy,
                require_transition_proof=self.index_maintenance(),
            )
        except KnowledgeStoredJsonError:
            raise
        except Exception:
            raise KnowledgeApiError(
                409, "index_candidate_invalid", "Index candidate failed integrity validation."
            ) from None

    def _read_snapshot_manifest(
        self,
        manifest_path: Path,
        database_path: Path,
        *,
        database_size_bytes: int,
        manifest_size_bytes: int,
        manifest_sha256: str,
        expected_reader_policy: StoreReaderPolicy | None,
        require_transition_proof: bool,
    ) -> ActivatedKnowledgeIndex:
        try:
            persisted = self._read_owned_model(
                manifest_path,
                _PersistedSnapshot,
                max_bytes=self._runtime.max_snapshot_file_bytes,
                expected_bytes=manifest_size_bytes,
                expected_sha256=manifest_sha256,
            )
        except ValidationError as error:
            # A manifest from before a setting was bound lacks the field and carries an older
            # contract version; a present but unrecognised bound value is reported as such.
            details = error.errors(include_input=False, include_url=False)
            bound = {("descriptor", name): name for name in _BOUND_DESCRIPTOR_FIELDS}
            if any(
                detail["loc"] == ("contract_version",)
                or (detail["loc"] in bound and detail["type"] == "missing")
                for detail in details
            ):
                raise _SnapshotRebuildRequiredError(
                    "an older manifest version", f"this service reads {_SNAPSHOT_VERSION}"
                ) from None
            for detail in details:
                if detail["loc"] in bound:
                    name = bound[detail["loc"]]
                    raise _SnapshotRebuildRequiredError(
                        f"a manifest with an unrecognised {name} value",
                        f"knowledge.index.{name} is configured",
                    ) from None
            raise
        if persisted is None:
            raise FileNotFoundError(manifest_path)
        if require_transition_proof:
            if expected_reader_policy is None:
                raise StoreTransferSetupError("store_transfer_reader_policy_stale")
            _validate_transition_proof(persisted, expected_reader_policy)
        require_store_reader_policy(
            persisted.transfer_reader_policy,
            expected_reader_policy,
            has_phrases=any(
                record.candidate.transfer_policy.allowed_properties
                or record.candidate.transfer_policy.prohibited_properties
                for record in persisted.records
            ),
        )
        for record in persisted.records:
            proof = record.candidate.store_transfer_proof
            if proof is not None:
                for batch in proof.batches:
                    require_store_reader_policy(
                        batch.policy, expected_reader_policy, has_phrases=True
                    )
        self._require_bound_descriptor(persisted.descriptor)
        if self._uses_mistral():
            expected = getattr(self._embeddings, "mistral_identity", None)
            if expected is None or expected != persisted.embedding_identity:
                raise _SnapshotRebuildRequiredError(
                    "an index with another embedding identity", "the qualified Mistral identity"
                )
        self._require_image_channel_binding(persisted)
        self._require_image_projection_binding(persisted)
        database_bytes = self._read_owned_bytes(
            database_path,
            max_bytes=self._runtime.max_snapshot_file_bytes,
            expected_bytes=database_size_bytes,
        )
        descriptor = persisted.descriptor.model_copy(update={"database_path": database_path})
        snapshot = RetrievalSnapshot(
            descriptor=descriptor,
            records=persisted.records,
            database_bytes=database_bytes,
        )
        evidence = MappingProxyType(
            {
                key: KnowledgeCandidateEvidence(
                    domain=item.domain,
                    asset_id=item.asset_id,
                    subject_ids=item.subject_ids,
                    facets=item.facets,
                    assertion_facts=item.assertion_facts,
                )
                for key, item in persisted.evidence.items()
            }
        )
        retriever = HybridReferenceRetriever(self._runtime.retrieval)
        retriever.activate(snapshot)
        return ActivatedKnowledgeIndex(
            snapshot=snapshot,
            retriever=retriever,
            evidence=evidence,
            embedding_identity=persisted.embedding_identity,
            skipped_rights_class=persisted.skipped_rights_class,
            transfer_reader_policy=persisted.transfer_reader_policy,
            image_projection=persisted.image_projection,
        )

    def _require_image_projection_binding(self, persisted: _PersistedSnapshot) -> None:
        projection = persisted.image_projection
        profile = self._runtime.image_vectors
        selection = self._runtime.reference_selection
        recorded = persisted.descriptor.image_projection_sha256
        if projection is None and profile is None and recorded is None:
            return
        identity = persisted.embedding_identity
        if (
            projection is None
            or profile is None
            or identity is None
            or "image" not in identity.modalities
            or projection.sha256() != recorded
            or projection.selection_sha256 != (None if selection is None else selection.sha256())
            or projection.embedding_sha256
            != _canonical_sha256(
                (
                    identity.sha256(),
                    profile.image_max_soft_tokens,
                    _channel_preprocessing(identity, profile.image_max_soft_tokens),
                )
            )
        ):
            raise _SnapshotRebuildRequiredError(
                "an index with other picture evidence",
                "the configured image vector and representative identity",
            )

    def _image_channel_thresholds(
        self, descriptor: RetrievalSnapshotDescriptor
    ) -> ImageChannelThresholds | None:
        """The channel's selection values bound to the active index, or None when it is off."""

        channel = self._runtime.image_channel
        if channel is None:
            return None
        if descriptor.image_channel_sha256 is None:
            raise KnowledgeApiError(
                409, "image_channel_unavailable", "The active index carries no image channel."
            )
        settings = channel.settings
        return ImageChannelThresholds(
            top_k=settings.top_k,
            min_cosine=settings.min_cosine,
            rrf_k=settings.rrf_k,
            text_weight=settings.text_weight,
            image_weight=settings.image_weight,
            image_channel_sha256=descriptor.image_channel_sha256,
        )

    def _require_image_channel_binding(self, persisted: _PersistedSnapshot) -> None:
        """Refuse an index whose image vectors do not match the configured channel.

        The digest is recomputed from the stored records, so a manifest edited to carry other
        vectors, another embedding run or another visual token bound is rebuilt, not trusted.
        """

        channel = self._runtime.image_channel
        recorded = persisted.descriptor.image_channel_sha256
        if channel is None:
            if recorded is not None:
                raise _SnapshotRebuildRequiredError(
                    "an index with an image channel", "knowledge.image_channel is null"
                )
            return
        if recorded is None or persisted.embedding_identity is None:
            raise _SnapshotRebuildRequiredError(
                "an index without an image channel", "knowledge.image_channel is configured"
            )
        embedded = [
            (record.record_id, record.candidate.reference_sha256)
            for record in persisted.records
            if record.image_vector is not None
        ]
        expected = (
            image_channel_digest(
                identity_sha256=persisted.embedding_identity.sha256(),
                image_max_soft_tokens=channel.image_max_soft_tokens,
                preprocessing=_channel_preprocessing(
                    persisted.embedding_identity, channel.image_max_soft_tokens
                ),
                assets=embedded,
            )
            if embedded
            else None
        )
        if expected != recorded:
            raise _SnapshotRebuildRequiredError(
                "an image channel built under other bounds",
                "knowledge.embedding.image_max_soft_tokens and the embedding run match",
            )

    def _require_bound_descriptor(self, descriptor: RetrievalSnapshotDescriptor) -> None:
        retrieval = self._runtime.retrieval
        if descriptor.text_projection != retrieval.text_projection:
            raise _SnapshotRebuildRequiredError(
                descriptor.text_projection,
                f"knowledge.index.text_projection is {retrieval.text_projection}",
            )
        if descriptor.lexical_form != retrieval.lexical_form:
            raise _SnapshotRebuildRequiredError(
                f"lexical_form {descriptor.lexical_form}",
                f"knowledge.index.lexical_form is {retrieval.lexical_form}",
            )
        if descriptor.rights_class_uses_sha256 != rights_class_uses_sha256(
            retrieval.rights_class_uses
        ):
            raise _SnapshotRebuildRequiredError(
                "another rights_class_uses map", "knowledge.index.rights_class_uses differs"
            )

    def _write_snapshot_manifest(
        self, path: Path, built: ActivatedKnowledgeIndex
    ) -> tuple[int, str]:
        evidence = {
            key: _PersistedEvidence(
                domain=item.domain,
                asset_id=item.asset_id,
                subject_ids=item.subject_ids,
                facets=item.facets,
                assertion_facts=item.assertion_facts,
            )
            for key, item in built.evidence.items()
        }
        persisted = _PersistedSnapshot(
            descriptor=built.snapshot.descriptor,
            records=built.snapshot.records,
            evidence=evidence,
            embedding_identity=built.embedding_identity,
            skipped_rights_class=built.skipped_rights_class,
            transfer_reader_policy=built.transfer_reader_policy,
            image_projection=built.image_projection,
        )
        return self._write_json(
            path,
            persisted.model_dump(mode="json"),
        )

    def _required_candidate_database(self) -> Path:
        path = self._state.candidate_database_path
        if path is None:
            raise KnowledgeApiError(409, "index_candidate_missing", "Index candidate is missing.")
        self._validate_candidate_path(path)
        return path

    def _required_candidate_database_size(self) -> int:
        size = self._state.candidate_database_size_bytes
        if size is None or size > self._runtime.max_snapshot_file_bytes:
            raise KnowledgeApiError(
                409, "index_candidate_invalid", "Index candidate size is invalid."
            )
        return size

    def _required_candidate_manifest_size(self) -> int:
        size = self._state.candidate_manifest_size_bytes
        if size is None or size > self._runtime.max_snapshot_file_bytes:
            raise KnowledgeApiError(
                409, "index_candidate_invalid", "Index candidate size is invalid."
            )
        return size

    def _required_candidate_manifest_sha256(self) -> str:
        digest = self._state.candidate_manifest_sha256
        if digest is None:
            raise KnowledgeApiError(
                409, "index_candidate_invalid", "Index candidate identity is invalid."
            )
        return digest

    def _bundle_file_max_bytes(self) -> int:
        entry_limit = min(
            self._runtime.bundle.max_entries,
            self._runtime.bundle.max_entries_per_requirement,
        )
        return _SNAPSHOT_FILE_BASE_BYTES + entry_limit * (
            self._embedding_max_input_characters() * 4
            + _SNAPSHOT_RECORD_METADATA_BYTES
            + self._transfer_proof_max_bytes()
        )

    def _auto_bundle_file_max_bytes(self) -> int:
        # Derived bound: every keyword keeps at most k entries and records at most one
        # drop per evaluated window position; entries are sized like curator entries.
        settings = self._runtime.auto_bundle
        per_keyword = (
            settings.per_keyword_max_references
            * (
                self._embedding_max_input_characters() * 4
                + _SNAPSHOT_RECORD_METADATA_BYTES
                + self._transfer_proof_max_bytes()
            )
            + self._runtime.retrieval.candidate_limit * _AUTO_BUNDLE_DROP_MAX_BYTES
        )
        return _SNAPSHOT_FILE_BASE_BYTES + settings.max_keywords * per_keyword

    def _transfer_proof_max_bytes(self) -> int:
        policy = self._transfer_reader_policy
        return 0 if policy is None else policy.max_calls * policy.max_envelope_bytes

    def _embedding_max_input_characters(self) -> int:
        managed = self._runtime.managed_embedding
        if managed is not None:
            return managed.max_input_characters
        external = self._runtime.external_embedding
        if external is None:
            raise KnowledgeRuntimeConfigurationError("embedding provider is unavailable")
        return external.config.max_input_characters

    def _validate_candidate_path(self, path: Path) -> None:
        self._validate_owned_path_lineage(path)
        expected_parent = self._runtime.retrieval.snapshot_path.resolve().parent
        resolved = path.resolve()
        if resolved.parent != expected_parent or not resolved.is_relative_to(
            self._runtime.retrieval.project_root.resolve()
        ):
            raise KnowledgeApiError(
                409,
                "index_candidate_invalid",
                "Index candidate path escaped its configured snapshot directory.",
            )

    def _write_state(self) -> None:
        self._write_json(
            self._paths.state,
            self._state.model_dump(mode="json"),
        )

    def _bundle_operation_path(self, idempotency_key: str) -> Path:
        return self._paths.bundle_operations / f"{_digest_text(idempotency_key)}.json"

    def _write_json(self, path: Path, payload: object) -> tuple[int, str]:
        self._validate_owned_path_lineage(path)
        result = _atomic_json_write(
            path,
            payload,
            project_root=self._runtime.retrieval.project_root,
            validate_parent=lambda: self._validate_owned_path_lineage(path),
        )
        self._validate_owned_path_lineage(path)
        return result

    def _read_owned_model[T: BaseModel](
        self,
        path: Path,
        model: type[T],
        *,
        max_bytes: int,
        expected_bytes: int | None = None,
        expected_sha256: str | None = None,
    ) -> T | None:
        self._validate_owned_path_lineage(path)
        result = _read_model(
            path,
            model,
            max_bytes=max_bytes,
            expected_bytes=expected_bytes,
            expected_sha256=expected_sha256,
            project_root=self._runtime.retrieval.project_root,
        )
        self._validate_owned_path_lineage(path)
        return result

    def _read_owned_bytes(
        self,
        path: Path,
        *,
        max_bytes: int,
        expected_bytes: int | None = None,
        expected_sha256: str | None = None,
    ) -> bytes:
        self._validate_owned_path_lineage(path)
        result = _read_bounded_bytes(
            path,
            max_bytes=max_bytes,
            expected_bytes=expected_bytes,
            expected_sha256=expected_sha256,
            project_root=self._runtime.retrieval.project_root,
        )
        self._validate_owned_path_lineage(path)
        return result

    def _validate_owned_path_lineage(self, path: Path) -> None:
        if self._path_identity_failure is not None:
            raise ValueError(self._path_identity_failure)
        candidate = Path(os.path.abspath(path))
        lineage = next(
            (
                item
                for item in sorted(
                    self._directory_lineages,
                    key=lambda value: len(value.path.parts),
                    reverse=True,
                )
                if candidate == item.path or candidate.is_relative_to(item.path)
            ),
            None,
        )
        if lineage is None:
            self._path_identity_failure = (
                "knowledge production artifact has no pinned directory lineage"
            )
            raise ValueError(self._path_identity_failure)
        try:
            safe_directory = _require_safe_artifact_path(
                lineage.path,
                project_root=self._runtime.retrieval.project_root,
                must_exist=True,
                require_file=False,
            )
            current = safe_directory.lstat()
            if not safe_directory.is_dir():
                raise ValueError("knowledge production lineage is not a directory")
        except (OSError, ValueError):
            self._path_identity_failure = "knowledge production directory path or identity changed"
            raise ValueError(self._path_identity_failure) from None
        if not os.path.samestat(lineage.identity, current):
            self._path_identity_failure = "knowledge production directory identity changed"
            raise ValueError(self._path_identity_failure)


async def _run_owned_index_stage[T](work: Callable[[], T]) -> T:
    """Join one transient build worker before returning or propagating cancellation."""

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knowledge-index-build")
    try:

        async def invoke() -> T:
            return await asyncio.get_running_loop().run_in_executor(executor, work)

        task = asyncio.create_task(invoke(), name="knowledge-index-blocking-stage")
        return await wait_non_abandonable_task(task)
    finally:
        executor.shutdown(wait=True)


def _validated_retrieval_context(
    request: RetrievalRequest,
) -> tuple[LedgerRequirement, RequirementApplicabilityContext]:
    ledger = request.ledger
    context = request.applicability_context
    if ledger is None or context is None:
        raise KnowledgeApiError(
            422,
            "trusted_retrieval_context_required",
            "Retrieval requires a trusted requirement ledger and applicability context.",
        )
    requirements = {item.id: item for item in ledger.requirements}
    requirement = requirements.get(request.requirement_id)
    if requirement is None or requirement.text != request.query:
        raise KnowledgeApiError(
            422, "requirement_binding_invalid", "Retrieval query is not bound to the ledger."
        )
    if context.domain.value != request.domain:
        raise KnowledgeApiError(
            422, "requirement_domain_mismatch", "Retrieval domain does not match its context."
        )
    return requirement, context


def _validate_embedding_result(
    result: EmbeddingBatchResult,
    *,
    model: str,
    dimensions: int,
    expected_count: int,
) -> None:
    if (
        result.model != model
        or result.dimensions != dimensions
        or len(result.vectors) != expected_count
        or any(len(vector) != dimensions for vector in result.vectors)
    ):
        raise KnowledgeApiError(
            502,
            "embedding_identity_mismatch",
            "Embedding response does not match the configured production identity.",
        )


@dataclass(frozen=True, slots=True)
class _SnapshotSelection:
    """One selected candidate with the asset, assertions, rights and transfer policy its
    snapshot document froze."""

    asset: ReferenceAsset
    assertions: Mapping[str, object]
    candidate: ReferenceBindingCandidate
    authorization: SnapshotAuthorization
    depicted: tuple[ReferenceConcept, ...] = ()


def _snapshot_selection(
    document: RetrievalRecord | None,
    candidate: ReferenceBindingCandidate | None,
    *,
    check_depicted: bool = False,
) -> _SnapshotSelection:
    if document is None or candidate is None:
        raise KnowledgeApiError(409, "evidence_not_current", "Selected evidence is not current.")
    try:
        # The verified immutable document already contains full asset and assertion
        # metadata, keyed by the assertion identity the index joined.
        snapshot_document = loads_bounded(
            document.evidence_document, max_depth=MAX_STORED_JSON_DEPTH
        )
        asset = ReferenceAsset.model_validate(snapshot_document["asset"])
        assertions = {
            entry["assertion"]["assertion_id"]: entry["assertion"]
            for entry in snapshot_document["evidence"]
        }
        depicted = tuple(
            ReferenceConcept.model_validate(entry["subject"])
            for entry in snapshot_document["evidence"]
            if check_depicted
            and entry["assertion"]["predicate"] == EdgeType.DEPICTS.value
            and "asset_id" not in entry["subject"]
        )
    except (JsonDepthError, JsonEncodingError):
        raise KnowledgeApiError(
            422, "evidence_not_current", "Selected evidence is not current."
        ) from None
    except (KeyError, ValueError, TypeError):
        raise KnowledgeApiError(
            409, "evidence_not_current", "Selected evidence is not current."
        ) from None
    try:
        authorization = snapshot_authorization(document)
    except AutoBundleError as error:
        raise _auto_api_error(error) from None
    if (
        asset.asset_id != candidate.reference_asset_id
        or asset.version_id != candidate.reference_version_id
        or asset.sha256 != candidate.reference_sha256
        or candidate.rights_policy_id != authorization.rights_policy_id
    ):
        raise KnowledgeApiError(409, "evidence_not_current", "Selected evidence is not current.")
    if candidate.source_assertion_id is not None:
        picked = assertions.get(candidate.source_assertion_id)
        if (
            candidate.source_assertion_id not in asset.assertion_ids
            or not isinstance(picked, dict)
            or picked.get("selector") != candidate.selector
        ):
            raise KnowledgeApiError(
                409, "evidence_not_current", "The selected assertion does not match its evidence."
            )
    return _SnapshotSelection(
        asset=asset,
        assertions=MappingProxyType(assertions),
        candidate=candidate,
        authorization=authorization,
        depicted=depicted,
    )


def _asset_head_current(head: KnowledgeRecord | None, *, version_id: str, sha256: str) -> bool:
    return (
        head is not None
        and isinstance(head.payload, AssetPayload)
        and head.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and head.review.state is ReviewState.APPROVED
        and head.payload.asset.version_id == version_id
        and head.payload.asset.sha256 == sha256
    )


def _authorization_current(
    asset_head: KnowledgeRecord | None,
    rights_head: KnowledgeRecord | None,
    transfer_head: KnowledgeRecord | None,
    authorization: SnapshotAuthorization,
    *,
    rights_horizon: datetime,
) -> bool:
    """The R3-A2 T1 invariant for one selected candidate.

    The asset still links the frozen rights and transfer-policy records; both current
    heads are ACTIVE and APPROVED, and their payloads equal the frozen copies (by
    canonical payload digest, so a re-approval that keeps the payload still matches); and
    the current rights stay unexpired past ``rights_horizon``. Anything else is False.
    """

    if (
        asset_head is None
        or not isinstance(asset_head.payload, AssetPayload)
        or asset_head.payload.asset.rights_policy_id != authorization.rights_policy_id
        or asset_head.payload.transfer_policy_id != authorization.transfer_policy_id
    ):
        return False
    if (
        rights_head is None
        or transfer_head is None
        or not isinstance(rights_head.payload, RightsPolicyPayload)
        or not isinstance(transfer_head.payload, TransferPolicyPayload)
        or not _policy_head_current(rights_head, authorization.rights_payload_sha256)
        or not _policy_head_current(transfer_head, authorization.transfer_payload_sha256)
    ):
        return False
    return rights_valid_after(rights_head.payload.rights_policy, rights_horizon)


def _policy_head_current(head: KnowledgeRecord, payload_sha256: str) -> bool:
    return (
        head.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and head.review.state is ReviewState.APPROVED
        and knowledge_payload_sha256(head.payload) == payload_sha256
    )


def _auto_api_error(error: AutoBundleError) -> KnowledgeApiError:
    return KnowledgeApiError(error.status_code, error.code, error.message, details=error.details)


def _encode_json(payload: object) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _chunk_embedding_inputs(
    texts: tuple[str, ...],
    *,
    max_batch_inputs: int,
    max_total_characters: int,
) -> tuple[tuple[str, ...], ...]:
    chunks: list[tuple[str, ...]] = []
    current: list[str] = []
    current_characters = 0
    for text in texts:
        if current and (
            len(current) >= max_batch_inputs
            or current_characters + len(text) > max_total_characters
        ):
            chunks.append(tuple(current))
            current = []
            current_characters = 0
        current.append(text)
        current_characters += len(text)
    if current:
        chunks.append(tuple(current))
    return tuple(chunks)


def _atomic_json_write(
    path: Path,
    payload: object,
    *,
    project_root: Path,
    validate_parent: Callable[[], None] | None = None,
) -> tuple[int, str]:
    safe_parent = _ensure_safe_artifact_directory(path.parent, project_root=project_root)
    if validate_parent is not None:
        validate_parent()
    safe_path = _require_safe_artifact_path(
        safe_parent / path.name,
        project_root=project_root,
        must_exist=False,
    )
    temporary = safe_parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    encoded = _encode_json(payload)
    encoded_sha256 = hashlib.sha256(encoded).hexdigest()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(temporary, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(descriptor)
            temporary_identity = os.fstat(descriptor)
            if temporary_identity.st_size != len(encoded):
                raise ValueError("atomic JSON temporary file has an unexpected size")
        finally:
            os.close(descriptor)
        if validate_parent is not None:
            validate_parent()
        _require_safe_artifact_path(
            temporary,
            project_root=project_root,
            must_exist=True,
        )
        _require_safe_artifact_path(
            safe_parent,
            project_root=project_root,
            must_exist=True,
            require_file=False,
        )
        _require_safe_artifact_path(
            safe_path,
            project_root=project_root,
            must_exist=False,
        )
        if validate_parent is not None:
            validate_parent()
        current_temporary_identity = temporary.lstat()
        if not os.path.samestat(
            temporary_identity, current_temporary_identity
        ) or current_temporary_identity.st_size != len(encoded):
            raise ValueError("atomic JSON temporary file changed before publication")
        os.replace(temporary, safe_path)
        if validate_parent is not None:
            validate_parent()
        _require_safe_artifact_path(
            safe_path,
            project_root=project_root,
            must_exist=True,
        )
        read_bounded_project_file(
            safe_path,
            max_bytes=len(encoded),
            expected_bytes=len(encoded),
            expected_sha256=encoded_sha256,
            project_root=project_root,
        )
        if validate_parent is not None:
            validate_parent()
    finally:
        if validate_parent is not None:
            validate_parent()
        with suppress(FileNotFoundError):
            _require_safe_artifact_path(
                temporary,
                project_root=project_root,
                must_exist=True,
            ).unlink()
        if validate_parent is not None:
            validate_parent()
    return len(encoded), encoded_sha256


def _validate_production_paths(
    runtime: KnowledgeRuntimeSettings,
    paths: KnowledgeProductionPaths,
) -> None:
    project_root = runtime.retrieval.project_root.resolve(strict=True)
    owned = (
        runtime.retrieval.snapshot_path,
        paths.state,
        paths.active_manifest,
        paths.bundles,
        paths.bundle_operations,
        paths.auto_bundles,
        paths.auto_bundle_operations,
    )
    try:
        for path in owned:
            _require_safe_artifact_path(
                path,
                project_root=project_root,
                must_exist=False,
                require_file=False,
            )
    except (OSError, ValueError) as error:
        raise KnowledgeRuntimeConfigurationError(
            "knowledge production path escaped the configured project root"
        ) from error


def _pin_production_directories(
    runtime: KnowledgeRuntimeSettings,
    paths: KnowledgeProductionPaths,
) -> tuple[_PinnedDirectoryLineage, ...]:
    directories: tuple[Path, ...] = (
        runtime.retrieval.snapshot_path.parent,
        paths.bundles,
        paths.bundle_operations,
    )
    if runtime.auto_bundle.enabled:
        # Created only for an enabled route, so a disabled profile keeps today's layout.
        directories += (paths.auto_bundles, paths.auto_bundle_operations)
    pinned: list[_PinnedDirectoryLineage] = []
    try:
        for directory in directories:
            safe_directory = _ensure_safe_artifact_directory(
                directory,
                project_root=runtime.retrieval.project_root,
            )
            current = _require_safe_artifact_path(
                safe_directory,
                project_root=runtime.retrieval.project_root,
                must_exist=True,
                require_file=False,
            )
            if not current.is_dir():
                raise ValueError("knowledge production lineage is not a directory")
            pinned.append(_PinnedDirectoryLineage(path=current, identity=current.lstat()))
    except (OSError, ValueError) as error:
        raise KnowledgeRuntimeConfigurationError(
            "knowledge production directories could not be pinned safely"
        ) from error
    return tuple(pinned)


def _read_bounded_bytes(
    path: Path,
    *,
    max_bytes: int,
    expected_bytes: int | None = None,
    expected_sha256: str | None = None,
    project_root: Path,
) -> bytes:
    return read_bounded_project_file(
        path,
        max_bytes=max_bytes,
        project_root=project_root,
        expected_bytes=expected_bytes,
        expected_sha256=expected_sha256,
    )


def _stored_contract_version(encoded: bytes) -> str | None:
    """The ``contract_version`` string of stored bundle bytes, ``None`` when there is none."""

    try:
        document = loads_bounded(encoded, max_depth=MAX_STORED_JSON_DEPTH)
    except (JsonDepthError, JsonEncodingError):
        raise KnowledgeStoredJsonError("stored knowledge artifact integrity check failed") from None
    version = document.get("contract_version") if isinstance(document, dict) else None
    return version if isinstance(version, str) else None


def _read_model[T: BaseModel](
    path: Path,
    model: type[T],
    *,
    max_bytes: int,
    expected_bytes: int | None = None,
    expected_sha256: str | None = None,
    project_root: Path,
) -> T | None:
    try:
        encoded = _read_bounded_bytes(
            path,
            max_bytes=max_bytes,
            expected_bytes=expected_bytes,
            expected_sha256=expected_sha256,
            project_root=project_root,
        )
    except FileNotFoundError:
        return None
    try:
        return validate_json_bounded(model, encoded, max_depth=MAX_STORED_JSON_DEPTH)
    except (JsonDepthError, JsonEncodingError):
        raise KnowledgeStoredJsonError("stored knowledge artifact integrity check failed") from None


def _ensure_safe_artifact_directory(path: Path, *, project_root: Path) -> Path:
    root = project_root.resolve(strict=True)
    candidate = Path(os.path.abspath(path))
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise ValueError("persisted knowledge artifact escaped the project root") from error
    current = root
    for part in relative.parts:
        current /= part
        try:
            current.lstat()
        except FileNotFoundError:
            with suppress(FileExistsError):
                current.mkdir()
        _require_safe_artifact_path(
            current,
            project_root=root,
            must_exist=True,
            require_file=False,
        )
        if not current.is_dir():
            raise ValueError("persisted knowledge artifact parent is not a directory")
    return candidate


def _require_safe_artifact_path(
    path: Path,
    *,
    project_root: Path,
    must_exist: bool,
    require_file: bool = True,
) -> Path:
    return require_safe_project_artifact_path(
        path,
        project_root=project_root,
        must_exist=must_exist,
        require_file=require_file,
    )


def _canonical_sha256(value: object) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _channel_preprocessing(
    identity: EmbeddingRunIdentity, image_max_soft_tokens: int | None
) -> dict[str, object] | None:
    """The pixel pipeline the image vectors of this identity are built under (Qwen3-VL only).

    Other image families run their own processor with no pipeline this build vendors, so their
    channel digest keeps its earlier form.
    """

    if identity.family == MISTRAL_EMBEDDING_FAMILY:
        if identity.mistral_image is None or image_max_soft_tokens is not None:
            raise KnowledgeRuntimeConfigurationError("Mistral image channel identity is invalid")
        return identity.mistral_image.evidence()
    if identity.family != QWEN3_VL_EMBEDDING_FAMILY:
        return None
    if image_max_soft_tokens is None:
        raise KnowledgeRuntimeConfigurationError("Qwen3-VL image channel needs soft tokens")
    return qwen3_vl_image_preprocessing(image_max_soft_tokens)


async def _require_channel_preprocessing(
    images: object, identity: EmbeddingRunIdentity, image_max_soft_tokens: int | None
) -> dict[str, object] | None:
    """The preprocessing block to bind, after the service echoed exactly the same block.

    A Qwen3-VL service that does not echo the block, or echoes another pipeline version, grid
    factor or pixel bound, never feeds an index (reviews A F-5 and B B-6); other families
    return ``None`` and keep their digest.
    """

    expected = _channel_preprocessing(identity, image_max_soft_tokens)
    if expected is None:
        return None
    echo = getattr(images, "image_preprocessing", None)
    if echo is None or await echo() != expected:
        raise KnowledgeRuntimeConfigurationError(
            "the embedding service's image preprocessing or pixel bounds differ from "
            "knowledge.embedding.image_max_soft_tokens and this build"
        )
    return expected


def production_embedding_health_reason(embeddings: object) -> str | None:
    """The public 503 reason of an owned in-process embedding (QA round 2).

    Only a managed embedding owns a device and a GPU lease; an external provider is
    another service whose health this process does not own.
    """

    if isinstance(embeddings, _ManagedEmbeddingRuntime):
        return embeddings.health_reason()
    return None


__all__ = [
    "ConcreteKnowledgeProductionService",
    "ExternalEmbeddingClientFactory",
    "KnowledgeProductionPaths",
    "ProductionEmbeddingRuntime",
    "ProductionSecretLoader",
    "compose_production_embedding_runtime",
    "production_embedding_health_reason",
]
