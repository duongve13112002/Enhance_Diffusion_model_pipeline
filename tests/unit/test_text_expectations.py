"""T-E2d: the expected-text plan the coordinator stage (E2e) reads from the trusted ledger.

Fail-closed invariant under test: an expectation reaches ``verify_text`` only if its text is the
prompt's own bytes (a bound ledger span, or a request entry that is a verbatim prompt excerpt) on a
word boundary, its carrier kind and polarity are in the table, no pair of texts overlaps or
contradicts, and the profile's count and size limits hold. Anything else is ``problems`` (the
job's text result is ``unverified``), never ``none`` and never a pass. Pre-mortem items
(``.tmp/agy-work/pm-e2d/REVIEW.md``) are named in the tests; the decision-524 request attacks are
in the ``request`` tests. English, Vietnamese and Chinese; no keyword table anywhere.
"""

# Quote characters and decomposed letters are the test data here, not typos.

from __future__ import annotations

import itertools
import unicodedata
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeScope
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    CoverageVerdict,
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.text_check import ReaderReading, TextExpectation, judge_text
from image_correction.text_expectations import (
    PlannedExpectation,
    TextExpectationPlan,
    plan_text_expectations,
)
from tests.unit.test_text_binding import NO_ENTITY, TEXT, body, entry, env
from tests.unit.test_text_binding import ledger as trusted_ledger

LIMITS: dict[str, Any] = {"max_expected_texts": 8, "max_expected_text_characters": 200}
ABSENT_TAG: dict[str, Any] = {"requested_edit": True}


def plan(
    prompt: str,
    items: list[Any] | None = None,
    *,
    request: tuple[Any, ...] = (),
    **limits: Any,
) -> TextExpectationPlan:
    value = None if items is None else trusted_ledger(prompt, items)
    return plan_text_expectations(
        ledger=value, prompt=prompt, request_texts=request, **{**LIMITS, **limits}
    )


def kinds(result: TextExpectationPlan) -> list[tuple[str, str | None]]:
    return [(found.expectation.kind, found.expectation.text) for found in result.expectations]


def removal(excerpt: str, **extra: Any) -> Any:
    return entry(excerpt, "negative", TEXT, requested_edit=True, **extra, depends_on=NO_ENTITY)


def written(excerpt: str, **extra: Any) -> Any:
    return entry(excerpt, "identity", TEXT, **extra, depends_on=NO_ENTITY)


# --- derivation per language (decision 515: the old text is absent, the new one present) -------


@pytest.mark.parametrize(
    ("prompt", "old", "new"),
    [
        ('Change the sign from "OPEN" to "CLOSED"', "OPEN", "CLOSED"),
        ('Đổi chữ "MỞ CỬA" thành "ĐÓNG CỬA"', "MỞ CỬA", "ĐÓNG CỬA"),
        ("把招牌上的“营业中”改成“休息中”", "营业中", "休息中"),
    ],
)
def test_a_replacement_is_the_old_text_absent_and_the_new_text_present(
    prompt: str, old: str, new: str
) -> None:
    result = plan(prompt, [removal(old), written(new)])
    assert result.status == "expectations" and result.problems == ()
    assert kinds(result) == [("absent", old), ("present", new)]
    assert all(found.scope is ChangeScope.TARGET for found in result.expectations)
    assert all(
        found.provenance == "planner" and found.requirement_ids for found in result.expectations
    )
    assert result.planner == "trusted"
    # Pre-mortem 16: the direction is carried by the polarity, never swapped.
    assert result.texts == (TextExpectation("absent", old), TextExpectation("present", new))


def test_pre_mortem_14_a_pure_removal_has_an_absent_text_and_no_present_one() -> None:
    result = plan('Remove the text "SALE" from the shop window', [removal("SALE")])
    assert kinds(result) == [("absent", "SALE")]


def test_the_requirement_ids_are_the_ledger_ids_of_the_pieces() -> None:
    prompt = 'Băng rôn ghi "CHÚC MỪNG NĂM MỚI AN KHANG THỊNH VƯỢNG"'
    value = trusted_ledger(prompt, [written("CHÚC MỪNG NĂM MỚI"), written("AN KHANG THỊNH VƯỢNG")])
    result = plan_text_expectations(ledger=value, prompt=prompt, **LIMITS)
    (only,) = result.expectations
    assert only.expectation.text == "CHÚC MỪNG NĂM MỚI AN KHANG THỊNH VƯỢNG"
    assert set(only.requirement_ids) == {found.id for found in value.requirements}
    assert only.span == (prompt.index("CHÚC"), prompt.index("VƯỢNG") + len("VƯỢNG"))


@pytest.mark.parametrize(
    ("prompt", "pieces", "whole"),
    [
        (
            'Sign: "BUY NOW AND SAVE BIG TODAY"',
            ["BUY NOW AND SAVE", "BIG TODAY"],
            "BUY NOW AND SAVE BIG TODAY",
        ),
        ("标语写着“万事如意心想事成”", ["万事如意", "心想事成"], "万事如意心想事成"),
        (
            'Biển ghi "KHÔNG HÚT THUỐC, KHÔNG XẢ RÁC"',
            ["KHÔNG HÚT THUỐC", "KHÔNG XẢ RÁC"],
            "KHÔNG HÚT THUỐC, KHÔNG XẢ RÁC",
        ),
    ],
)
def test_the_pieces_of_a_long_text_become_one_expectation(
    prompt: str, pieces: list[str], whole: str
) -> None:
    result = plan(prompt, [written(piece) for piece in pieces])
    assert kinds(result) == [("present", whole)]


def test_the_expectation_is_the_prompt_slice_and_a_case_folded_quote_binds_nothing() -> None:
    prompt = "Sign says open sesame"
    result = plan(prompt, [written("open sesame")])
    assert kinds(result) == [("present", "open sesame")]
    # Decision 631: the quote is exact NFC text. The old case-insensitive match is gone, so a
    # differently cased quote is refused (the plan is unavailable, never none and never a pass).
    folded = plan(prompt, [written("OPEN SESAME")])
    assert folded.status == "planner_unavailable" and folded.planner == "untrusted"
    assert folded.expectations == ()


def test_inner_quotes_are_recorded_and_kept_literal() -> None:
    prompt = "He wore a shirt that said \"DON'T 'PANIC' NOW\""
    result = plan(prompt, [written("DON'T 'PANIC' NOW")])
    (only,) = result.expectations
    assert only.expectation.text == "DON'T 'PANIC' NOW" and only.inner_quotes == ("'",)


# --- statuses the stage must tell apart (pre-mortems 32, 33) ------------------------------------


def test_a_trusted_ledger_without_text_is_none_and_names_the_planner() -> None:
    result = plan("A red cup on a table", [entry("A red cup", "entity")])
    assert (result.status, result.expectations, result.problems, result.planner) == (
        "none",
        (),
        (),
        "trusted",
    )


def test_pre_mortem_32_a_missing_ledger_is_never_none() -> None:
    result = plan('A car with the word "TURBO"', None)
    assert result.status == "planner_unavailable" and result.planner == "absent"
    assert result.expectations == () and result.problems == ()


def test_an_untrusted_ledger_is_never_none_and_its_text_items_are_not_read() -> None:
    prompt = 'The sign says "OPEN NOW" above the door.'
    untrusted = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=env(prompt),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            # The model declares its reading incomplete, so the ledger is untrusted (A2).
            {
                **body([entry("The sign", "entity"), written("OPEN NOW")], prompt=prompt),
                "coverage_complete": False,
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )
    result = plan_text_expectations(ledger=untrusted, prompt=prompt, **LIMITS)
    assert result.status == "planner_unavailable" and result.planner == "untrusted"
    assert result.expectations == ()


# --- problems: each is unverified, never none and never a pass ----------------------------------


@pytest.mark.parametrize(
    ("prompt", "excerpt"),
    [
        ('Biển hiệu ghi "CÀ PHÊ SỮA ĐÁ"', "ICED MILK COFFEE"),
        ("牌子写着“禁止吸烟”", "NO SMOKING"),
        ("A vintage bakery shop", "NHÀ SÁCH"),
    ],
)
def test_pre_mortem_9_an_unbound_text_item_is_unavailable_never_none(
    prompt: str, excerpt: str
) -> None:
    # Measured (.tmp/c09b/measure_text_unbound.py): the reply is refused as a whole (needs_review,
    # binding_unbound), so the plan is unavailable instead of the old text_planner_unbound problem.
    result = plan(prompt, [entry(prompt.split()[0], "entity"), written(excerpt)])
    assert result.status == "planner_unavailable" and result.planner == "untrusted"
    assert result.expectations == () and result.problems == ()


@pytest.mark.parametrize("kind", ["entity", "attribute", "count", "relation", "event", "global"])
def test_pre_mortem_11_a_text_tag_on_another_kind_is_invalid(kind: str) -> None:
    prompt = "A blue wooden sign with text SALE"
    edges = {"depends_on": NO_ENTITY} if RequirementKind(kind) in _DEPENDENT_KINDS else {}
    result = plan(prompt, [entry("A blue wooden sign", kind, TEXT, **edges), written("SALE")])
    assert result.status == "problems" and "text_carrier_kind_invalid" in result.problems


def test_pre_mortem_6_a_quote_inside_a_longer_word_is_the_models_exact_quote() -> None:
    prompt = "A store with a REOPENED banner"
    value = trusted_ledger(prompt, [written("OPEN")])
    # Measured: the A2 binder and the plan take an exact, unique NFC quote as the model wrote it.
    # The whole-word veto (decisions 533, 535, ``on_unit_boundary``) was removed from the plan by
    # eba0ce82 ("exact NFC prompt excerpt"), so a cut inside "REOPENED" is the expectation
    # "OPEN", not a problem. The span check against a forged ledger stays (next test).
    result = plan_text_expectations(ledger=value, prompt=prompt, **LIMITS)
    assert result.status == "expectations" and result.problems == ()
    assert kinds(result) == [("present", "OPEN")]
    forced = value.model_copy(update={"coverage_verdict": CoverageVerdict.TRUSTED})
    assert plan_text_expectations(ledger=forced, prompt=prompt, **LIMITS).status == "expectations"


def test_a_trusted_ledger_with_a_carrier_cut_inside_a_word_is_a_span_problem() -> None:
    # Defence in depth (decision 535, review F1): the resolver never binds such a span any more,
    # so a hand-built trusted ledger is the only way to reach the ``on_unit_boundary`` check.
    prompt = "A store with a REOPENED banner"
    value = trusted_ledger(prompt, [written("REOPENED")])
    (carrier,) = value.requirements
    assert carrier.source.start is not None and carrier.source.end is not None
    cut = carrier.source.start + 2
    assert prompt[cut : carrier.source.end] == "OPENED"
    moved = carrier.source.model_copy(update={"start": cut, "excerpt": "OPENED"})
    forged = value.model_copy(
        update={"requirements": (carrier.model_copy(update={"source": moved}),)}
    )
    result = plan_text_expectations(ledger=forged, prompt=prompt, **LIMITS)
    assert result.status == "problems" and result.problems == ("text_carrier_span_invalid",)
    assert result.expectations == ()
    # the unmoved ledger is accepted, so the refusal is the cut and nothing else
    unmoved = plan(prompt, [written("REOPENED")])
    assert unmoved.status == "expectations" and unmoved.problems == ()


def test_pre_mortem_17_one_text_present_and_absent_is_a_conflict() -> None:
    prompt = 'Remove "SALE" from the door.\nThe window poster says "SALE".'
    result = plan(prompt, [removal("SALE", segment=0), written("SALE", segment=1)])
    assert result.status == "problems" and result.problems == ("text_expectation_conflict",)


def test_overlapping_texts_of_one_polarity_are_a_conflict() -> None:
    prompt = 'The sign says "OPEN NOW" today'
    result = plan(prompt, [written("OPEN NOW"), written("NOW")])
    assert result.status == "problems" and result.problems == ("text_expectation_conflict",)
    both_removed = plan(prompt, [removal("OPEN NOW"), removal("OPEN")])
    assert both_removed.problems == ("text_expectation_conflict",)


def test_distinct_literals_are_not_merged_or_rejected_by_substring() -> None:
    prompt = 'One sign says "OPEN" and the other "OPEN NOW"\nbeside it'
    result = plan(
        prompt, [written("OPEN NOW"), entry("beside it", "entity", segment=1)], request=("OPEN",)
    )
    assert result.problems == ()
    assert kinds(result) == [("present", "OPEN NOW"), ("present", "OPEN")]


def test_a_model_literal_keeps_its_exact_delimiter_characters() -> None:
    prompt = "招牌写着“营业中”"
    result = plan(prompt, [written("“营业中")])
    assert kinds(result) == [("present", "“营业中")]


def test_a_ledger_of_another_prompt_is_refused() -> None:
    value = trusted_ledger('Sign says "OPEN"', [written("OPEN")])
    result = plan_text_expectations(ledger=value, prompt='Sign says "CLOSED"', **LIMITS)
    assert result.status == "problems" and result.problems == ("text_prompt_mismatch",)


def test_the_first_problem_is_stable_and_all_are_listed_sorted() -> None:
    prompt = "A blue sign with text OPEN NOW"
    items = [entry("A blue sign", "entity", TEXT), written("OPEN NOW")]
    # A request text that is no prompt excerpt adds a second problem next to the kind problem.
    result = plan(prompt, items, request=("ZZZ",))
    assert result.problems == tuple(sorted(set(result.problems)))
    assert "text_carrier_kind_invalid" in result.problems and len(result.problems) == 2


# --- pre-mortem 13: replacement where the new text contains the old text ------------------------


@pytest.mark.parametrize(
    ("prompt", "old", "new"),
    [
        ('Change the sign from "OPEN" to "OPEN NOW"', "OPEN", "OPEN NOW"),
        ('Đổi chữ "MỞ CỬA" thành "MỞ CỬA SUỐT NGÀY"', "MỞ CỬA", "MỞ CỬA SUỐT NGÀY"),
        ("把“营业”改成“正在营业”", "营业", "正在营业"),
    ],
)
def test_pre_mortem_13_the_new_text_may_contain_the_old_one(
    prompt: str, old: str, new: str
) -> None:
    # Under exact-quote binding (decision 631) the old text also occurs inside the new one, so a
    # model cannot quote it uniquely: the reply is refused, never guessed (planner unavailable).
    refused = plan(prompt, [removal(old), written(new)])
    assert refused.status == "planner_unavailable" and refused.planner == "untrusted"
    assert refused.expectations == ()
    # The judge itself still tells the two apart, so a request-side plan keeps the guarantee.
    texts = (TextExpectation("absent", old), TextExpectation("present", new))
    for mode in ("lenient", "strict"):
        shown = judge_text(texts, [reading(new)], mode=mode, min_agreeing_readers=1)
        left = judge_text(texts, [reading(new, old)], mode=mode, min_agreeing_readers=1)
        assert shown.status == "matched" and left.status == "mismatch"


def test_pre_mortem_13_the_old_text_may_contain_the_new_one_too() -> None:
    prompt = 'Change the sign from "OPEN NOW" to "OPEN"'
    refused = plan(prompt, [removal("OPEN NOW"), written("OPEN")])
    # "OPEN" also occurs inside "OPEN NOW": no unique exact quote, so the reply is refused.
    assert refused.status == "planner_unavailable" and refused.planner == "untrusted"
    texts = (TextExpectation("absent", "OPEN NOW"), TextExpectation("present", "OPEN"))
    assert judge_text(texts, [reading("OPEN")], mode="lenient", min_agreeing_readers=1).verified


def reading(*lines: str) -> ReaderReading:
    return ReaderReading("r1", "0" * 64, tuple(lines), True, False, 0)


# --- decision 524: the request field ------------------------------------------------------------


def test_a_request_text_alone_is_checked_with_request_provenance() -> None:
    prompt = 'Biển hiệu ghi "MỞ CỬA"'
    result = plan(prompt, [entry("Biển hiệu", "entity")], request=("MỞ CỬA",))
    assert result.status == "expectations" and kinds(result) == [("present", "MỞ CỬA")]
    (only,) = result.expectations
    assert (only.provenance, only.requirement_ids, only.scope) == ("request", (), None)


def test_a_request_text_on_a_planner_bypassed_job_is_still_checked() -> None:
    result = plan('A car with the word "TURBO"', None, request=("TURBO",))
    assert result.status == "expectations" and result.planner == "absent"
    assert kinds(result) == [("present", "TURBO")]


def test_a_request_text_on_an_untrusted_ledger_is_checked_and_the_planner_is_named() -> None:
    prompt = 'The sign says "OPEN NOW" above the door.'
    untrusted = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=env(prompt),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            # The model declares its reading incomplete, so the ledger is untrusted (A2).
            {**body([entry("The sign", "entity")], prompt=prompt), "coverage_complete": False}
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )
    result = plan_text_expectations(
        ledger=untrusted, prompt=prompt, request_texts=("OPEN NOW",), **LIMITS
    )
    assert result.status == "expectations" and result.planner == "untrusted"


def test_equal_request_and_planner_texts_merge_and_say_both() -> None:
    prompt = 'The sign says "OPEN NOW" today'
    result = plan(prompt, [written("OPEN NOW")], request=("OPEN NOW",))
    (only,) = result.expectations
    assert only.provenance == "both" and only.requirement_ids and result.problems == ()


def test_compatible_request_and_planner_texts_are_all_required() -> None:
    prompt = 'The sign says "OPEN" and the poster says "SALE" today'
    result = plan(prompt, [written("OPEN")], request=("SALE",))
    assert kinds(result) == [("present", "OPEN"), ("present", "SALE")]
    assert [found.provenance for found in result.expectations] == ["planner", "request"]


def test_a_request_text_equal_to_a_planner_absent_text_is_a_conflict() -> None:
    prompt = 'Change the sign from "OPEN" to "CLOSED"'
    result = plan(prompt, [removal("OPEN"), written("CLOSED")], request=("OPEN",))
    assert result.status == "problems" and result.problems == ("text_expectation_conflict",)


def test_a_distinct_request_literal_is_preserved_even_when_it_is_a_substring() -> None:
    prompt = 'The sign says "OPEN NOW" and a tag says OPEN'
    result = plan(prompt, [written("OPEN NOW")], request=("OPEN",))
    assert result.problems == ()
    assert kinds(result) == [("present", "OPEN NOW"), ("present", "OPEN")]


def test_case_distinct_literals_remain_distinct_obligations() -> None:
    prompt = 'The sign says "open".\nA tag says OPEN.'
    result = plan(
        prompt,
        [written("open", segment=0), entry("tag", "entity", segment=1)],
        request=("OPEN",),
    )
    assert result.status == "expectations" and result.problems == ()
    assert kinds(result) == [("present", "open"), ("present", "OPEN")]
    assert [item.provenance for item in result.expectations] == ["planner", "request"]


def test_opposite_polarities_with_distinct_nfc_literals_are_not_conflated() -> None:
    prompt = 'Remove the word "open" from the door.\nThe window says "OPEN".'
    result = plan(
        prompt,
        [removal("open", segment=0), written("OPEN", segment=1)],
    )
    assert kinds(result) == [("absent", "open"), ("present", "OPEN")]
    swapped = plan(
        prompt,
        [removal("open", segment=0), entry("window", "entity", segment=1)],
        request=("OPEN",),
    )
    assert kinds(swapped) == [("absent", "open"), ("present", "OPEN")]


def test_a_request_text_may_contain_the_planner_absent_text_of_a_replacement() -> None:
    prompt = 'Remove "OPEN" from the door.\nThe window says "OPEN NOW".'
    result = plan(
        prompt,
        [removal("OPEN", segment=0), entry("window", "entity", segment=1)],
        request=("OPEN NOW",),
    )
    assert result.status == "expectations"
    assert kinds(result) == [("absent", "OPEN"), ("present", "OPEN NOW")]


@pytest.mark.parametrize(
    ("entry_text", "code"),
    [
        ("CLOSED", "text_invalid_expected"),
        ("MỞ CỬA!", "text_invalid_expected"),
        ("", "text_expected_empty"),
        ("   ", "text_invalid_expected"),
        ('""', "text_invalid_expected"),
        ("OPEN\u202e", "text_invalid_expected"),
        (5, "text_invalid_expected"),
        (None, "text_invalid_expected"),
        (b"OPEN", "text_invalid_expected"),
    ],
)
def test_a_request_text_must_be_a_verbatim_excerpt_of_the_prompt(
    entry_text: Any, code: str
) -> None:
    result = plan('Biển ghi "MỞ CỬA" và "OPEN"', None, request=(entry_text,))
    assert result.status == "problems" and result.problems == (code,)


def test_a_request_text_in_nfd_matches_a_prompt_in_nfc_and_is_kept_in_nfc() -> None:
    prompt = 'Biển ghi "PHỞ BÒ"'
    decomposed = unicodedata.normalize("NFD", "PHỞ BÒ")
    assert decomposed != "PHỞ BÒ"
    result = plan(prompt, None, request=(decomposed,))
    assert kinds(result) == [("present", "PHỞ BÒ")]
    nfd_prompt = unicodedata.normalize("NFD", prompt)
    assert kinds(plan(nfd_prompt, None, request=("PHỞ BÒ",))) == [("present", "PHỞ BÒ")]


def test_only_exact_nfc_duplicates_merge() -> None:
    result = plan('Sign says "OPEN"', None, request=("OPEN", "OPEN"))
    assert kinds(result) == [("present", "OPEN")]


# --- limits (pre-mortems 27, 28): fail closed, never truncate -----------------------------------


def test_pre_mortem_27_more_texts_than_the_limit_is_a_problem_not_a_cut() -> None:
    prompt = 'Signs say "OPEN", "SALE" and "EXIT"'
    items = [written("OPEN"), written("SALE"), written("EXIT")]
    over = plan(prompt, items, max_expected_texts=2)
    assert over.status == "problems" and over.problems == ("text_expectation_limit",)
    assert over.expectations == ()
    at_limit = plan(prompt, items, max_expected_texts=3)
    assert at_limit.status == "expectations" and len(at_limit.expectations) == 3
    assert plan(prompt, None, request=("OPEN", "SALE", "EXIT"), max_expected_texts=2).problems == (
        "text_expectation_limit",
    )


def test_pre_mortem_28_a_text_longer_than_the_limit_is_a_problem_not_a_cut() -> None:
    prompt = 'Biển ghi "CHÚC MỪNG NĂM MỚI AN KHANG THỊNH VƯỢNG"'
    pieces = [written("CHÚC MỪNG NĂM MỚI"), written("AN KHANG THỊNH VƯỢNG")]
    whole = "CHÚC MỪNG NĂM MỚI AN KHANG THỊNH VƯỢNG"
    assert plan(prompt, pieces, max_expected_text_characters=len(whole) - 1).problems == (
        "text_expectation_limit",
    )
    assert plan(prompt, pieces, max_expected_text_characters=len(whole)).status == "expectations"
    assert plan(prompt, None, request=(whole,), max_expected_text_characters=5).problems == (
        "text_expectation_limit",
    )


@pytest.mark.parametrize("bad", [0, -1, True, "5", 2.0, None])
def test_the_limits_are_positive_integers(bad: Any) -> None:
    with pytest.raises(ValueError, match="max_expected_texts"):
        plan("Sign says OPEN", None, max_expected_texts=bad)
    with pytest.raises(ValueError, match="max_expected_text_characters"):
        plan("Sign says OPEN", None, max_expected_text_characters=bad)


def test_the_limits_have_no_default() -> None:
    with pytest.raises(TypeError):
        plan_text_expectations(ledger=None, prompt="Sign says OPEN")  # type: ignore[call-arg]


# --- properties (decision 130) ------------------------------------------------------------------

WORDS = ["OPEN", "NOW", "SALE", "MỞ", "CỬA", "50", "ĐÓNG", "TODAY"]


@settings(max_examples=40, deadline=None)
@given(
    st.lists(st.sampled_from(WORDS), min_size=1, max_size=5, unique=True),
    st.randoms(use_true_random=False),
)
def test_property_the_plan_does_not_depend_on_the_order_of_the_reply(
    words: list[str], rng: Any
) -> None:
    prompt = 'Sign: "' + " ".join(words) + '" end'
    items = [written(word) for word in words]
    shuffled = list(items)
    rng.shuffle(shuffled)
    first = plan(prompt, items)
    second = plan(prompt, shuffled)
    assert kinds(first) == kinds(second) and first.problems == second.problems


@settings(max_examples=40, deadline=None)
@given(st.lists(st.sampled_from(WORDS), min_size=1, max_size=5, unique=True))
def test_property_an_accepted_plan_holds_prompt_substrings_and_no_overlap(words: list[str]) -> None:
    prompt = 'Sign: "' + " ".join(words) + '" end'
    result = plan(prompt, [written(word) for word in words])
    assert result.status == "expectations"
    spans: list[tuple[int, int]] = []
    for found in result.expectations:
        assert isinstance(found, PlannedExpectation) and found.span is not None
        assert prompt[found.span[0] : found.span[1]] == found.expectation.text
        spans.append(found.span)
    spans.sort()
    assert all(left[1] <= right[0] for left, right in itertools.pairwise(spans))


def test_the_ledger_helper_builds_trusted_ledgers() -> None:
    value: RequirementLedger = trusted_ledger("Sign says OPEN", [written("OPEN")])
    assert value.requirements
