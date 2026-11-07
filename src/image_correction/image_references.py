"""Model-stated image numbers and their two readers (T-LANG-MODEL-FIRST, decision 589).

A prompt names an image in whatever words its language has ("image 2", "2. resimdeki", "ảnh thứ
hai"). The code owns no such words. A model states the number and the quote it read it from; the
code only checks structure, and a second, independently configured reader confirms.

* Reader 1 is the model's own statement: ``EnhancerImageReference`` (the enhancer's rewrite) or the
  planner item's ``image_index`` and ``image_index_quote`` (``language_fields``).
  ``image_reference_problem`` is its machine check: the quote occurs once in the text it was read
  from, any digits in it read as exactly the stated number, and the number names an attached image.
  A word numeral ("two", "hai") carries no digits to check: it is the model's claim and reader 2
  decides.
* Reader 2 is ``run_image_reader``: the existing judge call, asked once per request about every
  stated number, through the profile's ``language_fields.image_reader`` (its role selects the
  model and provider; this module names neither). A number is confirmed only on ``affirmed``; a
  failed, partial, ``unknown`` or ``negated`` answer confirms nothing and the caller reviews.

The index is never guessed: absence, a failed check or a disagreement gives no number. The module
is never imported by ``config.py`` (evidence hash scopes).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    run_negation_judgement,
)
from image_correction.config import ImageReaderSettings
from image_correction.language_fields import (
    _digits_problem,
    _quote_shape_problem,
    _unique_span,
    ledger_image_indexes,
)
from image_correction.requirement_ledger import RequirementLedger

# Protocol-bound: the object text a judge question carries; the number is the only variable part.
_QUESTION_TEXT: Final = "image number {index}"
# Protocol-bound closed reason: a stated number that names no attached image.
IMAGE_INDEX_UNBOUND: Final = "image_reference_index_unbound"


class EnhancerImageReference(BaseModel):
    """One image number the enhancer states its rewrite names, with the quote it read it from."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    index: StrictInt = Field(ge=1)
    quote: StrictStr


def image_reference_problem(
    text: str,
    index: int,
    quote: str,
    *,
    attached_images: int,
    max_quote_characters: int,
) -> str | None:
    """Why a stated ``(index, quote)`` of ``text`` fails the machine check, else ``None``.

    Structure only, no word list: the quote has a valid shape, occurs exactly once in ``text``
    (the text the model read), its digits (any script) read as exactly ``index``, and ``index``
    names one of the ``attached_images`` (1-based). Closed reason codes.
    """

    shape = _quote_shape_problem(quote, max_quote_characters)
    if shape is not None:
        return f"image_reference_{shape}"
    located = _unique_span(text, quote)
    if located is None:
        return "image_reference_quote_not_in_text"
    if located == "ambiguous":
        return "image_reference_quote_ambiguous"
    problem, _ = _digits_problem(quote, [index])
    if problem is not None:
        return f"image_reference_{problem}"
    if index < 1 or index > attached_images:
        return IMAGE_INDEX_UNBOUND
    return None


def image_references_problem(
    text: str,
    references: tuple[EnhancerImageReference, ...],
    *,
    attached_images: int,
    max_quote_characters: int,
) -> str | None:
    """The first machine-check failure over a list of stated references, else ``None``."""

    for reference in references:
        problem = image_reference_problem(
            text,
            reference.index,
            reference.quote,
            attached_images=attached_images,
            max_quote_characters=max_quote_characters,
        )
        if problem is not None:
            return problem
    return None


@dataclass(frozen=True, slots=True)
class ImageReading:
    """Reader 2's outcome: confirmed numbers by requirement id, and the ones it did not confirm."""

    confirmed: Mapping[str, int]
    unconfirmed: tuple[str, ...]
    calls: int
    failure: str | None


def image_reader_questions(
    ledger: RequirementLedger,
) -> tuple[tuple[NegationQuestion, ...], Mapping[str, int]]:
    """One judge question per requirement the model bound an image number to, and those numbers.

    The excerpt is the requirement's own source excerpt; the number comes only from the checked
    ledger record (``ledger_image_indexes``). A reviewer's removal is never asked: it grants no
    image.
    """

    stated = ledger_image_indexes(ledger)
    questions = tuple(
        NegationQuestion(
            item.id, _QUESTION_TEXT.format(index=stated[item.id]), (item.source.excerpt,)
        )
        for item in ledger.requirements
        if item.id in stated and item.kind is not RequirementKind.NEGATIVE
    )
    asked = {question.requirement_id: stated[question.requirement_id] for question in questions}
    return questions, asked


def run_image_reader(
    judge: NegationJudgeCallable | None,
    *,
    ledger: RequirementLedger,
    request_text: str,
    settings: ImageReaderSettings,
    owner_run_id: str | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> ImageReading:
    """Ask the configured reader once whether each stated image number is what the request says.

    ``off`` (or nothing stated) asks nothing and confirms nothing. One call answers every number;
    a call that failed (transport, timeout, an unbound or malformed reply) is tried again up to
    ``settings.max_calls`` calls in all, the profile's call cap. A missing judge, no valid reply or
    any answer other than ``affirmed`` leaves that number unconfirmed. Never raises for a model
    failure.
    """

    questions, numbers = image_reader_questions(ledger)
    if settings.mode == "off" or not questions:
        return ImageReading({}, tuple(numbers), 0, None if not numbers else "reader_off")
    if judge is None:
        return ImageReading({}, tuple(numbers), 0, "reader_unavailable")
    calls = 0
    for _ in range(settings.max_calls):
        run = run_negation_judgement(
            judge,
            questions=questions,
            request_text=request_text,
            ledger=ledger,
            timeout_seconds=settings.timeout_seconds,
            owner_run_id=owner_run_id or f"image-reader-{uuid.uuid4().hex}",
            cancelled=cancelled,
        )
        calls += run.calls
        verdicts = run.verdicts
        if verdicts is not None:
            confirmed = {
                requirement_id: number
                for requirement_id, number in numbers.items()
                if verdicts.get(requirement_id) == "affirmed"
            }
            unconfirmed = tuple(item for item in numbers if item not in confirmed)
            return ImageReading(confirmed, unconfirmed, calls, None)
        # Only a call that was made and failed may be tried again; a binding mismatch or a cancel
        # made no call and would fail the same way.
        if run.calls == 0:
            return ImageReading({}, tuple(numbers), calls, run.failure)
    return ImageReading({}, tuple(numbers), calls, run.failure)


__all__ = [
    "IMAGE_INDEX_UNBOUND",
    "EnhancerImageReference",
    "ImageReading",
    "image_reader_questions",
    "image_reference_problem",
    "image_references_problem",
    "run_image_reader",
]
