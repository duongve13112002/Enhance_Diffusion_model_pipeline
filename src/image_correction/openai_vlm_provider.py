"""Strict, job-scoped VLM stages through the pinned OpenAI SDK."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import ssl
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from email.utils import format_datetime, parsedate_to_datetime
from functools import partial
from threading import Event
from typing import Any, TypeVar, cast

import httpx2
import openai

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

from .audit_receipt import GeneratedSourceDispatch, LiveGeneratedSource
from .claude_escalation import escalation_call_id
from .concept_selection_prompts import read_strict_reply
from .concept_selection_schema import CLOUD_NOT_ALLOWED, JOB_NOT_REGISTERED
from .correction_jobs import EditReferenceStoreBusyError
from .image_transfer import SentPicture
from .job_manifest import reject_constant, reject_duplicate_keys
from .openai_edit_reference_media import (
    EditReferenceMediaError,
    LiveEditReferenceMedia,
    require_edit_reference_slots,
)
from .openai_transport_safety import reject_ambient_openai_configuration
from .openai_vlm_ledger import (
    CallsExhaustedError,
    CheckHold,
    DollarsExhaustedError,
    JobLimitError,
    LedgerError,
    OpenAILedger,
    Usage,
    image_tokens,
)
from .openai_vlm_media import EDIT_LEAD_LABELS, fit_vision_images
from .openai_vlm_media import transfer_receipt as transfer_receipt
from .openai_vlm_settings import (
    ATTESTING_ROLES,
    COUNT_STAGE,
    EDIT_PLANNING_ROLES,
    IDENTITY_STAGE,
    MARK_INVENTORY_STAGE,
    MERGED_STAGE,
    OWNED_HANDOFF_ROLES,
    ROLE_CONTRACTS,
    SDK_VERSION,
    SOURCE_ONLY_ROLES,
    STAGE,
    AttemptIdentity,
    CallAdmission,
    CountTrialGrant,
    JobGrant,
    JobKey,
    Mode,
    OpenAIVlmSettings,
    Role,
    RoleCodec,
    RuntimeSlot,
    StageContract,
    load_codec,
    registered_stage,
    strict_format,
)
from .requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from .requirement_planner import PlannerProviderError
from .resources import run_non_abandonable_thread, wait_non_abandonable_task
from .route_a_credential_shape import contains_key, secret_value_shaped
from .route_a_reply_capture import ReplyCapture
from .secrets import SecretLoader
from .vlm_backends import bound_backend
from .vlm_provider_ids import DESCRIBE_ROLE, PROVIDER_OPENAI
from .vlm_providers import (
    ArmIdentity,
    JobIdentity,
    ProviderBuild,
    ProviderImage,
    ProviderReply,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
)
from .wait_limits import bounded_wait

T = TypeVar("T")


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _document(raw: bytes) -> dict[str, Any]:
    data = loads_bounded(
        raw.decode("utf-8"),
        max_depth=MAX_REQUEST_JSON_DEPTH,
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_constant,
    )
    if not isinstance(data, dict):
        raise ValueError("invalid Responses object")
    return data


def _sent_pictures(body: Mapping[str, Any]) -> tuple[SentPicture, ...]:
    """The pictures of one request body in order, in the form of either wire API."""

    found: list[SentPicture] = []
    messages = body.get("messages", body.get("input"))
    for message in messages if isinstance(messages, list) else ():
        content = message["content"]
        for part in content if isinstance(content, list) else ():
            if part["type"] in ("image_url", "input_image"):
                link = part["image_url"]
                url = link["url"] if isinstance(link, dict) else link
                found.append(SentPicture.of(base64.b64decode(url.partition(",")[2])))
    return tuple(found)


def _absent(value: object) -> bool:
    """An optional reply field a compatible server left out, nulled or sent empty."""
    return value is None or value == [] or value == {}


def _optional(parent: dict[str, Any], name: str, default: Any) -> Any:
    value = parent.get(name)
    return default if _absent(value) else value


def _usage(data: dict[str, Any], settings: OpenAIVlmSettings, output: int) -> Usage:
    counts = data["usage"]
    chat = settings.wire_api == "chat_completions"
    first, second = ("prompt", "completion") if chat else ("input", "output")
    inputs = counts[f"{first}_tokens"]
    outputs = counts[f"{second}_tokens"]
    details = _optional(counts, f"{first}_tokens_details", {})
    completion = _optional(counts, f"{second}_tokens_details", {})
    if not isinstance(details, dict) or not isinstance(completion, dict):
        raise ValueError("invalid usage details")
    # Keep the worst input rate for unclassified tokens.
    cached = _optional(details, "cached_tokens", 0)
    writes = _optional(details, "cache_write_tokens", inputs - cached)
    reasoning = _optional(completion, "reasoning_tokens", 0)
    total = counts["total_tokens"]
    if (
        any(
            type(n) is not int or n < 0 for n in (inputs, outputs, cached, writes, reasoning, total)
        )
        or not 0 < inputs <= settings.capability.max_input_tokens
        or not 0 < outputs <= output
        or cached + writes > inputs
        or reasoning > outputs
        or total != inputs + outputs
    ):
        raise ValueError("inconsistent usage")
    return Usage(inputs, outputs, cached, writes)


class _StoppedReplyError(ValueError):
    """The verified model refused to answer, or the reply was cut at its output bound."""

    def __init__(self, *, truncated: bool) -> None:
        super().__init__("OpenAI stopped before a complete answer")
        self.truncated = truncated


def _require_finished(data: dict[str, Any], *, chat: bool) -> None:
    """Name a refusal or a cut reply. Any other odd shape is left to the strict parser."""

    # Protocol-bound: the stop vocabulary of the pinned SDK's two reply types.
    if chat:
        (choice,) = data["choices"]
        cut, refused = choice["finish_reason"] == "length", bool(choice["message"].get("refusal"))
        filtered = choice["finish_reason"] == "content_filter"
    else:
        reason = _optional(data, "incomplete_details", {}).get("reason")
        cut, filtered = reason == "max_output_tokens", reason == "content_filter"
        refused = any(
            part.get("type") == "refusal" or part.get("refusal")
            for item in data["output"]
            for part in item.get("content") or ()
        )
    if filtered or refused or cut:
        raise _StoppedReplyError(truncated=cut and not (filtered or refused))


def _reply(data: dict[str, Any], settings: OpenAIVlmSettings, binding: str, *, role: str) -> str:
    if (
        data["model"] != settings.model
        or not _absent(data.get("error"))
        or type(data["id"]) is not str
        or not data["id"].strip()
    ):
        raise ValueError("unverified OpenAI response")
    # A compatible server may omit an echo the profile does not require. A contradicting
    # metadata or store echo still fails. An unrequired service tier is not checked.
    for field, expected, required in (
        ("metadata", {"binding": binding}, role in ATTESTING_ROLES or settings.require_metadata),
        ("service_tier", "default", settings.require_service_tier),
        ("store", False, settings.require_store),
    ):
        actual = data.get(field)
        if not required and (field == "service_tier" or _absent(actual)):
            continue
        if type(actual) is not type(expected) or actual != expected:
            raise ValueError("unverified OpenAI echo")
    _require_finished(data, chat=settings.wire_api == "chat_completions")
    if settings.wire_api == "chat_completions":
        if data["object"] != "chat.completion" or type(data["choices"]) is not list:
            raise ValueError("unexpected chat completion")
        (choice,) = data["choices"]
        answer = choice["message"]
        if (
            type(choice["index"]) is not int
            or choice["index"] != 0
            or choice["finish_reason"] != "stop"
            or answer["role"] != "assistant"
            or not all(
                _absent(answer.get(name))
                for name in ("refusal", "tool_calls", "function_call", "audio")
            )
            or type(answer["content"]) is not str
        ):
            raise ValueError("invalid chat completion message")
        return str(answer["content"])
    if (
        data["object"] != "response"
        or data["status"] != "completed"
        or not _absent(data.get("incomplete_details"))
    ):
        raise ValueError("incomplete OpenAI response")
    items = data["output"]
    if type(items) is not list or any(
        item["type"] not in {"reasoning", "message"} for item in items
    ):
        raise ValueError("unexpected response item")
    (message,) = [item for item in items if item["type"] == "message"]
    (part,) = message["content"]
    if (
        message["role"] != "assistant"
        or message["status"] != "completed"
        or part["type"] != "output_text"
        or not _absent(part.get("refusal"))
        or type(part["text"]) is not str
    ):
        raise ValueError("invalid OpenAI message")
    return str(part["text"])


def bound_attempt_body(
    body: dict[str, Any],
    settings: OpenAIVlmSettings,
    admission: CallAdmission,
    *,
    variant: str,
    job_id: str,
    call_id: str,
    revision: str,
) -> tuple[dict[str, Any], str]:
    components = [
        admission.role,
        admission.mode,
        variant,
        settings.wire_api,
        admission.original_sha256,
        job_id,
        call_id,
        revision,
    ]
    binding = _digest(_encoded([*components, body]))
    return (
        dict(body, metadata={"binding": binding}) if settings.require_metadata else body
    ), binding


def _hint_seconds(value: str, *, millis: bool) -> float:
    """One Retry-After field as a delay. Anything but its exact grammar is refused."""
    value = value.strip(" \t")
    # Protocol bound for parsing a single HTTP field, independent of the wait budget.
    if not value.isascii() or len(value) > 128:
        raise ValueError("invalid retry advice")
    if re.fullmatch("[0-9]+", value):
        return int(value) / (1000 if millis else 1)
    if millis or not re.fullmatch(
        r"[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT", value
    ):
        raise ValueError("invalid retry advice")
    date = parsedate_to_datetime(value)
    if format_datetime(date, usegmt=True) != value:
        raise ValueError("invalid retry advice")
    return date.timestamp() - time.time()


def retry_at(response: httpx2.Response, ceiling: float) -> float | None:
    """Convert unambiguous 429 advice into a monotonic target without truncation.

    A server may send the whole-second field and its millisecond form together. They agree
    when they differ by less than the one second the coarser field can express. The longer
    one is then used, and a contradiction is no advice.
    """
    seconds = response.headers.get_list("retry-after")
    millis = response.headers.get_list("retry-after-ms")
    if response.status_code != 429 or len(seconds) > 1 or len(millis) > 1:
        return None
    now = asyncio.get_running_loop().time()
    try:
        delays = [_hint_seconds(value, millis=False) for value in seconds]
        delays += [_hint_seconds(value, millis=True) for value in millis]
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    # Protocol-bound: Retry-After has a resolution of one second.
    if not delays or min(delays) < 0 or max(delays) - min(delays) >= 1:
        return None
    delay = max(delays)
    return now + delay if delay <= ceiling else None


class _RateLimitedError(Exception):
    """The only response eligible for a fresh, separately paid attempt."""

    def __init__(self, target: float | None) -> None:
        self.target = target


class TransferNotCurrentError(ProviderSetupError):
    """The producer no longer proves SOURCE. A committed debit remains charged."""


class EditReferencesNotCurrentError(TransferNotCurrentError):
    """The owning correction job no longer proves the exact user reference transfers."""


@contextmanager
def _guard_source(
    source: LiveGeneratedSource, dispatch: GeneratedSourceDispatch
) -> Iterator[GeneratedSourceDispatch]:
    guard = source.guard
    dispatch.require_active()
    with ExitStack() as stack:
        try:
            current = guard is not None and stack.enter_context(guard(source.proof, dispatch))
        except Exception:
            dispatch.require_active()
            raise TransferNotCurrentError("OpenAI transfer lost its producer's proof") from None
        dispatch.require_active()
        if current is not True:
            raise TransferNotCurrentError("OpenAI transfer lost its producer's proof")
        yield dispatch


@contextmanager
def _guard_edit_references(
    references: LiveEditReferenceMedia, dispatch: GeneratedSourceDispatch
) -> Iterator[GeneratedSourceDispatch]:
    dispatch.require_active()
    with ExitStack() as stack:
        try:
            current = stack.enter_context(references.guard(references.media, dispatch))
        except EditReferenceStoreBusyError:
            raise
        except Exception:
            dispatch.require_active()
            raise EditReferencesNotCurrentError(
                "OpenAI edit reference transfer lost ownership"
            ) from None
        dispatch.require_active()
        if current is not True:
            raise EditReferencesNotCurrentError("OpenAI edit reference transfer lost ownership")
        yield dispatch


async def _run_source_worker[R](work: Callable[[], R], cancelled: Event) -> R:
    task = asyncio.create_task(asyncio.to_thread(work))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError as cancellation:
        cancelled.set()
        with suppress(Exception, asyncio.CancelledError):
            await wait_non_abandonable_task(task)
        if not task.cancelled() and isinstance(
            busy := task.exception(), EditReferenceStoreBusyError
        ):
            # Keep cancellation intact and preserve the cause for the deadline handler.
            raise cancellation from busy
        raise


def edit_reference_busy_after_timeout(error: BaseException) -> EditReferenceStoreBusyError | None:
    cancellation = error.__cause__
    if isinstance(cancellation, asyncio.CancelledError) and isinstance(
        cancellation.__cause__, EditReferenceStoreBusyError
    ):
        return cancellation.__cause__
    return None


@dataclass(frozen=True, slots=True)
class _BoundSource:
    owner: LiveGeneratedSource
    receipt: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class StageImage:
    """Trusted producer evidence. The index belongs to the destination stage.

    A runtime SOURCE carries the authority of the generation service that produced its bytes.
    """

    job_id: str
    origin: JobKey
    kind: str
    index: int
    image: ProviderImage
    generated_source: LiveGeneratedSource | None = None


def wire_input(
    request: ProviderRequest,
    settings: OpenAIVlmSettings,
    admission: CallAdmission,
    grant: JobGrant,
    *,
    ledger: OpenAILedger | None = None,
    text_only_followup: bool = False,
    records: list[dict[str, Any]] | None = None,
) -> str | list[dict[str, Any]]:
    """Prepare user parts after the role adapter has validated its prompt and schema.

    The receipts bind the original pictures. The wire carries each picture as the profile's
    ``image_transfer`` fits it, and ``records`` receives both identities in order.
    """
    spec = ROLE_CONTRACTS[admission.role]
    images = request.images
    count = len(images)
    receipts = admission.source_receipts
    if (
        not grant.permits(admission)
        or (
            any(isinstance(item, RuntimeSlot) for item in grant.receipts(admission.role))
            and (
                ledger is None
                or grant != ledger.jobs.get((admission.mode, admission.original_sha256))
                or not admission.runtime_job
                or not ledger.authorize(admission, admission.runtime_job)
            )
        )
        or count < spec.minimum_images
        or (spec.maximum_images is not None and count > spec.maximum_images)
        or (admission.role == "edit_verifier" and not settings.accepts_edit_verifier_images(count))
        or (
            (admission.role not in ("prompt_enhancement", MERGED_STAGE) or count != 0)
            if text_only_followup
            else count != len(receipts)
        )
    ):
        raise ValueError("OpenAI job or transfer scope mismatch")
    if not images:
        return request.user_text

    vision = settings.capability.vision
    if vision is None or count > vision.max_images:
        raise ValueError("OpenAI image input unavailable")
    if any(
        type(image) is not ProviderImage
        or type(image.data) is not bytes
        or type(image.label) is not str
        or type(image.mime_type) is not str
        for image in images
    ):
        raise ValueError("invalid OpenAI transfer record")
    if any(
        not image.label.strip()
        or not image.label.isprintable()
        or transfer_receipt(index, image) != receipts[index]
        for index, image in enumerate(images)
    ):
        raise ValueError("OpenAI transfer identity refused")
    chat = settings.wire_api == "chat_completions"
    text_type = "text" if chat else "input_text"
    parts: list[dict[str, Any]] = [{"type": text_type, "text": request.user_text}]
    patch_tokens = 0
    fitted = fit_vision_images(images, vision)
    for image, (sent, patches) in zip(images, fitted, strict=True):
        patch_tokens += image_tokens(settings.capability, patches)
        url = f"data:{sent.media_type};base64," + base64.b64encode(sent.data).decode("ascii")
        parts.append({"type": text_type, "text": image.label})
        if chat:
            parts.append({"type": "image_url", "image_url": {"url": url, "detail": vision.detail}})
        else:
            parts.append({"type": "input_image", "image_url": url, "detail": vision.detail})

    # Responses takes message items. Chat Completions wraps these parts in prepare().
    content = parts if chat else [{"role": "user", "content": parts}]
    # Charge all framing bytes as potential text tokens. Only the actual base64
    # payload is represented by the separately reviewed image price.
    base64_bytes = sum(4 * ((len(sent.data) + 2) // 3) for sent, _ in fitted)
    text_bytes = len(_encoded([request.system_text, content, request.schema])) - base64_bytes
    if (
        text_bytes > vision.max_text_bytes
        or patch_tokens + text_bytes > settings.capability.max_input_tokens
    ):
        raise ValueError("OpenAI image context exhausted")
    if len(_encoded(content)) > settings.max_request_bytes:
        raise ValueError("OpenAI image wire size exceeded")
    if records is not None:
        records.extend(sent.record.as_dict() for sent, _ in fitted)
    return content


@asynccontextmanager
async def openai_client(
    *,
    key: str,
    credential_required: bool,
    base_url: str,
    verify: ssl.SSLContext | bool,
    timeout: float | httpx2.Timeout,
    authorize: Callable[[httpx2.Request], Any],
    check_response: Callable[[httpx2.Response], Any],
) -> AsyncIterator[openai.AsyncOpenAI]:
    """The one SDK client of this project: no redirects, proxies or SDK retries."""
    # This is the last hop before the platform, so every phase is capped here for every caller.
    phases = (
        timeout if isinstance(timeout, httpx2.Timeout) else httpx2.Timeout(bounded_wait(timeout))
    )
    limits = httpx2.Timeout(
        connect=bounded_wait(phases.connect),
        read=bounded_wait(phases.read),
        write=bounded_wait(phases.write),
        pool=bounded_wait(phases.pool),
    )
    async with httpx2.AsyncClient(
        trust_env=False,
        verify=verify,
        follow_redirects=False,
        timeout=limits,
        headers={"Accept-Encoding": "identity"},
        event_hooks={"request": [authorize], "response": [check_response]},
    ) as transport:
        yield openai.AsyncOpenAI(
            api_key=key,
            _enforce_credentials=credential_required,
            base_url=base_url,
            max_retries=0,
            timeout=limits,
            http_client=transport,
        )


class OpenAIVlmProvider:
    provider_id = PROVIDER_OPENAI
    metered = True
    vlm_stage = None

    def __init__(
        self, ledger: OpenAILedger, loader: SecretLoader, codec: RoleCodec, prefix: str
    ) -> None:
        self._ledger = ledger
        self._loader = loader
        self._settings = ledger.settings
        self._codec = codec
        self.stage = StageBinding(ledger.stage.role, ledger.stage.mode)
        self._selection = getattr(codec, "selection", None)
        self._prefix = prefix
        self._original: ContextVar[CallAdmission | None] = ContextVar(
            "openai_original", default=None
        )
        self._enhancement_candidate: ContextVar[tuple[str, CallAdmission, str] | None] = ContextVar(
            "openai_enhancement_candidate", default=None
        )
        self._generated_source: ContextVar[_BoundSource | None] = ContextVar(
            "openai_generated_source", default=None
        )
        self.model_id = self._settings.model
        window = self._settings.window
        self.arm = ArmIdentity(window.arm_id, window.authorizing_decision, self.stage.role)

    @property
    def reviewed_variant_sha256(self) -> str:
        """The variant and trust anchors proved by this provider's grant."""
        return self._ledger.variant

    @property
    def timeout_seconds(self) -> float:
        return self._settings.timeout_seconds

    def booked_judge_calls(self, job_id: str) -> Mapping[str, tuple[str, str | None]]:
        return self._ledger.booked_judge_calls(job_id)

    def bind_judge_transfers(self, job_id: str, images: tuple[ProviderImage, ...]) -> JobIdentity:
        admission = self._original.get()
        self._original.set(None)
        if admission is None or self.stage.role != "reference_judge":
            raise ProviderSetupError("OpenAI reference_judge needs an admitted job")
        receipts = tuple(transfer_receipt(index, image) for index, image in enumerate(images))
        admission = admission.model_copy(update={"source_receipts": receipts})
        if not self._ledger.authorize(admission, job_id):
            raise ProviderSetupError("OpenAI reference_judge transfer scope refused")
        self._original.set(admission)
        return JobIdentity(self.stage, admission.original_sha256, receipts)

    def require_description_batch(self, requests: Sequence[ProviderRequest]) -> None:
        """Check all reviewed import transfers and spend before the first call."""
        if self.stage.role != DESCRIBE_ROLE:
            raise ProviderSetupError("OpenAI store description requires its own grant")
        if self._settings.api_key_file is None or not self._settings.credential_required:
            raise ProviderSetupError("OpenAI description credential missing")
        self._loader.validate_file(self._settings.api_key_file)
        demands: dict[tuple[Mode, str], tuple[int, int]] = {}
        for request in requests:
            identity = request.identity
            if identity is None or identity.stage != self.stage:
                raise ProviderSetupError("OpenAI store description job is unbound")
            key = (self.stage.mode, identity.original_sha256)
            if key in demands or key not in self._ledger.jobs:
                raise ProviderSetupError(
                    "OpenAI store description job is duplicated or unregistered"
                )
            admission = CallAdmission(
                role=DESCRIBE_ROLE,
                mode=self.stage.mode,
                original_sha256=identity.original_sha256,
                source_receipts=identity.source_receipts,
            )
            _, output, _ = self._prepare(request, admission)
            demands[key] = (1, output)
        self._ledger.require_batch_capacity(demands)

    def admission_refusal(
        self,
        *,
        allow_cloud: bool,
        original_prompt_sha256: str,
        count_trial: CountTrialGrant | None = None,
    ) -> str | None:
        """Only trusted composition supplies the pre-rewrite digest and job consent."""
        self._original.set(None)
        self._generated_source.set(None)
        self._enhancement_candidate.set(None)
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        stage = self._ledger.stage
        if type(original_prompt_sha256) is not str:
            return JOB_NOT_REGISTERED
        grant = self._ledger.jobs.get((stage.mode, original_prompt_sha256))
        if grant is None or stage.role not in grant.roles or grant.count_trial != count_trial:
            return JOB_NOT_REGISTERED
        slots = grant.receipts(stage.role)
        self._original.set(
            CallAdmission(
                role=stage.role,
                mode=stage.mode,
                original_sha256=original_prompt_sha256,
                source_receipts=tuple(item for item in slots if isinstance(item, str)),
                count_trial=count_trial,
            )
        )
        return None

    def awaits_source(self, original_prompt_sha256: str) -> bool:
        """Whether the job's grant leaves SOURCE to its linked generation (a runtime slot)."""

        grant = self._ledger.jobs.get((self.stage.mode, original_prompt_sha256))
        role = cast(Role, self.stage.role)
        first = None if grant is None else next(iter(grant.receipts(role)), None)
        return isinstance(first, RuntimeSlot) and first.runtime == "source"

    def bind_transfers(
        self, *, job_id: str, produced: Mapping[int, StageImage], source_only: bool = False
    ) -> JobIdentity:
        """Trusted producer seam. Never take ownership metadata from a model or request.

        ``source_only`` narrows an audit or mark inventory call to the first granted picture,
        its SOURCE.
        """
        if source_only and self.stage.role not in SOURCE_ONLY_ROLES:
            raise ProviderSetupError("this OpenAI role cannot narrow its transfers")
        admission = self._original.get()
        self._original.set(None)
        self._generated_source.set(None)
        if admission is None or type(job_id) is not str or not job_id.strip():
            raise ProviderSetupError("OpenAI requires a trusted job for transfers")
        grant = self._ledger.jobs[(admission.mode, admission.original_sha256)]
        first = produced.get(0)
        slots = grant.call_slots(
            admission.role,
            len(produced),
            candidate=type(first) is StageImage and first.kind == "candidate",
        )
        if source_only:
            # Before the seal, which binds exactly the pictures of this call.
            slots = slots[:1]
        pending = {i for i, item in enumerate(slots) if isinstance(item, RuntimeSlot)}
        if set(produced) != pending or any(type(i) is not int for i in produced):
            raise ProviderSetupError("OpenAI transfer slots differ from grant")
        receipts: list[str] = []
        generated_source: _BoundSource | None = None
        for index, slot in enumerate(slots):
            if isinstance(slot, str):
                receipts.append(slot)
                continue
            record = produced[index]
            source = grant.parent if slot.runtime == "source" else grant
            if (
                source is None
                or type(record) is not StageImage
                or type(record.job_id) is not str
                or type(record.index) is not int
                or type(record.kind) is not str
                or type(record.image) is not ProviderImage
                or record.job_id != job_id
                or record.origin != JobKey(mode=source.mode, original_sha256=source.original_sha256)
                or record.kind != slot.runtime
                or record.index != index
                or type(record.image.data) is not bytes
                or type(record.image.label) is not str
                or type(record.image.mime_type) is not str
            ):
                raise ProviderSetupError("foreign OpenAI transfer")
            receipt = transfer_receipt(index, record.image)
            owner = record.generated_source
            if slot.runtime == "source":
                if (
                    type(owner) is not LiveGeneratedSource
                    or owner.guard is None
                    or not owner.proof.binds(
                        job_id=job_id, source_sha256=_digest(record.image.data)
                    )
                    or owner.proof.generation_prompt_sha256 != source.original_sha256
                ):
                    raise TransferNotCurrentError("OpenAI transfer lost its producer's proof")
                generated_source = _BoundSource(owner, receipt, len(record.image.data))
            elif owner is not None:
                raise ProviderSetupError("foreign OpenAI transfer")
            receipts.append(receipt)
        # A grant with a runtime slot authorizes only a sealed call, also one that shows SOURCE
        # alone and leaves that slot out.
        sealed = bool(pending) or any(
            isinstance(item, RuntimeSlot) for item in grant.receipts(admission.role)
        )
        if sealed and admission.runtime_proof is not None:
            raise ProviderSetupError("OpenAI runtime transfers require fresh admission")
        if sealed:
            admission = admission.model_copy(
                update={
                    "source_receipts": tuple(receipts),
                    "runtime_job": job_id,
                    "runtime_proof": None,
                }
            )
            admission = self._ledger.seal(admission)
        elif source_only:
            admission = admission.model_copy(update={"source_receipts": tuple(receipts)})
        if not self._ledger.authorize(admission, job_id):
            raise ProviderSetupError("OpenAI transfer scope refused")
        self._original.set(admission)
        self._generated_source.set(generated_source)
        return JobIdentity(self.stage, admission.original_sha256, admission.source_receipts)

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return escalation_call_id(self._prefix, job_id, keyword_id)

    async def reservations(self, job_id: str) -> int | None:
        try:
            return await run_non_abandonable_thread(self._ledger.reservations, job_id)
        except Exception:
            return None

    def booked_calls(self, job_prefix: str) -> int:
        return self._ledger.booked_calls_under(job_prefix)

    def window_remaining(self) -> int:
        return self._ledger.capacity().remaining_calls

    def reply_held(
        self, *, job_id: str, original_sha256: str, keyword_id: str, call_id: str, reply_sha256: str
    ) -> bool:
        return self._ledger.reply_held(
            job=job_id,
            original=original_sha256,
            logical=escalation_call_id(self._prefix, job_id, keyword_id),
            call_id=call_id,
            reply_sha256=reply_sha256,
        )

    async def admits_one_attempt(self, job_id: str, original_sha256: str) -> bool:
        try:
            await run_non_abandonable_thread(
                self._ledger.require_batch_capacity,
                {(self.stage.mode, original_sha256): (1, self._settings.max_output_tokens)},
                unused_jobs=frozenset({job_id}),
                send_once=True,
            )
        except LedgerError:
            return False
        return True

    async def admits_calls(self, original_sha256: str, calls: int) -> bool:
        """Advisory: whether the job and the window can still hold ``calls`` and their retries."""

        try:
            await run_non_abandonable_thread(
                self._ledger.require_batch_capacity,
                {(self.stage.mode, original_sha256): (calls, self._settings.max_output_tokens)},
            )
        except LedgerError:
            return False
        return True

    async def release_hold(self, hold: CheckHold) -> None:
        """Free the slot of a check that will not run. A failure leaves it to the job deadline."""
        try:
            await run_non_abandonable_thread(self._ledger.release_hold, hold)
        except LedgerError:
            return

    @asynccontextmanager
    async def session(self, seconds: float) -> AsyncIterator[None]:
        yield

    @staticmethod
    def prepare(
        request: ProviderRequest,
        admission: CallAdmission,
        *,
        settings: OpenAIVlmSettings,
        codec: RoleCodec,
        grant: JobGrant,
        ledger: OpenAILedger | None = None,
    ) -> tuple[dict[str, Any], int, StageContract]:
        """Prepare the exact stage body before touching credentials or the spend ledger."""
        registered_stage(admission.role, admission.mode)
        contract = codec(request, admission)
        # Keep property order, including a stage's non-alphabetical required list.
        schema = _document(json.dumps(contract.schema, ensure_ascii=False).encode())
        contract = replace(contract, schema=schema)
        if (
            request.prompt_revision != contract.revision
            or request.system_text != contract.system
            or not request.user_text.strip()
            or tuple(image.label for image in request.images) != contract.images
            or _encoded(request.schema) != _encoded(schema)
        ):
            raise ValueError("unsupported OpenAI stage input")
        if contract.validate is None and admission.role not in (STAGE, "edit_concept_select"):
            raise ValueError("missing stage validator")
        if type(request.images) is not tuple:
            raise ValueError("ordered immutable image records required")
        fmt = strict_format(schema, admission.role)
        output = request.max_output_tokens
        if output is None:
            output = settings.max_output_tokens
        if type(output) is not int or not 0 < output <= min(
            settings.max_output_tokens, settings.capability.max_output_tokens
        ):
            raise ValueError("invalid output cap")
        records: list[dict[str, Any]] = []
        content = wire_input(
            replace(request, schema=fmt["schema"]),
            settings,
            admission,
            grant,
            ledger=ledger,
            text_only_followup=contract.followup_prompt_sha256 is not None,
            records=records,
        )
        contract = replace(contract, transfers=tuple(records))
        body: dict[str, Any] = {"model": settings.capability.model_id, "store": False}
        if settings.require_service_tier:
            body["service_tier"] = "default"
        if settings.wire_api == "chat_completions":
            body.update(
                messages=[
                    {"role": "system", "content": request.system_text},
                    {"role": "user", "content": content},
                ],
                response_format={
                    "type": fmt["type"],
                    "json_schema": {
                        "name": fmt["name"],
                        "strict": fmt["strict"],
                        "schema": fmt["schema"],
                    },
                },
                max_completion_tokens=output,
                reasoning_effort=settings.reasoning_effort,
            )
        else:
            body.update(
                instructions=request.system_text,
                input=content,
                text={"format": fmt},
                max_output_tokens=output,
                reasoning={"effort": settings.reasoning_effort},
            )
        return body, output, contract

    def _prepare(
        self, request: ProviderRequest, admission: CallAdmission
    ) -> tuple[dict[str, Any], int, StageContract]:
        return self.prepare(
            request,
            admission,
            settings=self._settings,
            codec=self._codec,
            grant=self._ledger.jobs[(admission.mode, admission.original_sha256)],
            ledger=self._ledger,
        )

    async def _attempt(
        self,
        body: dict[str, Any],
        job: str,
        original: str,
        call_id: str,
        logical_id: str,
        output: int,
        role_cap: int | None,
        seen: ReplyCapture,
        key: str,
        timeout: float,
        identity: AttemptIdentity,
        *,
        transferred: tuple[str, ...],
        transfers: tuple[Mapping[str, Any], ...],
        source: _BoundSource | None,
        edit_references: LiveEditReferenceMedia | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
        handoff_timer: asyncio.Timeout | None = None,
        check_hold: CheckHold | None = None,
    ) -> tuple[str, bytes, str]:
        settings = self._settings
        dispatched = False
        attempt_sent = False
        owns_handoff = identity.admission.role in OWNED_HANDOFF_ROLES
        owner = ""
        request_sha256 = ""
        chat = settings.wire_api == "chat_completions"
        endpoint = httpx2.URL(settings.base_url + ("/chat/completions" if chat else "/responses"))
        authorization = ["Bearer " + key] if settings.credential_required else []

        def matches_request(request: httpx2.Request, content: bytes) -> bool:
            headers = request.headers
            return (
                request.method == "POST"
                and request.url == endpoint
                and headers.get_list("authorization") == authorization
                and headers.get_list("content-type") == ["application/json"]
                and headers.get_list("content-length") == [str(len(content))]
                and "transfer-encoding" not in headers
                and "content-encoding" not in headers
                and type(request.stream) is httpx2.ByteStream
            )

        def record_owner(reserve: Callable[[], str]) -> str:
            # The worker can commit before cancellation interrupts its await.
            nonlocal owner
            owner = reserve()
            return owner

        async def authorize(request: httpx2.Request) -> None:
            nonlocal dispatched, attempt_sent, owner, request_sha256
            if is_active is not None and not is_active():
                raise TimeoutError()
            checked_body = request.content
            if (
                dispatched
                or type(checked_body) is not bytes
                or not matches_request(request, checked_body)
                or len(checked_body) > settings.max_request_bytes
                or _document(checked_body) != body
            ):
                raise ValueError("invalid SDK request")
            if source is not None and (not transferred or source.receipt != transferred[0]):
                raise TransferNotCurrentError("OpenAI transfer lost its producer's proof")
            dispatched = True
            request_sha256 = _digest(checked_body)
            # ``body`` equals the checked wire body here. Measured before the debit, so the time
            # between the debit and the send stays the same.
            sent_pictures = _sent_pictures(body)
            reserve = partial(
                self._ledger.dispatch,
                call_id,
                job,
                original,
                request_sha256,
                role_cap,
                output,
                logical_id,
                identity,
                check_hold=check_hold,
            )
            try:
                if source is None and (
                    owns_handoff or identity.admission.role in (COUNT_STAGE, IDENTITY_STAGE)
                ):
                    cancelled = Event()

                    def dispatch_current() -> bool:
                        return not cancelled.is_set() and (
                            dispatch_is_active is None or dispatch_is_active()
                        )

                    await _run_source_worker(
                        partial(record_owner, partial(reserve, dispatch_current=dispatch_current)),
                        cancelled,
                    )
                elif source is None and edit_references is None:
                    owner = await run_non_abandonable_thread(reserve)
                else:
                    cancelled = Event()

                    def dispatch_cancelled() -> bool:
                        return cancelled.is_set() or (
                            (edit_references is not None or owns_handoff)
                            and dispatch_is_active is not None
                            and not dispatch_is_active()
                        )

                    if source is not None:
                        byte_count = source.byte_size
                    else:
                        assert edit_references is not None
                        byte_count = edit_references.media.byte_count
                    dispatch = GeneratedSourceDispatch(
                        self._ledger.path, identity.deadline, byte_count, dispatch_cancelled
                    )
                    guarded = reserve
                    if source is not None:
                        guarded = partial(
                            guarded, source_guard=_guard_source(source.owner, dispatch)
                        )
                        if owns_handoff:
                            guarded = partial(
                                guarded, dispatch_current=lambda: not dispatch_cancelled()
                            )
                    if edit_references is not None:
                        guarded = partial(
                            guarded,
                            edit_reference_guard=_guard_edit_references(edit_references, dispatch),
                        )
                    await _run_source_worker(partial(record_owner, guarded), cancelled)
                    if is_active is not None and not is_active():
                        raise TimeoutError()

                    def check_handoff() -> None:
                        # Keep the debit lock order, and release the stores before HTTP.
                        with ExitStack() as current:
                            if source is not None:
                                current.enter_context(_guard_source(source.owner, dispatch))
                            if edit_references is not None:
                                current.enter_context(
                                    _guard_edit_references(edit_references, dispatch)
                                )

                    await _run_source_worker(check_handoff, cancelled)
            except (CallsExhaustedError, DollarsExhaustedError):
                raise
            except LedgerError:
                # The wait for the ledger lock can outlast the deadline.
                if asyncio.get_running_loop().time() >= identity.deadline:
                    raise TimeoutError() from None
                raise
            if not matches_request(request, checked_body) or request.content != checked_body:
                raise ValueError("invalid SDK request at handoff")
            # HTTPX2 transport reads the stream. Use the same bytes that the ledger bound.
            wire_stream = httpx2.ByteStream(checked_body)
            image_transfers = tuple(
                {"index": i, "receipt": receipt, "role": identity.admission.role, **record}
                for i, (receipt, record) in enumerate(zip(transferred, transfers, strict=True))
            )
            loop = asyncio.get_running_loop()
            if (
                loop.time() >= identity.deadline
                or (is_active is not None and not is_active())
                or (
                    edit_references is not None
                    and dispatch_is_active is not None
                    and not dispatch_is_active()
                )
            ):
                raise TimeoutError()
            if handoff_timer is not None:
                handoff_timer.reschedule(min(identity.deadline, loop.time() + timeout))
            request.stream = wire_stream
            seen.image_transfers = image_transfers
            seen.sent_pictures = sent_pictures
            attempt_sent = True
            seen.sent = True

        async def check_status(response: httpx2.Response) -> None:
            # Prevent SDK error handling from buffering arbitrary error bodies.
            if (
                response.status_code != 200
                or response.headers.get("content-encoding", "identity") != "identity"
            ):
                await response.aclose()
                if response.status_code == 429:
                    raise _RateLimitedError(retry_at(response, settings.max_retry_after_seconds))
                raise ValueError("OpenAI transport failed")

        # A configured private CA must have produced a verified, pinned context.
        if settings.tls_ca_bundle_file is not None and not isinstance(
            self._ledger.verify, ssl.SSLContext
        ):
            raise ValueError("OpenAI private trust unavailable")
        async with openai_client(
            key=key,
            credential_required=settings.credential_required,
            base_url=settings.base_url,
            verify=self._ledger.verify,
            timeout=bounded_wait(timeout),
            authorize=authorize,
            check_response=check_status,
        ) as client:
            try:
                # SDK transport options never enter the signed JSON document.
                options = body
                if not settings.credential_required:
                    options = dict(body, extra_headers={"Authorization": openai.omit})
                stream = (
                    client.chat.completions.with_streaming_response.create(**options)
                    if chat
                    else client.responses.with_streaming_response.create(**options)
                )
                async with stream as response:
                    data = bytearray()
                    async for chunk in response.iter_bytes():
                        if len(data) + len(chunk) > settings.max_response_bytes:
                            raise ValueError("oversized OpenAI response")
                        data.extend(chunk)
                    return owner, bytes(data), request_sha256
            except openai.APIConnectionError as exc:
                if isinstance(exc.__cause__, _RateLimitedError):
                    raise _RateLimitedError(exc.__cause__.target) from None
                if isinstance(
                    exc.__cause__,
                    (
                        CallsExhaustedError,
                        DollarsExhaustedError,
                        TimeoutError,
                        TransferNotCurrentError,
                        EditReferenceStoreBusyError,
                    ),
                ):
                    raise exc.__cause__ from None
                raise
            finally:
                if owns_handoff and owner and not attempt_sent:
                    await run_non_abandonable_thread(self._ledger.cancel_unsent, owner)

    async def complete(
        self,
        request: ProviderRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
        send_once: bool = False,
        capture_text: Callable[[str], None] | None = None,
        capture_call: Callable[[str, str], None] | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
        edit_references: LiveEditReferenceMedia | None = None,
        handoff_timeout_seconds: float | None = None,
        check_hold: CheckHold | None = None,
    ) -> ProviderReply:
        """One admitted call with its retries.

        With ``check_hold`` the call is sent only when the window can also pay the check that
        must follow it. The caller releases a hold whose check does not run.

        ``capture_text`` gets the reply before it is validated and ``capture_call`` the ledger
        call id and the request digest of the attempt that answered, so a caller can keep a
        refused reply as evidence of its own attempt.
        ``dispatch_is_active`` reads only thread-safe local ownership state under the
        ledger lock. ``is_active`` remains the full pre-HTTP and retry guard.
        When specified, ``handoff_timeout_seconds`` limits the call from HTTP handoff.
        The job deadline still guards preparation, debit, dispatch and acceptance.
        """
        seen.text = seen.code = None
        seen.sent = False
        seen.image_transfers = ()
        seen.sent_pictures = ()
        seen.initial_response_id_sha256 = None
        seen.initial_wire_binding_sha256 = None
        admitted = self._original.get()
        identity = request.identity
        if (
            admitted is None
            or type(identity) is not JobIdentity
            or type(identity.stage) is not StageBinding
            or type(identity.stage.role) is not str
            or type(identity.stage.mode) is not str
            or identity.stage != self.stage
            or type(identity.original_sha256) is not str
            or type(identity.source_receipts) is not tuple
            or any(type(item) is not str for item in identity.source_receipts)
            or not self._ledger.authorize(admitted, job_id)
            or identity.original_sha256 != admitted.original_sha256
            or identity.source_receipts != admitted.source_receipts
        ):
            raise ProviderSetupError("OpenAI job requires cloud consent and admission")
        original = admitted.original_sha256
        settings = self._settings
        edit_planning = admitted.role in EDIT_PLANNING_ROLES
        # The allowance that starts at the HTTP handoff; without one the call timer starts here.
        call_seconds = handoff_timeout_seconds
        if edit_planning:

            def current() -> bool:
                return time.monotonic() < deadline and (
                    request.job_is_current is None or request.job_is_current()
                )

            is_active = dispatch_is_active = current
            call_seconds = (
                settings.timeout_seconds
                if request.call_timeout_seconds is None
                else request.call_timeout_seconds
            )
        needs_edit_references = self.stage.role == "edit_verifier" and (
            len(admitted.source_receipts) > len(EDIT_LEAD_LABELS)
        )
        if needs_edit_references != (edit_references is not None):
            raise ProviderSetupError("OpenAI edit reference ownership refused")
        if edit_references is not None:
            grant = self._ledger.jobs[(admitted.mode, original)]
            if (
                type(edit_references) is not LiveEditReferenceMedia
                or edit_references.media.original_sha256 != original
                or dispatch_is_active is None
            ):
                raise ProviderSetupError("OpenAI edit reference ownership refused")
            try:
                require_edit_reference_slots(grant.receipts("edit_verifier"), edit_references.media)
                edit_references.media.require_wire(job_id, request.images)
            except EditReferenceMediaError:
                raise ProviderSetupError("OpenAI edit reference ownership refused") from None
        try:
            reject_ambient_openai_configuration()
        except RuntimeError:
            raise ProviderSetupError("OpenAI ambient configuration refused") from None
        if openai.__version__ != SDK_VERSION:
            raise ProviderSetupError("OpenAI SDK version mismatch")
        if any(
            logging.getLogger(name).isEnabledFor(logging.DEBUG)
            for name in ("openai._base_client", "httpx2", "httpcore")
        ):
            raise ProviderSetupError("OpenAI debug logging refused")
        try:
            if request.images:
                # Scaling a picture is CPU work, so it stays off the event loop.
                prepared = await run_non_abandonable_thread(self._prepare, request, admitted)
            else:
                prepared = self._prepare(request, admitted)
            body, output, contract = prepared
        except Exception:
            raise ProviderSetupError("OpenAI stage request refused") from None
        if admitted.role == MARK_INVENTORY_STAGE:
            from .mark_inventory import require_unscaled_mark_transfers

            require_unscaled_mark_transfers(contract.transfers)
        if is_active is not None and not is_active():
            raise ProviderSetupError("OpenAI stage inactive")
        followup = contract.followup_prompt_sha256
        if self.stage.role == "prompt_enhancement":
            candidate = self._enhancement_candidate.get()
            self._enhancement_candidate.set(None)
            if followup is not None and candidate != (job_id, admitted, followup):
                raise ProviderSetupError("OpenAI enhancement ledger requires its admitted rewrite")
        key = ""
        if edit_planning:
            try:
                wire, _ = bound_attempt_body(
                    body,
                    settings,
                    admitted,
                    variant=self._ledger.variant,
                    job_id=job_id,
                    call_id=f"{request.call_id}-0",
                    revision=request.prompt_revision,
                )
                if len(_encoded(wire)) > settings.max_request_bytes:
                    raise ValueError("OpenAI edit planning wire exceeds the byte budget")
            except ValueError:
                raise ProviderSetupError("OpenAI edit planning wire bound refused") from None
        if settings.credential_required:
            if settings.api_key_file is None:
                raise ProviderSetupError("OpenAI credential missing")
            try:
                loaded = await run_non_abandonable_thread(self._loader.load, settings.api_key_file)
                key = loaded.value
                if (
                    not key
                    or not key.isascii()
                    or not key.isprintable()
                    or " " in key
                    or contains_key(_encoded(body).decode(), key)
                ):
                    raise ValueError("credential rejected")
            except Exception:
                raise ProviderSetupError("OpenAI credential setup refused") from None
        max_retries = 0 if send_once else settings.max_retries
        for attempt in range(max_retries + 1):
            call_id = f"{request.call_id}-{attempt}"
            wire, binding = bound_attempt_body(
                body,
                settings,
                admitted,
                variant=self._ledger.variant,
                job_id=job_id,
                call_id=call_id,
                revision=request.prompt_revision,
            )
            now = asyncio.get_running_loop().time()
            remaining = deadline - now
            if call_seconds is None:
                remaining = min(settings.timeout_seconds, remaining)
            if remaining <= 0 or (is_active is not None and not is_active()):
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=seen.sent
                )
            try:
                source = self._generated_source.get()
                async with asyncio.timeout(remaining) as timer:
                    owner, raw, request_sha256 = await self._attempt(
                        wire,
                        job_id,
                        original,
                        call_id,
                        request.call_id,
                        output,
                        role_cap,
                        seen,
                        key,
                        remaining
                        if call_seconds is None
                        else min(settings.timeout_seconds, call_seconds),
                        AttemptIdentity(
                            admission=admitted,
                            logical_id=request.call_id,
                            ordinal=attempt,
                            deadline=deadline
                            if source is None and edit_references is None
                            else min(deadline, now + remaining),
                        ),
                        transferred=() if followup is not None else admitted.source_receipts,
                        transfers=contract.transfers,
                        source=source,
                        edit_references=edit_references,
                        is_active=is_active,
                        dispatch_is_active=dispatch_is_active,
                        handoff_timer=None if call_seconds is None else timer,
                        check_hold=check_hold,
                    )
            except (TransferNotCurrentError, EditReferenceStoreBusyError):
                raise
            except (CallsExhaustedError, DollarsExhaustedError) as exc:
                if isinstance(exc, JobLimitError):
                    code = PlannerEscalationFailureCode.BUDGET_EXHAUSTED
                elif isinstance(exc, DollarsExhaustedError):
                    code = PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
                else:
                    code = PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED
                raise PlannerProviderError(
                    PlannerAttemptOutcome.RATE_LIMITED,
                    escalation_failure_code=code,
                    request_sent=seen.sent,
                ) from None
            except _RateLimitedError as limited:
                target = limited.target
                if (
                    attempt < max_retries
                    and target is not None
                    and target < deadline
                    and deadline > asyncio.get_running_loop().time()
                    and (is_active is None or is_active())
                ):
                    loop = asyncio.get_running_loop()
                    while (delay := target - loop.time()) > 0:
                        await asyncio.sleep(delay)
                    if loop.time() < deadline:
                        continue
                raise PlannerProviderError(
                    PlannerAttemptOutcome.RATE_LIMITED, request_sent=seen.sent
                ) from None
            except (TimeoutError, openai.APITimeoutError) as timeout:
                if (busy := edit_reference_busy_after_timeout(timeout)) is not None:
                    raise busy from None
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=seen.sent
                ) from None
            except Exception:
                if not seen.sent:
                    raise ProviderSetupError("OpenAI dispatch refused") from None
                raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
            break

        ledger_call_id = f"{self._ledger.variant}:{call_id}"
        try:
            data = _document(raw)
            content = _reply(data, settings, binding, role=admitted.role)
            if (key and contains_key(content, key)) or secret_value_shaped(content):
                raise ValueError("unsafe structured output")
            if capture_call is not None:
                capture_call(ledger_call_id, request_sha256)
            if capture_text is not None:
                capture_text(content)
            # A nested JSON document already fits the bounded outer wire envelope.
            # Preserve the selector parser's additional evidence byte bound.
            if contract.validate is None:
                payload, defect = read_strict_reply(content)
            else:
                payload, defect = _document(content.encode()), None
            if defect or not isinstance(payload, dict):
                raise ValueError("unsafe or malformed structured output")
            if contract.validate is not None:
                from .reader_judges import _validate_reader_payload

                _validate_reader_payload(payload, contract.schema)
                contract.validate(payload)
            validate(payload)
            usage = _usage(data, settings, output)
            digest = _digest(content.encode())
            await run_non_abandonable_thread(
                self._ledger.settle,
                owner,
                data["id"],
                digest,
                usage,
            )
        except _StoppedReplyError as stopped:
            # The outcomes of the Claude and Gemini lanes. The reservation keeps its full amount.
            if not stopped.truncated:
                raise PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED) from None
            seen.code = "truncated"
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
            ) from None
        except Exception:
            seen.code = "content_blocks_invalid"
            raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE) from None
        call_end = timer.when() if handoff_timeout_seconds is not None else None
        if (is_active is not None and not is_active()) or (
            call_end is not None and asyncio.get_running_loop().time() >= call_end
        ):
            raise PlannerProviderError(
                PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=seen.sent
            )
        seen.text = content
        if attempt == 0:
            seen.initial_response_id_sha256 = _digest(data["id"].encode())
            seen.initial_wire_binding_sha256 = binding
        if self.stage.role == "prompt_enhancement" and followup is None:
            self._enhancement_candidate.set((job_id, admitted, _digest(payload["prompt"].encode())))
        return ProviderReply(content, digest, True, ledger_call_id, request_sha256)


def openai_provider_from_settings(resolved: Any, build: ProviderBuild) -> OpenAIVlmProvider:
    settings = resolved.settings
    block = settings.openai_vlm
    stage = build.stage_identity
    try:
        if type(stage) is not StageBinding:
            raise ValueError("missing stage")
        registered = registered_stage(stage.role, stage.mode)
    except ValueError:
        raise ProviderSetupError("OpenAI stage unavailable") from None
    role = registered.role
    backend = bound_backend(settings, role, member_index=build.backend_member_index)
    if (
        block is None
        or type(build.backend_role) is not str
        or build.backend_role != role
        or type(build.arm_role) is not str
        or build.arm_role != role
        or role not in block.window.role_limits
        or type(build.model_id) is not str
        or build.model_id != block.model
        or type(build.window_key) is not str
        or build.window_key != block.window.authorizing_decision
        or build.vlm_stage is not None
        or build.claude_role is not None
        or build.gemini_stage is not None
        or backend is None
        or backend.provider != PROVIDER_OPENAI
        or backend.model_id != block.model
        or settings.policy.allow_cloud is not True
        or settings.loopback_test_security is not None
    ):
        raise ProviderSetupError("OpenAI stage requires explicit profile authorization")
    if role in ATTESTING_ROLES and block.require_metadata is not True:
        raise ProviderSetupError("OpenAI attesting roles require openai_vlm.require_metadata=true")
    try:
        paths = resolved.project_paths
        codec = load_codec(role, settings)
        return OpenAIVlmProvider(
            OpenAILedger(paths, block, stage=registered),
            SecretLoader(paths),
            codec,
            build.call_prefix,
        )
    except Exception as error:
        message = "OpenAI ledger or grant unavailable"
        # A ledger reason is a fixed text of this package, never a path or a value.
        if isinstance(error, LedgerError) and str(error):
            message = f"{message}: {error}"
        raise ProviderSetupError(message) from None
