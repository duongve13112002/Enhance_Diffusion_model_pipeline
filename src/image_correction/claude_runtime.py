"""Inert composition of configured Claude roles and the shared durable budget."""

from __future__ import annotations

import importlib.metadata
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from image_correction.claude_capabilities import ClaudePreDispatchError, ClaudeSetupError
from image_correction.claude_client import (
    ClaudeClientFactory,
    ClaudeEscalationTicket,
    ClaudeStageClient,
    ClaudeStageCompletion,
    ClaudeStageRequest,
)
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION, CLAUDE_SDK_VERSION
from image_correction.planner_attribution import record_claude_refusal
from image_correction.planner_failure_capture import planner_failure_capture_from_settings
from image_correction.secrets import SecretLoader

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.named_edit_manifest import ReaderSurface
    from image_correction.named_edit_verification import Phase


def verified_claude_runtime_revision() -> str:
    """Return the pinned runtime revision only when the installed SDK is that version."""

    try:
        installed = importlib.metadata.version("anthropic")
    except importlib.metadata.PackageNotFoundError:
        raise ClaudeSetupError("Claude SDK is not installed") from None
    if installed != CLAUDE_SDK_VERSION:
        raise ClaudeSetupError("Claude SDK version does not match the pinned version")
    return CLAUDE_RUNTIME_REVISION


def claude_stage_client_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    ledger: ClaudeCallLedger | None = None,
) -> ClaudeStageClient:
    if getattr(resolved.settings, "named_edit_verification", None) is not None:
        raise ClaudeSetupError("named_edit_requires_guarded_client")
    return _stage_client(
        resolved, client_factory=client_factory, secret_loader=secret_loader, ledger=ledger
    )


def _stage_client(
    resolved: ResolvedRuntimeSettings,
    *,
    client_factory: ClaudeClientFactory | None,
    secret_loader: SecretLoader | None,
    ledger: ClaudeCallLedger | None,
) -> ClaudeStageClient:
    settings = resolved.settings.claude
    if settings is None or not settings.enabled or not resolved.settings.policy.allow_cloud:
        raise ValueError("Claude provider is not enabled by the runtime profile")
    planner = resolved.settings.requirement_planner
    return ClaudeStageClient(
        resolved.project_paths,
        settings,
        ledger or ClaudeCallLedger(resolved.project_paths, settings.ledger),
        secret_loader or SecretLoader(resolved.project_paths),
        allow_cloud=resolved.settings.policy.allow_cloud,
        client_factory=client_factory,
        failure_capture=planner_failure_capture_from_settings(
            resolved.project_paths,
            resolved.settings.requirement_planner,
            resolved.settings.capture_neighbours(),
        ),
        _named_edit=resolved.settings.named_edit_verification is not None,
        arm_reader_cap=(
            planner.language_fields.reviewed_second_reader.max_calls_per_job
            if settings.escalation.primary_vlm_arm.standalone and planner is not None
            else None
        ),
    )


class NamedEditStageClient(ClaudeStageClient):
    """Inert stage adapter. The actual ledger and client are per admitted dispatch."""

    def __init__(
        self,
        resolved: ResolvedRuntimeSettings,
        *,
        phase: Phase,
        reader: ReaderSurface | None = None,
        client_factory: ClaudeClientFactory | None = None,
        secret_loader: SecretLoader | None = None,
    ) -> None:
        claude = resolved.settings.claude
        if claude is None or resolved.settings.named_edit_verification is None:
            raise ClaudeSetupError("named_edit_profile_refused")
        self.settings = claude
        self._resolved = resolved
        self._phase = phase
        self._reader = reader
        self._factory = client_factory
        self._loader = secret_loader
        self.receipt: Mapping[str, object] | None = None

    async def complete[T](
        self,
        request: ClaudeStageRequest,
        validator: Callable[[Mapping[str, Any]], T],
        *,
        deadline: float | None = None,
        escalation: ClaudeEscalationTicket | None = None,
        reserve_before_credentials: bool = False,
        named_edit_binding: Mapping[str, object] | None = None,
        exact_evaluation_candidate: bool = False,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
    ) -> ClaudeStageCompletion[T]:
        from image_correction.named_edit_verification import admit_edit_call
        from image_correction.resources import run_non_abandonable_thread

        try:
            # The generation count options of the base client have no meaning for a named edit
            # call: a caller that sets one is refused before any spend.
            if (
                escalation is not None
                or deadline is None
                or named_edit_binding is not None
                or exact_evaluation_candidate
                or is_active is not None
                or dispatch_is_active is not None
            ):
                raise ClaudePreDispatchError("request_admission", "named_edit_call_refused")
            call_id, source, candidate = admit_edit_call(
                self._resolved, request, phase=self._phase, deadline=deadline, reader=self._reader
            )
        except ClaudePreDispatchError as error:
            record_claude_refusal(self._phase, error.stage, error.refusal_code, error)
            raise
        binding: dict[str, object] = {
            "slot_id": call_id,
            "window": source.window,
            "manifest_sha256": source.manifest_sha256,
            "arm": source.job.arm,
            "case_id": source.job.case_id,
            "original_prompt_sha256": source.job.prompt_sha256,
            "source_sha256": source.job.source_sha256,
            "approval_sha256": source.job.approval_sha256,
        }
        if candidate is not None:
            binding.update(
                candidate_sha256=candidate.candidate_sha256,
                plan_sha256=candidate.plan_sha256,
                round_index=candidate.round_index,
                intake_sha256=candidate.intake_sha256,
                receipt_sha256=candidate.receipt_sha256,
            )
        try:
            client = await run_non_abandonable_thread(
                lambda: _stage_client(
                    self._resolved,
                    client_factory=self._factory,
                    secret_loader=self._loader,
                    ledger=None,
                )
            )
        except ClaudeLedgerError as error:
            record_claude_refusal(self._phase, "ledger_reservation", "claude_ledger_refused", error)
            raise ClaudePreDispatchError(
                "ledger_reservation", "claude_ledger_refused", error
            ) from None
        except ClaudeSetupError as error:
            record_claude_refusal(self._phase, "client_setup", "claude_setup_refused", error)
            raise ClaudePreDispatchError("client_setup", "claude_setup_refused", error) from None
        completion = await client.complete(
            replace(request, call_id=call_id),
            validator,
            deadline=deadline,
            reserve_before_credentials=True,
            named_edit_binding=binding,
        )
        self.receipt = completion.receipt
        return completion
