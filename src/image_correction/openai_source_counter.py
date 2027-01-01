"""Method B's OpenAI SOURCE counter (decisions 317(3), 1210, 1214).

The OpenAI twin of ``count_source_counter.GeminiSourceCounter``: one ``count_source`` call per
target with the SOURCE picture and the blind entity text. The reading can only refuse a relative
COUNT (the qualified route must read the same number), so this role never attests.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import time
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from .audit_receipt import LiveGeneratedSource
from .count_source import (
    CountSourceRecord,
    CountSourceStatus,
    SourceCounterIdentity,
    counter_picture,
)
from .count_source_counter import (
    _SOURCE_LABEL,
    _SYSTEM_TEXT,
    SOURCE_COUNT_REVISION,
    SOURCE_COUNT_SCHEMA,
    SourceCountExpiredError,
    SourceImage,
    _answered,
    _handoff_deadline,
    _job_active,
    _record,
    parse_source_count,
    source_count_user_text,
)
from .openai_vlm_settings import SOURCE_COUNT_STAGE, CallAdmission, JobKey, StageContract
from .qwen_client import JsonStructureError, parse_single_json_object
from .requirement_ledger import PlannerEscalationFailureCode
from .requirement_planner import PlannerProviderError
from .route_a_reply_capture import ReplyCapture
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings
    from .openai_vlm_provider import OpenAIVlmProvider, StageImage

# Protocol-bound: the ledger refused the reservation, so no later target can be read either.
_BUDGET_REFUSALS: Final = frozenset(
    {
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
    }
)


class SourceCountCodec:
    """Accept only the fixed SOURCE count prompt around one entity text."""

    @property
    def schemas(self) -> tuple[dict[str, Any], ...]:
        return (dict(SOURCE_COUNT_SCHEMA),)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        text = request.user_text
        try:
            entity = parse_single_json_object(text, len(text.encode("utf-8"))).get("entity")
        except JsonStructureError:
            raise ValueError("OpenAI source count request is not one JSON object") from None
        if (
            admission.role != SOURCE_COUNT_STAGE
            or request.prompt_revision != SOURCE_COUNT_REVISION
            or request.system_text != _SYSTEM_TEXT
            or request.schema != SOURCE_COUNT_SCHEMA
            or type(entity) is not str
            or not entity.strip()
            or request.user_text != source_count_user_text(entity)
            or tuple(image.label for image in request.images) != (_SOURCE_LABEL,)
        ):
            raise ValueError("OpenAI source count request differs from its codec")

        def validate(value: Mapping[str, Any]) -> None:
            parse_source_count(value)

        return StageContract(
            SOURCE_COUNT_REVISION,
            _SYSTEM_TEXT,
            self.schemas[0],
            (_SOURCE_LABEL,),
            validate,
        )


class OpenAISourceCounter:
    """``source_counter: openai``: one ledger-budgeted ``count_source`` call per target, in order.

    No call is made when the job forbids the cloud, when its original prompt digest is missing or
    not granted, when a linked edit has no live proof of its generated SOURCE, or inside a running
    event loop: ``counter_refused``, and every later target is refused too (a partial read never
    attests). A provider failure, an invalid reply or a late answer is ``counter_failed``.
    """

    def __init__(
        self,
        identity: SourceCounterIdentity,
        provider: OpenAIVlmProvider,
        *,
        max_calls_per_job: int,
        timeout_seconds: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if identity.kind != PROVIDER_OPENAI:
            raise ValueError("the openai source counter needs an openai identity")
        if (provider.stage.role, provider.stage.mode) != (SOURCE_COUNT_STAGE, "edit"):
            raise ValueError("the openai source counter needs its own OpenAI role")
        if type(max_calls_per_job) is not int or max_calls_per_job < 1:
            raise ValueError("the OpenAI source count per-job cap must be a positive integer")
        if (
            type(timeout_seconds) is not float
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("the OpenAI source count timeout must be finite and positive")
        self._identity = identity
        self._provider = provider
        self._max_calls_per_job = max_calls_per_job
        self._timeout = timeout_seconds
        self._monotonic = monotonic

    @property
    def identity(self) -> SourceCounterIdentity:
        return self._identity

    def count(
        self,
        targets: Sequence[tuple[str, str]],
        *,
        job_id: str,
        source: SourceImage,
        allow_cloud: bool,
        deadline_monotonic: float,
        attempts: Mapping[str, int] | None = None,
        original_prompt_sha256: str | None = None,
    ) -> tuple[CountSourceRecord, ...]:
        items = tuple(targets)
        if not items:
            return ()
        started = self._monotonic()

        def record(
            target: tuple[str, str], status: CountSourceStatus, **extra: Any
        ) -> CountSourceRecord:
            return _record(
                self._identity,
                job_id=job_id,
                source_sha256=source.sha256,
                target=target,
                status=status,
                started=started,
                monotonic=self._monotonic,
                **extra,
            )

        if (
            allow_cloud is not True
            or type(original_prompt_sha256) is not str
            or not original_prompt_sha256
        ):
            return tuple(record(target, "counter_refused") for target in items)
        records: list[CountSourceRecord] = []
        for index, target in enumerate(items):
            outcome = self._one(
                target,
                job_id,
                source,
                deadline_monotonic,
                record,
                0 if attempts is None else attempts.get(target[0], 0),
                original_prompt_sha256,
            )
            records.append(outcome)
            if outcome.status == "counter_refused":
                records.extend(record(item, "counter_refused") for item in items[index + 1 :])
                break
        return tuple(records)

    def _produced(
        self, job_id: str, original_prompt_sha256: str, source: SourceImage, image: ProviderImage
    ) -> Mapping[int, StageImage]:
        """The runtime SOURCE of a linked edit, or nothing when the grant lists its digest.

        Safety-bound: the proof must name this job and these bytes. The transport compares its
        generation with the linked parent, and the generation service guards the debit.
        """

        from .openai_vlm_provider import StageImage

        if not self._provider.awaits_source(original_prompt_sha256):
            return {}
        generated = source.generated_source
        if (
            type(generated) is not LiveGeneratedSource
            or generated.guard is None
            or not generated.proof.binds(
                job_id=job_id, source_sha256=hashlib.sha256(image.data).hexdigest()
            )
        ):
            raise ProviderSetupError("the generated SOURCE has no live proof")
        origin = JobKey(mode="generate", original_sha256=generated.proof.generation_prompt_sha256)
        return {0: StageImage(job_id, origin, "source", 0, image, generated_source=generated)}

    def _one(
        self,
        target: tuple[str, str],
        job_id: str,
        source: SourceImage,
        deadline_monotonic: float,
        record: Callable[..., CountSourceRecord],
        attempt: int,
        original_prompt_sha256: str,
    ) -> CountSourceRecord:
        active = _job_active(deadline_monotonic, self._monotonic)
        if not active():
            return record(target, "counter_unavailable")
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # A synchronous counter inside a running loop would block it for the whole call.
            return record(target, "counter_refused")
        # A re-ask of an unanswered target is a new ledger call under the same per-job cap.
        id_parts: tuple[str, ...] = (source.sha256, target[0])
        if attempt > 0:
            id_parts += (f"attempt-{attempt}",)
        image = ProviderImage(_SOURCE_LABEL, source.media_type, source.data)
        seen = ReplyCapture()

        async def call() -> Any:
            provider = self._provider
            refusal = provider.admission_refusal(
                allow_cloud=True, original_prompt_sha256=original_prompt_sha256
            )
            if refusal is not None:
                raise ProviderSetupError(refusal)
            identity = provider.bind_transfers(
                job_id=job_id,
                produced=self._produced(job_id, original_prompt_sha256, source, image),
            )
            request = ProviderRequest(
                call_id=await provider.call_id(
                    job_id, hashlib.sha256("\x00".join(id_parts).encode("utf-8")).hexdigest()
                ),
                prompt_revision=SOURCE_COUNT_REVISION,
                system_text=_SYSTEM_TEXT,
                user_text=source_count_user_text(target[1]),
                schema=dict(SOURCE_COUNT_SCHEMA),
                images=(image,),
                identity=identity,
            )
            return await provider.complete(
                request,
                parse_source_count,
                job_id=job_id,
                deadline=_handoff_deadline(deadline_monotonic, self._timeout, self._monotonic),
                role_cap=self._max_calls_per_job,
                seen=seen,
                # The transport asks the first before its send, the ledger the second before
                # its debit.
                is_active=active,
                dispatch_is_active=active,
            )

        try:
            reply = asyncio.run(call())
        except SourceCountExpiredError:
            return record(target, "counter_unavailable")
        except ProviderSetupError:
            # The transport reports a job that expired during its setup as a setup refusal.
            return record(target, "counter_refused" if active() else "counter_unavailable")
        except PlannerProviderError as error:
            refused = error.escalation_failure_code in _BUDGET_REFUSALS
            return record(target, "counter_refused" if refused else "counter_failed")
        except (Exception, asyncio.CancelledError):
            # ``asyncio.run`` owns this private loop, so a cancelled SDK call is this target's
            # failed call, never the caller's cancellation.
            return record(target, "counter_failed")
        if not active() or reply.identity_verified is not True:
            return record(target, "counter_failed")
        picture = counter_picture(seen.image_transfers, source_sha256=source.sha256)
        if picture is None:
            return record(target, "counter_failed")
        try:
            count = parse_source_count(
                # The transport already capped these bytes.
                parse_single_json_object(reply.content, len(reply.content.encode("utf-8")))
            )
        except Exception:
            return record(target, "counter_failed", response_sha256=reply.sha256)
        return record(
            target, _answered(count), count=count, response_sha256=reply.sha256, picture=picture
        )

    def picture_held(self, record: CountSourceRecord) -> bool:
        # The OpenAI ledger row holds the reply digest but no picture digest, so it cannot prove
        # the picture of an earlier count: the target is asked again within the configured caps.
        del record
        return False


def openai_source_counter_from_settings(
    resolved: ResolvedRuntimeSettings, identity: SourceCounterIdentity
) -> OpenAISourceCounter:
    """Compose the configured counter. No credential is read and nothing is sent until it counts."""

    from .openai_audit_enhancement import role_provider

    block = resolved.settings.count_verification
    limits = None if block is None else block.openai_source
    if limits is None:  # Unreachable: the validator requires the block for this counter.
        raise ValueError("count_verification.openai_source is not configured")
    try:
        provider = role_provider(resolved, SOURCE_COUNT_STAGE, "edit")
    except ProviderSetupError as error:
        raise ValueError(str(error)) from None
    return OpenAISourceCounter(
        identity,
        provider,
        max_calls_per_job=limits.max_calls_per_job,
        timeout_seconds=float(limits.timeout_seconds),
    )


__all__ = ["OpenAISourceCounter", "SourceCountCodec", "openai_source_counter_from_settings"]
