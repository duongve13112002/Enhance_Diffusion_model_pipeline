"""Count observation for visual verification (decision 295 F1).

The verifier VLM reads, for each COUNT requirement, how the requirement bounds the number
(``CountBound``), the number it asks for and how many instances the image shows; the
application compares them. The requested number is *typed* only when the requirement
text cites at least one numeral the application reads itself, every numeral of the text
is readable, and every cited numeral equals it: digit and Han numerals through the 282d
reader (``add_counts.numeral_values``), English word numerals 1..999 through the
decision-278 grammar (``observation_audit.english_numeral_reading``). Word numerals of
other languages ("ba", "drei", "пять") have no reader: they stay untyped, the status
keeps today's answer mapping, and an untyped reading never drives a surplus removal (F2)
or a final-count attestation (F4).

Fail-closed allowlist (``count_check_status``): the count reading can only demote a
``satisfied`` answer to ``unverifiable``; it never raises a status. A satisfied count
stands only with an observed integer and, where the form is comparable, an application
comparison that matches (a comparable form with no number demotes).

Invariants (attempt 3):

- I1: the form and the number of a final-count attestation (F4, ``attested_match``) are
  read by the application from the requirement text with the closed decision-278 exact
  count grammar (``observation_audit.exact_count_total``). The reply's form and number
  can only refuse; a text the grammar rejects (comparator, negation, other language) is
  never attested.
- I2: every numeral a reader can read contributes to the contradiction check on its own
  (``read_numerals``): one unreadable numeral (an ordinal, "couple", "three-legged",
  "1,200") never hides another. A readable numeral that differs from the observed count
  or from the reading's number demotes a satisfied answer, whatever the reply's form.
- I3 (attempt 4, allowlist): a count attests only when the counted noun phrase of the
  app-read exact phrase is the recorded text of a ledger entity the COUNT item is bound to
  (``depends_on``). Any other noun, including words of absence, shortfall or distribution
  ("removed", "missing", "short", "apiece"), never attests.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.add_counts import (
    COUNT_VALUE_MAX,
    CountUnreadableError,
    numeral_tokens,
    numeral_values,
)
from image_correction.audit_plan import RequirementStatus
from image_correction.observation_audit import english_numeral_reading, exact_count_total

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


class NumeralReading(NamedTuple):
    """The numerals the application read in a text (I2)."""

    # Every numeral some reader read, digit and Han values first, then English words.
    values: tuple[int, ...]
    # Every numeral of the text was read; only a complete reading can type a number.
    complete: bool


def read_numerals(text: str) -> NumeralReading:
    """Read every numeral of ``text``, each reader and each numeral independently (I2).

    Digit and Han tokens go one by one through the 282d reader, English word spans through
    the decision-278 grammar (``english_numeral_reading``). A token or span either reader
    cannot read is skipped and marks the reading incomplete; it never drops the values of
    the other numerals.
    """

    values: list[int] = []
    complete = True
    for start, end in numeral_tokens(text):
        try:
            values.extend(numeral_values(text[start:end]))
        except CountUnreadableError:
            complete = False
    words, words_complete = english_numeral_reading(text)
    return NumeralReading((*values, *words), complete and words_complete)


def text_numerals(text: str) -> tuple[int, ...] | None:
    """The numerals ``text`` cites, or ``None`` when one of them cannot be read (typing)."""

    reading = read_numerals(text)
    return reading.values if reading.complete else None


def application_count(text: str) -> int | None:
    """The one number every numeral of ``text`` agrees on, read by the application only."""

    values = text_numerals(text)
    if not values or any(value != values[0] for value in values) or not _bounded(values[0]):
        return None
    return values[0]


def is_typed(text: str, bound: CountBound, requested: int | None) -> bool:
    """Whether the reading's number is backed by every numeral the requirement cites."""

    if bound not in COMPARABLE_BOUNDS or requested is None or not _bounded(requested):
        return False
    return application_count(text) == requested


def contradicts_text(text: str, requested: int | None, observed: int | None) -> bool:
    """A readable numeral the reading misreads or the image does not show (I2).

    Every numeral any reader reads (``read_numerals``, complete or not) must equal both the
    reading's number and the observed count: "5" read as 4 or as no number, "3 mugs on the
    first shelf" counted 7, or "at least 3" counted 5 all contradict. No form is exempt:
    the reply's form never lifts a demotion (I1), so a lenient or relative reading of a
    text with a numeral stands only where the image shows exactly that number. Text with
    no readable numeral ("1,200", "drei") is not contradicted.
    """

    return any(value != requested or value != observed for value in read_numerals(text).values)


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
        if self.typed and (self.form not in COMPARABLE_BOUNDS or self.requested is None):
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
        text, observation.requested, observation.observed
    ):
        return RequirementStatus.UNVERIFIABLE
    # A comparable form stands only on an application match: a missing number compares as
    # unknown and demotes too (a bound the reply cannot fill is not a verified count).
    if observation.form in COMPARABLE_BOUNDS and observation.direction is not CountDirection.MATCH:
        return RequirementStatus.UNVERIFIABLE
    return answer


def attested_total(
    text: str, bound_entities: tuple[str, ...], entity_names: tuple[str, ...] = ()
) -> int | None:
    """The exact total the application reads from a requirement text (I1, I3), else ``None``.

    ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is bound
    to; the counted noun phrase must be one of them (I3).
    """

    return exact_count_total(text, bound_entities, entity_names)


def attested_match(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    entity_names: tuple[str, ...] = (),
) -> bool:
    """The F4 input: the image shows the exact total the application read from ``text`` (I1).

    The bound and the number come from the closed decision-278 grammar
    (``attested_total``), never from the reply: "fewer than 2 apples", "not two apples" or
    "höchstens 2 Äpfel" have no total and never attest, whatever the reply says; nor does
    a count of any noun other than a bound entity ("2 apples removed", I3). The reply can
    only refuse: it must also be a typed exact reading of that number with a match.
    """

    total = attested_total(text, bound_entities, entity_names)
    return (
        total is not None
        and observation is not None
        and observation.typed
        and observation.form is CountBound.EXACT
        and observation.direction is CountDirection.MATCH
        and observation.requested == observation.observed == total
    )


__all__ = [
    "COMPARABLE_BOUNDS",
    "EDIT_FORMS",
    "GENERATION_FORMS",
    "NO_NUMBER",
    "UNKNOWN_COUNT",
    "CountBound",
    "CountDirection",
    "CountObservation",
    "NumeralReading",
    "application_count",
    "attested_match",
    "attested_total",
    "compare_count",
    "contradicts_text",
    "count_check_status",
    "is_typed",
    "observe_count",
    "read_numerals",
    "text_numerals",
]
