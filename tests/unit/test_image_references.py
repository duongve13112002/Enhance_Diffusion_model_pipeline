"""T-LANG-MODEL-FIRST B2: the machine checks of a model-stated image number and reader 2.

The texts are data in several languages; the code under test reads none of their words (digits by
Unicode value, one-occurrence offsets). Labelled doubles: a stated number is a hand-written value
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
    EnhancerImageReference,
    image_reader_questions,
    image_reference_problem,
    image_references_problem,
    run_image_reader,
)
from image_correction.language_fields import _digits_problem, _unique_span
from image_correction.requirement_runtime import image_reader_judge
from tests.unit.test_language_fields_image_carrier import _ledger_with
from tests.unit.test_language_fields_runtime import invocation

JUDGE_ON = ImageReaderSettings(mode="judge", role="audit", timeout_seconds=4.5, max_calls=1)
JUDGE_OFF = ImageReaderSettings(mode="off", role="audit", timeout_seconds=4.5, max_calls=1)


def check(text: str, index: int, quote: str, *, attached: int = 3) -> str | None:
    return image_reference_problem(
        text, index, quote, attached_images=attached, max_quote_characters=64
    )


# (rewrite, index, quote): the quote is one occurrence and its digits read as the index.
VALID = [
    ("A red cat sitting like in image 2 by a lamp", 2, "image 2"),
    ("Kırmızı kedi 2. resimdeki gibi oturuyor", 2, "2. resimdeki"),  # noqa: RUF001
    ("Một con mèo như trong ảnh 3 bên đèn", 3, "ảnh 3"),
    ("机器人坐在图2旁边", 2, "图2"),
    ("Eine Katze wie auf Bild 1 neben einer Lampe", 1, "Bild 1"),
    # fullwidth and Arabic-Indic digits are digits by Unicode value
    ("a cat like image ２ here", 2, "image ２"),  # noqa: RUF001
    ("قطة مثل الصورة ٣ هنا", 3, "الصورة ٣"),
    # a word numeral has no digits to check: the model's claim, left to reader 2
    ("a cat like the second image", 2, "the second image"),
    ("ảnh thứ hai bên đèn", 2, "ảnh thứ hai"),
    # a mixed-script sentence
    ("A cat, như trong 图 2 here", 2, "图 2"),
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
        ("a cat like image 2", 3, "image 2", 3, "image_reference_digits_mismatch"),
        ("a cat like image 4", 4, "image 4", 3, "image_reference_index_unbound"),
        ("a cat like image 2", 2, "image 2", 0, "image_reference_index_unbound"),
        ("a cat like image 2", 2, " image 2", 3, "image_reference_quote_blank_or_padded"),
        ("a cat like image 2", 2, "", 3, "image_reference_quote_blank_or_padded"),
        ("a cat like image 2 3", 2, "2 3", 3, "image_reference_digits_unreadable"),
        ("a cat like image 22", 2, "image 22", 3, "image_reference_digits_mismatch"),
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
def test_property_a_passing_check_means_one_located_quote_digits_equal_and_index_attached(
    number: int, stated: int, attached: int, head: str, tail: str
) -> None:
    quote = f"{head} {number}".strip()
    text = f"x {quote} {tail}".strip()
    problem = check(text, stated, quote, attached=attached)
    if problem is None:
        assert _unique_span(text, quote) not in (None, "ambiguous")
        assert _digits_problem(quote, [stated]) == (None, True)
        assert 1 <= stated <= attached
    if stated == number and 1 <= number <= attached:
        assert problem is None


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
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "verdicts": [
                    {
                        "keyword_id": item["keyword_id"],
                        "verdict": self.verdicts.get(item["requirement_id"], self.default),
                        "reason": "r",
                    }
                    for item in payload["keywords"]
                ],
            }
        )
        return NegationJudgeReply(
            content=content, sha256=hashlib.sha256(content.encode()).hexdigest(), model="judge"
        )


def ledger_two() -> Any:
    return _ledger_with([(10, 20), (30, 40)], [(12, 18, 2), (32, 38, 5)])


def request_text() -> str:
    return invocation().original_prompt.raw_content


def test_the_questions_carry_the_checked_number_and_the_requirements_own_excerpt() -> None:
    questions, numbers = image_reader_questions(ledger_two())
    assert numbers == {"item-0": 2, "item-1": 5}
    assert [question.text for question in questions] == ["image number 2", "image number 5"]
    for question, requirement in zip(questions, ledger_two().requirements, strict=True):
        assert question.excerpts == (requirement.source.excerpt,)


def test_an_affirmed_answer_confirms_and_one_call_is_made_with_the_profile_timeout() -> None:
    reader = Reader()
    reading = run_image_reader(
        reader, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert reading.confirmed == {"item-0": 2, "item-1": 5}
    assert (reading.unconfirmed, reading.calls, reading.failure) == ((), 1, None)
    assert len(reader.calls) == 1 and reader.calls[0]["timeout"] == 4.5


@pytest.mark.parametrize("verdict", ["negated", "unknown"])
def test_only_an_affirmed_number_is_confirmed(verdict: str) -> None:
    reading = run_image_reader(
        Reader({"item-1": verdict}),
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
    )
    assert reading.confirmed == {"item-0": 2}
    assert reading.unconfirmed == ("item-1",)


def test_off_asks_nothing_and_confirms_nothing() -> None:
    reader = Reader()
    reading = run_image_reader(
        reader, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_OFF
    )
    assert (reading.confirmed, reading.calls, reader.calls) == ({}, 0, [])
    assert reading.unconfirmed == ("item-0", "item-1")


def test_a_missing_judge_a_failed_call_and_a_wrong_request_confirm_nothing() -> None:
    absent = run_image_reader(
        None, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert (absent.confirmed, absent.failure, absent.calls) == ({}, "reader_unavailable", 0)

    def broken(**_: Any) -> NegationJudgeReply:
        raise RuntimeError("transport")

    failed = run_image_reader(
        broken, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert (failed.confirmed, failed.failure, failed.calls) == ({}, "vlm_failed", 1)
    other = Reader()
    wrong = run_image_reader(
        other, ledger=ledger_two(), request_text="another request", settings=JUDGE_ON
    )
    assert (wrong.confirmed, wrong.failure, other.calls) == ({}, "request_binding_mismatch", [])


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
    ("failures", "max_calls", "confirmed", "calls"),
    [(0, 1, 2, 1), (1, 1, 0, 1), (1, 2, 2, 2), (5, 3, 0, 3), (2, 3, 2, 3)],
)
def test_a_failed_call_is_retried_only_up_to_the_profiles_call_cap(
    failures: int, max_calls: int, confirmed: int, calls: int
) -> None:
    settings = ImageReaderSettings(
        mode="judge", role="audit", timeout_seconds=1.0, max_calls=max_calls
    )
    flaky = Flaky(failures)
    reading = run_image_reader(
        flaky, ledger=ledger_two(), request_text=request_text(), settings=settings
    )
    assert (len(reading.confirmed), reading.calls, flaky.calls) == (confirmed, calls, calls)


def test_nothing_stated_asks_nothing() -> None:
    reader = Reader()
    bare = _ledger_with([(10, 20)], [])
    reading = run_image_reader(reader, ledger=bare, request_text=request_text(), settings=JUDGE_ON)
    assert (reading.confirmed, reading.unconfirmed, reading.calls, reader.calls) == ({}, (), 0, [])


# ---- the role selects the transport -----------------------------------------------------------


def contexts(provider: str = "local") -> dict[str, Any]:
    return {"audit": (provider, lambda: None)}


def test_the_judge_of_a_wired_role_is_built_and_off_builds_none() -> None:
    assert image_reader_judge(JUDGE_OFF, stage_clients=contexts()) is None
    assert callable(image_reader_judge(JUDGE_ON, stage_clients=contexts()))


def test_an_unwired_role_or_a_cloud_provider_is_refused_not_substituted() -> None:
    other = ImageReaderSettings(mode="judge", role="planner", timeout_seconds=1.0, max_calls=1)
    with pytest.raises(ValueError, match="has no wired client"):
        image_reader_judge(other, stage_clients=contexts())
    for provider in ("claude", "gemini"):
        with pytest.raises(ValueError, match="only a local judge transport"):
            image_reader_judge(JUDGE_ON, stage_clients=contexts(provider))
