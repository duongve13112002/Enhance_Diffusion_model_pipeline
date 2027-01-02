"""The Gemini VLM provider behind the registry (R3-VLMN-R3 A2; decisions 450, 454, 456, 457, 475).

``GeminiVlmProvider`` sends one text-plus-images request to the Gemini API through the pinned
``google-genai`` async client and returns the reply as a ``ProviderReply``. It is the metered
third-party family of the registry (``vlm_providers``); nothing here is a fallback for, or a
substitute of, another family, and a failed call ends as the stage's failure.

Invariants (the fail-closed order of one call):

1. admission: ``allow_cloud is True`` for the job and the job's ``(mode, original prompt sha256)``
   is on the pre-registered list (``admission_refusal``); the sha is bound to the job's task, and a
   ``complete`` without it is refused;
2. request checks before any credential or ledger access: the stage is listed, images only when the
   profile sends them (each one fitted to ``image_transfer``), the schema inside the provider's JSON
   Schema subset, the request free of the key;
3. the credential is read here, at call time, by project Python, from the block's own file, and goes
   straight to the SDK; the client is built, then the call is reserved (job, window, day, key-day,
   stage, role and USD caps in one transaction), then marked dispatched, then sent;
4. the call is settled in an owned task from the response's ``usage_metadata`` (a response without
   consistent usage stays at its worst case); a crash or a cancel after the dispatch leaves the row
   counted at its worst case, as the Claude ledger does;
5. only an explicit HTTP 429 is sent again, at most ``transport.max_retries`` times: the rows of
   all attempts are reserved together before the first send, and a retry is marked only when the
   attempt before it is recorded as rejected, the job is still admitted, the window and its job
   list are unchanged and the spend period it was reserved in is still open.

``identity_verified`` is true only when the response carries a ``model_version`` equal to the
profile model byte for byte; the requested model name is never read back as proof. Route-A concept
selection never attests (decision 475). The edit stages (``edit_planner``, ``edit_verifier``,
decision 526) book in the same window; the verifier there attests only when the profile lists
``gemini`` in ``verification.attesting_providers`` and under its ``independence_scope``.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import importlib.metadata
import json
import logging
import re
import sys
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, Protocol, TypeVar, cast

from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, Response, TimeoutException

from image_correction.call_limits import remaining
from image_correction.claude_escalation import escalation_call_id
from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED, JOB_NOT_REGISTERED
from image_correction.config import GEMINI_INLINE_REQUEST_BYTE_LIMIT
from image_correction.gemini_client_pin import (
    GEMINI_API_ORIGIN,
    gemini_retry_at,
    pinned_gemini_client,
    wait_for_gemini_retry,
)
from image_correction.gemini_flash_lite_planner import _project_provider_json_schema
from image_correction.gemini_vlm_ledger import (
    GeminiBatchCapacity,
    GeminiVlmBudgetExhaustedError,
    GeminiVlmCallLedger,
    GeminiVlmCallState,
    GeminiVlmDispatchExpiredError,
    GeminiVlmLedgerError,
    GeminiVlmPeriodEndedError,
    GeminiVlmReservation,
    GeminiVlmUnregisteredJobError,
    GeminiVlmUsdExhaustedError,
    GeminiVlmWindowExhaustedError,
)
from image_correction.gemini_vlm_manifest import GeminiJobManifest, load_gemini_job_manifest
from image_correction.gemini_vlm_settings import (
    GEMINI_COUNT_STAGE,
    GEMINI_EDIT_VERIFIER_STAGE,
    GEMINI_MARK_INVENTORY_STAGE,
    GEMINI_VLM_RUNTIME_REVISION,
    GEMINI_VLM_SDK_VERSION,
    GEMINI_VLM_STAGE_MODE_SETS,
    GEMINI_VLM_STAGE_MODES,
    GeminiVlmError,
    GeminiVlmSettings,
)
from image_correction.gemini_vlm_usd import GeminiUsdCall, input_tokens_bound
from image_correction.image_transfer import (
    IMAGE_TRANSFER_TOTAL_UNFITTABLE,
    ImageTransferError,
    SentPicture,
    fit_encoded_set,
    transfer_hashes_sha256,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.route_a_credential_shape import contains_key, secret_value_shaped
from image_correction.route_a_reply_capture import CREDENTIAL_IN_REPLY, ReplyCapture
from image_correction.secrets import SecretLoader
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import (
    ArmIdentity,
    ProviderImage,
    ProviderReply,
    ProviderRequest,
    ProviderSetupError,
    image_label_text,
)
from image_correction.wait_limits import bounded_wait

T = TypeVar("T")

_LOGGER = logging.getLogger(__name__)

# Protocol-bound: image types the inline request accepts here (the planner's list).
_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
# Protocol-bound: finish reasons that are a safety stop (not a defective reply).
_SAFETY_FINISH_REASONS: Final = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
    }
)
# Protocol-bound shapes: a ledger call-id prefix, a key (printable ASCII, no whitespace) and the
# receipt-safe model_version. (A credential shape a reply must not echo is the shared
# ``route_a_credential_shape.secret_value_shaped``.)
_CALL_PREFIX: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_KEY_SHAPE: Final = re.compile(r"[\x21-\x7e]+\Z")
_MODEL_VERSION: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:-]{0,127}\Z")
_FINISH_NAME: Final = re.compile(r"[A-Z_]{1,40}\Z")

# Protocol-bound closed refusal codes of a request the provider will not make (a
# ``ProviderSetupError``: no call is counted).
IMAGES_NOT_ALLOWED: Final = "vlm_gemini_images_not_allowed"
IMAGE_UNFIT: Final = "vlm_gemini_image_unfit"
REQUEST_TOO_LARGE: Final = "vlm_gemini_request_too_large"
SCHEMA_UNSUPPORTED: Final = "vlm_gemini_schema_unsupported"
REQUEST_INVALID: Final = "vlm_gemini_request_invalid"
JOB_NOT_ADMITTED: Final = "vlm_gemini_job_not_admitted"
LEDGER_UNAVAILABLE: Final = "vlm_gemini_ledger_unavailable"
SDK_UNAVAILABLE: Final = "vlm_gemini_sdk_unavailable"
CLIENT_UNAVAILABLE: Final = "vlm_gemini_client_unavailable"
PROVIDER_NOT_ENABLED: Final = "vlm_gemini_not_enabled"

# Protocol-bound closed reason codes of a call that did not return a usable reply. Each maps to a
# stage outcome, the ledger state it settles in and the record's reply-failure code (``None``: the
# stage's strict parser names the defect itself).
FAILURE_TIMEOUT: Final = "timeout"
FAILURE_RATE_LIMITED: Final = "rate_limited"
FAILURE_SERVER_ERROR: Final = "server_error"
FAILURE_CLIENT_ERROR: Final = "client_error"
FAILURE_NETWORK_ERROR: Final = "network_error"
FAILURE_UNEXPECTED_ERROR: Final = "unexpected_error"
FAILURE_SAFETY_BLOCK: Final = "safety_block"
FAILURE_NO_CANDIDATE: Final = "no_candidate"
FAILURE_FINISH_UNEXPECTED: Final = "finish_reason_unexpected"
FAILURE_TRUNCATED: Final = "truncated"
FAILURE_BAD_PARTS: Final = "bad_parts"
FAILURE_BAD_TEXT: Final = "bad_text"
FAILURE_CREDENTIAL_IN_REPLY: Final = "credential_in_reply"
FAILURE_NOT_JSON: Final = "not_json"
FAILURE_REPLY_INVALID: Final = "reply_invalid"
FAILURE_LEDGER_ERROR: Final = "ledger_error"

# Protocol-bound closed reasons, in the receipt of the last attempt, why a rate-limited call was
# not sent again (recorded only when the profile allows retries).
RETRY_STOP_SPENT: Final = "retries_spent"
RETRY_STOP_NO_ADVICE: Final = "retry_after_missing_or_invalid"
RETRY_STOP_TOO_LONG: Final = "retry_after_over_limit"
RETRY_STOP_PAST_DEADLINE: Final = "retry_after_past_deadline"
RETRY_STOP_JOB_ENDED: Final = "job_ended_before_retry"
RETRY_STOP_NOT_AUTHORIZED: Final = "retry_no_longer_authorized"
RETRY_STOP_PERIOD_ENDED: Final = "spend_period_ended_before_retry"
# Protocol-bound: the error detail that carries the provider's wait, and the JSON form of a
# ``google.protobuf.Duration`` (at most 12 digits of seconds and 9 of a fraction).
_RETRY_INFO_TYPE: Final = "type.googleapis.com/google.rpc.RetryInfo"
_PROTO_DURATION: Final = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,9})?s")


@dataclass(frozen=True, slots=True)
class FailureClass:
    """What one closed failure code means to the stage and to the ledger."""

    outcome: PlannerAttemptOutcome
    # The state the call settles in: a rejected request is not billed (``api_error``), a response
    # that arrived is (``succeeded``), and anything that may have been processed without an answer
    # stays at its worst case (``ambiguous``).
    state: GeminiVlmCallState
    reply_code: str | None = None
    escalation: PlannerEscalationFailureCode | None = None
    retry_safe: bool = False


FAILURE_CLASSES: Final[Mapping[str, FailureClass]] = {
    FAILURE_TIMEOUT: FailureClass(PlannerAttemptOutcome.DEADLINE_EXCEEDED, "ambiguous"),
    FAILURE_RATE_LIMITED: FailureClass(
        PlannerAttemptOutcome.RATE_LIMITED, "api_error", retry_safe=True
    ),
    FAILURE_SERVER_ERROR: FailureClass(PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous"),
    FAILURE_CLIENT_ERROR: FailureClass(PlannerAttemptOutcome.PROVIDER_FAILURE, "api_error"),
    FAILURE_NETWORK_ERROR: FailureClass(PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous"),
    FAILURE_UNEXPECTED_ERROR: FailureClass(PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous"),
    FAILURE_SAFETY_BLOCK: FailureClass(PlannerAttemptOutcome.SAFETY_BLOCKED, "succeeded"),
    FAILURE_NO_CANDIDATE: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded", "content_blocks_invalid"
    ),
    FAILURE_FINISH_UNEXPECTED: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded", "stop_reason_unexpected"
    ),
    FAILURE_TRUNCATED: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        "succeeded",
        "truncated",
        PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
    ),
    FAILURE_BAD_PARTS: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded", "content_blocks_invalid"
    ),
    FAILURE_BAD_TEXT: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded", "text_block_invalid"
    ),
    FAILURE_CREDENTIAL_IN_REPLY: FailureClass(
        PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded", CREDENTIAL_IN_REPLY
    ),
    FAILURE_NOT_JSON: FailureClass(PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded"),
    FAILURE_REPLY_INVALID: FailureClass(PlannerAttemptOutcome.RESPONSE_FAILURE, "succeeded"),
    FAILURE_LEDGER_ERROR: FailureClass(PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous"),
}


class _ReplyDefectError(Exception):
    """A response that arrived but holds no usable reply; ``code`` is a closed failure code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _AsyncModels(Protocol):
    async def generate_content(self, **kwargs: Any) -> Any: ...


class _AsyncClient(Protocol):
    @property
    def models(self) -> _AsyncModels: ...

    async def aclose(self) -> None: ...


class _GeminiClient(Protocol):
    @property
    def aio(self) -> _AsyncClient: ...

    def close(self) -> None: ...


class GeminiClientFactory(Protocol):
    def __call__(
        self, *, api_key: str, trust_env: bool, http_options: types.HttpOptions
    ) -> _GeminiClient: ...


def official_gemini_client(
    *, api_key: str, trust_env: bool, http_options: types.HttpOptions
) -> _GeminiClient:
    """The SDK client of one call, from the project's one pinned construction
    (``gemini_client_pin``): the Gemini Developer API, the Google origin, no redirects.
    ``trust_env`` is the profile's ``gemini_vlm.transport.trust_env`` (decision 479)."""

    return cast(
        _GeminiClient,
        pinned_gemini_client(api_key=api_key, trust_env=trust_env, http_options=http_options),
    )


def require_sdk_version() -> None:
    """Refuse an SDK other than the one this adapter was verified against."""

    try:
        installed = importlib.metadata.version("google-genai")
    except importlib.metadata.PackageNotFoundError:
        raise ProviderSetupError(f"{SDK_UNAVAILABLE}: google-genai is not installed") from None
    if installed != GEMINI_VLM_SDK_VERSION:
        raise ProviderSetupError(f"{SDK_UNAVAILABLE}: google-genai is not {GEMINI_VLM_SDK_VERSION}")


def _call_bound(request: ProviderRequest, settings: Any) -> int:
    """The call's completion bound: the request's (checked <= the profile's) or the profile's."""

    bound = request.max_output_tokens
    return settings.max_output_tokens if bound is None else bound


def gemini_http_options(timeout_seconds: float) -> types.HttpOptions:
    """The single-attempt, no-redirect transport policy pinned to the Gemini API origin."""

    return types.HttpOptions(
        base_url=GEMINI_API_ORIGIN,
        timeout=max(1, int(bounded_wait(timeout_seconds) * 1000)),
        # google-genai 2.23.0: retry_args() maps attempts=1 to stop_after_attempt(1), also for
        # retryable statuses, so a 429 or 5xx is never silently re-sent behind the ledger. The
        # provider's own retry of a 429 sends each attempt on its own ledger row.
        retry_options=types.HttpRetryOptions(attempts=1),
        client_args={"follow_redirects": False},
        async_client_args={"follow_redirects": False},
    )


# The admitted job, ``(job mode, original-prompt digest)``, bound by ``admission_refusal`` to the
# task that asked (a context variable, so concurrent jobs sharing one provider never mix digests or
# modes).
_JOB_BINDING: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar(
    "gemini_vlm_job_binding", default=None
)


@dataclass(frozen=True, slots=True)
class _PreparedImage:
    # The text part that names the picture, sent directly before it.
    label_text: str
    mime_type: str
    data: bytes
    sha256: str
    # What was reviewed and what is sent (digests and sizes), for the job record.
    transfer: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class _Prepared:
    schema: dict[str, Any]
    images: tuple[_PreparedImage, ...]
    usd_call: GeminiUsdCall
    request_sha256: str
    prompt_sha256: str
    schema_sha256: str


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def estimated_inline_request_bytes(
    system_text: str, user_text: str, schema_bytes: bytes, image_sizes: tuple[int, ...]
) -> int:
    """The inline request size the API limits: text, system instruction and schema as UTF-8 plus
    every image as base64 (4 bytes per 3, rounded up), the encoding of inline data on the wire."""

    images = sum(4 * ((size + 2) // 3) for size in image_sizes)
    return len(system_text.encode()) + len(user_text.encode()) + len(schema_bytes) + images


class GeminiVlmProvider:
    """The metered Gemini family behind the seam, for one stage of the profile's ``gemini_vlm``."""

    provider_id = PROVIDER_GEMINI
    metered = True
    vlm_stage = None

    def __init__(
        self,
        *,
        settings: GeminiVlmSettings,
        manifest: GeminiJobManifest,
        ledger: GeminiVlmCallLedger,
        secret_loader: SecretLoader,
        stage: str,
        call_prefix: str,
        model_id: str,
        client_factory: GeminiClientFactory | None = None,
    ) -> None:
        if (
            not isinstance(settings, GeminiVlmSettings)
            or not isinstance(manifest, GeminiJobManifest)
            or not isinstance(ledger, GeminiVlmCallLedger)
            or not isinstance(secret_loader, SecretLoader)
        ):
            raise ProviderSetupError(f"{REQUEST_INVALID}: provider parts have the wrong type")
        if not settings.enabled:
            raise ProviderSetupError(f"{PROVIDER_NOT_ENABLED}: gemini_vlm.enabled is false")
        if stage not in GEMINI_VLM_STAGE_MODE_SETS or stage not in settings.stages:
            raise ProviderSetupError(f"{PROVIDER_NOT_ENABLED}: the stage is not enabled")
        if model_id != settings.model:
            raise ProviderSetupError(f"{REQUEST_INVALID}: the stage names another model")
        if type(call_prefix) is not str or not _CALL_PREFIX.fullmatch(call_prefix):
            raise ProviderSetupError(f"{REQUEST_INVALID}: the call prefix is invalid")
        window = settings.window
        self.model_id = settings.model
        self.arm = ArmIdentity(window.arm_id, window.authorizing_decision, stage)
        self._settings = settings
        self._manifest = manifest
        self._ledger = ledger
        self._secret_loader = secret_loader
        self._stage = stage
        self._modes = GEMINI_VLM_STAGE_MODE_SETS[stage]
        # The one mode of a single-mode stage, else ``None``: the caller must state the mode.
        self._mode: str | None = GEMINI_VLM_STAGE_MODES.get(stage)
        self._call_prefix = call_prefix
        self._client_factory: GeminiClientFactory = client_factory or official_gemini_client

    def __repr__(self) -> str:
        return (
            f"GeminiVlmProvider(model_id={self.model_id!r}, stage={self._stage!r}, "
            "credentials=<none>)"
        )

    @property
    def stage(self) -> str:
        """The Gemini window stage this provider's calls are booked under."""

        return self._stage

    @property
    def job_mode(self) -> str:
        """The manifest job mode of a single-mode stage (``edit`` for the edit stages).

        A stage that admits two modes has none: the mode is stated at admission."""

        if self._mode is None:
            raise ProviderSetupError(f"{REQUEST_INVALID}: the stage admits more than one job mode")
        return self._mode

    @property
    def job_modes(self) -> frozenset[str]:
        """Every job mode this provider's stage may be admitted under."""

        return self._modes

    @property
    def timeout_seconds(self) -> float:
        """The profile's wall-clock bound of one call (the caller's deadline can shorten it)."""

        return self._settings.timeout_seconds

    @property
    def images_per_call(self) -> int:
        """Images one call may carry under this profile (0 when the profile sends none)."""

        block = self._settings.images
        if not self._settings.send_images or block is None:
            return 0
        return block.max_images_per_call

    def admission_refusal(
        self, *, allow_cloud: bool, original_prompt_sha256: str, mode: str | None = None
    ) -> str | None:
        """Why the job is refused, else ``None`` (the job is then bound to this task).

        ``mode`` is the job's manifest mode. A single-mode stage takes its own and refuses a
        different stated one; a stage with two modes refuses a call that states none, or a mode
        outside its set (allowlist: nothing is guessed).
        """

        # Whatever the answer, the previous binding of this task is dropped first, so a refused job
        # can never ride on the digest of an earlier admitted one.
        _JOB_BINDING.set(None)
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        chosen = self._mode if mode is None else mode
        if (
            type(chosen) is not str
            or chosen not in self._modes
            or (self._mode is not None and chosen != self._mode)
            or type(original_prompt_sha256) is not str
            or not self._manifest.admits(mode=chosen, original_sha256=original_prompt_sha256)
        ):
            return JOB_NOT_REGISTERED
        _JOB_BINDING.set((chosen, original_prompt_sha256))
        return None

    def job_registered(self, original_prompt_sha256: str, mode: str | None = None) -> bool:
        """Whether the pinned manifest lists the job (pure: nothing is bound, reserved or sent).

        The same mode rules as ``admission_refusal``: a single-mode stage takes its own mode,
        a two-mode stage needs the stated one."""

        chosen = self._mode if mode is None else mode
        return (
            type(chosen) is str
            and chosen in self._modes
            and (self._mode is None or chosen == self._mode)
            and type(original_prompt_sha256) is str
            and self._manifest.admits(mode=chosen, original_sha256=original_prompt_sha256)
        )

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return escalation_call_id(self._call_prefix, job_id, keyword_id)

    async def reservations(self, job_id: str) -> int | None:
        try:
            # This stage's rows only: another stage's calls under the job id are not a resumed run.
            return await run_non_abandonable_thread(
                partial(self._ledger.job_calls, job_id, stage=self._stage)
            )
        except Exception:
            return None

    def booked_calls_under(self, job_prefix: str) -> int:
        """Read-only: this stage's rows under jobs starting ``job_prefix`` (never cancelled)."""

        return self._ledger.stage_calls_under(job_prefix, stage=self._stage)

    def window_remaining(self) -> int | None:
        """Read-only: the calls the window still admits, each with all its attempts (``None``: no
        limit)."""

        status = self._ledger.window_status()
        if status is None:  # before first use the window is the profile's own
            left = remaining(0, self._settings.window.max_window_calls)
        else:
            left = remaining(status.used, status.ceiling)
        return None if left is None else left // self._settings.attempts_per_call

    def booked_call_ids(self, job_id: str) -> tuple[str, ...]:
        """The call ids this stage booked under ``job_id`` (read-only; the ledger's own rows)."""

        return self._ledger.job_call_ids(job_id, stage=self._stage)

    def pictures_held(
        self, job_id: str, *, response_sha256: str, pictures: tuple[tuple[str, str], ...]
    ) -> bool:
        """Read-only: whether this stage's ledger holds the reply with exactly these pictures
        (each original hash with the hash that was sent, in order)."""

        return self._ledger.pictures_held(
            job_id,
            stage=self._stage,
            response_sha256=response_sha256,
            image_transfers_sha256=transfer_hashes_sha256(pictures),
        )

    @asynccontextmanager
    async def session(self, seconds: float) -> AsyncIterator[None]:
        yield

    def usd_call(self, request: ProviderRequest) -> GeminiUsdCall:
        """The worst-case price basis of ``request``, from the very request checks ``complete``
        runs first. Synchronous and local only: no credential is read, no ledger is opened and
        nothing is sent."""

        images, schema = self._checked_shape(request)
        return self._prepared(request, schema, self._fit_images(request, images, schema)).usd_call

    def batch_capacity(self, calls: Sequence[GeminiUsdCall]) -> GeminiBatchCapacity:
        """Read-only advisory of this stage's planned batch (the ledger's ``batch_capacity``)."""

        return self._ledger.batch_capacity(self._stage, calls)

    async def rewrite_check_fits(
        self,
        job_id: str,
        calls: int,
        followup_stages: Mapping[str, int | None],
        max_input_bytes: int,
    ) -> bool:
        """Whether ``calls`` checks fit beside the later work of the job, now and read-only.
        ``followup_stages`` states the attempts each later stage may hold (``None``: no limit)."""

        binding = _JOB_BINDING.get()
        if binding is None or None in followup_stages.values():
            return False
        settings = self._settings

        def worst_case(images: int) -> GeminiUsdCall:
            return GeminiUsdCall(
                settings.model,
                input_tokens_bound(settings, text_bytes=max_input_bytes, images=images),
                settings.max_output_tokens,
                settings.thinking_tokens_upper,
            )

        others = {
            stage: (
                worst_case(
                    settings.images.max_images_per_call
                    if settings.images is not None
                    and stage in {GEMINI_EDIT_VERIFIER_STAGE, GEMINI_COUNT_STAGE}
                    else 0
                ),
                needed,
            )
            for stage, needed in followup_stages.items()
            if needed is not None
        }
        capacity = await run_non_abandonable_thread(
            partial(
                self._ledger.batch_capacity,
                self._stage,
                (worst_case(0),) * calls,
                job=(job_id, *binding),
                followups=others,
            )
        )
        return capacity.refusal is None

    async def rewrite_with_checks_refusal(
        self,
        job_id: str,
        rewrite: ProviderRequest,
        check_calls: int,
        max_check_input_bytes: int,
    ) -> str | None:
        """Decision 755 (C7; the 672/673 rule for a rewrite that carries references): the
        read-only preview of the rewrite, priced with the images it really sends and its own
        bound, plus ``check_calls`` text-only checks priced at ``max_check_input_bytes``.

        Returns the ledger's refusal code, or ``None`` when all of them fit now. Nothing is
        reserved; each reservation stays authoritative.
        """

        binding = _JOB_BINDING.get()
        if binding is None:
            return JOB_NOT_ADMITTED
        settings = self._settings
        check = GeminiUsdCall(
            settings.model,
            input_tokens_bound(settings, text_bytes=max_check_input_bytes, images=0),
            settings.max_output_tokens,
            settings.thinking_tokens_upper,
        )
        capacity = await run_non_abandonable_thread(
            partial(
                self._ledger.batch_capacity,
                self._stage,
                (self.usd_call(rewrite), *((check,) * check_calls)),
                job=(job_id, *binding),
            )
        )
        return capacity.refusal

    # -- one call -------------------------------------------------------------------------------

    async def complete(
        self,
        request: ProviderRequest,
        validate: Callable[[Mapping[str, Any]], T],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
        is_active: Callable[[], bool] | None = None,
    ) -> ProviderReply:
        """One admitted call. ``is_active`` is the caller's own deadline, asked at each use.

        It is asked before the reservation, under the ledger lock at the dispatch mark (a
        cancelled row costs nothing) and before the send, so it must read no store.

        An explicit rate-limit reply (HTTP 429) is sent again at most ``transport.max_retries``
        times, each time after the wait the provider asked for, inside the one ``deadline`` and on
        a row reserved before the first send. No other failure is ever sent again.
        """

        settings = self._settings
        seen.code = seen.text = None
        seen.image_transfers = ()
        seen.sent_pictures = ()
        seen.sent = False
        guarded_handoff = is_active is not None
        binding = _JOB_BINDING.get()
        if binding is None:
            # No admission of this job reached this task: nothing is read, reserved or sent.
            raise ProviderSetupError(f"{JOB_NOT_ADMITTED}: the job was not admitted")
        job_mode, original_sha256 = binding
        prepared = await self._prepare(request)
        if self._stage == GEMINI_MARK_INVENTORY_STAGE:
            from image_correction.mark_inventory import require_unscaled_mark_transfers

            require_unscaled_mark_transfers(tuple(image.transfer for image in prepared.images))
        remaining = min(settings.timeout_seconds, deadline - asyncio.get_running_loop().time())
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
        # Order (pinned by test_the_order_of_side_effects...): admission, request checks (shape,
        # images, schema, inline size), key, client, reservation, dispatch mark, network. The key
        # and the client come BEFORE the reservation on purpose: an unusable key file or an SDK
        # that cannot build is a setup refusal that must leave no ledger row and spend no cap
        # (pre-mortem row 8), and nothing reaches the network before the row is written. Moving
        # the reservation first would turn every such setup failure into a cancelled row.
        # Direct handoff to the SDK: the key is read here, never logged, stored or exported.
        loaded = await run_non_abandonable_thread(
            self._secret_loader.load,
            settings.api_key_file.replace("\\", "/").removeprefix("./"),
        )
        api_key = loaded.value
        if not _KEY_SHAPE.fullmatch(api_key):
            raise ProviderSetupError(f"{REQUEST_INVALID}: the credential file has an invalid key")
        if api_key in request.system_text or api_key in request.user_text:
            raise ProviderSetupError(f"{REQUEST_INVALID}: the request contains credential material")
        if api_key in json.dumps(prepared.schema, ensure_ascii=False):
            raise ProviderSetupError(f"{REQUEST_INVALID}: the request contains credential material")
        try:
            client = self._client_factory(
                api_key=api_key,
                trust_env=settings.transport.trust_env,
                http_options=gemini_http_options(remaining),
            )
        except Exception:
            raise ProviderSetupError(
                f"{CLIENT_UNAVAILABLE}: the SDK client cannot be built"
            ) from None
        reservation: GeminiVlmReservation | None = None
        # None: nothing of this call is ours to settle (no row, or a row another run owns).
        settle_as: GeminiVlmCallState | None = None
        # Rows reserved for a retry that has not started: nothing of them was ever sent.
        unused: tuple[GeminiVlmReservation, ...] = ()
        # Whether a marked first attempt that never reached the transport is released.
        release_mark = guarded_handoff
        call_receipt: dict[str, object] = {
            "provider_id": self.provider_id,
            "model_id": settings.model,
            "runtime_revision": GEMINI_VLM_RUNTIME_REVISION,
            "prompt_sha256": prepared.prompt_sha256,
            "schema_sha256": prepared.schema_sha256,
            "images": len(prepared.images),
            "input_tokens_upper_bound": prepared.usd_call.input_tokens_upper,
        }
        if prepared.images:
            call_receipt["image_transfers_sha256"] = transfer_hashes_sha256(
                (str(item.transfer["original_sha256"]), str(item.transfer["transfer_sha256"]))
                for item in prepared.images
            )
        # Each attempt settles its own row with its own copy.
        receipt = dict(call_receipt)
        reserve_task: asyncio.Task[GeminiVlmReservation] | None = None
        try:
            if is_active is not None and not is_active():
                raise PlannerProviderError(
                    PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False
                )
            reserve_task = asyncio.create_task(
                asyncio.to_thread(
                    self._ledger.reserve,
                    request.call_id,
                    prepared.request_sha256,
                    self._stage,
                    job_id,
                    job_mode=job_mode,
                    original_sha256=original_sha256,
                    usd_call=prepared.usd_call,
                    role_cap=role_cap,
                )
            )
            reservation = await self._reserved(reserve_task)
            if not reservation.created:
                # Another run owns this call's row and sends it, or already did: no second call, and
                # nothing here to settle.
                raise PlannerProviderError(
                    PlannerAttemptOutcome.PROVIDER_FAILURE, request_sent=not guarded_handoff
                )
            settle_as = "cancelled"  # reserved, nothing sent yet
            unused = reservation.retries
            while True:
                retrying = reservation.follows is not None
                # Whether a marked attempt is released when it ends before the transport is entered.
                # The first attempt of an unguarded call counts as sent from its mark on.
                releasable = guarded_handoff or retrying
                if retrying:
                    _require_same_admission(binding, receipt)
                try:
                    await run_non_abandonable_thread(self._ledger.dispatch, reservation, is_active)
                except GeminiVlmDispatchExpiredError:
                    if retrying:
                        receipt["retry_stop"] = RETRY_STOP_JOB_ENDED
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=retrying
                    ) from None
                except GeminiVlmLedgerError as refusal:
                    if retrying:
                        # The period, the grant or the window changed, or the ledger refused: the
                        # rate limit stays the reason of the failure.
                        receipt["retry_stop"] = (
                            RETRY_STOP_PERIOD_ENDED
                            if isinstance(refusal, GeminiVlmPeriodEndedError)
                            else RETRY_STOP_NOT_AUTHORIZED
                        )
                        raise _provider_error(FAILURE_RATE_LIMITED) from None
                    raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
                if not releasable:
                    settle_as = "ambiguous"
                remaining = min(
                    settings.timeout_seconds, deadline - asyncio.get_running_loop().time()
                )
                if remaining <= 0:
                    raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
                # Recorded when the request goes out: the images are sent whatever the reply holds.
                seen.image_transfers = tuple(image.transfer for image in prepared.images)
                sent = False  # This attempt; ``seen.sent`` says it of the whole call.
                try:
                    async with asyncio.timeout(remaining):
                        contents = self._contents(request, prepared)
                        seen.sent_pictures = tuple(
                            SentPicture.of(part.inline_data.data or b"")
                            for part in contents.parts or ()
                            if part.inline_data is not None
                        )
                        config = self._config(request, prepared, remaining)
                        generate_content = client.aio.models.generate_content
                        # The last wait before the transport: everything that may have changed since
                        # the mark is read again here or below. Without a grant record (a ledger
                        # that never held retries) there is no durable grant to compare.
                        if reservation.grant:
                            await run_non_abandonable_thread(self._ledger.hand_off, reservation)
                        if retrying:
                            _require_same_admission(binding, receipt)
                        if (releasable and asyncio.get_running_loop().time() >= deadline) or (
                            is_active is not None and not is_active()
                        ):
                            raise TimeoutError  # Mapped below like any other expired call.
                        settle_as = "ambiguous"
                        sent = seen.sent = True
                        response = await generate_content(
                            model=settings.model,
                            contents=contents,
                            config=config,
                        )
                except GeminiVlmLedgerError:
                    # Only ``hand_off`` raises it: nothing was sent, so the mark is released, also
                    # for the first attempt of an unguarded call.
                    settle_as, release_mark = "cancelled", True
                    if retrying:
                        receipt["retry_stop"] = RETRY_STOP_NOT_AUTHORIZED
                        raise _provider_error(FAILURE_RATE_LIMITED) from None
                    raise PlannerProviderError(
                        PlannerAttemptOutcome.PROVIDER_FAILURE, request_sent=False
                    ) from None
                except PlannerProviderError:
                    raise  # Only ``_require_same_admission`` raises it: nothing was sent.
                except Exception as error:
                    failure = _transport_failure(error)
                    receipt["failure_code"] = failure
                    if not releasable or sent:
                        settle_as = FAILURE_CLASSES[failure].state
                    if failure != FAILURE_RATE_LIMITED or not settings.transport.max_retries:
                        raise _provider_error(failure) from None
                    retry_at, stop = self._retry_advice(error, len(unused), deadline)
                    if stop is not None:
                        receipt["retry_stop"] = stop
                        raise _provider_error(failure) from None
                else:
                    settle_as = "succeeded"  # a response arrived: it is billed whatever it holds
                    return self._read_reply(response, validate, seen, receipt, api_key)
                # The refused attempt is recorded before the wait; the ledger admits no retry
                # without that record. A failure here leaves the row to the cleanup below.
                try:
                    await run_non_abandonable_thread(
                        self._ledger.settle, reservation, FAILURE_CLASSES[failure].state, receipt
                    )
                except Exception:
                    raise _provider_error(failure) from None
                reservation, *later = unused
                unused = tuple(later)
                settle_as = "cancelled"
                receipt = dict(call_receipt)
                if not await wait_for_gemini_retry(retry_at, deadline):
                    receipt["retry_stop"] = RETRY_STOP_JOB_ENDED
                    raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
        finally:
            ledger_failed = await self._settle_and_close(
                reservation,
                reserve_task,
                settle_as,
                receipt,
                client,
                unused,
                release_mark=release_mark,
            )
            if ledger_failed and sys.exc_info()[0] is None:
                # The settlement could not be written: the row stays counted at its worst case.
                raise _provider_error(FAILURE_LEDGER_ERROR)

    def _retry_advice(
        self, error: Exception, retries_left: int, deadline: float
    ) -> tuple[float | None, str | None]:
        """When the refused call may be sent again, or the closed reason why it may not."""

        if not retries_left:
            return None, RETRY_STOP_SPENT
        retry_at = _advised_retry_at(error)
        if retry_at is None:
            return None, RETRY_STOP_NO_ADVICE
        longest = self._settings.transport.max_retry_after_seconds
        if retry_at > asyncio.get_running_loop().time() + longest:
            return None, RETRY_STOP_TOO_LONG
        if retry_at >= deadline:
            return None, RETRY_STOP_PAST_DEADLINE
        return retry_at, None

    async def _reserved(self, task: asyncio.Task[GeminiVlmReservation]) -> GeminiVlmReservation:
        """The reservation, or the refusal the stage already maps (nothing is counted)."""

        try:
            return await wait_non_abandonable_task(task)
        except GeminiVlmUsdExhaustedError:
            raise _exhausted(PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED) from None
        except GeminiVlmWindowExhaustedError:
            raise _exhausted(PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED) from None
        except GeminiVlmBudgetExhaustedError:
            raise _exhausted(PlannerEscalationFailureCode.BUDGET_EXHAUSTED) from None
        except GeminiVlmUnregisteredJobError:
            raise ProviderSetupError(f"{JOB_NOT_ADMITTED}: the job is not registered") from None
        except GeminiVlmLedgerError:
            raise ProviderSetupError(f"{LEDGER_UNAVAILABLE}: the call ledger refused") from None

    async def _settle_and_close(
        self,
        reservation: GeminiVlmReservation | None,
        reserve_task: asyncio.Task[GeminiVlmReservation] | None,
        settle_as: GeminiVlmCallState | None,
        receipt: dict[str, object],
        client: _GeminiClient,
        unused: tuple[GeminiVlmReservation, ...],
        *,
        release_mark: bool,
    ) -> bool:
        """Settle and close in an owned task (a cancel cannot abandon either); ``True`` when the
        ledger could not record the settlement. ``release_mark``: a first attempt that is
        ``cancelled`` is released after its mark too, as every retry is. ``unused`` rows were never
        sent: they are released, and one that cannot be stays counted at its worst case."""

        failed = False

        async def cleanup() -> None:
            nonlocal failed
            owned = reservation
            never_sent = unused
            try:
                # A cancel waits for the reservation thread but may drop its result: adopt the
                # committed row so it is settled, never orphaned.
                if (
                    owned is None
                    and reserve_task is not None
                    and reserve_task.done()
                    and not reserve_task.cancelled()
                    and reserve_task.exception() is None
                ):
                    owned = reserve_task.result()
                    if owned.created:
                        settle_state: GeminiVlmCallState | None = "cancelled"
                        never_sent = owned.retries
                    else:
                        settle_state = None
                else:
                    settle_state = settle_as
                if owned is not None and settle_state is not None:
                    try:
                        # ``cancelled``: the transport was never entered, so a mark is released too.
                        releasable = release_mark or owned.follows is not None
                        if releasable and settle_state == "cancelled":
                            await run_non_abandonable_thread(
                                self._ledger.settle,
                                owned,
                                settle_state,
                                receipt,
                                unsent_after_mark=True,
                            )
                        else:
                            await run_non_abandonable_thread(
                                self._ledger.settle, owned, settle_state, receipt
                            )
                    except Exception:
                        failed = True
                        _LOGGER.warning("gemini_vlm_settlement_failed")
                for row in never_sent:
                    try:
                        await run_non_abandonable_thread(self._ledger.settle, row, "cancelled")
                    except Exception:
                        _LOGGER.warning("gemini_vlm_retry_release_failed")
            finally:
                await _close_client(client)

        await wait_non_abandonable_task(asyncio.create_task(cleanup()))
        return failed

    # -- request --------------------------------------------------------------------------------

    async def _prepare(self, request: ProviderRequest) -> _Prepared:
        """Every check that needs neither the credential nor the ledger; the image fit runs in a
        thread."""

        images, schema = self._checked_shape(request)
        fitted = await run_non_abandonable_thread(self._fit_images, request, images, schema)
        return self._prepared(request, schema, fitted)

    def _checked_shape(
        self, request: ProviderRequest
    ) -> tuple[tuple[ProviderImage, ...], dict[str, Any]]:
        """The request's shape, image count and schema checks (no image is read yet)."""

        settings = self._settings
        if (
            not isinstance(request, ProviderRequest)
            or type(request.call_id) is not str
            or type(request.prompt_revision) is not str
            or type(request.system_text) is not str
            or type(request.user_text) is not str
            or not isinstance(request.schema, Mapping)
            or type(request.images) is not tuple
            or not (
                request.max_output_tokens is None
                or (
                    type(request.max_output_tokens) is int
                    and 1 <= request.max_output_tokens <= settings.max_output_tokens
                )
            )
        ):
            raise ProviderSetupError(f"{REQUEST_INVALID}: the request has the wrong shape")
        images = request.images
        block = settings.images
        if images and (not settings.send_images or block is None):
            raise ProviderSetupError(f"{IMAGES_NOT_ALLOWED}: the profile sends no images")
        if block is not None and len(images) > block.max_images_per_call:
            raise ProviderSetupError(f"{REQUEST_INVALID}: more images than the profile allows")
        try:
            schema = _project_provider_json_schema(
                dict(request.schema), dict(request.schema.get("$defs", {}))
            )
        except (ValueError, TypeError):
            raise ProviderSetupError(
                f"{SCHEMA_UNSUPPORTED}: the schema leaves the provider's JSON Schema subset"
            ) from None
        return images, schema

    def _prepared(
        self,
        request: ProviderRequest,
        schema: dict[str, Any],
        fitted: tuple[_PreparedImage, ...],
    ) -> _Prepared:
        """The bounded, priced and digested request once its images are fitted."""

        settings = self._settings
        schema_bytes = _canonical(schema)
        # Protocol-bound: "Inline image data limits your total request size (text prompts, system
        # instructions, and inline bytes) to 20MB" (Gemini API image-understanding guide). Refused
        # here, before the key, a row or the network; the API would answer 4xx and the error would
        # count toward ``max_api_errors``.
        user_text = request.user_text + "".join(image.label_text for image in fitted)
        inline_bytes = estimated_inline_request_bytes(
            request.system_text,
            user_text,
            schema_bytes,
            tuple(len(image.data) for image in fitted),
        )
        if inline_bytes > GEMINI_INLINE_REQUEST_BYTE_LIMIT:
            raise ProviderSetupError(
                f"{REQUEST_TOO_LARGE}: the inline request ({inline_bytes} bytes with base64 "
                f"images) exceeds the API's documented inline limit "
                f"({GEMINI_INLINE_REQUEST_BYTE_LIMIT})"
            )
        text_bytes = len(request.system_text.encode()) + len(user_text.encode()) + len(schema_bytes)
        bound = _call_bound(request, settings)
        try:
            input_upper = input_tokens_bound(settings, text_bytes=text_bytes, images=len(fitted))
            usd_call = GeminiUsdCall(
                settings.model,
                input_upper,
                bound,
                settings.thinking_tokens_upper,
                attempts=1,
            )
        except GeminiVlmError:
            raise ProviderSetupError(f"{REQUEST_INVALID}: the request cannot be bounded") from None
        prompt_sha256 = _sha256(
            _canonical([request.prompt_revision, request.system_text, request.user_text])
        )
        schema_sha256 = _sha256(schema_bytes)
        request_sha256 = _sha256(
            _canonical(
                {
                    "model": settings.model,
                    "prompt": prompt_sha256,
                    "schema": schema_sha256,
                    "images": [
                        [image.label_text, image.mime_type, image.sha256] for image in fitted
                    ],
                    "max_output_tokens": bound,
                    "thinking_level": settings.thinking_level,
                    "temperature": settings.sampling_temperature,
                }
            )
        )
        return _Prepared(schema, fitted, usd_call, request_sha256, prompt_sha256, schema_sha256)

    def _fit_images(
        self,
        request: ProviderRequest,
        images: tuple[ProviderImage, ...],
        schema: dict[str, Any],
    ) -> tuple[_PreparedImage, ...]:
        """Every picture under the profile's bound and the set under the API's inline limit."""

        block = self._settings.images
        for index, image in enumerate(images):
            if (
                not isinstance(image, ProviderImage)
                or type(image.label) is not str
                or not image.label.strip()
                or type(image.data) is not bytes
                or image.mime_type not in _IMAGE_MEDIA_TYPES
                or not image.data
            ):
                raise ProviderSetupError(f"{IMAGE_UNFIT}: image {index} is not an accepted image")
        if block is None or not images:
            return ()
        labels = [image_label_text(image.label) for image in images]
        text_bytes = estimated_inline_request_bytes(
            request.system_text, request.user_text + "".join(labels), _canonical(schema), ()
        )
        try:
            sent = fit_encoded_set(
                [(image.data, image.mime_type) for image in images],
                block.image_transfer,
                budget=GEMINI_INLINE_REQUEST_BYTE_LIMIT,
                fixed_bytes=text_bytes,
                base64_budget=True,
            )
        except ImageTransferError as error:
            if error.code == IMAGE_TRANSFER_TOTAL_UNFITTABLE:
                raise ProviderSetupError(
                    f"{REQUEST_TOO_LARGE}: the images cannot be fitted to the API's documented "
                    f"inline limit ({GEMINI_INLINE_REQUEST_BYTE_LIMIT})"
                ) from None
            raise ProviderSetupError(f"{IMAGE_UNFIT}: an image cannot be fitted") from None
        fitted: list[_PreparedImage] = []
        for index, (label, transferred) in enumerate(zip(labels, sent, strict=True)):
            if (
                transferred.media_type not in _IMAGE_MEDIA_TYPES
                or len(transferred.data) > block.image_transfer.max_transfer_bytes
            ):
                raise ProviderSetupError(f"{IMAGE_UNFIT}: image {index} cannot be fitted")
            fitted.append(
                _PreparedImage(
                    label,
                    transferred.media_type,
                    transferred.data,
                    _sha256(transferred.data),
                    transferred.record.as_dict(),
                )
            )
        return tuple(fitted)

    @staticmethod
    def _contents(request: ProviderRequest, prepared: _Prepared) -> types.Content:
        # Inline bytes only: no Files API upload, no cached content.
        return types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=request.user_text),
                *(
                    part
                    for image in prepared.images
                    for part in (
                        types.Part.from_text(text=image.label_text),
                        types.Part.from_bytes(data=image.data, mime_type=image.mime_type),
                    )
                ),
            ],
        )

    def _config(
        self, request: ProviderRequest, prepared: _Prepared, remaining: float
    ) -> types.GenerateContentConfig:
        settings = self._settings
        level = settings.thinking_level
        return types.GenerateContentConfig(
            system_instruction=request.system_text,
            response_mime_type="application/json",
            response_json_schema=prepared.schema,
            temperature=settings.sampling_temperature,
            max_output_tokens=_call_bound(request, settings),
            candidate_count=1,
            thinking_config=(
                None
                if level is None
                else types.ThinkingConfig(thinking_level=types.ThinkingLevel(level.upper()))
            ),
            # No tools, no function calling, no grounding, no cache: the request is the prompt.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            http_options=gemini_http_options(remaining),
        )

    # -- response -------------------------------------------------------------------------------

    def _read_reply(
        self,
        response: object,
        validate: Callable[[Mapping[str, Any]], T],
        seen: ReplyCapture,
        receipt: dict[str, object],
        api_key: str,
    ) -> ProviderReply:
        """The reply of a response that arrived, else the closed failure (usage and identity are
        recorded first, so a bad reply is still settled at what it cost)."""

        model_version = getattr(response, "model_version", None)
        identity_verified = type(model_version) is str and model_version == self._settings.model
        receipt["identity_verified"] = identity_verified
        if type(model_version) is str and _MODEL_VERSION.fullmatch(model_version):
            receipt["model_version"] = model_version
        receipt.update(_usage_receipt(getattr(response, "usage_metadata", None)))
        digest: str | None = None
        try:
            text = self._reply_text(response, receipt)
            digest = _sha256(text.encode())
            receipt["response_sha256"] = digest
            if contains_key(text, api_key) or secret_value_shaped(text):
                raise _ReplyDefectError(FAILURE_CREDENTIAL_IN_REPLY)
            seen.text = text
            try:
                payload = loads_bounded(text, max_depth=MAX_REQUEST_JSON_DEPTH)
            except ValueError:
                raise _ReplyDefectError(FAILURE_NOT_JSON) from None
            if not isinstance(payload, dict):
                raise _ReplyDefectError(FAILURE_NOT_JSON)
            try:
                validate(payload)
            except ValueError:
                # The stage's strict parser names the defect on the stored text.
                raise _ReplyDefectError(FAILURE_REPLY_INVALID) from None
        except _ReplyDefectError as defect:
            failure = FAILURE_CLASSES[defect.code]
            receipt["failure_code"] = defect.code
            seen.code = failure.reply_code
            if defect.code == FAILURE_CREDENTIAL_IN_REPLY:
                seen.text = None
            raise _provider_error(defect.code, response_sha256=digest) from None
        return ProviderReply(text, digest, identity_verified)

    def _reply_text(self, response: object, receipt: dict[str, object]) -> str:
        feedback = getattr(response, "prompt_feedback", None)
        if getattr(feedback, "block_reason", None) is not None:
            raise _ReplyDefectError(FAILURE_SAFETY_BLOCK)
        candidates = getattr(response, "candidates", None)
        if not isinstance(candidates, list) or len(candidates) != 1:
            raise _ReplyDefectError(FAILURE_NO_CANDIDATE)
        candidate = candidates[0]
        finish = _enum_name(getattr(candidate, "finish_reason", None))
        if finish is not None and _FINISH_NAME.fullmatch(finish):
            receipt["finish_reason"] = finish
        if finish in _SAFETY_FINISH_REASONS:
            raise _ReplyDefectError(FAILURE_SAFETY_BLOCK)
        if finish == "MAX_TOKENS":
            raise _ReplyDefectError(FAILURE_TRUNCATED)
        if finish != "STOP":
            raise _ReplyDefectError(FAILURE_FINISH_UNEXPECTED)
        parts = getattr(getattr(candidate, "content", None), "parts", None)
        if not isinstance(parts, list):
            raise _ReplyDefectError(FAILURE_BAD_PARTS)
        # Thought parts are never part of the answer; exactly one other part carries it.
        answer = [part for part in parts if getattr(part, "thought", None) is not True]
        if len(answer) != 1:
            raise _ReplyDefectError(FAILURE_BAD_PARTS)
        text = getattr(answer[0], "text", None)
        if (
            type(text) is not str
            or not text.strip()
            or not _fits_in_bytes(text, self._settings.max_response_bytes)
        ):
            raise _ReplyDefectError(FAILURE_BAD_TEXT)
        return text


def _fits_in_bytes(text: str, limit: int) -> bool:
    """Whether ``text`` encodes to UTF-8 within ``limit``; a lone surrogate never encodes."""

    try:
        return len(text.encode()) <= limit
    except UnicodeEncodeError:
        return False


def _provider_error(code: str, *, response_sha256: str | None = None) -> PlannerProviderError:
    failure = FAILURE_CLASSES[code]
    return PlannerProviderError(
        failure.outcome,
        response_sha256=response_sha256,
        retry_safe=failure.retry_safe,
        escalation_failure_code=failure.escalation,
    )


def _exhausted(code: PlannerEscalationFailureCode) -> PlannerProviderError:
    """A cap refused the reservation: nothing was counted and nothing was sent."""

    return PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED, escalation_failure_code=code)


def _require_same_admission(binding: tuple[str, str], receipt: dict[str, object]) -> None:
    """End a retry whose job admission was withdrawn or replaced in this task since the first
    send; the rate limit stays the reason of the failure."""

    if _JOB_BINDING.get() != binding:
        receipt["retry_stop"] = RETRY_STOP_NOT_AUTHORIZED
        raise _provider_error(FAILURE_RATE_LIMITED)


def _enum_name(value: object) -> str | None:
    name = getattr(value, "name", value)
    return name if type(name) is str else None


def _usage_receipt(usage: object) -> dict[str, object]:
    """The token counts of a response's ``usage_metadata`` that are plain non-negative integers; a
    missing or malformed one is left out, so the settlement stays at the worst case."""

    fields = {
        "prompt_tokens": "prompt_token_count",
        "cached_tokens": "cached_content_token_count",
        "candidate_tokens": "candidates_token_count",
        "thought_tokens": "thoughts_token_count",
        "tool_use_tokens": "tool_use_prompt_token_count",
        "total_tokens": "total_token_count",
    }
    recorded: dict[str, object] = {}
    for key, attribute in fields.items():
        value = getattr(usage, attribute, None)
        if type(value) is int and value >= 0:
            recorded[key] = value
    return recorded


def _status_code(error: object) -> int | None:
    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        if type(value) is int and 100 <= value <= 599:
            return value
    value = getattr(getattr(error, "response", None), "status_code", None)
    return value if type(value) is int and 100 <= value <= 599 else None


def _transport_failure(error: BaseException) -> str:
    """The closed failure code of an exception the call raised (its text is never read)."""

    if isinstance(error, (TimeoutError, TimeoutException, nextgen_errors.APITimeoutError)):
        return FAILURE_TIMEOUT
    if isinstance(error, nextgen_errors.APIConnectionError):
        return FAILURE_NETWORK_ERROR
    if isinstance(error, (genai_errors.APIError, nextgen_errors.APIError)):
        status = _status_code(error)
        if status in {408, 504}:
            return FAILURE_TIMEOUT
        if status == 429:
            return FAILURE_RATE_LIMITED
        if status is not None and 400 <= status < 500:
            return FAILURE_CLIENT_ERROR
        return FAILURE_SERVER_ERROR
    if isinstance(error, NetworkError):
        return FAILURE_NETWORK_ERROR
    return FAILURE_UNEXPECTED_ERROR


def _advised_retry_at(error: Exception) -> float | None:
    """The loop time at which a rate-limited call may be sent again, or ``None`` without one clear
    answer.

    Google can name the wait twice: in the ``Retry-After`` header and as ``google.rpc.RetryInfo``
    in the error body. Each that is present must be well formed, and the longer one holds.
    """

    targets: list[float] = []
    response = getattr(error, "response", None)
    if isinstance(response, Response) and response.headers.get_list("retry-after"):
        header = gemini_retry_at(error)
        if header is None:
            return None
        targets.append(header)
    body = getattr(error, "details", None)
    failure = body.get("error") if isinstance(body, Mapping) else None
    entries = failure.get("details") if isinstance(failure, Mapping) else None
    for entry in entries if isinstance(entries, list) else ():
        if not isinstance(entry, Mapping) or entry.get("@type") != _RETRY_INFO_TYPE:
            continue
        delay = entry.get("retryDelay")
        if type(delay) is not str or not _PROTO_DURATION.fullmatch(delay):
            return None
        targets.append(asyncio.get_running_loop().time() + float(delay[:-1]))
    return max(targets, default=None)


async def _close_client(client: _GeminiClient) -> None:
    try:
        await client.aio.aclose()
    except Exception:
        pass
    finally:
        with suppress(Exception):
            await run_non_abandonable_thread(client.close)


def gemini_provider_from_settings(
    resolved: Any,
    *,
    stage: str | None,
    model_id: str,
    call_prefix: str,
    client_factory: GeminiClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    ledger: GeminiVlmCallLedger | None = None,
) -> GeminiVlmProvider:
    """The ``gemini`` provider of a profile. Nothing is sent and no credential is read here; the
    ledger file and the pinned job list are opened. A profile without an enabled ``gemini_vlm``
    block, without ``policy.allow_cloud`` or with another SDK than the verified one is refused."""

    settings = resolved.settings
    block = settings.gemini_vlm
    if block is None or not block.enabled:
        raise ProviderSetupError(f"{PROVIDER_NOT_ENABLED}: the profile has no enabled gemini_vlm")
    if settings.policy.allow_cloud is not True:
        raise ProviderSetupError(f"{PROVIDER_NOT_ENABLED}: policy.allow_cloud is not set")
    if stage is None:
        raise ProviderSetupError(f"{PROVIDER_NOT_ENABLED}: the stage names no gemini stage")
    if client_factory is None:
        require_sdk_version()
    paths = resolved.project_paths
    try:
        reload_manifest = partial(load_gemini_job_manifest, paths, block)
        manifest = reload_manifest()
        owned = ledger or GeminiVlmCallLedger(
            paths, block, manifest, reload_manifest=reload_manifest
        )
    except GeminiVlmError:
        raise ProviderSetupError(f"{JOB_NOT_ADMITTED}: the job list is unusable") from None
    except GeminiVlmLedgerError:
        raise ProviderSetupError(f"{LEDGER_UNAVAILABLE}: the call ledger refused") from None
    return GeminiVlmProvider(
        settings=block,
        manifest=manifest,
        ledger=owned,
        secret_loader=secret_loader or SecretLoader(paths),
        stage=stage,
        call_prefix=call_prefix,
        model_id=model_id,
        client_factory=client_factory,
    )


__all__ = [
    "CLIENT_UNAVAILABLE",
    "FAILURE_CLASSES",
    "GEMINI_API_ORIGIN",
    "GEMINI_VLM_RUNTIME_REVISION",
    "GEMINI_VLM_SDK_VERSION",
    "IMAGES_NOT_ALLOWED",
    "IMAGE_UNFIT",
    "JOB_NOT_ADMITTED",
    "LEDGER_UNAVAILABLE",
    "PROVIDER_NOT_ENABLED",
    "REQUEST_INVALID",
    "SCHEMA_UNSUPPORTED",
    "SDK_UNAVAILABLE",
    "FailureClass",
    "GeminiClientFactory",
    "GeminiVlmProvider",
    "gemini_http_options",
    "gemini_provider_from_settings",
    "official_gemini_client",
    "require_sdk_version",
]
