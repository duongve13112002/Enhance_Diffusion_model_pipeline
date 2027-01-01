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
* Reader 2 is ``run_image_reader``: one closed question per attached image number (does the request
  refer to image number k?), asked once over the whole request text through the existing judge and
  the profile's ``language_fields.image_reader`` (its role selects the model and provider; this
  module names neither). It does not start from reader 1's numbers, so a number reader 1 missed is
  still asked about. The two sets are compared (``S1`` reader 1, ``S2`` the numbers answered
  ``affirmed``): equal sets with no ``unknown`` stand; any difference, any ``unknown``, a failed
  call or a missing reader goes to review, never to a pass.

The index is never guessed: absence, a failed check or a disagreement gives no number. The module
is never imported by ``config.py`` (evidence hash scopes).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
)
from image_correction.config import ImageReaderSettings
from image_correction.language_fields import (
    _digits_problem,
    _quote_shape_problem,
    _unique_span,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.verification_contracts import VerificationRelation

# Protocol-bound: the object text a judge question carries; the number is the only variable part.
_QUESTION_TEXT: Final = "image number {index}"
# Protocol-bound: the wire id of the question about one attached image number.
_QUESTION_ID: Final = "image-{index}"
# Protocol-bound: the field path of the one text reader 2 is asked about.
USER_REQUEST_PATH: Final = "user.request"
# Protocol-bound closed reason: a stated number that names no attached image.
IMAGE_INDEX_UNBOUND: Final = "image_reference_index_unbound"
# Protocol-bound closed review reasons of reader 2 (``ImageReading.review``).
IMAGE_READER_UNAVAILABLE: Final = "image_reader_unavailable"
IMAGE_READER_FAILED: Final = "image_reader_failed"
IMAGE_READER_UNKNOWN: Final = "image_reader_unknown"
IMAGE_READER_MISMATCH: Final = "image_reader_mismatch"
IMAGE_READER_DEADLINE: Final = "image_reader_deadline"
_READER_REVIEWS: Final = frozenset(
    {
        IMAGE_READER_UNAVAILABLE,
        IMAGE_READER_FAILED,
        IMAGE_READER_UNKNOWN,
        IMAGE_READER_MISMATCH,
        IMAGE_READER_DEADLINE,
    }
)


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
    """Reader 2's outcome for one request: both number sets and whether the numbers stand.

    ``stated`` is reader 1's set (the planner's checked image numbers), ``confirmed`` reader 2's
    (the numbers it answered ``affirmed``), ``unknown`` the numbers it could not tell. ``review``
    is ``None`` when the numbers stand, else a closed reason; ``failure`` is the judge's closed
    failure code when no reply was usable. Numbers only: no request text is kept.
    """

    stated: tuple[int, ...]
    confirmed: tuple[int, ...]
    unknown: tuple[int, ...]
    calls: int
    failure: str | None
    review: str | None


class ImageReaderIdentity(BaseModel):
    """Who reader 2 was: the evidence of ``reader_judges.reader_identity_record``.

    ``same_model`` is always visible (decision 528: the profile may allow the planner's own model).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    provider_id: StrictStr
    model_id: StrictStr
    relation: VerificationRelation
    same_model: StrictBool
    require_different_model: StrictBool

    @model_validator(mode="after")
    def same_model_follows_the_relation(self) -> ImageReaderIdentity:
        if self.same_model != (self.relation == "same_model"):
            raise ValueError("image reader same_model differs from its relation")
        return self


class ImageReadingEvidence(BaseModel):
    """What reader 2 decided for one request, bound into the review bundle and the job record.

    Numbers and closed codes only: no request text, no quote. A stored run can show why it stopped
    (``review``, one closed reason) or passed (``review`` absent: the two sets agree, or nothing
    was asked because no image was attached). ``reader`` is ``None`` when no reader existed.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    version: Literal["image-reading-v1"] = "image-reading-v1"
    attached_images: StrictInt = Field(ge=0)
    stated: tuple[StrictInt, ...]
    confirmed: tuple[StrictInt, ...]
    unknown: tuple[StrictInt, ...]
    calls: StrictInt = Field(ge=0)
    failure: StrictStr | None
    review: StrictStr | None
    reader: ImageReaderIdentity | None

    @model_validator(mode="after")
    def the_outcome_follows_from_the_sets(self) -> ImageReadingEvidence:
        review = self.review
        if review is not None and review not in _READER_REVIEWS:
            raise ValueError("image reading review reason is unknown")
        if (review == IMAGE_READER_UNKNOWN) != bool(self.unknown):
            raise ValueError("image reading unknown numbers differ from its review reason")
        if review == IMAGE_READER_MISMATCH and (
            self.confirmed == self.stated or self.unknown or self.calls < 1
        ):
            raise ValueError("image reading mismatch needs two different sets from a made call")
        if review is None and self.calls > 0 and (self.unknown or self.confirmed != self.stated):
            raise ValueError("image reading passes only when both readers agree")
        if self.calls > 0 and self.reader is None:
            raise ValueError("image reading made a call without a reader identity")
        return self


def image_reading_evidence(
    reading: ImageReading, *, attached_images: int, reader: Mapping[str, Any] | None
) -> ImageReadingEvidence:
    """The evidence record of one reading (``reader``: ``reader_identity_record`` or ``None``)."""

    return ImageReadingEvidence(
        attached_images=attached_images,
        stated=reading.stated,
        confirmed=reading.confirmed,
        unknown=reading.unknown,
        calls=reading.calls,
        failure=reading.failure,
        review=reading.review,
        reader=(
            None
            if reader is None
            else ImageReaderIdentity(
                provider_id=reader["provider_id"],
                model_id=reader["model_id"],
                relation=reader["relation"],
                same_model=reader["same_model"],
                require_different_model=reader["require_different_model"],
            )
        ),
    )


def ledger_stated_numbers(ledger: RequirementLedger) -> tuple[int, ...]:
    """Reader 1's set: the sorted distinct, machine-checked image numbers the planner stated.

    Every checked item counts, bound to a requirement or not (an unbound number is still a number
    the request names). No record (``language_fields`` off) states none.
    """

    record = ledger.language_fields
    if record is None:
        return ()
    return tuple(
        sorted({item.image_index.index for item in record.items if item.image_index is not None})
    )


def image_reader_questions(attached_images: int) -> tuple[NegationQuestion, ...]:
    """One closed question per attached image number (1-based), with no excerpt: the judge reads
    the whole request text and answers for each number, whatever reader 1 stated."""

    return tuple(
        NegationQuestion(_QUESTION_ID.format(index=index), _QUESTION_TEXT.format(index=index), ())
        for index in range(1, attached_images + 1)
    )


def run_image_reader(
    judge: NegationJudgeCallable | None,
    *,
    ledger: RequirementLedger,
    request_text: str,
    settings: ImageReaderSettings,
    attached_images: int,
    owner_run_id: str | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    remaining_seconds: Callable[[], float] | None = None,
    reader_identity: Mapping[str, Any] | None = None,
    reference_roster: tuple[str, ...] | None = None,
    max_envelope_bytes: int | None = None,
    mode: Literal["generate", "edit"] = "edit",
) -> ImageReading:
    """Read user text with the same whole-text/per-index contract as model text.

    ``mode`` is the job's own flow; a lane with per-flow grants admits the call under it.

    Zero attachments still require the presence question. Missing identity, real roster or
    envelope configuration refuses; no image digest or model identity is invented from a count.
    The user's reader allowance is separate from the model-text allowance. A failed batch is
    final, so a retry cannot turn incomplete evidence into authority.
    """
    from image_correction.model_text_contract import UserTextField
    from image_correction.model_text_reader import (
        ModelTextReader,
        ModelTextReadingError,
        bound_model_text_job,
    )
    from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD, ReaderIdentity

    stated = ledger_stated_numbers(ledger)
    if settings.mode == "off":
        return ImageReading(stated, (), (), 0, None, None)
    if (
        judge is None
        or reader_identity is None
        or reference_roster is None
        or len(reference_roster) != attached_images
        or max_envelope_bytes is None
        or owner_run_id is None
        or remaining_seconds is None
    ):
        return ImageReading(stated, (), (), 0, None, IMAGE_READER_UNAVAILABLE)
    if any(
        not isinstance(reader_identity.get(key), str) or not reader_identity[key]
        for key in ("provider_id", "model_id")
    ):
        return ImageReading(stated, (), (), 0, None, IMAGE_READER_UNAVAILABLE)
    if hashlib.sha256(request_text.encode("utf-8")).hexdigest() != ledger.original_prompt_sha256:
        return ImageReading(stated, (), (), 0, "request_binding_mismatch", IMAGE_READER_FAILED)
    identity = ReaderIdentity(str(reader_identity["provider_id"]), str(reader_identity["model_id"]))
    configured = ModelTextReader(settings, identity, judge, max_envelope_bytes)
    with bound_model_text_job(
        request_id=f"{owner_run_id}:user-image-reader",
        request_sha256=ledger.original_prompt_sha256,
        allow_cloud=READER_REQUEST_ALLOW_CLOUD.get() is True,
        cancelled=cancelled,
        remaining_seconds=remaining_seconds,
        replay=False,
        mode=mode,
    ) as session:
        try:
            receipt = configured.read(
                (UserTextField(USER_REQUEST_PATH, request_text, stated),), reference_roster
            )
        except ModelTextReadingError as error:
            review = (
                IMAGE_READER_DEADLINE
                if error.code == "model_text_reader_deadline"
                else IMAGE_READER_UNKNOWN
                if error.unknown
                else IMAGE_READER_MISMATCH
                if error.code == "model_text_reader_mismatch"
                else IMAGE_READER_FAILED
            )
            failure = (
                None
                if review in {IMAGE_READER_MISMATCH, IMAGE_READER_UNKNOWN}
                else "vlm_failed"
                if error.code == "model_text_reader_failed"
                else error.code
            )
            return ImageReading(
                stated, error.confirmed, error.unknown, session.spent, failure, review
            )
        confirmed = tuple(
            item.index
            for item in receipt.fields[0].indexes
            if item.verdict in {"affirmed", "negated"}
        )
        return ImageReading(stated, confirmed, (), session.spent, None, None)


__all__ = [
    "IMAGE_INDEX_UNBOUND",
    "IMAGE_READER_DEADLINE",
    "IMAGE_READER_FAILED",
    "IMAGE_READER_MISMATCH",
    "IMAGE_READER_UNAVAILABLE",
    "IMAGE_READER_UNKNOWN",
    "EnhancerImageReference",
    "ImageReaderIdentity",
    "ImageReading",
    "ImageReadingEvidence",
    "image_reader_questions",
    "image_reading_evidence",
    "image_reference_problem",
    "image_references_problem",
    "ledger_stated_numbers",
    "run_image_reader",
]
