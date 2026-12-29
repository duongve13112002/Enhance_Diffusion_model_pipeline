"""The independently qualified OpenAI visual COUNT reader for edit jobs."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING

from .count_qualification import (
    CountQualificationError,
    CountRouteStopError,
    openai_edit_count_trial,
)
from .count_route_reading import (
    COUNT_ROUTE_CALL_FAILED,
    COUNT_ROUTE_CLOUD_FORBIDDEN,
    COUNT_ROUTE_OPENAI_BUDGET_REFUSED,
    COUNT_ROUTE_ROW_UNMEASURED,
    CountRouteReading,
    CountRouteReadings,
    CountRouteRow,
    route_row_request,
)
from .image_transfer import ImageTransferLog
from .openai_visual_verifier import (
    OpenAIVisualTransport,
    VisualStageRequest,
    VisualVerifierCodec,
    _observation_schema,
    _require_count_request,
    _wire_images,
    count_visual_settings,
)
from .openai_vlm_ledger import CallsExhaustedError, DollarsExhaustedError, LedgerError, OpenAILedger
from .openai_vlm_provider import OpenAIVlmProvider, transfer_receipt
from .openai_vlm_settings import (
    COUNT_STAGE,
    CallAdmission,
    CountTrialGrant,
    OpenAIVlmSettings,
    registered_stage,
)
from .planner_attribution import record_edit_provider_failure
from .requirement_ledger import PlannerEscalationFailureCode
from .resources import run_non_abandonable_thread
from .verification_contracts import (
    OpenAIEditCountEvidence,
    VerificationReport,
    verification_relation,
    verification_trust,
)
from .visual_composition import VisualEvidenceStore
from .visual_verifier import (
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
    observation_prompt,
)
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import ProviderImage

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings
    from .editor_contracts import ImagePayload

_BUDGET_REFUSALS = frozenset(
    code.value
    for code in (
        PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
        PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED,
        PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
    )
)


def count_media_receipts(request: VisualVerificationRequest) -> tuple[str, str]:
    source = ProviderImage(
        "SOURCE", request.source.descriptor.media_type.value, request.source.data
    )
    candidate = ProviderImage(
        "CANDIDATE", request.candidate.descriptor.media_type.value, request.candidate.data
    )
    return transfer_receipt(0, source), transfer_receipt(1, candidate)


def _trial_job(original: str) -> str:
    """A trial's identity stays stable across interrupts of its reviewed run."""
    return f"count-qual.{original}"


class OpenAICountVerifier:
    """Run the same edit COUNT request in production and the registered qualification."""

    def __init__(self, resolved: ResolvedRuntimeSettings) -> None:
        self._resolved = resolved
        self._visual = count_visual_settings(resolved.settings)
        block = resolved.settings.openai_vlm
        if block is None:
            raise ValueError("OpenAI count has no configured window")
        self._window: OpenAIVlmSettings = block
        self._qualified_trials: dict[str, tuple[CountTrialGrant, tuple[str, str], str]] = {}

    def may_attest(self, planner_provider: str, planner_model: str) -> bool:
        relation = verification_relation(
            planner_provider, planner_model, PROVIDER_OPENAI, self._window.model
        )
        return verification_trust(relation, self._visual.independence_scope)

    async def verify_for_job(
        self,
        request: VisualVerificationRequest,
        *,
        job_id: str,
        original_sha256: str,
        expected_candidate_sha256: str,
        deadline_monotonic: float | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
        count_trial: CountTrialGrant | None = None,
    ) -> VerificationReport:
        """Carry a decision- or trial-owned CANDIDATE digest to transfer admission."""
        _require_count_request(request)
        evidence = VisualEvidenceStore()
        transport = OpenAIVisualTransport(
            self._resolved,
            role=COUNT_STAGE,
            job_id=job_id,
            original_sha256=original_sha256,
            allow_cloud=request.allow_cloud,
            evidence_store=evidence,
            transfers=ImageTransferLog(),
            source_sha256=request.source.descriptor.sha256,
            candidate_sha256s={request.request_id: expected_candidate_sha256},
            is_active=is_active,
            dispatch_is_active=dispatch_is_active,
            count_trial=count_trial,
        )
        verifier = VisualVerifier(self._resolved.project_paths.root, self._visual, transport)
        report = await verifier.verify_live(request, deadline_monotonic=deadline_monotonic)
        result = evidence.for_request(request.request_id)
        raw = None if result is None else result.response
        variant = transport.count_variant_sha256
        receipts = count_media_receipts(request)
        if (
            raw is None
            or result is None
            or result.prompt_sha256 != report.provenance.prompt_sha256
            or raw.provider_id != PROVIDER_OPENAI
            or raw.model != self._visual.verifier_model_id
            or raw.identity_verified is not True
            or raw.request_sha256 is None
            or raw.call_id_sha256 is None
            or variant is None
            or tuple(
                (record.get("index"), record.get("role"), record.get("receipt"))
                for record in raw.image_transfers
            )
            != tuple((index, COUNT_STAGE, receipt) for index, receipt in enumerate(receipts))
        ):
            raise VisualVerifierError(
                "openai_count_unbound", "OpenAI COUNT evidence is incomplete."
            )
        return VerificationReport(
            payload=report.payload,
            provenance=report.provenance,
            openai_count=OpenAIEditCountEvidence(
                request_id=request.request_id,
                claim_sha256=generation_prompt_sha256(request.original_prompt),
                original_sha256=original_sha256 if count_trial is None else None,
                trial_registration_sha256=original_sha256 if count_trial is not None else None,
                request_sha256=raw.request_sha256,
                response_sha256=raw.sha256,
                reservation_sha256=raw.call_id_sha256,
                variant_sha256=variant,
                source_receipt=receipts[0],
                candidate_receipt=receipts[1],
            ),
        )

    def preflight_qualification(self, requests: Iterable[VisualVerificationRequest]) -> None:
        """Require the pinned, exact edit trials and room for the complete batch."""
        settings = self._resolved.settings
        paths = self._resolved.project_paths
        self._qualified_trials.clear()
        count = settings.count_verification
        if (
            count is None
            or count.qualification is None
            or count.use != "qualify_only"
            or not settings.policy.allow_cloud
        ):
            raise CountQualificationError(
                "OpenAI edit COUNT trials need an enabled qualify_only profile"
            )
        codec = VisualVerifierCodec(settings, COUNT_STAGE)
        demands: Counter[str] = Counter()
        prepared: dict[str, tuple[CountTrialGrant, tuple[str, str], str]] = {}
        verifier = VisualVerifier(paths.root, self._visual, self._offline)
        try:
            grants = self._window.registered(paths)
            for request in requests:
                _require_count_request(request)
                trial = openai_edit_count_trial(
                    count.qualification.set_sha256, request.request_id, request.original_prompt
                )
                original = trial.registration_sha256
                grant = grants.get(("edit", original))
                receipts = count_media_receipts(request)
                if (
                    grant is None
                    or grant.count_trial != trial
                    or grant.receipts(COUNT_STAGE) != receipts
                ):
                    raise ValueError("qualification needs an exact standalone edit grant")
                call = verifier.build_observation_call(request)
                OpenAIVlmProvider.prepare(
                    VisualStageRequest(
                        call_id=request.request_id,
                        prompt_revision=call.prompt_revision,
                        system_text=call.system_text,
                        user_text=call.user_text,
                        schema=_observation_schema(call.response_schema),
                        images=_wire_images(call.images),
                        observation=request,
                        count_original_sha256=original,
                    ),
                    CallAdmission(
                        role=COUNT_STAGE,
                        mode="edit",
                        original_sha256=original,
                        source_receipts=receipts,
                        count_trial=trial,
                    ),
                    settings=self._window,
                    codec=codec,
                    grant=grant,
                )
                demands[original] += 1
                if request.request_id in prepared:
                    raise ValueError("an OpenAI edit COUNT trial ID is repeated")
                prepared[request.request_id] = (trial, receipts, call.prompt_sha256)
            self.require_capacity(
                demands, unused_jobs=frozenset(_trial_job(original) for original in demands)
            )
        except (ValueError, VisualVerifierError, LedgerError) as error:
            raise CountQualificationError(
                "OpenAI edit COUNT qualification preflight refused"
            ) from error
        self._qualified_trials = prepared

    @staticmethod
    async def _offline(_call: object) -> str:
        raise RuntimeError("the offline OpenAI COUNT renderer cannot send")

    def require_capacity(
        self, demands: Counter[str], *, unused_jobs: frozenset[str] = frozenset()
    ) -> None:
        ledger = OpenAILedger(
            self._resolved.project_paths,
            self._window,
            stage=registered_stage(COUNT_STAGE, "edit"),
        )
        ledger.require_batch_capacity(
            {
                ("edit", original): (calls, self._window.max_output_tokens)
                for original, calls in demands.items()
            },
            unused_jobs=unused_jobs,
        )

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport:
        """The qualification runner's bound claim ledger job."""
        expected = self._qualified_trials.pop(request.request_id, None)
        if (
            expected is None
            or expected[0].claim_sha256 != generation_prompt_sha256(request.original_prompt)
            or expected[1:]
            != (count_media_receipts(request), observation_prompt(request).prompt_sha256)
        ):
            raise CountRouteStopError("OpenAI COUNT trial grant or exact media was refused")
        trial = expected[0]
        original = trial.registration_sha256
        try:
            return await self.verify_for_job(
                request,
                job_id=_trial_job(original),
                original_sha256=original,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
                deadline_monotonic=deadline_monotonic,
                count_trial=trial,
            )
        except VisualVerifierError as error:
            if error.reason in _BUDGET_REFUSALS or error.code == "openai_verifier_request_refused":
                raise CountRouteStopError("OpenAI COUNT trial admission was refused") from None
            raise CountRouteStopError("OpenAI COUNT trial did not produce a bound reply") from None


class OpenAICountRouteReader:
    route_kind = PROVIDER_OPENAI

    def __init__(self, resolved: ResolvedRuntimeSettings) -> None:
        self._verifier = OpenAICountVerifier(resolved)

    async def read(
        self,
        *,
        job_id: str,
        service_id: str,
        rows: Sequence[CountRouteRow],
        source: ImagePayload,
        candidate: ImagePayload,
        expected_candidate_sha256: str | None = None,
        planner_provider_id: str,
        planner_model_id: str,
        allow_cloud: bool,
        deadline_monotonic: float | None = None,
        original_prompt_sha256: str | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings:
        if (
            not rows
            or original_prompt_sha256 is None
            or expected_candidate_sha256 is None
            or candidate.descriptor.sha256 != expected_candidate_sha256
            or any(row.reading is None for row in rows)
            or len({row.requirement_id for row in rows}) != len(rows)
        ):
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        if allow_cloud is not True:
            return CountRouteReadings((), COUNT_ROUTE_CLOUD_FORBIDDEN)
        if not self._verifier.may_attest(planner_provider_id, planner_model_id):
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        if (is_active is not None and not is_active()) or (
            deadline_monotonic is not None and time.monotonic() >= deadline_monotonic
        ):
            return CountRouteReadings((), COUNT_ROUTE_CALL_FAILED)
        readings: list[CountRouteReading] = []
        try:
            await run_non_abandonable_thread(
                self._verifier.require_capacity, Counter({original_prompt_sha256: len(rows)})
            )
            for row in rows:
                request = route_row_request(
                    row,
                    job_id=job_id,
                    service_id=service_id,
                    source=source,
                    candidate=candidate,
                    planner_provider_id=planner_provider_id,
                    planner_model_id=planner_model_id,
                    allow_cloud=True,
                )
                report = await self._verifier.verify_for_job(
                    request,
                    job_id=job_id,
                    original_sha256=original_prompt_sha256,
                    expected_candidate_sha256=expected_candidate_sha256,
                    deadline_monotonic=deadline_monotonic,
                    is_active=is_active,
                    dispatch_is_active=dispatch_is_active,
                )
                if is_active is not None and not is_active():
                    return CountRouteReadings(tuple(readings), COUNT_ROUTE_CALL_FAILED)
                readings.append(CountRouteReading(row, request, report))
        except (ValueError, LedgerError, VisualVerifierError) as error:
            budget = isinstance(error, (CallsExhaustedError, DollarsExhaustedError)) or (
                isinstance(error, VisualVerifierError) and error.reason in _BUDGET_REFUSALS
            )
            reason = COUNT_ROUTE_OPENAI_BUDGET_REFUSED if budget else COUNT_ROUTE_CALL_FAILED
            record_edit_provider_failure(
                provider=PROVIDER_OPENAI,
                role=COUNT_STAGE,
                phase="ledger_reservation" if budget else "verification",
                reason=reason,
                error=error,
            )
            return CountRouteReadings(tuple(readings), reason)
        return CountRouteReadings(tuple(readings))
