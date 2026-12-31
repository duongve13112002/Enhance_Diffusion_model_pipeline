"""Attribute an untrusted planner ledger to the model or to the prompt/system (decision 296e).

Pure and content-free: the inputs are fixed enums and registry ids already on the ledger. One
closed table maps a reason code to a cause class. A code outside the table is ``unclassified``,
never ``model``, so an unforeseen failure cannot be blamed on a model by default.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from image_correction.claude_capabilities import ClaudeRefusalCode, ClaudeRefusalStage
from image_correction.contracts import RegistryId
from image_correction.requirement_ledger import (
    MAX_PLANNER_ATTEMPTS,
    OPERATION_ISSUE_CODES,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    RequirementLedger,
    operation_issue_from_attempts,
)
from image_correction.vlm_provider_ids import (
    PRIMARY_VLM_ROUTE_TRIGGER,
    PROVIDER_CLAUDE,
    PROVIDER_IDS,
    PROVIDER_LOCAL,
    same_provider,
    stored_provider_id,
)

LedgerCause = Literal["model", "prompt_or_system", "unclassified"]
EditDiagnosticRole = Literal["planner", "audit", "reader", "verification", "count", "placement"]
# Each role has a bounded share of the diagnostic wire record.
MAX_EDIT_PROVIDER_FAILURES: Final = MAX_PLANNER_ATTEMPTS * len(get_args(EditDiagnosticRole))


class EditProviderFailure(BaseModel):
    """Content-free diagnostic projected from one job's durable evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    provider: RegistryId | None = None
    role: EditDiagnosticRole
    attempt: PlannerAttemptKind | None = None
    phase: ClaudeRefusalStage | Literal["provider", "planner_execution", "placement"]
    reason: (
        ClaudeRefusalCode
        | PlannerAttemptOutcome
        | PlannerEscalationFailureCode
        | Literal[
            "planner_execution_failed",
            "count_route_claude_budget_refused",
            "count_route_cloud_forbidden",
            "placement_transport_refused",
        ]
    )
    exception_class: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9]{0,47}$")] | None = None
    status: Annotated[StrictInt, Field(ge=100, le=599)] | None = None
    request_sent: Literal[False] | None = None

    @classmethod
    def from_attempt(cls, attempt: PlannerAttemptEvidence) -> EditProviderFailure | None:
        detail = attempt.provider_failure_detail
        refusal = attempt.provider_refusal_code
        budget = attempt.escalation_failure_code
        if detail is None and refusal is None and budget is None:
            return None
        # A cut reply was reserved, sent and answered; every other code is a ledger refusal.
        refused_by_ledger = budget not in (None, PlannerEscalationFailureCode.OUTPUT_TRUNCATED)
        name, _, status = (detail or "").partition(":")
        return cls(
            provider=attempt.provider_id,
            role="planner",
            attempt=attempt.attempt,
            phase=attempt.provider_refusal_stage
            or ("ledger_reservation" if refused_by_ledger else "provider"),
            reason=refusal or budget or attempt.outcome,
            exception_class=name or None,
            status=int(status) if status else None,
            request_sent=False if refusal is not None else None,
        )


_EDIT_FAILURES: ContextVar[list[EditProviderFailure] | None] = ContextVar(
    "edit_provider_failures", default=None
)


@contextmanager
def collect_edit_provider_failures() -> Iterator[list[EditProviderFailure]]:
    """Own diagnostics for one planning or candidate execution, including its worker calls."""
    failures: list[EditProviderFailure] = []
    token = _EDIT_FAILURES.set(failures)
    try:
        yield failures
    finally:
        _EDIT_FAILURES.reset(token)


def record_edit_provider_failure(
    *,
    provider: str,
    role: str,
    phase: str,
    reason: str,
    error: BaseException | None = None,
    request_sent: Literal[False] | None = None,
) -> None:
    failures = _EDIT_FAILURES.get()
    if failures is None:
        return
    name = None if error is None else type(error).__name__
    if name is not None and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,47}", name) is None:
        name = "Exception"
    failure = EditProviderFailure.model_validate(
        {
            "provider": provider,
            "role": role,
            "phase": phase,
            "reason": reason,
            "exception_class": name,
            "request_sent": request_sent,
        }
    )
    if failure not in failures and sum(item.role == failure.role for item in failures) < (
        MAX_PLANNER_ATTEMPTS
    ):
        failures.append(failure)


def record_claude_refusal(role: str, phase: str, reason: str, error: BaseException) -> None:
    # Planner refusals already have attempt-bound evidence in the requirement ledger.
    if role in {"audit", "verification", "reader", "count"}:
        record_edit_provider_failure(
            provider=PROVIDER_CLAUDE,
            role=role,
            phase=phase,
            reason=reason,
            error=error,
            request_sent=False,
        )


LEDGER_CAUSES: Final[tuple[LedgerCause, ...]] = ("model", "prompt_or_system", "unclassified")
# Protocol-bound wire labels of the stored attribution, never a closed type of provider names: a
# provider label is the stored provider id (one rule, ``provider_label``), so a new provider id of
# the vocabulary needs no edit here. ``claude_haiku`` is the artifact-bound display alias of Claude
# that run files and ``vlm_arm`` already carry. ``unclassified`` is the fixed label of an id outside
# the vocabulary: such an id is never read as ``local``.
PlannerProviderLabel = str
AttemptScope = str
ESCALATION_SCOPE: Final = "escalation"
UNCLASSIFIED_LABEL: Final = "unclassified"
LABEL_MIXED: Final = "mixed"
LABEL_NONE: Final = "none"
_PROVIDER_DISPLAY_ALIASES: Final[Mapping[str, str]] = {PROVIDER_CLAUDE: "claude_haiku"}
PLANNER_PROVIDER_LABELS: Final[tuple[PlannerProviderLabel, ...]] = (
    *(_PROVIDER_DISPLAY_ALIASES.get(item, item) for item in PROVIDER_IDS),
    UNCLASSIFIED_LABEL,
    LABEL_MIXED,
    LABEL_NONE,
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
# Wire name of ``merged_vlm_service.MERGED_VLM_UNAVAILABLE`` (a test pins the equality; the
# service module is not imported here).
MERGED_REVIEW_DIAGNOSTIC: Final = "merged_vlm_unavailable"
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

# Attempt details by scope family: ``<scope>_<detail>`` is a reason code. Budgets, deadlines,
# truncation, provider and transport failures belong to the prompt/system side because no model
# quality can fix them. ``_OUTCOME_DETAILS`` are the details any planner attempt can name from its
# outcome alone; ``_QWEN_DETAILS`` only exist for the local (Qwen-like) provider.
_OUTCOME_DETAILS: Final[Mapping[str, LedgerCause]] = {
    "schema_failure": _MODEL,
    "domain_failure": _MODEL,
    "incomplete_coverage": _MODEL,
    "response_failure": _UNCLASSIFIED,
    "deadline_exceeded": _SYSTEM,
    "rate_limited": _SYSTEM,
    "safety_blocked": _SYSTEM,
    "provider_failure": _SYSTEM,
}
_QWEN_DETAILS: Final[Mapping[str, LedgerCause]] = {
    "invalid_completion": _MODEL,
    "truncated_response": _SYSTEM,
    "unsupported_finish_state": _SYSTEM,
    "response_too_large": _SYSTEM,
    "model_mismatch": _SYSTEM,
    "service_unavailable": _SYSTEM,
    "other_qwen_failure": _UNCLASSIFIED,
}
# Protocol-bound drift set (T93 4E): the codes of ``qwen_client.QWEN_CLIENT_FAILURE_CODES`` the
# table above has no row for, so the planner records them as ``other_qwen_failure`` (unclassified)
# or, for ``deadline_exceeded``, by the outcome table. A test requires every exported code to be a
# row above or listed here; a new client code fails it until someone decides which.
_CLIENT_CODES_WITHOUT_QWEN_DETAIL: Final = frozenset(
    {
        "deadline_exceeded",
        "evidence_write_failed",
        "image_budget_exceeded",
        "image_hash_mismatch",
        "image_manifest_mismatch",
        "image_read_failed",
        "image_transfer_multiframe",
        "image_transfer_oversized",
        "image_transfer_total_unfittable",
        "image_transfer_undecodable",
        "image_transfer_unfittable",
        "image_transfer_unsupported_mode",
        "invalid_image_path",
        "invalid_json_structure",
        "invalid_repair_response",
        "repair_prompt_failed",
        "repair_validation_failed",
        "request_budget_mismatch",
        "response_schema_required",
        "response_validation_failed",
        "runtime_response_mismatch",
        "unexpected_reasoning_output",
        "unrepairable_response",
        "unsupported_image",
    }
)
_CLAUDE_DETAILS: Final[Mapping[str, LedgerCause]] = {
    "schema_failure": _SYSTEM,
    "domain_failure": _MODEL,
    "incomplete_coverage": _MODEL,
    "response_failure": _SYSTEM,
    "output_truncated": _SYSTEM,
    "budget_exhausted": _SYSTEM,
    "usd_budget_exhausted": _SYSTEM,
    "deadline_exceeded": _SYSTEM,
    "rate_limited": _SYSTEM,
    "safety_blocked": _SYSTEM,
    "provider_failure": _SYSTEM,
}
# The scope -> detail table of each provider id and of the escalation scope, derived from
# ``PROVIDER_IDS`` so no id can be listed one by one and miss rows. Every non-Claude id reads the
# rows the primary planner had when it was filed under ``local`` (outcome and Qwen details: a
# primary planner of any provider carries Qwen failure codes, see
# ``requirement_planner._is_qwen_like``), so no class moves with the label (PM decision pending
# user review: a Gemini ``schema_failure`` stays ``model``, a Gemini ``model_mismatch`` stays
# ``prompt_or_system``). A test requires every id of the vocabulary to hold every local row with
# the same class.
_NON_CLAUDE_DETAILS: Final[Mapping[str, LedgerCause]] = {**_OUTCOME_DETAILS, **_QWEN_DETAILS}
_SCOPE_DETAILS: Final[Mapping[str, Mapping[str, LedgerCause]]] = {
    **{
        provider: _CLAUDE_DETAILS if provider == PROVIDER_CLAUDE else _NON_CLAUDE_DETAILS
        for provider in PROVIDER_IDS
    },
    ESCALATION_SCOPE: {**_CLAUDE_DETAILS, "arm_window_exhausted": _SYSTEM},
}

# The one code -> class table. Ledger diagnostics describe what the reply got wrong against an
# explicit contract (model); attempt codes are generated from ``_SCOPE_DETAILS`` (scope = the
# stored provider id of a primary or fallback attempt, or ``escalation`` for a triggered call).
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
    # One code for several scope forms, and not every planner prompt states each form's rule: the
    # code alone does not show that the reply broke something it was told.
    "planner_binding_negative_scope": _UNCLASSIFIED,
    "planner_binding_selector_target_missing": _MODEL,
    "planner_binding_selector_target_conflict": _MODEL,
    "planner_binding_selector_scope": _MODEL,
    "planner_edit_count_verdict_required": _SYSTEM,
    "planner_repair_changed_source_selectors": _MODEL,
    "repair_changed_source_selectors": _MODEL,
    "operation_repair_changed_binding": _MODEL,
    **{f"planner_{code}": _MODEL for code in OPERATION_ISSUE_CODES},
    "planner_operation_removal_carrier_missing": _MODEL,
    "planner_binding_negative_target_span": _MODEL,
    "planner_binding_negative_target_count": _MODEL,
    "planner_repair_dropped_requirement": _MODEL,
    "planner_repair_changed_negative_scope": _MODEL,
    # The application declined the repair because it could not read a scope to hold; the refusal it
    # skipped has its own code.
    "planner_repair_skipped_undeclared_negative": _UNCLASSIFIED,
    "planner_repair_skipped_source_selector": _MODEL,
    "planner_repair_skipped_unreadable_scope": _MODEL,
    # T-E2d: a repair added, moved or dropped a text carrier of the first reply (model).
    "planner_repair_changed_text": _MODEL,
    # Decision 1137: a repair changed a checked relation anchor role of the first reply (model).
    "planner_repair_changed_anchor_role": _MODEL,
    COVERAGE_NOT_TRUSTED_CODE: _MODEL,
    DEADLINE_DIAGNOSTIC: _SYSTEM,
    # The merged route's review marker (``MERGED_VLM_UNAVAILABLE``): a local attempt that did not
    # succeed names its own failure instead (parity with the planner service); the marker stays
    # the reason with no local attempt, a succeeded one, or an escalation that left no blocking
    # code, and then says the planning step was unavailable, a system-side statement.
    MERGED_REVIEW_DIAGNOSTIC: _SYSTEM,
    **{
        f"{scope}_{detail}": cause
        for scope, details in _SCOPE_DETAILS.items()
        for detail, cause in details.items()
    },
}


@dataclass(frozen=True, slots=True)
class StandingLedger:
    """The ledger that stood after a failed escalation, with its own reason (never the cause)."""

    provider: PlannerProviderLabel
    reason_code: str | None
    cause: LedgerCause | None

    def as_record(self) -> dict[str, Any]:
        return {"provider": self.provider, "reason": self.reason_code, "cause": self.cause}


@dataclass(frozen=True, slots=True)
class LedgerAttribution:
    """Who authored the final ledger, how it was reached and why it is untrusted.

    ``reason_code`` and ``cause`` name the deciding attempt: the last one recorded. When an
    escalation (or a primary Claude attempt) is that attempt and a local ledger stands behind it,
    ``standing`` carries the standing ledger's own reason separately, so one attempt's code is
    never shown as another's.
    """

    provider: PlannerProviderLabel
    attempt_sequence: tuple[str, ...]
    reason_code: str | None
    cause: LedgerCause | None
    deciding_attempt: int | None = None
    deciding_scope: AttemptScope | None = None
    deciding_provider: str | None = None
    standing: StandingLedger | None = None

    def as_record(self) -> dict[str, Any]:
        return {
            "planner_provider": self.provider,
            "attempt_sequence": list(self.attempt_sequence),
            "untrusted_reason": self.reason_code,
            "untrusted_cause": self.cause,
            "deciding_attempt": self.deciding_attempt,
            "deciding_scope": self.deciding_scope,
            "deciding_provider": self.deciding_provider,
            "standing_ledger": None if self.standing is None else self.standing.as_record(),
        }


def classify_ledger_failure_cause(code: str) -> LedgerCause:
    """The class of a reason code; any code outside the table is ``unclassified``."""

    return LEDGER_CAUSE_TABLE.get(code, _UNCLASSIFIED)


def _current_spelling(provider_id: str) -> str:
    return stored_provider_id(provider_id) or provider_id


def provider_label(provider_id: object) -> PlannerProviderLabel:
    """The stored label of one provider id: one rule for every provider, never ``local`` by default.

    A known id (current or retired spelling) reads as its own label; anything else (an id outside
    the vocabulary, the display alias ``claude_haiku``, an empty, blank or non-string value) is the
    fixed ``unclassified`` label.
    """

    current = stored_provider_id(provider_id)
    if current is None:
        return UNCLASSIFIED_LABEL
    return _PROVIDER_DISPLAY_ALIASES.get(current, current)


def attempt_scope(attempt: PlannerAttemptEvidence) -> AttemptScope:
    """The stored label of an attempt's scope: ``escalation`` for a triggered call, else the id.

    Label only. Control flow reads ``_is_planner_role_local``, never this value.
    """

    if attempt.escalation_trigger is not None:
        return ESCALATION_SCOPE
    return stored_provider_id(attempt.provider_id) or UNCLASSIFIED_LABEL


def _is_planner_role_local(attempt: PlannerAttemptEvidence) -> bool:
    """Whether the attempt is a primary or fallback planner attempt, not Claude and not triggered.

    The role the deciding/standing logic has always read as ``local``; it is independent of the
    label, so naming a Gemini attempt ``gemini`` moves no reason, cause or standing ledger.
    """

    return attempt.escalation_trigger is None and not same_provider(
        attempt.provider_id, PROVIDER_CLAUDE
    )


def attempt_label(attempt: PlannerAttemptEvidence) -> str:
    """The role of an attempt: first, repair, reevaluation, fallback, escalation or its repair."""

    kind = attempt.attempt
    trigger = attempt.escalation_trigger
    if trigger is None or trigger == PRIMARY_VLM_ROUTE_TRIGGER:
        # The primary arm has no attempt before its call: its normal attempt is the first one.
        return {
            PlannerAttemptKind.NORMAL: "first",
            PlannerAttemptKind.REPAIR: "repair",
            PlannerAttemptKind.REEVALUATION: "reevaluation",
            PlannerAttemptKind.FALLBACK: "fallback",
            PlannerAttemptKind.FRESH: "fresh",
        }[kind]
    return "escalation_repair" if kind is PlannerAttemptKind.REPAIR else "escalation"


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
        return LABEL_NONE
    if len(producers) > 1:
        return LABEL_MIXED
    return provider_label(next(iter(producers)))


def untrusted_reason_code(ledger: RequirementLedger) -> str | None:
    """The reason an untrusted ledger is untrusted; ``None`` when no known reason applies.

    One precedence, most specific evidence first. Wrapper and fallback-ledger diagnostics
    (``WRAPPER_DIAGNOSTICS``, ``DEADLINE_DIAGNOSTIC``, ``CONTEXT_DIAGNOSTICS``) rank below every
    attempt outcome, so the real cause is never shadowed by them:

    1. A terminal Claude attempt that returned no ledger (a budget, truncation or provider
       failure ended the sequence, so Claude could not rescue the local result).
    1b. The last attempt's own first blocking code, when it left an incomplete reply and the
       returned ledger is not authored by it: an escalation, or a local attempt behind the merged
       route's review ledger (marked by ``merged_vlm_unavailable``).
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

    return _reason_of(ledger, ledger.planner_attempts)[0]


def _first_blocking_code(attempt: PlannerAttemptEvidence) -> str | None:
    """The first blocking issue code of an attempt's detail, in its canonical order."""

    if attempt.detail is None:
        return None
    return next((item.code for item in attempt.detail.issues if item.blocking), None)


def _authored_by(ledger: RequirementLedger, attempt: PlannerAttemptEvidence) -> bool:
    """Whether every requirement of the ledger was authored by this attempt's provider."""

    producers = {
        _current_spelling(item.source.provider_id)
        for item in ledger.requirements
        if item.source.provider_id
    }
    return producers == {_current_spelling(attempt.provider_id)}


def _unowned_blocking_reason(
    ledger: RequirementLedger, attempt: PlannerAttemptEvidence
) -> str | None:
    """``planner_<first blocking code>`` of an incomplete attempt the ledger is not authored by."""

    if attempt.outcome is not PlannerAttemptOutcome.INCOMPLETE_COVERAGE:
        return None
    blocking = _first_blocking_code(attempt)
    if blocking is None or _authored_by(ledger, attempt):
        return None
    return f"planner_{blocking}"


def _reason_of(
    ledger: RequirementLedger, attempts: tuple[PlannerAttemptEvidence, ...]
) -> tuple[str | None, bool]:
    """The reason of the attempts' last one, and whether a non-local attempt decided it.

    The second item is true when the last attempt is an escalation (or a primary Claude attempt)
    that does not own the ledger, so its reason is the deciding one and the ledger's is standing.
    """

    last = attempts[-1] if attempts else None
    codes = [item.code for item in ledger.diagnostics]
    if ledger.status is not LedgerStatus.COMPLETE:
        for attempt in reversed(attempts):
            if operation := operation_issue_from_attempts((attempt,)):
                return f"planner_{operation}", not _is_planner_role_local(attempt)
    if last is not None:
        non_local = not _is_planner_role_local(last)
        if non_local and last.outcome not in _LEDGER_BEARING:
            return attempt_reason_code(last), True
        # The returned ledger is not the last attempt's own (the planner service dropped an
        # escalated ledger for the standing one; the merged route returns a review ledger,
        # marked so): the attempt's own blocking code decides, never the returned ledger's
        # diagnostics. A local attempt on the planner service keeps the diagnostics reading, and
        # so does an attempt stored without detail.
        if non_local or MERGED_REVIEW_DIAGNOSTIC in codes:
            reason = _unowned_blocking_reason(ledger, last)
            if reason is not None:
                return reason, non_local
    # Parity with the planner service: behind the merged review marker, a local attempt that did
    # not succeed names its own failure (``local_<outcome>``), as the service's wrapper-free
    # reading does. The marker stays the reason with no local attempt or a succeeded one.
    marker_is_a_reason = not (
        last is not None
        and _is_planner_role_local(last)
        and last.outcome is not PlannerAttemptOutcome.SUCCEEDED
    )
    skipped = _NOT_REASONS if marker_is_a_reason else _NOT_REASONS | {MERGED_REVIEW_DIAGNOSTIC}
    own = [code for code in codes if code not in skipped]
    if own:
        unknown = [code for code in own if code not in LEDGER_CAUSE_TABLE]
        return (unknown[0] if unknown else own[0]), False
    if ledger.status is LedgerStatus.COMPLETE:
        return COVERAGE_NOT_TRUSTED_CODE, False
    if last is not None:
        # The latest recorded attempt wins, ledger-bearing or not, including a deadline that cut
        # the next attempt in flight (never recorded). A succeeded attempt names no failure.
        reason = (
            None if last.outcome is PlannerAttemptOutcome.SUCCEEDED else attempt_reason_code(last)
        )
        return reason, False
    if DEADLINE_DIAGNOSTIC in codes:
        return DEADLINE_DIAGNOSTIC, False
    context = [code for code in codes if code in CONTEXT_DIAGNOSTICS]
    return (context[0] if context else None), False


def _attempt_provider_label(attempt: PlannerAttemptEvidence) -> PlannerProviderLabel:
    """The provider label of one attempt's own provider id."""

    return provider_label(attempt.provider_id)


def _standing_reason(
    ledger: RequirementLedger, local: tuple[PlannerAttemptEvidence, ...]
) -> str | None:
    """The reason of the standing local ledger, read from the local attempt that produced it.

    The planner service returns the local ledger itself, whose diagnostics are the local
    attempt's. The merged route returns a review ledger (structured base plus the wrapper
    marker), which holds none of the 2B reply's findings, so the reason comes from that attempt
    itself: its first blocking code, else its outcome code. A ledger without requirements is no
    author either, so it takes the same path. A complete ledger keeps the diagnostics reading.
    """

    last = local[-1]
    if _authored_by(ledger, last) or ledger.status is LedgerStatus.COMPLETE:
        return _reason_of(ledger, local)[0]
    reason = _unowned_blocking_reason(ledger, last)
    if reason is not None:
        return reason
    return None if last.outcome is PlannerAttemptOutcome.SUCCEEDED else attempt_reason_code(last)


def attribute_ledger(ledger: RequirementLedger, *, trusted: bool) -> LedgerAttribution:
    sequence = tuple(
        f"{attempt_scope(item)}:{item.attempt.value}:{item.outcome.value}"
        for item in ledger.planner_attempts
    )
    provider = planner_provider_label(ledger)
    attempts = ledger.planner_attempts
    last = attempts[-1] if attempts else None
    deciding: dict[str, Any] = {
        "deciding_attempt": None if last is None else len(attempts) - 1,
        "deciding_scope": None if last is None else attempt_scope(last),
        "deciding_provider": None if last is None else last.provider_id,
    }
    if trusted:
        return LedgerAttribution(provider, sequence, None, None, **deciding)
    reason, by_non_local = _reason_of(ledger, attempts)
    cause = _UNCLASSIFIED if reason is None else classify_ledger_failure_cause(reason)
    standing: StandingLedger | None = None
    local = tuple(item for item in attempts if _is_planner_role_local(item))
    if by_non_local and local:
        # The deciding attempt is not local, yet a local ledger stands behind it: keep its own
        # reason apart, judged by the local attempts alone, and bind its provider to the local
        # attempt that produced it (never to the returned ledger's authors or the last attempt).
        standing_reason = _standing_reason(ledger, local)
        standing = StandingLedger(
            _attempt_provider_label(local[-1]),
            standing_reason,
            _UNCLASSIFIED
            if standing_reason is None
            else classify_ledger_failure_cause(standing_reason),
        )
    return LedgerAttribution(provider, sequence, reason, cause, standing=standing, **deciding)


def summarize_attributions(records: Iterable[Mapping[str, Any] | None]) -> dict[str, Any]:
    """Count job attributions so the totals reconcile with the job records.

    ``None`` marks a job without planner evidence (refused, skipped or failed before a ledger);
    it is counted as ``unattributed`` so ``sum(by_provider) + unattributed == jobs_total`` and
    ``sum(untrusted_by_cause) == untrusted_total`` always hold. A stored provider label outside
    ``PLANNER_PROVIDER_LABELS`` (or a missing one) is counted as ``unclassified``, never dropped.

    ``legacy_scope_mislabelled`` is an audit count only and changes no other total: records
    written before the label named the provider carry ``deciding_scope == "local"`` for a deciding
    attempt of another known provider. They are read as stored, never rewritten.
    """

    jobs = 0
    unattributed = 0
    providers: Counter[str] = Counter()
    causes: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    legacy_scope = 0
    for record in records:
        jobs += 1
        if record is None:
            unattributed += 1
            continue
        label = record.get("planner_provider")
        providers[label if label in PLANNER_PROVIDER_LABELS else UNCLASSIFIED_LABEL] += 1
        deciding = stored_provider_id(record.get("deciding_provider"))
        if (
            record.get("deciding_scope") == PROVIDER_LOCAL
            and deciding is not None
            and deciding != PROVIDER_LOCAL
        ):
            legacy_scope += 1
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
        "legacy_scope_mislabelled": legacy_scope,
    }
