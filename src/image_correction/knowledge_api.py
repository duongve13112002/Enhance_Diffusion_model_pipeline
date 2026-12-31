"""Bounded same-origin curator API for immutable Sprint 6 knowledge records."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Annotated, Literal, Protocol, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    model_validator,
)
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.concept_catalog import CatalogueCoverage
from image_correction.concept_model_pool import ConceptModelPool
from image_correction.concept_pool_contracts import (
    CONTRACT_VERSION_UNSUPPORTED,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolContractMismatchError,
    canonical_pool_response_bytes,
)
from image_correction.concept_retrieval_contracts import (
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    canonical_response_bytes,
)
from image_correction.config import KnowledgeApiSettings
from image_correction.contracts import RegistryId
from image_correction.curator_retrieval import (
    CuratorFreezeRequest,
    CuratorRetrievalRequest,
    CuratorRetrievalResult,
    unique_json_object,
)
from image_correction.gpu_lease import GpuLeaseManager
from image_correction.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.knowledge_auto_bundles import (
    GENERATION_PRINCIPAL_ID,
    SERVICE_PRINCIPAL_ID,
    AutoBundleBlob,
    AutoBundleError,
    AutoBundleRequest,
    AutoReferenceBundle,
    canonical_bundle_response_bytes,
)
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    AssetRegionPayload,
    ConceptPayload,
    ConflictPayload,
    ConflictResolution,
    EdgePayload,
    KnowledgeContractError,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    NormalizedRegionBox,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
    validate_hierarchy_acyclic,
    validate_knowledge_links,
    validate_revision_chains,
)
from image_correction.knowledge_import import (
    KnowledgeImportError,
    KnowledgeImportLimits,
    ValidatedKnowledgeImport,
)
from image_correction.knowledge_index import RequirementApplicabilityContext
from image_correction.knowledge_service_identity import (
    AUTO_BUNDLE_ROUTE_PREFIX,
    CONCEPT_POOL_ROUTE,
    CONCEPT_RETRIEVAL_ROUTE,
    SCOPE_BLOBS_READ,
    SCOPE_CONCEPTS_POOL,
    SCOPE_CONCEPTS_RETRIEVE,
    SCOPE_CREATE,
    SCOPE_READ,
    SERVICE_PRINCIPAL_STATE_KEY,
    SERVICE_SCOPES_STATE_KEY,
)
from image_correction.knowledge_store import (
    KnowledgeActiveGraphInvalidError,
    KnowledgeConflictError,
    KnowledgeLoserReferencedError,
    KnowledgeStore,
    KnowledgeStoredJsonError,
    KnowledgeStoreError,
    KnowledgeStoreLimitError,
)
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_retrieval import RequirementRetrievalResult
from image_correction.references import (
    AssertionStatus,
    ReferenceAssertion,
    ReferenceRole,
    RightsPolicy,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.service_cold_start import LoadReading, combine_loads
from image_correction.service_drain import DrainHooks, StartupInterruptedError
from image_correction.service_signal_front import (
    ActiveRequests,
    SignalContext,
    SignalCounters,
    close_service,
    is_signal_request,
    with_signal_front,
)
from image_correction.sqlite_driver import SqliteSetupError

_LOGGER = logging.getLogger(__name__)
_API_PREFIX = "/knowledge-v1"
_CURATOR_MAPPING_VERSION = "curator-mapping-v1"
_RECORD_RESOURCE_VERSION = "curator-record-resource-v1"
_MIN_PAGE_SIZE = 1
_REGISTRY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_REGISTRY_RE = re.compile(_REGISTRY_PATTERN)


class ConceptRetrievalPort(Protocol):
    """The concept-retrieval service the optional route serves (R3-CONCEPT-WIRING)."""

    async def start(self) -> None: ...

    async def retrieve(self, request: ConceptRetrievalRequest) -> ConceptRetrievalResponse: ...

    async def close(self) -> None: ...


class ConceptPoolPort(Protocol):
    """The concept-pool service the optional route serves (R3-ROUTE-A W1)."""

    async def start(self) -> None: ...

    async def pool(self, request: ConceptPoolRequest, principal_id: str) -> ConceptPoolResponse: ...

    async def close(self) -> None: ...


class KnowledgeApiError(RuntimeError):
    """A safe, structured API failure that may be returned to the curator."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: Mapping[str, int] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        # Integer diagnostics only (measured and bound byte counts); never free text.
        self.details = None if details is None else dict(details)


class _RequestTooLargeError(RuntimeError):
    pass


class _ResponseTooLargeError(RuntimeError):
    pass


async def _drain_task_nonabandoning[T](task: asyncio.Task[T]) -> bool:
    """Wait for owned work to finish despite repeated caller cancellation."""

    caller_cancelled = False
    current = asyncio.current_task()
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            caller_cancelled = True
            if current is not None and current.cancelling():
                current.uncancel()
        except Exception:
            break
    with suppress(asyncio.CancelledError, Exception):
        task.result()
    return caller_cancelled


async def _run_owned_thread[**P, R](
    function: Callable[P, R],
    *args: P.args,
    **kwargs: P.kwargs,
) -> R:
    """Run bounded thread work without detaching it when its request is cancelled."""

    worker = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        await _drain_task_nonabandoning(worker)
        raise


class StrictApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class RuntimeFeatures(StrictApiModel):
    asset_regions: StrictBool = Field(alias="assetRegions")
    conflicts: StrictBool
    index: StrictBool
    retrieval: StrictBool
    bundles: StrictBool
    audit_history: StrictBool = Field(alias="auditHistory")

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        populate_by_name=True,
    )


class KnowledgePublicRuntimeConfig(StrictApiModel):
    """Explicit public browser settings; this model intentionally has no secret fields."""

    schema_version: Literal["curator-runtime-v1"] = Field(alias="schemaVersion")
    api_base_path: Literal["/knowledge-v1"] = Field(alias="apiBasePath")
    gateway_required: StrictBool = Field(alias="gatewayRequired")
    max_payload_bytes: StrictInt = Field(alias="maxPayloadBytes", ge=1)
    request_timeout_ms: StrictInt = Field(alias="requestTimeoutMs", ge=1)
    page_size: StrictInt = Field(alias="pageSize", ge=1)
    retrieval_default_limit: StrictInt = Field(alias="retrievalDefaultLimit", ge=1)
    retrieval_max_limit: StrictInt = Field(alias="retrievalMaxLimit", ge=1)
    features: RuntimeFeatures

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        populate_by_name=True,
    )


@dataclass(frozen=True, slots=True)
class GatewayPrincipal:
    """Identity asserted by a trusted in-process gateway integration."""

    actor_id: str

    def __post_init__(self) -> None:
        if _REGISTRY_RE.fullmatch(self.actor_id) is None:
            raise ValueError("gateway actor identity must be a valid registry identity")


@dataclass(frozen=True, slots=True)
class GatewayAuthContext:
    """Request metadata that excludes user-controlled HTTP headers."""

    state: Mapping[str, object]
    client_host: str | None


class TrustedGatewayAuthorizer(Protocol):
    async def authorize(self, context: GatewayAuthContext) -> GatewayPrincipal | None:
        """Return only identity proven by the trusted gateway integration."""


# Protocol-bound build diagnostics. Raw backend text never crosses this boundary.
INDEX_BUILD_FAILURE_CODES = frozenset(
    {
        "index_build_failed",
        "index_build_timeout",
        "index_build_cancelled",
        "index_build_interrupted",
        "index_build_multiple_failures",
        "index_projection_invalid",
        "store_transfer_reader_policy_stale",
        "store_transfer_reader_off_or_missing",
        "store_transfer_max_calls_exhausted",
        "store_transfer_max_envelope_bytes_exhausted",
        "store_transfer_phrase_invalid",
        "store_transfer_reader_deadline",
        "store_transfer_reader_identity_mismatch",
        "store_transfer_reader_provider_mismatch",
        "store_transfer_reader_reply_invalid",
        "store_transfer_reader_unavailable",
        "store_transfer_window_missing",
        "store_transfer_window_unreadable",
        "store_transfer_window_spent",
        "store_transfer_window_raise_pending",
        "model_text_reader_binding_invalid",
        "model_text_reader_calls_exhausted",
        "model_text_reader_cancelled",
        "model_text_reader_deadline",
        "model_text_reader_envelope_unconfigured",
        "model_text_reader_failed",
        "model_text_reader_inactive",
        "model_text_reader_job_binding_changed",
        "model_text_reader_job_unbound",
        "model_text_reader_payload_oversized",
        "model_text_reader_policy_changed",
        "model_text_reader_provider_mismatch",
        "model_text_reader_replay_refused",
        "model_text_reader_reply_binding_mismatch",
        "model_text_reader_reply_invalid",
        "model_text_reader_reply_oversized",
        "model_text_reader_reply_unbound",
        "model_text_reader_unavailable",
        "reader_cloud_not_allowed",
        "reader_request_unbound",
        "reader_reply_missing",
        "audit_cancelled",
        "audit_budget_exhausted",
        "audit_deadline_exceeded",
        "audit_safety_blocked",
        "audit_provider_failure",
        "audit_slot_refused",
        "audit_ledger_refused",
        "audit_setup_refused",
        "audit_internal_error",
        "audit_job_not_admitted",
        "audit_cloud_not_allowed",
        "audit_call_kind_invalid",
        "audit_reply_unstorable",
        "audit_reply_response_invalid",
        "audit_reply_response_too_large",
        "audit_reply_response_unavailable",
        "audit_reply_truncated",
        "audit_reply_stop_reason_unexpected",
        "audit_reply_content_blocks_invalid",
        "audit_reply_text_block_invalid",
        "audit_reply_credential_in_reply",
        "audit_reply_http200_unreadable",
        "audit_reply_reasoning_unexpected",
        "model_mismatch",
        "response_validation_failed",
        "response_schema_required",
        "deadline_exceeded",
        "request_budget_mismatch",
        "endpoint_unavailable",
        "endpoint_http_error",
        "invalid_response",
        "service_unavailable",
        "invalid_completion",
        "response_too_large",
        "runtime_response_mismatch",
        "truncated_response",
        "unexpected_reasoning_output",
        "unsupported_finish_state",
        "evidence_write_failed",
        "embedding_batch_size_invalid",
        "embedding_client_closed",
        "embedding_closed",
        "embedding_count_mismatch",
        "embedding_dimension_mismatch",
        "embedding_extension_forbidden",
        "embedding_identity_mismatch",
        "embedding_identity_unavailable",
        "embedding_image_unsupported",
        "embedding_index_mismatch",
        "embedding_input_invalid",
        "embedding_input_kind_required",
        "embedding_input_too_large",
        "embedding_model_mismatch",
        "embedding_overloaded",
        "embedding_probe_policy_mismatch",
        "embedding_request_failed",
        "embedding_response_invalid",
        "embedding_response_too_large",
        "embedding_result_incomplete",
        "embedding_role_not_acknowledged",
        "embedding_role_not_processed",
        "embedding_timeout",
        "embedding_unavailable",
        "embedding_vector_invalid",
        "embedding_vector_non_finite",
        "managed_embedding_backend_unavailable",
        "managed_embedding_cleanup_failed",
        "managed_embedding_closed",
        "managed_embedding_failed",
        "managed_embedding_overloaded",
        "managed_embedding_timeout",
        "managed_embedding_cancelled",
        "managed_embedding_invalid_input",
        "managed_embedding_invalid_response",
        "managed_embedding_modality_unsupported",
        "gpu_lease_conflict",
        "gpu_lease_failed",
        "gpu_lease_stranded",
        "gpu_lease_timeout",
    }
)


@dataclass(frozen=True, slots=True)
class ReaderBudgetTransition:
    """A one-operation pin for raising the Reader 2 build-call ceiling in place."""

    snapshot_id: str
    previous_max_calls: int

    @classmethod
    def parse(cls, value: str) -> ReaderBudgetTransition:
        snapshot_id, separator, cap = value.partition(":")
        if not separator or not re.fullmatch(r"snapshot-[a-f0-9]{24}", snapshot_id):
            raise ValueError("expected snapshot ID and previous call limit")
        if not re.fullmatch(r"[1-9][0-9]*", cap):
            raise ValueError("expected a positive previous call limit")
        return cls(snapshot_id, int(cap))


class IndexStatus(StrictApiModel):
    build_id: str | None = Field(alias="buildId")
    state: Literal["idle", "building", "ready", "failed"]
    active_revision: str | None = Field(alias="activeRevision")
    candidate_revision: str | None = Field(alias="candidateRevision")
    indexed_records: StrictInt = Field(alias="indexedRecords", ge=0)
    # Assets left out because their rights class does not permit text indexing.
    skipped_rights_class: StrictInt = Field(alias="skippedRightsClass", ge=0)
    started_at: datetime | None = Field(alias="startedAt")
    finished_at: datetime | None = Field(alias="finishedAt")
    failure_code: str | None = Field(alias="failureCode")
    etag: str
    catalogue_coverage: CatalogueCoverage | None = Field(
        default=None, alias="catalogueCoverage", exclude_if=lambda coverage: coverage is None
    )

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        populate_by_name=True,
    )


class RetrievalRequest(CuratorRetrievalRequest):
    """Trusted production input. Public Curator parsing uses CuratorRetrievalRequest."""

    ledger: RequirementLedger | None = None
    applicability_context: RequirementApplicabilityContext | None = Field(
        default=None, alias="applicabilityContext"
    )

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        populate_by_name=True,
    )


class BundleFreezeRequest(StrictApiModel):
    mapping_version: Literal["curator-mapping-v1"]
    retrieval_result: RequirementRetrievalResult
    selected_record_ids: tuple[str, ...] = Field(min_length=1)
    retrieval_request: RetrievalRequest | None = None
    ledger: RequirementLedger | None = None


class KnowledgeProductionService(Protocol):
    """Production-owned index, retrieval and bundle operations used by this adapter."""

    async def get_index_status(self) -> IndexStatus:
        """Return durable index state without starting model work."""

    async def start_index_build(self, *, actor_id: str, idempotency_key: str) -> IndexStatus:
        """Start or replay one durable index build."""

    async def activate_index(
        self, *, build_id: str, actor_id: str, expected_etag: str
    ) -> IndexStatus:
        """Atomically activate one completed index build."""

    async def retrieve_for_curator(
        self, request: CuratorRetrievalRequest, *, actor_id: str
    ) -> CuratorRetrievalResult:
        """Run bounded retrieval under the authenticated curator's reviewed grant."""

    async def freeze_for_curator(
        self,
        request: CuratorFreezeRequest,
        *,
        actor_id: str,
        idempotency_key: str,
    ) -> FrozenReferenceBundle:
        """Freeze a reviewed bundle through the production ledger service."""

    async def get_curator_bundle(
        self, bundle_id: str, *, actor_id: str
    ) -> FrozenReferenceBundle | None:
        """Load and integrity-check a durable bundle owned by this curator."""

    async def close(self) -> None:
        """Drain owned embedding/build work and release provider resources."""


class KnowledgeAutoBundleService(Protocol):
    """Automatic multi-keyword bundles for the scoped service principal (R3-A2)."""

    async def freeze_auto_bundle(
        self,
        request: AutoBundleRequest,
        *,
        principal_id: str,
    ) -> AutoReferenceBundle:
        """Resolve every keyword against one pinned snapshot and freeze one bundle."""

    async def get_auto_bundle(
        self, bundle_id: str, *, principal_id: str
    ) -> AutoReferenceBundle | None:
        """Return the bundle only to the principal that owns it."""

    async def read_auto_bundle_blob(
        self,
        bundle_id: str,
        blob_id: str,
        *,
        principal_id: str,
    ) -> tuple[bytes, AutoBundleBlob]:
        """Return one re-validated member blob of an owned, unexpired bundle."""


class RecordUpdateBody(StrictApiModel):
    mapping_version: Literal["curator-mapping-v1"]
    payload: KnowledgePayload


class ImportBody(StrictApiModel):
    content: str = Field(min_length=1)


class ReviewDecisionBody(StrictApiModel):
    state: Literal["approved", "rejected"]
    # Text width: ``public_max_payload_bytes``, checked in the route before any write.
    reason: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def require_rejection_reason(self) -> ReviewDecisionBody:
        if self.state == "rejected" and self.reason is None:
            raise ValueError("a rejected review requires a reason")
        return self


class RightsUpdateBody(StrictApiModel):
    mapping_version: Literal["curator-mapping-v1"]
    kind: Literal["rights_policy"]
    rights_policy: RightsPolicy


class RegionCreateBody(StrictApiModel):
    mapping_version: Literal["curator-mapping-v1"]
    label: str = Field(min_length=1)
    role: ReferenceRole
    geometry: NormalizedRegionBox
    # The link count is ``curation_limits.max_region_links`` (checked in the create route).
    assertion_ids: tuple[RegistryId, ...] = ()
    concept_ids: tuple[RegistryId, ...] = ()


class ConflictCreateBody(StrictApiModel):
    mapping_version: Literal["curator-mapping-v1"]
    conflict_type: Literal[
        "version", "identity", "jurisdiction", "context", "negation", "provenance", "rights"
    ]
    # Member count, summary width and payload size are the ``curation_limits`` profile values
    # (``_check_conflict_limits``); the body keeps only the two-member floor.
    member_record_ids: tuple[RegistryId, ...] = Field(min_length=2)
    member_version_ids: dict[RegistryId, RegistryId] = Field(min_length=2)
    summary: str = Field(min_length=1)


class SupersessionBody(StrictApiModel):
    superseding_record_id: str = Field(alias="supersedingRecordId", min_length=1, max_length=128)
    reason: str = Field(min_length=1)

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        populate_by_name=True,
    )


class ConflictDismissalBody(StrictApiModel):
    reason: str = Field(min_length=1)


class JsonlContentValidator:
    """Validate bounded JSONL request content into the store's immutable import type."""

    def __init__(self, limits: KnowledgeImportLimits) -> None:
        self._limits = limits

    def validate(self, content: str) -> ValidatedKnowledgeImport:
        encoded = content.encode("utf-8")
        if not encoded or len(encoded) > self._limits.max_jsonl_bytes:
            raise KnowledgeImportError("knowledge JSONL violates the configured byte bound")
        lines = encoded.splitlines(keepends=True)
        records: list[KnowledgeRecord] = []
        digest = hashlib.sha256()
        for line_number, raw_line in enumerate(lines, start=1):
            digest.update(raw_line)
            if len(raw_line) > self._limits.max_line_bytes:
                raise KnowledgeImportError("knowledge JSONL line exceeds the configured bound")
            if len(records) >= self._limits.max_records:
                raise KnowledgeImportError("knowledge JSONL exceeds the configured record bound")
            if not raw_line.strip():
                raise KnowledgeImportError("knowledge JSONL may not contain blank lines")
            try:
                records.append(
                    validate_json_bounded(
                        KnowledgeRecord, raw_line, max_depth=MAX_STORED_JSON_DEPTH
                    )
                )
            except ValueError as error:
                raise KnowledgeImportError(
                    f"knowledge JSONL record {line_number} is invalid"
                ) from error
        if not records:
            raise KnowledgeImportError("knowledge JSONL must contain at least one record")
        if any(
            record.lifecycle_state is not KnowledgeLifecycleState.DRAFT
            or record.review.state is not ReviewState.DRAFT
            for record in records
        ):
            raise KnowledgeImportError(
                "public imports require draft lifecycle and draft review state"
            )
        if any(isinstance(record.payload, AssetPayload) for record in records):
            raise KnowledgeImportError(
                "asset records require the project-local ZIP import workflow"
            )
        if any(
            isinstance(record.payload, (AssetRegionPayload, ConflictPayload)) for record in records
        ):
            raise KnowledgeImportError("curation records require the dedicated curator routes")
        try:
            validate_revision_chains(records)
            current = _current_revisions(records)
            validate_hierarchy_acyclic(current)
            validate_knowledge_links(current)
        except KnowledgeContractError as error:
            raise KnowledgeImportError(str(error)) from error
        return ValidatedKnowledgeImport(
            records=tuple(records),
            assets=MappingProxyType({}),
            jsonl_sha256=digest.hexdigest(),
            archive_sha256=None,
        )


class _KnowledgeBoundaryMiddleware:
    """Bound request, response, concurrency and elapsed work before public transport."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: KnowledgeApiSettings,
        load: ActiveRequests | None = None,
        index_maintenance: Callable[[], bool] | None = None,
    ) -> None:
        self._app = app
        self._settings = settings
        self._index_maintenance = index_maintenance
        # The one count of admitted requests: this boundary writes it, the signal source reads it.
        self._load = ActiveRequests() if load is None else load
        self._active_lock = asyncio.Lock()
        self._draining: set[asyncio.Task[None]] = set()
        self._requests: set[asyncio.Task[None]] = set()
        self._shutting_down = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._run_lifespan(scope, receive, send)
            return
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = uuid4().hex
        if (
            self._index_maintenance is not None
            and self._index_maintenance()
            and _uses_serving_index(scope["path"])
        ):
            await _send_error(
                send, 503, "index_maintenance", "Knowledge index maintenance is active.", request_id
            )
            return
        if _content_length(scope) > self._settings.max_request_bytes:
            await _send_error(
                send, 413, "request_too_large", "Request payload is too large.", request_id
            )
            return
        # Signal routes report saturation and shutdown, so they never count against the cap
        # and are answered while the service is shutting down.
        counted = not is_signal_request(scope)
        async with self._active_lock:
            if counted and self._shutting_down:
                await _send_error(
                    send,
                    503,
                    "service_shutting_down",
                    "Knowledge service is shutting down.",
                    request_id,
                )
                return
            if counted and self._load.count >= self._settings.max_concurrent_requests:
                await _send_error(
                    send,
                    503,
                    "service_busy",
                    "Knowledge service capacity is exhausted.",
                    request_id,
                )
                return
            if counted:
                self._load.count += 1
        discard_response = asyncio.Event()
        task = asyncio.create_task(self._serve(scope, receive, send, request_id, discard_response))
        self._requests.add(task)
        task.add_done_callback(self._requests.discard)
        release_capacity = counted
        try:
            await asyncio.wait_for(
                asyncio.shield(task),
                timeout=self._settings.request_timeout_seconds,
            )
        except TimeoutError:
            discard_response.set()
            # The drain owns the slot (if one was taken) before the first await, so a failed
            # send cannot free it while the request still runs.
            release_capacity = False
            drain = asyncio.create_task(self._drain_timed_out_request(task, release=counted))
            self._draining.add(drain)
            drain.add_done_callback(self._draining.discard)
            await _send_error(
                send,
                504,
                "request_timeout",
                "Knowledge service request exceeded its deadline.",
                request_id,
            )
        except _RequestTooLargeError:
            await _send_error(
                send, 413, "request_too_large", "Request payload is too large.", request_id
            )
        except _ResponseTooLargeError:
            await _send_error(
                send,
                502,
                "response_too_large",
                "Knowledge service response exceeded its configured limit.",
                request_id,
            )
        except asyncio.CancelledError:
            # The shield keeps the work task alive when only the caller is cancelled, so the
            # slot is held until the task has really stopped (never abandoned, as in a drain).
            task.cancel()
            await _drain_task_nonabandoning(task)
            raise
        finally:
            if release_capacity:
                self._release_capacity()

    async def _drain_timed_out_request(self, task: asyncio.Task[None], *, release: bool) -> None:
        caller_cancelled = False
        try:
            try:
                await asyncio.wait_for(
                    asyncio.shield(task),
                    timeout=self._settings.cleanup_timeout_seconds,
                )
            except TimeoutError:
                task.cancel()
                caller_cancelled = await _drain_task_nonabandoning(task)
            except asyncio.CancelledError:
                if not task.done():
                    task.cancel()
                    caller_cancelled = True
                    current = asyncio.current_task()
                    if current is not None and current.cancelling():
                        current.uncancel()
                    caller_cancelled = await _drain_task_nonabandoning(task) or caller_cancelled
        except Exception:
            pass
        finally:
            if release:
                self._release_capacity()
        if caller_cancelled:
            raise asyncio.CancelledError

    async def _run_lifespan(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def drain_before_shutdown(message: Message) -> None:
            if message["type"] in {
                "lifespan.shutdown.complete",
                "lifespan.shutdown.failed",
            }:
                caller_cancelled = await self._shutdown_owned_requests()
                if caller_cancelled:
                    raise asyncio.CancelledError
            await send(message)

        await self._app(scope, receive, drain_before_shutdown)

    async def _shutdown_owned_requests(self) -> bool:
        async with self._active_lock:
            self._shutting_down = True
            self._load.closing = True
        requests = tuple(self._requests)
        for task in requests:
            task.cancel()
        caller_cancelled = False
        for task in requests:
            caller_cancelled = await _drain_task_nonabandoning(task) or caller_cancelled
        drains = tuple(self._draining)
        for task in drains:
            caller_cancelled = await _drain_task_nonabandoning(task) or caller_cancelled
        return caller_cancelled

    def _release_capacity(self) -> None:
        # Synchronous on purpose: the loop is single-threaded and no await separates the check
        # from the increment, so no lock is needed, and a lock wait in a ``finally`` could be
        # cancelled away, leaking the slot.
        self._load.count -= 1

    async def _serve(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        request_id: str,
        discard_response: asyncio.Event,
    ) -> None:
        request_messages = await _read_request_messages(receive, self._settings.max_request_bytes)
        request_index = 0

        async def replay_receive() -> Message:
            nonlocal request_index
            if request_index < len(request_messages):
                message = request_messages[request_index]
                request_index += 1
                return message
            return {"type": "http.disconnect"}

        response_messages: list[Message] = []
        response_bytes = 0

        async def capture_send(message: Message) -> None:
            nonlocal response_bytes
            if message["type"] == "http.response.body":
                response_bytes += len(message.get("body", b""))
                if response_bytes > self._settings.max_response_bytes:
                    raise _ResponseTooLargeError
            response_messages.append(message)

        state = cast(dict[str, object], scope.setdefault("state", {}))
        state["knowledge_request_id"] = request_id
        await self._app(scope, replay_receive, capture_send)
        if discard_response.is_set():
            return
        for message in response_messages:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)


class _KnowledgeSignals:
    """The knowledge service's counters for ``service-signals/1`` (no queue, one SQLite store)."""

    def __init__(
        self,
        active: ActiveRequests,
        settings: KnowledgeApiSettings,
        health_reason: Callable[[], str | None],
        pools: tuple[ConceptModelPool, ...] = (),
    ) -> None:
        self._active = active
        self._settings = settings
        self._health_reason = health_reason
        self._pools = pools

    def health_failure(self) -> str | None:
        reason = self._health_reason()
        if reason is not None:
            return reason
        for pool in self._pools:
            reason = pool.lifecycle().fault_code
            if reason is not None:
                return reason
        return None

    def released(self) -> bool:
        return (
            self._active.count == 0
            and self._health_reason() is None
            and all(pool.lifecycle().released for pool in self._pools)
        )

    def counters(self) -> SignalCounters:
        pools = tuple(pool.lifecycle() for pool in self._pools)
        reason = self._health_reason() or next(
            (pool.fault_code for pool in pools if pool.fault_code is not None), None
        )
        state: Literal["serving", "draining", "failed"] = "serving"
        if reason is not None:
            state = "failed"
        elif self._active.closing:
            state = "draining"
        load = combine_loads(
            (timing for pool in pools for timing in pool.load_timings), scope="model_load"
        )
        if load is None and pools:
            # The count is observed from startup. The duration needs a completed load.
            load = LoadReading(0, None, "model_load")
        return SignalCounters(
            state=state,
            requests_limit=self._settings.max_concurrent_requests,
            requests_active=self._active.count,
            queue_limit=0,
            queue_depth=0,
            slots_total=self._settings.max_concurrent_requests,
            slots_busy=self._active.count,
            loaded=any(pool.loaded for pool in pools),
            unit="requests",
            loading=any(pool.loading for pool in pools),
            stranded=any(pool.stranded for pool in pools),
            fault_code=reason,
            load=load,
        )


def _uses_serving_index(path: str) -> bool:
    return any(
        path == route or path.startswith(f"{route}/")
        for route in (
            f"{_API_PREFIX}/retrieval",
            f"{_API_PREFIX}/bundles",
            AUTO_BUNDLE_ROUTE_PREFIX,
            CONCEPT_POOL_ROUTE,
            CONCEPT_RETRIEVAL_ROUTE,
        )
    )


def create_knowledge_app(
    *,
    store: KnowledgeStore,
    import_limits: KnowledgeImportLimits,
    api_settings: KnowledgeApiSettings,
    public_runtime: KnowledgePublicRuntimeConfig,
    record_scan_limit: int,
    authorizer: TrustedGatewayAuthorizer | None,
    production_service: KnowledgeProductionService | None = None,
    lease_declaration: GpuLeaseManager | None = None,
    health_reason: Callable[[], str | None] = lambda: None,
    catalogue_health: Callable[[], Awaitable[CatalogueCoverage | None]] | None = None,
    index_maintenance: Callable[[], bool] | None = None,
    auto_bundle_service: KnowledgeAutoBundleService | None = None,
    concept_retrieval_service: ConceptRetrievalPort | None = None,
    concept_pool_service: ConceptPoolPort | None = None,
    startup_priming: Callable[[], Awaitable[None]] | None = None,
    signals: SignalContext | None = None,
) -> FastAPI:
    """Compose the bounded API without loading models, networks or credentials.

    ``startup_priming`` (KNOWPRIME) runs once in the app's own startup, before any catalogue
    build asks for the GPU and before ``/health`` can answer; its failure aborts the start.

    ``signals`` (from the loaded profile) adds the ``service-signals/1`` routes; the
    production composition always passes it.

    ``health_reason`` reports why an owned in-process resource makes the process
    unhealthy (``gpu_lease_stranded`` or ``backend_cleanup_failed``); ``None`` is live.
    ``auto_bundle_service`` adds the service-principal routes (R3-A2); they are absent
    when it is None, and they accept only requests the service identity middleware
    marked. ``concept_retrieval_service`` adds the concept-retrieval route on the same terms
    and is started and closed with the app; so does ``concept_pool_service`` for the
    concept-pool route.
    """

    if record_scan_limit < public_runtime.page_size:
        raise ValueError("record scan limit must cover the public page size")
    if record_scan_limit <= 0:
        raise ValueError("record scan limit must be positive")
    if public_runtime.gateway_required != api_settings.trusted_gateway_required:
        raise ValueError("public gateway disclosure must match the backend requirement")
    if public_runtime.api_base_path != _API_PREFIX:
        raise ValueError("public API path does not match the knowledge-v1 routes")
    if public_runtime.max_payload_bytes > min(
        api_settings.max_request_bytes, api_settings.max_response_bytes
    ):
        raise ValueError("public payload limit exceeds the server transport boundary")
    if (
        public_runtime.features.asset_regions != api_settings.enable_asset_regions
        or public_runtime.features.conflicts != api_settings.enable_conflicts
    ):
        raise ValueError("public curation features must match API capability configuration")
    production_enabled = production_service is not None
    if any(
        feature is not production_enabled
        for feature in (
            public_runtime.features.index,
            public_runtime.features.retrieval,
            public_runtime.features.bundles,
        )
    ):
        raise ValueError("public production features must match production service availability")
    if public_runtime.features.audit_history is not api_settings.enable_audit_history:
        raise ValueError("public audit feature must match API capability configuration")
    if auto_bundle_service is not None and production_service is None:
        raise ValueError("automatic bundles require the production knowledge service")
    if concept_retrieval_service is not None and production_service is None:
        raise ValueError("concept retrieval requires the production knowledge service")
    if concept_pool_service is not None and production_service is None:
        raise ValueError("the concept pool requires the production knowledge service")

    content_validator = JsonlContentValidator(import_limits)
    curation_lock = asyncio.Lock()
    limits = api_settings.curation_limits

    async def close_services() -> None:
        try:
            # The concept services read the production embedding runtime, so they close first;
            # the pool first, because it may share the retrieval service's model lender.
            try:
                if concept_pool_service is not None:
                    await concept_pool_service.close()
            finally:
                if concept_retrieval_service is not None:
                    await concept_retrieval_service.close()
        finally:
            try:
                if production_service is not None:
                    close = getattr(production_service, "close", None)
                    if close is not None:
                        await close()
            finally:
                if lease_declaration is not None:
                    lease_declaration.retract_protocol()

    async def run_startup_priming(prime: Callable[[], Awaitable[None]]) -> None:
        # The same start-up rule as the embedding self-test (R3-EMBED-PRIME): a stop request
        # cancels it before the listener binds, and a failure has no lazy fallback.
        drain = None if front is None else front.drain
        try:
            if drain is None:
                await prime()
            else:
                await drain.run_startup(prime())
        except StartupInterruptedError:
            _LOGGER.warning("knowledge start-up self-test cancelled by a stop request")
            raise
        except Exception as error:
            code = getattr(error, "code", type(error).__name__)
            _LOGGER.error(
                "knowledge start-up self-test failed (%s); no lazy fallback is used", code
            )
            raise

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            if lease_declaration is not None:
                lease_declaration.publish_protocol()
            for pool in pools:
                pool.start()
            if startup_priming is not None:
                await run_startup_priming(startup_priming)
            if concept_retrieval_service is not None:
                await concept_retrieval_service.start()
            if concept_pool_service is not None:
                await concept_pool_service.start()
            yield
        finally:
            await close_service(front, close_services)

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Knowledge Curator API",
        version="knowledge-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(api_settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "If-Match", "Idempotency-Key"],
        expose_headers=["ETag", "X-Request-ID"],
    )
    active = ActiveRequests()
    app.add_middleware(
        _KnowledgeBoundaryMiddleware,
        settings=api_settings,
        load=active,
        index_maintenance=index_maintenance,
    )
    pools = tuple(
        dict.fromkeys(
            pool
            for service in (concept_retrieval_service, concept_pool_service)
            if isinstance(pool := getattr(service, "model_pool", None), ConceptModelPool)
        )
    )
    source = _KnowledgeSignals(active, api_settings, health_reason, pools)
    front = None if signals is None else signals.front("knowledge-curator", source)
    if front is not None:
        with_signal_front(
            app,
            front,
            drain=DrainHooks(
                close=close_services,
                release_proof=source.released,
                # Record, review, bundle and audit reads stay served (PM decision on S2 Q2).
                reads_admitted=True,
            ),
        )

    @app.exception_handler(KnowledgeApiError)
    async def knowledge_api_error(_: Request, error: KnowledgeApiError) -> JSONResponse:
        return _json_error(error.status_code, error.code, error.message, error.details)

    @app.exception_handler(AutoBundleError)
    async def auto_bundle_error(_: Request, error: AutoBundleError) -> JSONResponse:
        return _json_error(error.status_code, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return _json_error(422, "invalid_request", "Request validation failed.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
        if error.status_code == 404:
            return _json_error(404, "not_found", "Requested resource was not found.")
        return _json_error(error.status_code, "request_failed", "Request failed.")

    @app.exception_handler(KnowledgeConflictError)
    async def conflict_error(_: Request, __: KnowledgeConflictError) -> JSONResponse:
        return _json_error(409, "knowledge_conflict", "Knowledge mutation conflicted.")

    @app.exception_handler(KnowledgeStoreLimitError)
    async def store_limit_error(_: Request, __: KnowledgeStoreLimitError) -> JSONResponse:
        return _json_error(503, "store_capacity_exhausted", "Knowledge store is busy.")

    @app.exception_handler(KnowledgeStoreError)
    async def store_error(_: Request, __: KnowledgeStoreError) -> JSONResponse:
        return _json_error(500, "knowledge_store_failed", "Knowledge storage failed.")

    @app.exception_handler(KnowledgeStoredJsonError)
    async def stored_json_error(_: Request, __: KnowledgeStoredJsonError) -> JSONResponse:
        return _json_error(422, "invalid_request", "Request validation failed.")

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, error: Exception) -> JSONResponse:
        # The class name and, for a package exception that carries one, an upstream HTTP
        # status are the only diagnostics kept: no message, path or payload text.
        upstream = getattr(error, "status_code", None)
        if not (
            type(error).__module__.startswith("image_correction.")
            and type(upstream) is int
            and 100 <= upstream <= 599
        ):
            upstream = None
        _LOGGER.warning(
            "knowledge_internal_error exception=%s upstream_status=%s",
            type(error).__name__,
            upstream,
        )
        return _json_error(500, "internal_error", "Knowledge service failed.")

    async def authenticate(request: Request) -> GatewayPrincipal | None:
        # R3-A2 (ATK-ID-08): the service principal never reaches a curator identity,
        # even where a loopback development authorizer would mint one.
        if SERVICE_PRINCIPAL_STATE_KEY in request.scope.get("state", {}):
            raise KnowledgeApiError(
                403,
                "service_identity_forbidden",
                "The service principal is not authorized for curator routes.",
            )
        principal: GatewayPrincipal | None = None
        if authorizer is not None:
            client_host = None if request.client is None else request.client.host
            principal = await authorizer.authorize(
                GatewayAuthContext(
                    state=MappingProxyType(dict(request.scope.get("state", {}))),
                    client_host=client_host,
                )
            )
        if api_settings.trusted_gateway_required and principal is None:
            raise KnowledgeApiError(401, "unauthorized", "Trusted gateway authorization failed.")
        return principal

    async def read_body_model[T: BaseModel](
        request: Request, model: type[T], *, unique_keys: bool = False
    ) -> T:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > api_settings.max_request_bytes:
                raise KnowledgeApiError(413, "request_too_large", "Request payload is too large.")
            data.extend(chunk)
        try:
            if unique_keys:
                submitted = loads_bounded(
                    data.decode("utf-8"),
                    max_depth=MAX_REQUEST_JSON_DEPTH,
                    object_pairs_hook=unique_json_object,
                )
                allowed = {field.alias or name for name, field in model.model_fields.items()}
                if not isinstance(submitted, dict) or submitted.keys() - allowed:
                    raise ValueError("Curator request contains fields outside its wire schema")
            return validate_json_bounded(model, bytes(data), max_depth=MAX_REQUEST_JSON_DEPTH)
        except ValueError:
            raise KnowledgeApiError(422, "invalid_request", "Request validation failed.") from None

    @app.get("/health", response_model=None)
    async def health() -> dict[str, object] | JSONResponse:
        # Public liveness plus SQLite engine provenance; database-instance details stay private.
        # Owned model cleanup failures are visible even when the SQLite engine is healthy.
        reason = source.health_failure()
        if reason is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "knowledge-curator",
                    "protocol_version": "v1",
                    "reason": reason,
                },
            )
        try:
            identity = store.sqlite_engine_identity.as_dict()
        except SqliteSetupError:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "knowledge-curator",
                    "protocol_version": "v1",
                    "reason": "sqlite_runtime_unavailable",
                },
            )
        coverage = None if catalogue_health is None else await catalogue_health()
        # A pool port that reports no catalogue state adds nothing here.
        pool_status = getattr(concept_pool_service, "catalogue_status", None)
        pool_catalogue = None if pool_status is None else await pool_status()
        return {
            "status": "degraded" if identity["accepted_risk"] is not None else "alive",
            "service": "knowledge-curator",
            "protocol_version": "v1",
            "sqlite": identity,
            **({"catalogue_coverage": coverage.aggregate()} if coverage is not None else {}),
            # The pool route's own catalogue, in fixed codes; it never makes the process unhealthy.
            **({"concept_pool_catalogue": pool_catalogue} if pool_catalogue is not None else {}),
        }

    @app.get("/runtime-config.json")
    async def runtime_config() -> dict[str, object]:
        return public_runtime.model_dump(mode="json", by_alias=True)

    async def curator_identity(
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> str:
        return _require_actor(principal)

    router = APIRouter(prefix=_API_PREFIX, dependencies=[Depends(curator_identity)])
    regions = APIRouter()
    conflicts = APIRouter()

    async def read_resource(record: KnowledgeRecord) -> dict[str, object]:
        if isinstance(record.payload, AssetRegionPayload):
            asset = await _run_owned_thread(store.get_current, record.payload.asset_id)
            return _region_resource(record, asset)
        if isinstance(record.payload, ConflictPayload):
            return _conflict_resource(record)
        return _resource(record)

    @router.get("/dashboard")
    async def dashboard() -> dict[str, object]:
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        events = await _run_owned_thread(store.list_audit_events, record_scan_limit)
        counts = {state.value: 0 for state in KnowledgeLifecycleState}
        for record in records:
            counts[record.lifecycle_state.value] += 1
        active_revision: str | None = None
        if production_service is not None:
            status = await production_service.get_index_status()
            active_revision = status.active_revision
        return {
            "recordsByState": counts,
            "pendingReviews": sum(
                record.review.state is ReviewState.PENDING_REVIEW for record in records
            ),
            "unresolvedConflicts": sum(
                isinstance(record.payload, ConflictPayload)
                and record.lifecycle_state is KnowledgeLifecycleState.DRAFT
                for record in records
            ),
            "activeIndexRevision": active_revision,
            "lastAuditAt": None if not events else events[-1].occurred_at.isoformat(),
        }

    @router.get("/records")
    async def list_records(
        search: Annotated[str, Query()] = "",
        state: Annotated[
            Literal["all", "draft", "active", "rejected", "superseded", "withdrawn"],
            Query(),
        ] = "all",
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
    ) -> dict[str, object]:
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        lowered = search.casefold().strip()
        filtered = tuple(
            record
            for record in records
            if (state == "all" or record.lifecycle_state.value == state)
            and (not lowered or lowered in _search_text(record).casefold())
        )
        return _page([await read_resource(r) for r in filtered], cursor, limit)

    @router.get("/records/{record_id}")
    async def get_record(record_id: str, response: Response) -> dict[str, object]:
        record = await _run_owned_thread(store.get_current, record_id)
        if record is None:
            raise KnowledgeApiError(404, "record_not_found", "Knowledge record was not found.")
        response.headers["ETag"] = _opaque_etag(record)
        return await read_resource(record)

    @router.get("/records/{record_id}/versions/{version_id}")
    async def get_record_version(
        record_id: str, version_id: str, response: Response
    ) -> dict[str, object]:
        record = await _run_owned_thread(store.get_version, version_id)
        if record is None or record.record_id != record_id:
            raise KnowledgeApiError(
                404, "record_version_not_found", "Knowledge version was not found."
            )
        response.headers["ETag"] = _opaque_etag(record)
        return await read_resource(record)

    @router.put("/records/{record_id}")
    async def update_record(
        record_id: str,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, RecordUpdateBody)
        _check_record_payload_size(body.payload, api_settings)
        actor_id = _require_actor(principal)
        current = await _current_for_write(store, record_id, if_match)
        if isinstance(current.payload, (AssetRegionPayload, ConflictPayload)):
            raise KnowledgeApiError(
                422, "dedicated_route_required", "Use curation-specific routes."
            )
        if (
            current.lifecycle_state is not KnowledgeLifecycleState.DRAFT
            or current.review.state is not ReviewState.DRAFT
        ):
            raise KnowledgeApiError(
                409,
                "record_not_editable",
                "Only an unsubmitted draft may be edited.",
            )
        if body.payload.kind != current.payload.kind:
            raise KnowledgeApiError(422, "record_kind_changed", "Record kind may not be changed.")
        revised = _revised_record(
            current, body.payload, actor_id, ReviewDecision(state=ReviewState.DRAFT)
        )
        result = await _run_owned_thread(
            store.create_version,
            revised,
            actor_id=actor_id,
            idempotency_key=_derived_key(
                "record", actor_id, current.version_id, revised.payload_sha256
            ),
            expected_version_id=current.version_id,
        )
        record = result.records[-1]
        response.headers["ETag"] = _opaque_etag(record)
        return _resource(record)

    @router.post("/imports/validate")
    async def validate_import(request: Request) -> dict[str, object]:
        body = await read_body_model(request, ImportBody)
        try:
            batch = await _run_owned_thread(content_validator.validate, body.content)
        except KnowledgeImportError as error:
            return {
                "valid": False,
                "recordCount": 0,
                "assetCount": 0,
                "errors": [{"line": None, "code": "invalid_import", "message": str(error)}],
            }
        return {
            "valid": True,
            "recordCount": len(batch.records),
            "assetCount": len(batch.assets),
            "errors": [],
        }

    @router.post("/imports")
    async def commit_import(
        request: Request,
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key",
                min_length=1,
                max_length=128,
                pattern=_REGISTRY_PATTERN,
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, ImportBody)
        actor_id = _require_actor(principal)
        try:
            batch = await _run_owned_thread(content_validator.validate, body.content)
        except KnowledgeImportError as error:
            raise KnowledgeApiError(422, "invalid_import", str(error)) from error
        expected_heads: dict[str, str | None] = {}
        for record in batch.records:
            expected_heads.setdefault(record.record_id, None)
        result = await _run_owned_thread(
            store.import_validated,
            batch,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            expected_heads=expected_heads,
        )
        return {
            "importId": result.audit_event_ids[-1],
            "createdRecords": len(result.records),
            "draftRecords": sum(
                record.lifecycle_state is KnowledgeLifecycleState.DRAFT for record in result.records
            ),
        }

    @router.get("/graph")
    async def graph() -> dict[str, object]:
        records = await _run_owned_thread(store.list_current, record_scan_limit)
        return {
            "nodes": [
                {
                    "recordId": record.record_id,
                    "label": _record_title(record),
                    "reviewState": record.review.state.value,
                }
                for record in records
            ],
            "edges": [
                {
                    "edgeId": record.payload.edge.edge_id,
                    "fromRecordId": record.payload.edge.source_id,
                    "toRecordId": record.payload.edge.target_id,
                    "relation": record.payload.edge.relationship.value,
                }
                for record in records
                if isinstance(record.payload, EdgePayload)
            ],
        }

    @router.get("/assets")
    async def list_assets(
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
    ) -> dict[str, object]:
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        assets = (
            _resource(record) for record in records if isinstance(record.payload, AssetPayload)
        )
        return _page(assets, cursor, limit)

    @regions.get("/assets/{asset_id}/regions")
    async def list_regions(
        asset_id: RegistryId,
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        _require_actor(principal)
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        by_id = {record.record_id: record for record in records}
        asset = by_id.get(asset_id)
        if asset is None or not isinstance(asset.payload, AssetPayload):
            raise KnowledgeApiError(404, "asset_not_found", "Asset was not found.")
        return _page(
            (
                _region_resource(r, asset)
                for r in records
                if isinstance(r.payload, AssetRegionPayload) and r.payload.asset_id == asset_id
            ),
            cursor,
            limit,
        )

    @regions.post("/assets/{asset_id}/regions")
    async def create_region(
        asset_id: RegistryId,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key", min_length=1, max_length=128, pattern=_REGISTRY_PATTERN
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, RegionCreateBody)
        _check_public_text(
            body.label,
            api_settings,
            code="region_label_exceeded",
            message="Region label exceeds the configured public payload limit.",
        )
        actor = _require_actor(principal)
        record_id = _derived_key("region", actor, idempotency_key)
        async with curation_lock:
            previous = await _run_owned_thread(store.get_version, f"{record_id}-v1")
            if previous is not None:
                if not isinstance(previous.payload, AssetRegionPayload):
                    raise KnowledgeApiError(
                        409, "idempotency_conflict", "Create key was already used."
                    )
                pinned_asset = await _run_owned_thread(
                    store.get_version, previous.payload.asset_version_id
                )
                if (
                    pinned_asset is None
                    or previous.payload.asset_id != asset_id
                    or if_match != _opaque_etag(pinned_asset)
                ):
                    raise KnowledgeApiError(
                        409, "idempotency_conflict", "Create key was already used."
                    )
                asset = pinned_asset
            else:
                asset = await _current_for_write(store, asset_id, if_match)
            if not isinstance(asset.payload, AssetPayload):
                raise KnowledgeApiError(422, "wrong_record_kind", "Record is not an asset.")
            if asset.lifecycle_state not in {
                KnowledgeLifecycleState.DRAFT,
                KnowledgeLifecycleState.ACTIVE,
            }:
                raise KnowledgeApiError(409, "asset_not_editable", "Asset is no longer editable.")
            payload = AssetRegionPayload(
                region_id=record_id,
                asset_id=asset_id,
                asset_version_id=asset.version_id,
                asset_sha256=asset.payload.asset.sha256,
                label=body.label,
                role=body.role,
                geometry=body.geometry,
                selector=body.geometry.selector,
                assertion_ids=body.assertion_ids,
                concept_ids=body.concept_ids,
            )
            if body.geometry.area < limits.region_min_normalized_area:
                raise KnowledgeApiError(
                    422, "region_area_too_small", "Region area is below the configured minimum."
                )
            if len(body.assertion_ids) + len(body.concept_ids) > limits.max_region_links:
                raise KnowledgeApiError(
                    422, "region_links_exceeded", "Region link count exceeds the configured limit."
                )
            if previous is not None:
                _require_same_create(previous, payload)
                response.headers["ETag"] = _opaque_etag(previous)
                return _region_resource(
                    previous, await _run_owned_thread(store.get_current, asset_id)
                )
            records = await _run_owned_thread(
                store.list_current, record_scan_limit, require_complete=True
            )
            if (
                sum(
                    isinstance(r.payload, AssetRegionPayload) and r.payload.asset_id == asset_id
                    for r in records
                )
                >= limits.max_regions_per_asset
            ):
                raise KnowledgeApiError(
                    422, "region_count_exceeded", "Asset region count exceeds the configured limit."
                )
            guards = {asset_id: asset.version_id}
            for link, expected_type in [(i, AssertionPayload) for i in body.assertion_ids] + [
                (i, ConceptPayload) for i in body.concept_ids
            ]:
                linked = await _run_owned_thread(store.get_current, link)
                if (
                    linked is None
                    or not isinstance(linked.payload, expected_type)
                    or linked.domain != asset.domain
                ):
                    raise KnowledgeApiError(
                        422, "region_link_invalid", "Region link kind or domain is invalid."
                    )
                guards[link] = linked.version_id
            record = _new_curation_record(record_id, payload, asset, actor)
            await _run_owned_thread(
                store.create_versions,
                (record,),
                actor_id=actor,
                idempotency_key=record_id,
                expected_heads={record_id: None},
                guard_heads=guards,
            )
            response.headers["ETag"] = _opaque_etag(record)
            return _region_resource(record, asset)

    @router.get("/rights")
    async def list_rights(
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
    ) -> dict[str, object]:
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        rights = (
            _resource(record)
            for record in records
            if isinstance(record.payload, RightsPolicyPayload)
        )
        return _page(rights, cursor, limit)

    @router.put("/records/{record_id}/rights/{rights_id}")
    async def update_rights(
        record_id: str,
        rights_id: str,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, RightsUpdateBody)
        actor_id = _require_actor(principal)
        current = await _current_for_write(store, record_id, if_match)
        if isinstance(current.payload, ConflictPayload):
            raise KnowledgeApiError(
                422, "dedicated_route_required", "Use conflict decision routes."
            )
        if not isinstance(current.payload, RightsPolicyPayload):
            raise KnowledgeApiError(422, "wrong_record_kind", "Record is not a rights policy.")
        if rights_id != record_id or body.rights_policy.policy_id != rights_id:
            raise KnowledgeApiError(
                422, "rights_identity_changed", "Rights identity may not be changed."
            )
        if (
            current.lifecycle_state is not KnowledgeLifecycleState.DRAFT
            or current.review.state is not ReviewState.DRAFT
        ):
            raise KnowledgeApiError(
                409,
                "record_not_editable",
                "Only unsubmitted draft rights may be edited.",
            )
        payload = RightsPolicyPayload(rights_policy=body.rights_policy)
        revised = _revised_record(
            current, payload, actor_id, ReviewDecision(state=ReviewState.DRAFT)
        )
        result = await _run_owned_thread(
            store.create_version,
            revised,
            actor_id=actor_id,
            idempotency_key=_derived_key(
                "rights", actor_id, current.version_id, revised.payload_sha256
            ),
            expected_version_id=current.version_id,
        )
        record = result.records[-1]
        response.headers["ETag"] = _opaque_etag(record)
        return _resource(record)

    @router.get("/reviews")
    async def list_reviews(
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
    ) -> dict[str, object]:
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        reviews = (
            _resource(record)
            for record in records
            if record.review.state is ReviewState.PENDING_REVIEW
        )
        return _page(reviews, cursor, limit)

    @router.post("/records/{record_id}/submit-review")
    async def submit_review(
        record_id: str,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key",
                min_length=1,
                max_length=128,
                pattern=_REGISTRY_PATTERN,
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        actor_id = _require_actor(principal)
        current = await _current_for_write(store, record_id, if_match)
        if (
            current.lifecycle_state is not KnowledgeLifecycleState.DRAFT
            or current.review.state is not ReviewState.DRAFT
        ):
            raise KnowledgeApiError(
                409,
                "review_submission_invalid",
                "Only an editable draft may be submitted for review.",
            )
        if isinstance(current.payload, ConflictPayload):
            raise KnowledgeApiError(
                422, "dedicated_route_required", "Use conflict decision routes."
            )
        revised = _revised_record(
            current,
            current.payload,
            actor_id,
            ReviewDecision(state=ReviewState.PENDING_REVIEW),
        )
        result = await _run_owned_thread(
            store.create_version,
            revised,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            expected_version_id=current.version_id,
        )
        record = result.records[-1]
        response.headers["ETag"] = _opaque_etag(record)
        return _resource(record)

    @router.post("/reviews/{review_id}/decisions")
    async def decide_review(
        review_id: str,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, ReviewDecisionBody)
        _check_public_text(
            body.reason,
            api_settings,
            code="review_reason_exceeded",
            message="Review reason exceeds the configured public payload limit.",
        )
        actor_id = _require_actor(principal)
        reviewed = await _run_owned_thread(store.get_version, review_id)
        if reviewed is None:
            raise KnowledgeApiError(404, "review_not_found", "Review item was not found.")
        async with curation_lock:
            current = await _current_for_write(store, reviewed.record_id, if_match)
            require_pending_review(current, review_id)
            if body.state == "approved":
                # PM decision pending user review: approval must not link to a record that
                # can never be active. Draft and pending targets stay allowed because an
                # asset and its applicability and transfer policy link to each other, so
                # they can only be approved one at a time.
                heads = await _run_owned_thread(
                    store.list_current, record_scan_limit, require_complete=True
                )
                if not _approval_links_resolve(heads, current):
                    raise KnowledgeApiError(
                        409,
                        "review_links_unresolved",
                        "Approval refused: the record links to a missing, rejected, "
                        "superseded, withdrawn or incompatible record.",
                    )
            revised = reviewed_revision(current, actor_id, body)
            result = await _run_owned_thread(
                store.create_version,
                revised,
                actor_id=actor_id,
                idempotency_key=_derived_key("review", actor_id, current.version_id, body.state),
                expected_version_id=current.version_id,
            )
            record = result.records[-1]
            response.headers["ETag"] = _opaque_etag(record)
            return _resource(record)

    @conflicts.get("/conflicts")
    async def list_conflicts(
        cursor: Annotated[str | None, Query(max_length=32)] = None,
        limit: int = Query(
            default=public_runtime.page_size, ge=_MIN_PAGE_SIZE, le=record_scan_limit
        ),
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        _require_actor(principal)
        records = await _run_owned_thread(
            store.list_current, record_scan_limit, require_complete=True
        )
        return _page(
            (_conflict_resource(r) for r in records if isinstance(r.payload, ConflictPayload)),
            cursor,
            limit,
        )

    @conflicts.post("/conflicts")
    async def create_conflict(
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key", min_length=1, max_length=128, pattern=_REGISTRY_PATTERN
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, ConflictCreateBody)
        actor = _require_actor(principal)
        record_id = _derived_key("conflict", actor, idempotency_key)
        payload = ConflictPayload(
            conflict_id=record_id,
            conflict_type=body.conflict_type,
            member_record_ids=body.member_record_ids,
            member_version_ids=body.member_version_ids,
            summary=body.summary,
        )
        _check_conflict_limits(payload, api_settings)
        async with curation_lock:
            previous = await _run_owned_thread(store.get_version, f"{record_id}-v1")
            if previous is not None:
                _require_same_create(previous, payload)
                first = await _run_owned_thread(
                    store.get_version, payload.member_version_ids[payload.member_record_ids[0]]
                )
                if first is None or if_match != _opaque_etag(first):
                    raise KnowledgeApiError(
                        409, "idempotency_conflict", "Create precondition changed."
                    )
                response.headers["ETag"] = _opaque_etag(previous)
                return _conflict_resource(previous)
            members = await _conflict_members(store, payload, require_active=False)
            first = members[0]
            if if_match != _opaque_etag(first):
                raise KnowledgeApiError(409, "etag_mismatch", "First member changed.")
            record = _new_curation_record(record_id, payload, first, actor)
            try:
                await _run_owned_thread(
                    store.create_versions,
                    (record,),
                    actor_id=actor,
                    idempotency_key=record_id,
                    expected_heads={record_id: None},
                    guard_heads=body.member_version_ids,
                )
            except KnowledgeConflictError:
                raise KnowledgeApiError(
                    409, "conflict_stale", "Conflict member pins changed."
                ) from None
            response.headers["ETag"] = _opaque_etag(record)
            return _conflict_resource(record)

    @conflicts.post("/conflicts/{conflict_id}/supersession")
    async def resolve_conflict(
        conflict_id: RegistryId,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, SupersessionBody)
        actor = _require_actor(principal)
        async with curation_lock:
            current = await _open_conflict(store, conflict_id, if_match)
            assert isinstance(current.payload, ConflictPayload)
            members = await _conflict_members(store, current.payload, require_active=True)
            if body.superseding_record_id not in current.payload.member_record_ids:
                raise KnowledgeApiError(
                    422, "conflict_winner_invalid", "Winner must be a pinned member."
                )
            payload = ConflictPayload.model_validate(
                {
                    **current.payload.model_dump(mode="python"),
                    "resolution": ConflictResolution(
                        winning_record_id=body.superseding_record_id, reason=body.reason
                    ),
                }
            )
            _check_conflict_limits(payload, api_settings)
            review = ReviewDecision(
                state=ReviewState.APPROVED,
                reviewed_by=actor,
                reviewed_at=datetime.now(UTC),
                reason=body.reason,
            )
            revised = _revised_record(
                current, payload, actor, review, lifecycle=KnowledgeLifecycleState.ACTIVE
            )
            losers = tuple(
                _revised_record(
                    m, m.payload, actor, review, lifecycle=KnowledgeLifecycleState.SUPERSEDED
                )
                for m in members
                if m.record_id != body.superseding_record_id
            )
            writes = (*losers, revised)
            try:
                await _run_owned_thread(
                    store.create_versions,
                    writes,
                    actor_id=actor,
                    idempotency_key=_derived_key(
                        "resolve", actor, current.version_id, revised.payload_sha256
                    ),
                    expected_heads={r.record_id: r.revision_of for r in writes},
                    guard_heads=current.payload.member_version_ids,
                )
            except KnowledgeActiveGraphInvalidError:
                raise KnowledgeApiError(
                    409,
                    "active_graph_invalid",
                    "The active knowledge graph is invalid and this resolution would "
                    "not repair it.",
                ) from None
            except KnowledgeLoserReferencedError:
                raise KnowledgeApiError(
                    409,
                    "conflict_loser_referenced",
                    "Conflict resolution would invalidate active links.",
                ) from None
            except KnowledgeConflictError:
                raise KnowledgeApiError(
                    409, "conflict_stale", "Conflict member pins changed."
                ) from None
            response.headers["ETag"] = _opaque_etag(revised)
            return _conflict_resource(revised)

    @conflicts.post("/conflicts/{conflict_id}/dismissal")
    async def dismiss_conflict(
        conflict_id: RegistryId,
        request: Request,
        response: Response,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, ConflictDismissalBody)
        actor = _require_actor(principal)
        async with curation_lock:
            current = await _open_conflict(store, conflict_id, if_match)
            assert isinstance(current.payload, ConflictPayload)
            payload = ConflictPayload.model_validate(
                {**current.payload.model_dump(mode="python"), "dismissal_reason": body.reason}
            )
            _check_conflict_limits(payload, api_settings)
            review = ReviewDecision(
                state=ReviewState.APPROVED,
                reviewed_by=actor,
                reviewed_at=datetime.now(UTC),
                reason=body.reason,
            )
            revised = _revised_record(
                current, payload, actor, review, lifecycle=KnowledgeLifecycleState.WITHDRAWN
            )
            await _run_owned_thread(
                store.create_version,
                revised,
                actor_id=actor,
                idempotency_key=_derived_key(
                    "dismiss", actor, current.version_id, revised.payload_sha256
                ),
                expected_version_id=current.version_id,
            )
            response.headers["ETag"] = _opaque_etag(revised)
            return _conflict_resource(revised)

    @router.get("/index/status")
    async def index_status() -> dict[str, object]:
        service = _require_production_service(production_service)
        return (await service.get_index_status()).model_dump(mode="json", by_alias=True)

    @router.post("/index/builds")
    async def start_index_build(
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key",
                min_length=1,
                max_length=128,
                pattern=_REGISTRY_PATTERN,
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        service = _require_production_service(production_service)
        result = await service.start_index_build(
            actor_id=_require_actor(principal), idempotency_key=idempotency_key
        )
        return result.model_dump(mode="json", by_alias=True)

    @router.post("/index/builds/{build_id}/activate")
    async def activate_index(
        build_id: str,
        if_match: Annotated[str, Header(alias="If-Match", min_length=3, max_length=256)],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        service = _require_production_service(production_service)
        result = await service.activate_index(
            build_id=build_id,
            actor_id=_require_actor(principal),
            expected_etag=if_match,
        )
        return result.model_dump(mode="json", by_alias=True)

    @router.post("/retrieval")
    async def retrieve(
        request: Request,
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> dict[str, object]:
        body = await read_body_model(request, CuratorRetrievalRequest, unique_keys=True)
        if body.limit > public_runtime.retrieval_max_limit:
            raise KnowledgeApiError(
                422, "retrieval_limit_exceeded", "Retrieval limit exceeds the public profile."
            )
        result = await _require_production_service(production_service).retrieve_for_curator(
            body, actor_id=_require_actor(principal)
        )
        return result.model_dump(mode="json")

    @router.post("/bundles")
    async def freeze_bundle(
        request: Request,
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key",
                min_length=1,
                max_length=128,
                pattern=_REGISTRY_PATTERN,
            ),
        ],
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> Response:
        body = await read_body_model(request, CuratorFreezeRequest, unique_keys=True)
        result = await _require_production_service(production_service).freeze_for_curator(
            body,
            actor_id=_require_actor(principal),
            idempotency_key=idempotency_key,
        )
        return Response(
            canonical_json_bytes(result.model_dump(mode="python")), media_type="application/json"
        )

    @router.get("/bundles/{bundle_id}")
    async def get_bundle(
        bundle_id: str,
        principal: GatewayPrincipal | None = Depends(authenticate),  # noqa: B008
    ) -> Response:
        result = await _require_production_service(production_service).get_curator_bundle(
            bundle_id, actor_id=_require_actor(principal)
        )
        if result is None:
            raise KnowledgeApiError(404, "bundle_not_found", "Reference bundle was not found.")
        return Response(
            canonical_json_bytes(result.model_dump(mode="python")), media_type="application/json"
        )

    @router.get("/audit-events")
    async def audit_events(
        cursor: Annotated[str | None, Query(max_length=32)] = None,
    ) -> dict[str, object]:
        if not api_settings.enable_audit_history:
            raise KnowledgeApiError(404, "not_found", "Requested resource was not found.")
        events = await _run_owned_thread(
            store.list_audit_events, record_scan_limit, require_complete=True
        )
        return _page(
            (event.model_dump(mode="json") for event in events),
            cursor,
            public_runtime.page_size,
        )

    # Disabled routes are absent: even malformed JSON reaches 404 before parsing.
    if api_settings.enable_asset_regions:
        router.include_router(regions)
    if api_settings.enable_conflicts:
        router.include_router(conflicts)
    app.include_router(router)
    if auto_bundle_service is not None:
        app.include_router(_auto_bundle_router(auto_bundle_service, read_body_model))
    if concept_retrieval_service is not None:
        app.include_router(_concept_retrieval_router(concept_retrieval_service, read_body_model))
    if concept_pool_service is not None:

        async def read_pool_request(request: Request) -> ConceptPoolRequest:
            return await read_body_model(request, ConceptPoolRequest, unique_keys=True)

        app.include_router(_concept_pool_router(concept_pool_service, read_pool_request))
    return app


# Protocol-bound allowlist of the principals the automatic-bundle routes can serve.
_SERVICE_PRINCIPAL_IDS = frozenset({SERVICE_PRINCIPAL_ID, GENERATION_PRINCIPAL_ID})


def _require_service_scope(request: Request, required: str) -> str:
    """Accept only a marked, known service principal holding the route's scope.

    Fail-closed allowlist: the returned id is one of the protocol principals, and the
    service layer scopes every bundle read and blob read to exactly that id.
    """

    state = request.scope.get("state", {})
    principal = state.get(SERVICE_PRINCIPAL_STATE_KEY)
    scopes = state.get(SERVICE_SCOPES_STATE_KEY)
    if (
        principal not in _SERVICE_PRINCIPAL_IDS
        or not isinstance(scopes, frozenset)
        or required not in scopes
    ):
        raise KnowledgeApiError(
            403,
            "service_identity_required",
            "This route requires a scoped retrieval service principal.",
        )
    assert isinstance(principal, str)
    return principal


def _canonical_bundle_response(bundle: AutoReferenceBundle) -> Response:
    """Serve one bundle in its single canonical byte form.

    Pydantic's JSON mode emits frozenset members (granted rights actions, transfers) in
    hash-seed-dependent iteration order, so one bundle could serialize differently per
    process. The canonical encoding (the one ``bundle_sha256`` is computed with) sorts
    keys and set members, so a replay or a later read returns identical bytes.
    """

    return Response(
        content=canonical_bundle_response_bytes(bundle),
        media_type="application/json",
    )


def _auto_bundle_router(
    service: KnowledgeAutoBundleService,
    read_body_model: Callable[[Request, type[AutoBundleRequest]], Awaitable[AutoBundleRequest]],
) -> APIRouter:
    """Service-principal routes; no curator dependency and no curator identity."""

    auto_router = APIRouter(prefix=AUTO_BUNDLE_ROUTE_PREFIX)

    async def create_scope(request: Request) -> str:
        return _require_service_scope(request, SCOPE_CREATE)

    async def read_scope(request: Request) -> str:
        return _require_service_scope(request, SCOPE_READ)

    async def blob_scope(request: Request) -> str:
        return _require_service_scope(request, SCOPE_BLOBS_READ)

    # The scope dependencies are local names, so they sit in parameter defaults: with
    # postponed annotations FastAPI resolves an ``Annotated`` string only against module
    # globals, and an unresolved one silently becomes a required query parameter.
    @auto_router.post("")
    async def create_auto_bundle(
        request: Request,
        principal_id: str = Depends(create_scope),
    ) -> Response:
        body = await read_body_model(request, AutoBundleRequest)
        bundle = await service.freeze_auto_bundle(body, principal_id=principal_id)
        return _canonical_bundle_response(bundle)

    @auto_router.get("/{bundle_id}")
    async def get_auto_bundle(
        bundle_id: str,
        principal_id: str = Depends(read_scope),
    ) -> Response:
        bundle = await service.get_auto_bundle(bundle_id, principal_id=principal_id)
        if bundle is None:
            raise KnowledgeApiError(404, "bundle_not_found", "Reference bundle was not found.")
        return _canonical_bundle_response(bundle)

    @auto_router.get("/{bundle_id}/blobs/{blob_id}")
    async def get_auto_bundle_blob(
        bundle_id: str,
        blob_id: str,
        principal_id: str = Depends(blob_scope),
    ) -> Response:
        data, blob = await service.read_auto_bundle_blob(
            bundle_id, blob_id, principal_id=principal_id
        )
        # The content type comes from the decoded format bound into the bundle, never
        # from a file name; the digest lets the client verify the bytes it received.
        return Response(
            content=data,
            media_type=blob.media_type,
            headers={
                "X-Content-SHA256": blob.blob_id,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return auto_router


def _concept_retrieval_router(
    service: ConceptRetrievalPort,
    read_body_model: Callable[
        [Request, type[ConceptRetrievalRequest]], Awaitable[ConceptRetrievalRequest]
    ],
) -> APIRouter:
    """The concept-retrieval route: a scoped service principal, canonical response bytes.

    A retrieval that produced nothing is still HTTP 200 with a closed ``failed`` status, so a
    caller can tell a service answer from a transport or authorization failure.
    """

    concept_router = APIRouter()

    async def retrieve_scope(request: Request) -> str:
        return _require_service_scope(request, SCOPE_CONCEPTS_RETRIEVE)

    @concept_router.post(CONCEPT_RETRIEVAL_ROUTE)
    async def retrieve_concepts(
        request: Request,
        principal_id: str = Depends(retrieve_scope),
    ) -> Response:
        body = await read_body_model(request, ConceptRetrievalRequest)
        response = await service.retrieve(body)
        return Response(
            content=canonical_response_bytes(response),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    return concept_router


def _concept_pool_router(
    service: ConceptPoolPort,
    read_pool_request: Callable[[Request], Awaitable[ConceptPoolRequest]],
) -> APIRouter:
    """The concept-pool route: a scoped service principal, canonical response bytes.

    A pool that produced nothing is still HTTP 200 with a closed ``failed`` status, so a caller
    can tell a service answer from a transport or authorization failure. The principal that asked
    owns the recorded pool result a request-v3 bundle may later name.
    """

    pool_router = APIRouter()

    async def pool_scope(request: Request) -> str:
        return _require_service_scope(request, SCOPE_CONCEPTS_POOL)

    @pool_router.post(CONCEPT_POOL_ROUTE)
    async def pool_concepts(
        request: Request,
        principal_id: str = Depends(pool_scope),
    ) -> Response:
        body = await read_pool_request(request)
        try:
            response = await service.pool(body, principal_id)
        except PoolContractMismatchError as error:
            raise KnowledgeApiError(409, CONTRACT_VERSION_UNSUPPORTED, str(error)) from None
        return Response(
            content=canonical_pool_response_bytes(response),
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    return pool_router


async def _current_for_write(
    store: KnowledgeStore, record_id: str, if_match: str
) -> KnowledgeRecord:
    current = await _run_owned_thread(store.get_current, record_id)
    if current is None:
        raise KnowledgeApiError(404, "record_not_found", "Knowledge record was not found.")
    if if_match != _opaque_etag(current):
        raise KnowledgeApiError(412, "etag_mismatch", "The record changed before this mutation.")
    return current


_LINKABLE_LIFECYCLES = frozenset({KnowledgeLifecycleState.ACTIVE, KnowledgeLifecycleState.DRAFT})


def require_pending_review(current: KnowledgeRecord, review_id: str) -> None:
    if isinstance(current.payload, ConflictPayload):
        raise KnowledgeApiError(422, "dedicated_route_required", "Use conflict decision routes.")
    if current.version_id != review_id or current.review.state is not ReviewState.PENDING_REVIEW:
        raise KnowledgeApiError(409, "review_stale", "Review item is no longer current.")


def reviewed_revision(
    current: KnowledgeRecord, actor_id: str, body: ReviewDecisionBody
) -> KnowledgeRecord:
    review = ReviewDecision(
        state=ReviewState(body.state),
        reviewed_by=actor_id,
        reviewed_at=datetime.now(UTC),
        reason=body.reason,
    )
    lifecycle = (
        KnowledgeLifecycleState.ACTIVE
        if review.state is ReviewState.APPROVED
        else KnowledgeLifecycleState.REJECTED
    )
    return _revised_record(
        current, _payload_after_review(current, review), actor_id, review, lifecycle=lifecycle
    )


def _approval_links_resolve(heads: Sequence[KnowledgeRecord], candidate: KnowledgeRecord) -> bool:
    """Check the candidate's own links with the index validator against live targets.

    Rejected, superseded and withdrawn heads are left out, so a link to one of them is
    dangling. Unrelated broken records do not matter: only the candidate is validated.
    """
    context = (
        *(
            record
            for record in heads
            if record.record_id != candidate.record_id
            and record.lifecycle_state in _LINKABLE_LIFECYCLES
        ),
        candidate,
    )
    try:
        validate_knowledge_links(context, subjects=(candidate,))
    except ValueError:
        return False
    return True


def _new_curation_record(
    record_id: str, payload: KnowledgePayload, owner: KnowledgeRecord, actor: str
) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=record_id,
        version_id=f"{record_id}-v1",
        domain=owner.domain,
        revision_number=1,
        revision_of=None,
        created_at=datetime.now(UTC),
        created_by=actor,
        lifecycle_state=KnowledgeLifecycleState.DRAFT,
        review=ReviewDecision(state=ReviewState.DRAFT),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _require_same_create(record: KnowledgeRecord, payload: KnowledgePayload) -> None:
    if record.payload_sha256 != knowledge_payload_sha256(payload):
        raise KnowledgeApiError(409, "idempotency_conflict", "Create key was already used.")


def _region_resource(record: KnowledgeRecord, asset: KnowledgeRecord | None) -> dict[str, object]:
    assert isinstance(record.payload, AssetRegionPayload)
    return {
        **_resource(record),
        "stale": asset is None or asset.version_id != record.payload.asset_version_id,
    }


def _conflict_resource(record: KnowledgeRecord) -> dict[str, object]:
    status = {
        KnowledgeLifecycleState.DRAFT: "open",
        KnowledgeLifecycleState.ACTIVE: "resolved",
        KnowledgeLifecycleState.WITHDRAWN: "dismissed",
    }[record.lifecycle_state]
    return {**_resource(record), "status": status}


def _check_public_text(
    text: str | None, settings: KnowledgeApiSettings, *, code: str, message: str
) -> None:
    """Refuse a stored free-text field above ``public_max_payload_bytes`` before any write.

    The profile validates that value at most ``min(max_request_bytes, max_response_bytes)``, so
    a record that passes here can always be returned (decision 315, no source width).
    """
    if text is not None and (
        len(text.encode("utf-8", errors="surrogatepass")) > settings.public_max_payload_bytes
    ):
        raise KnowledgeApiError(422, code, message)


def _check_record_payload_size(payload: KnowledgePayload, settings: KnowledgeApiSettings) -> None:
    if len(canonical_json_bytes(payload.model_dump(mode="python"))) > (
        settings.public_max_payload_bytes
    ):
        raise KnowledgeApiError(
            422, "record_payload_exceeded", "Record payload exceeds the configured public limit."
        )


def _check_conflict_limits(payload: ConflictPayload, settings: KnowledgeApiSettings) -> None:
    limits = settings.curation_limits
    if len(payload.member_record_ids) > limits.max_conflict_members:
        raise KnowledgeApiError(
            422, "conflict_members_exceeded", "Conflict member count exceeds the configured limit."
        )
    if len(payload.summary) > limits.max_conflict_summary_chars:
        raise KnowledgeApiError(
            422, "conflict_summary_exceeded", "Conflict summary exceeds the configured limit."
        )
    if (
        len(canonical_json_bytes(payload.model_dump(mode="python")))
        > limits.max_conflict_payload_bytes
    ):
        raise KnowledgeApiError(
            422, "conflict_payload_exceeded", "Conflict payload exceeds the configured limit."
        )


async def _conflict_members(
    store: KnowledgeStore, payload: ConflictPayload, *, require_active: bool
) -> tuple[KnowledgeRecord, ...]:
    members: list[KnowledgeRecord] = []
    for member_id in payload.member_record_ids:
        member = await _run_owned_thread(store.get_current, member_id)
        if member is None or member.version_id != payload.member_version_ids[member_id]:
            raise KnowledgeApiError(409, "conflict_stale", "Conflict member pins changed.")
        if isinstance(member.payload, (AssetRegionPayload, ConflictPayload)):
            raise KnowledgeApiError(
                422, "conflict_member_invalid", "Curation records cannot be conflict members."
            )
        if members and member.domain != members[0].domain:
            raise KnowledgeApiError(
                422, "conflict_member_invalid", "Conflict members must share a domain."
            )
        if require_active and member.lifecycle_state is not KnowledgeLifecycleState.ACTIVE:
            raise KnowledgeApiError(
                409, "conflict_member_not_active", "Every member must already be active."
            )
        members.append(member)
    return tuple(members)


async def _open_conflict(store: KnowledgeStore, record_id: str, if_match: str) -> KnowledgeRecord:
    current = await _current_for_write(store, record_id, if_match)
    if not isinstance(current.payload, ConflictPayload):
        raise KnowledgeApiError(422, "wrong_record_kind", "Record is not a conflict.")
    if current.lifecycle_state is not KnowledgeLifecycleState.DRAFT:
        raise KnowledgeApiError(409, "conflict_closed", "Conflict is already closed.")
    return current


def _payload_after_review(current: KnowledgeRecord, review: ReviewDecision) -> KnowledgePayload:
    """An imported assertion becomes user_approved only through a human approval decision.

    A changed reference payload needs a new nested version identity, derived from the reviewed
    version so a retried decision reuses it.
    """

    payload = current.payload
    if (
        review.state is not ReviewState.APPROVED
        or not isinstance(payload, AssertionPayload)
        or payload.assertion.status is not AssertionStatus.UNVERIFIED
    ):
        return payload
    assertion = payload.assertion
    digest = hashlib.sha256(current.version_id.encode("utf-8")).hexdigest()[:16]
    return AssertionPayload(
        assertion=ReferenceAssertion.model_validate(
            {
                **assertion.model_dump(mode="python"),
                "status": AssertionStatus.USER_APPROVED,
                "reviewed_by": review.reviewed_by,
                "reviewed_at": review.reviewed_at,
                "version_id": f"{assertion.assertion_id[:96]}-ref-{digest}",
                "revision_of": assertion.version_id,
            }
        )
    )


def _revised_record(
    current: KnowledgeRecord,
    payload: KnowledgePayload,
    actor_id: str,
    review: ReviewDecision,
    *,
    lifecycle: KnowledgeLifecycleState = KnowledgeLifecycleState.DRAFT,
) -> KnowledgeRecord:
    revision = current.revision_number + 1
    return KnowledgeRecord(
        record_id=current.record_id,
        version_id=f"{current.record_id}-v{revision}-{uuid4().hex[:12]}",
        domain=current.domain,
        revision_number=revision,
        revision_of=current.version_id,
        created_at=datetime.now(UTC),
        created_by=actor_id,
        lifecycle_state=lifecycle,
        review=review,
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _resource(record: KnowledgeRecord) -> dict[str, object]:
    return {
        "contract_version": _RECORD_RESOURCE_VERSION,
        "record": record.model_dump(mode="json"),
        "etag": _opaque_etag(record),
    }


def _opaque_etag(record: KnowledgeRecord) -> str:
    return f'"{record.etag}"'


def _derived_key(operation: str, *values: str) -> str:
    digest = hashlib.sha256("\x00".join((operation, *values)).encode("utf-8")).hexdigest()
    return f"api-{operation}-{digest}"


def _require_actor(principal: GatewayPrincipal | None) -> str:
    if principal is None:
        raise KnowledgeApiError(401, "identity_required", "A trusted curator identity is required.")
    return principal.actor_id


def _require_production_service(
    service: KnowledgeProductionService | None,
) -> KnowledgeProductionService:
    if service is None:
        raise KnowledgeApiError(
            503,
            "production_service_unavailable",
            "The production index and retrieval service is unavailable.",
        )
    return service


def _current_revisions(records: Sequence[KnowledgeRecord]) -> tuple[KnowledgeRecord, ...]:
    latest: dict[str, KnowledgeRecord] = {}
    for record in records:
        prior = latest.get(record.record_id)
        if prior is None or record.revision_number > prior.revision_number:
            latest[record.record_id] = record
    return tuple(latest.values())


def _record_title(record: KnowledgeRecord) -> str:
    payload = record.payload
    if isinstance(payload, PublisherPayload):
        return payload.name
    if isinstance(payload, SourceDocumentPayload):
        return payload.title
    if isinstance(payload, ConceptPayload):
        return payload.concept.preferred_label
    if isinstance(payload, AssertionPayload):
        return payload.assertion.predicate
    if isinstance(payload, RightsPolicyPayload):
        return payload.rights_policy.rights_holder or payload.rights_policy.policy_id
    if isinstance(payload, AssetPayload):
        return payload.asset.asset_id
    if isinstance(payload, EdgePayload):
        return payload.edge.relationship.value
    if isinstance(payload, ApplicabilityPayload):
        return payload.subject_id
    if isinstance(payload, ProvenanceActivityPayload):
        return payload.method
    if isinstance(payload, TransferPolicyPayload):
        return payload.subject_id
    return record.record_id


def _search_text(record: KnowledgeRecord) -> str:
    return " ".join(
        (
            record.record_id,
            record.version_id,
            record.kind.value,
            record.domain.value,
            _record_title(record),
        )
    )


def _page(
    values: Iterable[object],
    cursor: str | None,
    limit: int,
) -> dict[str, object]:
    items = list(values)
    offset = _decode_cursor(cursor)
    if offset > len(items):
        raise KnowledgeApiError(422, "invalid_cursor", "Pagination cursor is out of range.")
    selected = items[offset : offset + limit]
    next_offset = offset + len(selected)
    return {
        "items": selected,
        "nextCursor": None if next_offset >= len(items) else str(next_offset),
        "total": len(items),
    }


def _decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if not cursor.isascii() or not cursor.isdecimal():
        raise KnowledgeApiError(422, "invalid_cursor", "Pagination cursor is invalid.")
    return int(cursor)


def _content_length(scope: Scope) -> int:
    for name, value in scope.get("headers", []):
        if name.lower() == b"content-length":
            try:
                return int(value.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                return 0
    return 0


async def _read_request_messages(receive: Receive, maximum_bytes: int) -> list[Message]:
    messages: list[Message] = []
    total = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":
            return messages
        total += len(message.get("body", b""))
        if total > maximum_bytes:
            raise _RequestTooLargeError
        if not message.get("more_body", False):
            return messages


async def _send_error(
    send: Send,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
) -> None:
    body = json.dumps(
        {"error": {"code": code, "message": message}},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"x-request-id", request_id.encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _json_error(
    status_code: int, code: str, message: str, details: Mapping[str, int] | None = None
) -> JSONResponse:
    error: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        error["details"] = dict(details)
    return JSONResponse(status_code=status_code, content={"error": error})


__all__ = [
    "BundleFreezeRequest",
    "GatewayAuthContext",
    "GatewayPrincipal",
    "IndexStatus",
    "JsonlContentValidator",
    "KnowledgeApiError",
    "KnowledgeAutoBundleService",
    "KnowledgeProductionService",
    "KnowledgePublicRuntimeConfig",
    "RetrievalRequest",
    "RuntimeFeatures",
    "TrustedGatewayAuthorizer",
    "create_knowledge_app",
]
