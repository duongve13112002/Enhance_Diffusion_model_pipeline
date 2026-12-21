"""The configured, provider-neutral model route of the identity judgement (decision 950, R-261).

``generation_pipeline.acceptance.identity_judge`` names the VLM provider that judges whether a
candidate shows each sent reference's identity. Acceptance still calls one ``JudgeCallable``
(``run_identity_judgement``); this module builds that callable for a job from one provider call
(the local stage client, the Claude reference verifier or the Gemini verifier: the same
``ReferenceVerifyCallable`` shape every other cloud stage uses), so no acceptance code knows a
provider.

Fail-closed invariant (an allowlist): a judge call returns text only when the job allows the
provider (admission), the job's identity call cap and the call deadline admit it, every image may
leave the process for a cloud provider, the call succeeded and its reply is a digest-bound text of
one consistent model. Every other case raises inside the judge, so ``run_identity_judgement``
marks that call's keywords ``unknown`` (never ``match``): a refused admission, a missing grant, an
exceeded cap, an expired deadline, a refusal, a timeout or any transport failure, an unbound reply
and a model that changed within the job. Nothing here matches words (decision 576): the verdict
is the model's, parsed strictly by ``auto_reference_audit``.

The module is never imported by ``config.py`` (evidence hash scopes) and imports no acceptance
code. What judged is recorded per candidate (``IdentityJudgeRecord``: provider, answering model,
call count and closed failure codes) and travels with the identity evidence into the job record.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.auto_reference_audit import JudgeCallable, JudgeReplyError, inline_judgement
from image_correction.call_limits import admits
from image_correction.config import GenerationIdentityJudgeSettings
from image_correction.generation_media_authority import (
    CLOUD_MEDIA_NOT_AUTHORIZED,
    GenerationMediaAuthority,
    external_media_permitted,
)
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    ReferenceVerifyCallable,
    VerifierReply,
)
from image_correction.qwen_client import InlineImageAttachment
from image_correction.vlm_backends import VlmBackendDefinition, backend_image_refusal
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL

# Protocol-bound closed failure codes of a call without a usable reply.
ADMISSION_REFUSED_PREFIX: Final = "admission_"
REFERENCE_NOT_RELEASABLE: Final = "reference_not_releasable"
CALL_CAP_REACHED: Final = "call_cap_reached"
DEADLINE_EXPIRED: Final = "deadline_expired"
CALL_FAILED: Final = "call_failed"
REPLY_UNBOUND: Final = "reply_unbound"
MODEL_INCONSISTENT: Final = "model_inconsistent"
_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
# Protocol-bound: the most failure codes one candidate's record keeps (distinct, in order).
_MAX_RECORDED_FAILURES: Final = 8
# Protocol-bound: the answering-model text a reply may report.
_MAX_MODEL_CHARACTERS: Final = 256


class IdentityCallRefusedError(RuntimeError):
    """The judge did not make a call; ``code`` is the closed reason (the call is ``unknown``)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class IdentityJudgeRecord:
    """What judged the identity of one candidate: the provider, the answering model (``None``
    when no call was answered), the calls attempted and the distinct closed failure codes."""

    provider_id: str
    model_id: str | None
    calls: int
    failures: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not isinstance(self.provider_id, str)
            or not self.provider_id
            or (
                self.model_id is not None
                and (
                    not isinstance(self.model_id, str)
                    or not 1 <= len(self.model_id) <= _MAX_MODEL_CHARACTERS
                )
            )
            or type(self.calls) is not int
            or self.calls < 0
            or not isinstance(self.failures, tuple)
            or len(self.failures) > _MAX_RECORDED_FAILURES
            or any(not isinstance(item, str) or not _CODE.fullmatch(item) for item in self.failures)
        ):
            raise ValueError("an identity judge record outside its vocabulary")

    def record(self) -> dict[str, Any]:
        """The job-record row (ids, counts and closed codes only)."""

        row: dict[str, Any] = {"provider_id": self.provider_id, "calls": self.calls}
        if self.model_id is not None:
            row["model_id"] = self.model_id
        if self.failures:
            row["failures"] = list(self.failures)
        return row


@dataclass(slots=True)
class IdentityJudgeBudget:
    """The mutable state of one job's identity judgement: calls made and the model seen.

    One instance serves every candidate of a job, so ``max_calls_per_job`` is per job."""

    calls: int = 0
    model: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass(slots=True)
class _CandidateRecord:
    calls: int = 0
    model: str | None = None
    failures: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class IdentityJudgeRoute:
    """The composed identity judge of a profile: its settings, the provider's call and (cloud
    only) its admission rule, plus the per-job budgets (one mapping that outlives every accept
    pass of a job, so the call cap is per job)."""

    settings: GenerationIdentityJudgeSettings
    call: ReferenceVerifyCallable
    admission: Callable[..., str | None] | None = None
    budgets: dict[str, IdentityJudgeBudget] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    backend: VlmBackendDefinition | None = None

    def bind(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        remaining_seconds: Callable[[], float] | None,
        media_authority: GenerationMediaAuthority | None = None,
    ) -> BoundIdentityJudge:
        """The ``JudgeCallable`` of one job's acceptance pass (``remaining_seconds`` is ``None``
        for a job without a deadline: each call is then bounded by ``timeout_seconds`` alone)."""

        with self.lock:
            budget = self.budgets.setdefault(job_id, IdentityJudgeBudget())
        return BoundIdentityJudge(
            self,
            budget,
            job_id=job_id,
            allow_cloud=allow_cloud,
            original_prompt_sha256=original_prompt_sha256,
            remaining_seconds=remaining_seconds,
            media_authority=media_authority,
        )

    def release(self, job_id: str) -> None:
        with self.lock:
            self.budgets.pop(job_id, None)


class BoundIdentityJudge:
    """One job's judge: a ``JudgeCallable`` that records what judged each candidate."""

    def __init__(
        self,
        route: IdentityJudgeRoute,
        budget: IdentityJudgeBudget,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        remaining_seconds: Callable[[], float] | None,
        media_authority: GenerationMediaAuthority | None,
    ) -> None:
        self._route = route
        self._budget = budget
        self._job_id = job_id
        self._allow_cloud = allow_cloud
        self._original_prompt_sha256 = original_prompt_sha256
        self._remaining_seconds = remaining_seconds
        self._media_authority = media_authority
        self._records: dict[str, _CandidateRecord] = {}

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
    ) -> tuple[str, str]:
        record = self._records.setdefault(owner_run_id, _CandidateRecord())
        settings = self._route.settings
        cloud = settings.provider_id != PROVIDER_LOCAL
        try:
            self._admit(images, cloud=cloud)
            seconds = float(settings.timeout_seconds)
            if self._remaining_seconds is not None:
                seconds = min(seconds, self._remaining_seconds())
            if seconds <= 0:
                raise IdentityCallRefusedError(DEADLINE_EXPIRED)
            with self._budget.lock:
                if not admits(self._budget.calls + 1, settings.max_calls_per_job):
                    raise IdentityCallRefusedError(CALL_CAP_REACHED)
                self._budget.calls += 1
            record.calls += 1
            reply = self._route.call(
                system_text=system_text,
                user_text=user_text,
                images=tuple(images),
                owner_run_id=owner_run_id,
                response_schema=response_schema,
                timeout_seconds=seconds,
            )
            if not _bound(reply):
                raise IdentityCallRefusedError(REPLY_UNBOUND)
            with self._budget.lock:
                if self._budget.model is not None and reply.model != self._budget.model:
                    raise IdentityCallRefusedError(MODEL_INCONSISTENT)
                self._budget.model = reply.model
            record.model = reply.model
        except IdentityCallRefusedError as error:
            self._note(record, error.code)
            raise
        except JudgeReplyError as error:
            self._note(record, f"vlm_{error.code}")
            raise
        except ReferenceVerifierError as error:
            self._note(record, f"vlm_{error.code}")
            raise
        except Exception:
            # Lost reference authority is not a failed call: it propagates unchanged and is
            # recorded as a plain call failure (the judgement driver re-raises it).
            self._note(record, CALL_FAILED)
            raise
        return reply.content, reply.sha256

    def _admit(self, images: Sequence[InlineImageAttachment], *, cloud: bool) -> None:
        provider = self._route.settings.provider_id
        if self._route.backend is not None and self._route.backend.provider != provider:
            raise IdentityCallRefusedError(CLOUD_MEDIA_NOT_AUTHORIZED)
        capacity = backend_image_refusal(self._route.backend, len(images))
        if capacity is not None:
            raise IdentityCallRefusedError(capacity)
        if not cloud:
            return
        admission = self._route.admission
        refusal = (
            None
            if admission is None
            else admission(
                allow_cloud=self._allow_cloud, original_prompt_sha256=self._original_prompt_sha256
            )
        )
        if refusal is not None:
            code = f"{ADMISSION_REFUSED_PREFIX}{refusal}"[:48]
            raise IdentityCallRefusedError(code if _CODE.fullmatch(code) else "admission_refused")
        if any(isinstance(item.content, AutomaticReferenceImage) for item in images):
            # A guarded automatic reference has no byte accessor and no cloud release.
            raise IdentityCallRefusedError(REFERENCE_NOT_RELEASABLE)
        if (
            provider not in (PROVIDER_CLAUDE, PROVIDER_GEMINI)
            or admission is None
            or self._allow_cloud is not True
            or len(images) < 2
            or any(hashlib.sha256(item.data).hexdigest() != item.sha256 for item in images)
            or not external_media_permitted(
                self._media_authority,
                job_id=self._job_id,
                prompt_sha256=self._original_prompt_sha256,
                references=(item.sha256 for item in images[1:]),
                candidate=images[0].sha256,
            )
        ):
            raise IdentityCallRefusedError(CLOUD_MEDIA_NOT_AUTHORIZED)

    @staticmethod
    def _note(record: _CandidateRecord, code: str) -> None:
        text = code[:48]
        if not _CODE.fullmatch(text):
            text = CALL_FAILED
        if text not in record.failures and len(record.failures) < _MAX_RECORDED_FAILURES:
            record.failures.append(text)

    def identity_judge_record(self, owner_run_id: str) -> IdentityJudgeRecord:
        """What judged the candidate of ``owner_run_id`` (empty counts when it was never asked)."""

        found = self._records.get(owner_run_id) or _CandidateRecord()
        return IdentityJudgeRecord(
            self._route.settings.provider_id, found.model, found.calls, tuple(found.failures)
        )


def _bound(reply: object) -> bool:
    """A reply counts only when its digest is the SHA-256 of its exact UTF-8 text."""

    if not (
        isinstance(reply, VerifierReply)
        and isinstance(reply.content, str)
        and isinstance(reply.sha256, str)
        and isinstance(reply.model, str)
        and 1 <= len(reply.model) <= _MAX_MODEL_CHARACTERS
    ):
        return False
    try:
        encoded = reply.content.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return hashlib.sha256(encoded).hexdigest() == reply.sha256


def local_identity_call(
    client_context: Callable[[], Any], *, stage: str
) -> ReferenceVerifyCallable:
    """The local provider: one leased stage-client completion per call (the judge every earlier
    profile ran), answering with the model the client reports. A failure that still received
    reply text keeps it as evidence (``JudgeReplyError``)."""

    def call(
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        models: list[str] = []
        content, digest = inline_judgement(
            client_context,
            stage=stage,
            system_text=system_text,
            user_text=user_text,
            images=images,
            owner_run_id=owner_run_id,
            response_schema=response_schema,
            timeout_seconds=timeout_seconds,
            on_model=models.append,
        )
        return VerifierReply(content, digest, models[-1] if models else "")

    return call


def judge_provenance(judge: JudgeCallable, owner_run_id: str) -> IdentityJudgeRecord | None:
    """The record a judge keeps of ``owner_run_id`` (``None`` for a judge that keeps none)."""

    reporter = getattr(judge, "identity_judge_record", None)
    if not callable(reporter):
        return None
    found = reporter(owner_run_id)
    return found if isinstance(found, IdentityJudgeRecord) else None


__all__ = [
    "BoundIdentityJudge",
    "IdentityCallRefusedError",
    "IdentityJudgeBudget",
    "IdentityJudgeRecord",
    "IdentityJudgeRoute",
    "judge_provenance",
    "local_identity_call",
]
