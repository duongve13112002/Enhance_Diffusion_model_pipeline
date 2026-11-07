"""R3-MERGED-VLM M2: evidence of the per-concept judgement and the survival rule of a reference.

A leaf module (it imports only the contract aliases), so the edit evidence and the generation
bundle can both carry the record. The fail-closed invariant lives in ``target_outcome``:

    a reference survives only if exactly one concept is bound to it, the rule net does not
    exclude that concept and the VLM verdict is exactly ``wanted``.

Every other case is a drop with a closed reason: ``excluded`` and ``unclear`` (no cap),
``unavailable`` (the merged call produced no verdict), ``unbound`` (no concept owns the
reference) and ``ambiguous`` (several concepts claim it). Each stored record is untrusted input
on replay: the validators re-derive every ``keep`` and every drop code from the verdicts, so a
forged row cannot keep a reference.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from typing import Annotated, Final, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.contracts import Sha256Digest

# Protocol-bound wire version of the request and reply the record is bound to.
MERGED_CONCEPT_CONTRACT_VERSION: Final = "merged-vlm-v2"

RuleVerdict = Literal["excluded", "passed"]
RowVerdict = Literal["wanted", "excluded", "unclear", "unavailable"]
# Protocol-bound closed codes of the per-concept rule input (decision 406: no new rule).
RuleReason = Literal["vetoed_mention", "excluded_span", "ledger_negative", "structural_failed"]
RULE_REASONS: Final[frozenset[str]] = frozenset(
    {"vetoed_mention", "excluded_span", "ledger_negative", "structural_failed"}
)
RowDropCode = Literal[
    "rule_excluded", "vlm_excluded", "both_excluded", "vlm_unclear", "merged_vlm_unavailable"
]
MergedStatus = Literal["applied", "unavailable"]
MergedRoute = Literal["local", "claude", "gemini"]
# Protocol-bound: the routes whose reply came from a metered cloud provider (the escalation label
# names them; ``claude_calls`` and ``claude_failure`` keep their stored names for every one).
CLOUD_MERGED_ROUTES: Final[frozenset[str]] = frozenset({"claude", "gemini"})
# The labels of a merged call that went to Claude: the two decision-236 fallbacks and the primary
# Haiku VLM arm of decision 412 (the count route's label is none of them).
EscalationTrigger = Literal["per_request", "failure_rate_window", "primary_vlm_route"]
# What a repair was held to: the first reply's verdicts, or nothing (the first reply never parsed).
RepairBaseline = Literal["first_verdicts", "none"]
_CODE_PATTERN: Final = r"^[a-z][a-z0-9_]{0,63}$"
# Protocol-bound: the merged call and its one strict repair are the most Claude calls a job may
# spend on it (the repair count is 0 or 1, ``triggers.per_request.repair_attempts``).
MAX_ESCALATION_CALLS: Final = 2
# The fate of one governed reference (a requirement id on the edit side, a record on the
# generation side): ``keep`` or one of the closed drop outcomes.
TargetOutcome = Literal["keep", "excluded", "unclear", "unavailable", "unbound", "ambiguous"]
TARGET_DROP_OUTCOMES: Final[tuple[str, ...]] = (
    "excluded",
    "unclear",
    "unavailable",
    "unbound",
    "ambiguous",
)
# Edit side: the keyword decision reason each drop outcome records. ``excluded`` and ``unclear``
# are one no-cap reason; the other three text-only reasons cap the job.
EDIT_REASON_BY_OUTCOME: Final[dict[str, str]] = {
    "excluded": "concept_not_wanted",
    "unclear": "concept_not_wanted",
    "unavailable": "merged_vlm_unavailable",
    "unbound": "concept_unbound",
    "ambiguous": "concept_binding_ambiguous",
}
EDIT_MERGED_REASONS: Final[frozenset[str]] = frozenset(EDIT_REASON_BY_OUTCOME.values())

_CONCEPT_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_FAMILY_ID_PATTERN: Final = r"^[a-z][a-z0-9_]{0,63}$"
BoundTarget = Annotated[str, Field(min_length=1, max_length=256)]
# Protocol-bound parser limit of the targets one stored row names (a stored-evidence bound that
# keeps a hostile record small; far above any retrieval result). The row count has no source
# limit: it is bounded by the record's own stored ``max_concepts_per_call`` profile value.
MAX_BOUND_TARGETS: Final = 4_096


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def expected_drop_code(rule_verdict: str, vlm_verdict: str) -> str | None:
    """The drop code of one concept: the rule net can drop a concept the VLM wants."""

    if vlm_verdict == "unavailable":
        return "merged_vlm_unavailable"
    by_rule = rule_verdict == "excluded"
    if by_rule and vlm_verdict == "excluded":
        return "both_excluded"
    if by_rule:
        return "rule_excluded"
    if vlm_verdict == "excluded":
        return "vlm_excluded"
    if vlm_verdict == "unclear":
        return "vlm_unclear"
    return None


def _reason_text_is_safe(text: str) -> bool:
    """A one-line English reason: encodable, no control, bidi, zero-width or separator."""

    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return all(
        unicodedata.category(character) not in {"Cc", "Cf", "Zl", "Zp"} for character in text
    )


class MergedEscalation(_Model):
    """The decision-236 label of a merged call that went to Claude (R3-MERGED-VLM M4).

    ``trigger`` says why (``per_request`` after the bounded local attempts failed with
    ``local_failure``; ``failure_rate_window`` routed the job, so no local failure belongs to it;
    ``primary_vlm_route`` is the Haiku arm of decision 412, which makes no local call at all).
    ``claude_calls`` counts the calls actually sent (the first and at most one repair; a call the
    ledger refused is not a call) and ``claude_failure`` is the closed code of the Claude side
    when it did not produce the accepted reply. ``repair_baseline`` names what a repair was held
    to: ``first_verdicts`` (the first reply parsed, so no verdict may loosen) or ``none`` (it did
    not parse, so the repaired reply stands on the same parse, plan binding and survival checks as
    any first reply, and no more); it is omitted when nothing was repaired. The label adds
    nothing to the verdicts: it only names the route.
    """

    trigger: EscalationTrigger
    local_failure: str | None = Field(pattern=_CODE_PATTERN)
    claude_calls: StrictInt = Field(ge=0, le=MAX_ESCALATION_CALLS)
    repaired: StrictBool
    claude_failure: str | None = Field(pattern=_CODE_PATTERN)
    repair_baseline: RepairBaseline | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_label(self) -> Self:
        if (self.trigger == "per_request") != (self.local_failure is not None):
            raise ValueError("only a per-request escalation names the local failure it follows")
        if self.repaired and self.claude_calls < MAX_ESCALATION_CALLS:
            raise ValueError("a repair is the second Claude call")
        if self.repaired != (self.repair_baseline is not None):
            raise ValueError("a repair names its baseline and nothing else does")
        return self


def check_escalation_label(
    escalation: MergedEscalation | None,
    *,
    route: str | None,
    applied: bool,
    calls: int,
) -> None:
    """The route and label of one call agree (shared by the call result and the record).

    ``route`` is the route of the accepted reply. The allowed pairs are exhaustive:

    * no label: a local reply or an unavailable call (a Claude reply always has one);
    * a Claude reply: a label with no Claude failure and at least one Claude call;
    * an unavailable call: a label with the Claude failure (the Claude side did not settle it);
    * a local reply: a label only after a window-routed Claude failure (trigger
      ``failure_rate_window`` with the Claude failure set), because that route asks Claude first
      and then runs the local attempts; a per-request escalation starts after every local attempt
      failed, so a local reply never follows it, and the primary arm has no local reply.

    The label never counts more calls than the call made.
    """

    if route is not None and not applied:
        raise ValueError("an unavailable call has no accepted route")
    if escalation is None:
        if route in CLOUD_MERGED_ROUTES:
            raise ValueError("a cloud reply carries its escalation label")
        return
    if escalation.claude_calls > calls:
        raise ValueError("the escalation label counts more calls than the call made")
    claude_settled = applied and route in CLOUD_MERGED_ROUTES
    if claude_settled != (escalation.claude_failure is None):
        raise ValueError("a label names a Claude failure exactly when Claude did not settle it")
    if applied and route == "local" and escalation.trigger != "failure_rate_window":
        raise ValueError("a local reply carries a label only after a window-routed Claude failure")
    if claude_settled and escalation.claude_calls < 1:
        raise ValueError("a Claude reply follows at least one Claude call")


class MergedConceptRow(_Model):
    """The combined outcome of one sent concept (rule net and VLM verdict)."""

    concept_id: str = Field(pattern=_CONCEPT_ID_PATTERN)
    rule_verdict: RuleVerdict
    rule_reason: RuleReason | None
    vlm_verdict: RowVerdict
    # English, bounded by the record's ``max_reason_characters``; None only when no verdict exists.
    reason: str | None = Field(min_length=1)
    keep: StrictBool
    drop_code: RowDropCode | None
    # The rule net excluded a concept the VLM wanted: evidence on the rule tables' false excludes.
    rule_disagrees: StrictBool
    # The requirement ids (edit) or record ids (generation) this concept governs, sorted.
    bound: tuple[BoundTarget, ...] = Field(max_length=MAX_BOUND_TARGETS)

    @model_validator(mode="after")
    def validate_row(self) -> Self:
        if (self.rule_verdict == "excluded") != (self.rule_reason is not None):
            raise ValueError("a rule exclusion names its reason and a pass has none")
        if (self.vlm_verdict == "unavailable") != (self.reason is None):
            raise ValueError("a verdict needs its reason and an unavailable one has none")
        if self.reason is not None and not _reason_text_is_safe(self.reason):
            raise ValueError("a reason is one plain line of text")
        expected = expected_drop_code(self.rule_verdict, self.vlm_verdict)
        if self.drop_code != expected:
            raise ValueError("the drop code differs from the verdicts")
        if self.keep != (expected is None):
            raise ValueError("a concept is kept only when the rule net passes and the VLM wants it")
        if self.rule_disagrees != (
            self.rule_verdict == "excluded" and self.vlm_verdict == "wanted"
        ):
            raise ValueError("rule_disagrees differs from the verdicts")
        if len(set(self.bound)) != len(self.bound) or list(self.bound) != sorted(self.bound):
            raise ValueError("bound targets are unique and sorted")
        return self


class MergedConceptEvidence(_Model):
    """What the merged step decided about the retrieved concepts, bound to its request.

    ``request_sha256`` is the original prompt digest and ``ledger_sha256`` the ledger digest,
    so the record cannot be replayed on another request. ``render_sha256`` and
    ``response_schema_sha256`` bind the exact request the verdicts answer; every received reply
    digest names a stored ``merged_vlm`` reply artifact.
    """

    contract_version: Literal["merged-vlm-v2"]
    template_id: str = Field(pattern=_FAMILY_ID_PATTERN)
    template_sha256: Sha256Digest
    request_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    render_sha256: Sha256Digest | None
    response_schema_sha256: Sha256Digest | None
    status: MergedStatus
    failure: str | None = Field(pattern=_FAMILY_ID_PATTERN)
    model: str | None = Field(min_length=1, max_length=256)
    route: MergedRoute | None
    calls: StrictInt = Field(ge=0)
    reply_sha256s: tuple[Sha256Digest, ...]
    max_reason_characters: StrictInt = Field(ge=1)
    # The profile's concept cap of the call (``merged_vlm.max_concepts_per_call``): the row bound.
    max_concepts_per_call: StrictInt = Field(ge=1)
    # Generation: the digest of the bundle before the drops (None on the edit side).
    retrieved_bundle_sha256: Sha256Digest | None
    rows: tuple[MergedConceptRow, ...]
    # R3-MERGED-VLM M4: omitted while the call never went to Claude, so every local-route record
    # keeps its bytes and digest.
    escalation: MergedEscalation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_record(self) -> Self:
        check_escalation_label(
            self.escalation,
            route=self.route,
            applied=self.status == "applied",
            calls=self.calls,
        )
        ids = [row.concept_id for row in self.rows]
        if len(set(ids)) != len(ids):
            raise ValueError("each concept has one row")
        if len(self.rows) > self.max_concepts_per_call:
            raise ValueError("more rows than the stored concept cap of the call")
        if len(self.reply_sha256s) > self.calls:
            raise ValueError("more reply digests than calls")
        if any(
            row.reason is not None and len(row.reason) > self.max_reason_characters
            for row in self.rows
        ):
            raise ValueError("a reason is longer than the contract bound")
        if self.status == "applied":
            if (
                self.failure is not None
                or self.calls < 1
                or not self.reply_sha256s
                or self.model is None
                or self.route is None
                or self.render_sha256 is None
                or self.response_schema_sha256 is None
                or not self.rows
            ):
                raise ValueError("an applied record binds its request, reply, model and route")
            if any(row.vlm_verdict == "unavailable" for row in self.rows):
                raise ValueError("an applied record has a verdict for every concept")
        else:
            if self.failure is None:
                raise ValueError("an unavailable record names its failure")
            if not self.rows:
                raise ValueError("an unavailable record names every concept it could not judge")
            if any(row.vlm_verdict != "unavailable" for row in self.rows):
                raise ValueError("an unavailable record has no verdict")
        return self


def owners_of(target: str, record: MergedConceptEvidence) -> tuple[MergedConceptRow, ...]:
    """The rows of the concepts that claim ``target``."""

    return tuple(row for row in record.rows if target in row.bound)


def target_outcome(target: str, record: MergedConceptEvidence) -> TargetOutcome:
    """The survival rule: ``keep`` only for one owner that is kept; else the closed drop."""

    if record.status != "applied":
        return "unavailable"
    owners = owners_of(target, record)
    if not owners:
        return "unbound"
    if len(owners) > 1:
        return "ambiguous"
    row = owners[0]
    if row.keep:
        return "keep"
    return "unclear" if row.drop_code == "vlm_unclear" else "excluded"


# Safety-bound order of the outcomes of one reference that several records govern: a cap-bearing
# outcome is never hidden behind a plain exclusion, and any drop beats a keep.
_OUTCOME_SEVERITY: Final = ("unavailable", "ambiguous", "unbound", "excluded", "unclear")


def reference_outcome(targets: Iterable[str], record: MergedConceptEvidence) -> TargetOutcome:
    """The survival rule for one reference governed by several records (M2 F1).

    A reference shared by two keywords survives only if every record that governs it is kept;
    otherwise it takes the most severe drop outcome of its records, so both allocations record
    the same drop.
    """

    return combine_outcomes({target_outcome(target, record) for target in targets})


def combine_outcomes(outcomes: Iterable[str]) -> TargetOutcome:
    """The one outcome of a reference whose records have these outcomes (none: ``unbound``)."""

    found = set(outcomes)
    if not found:
        return "unbound"
    for name in _OUTCOME_SEVERITY:
        if name in found:
            return cast(TargetOutcome, name)
    return "keep"


def edit_reason_for(target: str, record: MergedConceptEvidence) -> str | None:
    """The keyword decision reason a requirement id gets, or None when its reference survives."""

    outcome = target_outcome(target, record)
    return None if outcome == "keep" else EDIT_REASON_BY_OUTCOME[outcome]


def sorted_targets(targets: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(set(targets)))


__all__ = [
    "CLOUD_MERGED_ROUTES",
    "EDIT_MERGED_REASONS",
    "EDIT_REASON_BY_OUTCOME",
    "MAX_BOUND_TARGETS",
    "MERGED_CONCEPT_CONTRACT_VERSION",
    "RULE_REASONS",
    "TARGET_DROP_OUTCOMES",
    "EscalationTrigger",
    "MergedConceptEvidence",
    "MergedConceptRow",
    "MergedEscalation",
    "MergedRoute",
    "MergedStatus",
    "RepairBaseline",
    "RowDropCode",
    "RowVerdict",
    "RuleReason",
    "RuleVerdict",
    "TargetOutcome",
    "check_escalation_label",
    "combine_outcomes",
    "edit_reason_for",
    "expected_drop_code",
    "owners_of",
    "reference_outcome",
    "sorted_targets",
    "target_outcome",
]
