"""Execute model-declared placement counts; bind quoted evidence by exact NFC only."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

# Protocol-bound: integer and quote fields of the bounded placement reply.
COUNT_VALUE_MAX: Final = 999
MAX_COUNT_SPAN_CHARACTERS: Final = 256
EDIT_COUNT_VERDICT_REQUIRED: Final = "planner_edit_count_verdict_required"


@dataclass(frozen=True, slots=True)
class AuditCountAuthority:
    """In-process grant for the exact plan assembled with verified count evidence."""

    job_id: str
    ledger_sha256: str
    plan_sha256: str
    reader_model_id: str
    reader_reply_sha256: str
    reader_request_sha256: str


@dataclass(frozen=True, slots=True)
class PromptCountVerdict:
    """In-process evidence from an independent configured reader of the original prompt.

    The application binds the reader's evidence to raw offsets and target IDs. A planner
    reply, historical ledger, and image-count receipt cannot deserialize this capability.
    """

    prompt_sha256: str
    target_ids: tuple[str, ...]
    basis: str
    unit: str
    value: int
    value_high: int | None
    quantity_span: tuple[int, int]
    noun_span: tuple[int, int]

    def matches(
        self,
        *,
        prompt_sha256: str,
        target_ids: tuple[str, ...],
        basis: str,
        value: int,
        owner: tuple[int, int],
    ) -> bool:
        start, end = owner
        return (
            self.prompt_sha256 == prompt_sha256
            and bool(target_ids)
            and self.target_ids == target_ids
            and self.basis == basis
            and self.unit == "single"
            and type(self.value) is int
            and self.value == value
            and self.value_high is None
            and all(start <= a < b <= end for a, b in (self.quantity_span, self.noun_span))
            and (
                self.quantity_span[1] <= self.noun_span[0]
                or self.noun_span[1] <= self.quantity_span[0]
            )
        )


class CountForm(StrEnum):
    DELTA = "delta"
    TOTAL = "total"
    ORDINAL = "ordinal"
    UNQUANTIFIED = "unquantified"


@dataclass(frozen=True, slots=True)
class CountReading:
    """The configured model's count form, integer and verbatim source evidence."""

    form: CountForm
    value: int
    span: str


def reading_supported(reading: CountReading, original_prompt: str) -> bool:
    """Validate the structured reading and its quote, without rereading quantity."""

    return (
        isinstance(reading.form, CountForm)
        and type(reading.value) is int
        and 1 <= reading.value <= COUNT_VALUE_MAX
        and 0 < len(reading.span) <= MAX_COUNT_SPAN_CHARACTERS
        and bool(reading.span.strip())
        and all(
            character in "\t\n\r" or unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
            for character in reading.span
        )
        and unicodedata.normalize("NFC", reading.span)
        in unicodedata.normalize("NFC", original_prompt)
    )


def count_above_bound(reading: CountReading) -> bool:
    """Whether the model integer exceeds the reply's protocol bound."""

    return type(reading.value) is int and reading.value > COUNT_VALUE_MAX


def prompt_numerals_covered(readings: Iterable[CountReading], original_prompt: str) -> bool:
    """Legacy API: every supplied model reading must have valid bound evidence.

    The name is retained for placement callers; prompt numeral characters have no authority.
    """

    return all(reading_supported(reading, original_prompt) for reading in readings)


@dataclass(frozen=True, slots=True)
class AddCount:
    """How many objects one kind adds, or why it adds none.

    ``outcome`` is ``add`` with ``count >= 1``; ``nothing`` when the image already shows
    the requested instance (decision 282e); ``review`` when the reading and the image
    disagree so no count can be trusted.
    """

    outcome: Literal["add", "nothing", "review"]
    count: int = 0


def objects_to_add(reading: CountReading, visible: int) -> AddCount:
    """Decisions 281d/281e/282e: delta adds N; total tops up; ordinal adds one at most."""

    if type(visible) is not int or visible < 0:
        return AddCount("review")
    value = reading.value
    if reading.form in {CountForm.DELTA, CountForm.UNQUANTIFIED}:
        return AddCount("add", value)
    if reading.form is CountForm.TOTAL:
        missing = value - visible
        return AddCount("add", missing) if missing >= 1 else AddCount("review")
    if visible == value - 1:
        return AddCount("add", 1)
    if visible >= value:
        return AddCount("nothing")
    return AddCount("review")
