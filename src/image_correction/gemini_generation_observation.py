"""Decision 1214: the Gemini verifier of a generated candidate, stage ``generation_verifier``.

One observation-first call per candidate through the metered ``GeminiVlmProvider`` (its client pin,
window and ledger), with the candidate, the schema and the prompt every other verifier lane uses.
There is no second transport and no fallback: a refusal leaves the candidate unverified.

Evidence binding. The pipeline stage builds the expected request of each candidate itself. The
transport renders the call again from that request, never from the call it was handed, and compares
the two; what leaves the host is the rendering. The binding record (job, role, model, prompt, schema
and the ordered pictures with their hashes) exists before the key is read, so a swapped, stripped
or renamed part is refused before anything is reserved, and the stored verdict carries a digest the
checked object did not supply.

Job mode. The pipeline stage states whether the job generates or edits, and the window is asked
under that mode. A typed edit runs through the same pipeline and may share its prompt with a
registered generation; this stage admits generation jobs only, so it is refused before any spend.

Time. The job has one absolute deadline. It is asked before the reservation, at the dispatch mark,
before the send and again before the reply is accepted. The call's own timer is separate: it starts
when the call is handed to the provider, so local preparation never shortens it.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Final, Literal

from image_correction.claude_capabilities import WINDOW_EXHAUSTED_CODE
from image_correction.concept_selection_schema import JOB_NOT_REGISTERED
from image_correction.gemini_visual_transport import (
    GEMINI_EVIDENCE_SOURCE,
    reservation_refused,
    visual_provider_request,
)
from image_correction.gemini_vlm_provider import JOB_NOT_ADMITTED, GeminiVlmProvider
from image_correction.gemini_vlm_settings import GEMINI_GENERATION_VERIFIER_STAGE
from image_correction.qwen_client import OwnedRawResponse
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
    _generation_attachments,
    generation_prompt_sha256,
)
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderSetupError
from image_correction.vlm_selection import identity_digest
from image_correction.window_refusal import WindowRefusedError

if TYPE_CHECKING:
    from image_correction.image_transfer import ImageTransferLog
    from image_correction.visual_composition import VisualEvidenceStore

# Protocol-bound: the ledger call-id prefix and the closed refusal codes of this lane.
GENERATION_VERIFIER_CALL_PREFIX: Final = "gemini-generation-verify"
REFUSAL_GEMINI_BINDING: Final = "gemini_verifier_binding_mismatch"
REFUSAL_GEMINI_REPEATED: Final = "gemini_verifier_attempt_exists"
REFUSAL_GEMINI_IDENTITY: Final = "gemini_verifier_identity_unverified"
REFUSAL_ARM_JOB: Final = "arm_job_not_registered"


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The verifier parses and validates its own output; the provider only reads JSON."""

    return None


@dataclass(frozen=True, slots=True)
class GenerationObservationBinding:
    """What one verification call is about, built from the expected request before any spend."""

    job_id: str
    role: str
    model_id: str
    request_id: str
    call_id_sha256: str
    original_prompt_sha256: str
    prompt_sha256: str
    prompt_revision: str
    schema_sha256: str
    # Ordered: (label, original sha256) of every picture; the renderer checked the bytes.
    pictures: tuple[tuple[str, str], ...]

    @property
    def sha256(self) -> str:
        return identity_digest(
            {
                "job_id": self.job_id,
                "role": self.role,
                "model_id": self.model_id,
                "request_id": self.request_id,
                "call_id_sha256": self.call_id_sha256,
                "original_prompt_sha256": self.original_prompt_sha256,
                "prompt_sha256": self.prompt_sha256,
                "prompt_revision": self.prompt_revision,
                "schema_sha256": self.schema_sha256,
                "pictures": [list(item) for item in self.pictures],
            }
        )


def _mismatch() -> VisualVerifierError:
    return VisualVerifierError(
        REFUSAL_GEMINI_BINDING, "The verification call differs from its expected request."
    )


class GeminiGenerationVerifierTransport:
    """The ``generation_verifier`` calls of one generation job."""

    # Read by ``VisualVerifier``: this transport holds the call timer and the absolute deadline.
    bounds_its_calls: Final = True

    def __init__(
        self,
        provider: GeminiVlmProvider,
        *,
        job_id: str,
        job_mode: str,
        original_prompt_sha256: str,
        allow_cloud: bool,
        role_cap: int,
        call_timeout_seconds: float,
        expected_requests: Mapping[str, GenerationVerificationRequest],
        watermark_check: Literal["off", "vlm_prompt"],
        evidence_store: VisualEvidenceStore,
        transfers: ImageTransferLog,
        is_active: Callable[[], bool] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            not isinstance(provider, GeminiVlmProvider)
            or provider.stage != GEMINI_GENERATION_VERIFIER_STAGE
        ):
            raise ProviderSetupError("the generation verifier needs its own Gemini stage")
        if type(job_id) is not str or not job_id:
            raise ProviderSetupError("the generation verifier needs the job's identity")
        self._provider = provider
        self._job_id = job_id
        self._job_mode = job_mode
        self._original_sha256 = original_prompt_sha256
        self._allow_cloud = allow_cloud is True
        self._role_cap = role_cap
        self._timeout = call_timeout_seconds
        self._expected = dict(expected_requests)
        self._watermark_check: Literal["off", "vlm_prompt"] = watermark_check
        self._evidence = evidence_store
        self._transfers = transfers
        self._is_active = is_active
        self._monotonic = monotonic
        self._bindings: dict[str, GenerationObservationBinding] = {}
        self._closed = False

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    def binding(self, request_id: str) -> GenerationObservationBinding | None:
        return self._bindings.get(request_id)

    def verification_slot_refusal(self) -> str | None:
        """Read-only: why the window cannot admit this job's verification, else ``None``."""

        if not self._allow_cloud:
            return "gemini_cloud_not_allowed"
        if not self._provider.job_registered(self._original_sha256, self._job_mode):
            return REFUSAL_ARM_JOB
        left = self._provider.window_remaining()
        return WINDOW_EXHAUSTED_CODE if left is not None and left < 1 else None

    def _rendered(self, call: VisualVerifierCall) -> VisualVerifierCall:
        """The call this job expects under that request id, rendered from the stage's request."""

        expected = self._expected.get(call.request_id)
        if (
            expected is None
            or expected.allow_cloud is not True
            or not expected.request_id.startswith(f"{self._job_id}-c")
            or generation_prompt_sha256(expected.original_prompt) != self._original_sha256
        ):
            raise _mismatch()
        rendered = VisualVerifier.render_generation_observation(
            expected,
            _generation_attachments(expected),
            watermark_check=self._watermark_check,
            model_id=self._provider.model_id,
            evidence_source=GEMINI_EVIDENCE_SOURCE,
        )
        if replace(call, deadline_monotonic=None) != rendered:
            raise _mismatch()
        # The renderer hashed every picture's bytes against its manifest digest.
        return rendered

    def _job_active(self, deadline: float | None) -> Callable[[], bool]:
        """Asks the job's one absolute deadline and its cancellation; it reads no store."""

        def active() -> bool:
            return (
                not self._closed
                and (deadline is None or self._monotonic() < deadline)
                and (self._is_active is None or self._is_active())
            )

        return active

    async def __call__(self, call: VisualVerifierCall) -> object:
        from image_correction.visual_composition import VisualRawEvidence

        if not self._allow_cloud or call.allow_cloud is not True:
            raise VisualVerifierError(
                "gemini_cloud_not_allowed", "Request policy forbids cloud verification."
            )
        rendered = self._rendered(call)
        if self._evidence.for_request(call.request_id) is not None:
            # The evidence slot is checked before the spend: it holds one answer per request.
            raise VisualVerifierError(
                REFUSAL_GEMINI_REPEATED, "This candidate already has its verification answer."
            )
        call_id = await self._provider.call_id(self._job_id, call.request_id)
        request = visual_provider_request(rendered, call_id)
        binding = GenerationObservationBinding(
            job_id=self._job_id,
            role=self._provider.stage,
            model_id=self._provider.model_id,
            request_id=call.request_id,
            call_id_sha256=hashlib.sha256(call_id.encode()).hexdigest(),
            original_prompt_sha256=self._original_sha256,
            prompt_sha256=rendered.prompt_sha256,
            prompt_revision=str(rendered.prompt_revision),
            schema_sha256=identity_digest(request.schema),
            pictures=tuple((image.label, image.sha256) for image in rendered.images),
        )
        active = self._job_active(call.deadline_monotonic)
        # Admission binds the job to this task; it and the call stay in this one coroutine.
        refusal = self._provider.admission_refusal(
            allow_cloud=True,
            original_prompt_sha256=self._original_sha256,
            mode=self._job_mode,
        )
        if refusal is not None:
            raise WindowRefusedError(
                PROVIDER_GEMINI,
                REFUSAL_ARM_JOB if refusal == JOB_NOT_REGISTERED else WINDOW_EXHAUSTED_CODE,
            )
        if not active():
            raise TimeoutError
        seconds = self._timeout
        if call.deadline_monotonic is not None:
            seconds = min(seconds, call.deadline_monotonic - self._monotonic())
        self._bindings[call.request_id] = binding
        seen = ReplyCapture()
        try:
            reply = await self._provider.complete(
                request,
                _accept_any,
                job_id=self._job_id,
                deadline=asyncio.get_running_loop().time() + seconds,
                role_cap=self._role_cap,
                seen=seen,
                is_active=active,
            )
        except PlannerProviderError as error:
            if reservation_refused(error):
                raise WindowRefusedError(PROVIDER_GEMINI, WINDOW_EXHAUSTED_CODE) from None
            if error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                raise TimeoutError from None
            raise
        except ProviderSetupError as error:
            if str(error).startswith(f"{JOB_NOT_ADMITTED}:"):
                raise WindowRefusedError(PROVIDER_GEMINI, REFUSAL_ARM_JOB) from None
            raise
        finally:
            if seen.sent:
                self._transfers.add(call.request_id, self._provider.stage, seen.image_transfers)
        if tuple(item.get("original_sha256") for item in seen.image_transfers) != tuple(
            digest for _, digest in binding.pictures
        ):
            raise _mismatch()
        if not reply.identity_verified:
            # Billed, but a reply that does not prove the profile's model is no evidence.
            raise VisualVerifierError(
                REFUSAL_GEMINI_IDENTITY, "The reply does not name the configured model."
            )
        if not active():
            raise TimeoutError
        self._evidence.register(
            VisualRawEvidence(
                call.request_id,
                rendered.prompt_sha256,
                rendered.image_manifest_sha256,
                OwnedRawResponse(
                    owner_run_id=call.request_id,
                    stage="verify",
                    content=reply.content,
                    sha256=reply.sha256,
                    utf8_bytes=len(reply.content.encode()),
                    response_id=None,
                    model=self._provider.model_id,
                    finish_reason="stop",
                    image_transfers=tuple(dict(item) for item in seen.image_transfers),
                    provider_id=PROVIDER_GEMINI,
                    request_sha256=binding.sha256,
                    call_id_sha256=binding.call_id_sha256,
                    prompt_revision=binding.prompt_revision,
                    identity_verified=True,
                ),
            )
        )
        return reply.content

    def close(self) -> None:
        self._closed = True


class BoundGeminiGenerationVerifier:
    """Verifies exactly the requests the stage expects and records what each verdict is bound to."""

    def __init__(
        self,
        verifier: VisualVerifier,
        transport: GeminiGenerationVerifierTransport,
        expected_requests: Mapping[str, GenerationVerificationRequest],
        observations: list[dict[str, str]],
    ) -> None:
        self._verifier = verifier
        self._transport = transport
        self._expected = dict(expected_requests)
        self._observations = observations

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport:
        # Whole-request equality: the ledger, planner and count fields are not in the prompt.
        if request != self._expected.get(request.request_id):
            raise _mismatch()
        report = await self._verifier.verify_generation_live(
            request, deadline_monotonic=deadline_monotonic
        )
        binding = self._transport.binding(request.request_id)
        evidence = self._transport.evidence_store.for_request(request.request_id)
        if (
            binding is None
            or evidence is None
            or evidence.response.request_sha256 != binding.sha256
            or report.provenance.prompt_sha256 != binding.prompt_sha256
            or report.provenance.candidate_sha256 != binding.pictures[0][1]
        ):
            raise _mismatch()
        self._observations.append(
            {
                "request_id": request.request_id,
                "request_sha256": binding.sha256,
                "call_id_sha256": binding.call_id_sha256,
                "response_sha256": evidence.response.sha256,
                "verdict_sha256": identity_digest(report.payload.model_dump(mode="json")),
            }
        )
        return report


__all__ = [
    "GENERATION_VERIFIER_CALL_PREFIX",
    "REFUSAL_GEMINI_BINDING",
    "REFUSAL_GEMINI_IDENTITY",
    "REFUSAL_GEMINI_REPEATED",
    "BoundGeminiGenerationVerifier",
    "GeminiGenerationVerifierTransport",
    "GenerationObservationBinding",
]
