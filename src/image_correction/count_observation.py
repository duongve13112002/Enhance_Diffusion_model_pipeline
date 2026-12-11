"""Count observation for visual verification (decision 295 F1).

The verifier VLM reads, for each COUNT requirement, how the requirement bounds the number
(``CountBound``), the number it asks for and how many instances the image shows; the
application compares them.

Fail-closed allowlist invariant (decision 130, R3-COUNT-READING attempt 3; decisions 576, 577):
a COUNT requirement is compared with an observed count, and so can stay ``satisfied``, be typed
(F2 surplus or deficit) or attest (F4), ONLY when the planner's checked count reading
(``language_fields.CountReading``) states one total of single things for it. No word of the
requirement is read here: the old per-language grammar is gone, so a requirement that carries
no reading (``fields`` False, or no reading) is ``unverifiable`` on every path: strict, lenient,
attestation, generation and edit. The count reading can only demote a ``satisfied`` answer; it
never raises a status.

- I1: the planner states the form and the number (``reading_claim``). The reply's form and
  number must be that claim (``claim_agrees``), and the application compares the observed
  count with the claim itself; the reply can only demote.
- I2: the reply is the second reader. The surface spelling
  of the claim is not parsed. A requested number is typed only through agreement between
  the structured readings (``reading_agrees``).
- I3: the counted noun is the reading's explicit noun quote, bound by exact NFC
  occurrence (``quotes_bound``). Entity-label spelling supplies no fallback or veto.

A relative edit requirement (decision 302c, R-REL: "add two more mugs", "remove one of the
cups") is never a total. The reading states its signed change (``reading_change``), the reply
reads the SOURCE count M and the candidate count, and the candidate must show exactly M +
change (``expected_total``). An unread change, a disagreeing reply, an unknown SOURCE count
or a target outside ``0..COUNT_VALUE_MAX`` is ``unverifiable``.

Decision 306a: removals of one target that the plan merged into one counted removal ("remove
one cup" and "remove two of the cups") are one edit of the summed change. Each member keeps
its own text's change (the reply's number must be that one), and the candidate must show M
plus the merged change (``merged_change``), which the application derives from the plan's
member texts, never from a reply.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementStatus
from image_correction.language_fields import CountReading as FieldCountReading

# Protocol-bound wire token of the count-removal selection reply ("I cannot count").
UNKNOWN_COUNT: Final = "unknown"
# Protocol-bound wire values of the verifier's ``count_status`` fields (V08 and later). The count
# fields are plain integers so a small model under a constrained grammar writes its number; the
# honest "I cannot count" is this separate, typed status and voids the number beside it.
COUNTED_STATUS: Final = "counted one by one"
CANNOT_COUNT: Final = "cannot count"
COUNT_STATUSES: Final = (COUNTED_STATUS, CANNOT_COUNT)


class ClaimKind(StrEnum):
    EXACT = "exact"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"
    RANGE = "range"


@dataclass(frozen=True, slots=True)
class CountClaim:
    """The total a requirement asks for, as the planner's checked reading states it."""

    kind: ClaimKind
    low: int | None = None
    high: int | None = None

    def admits(self, observed: int) -> bool:
        """Whether ``observed`` instances satisfy the claim."""

        if self.low is not None and observed < self.low:
            return False
        if self.high is not None and observed > self.high:
            return False
        return self.low is not None or self.high is not None

    def numbers(self) -> frozenset[int]:
        """The numbers the claim cites."""

        return frozenset(value for value in (self.low, self.high) if value is not None)


class CountBound(StrEnum):
    """How a COUNT requirement bounds the number of instances."""

    EXACT = "exact"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"
    # Edit only: a change against SOURCE ("two more", "one fewer"); the candidate is compared
    # with the SOURCE count plus the application's change (decision 302c).
    RELATIVE = "relative"
    UNQUANTIFIED = "unquantified"


class CountDirection(StrEnum):
    SURPLUS = "surplus"
    DEFICIT = "deficit"
    MATCH = "match"
    UNKNOWN = "unknown"


COMPARABLE_BOUNDS: Final = frozenset({CountBound.EXACT, CountBound.AT_LEAST, CountBound.AT_MOST})


def compare_count(
    bound: CountBound, requested: int | None, observed: int | None
) -> tuple[CountDirection, int | None]:
    """The application comparison: ``(direction, delta)``.

    ``delta`` is ``observed - requested`` for a violated bound and 0 for a match; an
    uncomparable form, a missing number or a value outside ``0..COUNT_VALUE_MAX`` is
    ``unknown`` with no delta.
    """

    if (
        bound not in COMPARABLE_BOUNDS
        or not _bounded(requested)
        or not _bounded(observed)
        or requested is None
        or observed is None
    ):
        return CountDirection.UNKNOWN, None
    delta = observed - requested
    if bound is CountBound.AT_LEAST and delta >= 0:
        return CountDirection.MATCH, 0
    if bound is CountBound.AT_MOST and delta <= 0:
        return CountDirection.MATCH, 0
    if delta > 0:
        return CountDirection.SURPLUS, delta
    if delta < 0:
        return CountDirection.DEFICIT, delta
    return CountDirection.MATCH, 0


def _bounded(value: object) -> bool:
    return value is None or (type(value) is int and 0 <= value <= COUNT_VALUE_MAX)


def expected_total(source: int | None, change: int | None) -> int | None:
    """M + change, the total a relative edit asks for, when both are known and in range.

    A removal leaves at least one instance (total >= 1), the rule the T2 selection applies
    (M > k); removing every instance is an absence, not a count, so it reads no total.
    """

    if type(source) is not int or type(change) is not int or change == 0:
        return None
    total = source + change
    return total if 0 <= source <= COUNT_VALUE_MAX and 1 <= total <= COUNT_VALUE_MAX else None


def cross_check_attests(
    reference: int | None, source: int | None, observed: int | None, change: int | None
) -> bool:
    """Decision 304 method B: the independent SAM count M equals the verifier's SOURCE
    count, M is at least one, the change is a nonzero number and the candidate count is
    exactly M + change (in range). A missing or untyped value never attests."""

    total = expected_total(source, change)
    return (
        type(reference) is int
        and type(source) is int
        and type(observed) is int
        and reference >= 1
        and reference == source
        and total is not None
        and observed == total
    )


def effective_change(change: int | None, merged_change: int | None) -> int | None:
    """The change the candidate must show: ``change``, or a merged removal's summed change.

    Decision 306a: a merged change is admitted only for a removal member (``change`` < 0)
    whose merged change removes strictly more; any other pairing reads no change.
    """

    if merged_change is None:
        return change
    if type(change) is not int or type(merged_change) is not int or not merged_change < change < 0:
        return None
    return merged_change


def compare_observation(
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    source: int | None = None,
    change: int | None = None,
) -> tuple[CountDirection, int | None]:
    """``compare_count``, or for a relative form the observed count against M + change."""

    if bound is CountBound.RELATIVE:
        return compare_count(CountBound.EXACT, expected_total(source, change), observed)
    return compare_count(bound, requested, observed)


def claim_agrees(claim: CountClaim, form: CountBound, requested: int | None) -> bool:
    """Whether the reply's form and number are the claim the application read (I1).

    A range is reported by one of its ends: "at least" with the low end or "at most" with the
    high end. No other reply form (relative, no number) agrees with any claim.
    """

    if requested is None:
        return False
    if claim.kind is ClaimKind.EXACT:
        return form is CountBound.EXACT and requested == claim.low
    if claim.kind is ClaimKind.AT_LEAST:
        return form is CountBound.AT_LEAST and requested == claim.low
    if claim.kind is ClaimKind.AT_MOST:
        return form is CountBound.AT_MOST and requested == claim.high
    return (form is CountBound.AT_LEAST and requested == claim.low) or (
        form is CountBound.AT_MOST and requested == claim.high
    )


def reading_claim(reading: FieldCountReading | None) -> CountClaim | None:
    """The total a checked model reading states, else ``None`` (T-LANG-MODEL-FIRST G2).

    Only a count of single things with a value of at least one reads: a pair, dozen, set, change
    or position never reads as a total, and the range ends must be ordered and in bounds. No word
    of the prompt is read: the model stated the form and number, the application checked them.
    """

    if reading is None or reading.unit != "single" or not _in_count_range(reading.value, 1):
        return None
    if reading.basis == "total":
        return CountClaim(ClaimKind.EXACT, reading.value, reading.value)
    if reading.basis == "at_least":
        return CountClaim(ClaimKind.AT_LEAST, reading.value, None)
    if reading.basis == "at_most":
        return CountClaim(ClaimKind.AT_MOST, None, reading.value)
    if (
        reading.basis == "range"
        and reading.value_high is not None
        and _in_count_range(reading.value_high, reading.value)
    ):
        return CountClaim(ClaimKind.RANGE, reading.value, reading.value_high)
    return None


def reading_change(reading: FieldCountReading | None) -> int | None:
    """The signed change a checked model reading states ("two more"), else ``None``."""

    if (
        reading is None
        or reading.unit != "single"
        or reading.basis not in {"added", "removed"}
        or not _in_count_range(reading.value, 1)
    ):
        return None
    return reading.value if reading.basis == "added" else -reading.value


def _in_count_range(value: int, low: int) -> bool:
    return type(value) is int and low <= value <= COUNT_VALUE_MAX


def noun_without_numeral(text: str, *, plain_noun_phrase: bool | None) -> bool:
    """Use the model's noun classification; numeric names and mixed scripts are valid."""

    return plain_noun_phrase is True and bool(text.strip())


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def quotes_bound(text: str, quotes: tuple[str, ...]) -> bool:
    """Bind every model noun quote by exact NFC occurrence, without word-edge rules."""

    folded = _normalized(text)
    parts = tuple(_normalized(quote) for quote in quotes)
    return bool(parts) and all(part.strip() and part in folded for part in parts)


def same_quote(first: str | None, second: str | None) -> bool:
    """Compare two source quotes by NFC equality only."""

    return first is not None and second is not None and _normalized(first) == _normalized(second)


def counted_quotes(reading: FieldCountReading | None, entities: tuple[str, ...]) -> tuple[str, ...]:
    """Use the model noun quote; absent noun evidence grants no count authority."""

    return () if reading is None or reading.noun is None else (reading.noun,)


def count_participant_scope(
    reading: FieldCountReading | None, participants: tuple[str, ...]
) -> tuple[str, ...]:
    """Keep multiple participant IDs; otherwise carry the explicit model noun."""

    return participants if len(participants) > 1 else counted_quotes(reading, participants)


def _counted_bound(text: str, quotes: tuple[str, ...], reading: FieldCountReading | None) -> bool:
    # Callers bind target IDs structurally. Their execution labels need not spell the
    # source noun (for example an English SAM label for a French quoted noun).
    return quotes_bound(text, counted_quotes(reading, quotes))


def reading_agrees(
    reading: FieldCountReading | None, text: str, bound: CountBound, requested: int | None
) -> CountClaim | None:
    """Require agreement between structured model counts; prose adds no veto."""

    claim = reading_claim(reading)
    if claim is None or not claim_agrees(claim, bound, requested):
        return None
    return claim


class CountObservation(BaseModel):
    """The recorded count reading of one COUNT check (verdict and audit evidence)."""

    # Not model-strict: the enums are read back from their JSON values; the numbers and the
    # flag are strict per field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    form: CountBound
    requested: StrictInt | None = Field(ge=0, le=COUNT_VALUE_MAX)
    observed: StrictInt | None = Field(ge=0, le=COUNT_VALUE_MAX)
    typed: StrictBool
    direction: CountDirection
    delta: StrictInt | None
    # Relative edits only (decision 302c): the reply's SOURCE count M and the application's
    # signed change. Left off when absent, so a total's record and its hash are unchanged.
    source: StrictInt | None = Field(
        default=None, ge=0, le=COUNT_VALUE_MAX, exclude_if=lambda value: value is None
    )
    change: StrictInt | None = Field(
        default=None,
        ge=-COUNT_VALUE_MAX,
        le=COUNT_VALUE_MAX,
        exclude_if=lambda value: value is None,
    )
    # Decision 306a, a merged removal's member only: the summed change of every member, which
    # the candidate shows instead of ``change``. Left off when absent, so other hashes stay.
    merged_change: StrictInt | None = Field(
        default=None,
        ge=-COUNT_VALUE_MAX,
        le=COUNT_VALUE_MAX,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def require_application_comparison(self) -> Self:
        # The direction and delta are the application's, never a reply's own claim.
        relative = self.form is CountBound.RELATIVE
        if self.merged_change is not None and (
            not relative or effective_change(self.change, self.merged_change) is None
        ):
            raise ValueError("a merged change belongs to a relative removal member only")
        comparison = compare_observation(
            self.form,
            self.requested,
            self.observed,
            self.source,
            effective_change(self.change, self.merged_change),
        )
        if (self.direction, self.delta) != comparison:
            raise ValueError("count direction must be the application comparison")
        if not relative and (self.source is not None or self.change is not None):
            raise ValueError("a SOURCE count and a change belong to a relative form only")
        if self.typed and not (
            _typed_relative(self.requested, self.source, self.change, self.merged_change)
            if relative
            else self.form in COMPARABLE_BOUNDS and self.requested is not None
        ):
            raise ValueError("a typed count needs a comparable form and a number")
        return self


def _typed_relative(
    requested: int | None,
    source: int | None,
    change: int | None,
    merged_change: int | None = None,
) -> bool:
    """A relative reading types only with the application's change, the reply's matching
    number and a SOURCE count whose target M + change (merged, decision 306a) is in range."""

    return (
        change is not None
        and requested == abs(change)
        and expected_total(source, effective_change(change, merged_change)) is not None
    )


def _typed_by_reading(
    reading: FieldCountReading | None, text: str, bound: CountBound, requested: int | None
) -> bool:
    """A number is typed when the checked reading and the reply agree on one comparable total."""

    claim = reading_agrees(reading, text, bound, requested)
    return (
        bound in COMPARABLE_BOUNDS
        and _bounded(requested)
        and claim is not None
        and claim.kind is not ClaimKind.RANGE
        and requested is not None
    )


def observe_count(
    text: str,
    bound: CountBound,
    requested: int | None,
    observed: int | None,
    bound_entities: tuple[str, ...] = (),
    source: int | None = None,
    merged_change: int | None = None,
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> CountObservation:
    """Build the record of one reading; the caller has validated the wire values.

    ``fields`` (T-LANG-MODEL-FIRST G2k): the count is read from the model's checked ``reading``
    (``reading_claim``/``reading_change``) and never from the words of ``text``; no reading, no
    typing. Without ``fields`` nothing is read (the text grammar is gone) and the record is untyped.

    ``source`` is the reply's SOURCE count, kept for a relative form only; the change is
    then the checked reading's (``reading_change``), never the reply's. ``merged_change`` is the
    plan-derived summed change of a merged removal the text is a member of (decision 306a); a
    member that reads no fitting change is untyped.
    """

    if bound is not CountBound.RELATIVE:
        direction, delta = compare_count(bound, requested, observed)
        return CountObservation(
            form=bound,
            requested=requested,
            observed=observed,
            typed=(
                fields
                and _counted_bound(text, bound_entities, reading)
                and _typed_by_reading(reading, text, bound, requested)
            ),
            direction=direction,
            delta=delta,
        )
    change = change_of(text, bound_entities, fields=fields, reading=reading)
    if merged_change is not None and effective_change(change, merged_change) is None:
        # Not a removal member of this merged change: no change is read at all.
        change, merged_change = None, None
    direction, delta = compare_observation(
        bound, requested, observed, source, effective_change(change, merged_change)
    )
    return CountObservation(
        form=bound,
        requested=requested,
        observed=observed,
        typed=_typed_relative(requested, source, change, merged_change),
        direction=direction,
        delta=delta,
        source=source,
        change=change,
        merged_change=merged_change,
    )


def count_check_status(
    answer: RequirementStatus,
    text: str,
    observation: CountObservation,
    bound_entities: tuple[str, ...] = (),
    merged_change: int | None = None,
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> RequirementStatus:
    """Combine the answer with the count reading; only ever demotes ``satisfied``.

    The claim and the change come from the model's checked ``reading`` (the reply's agreement is
    the second reader); without ``fields`` or a reading the count is ``unverifiable``.

    ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is bound
    to (I3); ``merged_change`` is the plan's summed change of a merged removal (306a). A
    satisfied answer stands only when the reading's claim is one the reply agrees with and no
    digit contradicts, the reply's own comparison matches, and the application's comparison of
    the observed count with the claim admits it. Everything else, including every text without
    a bound entity, is unverifiable.
    """

    if answer is not RequirementStatus.SATISFIED:
        return answer
    observed = observation.observed
    if observation.form is CountBound.RELATIVE:
        # Decision 302c: the typed M + change, re-read here so a forged record cannot lift.
        change = change_of(text, bound_entities, fields=fields, reading=reading)
        effective = effective_change(change, merged_change)
        if (
            effective is None
            or change != observation.change
            or merged_change != observation.merged_change
            or not observation.typed
            or observation.direction is not CountDirection.MATCH
            or type(observed) is not int
            or observed != expected_total(observation.source, effective)
        ):
            return RequirementStatus.UNVERIFIABLE
        return answer
    claim = (
        reading_agrees(reading, text, observation.form, observation.requested)
        if fields and _counted_bound(text, bound_entities, reading)
        else None
    )
    if (
        observed is None
        or claim is None
        or observation.direction is not CountDirection.MATCH
        or not claim.admits(observed)
    ):
        return RequirementStatus.UNVERIFIABLE
    return answer


def blind_count_basis(
    reading: FieldCountReading | None, observed: int | None, *, relative: bool
) -> tuple[CountBound, int | None]:
    """The program-owned ``(form, number)`` of a blind count row (decision 940).

    The verifier is never shown the number: it reports only what it counted, and the form and
    the number the count is compared with come from the planner's checked ``reading``. A
    relative row (a change against SOURCE) is ``RELATIVE`` with the change's magnitude; a total
    is ``EXACT``/``AT_LEAST``/``AT_MOST``; a range is read as the end the count falls past. A
    row with no readable claim is ``UNQUANTIFIED`` and carries no number (never typed).
    """

    if relative:
        change = reading_change(reading)
        return CountBound.RELATIVE, None if change is None else abs(change)
    claim = reading_claim(reading)
    if claim is None:
        return CountBound.UNQUANTIFIED, None
    if claim.kind is ClaimKind.EXACT:
        return CountBound.EXACT, claim.low
    if claim.kind is ClaimKind.AT_LEAST:
        return CountBound.AT_LEAST, claim.low
    if claim.kind is ClaimKind.AT_MOST:
        return CountBound.AT_MOST, claim.high
    if observed is not None and claim.high is not None and observed > claim.high:
        return CountBound.AT_MOST, claim.high
    return CountBound.AT_LEAST, claim.low


def blind_count_status(
    observation: CountObservation,
    text: str,
    bound_entities: tuple[str, ...],
    merged_change: int | None = None,
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> RequirementStatus:
    """The program's met / not_met / unverifiable verdict of a blind count row (decision 940).

    Fail-closed: ``satisfied`` only when a checked reading states the claim, its noun is bound
    to ``text`` (I3) and the verifier's own count meets it; ``violated`` only for a countable
    reading the count does not meet; everything else (no reading, unbound noun, no count or
    "cannot count", an unknown SOURCE count, an out-of-range number) is ``unverifiable``. The
    verifier never states a number or an answer, so it cannot anchor or vouch.
    """

    observed = observation.observed
    if observed is None or not fields or not _counted_bound(text, bound_entities, reading):
        return RequirementStatus.UNVERIFIABLE
    if observation.form is CountBound.RELATIVE:
        change = change_of(text, bound_entities, fields=fields, reading=reading)
        effective = effective_change(change, merged_change)
        if (
            effective is None
            or change != observation.change
            or merged_change != observation.merged_change
            or not observation.typed
        ):
            return RequirementStatus.UNVERIFIABLE
        met = observed == expected_total(observation.source, effective)
    else:
        claim = reading_claim(reading)
        if claim is None:
            return RequirementStatus.UNVERIFIABLE
        met = claim.admits(observed)
    return RequirementStatus.SATISFIED if met else RequirementStatus.VIOLATED


def attested_total(
    text: str,
    bound_entities: tuple[str, ...],
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> int | None:
    """The exact total of a requirement, else ``None`` (I1, I3).

    It is the model's checked ``reading`` (a total of single things) and no word of ``text`` is
    read; ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is
    bound to and the counted noun must occur in ``text`` (I3). Without ``fields`` there is no
    total.
    """

    if not fields or not _counted_bound(text, bound_entities, reading):
        return None
    claim = reading_claim(reading)
    return claim.low if claim is not None and claim.kind is ClaimKind.EXACT else None


def change_of(
    text: str,
    bound_entities: tuple[str, ...],
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> int | None:
    """The signed change of the checked reading, else ``None`` (also without ``fields``).

    The change counts the reading's noun quote (``counted_quotes``), which must occur in
    ``text``; ``bound_entities`` are read only for a reading with no noun quote.
    """

    if not fields or not _counted_bound(text, bound_entities, reading):
        return None
    return reading_change(reading)


def target_read(
    text: str, target: str, *, fields: bool = False, reading: FieldCountReading | None = None
) -> bool:
    """Whether the checked ``reading`` states a change or total of ``target`` in ``text``."""

    return (
        fields
        and _counted_bound(text, (target,), reading)
        and (reading_change(reading) is not None or reading_claim(reading) is not None)
    )


def attested_match(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> bool:
    """The F4 input: the image shows the exact total the application read from ``text`` (I1).

    The bound and the number come from the checked reading (``attested_total``), never from
    the reply: a reading that is not an exact total has no total and never attests, whatever the
    reply says; nor does a count of any noun other than a bound entity (I3). The reply can only
    refuse: it must also be a typed exact reading of that number with a match.
    """

    total = attested_total(text, bound_entities, fields=fields, reading=reading)
    return (
        total is not None
        and observation is not None
        and observation.typed
        and observation.form is CountBound.EXACT
        and observation.direction is CountDirection.MATCH
        and observation.requested == observation.observed == total
    )


def attested_change(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    merged_change: int | None = None,
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> int | None:
    """The F4 input of a relative edit (decision 302c): the change the image attests, else ``None``.

    The change is the checked ``reading``'s (``change_of``), or for a merged removal's member
    the plan's summed ``merged_change`` (decision 306a); the record must be a typed relative
    reading of it whose candidate count is the SOURCE count plus it. The reply can only refuse.
    """

    change = change_of(text, bound_entities, fields=fields, reading=reading)
    effective = effective_change(change, merged_change)
    if (
        effective is None
        or observation is None
        or not observation.typed
        or observation.form is not CountBound.RELATIVE
        or observation.change != change
        or observation.merged_change != merged_change
        or observation.direction is not CountDirection.MATCH
        or type(observation.observed) is not int
        or observation.observed != expected_total(observation.source, effective)
    ):
        return None
    return effective


__all__ = [
    "CANNOT_COUNT",
    "COMPARABLE_BOUNDS",
    "COUNTED_STATUS",
    "COUNT_STATUSES",
    "UNKNOWN_COUNT",
    "ClaimKind",
    "CountBound",
    "CountClaim",
    "CountDirection",
    "CountObservation",
    "attested_change",
    "attested_match",
    "attested_total",
    "blind_count_basis",
    "blind_count_status",
    "change_of",
    "claim_agrees",
    "compare_count",
    "compare_observation",
    "count_check_status",
    "cross_check_attests",
    "effective_change",
    "expected_total",
    "noun_without_numeral",
    "observe_count",
    "reading_agrees",
    "reading_change",
    "reading_claim",
    "target_read",
]
