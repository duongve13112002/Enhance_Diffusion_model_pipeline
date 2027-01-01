"""R3-GEN-VERIFIER-SELECT: which verifier judges a generated candidate, and what a job records.

The route is the profile's ``verification.provider_id`` and nothing else. ``local`` keeps the one
shared local verifier. ``claude`` is the primary Haiku arm's verification (decision 412): one
verifier per job whose transport carries the job id and the arm label ``primary_vlm_route``, so
every call is counted in the arm window ledger (role ``verification_primary``). There is no
fallback in either direction: a Claude failure leaves the candidate unverified and never reaches
the Qwen verifier, and the Qwen route never reaches the cloud. A job that is not cloud-permitted
or not in the arm's pre-registered manifest gets a verifier that refuses every candidate before
the ledger is touched. A verifier whose provider the profile's ``verification.attesting_providers``
does not list is refused the same way (decision 537): its verdict could never attest, so no call
is made and nothing is reserved; the candidate ends unverified (``verifier_not_listed``).
``gemini`` (decision 1214) has its own policy, ``generation_pipeline.generation_verifier``, and its
own stage of the ``gemini_vlm`` window; the same rules hold, with no fallback either way. The
per-job record is what ``job.json`` carries, so a reader can check the route without reading the
run's arm file.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, TypedDict

from image_correction.claude_arm_manifest import (
    ArmJobManifest,
    admit_primary_job,
    load_named_primary_manifest,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_PRIMARY_VLM_TRIGGER,
    CLAUDE_PROVIDER_ID,
)
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
    claude_evaluation_verification_id,
)
from image_correction.image_transfer import ImageTransferLog
from image_correction.openai_vlm_settings import GENERATION_COUNT_STAGE
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.resources import run_non_abandonable_thread
from image_correction.verifier_attestation import VERIFIER_NOT_LISTED_REASON, verifier_may_attest
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
    generation_prompt_sha256,
)
from image_correction.vlm_provider_ids import PROVIDER_GEMINI, PROVIDER_OPENAI

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_escalation import ClaudeEscalationController
    from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
    from image_correction.gemini_vlm_provider import GeminiClientFactory
    from image_correction.visual_composition import VisualEvidenceStore
    from image_correction.visual_verifier import OpenAIGenerationCountEvidence

# Protocol-bound record vocabulary (``job.json`` ``record["verifier"]``).
VERIFIER_ROUTE_LOCAL: Final = "local"
VERIFIER_ROUTE_PRIMARY_CLOUD: Final = "primary_cloud"
VERIFIER_ROUTE_NAMED_CLAUDE: Final = "named_claude"
VERIFIER_ROUTE_OPENAI: Final = "openai"
VERIFIER_ROUTE_GEMINI: Final = "gemini"
CLAUDE_GENERATION_ROUTES: Final = frozenset(
    {VERIFIER_ROUTE_PRIMARY_CLOUD, VERIFIER_ROUTE_NAMED_CLAUDE}
)
# The manifest job mode of a generation job (the merged step's ``MergedMode`` value).
ARM_GENERATION_MODE: Final = "generate"
# Closed refusal codes of a job the arm will not verify (never a verdict, never a fallback).
REFUSAL_CLOUD_NOT_ALLOWED: Final = "claude_cloud_not_allowed"
REFUSAL_JOB_NOT_REGISTERED: Final = "arm_job_not_registered"
REFUSAL_NAMED_JOB_NOT_REGISTERED: Final = "named_verifier_job_not_registered"
REFUSAL_NAMED_VERIFIER_PROFILE: Final = "named_verifier_profile_invalid"
REFUSAL_VERIFIER_BINDING: Final = "verification_binding_mismatch"
VERIFICATION_SKIPPED: Final = "verification_skipped"
REFUSAL_NAMED_BUDGET: Final = "budget_exhausted"
REFUSAL_GEMINI_LEDGER: Final = "gemini_ledger_unavailable"
# Decision 537: the profile does not list the verifier's provider (the closed reason of the edit
# path, so a job record and a verdict name it the same way on both).
REFUSAL_VERIFIER_NOT_LISTED: Final = VERIFIER_NOT_LISTED_REASON
_NOT_LISTED_MESSAGE: Final = (
    "The verifier's provider is not listed in verification.attesting_providers."
)


class GenerationVerifier(Protocol):
    """What the acceptance driver needs of a verifier: one bounded call on one candidate."""

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport: ...


@dataclass(slots=True)
class VerifierJobRecord:
    """The verifier identity of one job and the calls it made (accumulated across accepts).

    ``calls_dispatched`` counts calls handed to the verifier (a refused or preflight-failed
    candidate is still a call the driver made); ``calls_ok`` those that returned a validated
    report; ``ledger_calls`` is the arm ledger's own count of the job's calls (the billed truth,
    ``None`` when the ledger could not be read). ``arm_id`` and ``window_decision`` name the arm
    window of the cloud route and are ``None`` on the local route.
    """

    provider_id: str
    model_id: str
    route: str
    arm_id: str | None = None
    window_decision: str | None = None
    calls_dispatched: int = 0
    calls_ok: int = 0
    ledger_calls: int | None = None
    refusal: str | None = None
    # One closed entry per call that ended in a ``VisualVerifierError`` (request id, code and the
    # closed reason behind it; on an invalid reply also ``output_reason``, ``output_field`` and,
    # when capture is on, ``capture`` and ``capture_sha256``); never the exception message, reply
    # text or any image bytes.
    failures: list[dict[str, str]] = field(default_factory=list)
    # The per-image transfer entries of both routes (stage, call id, original and transfer size
    # and sha256), read lazily from ``transfers`` for each request the job verified; the cloud
    # route's entries come from the Claude receipt ``images`` manifest.
    transfers: ImageTransferLog | None = field(default=None, repr=False, compare=False)
    request_ids: list[str] = field(default_factory=list, repr=False, compare=False)
    reader_window: str | None = None
    verification_skipped: bool = False
    count_projection: dict[str, Any] | None = None
    # Gemini route: per verdict, the digest of the request it is bound to, of its ledger call id,
    # of the reply and of the verdict (computed by the application, never read from the reply).
    observations: list[dict[str, str]] = field(default_factory=list)

    def image_transfers(self) -> list[dict[str, Any]]:
        if self.transfers is None:
            return []
        return [item for rid in self.request_ids for item in self.transfers.entries(rid)]

    def release(self) -> None:
        """Drop the transfer entries held in memory for this job's requests."""

        if self.transfers is not None:
            for rid in self.request_ids:
                self.transfers.discard(rid)

    def as_record(self) -> dict[str, Any]:
        """The ``job.json`` block: the same seven keys on both routes (null window on local).

        ``failures`` is added only when a call failed, ``refusal`` only when the job was refused.
        """

        record: dict[str, Any] = {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "route": self.route,
            "calls_dispatched": self.calls_dispatched,
            "calls_ok": self.calls_ok,
            "arm_id": self.arm_id,
            "window_decision": self.window_decision,
        }
        if self.route in (
            VERIFIER_ROUTE_PRIMARY_CLOUD,
            VERIFIER_ROUTE_OPENAI,
            VERIFIER_ROUTE_GEMINI,
        ):
            record["ledger_calls"] = self.ledger_calls
        if self.observations:
            record["observations"] = [dict(item) for item in self.observations]
        if self.route == VERIFIER_ROUTE_NAMED_CLAUDE:
            record["reader_window"] = self.reader_window
            record["evaluation_call_ids"] = [
                claude_evaluation_verification_id(request_id) for request_id in self.request_ids
            ]
        if self.refusal is not None:
            record["refusal"] = self.refusal
        elif self.verification_skipped and self.calls_dispatched == 0:
            record[VERIFICATION_SKIPPED] = True
        if self.failures:
            record["failures"] = [dict(item) for item in self.failures]
        sent = self.image_transfers()
        if sent:
            record["image_transfers"] = sent
        if self.count_projection is not None:
            record["count_projection"] = dict(self.count_projection)
        return record


class _CountingVerifier:
    """Counts the calls and reports of one job around the verifier that serves them."""

    def __init__(
        self,
        inner: GenerationVerifier,
        record: VerifierJobRecord,
        *,
        take_count_evidence: Callable[[str], OpenAIGenerationCountEvidence | None] | None = None,
    ) -> None:
        self._inner = inner
        self._record = record
        self._take_count_evidence = take_count_evidence

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport:
        self._record.calls_dispatched += 1
        if request.request_id not in self._record.request_ids:
            self._record.request_ids.append(request.request_id)
        try:
            report = await self._inner.verify_generation_live(
                request, deadline_monotonic=deadline_monotonic
            )
        except VisualVerifierError as error:
            entry = {"request_id": request.request_id, "code": error.code}
            if error.reason is not None:
                entry["reason"] = error.reason
            # b1fix B: the closed validation reason, its wire path, and the opt-in capture
            # label and reply digest of a refused reply (never the reply text).
            for key, value in (
                ("output_reason", error.output_reason),
                ("output_field", error.output_field),
                ("capture", error.capture_label),
                ("capture_sha256", error.capture_sha256),
            ):
                if value is not None:
                    entry[key] = value
            self._record.failures.append(entry)
            raise
        finally:
            proof = (
                None
                if self._take_count_evidence is None
                else self._take_count_evidence(request.request_id)
            )
        self._record.calls_ok += 1
        if proof is not None and proof.binds(report.provenance):
            return report.model_copy(
                update={"provenance": report.provenance.model_copy(update={"openai_count": proof})}
            )
        return report


class RefusedGenerationVerifier:
    """Refuses every candidate of a job the arm does not verify; makes no call at all."""

    def __init__(self, code: str, message: str) -> None:
        self._code = code
        self._message = message

    async def verify_generation_live(
        self, request: GenerationVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> GenerationVerificationReport:
        raise VisualVerifierError(self._code, self._message)


def named_verifier_refusal(
    settings: RuntimeSettings, *, allow_cloud: object, registered: object, bound: object
) -> str | None:
    """Decision 788 allowlist. No ledger, credential or image is accessed here.

    The manifest supplies registration and the generation driver supplies candidate binding.
    Durable identity, open status and spend remain atomic checks on the evaluation reservation.
    """
    pipeline = settings.generation_pipeline
    claude = settings.claude
    if pipeline is None or not pipeline.enabled or claude is None:
        return REFUSAL_NAMED_VERIFIER_PROFILE
    route = pipeline.named_claude_verification
    if route is None:
        return REFUSAL_NAMED_VERIFIER_PROFILE
    ledger = claude.ledger
    named = ledger.named_escalation_role_limits
    ceiling = ledger.role_limits.verification
    if not (
        route.provider_id == CLAUDE_PROVIDER_ID
        and route.model_id == claude.model_id
        and route.protocol == "observation_first_v1"
        and route.timeout_seconds >= claude.request_timeout_seconds
        and claude.enabled is True
        and claude.roles.verification.enabled is True
        and bool(ledger.reader_window)
        and type(ceiling) is int
        and ceiling > 0
        and type(ledger.max_successful_calls) is int
        and ledger.max_successful_calls >= ceiling
        and named is not None
        and named.role_ceilings_partition is True
        and claude.escalation.named_primary_roles is not None
        and not claude.escalation.primary_vlm_arm.declared
        and not claude.escalation.allows("merged_vlm_primary")
        and not claude.escalation.allows("verification")
        and settings.count_verification is not None
        and settings.count_verification.enforcement.generation == "qualified_route"
    ):
        return REFUSAL_NAMED_VERIFIER_PROFILE
    if settings.policy.allow_cloud is not True or allow_cloud is not True:
        return REFUSAL_CLOUD_NOT_ALLOWED
    if CLAUDE_PROVIDER_ID not in route.attesting_providers:
        return REFUSAL_VERIFIER_NOT_LISTED
    if registered is not True:
        return REFUSAL_NAMED_JOB_NOT_REGISTERED
    return None if bound is True else REFUSAL_VERIFIER_BINDING


class NamedClaudeGenerationVerifierSource:
    """One evaluation transport per admitted job, sharing the runtime's already bound ledger."""

    def __init__(
        self, resolved: ResolvedRuntimeSettings, *, ledger: ClaudeCallLedger | None
    ) -> None:
        settings = resolved.settings
        if (
            named_verifier_refusal(settings, allow_cloud=True, registered=True, bound=True)
            is not None
            or ledger is None
        ):
            raise ClaudeSetupError("named Claude generation verifier configuration is invalid")
        assert settings.claude is not None
        self._manifest = load_named_primary_manifest(resolved.project_paths, settings.claude)
        self._resolved = resolved
        self._ledger = ledger

    def new_record(self) -> VerifierJobRecord:
        settings = self._resolved.settings
        assert settings.claude is not None
        selection = settings.generation_verification
        return VerifierJobRecord(
            selection.provider_id,
            selection.model_id,
            VERIFIER_ROUTE_NAMED_CLAUDE,
            transfers=ImageTransferLog(),
            reader_window=settings.claude.ledger.reader_window,
        )

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
        expected_requests: Mapping[str, GenerationVerificationRequest] | None = None,
        verification_skipped: bool = False,
        exact_candidate: bool = False,
        is_active: Callable[[], bool] | None = None,
    ) -> AsyncIterator[GenerationVerifier]:
        if verification_skipped and expected_requests == {}:
            record.verification_skipped = True
            yield RefusedGenerationVerifier(VERIFICATION_SKIPPED, "No verification was planned.")
            return
        record.verification_skipped = False
        settings = self._resolved.settings
        selection = settings.generation_verification
        claude = settings.claude
        # A registered job, or an unregistered one the window share holds (the shared ledger tags
        # the evaluation reservation by its own settings).
        registered = (
            claude is not None
            and admit_primary_job(
                self._manifest,
                claude,
                mode=ARM_GENERATION_MODE,
                original_sha256=original_prompt_sha256,
            ).admitted
        )
        bound = (
            not verification_skipped
            and bool(expected_requests)
            and claude is not None
            and record.reader_window == claude.ledger.reader_window
            and record.route == VERIFIER_ROUTE_NAMED_CLAUDE
            and record.arm_id is None
            and record.window_decision is None
            and (record.provider_id, record.model_id) == (selection.provider_id, selection.model_id)
        )
        refusal = named_verifier_refusal(
            settings, allow_cloud=allow_cloud, registered=registered, bound=bound
        )
        if refusal is not None:
            record.refusal = refusal
            yield RefusedGenerationVerifier(refusal, "Named Claude verification was refused.")
            return

        assert expected_requests is not None
        verifier = _BoundNamedVerifier(
            self._resolved,
            self._ledger,
            record,
            expected_requests,
            job_id,
            original_prompt_sha256,
            exact_candidate=exact_candidate,
            is_active=is_active,
        )
        try:
            yield _CountingVerifier(verifier, record)
        finally:
            verifier.close()


class _BoundNamedVerifier:
    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        ledger: ClaudeCallLedger,
        record: VerifierJobRecord,
        expected_requests: Mapping[str, GenerationVerificationRequest],
        job_id: str,
        original_prompt_sha256: str,
        *,
        exact_candidate: bool,
        is_active: Callable[[], bool] | None,
    ) -> None:
        self._resolved = resolved
        self._ledger = ledger
        self._record = record
        self._expected = expected_requests
        self._job_id = job_id
        self._original_prompt_sha256 = original_prompt_sha256
        self._exact_candidate = exact_candidate
        self._is_active = is_active
        self._transport: ClaudeVisualVerifierTransport | None = None
        self._verifier: VisualVerifier | None = None

    async def verify_generation_live(
        self,
        request: GenerationVerificationRequest,
        *,
        deadline_monotonic: float | None = None,
    ) -> GenerationVerificationReport:
        from image_correction.claude_runtime import claude_stage_client_from_settings
        from image_correction.visual_composition import visual_verifier_settings_from_runtime

        bound = (
            request == self._expected.get(request.request_id)
            and request.request_id.startswith(f"{self._job_id}-c")
            and generation_prompt_sha256(request.original_prompt) == self._original_prompt_sha256
        )
        settings = self._resolved.settings
        if self._record.refusal == REFUSAL_NAMED_BUDGET:
            raise VisualVerifierError(REFUSAL_NAMED_BUDGET, "Named Claude window is exhausted.")
        refusal = named_verifier_refusal(
            settings, allow_cloud=request.allow_cloud, registered=True, bound=bound
        )
        if refusal is not None:
            raise VisualVerifierError(refusal, "Named Claude verification was refused.")
        if self._verifier is None:
            try:
                client = claude_stage_client_from_settings(self._resolved, ledger=self._ledger)
                selected = settings.generation_verification
                if client.settings.model_id != selected.model_id:
                    raise ClaudeSetupError("named Claude verifier model differs from its client")
                verifier_settings = visual_verifier_settings_from_runtime(
                    settings, selection=selected, verifier_role="generation_verifier"
                )
            except ClaudeSetupError:
                raise VisualVerifierError(
                    REFUSAL_NAMED_VERIFIER_PROFILE, "Named Claude verifier setup was refused."
                ) from None
            self._transport = ClaudeVisualVerifierTransport(
                client,
                allow_cloud=True,
                transfers=self._record.transfers,
                reserve_before_credentials=True,
                exact_evaluation_candidate=self._exact_candidate,
                is_active=self._is_active,
            )
            self._verifier = VisualVerifier(
                self._resolved.project_paths.root, verifier_settings, self._transport
            )
        try:
            return await self._verifier.verify_generation_live(
                request, deadline_monotonic=deadline_monotonic
            )
        except VisualVerifierError as error:
            cause = error.__cause__
            if isinstance(cause, PlannerProviderError) and cause.escalation_failure_code in {
                PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
                PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
            }:
                self._record.refusal = REFUSAL_NAMED_BUDGET
                raise VisualVerifierError(
                    REFUSAL_NAMED_BUDGET, "Named Claude window is exhausted."
                ) from None
            raise

    def close(self) -> None:
        if self._transport is not None:
            self._transport.close()


class GenerationVerifierSession(TypedDict):
    job_id: str
    allow_cloud: bool
    original_prompt_sha256: str
    record: VerifierJobRecord


class GenerationVerifierSource(Protocol):
    """Per-job verifier access; the record outlives the session so a reseed round adds to it."""

    def new_record(self) -> VerifierJobRecord: ...

    def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AbstractAsyncContextManager[GenerationVerifier]: ...


class LocalGenerationVerifierSource:
    """The ``qwen`` route: the one shared local verifier, never the cloud."""

    def __init__(
        self,
        verifier: GenerationVerifier,
        *,
        provider_id: str,
        model_id: str,
        attesting_providers: tuple[str, ...],
        transfers: ImageTransferLog | None = None,
    ) -> None:
        self._verifier = verifier
        self._provider_id = provider_id
        self._model_id = model_id
        # The profile's ``verification.attesting_providers`` (required: no default can attest).
        self._attesting_providers = attesting_providers
        self._transfers = transfers

    def new_record(self) -> VerifierJobRecord:
        return VerifierJobRecord(
            self._provider_id, self._model_id, VERIFIER_ROUTE_LOCAL, transfers=self._transfers
        )

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AsyncIterator[GenerationVerifier]:
        if not verifier_may_attest(self._provider_id, self._attesting_providers):
            # Decision 537: a verdict that could never attest is not worth the verifier's time.
            record.refusal = REFUSAL_VERIFIER_NOT_LISTED
            yield RefusedGenerationVerifier(REFUSAL_VERIFIER_NOT_LISTED, _NOT_LISTED_MESSAGE)
            return
        yield _CountingVerifier(self._verifier, record)


class OpenAIGenerationVerifierSource:
    """Bind generation verification to the stage's owned candidates and one paid arm."""

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        verifier: VisualVerifierSettings,
        *,
        projection: bool = False,
    ) -> None:
        block = resolved.settings.openai_vlm
        if block is None or verifier.verifier_provider_id != PROVIDER_OPENAI:
            raise ValueError("OpenAI generation verification needs its configured window")
        self._resolved = resolved
        self._verifier = verifier
        self._window = block.window
        self._role: Literal["generation_count", "generation_verifier"] = (
            GENERATION_COUNT_STAGE if projection else "generation_verifier"
        )

    def new_record(self) -> VerifierJobRecord:
        return VerifierJobRecord(
            PROVIDER_OPENAI,
            self._verifier.verifier_model_id,
            VERIFIER_ROUTE_OPENAI,
            arm_id=self._window.arm_id,
            window_decision=self._window.authorizing_decision,
            transfers=ImageTransferLog(),
        )

    def admits_candidates(self, candidates: int) -> bool:
        return candidates <= self._window.role_limits.get(self._role, 0)

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
        candidate_sha256s: Mapping[str, str] | None = None,
        is_active: Callable[[], bool] | None = None,
        evidence_store: VisualEvidenceStore | None = None,
    ) -> AsyncIterator[GenerationVerifier]:
        from image_correction.openai_visual_verifier import OpenAIVisualTransport
        from image_correction.visual_composition import VisualEvidenceStore

        if (
            record.provider_id != PROVIDER_OPENAI
            or record.model_id != self._verifier.verifier_model_id
            or record.route != VERIFIER_ROUTE_OPENAI
            or record.window_decision != self._window.authorizing_decision
            or record.arm_id != self._window.arm_id
            or record.transfers is None
            or not candidate_sha256s
        ):
            record.refusal = REFUSAL_VERIFIER_BINDING
            yield RefusedGenerationVerifier(record.refusal, "OpenAI verifier binding differs.")
            return
        transport = OpenAIVisualTransport(
            self._resolved,
            role=self._role,
            job_id=job_id,
            original_sha256=original_prompt_sha256,
            allow_cloud=allow_cloud,
            evidence_store=evidence_store if evidence_store is not None else VisualEvidenceStore(),
            transfers=record.transfers,
            candidate_sha256s=candidate_sha256s,
            is_active=is_active,
        )
        refusal = await run_non_abandonable_thread(transport.verification_slot_refusal)
        if refusal is not None:
            record.refusal = refusal
            yield RefusedGenerationVerifier(refusal, "OpenAI verifier did not admit the job.")
            return
        verifier = VisualVerifier(self._resolved.project_paths.root, self._verifier, transport)
        try:
            yield _CountingVerifier(
                verifier, record, take_count_evidence=transport.take_generation_count_evidence
            )
        finally:
            if transport.ledger_calls is not None:
                record.ledger_calls = transport.ledger_calls


class GeminiGenerationVerifierSource:
    """The ``gemini`` route: stage ``generation_verifier`` of the ``gemini_vlm`` window.

    The composition is inert (no key is read and nothing is sent); it opens the window's ledger and
    pinned job list. A profile without the policy block or the stage fails here, never a fallback.
    """

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        *,
        client_factory: GeminiClientFactory | None = None,
    ) -> None:
        from image_correction.gemini_generation_observation import GENERATION_VERIFIER_CALL_PREFIX
        from image_correction.gemini_vlm_provider import gemini_provider_from_settings
        from image_correction.gemini_vlm_settings import GEMINI_GENERATION_VERIFIER_STAGE
        from image_correction.visual_composition import visual_verifier_settings_from_runtime
        from image_correction.vlm_providers import ProviderSetupError

        settings = resolved.settings
        pipeline = settings.generation_pipeline
        policy = None if pipeline is None else pipeline.generation_verifier
        block = settings.gemini_vlm
        if policy is None or block is None or policy.provider_id != PROVIDER_GEMINI:
            raise ProviderSetupError("the Gemini generation verifier is not configured")
        self._resolved = resolved
        self._policy = policy
        self._window = block.window
        self._verifier = visual_verifier_settings_from_runtime(
            settings, selection=policy, verifier_role="generation_verifier"
        )
        self._provider = gemini_provider_from_settings(
            resolved,
            stage=GEMINI_GENERATION_VERIFIER_STAGE,
            model_id=policy.model_id,
            call_prefix=GENERATION_VERIFIER_CALL_PREFIX,
            client_factory=client_factory,
        )

    def new_record(self) -> VerifierJobRecord:
        return VerifierJobRecord(
            PROVIDER_GEMINI,
            self._policy.model_id,
            VERIFIER_ROUTE_GEMINI,
            arm_id=self._window.arm_id,
            window_decision=self._window.authorizing_decision,
            transfers=ImageTransferLog(),
        )

    def admits_candidates(self, candidates: int) -> bool:
        return candidates <= self._policy.max_calls_per_job

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
        expected_requests: Mapping[str, GenerationVerificationRequest] | None = None,
        verification_skipped: bool = False,
        is_active: Callable[[], bool] | None = None,
        evidence_store: VisualEvidenceStore | None = None,
        job_mode: str | None = None,
    ) -> AsyncIterator[GenerationVerifier]:
        from image_correction.gemini_generation_observation import (
            BoundGeminiGenerationVerifier,
            GeminiGenerationVerifierTransport,
        )
        from image_correction.visual_composition import VisualEvidenceStore

        if verification_skipped and not expected_requests:
            record.verification_skipped = True
            yield RefusedGenerationVerifier(VERIFICATION_SKIPPED, "No verification was planned.")
            return
        record.verification_skipped = False
        if not verifier_may_attest(PROVIDER_GEMINI, self._policy.attesting_providers):
            record.refusal = REFUSAL_VERIFIER_NOT_LISTED
            yield RefusedGenerationVerifier(REFUSAL_VERIFIER_NOT_LISTED, _NOT_LISTED_MESSAGE)
            return
        if (
            (record.provider_id, record.model_id) != (PROVIDER_GEMINI, self._policy.model_id)
            or record.route != VERIFIER_ROUTE_GEMINI
            or record.arm_id != self._window.arm_id
            or record.window_decision != self._window.authorizing_decision
            or record.transfers is None
            or not expected_requests
            # The window is asked under the job's real mode; a caller that states none gets none.
            or job_mode is None
        ):
            record.refusal = REFUSAL_VERIFIER_BINDING
            yield RefusedGenerationVerifier(record.refusal, "Gemini verifier binding differs.")
            return
        transport = GeminiGenerationVerifierTransport(
            self._provider,
            job_id=job_id,
            job_mode=job_mode,
            original_prompt_sha256=original_prompt_sha256,
            allow_cloud=allow_cloud,
            role_cap=self._policy.max_calls_per_job,
            call_timeout_seconds=self._policy.timeout_seconds,
            expected_requests=expected_requests,
            watermark_check=self._verifier.watermark_check,
            evidence_store=evidence_store if evidence_store is not None else VisualEvidenceStore(),
            transfers=record.transfers,
            is_active=is_active,
        )
        refusal = await run_non_abandonable_thread(transport.verification_slot_refusal)
        if refusal is None and await self._provider.reservations(job_id) is None:
            # The ledger cannot hold this job (or cannot be read): known before the key is read.
            refusal = REFUSAL_GEMINI_LEDGER
        if refusal is not None:
            record.refusal = refusal
            yield RefusedGenerationVerifier(refusal, "Gemini verifier did not admit the job.")
            return
        verifier = VisualVerifier(self._resolved.project_paths.root, self._verifier, transport)
        try:
            yield _CountingVerifier(
                BoundGeminiGenerationVerifier(
                    verifier, transport, expected_requests, record.observations
                ),
                record,
            )
        finally:
            transport.close()
            record.ledger_calls = await self._provider.reservations(job_id)


@dataclass(frozen=True, slots=True)
class ClaudeArmVerifierSettings:
    """The validated inputs of the arm verifier, resolved once at composition."""

    verifier: VisualVerifierSettings
    arm_id: str
    authorizing_decision: str
    # The profile's ``verification.attesting_providers``; an unlisted ``claude`` spends no call.
    attesting_providers: tuple[str, ...]
    project_root: Path = field(repr=False)


class ClaudeArmGenerationVerifierSource:
    """The ``claude`` route: the primary Haiku arm's verification (decision 412).

    One ``ClaudeVisualVerifierTransport`` per job (its binding names the job and the arm label),
    closed when the session ends, whatever the outcome. The controller, and so the ledger and its
    arm window, is shared with the rest of the arm; no admission rule is added here.
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        manifest: ArmJobManifest,
        settings: ClaudeArmVerifierSettings,
    ) -> None:
        if not controller.allows(CLAUDE_PRIMARY_VERIFY_ROLE):
            raise ClaudeSetupError("the primary arm's verification is not enabled by the profile")
        verifier = settings.verifier
        if (
            verifier.verifier_provider_id != CLAUDE_PROVIDER_ID
            or verifier.verifier_model_id != controller.model_id
            or verifier.protocol != "observation_first_v1"
        ):
            raise ClaudeSetupError("the primary arm's verifier identity does not match")
        admission = controller.arm_admission()
        if (
            manifest.authorizing_decision != admission.authorizing_decision
            or settings.authorizing_decision != admission.authorizing_decision
            or settings.arm_id != admission.arm_id
        ):
            raise ClaudeSetupError("the arm job manifest names another authorizing decision")
        self._controller = controller
        self._manifest = manifest
        self._settings = settings
        self._transfers = ImageTransferLog()

    def new_record(self) -> VerifierJobRecord:
        verifier = self._settings.verifier
        return VerifierJobRecord(
            verifier.verifier_provider_id,
            verifier.verifier_model_id,
            VERIFIER_ROUTE_PRIMARY_CLOUD,
            arm_id=self._settings.arm_id,
            window_decision=self._settings.authorizing_decision,
            transfers=self._transfers,
        )

    @asynccontextmanager
    async def session(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str,
        record: VerifierJobRecord,
    ) -> AsyncIterator[GenerationVerifier]:
        refusal: tuple[str, str] | None = None
        if not verifier_may_attest(
            self._settings.verifier.verifier_provider_id, self._settings.attesting_providers
        ):
            refusal = (REFUSAL_VERIFIER_NOT_LISTED, _NOT_LISTED_MESSAGE)
        elif allow_cloud is not True:
            refusal = (REFUSAL_CLOUD_NOT_ALLOWED, "Request policy forbids cloud verification.")
        elif not self._manifest.admits(
            mode=ARM_GENERATION_MODE, original_sha256=original_prompt_sha256
        ):
            refusal = (REFUSAL_JOB_NOT_REGISTERED, "The job is not in the arm's job manifest.")
        if refusal is not None:
            # Before any ledger access or transport: nothing is reserved and nothing is sent.
            record.refusal = refusal[0]
            yield RefusedGenerationVerifier(*refusal)
            return
        transport = ClaudeVisualVerifierTransport(
            self._controller.client,
            None,
            allow_cloud=True,
            escalation=ClaudeVisualEscalationBinding(
                self._controller, job_id, CLAUDE_PRIMARY_VLM_TRIGGER, CLAUDE_PRIMARY_VERIFY_ROLE
            ),
            transfers=self._transfers,
        )
        try:
            verifier = VisualVerifier(
                self._settings.project_root, self._settings.verifier, transport
            )
            yield _CountingVerifier(verifier, record)
        finally:
            transport.close()
            record.ledger_calls = await self._ledger_calls(job_id)

    async def _ledger_calls(self, job_id: str) -> int | None:
        """The ledger's count of the job's arm verification calls; ``None`` when unreadable."""

        ledger = self._controller.ledger
        try:
            return int(
                await run_non_abandonable_thread(
                    ledger.escalation_role_calls, job_id, CLAUDE_PRIMARY_VERIFY_ROLE
                )
            )
        except Exception:
            return None


def claude_arm_verifier_source_from_settings(
    resolved: ResolvedRuntimeSettings, *, ledger: ClaudeCallLedger | None
) -> ClaudeArmGenerationVerifierSource:
    """The arm verifier of a profile whose ``verification.provider_id`` is ``claude``.

    Inert: no credential is read and nothing is sent here. A profile that does not admit the arm's
    verification, or a missing shared ledger, fails the composition (never a Qwen verifier).
    """

    from image_correction.claude_arm_manifest import load_arm_job_manifest
    from image_correction.claude_escalation import escalation_controller_from_settings
    from image_correction.claude_settings import ArmLimits
    from image_correction.visual_composition import claude_verifier_settings_from_runtime

    settings = resolved.settings
    claude = settings.claude
    if claude is None or ledger is None:
        raise ClaudeSetupError("the primary arm's verification needs the Claude profile and ledger")
    controller = escalation_controller_from_settings(
        resolved, CLAUDE_PRIMARY_VERIFY_ROLE, ledger=ledger
    )
    if controller is None:
        raise ClaudeSetupError("the primary arm's verification is not enabled by the profile")
    arm = claude.escalation.primary_vlm_arm
    if arm.authorizing_decision is None or arm.arm_id is None:
        raise ClaudeSetupError("the primary VLM arm is not declared")
    # The outer deadline is the profile's ``verification.timeout_seconds`` (validated not below the
    # Claude client's own deadline), not the client's.
    selection = settings.generation_verification
    verifier = claude_verifier_settings_from_runtime(
        resolved, controller, selection=selection, verifier_role="generation_verifier"
    ).model_copy(update={"timeout_seconds": selection.timeout_seconds})
    return ClaudeArmGenerationVerifierSource(
        controller,
        load_arm_job_manifest(resolved.project_paths, arm, ArmLimits.of(claude)),
        ClaudeArmVerifierSettings(
            verifier=verifier,
            arm_id=arm.arm_id,
            authorizing_decision=arm.authorizing_decision,
            attesting_providers=selection.attesting_providers,
            project_root=resolved.project_paths.root,
        ),
    )


__all__ = [
    "ARM_GENERATION_MODE",
    "REFUSAL_CLOUD_NOT_ALLOWED",
    "REFUSAL_JOB_NOT_REGISTERED",
    "REFUSAL_VERIFIER_NOT_LISTED",
    "VERIFIER_ROUTE_GEMINI",
    "VERIFIER_ROUTE_LOCAL",
    "VERIFIER_ROUTE_PRIMARY_CLOUD",
    "ClaudeArmGenerationVerifierSource",
    "ClaudeArmVerifierSettings",
    "GeminiGenerationVerifierSource",
    "GenerationVerifier",
    "GenerationVerifierSource",
    "LocalGenerationVerifierSource",
    "OpenAIGenerationVerifierSource",
    "RefusedGenerationVerifier",
    "VerifierJobRecord",
    "claude_arm_verifier_source_from_settings",
]
