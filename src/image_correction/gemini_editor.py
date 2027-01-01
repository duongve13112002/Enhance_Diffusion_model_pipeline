"""Bounded async Gemini Flash Lite image-edit adapter."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, cast

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainValidator,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.admitted_threads import OperationGroup
from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    ReferenceWireValue,
    is_release_refusal,
    release_to_transport_async,
    validate_transport_release,
)
from image_correction.config import GEMINI_INLINE_REQUEST_BYTE_LIMIT
from image_correction.contracts import ImageSize, require_supported_cloud_logical_calls
from image_correction.csv_glossary import (
    CompiledGlossary,
    require_optional_compiled_glossary,
)
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    reference_input_manifest,
)
from image_correction.editor_reference_transfer import (
    ConsentedReference,
    EditorReferenceTransferSettings,
    fit_editor_references,
)
from image_correction.editor_source_media import (
    EditSourceOrientation,
    prepare_editor_source,
    record_source_orientation,
)
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import (
    gemini_retry_at,
    pinned_gemini_client_from_options,
    wait_for_gemini_retry,
)
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_output_resolution,
    require_reviewed_gemini_model,
)
from image_correction.generation_registry import (
    GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES,
    GEMINI_FLASH_LITE_MAX_INPUT_IMAGES,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.image_transfer import ImageTransferRecord
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN,
    EDIT_REFERENCE_PLAN_MISMATCH,
    EditReferencePlanMismatchError,
    observe_edit_dispatch,
    validate_edit_reference_plan,
)
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.secrets import SecretLoader
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the wire name of the Gemini Interactions backend in capability evidence. The
# model is never pinned here: it is the profile's ``model_id`` checked against the reviewed
# registry (``gemini_models.GEMINI_REVIEWED_MODELS``), and its hosted revision is that row's.
GEMINI_BACKEND_ID: Literal["gemini-interactions"] = "gemini-interactions"
# Artifact-bound: the installed ``google-genai`` SDK pin the reviewed rows were read against.
GEMINI_RUNTIME_REVISION: Literal["google-genai-2.23.0"] = "google-genai-2.23.0"
_NEXTGEN_ZERO_RETRY_ATTEMPTS = -1


class GeminiPreDispatchRejectedError(RuntimeError):
    """The reviewed destination changed after a charged attempt claim."""


class GeminiClientCleanupError(RuntimeError):
    """At least one distinct SDK transport failed to close after dispatch setup."""


class GeminiEditorSettings(BaseModel):
    """Validated adapter settings; only a reviewed image model can be selected here."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        arbitrary_types_allowed=True,
    )

    # Artifact-bound: a reviewed image model (``GEMINI_REVIEWED_MODELS``); the profile's
    # ``gemini.approved_models`` is enforced on the runtime settings before this is built.
    model_id: StrictStr
    edit_source_orientation: EditSourceOrientation
    reference_transfer: EditorReferenceTransferSettings
    reference_manifest_required: StrictBool
    secret_path: str = Field(min_length=1, max_length=512)
    thinking_level: Literal["minimal", "high"]
    # Model-bound: must be an output size the reviewed model documents.
    output_resolution: StrictInt
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_concurrency: StrictInt = Field(ge=2)
    max_reference_images: StrictInt = Field(ge=0, le=GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES)
    max_input_image_bytes: StrictInt = Field(ge=1)
    max_input_pixels: StrictInt = Field(ge=1)
    max_candidate_bytes: StrictInt = Field(ge=1)
    max_output_pixels: StrictInt = Field(ge=1)
    max_total_input_bytes: StrictInt = Field(ge=1)
    # Counted attempts per logical call: 1 + the profile's ``transport_retries`` (decision
    # 319(7)); each attempt after the first needs a recorded RATE_LIMITED response and a free
    # unit of the role's call limit.
    max_safe_transport_attempts: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    # Decision 479: the profile's ``trust_env`` (proxy and CA environment variables), no default.
    trust_env: StrictBool
    # Runtime-loaded admin CSV glossary when configured, excluded from serialized config dumps.
    glossary: Annotated[
        CompiledGlossary | None, PlainValidator(require_optional_compiled_glossary)
    ] = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def require_reviewed_image_model(self) -> GeminiEditorSettings:
        reviewed = require_reviewed_gemini_model(
            self.model_id,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.IMAGE,
            what="Gemini editor model_id",
        )
        require_output_resolution(reviewed, self.output_resolution, "Gemini editor")
        self.reference_transfer.check_destination(
            image_bytes=self.max_input_image_bytes,
            set_bytes=min(self.max_total_input_bytes, GEMINI_INLINE_REQUEST_BYTE_LIMIT // 4 * 3),
            pixels=self.max_input_pixels,
        )
        return self


class _AsyncInteractions(Protocol):
    async def create(self, **kwargs: Any) -> Any: ...


class _AsyncClient(Protocol):
    @property
    def interactions(self) -> _AsyncInteractions: ...

    async def aclose(self) -> None: ...


class _GeminiClient(Protocol):
    @property
    def aio(self) -> _AsyncClient: ...

    def close(self) -> None: ...


class GeminiClientFactory(Protocol):
    def __call__(
        self,
        *,
        api_key: str,
        http_options: types.HttpOptions,
    ) -> _GeminiClient: ...


class GeminiEditorPreflight:
    """Ledger-free local admission and client-construction checks of the Gemini adapter.

    `GeminiEditorAdapter` inherits these checks unchanged. A caller that must run them
    before any durable accounting exists uses this class directly, because opening a
    `GeminiCallLedger` commits a generation token. It never reserves or dispatches.
    """

    def __init__(
        self,
        settings: GeminiEditorSettings,
        secret_loader: SecretLoader,
        *,
        client_factory: GeminiClientFactory | None = None,
    ) -> None:
        if not isinstance(settings, GeminiEditorSettings):
            raise TypeError("settings must be GeminiEditorSettings")
        self._settings = settings
        self._secret_loader = secret_loader
        self._client_factory = client_factory or cast(
            GeminiClientFactory, pinned_gemini_client_from_options
        )

    def _new_client(self, api_key: str) -> _GeminiClient:
        return self._client_factory(
            api_key=api_key,
            http_options=types.HttpOptions(
                # SDK-internal retries stay disabled. Application retries are
                # separately ledgered and only follow explicit safe statuses.
                retry_options=types.HttpRetryOptions(attempts=_NEXTGEN_ZERO_RETRY_ATTEMPTS),
                client_args={"follow_redirects": False, "trust_env": self._settings.trust_env},
                async_client_args={
                    "follow_redirects": False,
                    "trust_env": self._settings.trust_env,
                },
            ),
        )

    async def preflight_client(self) -> None:
        """Load the key, construct one client exactly as `edit` does, then close it.

        No network request, ledger access or reservation happens. A caller that spends
        a non-renewable allowance runs this first so that an environment-dependent
        construction or cleanup failure cannot consume it after a reservation.
        """

        loaded = self._secret_loader.load(self._settings.secret_path)
        await _close_client(self._new_client(loaded.value))

    def preflight(self, request: EditRequest, instruction: CompiledEditorInstruction) -> str | None:
        """Return why `edit` would refuse before key loading, or None.

        These are the local, zero-cost admission checks. A caller that spends a durable,
        non-renewable allowance can run them first so that such a refusal never consumes it.
        """

        if not isinstance(request, EditRequest):
            raise TypeError("request must be an EditRequest")
        if not isinstance(instruction, CompiledEditorInstruction):
            return "gemini_instruction_invalid"
        try:
            source, _orientation = prepare_editor_source(
                request,
                self._settings.edit_source_orientation,
                max_image_pixels=self._settings.max_input_pixels,
            )
        except (OSError, ValueError):
            return "gemini_input_image_invalid"
        admission = self._admission_rejection(request, instruction, source)
        return None if admission is None else admission[1]

    def _interaction_call(self, client: Any, timeout: float) -> Callable[[Any], Awaitable[Any]]:
        """The transport invocation the release gate hands the complete input list to."""

        def create(wire_blocks: Any) -> Awaitable[Any]:
            result: Awaitable[Any] = client.aio.interactions.create(
                model=self._settings.model_id,
                input=wire_blocks,
                response_format={
                    "type": "image",
                    "image_size": f"{self._settings.output_resolution // 1024}K",
                    "mime_type": "image/jpeg",
                },
                generation_config={"thinking_level": self._settings.thinking_level},
                background=False,
                store=False,
                stream=False,
                timeout=bounded_wait(timeout),
            )
            return result

        return create

    def _admission_rejection(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        source: ImagePayload,
    ) -> tuple[EditorResultStatus, str] | None:
        if _unsafe_reference_logging(request):
            return EditorResultStatus.FAILED, "gemini_reference_logging_unsafe"
        rejection = self._validate_request(request, instruction)
        if rejection is not None:
            status = (
                EditorResultStatus.FAILED
                if rejection == "gemini_instruction_binding_invalid"
                else EditorResultStatus.UNSUPPORTED
            )
            return status, rejection
        input_bytes = _fixed_input_bytes(request, source=source)
        if input_bytes > self._settings.max_total_input_bytes:
            return EditorResultStatus.FAILED, "gemini_input_budget_exceeded"
        input_images: list[ImagePayload | AutomaticReferenceImage] = [source]
        if request.region_guide is not None:
            input_images.append(request.region_guide.image)
        if any(
            _input_byte_count(image) > self._settings.max_input_image_bytes
            for image in input_images
        ):
            return EditorResultStatus.FAILED, "gemini_input_image_too_large"
        if sum(_input_byte_count(item.image) for item in request.references) > (
            self._settings.reference_transfer.max_original_bytes
        ):
            return EditorResultStatus.FAILED, "gemini_input_budget_exceeded"
        return None

    def _validate_request(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> str | None:
        if request.capabilities.provider_id != "gemini":
            return "gemini_provider_mismatch"
        if len(request.references) > self._settings.max_reference_images:
            return "gemini_reference_limit_exceeded"
        input_images = 1 + len(request.references) + (request.region_guide is not None)
        if input_images > GEMINI_FLASH_LITE_MAX_INPUT_IMAGES:
            return "gemini_input_image_limit_exceeded"
        if request.capabilities.model_id != self._settings.model_id:
            return "gemini_model_mismatch"
        if (
            request.capabilities.reference_manifest_required
            != self._settings.reference_manifest_required
        ):
            return "gemini_manifest_profile_mismatch"
        if request.capabilities.mask_transport is not request.selected_mask_transport:
            return "gemini_mask_profile_mismatch"
        if request.selected_mask_transport is MaskTransport.VISUAL_HINT:
            if request.region_guide is None:
                return "gemini_visual_hint_required"
        elif request.selected_mask_transport is MaskTransport.NONE:
            if request.region_guide is not None:
                return "gemini_instruction_only_guide_forbidden"
        else:
            return "gemini_mask_transport_unsupported"
        if request.preservation_mode is not PreservationMode.SEMANTIC:
            return "gemini_pixel_exact_unsupported"
        try:
            expected_instruction = compile_gemini_instruction(
                request, glossary=self._settings.glossary
            )
        except (TypeError, ValueError):
            return "gemini_instruction_binding_invalid"
        if instruction != expected_instruction:
            return "gemini_instruction_binding_invalid"
        return None


class GeminiEditorAdapter(GeminiEditorPreflight):
    """Execute one real Gemini edit without retry, fallback, or persistent conversation."""

    def __init__(
        self,
        settings: GeminiEditorSettings,
        secret_loader: SecretLoader,
        call_ledger: GeminiCallLedger,
        *,
        client_factory: GeminiClientFactory | None = None,
        call_role: GeminiCallRole = GeminiCallRole.IMAGE_EDIT,
    ) -> None:
        if not isinstance(settings, GeminiEditorSettings):
            raise TypeError("settings must be GeminiEditorSettings")
        if not isinstance(call_ledger, GeminiCallLedger):
            raise TypeError("call_ledger must be GeminiCallLedger")
        if not isinstance(call_role, GeminiCallRole) or call_role not in {
            GeminiCallRole.IMAGE_EDIT,
            GeminiCallRole.REFERENCE_EVIDENCE,
        }:
            raise ValueError("Gemini editor call role is invalid")
        if (
            call_role is GeminiCallRole.REFERENCE_EVIDENCE
            and settings.max_safe_transport_attempts != 1
        ):
            raise ValueError("Gemini reference evidence prohibits transport retries")
        call_ledger.limit_for(call_role)
        super().__init__(settings, secret_loader, client_factory=client_factory)
        self._call_role = call_role
        self._call_ledger = call_ledger
        self._semaphore = asyncio.Semaphore(settings.max_concurrency)
        self._operations = OperationGroup()

    def __repr__(self) -> str:
        return (
            "GeminiEditorAdapter("
            f"model_id={self._settings.model_id!r}, "
            f"max_concurrency={self._settings.max_concurrency}, "
            "call_ledger=<redacted>)"
        )

    async def edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        *,
        pre_dispatch_validate: Callable[[], None] | None = None,
        pre_dispatch_prepare: Callable[[], None] | None = None,
        deadline: float | None = None,
    ) -> EditorResult:
        """Send ordered inline image blocks and retain exactly one raw image output."""

        if not isinstance(request, EditRequest):
            raise TypeError("request must be an EditRequest")
        if not isinstance(instruction, CompiledEditorInstruction):
            return _failed(request, EditorResultStatus.FAILED, "gemini_instruction_invalid")
        if pre_dispatch_validate is not None and not callable(pre_dispatch_validate):
            raise TypeError("Gemini pre-dispatch validator must be callable")
        if pre_dispatch_prepare is not None and not callable(pre_dispatch_prepare):
            raise TypeError("Gemini pre-dispatch preparation must be callable")
        # One admission covers the whole operation, every attempt included.
        with self._operations.operation():
            return await self._admitted_edit(
                request, instruction, pre_dispatch_validate, pre_dispatch_prepare, deadline
            )

    async def _admitted_edit(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        pre_dispatch_validate: Callable[[], None] | None,
        pre_dispatch_prepare: Callable[[], None] | None,
        deadline: float | None,
    ) -> EditorResult:
        async with self._semaphore:
            loop = asyncio.get_running_loop()
            if deadline is None:
                deadline = loop.time() + bounded_wait(self._settings.timeout_seconds)
            try:
                source, orientation = await run_non_abandonable_thread(
                    prepare_editor_source,
                    request,
                    self._settings.edit_source_orientation,
                    max_image_pixels=self._settings.max_input_pixels,
                )
            except (OSError, ValueError):
                return _failed(request, EditorResultStatus.FAILED, "gemini_input_image_invalid")
            admission = self._admission_rejection(request, instruction, source)
            if admission is not None:
                return _failed(request, *admission)
            reservation: GeminiCallReservation | None = None
            claimed = False
            ledger_outcome = "failed"
            result: EditorResult | None = None
            try:
                loaded = self._secret_loader.load(self._settings.secret_path)
                for attempt_index in range(self._settings.max_safe_transport_attempts):
                    transport_claimed = False
                    reference_transfers: tuple[ImageTransferRecord, ...] = ()
                    if _unsafe_reference_logging(request):
                        return _failed(
                            request, EditorResultStatus.FAILED, "gemini_reference_logging_unsafe"
                        )
                    client: _GeminiClient | None = None
                    result = None
                    retry_at = None
                    expiry_reason = (
                        "gemini_rate_limited" if attempt_index else "gemini_deadline_exceeded"
                    )
                    expiry_status = (
                        EditorResultStatus.FAILED if attempt_index else EditorResultStatus.TIMED_OUT
                    )
                    if loop.time() >= deadline:
                        return _failed(request, expiry_status, expiry_reason)
                    try:
                        input_blocks = _input_blocks(request, instruction, source=source)
                        if _unsafe_reference_logging(request):
                            return _failed(
                                request,
                                EditorResultStatus.FAILED,
                                "gemini_reference_logging_unsafe",
                            )

                        async def invoke(
                            blocks: Any,
                            *,
                            expiry_status: EditorResultStatus = expiry_status,
                            expiry_reason: str = expiry_reason,
                        ) -> Any:
                            nonlocal reservation, transport_claimed, claimed, client, result
                            nonlocal reference_transfers
                            assert deadline is not None
                            if loop.time() >= deadline:
                                result = _failed(request, expiry_status, expiry_reason)
                                return None
                            planned = EDIT_REFERENCE_PLAN.get()
                            validate_edit_reference_plan(request.references, planned, exact=True)
                            validate_edit_reference_plan(
                                request.references, planned, original=True, exact=True
                            )
                            try:
                                blocks, reference_transfers = await run_non_abandonable_thread(
                                    _fit_reference_blocks, blocks, request, source, self._settings
                                )
                            except (OSError, ValueError):
                                result = _failed(
                                    request,
                                    EditorResultStatus.FAILED,
                                    "gemini_reference_transfer_invalid",
                                )
                                return None
                            if loop.time() >= deadline:
                                result = _failed(request, expiry_status, expiry_reason)
                                return None
                            # H has succeeded and B/L are released. Pre-H refusal
                            # spends neither a role slot nor a transport attempt.
                            reservation = await self._call_ledger.reserve(
                                self._call_role, request.request_id
                            )
                            if loop.time() >= deadline:
                                result = _failed(request, expiry_status, expiry_reason)
                                return None
                            transport_claimed = await self._call_ledger.claim_transport_attempt(
                                reservation,
                                max_attempts=self._settings.max_safe_transport_attempts,
                            )
                            if not transport_claimed:
                                claimed = False
                                return None
                            claimed = True
                            if _unsafe_reference_logging(request):
                                result = _failed(
                                    request,
                                    EditorResultStatus.FAILED,
                                    "gemini_reference_logging_unsafe",
                                )
                                return None
                            client = self._new_client(loaded.value)
                            try:
                                if pre_dispatch_prepare is not None:
                                    await run_non_abandonable_thread(pre_dispatch_prepare)
                            except Exception as error:
                                raise GeminiPreDispatchRejectedError() from error
                            if _unsafe_reference_logging(request):
                                result = _failed(
                                    request,
                                    EditorResultStatus.FAILED,
                                    "gemini_reference_logging_unsafe",
                                )
                                return None
                            task = asyncio.current_task()
                            if task is None or task.cancelling():
                                raise asyncio.CancelledError()

                            def validate_destination() -> None:
                                nonlocal result
                                if pre_dispatch_validate is not None:
                                    pre_dispatch_validate()
                                if _unsafe_reference_logging(request):
                                    result = _failed(
                                        request,
                                        EditorResultStatus.FAILED,
                                        "gemini_reference_logging_unsafe",
                                    )
                                    raise GeminiPreDispatchRejectedError()

                            try:
                                validate_transport_release(validate_destination)
                            except Exception as error:
                                if result is not None:
                                    return None
                                if is_release_refusal(error):
                                    raise
                                raise GeminiPreDispatchRejectedError() from error
                            # One final local union guard; H's durable reservation is
                            # already released. No SQLite, await or hop before invocation.
                            if task.cancelling():
                                raise asyncio.CancelledError()
                            remaining = min(self._settings.timeout_seconds, deadline - loop.time())
                            if remaining <= 0:
                                result = _failed(request, expiry_status, expiry_reason)
                                return None
                            call = self._interaction_call(client, remaining)
                            try:
                                async with asyncio.timeout(bounded_wait(remaining)):
                                    return await call(blocks)
                            finally:
                                _clear_released_blocks(blocks, request)
                                observe_edit_dispatch(
                                    request.references,
                                    source_sha256=request.source.descriptor.sha256,
                                    source_orientation=orientation,
                                    reference_transfers=reference_transfers,
                                )

                        response = await release_to_transport_async(
                            input_blocks, invoke, final_admission_in_callback=True
                        )
                        if result is not None:
                            return result
                        if not transport_claimed:
                            return _failed(
                                request, EditorResultStatus.FAILED, "gemini_call_already_attempted"
                            )
                        try:
                            result = record_source_orientation(
                                self._parse_response(request, response), orientation
                            )
                            if result.provenance is not None:
                                result = result.model_copy(
                                    update={
                                        "provenance": result.provenance.model_copy(
                                            update={"reference_transfers": reference_transfers}
                                        )
                                    }
                                )
                        except Exception:
                            result = _failed(
                                request,
                                EditorResultStatus.FAILED,
                                "gemini_response_invalid",
                            )
                    except (genai_errors.APIError, nextgen_errors.APIError) as error:
                        reason = _gemini_api_failure_reason(error)
                        final_attempt = (
                            attempt_index + 1 >= self._settings.max_safe_transport_attempts
                        )
                        if _is_safe_retry_status(error) and not final_attempt:
                            retry_at = gemini_retry_at(error)
                        if retry_at is None:
                            ledger_outcome = (
                                "timed_out" if reason == "gemini_timeout_ambiguous" else "failed"
                            )
                            return _failed(
                                request,
                                (
                                    EditorResultStatus.TIMED_OUT
                                    if reason == "gemini_timeout_ambiguous"
                                    else EditorResultStatus.FAILED
                                ),
                                reason,
                            )
                    finally:
                        if client is not None:
                            await _close_client(client)
                    if retry_at is not None:
                        assert reservation is not None
                        if retry_at < deadline:
                            await self._call_ledger.require_transport_retry_budget(reservation.role)
                        if await wait_for_gemini_retry(retry_at, deadline) and (
                            await self._call_ledger.mark_retryable_failure(
                                reservation, "rate_limited"
                            )
                        ):
                            continue
                        return _failed(request, EditorResultStatus.FAILED, "gemini_rate_limited")
                    assert result is not None
                    ledger_outcome = (
                        "completed" if result.status is EditorResultStatus.COMPLETED else "failed"
                    )
                    return result
                return _failed(request, EditorResultStatus.FAILED, "gemini_request_failed")
            except EditReferencePlanMismatchError:
                return _failed(request, EditorResultStatus.FAILED, EDIT_REFERENCE_PLAN_MISMATCH)
            except GeminiBudgetExhaustedError:
                return _failed(request, EditorResultStatus.FAILED, "gemini_call_budget_exhausted")
            except GeminiPreDispatchRejectedError:
                return _failed(
                    request, EditorResultStatus.FAILED, "gemini_destination_revalidation_failed"
                )
            except GeminiClientCleanupError:
                return _cleanup_failed(request, result)
            except (TimeoutError, TimeoutException):
                ledger_outcome = "timed_out"
                return _failed(request, EditorResultStatus.TIMED_OUT, "gemini_timeout_ambiguous")
            except NetworkError:
                return _failed(request, EditorResultStatus.FAILED, "gemini_connection_failed")
            except asyncio.CancelledError:
                ledger_outcome = "cancelled"
                raise
            except Exception as error:
                if is_release_refusal(error):
                    # Lost reference authority is the dispatcher's outcome, not a request failure.
                    raise
                return _failed(request, EditorResultStatus.FAILED, "gemini_request_failed")
            finally:
                if reservation is not None and claimed:
                    settlement = asyncio.create_task(
                        self._call_ledger.settle(reservation, ledger_outcome)
                    )
                    await wait_non_abandonable_task(settlement)

    def _parse_response(self, request: EditRequest, response: object) -> EditorResult:
        status = _field(response, "status")
        if status == "cancelled":
            return _failed(request, EditorResultStatus.CANCELLED, "gemini_provider_cancelled")
        if status != "completed" or _response_has_error(response):
            is_blocked = status in {
                "budget_exceeded",
                "requires_action",
                "failed",
            } or _response_has_error(response)
            return _failed(
                request,
                EditorResultStatus.PROVIDER_BLOCKED if is_blocked else EditorResultStatus.FAILED,
                "gemini_provider_blocked" if is_blocked else "gemini_interaction_incomplete",
            )

        image_blocks = tuple(_iter_image_blocks(response))
        if not image_blocks:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_missing")
        if len(image_blocks) != 1:
            return _failed(request, EditorResultStatus.FAILED, "gemini_multiple_images")
        block = image_blocks[0]
        if _field(block, "uri") is not None:
            return _failed(request, EditorResultStatus.FAILED, "gemini_inline_image_required")
        mime_type = _field(block, "mime_type")
        if mime_type != "image/jpeg":
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_mime_invalid")
        encoded = _field(block, "data")
        if not isinstance(encoded, str) or not encoded:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_data_invalid")
        max_encoded_length = 4 * ((self._settings.max_candidate_bytes + 2) // 3)
        if len(encoded) > max_encoded_length:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_size_invalid")
        try:
            candidate_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_data_invalid")
        if not candidate_bytes or len(candidate_bytes) > self._settings.max_candidate_bytes:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_size_invalid")
        try:
            header = read_encoded_image_header(
                candidate_bytes,
                max_image_pixels=self._settings.max_output_pixels,
            )
        except ValueError:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_decode_invalid")
        if header.media_type != mime_type:
            return _failed(request, EditorResultStatus.FAILED, "gemini_image_mime_invalid")

        digest = hashlib.sha256(candidate_bytes).hexdigest()
        suffix = digest[:32]
        candidate = ImagePayload(
            descriptor=ImageDescriptor(
                image_id=f"gemini-candidate-{suffix}",
                role=ImageRole.CANDIDATE,
                sha256=digest,
                media_type=ImageMediaType.JPEG,
                size=ImageSize(width=header.width, height=header.height),
                byte_count=len(candidate_bytes),
            ),
            data=candidate_bytes,
        )
        provenance = RawCandidateProvenance(
            provenance_id=f"gemini-provenance-{suffix}",
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            provider_response_id=_safe_provider_response_id(response),
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=digest,
            raw_candidate_byte_count=len(candidate_bytes),
            raw_candidate_retained=True,
            reference_inputs=(
                reference_input_manifest(request)
                if self._settings.reference_manifest_required
                else ()
            ),
        )
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=provenance,
        )


def _has_automatic_references(request: EditRequest) -> bool:
    return any(
        isinstance(reference.image, AutomaticReferenceImage) for reference in request.references
    )


def _unsafe_reference_logging(request: EditRequest) -> bool:
    # The installed Interactions SDK logs the complete request body in this mode.
    # Refuse automatic data before client creation and at invocation; never alter loggers.
    return bool(os.environ.get("GOOGLE_GENAI_DEBUG")) and _has_automatic_references(request)


def _input_blocks(
    request: EditRequest,
    instruction: CompiledEditorInstruction,
    *,
    source: ImagePayload | None = None,
) -> list[dict[str, str | ReferenceWireValue]]:
    """Interleave each compiled caption with its image, then the compiled final text.

    R3-A1: every text block is compiled text (``compile_gemini_instruction``), bound by
    the instruction the admission check recompiled; no plan or asset identifier is sent.
    """

    payloads = [request.source, *(reference.image for reference in request.references)]
    if request.region_guide is not None:
        payloads.append(request.region_guide.image)
    entries = [entry for entry in instruction.images if entry.label != "NATIVE_MASK"]
    if len(entries) != len(payloads) or any(
        entry.descriptor != payload.descriptor
        for entry, payload in zip(entries, payloads, strict=True)
    ):
        raise ValueError("compiled Gemini manifest differs from the request images")
    blocks: list[dict[str, str | ReferenceWireValue]] = []
    if source is not None:
        payloads[0] = source
    for entry, payload in zip(entries, payloads, strict=True):
        if entry.caption is not None:
            blocks.append({"type": "text", "text": entry.caption})
        blocks.append(_image_block(payload))
    blocks.append({"type": "text", "text": instruction.text})
    return blocks


def _image_block(
    image: ImagePayload | AutomaticReferenceImage,
) -> dict[str, str | ReferenceWireValue]:
    return {
        "type": "image",
        "data": (
            ReferenceWireValue(image, "base64")
            if isinstance(image, AutomaticReferenceImage)
            else base64.b64encode(image.data).decode("ascii")
        ),
        "mime_type": image.descriptor.media_type.value,
    }


def _inline_request_size(settings: GeminiEditorSettings, blocks: list[dict[str, Any]]) -> int:
    # The pinned Interactions SDK emits compact, ASCII-escaped JSON. Base64 adds no escapes.
    shell = [{**block, "data": ""} if block["type"] == "image" else block for block in blocks]
    media_bytes = sum(len(block["data"]) for block in blocks if block["type"] == "image")
    # google_genai._normalize_create_body wraps flat input blocks in a user_input step.
    body = {
        "model": settings.model_id,
        "input": [{"type": "user_input", "content": shell}],
        "response_format": {
            "type": "image",
            "image_size": f"{settings.output_resolution // 1024}K",
            "mime_type": "image/jpeg",
        },
        "generation_config": {"thinking_level": settings.thinking_level},
        "background": False,
        "store": False,
        "stream": False,
    }
    return len(json.dumps(body, separators=(",", ":"))) + media_bytes


def _fit_reference_blocks(
    blocks: list[dict[str, Any]],
    request: EditRequest,
    source: ImagePayload,
    settings: GeminiEditorSettings,
) -> tuple[list[dict[str, Any]], tuple[ImageTransferRecord, ...]]:
    """Fit released reference blocks in their existing caption order."""
    positions = [index for index, block in enumerate(blocks) if block["type"] == "image"]
    reference_positions = positions[1 : 1 + len(request.references)]
    sizing_blocks = list(blocks)
    for index in reference_positions:
        # PNG derivatives and original JPEG/WebP may differ in MIME length.
        sizing_blocks[index] = {**blocks[index], "data": "", "mime_type": "image/jpeg"}
    room = GEMINI_INLINE_REQUEST_BYTE_LIMIT - _inline_request_size(settings, sizing_blocks)
    if room < 0:
        raise ValueError("Gemini fixed input exceeds the inline request bound")
    if not request.references:
        return blocks, ()
    # Each image starts its own 3-byte to 4-character group, including independent padding.
    raw_room = (room // 4 - (len(reference_positions) - 1)) * 3
    if raw_room <= 0:
        raise ValueError("Gemini inline request has no room for references")
    originals: list[ConsentedReference] = []
    for index, reference in zip(reference_positions, request.references, strict=True):
        image = reference.image
        expected = (
            image.blob.sha256
            if isinstance(image, AutomaticReferenceImage)
            else image.descriptor.sha256
        )
        originals.append(
            ConsentedReference(base64.b64decode(blocks[index]["data"], validate=True), expected)
        )
    fitted = fit_editor_references(
        originals,
        settings.reference_transfer,
        destination_image_bytes=settings.max_input_image_bytes,
        destination_set_bytes=min(
            raw_room, settings.max_total_input_bytes - _fixed_input_bytes(request, source=source)
        ),
        destination_pixels=settings.max_input_pixels,
    )
    # The release gate owns both the automatic roster and its individual blocks.
    # Fit in place so it can clear the derivative even if the worker result is discarded.
    wire = blocks if _has_automatic_references(request) else sizing_blocks
    for index, item in zip(reference_positions, fitted, strict=True):
        wire[index].update(
            data=base64.b64encode(item.data).decode("ascii"), mime_type=item.media_type
        )
    if _inline_request_size(settings, wire) > GEMINI_INLINE_REQUEST_BYTE_LIMIT:
        raise ValueError("Gemini media exceeds the inline request bound")
    return wire, tuple(item.record for item in fitted)


def _clear_released_blocks(blocks: list[dict[str, Any]], request: EditRequest) -> None:
    """Clear automatic media at send completion before recording dispatch."""
    if _has_automatic_references(request):
        for block in blocks:
            block.clear()
        blocks.clear()


def _input_byte_count(image: ImagePayload | AutomaticReferenceImage) -> int:
    # A carrier's size comes from its verified descriptor; explicit input is measured.
    return (
        image.descriptor.byte_count
        if isinstance(image, AutomaticReferenceImage)
        else len(image.data)
    )


def _fixed_input_bytes(request: EditRequest, *, source: ImagePayload) -> int:
    total = len(source.data)
    if request.region_guide is not None:
        total += len(request.region_guide.image.data)
    return total


def _iter_image_blocks(response: object) -> list[object]:
    images: list[object] = []
    steps = _field(response, "steps")
    if not isinstance(steps, list):
        return images
    for step in steps:
        if _field(step, "type") != "model_output":
            continue
        content = _field(step, "content")
        if not isinstance(content, list):
            continue
        images.extend(block for block in content if _field(block, "type") == "image")
    return images


def _response_has_error(response: object) -> bool:
    errors = _field(response, "errors")
    if isinstance(errors, list) and errors:
        return True
    steps = _field(response, "steps")
    if not isinstance(steps, list):
        return False
    return any(_field(step, "error") is not None for step in steps)


def _field(value: object, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _safe_provider_response_id(response: object) -> str | None:
    value = _field(response, "id")
    if not isinstance(value, str) or not value:
        return None
    return f"gemini-response-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:32]}"


async def _close_client(client: _GeminiClient) -> None:
    first_error: BaseException | None = None
    try:
        await client.aio.aclose()
    except BaseException as error:
        first_error = error
    try:
        client.close()
    except BaseException as error:
        if first_error is None:
            first_error = error
    if first_error is not None:
        if not isinstance(first_error, (Exception, asyncio.CancelledError)):
            raise first_error
        raise GeminiClientCleanupError("Gemini SDK client cleanup is unverified") from first_error


def _failed(
    request: EditRequest,
    status: EditorResultStatus,
    reason: str,
) -> EditorResult:
    return EditorResult(
        request_id=request.request_id,
        capability_id=request.capabilities.capability_id,
        status=status,
        reason_codes=(reason,),
    )


def _cleanup_failed(request: EditRequest, result: EditorResult | None) -> EditorResult:
    if result is not None and result.candidate is not None and result.provenance is not None:
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.FAILED,
            candidate=result.candidate,
            provenance=result.provenance,
            reason_codes=("gemini_client_cleanup_unverified",),
        )
    return _failed(request, EditorResultStatus.FAILED, "gemini_client_cleanup_unverified")


def _gemini_api_failure_reason(error: object) -> str:
    """Classify provider status without persisting response text or details."""

    if isinstance(error, nextgen_errors.APITimeoutError):
        return "gemini_timeout_ambiguous"
    if isinstance(error, nextgen_errors.APIConnectionError):
        return "gemini_connection_failed"
    code = _gemini_api_status_code(error)
    if code is None:
        return "gemini_api_failed"
    if code in {408, 504}:
        return "gemini_timeout_ambiguous"
    return {
        400: "gemini_request_rejected",
        401: "gemini_credential_rejected",
        403: "gemini_permission_denied",
        404: "gemini_model_unavailable",
        409: "gemini_request_conflict",
        422: "gemini_request_unprocessable",
        429: "gemini_rate_limited",
    }.get(
        code,
        "gemini_provider_unavailable" if 500 <= code < 600 else "gemini_api_failed",
    )


def _is_safe_retry_status(error: object) -> bool:
    """Retry only an explicit rate-limit response, never an ambiguous 5xx."""

    return _gemini_api_status_code(error) == 429


def _gemini_api_status_code(error: object) -> int | None:
    """Read only an integer HTTP status from either installed SDK error family."""

    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        if type(value) is int and 100 <= value <= 599:
            return value
    response = getattr(error, "response", None)
    value = getattr(response, "status_code", None)
    if type(value) is int and 100 <= value <= 599:
        return value
    return None


def gemini_adapter_settings_from_runtime(resolved: object) -> GeminiEditorSettings:
    """Map validated application settings to the exact adapter contract."""

    configured = resolved.settings.editor.gemini  # type: ignore[attr-defined]
    if configured is None:
        raise ValueError("Gemini Flash Lite editing is not configured")
    if not configured.enabled:
        raise ValueError("Gemini Flash Lite editing is not enabled")
    if genai.__version__ != "2.23.0":
        raise ValueError("Gemini runtime identity changed")
    secret_path = Path(configured.api_key_file).as_posix().removeprefix("./")
    correction = resolved.settings.correction  # type: ignore[attr-defined]
    if correction is not None:
        # Decision 322: the Gemini editor reserves one logical call per candidate.
        require_supported_cloud_logical_calls(
            "Gemini cloud editor", correction.cloud_budget.max_editor_logical_calls
        )
    return GeminiEditorSettings(
        edit_source_orientation=configured.edit_source_orientation,
        reference_transfer=configured.reference_transfer,
        model_id=configured.model,
        secret_path=secret_path,
        thinking_level=configured.thinking_level,
        output_resolution=configured.output_resolution,
        timeout_seconds=configured.request_timeout_seconds,
        max_concurrency=configured.max_concurrent_requests,
        max_reference_images=configured.max_reference_images,
        reference_manifest_required=configured.reference_manifest_required,
        max_input_image_bytes=configured.max_image_bytes,
        max_input_pixels=configured.max_input_pixels,
        max_candidate_bytes=configured.max_output_bytes,
        max_output_pixels=configured.max_output_pixels,
        max_total_input_bytes=configured.max_total_image_bytes,
        max_safe_transport_attempts=1 + configured.transport_retries,
        trust_env=configured.trust_env,
        glossary=getattr(resolved, "glossary", None),
    )


def gemini_editor_capabilities_from_settings(
    resolved: object,
    *,
    mask_transport: Literal[MaskTransport.NONE, MaskTransport.VISUAL_HINT],
    concurrency_report_path: str | Path | None = None,
    reference_report_path: str | Path | None = None,
    reference_report_sha256: str | None = None,
) -> EditorCapabilities:
    """Advertise references and overlap only from their separately bound live reports."""

    if mask_transport not in {MaskTransport.NONE, MaskTransport.VISUAL_HINT}:
        raise ValueError("Gemini supports only instruction-only or soft-guide profiles")
    settings = gemini_adapter_settings_from_runtime(resolved)
    concurrency_evidence: ConcurrencyEvidence | None = None
    evidence_suffix = "prelive"
    if concurrency_report_path is not None:
        from image_correction.gemini_smoke import load_gemini_concurrency_evidence

        concurrency_evidence = load_gemini_concurrency_evidence(
            resolved,
            concurrency_report_path,
        )
        configured_digest = _configured_concurrency_report_digest(
            resolved,
            concurrency_report_path,
        )
        if (
            configured_digest is not None
            and concurrency_evidence.binding.report_sha256 != configured_digest
        ):
            raise ValueError("Gemini concurrency report differs from configured evidence")
        evidence_suffix = concurrency_evidence.binding.report_sha256[:24]
    profile = "instruction-only" if mask_transport is MaskTransport.NONE else "soft-guide"
    reference_count = 0
    if reference_report_path is not None:
        from image_correction.gemini_reference_smoke import load_gemini_reference_evidence

        if reference_report_sha256 is None:
            raise ValueError("Gemini reference report requires its bound SHA-256")
        exercised = load_gemini_reference_evidence(
            resolved, reference_report_path, reference_report_sha256, mask_transport=mask_transport
        )
        reference_count = min(settings.max_reference_images, exercised)
        evidence_suffix += f"-refs-{reference_report_sha256[:16]}"
    elif reference_report_sha256 is not None:
        raise ValueError("Gemini reference report path and hash must be paired")
    reference_support = (
        ReferenceSupport.NONE
        if reference_count == 0
        else ReferenceSupport.SINGLE
        if reference_count == 1
        else ReferenceSupport.MULTIPLE
    )
    return EditorCapabilities(
        capability_id=f"gemini-{profile}-{evidence_suffix}",
        backend_id=GEMINI_BACKEND_ID,
        provider_id="gemini",
        model_id=settings.model_id,
        model_revision=GEMINI_REVIEWED_MODELS[settings.model_id].hosted_revision,
        runtime_revision=GEMINI_RUNTIME_REVISION,
        mask_transport=mask_transport,
        reference_support=reference_support,
        max_reference_images=reference_count,
        canvas_modes=frozenset({CanvasMode.FIXED_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=(
            ConcurrencyMode.REQUEST_OVERLAP
            if concurrency_evidence is not None
            else ConcurrencyMode.CAPACITY_ONE
        ),
        max_concurrent_requests=2 if concurrency_evidence is not None else 1,
        raw_candidate_output=True,
        reference_manifest_required=settings.reference_manifest_required,
        concurrency_evidence=concurrency_evidence,
    )


def _configured_concurrency_report_digest(
    resolved: object,
    report_path: str | Path,
) -> str | None:
    """Bind a selected route's digest to the final parsed report identity."""

    project_paths = resolved.project_paths  # type: ignore[attr-defined]
    path = project_paths.resolve(
        report_path,
        approved_directories={"runs"},
        require_exists=True,
    )
    components = resolved.component_paths  # type: ignore[attr-defined]
    services = resolved.settings.editor.services  # type: ignore[attr-defined]
    if not isinstance(components, Mapping):
        raise ValueError("Gemini route evidence paths are unavailable")
    digests = {
        service.gemini_concurrency_evidence_sha256
        for service_id, service in services.items()
        if service.protocol == "gemini_interactions"
        and service.gemini_concurrency_evidence_path is not None
        and components.get(f"editor_route:{service_id}:gemini_concurrency_evidence") == path
    }
    if len(digests) > 1 or None in digests:
        raise ValueError("Gemini route evidence identity is ambiguous")
    return next(iter(digests)) if digests else None
