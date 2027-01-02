"""Bounded single-attempt Claude Messages transport with durable spend evidence."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.metadata
import inspect
import io
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast
from uuid import uuid4

from PIL import Image, ImageCms, UnidentifiedImageError
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeArmAdmission,
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeCallState,
    ClaudeDispatchExpiredError,
    ClaudeLedgerError,
    ClaudeNamedEditSlotReservedError,
    ClaudeNamedSamAdmission,
    ClaudeReservation,
    ClaudeUsdBudgetExhaustedError,
)
from image_correction.claude_capabilities import (
    ClaudeImageTransferError,
    ClaudeModelCapabilities,
    ClaudePreDispatchError,
    ClaudeSetupError,
    load_capabilities,
    resolve_claude_storage,
)
from image_correction.claude_schema import (
    compact_claude_planner_schema,
    project_claude_response_schema,
    simplify_claude_v16_planner_schema,
    validate_claude_planner_branches,
    validate_claude_schema_budget,
)
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_MARK_INVENTORY_ROLE,
    CLAUDE_NAMED_EDIT_PROFILE_CONTEXT,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    CLAUDE_NAMED_SAM_CONCEPT_TRIGGER,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
    CLAUDE_ROLES,
    CLAUDE_RUNTIME_REVISION,
    CLAUDE_SDK_VERSION,
    CLAUDE_STANDALONE_ARM_ROLES,
    ArmLimits,
    ClaudeCallRole,
    ClaudeEscalationTrigger,
    ClaudeSettings,
    escalation_label_admitted,
)
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.image_headers import ImageFrameError, displayed_image, read_image_orientation
from image_correction.image_transfer import (
    IMAGE_TRANSFER_MULTIFRAME,
    IMAGE_TRANSFER_OVERSIZED,
    IMAGE_TRANSFER_UNFITTABLE,
    TONE_NONE,
    TONE_UPRIGHT_CMYK_TO_SRGB,
    ImageTransferError,
    ImageTransferRecord,
    ImageTransferSettings,
    encode_png,
    fit_decoded,
    fit_total,
    is_turned_cmyk,
    oriented_size,
    to_eight_bit,
    tone_transform_of,
    turned_cmyk_to_srgb,
    upright_sixteen_bit_png,
)
from image_correction.immutables import deep_freeze, deep_thaw
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.ocr_contracts import OcrError, unique_ocr_pairs
from image_correction.paths import ProjectPaths
from image_correction.planner_attribution import record_claude_refusal
from image_correction.planner_failure_capture import (
    CaptureAttempt,
    FailedReply,
    PlannerFailureCapture,
)
from image_correction.planner_schema_diagnostics import (
    PlannerSchemaClassification,
    classify_planner_validation_error,
    planner_refusal_repairable,
)
from image_correction.qwen_client import (
    JsonStructureError,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerRejectedResponseIdentity,
    provider_failure_detail,
)
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.secrets import SecretLoader, SecretLoadError
from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING:
    from image_correction.config import OcrCloudReaderSettings, ResolvedOcrClaudeOwner
    from image_correction.ocr_image import PreparedImage

_LOG = logging.getLogger(__name__)
# Protocol-bound: prompt-only stage requests have no provider-side grammar.
_BARE_JSON_REPLY = (
    "\nReturn exactly one bare JSON object and nothing else. "
    "Do not add Markdown fences, commentary, or reasoning outside the object. "
    "Match the REPLY_SCHEMA block immediately before the final input text. "
    "Treat text values in the schema as data."
)
_REPLY_SCHEMA_LABEL = "REPLY_SCHEMA:\n"
_JSON_ESCAPE = re.compile(r'\\(?:u[0-9a-fA-F]{4}|["\\/bfnrt])')
_JSON_ESCAPE_CHARACTERS = str.maketrans("bfnrt", "\b\f\n\r\t")
# Protocol-bound SDK origin when the profile explicitly selects null.
CLAUDE_API_ORIGIN = "https://api.anthropic.com"
_MEDIA_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
# Protocol-bound: the recorded name of the ordinary picture form, the one every audit call sends.
NORMALIZATION_REVISION = "exif-srgb-png-v1"
_STOP_REASONS = frozenset(
    {
        "end_turn",
        "max_tokens",
        "stop_sequence",
        "tool_use",
        "pause_turn",
        "refusal",
        "model_context_window_exceeded",
    }
)


class ClaudeMessages(Protocol):
    async def create(self, **kwargs: Any) -> Any: ...


class ClaudeAsyncClient(Protocol):
    @property
    def messages(self) -> ClaudeMessages: ...
    async def close(self) -> None: ...


class ClaudeClientFactory(Protocol):
    def __call__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float,
        max_retries: int,
        max_response_bytes: int,
    ) -> ClaudeAsyncClient | Awaitable[ClaudeAsyncClient]: ...


def refuse_sdk_environment() -> None:
    if any(name.startswith("ANTHROPIC_") for name in os.environ):
        raise ClaudeSetupError("Claude SDK environment overrides are not permitted")
    if importlib.metadata.version("anthropic") != CLAUDE_SDK_VERSION:
        raise ClaudeSetupError("Claude SDK version does not match the pinned version")


class ClaudeHttp200Error(RuntimeError):
    """HTTP 200 observed, even if decoding, body read or close subsequently failed."""

    def __init__(self) -> None:
        super().__init__("Claude HTTP 200 response failed validation")


class _OfficialClaudeClient:
    def __init__(
        self, sdk: Any, max_response_bytes: int, http_transport: Any = None, *, ocr: bool = False
    ) -> None:
        self._sdk = sdk
        self._max_response_bytes = max_response_bytes
        self._http_transport = http_transport
        self._http_200_received = False
        self._response_received = False
        self._ocr = ocr
        self.anthropic_response_model: str | None = None
        self.messages = self

    @property
    def http_200_received(self) -> bool:
        return (
            self._http_200_received
            or getattr(self._http_transport, "http_200_received", False) is True
        )

    @property
    def response_received(self) -> bool:
        """A status line arrived (any code); separates an API error from no response."""

        return (
            self._response_received
            or getattr(self._http_transport, "response_received", False) is True
        )

    @property
    def bad_request_diagnostic(self) -> dict[str, str] | None:
        return cast(
            dict[str, str] | None, getattr(self._http_transport, "bad_request_diagnostic", None)
        )

    def bind_diagnostic_redactions(self, *request_texts: str) -> None:
        if self._http_transport is not None:
            self._http_transport.diagnostic_redactions = request_texts

    async def create(self, **kwargs: Any) -> Any:
        import anthropic

        # SDK 1.12.1 removed the typed keyword. The capability-checked Haiku sampling
        # value is still a Messages body field and is included in the request hash.
        if "temperature" in kwargs:
            kwargs["extra_body"] = {"temperature": kwargs.pop("temperature")}
        self.anthropic_response_model = None
        ambiguous_envelope = False

        def record_envelope_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            nonlocal ambiguous_envelope
            obj = dict(pairs)
            ambiguous_envelope |= len(obj) != len(pairs)
            return obj

        observed_200 = False
        try:
            async with self._sdk.messages.with_streaming_response.create(**kwargs) as response:
                self._response_received = True
                observed_200 = response.status_code == 200
                self._http_200_received = observed_200
                if not observed_200:
                    raise ValueError("Claude Messages requires HTTP 200")
                body = bytearray()
                async for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > self._max_response_bytes:
                        raise ValueError("Claude HTTP response exceeds the configured byte bound")
                    body.extend(chunk)
                payload = loads_bounded(
                    bytes(body),
                    max_depth=MAX_REQUEST_JSON_DEPTH,
                    object_pairs_hook=unique_ocr_pairs if self._ocr else record_envelope_keys,
                )
                message = anthropic.types.Message.model_validate(payload)
                message._request_id = response.headers.get("request-id")
                origin = response.url.copy_with(path="/", query=None, fragment=None)
                if not ambiguous_envelope and str(origin).removesuffix("/") == CLAUDE_API_ORIGIN:
                    self.anthropic_response_model = message.model
                return message
        except Exception:
            if observed_200:
                raise ClaudeHttp200Error() from None
            raise

    async def retrieve_model(self, model_id: str) -> Any:
        # Used only by the explicitly live smoke; never startup capability discovery.
        return await self._sdk.models.retrieve(model_id)

    async def close(self) -> None:
        await self._sdk.close()


async def _response_chunks(response: Any) -> AsyncIterator[bytes]:
    if response.is_stream_consumed:
        yield response.content
    else:
        async for chunk in response.aiter_raw():
            yield chunk


# Safety-bound: cap receipt text and remove obvious credential tokens before truncation.
_CLAUDE_DIAGNOSTIC_MAX_CHARS = 600
_CLAUDE_DIAGNOSTIC_SECRET = re.compile(r"sk-ant-\S*|\bbearer\s+\S+", re.IGNORECASE)
_CLAUDE_DIAGNOSTIC_REDACTED = "[redacted]"
_CLAUDE_BAD_REQUEST_TYPE = "invalid_request_error"


def _redact_claude_diagnostic(message: str, texts: tuple[str, ...]) -> str:
    # Find spans in the original message so overlapping secrets and echoes are removed together.
    # Matches may end beyond the evidence boundary. Only their starts need to precede it.
    limit = _CLAUDE_DIAGNOSTIC_MAX_CHARS
    spans: list[tuple[int, int]] = []
    for match in _CLAUDE_DIAGNOSTIC_SECRET.finditer(message):
        if match.start() >= limit:
            break
        spans.append(match.span())
    for text in texts:
        if not text:
            continue
        start = message.find(text)
        while 0 <= start < limit:
            spans.append((start, start + len(text)))
            start = message.find(text, start + 1)

    parts: list[str] = []
    cursor = 0
    for start, end in sorted(spans):
        if start >= cursor:
            parts.extend((message[cursor:start], _CLAUDE_DIAGNOSTIC_REDACTED))
        cursor = max(cursor, end)
    parts.append(message[cursor:limit])
    printable = "".join(char if char.isprintable() else " " for char in "".join(parts))
    return printable.strip()[:limit]


def _bad_request_diagnostic(
    error: Mapping[str, Any],
    secret: str,
    safe_request_id: str | None,
    request_texts: tuple[str, ...],
) -> dict[str, str] | None:
    if error.get("type") != _CLAUDE_BAD_REQUEST_TYPE or secret in _CLAUDE_BAD_REQUEST_TYPE:
        return None
    diagnostic = {"type": _CLAUDE_BAD_REQUEST_TYPE}
    if safe_request_id is not None:
        diagnostic["request_id"] = safe_request_id
    message = error.get("message")
    if isinstance(message, str):
        bounded = _redact_claude_diagnostic(message, (secret, *request_texts))
        if bounded:
            diagnostic["message"] = bounded
    return diagnostic


def safe_claude_http_transport(
    secret: str, max_response_bytes: int, inner: Any = None, *, ocr: bool = False
) -> Any:
    """Own the HTTP boundary before SDK DEBUG logging or error decoding.

    SDK 1.12.1 logs arbitrary response headers and transport exceptions at DEBUG
    (_base_client.py:2046-2078). Only fixed error bodies and grammar-checked IDs
    reach it. No process-global logging state is changed.
    """
    import anthropic
    import httpx2

    def refuse_core_debug() -> None:
        if inner is None and any(
            logging.getLogger(name).isEnabledFor(logging.DEBUG)
            for name in (
                "httpcore2.connection",
                "httpcore2.http11",
                "httpcore2.http2",
                "httpcore2.proxy",
                "httpcore2.socks",
            )
        ):
            raise ClaudeSetupError("Claude refuses raw HTTP-core DEBUG logging")

    refuse_core_debug()
    delegate = inner or httpx2.AsyncHTTPTransport(trust_env=False, retries=0)

    class SafeTransport(httpx2.AsyncBaseTransport):
        http_200_received = False
        response_received = False
        bad_request_diagnostic: dict[str, str] | None = None
        diagnostic_redactions: tuple[str, ...] = ()

        async def handle_async_request(self, request: Any) -> Any:
            self.bad_request_diagnostic = None
            response = None
            try:
                refuse_core_debug()
                response = await delegate.handle_async_request(request)
                self.response_received = True
                self.http_200_received = response.status_code == 200
                safe_response = httpx2.Response(response.status_code, request=request)
                encoding = response.headers.get("content-encoding", "identity")
                if encoding != "identity":
                    if ocr:
                        raise OcrError("reader_output_invalid")
                    raise ValueError("Claude compressed HTTP responses are unsupported")
                if (
                    ocr
                    and (declared := response.headers.get("content-length")) is not None
                    and (
                        not declared.isascii()
                        or not declared.isdecimal()
                        or len(declared) > len(str(max_response_bytes))
                        or int(declared) > max_response_bytes
                    )
                ):
                    raise OcrError("response_too_large")
                body = bytearray()
                async for chunk in _response_chunks(response):
                    if len(body) + len(chunk) > max_response_bytes:
                        if ocr:
                            raise OcrError("response_too_large")
                        raise ValueError("Claude HTTP body exceeds the configured limit")
                    body.extend(chunk)
                headers = {"content-type": "application/json"}
                request_id = response.headers.get("request-id")
                if (
                    request_id
                    and re.fullmatch(r"req_[A-Za-z0-9_-]{1,128}", request_id)
                    and secret not in request_id
                ):
                    headers["request-id"] = request_id
                if response.status_code != 200:
                    spend_cap = False
                    try:
                        parsed = loads_bounded(bytes(body), max_depth=MAX_REQUEST_JSON_DEPTH)
                        api_error = parsed.get("error") if isinstance(parsed, dict) else None
                        if isinstance(api_error, dict):
                            details = api_error.get("details")
                            spend_cap = (
                                isinstance(details, dict)
                                and details.get("error_code") == "enforced_spend_limit_reached"
                            )
                            if response.status_code == 400 and not ocr:
                                self.bad_request_diagnostic = _bad_request_diagnostic(
                                    api_error,
                                    secret,
                                    headers.get("request-id"),
                                    self.diagnostic_redactions,
                                )
                    except (ValueError, UnicodeError):
                        pass
                    error: dict[str, object] = {
                        "type": "api_error",
                        "message": "Claude API request failed",
                    }
                    if spend_cap:
                        error["details"] = {"error_code": "enforced_spend_limit_reached"}
                    body = bytearray(_canonical({"type": "error", "error": error}))
                return httpx2.Response(
                    response.status_code, headers=headers, content=bytes(body), request=request
                )
            except OcrError:
                raise
            except Exception as error:
                if isinstance(error, httpx2.TimeoutException):
                    raise httpx2.ReadTimeout(
                        "Claude HTTP transport timed out", request=request
                    ) from None
                if response is not None:
                    safe_response = httpx2.Response(response.status_code, request=request)
                    if response.status_code == 200:
                        raise anthropic.APIResponseValidationError(
                            safe_response,
                            None,
                            message="Claude HTTP 200 response failed validation",
                        ) from None
                    raise anthropic.APIStatusError(
                        "Claude HTTP response failed", response=safe_response, body=None
                    ) from None
                raise httpx2.RequestError("Claude HTTP transport failed", request=request) from None
            finally:
                if response is not None:
                    try:
                        await response.aclose()
                    except Exception:
                        safe_response = httpx2.Response(response.status_code, request=request)
                        if response.status_code == 200:
                            raise anthropic.APIResponseValidationError(
                                safe_response, None, message="Claude HTTP 200 close failed"
                            ) from None
                        raise anthropic.APIStatusError(
                            "Claude HTTP response close failed", response=safe_response, body=None
                        ) from None

        async def aclose(self) -> None:
            await delegate.aclose()

    return SafeTransport()


async def official_claude_client(
    *,
    api_key: str,
    base_url: str,
    timeout: float,
    max_retries: int,
    max_response_bytes: int,
    ocr: bool = False,
) -> _OfficialClaudeClient:
    refuse_sdk_environment()
    if type(max_retries) is not int or max_retries < 0:
        raise ClaudeSetupError("Claude SDK retries must be a non-negative integer")
    import anthropic

    safe_transport = safe_claude_http_transport(api_key, max_response_bytes, ocr=ocr)
    http_client = anthropic.DefaultAsyncHttpxClient(
        follow_redirects=False,
        trust_env=False,
        timeout=bounded_wait(timeout),
        transport=safe_transport,
    )
    try:
        sdk = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=base_url,
            timeout=bounded_wait(timeout),
            max_retries=max_retries,
            http_client=http_client,
            default_headers={"Accept-Encoding": "identity"},
        )
        return _OfficialClaudeClient(sdk, max_response_bytes, safe_transport, ocr=ocr)
    except BaseException:
        await wait_non_abandonable_task(asyncio.create_task(http_client.aclose()))
        raise ClaudeSetupError("Claude SDK client construction failed") from None


async def claude_ocr_message(
    *,
    ledger: ClaudeCallLedger,
    owner: ResolvedOcrClaudeOwner,
    grant: OcrCloudReaderSettings,
    key: str,
    image: PreparedImage,
    seconds: float,
    on_dispatch: Callable[[], None],
) -> Any:
    """Send an OCR request only after one owner transaction admitted both budgets."""
    import anthropic

    width, height = image.reader_input
    # Same conservative image patches and UTF-8 text bound as ClaudeStageClient.prepare.
    input_tokens = len(grant.prompt.encode()) + ((width + 27) // 28) * ((height + 27) // 28)
    model = owner.capabilities
    if input_tokens + grant.max_output_tokens > model.max_input_tokens:
        raise OcrError("image_too_large")
    kwargs: dict[str, Any] = {
        "model": model.model_id,
        "max_tokens": grant.max_output_tokens,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": base64.b64encode(image.png).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": grant.prompt},
                ],
            }
        ],
    }
    geo = owner.settings.inference_geo
    if geo is not None:
        kwargs["inference_geo"] = geo
    encoded = _canonical(kwargs)
    if len(encoded) > model.max_request_bytes:
        raise OcrError("image_too_large")
    usd = owner.settings.escalation.budget.usd
    call = ClaudeUsdCall(model.model_id, input_tokens, grant.max_output_tokens, geo == "us", 1)
    hold = asyncio.create_task(
        asyncio.to_thread(
            ledger.reserve_ocr,
            f"ocr:{uuid4().hex}",
            hashlib.sha256(encoded).hexdigest(),
            grant,
            usd,
            call,
        )
    )
    client: _OfficialClaudeClient | None = None
    state: ClaudeCallState = "cancelled"
    receipt: dict[str, object] = {}
    try:
        reservation = await wait_non_abandonable_task(hold)
        client = await official_claude_client(
            api_key=key,
            base_url=CLAUDE_API_ORIGIN,
            timeout=seconds,
            max_retries=0,
            max_response_bytes=grant.max_response_bytes,
            ocr=True,
        )
        dispatch = asyncio.create_task(ledger.adispatch(reservation))
        try:
            await wait_non_abandonable_task(dispatch)
        finally:
            if dispatch.done() and not dispatch.cancelled() and dispatch.exception() is None:
                state = "ambiguous"
        on_dispatch()
        message = await client.messages.create(**kwargs)
        if message.model == grant.expected_upstream_model:
            receipt = _safe_receipt(message, key)
            state = "succeeded"
        return message
    except ClaudeUsdBudgetExhaustedError:
        raise OcrError("reader_budget_exhausted") from None
    except ClaudeLedgerError:
        raise OcrError("setup_refused") from None
    except anthropic.APITimeoutError:
        raise OcrError("request_timeout") from None
    except anthropic.APIConnectionError as error:
        if isinstance(error.__cause__, OcrError):
            raise OcrError(error.__cause__.code) from None
        raise OcrError("reader_failed") from None
    except ClaudeHttp200Error:
        raise OcrError("reader_output_invalid") from None
    except anthropic.APIStatusError as error:
        if error.status_code != 200:
            state = "api_error"
        raise OcrError("reader_failed") from None
    finally:
        try:
            if hold.done() and not hold.cancelled() and hold.exception() is None:
                await wait_non_abandonable_task(
                    asyncio.create_task(ledger.asettle(hold.result(), state, receipt))
                )
        finally:
            if client is not None:
                await wait_non_abandonable_task(asyncio.create_task(client.close()))


@dataclass(frozen=True, slots=True, repr=False)
class ClaudeImage:
    label: str
    image_id: str
    media_type: str
    width: int
    height: int
    sha256: str
    data: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if not re.fullmatch(
            r"(?:SOURCE|CANDIDATE|REFERENCE:[A-Za-z0-9][A-Za-z0-9._:-]*"
            r"|REGION_PREVIEW:[A-Za-z0-9][A-Za-z0-9._:-]*)",
            self.label,
        ):
            raise ClaudeSetupError("Claude image label is invalid")
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", self.image_id)
            or self.media_type not in _MEDIA_FORMATS
            or type(self.width) is not int
            or type(self.height) is not int
            or min(self.width, self.height) < 1
        ):
            raise ClaudeSetupError("Claude image metadata is invalid")
        if (
            not isinstance(self.data, bytes)
            or not self.data
            or hashlib.sha256(self.data).hexdigest() != self.sha256
        ):
            raise ClaudeSetupError("Claude image integrity failed")


@dataclass(frozen=True, slots=True)
class ClaudeEscalationTicket:
    """Admission context of one escalation call: the owning job, the trigger label and, for
    the count route, the job's cap on calls of the call's role (decision 318(1))."""

    job_id: str
    trigger: ClaudeEscalationTrigger
    role_cap: int | None = None
    # Decision 412: the arm window of a primary-arm call; present exactly for that role's label.
    arm: ClaudeArmAdmission | None = None
    named_sam: ClaudeNamedSamAdmission | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.job_id, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", self.job_id)
            or self.trigger not in CLAUDE_ESCALATION_TRIGGERS
            or not (self.role_cap is None or (type(self.role_cap) is int and self.role_cap >= 1))
            or (self.trigger == CLAUDE_PRIMARY_VLM_TRIGGER) != (self.arm is not None)
            or not (self.arm is None or isinstance(self.arm, ClaudeArmAdmission))
        ):
            raise ClaudeSetupError("Claude escalation ticket is invalid")


@dataclass(frozen=True, slots=True, repr=False)
class ClaudeStageRequest:
    role: ClaudeCallRole
    call_id: str
    prompt_revision: str
    system_text: str
    user_text: str
    schema: Mapping[str, Any]
    images: tuple[ClaudeImage, ...] = ()
    # Labels a saved failing planner reply (decision 551).
    attempt: CaptureAttempt = "first"
    # Decision 755 (D4): this call's own completion bound (a profile value), or ``None`` for
    # ``claude.max_output_tokens``. Inside ``max_tokens`` of the request hash.
    max_output_tokens: int | None = None
    planner_payload_version: Literal["5", "6"] | None = None
    planner_anchor_roles: bool = False
    call_timeout_seconds: float | None = None

    @property
    def contextual_planner(self) -> bool:
        return (
            self.role == "planner"
            and self.planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        )

    def __post_init__(self) -> None:
        if self.max_output_tokens is not None and (
            type(self.max_output_tokens) is not int or self.max_output_tokens < 1
        ):
            raise ClaudeSetupError("Claude stage max_output_tokens is invalid")
        object.__setattr__(self, "schema", deep_freeze(self.schema))
        object.__setattr__(self, "images", tuple(self.images))


@dataclass(frozen=True, slots=True, repr=False)
class ClaudeStageCompletion[T]:
    value: T
    content: str
    sha256: str
    receipt: Mapping[str, object]
    request_sha256: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ClaudePlacementRequest(ClaudeStageRequest):
    # The named stage may replace the request's call ID before it reserves the slot.
    proof_owner: object = field(default_factory=object, repr=False, compare=False)


class ClaudeRejectedPlacementError(PlannerProviderError):
    """A rejected placement whose native attempt supplies transport proof."""

    def __init__(
        self,
        request: ClaudePlacementRequest,
        reservation: ClaudeReservation,
        response_sha256: str,
        image_manifests: object,
    ) -> None:
        super().__init__(PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256=response_sha256)
        self.proof_owner = request.proof_owner
        self.call_id = reservation.call_id
        self.request_sha256 = reservation.request_sha256
        self.image_manifests: object = deep_freeze(image_manifests)


def transfer_entries(manifests: Sequence[Mapping[str, object]]) -> list[dict[str, Any]]:
    """The receipt image manifests as job-record entries (the fields of the local route)."""

    return [
        {
            "image_id": item["image_id"],
            "original_sha256": item["original_sha256"],
            "original_bytes": item["original_bytes"],
            "original_width": item["original_width"],
            "original_height": item["original_height"],
            "transfer_sha256": item["transfer_sha256"],
            "transfer_bytes": item["bytes"],
            "transfer_width": item["width"],
            "transfer_height": item["height"],
            "transfer_scaled": item["transfer_scaled"],
            "tone_transform": item["tone_transform"],
        }
        for item in manifests
    ]


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _contains_escaped_credential(content: str, credential: str) -> bool:
    # Decode escape tokens even when the reply is truncated and has no complete JSON string.
    def decode(match: re.Match[str]) -> str:
        escape = match[0][1:]
        if escape.startswith("u"):
            return chr(int(escape[1:], 16))
        return escape.translate(_JSON_ESCAPE_CHARACTERS)

    decoded = _JSON_ESCAPE.sub(decode, content)
    # JSON escapes supplementary characters as two UTF-16 code units.
    if any(ord(char) > 0xFFFF for char in credential):
        decoded = decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")
    return credential in decoded


def _normalise_image(
    image: ClaudeImage,
    model: ClaudeModelCapabilities,
    transfer: ImageTransferSettings,
    image_count: int,
    *,
    spatial_evidence: bool = False,
) -> tuple[dict[str, object], dict[str, object]]:
    # Decode-safety bound (artifact-bound: the documented maximum edge). The original's byte
    # size is not refused anywhere before the fit: the fit below brings its PNG derivative under
    # the profile bound, and the transfer bytes are bounded by ``max_total_image_bytes``.
    if max(image.width, image.height) > model.max_image_edge:
        raise ClaudeImageTransferError(
            "Claude image exceeds the snapshot edge limit", code=IMAGE_TRANSFER_UNFITTABLE
        )
    try:
        with Image.open(io.BytesIO(image.data)) as opened:
            if opened.format != _MEDIA_FORMATS[image.media_type]:
                raise ClaudeSetupError(
                    "Claude image format or geometry does not match its manifest"
                )
            orientation = read_image_orientation(image.data, opened)
            encoded_width, encoded_height = opened.size
            oriented_geometry = oriented_size(opened.size, orientation)
            # The answer of a spatial role is read in the displayed frame, so its image must
            # declare that frame. Planner context may also declare the stored one.
            permitted_geometry = {oriented_geometry}
            if not spatial_evidence:
                permitted_geometry.add(opened.size)
            if (image.width, image.height) not in permitted_geometry:
                raise ClaudeSetupError("Claude image geometry does not match its manifest")
            turned_cmyk = is_turned_cmyk(opened, orientation)
            with displayed_image(image.data, opened) as oriented:
                exif_present = 274 in opened.getexif()
                # High-bit-depth samples are rescaled by value range (never clipped).
                tone = TONE_UPRIGHT_CMYK_TO_SRGB if turned_cmyk else tone_transform_of(oriented)
                narrowed = to_eight_bit(oriented)
                output_mode = (
                    "RGBA"
                    if "A" in narrowed.getbands() or "transparency" in oriented.info
                    else "RGB"
                )
                icc = oriented.info.get("icc_profile")
                try:
                    if turned_cmyk:
                        normalized = turned_cmyk_to_srgb(opened, oriented)
                    elif icc:
                        if not isinstance(icc, bytes):
                            raise ValueError("Claude ICC profile is invalid")
                        with io.BytesIO(icc) as profile_stream:
                            source_profile = ImageCms.ImageCmsProfile(profile_stream)
                            transformed = ImageCms.profileToProfile(
                                narrowed,
                                source_profile,
                                ImageCms.createProfile("sRGB"),
                                outputMode=output_mode,
                            )
                        if transformed is None:
                            raise ValueError("Claude ICC transformation failed")
                        normalized = transformed
                    else:
                        normalized = narrowed.convert(output_mode)
                finally:
                    if narrowed is not oriented:
                        narrowed.close()
                try:
                    # Lossless PNG derivative (alpha kept); a uniform downscale only when the
                    # profile's byte or edge bound needs it, never a crop or an upscale.
                    fitted = fit_decoded(
                        normalized,
                        transfer,
                        encode=encode_png,
                        edge_cap=(
                            model.many_images_max_edge
                            if image_count > model.many_images_threshold
                            else None
                        ),
                    )
                    data, width, height = fitted.data, fitted.width, fitted.height
                finally:
                    normalized.close()
    except ClaudeSetupError:
        raise
    except ImageTransferError as error:
        raise ClaudeImageTransferError(f"Claude {error}", code=error.code) from None
    except ImageFrameError:
        raise ClaudeImageTransferError(
            "Claude image must be a single still frame", code=IMAGE_TRANSFER_MULTIFRAME
        ) from None
    except Image.DecompressionBombError:
        raise ClaudeImageTransferError(
            "Claude image declares more pixels than can be decoded", code=IMAGE_TRANSFER_OVERSIZED
        ) from None
    except (OSError, ValueError, UnidentifiedImageError, ImageCms.PyCMSError):
        raise ClaudeSetupError("Claude image could not be decoded safely") from None
    # Integrity check of the fit against the documented limits (the profile is validated
    # against the same snapshot, so this only fires on a defect).
    if (
        max(width, height) > model.max_image_edge
        or (
            image_count > model.many_images_threshold
            and max(width, height) > model.many_images_max_edge
        )
        or 4 * ((len(data) + 2) // 3) > model.max_base64_image_bytes
    ):
        raise ClaudeSetupError("Claude normalized image exceeds the snapshot limits")
    # The one record both routes build: the original is in the oriented (displayed) frame.
    record = ImageTransferRecord.of(image.data, oriented_geometry, data, (width, height), tone)
    manifest: dict[str, object] = {
        "label": image.label,
        "image_id": image.image_id,
        "original_sha256": image.sha256,
        "transfer_sha256": record.transfer_sha256,
        "width": width,
        "height": height,
        "original_media_type": image.media_type,
        "original_width": record.original_width,
        "original_height": record.original_height,
        "encoded_width": encoded_width,
        "encoded_height": encoded_height,
        "original_bytes": record.original_bytes,
        "transfer_scaled": record.scaled,
        "tone_transform": record.tone_transform,
        "declared_width": image.width,
        "declared_height": image.height,
        "exif_orientation": orientation,
        "exif_present": exif_present,
        "normalization_revision": NORMALIZATION_REVISION,
        "transfer_media_type": "image/png",
        "bytes": len(data),
    }
    block: dict[str, object] = {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.b64encode(data).decode("ascii"),
        },
    }
    return block, manifest


def _exact_edit_image(
    image: ClaudeImage,
    model: ClaudeModelCapabilities,
    transfer: ImageTransferSettings,
    image_count: int,
) -> tuple[dict[str, object], dict[str, object]]:
    """The registered attachment as it is, or turned upright and changed in no other way.

    A provider ignores the orientation tag, so a rotated attachment is sent as a lossless PNG of
    its displayed frame. Its manifest has its own revision and binds both identities. It is never
    scaled: a derivative over a bound is refused like an original over it. A rotated CMYK
    attachment has no such form (decision 1237): it is converted to sRGB, and its manifest says so
    with a revision and a transform name of its own.
    """
    from image_correction.image_headers import read_png_structure, require_single_frame_image

    data = image.data
    edge = max(image.width, image.height)
    if edge > min(model.max_image_edge, transfer.max_edge_px) or (
        image_count > model.many_images_threshold and edge > model.many_images_max_edge
    ):
        raise ClaudeSetupError("named edit attachment exceeds its transfer bounds")
    try:
        require_single_frame_image(data)
        with Image.open(io.BytesIO(data)) as opened:
            orientation = read_image_orientation(data, opened)
            if opened.format != _MEDIA_FORMATS[image.media_type] or oriented_size(
                opened.size, orientation
            ) != (image.width, image.height):
                raise ValueError("named edit image metadata mismatch")
            revision, tone = "named-edit-exact-v1", TONE_NONE
            if orientation == 1:
                opened.load()
                sent, media_type = data, image.media_type
            else:
                revision = "named-edit-upright-v1"
                if is_turned_cmyk(opened, orientation):
                    revision, tone = "named-edit-upright-srgb-v1", TONE_UPRIGHT_CMYK_TO_SRGB
                    with (
                        displayed_image(data, opened) as upright,
                        turned_cmyk_to_srgb(opened, upright) as converted,
                    ):
                        sent = encode_png(converted)
                # The decoder narrows 16-bit colour samples, which is more than a turn.
                elif (
                    opened.format == "PNG"
                    and read_png_structure(data).bit_depth == 16
                    and not opened.mode.startswith("I;16")
                ):
                    sent = upright_sixteen_bit_png(data)
                else:
                    with displayed_image(data, opened) as upright:
                        sent = encode_png(upright, icc_profile=upright.info.get("icc_profile"))
                media_type = "image/png"
    except ImageTransferError as error:
        raise ClaudeImageTransferError(f"Claude {error}", code=error.code) from None
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ClaudeSetupError("named edit attachment is not a canonical image") from None
    if (
        len(sent) > transfer.max_transfer_bytes
        or 4 * ((len(sent) + 2) // 3) > model.max_base64_image_bytes
    ):
        raise ClaudeSetupError("named edit attachment exceeds its transfer bounds")
    manifest: dict[str, object] = {
        "label": image.label,
        "image_id": image.image_id,
        "original_sha256": image.sha256,
        "transfer_sha256": hashlib.sha256(sent).hexdigest(),
        "original_width": image.width,
        "original_height": image.height,
        "width": image.width,
        "height": image.height,
        "original_media_type": image.media_type,
        "transfer_media_type": media_type,
        "original_bytes": len(data),
        "bytes": len(sent),
        "transfer_scaled": False,
        "tone_transform": tone,
        "normalization_revision": revision,
    }
    if orientation != 1:
        manifest["exif_orientation"] = orientation
    block: dict[str, object] = {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64.b64encode(sent).decode("ascii"),
        },
    }
    return block, manifest


class ClaudeStageClient:
    """Role-gated transport; all local checks precede durable reservation."""

    def __init__(
        self,
        paths: ProjectPaths,
        settings: ClaudeSettings,
        ledger: ClaudeCallLedger,
        secret_loader: SecretLoader,
        *,
        allow_cloud: bool,
        client_factory: ClaudeClientFactory | None = None,
        failure_capture: PlannerFailureCapture | None = None,
        _named_edit: bool = False,
        arm_reader_cap: int | None = None,
    ) -> None:
        self._paths = paths
        try:
            ledger.require_matching_named_window(settings.ledger)
        except ClaudeLedgerError:
            raise ClaudeSetupError(
                "Claude client and ledger bind different named windows"
            ) from None
        # ``None`` is the switch off (``requirement_planner.schema_failure_capture.enabled``).
        self._failure_capture = failure_capture
        # Only the guarded edit stage carries generation ceilings from the shared ledger.
        context = CLAUDE_NAMED_EDIT_PROFILE_CONTEXT if _named_edit else None
        try:
            self.settings = ClaudeSettings.model_validate(settings.model_dump(), context=context)
        except ValidationError:
            raise ClaudeSetupError("Claude stage settings failed validation") from None
        if _named_edit and self.settings.escalation.named_primary_roles is not None:
            raise ClaudeSetupError("named edit client cannot grant generation primary roles")
        self._named_edit = _named_edit
        if allow_cloud is not True or not self.settings.enabled:
            raise ClaudeSetupError("Claude requires enabled configuration and allow_cloud")
        refuse_sdk_environment()
        self._storage = resolve_claude_storage(paths, self.settings)
        load_capabilities(paths, self.settings)
        self._ledger = ledger
        self._secret_loader = secret_loader
        self._client_factory = client_factory or official_claude_client
        arm = self.settings.escalation.primary_vlm_arm
        self._arm_reader_cap = arm_reader_cap
        self._standalone_manifest = None
        if arm.standalone:
            from image_correction.claude_arm_manifest import load_arm_job_manifest

            if type(arm_reader_cap) is not int or arm_reader_cap < 1:
                raise ClaudeSetupError("standalone Claude arm requires the reviewed reader cap")
            self._standalone_manifest = load_arm_job_manifest(
                paths, arm, ArmLimits.of(self.settings)
            )

    def _standalone_ticket(self, request: ClaudeStageRequest) -> ClaudeEscalationTicket:
        from image_correction.claude_arm_manifest import ARM_GENERATION_MODE
        from image_correction.model_text_reader import (
            ModelTextReadingError,
            current_model_text_session,
        )

        try:
            job = current_model_text_session()
        except ModelTextReadingError as error:
            raise ClaudePreDispatchError(
                "request_admission", "claude_arm_job_unbound", error
            ) from None
        manifest = self._standalone_manifest
        if (
            manifest is None
            or not job.generation
            or not job.allow_cloud
            or not manifest.admits(mode=ARM_GENERATION_MODE, original_sha256=job.request_sha256)
        ):
            raise ClaudePreDispatchError("request_admission", "claude_arm_job_refused")
        planner_calls = self.settings.roles.planner_primary.calls_per_job
        return ClaudeEscalationTicket(
            job.request_id,
            CLAUDE_PRIMARY_VLM_TRIGGER,
            planner_calls if request.role == "planner" else self._arm_reader_cap,
            ClaudeArmAdmission.from_settings(self.settings),
        )

    def ledger_counts(self) -> dict[str, int]:
        return self._ledger.counts()

    def __repr__(self) -> str:
        return (
            f"ClaudeStageClient(provider={CLAUDE_PROVIDER_ID!r}, "
            f"model={self.settings.model_id!r}, credentials=<redacted>)"
        )

    def require_description_credential(self) -> None:
        self._secret_loader.validate_file(
            self.settings.api_key_file.replace("\\", "/").removeprefix("./")
        )

    def usd_call(self, input_tokens_upper: int) -> ClaudeUsdCall:
        """The reservation bound of one logical call: this profile's model, output cap and
        inference geography, and 1 + ``sdk_max_retries`` attempts (decision 321(2))."""

        return ClaudeUsdCall(
            self.settings.model_id,
            input_tokens_upper,
            self.settings.max_output_tokens,
            self.settings.inference_geo == "us",
            self.settings.attempts_per_call,
        )

    def max_priced_call(self) -> ClaudeUsdCall:
        capabilities = load_capabilities(self._paths, self.settings)
        return self.usd_call(capabilities.max_input_tokens - self.settings.max_output_tokens)

    def prepare(
        self, request: ClaudeStageRequest, *, escalation: bool = False, exact_images: bool = False
    ) -> tuple[dict[str, Any], dict[str, object]]:
        refuse_sdk_environment()
        model = load_capabilities(self._paths, self.settings)
        # Escalation admits only its own switches (never audit); evaluation only its roles.
        standalone = (
            self.settings.escalation.primary_vlm_arm.standalone
            and request.role in CLAUDE_STANDALONE_ARM_ROLES
        )
        admitted = (
            escalation and request.role in CLAUDE_ROLES and self.settings.roles.allows(request.role)
            if standalone
            else self.settings.escalation.allows(request.role)
            if escalation
            else request.role in CLAUDE_ROLES and self.settings.roles.allows(request.role)
        )
        if (
            not admitted
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", request.call_id)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", request.prompt_revision)
        ):
            raise ClaudeSetupError("Claude stage is not admitted by the profile")
        if (
            not request.system_text.strip()
            or not request.user_text.strip()
            or len(request.images) > self.settings.max_images
            or len({image.image_id for image in request.images}) != len(request.images)
        ):
            raise ClaudeSetupError("Claude stage inputs are invalid")
        system_text = request.system_text
        projected = project_claude_response_schema(request.schema)
        prompt_only = self.settings.effective_response_format_mode(request.role) == "prompt_only"
        prompt_parts = [request.prompt_revision]
        if prompt_only:
            # The provider projection strips local bounds and can simplify planner branches.
            schema_bytes = _canonical(deep_thaw(request.schema))
            system_text += _BARE_JSON_REPLY
        else:
            try:
                if request.contextual_planner:
                    simplify_claude_v16_planner_schema(projected)
                elif request.planner_anchor_roles:
                    compact_claude_planner_schema(projected)
                optional_limit = self.settings.max_optional_parameters_per_object
                validate_claude_schema_budget(
                    projected, max_optional_parameters_per_object=optional_limit
                )
            except ValueError as error:
                raise ClaudeSetupError(str(error)) from None
            schema_bytes = _canonical(projected)
        prompt_parts.append(system_text)
        schema_text = _REPLY_SCHEMA_LABEL + schema_bytes.decode("utf-8") if prompt_only else None
        if schema_text is not None:
            prompt_parts.append(schema_text)
        prompt_parts.append(request.user_text)
        if sum(len(part.encode()) for part in prompt_parts[1:]) > self.settings.max_prompt_bytes:
            raise ClaudeSetupError("Claude prompt exceeds the configured byte budget")
        spatial = request.role in {"audit", "verification", "verification_primary", "count"}
        if exact_images:
            fitted = [
                _exact_edit_image(image, model, self.settings.image_transfer, len(request.images))
                for image in request.images
            ]
            if (
                sum(cast(int, manifest["bytes"]) for _, manifest in fitted)
                > self.settings.max_total_image_bytes
            ):
                raise ClaudeSetupError("named edit attachments exceed the transfer byte budget")
        else:
            fitted = [
                _normalise_image(
                    image,
                    model,
                    self.settings.image_transfer,
                    len(request.images),
                    spatial_evidence=spatial,
                )
                for image in request.images
            ]

        def refit(index: int, share: int) -> tuple[dict[str, object], dict[str, object]]:
            try:
                return _normalise_image(
                    request.images[index],
                    model,
                    self.settings.image_transfer.model_copy(update={"max_transfer_bytes": share}),
                    len(request.images),
                    spatial_evidence=spatial,
                )
            except ClaudeImageTransferError as error:
                raise ImageTransferError("share unfittable", code=error.code) from None

        # The total bound is on the transfer bytes: a set over it is scaled down, image by image.
        if not exact_images:
            try:
                fitted = fit_total(
                    fitted,
                    size_of=lambda item: cast(int, item[1]["bytes"]),
                    refit=refit,
                    budget=self.settings.max_total_image_bytes,
                )
            except ImageTransferError as error:
                raise ClaudeImageTransferError(f"Claude {error}", code=error.code) from None
        blocks: list[dict[str, object]] = []
        manifests: list[dict[str, object]] = []
        for image, (block, manifest) in zip(request.images, fitted, strict=True):
            blocks.extend(({"type": "text", "text": f"IMAGE_LABEL: {image.label}"}, block))
            manifests.append(manifest)
        if schema_text is not None:
            blocks.append({"type": "text", "text": schema_text})
        blocks.append({"type": "text", "text": request.user_text})
        system: object = system_text
        if self.settings.prompt_cache == "system":
            system = [
                {
                    "type": "text",
                    "text": system_text,
                    "cache_control": {"type": "ephemeral", "ttl": self.settings.prompt_cache_ttl},
                }
            ]
        inference = self.settings.role_inference.for_role(request.role)
        # Decision 755 allows a stage (such as rewrite) to lower the profile output cap.
        max_tokens = (
            self.settings.max_output_tokens
            if request.max_output_tokens is None
            else request.max_output_tokens
        )
        if max_tokens > self.settings.max_output_tokens:
            raise ClaudeSetupError(
                "Claude stage max_output_tokens exceeds claude.max_output_tokens"
            )
        if (
            inference.thinking_budget_tokens is not None
            and inference.thinking_budget_tokens >= max_tokens
        ):
            raise ClaudeSetupError(
                "Claude thinking budget must be less than stage max_output_tokens"
            )
        kwargs: dict[str, Any] = {
            "model": self.settings.model_id,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": blocks}],
        }
        # Effort and thinking are the role's own row of the profile (decision 540), never a global.
        output_config: dict[str, Any] = {}
        if not prompt_only:
            output_config["format"] = {"type": "json_schema", "schema": projected}
        if inference.effort is not None:
            output_config["effort"] = inference.effort
        if output_config:
            kwargs["output_config"] = output_config
        if inference.thinking_mode != "default":
            thinking: dict[str, object] = {"type": inference.thinking_mode}
            if (
                inference.thinking_mode in {"adaptive", "enabled"}
                and inference.thinking_display is not None
            ):
                thinking["display"] = inference.thinking_display
            if inference.thinking_mode == "enabled":
                thinking["budget_tokens"] = inference.thinking_budget_tokens
            kwargs["thinking"] = thinking
        if self.settings.sampling_temperature is not None:
            kwargs["temperature"] = self.settings.sampling_temperature
        if self.settings.inference_geo is not None:
            kwargs["inference_geo"] = self.settings.inference_geo
        if len(_canonical(kwargs)) > model.max_request_bytes:
            raise ClaudeSetupError("Claude request body exceeds the snapshot limit")
        # UTF-8 bytes upper-bound text tokens; image token formula is documented in
        # N069. This conservative local bound is not an exact tokenizer measurement.
        text_upper = (
            len(system_text.encode())
            + sum(
                len(cast(str, block["text"]).encode())
                for block in blocks
                if block["type"] == "text"
            )
            + (0 if prompt_only else len(schema_bytes))
        )
        image_upper = sum(
            ((cast(int, item["width"]) + 27) // 28) * ((cast(int, item["height"]) + 27) // 28)
            for item in manifests
        )
        if text_upper + image_upper + self.settings.max_output_tokens > model.max_input_tokens:
            raise ClaudeSetupError("Claude request exceeds the conservative context bound")
        receipt: dict[str, object] = {
            "provider_id": CLAUDE_PROVIDER_ID,
            "model_id": self.settings.model_id,
            "runtime_revision": CLAUDE_RUNTIME_REVISION,
            "schema_sha256": hashlib.sha256(schema_bytes).hexdigest(),
            "images": manifests,
            "prompt_sha256": hashlib.sha256(_canonical(prompt_parts)).hexdigest(),
            "snapshot_sha256": self.settings.capability_snapshot_sha256,
            "response_identity_verified": False,
        }
        # Worst-case input bound the USD guard prices an un-settled call from (every purpose).
        receipt["input_tokens_upper_bound"] = text_upper + image_upper
        return kwargs, receipt

    async def _open_client(
        self, kwargs: dict[str, Any], timeout: float, *, role: str, named_edit: bool
    ) -> tuple[ClaudeAsyncClient, str]:
        try:
            loaded = await run_non_abandonable_thread(
                self._secret_loader.load,
                self.settings.api_key_file.replace("\\", "/").removeprefix("./"),
            )
            refuse_sdk_environment()
            if loaded.value in _canonical(kwargs).decode("utf-8"):
                raise ClaudeSetupError("Claude request contains credential material")
            created = self._client_factory(
                api_key=loaded.value,
                base_url=self.settings.base_url or CLAUDE_API_ORIGIN,
                timeout=timeout,
                max_retries=self.settings.sdk_max_retries,
                max_response_bytes=self.settings.max_response_bytes,
            )
            client = await created if inspect.isawaitable(created) else created
        except (ClaudeSetupError, SecretLoadError) as error:
            record_claude_refusal(role, "client_setup", "claude_setup_refused", error)
            if not named_edit:
                raise
            raise ClaudePreDispatchError("client_setup", "claude_setup_refused", error) from None
        return client, loaded.value

    async def complete[T](
        self,
        request: ClaudeStageRequest,
        validator: Callable[[Mapping[str, Any]], T],
        *,
        deadline: float | None = None,
        escalation: ClaudeEscalationTicket | None = None,
        reserve_before_credentials: bool = False,
        named_edit_binding: Mapping[str, object] | None = None,
        exact_evaluation_candidate: bool = False,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
    ) -> ClaudeStageCompletion[T]:
        """One bounded call; ``escalation`` selects the decision-236 budget and counting.

        ``is_active`` is asked before the reservation, after it and before the send.
        ``dispatch_is_active`` is asked under the ledger lock at the dispatch mark, so it must
        read no store.

        Escalation counting: any HTTP 200 succeeds (per-job and per-day caps), a non-200
        status is an API error (error stop only), and a call with no status line at all
        (timeout or connection failure) uses ``no_response`` except for mark inventory. A mark
        call that may have been sent remains ``ambiguous`` and consumes its role cap.
        """

        if exact_evaluation_candidate and (
            not reserve_before_credentials
            or request.role != "verification"
            or escalation is not None
        ):
            raise ClaudeSetupError("exact candidate reads need named evaluation verification")
        if is_active is not None and not is_active():
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False)
        if escalation is not None and not isinstance(escalation, ClaudeEscalationTicket):
            raise ClaudeSetupError("Claude escalation ticket is invalid")
        if (
            self.settings.escalation.primary_vlm_arm.standalone
            and request.role in CLAUDE_STANDALONE_ARM_ROLES
        ):
            if (
                escalation is not None
                or reserve_before_credentials
                or named_edit_binding is not None
            ):
                raise ClaudeSetupError("the standalone arm binds its own reservation")
            escalation = self._standalone_ticket(request)
        if self.settings.escalation.primary_vlm_arm.standalone and (
            escalation is None or escalation.arm != ClaudeArmAdmission.from_settings(self.settings)
        ):
            raise ClaudeSetupError("the standalone arm requires its pinned reservation")
        if self._named_edit != (named_edit_binding is not None):
            raise ClaudeSetupError("Claude stage and named edit admission differ")
        if reserve_before_credentials and (
            escalation is not None
            or (
                request.role != "verification"
                and (
                    named_edit_binding is None or request.role not in {"planner", "audit", "reader"}
                )
            )
            or self.settings.ledger.reader_window is None
        ):
            raise ClaudeSetupError("early admission requires named evaluation verification")
        if named_edit_binding is not None and not (
            reserve_before_credentials
            and named_edit_binding.get("slot_id") == request.call_id
            and named_edit_binding.get("window") == self.settings.ledger.reader_window
        ):
            raise ClaudeSetupError("named edit reservation binding differs from its request")
        # CR6: the count role only under its primary-route label, that label only for it.
        if escalation is not None and not escalation_label_admitted(
            request.role, escalation.trigger
        ):
            raise ClaudeSetupError("Claude escalation label does not admit the call role")
        named_primary = (
            escalation is not None and escalation.trigger == CLAUDE_NAMED_PRIMARY_TRIGGER
        )
        if named_primary:
            # Decision 755: a named primary call carries the job admission of the profile's grant
            # for a granted role; images are allowed (the reference images of the rewrite).
            assert escalation is not None
            primary_grant = self.settings.escalation.named_primary_roles
            if (
                escalation.named_sam is None
                or primary_grant is None
                or not primary_grant.grants(request.role)
                or escalation.named_sam.manifest_sha256 != primary_grant.job_manifest_sha256
                or escalation.named_sam.share_id not in (None, self.settings.unregistered_share_id)
                or (
                    request.role == CLAUDE_CONCEPT_SELECT_ROLE
                    and (
                        request.images
                        or escalation.role_cap != primary_grant.concept_select_max_calls_per_job
                    )
                )
            ):
                raise ClaudeSetupError("a named primary call requires the profile's manifest grant")
        elif escalation is not None and (
            (escalation.trigger == CLAUDE_NAMED_SAM_CONCEPT_TRIGGER)
            != (escalation.named_sam is not None)
            or (escalation.named_sam is not None and request.images)
        ):
            raise ClaudeSetupError("named SAM concept requires its job grant and text-only input")
        if not named_primary and escalation is not None and escalation.named_sam is not None:
            grant = self.settings.escalation.named_sam_concept
            if (
                grant is None
                or escalation.named_sam.manifest_sha256 != grant.job_manifest_sha256
                # Only the named primary grant admits an unregistered job into a share.
                or escalation.named_sam.share_id is not None
            ):
                raise ClaudeSetupError("named SAM concept requires the profile's manifest grant")
        try:
            kwargs, receipt = await run_non_abandonable_thread(
                lambda: self.prepare(
                    request,
                    escalation=escalation is not None,
                    exact_images=exact_evaluation_candidate,
                )
            )
        except ClaudeImageTransferError:
            raise
        except ClaudeSetupError as error:
            record_claude_refusal(
                request.role, "request_preparation", "claude_request_preparation_refused", error
            )
            if named_edit_binding is None:
                raise
            raise ClaudePreDispatchError(
                "request_preparation", "claude_request_preparation_refused", error
            ) from None
        if escalation is not None:
            receipt["escalation_trigger"] = escalation.trigger
        remaining = (
            self.settings.request_timeout_seconds
            if deadline is None
            else min(
                self.settings.request_timeout_seconds, deadline - asyncio.get_running_loop().time()
            )
        )
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False)
        if request.role == CLAUDE_MARK_INVENTORY_ROLE:
            from image_correction.mark_inventory import require_unscaled_mark_transfers

            require_unscaled_mark_transfers(cast(list[dict[str, object]], receipt["images"]))
        # Named evaluation routes prove durable admission before loading the credential.
        client, credential = (
            (None, "")
            if reserve_before_credentials
            else await self._open_client(kwargs, remaining, role=request.role, named_edit=False)
        )
        reservation: ClaudeReservation | None = None
        state: ClaudeCallState = "cancelled"
        guarded_handoff = dispatch_is_active is not None
        thinking: _ThinkingSummary | None = None
        bad_request_diagnostic: dict[str, str] | None = None
        reply_diagnostic: dict[str, str] = {}
        request_sha256 = hashlib.sha256(_canonical(kwargs)).hexdigest()
        if named_edit_binding is not None:
            receipt["named_edit"] = dict(named_edit_binding)
            receipt["request_sha256"] = request_sha256
        # Every call, whatever its purpose, is priced at its worst case before any network I/O.
        usd_call = self.usd_call(cast(int, receipt["input_tokens_upper_bound"]))
        reserve_task = asyncio.create_task(
            asyncio.to_thread(
                self._ledger.reserve_escalation,
                request.call_id,
                request_sha256,
                request.role,
                escalation.job_id,
                self.settings.escalation.budget,
                usd_call,
                escalation.role_cap,
                escalation.arm,
                escalation.named_sam,
            )
            if escalation is not None
            else asyncio.to_thread(
                self._ledger.reserve,
                request.call_id,
                request_sha256,
                request.role,
                self.settings.escalation.budget.usd,
                usd_call,
            )
        )
        try:
            try:
                reservation = await wait_non_abandonable_task(reserve_task)
            except ClaudeNamedEditSlotReservedError as error:
                record_claude_refusal(request.role, "ledger_reservation", error.code, error)
                raise
            except ClaudeBudgetExhaustedError as error:
                code = (
                    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
                    if isinstance(error, ClaudeUsdBudgetExhaustedError)
                    else PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED
                    if isinstance(error, ClaudeArmWindowExhaustedError)
                    else PlannerEscalationFailureCode.BUDGET_EXHAUSTED
                )
                record_claude_refusal(request.role, "ledger_reservation", code.value, error)
                raise
            except ClaudeLedgerError as error:
                record_claude_refusal(
                    request.role, "ledger_reservation", "claude_ledger_refused", error
                )
                if named_edit_binding is None:
                    raise
                raise ClaudePreDispatchError(
                    "ledger_reservation", "claude_ledger_refused", error
                ) from None
            if is_active is not None and not is_active():
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                )
            if client is None:
                if deadline is not None:
                    remaining = min(remaining, deadline - asyncio.get_running_loop().time())
                    if remaining <= 0:
                        raise PlannerProviderError(
                            PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                        )
                client, credential = await self._open_client(
                    kwargs, remaining, role=request.role, named_edit=named_edit_binding is not None
                )
            if not guarded_handoff:
                state = "ambiguous"
            try:
                await self._ledger.adispatch(reservation, dispatch_is_active)
            except ClaudeDispatchExpiredError:
                state = "cancelled"  # The mark was not written and nothing was sent.
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                ) from None
            except ClaudeLedgerError as error:
                record_claude_refusal(
                    request.role, "ledger_dispatch", "claude_ledger_refused", error
                )
                if named_edit_binding is None:
                    raise
                raise ClaudePreDispatchError(
                    "ledger_dispatch", "claude_ledger_refused", error
                ) from None
            remaining = (
                min(remaining, self.settings.request_timeout_seconds)
                if deadline is None
                else min(remaining, deadline - asyncio.get_running_loop().time())
            )
            if remaining <= 0 or (is_active is not None and not is_active()):
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                )
            try:
                if isinstance(client, _OfficialClaudeClient):
                    system = kwargs["system"]
                    transmitted_system = system if isinstance(system, str) else system[0]["text"]
                    redactions = [request.system_text, request.user_text, transmitted_system]
                    if self.settings.effective_response_format_mode(request.role) == "prompt_only":
                        schema_block = kwargs["messages"][0]["content"][-2]["text"]
                        redactions.append(schema_block[len(_REPLY_SCHEMA_LABEL) :])
                    client.bind_diagnostic_redactions(*redactions)
                create_message = client.messages.create
                if guarded_handoff:
                    if deadline is not None:
                        remaining = min(remaining, deadline - asyncio.get_running_loop().time())
                    if (
                        remaining <= 0
                        or (is_active is not None and not is_active())
                        or (
                            dispatch_is_active is not None
                            and dispatch_is_active is not is_active
                            and not dispatch_is_active()
                        )
                    ):
                        raise TimeoutError
                if request.call_timeout_seconds is not None:
                    remaining = min(remaining, request.call_timeout_seconds)
                async with asyncio.timeout(remaining):
                    state = "ambiguous"
                    message = await create_message(**kwargs)
            except Exception as error:
                import anthropic

                # Caller-facing failure details contain only the class and status.
                detail = provider_failure_detail(error)
                if isinstance(error, TimeoutError) and state == "cancelled":
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                    ) from None
                if isinstance(error, ClaudeHttp200Error):
                    state = "succeeded"
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.RESPONSE_FAILURE, provider_detail=detail
                    ) from None
                if isinstance(error, anthropic.APIStatusError):
                    if error.status_code == 400 and isinstance(client, _OfficialClaudeClient):
                        bad_request_diagnostic = client.bad_request_diagnostic
                    if error.status_code == 200:
                        state = "succeeded"
                        outcome = PlannerAttemptOutcome.RESPONSE_FAILURE
                    else:
                        state = "api_error"
                        outcome = _status_outcome(error)
                    raise PlannerProviderError(outcome, provider_detail=detail) from None
                if isinstance(error, anthropic.APIResponseValidationError):
                    state = "succeeded"
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.RESPONSE_FAILURE, provider_detail=detail
                    ) from None
                # SDK 1.12.1 raises APITimeoutError/APIConnectionError only when send()
                # failed before a response (_base_client.py:2053-2062). The flags below
                # still promote a call whose status line did arrive.
                # A possibly sent mark call keeps its role and USD reservation.
                no_response = (
                    escalation is not None
                    and request.role != CLAUDE_MARK_INVENTORY_ROLE
                    and isinstance(error, (TimeoutError, anthropic.APIConnectionError))
                )
                if isinstance(error, (TimeoutError, anthropic.APITimeoutError)):
                    if no_response:
                        state = "no_response"
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.DEADLINE_EXCEEDED, provider_detail=detail
                    ) from None
                if no_response:
                    state = "no_response"
                raise PlannerProviderError(
                    PlannerAttemptOutcome.PROVIDER_FAILURE, provider_detail=detail
                ) from None
            state = "succeeded"  # Every returned HTTP 200 counts before parsing/validation.
            receipt.update(_safe_receipt(message, credential))
            receipt["response_identity_verified"] = (
                getattr(message, "model", None) == self.settings.model_id
            )
            if named_edit_binding is not None and not receipt["response_identity_verified"]:
                raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
            content = _response_text(message, self.settings)
            if credential in content:
                raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
            digest = hashlib.sha256(content.encode()).hexdigest()
            receipt["response_sha256"] = digest
            # Only an accepted reply (end_turn) has a summary to keep; a max_tokens stop raised
            # above. The summary is stored for the roles whose row asks for it, bound to `digest`.
            if (
                self.settings.thinking_evidence.enabled
                and self.settings.role_inference.for_role(request.role).thinking_display
                == "summarized"
            ):
                thinking = _thinking_summary(
                    message, credential, self.settings.thinking_evidence.max_bytes_per_call
                )
            classified: PlannerSchemaClassification | None
            credential_in_payload = False
            try:
                payload = parse_single_json_object(content, self.settings.max_response_bytes)
                credential_in_payload = credential in _canonical(payload).decode("utf-8")
                if credential_in_payload:
                    raise ValueError("Claude response contains credential material")
                value = validator(payload)
                if request.contextual_planner or request.planner_anchor_roles:
                    validate_claude_planner_branches(request.schema, payload)
            except JsonStructureError:
                classified = PlannerSchemaClassification("json_structure", ())
            except ValidationError as invalid:
                # The planner's payload model refused the reply: keep its fixed labels (never
                # the input) so the code is evidence. Another role's validator has no planner
                # codes, and the outcome is the same response failure either way.
                classified = (
                    classify_planner_validation_error(invalid)
                    if request.role == "planner"
                    else None
                )
            except (TypeError, ValueError, QwenClientError):
                if not isinstance(request, ClaudePlacementRequest):
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256=digest
                    ) from None
                classified = None
            else:
                return ClaudeStageCompletion(value, content, digest, receipt, request_sha256)
            safe_content = not _contains_escaped_credential(content, credential)
            saved = (
                self._failure_capture.save(
                    FailedReply(
                        content=content,
                        sha256=digest,
                        provider_id=CLAUDE_PROVIDER_ID,
                        model_id=self.settings.model_id,
                        call_id=request.call_id,
                        attempt=request.attempt,
                        path="claude",
                        classification=classified,
                        planner_payload_version=(
                            request.planner_payload_version or PLANNER_PAYLOAD_CONTRACT_VERSION
                        ),
                    ),
                    max_bytes=self.settings.max_response_bytes,
                )
                if classified is not None and self._failure_capture is not None and safe_content
                else None
            )
            if classified is not None:
                reply_diagnostic["schema_failure_category"] = classified.category
            if saved is not None:
                reply_diagnostic["schema_failure_capture"] = saved
            if (
                isinstance(request, ClaudePlacementRequest)
                and request.role == "audit"
                and escalation is None
                and reservation is not None
                and receipt["response_identity_verified"] is True
                and not credential_in_payload
                and safe_content
            ):
                # This failure can reach the caller only after the finally block settles
                # and writes evidence for this reservation, and closes the client.
                raise ClaudeRejectedPlacementError(
                    request, reservation, digest, receipt["images"]
                ) from None
            response_identity = None
            if (
                request.role == "planner"
                and classified is not None
                and classified.category == "payload_validation"
                and safe_content
                and isinstance(client, _OfficialClaudeClient)
                and client.anthropic_response_model == self.settings.model_id
            ):
                response_identity = PlannerRejectedResponseIdentity(
                    CLAUDE_PROVIDER_ID, client.anthropic_response_model, digest
                )
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256=digest,
                schema_classification=classified,
                schema_capture=saved,
                response_identity=response_identity,
                # Only approved payload-validation failures may be shown back to one repair, and
                # only when no escaped form of the credential hides in the text (decision 988).
                refused_content=(
                    content
                    if request.role == "planner"
                    and classified is not None
                    and planner_refusal_repairable(classified.category, classified.codes)
                    and safe_content
                    else None
                ),
            ) from None
        except ClaudeUsdBudgetExhaustedError as exhausted:
            # Closed label only: no amount, prompt or credential reaches the log.
            _LOG.info("claude call refused by the USD guard: %s", exhausted.reason)
            raise PlannerProviderError(
                PlannerAttemptOutcome.RATE_LIMITED,
                escalation_failure_code=PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
                request_sent=False,
            ) from None
        except ClaudeArmWindowExhaustedError:
            raise PlannerProviderError(
                PlannerAttemptOutcome.RATE_LIMITED,
                escalation_failure_code=PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
                request_sent=False,
            ) from None
        except ClaudeBudgetExhaustedError:
            raise PlannerProviderError(
                PlannerAttemptOutcome.RATE_LIMITED,
                escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
                request_sent=False,
            ) from None
        finally:
            # Settlement and close are owned tasks: repeated cancellation cannot
            # abandon either. Ledger failure keeps in-flight charged and propagates.
            if (
                state in {"ambiguous", "no_response"}
                and getattr(client, "http_200_received", False) is True
            ):
                state = "succeeded"
            elif state == "no_response" and getattr(client, "response_received", False) is True:
                state = "api_error"

            async def cleanup() -> None:
                nonlocal reservation
                try:
                    # Cancellation waits for reserve to terminate but may discard its
                    # return value. Adopt that committed handle before settlement.
                    if (
                        reservation is None
                        and not reserve_task.cancelled()
                        and reserve_task.exception() is None
                    ):
                        reservation = reserve_task.result()
                    if reservation is not None:
                        if guarded_handoff and state == "cancelled":
                            await self._ledger.asettle(
                                reservation, state, receipt, unsent_after_mark=True
                            )
                        else:
                            await self._ledger.asettle(reservation, state, receipt)
                        evidence_receipt: dict[str, object] = receipt | reply_diagnostic
                        if bad_request_diagnostic is not None:
                            evidence_receipt["api_error"] = bad_request_diagnostic
                        await run_non_abandonable_thread(
                            self._write_evidence,
                            reservation,
                            state,
                            evidence_receipt,
                            escalation,
                            thinking,
                        )
                finally:
                    if client is not None:
                        try:
                            await client.close()
                        except Exception:
                            raise PlannerProviderError(
                                PlannerAttemptOutcome.PROVIDER_FAILURE
                            ) from None

            await wait_non_abandonable_task(asyncio.create_task(cleanup()))

    def _write_evidence(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: Mapping[str, object],
        escalation: ClaudeEscalationTicket | None = None,
        thinking: _ThinkingSummary | None = None,
    ) -> None:
        directory = self._paths.resolve(
            self.settings.evidence_directory, approved_directories={"runs"}
        )
        directory.mkdir(parents=True, exist_ok=True)
        directory = self._paths.resolve(directory, approved_directories={"runs"})
        target = self._paths.resolve(
            directory / f"claude-{reservation.commit_token}.json", approved_directories={"runs"}
        )
        record: dict[str, object] = {
            "schema_version": "claude-call-evidence-v1",
            "call_id": reservation.call_id,
            "request_sha256": reservation.request_sha256,
            "role": reservation.role,
            "state": state,
            "receipt": dict(receipt),
        }
        if escalation is not None:
            # Protocol-bound revision: escalation records also name purpose and job.
            record |= {
                "schema_version": "claude-call-evidence-v2",
                "purpose": "escalation",
                "job_id": escalation.job_id,
            }
        # Reservation-bound metadata and the bounded provider diagnostic, if present.
        with target.open("xb") as stream:
            stream.write(_canonical(record))
        if thinking is None:
            return
        # Decision 540: the summary is model text about the user's prompt, so it lives in its own
        # file under runs/, never in the content-free record above or in a log. It names the
        # request and the answer text by hash; the file name carries the reservation's token.
        summary_target = self._paths.resolve(
            directory / f"claude-{reservation.commit_token}.thinking.json",
            approved_directories={"runs"},
        )
        with summary_target.open("xb") as stream:
            stream.write(
                _canonical(
                    {
                        "schema_version": "claude-thinking-summary-v1",
                        "call_id": reservation.call_id,
                        "role": reservation.role,
                        "state": state,
                        "request_sha256": reservation.request_sha256,
                        "response_sha256": receipt.get("response_sha256"),
                        "display": "summarized",
                        "block_count": thinking.blocks,
                        "redacted_block_count": thinking.redacted_blocks,
                        "summary_sha256": thinking.sha256,
                        "summary_bytes": thinking.byte_count,
                        "summary_text": thinking.text,
                        "truncated": thinking.truncated,
                        "withheld_credential": thinking.withheld_credential,
                    }
                )
            )


def _safe_receipt(message: Any, secret: str) -> dict[str, object]:
    result: dict[str, object] = {}
    for field_name, prefix, key in (
        ("id", "msg_", "message_id"),
        ("_request_id", "req_", "request_id"),
    ):
        value = getattr(message, field_name, None)
        if (
            isinstance(value, str)
            and re.fullmatch(prefix + r"[A-Za-z0-9_-]{1,128}", value)
            and secret not in value
        ):
            result[key] = value
    stop = getattr(message, "stop_reason", None)
    if isinstance(stop, str) and stop in _STOP_REASONS:
        result["stop_reason"] = stop
    usage = getattr(message, "usage", None)
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    ):
        value = getattr(usage, key, None)
        if type(value) is int and value >= 0:
            result[key] = value
    return result


@dataclass(frozen=True, slots=True, repr=False)
class _ThinkingSummary:
    """What the reply's thinking blocks carried; ``text`` is empty when withheld."""

    text: str
    sha256: str
    byte_count: int
    blocks: int
    redacted_blocks: int
    withheld_credential: bool
    truncated: bool

    def __repr__(self) -> str:
        return "_ThinkingSummary(<redacted>)"


def _thinking_summary(message: Any, secret: str, max_bytes: int) -> _ThinkingSummary:
    """The thinking blocks of an accepted reply (``_response_text`` already validated them).

    A summary naming the credential is withheld, never stored; an absent or redacted one is
    recorded as such, so a missing summary is visible in the evidence (decision 540). The kept
    text is cut to ``max_bytes`` (``claude.thinking_evidence.max_bytes_per_call``) on a UTF-8
    character boundary; the hash and the byte count still describe the whole summary.
    """

    texts: list[str] = []
    blocks = redacted = 0
    for block in getattr(message, "content", None) or ():
        kind = getattr(block, "type", None)
        if kind == "thinking":
            blocks += 1
            text = getattr(block, "thinking", None)
            if isinstance(text, str) and text.strip():
                texts.append(text)
        elif kind == "redacted_thinking":
            redacted += 1
    joined = "\n\n".join(texts)
    raw = joined.encode("utf-8")
    withheld = secret in joined
    kept = "" if withheld else raw[:max_bytes].decode("utf-8", errors="ignore")
    return _ThinkingSummary(
        kept,
        hashlib.sha256(raw).hexdigest(),
        len(raw),
        blocks,
        redacted,
        withheld,
        not withheld and len(kept.encode("utf-8")) < len(raw),
    )


def _response_text(message: Any, settings: ClaudeSettings) -> str:
    if getattr(message, "model", None) != settings.model_id:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    stop = getattr(message, "stop_reason", None)
    if stop == "refusal":
        raise PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED)
    if stop == "max_tokens":
        # Thinking counts toward max_output_tokens; a cut reply is never read or repaired.
        raise PlannerProviderError(
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
        )
    if stop != "end_turn":
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    blocks = getattr(message, "content", None)
    if not isinstance(blocks, list) or any(
        getattr(block, "type", None) not in {"text", "thinking", "redacted_thinking"}
        for block in blocks
    ):
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    texts = [
        getattr(block, "text", None) for block in blocks if getattr(block, "type", None) == "text"
    ]
    if len(texts) != 1 or not isinstance(texts[0], str) or not texts[0].strip():
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    text = texts[0]
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE) from None
    if size > settings.max_response_bytes:
        raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    return text


def _status_outcome(error: Any) -> PlannerAttemptOutcome:
    if error.status_code == 429:
        body = getattr(error, "body", None)
        details = (
            body.get("error", {}).get("details", {})
            if isinstance(body, dict)
            and isinstance(body.get("error"), dict)
            and isinstance(body["error"].get("details", {}), dict)
            else {}
        )
        if details.get("error_code") == "enforced_spend_limit_reached":
            return PlannerAttemptOutcome.PROVIDER_FAILURE
        return PlannerAttemptOutcome.RATE_LIMITED
    if error.status_code == 504:
        return PlannerAttemptOutcome.DEADLINE_EXCEEDED
    return PlannerAttemptOutcome.PROVIDER_FAILURE
