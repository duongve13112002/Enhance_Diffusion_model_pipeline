"""Metered planning judges of the automatic-reference stage (decisions 555, 1214).

The selected provider sees the shared edit audit or text-only negation contract. The session
binds the job, original prompt and requirement ledger, and guarded reference bytes are released
through the automatic-reference gate. The judge's receipts are checked against its own provider
ledger. These calls decide reference selection; visual attestation has its own role.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import uuid4

from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    ReferenceWireValue,
    is_release_refusal,
    release_to_transport,
)
from image_correction.auto_reference_audit import JudgeCallable, JudgeReply, JudgeReplyError
from image_correction.auto_reference_judge_receipt import (
    JUDGE_EVIDENCE_SOURCES,
    KIND_AUDIT,
    KIND_NEGATION,
    ConfiguredJudgeIdentity,
    JudgeCallKind,
    JudgeCallRecord,
    JudgeExecutionReceipt,
    JudgeMediaBinding,
    JudgeReceiptError,
    configured_judge_identity,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    NegationJudgeError,
    NegationJudgeReply,
)
from image_correction.claude_settings import ClaudeCallRole
from image_correction.gemini_vlm_settings import (
    GEMINI_REFERENCE_JUDGE_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.openai_vlm_settings import CallAdmission, StageContract
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI
from image_correction.vlm_providers import (
    ClaudeVlmProvider,
    JobIdentity,
    ProviderBuild,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
    provider_from_registry,
)

if TYPE_CHECKING:
    from image_correction.gemini_vlm_provider import GeminiClientFactory, GeminiVlmProvider
    from image_correction.openai_vlm_provider import OpenAIVlmProvider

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
REFERENCE_JUDGE_ROLE: Final = "reference_judge"


def judge_owner_run_id(request_id: str, kind: JudgeCallKind) -> str:
    """The audit and negation use one closed owner suffix each."""
    suffix = "audit" if kind == KIND_AUDIT else "negation"
    return f"{request_id}.auto-reference-{suffix}"


class GeminiJudgeRefusedError(RuntimeError):
    """A judge call that was refused or failed; ``code`` is one of the closed codes above."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(slots=True)
class JudgeSession:
    """The judge calls of one request, bound by the stage around its run."""

    identity: ConfiguredJudgeIdentity
    request_id: str
    ledger_sha256: str
    original_prompt_sha256: str
    allow_cloud: bool
    source_sha256: str | None = None
    deadline: float | None = None
    cancelled: Callable[[], bool] | None = field(default=None, repr=False)
    records: list[JudgeCallRecord] = field(default_factory=list)
    proofs: dict[str, tuple[str, tuple[JudgeMediaBinding, ...]]] = field(
        default_factory=dict, repr=False
    )
    lock: Lock = field(default_factory=Lock, repr=False)

    def add(self, record: JudgeCallRecord) -> None:
        with self.lock:
            self.records.append(record)

    def current(self) -> bool:
        return (self.deadline is None or time.monotonic() < self.deadline) and (
            self.cancelled is None or not self.cancelled()
        )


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


def _judge_contract(
    request: ProviderRequest, original: str, max_references: int | None
) -> StageContract:
    from image_correction.auto_reference_audit import _AUDIT_SYSTEM, _judgement_request, _parse
    from image_correction.auto_reference_negation_judge import (
        _SYSTEM,
        parse_negation_verdicts,
        response_schema,
    )

    payload = loads_bounded(request.user_text, max_depth=MAX_REQUEST_JSON_DEPTH)
    if not isinstance(payload, dict) or not isinstance(payload.get("keywords"), list):
        raise ValueError("invalid reference judgement input")
    ids = tuple(item["keyword_id"] for item in payload["keywords"])
    if any(type(item) is not str or not item for item in ids) or len(set(ids)) != len(ids):
        raise ValueError("invalid reference judgement cohort")
    labels: tuple[str, ...]
    validator: Callable[[Mapping[str, Any]], None]
    if request.prompt_revision == KIND_AUDIT:
        verdicts = ("matches", "mismatch", "absent")
        if max_references is None or not 0 < len(ids) <= max_references:
            raise ValueError("reference audit exceeds its configured image bound")
        text, schema = _judgement_request(
            KIND_AUDIT,
            "SOURCE",
            [
                (item["keyword_id"], item["description"], item["stated_attributes"])
                for item in payload["keywords"]
            ],
            verdicts,
        )
        labels = ("SOURCE", *(f"REFERENCE {item}" for item in ids))
        system = _AUDIT_SYSTEM

        def validate_audit(reply: Mapping[str, Any]) -> None:
            if _parse(_canonical(reply).decode(), ids, verdicts) is None:
                raise ValueError("reference audit reply differs from its cohort")

        validator = validate_audit
    elif request.prompt_revision == KIND_NEGATION:
        if not ids or hashlib.sha256(payload["request_text"].encode()).hexdigest() != original:
            raise ValueError("negation request does not bind the original prompt")
        if (
            payload.get("request_sha256") != original
            or payload.get("task") != "correction_negation_judgement"
        ):
            raise ValueError("negation request identity refused")
        system = _SYSTEM
        labels = ()
        schema = response_schema(ids, original)
        text = _canonical(payload).decode()

        def validate_negation(reply: Mapping[str, Any]) -> None:
            if parse_negation_verdicts(_canonical(reply).decode(), ids, original) is None:
                raise ValueError("negation reply differs from its request")

        validator = validate_negation
    else:
        raise ValueError("unknown reference judgement prompt")
    if (
        request.system_text != system
        or request.user_text != text
        or request.schema != schema
        or tuple(item.label for item in request.images) != labels
    ):
        raise ValueError("reference judgement prompt, schema or ordered media differs")
    return StageContract(request.prompt_revision, system, schema, labels, validator)


class ReferenceJudgeCodec:
    """OpenAI wire projection of the same two planning judge contracts."""

    schemas: tuple[dict[str, Any], ...] = ()

    def __init__(self, settings: Any) -> None:
        self._max_references = settings.correction.references.max_audit_reference_images

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        return _judge_contract(request, admission.original_sha256, self._max_references)


@dataclass(frozen=True, slots=True)
class _Answer:
    content: str
    sha256: str
    model: str


class CloudReferenceJudge:
    """A metered provider behind the same audit and negation judge callables."""

    def __init__(
        self,
        provider: GeminiVlmProvider | OpenAIVlmProvider | ClaudeVlmProvider,
        *,
        mode: str,
        role_cap: int | None,
        audit_references: int | None = None,
    ) -> None:
        self._provider = provider
        self._mode = mode
        self._role_cap = role_cap
        self._audit_references = audit_references

    @property
    def identity(self) -> ConfiguredJudgeIdentity:
        provider = self._provider.provider_id
        return ConfiguredJudgeIdentity(
            provider, JUDGE_EVIDENCE_SOURCES[provider], self._provider.model_id
        )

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
        source_sha256: str | None = None,
        deadline: float | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> JudgeSession:
        return JudgeSession(
            identity=self.identity,
            request_id=request_id,
            ledger_sha256=ledger_sha256,
            original_prompt_sha256=original_prompt_sha256,
            allow_cloud=allow_cloud is True,
            source_sha256=source_sha256,
            deadline=deadline,
            cancelled=cancelled,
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
                    owner_run_id=owner_run_id,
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
                    owner_run_id=owner_run_id,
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
            proofs = dict(session.proofs)
        try:
            if self.identity != session.identity:
                raise JudgeReceiptError("the session belongs to another judge")
            receipt = JudgeExecutionReceipt.model_validate(
                {
                    "provider_id": self.identity.provider_id,
                    "evidence_source": self.identity.evidence_source,
                    "request_id": session.request_id,
                    "ledger_sha256": session.ledger_sha256,
                    "original_prompt_sha256": session.original_prompt_sha256,
                    "model_id": session.identity.model_id,
                    "calls": records,
                }
            )
        except ValueError:
            raise JudgeReceiptError("the judge calls do not form a receipt") from None
        try:
            provider = self._provider
            if self.identity.provider_id != PROVIDER_GEMINI:
                rows = cast("OpenAIVlmProvider | ClaudeVlmProvider", provider).booked_judge_calls(
                    session.request_id
                )
                booked = {
                    hashlib.sha256(call_id.encode()).hexdigest(): pair
                    for call_id, pair in rows.items()
                }
                if set(booked) != {item.call_id_sha256 for item in records} or any(
                    booked[item.call_id_sha256][0] != item.wire_sha256
                    or proofs.get(item.call_id_sha256) != (item.request_sha256, item.media)
                    or (
                        item.response_sha256 is not None
                        and booked[item.call_id_sha256][1] != item.response_sha256
                    )
                    for item in records
                ):
                    raise JudgeReceiptError("judge call proof differs from its ledger")
                return receipt
            booked_ids = {
                hashlib.sha256(item.encode("utf-8")).hexdigest()
                for item in cast("GeminiVlmProvider", provider).booked_call_ids(session.request_id)
            }
        except JudgeReceiptError:
            raise
        except Exception:
            raise JudgeReceiptError("the judge ledger rows are unreadable") from None
        named = {item.call_id_sha256 for item in records}
        # Both ways: every entry is a row of this stage ledger, and every row the stage booked
        # for this request has an entry (a call that failed in an unexpected way must not vanish
        # from the receipt while the ledger still counts it).
        if not named <= booked_ids:
            raise JudgeReceiptError("a judge call does not name a row of this ledger")
        if not booked_ids <= named:
            raise JudgeReceiptError("a ledger row of this stage has no judge call entry")
        return receipt

    # -- one call -------------------------------------------------------------------------------

    def _call(
        self,
        kind: JudgeCallKind,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        schema: Mapping[str, Any],
        timeout_seconds: float | None,
        owner_run_id: str,
    ) -> _Answer:
        session = JUDGE_SESSION.get()
        if session is None or session.identity != self.identity:
            raise GeminiJudgeRefusedError(JUDGE_SESSION_MISSING)
        if session.allow_cloud is not True or not session.original_prompt_sha256:
            raise GeminiJudgeRefusedError(JUDGE_CLOUD_NOT_ALLOWED)
        if not session.current():
            raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED)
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
        hosted = self.identity.provider_id != PROVIDER_GEMINI
        if hosted:
            if owner_run_id != judge_owner_run_id(session.request_id, kind):
                raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED)
            if kind == KIND_AUDIT and (not images or images[0].sha256 != session.source_sha256):
                raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED)
        request_sha256 = hashlib.sha256(
            _canonical(
                {
                    "provider": self.identity.provider_id,
                    "model": self._provider.model_id,
                    "kind": kind,
                    "system": system_text,
                    "user": user_text,
                    "schema": thawed,
                    "images": [list(item) for item in labelled],
                    **(
                        {
                            "request_id": session.request_id,
                            "owner_run_id": owner_run_id,
                            "ledger": session.ledger_sha256,
                            "original": session.original_prompt_sha256,
                            "role": REFERENCE_JUDGE_ROLE,
                            "mode": self._mode,
                        }
                        if hosted
                        else {}
                    ),
                }
            )
        ).hexdigest()

        def invoke(resolved: Any) -> _Answer:
            bound = tuple(
                ProviderImage(
                    item.label, item.media_type, data, item.image_id, (item.width, item.height)
                )
                for item, data in zip(images, resolved, strict=True)
            )
            if hosted and any(
                hashlib.sha256(image.data).hexdigest() != item.sha256
                for image, item in zip(bound, images, strict=True)
            ):
                raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED)
            return asyncio.run(
                self._send(
                    session,
                    kind,
                    system_text,
                    user_text,
                    thawed,
                    request_sha256,
                    bound,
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
        kind: JudgeCallKind,
        system_text: str,
        user_text: str,
        schema: dict[str, Any],
        request_sha256: str,
        images: tuple[ProviderImage, ...],
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.route_a_reply_capture import ReplyCapture

        if self.identity.provider_id != PROVIDER_GEMINI:
            return await self._send_hosted(
                cast("OpenAIVlmProvider | ClaudeVlmProvider", self._provider),
                session,
                kind,
                system_text,
                user_text,
                schema,
                request_sha256,
                images,
                timeout_seconds,
            )
        provider = cast("GeminiVlmProvider", self._provider)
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
                    kind=kind,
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

    async def _send_hosted(
        self,
        provider: OpenAIVlmProvider | ClaudeVlmProvider,
        session: JudgeSession,
        kind: JudgeCallKind,
        system_text: str,
        user_text: str,
        schema: dict[str, Any],
        request_sha256: str,
        images: tuple[ProviderImage, ...],
        timeout_seconds: float | None,
    ) -> _Answer:
        from image_correction.reader_judges import _validate_reader_payload
        from image_correction.route_a_reply_capture import ReplyCapture

        if (
            provider.admission_refusal(
                allow_cloud=session.allow_cloud,
                original_prompt_sha256=session.original_prompt_sha256,
            )
            is not None
        ):
            raise GeminiJudgeRefusedError(JUDGE_NOT_ADMITTED)
        key = hashlib.sha256(f"{kind}\x00{uuid4().hex}".encode()).hexdigest()
        call_id = await provider.call_id(session.request_id, key)
        identity = JobIdentity(
            StageBinding(REFERENCE_JUDGE_ROLE, "edit"), session.original_prompt_sha256
        )
        kwargs: dict[str, Any] = {}
        ledger_id = call_id
        if not isinstance(provider, ClaudeVlmProvider):
            identity = provider.bind_judge_transfers(session.request_id, images)
            ledger_id = f"{provider.reviewed_variant_sha256}:{call_id}-0"
            kwargs["send_once"] = True
        request = ProviderRequest(
            call_id=call_id,
            prompt_revision=kind,
            system_text=system_text,
            user_text=user_text,
            schema=schema,
            images=images,
            identity=identity,
            call_timeout_seconds=timeout_seconds,
            job_is_current=session.current,
        )
        try:
            contract = _judge_contract(
                request, session.original_prompt_sha256, self._audit_references
            )
        except (KeyError, TypeError, ValueError):
            raise GeminiJudgeRefusedError(JUDGE_SETUP_REFUSED) from None

        def validate(payload: Mapping[str, Any]) -> None:
            _validate_reader_payload(payload, schema)
            if contract.validate is not None:
                contract.validate(payload)

        reply = None
        accepted = False
        seen = ReplyCapture()
        try:
            deadline = session.deadline
            if deadline is None:
                raise ProviderSetupError("hosted reference judge needs the planning deadline")
            reply = await provider.complete(
                request,
                validate,
                job_id=session.request_id,
                deadline=deadline,
                role_cap=self._role_cap,
                seen=seen,
                **kwargs,
            )
        finally:
            row = provider.booked_judge_calls(session.request_id).get(ledger_id)
            if row is not None:
                wire_digest, reply_digest = row
                media = tuple(
                    JudgeMediaBinding(
                        original_sha256=item["original_sha256"],
                        transfer_sha256=item["transfer_sha256"],
                    )
                    for item in seen.image_transfers
                )
                accepted = (
                    reply is not None
                    and reply.identity_verified
                    and session.current()
                    and reply.ledger_call_id == ledger_id
                    and reply.request_sha256 == wire_digest
                    and hashlib.sha256(reply.content.encode()).hexdigest()
                    == reply.sha256
                    == reply_digest
                    and tuple(item.original_sha256 for item in media)
                    == tuple(hashlib.sha256(item.data).hexdigest() for item in images)
                )
                call_hash = hashlib.sha256(ledger_id.encode()).hexdigest()
                with session.lock:
                    session.proofs[call_hash] = (request_sha256, media)
                session.add(
                    JudgeCallRecord(
                        kind=kind,
                        prompt_revision=contract.revision,
                        call_id_sha256=call_hash,
                        request_sha256=request_sha256,
                        wire_sha256=wire_digest,
                        media=media,
                        outcome="answered" if accepted else "failed",
                        response_sha256=reply_digest if accepted else None,
                        answering_model_id=provider.model_id if accepted else None,
                        identity_verified=accepted,
                    )
                )
        if row is None or reply is None or not accepted:
            raise GeminiJudgeRefusedError(JUDGE_REPLY_UNSTORABLE)
        return _Answer(reply.content, reply.sha256, provider.model_id)


class _RejectedReplyError(Exception):
    """A billed reply the judge cannot use; the text is kept as evidence by the caller."""

    def __init__(self, code: str, text: str, sha256: str) -> None:
        super().__init__(code)
        self.code = code
        self.text = text
        self.sha256 = sha256


class GeminiReferenceJudge(CloudReferenceJudge):
    """The original Gemini judge and its existing stage-specific admission."""

    def __init__(self, provider: GeminiVlmProvider, *, mode: str, role_cap: int | None) -> None:
        from image_correction.gemini_vlm_provider import GeminiVlmProvider

        modes = GEMINI_VLM_STAGE_MODE_SETS[GEMINI_REFERENCE_JUDGE_STAGE]
        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the reference judge needs a Gemini provider")
        if mode not in modes:
            raise ValueError("the reference judge mode is not one the stage admits")
        if provider.job_modes != modes:
            raise ValueError("the provider is not the reference_judge stage")
        super().__init__(provider, mode=mode, role_cap=role_cap)


def hosted_reference_judge_from_settings(resolved: Any) -> CloudReferenceJudge:
    """Compose the registered Claude or OpenAI edit judge and its reviewed window."""
    identity = configured_judge_identity(resolved)
    if identity is None or identity.provider_id not in (PROVIDER_CLAUDE, PROVIDER_OPENAI):
        raise ValueError("the profile does not enable a hosted reference judge")
    references = resolved.settings.correction.references
    provider_id = identity.provider_id
    role: ClaudeCallRole | None
    if provider_id == PROVIDER_CLAUDE:
        from image_correction.claude_settings import CLAUDE_REFERENCE_JUDGE_ROLE

        role = CLAUDE_REFERENCE_JUDGE_ROLE
        decision = resolved.settings.claude.escalation.primary_vlm_arm.authorizing_decision
    else:
        role = None
        decision = resolved.settings.openai_vlm.window.authorizing_decision
    provider = provider_from_registry(
        provider_id,
        resolved,
        ProviderBuild(
            model_id=identity.model_id,
            call_prefix=f"{provider_id}-reference-judge",
            claude_role=role,
            arm_role=REFERENCE_JUDGE_ROLE,
            window_key=decision,
            backend_role=REFERENCE_JUDGE_ROLE,
            stage_identity=StageBinding(REFERENCE_JUDGE_ROLE, "edit") if role is None else None,
        ),
    )
    judge = CloudReferenceJudge(
        cast("OpenAIVlmProvider | ClaudeVlmProvider", provider),
        mode="edit",
        role_cap=references.judge_max_calls_per_job,
        audit_references=references.max_audit_reference_images,
    )
    if judge.identity != identity:
        raise ValueError("the hosted reference judge does not match the profile identity")
    return judge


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
