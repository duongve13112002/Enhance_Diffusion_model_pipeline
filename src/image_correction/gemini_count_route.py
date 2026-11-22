"""The primary Gemini count route (decision 555 part 1A; R-256, R3-COUNT-ROUTES).

``count_verification.route: gemini`` reads a COUNT row with one ledger-budgeted Gemini call: the
stage ``count`` of the ``gemini_vlm`` window (an edit-job stage), the configured and priced
``gemini_vlm.model``, the observation-first protocol (the only one that reads a typed count) and a
ledger reservation made before dispatch. It is the Claude route's twin on the Gemini ledger: the
same F4 functions judge the reading, and a reading attests only through a bound qualification
report of exactly this route (decision 309) and only when ``gemini`` is listed in
``verification.attesting_providers`` (decision 537).

Fail-closed: a window refusal (spent window, any cap, the error stop, the USD guard, an unregistered
job) is ``GeminiCountBudgetRefusedError`` and a setup failure (credential, client or request
construction) ``GeminiCountSetupRefusedError``; neither is ever a reading or a provider failure.
A paid batch (the qualification runner) is priced whole before its first call, read-only and
advisory (the reservation of each call stays authoritative), and stops at any refusal.

This module imports the Gemini provider and so the SDK: callers import it lazily, where a route is
actually composed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from image_correction.call_limits import valid_limit
from image_correction.count_qualification import CountRouteStopError
from image_correction.gemini_visual_transport import (
    GeminiVisualVerifierTransport,
    reservation_refused,
    visual_provider_request,
)
from image_correction.gemini_vlm_provider import GeminiVlmProvider, gemini_provider_from_settings
from image_correction.gemini_vlm_settings import GEMINI_COUNT_STAGE
from image_correction.secrets import SecretLoadError
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from image_correction.vlm_provider_ids import PROVIDER_GEMINI
from image_correction.vlm_providers import ProviderSetupError
from image_correction.window_refusal import is_window_refusal

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
    from image_correction.gemini_vlm_ledger import GeminiBatchCapacity
    from image_correction.gemini_vlm_provider import GeminiClientFactory
    from image_correction.verification_contracts import VerificationReport
    from image_correction.visual_composition import VisualEvidenceStore

# Protocol-bound: only the observation-first protocol returns a typed count F4 can attest.
GEMINI_COUNT_PROTOCOL: Final = "observation_first_v1"
# Protocol-bound ledger call-id prefixes: a route reading and a SOURCE count never share a call id
# with each other, with another stage, or with another provider's ledger.
GEMINI_COUNT_CALL_PREFIX: Final = "gemini-count"
GEMINI_COUNT_SOURCE_CALL_PREFIX: Final = "gemini-count-source"
# Protocol-bound: the verifier error code of a Gemini window refusal, and the closed label of a
# setup failure (no provider answer was ever produced).
GEMINI_WINDOW_REFUSED_CODE: Final = f"{PROVIDER_GEMINI}_request_refused"
SETUP_REFUSED: Final = "setup"


class GeminiCountBudgetRefusedError(CountRouteStopError):
    """The Gemini window refused a count call (any cap, the error stop, USD or an unregistered
    job); nothing was sent. A qualification run stops at it with no report."""

    def __init__(self, code: str) -> None:
        super().__init__(f"Gemini count call refused by the window: {code}")
        self.code = code


class GeminiCountSetupRefusedError(CountRouteStopError):
    """A Gemini count call failed before any provider answer (credential, client or request
    setup): a system failure, never a reading and never a provider ``call_failed`` row."""

    def __init__(self) -> None:
        super().__init__("Gemini count call refused by its setup")


def gemini_count_refusal(error: BaseException) -> str | None:
    """Why a Gemini count call was refused before any reading, else ``None``.

    A closed window refusal (``VisualVerifierError`` code and reason pair) is its reason;
    ``setup`` is a provider setup or credential failure anywhere in the cause chain. Anything
    else is a provider failure.
    """

    seen: set[int] = set()
    current: BaseException | None = error
    setup = False
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        # Only this provider's own refusal code counts: a Claude-coded refusal is never ours.
        if (
            isinstance(current, VisualVerifierError)
            and current.code == GEMINI_WINDOW_REFUSED_CODE
            and is_window_refusal(current.code, current.reason)
        ):
            assert current.reason is not None
            return current.reason
        setup = setup or isinstance(current, (ProviderSetupError, SecretLoadError))
        current = current.__cause__ or current.__context__
    return SETUP_REFUSED if setup else None


def gemini_count_verifier_settings(settings: RuntimeSettings) -> VisualVerifierSettings:
    """The Gemini counter's verifier settings, from ``count_verification.gemini`` and the
    validated ``gemini_vlm`` block (model, byte and image bounds)."""

    block = settings.count_verification
    window = settings.gemini_vlm
    if (
        block is None
        or block.gemini is None
        or window is None
        or not window.enabled
        or window.images is None
    ):
        raise ValueError("the gemini count counter is not configured")
    return VisualVerifierSettings(
        independence_scope=settings.verification.independence_scope,
        verifier_provider_id=PROVIDER_GEMINI,
        verifier_model_id=window.model,
        protocol=GEMINI_COUNT_PROTOCOL,
        timeout_seconds=block.gemini.timeout_seconds,
        max_response_bytes=window.max_response_bytes,
        max_prompt_bytes=settings.verification.max_prompt_bytes,
        max_images=window.images.max_images_per_call,
    )


def original_prompt_digest(request: VisualVerificationRequest) -> str:
    """The pre-registered job digest of a request that carries its own prompt (the qualification
    runner registers each claim as a job; production passes the job's original prompt digest)."""

    return hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()


class GeminiCountReader:
    """One Gemini count reading per request (``VisualVerifier.verify_live`` shape).

    ``job_id_of`` names the ledger job of a request (``verify_for_job`` names it directly), so the
    per-job caps hold per job: the window's and ``max_calls_per_job``
    (``count_verification.gemini``) on this job's count calls, both checked inside the ledger
    reservation. A window refusal raises ``GeminiCountBudgetRefusedError``; every other failure is
    the verifier's ``VisualVerifierError`` (no reading). There is no repair and no retry: one call
    per request.
    """

    def __init__(
        self,
        provider: GeminiVlmProvider,
        *,
        project_root: Path,
        settings: VisualVerifierSettings,
        evidence_store: VisualEvidenceStore,
        job_id_of: Callable[[VisualVerificationRequest], str],
        max_calls_per_job: int | None,
    ) -> None:
        if not isinstance(provider, GeminiVlmProvider):
            raise ValueError("the Gemini count reader needs a Gemini provider")
        if not valid_limit(max_calls_per_job):
            raise ValueError("the Gemini count per-job cap must be a positive integer or null")
        if (
            settings.verifier_provider_id != PROVIDER_GEMINI
            or settings.verifier_model_id != provider.model_id
            or settings.protocol != GEMINI_COUNT_PROTOCOL
        ):
            raise ValueError("Gemini count verifier identity mismatch")
        self._provider = provider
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
        """Attempts one call reserves against every call cap (the client sends no retry)."""

        return 1

    async def calls_spent(self, job_id: str) -> int | None:
        """The job's count calls already booked (read-only; ``None``: the ledger is unreadable)."""

        return await self._provider.reservations(job_id)

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport:
        return await self.verify_for_job(
            request,
            job_id=self._job_id_of(request),
            original_prompt_sha256=original_prompt_digest(request),
            deadline_monotonic=deadline_monotonic,
        )

    async def verify_for_job(
        self,
        request: VisualVerificationRequest,
        *,
        job_id: str,
        original_prompt_sha256: str,
        deadline_monotonic: float | None = None,
    ) -> VerificationReport:
        """One count reading charged to ``job_id``, admitted under the job's original prompt."""

        transport = GeminiVisualVerifierTransport(
            self._provider,
            self._evidence,
            allow_cloud=True,
            job_id=job_id,
            original_prompt_sha256=original_prompt_sha256,
            role_cap=self._max_calls_per_job,
        )
        try:
            verifier = VisualVerifier(self._root, self._settings, transport)
            return await verifier.verify_live(request, deadline_monotonic=deadline_monotonic)
        except VisualVerifierError as error:
            code = gemini_count_refusal(error)
            if code == SETUP_REFUSED:
                raise GeminiCountSetupRefusedError() from None
            if code is not None:
                raise GeminiCountBudgetRefusedError(code) from None
            raise
        finally:
            transport.close()

    def unregistered(self, requests: Sequence[VisualVerificationRequest]) -> tuple[str, ...]:
        """The request ids whose original prompt is not on the pinned job manifest (each would
        be refused at admission, so a batch with any of them can never complete)."""

        return tuple(
            request.request_id
            for request in requests
            if not self._provider.job_registered(original_prompt_digest(request))
        )

    def batch_capacity(self, requests: Sequence[VisualVerificationRequest]) -> GeminiBatchCapacity:
        """Read-only advisory of the whole paid batch against the window (local pricing only).

        Each request is priced from exactly the request it would send (its observation call, its
        images fitted); no credential is read and nothing is reserved or sent.
        """

        verifier = VisualVerifier(
            self._root,
            self._settings,
            GeminiVisualVerifierTransport(
                self._provider,
                self._evidence,
                allow_cloud=True,
                job_id="pricing",
                original_prompt_sha256="",
            ),
        )
        calls = [
            self._provider.usd_call(
                visual_provider_request(
                    verifier.build_observation_call(request), f"{GEMINI_COUNT_CALL_PREFIX}.price"
                )
            )
            for request in requests
        ]
        return self._provider.batch_capacity(calls)


def gemini_count_provider(
    resolved: ResolvedRuntimeSettings,
    *,
    call_prefix: str,
    client_factory: GeminiClientFactory | None = None,
) -> GeminiVlmProvider:
    """The ``count`` stage provider of the profile's ``gemini_vlm`` window (model from the
    window; ``call_prefix`` keeps route readings and SOURCE counts on distinct call ids)."""

    return gemini_provider_from_settings(
        resolved,
        stage=GEMINI_COUNT_STAGE,
        model_id=gemini_count_verifier_settings(resolved.settings).verifier_model_id,
        call_prefix=call_prefix,
        client_factory=client_factory,
    )


def gemini_source_refusal(error: BaseException) -> bool:
    """Whether a SOURCE-count call failed before any provider answer.

    A ledger reservation refusal (window, USD, caps), an unregistered job, a credential, client
    or request setup failure anywhere in the cause chain: ``counter_refused``, never a provider
    ``counter_failed``.
    """

    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(
            current, (ProviderSetupError, SecretLoadError, GeminiCountBudgetRefusedError)
        ) or reservation_refused(current):
            return True
        current = current.__cause__ or current.__context__
    return False


def gemini_count_reader_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    job_id_of: Callable[[VisualVerificationRequest], str],
    evidence_store: VisualEvidenceStore | None = None,
    client_factory: GeminiClientFactory | None = None,
) -> GeminiCountReader:
    """Compose the Gemini counter of ``count_verification``; refused when it is not configured.

    Inert: no credential is read and no request is sent until a reading. The ledger file and the
    pinned job list are opened (``gemini_provider_from_settings``).
    """

    from image_correction.visual_composition import VisualEvidenceStore

    settings = gemini_count_verifier_settings(resolved.settings)
    provider = gemini_count_provider(
        resolved, call_prefix=GEMINI_COUNT_CALL_PREFIX, client_factory=client_factory
    )
    return GeminiCountReader(
        provider,
        project_root=resolved.project_paths.root,
        settings=settings,
        evidence_store=evidence_store or VisualEvidenceStore(),
        job_id_of=job_id_of,
        max_calls_per_job=gemini_count_cap(resolved.settings),
    )


def gemini_count_cap(settings: RuntimeSettings) -> int | None:
    """``count_verification.gemini.max_calls_per_job`` (validated against the window's caps)."""

    block = settings.count_verification
    if block is None or block.gemini is None:
        raise ValueError("the gemini count counter is not configured")
    return block.gemini.max_calls_per_job


__all__ = [
    "GEMINI_COUNT_CALL_PREFIX",
    "GEMINI_COUNT_PROTOCOL",
    "GEMINI_COUNT_SOURCE_CALL_PREFIX",
    "GEMINI_WINDOW_REFUSED_CODE",
    "SETUP_REFUSED",
    "GeminiCountBudgetRefusedError",
    "GeminiCountReader",
    "GeminiCountSetupRefusedError",
    "gemini_count_cap",
    "gemini_count_provider",
    "gemini_count_reader_from_settings",
    "gemini_count_refusal",
    "gemini_count_verifier_settings",
    "gemini_source_refusal",
    "original_prompt_digest",
]
