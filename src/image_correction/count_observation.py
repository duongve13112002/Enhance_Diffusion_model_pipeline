"""Count observation for visual verification (decision 295 F1).

The verifier VLM reads, for each COUNT requirement, how the requirement bounds the number
(``CountBound``), the number it asks for and how many instances the image shows; the
application compares them.

Fail-closed allowlist invariant (decision 130, R3-COUNT-READING attempt 3): a COUNT
requirement is compared with an observed count, and so can stay ``satisfied``, be typed (F2
surplus or deficit) or attest (F4), ONLY when the application reads the WHOLE requirement
text as one total-count statement of the closed per-language grammar of
``count_claims.read_claim``. Every other text (a verb, participle, relative or object
marker, unknown word, unread range or second number, or no bound ledger entity) is
``unverifiable`` on every path: strict, lenient, attestation, generation and edit. The
count reading can only demote a ``satisfied`` answer; it never raises a status.

- I1: the application reads the form and the number. The reply's form and number must be
  that claim (``claim_agrees``), and the application compares the observed count with the
  claim itself; the reply can only demote. A final-count attestation (F4,
  ``attested_match``) also needs the closed decision-278 exact count grammar
  (``observation_audit.exact_count_total``).
- I2: the per-language readers read every numeral of the text on their own
  (``read_numerals``): digit and Han numerals through the 282d reader
  (``add_counts.numeral_values``), English 1..999 through the decision-278 grammar and the
  word numerals of ``count_numerals.SUPPORTED_LANGUAGES``. Any value they read that is not
  a number of the claim demotes (``contradicts_claim``). A requested number is *typed* only
  when every numeral is read and equals it, so a range is never typed.
- I3: the counted noun is the subject that the ledger entities the COUNT item is bound to
  (``depends_on``) name; without a bound entity nothing is compared.

A relative edit requirement (decision 302c, R-REL: "add two more mugs", "remove one of the
cups") is never a total. The application reads its signed change itself
(``application_change``: the closed ``count_claims.read_change`` forms plus I2), the reply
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
from image_correction.count_claims import ClaimKind, CountClaim, read_change, read_claim
from image_correction.count_numerals import mask_foreign_numeral_runs, read_word_numerals
from image_correction.language_fields import NUMERIC_CATEGORIES
from image_correction.language_fields import CountReading as FieldCountReading
from image_correction.observation_audit import (
    english_numeral_reading,
    exact_count_total,
    mask_english_numeral_runs,
)
from image_correction.prompt_segments import occurs_as_whole_words

# Protocol-bound wire tokens for "the requirement states no number" and "I cannot count".
NO_NUMBER: Final = "none"
UNKNOWN_COUNT: Final = "unknown"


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


class NumeralReading(NamedTuple):
    """The numerals the application read in a text (I2)."""

    # Every numeral some reader read: digit and Han values, English words, other languages.
    values: tuple[int, ...]
    # Every numeral of the text was read; only a complete reading can type a number.
    complete: bool


def read_numerals(text: str) -> NumeralReading:
    """Read every numeral of ``text``, each reader and each numeral independently (I2).

    Digit and Han tokens go one by one through the 282d reader, English word spans through
    the decision-278 grammar (``english_numeral_reading``), and every other supported
    language through its own reader (``count_numerals.read_word_numerals``). A token or span
    a reader cannot read is skipped and marks the reading incomplete; it never drops the
    values of the other numerals.
    """

    values: list[int] = []
    complete = True
    for start, end in numeral_tokens(text):
        try:
            values.extend(numeral_values(text[start:end]))
        except CountUnreadableError:
            complete = False
    words, words_complete = english_numeral_reading(mask_foreign_numeral_runs(text))
    foreign = read_word_numerals(mask_english_numeral_runs(text))
    return NumeralReading(
        (*values, *words, *foreign.values), complete and words_complete and foreign.complete
    )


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


def application_change(text: str, bound_entities: tuple[str, ...]) -> int | None:
    """The signed change of the bound entity the application reads from ``text``, else ``None``.

    The closed change grammar (``count_claims.read_change``) reads the form, the number and
    the bound subject from the whole text (I1, I3). Every numeral the readers read must be
    that number and all of them must be read (I2; none only for an article "one" such as
    "eine"), and a text that also reads as a total refuses.
    """

    change = read_change(text, bound_entities)
    if change is None or read_claim(text, bound_entities) is not None:
        return None
    reading = read_numerals(text)
    if not reading.complete or any(value != abs(change) for value in reading.values):
        return None
    return change


def reads_target(text: str, target: str) -> bool:
    """Whether the closed grammar reads ``text`` as a change or a total of ``target``.

    R3-COUNT-SAME-TARGET: the readers match an English noun in either number ("cup" and
    "cups", "person" and "people"), so two counted removals whose texts read against each
    other's SAM target count one set of instances. The numerals are not checked here: any
    reading names the target.
    """

    return read_change(text, (target,)) is not None or read_claim(text, (target,)) is not None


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


def contradicts_claim(text: str, claim: CountClaim) -> bool:
    """Whether a reader reads a numeral of ``text`` that is not a number of ``claim`` (I2).

    The readers run on their own, complete or not (``read_numerals``), so a numeral the
    grammar took for a neutral token or a homograph of another language demotes.
    """

    return any(value not in claim.numbers() for value in read_numerals(text).values)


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
    """Whether ``text`` names a plain noun phrase with no quantity in it (T-LANG-MODEL-FIRST).

    Two independent checks, both required. The planner states ``plain_noun_phrase`` (the phrase
    holds no quantity, multiplier or comparison, in any language): ``None`` (not stated) or False
    refuses, so a spelled number is caught only by that field and never by a word table. The text
    must also carry no character of a Unicode numeric category (Nd, Nl, No), so a digit in any
    script refuses whatever the planner said; this also refuses a name such as "iPhone 15", the same
    fail-closed result as before (the count is then unverifiable, never a wrong pass).
    """

    return (
        plain_noun_phrase is True
        and bool(text.strip())
        and not any(unicodedata.category(character) in NUMERIC_CATEGORIES for character in text)
    )


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def quotes_bound(text: str, quotes: tuple[str, ...]) -> bool:
    """Whether every quote of the counted thing occurs in ``text`` (T-LANG-MODEL-FIRST G2).

    The binding stays on the SOURCE side: ``quotes`` are verbatim texts of the requirement's own
    language, and each must occur in the requirement text as whole words after Unicode
    normalization (NFKC, casefold, whitespace), so "cup" does not bind "cupcakes" (the shared
    word-edge rule of ``prompt_segments``). No quote, a blank quote or one that is not in the text
    is an unbound count: it is never attested, whatever the reading says. An English SAM concept
    is never a quote: it is bound by its record (``same_quote``). Structure only: no word list, no
    translation and no per-language rule.
    """

    folded = _normalized(text)
    parts = tuple(_normalized(quote) for quote in quotes)
    return bool(parts) and all(part and occurs_as_whole_words(folded, part) for part in parts)


def same_quote(first: str | None, second: str | None) -> bool:
    """Whether two verbatim quotes of the source are one quote (NFKC, casefold, whitespace).

    Two model statements about the prompt agree here or the concept is unbound: never a contains
    check, so "cups" is not the source of a concept of "red cups".
    """

    return first is not None and second is not None and _normalized(first) == _normalized(second)


def counted_quotes(reading: FieldCountReading | None, entities: tuple[str, ...]) -> tuple[str, ...]:
    """What a checked reading counts: the planner's noun quote, else the bound ENTITY texts.

    The noun quote is the count item's own verbatim field, so every counter and the translator
    read that text and an ENTITY of another noun cannot be counted in its place. A reading with no
    noun quote (a wire-v10 reply) keeps the ENTITY texts, which must then occur in the requirement.
    """

    return entities if reading is None or reading.noun is None else (reading.noun,)


def _counted_bound(text: str, quotes: tuple[str, ...], reading: FieldCountReading | None) -> bool:
    return quotes_bound(text, counted_quotes(reading, quotes))


def digits_contradict(text: str, claim: CountClaim) -> bool:
    """Whether a decimal or Han numeral of ``text`` is not a number of ``claim`` (I2, digits only).

    Digits are read by Unicode numeric value (``add_counts.numeral_values``), never a script list;
    a numeral that cannot be read contradicts (fail closed). A number written as a word is not
    read here: it is typed only through the reading and the reply's independent agreement.
    """

    for start, end in numeral_tokens(text):
        try:
            values = numeral_values(text[start:end])
        except CountUnreadableError:
            return True
        if any(value not in claim.numbers() for value in values):
            return True
    return False


def reading_agrees(
    reading: FieldCountReading | None, text: str, bound: CountBound, requested: int | None
) -> CountClaim | None:
    """The claim of ``reading`` when the reply's form and number are that claim (I1, I2).

    The reply reads the requirement independently of the planner, so it is the second reader: a
    word-bound count is typed only through this agreement, and a digit-bound count needs it too.
    A text whose digits disagree with the claim never agrees.
    """

    claim = reading_claim(reading)
    if claim is None or not claim_agrees(claim, bound, requested) or digits_contradict(text, claim):
        return None
    return claim


def _agreeing_claim(
    text: str, bound: CountBound, requested: int | None, bound_entities: tuple[str, ...]
) -> CountClaim | None:
    """The claim the application reads from the whole ``text``, when the reply agrees (I1-I3)."""

    claim = read_claim(text, bound_entities)
    if claim is None or not claim_agrees(claim, bound, requested) or contradicts_claim(text, claim):
        return None
    return claim


def is_typed(
    text: str,
    bound: CountBound,
    requested: int | None,
    bound_entities: tuple[str, ...] = (),
) -> bool:
    """Whether the reading's number is the application's own reading of the whole text.

    The text must read as a claim the reply's form and number agree with (the form is never
    the reply's alone), and every numeral of it must be read and equal the number; a range
    therefore never types.
    """

    if bound not in COMPARABLE_BOUNDS or requested is None or not _bounded(requested):
        return False
    return (
        _agreeing_claim(text, bound, requested, bound_entities) is not None
        and application_count(text) == requested
    )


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

    ``fields`` (T-LANG-MODEL-FIRST G2): the count is read from the model's checked ``reading``
    (``reading_claim``/``reading_change``) and never from the words of ``text``; no reading, no
    typing. Without ``fields`` the closed text grammar still reads, until G2 is cut over.

    ``source`` is the reply's SOURCE count, kept for a relative form only; the change is
    then the application's own reading of ``text`` (``application_change``), never the
    reply's. ``merged_change`` is the plan-derived summed change of a merged removal the
    text is a member of (decision 306a); a member that reads no fitting change is untyped.
    """

    if bound is not CountBound.RELATIVE:
        direction, delta = compare_count(bound, requested, observed)
        return CountObservation(
            form=bound,
            requested=requested,
            observed=observed,
            typed=(
                _counted_bound(text, bound_entities, reading)
                and _typed_by_reading(reading, text, bound, requested)
                if fields
                else is_typed(text, bound, requested, bound_entities)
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

    With ``fields`` the claim and the change come from the model's checked ``reading`` (the
    reply's agreement is the second reader); a missing reading is ``unverifiable``.

    ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is bound
    to (I3); ``merged_change`` is the plan's summed change of a merged removal (306a). A
    satisfied answer stands only when the application reads the whole text as a claim the
    reply agrees with and no reader contradicts, the reply's own comparison matches, and the
    application's comparison of the observed count with the claim admits it. Everything
    else, including every text without a bound entity, is unverifiable.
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
        (
            reading_agrees(reading, text, observation.form, observation.requested)
            if _counted_bound(text, bound_entities, reading)
            else None
        )
        if fields
        else _agreeing_claim(text, observation.form, observation.requested, bound_entities)
    )
    if (
        observed is None
        or claim is None
        or observation.direction is not CountDirection.MATCH
        or not claim.admits(observed)
    ):
        return RequirementStatus.UNVERIFIABLE
    return answer


def attested_total(
    text: str,
    bound_entities: tuple[str, ...],
    entity_names: tuple[str, ...] = (),
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> int | None:
    """The exact total of a requirement, else ``None`` (I1, I3).

    With ``fields`` it is the model's checked ``reading`` (a total of single things) and no word
    of ``text`` is read. Otherwise ``bound_entities`` are the recorded texts of the ledger
    entities the COUNT item is bound to and the counted noun phrase must be one of them (I3).
    """

    if fields:
        claim = reading_claim(reading) if _counted_bound(text, bound_entities, reading) else None
        return claim.low if claim is not None and claim.kind is ClaimKind.EXACT else None
    return exact_count_total(text, bound_entities, entity_names)


def change_of(
    text: str,
    bound_entities: tuple[str, ...],
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> int | None:
    """The signed change: the checked reading's with ``fields``, else the grammar's.

    With ``fields`` the change counts the reading's noun quote (``counted_quotes``), which must
    occur in ``text``; ``bound_entities`` are then read only for a reading with no noun quote.
    """

    if fields:
        return reading_change(reading) if _counted_bound(text, bound_entities, reading) else None
    return application_change(text, bound_entities)


def target_read(
    text: str, target: str, *, fields: bool = False, reading: FieldCountReading | None = None
) -> bool:
    """Whether ``text`` states a change or total of ``target`` (the grammar, or the reading)."""

    if fields:
        return _counted_bound(text, (target,), reading) and (
            reading_change(reading) is not None or reading_claim(reading) is not None
        )
    return reads_target(text, target)


def attested_match(
    text: str,
    observation: CountObservation | None,
    bound_entities: tuple[str, ...],
    entity_names: tuple[str, ...] = (),
    *,
    fields: bool = False,
    reading: FieldCountReading | None = None,
) -> bool:
    """The F4 input: the image shows the exact total the application read from ``text`` (I1).

    The bound and the number come from the closed decision-278 grammar
    (``attested_total``), never from the reply: "fewer than 2 apples", "not two apples" or
    "höchstens 2 Äpfel" have no total and never attest, whatever the reply says; nor does
    a count of any noun other than a bound entity ("2 apples removed", I3). The reply can
    only refuse: it must also be a typed exact reading of that number with a match.
    """

    total = attested_total(text, bound_entities, entity_names, fields=fields, reading=reading)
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

    The change is the application's reading of ``text`` (``application_change``, or the checked
    ``reading`` with ``fields``), or for a merged removal's member the plan's summed
    ``merged_change`` (decision 306a); the record must be a typed relative reading of it whose
    candidate count is the SOURCE count plus it. The reply can only refuse.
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
    "COMPARABLE_BOUNDS",
    "EDIT_FORMS",
    "GENERATION_FORMS",
    "NO_NUMBER",
    "UNKNOWN_COUNT",
    "CountBound",
    "CountDirection",
    "CountObservation",
    "NumeralReading",
    "application_change",
    "application_count",
    "attested_change",
    "attested_match",
    "attested_total",
    "change_of",
    "claim_agrees",
    "compare_count",
    "compare_observation",
    "contradicts_claim",
    "count_check_status",
    "cross_check_attests",
    "digits_contradict",
    "effective_change",
    "expected_total",
    "is_typed",
    "noun_without_numeral",
    "observe_count",
    "read_numerals",
    "reading_agrees",
    "reading_change",
    "reading_claim",
    "reads_target",
    "target_read",
    "text_numerals",
]
