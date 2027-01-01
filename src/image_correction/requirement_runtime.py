"""Production composition for Qwen-first requirement planning and auditing.

Construction is intentionally inert: managed Qwen processes are leased only by
the individual planner or audit call, and the Gemini credential is loaded only
inside its conditional fallback transport.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    asynccontextmanager,
    contextmanager,
)
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, cast

from image_correction.audit_plan import AuditPlan
from image_correction.audit_provider_clients import (
    gemini_audit_context_factory,
    gemini_reader_context_factory,
    openai_audit_client_context,
)
from image_correction.audit_reply_failure import audit_reply_capture_from_settings
from image_correction.audit_service import QwenAuditService
from image_correction.auto_reference_audit import qwen_inline_judge
from image_correction.auto_reference_client import (
    AutoReferenceKnowledgeClient,
    knowledge_bearer_authorization,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    qwen_negation_judge,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.auto_reference_synthesis import qwen_placement_transport
from image_correction.call_limits import ledger_ceiling
from image_correction.claude_arm_manifest import load_arm_job_manifest
from image_correction.claude_audit import claude_audit_context_factory
from image_correction.claude_call_ledger import (
    ClaudeCallLedger,
    StoreTransferWindowError,
    store_transfer_window_check,
)
from image_correction.claude_client import ClaudeClientFactory, ClaudeStageClient
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_runtime import NamedEditStageClient, claude_stage_client_from_settings
from image_correction.claude_settings import ArmLimits
from image_correction.config import (
    ImageReaderSettings,
    PlacementPlanningSettings,
    PlacementSemanticGuardSettings,
    RequirementPlannerSettings,
    ResolvedRuntimeSettings,
    ReviewedSecondReaderSettings,
    StoreTransferReaderSettings,
    project_service_secret_loader,
)
from image_correction.contracts import CorrectionRequest, require_supported_cloud_logical_calls
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PromptPreflightEvidence,
    RequirementAuditCoordinator,
)
from image_correction.count_reader_failure_capture import (
    CountReaderFailureCapture,
    count_reader_failure_capture_from_settings,
)
from image_correction.count_removal import CountRemovalLimits
from image_correction.editor_contracts import ReferenceSupport, RewrittenIntent
from image_correction.fold_order_check import MergedOrderCheck
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.gemini_client_pin import GEMINI_API_ORIGIN
from image_correction.gemini_flash_lite_planner import (
    GeminiClientFactory,
    GeminiFlashLitePlannerProvider,
    GeminiFlashLitePlannerSettings,
    GeminiPlannerPosition,
)
from image_correction.gemini_requirement_provider import GeminiLedgerPlannerProvider
from image_correction.language_fields import verify_authority_entries
from image_correction.merged_vlm_edit import MergedEditPlanner
from image_correction.merged_vlm_service import (
    MergedEscalationRoute,
    MergedPlanningLimits,
    MergedTarget,
    MergedVlmService,
    MergedVlmTransport,
    QwenMergedTransport,
)
from image_correction.mixed_span_repair import QwenStageSplitter, SyncSpanSplitter
from image_correction.model_artifacts import QWEN4_LMF691_MODEL_ID
from image_correction.model_text_reader import ModelTextReader, ModelTextReadingError
from image_correction.named_edit_manifest import ReaderSurface
from image_correction.observation_audit import (
    PlacementLimits,
)
from image_correction.outbound_tls import resolve_ca_bundle
from image_correction.planner_failure_capture import planner_failure_capture_from_settings
from image_correction.qwen_client import (
    AsyncManagedClientContextBuilder,
    AsyncManagedQwenClientPool,
    AsyncQwenClient,
    ManagedClientContextBuilder,
    ManagedQwenClientPool,
    QwenClient,
    QwenClientError,
    async_managed_qwen_client_pool_from_settings,
    async_qwen_client_from_settings,
    managed_qwen_client_pool_from_settings,
    qwen_client_from_settings,
)
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.qwen_service import QwenSupervisorPool
from image_correction.reader_judges import (
    ReaderIdentity,
    planner_identities,
    reader_identity_record,
    reader_judge,
    require_reader_independence,
)
from image_correction.reference_judge_providers import (
    CloudReferenceJudge,
    gemini_reference_judge_from_settings,
    hosted_reference_judge_from_settings,
)
from image_correction.references import StoreReaderPolicy
from image_correction.region_replan import RegionReplanHook
from image_correction.requirement_ledger import LOCAL_PLANNER_PROVIDER_ID
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProvider,
    PlannerProviderDescriptor,
    PlannerProviderKind,
    RequirementPlannerService,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import SecretLoader
from image_correction.vlm_backends import (
    bound_backend,
    local_backend_override,
    planner_writer_role,
    role_readings,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)
from image_correction.vlm_providers import provider_entry
from image_correction.vlm_runtime import VlmStageRole
from image_correction.vlm_selection import STAGE_TO_ROLE

if TYPE_CHECKING:
    from image_correction.auto_references import ReceivingEditor

ClientContextFactory = Callable[[], AbstractContextManager[QwenClient]]
AsyncClientContextFactory = Callable[
    [float, float],
    AbstractAsyncContextManager[AsyncQwenClient],
]


@dataclass(slots=True)
class RequirementAuditRuntime:
    """Owned pre-editor runtime with deterministic managed-service shutdown."""

    coordinator: RequirementAuditCoordinator
    planner: RequirementPlannerService
    auditor: QwenAuditService
    gemini_call_ledger: GeminiCallLedger | None
    claude_call_ledger: ClaudeCallLedger | None = field(repr=False, default=None)
    # The merged intent service shares the configured planner-stage lease with generation.
    merged_service: MergedVlmService | None = field(repr=False, default=None)
    merged_edit_target: MergedTarget | None = field(repr=False, default=None)
    # T-LANG-MODEL-FIRST: the operator paths' second reader (reviewed fork, relation envelope). It
    # leases the profile's configured VLM client, the same one the keyword negation judge leases;
    # None unless ``language_fields.reviewed_second_reader.mode`` is ``judge``.
    second_reader: NegationJudgeCallable | None = field(repr=False, default=None)
    # Decision 589, reader 2 of a model-stated image number: the judge of the profile's
    # ``language_fields.image_reader.role``; None unless ``image_reader.mode`` is ``judge``.
    image_reader: NegationJudgeCallable | None = field(repr=False, default=None)
    model_text_reader: ModelTextReader | None = field(repr=False, default=None)
    # The evidence of each reader (``reader_judges.reader_identity_record``: provider, model, the
    # relation to the intent ledger's author, ``same_model``); None while that reader is off.
    second_reader_identity: dict[str, Any] | None = field(repr=False, default=None)
    image_reader_identity: dict[str, Any] | None = field(repr=False, default=None)
    count_reader_capture: CountReaderFailureCapture | None = field(repr=False, default=None)
    _managed_clients: ManagedQwenClientPool | None = field(repr=False, default=None)
    _async_managed_clients: AsyncManagedQwenClientPool | None = field(repr=False, default=None)
    _async_merged_managed_clients: AsyncManagedQwenClientPool | None = field(
        repr=False, default=None
    )
    _closed: bool = field(init=False, repr=False, default=False)
    _close_lock: Lock = field(init=False, repr=False, default_factory=Lock)

    @property
    def managed_clients(self) -> ManagedQwenClientPool | None:
        """The owned synchronous managed Qwen pool, or ``None`` for an external endpoint.

        Public seam (WP10 QA P3-4) so a caller can share this pool, and so one managed
        server, with another stage; the runtime keeps ownership and stops it on close.
        """

        return self._managed_clients

    def close(self) -> None:
        """Stop any owned managed Qwen pool after its active leases drain."""

        with self._close_lock:
            if self._closed:
                return
            close_auditor = getattr(self.auditor, "close", None)
            if callable(close_auditor):
                close_auditor()
            if self._managed_clients is not None:
                self._managed_clients.stop()
            self._closed = True

    def __enter__(self) -> RequirementAuditRuntime:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    async def aclose(self) -> None:
        """Drain cancellation cleanup without blocking the event loop, then stop."""

        if self._async_managed_clients is not None:
            await self._async_managed_clients.drain_cleanup()
        if self._async_merged_managed_clients is not None:
            await self._async_merged_managed_clients.drain_cleanup()
        await run_non_abandonable_thread(self.close)

    def cancel(self, request_id: str) -> None:
        """Interrupt one active synchronous audit without stopping sibling requests."""

        cancel = getattr(self.auditor, "cancel", None)
        if callable(cancel):
            cancel(request_id)

    async def __aenter__(self) -> RequirementAuditRuntime:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()


def gemini_call_ledger_from_runtime(resolved: ResolvedRuntimeSettings) -> GeminiCallLedger:
    """Open the one configured project-local ledger shared by Gemini roles."""

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    planner = resolved.settings.requirement_planner
    if planner is None:
        raise ValueError("requirement planning is not configured")
    gemini = resolved.settings.editor.gemini
    # Without a configured Gemini editor the image-edit role has no limit and is refused.
    image_edit_limit = ledger_ceiling(gemini.max_calls_per_run) if gemini is not None else None
    return GeminiCallLedger(
        resolved.project_paths.root,
        planner.gemini_call_ledger_path,
        sqlite_policy=planner.sqlite_policy,
        image_edit_limit=image_edit_limit,
        planner_limit=ledger_ceiling(planner.gemini_planner_logical_call_limit),
        allow_inactive_planner_history=planner.planner_provider_id != PROVIDER_GEMINI,
        busy_timeout_ms=planner.gemini_ledger_busy_timeout_ms,
    )


def requirement_audit_runtime_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    qwen_client_context: ClientContextFactory | None = None,
    qwen_planner_client_context: AsyncClientContextFactory | None = None,
    managed_pool: QwenSupervisorPool | None = None,
    managed_client_context_builder: ManagedClientContextBuilder | None = None,
    async_managed_client_context_builder: AsyncManagedClientContextBuilder | None = None,
    gemini_client_factory: GeminiClientFactory | None = None,
    claude_client_factory: ClaudeClientFactory | None = None,
    gemini_vlm_client_factory: Any | None = None,
    secret_loader: SecretLoader | None = None,
    pre_review_check: Callable[
        [AuditPlan, CorrectionGateInvocation], bool | str | PromptPreflightEvidence
    ]
    | None = None,
    auto_reference_client_factory: Callable[[], AutoReferenceKnowledgeClient] | None = None,
    merged_target: MergedTarget | None = None,
    merged_transport: MergedVlmTransport | None = None,
    region_replan: RegionReplanHook | None = None,
    rewrite_fit_check: Callable[[AuditPlan, CorrectionGateInvocation, RewrittenIntent], bool]
    | None = None,
) -> RequirementAuditRuntime:
    """Compose the non-executable planner/audit gate without starting a service.

    A supplied ``qwen_client_context`` is a test or embedding seam.  Production
    callers omit it: a managed profile owns an inert supervisor pool, while an
    external profile opens one configured HTTPS client per leased request.

    ``merged_vlm.mode: on`` replaces the planner call by one merged intent call before reference
    retrieval. The edit prompt target is required. ``merged_transport`` is a test seam;
    production leases the configured planner-stage Qwen client.
    """

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    from image_correction.vlm_selection import connection_payload, identity_digest, role_settings

    settings = resolved.settings
    planner_settings = settings.requirement_planner
    if planner_settings is None:
        raise ValueError("requirement planning is not configured")
    if not planner_settings.enabled:
        raise ValueError("requirement planning is disabled")
    merged_on = settings.merged_vlm is not None and settings.merged_vlm.mode == "on"
    if merged_on:
        require_merged_inputs(planner_settings.planner_provider_id, merged_target, "edit")
    # Decision 322: a cloud planner backend executes one reserved logical call, so a larger
    # configured count is refused before any effect (one-shot runs skip the correction service).
    if settings.correction is not None:
        require_supported_cloud_logical_calls(
            "fallback planner", settings.correction.cloud_budget.max_planner_logical_calls
        )
    source_resolved = resolved
    planner_override = local_backend_override(settings, "edit_planner", "planner")
    planner_role_kwargs: dict[str, Any] = (
        {} if planner_override is None else {"backend_role": planner_override}
    )
    resolved = role_settings(resolved, "planner", **planner_role_kwargs)
    settings = resolved.settings
    vision = settings.require_vision()

    if vision.model_alias == QWEN4_LMF691_MODEL_ID:
        if (
            managed_pool is None
            or qwen_client_context is not None
            or qwen_planner_client_context is not None
            or managed_client_context_builder is not None
            or async_managed_client_context_builder is not None
        ):
            raise ValueError("the Qwen4 measurement needs its proved managed pool")
        managed_pool.require_measurement_configuration(resolved)
        ledger_path = resolved.project_paths.resolve(
            planner_settings.gemini_call_ledger_path, approved_directories={".tmp", "runs"}
        )
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Claim this local diagnostic's unused ledger before any other runner can use it.
            with ledger_path.open("xb"):
                pass
        except FileExistsError:
            raise ValueError("the Qwen4 measurement needs an unused isolated ledger") from None

    managed_clients: ManagedQwenClientPool | None = None
    async_managed_clients: AsyncManagedQwenClientPool | None = None
    async_merged_managed_clients: AsyncManagedQwenClientPool | None = None
    client_context: ClientContextFactory
    planner_client_context: AsyncClientContextFactory
    client_context = qwen_client_context or _external_qwen_client_context_factory(source_resolved)
    if qwen_client_context is None and vision.deployment_mode == "managed_local":
        managed_clients = managed_qwen_client_pool_from_settings(
            resolved,
            pool=managed_pool,
            client_context_builder=managed_client_context_builder,
            **planner_role_kwargs,
        )

    if qwen_planner_client_context is not None:
        planner_client_context = qwen_planner_client_context
        cleanup_reserve_seconds = planner_settings.cleanup_timeout_seconds
    elif vision.deployment_mode == "managed_local":
        if managed_clients is None:
            managed_clients = managed_qwen_client_pool_from_settings(
                resolved,
                pool=managed_pool,
                client_context_builder=managed_client_context_builder,
                **planner_role_kwargs,
            )
        async_managed_clients = async_managed_qwen_client_pool_from_settings(
            resolved,
            pool=managed_clients.pool,
            stage="planner",
            client_context_builder=async_managed_client_context_builder,
            **planner_role_kwargs,
        )
        planner_client_context = async_managed_clients.lease
        if (
            async_managed_clients.cleanup_reserve_seconds
            >= planner_settings.cleanup_timeout_seconds
        ):
            raise ValueError("planner cleanup timeout cannot cover managed Qwen teardown")
        cleanup_reserve_seconds = planner_settings.cleanup_timeout_seconds
    else:
        planner_client_context = _external_async_qwen_client_context_factory(
            resolved, **planner_role_kwargs
        )
        cleanup_reserve_seconds = planner_settings.cleanup_timeout_seconds

    if managed_clients is None and qwen_client_context is None:
        # The planner may be external while a different role selects the one managed backend.
        # Build one inert shared pool for that connection, never one per request or per role.
        source = source_resolved.settings
        targets = (
            (role, index if not reading.shared else None)
            for role, reading in role_readings(source).items()
            for index in range(1 if reading.shared else len(reading.members))
        )
        for role, index in targets:
            backend = bound_backend(source, role, member_index=index)
            if backend is None or backend.provider != PROVIDER_LOCAL:
                continue
            connection = backend.connection
            if connection == "vision":
                managed_role = source.require_vision().deployment_mode == "managed_local"
            else:
                assert connection is not None and source.vlm is not None
                managed_role = (
                    source.vlm.connections[connection]["deployment_mode"] == "managed_local"
                )
            if managed_role:
                managed_clients = managed_qwen_client_pool_from_settings(
                    source_resolved,
                    pool=managed_pool,
                    client_context_builder=managed_client_context_builder,
                    backend_role=role,
                    member_index=index,
                )
                break

    if qwen_client_context is None:

        def legacy_audit_context() -> AbstractContextManager[QwenClient]:
            audit_stage = role_settings(source_resolved, "audit").settings.require_vision()
            if audit_stage.deployment_mode == "managed_local":
                if managed_clients is None or managed_clients.connection_digest != identity_digest(
                    connection_payload(audit_stage)
                ):
                    raise ValueError("managed audit stage needs its configured backend pool")
                return managed_clients.lease_factory("audit")()
            return _external_qwen_client_context_factory(source_resolved)()

        client_context = legacy_audit_context

    qwen = QwenRequirementPlannerProvider(
        descriptor=_qwen_descriptor(resolved, backend_role=planner_override),
        client_context=planner_client_context,
        request_timeout_seconds=vision.request_timeout_seconds,
        cleanup_reserve_seconds=cleanup_reserve_seconds,
        local_reply_artifact_sha256=qwen_artifact_identity(resolved, backend_role=planner_override),
    )
    named_edit = getattr(settings, "named_edit_verification", None) is not None
    ledger = None if named_edit else gemini_call_ledger_from_runtime(resolved)
    # Decision 1011: exactly one planner backend is composed (the profile's binding); the others are
    # never instantiated, so no model loads and no client is built, and a failure of this one ends
    # in a planner error, never in another provider.
    planner_provider = planner_settings.planner_provider_id
    primary: PlannerProvider = qwen
    primary_repair_attempts = 0
    primary_fresh_attempts = 0
    primary_safety_reask_attempts = 0
    factory = provider_entry(planner_provider).planner_factory
    if factory is not None:
        (
            primary,
            primary_repair_attempts,
            primary_fresh_attempts,
            primary_safety_reask_attempts,
        ) = factory(source_resolved)
    elif planner_provider == PROVIDER_GEMINI:
        gemini_planner = planner_settings.gemini_planner
        if ledger is None:
            raise ValueError("named edit does not grant a Gemini planner")
        gemini_settings = settings.editor.gemini
        if gemini_settings is None:
            raise ValueError("a Gemini planner backend requires configured editor credentials")
        assert gemini_planner is not None
        gemini_position: GeminiPlannerPosition = "primary"
        primary = GeminiLedgerPlannerProvider(
            position=gemini_position,
            provider=GeminiFlashLitePlannerProvider(
                GeminiFlashLitePlannerSettings(
                    model_id=gemini_planner.model,
                    secret_path=_secret_path(gemini_settings.api_key_file),
                    timeout_seconds=planner_settings.request_timeout_seconds,
                    max_response_bytes=planner_settings.max_response_bytes,
                    sampling_temperature=gemini_planner.sampling_temperature,
                    response_format_mode=gemini_planner.response_format_mode,
                    max_output_tokens=gemini_planner.max_output_tokens,
                    image_transfer=gemini_planner.image_transfer,
                    trust_env=gemini_planner.trust_env,
                ),
                secret_loader or SecretLoader(resolved.project_paths),
                _gemini_descriptor(gemini_planner.model),
                position=gemini_position,
                client_factory=gemini_client_factory,
            ),
            call_ledger=ledger,
            max_safe_transport_attempts=1 + gemini_planner.transport_retries,
            timeout_seconds=planner_settings.request_timeout_seconds,
        )
        primary_repair_attempts = gemini_planner.repair_attempts
    claude_settings = getattr(settings, "claude", None)
    claude_ledger = None
    claude_client: ClaudeStageClient | None = None
    transfer_window_check = None if named_edit else store_transfer_window_check(resolved)
    if claude_settings is not None and claude_settings.enabled:
        if transfer_window_check is not None:
            transfer_window_check()
        if named_edit:
            claude_client = NamedEditStageClient(
                resolved,
                phase="planner",
                client_factory=claude_client_factory,
                secret_loader=secret_loader,
            )
        else:
            claude_ledger = ClaudeCallLedger(resolved.project_paths, claude_settings.ledger)
            claude_client = claude_stage_client_from_settings(
                resolved,
                ledger=claude_ledger,
                client_factory=claude_client_factory,
                secret_loader=secret_loader,
            )
        if planner_provider == PROVIDER_CLAUDE:
            primary = ClaudeRequirementPlannerProvider(claude_client)
            primary_repair_attempts = claude_settings.roles.planner_primary.repair_attempts
            primary_fresh_attempts = (
                claude_settings.roles.planner_primary.max_fresh_attempts_after_unusable_reply
            )
            primary_safety_reask_attempts = (
                claude_settings.roles.planner_primary.max_fresh_attempts_after_safety_block
            )
    if planner_provider == PROVIDER_CLAUDE and not isinstance(
        primary, ClaudeRequirementPlannerProvider
    ):
        raise ValueError("a Claude planner backend requires the enabled claude block")
    # T-FOLD-RISKS (decision 562): ``off`` composes no second key at all (flag-only fold).
    fold_check = planner_settings.edit_fold_check
    language_fields = planner_settings.language_fields
    # T-LANG-MODEL-FIRST: a listed identity is proven by its pinned report before anything starts;
    # a stale or substituted report refuses the profile. The stage and the reviewed fork read the
    # same list from the settings they already hold. A local report must name the weights of
    # the actual ledger writer, including an independently bound merged backend. A Gemini
    # report must name the client pin this runtime enforces.
    author_role = planner_writer_role(source_resolved.settings)
    author = bound_backend(source_resolved.settings, author_role)
    active = resolved.settings.vision
    if author is not None:
        active = (
            source_resolved.settings.local_verifier_vision(author_role)
            if author.provider == PROVIDER_LOCAL
            else None
        )
    verify_authority_entries(
        [
            (item.provider_id, item.model, item.report_path, item.report_sha256)
            for item in language_fields.authority
        ],
        resolved.project_paths,
        local_artifacts=(
            None
            if active is None or active.model_alias == QWEN4_LMF691_MODEL_ID
            else (active.gguf_sha256, active.mmproj_sha256)
        ),
        gemini_client_pin=GEMINI_API_ORIGIN,
    )
    order_check_timeout = fold_check.timeout_seconds if fold_check.mode == "cross_check" else None
    generation = resolved.settings.generation_pipeline
    predicate_generation = (
        generation is not None and generation.acceptance.predicate_negatives == "predicate"
    )
    planner = RequirementPlannerService(
        primary=primary,
        max_concurrency=planner_settings.max_concurrent_requests,
        max_queue_size=planner_settings.max_queue_depth,
        timeout_seconds=planner_settings.request_timeout_seconds,
        cleanup_timeout_seconds=planner_settings.cleanup_timeout_seconds,
        max_response_bytes=planner_settings.max_response_bytes,
        include_source_image=planner_settings.include_source_image,
        primary_repair_attempts=primary_repair_attempts,
        primary_fresh_attempts=primary_fresh_attempts,
        primary_safety_reask_attempts=primary_safety_reask_attempts,
        # Protocol-bound floor: a cloud planner backend has no local attempts; the value is never
        # read there.
        local_attempts=planner_settings.local_attempts or 1,
        max_attempts=planner_settings.max_attempts,
        failure_capture=planner_failure_capture_from_settings(
            resolved.project_paths, planner_settings, resolved.settings.capture_neighbours()
        ),
        order_check_timeout_seconds=order_check_timeout,
        language_fields_mode=language_fields.mode,
        predicate_generation=predicate_generation,
        scoped_generation=(
            resolved.settings.count_verification is not None
            and resolved.settings.count_verification.generation is not None
        ),
        wire_revision=planner_settings.wire_revision,
        stage_count_review=planner_settings.count_verdict.route == "reader",
        language_fields_max_quote_characters=(
            language_fields.max_quote_characters if language_fields.mode == "required" else None
        ),
    )
    merged_step: MergedEditPlanner | None = None
    merged_service: MergedVlmService | None = None
    if merged_on:
        assert settings.merged_vlm is not None
        assert merged_target is not None
        merged_override = local_backend_override(settings, "merged_vlm", "planner")
        merged_binding = bound_backend(settings, "merged_vlm")
        merged_local = merged_binding is not None and merged_binding.provider == PROVIDER_LOCAL
        merged_resolved = role_settings(source_resolved, "planner", backend_role=merged_override)
        merged_vision = merged_resolved.settings.require_vision()
        merged_context = planner_client_context
        if (merged_override is not None or planner_override is not None) and (
            merged_transport is None or (merged_local and order_check_timeout is not None)
        ):
            if merged_vision.deployment_mode == "managed_local":
                if managed_clients is None:
                    raise ValueError("managed merged VLM needs its configured backend pool")
                if managed_clients.connection_digest != identity_digest(
                    connection_payload(merged_vision)
                ):
                    raise ValueError("managed merged VLM needs its configured backend pool")
                async_merged_managed_clients = async_managed_qwen_client_pool_from_settings(
                    merged_resolved,
                    pool=managed_clients.pool,
                    stage="planner",
                    client_context_builder=async_managed_client_context_builder,
                    backend_role=merged_override,
                )
                if async_merged_managed_clients.cleanup_reserve_seconds >= cleanup_reserve_seconds:
                    raise ValueError("merged cleanup timeout cannot cover managed Qwen teardown")
                merged_context = async_merged_managed_clients.lease
            else:
                merged_context = _external_async_qwen_client_context_factory(
                    source_resolved, backend_role=merged_override
                )
        merged_descriptor = _qwen_descriptor(source_resolved, backend_role=merged_override)
        fold_provider = qwen
        if merged_local and order_check_timeout is not None:
            fold_provider = QwenRequirementPlannerProvider(
                descriptor=merged_descriptor,
                client_context=merged_context,
                request_timeout_seconds=merged_vision.request_timeout_seconds,
                cleanup_reserve_seconds=cleanup_reserve_seconds,
            )
        merged_service = MergedVlmService(
            transport=merged_transport
            or QwenMergedTransport(
                descriptor=merged_descriptor,
                client_context=merged_context,
                request_timeout_seconds=settings.merged_vlm.local_timeout_seconds,
            ),
            settings=settings.merged_vlm,
            planning=MergedPlanningLimits.from_settings(
                planner_settings, predicate_generation=predicate_generation
            ),
            attesting_providers=settings.verification.attesting_providers,
            independence_scope=settings.verification.independence_scope,
            failure_capture=planner_failure_capture_from_settings(
                resolved.project_paths, planner_settings, resolved.settings.capture_neighbours()
            ),
            # The merged role's own metered primary grant (decision 1011), on its bound lane only.
            escalation=_merged_route(
                resolved,
                provider=None if merged_binding is None else merged_binding.provider,
                claude_client=claude_client,
                claude_ledger=claude_ledger,
                gemini_client_factory=gemini_vlm_client_factory,
            ),
            order_check=(
                None
                if order_check_timeout is None
                else MergedOrderCheck(provider=fold_provider, timeout_seconds=order_check_timeout)
            ),
        )
        merged_step = MergedEditPlanner(
            service=merged_service,
            target=merged_target,
            leak_min_span_bytes=settings.merged_vlm.reference_leak_min_span_bytes,
            candidate_check=settings.merged_vlm.candidate_check,
        )
    editor_placed = _editor_placed_enabled(resolved)
    # Decision 555: exactly one audit provider is composed, the profile's (no fallback across
    # providers); the others are never instantiated, so no model loads and no client is built.
    audit_provider = planner_settings.audit_provider_id
    audit_client_context: Callable[[], AbstractContextManager[Any]] = client_context
    audit_model_id: str | None = None
    audit_override: str | None = None
    if audit_provider == PROVIDER_CLAUDE:
        if claude_settings is None or (not named_edit and claude_ledger is None):
            raise ValueError("the Claude audit requires the enabled claude block")
        audit_client_context = claude_audit_context_factory(
            resolved,
            ledger=claude_ledger,
            client_factory=claude_client_factory,
            secret_loader=secret_loader,
        )
        audit_model_id = claude_settings.model_id
    elif audit_provider == PROVIDER_GEMINI:
        gemini_block = settings.gemini_vlm
        if gemini_block is None:
            raise ValueError("the Gemini audit requires the enabled gemini_vlm block")
        audit_client_context = gemini_audit_context_factory(
            resolved, client_factory=gemini_vlm_client_factory, secret_loader=secret_loader
        )
        audit_model_id = gemini_block.model
    elif audit_provider == PROVIDER_OPENAI:
        openai_block = settings.openai_vlm
        if openai_block is None:
            raise ValueError("the OpenAI audit requires the configured OpenAI window")
        audit_client_context = partial(openai_audit_client_context, resolved)
        audit_model_id = openai_block.model
    elif audit_provider != PROVIDER_LOCAL:
        raise ValueError("the audit provider is unsupported")
    else:
        audit_override = local_backend_override(settings, "audit", "audit")
        if audit_override is not None:
            audit_selected = role_settings(resolved, "audit", backend_role=audit_override)
            if audit_selected.settings.require_vision().deployment_mode == "managed_local":
                if managed_clients is None:
                    raise ValueError("managed audit needs its configured backend pool")
                audit_client_context = managed_clients.lease_factory(
                    "audit", backend_role=audit_override
                )
            else:
                audit_client_context = _external_stage_context_factory(
                    resolved, "audit", backend_role=audit_override
                )
    auditor = QwenAuditService(
        paths=resolved.project_paths,
        renderer=VlmPromptRenderer(resolved.project_paths.root),
        client_context=audit_client_context,
        provider_id=audit_provider,
        configured_model_id=audit_model_id,
        backend=bound_backend(source_resolved.settings, "audit"),
        failure_capture=audit_reply_capture_from_settings(
            resolved.project_paths, planner_settings, resolved.settings.capture_neighbours()
        ),
        protocol=planner_settings.audit_protocol,
        not_applicable_kinds=(
            planner_settings.audit_not_applicable_kinds
            if planner_settings.audit_protocol == "observation_first_v1"
            else None
        ),
        # R3 S8: without a semantic guard no proposal can ever be attested, so the
        # placement call is not spent; the stop keeps ``placement_not_configured``.
        # Editor-placed ADD (289a) sends no boxes, so no placement call is made.
        placement=(
            None
            if settings.placement_semantic_guard is None or editor_placed
            else placement_limits_from_settings(
                settings.placement_planning,
                settings.placement_semantic_guard,
                ordinal_requests=_ordinal_requests_enabled(resolved),
                automatic=_automatic_add_on(resolved),
                planning_budget_seconds=_placement_budget_seconds(resolved),
            )
        ),
        editor_placed=editor_placed,
        count_removal=_count_removal_limits(resolved),
    )
    language_fields_block = planner_settings.language_fields
    second_reader: NegationJudgeCallable | None = None
    image_reader: NegationJudgeCallable | None = None
    second_reader_identity: dict[str, Any] | None = None
    image_reader_identity: dict[str, Any] | None = None
    model_text_reader: ModelTextReader | None = None
    if (
        language_fields_block.reviewed_second_reader.mode == "judge"
        or language_fields_block.image_reader.mode == "judge"
        or language_fields_block.model_text_reader.mode == "judge"
    ):
        # Decision 589: compare each reader against the selected standalone or merged writer.
        local_identity = ReaderIdentity(
            PROVIDER_LOCAL, _qwen_descriptor(resolved, backend_role=planner_override).model_id
        )
        claude_identity = (
            ReaderIdentity(PROVIDER_CLAUDE, claude_settings.model_id)
            if claude_settings is not None and claude_settings.enabled
            else None
        )
        gemini_block_settings = settings.gemini_vlm
        gemini_identity = (
            ReaderIdentity(PROVIDER_GEMINI, gemini_block_settings.model)
            if gemini_block_settings is not None and gemini_block_settings.enabled
            else None
        )
        writer = bound_backend(settings, planner_writer_role(settings))
        planners = (
            (ReaderIdentity(writer.provider, writer.model_id),)
            if writer is not None
            else planner_identities(
                planner_provider,
                local=local_identity,
                claude=claude_identity,
                gemini=gemini_identity,
            )
        )
        reader_stages = reader_stage_clients(
            source_resolved,
            planner_context=client_context,
            managed_clients=managed_clients,
            context_injected=qwen_client_context is not None,
        )
        if audit_provider == PROVIDER_LOCAL and audit_override is None:
            assert settings.vlm is not None
            reader_stages["audit"] = ReaderStageClient(
                PROVIDER_LOCAL, settings.vlm.descriptor("audit").model_id, audit_client_context
            )
        # A cloud reader is chosen by its own ``provider_id`` (not by the audit provider) and reads
        # through a client of that provider's ``reader`` role or stage (its own ledger window,
        # decision 589), so it is built only when a reader names it.
        readers = (
            language_fields_block.reviewed_second_reader,
            language_fields_block.image_reader,
            language_fields_block.model_text_reader,
        )
        wanted = {reader.provider_id for reader in readers if reader.mode == "judge"}
        cloud_readers: dict[str, ReaderStageClient] = {}
        if PROVIDER_CLAUDE in wanted and not named_edit:
            if claude_ledger is None or claude_settings is None:
                raise ValueError("a Claude reader requires the enabled claude block")
            cloud_readers[PROVIDER_CLAUDE] = ReaderStageClient(
                PROVIDER_CLAUDE,
                claude_settings.model_id,
                claude_audit_context_factory(
                    resolved,
                    ledger=claude_ledger,
                    client_factory=claude_client_factory,
                    secret_loader=secret_loader,
                    role="reader",
                ),
            )
        if PROVIDER_GEMINI in wanted:
            if gemini_block_settings is None:
                raise ValueError("a Gemini reader requires the enabled gemini_vlm block")
            cloud_readers[PROVIDER_GEMINI] = ReaderStageClient(
                PROVIDER_GEMINI,
                gemini_block_settings.model,
                gemini_reader_context_factory(
                    resolved, client_factory=gemini_vlm_client_factory, secret_loader=secret_loader
                ),
            )

        def reader_clients(surface: ReaderSurface) -> dict[str, ReaderStageClient]:
            reader = getattr(language_fields_block, surface)
            openai_reader = _openai_reader_client(source_resolved, surface, reader)
            if openai_reader is not None:
                return {openai_reader.provider_id: openai_reader}
            if not named_edit:
                return cloud_readers
            if reader.mode != "judge" or reader.provider_id != PROVIDER_CLAUDE:
                return {}
            if claude_settings is None:
                raise ValueError("named edit reader has no Claude profile")
            return {
                PROVIDER_CLAUDE: ReaderStageClient(
                    PROVIDER_CLAUDE,
                    claude_settings.model_id,
                    claude_audit_context_factory(
                        resolved,
                        ledger=None,
                        client_factory=claude_client_factory,
                        secret_loader=secret_loader,
                        role="reader",
                        named_reader=surface,
                    ),
                ),
            }

        second_reader, second_reader_identity = reader_from_settings(
            "reviewed_second_reader",
            language_fields_block.reviewed_second_reader,
            stage_clients=role_reader_stages(
                resolved,
                language_fields_block.reviewed_second_reader,
                "reviewed_second_reader",
                reader_stages,
                managed_clients,
            ),
            cloud_clients=reader_clients("reviewed_second_reader"),
            planners=planners,
            profile_allow_cloud=settings.policy.allow_cloud is True,
        )
        image_reader, image_reader_identity = reader_from_settings(
            "image_reader",
            language_fields_block.image_reader,
            stage_clients=role_reader_stages(
                resolved,
                language_fields_block.image_reader,
                "image_reader",
                reader_stages,
                managed_clients,
            ),
            cloud_clients=reader_clients("image_reader"),
            planners=planners,
            profile_allow_cloud=settings.policy.allow_cloud is True,
        )
        model_text_reader = model_text_reader_from_clients(
            language_fields_block.model_text_reader,
            stage_clients=role_reader_stages(
                resolved,
                language_fields_block.model_text_reader,
                "model_text_reader",
                reader_stages,
                managed_clients,
            ),
            cloud_clients=reader_clients("model_text_reader"),
            profile_allow_cloud=settings.policy.allow_cloud is True,
            max_envelope_bytes=planner_settings.max_response_bytes,
        )
    count_reader_capture = count_reader_failure_capture_from_settings(
        resolved.project_paths, planner_settings, resolved.settings.capture_neighbours()
    )
    return RequirementAuditRuntime(
        coordinator=RequirementAuditCoordinator(
            planner=planner,
            auditor=auditor,
            transfer_window_check=transfer_window_check,
            pre_review_check=pre_review_check,
            region_replan=region_replan,
            rewrite_fit_check=rewrite_fit_check,
            auto_references=auto_reference_stage_from_settings(
                source_resolved,
                planner_settings=planner_settings,
                client_context=client_context,
                client_factory=auto_reference_client_factory,
                placement_client_context=audit_client_context,
                placement_provider_id=audit_provider,
                gemini_vlm_client_factory=gemini_vlm_client_factory,
                secret_loader=secret_loader,
                model_text_reader=model_text_reader,
                second_reader=second_reader,
                second_reader_identity=second_reader_identity,
                selector_managed_clients=managed_clients,
                span_splitter=edit_span_splitter(
                    source_resolved,
                    planner_settings,
                    planner_context=client_context,
                    managed_clients=managed_clients,
                    context_injected=qwen_client_context is not None,
                ),
            ),
            merged=merged_step,
            clarification_max_characters=_clarification_limit(resolved),
            image_reader=image_reader,
            image_reader_settings=language_fields_block.image_reader,
            image_reader_identity=image_reader_identity,
            count_reader=second_reader,
            count_reader_identity=second_reader_identity,
            count_reader_settings=(
                planner_settings if planner_settings.count_verdict.route == "reader" else None
            ),
            count_reader_capture=count_reader_capture,
        ),
        planner=planner,
        auditor=auditor,
        gemini_call_ledger=ledger,
        claude_call_ledger=claude_ledger,
        merged_service=merged_service,
        merged_edit_target=merged_target if merged_service is not None else None,
        second_reader=second_reader,
        image_reader=image_reader,
        model_text_reader=model_text_reader,
        second_reader_identity=second_reader_identity,
        image_reader_identity=image_reader_identity,
        count_reader_capture=count_reader_capture,
        _managed_clients=managed_clients,
        _async_managed_clients=async_managed_clients,
        _async_merged_managed_clients=async_merged_managed_clients,
    )


@dataclass(frozen=True, slots=True)
class ReaderStageClient:
    """One wired VLM stage a reader can read on: its provider id, model id and leased client."""

    provider_id: str
    model_id: str
    context: Callable[[], AbstractContextManager[Any]]


def edit_span_splitter(
    resolved: ResolvedRuntimeSettings,
    planner_settings: RequirementPlannerSettings,
    *,
    planner_context: Callable[[], AbstractContextManager[Any]],
    managed_clients: ManagedQwenClientPool | None,
    context_injected: bool,
) -> QwenStageSplitter | None:
    """C11 e3 (Q2): the edit path's span splitter on the local ``planner`` stage client.

    Composed only while a split can run (``language_fields.mode required`` and a positive
    ``mixed_span_repair_max_calls``). Its identity is the stage descriptor's model, and the stage
    splits only a ledger that identity produced (checked per call). With no local planner stage
    (no ``vlm`` selection, or a stage on another connection) it is ``None``, so a disputed
    requirement is recorded ``split_route_unsupported``. There is no cloud split.
    """

    fields = planner_settings.language_fields
    if fields.mode != "required" or not fields.mixed_span_repair_max_calls:
        return None
    role = planner_writer_role(resolved.settings)
    backend = bound_backend(resolved.settings, role)
    if backend is not None and backend.provider != PROVIDER_LOCAL:
        return None
    override = local_backend_override(resolved.settings, role, "planner")
    if backend is not None and override is not None:
        from image_correction.vlm_selection import role_settings

        selected = role_settings(resolved, "planner", backend_role=override)
        if selected.settings.require_vision().deployment_mode == "managed_local":
            if managed_clients is None:
                return None
            context = managed_clients.lease_factory("planner", backend_role=override)
        else:
            context = _external_stage_context_factory(resolved, "planner", backend_role=override)
        return QwenStageSplitter(context, PROVIDER_LOCAL, backend.model_id)
    stage = reader_stage_clients(
        resolved,
        planner_context=planner_context,
        managed_clients=managed_clients,
        context_injected=context_injected,
    ).get("planner")
    if stage is None or stage.provider_id != PROVIDER_LOCAL:
        return None
    return QwenStageSplitter(stage.context, stage.provider_id, stage.model_id)


def reader_stage_clients(
    resolved: ResolvedRuntimeSettings,
    *,
    planner_context: Callable[[], AbstractContextManager[Any]],
    managed_clients: ManagedQwenClientPool | None,
    context_injected: bool,
) -> dict[str, ReaderStageClient]:
    """One local client per VLM stage the profile selects and this assembly can lease.

    The model id is the stage's own descriptor (``vlm.roles`` -> ``vlm.providers``). A managed or
    injected client serves the planner's connection only, so a stage on another connection has no
    client here and is left out (a reader that names it is refused, never read on the planner's
    model). An external deployment resolves each stage's own connection per call. The audit stage
    is added by the caller because its provider can be a cloud one.
    """

    selected = resolved.settings.vlm
    if selected is None:
        return {}
    stages: dict[str, ReaderStageClient] = {}
    backend = bound_backend(resolved.settings, "edit_planner")
    planner_connection = (
        backend.connection
        if backend is not None and backend.provider == PROVIDER_LOCAL
        else selected.descriptor("planner").connection
    )
    for stage, role in STAGE_TO_ROLE.items():
        provider = getattr(selected.roles, role)
        if provider is None:
            continue
        descriptor = selected.providers[provider]
        if context_injected:
            if descriptor.connection != planner_connection:
                continue
            context = planner_context
        elif descriptor.endpoint_mode == "managed_local":
            if managed_clients is None:
                continue
            from image_correction.vlm_selection import (
                connection_payload,
                identity_digest,
                role_settings,
            )

            role_vision = role_settings(resolved, stage).settings.require_vision()
            if managed_clients.connection_digest != identity_digest(
                connection_payload(role_vision)
            ):
                continue
            context = managed_clients.lease_factory(cast(VlmStageRole, stage))
        else:
            context = _external_stage_context_factory(resolved, cast(VlmStageRole, stage))
        stages[stage] = ReaderStageClient(PROVIDER_LOCAL, descriptor.model_id, context)
    return stages


def _external_stage_context_factory(
    resolved: ResolvedRuntimeSettings, stage: VlmStageRole, *, backend_role: str | None = None
) -> ClientContextFactory:
    @contextmanager
    def context() -> Iterator[QwenClient]:
        kwargs: dict[str, Any] = {} if backend_role is None else {"backend_role": backend_role}
        with qwen_client_from_settings(resolved, stage=stage, **kwargs) as client:
            yield client

    return context


def role_reader_stages(
    resolved: ResolvedRuntimeSettings,
    reader: ReviewedSecondReaderSettings | ImageReaderSettings,
    role: str,
    stages: Mapping[str, ReaderStageClient],
    managed: ManagedQwenClientPool | None,
) -> Mapping[str, ReaderStageClient]:
    """A reader with its own backend keeps its prompt stage and its own client identity."""
    if reader.mode != "judge" or reader.provider_id != PROVIDER_LOCAL:
        return stages
    override = local_backend_override(resolved.settings, role, reader.role)
    if override is None:
        return stages
    from image_correction.vlm_selection import role_settings

    backend = bound_backend(resolved.settings, role)
    assert backend is not None
    stage = cast(VlmStageRole, reader.role)
    selected = role_settings(resolved, stage, backend_role=override)
    if selected.settings.require_vision().deployment_mode == "managed_local":
        if managed is None:
            raise ValueError(f"managed {role} needs its configured backend pool")
        context = managed.lease_factory(stage, backend_role=override)
    else:
        context = _external_stage_context_factory(resolved, stage, backend_role=override)
    return {stage: ReaderStageClient(PROVIDER_LOCAL, backend.model_id, context)}


def reader_from_settings(
    name: str,
    settings: ReviewedSecondReaderSettings | ImageReaderSettings,
    *,
    stage_clients: Mapping[str, ReaderStageClient],
    cloud_clients: Mapping[str, ReaderStageClient],
    planners: Sequence[ReaderIdentity],
    profile_allow_cloud: bool,
) -> tuple[NegationJudgeCallable | None, dict[str, Any] | None]:
    """The judge and identity record of ``language_fields.<name>``, or ``(None, None)`` when off.

    ``provider_id`` ``local`` reads on the VLM stage ``role`` of ``stage_clients`` (provider, model
    and leased client); a cloud provider reads on its entry of ``cloud_clients`` (the ``reader``
    role or stage client of that provider, its own ledger window) whatever ``role`` says. A provider
    or role with no wired client is refused here rather than substituted, so a profile never
    silently reads on another model. The reader's relation to the ledger author is derived from the
    configured identities (decision 528): ``require_different_model`` refuses a ``same_model``
    reader, else the record states it (``same_model`` is always visible in the evidence).
    """

    stage = reader_stage_from_settings(
        name, settings, stage_clients=stage_clients, cloud_clients=cloud_clients
    )
    if stage is None:
        return None, None
    identity = ReaderIdentity(stage.provider_id, stage.model_id)
    relation = require_reader_independence(
        name, identity, planners, require_different_model=settings.require_different_model
    )
    judge = reader_judge(stage.provider_id, stage.context, profile_allow_cloud=profile_allow_cloud)
    return judge, reader_identity_record(
        identity, relation, require_different_model=settings.require_different_model
    )


def reader_stage_from_settings(
    name: str,
    settings: ReviewedSecondReaderSettings | ImageReaderSettings,
    *,
    stage_clients: Mapping[str, ReaderStageClient],
    cloud_clients: Mapping[str, ReaderStageClient],
) -> ReaderStageClient | None:
    """Shared reader selection; actual-writer relation is checked when model text is read."""
    if settings.mode == "off":
        return None
    if settings.provider_id == PROVIDER_LOCAL:
        stage = stage_clients.get(settings.role)
    else:
        stage = cloud_clients.get(settings.provider_id)
    if stage is None:
        raise ValueError(
            f"language_fields.{name} ({settings.provider_id}, role {settings.role}) "
            "has no wired client"
        )
    if stage.provider_id != settings.provider_id:
        raise ValueError(f"language_fields.{name} wired provider differs from its explicit policy")
    return stage


def _openai_reader_client(
    resolved: ResolvedRuntimeSettings,
    surface: str | None,
    settings: ReviewedSecondReaderSettings | ImageReaderSettings,
) -> ReaderStageClient | None:
    from contextlib import nullcontext

    from image_correction.vlm_provider_ids import PROVIDER_OPENAI

    if settings.mode != "judge" or settings.provider_id != PROVIDER_OPENAI:
        return None
    if surface not in ("reviewed_second_reader", "model_text_reader", "image_reader"):
        raise ValueError("this surface has no OpenAI reader grant")
    if resolved.settings.named_edit_verification is not None:
        raise ValueError("named edit cannot authorize an OpenAI reader")
    from image_correction.openai_reader_provider import OpenAIReader, ReaderRole

    reader = OpenAIReader(resolved, cast(ReaderRole, surface))
    return ReaderStageClient(PROVIDER_OPENAI, reader.model_id, lambda: nullcontext(reader))


def model_text_reader_from_clients(
    settings: ImageReaderSettings,
    *,
    stage_clients: Mapping[str, ReaderStageClient],
    cloud_clients: Mapping[str, ReaderStageClient],
    profile_allow_cloud: bool,
    max_envelope_bytes: int,
) -> ModelTextReader | None:
    stage = reader_stage_from_settings(
        "model_text_reader", settings, stage_clients=stage_clients, cloud_clients=cloud_clients
    )
    if stage is None:
        return None
    return ModelTextReader(
        settings,
        ReaderIdentity(stage.provider_id, stage.model_id),
        reader_judge(stage.provider_id, stage.context, profile_allow_cloud=profile_allow_cloud),
        max_envelope_bytes,
    )


def configured_model_text_reader(
    resolved: ResolvedRuntimeSettings,
    *,
    managed_clients: ManagedQwenClientPool | None,
    claude_client_factory: Any = None,
    gemini_client_factory: Any = None,
    secret_loader: SecretLoader | None = None,
) -> ModelTextReader | None:
    """Compose the same reader factory for a standalone enhancer, without opening a client."""
    planner = resolved.settings.requirement_planner
    if planner is None:
        return None
    settings = planner.language_fields.model_text_reader
    return _configured_text_reader(
        resolved,
        settings,
        max_envelope_bytes=planner.max_response_bytes,
        managed_clients=managed_clients,
        claude_client_factory=claude_client_factory,
        gemini_client_factory=gemini_client_factory,
        secret_loader=secret_loader,
        backend_role="model_text_reader",
    )


def _store_reader_settings(block: StoreTransferReaderSettings) -> ImageReaderSettings:
    """Reader settings of a store batch, which only stamps phrases and never re-reads.

    ``max_unbound_rereads`` is 0 by protocol: a store batch has no unbound refusal path, so the
    value is neither a deployment choice nor part of the store policy digest (protocol-bound).
    """
    return ImageReaderSettings.model_validate(
        {**block.model_dump(exclude={"max_envelope_bytes"}), "max_unbound_rereads": 0}
    )


def _store_transfer_backend_role(resolved: ResolvedRuntimeSettings) -> str | None:
    """A combined profile stamps with its consumer's reader, a store-only profile its own."""
    planner = resolved.settings.requirement_planner
    if (
        planner is not None
        and planner.language_fields.mode == "required"
        and planner.language_fields.model_text_reader.mode == "judge"
    ):
        return "model_text_reader"
    return None


def configured_store_transfer_policy(
    resolved: ResolvedRuntimeSettings, *, index: bool
) -> StoreReaderPolicy | None:
    """Resolve expected store authority from the active profile without constructing a client."""
    from image_correction.reader_judges import configured_reader_identity

    verification_model: str | None = None
    if index:
        knowledge = resolved.settings.knowledge
        if knowledge is None:
            return None
        block = knowledge.index.transfer_reader
        verification_model = knowledge.index.verification_reader_model_id
        settings = _store_reader_settings(block)
        envelope = block.max_envelope_bytes
    else:
        planner = resolved.settings.requirement_planner
        if planner is None:
            return None
        settings = planner.language_fields.model_text_reader
        envelope = planner.max_response_bytes
    if settings.mode != "judge":
        return None
    identity = (
        ReaderIdentity(settings.provider_id, verification_model)
        if verification_model is not None
        else configured_reader_identity(
            resolved,
            settings,
            backend_role=_store_transfer_backend_role(resolved) if index else "model_text_reader",
        )
    )
    return ModelTextReader(settings, identity, None, envelope).store_policy(
        allow_cloud=resolved.settings.policy.allow_cloud is True
    )


def configured_store_transfer_reader(resolved: ResolvedRuntimeSettings) -> ModelTextReader:
    knowledge = resolved.settings.knowledge
    if knowledge is None:
        raise ValueError("store_transfer_reader_missing")
    if knowledge.index.verification_reader_model_id is not None:
        raise ModelTextReadingError("store_transfer_reader_unavailable")
    block = knowledge.index.transfer_reader
    settings = _store_reader_settings(block)
    backend_role = _store_transfer_backend_role(resolved)
    if settings.mode == "judge" and settings.provider_id == PROVIDER_LOCAL:
        from image_correction.reader_judges import configured_reader_identity
        from image_correction.vlm_selection import role_settings

        stage = cast(VlmStageRole, settings.role)
        override = (
            local_backend_override(resolved.settings, backend_role, stage)
            if backend_role is not None
            else None
        )
        role_kwargs: dict[str, Any] = {} if override is None else {"backend_role": override}

        @contextmanager
        def store_client() -> Iterator[QwenClient]:
            selected = role_settings(resolved, stage, **role_kwargs)
            if selected.settings.require_vision().deployment_mode == "managed_local":
                pool = managed_qwen_client_pool_from_settings(resolved, stage=stage, **role_kwargs)
                try:
                    with pool.lease_factory(stage, **role_kwargs)() as client:
                        yield client
                finally:
                    pool.stop()
            else:
                with qwen_client_from_settings(resolved, stage=stage, **role_kwargs) as client:
                    yield client

        return ModelTextReader(
            settings,
            configured_reader_identity(resolved, settings, backend_role=backend_role),
            reader_judge(
                settings.provider_id,
                store_client,
                profile_allow_cloud=resolved.settings.policy.allow_cloud is True,
            ),
            block.max_envelope_bytes,
        )
    reader = _configured_text_reader(
        resolved,
        settings,
        max_envelope_bytes=block.max_envelope_bytes,
        managed_clients=None,
        initialize_transfer_window=True,
        backend_role=backend_role,
    )
    if reader is None:
        raise ValueError("store_transfer_reader_off")
    return reader


def _configured_text_reader(
    resolved: ResolvedRuntimeSettings,
    settings: ImageReaderSettings,
    *,
    max_envelope_bytes: int,
    managed_clients: ManagedQwenClientPool | None,
    claude_client_factory: Any = None,
    gemini_client_factory: Any = None,
    secret_loader: SecretLoader | None = None,
    initialize_transfer_window: bool = False,
    backend_role: str | None = None,
) -> ModelTextReader | None:
    if settings.mode == "off":
        return None
    openai_reader = _openai_reader_client(resolved, backend_role, settings)
    if openai_reader is not None:
        return model_text_reader_from_clients(
            settings,
            stage_clients={},
            cloud_clients={openai_reader.provider_id: openai_reader},
            profile_allow_cloud=resolved.settings.policy.allow_cloud is True,
            max_envelope_bytes=max_envelope_bytes,
        )
    stages: Mapping[str, ReaderStageClient] = reader_stage_clients(
        resolved,
        planner_context=_external_stage_context_factory(resolved, "planner"),
        managed_clients=managed_clients,
        context_injected=False,
    )
    if backend_role is not None:
        stages = role_reader_stages(resolved, settings, backend_role, stages, managed_clients)
    cloud: dict[str, ReaderStageClient] = {}
    if settings.provider_id == PROVIDER_CLAUDE:
        if resolved.settings.named_edit_verification is not None:
            raise ValueError("named edit cannot authorize a standalone transfer reader")
        block = resolved.settings.claude
        if block is None or not block.enabled:
            raise ValueError("a model text Claude reader requires its enabled block")
        window_check = store_transfer_window_check(resolved)
        try:
            if window_check is not None and not initialize_transfer_window:
                window_check()
            ledger = ClaudeCallLedger(resolved.project_paths, block.ledger)
            if window_check is not None and initialize_transfer_window:
                window_check()
        except StoreTransferWindowError as error:
            raise ModelTextReadingError(error.code) from error
        cloud[PROVIDER_CLAUDE] = ReaderStageClient(
            PROVIDER_CLAUDE,
            block.model_id,
            claude_audit_context_factory(
                resolved,
                ledger=ledger,
                client_factory=claude_client_factory,
                secret_loader=secret_loader,
                role="reader",
            ),
        )
    if settings.provider_id == PROVIDER_GEMINI:
        gemini_block = resolved.settings.gemini_vlm
        if gemini_block is None or not gemini_block.enabled:
            raise ValueError("a model text Gemini reader requires its enabled block")
        cloud[PROVIDER_GEMINI] = ReaderStageClient(
            PROVIDER_GEMINI,
            gemini_block.model,
            gemini_reader_context_factory(
                resolved, client_factory=gemini_client_factory, secret_loader=secret_loader
            ),
        )
    return model_text_reader_from_clients(
        settings,
        stage_clients=stages,
        cloud_clients=cloud,
        profile_allow_cloud=resolved.settings.policy.allow_cloud is True,
        max_envelope_bytes=max_envelope_bytes,
    )


def require_merged_inputs(
    planner_provider_id: str,
    target: MergedTarget | None,
    path: str,
) -> None:
    """Refuse a ``merged_vlm.mode: on`` assembly that lacks what the merged call needs.

    The merged call replaces the planner call, so a cloud planner backend would be a setting that
    is silently ignored; the merged step's own backend is the ``merged_vlm`` role binding, not a
    planner backend. Reference retrieval follows the configured model's intent reading.
    """

    if target is None:
        raise ValueError(
            f"merged_vlm.mode on needs the {path} prompt target (family and prompt token budget)"
        )
    if planner_provider_id != PROVIDER_LOCAL:
        raise ValueError(
            "merged_vlm.mode on replaces the planner call: the edit_planner backend must be "
            "local (the merged step's backend is the vlm_role_backends.merged_vlm role, not a "
            "planner backend)"
        )


def auto_reference_stage_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    planner_settings: RequirementPlannerSettings,
    client_context: ClientContextFactory,
    client_factory: Callable[[], AutoReferenceKnowledgeClient] | None = None,
    placement_client_context: ClientContextFactory | None = None,
    placement_provider_id: str = PROVIDER_LOCAL,
    gemini_vlm_client_factory: Any | None = None,
    secret_loader: SecretLoader | None = None,
    model_text_reader: ModelTextReader | None = None,
    span_splitter: SyncSpanSplitter | None = None,
    second_reader: NegationJudgeCallable | None = None,
    second_reader_identity: Mapping[str, Any] | None = None,
    selector_managed_clients: ManagedQwenClientPool | None = None,
) -> AutoReferenceStage | None:
    """Compose the R3-A3 stage when ``correction.references.mode`` is ``auto``.

    ``span_splitter`` is the C11 e3 split route (``edit_span_splitter``); ``None`` records every
    disputed requirement ``split_route_unsupported``.

    ``references.judge_provider_id`` picks the planning judges (decision 555, 1A): ``local``
    leases the Qwen client. A configured cloud lane composes its budgeted edit judge.

    Construction is inert: the knowledge key and CA bundle are read only inside
    one retrieval, and the audit judge leases the same Qwen client factory as the
    auditor (Qwen first; there is no other judge). Absent-object ADD synthesis
    (decision 162b) reuses the configured placement planning limits, prompt
    renderer and the audit provider's client (decision 555: the supplied
    ``placement_client_context`` when the audit runs on Claude or Gemini, else the Qwen
    client); with it off, no placement path is composed. Negation
    judgement mode ``vlm`` composes the option-4 judge on the same audit-stage client.
    """

    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        return None
    knowledge = references.knowledge
    if knowledge is None:
        raise ValueError("references mode auto requires the knowledge client block")
    placement_limits = (
        placement_limits_from_settings(
            resolved.settings.placement_planning,
            resolved.settings.placement_semantic_guard,
            ordinal_requests=_ordinal_requests_enabled(resolved),
            automatic=_automatic_add_on(resolved),
            planning_budget_seconds=_placement_budget_seconds(resolved),
        )
        if references.synthesize_absent_add
        and resolved.settings.placement_semantic_guard is not None
        else None
    )
    if (
        references.synthesize_absent_add
        and resolved.settings.placement_semantic_guard is not None
        and placement_limits is None
    ):
        raise ValueError("absent-object ADD synthesis requires enabled placement planning")

    def configured_client() -> AutoReferenceKnowledgeClient:
        secret = project_service_secret_loader(resolved).load(knowledge.api_key_file)
        return AutoReferenceKnowledgeClient(
            knowledge,
            authorization=knowledge_bearer_authorization(secret),
            ca_bundle=resolve_ca_bundle(
                resolved.project_paths,
                knowledge.tls_ca_bundle_file,
                forbidden_secret_root=resolved.service_credential_root,
            ),
        )

    judge_provider = references.judge_provider_id
    cloud_judge: CloudReferenceJudge | None = None
    max_source_bytes = resolved.settings.require_vision().max_image_bytes
    if judge_provider == PROVIDER_GEMINI:
        cloud_judge = gemini_reference_judge_from_settings(
            resolved,
            mode="edit",
            client_factory=gemini_vlm_client_factory,
            secret_loader=secret_loader,
        )
    elif judge_provider != PROVIDER_LOCAL:
        cloud_judge = hosted_reference_judge_from_settings(resolved)
    else:
        override = local_backend_override(resolved.settings, "reference_judge", "audit")
        from image_correction.vlm_selection import role_settings

        selected_judge = role_settings(resolved, "audit", backend_role=override)
        judge_vision = selected_judge.settings.require_vision()
        max_source_bytes = judge_vision.max_image_bytes
        if override is not None:
            if judge_vision.deployment_mode == "managed_local":
                if selector_managed_clients is None:
                    raise ValueError("managed reference judge needs its configured backend pool")
                client_context = selector_managed_clients.lease_factory(
                    "audit", backend_role=override
                )
            else:
                client_context = _external_stage_context_factory(
                    resolved, "audit", backend_role=override
                )
    selector_factory: Callable[[], Any] | None = None
    if references.catalogue is not None:
        from image_correction.concept_pool_client import configured_concept_pool_client
        from image_correction.generation_concept_selection import ConceptSelectionStage
        from image_correction.route_a_provider import route_a_provider_from_registry

        selection = references.catalogue.selection

        def make_selector() -> ConceptSelectionStage:
            # Each synchronous edit worker runs its own asyncio loop and owns its lease cleanup.
            return ConceptSelectionStage(
                settings=selection,
                pool_client=configured_concept_pool_client(resolved, knowledge, selection),
                edit_catalogue=True,
                provider=route_a_provider_from_registry(
                    resolved,
                    selection,
                    managed_clients=selector_managed_clients,
                    edit_catalogue=True,
                ),
            )

        selector_factory = make_selector

    # One switch for both flows: the edit stage shares a picture between items only when the
    # profile's generation does, and only a catalogue freeze names the items of a picture.
    generation = resolved.settings.generation_pipeline
    instruction = None if generation is None else generation.part_instruction
    shares_pictures = instruction is not None and references.catalogue is not None

    return AutoReferenceStage(
        part_delivery=instruction.delivery if instruction is not None and shares_pictures else None,
        receiving_editor=_receiving_editor(resolved) if shares_pictures else None,
        settings=references,
        planner_settings=planner_settings,
        client_factory=client_factory or configured_client,
        concept_selector_factory=selector_factory,
        judge=qwen_inline_judge(client_context, stage="audit") if cloud_judge is None else None,
        judge_backend=bound_backend(resolved.settings, "reference_judge"),
        # Option 4: the negation judge leases the same audit-stage client.
        negation_judge=(
            qwen_negation_judge(client_context)
            if cloud_judge is None and references.negation_judgement.mode == "vlm"
            # Decision 712: the edit second reader is the profile's reviewed_second_reader judge
            # (its own provider, model, timeout and ledger window), built once for both flows.
            else second_reader
            if references.negation_judgement.mode == "second_reader"
            else None
        ),
        reader_identity=(
            second_reader_identity
            if references.negation_judgement.mode == "second_reader"
            else None
        ),
        cloud_judge=cloud_judge,
        model_text_reader=model_text_reader,
        span_splitter=span_splitter,
        project_root=resolved.project_paths.root,
        placement_writer_provider_id=placement_provider_id,
        max_source_bytes=max_source_bytes,
        placement_limits=placement_limits,
        placement_transport=(
            None
            if placement_limits is None
            else qwen_placement_transport(
                client_context if placement_client_context is None else placement_client_context,
                VlmPromptRenderer(resolved.project_paths.root),
                provider_id=placement_provider_id,
            )
        ),
    )


def _receiving_editor(
    resolved: ResolvedRuntimeSettings,
) -> Callable[[CorrectionRequest], ReceivingEditor]:
    """The editor a fresh freeze is chosen for: the first configured route that takes pictures.

    The answer is what that route reports, never its model name. A later route, or the order a
    user mask gives the chain, can take fewer: the attempt then covers the items again
    (``allocate_references``), so this choice never sends more than an editor accepts.
    """

    def receiving(request: CorrectionRequest) -> ReceivingEditor:
        # The production module composes this one, so its loader is resolved at call time.
        from image_correction.auto_references import ReceivingEditor
        from image_correction.correction_production import _load_route_capabilities
        from image_correction.user_supplied_references import declared_user_references

        correction = resolved.settings.correction
        if correction is None:
            raise ValueError("the receiving editor needs correction settings")
        reported = [
            _load_route_capabilities(resolved, service_id)
            for service_id in correction.candidate_policy.route_chain
        ]
        return ReceivingEditor(
            capabilities=next(
                (
                    item
                    for item in reported
                    if item.reference_support is not ReferenceSupport.NONE
                    and item.max_reference_images > 0
                ),
                reported[0],
            ),
            reserved_slots=len(declared_user_references(request.upstream_metadata)),
        )

    return receiving


def _clarification_limit(resolved: ResolvedRuntimeSettings) -> int | None:
    """``correction.clarification.max_question_characters`` when the block is on, else ``None``."""

    correction = resolved.settings.correction
    block = None if correction is None else correction.clarification
    if block is None or not block.enabled:
        return None
    return block.max_question_characters


def _ordinal_requests_enabled(resolved: ResolvedRuntimeSettings) -> bool:
    """Whether the enabled automatic ADD profile reads ordinal requests ("a second mug")."""

    correction = resolved.settings.correction
    automatic = None if correction is None else correction.review.automatic_add
    return automatic is not None and automatic.enabled and automatic.ordinal_requests


def _count_removal_limits(resolved: ResolvedRuntimeSettings) -> CountRemovalLimits | None:
    """The F2 selection limits of an enabled automatic count removal (decision 295)."""

    correction = resolved.settings.correction
    count = None if correction is None else correction.review.automatic_count_removal
    if count is None or not count.enabled:
        return None
    return CountRemovalLimits(
        request_timeout_seconds=count.request_timeout_seconds,
        max_schema_repairs=count.max_schema_repairs,
        tie_break_policy=count.tie_break_policy,
    )


def _editor_placed_enabled(resolved: ResolvedRuntimeSettings) -> bool:
    """Whether the enabled automatic ADD profile lets the editor place objects (289a)."""

    correction = resolved.settings.correction
    return correction is not None and correction.editor_placed_mode


def _automatic_add_on(resolved: ResolvedRuntimeSettings) -> bool:
    """Whether the profile enables automatic ADD: several kinds and calls per plan."""

    correction = resolved.settings.correction
    automatic = None if correction is None else correction.review.automatic_add
    return automatic is not None and automatic.enabled


def _placement_budget_seconds(resolved: ResolvedRuntimeSettings) -> float | None:
    """Q4: the planning stage timeout that bounds the placement calls of an automatic plan."""

    if not _automatic_add_on(resolved):
        return None
    correction = resolved.settings.correction
    assert correction is not None
    return correction.service.planning_timeout_seconds


def placement_limits_from_settings(
    settings: PlacementPlanningSettings | None,
    semantic_guard: PlacementSemanticGuardSettings | None = None,
    *,
    ordinal_requests: bool = False,
    automatic: bool = False,
    planning_budget_seconds: float | None = None,
) -> PlacementLimits | None:
    """Map validated placement settings; absent or disabled keeps added objects in review.

    The runtime composition always passes the configured ``placement_semantic_guard``;
    omitting it equals a profile without that section (no extra veto). ``ordinal_requests``
    is the automatic ADD planner's switch (``automatic_add.ordinal_requests``) only, and so
    is ``automatic`` with its Q4 ``planning_budget_seconds``
    (``correction.service.planning_timeout_seconds``).
    """

    if settings is None or not settings.enabled:
        return None
    return PlacementLimits(
        ordinal_requests=ordinal_requests,
        automatic=automatic,
        planning_budget_seconds=planning_budget_seconds,
        max_placement_context_bytes=settings.max_placement_context_bytes,
        max_placements_per_audit=settings.max_placements_per_audit,
        min_box_area_fraction=settings.min_box_area_fraction,
        max_box_area_fraction=settings.max_box_area_fraction,
        max_occlusion_fraction=settings.max_occlusion_fraction,
        min_host_contact_fraction=settings.min_host_contact_fraction,
        host_contact_base_fraction=settings.host_contact_base_fraction,
        host_match_min_iou=settings.host_match_min_iou,
        max_adjacency_gap_fraction=settings.max_adjacency_gap_fraction,
        max_instance_scale_ratio=settings.max_instance_scale_ratio,
        max_schema_repairs=settings.max_schema_repairs,
        request_timeout_seconds=settings.request_timeout_seconds,
    )


def _merged_route(
    resolved: ResolvedRuntimeSettings,
    *,
    provider: str | None,
    claude_client: ClaudeStageClient | None,
    claude_ledger: ClaudeCallLedger | None,
    gemini_client_factory: Any | None,
) -> MergedEscalationRoute | None:
    """The cloud route of the lane ``vlm_role_backends.merged_vlm`` names, ``None`` for local.

    A cloud binding whose own route cannot be built never falls back to another lane.
    """

    if provider == PROVIDER_CLAUDE:
        route = _merged_claude_route(
            resolved, claude_client=claude_client, claude_ledger=claude_ledger
        )
    elif provider == PROVIDER_GEMINI:
        route = _merged_gemini_route(resolved, client_factory=gemini_client_factory)
    elif provider == PROVIDER_OPENAI:
        from image_correction.openai_merged_primary import openai_merged_route

        route = openai_merged_route(resolved)
    else:
        return None
    if route is None:
        raise ValueError(f"the merged_vlm role is bound to {provider} but has no usable grant")
    return route


def _merged_claude_route(
    resolved: ResolvedRuntimeSettings,
    *,
    claude_client: ClaudeStageClient | None,
    claude_ledger: ClaudeCallLedger | None,
) -> MergedEscalationRoute | None:
    """The Claude route of the merged step the profile selects, or ``None`` (local only).

    Decision 236's fallback route and decision 412's primary Haiku arm are exclusive roles (the
    profile validator refuses both). The arm loads and checks its pinned job manifest here, so a
    wrong or missing manifest fails the composition before any job runs.
    """

    settings = resolved.settings
    claude = settings.claude
    if claude is None or not claude.enabled or claude_client is None or claude_ledger is None:
        return None
    if not claude.escalation.allows("merged_vlm_primary"):
        return None
    controller = ClaudeEscalationController(
        claude_client, claude_ledger, allow_cloud=settings.policy.allow_cloud
    )
    manifest = load_arm_job_manifest(
        resolved.project_paths,
        claude.escalation.primary_vlm_arm,
        ArmLimits.of(claude),
    )
    merged = settings.merged_vlm
    arm = claude.escalation.primary_vlm_arm
    ceiling = arm.max_window_calls
    if (
        ceiling is not None
        and merged is not None
        and merged.candidate_check == "structured_then_vlm"
    ):
        plan_calls = 1 + (arm.repair_attempts or 0)
        required = 0
        for mode, _ in manifest.jobs:
            followup, _ = settings.merged_claude_check_followups(mode)
            if followup is None:
                raise ValueError("the Haiku job manifest exceeds the rewrite-check window capacity")
            required += plan_calls + (2 if mode == "edit" else 1) + followup
        if required > ceiling:
            raise ValueError("the Haiku job manifest exceeds the rewrite-check window capacity")
    return ClaudeMergedPrimary(
        controller,
        manifest,
        check_followups=settings.merged_claude_check_followups,
    )


def _merged_gemini_route(
    resolved: ResolvedRuntimeSettings, *, client_factory: Any | None
) -> MergedEscalationRoute | None:
    """The Gemini edit-planner route of the merged step (decision 526), or ``None``.

    It exists exactly when the profile's enabled ``gemini_vlm`` window lists the stage
    ``edit_planner``; the profile validator keeps it exclusive with the Claude routes. The
    composition opens the window's ledger and the pinned job list but sends nothing and reads no
    credential. The repair count is the profile's ``gemini_vlm.edit_planner.repair_attempts``.
    """

    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled or "edit_planner" not in block.stages:
        return None
    from image_correction.gemini_merged_primary import (
        EDIT_PLANNER_CALL_PREFIX,
        EDIT_PLANNER_STAGE,
        GeminiMergedPrimary,
    )
    from image_correction.gemini_vlm_provider import gemini_provider_from_settings

    provider = gemini_provider_from_settings(
        resolved,
        stage=EDIT_PLANNER_STAGE,
        model_id=block.model,
        call_prefix=EDIT_PLANNER_CALL_PREFIX,
        client_factory=client_factory,
    )
    assert block.edit_planner is not None  # declared exactly when the stage is listed
    return GeminiMergedPrimary(
        provider,
        repair_attempts=block.edit_planner.repair_attempts,
        followup_stages=resolved.settings.gemini_edit_check_followups(),
        max_check_input_bytes=resolved.settings.verification.max_prompt_bytes,
    )


def _qwen_descriptor(
    resolved: ResolvedRuntimeSettings, *, backend_role: str | None = None
) -> PlannerProviderDescriptor:
    from image_correction.vlm_selection import backend_descriptor, role_settings

    resolved = role_settings(resolved, "planner", backend_role=backend_role)
    vision = resolved.settings.require_vision()
    selected = resolved.settings.vlm
    assert selected is not None
    descriptor = (
        selected.descriptor("planner")
        if backend_role is None
        else backend_descriptor(resolved.settings, "planner", backend_role)
    )
    if vision.deployment_mode == "managed_local":
        return PlannerProviderDescriptor(
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            provider_kind=PlannerProviderKind.LOCAL,
            model_id=descriptor.model_id,
            runtime_revision=descriptor.runtime_revision,
            deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
            production_eligible=True,
            structured_repair=False,
            cloud_first=False,
            local_runtime=True,
        )
    return PlannerProviderDescriptor(
        provider_id=LOCAL_PLANNER_PROVIDER_ID,
        provider_kind=PlannerProviderKind.LOCAL,
        model_id=descriptor.model_id,
        runtime_revision=descriptor.runtime_revision,
        deployment_mode=PlannerDeploymentMode.EXTERNAL,
        production_eligible=True,
        structured_repair=False,
        cloud_first=False,
        local_runtime=True,
        # Planner evidence names the first endpoint; further replicas are identity-checked by
        # the client's dispatch (R3 S3) and agree with it on the served model.
        endpoint=vision.endpoints[0].url,
        credential_ref="qwen-service-key",
    )


def qwen_artifact_identity(
    resolved: ResolvedRuntimeSettings, *, backend_role: str | None = None
) -> str:
    """Decision 1050: digest of the planner role's configured artifact and runtime identity.

    The same descriptor lookup as :func:`_qwen_descriptor`. It binds a refused local reply to the
    configured repository, revision, file hashes and runtime; it is a configuration claim, not a
    proof that the serving process loaded these files.
    """

    from image_correction.vlm_selection import backend_descriptor, identity_digest, role_settings

    resolved = role_settings(resolved, "planner", backend_role=backend_role)
    selected = resolved.settings.vlm
    assert selected is not None
    descriptor = (
        selected.descriptor("planner")
        if backend_role is None
        else backend_descriptor(resolved.settings, "planner", backend_role)
    )
    return identity_digest(
        {
            "artifact_repository": descriptor.artifact_repository,
            "artifact_revision": descriptor.artifact_revision,
            "artifact_hashes": descriptor.artifact_hashes,
            "runtime": descriptor.runtime,
            "runtime_revision": descriptor.runtime_revision,
        }
    )


def _gemini_descriptor(model_id: str) -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id=PROVIDER_GEMINI,
        provider_kind=PlannerProviderKind.GEMINI,
        model_id=model_id,
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        structured_repair=True,
        cloud_first=True,
        local_runtime=False,
        credential_ref="gemini-api-key",
    )


def _secret_path(configured_path: str) -> str:
    """Normalize only the configured relative secret path; do not read it."""

    return Path(configured_path).as_posix().removeprefix("./")


def _external_qwen_client_context_factory(
    resolved: ResolvedRuntimeSettings,
) -> ClientContextFactory:
    @contextmanager
    def context() -> Iterator[QwenClient]:
        with qwen_client_from_settings(resolved, stage="audit") as client:
            yield client

    return context


def _external_async_qwen_client_context_factory(
    resolved: ResolvedRuntimeSettings,
    *,
    backend_role: str | None = None,
) -> AsyncClientContextFactory:
    @asynccontextmanager
    async def context(
        deadline: float,
        _work_deadline: float,
    ) -> AsyncIterator[AsyncQwenClient]:
        kwargs: dict[str, Any] = {} if backend_role is None else {"backend_role": backend_role}
        client = async_qwen_client_from_settings(resolved, stage="planner", **kwargs)
        try:
            yield client
        finally:
            # An exhausted budget still starts the close and cancels it at its first
            # suspension (asyncio.timeout(0)); skipping it leaves the client open.
            remaining = max(deadline - asyncio.get_running_loop().time(), 0.0)
            try:
                async with asyncio.timeout(remaining):
                    await client.close()
            except TimeoutError as error:
                raise QwenClientError(
                    "deadline_exceeded",
                    "Qwen client cleanup exceeded the planner deadline.",
                ) from error

    return context
