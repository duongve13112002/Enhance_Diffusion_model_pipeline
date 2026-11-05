"""Gemini planning judges of the automatic-reference stage (decision 555, part 1A C).

``correction.references.judge_provider_id: gemini`` runs the stage's two planning judges, the
keyword negation judgement (text only) and the reference audit (the source plus one reference image
per judged keyword), on the Gemini ``reference_judge`` stage. The adapters have the exact shape of
the local ones (``NegationJudgeCallable`` and ``JudgeCallable``), so the stage, its parsers and its
evidence are the local ones; only the call moves.

Each call is one counted provider call: no repair, no retry, no fallback to another provider. The
job is admitted again for the stage's one mode (``edit``) and the job's
ORIGINAL prompt digest in the calling task. Nothing is sent when the request policy forbids the
cloud, when the job is not in the pinned list, or inside a running event loop.

Reference bytes: a guarded automatic reference reaches the provider only inside
``release_to_transport``, as the Qwen client does; this module never reads one directly. The
released bytes live until the call returns. A budget refusal (the ledger refused before reserving)
leaves no row and no receipt entry; any other failure after the request was prepared is a
``failed`` entry with its hashed ledger call id.

The calls of one request are collected in a ``JudgeSession`` the stage binds around its run, so the
shared adapters hold no per-request state. ``finish`` turns the session into the
``judge-execution-v1`` receipt and requires every call to name a row of this stage's ledger.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    ReferenceWireValue,
    is_release_refusal,
    release_to_transport,
)
from image_correction.auto_reference_audit import JudgeCallable, JudgeReply, JudgeReplyError
from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    KIND_NEGATION,
    ConfiguredJudgeIdentity,
    JudgeCallRecord,
    JudgeExecutionReceipt,
    JudgeReceiptError,
    configured_judge_identity,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    NegationJudgeError,
    NegationJudgeReply,
)
from image_correction.gemini_vlm_settings import (
    GEMINI_REFERENCE_JUDGE_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
)
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from image_correction.gemini_vlm_provider import GeminiClientFactory, GeminiVlmProvider

# Protocol-bound: the Gemini ledger call-id prefix of the reference judge, written in the ledger's
# own call-id alphabet (``[A-Za-z0-9._-]{1,64}``).
GEMINI_REFERENCE_JUDGE_CALL_PREFIX: Final = "gemini-reference-judge"
# Protocol-bound: closed refusal codes (no prompt, keyword, image or provider text in a failure).
JUDGE_SESSION_MISSING: Final = "judge_session_missing"
JUDGE_CLOUD_NOT_ALLOWED: Final = "judge_cloud_not_allowed"
JUDGE_IN_EVENT_LOOP: Final = "judge_in_event_loop"
JUDGE_NOT_ADMITTED: Final = "judge_job_not_admitted"
JUDGE_BUDGET_REFUSED: Final = "judge_budget_refused"
JUDGE_SETUP_REFUSED: Final = "judge_setup_refused"
JUDGE_MODEL_MISMATCH: Final = "model_mismatch"
JUDGE_PROVIDER_FAILED: Final = "judge_provider_failure"
JUDGE_REPLY_UNSTORABLE: Final = "judge_reply_unstorable"


class GeminiJudgeRefusedError(RuntimeError):
    """A judge call that was refused or failed; ``code`` is one of the closed codes above."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(slots=True)
class JudgeSession:
    """The Gemini judge calls of ONE request, bound by the stage around its run."""

    identity: ConfiguredJudgeIdentity
    request_id: str
    ledger_sha256: str
    original_prompt_sha256: str
    allow_cloud: bool
    records: list[JudgeCallRecord] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock, repr=False)

    def add(self, record: JudgeCallRecord) -> None:
        with self.lock:
            self.records.append(record)


JUDGE_SESSION: ContextVar[JudgeSession | None] = ContextVar(
    "auto_reference_judge_session", default=None
)


@contextmanager
def bound_judge_session(session: JudgeSession):  # type: ignore[no-untyped-def]
    """Bind ``session`` in the calling thread for the duration of the stage's run."""

    token = JUDGE_SESSION.set(session)
    try:
        yield session
    finally:
        JUDGE_SESSION.reset(token)


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _thaw(node: object) -> Any:
    if isinstance(node, Mapping):
        return {key: _thaw(value) for key, value in node.items()}
    if isinstance(node, (list, tuple)):
        return [_thaw(item) for item in node]
    return node


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The stage parses and validates its own reply; the provider only reads a JSON object."""

    return None


@dataclass(frozen=True, slots=True)
class _Answer:
    content: str
    sha256: str
    model: str


class GeminiReferenceJudge:
    """The Gemini ``reference_judge`` stage behind the two planning judge shapes."""

    def __init__(self, provider: GeminiVlmProvider, *, mode: str, role_cap: int | None) -> None:
        from image_correction.gemini_vlm_provider import GeminiVlmProvider

        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the reference judge needs a Gemini provider")
        if mode not in GEMINI_VLM_STAGE_MODE_SETS[GEMINI_REFERENCE_JUDGE_STAGE]:
            raise ValueError("the reference judge mode is not one the stage admits")
        if provider.job_modes != GEMINI_VLM_STAGE_MODE_SETS[GEMINI_REFERENCE_JUDGE_STAGE]:
            raise ValueError("the provider is not the reference_judge stage")
        self._provider = provider
        self._mode = mode
        # correction.references.judge_max_calls_per_job: the per-job limit of the stage (None
        # is unlimited; the window, day, stage and USD caps still hold).
        self._role_cap = role_cap

    @property
    def identity(self) -> ConfiguredJudgeIdentity:
        return ConfiguredJudgeIdentity(PROVIDER_GEMINI, "gemini_live", self._provider.model_id)

    @property
    def mode(self) -> str:
        return self._mode

    def new_session(
        self,
        *,
        request_id: str,
        ledger_sha256: str,
        original_prompt_sha256: str,
        allow_cloud: bool,
    ) -> JudgeSession:
        return JudgeSession(
            identity=self.identity,
            request_id=request_id,
            ledger_sha256=ledger_sha256,
            original_prompt_sha256=original_prompt_sha256,
            allow_cloud=allow_cloud is True,
        )

    # -- the two judge shapes -------------------------------------------------------------------

    def audit_judge(self) -> JudgeCallable:
        def judge(
            *,
            system_text: str,
            user_text: str,
            images: Sequence[InlineImageAttachment],
            owner_run_id: str,
            response_schema: Mapping[str, Any],
        ) -> tuple[str, str]:
            try:
                answer = self._call(
                    KIND_AUDIT,
                    system_text=system_text,
                    user_text=user_text,
                    images=images,
                    schema=response_schema,
                    timeout_seconds=None,
                )
            except _RejectedReplyError as rejected:
                raise JudgeReplyError(
                    rejected.code, (JudgeReply(sha256=rejected.sha256, content=rejected.text),)
                ) from None
            return answer.content, answer.sha256

        return judge

    def negation_judge(self) -> NegationJudgeCallable:
        def judge(
            *,
            system_text: str,
            user_text: str,
            owner_run_id: str,
            response_schema: Mapping[str, Any],
            timeout_seconds: float,
        ) -> NegationJudgeReply:
            try:
                answer = self._call(
                    KIND_NEGATION,
                    system_text=system_text,
                    user_text=user_text,
                    images=(),
                    schema=response_schema,
                    timeout_seconds=timeout_seconds,
                )
            except _RejectedReplyError as rejected:
                raise NegationJudgeError(
                    rejected.code,
                    (
                        NegationJudgeReply(
                            content=rejected.text,
                            sha256=rejected.sha256,
                            model=self._provider.model_id,
                        ),
                    ),
                ) from None
            except GeminiJudgeRefusedError as refused:
                raise NegationJudgeError(refused.code) from None
            return NegationJudgeReply(
                content=answer.content, sha256=answer.sha256, model=answer.model
            )

        return judge

    # -- the receipt ----------------------------------------------------------------------------

    def finish(self, session: JudgeSession) -> JudgeExecutionReceipt:
        """The session's receipt; every call must name a row of this stage's ledger."""

        with session.lock:
            records = tuple(session.records)
        try:
            receipt = JudgeExecutionReceipt(
                provider_id=PROVIDER_GEMINI,
                evidence_source="gemini_live",
                request_id=session.request_id,
                ledger_sha256=session.ledger_sha256,
                original_prompt_sha256=session.original_prompt_sha256,
                model_id=session.identity.model_id,
                calls=records,
            )
        except ValueError:
            raise JudgeReceiptError("the judge calls do not form a receipt") from None
        try:
            booked = {
                hashlib.sha256(item.encode("utf-8")).hexdigest()
                for item in self._provider.booked_call_ids(session.request_id)
            }
        except Exception:
            raise JudgeReceiptError("the judge ledger rows are unreadable") from None
        named = {item.call_id_sha256 for item in records}
        # Both ways: every entry is a row of this stage ledger, and every row the stage booked
        # for this request has an entry (a call that failed in an unexpected way must not vanish
        # from the receipt while the ledger still counts it).
        if not named <= booked:
            raise JudgeReceiptError("a judge call does not name a row of this ledger")
        if not booked <= named:
            raise JudgeReceiptError("a ledger row of this stage has no judge call entry")
        return receipt

    # -- one call -------------------------------------------------------------------------------

    def _call(
        self,
        kind: str,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        schema: Mapping[str, Any],
        timeout_seconds: float | None,
    ) -> _Answer:
        session = JUDGE_SESSION.get()
        if session is None or session.identity != self.identity:
            raise GeminiJudgeRefusedError(JUDGE_SESSION_MISSING)
        if session.allow_cloud is not True or not session.original_prompt_sha256:
            raise GeminiJudgeRefusedError(JUDGE_CLOUD_NOT_ALLOWED)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # A synchronous judge inside a running loop would block it for the whole call.
            raise GeminiJudgeRefusedError(JUDGE_IN_EVENT_LOOP)
        if timeout_seconds is not None and not timeout_seconds > 0:
            raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED)
        plan = tuple(
            ReferenceWireValue(item.content, "bytes")
            if isinstance(item.content, AutomaticReferenceImage)
            else item.content
            for item in images
        )
        labelled = tuple((item.label, item.media_type, item.sha256) for item in images)
        thawed = _thaw(schema)
        request_sha256 = hashlib.sha256(
            _canonical(
                {
                    "provider": PROVIDER_GEMINI,
                    "model": self._provider.model_id,
                    "kind": kind,
                    "system": system_text,
                    "user": user_text,
                    "schema": thawed,
                    "images": [list(item) for item in labelled],
                }
            )
        ).hexdigest()

        def invoke(resolved: Any) -> _Answer:
            return asyncio.run(
                self._send(
                    session,
                    kind,
                    system_text,
                    user_text,
                    thawed,
                    request_sha256,
                    tuple(
                        ProviderImage(label, media_type, data)
                        for (label, media_type, _), data in zip(labelled, resolved, strict=True)
                    ),
                    timeout_seconds,
                )
            )

        try:
            return release_to_transport(plan, invoke)
        except (GeminiJudgeRefusedError, _RejectedReplyError):
            raise
        except Exception as error:
            if is_release_refusal(error):
                # Lost reference authority is the dispatcher's outcome, not one more failed call.
                raise
            raise GeminiJudgeRefusedError(JUDGE_PROVIDER_FAILED) from None

    async def _send(
        self,
        session: JudgeSession,
        kind: str,
        system_text: str,
        user_text: str,
        schema: dict[str, Any],
        request_sha256: str,
        images: tuple[ProviderImage, ...],
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.route_a_reply_capture import ReplyCapture

        provider = self._provider
        # Admission binds (mode, digest) to THIS task; complete() below must run in it.
        refusal = provider.admission_refusal(
            allow_cloud=True, original_prompt_sha256=session.original_prompt_sha256, mode=self._mode
        )
        if refusal is not None:
            raise GeminiJudgeRefusedError(JUDGE_NOT_ADMITTED)
        key = hashlib.sha256(f"{kind}\x00{uuid4().hex}".encode()).hexdigest()
        ledger_call_id = await provider.call_id(session.request_id, key)
        request = ProviderRequest(
            call_id=ledger_call_id,
            prompt_revision=kind,
            system_text=system_text,
            user_text=user_text,
            schema=schema,
            images=images,
        )
        loop = asyncio.get_running_loop()
        remaining = provider.timeout_seconds
        if timeout_seconds is not None:
            remaining = min(remaining, timeout_seconds)
        seen = ReplyCapture()
        call_hash = hashlib.sha256(ledger_call_id.encode("utf-8")).hexdigest()

        def record(outcome: str, *, text: str | None, verified: bool) -> str | None:
            digest = None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()
            session.add(
                JudgeCallRecord(
                    kind=kind,  # type: ignore[arg-type]
                    prompt_revision=kind,
                    call_id_sha256=call_hash,
                    request_sha256=request_sha256,
                    outcome=outcome,  # type: ignore[arg-type]
                    response_sha256=digest,
                    answering_model_id=None if text is None else provider.model_id,
                    identity_verified=verified,
                )
            )
            return digest

        try:
            reply = await provider.complete(
                request,
                _accept_any,
                job_id=session.request_id,
                deadline=loop.time() + remaining,
                role_cap=self._role_cap,
                seen=seen,
            )
        except PlannerProviderError as error:
            # Lazy: the transport module imports the Gemini SDK, which a profile that never
            # selects ``gemini`` does not install (``requirements-editor.txt``).
            from image_correction.gemini_visual_transport import reservation_refused

            if reservation_refused(error):
                # The ledger refused before reserving: no row, no call, no receipt entry.
                raise GeminiJudgeRefusedError(JUDGE_BUDGET_REFUSED) from None
            text = seen.text if type(seen.text) is str else None
            if error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE and text is not None:
                try:
                    digest = record("rejected", text=text, verified=False)
                except UnicodeEncodeError:
                    record("failed", text=None, verified=False)
                    raise GeminiJudgeRefusedError(JUDGE_REPLY_UNSTORABLE) from None
                raise _RejectedReplyError("response_validation_failed", text, str(digest)) from None
            record("failed", text=None, verified=False)
            raise GeminiJudgeRefusedError(JUDGE_PROVIDER_FAILED) from None
        except ProviderSetupError:
            # Credential, client, request-shape or admission failures precede the reservation.
            raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED) from None
        except asyncio.CancelledError:
            record("failed", text=None, verified=False)
            raise
        if not reply.identity_verified:
            # Billed, but a reply that does not prove the profile's model supports no verdict.
            digest = record("rejected", text=reply.content, verified=False)
            raise _RejectedReplyError(JUDGE_MODEL_MISMATCH, reply.content, str(digest))
        try:
            digest = record("answered", text=reply.content, verified=True)
        except UnicodeEncodeError:
            record("failed", text=None, verified=False)
            raise GeminiJudgeRefusedError(JUDGE_REPLY_UNSTORABLE) from None
        if digest != reply.sha256:
            raise GeminiJudgeRefusedError(JUDGE_REPLY_UNSTORABLE)
        return _Answer(reply.content, reply.sha256, provider.model_id)


class _RejectedReplyError(Exception):
    """A billed reply the judge cannot use; the text is kept as evidence by the caller."""

    def __init__(self, code: str, text: str, sha256: str) -> None:
        super().__init__(code)
        self.code = code
        self.text = text
        self.sha256 = sha256


def gemini_reference_judge_from_settings(
    resolved: Any,
    *,
    mode: str,
    client_factory: GeminiClientFactory | None = None,
    secret_loader: Any = None,
) -> GeminiReferenceJudge:
    """The Gemini reference judge of a profile for jobs of ``mode`` (the stage admits ``edit``).

    Composition is inert (no credential read, nothing sent); it opens the window's ledger and the
    pinned job list. A profile without the enabled window, the ``reference_judge`` stage or the
    cloud policy is refused; there is no other provider to fall back to.
    """

    # Lazy: the provider module imports ``google-genai`` when a client is built.
    from image_correction.gemini_vlm_provider import gemini_provider_from_settings

    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled or GEMINI_REFERENCE_JUDGE_STAGE not in block.stages:
        raise ValueError("the profile does not enable the Gemini reference_judge stage")
    provider = gemini_provider_from_settings(
        resolved,
        stage=GEMINI_REFERENCE_JUDGE_STAGE,
        model_id=block.model,
        call_prefix=GEMINI_REFERENCE_JUDGE_CALL_PREFIX,
        client_factory=client_factory,
        secret_loader=secret_loader,
    )
    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None:
        raise ValueError("the Gemini reference judge needs correction.references")
    judge = GeminiReferenceJudge(provider, mode=mode, role_cap=references.judge_max_calls_per_job)
    # The judge that answers must be the one the profile names (provider, evidence source and
    # model); a mismatch is a composition error, never a silent substitution.
    if judge.identity != configured_judge_identity(resolved):
        raise ValueError("the Gemini reference judge does not match the profile identity")
    return judge


__all__ = [
    "GEMINI_REFERENCE_JUDGE_CALL_PREFIX",
    "JUDGE_SESSION",
    "GeminiJudgeRefusedError",
    "GeminiReferenceJudge",
    "JudgeSession",
    "bound_judge_session",
    "gemini_reference_judge_from_settings",
]
