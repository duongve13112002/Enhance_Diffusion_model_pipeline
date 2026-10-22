"""The primary Claude count route (R-256, decisions 316(3), 318(1); R3-COUNT-ROUTES).

``count_verification.route: claude`` reads a COUNT row with one labelled Claude call: role
``count``, trigger ``primary_count_route`` (never a decision-236 fallback), the configured,
approved and priced Claude model, the observation-first protocol (the only one that reads a
typed count), and a ledger reservation made before dispatch under the shared escalation budget
(per job, rolling day, API-error stop, monthly USD guard).

Fail-closed: a ledger refusal (any budget, a reused call id, a locked or refused ledger) is
``ClaudeCountBudgetRefusedError`` and a setup failure (credential, client or request
construction) ``ClaudeCountSetupRefusedError``; neither is ever a reading or a provider
failure. A paid batch (the qualification runner) is priced whole before its first call
(pre-mortem Flaw 4) and stops at any refusal. The reading itself is judged by the same F4
functions as every other route.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from image_correction.call_limits import valid_limit
from image_correction.claude_call_ledger import ClaudeLedgerError, EscalationBatchCapacity
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_settings import CLAUDE_COUNT_ROLE, CLAUDE_COUNT_TRIGGER
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
    claude_stage_request,
)
from image_correction.count_qualification import CountRouteStopError
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import SecretLoadError
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

if TYPE_CHECKING:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_client import ClaudeClientFactory
    from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
    from image_correction.secrets import SecretLoader
    from image_correction.verification_contracts import VerificationReport
    from image_correction.visual_composition import VisualEvidenceStore

# Protocol-bound: only the observation-first protocol returns a typed count F4 can attest.
CLAUDE_COUNT_PROTOCOL: Final = "observation_first_v1"
_BUDGET_CODES: Final = frozenset(
    {
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
    }
)


class ClaudeCountBudgetRefusedError(CountRouteStopError):
    """The ledger refused a Claude count call (job, day, error stop or USD); no reading.

    A qualification run stops at it with no report (``CountRouteStopError``, pre-mortem Flaw 4).
    """

    def __init__(self, code: str) -> None:
        super().__init__(f"Claude count call refused by the budget: {code}")
        self.code = code


class ClaudeCountSetupRefusedError(CountRouteStopError):
    """A Claude count call failed before any provider answer (credential, client or request
    setup): a system failure, never a reading and never a provider ``call_failed`` row."""

    def __init__(self) -> None:
        super().__init__("Claude count call refused by its setup")


# Protocol-bound closed label: the ledger refused the call for a reason other than a budget.
LEDGER_REFUSED: Final = "ledger_refused"


def route_refusal(error: BaseException) -> str | None:
    """Why a Claude count call was refused before any reading, else ``None``.

    The closed budget label (``budget_refusal``); ``ledger_refused`` for any other ledger
    refusal in the cause chain (a reused call id, a locked or unknown ledger); ``setup`` for
    a credential or Claude setup failure. Anything else is a provider failure.
    """

    code = budget_refusal(error)
    if code is not None:
        return code
    setup = False
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ClaudeLedgerError):
            return LEDGER_REFUSED
        setup = setup or isinstance(current, (ClaudeSetupError, SecretLoadError))
        current = current.__cause__ or current.__context__
    return "setup" if setup else None


def budget_refusal(error: BaseException) -> str | None:
    """The closed budget label in ``error``'s cause chain, else ``None``."""

    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, PlannerProviderError):
            code = current.escalation_failure_code
            if code in _BUDGET_CODES:
                assert code is not None
                return code.value
        current = current.__cause__ or current.__context__
    return None


def claude_count_verifier_settings(settings: RuntimeSettings) -> VisualVerifierSettings:
    """The Claude counter's verifier settings, from ``count_verification.claude`` and the
    validated Claude client profile (bounds, the SDK revision the runtime verified)."""

    from image_correction.claude_runtime import verified_claude_runtime_revision

    block = settings.count_verification
    claude = settings.claude
    if block is None or block.claude is None or claude is None:
        raise ValueError("the claude count counter is not configured")
    return VisualVerifierSettings(
        independence_scope=settings.verification.independence_scope,
        verifier_provider_id=PROVIDER_CLAUDE,
        verifier_model_id=block.claude.model_id,
        verifier_runtime_revision=verified_claude_runtime_revision(),
        protocol=CLAUDE_COUNT_PROTOCOL,
        timeout_seconds=block.claude.timeout_seconds,
        max_response_bytes=claude.max_response_bytes,
        max_prompt_bytes=claude.max_prompt_bytes,
        max_image_bytes=claude.max_total_image_bytes,
        max_total_image_bytes=claude.max_total_image_bytes,
        max_images=claude.max_images,
    )


class ClaudeCountReader:
    """One labelled Claude count reading per request (``VisualVerifier.verify_live`` shape).

    ``job_id_of`` names the ledger job of a request (``verify_for_job`` names it directly),
    so the per-job caps hold per job: the escalation budget's and ``max_calls_per_job``
    (``count_verification.claude``) on this job's count calls, both checked inside the
    ledger reservation. A budget refusal raises ``ClaudeCountBudgetRefusedError``; every
    other failure is the verifier's ``VisualVerifierError`` (no reading).
    """

    def __init__(
        self,
        controller: ClaudeEscalationController,
        *,
        project_root: Path,
        settings: VisualVerifierSettings,
        evidence_store: VisualEvidenceStore,
        job_id_of: Callable[[VisualVerificationRequest], str],
        max_calls_per_job: int | None,
    ) -> None:
        if not controller.allows(CLAUDE_COUNT_ROLE):
            raise ValueError("the Claude count role is not enabled by the profile")
        if not valid_limit(max_calls_per_job):
            raise ValueError("the Claude count per-job cap must be a positive integer or null")
        if (
            settings.verifier_provider_id != PROVIDER_CLAUDE
            or settings.verifier_model_id != controller.model_id
            or settings.protocol != CLAUDE_COUNT_PROTOCOL
        ):
            raise ValueError("Claude count verifier identity mismatch")
        self._controller = controller
        self._root = project_root
        self._settings = settings
        self._evidence = evidence_store
        self._job_id_of = job_id_of
        self._max_calls_per_job = max_calls_per_job

    @property
    def settings(self) -> VisualVerifierSettings:
        return self._settings

    @property
    def max_calls_per_job(self) -> int | None:
        return self._max_calls_per_job

    @property
    def attempts_per_call(self) -> int:
        """Attempts one call reserves against every call cap (decision 321(2))."""

        return self._controller.client.settings.attempts_per_call

    def calls_spent(self, job_id: str) -> int:
        """The job's count attempts already counted toward ``max_calls_per_job``
        (read-only)."""

        return self._controller.ledger.escalation_role_calls(job_id, CLAUDE_COUNT_ROLE)

    def _binding(self, job_id: str) -> ClaudeVisualEscalationBinding:
        return ClaudeVisualEscalationBinding(
            self._controller,
            job_id,
            CLAUDE_COUNT_TRIGGER,
            CLAUDE_COUNT_ROLE,
            self._max_calls_per_job,
        )

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport:
        return await self.verify_for_job(
            request, job_id=self._job_id_of(request), deadline_monotonic=deadline_monotonic
        )

    async def verify_for_job(
        self,
        request: VisualVerificationRequest,
        *,
        job_id: str,
        deadline_monotonic: float | None = None,
    ) -> VerificationReport:
        """One labelled count reading charged to ``job_id``."""

        transport = ClaudeVisualVerifierTransport(
            self._controller.client,
            self._evidence,
            allow_cloud=True,
            escalation=self._binding(job_id),
        )
        try:
            verifier = VisualVerifier(self._root, self._settings, transport)
            return await verifier.verify_live(request, deadline_monotonic=deadline_monotonic)
        except VisualVerifierError as error:
            code = route_refusal(error)
            if code == "setup":
                raise ClaudeCountSetupRefusedError() from None
            if code is not None:
                raise ClaudeCountBudgetRefusedError(code) from None
            raise
        finally:
            transport.close()

    def usd_calls(self, requests: Sequence[VisualVerificationRequest]) -> list[ClaudeUsdCall]:
        """The worst-case USD bound of each request, from exactly the request it would send.

        Local only: renders the observation call, normalises its images and bounds its
        tokens (``ClaudeStageClient.prepare``); no credential is read and nothing is sent.
        """

        client = self._controller.client
        verifier = VisualVerifier(
            self._root,
            self._settings,
            ClaudeVisualVerifierTransport(client, self._evidence, allow_cloud=True),
        )
        calls: list[ClaudeUsdCall] = []
        for request in requests:
            stage = claude_stage_request(
                verifier.build_observation_call(request), self._binding(self._job_id_of(request))
            )
            _, receipt = client.prepare(stage, escalation=True)
            upper = receipt["input_tokens_upper_bound"]
            if type(upper) is not int:
                raise ValueError("Claude request has no input token bound")
            calls.append(client.usd_call(upper))
        return calls

    def batch_capacity(
        self, requests: Sequence[VisualVerificationRequest]
    ) -> EscalationBatchCapacity:
        """Pre-mortem Flaw 4: the escalation budget against every request of a paid batch."""

        return self._controller.ledger.escalation_batch_capacity(
            self._controller.client.settings.escalation.budget, self.usd_calls(requests)
        )


def claude_count_reader_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    job_id_of: Callable[[VisualVerificationRequest], str],
    evidence_store: VisualEvidenceStore | None = None,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    ledger: ClaudeCallLedger | None = None,
) -> ClaudeCountReader:
    """Compose the Claude counter of ``count_verification``; refused when it is not configured.

    Inert: no credential is read and no request is sent until a reading.
    """

    from image_correction.claude_escalation import escalation_controller_from_settings
    from image_correction.visual_composition import VisualEvidenceStore

    settings = claude_count_verifier_settings(resolved.settings)
    controller = escalation_controller_from_settings(
        resolved,
        CLAUDE_COUNT_ROLE,
        client_factory=client_factory,
        secret_loader=secret_loader,
        ledger=ledger,
    )
    if controller is None:
        raise ValueError(
            "the claude count route needs policy.allow_cloud, claude.enabled and "
            "claude.escalation.roles.count"
        )
    return ClaudeCountReader(
        controller,
        project_root=resolved.project_paths.root,
        settings=settings,
        evidence_store=evidence_store or VisualEvidenceStore(),
        job_id_of=job_id_of,
        max_calls_per_job=claude_count_cap(resolved.settings),
    )


def claude_count_cap(settings: RuntimeSettings) -> int | None:
    """``count_verification.claude.max_calls_per_job`` (validated <= the escalation cap)."""

    block = settings.count_verification
    if block is None or block.claude is None:
        raise ValueError("the claude count counter is not configured")
    return block.claude.max_calls_per_job


__all__ = [
    "CLAUDE_COUNT_PROTOCOL",
    "ClaudeCountBudgetRefusedError",
    "ClaudeCountReader",
    "budget_refusal",
    "claude_count_cap",
    "claude_count_reader_from_settings",
    "claude_count_verifier_settings",
]
