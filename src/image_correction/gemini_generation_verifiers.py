"""Gemini reference verifier, model-memory confirmer and SAM concept call (decision 555, part 1B).

``generation_pipeline.retrieval.reference_verification.provider_id: gemini``, a
``model_memory_pass`` confirmer with ``provider_id: gemini`` and ``count_verification.sam.
concept_provider_id: gemini`` call the profile's own ``gemini_vlm`` window: the stages
``reference_verify`` and ``model_memory`` (generation-job stages, mode ``generate``) and the
text-only ``sam_concept`` (edit jobs, mode ``edit``). Each adapter has the exact shape of the local
and Claude ones (``ReferenceVerifyCallable``), so the generation stages, their parsers, verdict
rules and evidence are unchanged; only the call moves.

Fail-closed invariant (an allowlist): a call is made only after ``admission_refusal`` answered
``None`` for this job in the calling context (the job allows cloud use and the pinned manifest
lists its mode and original-prompt digest); the stage then admits the job again inside the task
that sends (the provider binds its admission to one task). A reply is returned only when the
provider proved the answering model is the profile's; every other case raises
``ReferenceVerifierError`` with a closed code, books at most the one ledger row of the call and
never falls back to another provider. A verdict is an attestation only through
``verification.attesting_providers`` (decision 537), which the profile validators require.

One call is one counted provider call: no repair, no retry. The callable is synchronous and runs
its coroutine with ``asyncio.run`` (a fresh loop per call, the precedent of the Claude verifier),
so it must not be called from a running event loop; the pipeline calls it from a worker thread.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_reference_verifier import CANDIDATE_LABEL
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    WINDOW_EXHAUSTED,
)
from image_correction.gemini_vlm_settings import (
    GEMINI_MODEL_MEMORY_STAGE,
    GEMINI_REFERENCE_VERIFY_STAGE,
    GEMINI_SAM_CONCEPT_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
)
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.sam_count_route import SAM_CONCEPT_REVISION
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from image_correction.gemini_vlm_provider import GeminiClientFactory, GeminiVlmProvider

# Protocol-bound ledger call-id prefixes (``[A-Za-z0-9._-]{1,64}``): the two roles and the judge
# never share a call id, so a ledger row is attributable to one stage.
GEMINI_REFERENCE_VERIFY_CALL_PREFIX: Final = "gemini-reference-verify"
GEMINI_MODEL_MEMORY_CALL_PREFIX: Final = "gemini-model-memory"
GEMINI_SAM_CONCEPT_CALL_PREFIX: Final = "gemini-sam-concept"
# Protocol-bound prompt revisions recorded with the call (the code-owned templates name the text).
_REFERENCE_REVISION: Final = "reference_verification"
_MEMORY_REVISION: Final = "model_memory_confirm"
_CALL_PREFIXES: Final[Mapping[str, str]] = {
    GEMINI_REFERENCE_VERIFY_STAGE: GEMINI_REFERENCE_VERIFY_CALL_PREFIX,
    GEMINI_MODEL_MEMORY_STAGE: GEMINI_MODEL_MEMORY_CALL_PREFIX,
    GEMINI_SAM_CONCEPT_STAGE: GEMINI_SAM_CONCEPT_CALL_PREFIX,
}
_REVISIONS: Final[Mapping[str, str]] = {
    GEMINI_REFERENCE_VERIFY_STAGE: _REFERENCE_REVISION,
    GEMINI_MODEL_MEMORY_STAGE: _MEMORY_REVISION,
    GEMINI_SAM_CONCEPT_STAGE: SAM_CONCEPT_REVISION,
}
_STAGES: Final = frozenset(_CALL_PREFIXES)
# Protocol-bound closed failure codes (the verification record carries ``vlm_<code>``).
CODE_SETUP_REFUSED: Final = "gemini_setup_refused"
CODE_GEMINI_FAILED: Final = "gemini_failed"
CODE_MODEL_UNVERIFIED: Final = "model_unverified"
CODE_IN_EVENT_LOOP: Final = "gemini_in_event_loop"
CODE_REPLY_UNSTORABLE: Final = "gemini_reply_unstorable"
_OUTCOME_CODES: Final[Mapping[PlannerAttemptOutcome, str]] = {
    PlannerAttemptOutcome.DEADLINE_EXCEEDED: "deadline_exceeded",
    PlannerAttemptOutcome.RATE_LIMITED: "rate_limited",
    PlannerAttemptOutcome.SAFETY_BLOCKED: "safety_blocked",
    PlannerAttemptOutcome.PROVIDER_FAILURE: "provider_failure",
    PlannerAttemptOutcome.RESPONSE_FAILURE: "response_failure",
}

# The original-prompt digest each verifier instance admitted in this context, by the instance's
# own key (absent: none admitted), so an admission of one verifier (reference, memory, concept)
# never satisfies another's call. The worker pool of the model-memory stage copies the context
# into each task. The mapping is replaced, never mutated (a copied context shares it).
_ADMITTED: ContextVar[Mapping[int, str]] = ContextVar(
    "gemini_generation_admitted", default=MappingProxyType({})
)
_INSTANCE_KEYS = itertools.count(1)


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The stage parses and validates its own reply; the provider only reads a JSON object."""

    return None


class GeminiGenerationVerifier:
    """One Gemini stage behind the ``ReferenceVerifyCallable`` shape."""

    def __init__(
        self,
        provider: GeminiVlmProvider,
        *,
        stage: str,
        call_prefix: str,
        prompt_revision: str,
        role_cap: int | None,
        candidate_image: bool,
    ) -> None:
        from image_correction.gemini_vlm_provider import GeminiVlmProvider

        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the generation verifier needs a Gemini provider")
        if stage not in _STAGES:
            raise ValueError("this verifier serves only the reference, memory or concept stage")
        # The provider's arm role is the stage it books under: a provider of another stage with the
        # same job modes (``count`` beside ``sam_concept``) must not serve this one.
        if (
            provider.arm.arm_role != stage
            or provider.job_modes != GEMINI_VLM_STAGE_MODE_SETS[stage]
        ):
            raise ValueError("the provider is not this stage's provider")
        # Every served stage admits exactly one job mode (``generate`` or, for the concept call,
        # ``edit``); the provider refuses a different stated one.
        (self._mode,) = provider.job_modes
        self._provider = provider
        self._stage = stage
        self._call_prefix = call_prefix
        self._revision = prompt_revision
        # The profile's per-job limit of the role (``None`` is unlimited; the window, day, stage
        # and USD caps still hold); the ledger reservation enforces it.
        self._role_cap = role_cap
        self._candidate_image = candidate_image
        self._key = next(_INSTANCE_KEYS)
        self.model_id = provider.model_id

    def _admit(self, digest: str | None) -> None:
        """Record (or clear, for ``None``) this instance's admission in the calling context."""

        admitted = {key: value for key, value in _ADMITTED.get().items() if key != self._key}
        if digest is not None:
            admitted[self._key] = digest
        _ADMITTED.set(MappingProxyType(admitted))

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        """The closed code of a job this verifier may not serve at all, else ``None``.

        Pure: nothing is reserved, read or sent. On ``None`` the job is admitted in the calling
        context (and in contexts copied from it); on any refusal the admission is cleared, so a
        refused job can never ride on the digest of an earlier admitted one.
        """

        self._admit(None)
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        if not self._provider.job_registered(original_prompt_sha256, self._mode):
            return JOB_NOT_REGISTERED
        self._admit(original_prompt_sha256)
        return None

    def booked_calls(self, job_prefix: str) -> int:
        """Read-only: the window's rows of this stage under jobs starting ``job_prefix``."""

        return self._provider.booked_calls_under(job_prefix)

    def window_remaining(self) -> int | None:
        """Read-only: the calls the window still admits (``None``: no limit)."""

        return self._provider.window_remaining()

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        digest = _ADMITTED.get().get(self._key)
        if digest is None:
            raise ReferenceVerifierError(JOB_NOT_REGISTERED)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # A synchronous call inside a running loop would block it for the whole call.
            raise ReferenceVerifierError(CODE_IN_EVENT_LOOP)
        if not timeout_seconds > 0:
            raise ReferenceVerifierError(CODE_SETUP_REFUSED)
        # The call id binds everything that tells two calls of one job apart: the texts, the wire
        # ids and bytes of the images and the schema, so a refill call never reuses the reservation
        # of the first-round call and a resumed job rebuilds the same id.
        call_key = hashlib.sha256(
            "\x00".join(
                [
                    system_text,
                    user_text,
                    json.dumps(response_schema, sort_keys=True, separators=(",", ":")),
                    *(f"{item.label}\x01{item.image_id}\x01{item.sha256}" for item in images),
                ]
            ).encode()
        ).hexdigest()
        try:
            return asyncio.run(
                self._call(
                    system_text=system_text,
                    user_text=user_text,
                    images=tuple(images),
                    job_id=owner_run_id,
                    schema=response_schema,
                    timeout_seconds=timeout_seconds,
                    call_key=call_key,
                    digest=digest,
                )
            )
        except ReferenceVerifierError:
            raise
        except ProviderSetupError:
            raise ReferenceVerifierError(CODE_SETUP_REFUSED) from None
        except Exception:
            raise ReferenceVerifierError(CODE_GEMINI_FAILED) from None

    async def _call(
        self,
        *,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        job_id: str,
        schema: Mapping[str, Any],
        timeout_seconds: float,
        call_key: str,
        digest: str,
    ) -> VerifierReply:
        # Lazy: the transport module imports the Gemini SDK, which a profile that never selects
        # ``gemini`` does not install (``requirements-editor.txt``).
        from image_correction.gemini_visual_transport import reservation_refused
        from image_correction.route_a_reply_capture import ReplyCapture

        provider = self._provider
        # The provider binds an admission to the task that sends: admit again inside this one.
        refusal = provider.admission_refusal(
            allow_cloud=True, original_prompt_sha256=digest, mode=self._mode
        )
        if refusal is not None:
            raise ReferenceVerifierError(refusal)
        call_id = await provider.call_id(job_id, call_key)
        request = ProviderRequest(
            call_id=call_id,
            prompt_revision=self._revision,
            system_text=system_text,
            user_text=user_text,
            schema=dict(schema),
            images=tuple(
                ProviderImage(
                    CANDIDATE_LABEL
                    if self._candidate_image or item.label == CANDIDATE_LABEL
                    else f"REFERENCE:{item.label}",
                    item.media_type,
                    item.data,
                )
                for item in images
            ),
        )
        loop = asyncio.get_running_loop()
        remaining = min(provider.timeout_seconds, timeout_seconds)
        seen = ReplyCapture()
        try:
            reply = await provider.complete(
                request,
                _accept_any,
                job_id=job_id,
                deadline=loop.time() + remaining,
                role_cap=self._role_cap,
                seen=seen,
            )
        except PlannerProviderError as error:
            if reservation_refused(error):
                # The ledger refused before reserving: no row, no call.
                raise ReferenceVerifierError(WINDOW_EXHAUSTED, call_id=call_id) from None
            text = seen.text if type(seen.text) is str else None
            received: tuple[str, ...] = ()
            if text is not None:
                try:
                    received = (hashlib.sha256(text.encode("utf-8")).hexdigest(),)
                except UnicodeEncodeError:
                    raise ReferenceVerifierError(CODE_REPLY_UNSTORABLE, call_id=call_id) from None
            raise ReferenceVerifierError(
                _OUTCOME_CODES.get(error.outcome, CODE_GEMINI_FAILED), received, call_id=call_id
            ) from None
        try:
            encoded = reply.content.encode("utf-8")
        except UnicodeEncodeError:
            raise ReferenceVerifierError(CODE_REPLY_UNSTORABLE, call_id=call_id) from None
        if hashlib.sha256(encoded).hexdigest() != reply.sha256:
            raise ReferenceVerifierError(CODE_REPLY_UNSTORABLE, call_id=call_id)
        if not reply.identity_verified:
            # Billed, but a reply that does not prove the profile's model supports no verdict.
            raise ReferenceVerifierError(CODE_MODEL_UNVERIFIED, (reply.sha256,), call_id=call_id)
        # The same job-record fields as the Claude path: the id the caller gave each image beside
        # the provider's fitted record (digests and sizes). Nothing is recorded for a text-only
        # call.
        transfers = tuple(
            {"image_id": item.image_id, **record}
            for item, record in zip(images, seen.image_transfers, strict=True)
        )
        return VerifierReply(
            content=reply.content,
            sha256=reply.sha256,
            model=provider.model_id,
            image_transfers=transfers,
            call_id=call_id,
        )


def gemini_generation_verifier_from_settings(
    resolved: Any,
    *,
    stage: str,
    client_factory: GeminiClientFactory | None = None,
    secret_loader: Any = None,
    role_cap: int | None,
) -> GeminiGenerationVerifier:
    """The Gemini verifier of a profile for ``stage`` (``reference_verify``, ``model_memory`` or
    the text-only ``sam_concept`` call of an edit job).

    Composition is inert (no credential read, nothing sent); it opens the window's ledger and the
    pinned job list. A profile without the enabled window, the stage or the cloud policy is
    refused; there is no other provider to fall back to. ``role_cap`` is the role's per-job limit
    from the profile (``None`` is unlimited), stated by the caller, never defaulted here.
    """

    # Lazy: the provider module imports ``google-genai`` when a client is built.
    from image_correction.gemini_vlm_provider import gemini_provider_from_settings

    if stage not in _STAGES:
        raise ValueError("this verifier serves only the reference, memory or concept stage")
    block = resolved.settings.gemini_vlm
    if block is None or not block.enabled or stage not in block.stages:
        raise ValueError(f"the profile does not enable the Gemini {stage} stage")
    if stage != GEMINI_SAM_CONCEPT_STAGE and not verifier_may_attest(
        PROVIDER_GEMINI, resolved.settings.verification.attesting_providers
    ):
        # Decision 537, defence in depth beside the loader: an unlisted provider's verdict would
        # admit references or lift a cap without being an attester. The concept call returns a
        # translation, not a verdict, so it needs no listing.
        raise ValueError("gemini is not listed in verification.attesting_providers")
    memory = stage == GEMINI_MODEL_MEMORY_STAGE
    prefix = _CALL_PREFIXES[stage]
    provider = gemini_provider_from_settings(
        resolved,
        stage=stage,
        model_id=block.model,
        call_prefix=prefix,
        client_factory=client_factory,
        secret_loader=secret_loader,
    )
    return GeminiGenerationVerifier(
        provider,
        stage=stage,
        call_prefix=prefix,
        prompt_revision=_REVISIONS[stage],
        role_cap=role_cap,
        candidate_image=memory,
    )


__all__ = [
    "GEMINI_MODEL_MEMORY_CALL_PREFIX",
    "GEMINI_REFERENCE_VERIFY_CALL_PREFIX",
    "GEMINI_SAM_CONCEPT_CALL_PREFIX",
    "GeminiGenerationVerifier",
    "gemini_generation_verifier_from_settings",
]
