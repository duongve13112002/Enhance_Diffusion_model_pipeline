"""Concrete knowledge index, retrieval and frozen-bundle production service."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from image_correction.embedding_families import QWEN3_EMBEDDING_FAMILY
from image_correction.gpu_lease import GPU_LEASE_CONFLICT_CODE, GPU_LEASE_CONFLICT_STATUS
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.knowledge_api import (
    BundleFreezeRequest,
    IndexStatus,
    KnowledgeApiError,
    RetrievalRequest,
    _run_owned_thread,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConflictPayload,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    ReviewState,
    canonical_json_bytes,
)
from image_correction.knowledge_index import (
    ActivatedKnowledgeIndex,
    IndexEmbeddingRequest,
    KnowledgeCandidateEvidence,
    KnowledgeRequirementEvaluator,
    PreparedKnowledgeIndex,
    RequirementApplicabilityContext,
    finalize_knowledge_index_build,
    prepare_knowledge_index_build,
)
from image_correction.knowledge_runtime import (
    ExternalEmbeddingEvidence,
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    load_external_embedding_capability_evidence,
    verify_external_embedding_capability_evidence,
)
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoredJsonError
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    managed_embedding_health_reason,
)
from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    EmbeddingRoleProbeEvidence,
)
from image_correction.qwen_embedding_backend import (
    TransformersQwenEmbeddingBackendFactory,
    format_qwen_embedding_query,
)
from image_correction.reference_bundles import (
    FrozenReferenceBundle,
    build_frozen_reference_bundle,
)
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalSettings,
    HybridRetrievalTimeoutError,
    RequirementRetrievalResult,
    RetrievalRecord,
    RetrievalSnapshot,
    RetrievalSnapshotDescriptor,
)
from image_correction.references import BindingDecision, ReferenceAsset
from image_correction.requirement_ledger import LedgerRequirement
from image_correction.resources import wait_non_abandonable_task
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.secrets import LoadedSecret

_STATE_VERSION: Literal["knowledge-production-state-v1"] = "knowledge-production-state-v1"
_SNAPSHOT_VERSION: Literal["knowledge-production-snapshot-v1"] = "knowledge-production-snapshot-v1"
_BUNDLE_OPERATION_VERSION: Literal["knowledge-bundle-operation-v1"] = (
    "knowledge-bundle-operation-v1"
)
_ACTIVE_POINTER_VERSION: Literal["knowledge-active-pointer-v1"] = "knowledge-active-pointer-v1"
_STATE_MAX_BYTES = 65_536
_ACTIVE_POINTER_MAX_BYTES = 32_768
_BUNDLE_OPERATION_MAX_BYTES = 16_384
_INDEX_DOCUMENT_PROTOCOL_LIMIT = 10_000
_SNAPSHOT_FILE_BASE_BYTES = 65_536
_SNAPSHOT_RECORD_METADATA_BYTES = 262_144
_SERIALIZED_FLOAT_MAX_BYTES = 32
_MILLISECONDS_PER_SECOND = 1_000


class ProductionEmbeddingRuntime(Protocol):
    """Provider-neutral async embedding boundary owned by the production service."""

    @property
    def supports_bounded_cancellation(self) -> bool: ...

    async def embed(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult: ...

    async def close(self) -> None: ...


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

    async def embed(
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
    ) -> EmbeddingBatchResult:
        try:
            return await self._service.embed(input_texts, input_kind=input_kind)
        except ManagedEmbeddingError as error:
            if error.code != GPU_LEASE_CONFLICT_CODE:
                raise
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
        role_qualified = isinstance(capability_evidence, EmbeddingRoleProbeEvidence)
        if settings.prompt_owner == "server" and not role_qualified:
            raise KnowledgeRuntimeConfigurationError(
                "server-owned embedding prompts need role-qualified capability evidence"
            )
        self._server_owned = role_qualified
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
        self, input_texts: Sequence[str], *, input_kind: Literal["query", "document"]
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
            client = await self._get_client()
            try:
                async with asyncio.timeout_at(deadline):
                    if server_owned:
                        return await client.embed(prepared, input_kind=input_kind)
                    return await client.embed(prepared)
            except TimeoutError:
                raise KnowledgeApiError(
                    504, "embedding_timeout", "Embedding request reached its deadline."
                ) from None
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
        if runtime.managed_embedding.family != QWEN3_EMBEDDING_FAMILY:
            # embeddinggemma2 needs transformers 5.19.0 from .venv-embedding-gemma2, which
            # the knowledge service's .venv cannot host (decision 160a). It runs only as
            # its own embed-serve, reached through the external provider.
            raise KnowledgeRuntimeConfigurationError(
                "the in-process managed embedding supports only qwen3_embedding; run "
                "embeddinggemma2 as embed-serve and reach it through openai_embeddings"
            )
        backend_factory = managed_backend_factory or TransformersQwenEmbeddingBackendFactory()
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

    contract_version: Literal["knowledge-production-snapshot-v1"] = _SNAPSHOT_VERSION
    descriptor: RetrievalSnapshotDescriptor
    records: tuple[RetrievalRecord, ...]
    evidence: Mapping[str, _PersistedEvidence]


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

    @classmethod
    def from_snapshot_path(cls, snapshot_path: Path) -> KnowledgeProductionPaths:
        name = snapshot_path.name
        return cls(
            state=snapshot_path.with_name(f".{name}.production-state.json"),
            active_manifest=snapshot_path.with_name(f".{name}.active-manifest.json"),
            bundles=snapshot_path.with_name(f".{name}.bundles"),
            bundle_operations=snapshot_path.with_name(f".{name}.bundle-operations"),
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
    ) -> None:
        self._store = store
        self._runtime = runtime
        self._embeddings = embeddings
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
        self._bundle_lock = asyncio.Lock()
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
        async with self._lock:
            return self._status()

    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        key_sha256 = _digest_text(idempotency_key)
        async with self._lock:
            if self._closed:
                raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")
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
            if self._state.state != "ready" or self._state.build_id != build_id:
                raise KnowledgeApiError(409, "index_build_not_ready", "Index build is not ready.")
            if expected_etag != self._status().etag:
                raise KnowledgeApiError(409, "index_etag_mismatch", "Index status changed.")
            candidate = self._load_candidate_snapshot()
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
            )
            self._write_state()
            return self._status()

    async def retrieve(self, request: RetrievalRequest) -> RequirementRetrievalResult:
        current = asyncio.current_task()
        async with self._lock:
            if self._closed:
                raise KnowledgeApiError(503, "production_service_closed", "Service is closed.")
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
        deadline = (
            time.monotonic()
            + self._runtime.api.public_request_timeout_ms / _MILLISECONDS_PER_SECOND
        )
        if active is None:
            raise KnowledgeApiError(409, "index_not_active", "No knowledge index is active.")
        requirement, context = _validated_retrieval_context(request)
        context = context.model_copy(update={"evaluated_at": self._now()})
        try:
            async with asyncio.timeout_at(deadline):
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
        retriever = HybridReferenceRetriever(self._runtime.retrieval, evaluator)
        retriever.activate(active.snapshot)
        try:
            result = await retriever.retrieve_async(
                requirement,
                embedding.vectors[0],
                deadline_monotonic=deadline,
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
        if not bundle_id.startswith("bundle-") or len(bundle_id) != 31:
            return None
        return self._read_owned_model(
            self._paths.bundles / f"{bundle_id}.json",
            FrozenReferenceBundle,
            max_bytes=self._bundle_file_max_bytes(),
        )

    async def _freeze_bundle_serialized(
        self,
        request: BundleFreezeRequest,
        *,
        actor_id: str,
        idempotency_key: str,
    ) -> FrozenReferenceBundle:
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
        request_sha256 = _canonical_sha256(
            {"actor_id": actor_id, "request": request.model_dump(mode="python")}
        )
        operation_path = self._bundle_operation_path(idempotency_key)
        existing_operation = self._read_owned_model(
            operation_path,
            _BundleOperation,
            max_bytes=_BUNDLE_OPERATION_MAX_BYTES,
        )
        if existing_operation is not None:
            if existing_operation.request_sha256 != request_sha256:
                raise KnowledgeApiError(
                    409, "idempotency_conflict", "Idempotency key was already used."
                )
            existing = await self.get_bundle(existing_operation.bundle_id)
            if existing is None:
                raise KnowledgeApiError(
                    500, "bundle_ledger_inconsistent", "Bundle operation is incomplete."
                )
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
        active = self._active
        if active is None or active.snapshot.descriptor.snapshot_id != recomputed.snapshot_id:
            raise KnowledgeApiError(
                409, "retrieval_result_changed", "The active trusted snapshot changed."
            )
        documents = {record.record_id: record for record in active.snapshot.records}
        selected_assets: list[ReferenceAsset] = []
        snapshot_assertions: list[Mapping[str, object]] = []
        for item in candidates:
            try:
                # The verified immutable document already contains full asset and assertion
                # metadata, keyed by the assertion identity the index joined.
                snapshot_document = loads_bounded(
                    documents[item.record_id].searchable_text, max_depth=MAX_STORED_JSON_DEPTH
                )
                asset = ReferenceAsset.model_validate(snapshot_document["asset"])
                snapshot_assertions.append(
                    {
                        entry["assertion"]["assertion_id"]: entry["assertion"]
                        for entry in snapshot_document["evidence"]
                    }
                )
            except (JsonDepthError, JsonEncodingError):
                raise KnowledgeApiError(
                    422, "evidence_not_current", "Selected evidence is not current."
                ) from None
            except (KeyError, ValueError, TypeError):
                raise KnowledgeApiError(
                    409, "evidence_not_current", "Selected evidence is not current."
                ) from None
            if (
                asset.asset_id != item.candidate.reference_asset_id
                or asset.version_id != item.candidate.reference_version_id
                or asset.sha256 != item.candidate.reference_sha256
            ):
                raise KnowledgeApiError(
                    409, "evidence_not_current", "Selected evidence is not current."
                )
            selected_assets.append(asset)
        current_records = await _run_owned_thread(
            self._store.list_current, self._runtime.api.record_scan_limit, require_complete=True
        )
        by_id = {record.record_id: record for record in current_records}
        touched_ids = {asset.asset_id for asset in selected_assets}
        for asset in selected_assets:
            touched_ids.update(asset.assertion_ids)
        for item in candidates:
            if item.candidate.source_assertion_id is not None:
                touched_ids.add(item.candidate.source_assertion_id)
            for gate in item.candidate.applicability_gates:
                touched_ids.update(gate.evidence_assertion_ids)
        if any(
            isinstance(record.payload, ConflictPayload)
            and record.lifecycle_state is KnowledgeLifecycleState.DRAFT
            and touched_ids.intersection(record.payload.member_record_ids)
            for record in current_records
        ):
            raise KnowledgeApiError(409, "open_conflict", "Selected evidence has an open conflict.")
        for asset, frozen_assertions in zip(selected_assets, snapshot_assertions, strict=True):
            head = by_id.get(asset.asset_id)
            if (
                head is None
                or not isinstance(head.payload, AssetPayload)
                or head.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
                or head.review.state is not ReviewState.APPROVED
                or head.payload.asset.version_id != asset.version_id
                or head.payload.asset.sha256 != asset.sha256
            ):
                raise KnowledgeApiError(
                    409, "evidence_not_current", "Selected evidence is not current."
                )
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
                    != frozen_assertions.get(assertion_id)
                ):
                    raise KnowledgeApiError(
                        409, "evidence_not_current", "Selected evidence is not current."
                    )
        selected_result = recomputed.model_copy(update={"candidates": candidates})
        try:
            bundle = build_frozen_reference_bundle(
                self._runtime.bundle,
                ledger,
                (selected_result,),
                evaluated_at=self._now(),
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
                cancellation_timeout = loop.time() > deadline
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
        except Exception:
            await self._settle_failed_build(
                build_id,
                candidate_database,
                candidate_manifest,
                "index_build_failed",
            )

    async def _build_candidate(
        self,
        build_id: str,
        candidate_database: Path,
        candidate_manifest: Path,
        settings: HybridRetrievalSettings,
    ) -> None:
        self._validate_owned_path_lineage(candidate_database)
        self._validate_owned_path_lineage(candidate_manifest)
        prepared = await _run_owned_index_stage(
            lambda: prepare_knowledge_index_build(
                self._store,
                settings,
                max_records=self._runtime.store_limits.max_read_records,
                evaluated_at=self._now(),
            )
        )
        vectors = await self._embed_document_chunks(prepared.embedding_request)
        built, database_size, manifest_size, manifest_sha256 = await _run_owned_index_stage(
            lambda: self._finalize_build_files(
                prepared,
                settings,
                vectors,
                candidate_database,
                candidate_manifest,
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
    ) -> tuple[ActivatedKnowledgeIndex, int, int, str]:
        built = finalize_knowledge_index_build(
            prepared,
            settings,
            vectors,
            requirement_context_resolver=None,
        )
        self._validate_owned_path_lineage(candidate_database)
        manifest_size, manifest_sha256 = self._write_snapshot_manifest(candidate_manifest, built)
        self._validate_owned_path_lineage(candidate_database)
        database_size = candidate_database.stat().st_size
        self._validate_owned_path_lineage(candidate_database)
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

    async def _embed_document_chunks(
        self, request: IndexEmbeddingRequest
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
                    result = await self._embeddings.embed(chunk, input_kind="document")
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
            "startedAt": state.started_at,
            "finishedAt": state.finished_at,
            "failureCode": state.failure_code,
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
                return None
            self._validate_candidate_path(pointer.manifest_path)
            self._validate_candidate_path(pointer.database_path)
            active = self._read_snapshot_manifest(
                pointer.manifest_path,
                pointer.database_path,
                database_size_bytes=pointer.database_size_bytes,
                manifest_size_bytes=pointer.manifest_size_bytes,
                manifest_sha256=pointer.manifest_sha256,
            )
            if active.snapshot.descriptor.snapshot_id != pointer.snapshot_id:
                raise ValueError("active pointer snapshot identity mismatch")
            return active
        except KnowledgeStoredJsonError:
            raise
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
    ) -> ActivatedKnowledgeIndex:
        persisted = self._read_owned_model(
            manifest_path,
            _PersistedSnapshot,
            max_bytes=self._snapshot_manifest_max_bytes(),
            expected_bytes=manifest_size_bytes,
            expected_sha256=manifest_sha256,
        )
        if persisted is None:
            raise FileNotFoundError(manifest_path)
        database_bytes = self._read_owned_bytes(
            database_path,
            max_bytes=self._snapshot_database_max_bytes(),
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
        return ActivatedKnowledgeIndex(snapshot=snapshot, retriever=retriever, evidence=evidence)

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
        if size is None or size > self._snapshot_database_max_bytes():
            raise KnowledgeApiError(
                409, "index_candidate_invalid", "Index candidate size is invalid."
            )
        return size

    def _required_candidate_manifest_size(self) -> int:
        size = self._state.candidate_manifest_size_bytes
        if size is None or size > self._snapshot_manifest_max_bytes():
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

    def _snapshot_database_max_bytes(self) -> int:
        record_limit = min(
            self._runtime.store_limits.max_read_records,
            _INDEX_DOCUMENT_PROTOCOL_LIMIT,
        )
        input_characters = self._embedding_max_input_characters()
        return _SNAPSHOT_FILE_BASE_BYTES + record_limit * (
            input_characters * 4
            + self._runtime.retrieval.dimensions * 8
            + _SNAPSHOT_RECORD_METADATA_BYTES
        )

    def _snapshot_manifest_max_bytes(self) -> int:
        record_limit = min(
            self._runtime.store_limits.max_read_records,
            _INDEX_DOCUMENT_PROTOCOL_LIMIT,
        )
        input_characters = self._embedding_max_input_characters()
        return _SNAPSHOT_FILE_BASE_BYTES + record_limit * (
            input_characters * 4
            + self._runtime.retrieval.dimensions * _SERIALIZED_FLOAT_MAX_BYTES
            + _SNAPSHOT_RECORD_METADATA_BYTES
        )

    def _bundle_file_max_bytes(self) -> int:
        entry_limit = min(
            self._runtime.bundle.max_entries,
            self._runtime.bundle.max_entries_per_requirement,
        )
        return _SNAPSHOT_FILE_BASE_BYTES + entry_limit * (
            self._embedding_max_input_characters() * 4 + _SNAPSHOT_RECORD_METADATA_BYTES
        )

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
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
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
    directories = (
        runtime.retrieval.snapshot_path.parent,
        paths.bundles,
        paths.bundle_operations,
    )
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
