"""Attribute an untrusted planner ledger to the model or to the prompt/system (decision 296e).

Pure and content-free: the inputs are fixed enums and registry ids already on the ledger. One
closed table maps a reason code to a cause class. A code outside the table is ``unclassified``,
never ``model``, so an unforeseen failure cannot be blamed on a model by default.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from image_correction.claude_settings import CLAUDE_PROVIDER_ID
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.vlm_provider_ids import same_provider, stored_provider_id

LedgerCause = Literal["model", "prompt_or_system", "unclassified"]
PlannerProviderLabel = Literal["local", "claude_haiku", "mixed", "none"]
LEDGER_CAUSES: Final[tuple[LedgerCause, ...]] = ("model", "prompt_or_system", "unclassified")
PLANNER_PROVIDER_LABELS: Final[tuple[PlannerProviderLabel, ...]] = (
    "local",
    "claude_haiku",
    "mixed",
    "none",
)
# Synthetic reason of a COMPLETE ledger whose atomic coverage was not trusted.
COVERAGE_NOT_TRUSTED_CODE: Final = "coverage_not_trusted"
# Diagnostics the planner service or the structured parser adds around a ledger. None describes
# what the planner reply got wrong, so none may override an attempt outcome:
# - wrapper: the final review marker; it says nothing about why, never a reason.
# - deadline: the sequence was cut by its deadline; a reason only when no attempt recorded an
#   outcome. Otherwise the latest recorded attempt outcome wins, whether that attempt was
#   ledger-bearing or not, and whatever attempt was in flight at the deadline.
# - context: the structured parser's note on the base ledger of a sequence that returned no
#   ledger; a reason only when no planner attempt ran at all.
WRAPPER_DIAGNOSTICS: Final = frozenset({"trusted_ledger_incomplete"})
DEADLINE_DIAGNOSTIC: Final = "planner_deadline_exceeded"
CONTEXT_DIAGNOSTICS: Final = frozenset(
    {
        "prompt_has_no_content",
        "source_not_losslessly_parsed",
        "unstructured_prompt_requires_planner",
        "structured_semantics_unresolved",
    }
)
_NOT_REASONS: Final = WRAPPER_DIAGNOSTICS | CONTEXT_DIAGNOSTICS | {DEADLINE_DIAGNOSTIC}
_LEDGER_BEARING: Final = frozenset(
    {PlannerAttemptOutcome.SUCCEEDED, PlannerAttemptOutcome.INCOMPLETE_COVERAGE}
)

_MODEL: Final[LedgerCause] = "model"
_SYSTEM: Final[LedgerCause] = "prompt_or_system"
_UNCLASSIFIED: Final[LedgerCause] = "unclassified"

# The one code -> class table. Ledger diagnostics describe what the reply got wrong against an
# explicit contract (model). Attempt codes are ``<scope>_<detail>`` with scope ``local`` (the
# primary or fallback planner), ``claude`` (a primary Claude planner) or ``escalation`` (a
# decision-236 Claude call): budgets, deadlines, truncation, provider and transport failures
# belong to the prompt/system side because no model quality can fix them.
LEDGER_CAUSE_TABLE: Final[Mapping[str, LedgerCause]] = {
    "planner_segment_uncovered": _MODEL,
    "planner_segment_not_atomic": _MODEL,
    "planner_binding_unbound": _MODEL,
    "planner_binding_ambiguous": _MODEL,
    "planner_binding_duplicate_conflict": _MODEL,
    # R-259: two replies for one excerpt and kind disagree on the change kind (model).
    "planner_change_kind_conflict": _MODEL,
    "planner_binding_inference_conflict": _MODEL,
    "planner_binding_fan_out": _MODEL,
    "planner_binding_entity_in_identity": _MODEL,
    "planner_repair_dropped_requirement": _MODEL,
    # T-E2d: a repair added, moved or dropped a text carrier of the first reply (model).
    "planner_repair_changed_text": _MODEL,
    COVERAGE_NOT_TRUSTED_CODE: _MODEL,
    DEADLINE_DIAGNOSTIC: _SYSTEM,
    "local_schema_failure": _MODEL,
    "local_domain_failure": _MODEL,
    "local_invalid_completion": _MODEL,
    "local_incomplete_coverage": _MODEL,
    "local_truncated_response": _SYSTEM,
    "local_unsupported_finish_state": _SYSTEM,
    "local_response_too_large": _SYSTEM,
    "local_model_mismatch": _SYSTEM,
    "local_service_unavailable": _SYSTEM,
    "local_other_qwen_failure": _UNCLASSIFIED,
    "local_response_failure": _UNCLASSIFIED,
    "local_deadline_exceeded": _SYSTEM,
    "local_rate_limited": _SYSTEM,
    "local_safety_blocked": _SYSTEM,
    "local_provider_failure": _SYSTEM,
    "claude_schema_failure": _SYSTEM,
    "claude_domain_failure": _MODEL,
    "claude_incomplete_coverage": _MODEL,
    "claude_response_failure": _SYSTEM,
    "claude_output_truncated": _SYSTEM,
    "claude_budget_exhausted": _SYSTEM,
    "claude_usd_budget_exhausted": _SYSTEM,
    "claude_deadline_exceeded": _SYSTEM,
    "claude_rate_limited": _SYSTEM,
    "claude_safety_blocked": _SYSTEM,
    "claude_provider_failure": _SYSTEM,
    "escalation_schema_failure": _SYSTEM,
    "escalation_domain_failure": _MODEL,
    "escalation_incomplete_coverage": _MODEL,
    "escalation_response_failure": _SYSTEM,
    "escalation_output_truncated": _SYSTEM,
    "escalation_budget_exhausted": _SYSTEM,
    "escalation_usd_budget_exhausted": _SYSTEM,
    "escalation_arm_window_exhausted": _SYSTEM,
    "escalation_deadline_exceeded": _SYSTEM,
    "escalation_rate_limited": _SYSTEM,
    "escalation_safety_blocked": _SYSTEM,
    "escalation_provider_failure": _SYSTEM,
}


@dataclass(frozen=True, slots=True)
class LedgerAttribution:
    """Who authored the final ledger, how it was reached and why it is untrusted."""

    provider: PlannerProviderLabel
    attempt_sequence: tuple[str, ...]
    reason_code: str | None
    cause: LedgerCause | None

    def as_record(self) -> dict[str, Any]:
        return {
            "planner_provider": self.provider,
            "attempt_sequence": list(self.attempt_sequence),
            "untrusted_reason": self.reason_code,
            "untrusted_cause": self.cause,
        }


def classify_ledger_failure_cause(code: str) -> LedgerCause:
    """The class of a reason code; any code outside the table is ``unclassified``."""

    return LEDGER_CAUSE_TABLE.get(code, _UNCLASSIFIED)


def _current_spelling(provider_id: str) -> str:
    return stored_provider_id(provider_id) or provider_id


def attempt_scope(attempt: PlannerAttemptEvidence) -> Literal["local", "claude", "escalation"]:
    if attempt.escalation_trigger is not None:
        return "escalation"
    return "claude" if same_provider(attempt.provider_id, CLAUDE_PROVIDER_ID) else "local"


def attempt_reason_code(attempt: PlannerAttemptEvidence) -> str:
    """The table key of one attempt: its scope plus the most specific fixed label."""

    if attempt.escalation_failure_code is not None:
        detail = attempt.escalation_failure_code.value
    elif attempt.qwen_failure_code is not None:
        detail = attempt.qwen_failure_code.value
    else:
        detail = attempt.outcome.value
    return f"{attempt_scope(attempt)}_{detail}"


def planner_provider_label(ledger: RequirementLedger) -> PlannerProviderLabel:
    """The provider that authored the final ledger's requirements, never the escalation config."""

    # A stored ledger may spell one provider two ways (``claude-api`` and ``claude``).
    producers = {
        _current_spelling(item.source.provider_id)
        for item in ledger.requirements
        if item.source.provider_id
    }
    if not producers:
        bearing = [item for item in ledger.planner_attempts if item.outcome in _LEDGER_BEARING]
        producers = {_current_spelling(bearing[-1].provider_id)} if bearing else set()
    if not producers:
        return "none"
    if len(producers) > 1:
        return "mixed"
    return "claude_haiku" if producers == {CLAUDE_PROVIDER_ID} else "local"


def untrusted_reason_code(ledger: RequirementLedger) -> str | None:
    """The reason an untrusted ledger is untrusted; ``None`` when no known reason applies.

    One precedence, most specific evidence first. Wrapper and fallback-ledger diagnostics
    (``WRAPPER_DIAGNOSTICS``, ``DEADLINE_DIAGNOSTIC``, ``CONTEXT_DIAGNOSTICS``) rank below every
    attempt outcome, so the real cause is never shadowed by them:

    1. A terminal Claude attempt that returned no ledger (a budget, truncation or provider
       failure ended the sequence, so Claude could not rescue the local result).
    2. The diagnostics the planner reply itself produced; any code outside the table is
       reported first and makes the attribution ``unclassified``.
    3. A complete ledger whose atomic coverage was not trusted.
    4. The latest recorded attempt, local or Claude, with or without a ledger (a succeeded
       attempt names no failure and leaves the reason open). The deadline wrapper is the cause
       only when no attempt recorded an outcome: otherwise the latest recorded attempt outcome
       wins, whether that attempt was ledger-bearing or not, and whatever attempt was in flight
       at the deadline.
    5. The deadline wrapper, for a sequence cut before any attempt recorded an outcome.
    6. The structured parser's context, only when no planner attempt ran.
    """

    last = ledger.planner_attempts[-1] if ledger.planner_attempts else None
    failed_last = last is not None and last.outcome not in _LEDGER_BEARING
    if last is not None and failed_last and attempt_scope(last) != "local":
        return attempt_reason_code(last)
    codes = [item.code for item in ledger.diagnostics]
    own = [code for code in codes if code not in _NOT_REASONS]
    if own:
        unknown = [code for code in own if code not in LEDGER_CAUSE_TABLE]
        return unknown[0] if unknown else own[0]
    if ledger.status is LedgerStatus.COMPLETE:
        return COVERAGE_NOT_TRUSTED_CODE
    if last is not None:
        # The latest recorded attempt wins, ledger-bearing or not, including a deadline that cut
        # the next attempt in flight (never recorded). A succeeded attempt names no failure.
        return (
            None if last.outcome is PlannerAttemptOutcome.SUCCEEDED else attempt_reason_code(last)
        )
    if DEADLINE_DIAGNOSTIC in codes:
        return DEADLINE_DIAGNOSTIC
    context = [code for code in codes if code in CONTEXT_DIAGNOSTICS]
    return context[0] if context else None


def attribute_ledger(ledger: RequirementLedger, *, trusted: bool) -> LedgerAttribution:
    sequence = tuple(
        f"{attempt_scope(item)}:{item.attempt.value}:{item.outcome.value}"
        for item in ledger.planner_attempts
    )
    provider = planner_provider_label(ledger)
    if trusted:
        return LedgerAttribution(provider, sequence, None, None)
    reason = untrusted_reason_code(ledger)
    cause = _UNCLASSIFIED if reason is None else classify_ledger_failure_cause(reason)
    return LedgerAttribution(provider, sequence, reason, cause)


def summarize_attributions(records: Iterable[Mapping[str, Any] | None]) -> dict[str, Any]:
    """Count job attributions so the totals reconcile with the job records.

    ``None`` marks a job without planner evidence (refused, skipped or failed before a ledger);
    it is counted as ``unattributed`` so ``sum(by_provider) + unattributed == jobs_total`` and
    ``sum(untrusted_by_cause) == untrusted_total`` always hold.
    """

    jobs = 0
    unattributed = 0
    providers: Counter[str] = Counter()
    causes: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    for record in records:
        jobs += 1
        if record is None:
            unattributed += 1
            continue
        providers[str(record["planner_provider"])] += 1
        cause = record.get("untrusted_cause")
        if cause is not None:
            causes[str(cause)] += 1
            reasons[str(record.get("untrusted_reason"))] += 1
    return {
        "jobs_total": jobs,
        "unattributed": unattributed,
        "by_provider": {name: providers.get(name, 0) for name in PLANNER_PROVIDER_LABELS},
        "untrusted_total": sum(causes.values()),
        "untrusted_by_cause": {name: causes.get(name, 0) for name in LEDGER_CAUSES},
        "untrusted_by_reason": dict(sorted(reasons.items())),
    }
