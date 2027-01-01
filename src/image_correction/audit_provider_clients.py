"""Claude and Gemini clients with the audit service's ``request_validated`` shape (decision 555).

``QwenAuditService`` holds every audit feature (observation and edit calls, placement planning,
counted removal, region re-plan, editor-placed ADD) and talks to its client only through
``request_validated``. These adapters let a Claude or Gemini deployment sit behind that same seam,
so each feature works with every provider by construction rather than by a copy of the logic.

Each adapter spends exactly one counted provider call per ``request_validated`` and never repairs
(the cloud ledgers count every call; a repair would be a second row). The ledger row is the
provider's own (Claude role ``audit``, Gemini stage ``audit``), so budgets are profile values. The
adapter returns an ``OwnedRawResponse`` that carries what the v2 receipt binds: provider, request
digest, hashed ledger call id, prompt revision, whether the answering model was verified and
the actual provider's ordered image-transfer records when available.

The service calls from a worker thread, so a call runs its coroutine with ``asyncio.run`` (the
precedent of the Claude visual and Gemini correction transports); ``close`` cancels the running task
from any thread.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, Literal
from uuid import uuid4

from PIL import Image

from image_correction.audit_receipt import (
    AUDIT_UNSUPPORTED,
    STAGE_COUNT_SELECTION,
    STAGE_EDIT_PROPOSALS,
    STAGE_FULL_AUDIT,
    STAGE_OBSERVATIONS,
    STAGE_PLACEMENT,
    AuditReceiptError,
    LiveGeneratedSource,
    bind_image_transfers,
)
from image_correction.audit_reply_failure import (
    AuditReplyClassification,
    classify_audit_reply_error,
)
from image_correction.concept_selection_schema import REPLY_PROVIDER_CODES
from image_correction.gemini_vlm_settings import GEMINI_AUDIT_STAGE, GEMINI_READER_STAGE
from image_correction.image_headers import read_image_orientation
from image_correction.image_transfer import (
    MAX_SOURCE_READ_BYTES,
    SentPicture,
    oriented_size,
    transfer_is_proven,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import (
    LocalImageAttachment,
    OwnedRawResponse,
    QwenClientError,
    QwenValidatedResult,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.safe_artifact_io import read_at_most
from image_correction.user_supplied_references import (
    USER_REFERENCE_ID_PREFIX,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    user_reference_id,
)
from image_correction.vlm_prompts import RenderedVlmPrompt
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI

if TYPE_CHECKING:
    from image_correction.claude_capabilities import ClaudePreDispatchError
    from image_correction.claude_client import ClaudeStageClient
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.gemini_vlm_provider import GeminiVlmProvider
    from image_correction.openai_vlm_provider import OpenAIVlmProvider, StageImage
    from image_correction.vlm_providers import ProviderImage

# Protocol-bound: the call kind of an independent reader's judge call (``reader_judges``); it is
# a counted row of the provider's own ``reader`` role or stage (decision 589), never of the audit's.
READER_CALL_KIND: Final = "reader_judgement"
# Protocol-bound: the call kinds of the audit adapter (the receipt's stage vocabulary).
AUDIT_CALL_KINDS: Final = frozenset(
    {
        STAGE_FULL_AUDIT,
        STAGE_OBSERVATIONS,
        STAGE_EDIT_PROPOSALS,
        STAGE_PLACEMENT,
        STAGE_COUNT_SELECTION,
    }
)
# Protocol-bound: the ledger role (Claude) or stage (Gemini) an adapter books under, and the call
# kinds it accepts: the audit adapter never books a reader call and the reader adapter never books
# an audit call, so each window counts only its own.
AUDIT_ROLE: Final = "audit"
READER_ROLE: Final = "reader"
_KINDS_BY_ROLE: Final[Mapping[str, frozenset[str]]] = {
    AUDIT_ROLE: AUDIT_CALL_KINDS,
    READER_ROLE: frozenset({READER_CALL_KIND}),
}
# Protocol-bound: the Gemini ledger call-id prefixes (``[A-Za-z0-9._-]{1,64}``).
GEMINI_AUDIT_CALL_PREFIX: Final = "gemini-audit"
GEMINI_READER_CALL_PREFIX: Final = "gemini-reader"
# Protocol-bound: the escalation codes meaning "the ledger refused before reserving".
_BUDGET_REFUSALS: Final = frozenset(
    {
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    }
)
# Protocol-bound: the provider reply-failure causes a cloud call can name (the route-A capture
# vocabulary, ``model_mismatch`` has its own code); each ends the call as ``audit_reply_<cause>``.
_REPLY_FAILURE_CAUSES: Final = frozenset(REPLY_PROVIDER_CODES) - {"model_mismatch"}
_MEDIA_TYPES: Final = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_CANCELLED = "audit_cancelled"
# Protocol-bound: the refusal of a generated SOURCE without a proof that is true now.
SOURCE_PROVENANCE_REQUIRED: Final = "audit_source_provenance_required"


@dataclass(frozen=True, slots=True, repr=False)
class _AuditImage:
    label: str
    image_id: str
    media_type: str
    width: int
    height: int
    sha256: str
    data: bytes


@dataclass(slots=True)
class _Holder:
    """What the wrapped validator saw, because the provider layers keep neither."""

    value: Any = None
    error: BaseException | None = None
    accepted: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class _Answer:
    content: str
    sha256: str
    identity_verified: bool
    # The id of the provider ledger's row (the receipt binds its digest, not the adapter's id).
    ledger_call_id: str
    image_transfers: tuple[Mapping[str, Any], ...] = ()
    request_sha256: str | None = None
    # Measured from the outgoing request: what the records above are checked against.
    sent_pictures: tuple[SentPicture, ...] = ()


class _RejectedError(Exception):
    """A call that ended without a validated reply (``text`` is the reply when one was read).

    ``image_transfers`` holds the pictures the refused call sent, or nothing when the provider
    does not report them. ``request_sha256`` is the digest of the request it sent, if known.
    ``sent_pictures`` was measured from that request.
    """

    def __init__(
        self,
        code: str,
        text: str,
        ledger_call_id: str,
        image_transfers: tuple[Mapping[str, Any], ...] = (),
        request_sha256: str | None = None,
        sent_pictures: tuple[SentPicture, ...] = (),
    ) -> None:
        super().__init__(code)
        self.code = code
        self.text = text
        self.ledger_call_id = ledger_call_id
        self.image_transfers = image_transfers
        self.request_sha256 = request_sha256
        self.sent_pictures = sent_pictures


def _thaw(node: object) -> Any:
    if isinstance(node, Mapping):
        return {key: _thaw(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_thaw(item) for item in node]
    return node


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _error(
    code: str,
    *,
    raw: Sequence[OwnedRawResponse] = (),
    validation: AuditReplyClassification | None = None,
) -> QwenClientError:
    return QwenClientError(
        code, "The cloud audit call failed.", raw_responses=raw, validation=validation
    )


class _CloudAuditClient:
    """Shared flow: images, request digest, ledger call id, one counted call, owned reply."""

    provider_id: str

    def __init__(self, paths: ProjectPaths, model_id: str, role: str) -> None:
        if role not in _KINDS_BY_ROLE:
            raise ValueError("a cloud audit client books the audit or the reader role")
        self._paths = paths
        self._model_id = model_id
        self._role = role
        self._lock = Lock()
        self._closed = False
        self._active: tuple[asyncio.AbstractEventLoop, asyncio.Task[Any]] | None = None

    # -- provider specifics ---------------------------------------------------------------------

    async def _call(
        self,
        *,
        kind: str,
        call_id: str,
        prompt_revision: str,
        prompt: RenderedVlmPrompt,
        schema: Mapping[str, Any],
        images: tuple[_AuditImage, ...],
        checked: Callable[[Mapping[str, Any]], Any],
        job_id: str,
        original_prompt_sha256: str | None,
        allow_cloud: bool,
        timeout_seconds: float | None,
    ) -> _Answer:
        raise NotImplementedError

    # -- the seam the audit service calls -------------------------------------------------------

    def request_validated(
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[Any],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], Any],
        expected_schema: Mapping[str, Any],
        call_kind: str,
        original_prompt_sha256: str | None = None,
        allow_cloud: bool = False,
        user_reference_cloud_sha256s: tuple[str, ...] = (),
        repair_renderer: object = None,
        extra_call_budget: int | None = None,
        timeout_seconds: float | None = None,
    ) -> QwenValidatedResult[Any]:
        """One counted provider call; ``repair_renderer`` and ``extra_call_budget`` are accepted
        for the seam's shape and unused: a cloud audit never repairs, so it spends no extra call.

        Safety-bound: ``allow_cloud`` is the request policy's value and defaults to refusing, so a
        caller that never states it (the placement transport of the auto-reference stage) sends
        nothing to a third party."""

        if allow_cloud is not True:
            raise _error("audit_cloud_not_allowed")
        if call_kind not in _KINDS_BY_ROLE[self._role]:
            raise _error("audit_call_kind_invalid")
        if (
            any(not isinstance(item, LocalImageAttachment) for item in images)
            or tuple(item.manifest for item in images) != prompt.images
        ):
            raise _error("audit_image_manifest_mismatch")
        user_digests = []
        for attachment in images:
            manifest = attachment.manifest
            if manifest.image_id.startswith(USER_REFERENCE_ID_PREFIX) or manifest.label.startswith(
                f"REFERENCE:{USER_REFERENCE_ID_PREFIX}"
            ):
                reference_id = user_reference_id(manifest.sha256)
                if (
                    manifest.image_id != f"{reference_id}-image"
                    or manifest.label != f"REFERENCE:{reference_id}"
                ):
                    raise _error("audit_image_manifest_mismatch")
                user_digests.append(manifest.sha256)
        if tuple(user_digests) != user_reference_cloud_sha256s:
            raise _error(USER_REFERENCES_CLOUD_NOT_ALLOWED)
        loaded = self._load_images(images)
        holder = _Holder()

        def checked(payload: Mapping[str, Any]) -> Any:
            try:
                holder.value = validator(payload)
            except Exception as error:
                holder.error = error
                raise ValueError("audit reply refused") from None
            holder.accepted = True
            return holder.value

        schema = _thaw(expected_schema)
        revision = _prompt_revision(call_kind, prompt)
        request_sha256 = hashlib.sha256(
            _canonical(
                {
                    "provider": self.provider_id,
                    "model": self._model_id,
                    "kind": call_kind,
                    "revision": revision,
                    "system": prompt.system_text,
                    "user": prompt.user_text,
                    "schema": schema,
                    "images": [[item.label, item.image_id, item.sha256] for item in loaded],
                }
            )
        ).hexdigest()
        # The ledger row is unique per call: a repeated audit of one request is a new paid call.
        call_id = (
            f"audit-{self.provider_id}:{hashlib.sha256(owner_run_id.encode()).hexdigest()[:32]}:"
            f"{call_kind.replace('_', '-')}-{uuid4().hex}"
        )
        try:
            answer = asyncio.run(
                self._guarded(
                    kind=call_kind,
                    call_id=call_id,
                    prompt_revision=revision,
                    prompt=prompt,
                    schema=schema,
                    images=loaded,
                    checked=checked,
                    job_id=owner_run_id,
                    original_prompt_sha256=original_prompt_sha256,
                    allow_cloud=allow_cloud,
                    timeout_seconds=timeout_seconds,
                )
            )
        except _RejectedError as rejected:
            if (
                holder.accepted
                and call_kind == STAGE_PLACEMENT
                and self.provider_id == PROVIDER_CLAUDE
            ):
                raise _error(rejected.code) from None
            raw = self._owned(
                rejected.text,
                kind=call_kind,
                owner=owner_run_id,
                call_id=rejected.ledger_call_id,
                request_sha256=rejected.request_sha256 or request_sha256,
                revision=revision,
                identity_verified=True,
                # An accepted reply that still failed (its ledger row did not settle) is no
                # refused reply, so nothing may complete a receipt with it.
                image_transfers=(
                    ()
                    if holder.accepted
                    else _proven_transfers(loaded, rejected.sent_pictures, rejected.image_transfers)
                ),
            )
            classification = (
                classify_audit_reply_error(holder.error) if holder.error is not None else None
            )
            if rejected.code == "response_validation_failed" and classification is None:
                classification = AuditReplyClassification(
                    "json_structure", ("root",), ("reply_not_json_object",)
                )
            raise _error(
                rejected.code, raw=(raw,) if raw is not None else (), validation=classification
            ) from None
        except asyncio.CancelledError:
            raise _error(_CANCELLED) from None
        if not holder.accepted:
            raise _error("audit_internal_error")
        raw = self._owned(
            answer.content,
            kind=call_kind,
            owner=owner_run_id,
            call_id=answer.ledger_call_id,
            request_sha256=answer.request_sha256 or request_sha256,
            revision=revision,
            identity_verified=answer.identity_verified,
            image_transfers=_proven_transfers(loaded, answer.sent_pictures, answer.image_transfers),
        )
        if raw is None or answer.sha256 != raw.sha256:
            raise _error("audit_reply_unstorable")
        return QwenValidatedResult(holder.value, (raw,), False)

    def close(self) -> None:
        """Cancel the running call (if any) from any thread; later calls are refused."""

        with self._lock:
            self._closed = True
            if self._active is not None:
                loop, task = self._active
                loop.call_soon_threadsafe(task.cancel)

    # -- internals ------------------------------------------------------------------------------

    async def _guarded(self, *, kind: str, **arguments: Any) -> _Answer:
        task = asyncio.current_task()
        assert task is not None
        with self._lock:
            if self._closed:
                raise _error(_CANCELLED)
            self._active = (asyncio.get_running_loop(), task)
        rejected_placement = False
        try:
            return await self._call(kind=kind, **arguments)
        except _RejectedError:
            rejected_placement = kind == STAGE_PLACEMENT and self.provider_id == PROVIDER_CLAUDE
            raise
        finally:
            with self._lock:
                self._active = None
                # A close can win before its queued task cancellation is delivered. Check
                # it at the release boundary so only a still-owned proof can reach review.
                if rejected_placement and self._closed:
                    raise _error(_CANCELLED) from None

    def _load_images(self, attachments: Sequence[Any]) -> tuple[_AuditImage, ...]:
        result: list[_AuditImage] = []
        for attachment in attachments:
            if not isinstance(attachment, LocalImageAttachment):
                raise _error("audit_image_unsupported")
            try:
                path = self._paths.resolve(attachment.path, approved_directories={"runs"})
                with path.open("rb") as stream:
                    data = read_at_most(stream, MAX_SOURCE_READ_BYTES + 1)
                if len(data) > MAX_SOURCE_READ_BYTES:
                    raise ValueError("audit image exceeds its bound")
                with Image.open(io.BytesIO(data)) as opened:
                    media_type = _MEDIA_TYPES.get(opened.format or "")
                    # The manifest declares the displayed size, and the fit sends that frame.
                    displayed = oriented_size(opened.size, read_image_orientation(data, opened))
                if media_type is None:
                    raise ValueError("audit image media type is unsupported")
                manifest = attachment.manifest
                if hashlib.sha256(data).hexdigest() != manifest.sha256:
                    raise ValueError("audit image does not match its manifest")
                if displayed != (manifest.width, manifest.height):
                    raise ValueError("audit image dimensions do not match its manifest")
            except (OSError, ValueError):
                raise _error("audit_image_unreadable") from None
            result.append(
                _AuditImage(
                    manifest.label,
                    manifest.image_id,
                    media_type,
                    manifest.width,
                    manifest.height,
                    manifest.sha256,
                    data,
                )
            )
        return tuple(result)

    def _owned(
        self,
        text: str | None,
        *,
        kind: str,
        owner: str,
        call_id: str,
        request_sha256: str,
        revision: str,
        identity_verified: bool,
        image_transfers: tuple[Mapping[str, Any], ...] = (),
    ) -> OwnedRawResponse | None:
        """The owned reply, or ``None`` when there is no text or it cannot be stored as UTF-8."""

        if text is None:
            return None
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            return None
        return OwnedRawResponse(
            owner_run_id=owner,
            stage=kind,
            content=text,
            sha256=hashlib.sha256(encoded).hexdigest(),
            utf8_bytes=len(encoded),
            response_id=None,
            model=self._model_id,
            finish_reason="stop",
            model_identity=self._model_id,
            provider_id=self.provider_id,
            request_sha256=request_sha256,
            call_id_sha256=hashlib.sha256(call_id.encode()).hexdigest(),
            prompt_revision=revision,
            identity_verified=identity_verified,
            image_transfers=image_transfers,
        )


def _proven_transfers(
    images: Sequence[_AuditImage],
    sent: tuple[SentPicture, ...],
    transfers: tuple[Mapping[str, Any], ...],
) -> tuple[Mapping[str, Any], ...]:
    """The call's picture records, or none when one differs from its original or the sent picture.

    Without records the reply proves no picture, so the audit that needs them is refused.
    """

    if not len(images) == len(sent) == len(transfers):
        return ()
    proven = all(
        transfer_is_proven(image.data, picture, transfer)
        for image, picture, transfer in zip(images, sent, transfers, strict=True)
    )
    return transfers if proven else ()


_PROTOCOL_REVISION = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def _inline_protocol_revision(user_text: str) -> str | None:
    """The ``protocol_revision`` an inline observation, edit or placement prompt states, if any.

    Those prompts are built in code, not from a template file, and name their revision in the
    user payload (OBSERVATION_AUDIT_OBSERVE_V02, ...); the receipt records it beside the stage.
    """

    try:
        payload = loads_bounded(user_text, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:  # includes the depth and encoding refusals
        return None
    value = payload.get("protocol_revision") if isinstance(payload, dict) else None
    if isinstance(value, str) and _PROTOCOL_REVISION.fullmatch(value):
        return value
    return None


def _prompt_revision(kind: str, prompt: RenderedVlmPrompt) -> str:
    """``<kind>:<template id>.<revision>:<system digest>``, inside both providers' id grammar."""

    template = prompt.templates[0] if prompt.templates else None
    name = "inline" if template is None else f"{template.prompt_id}.{template.revision}"
    if template is None:
        name = _inline_protocol_revision(prompt.user_text) or name
    system = hashlib.sha256(prompt.system_text.encode("utf-8", errors="replace")).hexdigest()[:16]
    return f"{kind}:{name}:{system}"


def _reply_failure_code(code: str | None) -> str | None:
    """``audit_reply_<code>`` for a closed provider reply-failure cause, else ``None``."""

    return f"audit_reply_{code}" if code in _REPLY_FAILURE_CAUSES else None


def _budget_or(error: PlannerProviderError, default: str) -> str:
    if error.escalation_failure_code in _BUDGET_REFUSALS:
        return "audit_budget_exhausted"
    return {
        PlannerAttemptOutcome.DEADLINE_EXCEEDED: "audit_deadline_exceeded",
        PlannerAttemptOutcome.SAFETY_BLOCKED: "audit_safety_blocked",
    }.get(error.outcome, default)


# Protocol-bound: the pre-dispatch refusal codes (``ClaudeRefusalCode``) that name a registered
# call slot the window did not grant or has already spent.
_SLOT_REFUSALS: Final = frozenset({"named_edit_slot_refused", "named_edit_slot_already_reserved"})
# Protocol-bound: the pre-dispatch stages (``ClaudeRefusalStage``) at which the ledger refused.
_LEDGER_REFUSAL_STAGES: Final = frozenset({"ledger_reservation", "ledger_dispatch"})


def _pre_dispatch_code(refused: ClaudePreDispatchError) -> str:
    """The closed audit code of a local refusal made before the call was sent."""

    if refused.refusal_code in _SLOT_REFUSALS:
        return "audit_slot_refused"
    if refused.stage in _LEDGER_REFUSAL_STAGES:
        return "audit_ledger_refused"
    return "audit_setup_refused"


class ClaudeAuditClient(_CloudAuditClient):
    """Claude role ``audit`` (or ``reader``) behind the seam; the call is counted in the Claude
    ledger under that role."""

    provider_id = PROVIDER_CLAUDE

    def __init__(
        self,
        paths: ProjectPaths,
        stage_client: ClaudeStageClient,
        role: Literal["audit", "reader"] = "audit",
    ) -> None:
        super().__init__(paths, stage_client.settings.model_id, role)
        self._stage = stage_client
        self._booked: Literal["audit", "reader"] = role

    async def _call(
        self,
        *,
        kind: str,
        call_id: str,
        prompt_revision: str,
        prompt: RenderedVlmPrompt,
        schema: Mapping[str, Any],
        images: tuple[_AuditImage, ...],
        checked: Callable[[Mapping[str, Any]], Any],
        job_id: str,
        original_prompt_sha256: str | None,
        allow_cloud: bool,
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.claude_call_ledger import (
            ClaudeBudgetExhaustedError,
            ClaudeLedgerError,
            ClaudeNamedEditSlotReservedError,
        )
        from image_correction.claude_capabilities import ClaudePreDispatchError, ClaudeSetupError
        from image_correction.claude_client import (
            ClaudeImage,
            ClaudePlacementRequest,
            ClaudeRejectedPlacementError,
            ClaudeStageRequest,
        )
        from image_correction.route_a_reply_capture import capturing

        try:
            request_type = ClaudePlacementRequest if kind == STAGE_PLACEMENT else ClaudeStageRequest
            request = request_type(
                self._booked,
                call_id,
                _claude_revision(prompt_revision),
                prompt.system_text,
                prompt.user_text,
                schema,
                tuple(
                    ClaudeImage(
                        item.label,
                        item.image_id,
                        item.media_type,
                        item.width,
                        item.height,
                        item.sha256,
                        item.data,
                    )
                    for item in images
                ),
            )
        except ClaudeSetupError:
            raise _error("audit_setup_refused") from None
        remaining = getattr(self._stage.settings, "request_timeout_seconds", None)
        if timeout_seconds is not None:
            remaining = timeout_seconds if remaining is None else min(remaining, timeout_seconds)
        deadline = None if remaining is None else time.monotonic() + remaining
        with capturing() as seen:
            try:
                completion = await self._stage.complete(request, checked, deadline=deadline)
            except PlannerProviderError as error:
                if seen.code == "model_mismatch":
                    raise _error("model_mismatch") from None
                if (
                    error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                    and seen.text is not None
                ):
                    if isinstance(request, ClaudePlacementRequest):
                        if (
                            not isinstance(error, ClaudeRejectedPlacementError)
                            or error.proof_owner is not request.proof_owner
                        ):
                            raise _error("response_validation_failed") from None
                        transfers = _claude_transfers(error.image_manifests)
                        try:
                            digest = hashlib.sha256(seen.text.encode()).hexdigest()
                            proven = bind_image_transfers(prompt.images, transfers)
                        except (AuditReceiptError, UnicodeEncodeError):
                            raise _error("response_validation_failed") from None
                        if (
                            digest != error.response_sha256
                            or not proven
                            or any(
                                item.original_bytes != len(image.data)
                                for item, image in zip(proven, images, strict=True)
                            )
                        ):
                            raise _error("response_validation_failed") from None
                        raise _RejectedError(
                            "response_validation_failed",
                            seen.text,
                            error.call_id,
                            transfers,
                            error.request_sha256,
                            seen.sent_pictures,
                        ) from None
                    # A readable reply the validator refused: keep it as the call's evidence.
                    raise _RejectedError("response_validation_failed", seen.text, call_id) from None
                reply_failure = _reply_failure_code(seen.code)
                if reply_failure is not None:
                    raise _error(reply_failure) from None
                raise _error(_budget_or(error, "audit_provider_failure")) from None
            except ClaudePreDispatchError as refused:
                raise _error(_pre_dispatch_code(refused)) from None
            except ClaudeSetupError:
                raise _error("audit_setup_refused") from None
            except ClaudeNamedEditSlotReservedError:
                # A spent registered slot is a protocol refusal, never a provider outage.
                raise _error("audit_slot_refused") from None
            except ClaudeBudgetExhaustedError:
                raise _error("audit_budget_exhausted") from None
            except ClaudeLedgerError:
                raise _error("audit_ledger_refused") from None
            except (OSError, RuntimeError):
                raise _error("audit_provider_failure") from None
        verified = completion.receipt.get("response_identity_verified") is True
        if not verified:
            raise _error("model_mismatch")
        transfers = _claude_transfers(completion.receipt.get("images"))
        return _Answer(
            completion.content,
            completion.sha256,
            True,
            call_id,
            transfers,
            sent_pictures=seen.sent_pictures,
        )


def _claude_transfers(manifests: object) -> tuple[Mapping[str, Any], ...]:
    from image_correction.claude_client import NORMALIZATION_REVISION, transfer_entries

    if isinstance(manifests, (list, tuple)) and all(
        isinstance(item, Mapping) for item in manifests
    ):
        try:
            # The record drops the revision, so it is checked here: an audit sends one form only.
            if any(item["normalization_revision"] != NORMALIZATION_REVISION for item in manifests):
                return ()
            return tuple(
                entry | {"label": manifest["label"]}
                for entry, manifest in zip(transfer_entries(manifests), manifests, strict=True)
            )
        except (KeyError, ValueError):
            # No unproven image entry is emitted; comparison audits require actual records.
            return ()
    return ()


def _claude_revision(revision: str) -> str:
    """Claude's revision grammar has no underscore; the receipt keeps the unmapped value."""

    return revision.replace("_", "-")[:128]


class GeminiAuditClient(_CloudAuditClient):
    """Gemini stage ``audit`` (or ``reader``) behind the seam; the call is counted in the Gemini
    window ledger under the provider's own stage."""

    provider_id = PROVIDER_GEMINI

    def __init__(self, paths: ProjectPaths, provider: GeminiVlmProvider) -> None:
        super().__init__(paths, provider.model_id, provider.stage)
        self._provider = provider

    async def _call(
        self,
        *,
        kind: str,
        call_id: str,
        prompt_revision: str,
        prompt: RenderedVlmPrompt,
        schema: Mapping[str, Any],
        images: tuple[_AuditImage, ...],
        checked: Callable[[Mapping[str, Any]], Any],
        job_id: str,
        original_prompt_sha256: str | None,
        allow_cloud: bool,
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.route_a_reply_capture import ReplyCapture
        from image_correction.vlm_providers import (
            ProviderImage,
            ProviderRequest,
            ProviderSetupError,
        )

        if original_prompt_sha256 is None:
            raise _error("audit_job_not_admitted")
        # A stage with two job modes (the reader) is admitted under the mode the pinned manifest
        # registers this prompt for; a single-mode stage has one candidate. Nothing is guessed: a
        # prompt registered under none of the stage's modes is refused.
        refusal: str | None = None
        for mode in sorted(self._provider.job_modes):
            refusal = self._provider.admission_refusal(
                allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256, mode=mode
            )
            if refusal is None:
                break
        if refusal is not None:
            raise _error("audit_job_not_admitted")
        loop = asyncio.get_running_loop()
        remaining = self._provider.timeout_seconds
        if timeout_seconds is not None:
            remaining = min(remaining, timeout_seconds)
        seen = ReplyCapture()

        def transferred() -> tuple[Mapping[str, Any], ...]:
            if not seen.sent or len(seen.image_transfers) != len(images):
                return ()
            return tuple(
                dict(transfer) | {"image_id": image.image_id, "label": image.label}
                for transfer, image in zip(seen.image_transfers, images, strict=True)
            )

        ledger_call_id = await self._provider.call_id(job_id, call_id)
        try:
            request = ProviderRequest(
                call_id=ledger_call_id,
                prompt_revision=prompt_revision[:128],
                system_text=prompt.system_text,
                user_text=prompt.user_text,
                schema=schema,
                images=tuple(
                    ProviderImage(item.label, item.media_type, item.data) for item in images
                ),
            )
            reply = await self._provider.complete(
                request,
                checked,
                job_id=job_id,
                deadline=loop.time() + remaining,
                role_cap=None,
                seen=seen,
            )
        except PlannerProviderError as error:
            if error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE and seen.text is not None:
                raise _RejectedError(
                    "response_validation_failed",
                    seen.text,
                    ledger_call_id,
                    transferred(),
                    sent_pictures=seen.sent_pictures,
                ) from None
            reply_failure = _reply_failure_code(seen.code)
            if reply_failure is not None:
                raise _error(reply_failure) from None
            raise _error(_budget_or(error, "audit_provider_failure")) from None
        except ProviderSetupError:
            raise _error("audit_setup_refused") from None
        if not reply.identity_verified:
            # Billed, but a reply that does not prove the profile's model is no evidence.
            raise _error("model_mismatch")
        return _Answer(
            reply.content,
            reply.sha256,
            True,
            ledger_call_id,
            transferred(),
            sent_pictures=seen.sent_pictures,
        )


class OpenAIAuditClient(_CloudAuditClient):
    provider_id = PROVIDER_OPENAI

    def __init__(
        self, paths: ProjectPaths, provider: OpenAIVlmProvider, timeout_seconds: float
    ) -> None:
        super().__init__(paths, provider.model_id, AUDIT_ROLE)
        self._provider = provider
        self._timeout_seconds = timeout_seconds
        # The last accepted call: its stage, its (job, prompt, SOURCE) and its reference roster.
        self._accepted: tuple[str, tuple[str, str, str], tuple[str, ...]] | None = None
        self._generated_source: LiveGeneratedSource | None = None

    def request_validated(
        self, *, generated_source: LiveGeneratedSource | None = None, **arguments: Any
    ) -> QwenValidatedResult[Any]:
        """The shared call, told what the generation service proved about SOURCE (or nothing)."""

        self._generated_source = generated_source
        return super().request_validated(**arguments)

    def _produced(
        self, job_id: str, original_prompt_sha256: str, source: ProviderImage
    ) -> Mapping[int, StageImage]:
        """The runtime SOURCE of a linked edit, or nothing when the grant lists its digest.

        Safety-bound: the proof must name this job and these bytes. ``bind_transfers`` then
        compares its generation prompt with the linked parent. The generation service guards both
        the debit and the handoff.
        """
        from image_correction.openai_vlm_provider import StageImage
        from image_correction.openai_vlm_settings import JobKey

        if not self._provider.awaits_source(original_prompt_sha256):
            return {}
        generated = self._generated_source
        if (
            type(generated) is not LiveGeneratedSource
            or generated.guard is None
            or not generated.proof.binds(
                job_id=job_id, source_sha256=hashlib.sha256(source.data).hexdigest()
            )
        ):
            raise _error(SOURCE_PROVENANCE_REQUIRED)
        proof = generated.proof
        origin = JobKey(mode="generate", original_sha256=proof.generation_prompt_sha256)
        return {
            0: StageImage(
                proof.correction_job_id, origin, "source", 0, source, generated_source=generated
            )
        }

    def _follows(self, kind: str, audit: tuple[str, str, str], roster: tuple[str, ...]) -> bool:
        """One observation, one proposal over the same pictures, then placements on SOURCE."""
        if self._accepted is None:
            return kind == STAGE_OBSERVATIONS
        stage, accepted_audit, accepted_roster = self._accepted
        if kind == STAGE_OBSERVATIONS:
            return stage != STAGE_OBSERVATIONS
        if kind == STAGE_EDIT_PROPOSALS:
            return (stage, accepted_audit, accepted_roster) == (STAGE_OBSERVATIONS, audit, roster)
        return stage != STAGE_OBSERVATIONS and accepted_audit == audit and not roster

    async def _call(
        self,
        *,
        kind: str,
        call_id: str,
        prompt_revision: str,
        prompt: RenderedVlmPrompt,
        schema: Mapping[str, Any],
        images: tuple[_AuditImage, ...],
        checked: Callable[[Mapping[str, Any]], Any],
        job_id: str,
        original_prompt_sha256: str | None,
        allow_cloud: bool,
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.openai_audit_enhancement import (
            AuditRequest,
            audit_projection,
        )
        from image_correction.openai_vlm_provider import TransferNotCurrentError, transfer_receipt
        from image_correction.route_a_reply_capture import ReplyCapture
        from image_correction.vlm_providers import ProviderImage, ProviderSetupError

        if (
            kind not in (STAGE_OBSERVATIONS, STAGE_EDIT_PROPOSALS, STAGE_PLACEMENT)
            or not images
            or images[0].label != "SOURCE"
            or any(not item.label.startswith("REFERENCE:") for item in images[1:])
        ):
            raise _error(AUDIT_UNSUPPORTED)
        if original_prompt_sha256 is None:
            raise _error("audit_job_not_admitted")
        audit = (job_id, original_prompt_sha256, images[0].sha256)
        roster = tuple(item.sha256 for item in images[1:])
        if not self._follows(kind, audit, roster):
            raise _error(AUDIT_UNSUPPORTED)
        # Any refusal from here ends the audit: only an accepted reply opens the next stage.
        self._accepted = None
        provider = self._provider
        if (
            provider.admission_refusal(
                allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
            )
            is not None
        ):
            raise _error("audit_job_not_admitted")
        timeout = self._timeout_seconds
        if timeout_seconds is not None:
            timeout = min(timeout, timeout_seconds)
        deadline = asyncio.get_running_loop().time() + timeout
        sent = tuple(ProviderImage(item.label, item.media_type, item.data) for item in images)
        seen = ReplyCapture()
        refused: list[str] = []
        answered: list[tuple[str, str]] = []

        def transferred(receipts: tuple[str, ...]) -> tuple[Mapping[str, Any], ...]:
            """The pictures of the sent request, or nothing unless its record names them all."""
            if not seen.sent or tuple(
                (record.get("index"), record.get("receipt"), record.get("role"))
                for record in seen.image_transfers
            ) != tuple((index, receipt, AUDIT_ROLE) for index, receipt in enumerate(receipts)):
                return ()
            return tuple(
                {**record, "label": item.label, "image_id": item.image_id}
                for record, item in zip(seen.image_transfers, images, strict=True)
            )

        request_id = await provider.call_id(job_id, call_id)
        try:
            identity = provider.bind_transfers(
                job_id=job_id,
                produced=self._produced(job_id, original_prompt_sha256, sent[0]),
                source_only=kind == STAGE_PLACEMENT,
            )
            if identity.source_receipts != tuple(
                transfer_receipt(index, item) for index, item in enumerate(sent)
            ):
                raise _error("audit_image_manifest_mismatch")
            reply = await provider.complete(
                AuditRequest(
                    request_id,
                    prompt_revision,
                    prompt.system_text,
                    prompt.user_text,
                    audit_projection(_thaw(schema)),
                    sent,
                    identity=identity,
                    kind=kind,
                    render=prompt,
                ),
                checked,
                job_id=job_id,
                deadline=deadline,
                role_cap=None,
                seen=seen,
                capture_text=refused.append,
                capture_call=lambda call, sent_sha256: answered.append((call, sent_sha256)),
                # A cancelled audit sends no retry and accepts no late reply.
                is_active=lambda: not self._closed,
            )
        except TransferNotCurrentError:
            raise _error(_CANCELLED if self._closed else SOURCE_PROVENANCE_REQUIRED) from None
        except ProviderSetupError:
            raise _error(_CANCELLED if self._closed else "audit_setup_refused") from None
        except PlannerProviderError as error:
            if self._closed:
                raise _error(_CANCELLED) from None
            if error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE:
                if refused:
                    answered_id, sent_sha256 = answered[-1]
                    raise _RejectedError(
                        "response_validation_failed",
                        refused[-1],
                        answered_id,
                        transferred(identity.source_receipts),
                        sent_sha256,
                        seen.sent_pictures,
                    ) from None
                if error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED:
                    raise _error(
                        _reply_failure_code(seen.code) or "response_validation_failed"
                    ) from None
                raise _error("response_validation_failed") from None
            raise _error(_budget_or(error, "audit_provider_failure")) from None
        transfers = transferred(identity.source_receipts)
        if (
            not reply.identity_verified
            or reply.ledger_call_id is None
            or reply.request_sha256 is None
            or not transfers
        ):
            raise _error("audit_image_manifest_mismatch")
        self._accepted = (kind, audit, roster)
        return _Answer(
            reply.content,
            reply.sha256,
            True,
            reply.ledger_call_id,
            transfers,
            reply.request_sha256,
            seen.sent_pictures,
        )


@contextmanager
def openai_audit_client_context(resolved: ResolvedRuntimeSettings) -> Iterator[OpenAIAuditClient]:
    from image_correction.openai_audit_enhancement import role_provider
    from image_correction.vlm_providers import ProviderSetupError

    block = resolved.settings.openai_vlm
    if block is None:
        raise _error("audit_setup_refused")
    try:
        provider = role_provider(resolved, AUDIT_ROLE, "edit")
    except ProviderSetupError:
        raise _error("audit_setup_refused") from None
    client = OpenAIAuditClient(resolved.project_paths, provider, block.timeout_seconds)
    try:
        yield client
    finally:
        client.close()


@contextmanager
def claude_audit_client_context(
    paths: ProjectPaths,
    stage_client: ClaudeStageClient,
    role: Literal["audit", "reader"] = "audit",
) -> Iterator[ClaudeAuditClient]:
    client = ClaudeAuditClient(paths, stage_client, role)
    try:
        yield client
    finally:
        client.close()


@contextmanager
def gemini_audit_client_context(
    paths: ProjectPaths, provider: GeminiVlmProvider
) -> Iterator[GeminiAuditClient]:
    client = GeminiAuditClient(paths, provider)
    try:
        yield client
    finally:
        client.close()


def gemini_audit_context_factory(
    resolved: Any,
    *,
    client_factory: Any = None,
    secret_loader: Any = None,
) -> Callable[[], AbstractContextManager[GeminiAuditClient]]:
    """A factory of one fresh audit client per audit on the profile's Gemini ``audit`` stage.

    Composition is inert (no credential read, nothing sent); it opens the window's ledger and the
    pinned job list. A profile without the enabled window, the stage or the cloud policy is
    refused by ``gemini_provider_from_settings``; there is no other route to fall back to.
    """

    return _gemini_stage_context_factory(
        resolved,
        stage=GEMINI_AUDIT_STAGE,
        call_prefix=GEMINI_AUDIT_CALL_PREFIX,
        client_factory=client_factory,
        secret_loader=secret_loader,
    )


def gemini_reader_context_factory(
    resolved: Any,
    *,
    client_factory: Any = None,
    secret_loader: Any = None,
) -> Callable[[], AbstractContextManager[GeminiAuditClient]]:
    """A factory of one fresh reader client per call on the profile's Gemini ``reader`` stage.

    The same composition as the audit factory on the stage of its own (decision 589): its calls,
    limit and receipts are never the audit's, and a profile that does not list the stage is
    refused rather than read on the audit's window.
    """

    return _gemini_stage_context_factory(
        resolved,
        stage=GEMINI_READER_STAGE,
        call_prefix=GEMINI_READER_CALL_PREFIX,
        client_factory=client_factory,
        secret_loader=secret_loader,
    )


def _gemini_stage_context_factory(
    resolved: Any,
    *,
    stage: str,
    call_prefix: str,
    client_factory: Any,
    secret_loader: Any,
) -> Callable[[], AbstractContextManager[GeminiAuditClient]]:
    # Lazy: the module imports ``google-genai``; a missing SDK is a setup refusal, not an
    # ImportError at import of this module.
    from image_correction.gemini_vlm_provider import gemini_provider_from_settings

    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled or stage not in block.stages:
        raise ValueError(f"the profile does not enable the Gemini {stage} stage")
    provider = gemini_provider_from_settings(
        resolved,
        stage=stage,
        model_id=block.model,
        call_prefix=call_prefix,
        client_factory=client_factory,
        secret_loader=secret_loader,
    )
    paths = resolved.project_paths
    return lambda: gemini_audit_client_context(paths, provider)


__all__ = [
    "AUDIT_CALL_KINDS",
    "GEMINI_AUDIT_CALL_PREFIX",
    "GEMINI_READER_CALL_PREFIX",
    "ClaudeAuditClient",
    "GeminiAuditClient",
    "claude_audit_client_context",
    "gemini_audit_client_context",
    "gemini_audit_context_factory",
    "gemini_reader_context_factory",
]
