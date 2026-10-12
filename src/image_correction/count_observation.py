"""Count observation for visual verification (decision 295 F1).

The verifier VLM reads, for each COUNT requirement, how the requirement bounds the number
(``CountBound``), the number it asks for and how many instances the image shows; the
application compares them. Nothing here parses a language: the requested number is
*typed* only when the requirement text cites at least one numeral that the 282d reader
(``add_counts.numeral_values``) can read and every cited numeral equals it. A word
numeral ("three", "ba", "drei") stays untyped: the reading is recorded, the status keeps
today's answer mapping, and an untyped reading never drives a surplus removal (F2) or a
final-count attestation (F4).

Fail-closed allowlist (``count_check_status``): the count reading can only demote a
``satisfied`` answer to ``unverifiable``; it never raises a status. A satisfied count
stands only with an observed integer and, where the form is comparable and a number is
stated, an application comparison that matches. Readable numerals the reading
contradicts (another number, or "no number") demote it too.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.add_counts import COUNT_VALUE_MAX, CountUnreadableError, numeral_values
from image_correction.audit_plan import RequirementStatus

# Protocol-bound wire tokens for "the requirement states no number" and "I cannot count".
NO_NUMBER: Final = "none"
UNKNOWN_COUNT: Final = "unknown"


class CountBound(StrEnum):
    """How a COUNT requirement bounds the number of instances."""

    EXACT = "exact"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"
    # Edit only: a change against SOURCE ("two more", "one fewer"); never compared here.
    RELATIVE = "relative"
    UNQUANTIFIED = "unquantified"


class CountDirection(StrEnum):
    SURPLUS = "surplus"
    DEFICIT = "deficit"
    MATCH = "match"
    UNKNOWN = "unknown"


# Protocol-bound plain-language wire forms (a small model reads words more reliably than
# codes). Generation has no SOURCE, so the relative form is offered to edits only.
GENERATION_FORMS: Final[dict[str, CountBound]] = {
    "exactly": CountBound.EXACT,
    "at least": CountBound.AT_LEAST,
    "at most": CountBound.AT_MOST,
    "no number": CountBound.UNQUANTIFIED,
}
EDIT_FORMS: Final[dict[str, CountBound]] = {
    **GENERATION_FORMS,
    "more or fewer than in SOURCE": CountBound.RELATIVE,
}
_COMPARABLE: Final = frozenset({CountBound.EXACT, CountBound.AT_LEAST, CountBound.AT_MOST})


def compare_count(
    bound: CountBound, requested: int | None, observed: int | None
) -> tuple[CountDirection, int | None]:
    """The application comparison: ``(direction, delta)``.

    ``delta`` is ``observed - requested`` for a violated bound and 0 for a match; an
    uncomparable form, a missing number or a value outside ``0..COUNT_VALUE_MAX`` is
    ``unknown`` with no delta.
    """

    if (
        bound not in _COMPARABLE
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


def text_numerals(text: str) -> tuple[int, ...] | None:
    """The readable numerals ``text`` cites, or ``None`` when one cannot be read."""

    try:
        return numeral_values(text)
    except CountUnreadableError:
        return None


def is_typed(text: str, bound: CountBound, requested: int | None) -> bool:
    """Whether the reading's number is backed by every numeral the requirement cites."""

    if bound not in _COMPARABLE or requested is None or not _bounded(requested):
        return False
    values = text_numerals(text)
    return bool(values) and all(value == requested for value in values or ())


def contradicts_text(text: str, bound: CountBound, requested: int | None) -> bool:
    """Readable numerals the reading ignores or misreads ("5" read as 4, or as no number).

    A relative edit form is exempt (its numeral is a change, not the total); unreadable
    numerals ("1,200", "3-4") leave the reading untyped rather than contradicted.
    """

    if bound is CountBound.RELATIVE:
        return False
    values = text_numerals(text)
    return bool(values) and not is_typed(text, bound, requested)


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

    @model_validator(mode="after")
    def require_application_comparison(self) -> Self:
        # The direction and delta are the application's, never a reply's own claim.
        if (self.direction, self.delta) != compare_count(self.form, self.requested, self.observed):
            raise ValueError("count direction must be the application comparison")
        if self.typed and (self.form not in _COMPARABLE or self.requested is None):
            raise ValueError("a typed count needs a comparable form and a number")
        return self


def observe_count(
    text: str, bound: CountBound, requested: int | None, observed: int | None
) -> CountObservation:
    """Build the record of one reading; the caller has validated the wire values."""

    direction, delta = compare_count(bound, requested, observed)
    return CountObservation(
        form=bound,
        requested=requested,
        observed=observed,
        typed=is_typed(text, bound, requested),
        direction=direction,
        delta=delta,
    )


def count_check_status(
    answer: RequirementStatus, text: str, observation: CountObservation
) -> RequirementStatus:
    """Combine the answer with the count reading; only ever demotes ``satisfied``."""

    if answer is not RequirementStatus.SATISFIED:
        return answer
    if observation.observed is None or contradicts_text(
        text, observation.form, observation.requested
    ):
        return RequirementStatus.UNVERIFIABLE
    stated = observation.form in _COMPARABLE and observation.requested is not None
    if stated and observation.direction is not CountDirection.MATCH:
        return RequirementStatus.UNVERIFIABLE
    return answer


def attested_match(observation: CountObservation | None) -> bool:
    """A typed reading the application compared as a match (F4 input)."""

    return (
        observation is not None
        and observation.typed
        and observation.direction is CountDirection.MATCH
    )


__all__ = [
    "EDIT_FORMS",
    "GENERATION_FORMS",
    "NO_NUMBER",
    "UNKNOWN_COUNT",
    "CountBound",
    "CountDirection",
    "CountObservation",
    "attested_match",
    "compare_count",
    "contradicts_text",
    "count_check_status",
    "is_typed",
    "observe_count",
    "text_numerals",
]
