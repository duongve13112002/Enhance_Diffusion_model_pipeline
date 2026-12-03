"""Optional hosted Gemini text-to-image generator (R3 GEN-GEMINI, R-223, N078 3.6).

Fail-closed invariants (allowlists, not denylists):

1. Nothing leaves the host unless ``policy.allow_cloud`` is true and the registry entry is
   enabled: construction refuses with ``cloud_not_allowed`` / ``generator_disabled``.
2. All ``n`` provider-call slots are reserved in one atomic ledger transaction before anything is
   sent; an exhausted ``max_calls_total`` or ``max_calls_per_job`` fails the whole request with
   ``cloud_budget_exhausted`` before any call and never falls back to another generator. After
   the first failed call no further call starts (reserved slots stay counted). The budget is a
   per-job cap plus a durable total (the ledger stores no timestamps, so there is no per-day
   window).
3. A retrieved reference is sent only when ``cloud_references`` is ``rights_checked`` and its
   frozen rights grant cloud transfer (``may_send_to_cloud``) and use as a model input
   (``USE_AS_EDITOR_INPUT``, the right local generation requires), outlast the call and stay
   inside the configured count and byte bounds. The rights are judged again immediately
   before every provider attempt (each queued call and each retry); a reference whose rights
   ended in the meantime stops the request. Every offered reference gets exactly one recorded
   outcome (sent or withheld, with its hash) in the delivery lineage, also on failure.
4. The prompt must stay consistent with the images the model sees: a prompt that names an
   image index beyond the images actually sent, or any index while a reference was withheld,
   is refused (indexes would point at the wrong picture).

The caller owns prompt composition (enhancement, roster text); this module sends the final
text after the ordered image blocks. The credential is loaded only through the project
``SecretLoader`` and is never logged or placed in an error.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Literal, cast

from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from httpx import NetworkError, TimeoutException

from image_correction.call_limits import admits, ledger_ceiling
from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallAlreadyReservedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallReservation,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import (
    gemini_retry_at,
    pinned_gemini_client_from_options,
    wait_for_gemini_retry,
)
from image_correction.gemini_editor import (
    _NEXTGEN_ZERO_RETRY_ATTEMPTS,
    GEMINI_RUNTIME_REVISION,
    GeminiClientCleanupError,
    GeminiClientFactory,
    _close_client,
    _field,
    _gemini_api_failure_reason,
    _GeminiClient,
    _is_safe_retry_status,
    _iter_image_blocks,
    _response_has_error,
    _safe_provider_response_id,
)
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_reviewed_gemini_model,
)
from image_correction.generation_registry import GeminiGeneratorSettings
from image_correction.image_headers import read_encoded_image_header
from image_correction.knowledge_auto_bundles import AutoBundleRights, may_send_to_cloud
from image_correction.reference_dispatch import observe_generation_dispatch
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.references import RightsAction, RightsDecision, RightsPolicy
from image_correction.resources import wait_non_abandonable_task
from image_correction.secrets import SecretLoader, SecretLoadError
from image_correction.wait_limits import bounded_offset, bounded_wait

# Artifact-bound identity of the hosted provider in delivery lineage (the editor's identity).
GEMINI_GENERATOR_PROVIDER_ID: Literal["gemini"] = "gemini"
# Protocol-bound: the only image media type the Interactions image response format offers
# (``ImageResponseFormatMimeType`` in google-genai 2.23.0).
GEMINI_OUTPUT_MIME_TYPE: Literal["image/jpeg"] = "image/jpeg"
# Protocol-bound: grammar of the caller's job id, which seeds the idempotent ledger keys.
_JOB_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}")
_REFERENCE_ID_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,256}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
_REFERENCE_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})


def gemini_generator_revision(settings: GeminiGeneratorSettings) -> str:
    """The hosted revision the reviewed table (artifact-bound) records for the configured model.

    Raises ``ValueError`` for a model the table does not list or that is not an image model
    (the generator is approved for image models only); approval by ``gemini.approved_models`` is
    enforced on the runtime settings.
    """

    reviewed = GEMINI_REVIEWED_MODELS.get(settings.model)
    if reviewed is None:
        raise ValueError(f"Gemini generator model {settings.model!r} is not a reviewed model")
    if reviewed.kind is not GeminiModelKind.IMAGE:
        raise ValueError(f"Gemini generator model {settings.model!r} is not an image model")
    return reviewed.hosted_revision


def gemini_generator_identity(settings: GeminiGeneratorSettings) -> dict[str, str]:
    """The delivery identity of a configured Gemini generator (no client or ledger needed)."""

    return {
        "provider_id": GEMINI_GENERATOR_PROVIDER_ID,
        "model": settings.model,
        "model_revision": gemini_generator_revision(settings),
        "runtime_revision": GEMINI_RUNTIME_REVISION,
    }


class GeminiGeneratorError(RuntimeError):
    """A fixed, payload-free refusal or failure of the Gemini generator.

    ``reason`` is a fixed code (never provider text). ``status`` is ``refused`` only when no
    provider request was started and ``failed`` once any request was. ``record`` (set when
    slots were reserved) holds counts, reference hashes and rights ids only, so a failed
    request still names every reference that left the machine.
    """

    def __init__(
        self,
        reason: str,
        *,
        status: Literal["refused", "failed"] = "refused",
        record: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason, self.status, self.record = reason, status, record


def cloud_rights_withhold_reason(
    rights: AutoBundleRights, *, require_retention: bool, horizon: datetime
) -> str | None:
    """Why a knowledge asset with these frozen rights may not leave for a cloud destination, or
    ``None``. The one decision for every cloud use of an asset's bytes: a retrieved reference
    and a ``reference_as_canvas`` source (decision 352) alike."""

    # Rebuild the frozen policy from the bundle's grants so the one shared decision
    # function (``may_send_to_cloud``) judges it; an omitted grant stays denied.
    policy = RightsPolicy(
        policy_id=rights.policy_id,
        version_id=rights.version_id,
        permissions=dict.fromkeys(rights.granted_actions, RightsDecision.GRANTED),
        expires_at=rights.expires_at,
        cloud_retention_allowed=rights.cloud_retention_allowed,
    )
    if RightsAction.SEND_TO_CLOUD not in rights.granted_actions:
        return "cloud_rights_not_granted"
    # Transfer alone is not model-input use: the same right local generation requires.
    # ``CREATE_DERIVATIVE`` is not part of the approved set (decision 240a).
    if RightsAction.USE_AS_EDITOR_INPUT not in rights.granted_actions:
        return "model_input_rights_not_granted"
    if not may_send_to_cloud(policy, require_retention=require_retention):
        return "cloud_retention_not_granted"
    # ``AutoBundleRights`` only holds timezone-aware expiries (it refuses a naive one).
    if rights.expires_at is not None and rights.expires_at <= horizon:
        return "rights_expiring"
    return None


@dataclass(frozen=True, slots=True)
class GeminiReference:
    """One retrieved reference offered to the generator, with its frozen rights."""

    reference_id: str
    data: bytes
    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    sha256: str
    rights: AutoBundleRights

    def __post_init__(self) -> None:
        if (
            not isinstance(self.reference_id, str)
            or _REFERENCE_ID_PATTERN.fullmatch(self.reference_id) is None
            or not isinstance(self.data, bytes)
            or not self.data
            or self.media_type not in _REFERENCE_MEDIA_TYPES
            or not isinstance(self.sha256, str)
            or _SHA256_PATTERN.fullmatch(self.sha256) is None
            or hashlib.sha256(self.data).hexdigest() != self.sha256
            or not isinstance(self.rights, AutoBundleRights)
        ):
            raise GeminiGeneratorError("gemini_reference_invalid")


@dataclass(slots=True)
class GeminiProgress:
    """Live, payload-free state of one ``generate`` request, readable after ANY exit.

    A caller that passes one keeps the evidence of an exit that cannot carry a payload (a
    cancellation, a stage timeout, a shutdown): what may have left the machine (``lineage``,
    set before the slots are reserved), how many slots were reserved and dispatched, and the
    images that finished (paid and valid) before the request ended, by slot index.
    """

    lineage: dict[str, Any] | None = None
    reserved_calls: int = 0
    dispatched_calls: int = 0
    completed: dict[int, tuple[bytes, str | None]] = field(default_factory=dict)


class _ProfileAspect(Enum):
    """``generate`` without an ``aspect_ratio``: the profile ``aspect_ratio`` is sent."""

    DEFAULT = "profile"


@dataclass(slots=True)
class _Dispatch:
    """Shared state of one request's calls: the stop flag, first failure and send count."""

    stop: asyncio.Event
    progress: GeminiProgress
    lineage: dict[str, Any]
    positions: tuple[int, ...]
    failure: GeminiGeneratorError | None = None

    @property
    def dispatched(self) -> int:
        return self.progress.dispatched_calls


class GeminiGenerator:
    """Generate images with the hosted Gemini model: bounded, ledgered, no fallback."""

    def __init__(
        self,
        settings: GeminiGeneratorSettings,
        secret_loader: SecretLoader,
        call_ledger: GeminiCallLedger,
        *,
        allow_cloud: bool,
        client_factory: GeminiClientFactory | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(settings, GeminiGeneratorSettings):
            raise TypeError("settings must be GeminiGeneratorSettings")
        if not isinstance(call_ledger, GeminiCallLedger):
            raise TypeError("call_ledger must be GeminiCallLedger")
        if allow_cloud is not True:
            raise GeminiGeneratorError("cloud_not_allowed")
        if not settings.enabled:
            raise GeminiGeneratorError("generator_disabled")
        try:
            # Approval (``gemini.approved_models``) is enforced on the runtime settings.
            require_reviewed_gemini_model(
                settings.model,
                approved=GEMINI_REVIEWED_MODELS,
                kind=GeminiModelKind.IMAGE,
                what="Gemini generator model",
            )
        except ValueError as error:
            raise GeminiGeneratorError("gemini_model_unsupported") from error
        # The ledger's generation ceiling is the approved total budget; a larger ceiling
        # would let a stale ledger file outspend the configuration.
        if call_ledger.limit_for(GeminiCallRole.GENERATION) != ledger_ceiling(
            settings.max_calls_total
        ):
            raise GeminiGeneratorError("gemini_ledger_budget_mismatch")
        self._settings = settings
        self._secret_loader = secret_loader
        self._ledger = call_ledger
        self._client_factory = client_factory or cast(
            GeminiClientFactory, pinned_gemini_client_from_options
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_requests)

    def __repr__(self) -> str:
        return (
            f"GeminiGenerator(model={self._settings.model!r}, "
            f"cloud_references={self._settings.cloud_references!r}, ledger=<redacted>)"
        )

    @classmethod
    def from_resolved(
        cls,
        resolved: Any,
        *,
        generator_id: str | None = None,
        secret_loader: SecretLoader | None = None,
        client_factory: GeminiClientFactory | None = None,
    ) -> GeminiGenerator:
        """Build the registered Gemini generator; unknown, disabled or other kinds refuse."""

        from .config import ResolvedRuntimeSettings
        from .image_generation import GenerationError

        if (
            not isinstance(resolved, ResolvedRuntimeSettings)
            or resolved.settings.generation_pipeline is None
        ):
            raise GeminiGeneratorError("generation_not_configured")
        try:
            _, generator = resolved.settings.generation_pipeline.select_generator(generator_id)
        except GenerationError as error:
            raise GeminiGeneratorError(error.code) from None
        if not isinstance(generator, GeminiGeneratorSettings):
            raise GeminiGeneratorError("generator_kind_mismatch")
        planner = resolved.settings.requirement_planner
        if planner is None:
            raise GeminiGeneratorError("gemini_ledger_policy_unavailable")
        if not resolved.settings.policy.allow_cloud:
            raise GeminiGeneratorError("cloud_not_allowed")
        try:
            ledger = GeminiCallLedger(
                resolved.project_paths.root,
                generator.call_ledger_path,
                sqlite_policy=planner.sqlite_policy,
                busy_timeout_ms=planner.gemini_ledger_busy_timeout_ms,
                image_edit_limit=None,
                planner_limit=None,
                generation_limit=ledger_ceiling(generator.max_calls_total),
            )
        except GeminiBudgetExhaustedError:
            # The configured ceiling is below what the durable ledger already recorded.
            raise GeminiGeneratorError("gemini_ledger_budget_below_usage") from None
        except GeminiCallLedgerError:
            raise GeminiGeneratorError("gemini_ledger_unavailable") from None
        return cls(
            generator,
            secret_loader or SecretLoader(resolved.project_paths),
            ledger,
            allow_cloud=resolved.settings.policy.allow_cloud,
            client_factory=client_factory,
        )

    @property
    def identity(self) -> dict[str, str]:
        return gemini_generator_identity(self._settings)

    def partition_references(
        self, references: Sequence[GeminiReference]
    ) -> tuple[tuple[GeminiReference, ...], tuple[dict[str, str], ...]]:
        """Split offered references into the ones that may be sent and withheld records.

        A caller composing a roster prompt calls this first, so the prompt names only the
        images that will be sent. ``generate`` applies the same partition again.
        """

        sent: list[GeminiReference] = []
        withheld: list[dict[str, str]] = []
        horizon = self._clock() + timedelta(
            seconds=bounded_offset(self._settings.request_timeout_seconds)
        )
        for reference in references:
            reason = self._withhold_reason(reference, horizon)
            if reason is None:
                sent.append(reference)
            else:
                withheld.append(
                    {
                        "reference_id": reference.reference_id,
                        "sha256": reference.sha256,
                        "reason": reason,
                    }
                )
        return tuple(sent), tuple(withheld)

    def _withhold_reason(self, reference: GeminiReference, horizon: datetime) -> str | None:
        if self._settings.cloud_references != "rights_checked":
            return "cloud_references_forbidden"
        return cloud_rights_withhold_reason(
            reference.rights,
            require_retention=self._settings.require_cloud_retention,
            horizon=horizon,
        )

    async def generate(
        self,
        prompt: str,
        *,
        job_id: str,
        n: int = 1,
        aspect_ratio: str | _ProfileAspect | None = _ProfileAspect.DEFAULT,
        references: Sequence[GeminiReference] = (),
        progress: GeminiProgress | None = None,
        allow_partial: bool = False,
        deadline: float | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Return ``n`` independent candidates (one provider call each) or raise.

        ``aspect_ratio`` is the request's resolved wire value: the profile ``aspect_ratio``
        (also when omitted) or one of ``allowed_aspect_ratios``; any other is refused.

        The result mirrors the OpenAI Images generator delivery (``request``, ``identity``,
        ``images``, ``image_sha256s``, ``qualified``, ``quality_acceptance``,
        ``prompt_enhancement``) and adds ``cloud``: the reference lineage and call receipts.
        By default all candidates must succeed and a failed call fails the request. With
        ``allow_partial``, a request where at least one call delivered returns the finished
        slots instead (``cloud["slots"]`` are their indexes, ``cloud["failure"]`` the first
        failure). A call that has not started is never begun after a failure, and no other
        generator is ever tried. ``progress`` is filled as the request advances.
        """

        settings = self._settings
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > settings.max_prompt_characters
            or not isinstance(job_id, str)
            or _JOB_ID_PATTERN.fullmatch(job_id) is None
            or type(n) is not int
            or n < 1
            or not _is_utf8_encodable(prompt)
        ):
            raise GeminiGeneratorError("gemini_request_invalid")
        if aspect_ratio is _ProfileAspect.DEFAULT:
            aspect_ratio = settings.aspect_ratio
        if aspect_ratio != settings.aspect_ratio and aspect_ratio not in (
            settings.allowed_aspect_ratios
        ):
            raise GeminiGeneratorError("gemini_aspect_ratio_unsupported")
        if not admits(n, settings.max_calls_per_job):
            raise GeminiGeneratorError("cloud_budget_exhausted")
        offered = tuple(references)
        sent, withheld = self.partition_references(offered)
        if len(sent) > settings.max_reference_images:
            raise GeminiGeneratorError("gemini_reference_limit_exceeded")
        # Refused, never trimmed: the assumed input bound (prompt characters at the assumed
        # tokens per character plus the sent references at the assumed tokens per image) must
        # fit the model's documented input limit.
        input_bound = (
            len(prompt) * settings.max_tokens_per_character
            + len(sent) * settings.max_tokens_per_reference_image
        )
        if input_bound > settings.max_input_tokens:
            raise GeminiGeneratorError("gemini_input_tokens_exceeded")
        if (
            any(len(item.data) > settings.max_reference_image_bytes for item in sent)
            or sum(len(item.data) for item in sent) > settings.max_total_reference_bytes
        ):
            raise GeminiGeneratorError("gemini_reference_bytes_exceeded")
        indexes = prompt_image_indexes(prompt)
        if indexes and (withheld or max(indexes) > len(sent)):
            raise GeminiGeneratorError("gemini_prompt_references_mismatch")
        if sent and os.environ.get("GOOGLE_GENAI_DEBUG"):
            # The installed SDK logs the complete request body in this mode.
            raise GeminiGeneratorError("gemini_reference_logging_unsafe")
        if await self._ledger.used(GeminiCallRole.GENERATION) + n > self._ledger.limit_for(
            GeminiCallRole.GENERATION
        ):
            raise GeminiGeneratorError("cloud_budget_exhausted")
        try:
            loaded = self._secret_loader.load(settings.api_key_file)
        except SecretLoadError:
            raise GeminiGeneratorError("gemini_credential_unavailable") from None
        lineage = _lineage(settings.cloud_references, len(offered), (), withheld)
        progress = GeminiProgress() if progress is None else progress
        progress.lineage = lineage
        try:
            # Every slot is reserved before anything is sent, so exhaustion (also from a
            # concurrent job) is found while nothing has left the machine.
            reservations = await self._ledger.reserve_batch(
                GeminiCallRole.GENERATION,
                [f"gemini-generation:{job_id}:{index}" for index in range(n)],
            )
        except GeminiBudgetExhaustedError:
            raise GeminiGeneratorError("cloud_budget_exhausted") from None
        except GeminiCallAlreadyReservedError:
            raise GeminiGeneratorError("gemini_call_already_attempted") from None
        progress.reserved_calls = len(reservations)
        blocks = _input_blocks(prompt, sent)
        attached = {id(item) for item in sent}
        dispatch = _Dispatch(
            stop=asyncio.Event(),
            progress=progress,
            lineage=lineage,
            positions=tuple(index for index, item in enumerate(offered) if id(item) in attached),
        )
        try:
            results = await asyncio.gather(
                *(
                    self._one_call(
                        loaded.value,
                        blocks,
                        aspect_ratio,
                        reservation,
                        sent,
                        dispatch,
                        slot,
                        deadline,
                        cancelled,
                    )
                    for slot, reservation in enumerate(reservations)
                ),
                return_exceptions=True,
            )
        except asyncio.CancelledError as cancellation:
            # A cancellation cannot carry a payload; the note keeps the egress record.
            cancellation.add_note(
                "gemini_generation_record "
                + json.dumps(_record(lineage, len(reservations), dispatch), sort_keys=True)
            )
            raise
        failure = dispatch.failure
        if failure is None:
            for outcome in results:
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
                if isinstance(outcome, BaseException) or outcome is None:
                    failure = GeminiGeneratorError("gemini_request_failed")
                    break
        if failure is not None and not (allow_partial and progress.completed):
            raise GeminiGeneratorError(
                failure.reason,
                status="failed" if dispatch.dispatched else "refused",
                record=_record(lineage, len(reservations), dispatch),
            ) from None
        slots = tuple(sorted(progress.completed)) if failure is not None else tuple(range(n))
        calls = [progress.completed[slot] for slot in slots]
        images = tuple(image for image, _ in calls)
        digests = tuple(hashlib.sha256(image).hexdigest() for image in images)
        return {
            "request": {
                "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                "n": n,
                "model": settings.model,
                "image_size": settings.image_size,
                "aspect_ratio": aspect_ratio,
                "output_format": "jpeg",
                "job_id": job_id,
            },
            "identity": self.identity,
            "images": images,
            "image_sha256s": digests,
            "qualified": False,
            "quality_acceptance": "not_evaluated",
            "prompt_enhancement": None,
            "cloud": {
                "provider_response_ids": tuple(response_id for _, response_id in calls),
                "cloud_references": lineage,
                "slots": slots,
                "failure": None if failure is None else failure.reason,
            },
        }

    async def remaining_calls(self) -> int:
        """Read-only: how many generation calls the durable total budget still allows.

        Advisory (an admission pre-check): the atomic reservation in ``generate`` stays the
        authority, so a concurrent job may still take the slots between this read and it.
        """

        return max(
            0,
            self._ledger.limit_for(GeminiCallRole.GENERATION)
            - await self._ledger.used(GeminiCallRole.GENERATION),
        )

    def _rights_live(self, sent: Sequence[GeminiReference]) -> bool:
        """Judge the frozen rights again at the moment of a send (clock-based expiry)."""

        horizon = self._clock() + timedelta(
            seconds=bounded_offset(self._settings.request_timeout_seconds)
        )
        return all(self._withhold_reason(item, horizon) is None for item in sent)

    async def _one_call(
        self,
        api_key: str,
        blocks: list[dict[str, Any]],
        aspect_ratio: str | None,
        reservation: GeminiCallReservation,
        sent: Sequence[GeminiReference],
        dispatch: _Dispatch,
        slot: int,
        deadline: float | None,
        cancelled: Callable[[], bool] | None,
    ) -> tuple[bytes, str | None] | None:
        """One reserved logical call: claim, dispatch, settle (never twice).

        Returns ``None`` when an earlier failure stopped the request before this call started.
        """

        settings = self._settings
        async with self._semaphore:
            loop = asyncio.get_running_loop()
            if deadline is None:
                deadline = loop.time() + bounded_wait(settings.request_timeout_seconds)
            claimed = False
            dispatched = False
            outcome = "failed"
            try:
                for attempt_index in range(settings.max_transport_attempts):
                    if dispatch.stop.is_set():
                        return None
                    if cancelled is not None and cancelled():
                        raise asyncio.CancelledError
                    if sent and not self._rights_live(sent):
                        raise GeminiGeneratorError("gemini_reference_rights_expired")
                    expiry_reason = "gemini_rate_limited" if attempt_index else "generation_timeout"
                    if loop.time() >= deadline:
                        raise GeminiGeneratorError(expiry_reason)
                    got = await self._ledger.claim_transport_attempt(
                        reservation, max_attempts=settings.max_transport_attempts
                    )
                    if not got:
                        raise GeminiGeneratorError("gemini_call_already_attempted")
                    claimed = True
                    client: _GeminiClient | None = None
                    retry_at = None
                    try:
                        client = self._client_factory(
                            api_key=api_key,
                            http_options=types.HttpOptions(
                                # SDK-internal retries stay off; retries are ledgered here.
                                retry_options=types.HttpRetryOptions(
                                    attempts=_NEXTGEN_ZERO_RETRY_ATTEMPTS
                                ),
                                client_args={
                                    "follow_redirects": False,
                                    "trust_env": settings.trust_env,
                                },
                                async_client_args={
                                    "follow_redirects": False,
                                    "trust_env": settings.trust_env,
                                },
                            ),
                        )
                        # The claim may have suspended. Check live authority at the SDK boundary.
                        if dispatch.stop.is_set():
                            return None
                        task = asyncio.current_task()
                        if (task is not None and task.cancelling()) or (
                            cancelled is not None and cancelled()
                        ):
                            raise asyncio.CancelledError
                        if sent and not self._rights_live(sent):
                            raise GeminiGeneratorError("gemini_reference_rights_expired")
                        remaining = min(settings.request_timeout_seconds, deadline - loop.time())
                        if remaining <= 0:
                            raise GeminiGeneratorError(expiry_reason)
                        try:
                            async with asyncio.timeout(bounded_wait(remaining)):
                                response = await client.aio.interactions.create(
                                    **self._interaction_arguments(blocks, aspect_ratio, remaining)
                                )
                        finally:
                            if not dispatched:
                                dispatched = True
                                dispatch.progress.dispatched_calls += 1
                                dispatch.lineage["sent"] = _sent_lineage(sent)
                            observe_generation_dispatch(dispatch.positions)
                        image, response_id = self._parse_response(response)
                        outcome = "completed"
                        # Kept at once: a cancelled request must not lose a paid image.
                        dispatch.progress.completed[slot] = (image, response_id)
                        return image, response_id
                    except (genai_errors.APIError, nextgen_errors.APIError) as error:
                        reason = _gemini_api_failure_reason(error)
                        final = attempt_index + 1 >= settings.max_transport_attempts
                        if not final and _is_safe_retry_status(error):
                            retry_at = gemini_retry_at(error)
                        if retry_at is None:
                            outcome = (
                                "timed_out" if reason == "gemini_timeout_ambiguous" else "failed"
                            )
                            raise GeminiGeneratorError(reason, status="failed") from None
                    finally:
                        if client is not None:
                            await _close_client(client)
                    if retry_at is not None and retry_at < deadline and not dispatch.stop.is_set():
                        await self._ledger.require_transport_retry_budget(reservation.role)
                    if not await wait_for_gemini_retry(retry_at, deadline, stop=dispatch.stop):
                        if dispatch.stop.is_set():
                            return None
                        raise GeminiGeneratorError("gemini_rate_limited", status="failed")
                    if not await self._ledger.mark_retryable_failure(reservation, "rate_limited"):
                        raise GeminiGeneratorError("gemini_rate_limited", status="failed")
                raise GeminiGeneratorError("gemini_request_failed", status="failed")
            except GeminiGeneratorError as stopped:
                self._fail(dispatch, stopped)
                raise
            except GeminiClientCleanupError:
                cleanup = GeminiGeneratorError("gemini_client_cleanup_unverified", status="failed")
                self._fail(dispatch, cleanup)
                raise cleanup from None
            except (TimeoutError, TimeoutException):
                outcome = "timed_out"
                timeout = GeminiGeneratorError("gemini_timeout_ambiguous", status="failed")
                self._fail(dispatch, timeout)
                raise timeout from None
            except NetworkError:
                network = GeminiGeneratorError("gemini_connection_failed", status="failed")
                self._fail(dispatch, network)
                raise network from None
            except asyncio.CancelledError:
                outcome = "cancelled"
                dispatch.stop.set()
                raise
            finally:
                if claimed:
                    settlement = asyncio.create_task(self._ledger.settle(reservation, outcome))
                    await wait_non_abandonable_task(settlement)

    @staticmethod
    def _fail(dispatch: _Dispatch, error: GeminiGeneratorError) -> None:
        """Record the first failure and stop every call that has not started."""

        if dispatch.failure is None:
            dispatch.failure = error
        dispatch.stop.set()

    def _interaction_arguments(
        self, blocks: list[dict[str, Any]], aspect_ratio: str | None, timeout: float
    ) -> dict[str, Any]:
        """Keyword arguments of ``client.aio.interactions.create`` (google-genai 2.23.0)."""

        settings = self._settings
        image_format: dict[str, Any] = {
            "type": "image",
            "image_size": settings.image_size,
            "mime_type": GEMINI_OUTPUT_MIME_TYPE,
        }
        if aspect_ratio is not None:
            image_format["aspect_ratio"] = aspect_ratio
        return {
            "model": settings.model,
            "input": blocks,
            "response_format": image_format,
            "generation_config": {"thinking_level": settings.thinking_level},
            "background": False,
            "store": False,
            "stream": False,
            "timeout": bounded_wait(timeout),
        }

    def _parse_response(self, response: object) -> tuple[bytes, str | None]:
        status = _field(response, "status")
        if status != "completed" or _response_has_error(response):
            blocked = status in {"budget_exceeded", "requires_action", "failed"} or (
                _response_has_error(response)
            )
            raise GeminiGeneratorError(
                "gemini_provider_blocked" if blocked else "gemini_interaction_incomplete",
                status="failed",
            )
        image_blocks = _iter_image_blocks(response)
        if len(image_blocks) != 1:
            raise GeminiGeneratorError(
                "gemini_image_missing" if not image_blocks else "gemini_multiple_images",
                status="failed",
            )
        block = image_blocks[0]
        encoded = _field(block, "data")
        if _field(block, "uri") is not None:
            raise GeminiGeneratorError("gemini_inline_image_required", status="failed")
        if _field(block, "mime_type") != GEMINI_OUTPUT_MIME_TYPE:
            raise GeminiGeneratorError("gemini_image_mime_invalid", status="failed")
        if not isinstance(encoded, str) or not encoded:
            raise GeminiGeneratorError("gemini_image_data_invalid", status="failed")
        if len(encoded) > 4 * ((self._settings.max_candidate_bytes + 2) // 3):
            raise GeminiGeneratorError("gemini_image_size_invalid", status="failed")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise GeminiGeneratorError("gemini_image_data_invalid", status="failed") from None
        if not data or len(data) > self._settings.max_candidate_bytes:
            raise GeminiGeneratorError("gemini_image_size_invalid", status="failed")
        try:
            header = read_encoded_image_header(
                data, max_image_pixels=self._settings.max_output_pixels
            )
        except ValueError:
            raise GeminiGeneratorError("gemini_image_decode_invalid", status="failed") from None
        if header.media_type != GEMINI_OUTPUT_MIME_TYPE:
            raise GeminiGeneratorError("gemini_image_mime_invalid", status="failed")
        return data, _safe_provider_response_id(response)


def _input_blocks(prompt: str, references: Sequence[GeminiReference]) -> list[dict[str, Any]]:
    """Ordered inline image blocks, then the final text (the editor's block shapes)."""

    blocks: list[dict[str, Any]] = [
        {
            "type": "image",
            "data": base64.b64encode(item.data).decode("ascii"),
            "mime_type": item.media_type,
        }
        for item in references
    ]
    blocks.append({"type": "text", "text": prompt})
    return blocks


def _is_utf8_encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _lineage(
    policy: str,
    offered: int,
    sent: Sequence[GeminiReference],
    withheld: Sequence[dict[str, str]],
) -> dict[str, Any]:
    """Hashes, ids and counts only: which offered references were sent or withheld."""

    return {
        "policy": policy,
        "offered": offered,
        "sent": _sent_lineage(sent),
        "withheld": tuple(withheld),
    }


def _sent_lineage(sent: Sequence[GeminiReference]) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "reference_id": item.reference_id,
            "sha256": item.sha256,
            "media_type": item.media_type,
            "byte_count": len(item.data),
            "rights_policy_id": item.rights.policy_id,
            "rights_version_id": item.rights.version_id,
            "rights_payload_sha256": item.rights.payload_sha256,
        }
        for item in sent
    )


def _record(lineage: dict[str, Any], reserved: int, dispatch: _Dispatch) -> dict[str, Any]:
    """Egress record of a request that did not deliver: payload-free, hashes and counts."""

    return {
        "cloud_references": lineage,
        "reserved_calls": reserved,
        "dispatched_calls": dispatch.dispatched,
    }
