# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""T-LANG-MODEL-FIRST B2: the machine checks of a model-stated image number and reader 2.

The texts are data in several languages; code binds exact NFC quotes and validates image IDs.
Labelled doubles: a stated number is a hand-written value
standing for what a model said, and the judge is a scripted double; no model is called.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import ImageReaderSettings
from image_correction.image_references import (
    IMAGE_READER_DEADLINE,
    IMAGE_READER_FAILED,
    IMAGE_READER_MISMATCH,
    IMAGE_READER_UNAVAILABLE,
    IMAGE_READER_UNKNOWN,
    EnhancerImageReference,
    ImageReadingEvidence,
    image_reader_questions,
    image_reading_evidence,
    image_reference_problem,
    image_references_problem,
    ledger_stated_numbers,
    run_image_reader,
)
from image_correction.language_fields import _digits_problem, _unique_span
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from tests.support.model_text import labelled_image_answers
from tests.unit.test_language_fields_image_carrier import _ledger_with
from tests.unit.test_language_fields_runtime import invocation

JUDGE_ON = ImageReaderSettings(
    mode="judge",
    provider_id="local",
    role="audit",
    require_different_model=False,
    timeout_seconds=4.5,
    max_calls=1,
    max_unbound_rereads=1,
)
JUDGE_OFF = ImageReaderSettings(
    mode="off",
    provider_id="local",
    role="audit",
    require_different_model=False,
    timeout_seconds=4.5,
    max_calls=1,
    max_unbound_rereads=1,
)


def check(text: str, index: int, quote: str, *, attached: int = 3) -> str | None:
    return image_reference_problem(
        text, index, quote, attached_images=attached, max_quote_characters=64
    )


# (rewrite, index, quote): the quote is one occurrence and its digits read as the index.
VALID = [
    ("A red cat sitting like in image 2 by a lamp", 2, "image 2"),
    ("Kırmızı kedi 2. resimdeki gibi oturuyor", 2, "2. resimdeki"),
    ("Một con mèo như trong ảnh 3 bên đèn", 3, "ảnh 3"),
    ("机器人坐在图2旁边", 2, "图2"),
    ("Eine Katze wie auf Bild 1 neben einer Lampe", 1, "Bild 1"),
    # fullwidth and Arabic-Indic digits are digits by Unicode value
    ("a cat like image ２ here", 2, "image ２"),
    ("قطة مثل الصورة ٣ هنا", 3, "الصورة ٣"),
    # Word and digit spellings both remain the model's claim, checked by reader 2.
    ("a cat like the second image", 2, "the second image"),
    ("ảnh thứ hai bên đèn", 2, "ảnh thứ hai"),
    # a mixed-script sentence
    ("A cat, như trong 图 2 here", 2, "图 2"),
    ("a cat like image 2", 3, "image 2"),
    ("a cat like image 2", 2, " image 2"),
    ("a cat like image 2 3", 2, "2 3"),
    ("a cat like image 22", 2, "image 22"),
]


@pytest.mark.parametrize(("text", "index", "quote"), VALID)
def test_a_stated_number_with_a_located_quote_passes_in_any_language(
    text: str, index: int, quote: str
) -> None:
    assert check(text, index, quote) is None


@pytest.mark.parametrize(
    ("text", "index", "quote", "attached", "reason"),
    [
        ("a cat like image 2", 2, "image 9", 3, "image_reference_quote_not_in_text"),
        ("image 2 and image 2", 2, "image 2", 3, "image_reference_quote_ambiguous"),
        ("a cat like image 4", 4, "image 4", 3, "image_reference_index_unbound"),
        ("a cat like image 2", 2, "image 2", 0, "image_reference_index_unbound"),
        ("a cat like image 2", 2, "", 3, "image_reference_quote_blank_or_padded"),
    ],
)
def test_a_failed_machine_check_gives_its_closed_reason(
    text: str, index: int, quote: str, attached: int, reason: str
) -> None:
    assert check(text, index, quote, attached=attached) == reason


def test_the_quote_bound_is_the_callers_value() -> None:
    text = "a cat like image 2"
    assert (
        image_reference_problem(text, 2, "image 2", attached_images=3, max_quote_characters=7)
        is None
    )
    assert (
        image_reference_problem(text, 2, "image 2", attached_images=3, max_quote_characters=6)
        == "image_reference_quote_too_long"
    )


def test_the_reference_model_refuses_a_zero_or_bool_index_and_extra_keys() -> None:
    assert EnhancerImageReference(index=2, quote="image 2").index == 2
    for bad in (
        {"index": 0, "quote": "x"},
        {"index": True, "quote": "x"},
        {"index": 1.5, "quote": "x"},
    ):
        with pytest.raises(ValidationError):
            EnhancerImageReference.model_validate(bad)
    with pytest.raises(ValidationError):
        EnhancerImageReference.model_validate({"index": 1, "quote": "x", "extra": 1})


def test_the_first_failing_reference_decides_and_an_empty_list_is_clean() -> None:
    text = "like image 1 and image 2 here"
    refs = (
        EnhancerImageReference(index=1, quote="image 1"),
        EnhancerImageReference(index=2, quote="image 7"),
    )
    assert (
        image_references_problem(text, refs, attached_images=2, max_quote_characters=64)
        == "image_reference_quote_not_in_text"
    )
    assert image_references_problem(text, (), attached_images=2, max_quote_characters=64) is None


@given(
    number=st.integers(min_value=0, max_value=40),
    stated=st.integers(min_value=-2, max_value=40),
    attached=st.integers(min_value=0, max_value=12),
    head=st.sampled_from(["image", "resim", "图", "ảnh", "Bild", "изображение", ""]),
    tail=st.sampled_from(["here", "orada", "旁边", "bên đèn", ""]),
)
def test_property_model_index_needs_a_unique_quote_and_attached_id_without_digit_parsing(
    number: int, stated: int, attached: int, head: str, tail: str
) -> None:
    quote = f"{head} {number}".strip()
    text = f"x {quote} {tail}".strip()
    problem = check(text, stated, quote, attached=attached)
    if problem is None:
        assert _unique_span(text, quote) not in (None, "ambiguous")
        assert _digits_problem(quote, [stated]) == (None, False)
        assert 1 <= stated <= attached
    assert (problem is None) is (1 <= stated <= attached)


# ---- reader 2 ---------------------------------------------------------------------------------


class Reader:
    """Labelled double of the judge: one scripted verdict per question id, in call order."""

    def __init__(
        self, verdicts: dict[str, str] | None = None, *, default: str = "affirmed"
    ) -> None:
        self.verdicts = verdicts or {}
        self.default = default
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *, user_text: str, timeout_seconds: float, **_: Any) -> NegationJudgeReply:
        payload = json.loads(user_text)
        self.calls.append({"payload": payload, "timeout": timeout_seconds})
        answers = {
            index: self.verdicts.get(f"image-{index}", self.default)
            for index in payload["fields"][0]["image_indexes"]
        }
        return labelled_image_answers(
            payload,
            affirmed=tuple(index for index, label in answers.items() if label == "affirmed"),
            unknown=tuple(index for index, label in answers.items() if label == "unknown"),
        )


def ledger_two() -> Any:
    return _ledger_with([(10, 20), (30, 40)], [(12, 18, 2), (32, 38, 5)])


def request_text() -> str:
    return invocation().original_prompt.raw_content


def ledger_for(text: str) -> Any:
    """A ledger of ``text`` with no model-stated image number (reader 1 stated nothing)."""

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    # Explicit synthetic reader-one declarations; no classification of the text.
    return ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "3",
                "coverage_complete": True,
                "requirements": [
                    {
                        "segment": item.index,
                        "kind": "entity",
                        "excerpt": item.text,
                        "atomic": True,
                    }
                    for item in planner_segments(envelope)
                ],
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="fixture_model",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )


def read(
    reader: Any, ledger: Any, text: str | None = None, *, attached: int = 3, **extra: Any
) -> Any:
    extra.setdefault("reader_identity", IDENTITY)
    extra.setdefault(
        "reference_roster",
        tuple(
            hashlib.sha256(f"owned-image-{index}".encode()).hexdigest() for index in range(attached)
        ),
    )
    extra.setdefault("max_envelope_bytes", 65536)
    extra.setdefault("owner_run_id", "reader-fixture")
    extra.setdefault("remaining_seconds", lambda: 10.0)
    return run_image_reader(
        reader,
        ledger=ledger,
        request_text=request_text() if text is None else text,
        settings=extra.pop("settings", JUDGE_ON),
        attached_images=attached,
        **extra,
    )


def test_one_closed_question_per_attached_number_with_no_excerpt_and_no_reader_one_input() -> None:
    questions = image_reader_questions(3)
    assert [question.requirement_id for question in questions] == ["image-1", "image-2", "image-3"]
    assert [question.text for question in questions] == [
        "image number 1",
        "image number 2",
        "image number 3",
    ]
    assert all(question.excerpts == () for question in questions)
    assert image_reader_questions(0) == ()


def test_reader_ones_set_is_every_checked_number_bound_to_a_requirement_or_not() -> None:
    assert ledger_stated_numbers(ledger_two()) == (2, 5)
    assert ledger_stated_numbers(_ledger_with([(10, 20)], [(30, 38, 4), (12, 18, 2)])) == (2, 4)
    assert ledger_stated_numbers(ledger_for("no image numbers here")) == ()


def test_equal_sets_stand_and_one_call_is_made_with_the_profile_timeout() -> None:
    reader = Reader({"image-1": "negated", "image-3": "negated", "image-4": "negated"})
    reading = read(reader, ledger_two(), attached=5, settings=JUDGE_ON)
    assert reading.stated == (2, 5) and reading.confirmed == (2, 5)
    assert reading.review is None and (reading.calls, reading.failure) == (1, None)
    assert len(reader.calls) == 1 and reader.calls[0]["timeout"] == 4.5
    assert reader.calls[0]["payload"]["fields"][0]["image_indexes"] == list(range(1, 6))


# A number reader 1 missed: any language, a number word or digits, a mixed-script sentence. The
# code under test reads none of these words; the scripted judge stands for the model's answer.
MISSED = [
    "Make the cat look like image 2",
    "Kırmızı kediyi 2. resimdeki gibi yap",
    "Làm con mèo giống ảnh thứ hai",
    "把猫画成图2的样子",
    "Lass die Katze wie auf Bild zwei aussehen",
    "قطة مثل الصورة ٢",
    "A cat, như trong 图 2 here",
]


@pytest.mark.parametrize("text", MISSED)
def test_a_number_reader_one_missed_goes_to_review(text: str) -> None:
    reader = Reader({"image-1": "negated", "image-3": "negated"})
    reading = read(reader, ledger_for(text), text)
    assert reading.stated == () and reading.confirmed == (2,)
    assert (reading.review, reading.calls) == (IMAGE_READER_MISMATCH, 1)
    assert len(reader.calls) == 1


def test_a_number_both_readers_missed_or_that_the_request_only_refuses_passes() -> None:
    reading = read(Reader(default="negated"), ledger_for("A plain cat"), "A plain cat")
    assert (reading.stated, reading.confirmed, reading.review) == ((), (), None)


def test_a_number_reader_one_stated_and_reader_two_did_not_affirm_goes_to_review() -> None:
    reading = read(Reader({"image-2": "negated"}), ledger_two(), attached=5)
    assert (reading.confirmed, reading.review) == ((1, 3, 4, 5), IMAGE_READER_MISMATCH)


def test_a_stated_number_beyond_the_attached_images_goes_to_review() -> None:
    reading = read(Reader(default="negated"), ledger_two(), attached=3)
    assert (reading.stated, reading.confirmed, reading.review) == (
        (2, 5),
        (),
        IMAGE_READER_FAILED,
    )


@pytest.mark.parametrize("stated_number", [True, False])
def test_any_unknown_goes_to_review_whether_or_not_reader_one_stated_it(
    stated_number: bool,
) -> None:
    ledger = ledger_two() if stated_number else ledger_for("A plain cat")
    text = None if stated_number else "A plain cat"
    reading = read(
        Reader({"image-2": "affirmed", "image-4": "unknown"}, default="negated"),
        ledger,
        text,
        attached=5,
    )
    assert reading.unknown == (4,) and reading.review == IMAGE_READER_UNKNOWN


def test_off_asks_nothing_and_zero_attachments_still_require_a_presence_reading() -> None:
    reader = Reader()
    off = read(reader, ledger_two(), settings=JUDGE_OFF)
    assert (off.confirmed, off.calls, off.review, reader.calls) == ((), 0, None, [])
    none = read(reader, ledger_for("A plain cat"), "A plain cat", attached=0)
    assert (none.confirmed, none.calls, none.review) == ((), 1, None)
    assert len(reader.calls) == 1


def test_a_missing_judge_a_failed_call_and_a_wrong_request_go_to_review() -> None:
    absent = read(None, ledger_two(), attached=5)
    assert (absent.confirmed, absent.calls, absent.review) == ((), 0, IMAGE_READER_UNAVAILABLE)

    def broken(**_: Any) -> NegationJudgeReply:
        raise RuntimeError("transport")

    failed = read(broken, ledger_two(), attached=5)
    assert (failed.confirmed, failed.failure, failed.calls) == ((), "vlm_failed", 1)
    assert failed.review == IMAGE_READER_FAILED
    other = Reader()
    wrong = read(other, ledger_two(), "another request")
    assert (wrong.failure, wrong.review, other.calls) == (
        "request_binding_mismatch",
        IMAGE_READER_FAILED,
        [],
    )


@pytest.mark.parametrize(
    ("remaining", "calls", "review"), [(2.0, 1, None), (0.0, 0, IMAGE_READER_DEADLINE)]
)
def test_the_call_is_bounded_by_the_smaller_of_the_profile_and_the_remaining_time(
    remaining: float, calls: int, review: str | None
) -> None:
    reader = Reader(
        {"image-1": "negated", "image-3": "negated", "image-4": "negated", "image-5": "affirmed"}
    )
    reading = read(reader, ledger_two(), attached=5, remaining_seconds=lambda: remaining)
    assert len(reader.calls) == calls and reading.review == review
    if calls:
        assert reader.calls[0]["timeout"] == remaining


IDENTITY = {
    "provider_id": "local",
    "model_id": "judge",
    "relation": "same_model",
    "same_model": True,
    "require_different_model": False,
}


def evidence_of(reading: Any, attached: int = 3, reader: Any = IDENTITY) -> Any:
    return image_reading_evidence(reading, attached_images=attached, reader=reader)


def test_the_evidence_is_numbers_and_closed_codes_only() -> None:
    reading = read(Reader({"image-1": "negated", "image-3": "negated"}), ledger_for("x"), "x")
    assert evidence_of(reading).model_dump(mode="json") == {
        "version": "image-reading-v1",
        "attached_images": 3,
        "stated": [],
        "confirmed": [2],
        "unknown": [],
        "calls": 1,
        "failure": None,
        "review": IMAGE_READER_MISMATCH,
        "reader": IDENTITY,
    }


def test_every_exit_of_the_reader_has_a_valid_evidence_record() -> None:
    exits = {
        "pass": read(Reader(default="negated"), ledger_for("x"), "x"),
        "mismatch": read(Reader({"image-2": "affirmed"}, default="negated"), ledger_for("x"), "x"),
        "unknown": read(Reader({"image-1": "unknown"}, default="negated"), ledger_for("x"), "x"),
        "unavailable": read(None, ledger_for("x"), "x"),
        "off": read(Reader(), ledger_for("x"), "x", settings=JUDGE_OFF),
        "no_image": read(Reader(default="negated"), ledger_for("x"), "x", attached=0),
        "deadline": read(Reader(), ledger_for("x"), "x", remaining_seconds=lambda: 0.0),
    }
    reasons = {name: evidence_of(item).review for name, item in exits.items()}
    assert reasons == {
        "pass": None,
        "mismatch": IMAGE_READER_MISMATCH,
        "unknown": IMAGE_READER_UNKNOWN,
        "unavailable": IMAGE_READER_UNAVAILABLE,
        "off": None,
        "no_image": None,
        "deadline": IMAGE_READER_DEADLINE,
    }
    # A reading that asked nothing needs no reader identity; one that asked must name it.
    assert evidence_of(exits["off"], reader=None).reader is None
    assert evidence_of(exits["pass"]).reader is not None


@pytest.mark.parametrize(
    "change",
    [
        {"review": "made_up_reason"},
        {"review": None, "confirmed": (1,)},
        {"review": IMAGE_READER_UNKNOWN, "unknown": ()},
        {"review": None, "unknown": (1,)},
        {"review": IMAGE_READER_MISMATCH, "confirmed": (), "stated": ()},
        {"reader": None},
    ],
)
def test_a_tampered_evidence_record_is_refused(change: dict[str, Any]) -> None:
    good = evidence_of(read(Reader(default="negated"), ledger_for("x"), "x")).model_dump()
    with pytest.raises(ValueError):
        ImageReadingEvidence(**{**good, **change})


def test_the_reader_identity_states_same_model_consistently() -> None:
    with pytest.raises(ValueError, match="same_model"):
        image_reading_evidence(
            read(Reader(default="negated"), ledger_for("x"), "x"),
            attached_images=3,
            reader={**IDENTITY, "same_model": False},
        )


class Flaky:
    """Labelled double: fails the first ``failures`` calls, then answers like ``Reader``."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0
        self.inner = Reader()

    def __call__(self, **kwargs: Any) -> NegationJudgeReply:
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("transport")
        return self.inner(**kwargs)


@pytest.mark.parametrize(
    ("failures", "max_calls", "stands", "calls"),
    [(0, 1, True, 1), (1, 1, False, 1), (1, 2, True, 2), (5, 3, False, 3), (2, 3, True, 3)],
)
def test_a_failed_call_is_retried_only_up_to_the_profiles_call_cap(
    failures: int, max_calls: int, stands: bool, calls: int
) -> None:
    settings = ImageReaderSettings(
        mode="judge",
        provider_id="local",
        role="audit",
        require_different_model=False,
        timeout_seconds=1.0,
        max_calls=max_calls,
        max_unbound_rereads=1,
    )
    flaky = Flaky(failures)
    flaky.inner = Reader({"image-1": "negated", "image-3": "negated"})
    reading = read(flaky, _ledger_with([(10, 20)], [(12, 18, 2)]), attached=3, settings=settings)
    assert (reading.review is None, reading.calls, flaky.calls) == (stands, calls, calls)
    assert reading.review in (None, IMAGE_READER_FAILED)
