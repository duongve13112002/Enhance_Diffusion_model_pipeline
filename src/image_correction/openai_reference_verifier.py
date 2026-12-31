"""The OpenAI reference verifier: the first check, its refills and the second look (R-261).

A synchronous ``ReferenceVerifyCallable`` for the profile value
``generation_pipeline.retrieval.reference_verification.provider_id = openai`` (decision 1151).
Every call books the role ``reference_verifier`` of the one ``openai_vlm`` window.

Fail-closed invariant (an allowlist): a request leaves only when the job allows cloud use, its
original prompt is registered for the role, the text is exactly what the profile's templates and
the two stage builders produce for that prompt, and every picture fills a granted runtime slot.
The stages check the media authority of each picture before they call. A reply is returned only
after the stage's own strict parser accepted it and the provider proved the answering model.
Every other case raises ``ReferenceVerifierError`` with a closed code. Nothing falls back to
another provider, and a verdict here never passes a job: it admits a reference or can only lower
a requirement row.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from functools import partial
from typing import TYPE_CHECKING, Any, Final

from . import generation_reference_second_look as second_look
from . import generation_reference_verification as first_check
from .claude_reference_verifier import CANDIDATE_LABEL
from .concept_selection_schema import JOB_NOT_REGISTERED, WINDOW_EXHAUSTED
from .generation_reference_verification import (
    ReferenceVerifierError,
    ReferenceVerifyCallable,
    VerifierReply,
)
from .openai_audit_enhancement import role_provider
from .openai_vlm_provider import OpenAIVlmProvider, StageImage, _document
from .openai_vlm_settings import (
    REFERENCE_STAGE,
    CallAdmission,
    JobKey,
    RuntimeSlot,
    StageContract,
)
from .requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from .requirement_planner import PlannerProviderError
from .route_a_reply_capture import ReplyCapture
from .verifier_attestation import verifier_may_attest
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings
    from .qwen_client import InlineImageAttachment

_REFERENCE_LABEL: Final = "REFERENCE:"
_ROSTER_ID: Final = re.compile(r"R[1-9][0-9]*")
# Protocol-bound closed failure codes (the job record carries ``vlm_<code>``).
CODE_SETUP_REFUSED: Final = "openai_setup_refused"
CODE_FAILED: Final = "openai_failed"
CODE_IN_EVENT_LOOP: Final = "openai_in_event_loop"
CODE_MODEL_UNVERIFIED: Final = "model_unverified"
_BUDGET_CODES: Final[Mapping[PlannerEscalationFailureCode, str]] = {
    PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED: WINDOW_EXHAUSTED,
    PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED: "usd_budget_exhausted",
    PlannerEscalationFailureCode.BUDGET_EXHAUSTED: "budget_exhausted",
    PlannerEscalationFailureCode.OUTPUT_TRUNCATED: "output_truncated",
}
_OUTCOME_CODES: Final[Mapping[PlannerAttemptOutcome, str]] = {
    PlannerAttemptOutcome.DEADLINE_EXCEEDED: "deadline_exceeded",
    PlannerAttemptOutcome.RATE_LIMITED: "rate_limited",
    PlannerAttemptOutcome.SAFETY_BLOCKED: "safety_blocked",
    PlannerAttemptOutcome.PROVIDER_FAILURE: "provider_failure",
    PlannerAttemptOutcome.RESPONSE_FAILURE: "response_failure",
}


class ReferenceCodec:
    """Rebuild the exact request of either stage from the profile and refuse anything else."""

    def __init__(self, settings: RuntimeSettings) -> None:
        pipeline = settings.generation_pipeline
        if pipeline is None:
            raise ValueError("the OpenAI reference verifier needs the generation pipeline")
        self._check = pipeline.retrieval.reference_verification
        look = self._check.second_look
        self.schemas: tuple[dict[str, Any], ...] = (
            first_check.response_schema(
                [f"R{i}" for i in range(1, self._check.max_references_per_call + 1)]
            ),
        )
        if look.mode == "on":
            self.schemas += (
                second_look.response_schema(
                    [f"Q{i}" for i in range(1, look.max_rows_per_call + 1)],
                    look.max_reason_characters,
                ),
            )

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        payload = _document(request.user_text.encode())
        original = payload.get("request_text")
        if (
            type(original) is not str
            or hashlib.sha256(original.encode()).hexdigest() != admission.original_sha256
        ):
            raise ValueError("the reference check belongs to another prompt")
        build = {
            "generation_reference_verification": self._first_check,
            "generation_reference_second_look": self._second_look,
        }[payload["task"]]
        text, contract = build(payload, original)
        if request.user_text != text:
            raise ValueError("the reference check text is not the stage's own")
        return contract

    def _first_check(self, payload: dict[str, Any], original: str) -> tuple[str, StageContract]:
        rows = [(row["reference_id"], row["subject"], row["keywords"]) for row in payload["images"]]
        ids = [row[0] for row in rows]
        if (
            not 0 < len(ids) <= self._check.max_references_per_call
            or len(set(ids)) != len(ids)
            or any(_ROSTER_ID.fullmatch(item) is None for item in ids)
        ):
            raise ValueError("invalid reference roster")
        template = first_check.reference_verify_template(self._check.template_id)

        def validate(reply: Mapping[str, Any]) -> None:
            if first_check.parse_verdicts(_text(reply), ids) is None:
                raise ValueError("invalid reference verdicts")

        return first_check.verification_user_text(
            original, payload["requirements"], rows
        ), StageContract(
            template.template_id,
            template.system,
            first_check.response_schema(ids),
            tuple(_REFERENCE_LABEL + item for item in ids),
            validate,
        )

    def _second_look(self, payload: dict[str, Any], original: str) -> tuple[str, StageContract]:
        look = self._check.second_look
        rows = [
            (row["row_id"], row["requirement_text"], row["reference_positions"])
            for row in payload["rows"]
        ]
        subjects = [row["subject"] for row in payload["images"][1:]]
        ids = [f"Q{i}" for i in range(1, len(rows) + 1)]
        # Position 1 is the candidate. Every picture sent must belong to a row, and every row
        # must name at least one of them.
        shown = {position for _, _, positions in rows for position in positions}
        if (
            look.mode != "on"
            or not 0 < len(rows) <= look.max_rows_per_call
            or [row[0] for row in rows] != ids
            or any(not positions for _, _, positions in rows)
            or not subjects
            or shown != set(range(2, len(subjects) + 2))
        ):
            raise ValueError("invalid second look rows")

        def validate(reply: Mapping[str, Any]) -> None:
            if second_look.parse_readings(_text(reply), ids, look.max_reason_characters) is None:
                raise ValueError("invalid second look readings")

        return second_look.user_text(original, rows, subjects), StageContract(
            look.template_id,
            second_look.TEMPLATES[look.template_id],
            second_look.response_schema(ids, look.max_reason_characters),
            (
                CANDIDATE_LABEL,
                *(f"{_REFERENCE_LABEL}REF{i}" for i in range(1, len(subjects) + 1)),
            ),
            validate,
        )


def _text(reply: Mapping[str, Any]) -> str:
    return json.dumps(reply, ensure_ascii=False, separators=(",", ":"))


class OpenAIReferenceVerifier:
    """One metered call per verification call, safe to share between jobs in worker threads."""

    def __init__(self, provider: OpenAIVlmProvider, settings: RuntimeSettings) -> None:
        pipeline = settings.generation_pipeline
        if pipeline is None or provider.stage.role != REFERENCE_STAGE:
            raise ProviderSetupError("the OpenAI provider serves another stage")
        role_cap = pipeline.reference_role_calls(PROVIDER_OPENAI)
        if role_cap is None:
            raise ProviderSetupError("the OpenAI reference verifier needs a finite call limit")
        check = pipeline.retrieval.reference_verification
        if check.second_look.mode == "on" and any(
            RuntimeSlot(runtime="candidate") not in grant.receipts(REFERENCE_STAGE)
            for grant in provider._ledger.jobs.values()
            if REFERENCE_STAGE in grant.roles
        ):
            raise ProviderSetupError("the second look needs a candidate slot in every OpenAI grant")
        self._provider = provider
        self._role_cap = role_cap
        self._revisions = {
            first_check.reference_verify_template(check.template_id).system: check.template_id,
            second_look.TEMPLATES[check.second_look.template_id]: check.second_look.template_id,
        }
        # The digest admitted in the calling context. A refusal clears it, so a refused job never
        # rides on an earlier admission.
        self._admitted: ContextVar[str | None] = ContextVar(
            "openai_reference_admitted", default=None
        )
        self.model_id = provider.model_id

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        """The closed code of a job this verifier may not serve, else ``None``. Sends nothing."""

        self._admitted.set(None)
        refusal = self._provider.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )
        if refusal is None:
            self._admitted.set(original_prompt_sha256)
        return refusal

    def with_cancellation(self, cancelled: Callable[[], bool]) -> ReferenceVerifyCallable:
        return partial(self, cancelled=cancelled)

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        cancelled: Callable[[], bool] | None = None,
    ) -> VerifierReply:
        original = self._admitted.get()
        if original is None:
            raise ReferenceVerifierError(JOB_NOT_REGISTERED)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # A synchronous call inside a running loop would block it for the whole call.
            raise ReferenceVerifierError(CODE_IN_EVENT_LOOP)
        try:
            # One event loop per call: no loop or client outlives it, and no two jobs share one.
            return asyncio.run(
                self._call(
                    original,
                    system_text=system_text,
                    user_text=user_text,
                    images=tuple(images),
                    job_id=owner_run_id,
                    schema=response_schema,
                    timeout_seconds=timeout_seconds,
                    is_active=None if cancelled is None else lambda: not cancelled(),
                )
            )
        except ReferenceVerifierError:
            raise
        except ProviderSetupError:
            raise ReferenceVerifierError(CODE_SETUP_REFUSED) from None
        except Exception:
            raise ReferenceVerifierError(CODE_FAILED) from None

    async def _call(
        self,
        original: str,
        *,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        job_id: str,
        schema: Mapping[str, Any],
        timeout_seconds: float,
        is_active: Callable[[], bool] | None,
    ) -> VerifierReply:
        provider = self._provider
        # The provider binds an admission to the task that sends, so admit again inside this one.
        refusal = provider.admission_refusal(allow_cloud=True, original_prompt_sha256=original)
        if refusal is not None:
            raise ReferenceVerifierError(refusal)
        sent = tuple(_provider_image(item) for item in images)
        origin = JobKey(mode=provider.stage.mode, original_sha256=original)
        identity = provider.bind_transfers(
            job_id=job_id,
            produced={
                index: StageImage(
                    job_id,
                    origin,
                    "candidate" if image.label == CANDIDATE_LABEL else "reference",
                    index,
                    image,
                )
                for index, image in enumerate(sent)
            },
        )
        # Everything that tells two calls of one job apart, so a refill never reuses the
        # reservation of the first check.
        key = hashlib.sha256(
            "\x00".join(
                [
                    system_text,
                    user_text,
                    json.dumps(schema, sort_keys=True, separators=(",", ":")),
                    *(f"{item.label}\x01{item.image_id}\x01{item.sha256}" for item in images),
                ]
            ).encode()
        ).hexdigest()
        call_id = await provider.call_id(job_id, key)
        seen = ReplyCapture()
        texts: list[str] = []
        try:
            reply = await provider.complete(
                ProviderRequest(
                    call_id,
                    self._revisions.get(system_text, ""),
                    system_text,
                    user_text,
                    dict(schema),
                    sent,
                    identity=identity,
                ),
                lambda _: None,
                job_id=job_id,
                deadline=asyncio.get_running_loop().time() + timeout_seconds,
                role_cap=self._role_cap,
                seen=seen,
                capture_text=texts.append,
                is_active=is_active,
            )
        except PlannerProviderError as error:
            code = (
                _OUTCOME_CODES.get(error.outcome, CODE_FAILED)
                if error.escalation_failure_code is None
                else _BUDGET_CODES.get(error.escalation_failure_code, CODE_FAILED)
            )
            text = next(iter(texts), None)
            raise ReferenceVerifierError(
                code,
                () if text is None else (_reply_sha256(text),),
                # The stage's own parser names the defect of a refused reply.
                None if text is None else ReplyCapture(text=text),
                call_id=call_id,
                image_transfers=_image_transfers(seen, images),
            ) from None
        except ProviderSetupError:
            raise ReferenceVerifierError(
                CODE_SETUP_REFUSED, call_id=call_id, image_transfers=_image_transfers(seen, images)
            ) from None
        if not reply.identity_verified:
            raise ReferenceVerifierError(
                CODE_MODEL_UNVERIFIED,
                (reply.sha256,),
                call_id=call_id,
                image_transfers=_image_transfers(seen, images),
            )
        return VerifierReply(
            content=reply.content,
            sha256=reply.sha256,
            model=provider.model_id,
            image_transfers=_image_transfers(seen, images),
            call_id=call_id,
        )


def _image_transfers(
    seen: ReplyCapture, images: tuple[InlineImageAttachment, ...]
) -> tuple[Mapping[str, Any], ...]:
    if not seen.image_transfers:
        return ()
    # The job record names pictures by id. The index, receipt and role stay in the call evidence.
    return tuple(
        {
            "image_id": item.image_id,
            **{name: record[name] for name in record if name not in ("index", "receipt", "role")},
        }
        for item, record in zip(images, seen.image_transfers, strict=True)
    )


def _provider_image(item: InlineImageAttachment) -> ProviderImage:
    if hashlib.sha256(item.data).hexdigest() != item.sha256:
        raise ProviderSetupError("OpenAI reference bytes changed")
    return ProviderImage(
        item.label if item.label == CANDIDATE_LABEL else _REFERENCE_LABEL + item.label,
        item.media_type,
        item.data,
    )


def _reply_sha256(text: str) -> str:
    # A lone surrogate has no UTF-8 form. Such a reply is refused, and its digest names the
    # escaped text.
    return hashlib.sha256(text.encode("utf-8", "backslashreplace")).hexdigest()


def openai_reference_verifier_from_settings(
    resolved: ResolvedRuntimeSettings,
) -> OpenAIReferenceVerifier:
    """Compose the verifier of a profile. Reads no credential and sends nothing."""

    if not verifier_may_attest(PROVIDER_OPENAI, resolved.settings.verification.attesting_providers):
        raise ProviderSetupError(
            "reference_verifier_not_listed: openai is not in verification.attesting_providers"
        )
    # Protocol-bound: the check and the second look run in generation jobs only.
    return OpenAIReferenceVerifier(
        role_provider(resolved, REFERENCE_STAGE, "generate"), resolved.settings
    )
