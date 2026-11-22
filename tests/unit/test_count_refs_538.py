"""An entity whose count the code cannot read still gets its references (decision 538, R-261).

Fail-closed allowlist: a main entity leaves retrieval only on a proven negation, a proven
removal or a proven zero count. An unreadable count (another language, "several") excludes
nothing, and every remaining exclusion or non-request keyword carries its reason into the job
record. Zero and negation spelled in words are caught by the planner typing and the cue
screening, never by a numeral list.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_keywords import (
    NegationQuestion,
    _exclusion,
    extract_reference_keywords,
)
from image_correction.generation_jobs import read_verified_bundle
from image_correction.generation_keyword_gate import KeywordGate
from image_correction.generation_keywords import extract_generation_keywords
from image_correction.generation_pipeline import _not_requested_of
from image_correction.generation_planning import (
    generation_prompt_envelope,
    is_trusted_generation_ledger,
)
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptEnvelope, PromptRole
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerRequirement,
    RequirementKind,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from tests.support.generation_polarity import required_planner, stated_ledger
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_pipeline_failures import dated, finished, retrieval_setup
from tests.unit.test_generation_retrieval import _keyword_set
from tests.unit.test_reviewed_ledger_simulation import _settings as planner_profile

Item = tuple[str, str, str, list[int] | None]

# Labelled planner authority: extraction requires the checked fields of its listed identity.
PLANNER = required_planner(planner_profile())
GATE = KeywordGate(
    max_characters=128,
)
PHO = "Một bát phở bò nóng có hành lá, thịt tái và chanh, đặt trên bàn gỗ ở quán vỉa hè."
# The gen-vn-02 ledger (scout report): kind, excerpt, change_kind, depends_on (item indexes).
PHO_ITEMS: list[Item] = [
    ("entity", "Một bát phở bò", "object_add", None),
    ("count", "Một bát", "count", [0]),
    ("attribute", "nóng", "attribute", [0]),
    ("entity", "hành lá", "object_add", None),
    ("relation", "có hành lá", "object_add", [0, 3]),
    ("entity", "thịt tái", "object_add", None),
    ("entity", "chanh", "object_add", None),
    ("relation", "và chanh", "object_add", [5, 6]),
    ("entity", "bàn gỗ", "object_add", None),
    ("attribute", "gỗ", "attribute", [8]),
    ("entity", "quán vỉa hè", "object_add", None),
    ("event", "đặt", "layout", [0]),
    ("relation", "trên bàn gỗ", "layout", [0, 8]),
    ("relation", "ở quán vỉa hè", "layout", [10]),
]


def _ledger(
    raw: str, items: Sequence[Item], *, negative_positions: Sequence[int] = ()
) -> tuple[PromptEnvelope, RequirementLedger]:
    envelope = generation_prompt_envelope("count-refs", PromptRole.ORIGINAL, raw)
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": 0,
                    "kind": kind,
                    "excerpt": excerpt,
                    "atomic": True,
                    "change_kind": change,
                    **(
                        {"depends_on": [] if deps is None else deps}
                        if kind not in {"entity", "global"}
                        else {}
                    ),
                }
                for kind, excerpt, change, deps in items
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        order_verdicts=None,
    )
    assert is_trusted_generation_ledger(ledger)
    negative_ids = tuple(
        next(
            requirement.id
            for requirement in ledger.requirements
            if requirement.kind.value == items[position][0]
            and requirement.source.excerpt == items[position][1]
        )
        for position in negative_positions
    )
    return envelope, stated_ledger(ledger, negative_ids=negative_ids)


def _generation(
    raw: str,
    items: Sequence[Item],
    *,
    max_keywords: int = 8,
    negative_positions: Sequence[int] = (),
) -> Any:
    envelope, ledger = _ledger(raw, items, negative_positions=negative_positions)
    return ledger, extract_generation_keywords(
        ledger,
        original=envelope,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=max_keywords,
    )


def _requested(result: Any) -> list[str]:
    return [item.query for item in result.candidates if item.status == "request"]


def _reasons(result: Any) -> list[str]:
    return [item.reason for item in result.excluded]


def test_gen_vn_02_requests_the_entity_whose_count_is_vietnamese() -> None:
    ledger, result = _generation(PHO, PHO_ITEMS)
    assert result.failure is None
    assert _reasons(result) == []
    assert _requested(result)[0] == "Một bát phở bò nóng"
    assert _requested(result)[1:] == ["hành lá", "thịt tái", "chanh", "bàn gỗ", "quán vỉa hè"]
    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    assert count.text == "Một bát"


def test_the_profile_keyword_limit_leaves_the_rest_visible() -> None:
    _, result = _generation(PHO, PHO_ITEMS, max_keywords=4)
    assert _requested(result) == ["Một bát phở bò nóng", "hành lá", "thịt tái", "chanh"]
    assert [item.status for item in result.candidates][4:] == ["keyword_limit_exceeded"] * 2


@pytest.mark.parametrize(
    ("raw", "items", "gone", "kept", "negative_position"),
    [
        (
            "Một bát phở bò, không có bát sứ.",
            [
                ("entity", "Một bát phở bò", "object_add", None),
                ("count", "Một bát", "count", [0]),
                ("entity", "bát sứ", "object_add", None),
                ("negative", "không có bát sứ", "object_remove", [2]),
            ],
            "bát sứ",
            "Một bát phở bò",
            2,
        ),
        (
            "A bowl of pho, no cats.",
            [
                ("entity", "A bowl of pho", "object_add", None),
                ("entity", "cats", "object_add", None),
                ("negative", "no cats", "object_remove", [1]),
            ],
            "cats",
            "A bowl of pho",
            1,
        ),
    ],
)
def test_a_negated_entity_is_excluded_and_its_neighbour_is_not(
    raw: str, items: list[Item], gone: str, kept: str, negative_position: int
) -> None:
    _, result = _generation(raw, items, negative_positions=(negative_position,))
    assert _requested(result) == [kept]
    assert _reasons(result) == ["negated"]
    assert gone not in _requested(result)


@pytest.mark.parametrize("zero", ["0", "00", chr(0xFF10), "0.0"])
def test_zero_prose_without_a_model_total_does_not_exclude_the_entity(zero: str) -> None:
    raw = f"A bowl of pho, {zero} cats."
    _, result = _generation(
        raw,
        [
            ("entity", "A bowl of pho", "object_add", None),
            ("entity", "cats", "object_add", None),
            ("count", f"{zero} cats", "count", [1]),
        ],
    )
    # The zero cue shares the segment, so the clause screen may cap the neighbour (recorded);
    # the zero entity itself is never requested and says why.
    assert "cats" in _requested(result)
    assert "count_zero" not in _reasons(result)


def _entity_and_count(text: str) -> tuple[LedgerRequirement, list[LedgerRequirement]]:
    _, ledger = _ledger(PHO, PHO_ITEMS)
    entity = next(
        item
        for item in ledger.requirements
        if item.kind is RequirementKind.ENTITY and item.text == "Một bát phở bò"
    )
    return entity, [
        item.model_copy(update={"text": text}) if item.kind is RequirementKind.COUNT else item
        for item in ledger.requirements
    ]


def _exclusion_of(text: str) -> str | None:
    entity, requirements = _entity_and_count(text)
    return _exclusion(entity, requirements, negative=frozenset(), removed=set(), readings={})


@pytest.mark.parametrize(
    ("basis", "value", "expected"),
    [("total", 0, "count_zero"), ("total", 1, None), ("delta", 0, None)],
)
def test_only_a_carried_total_of_zero_excludes(
    basis: str, value: int, expected: str | None
) -> None:
    entity, requirements = _entity_and_count("Một bát")
    count = next(item for item in requirements if item.kind is RequirementKind.COUNT)
    reading = CountReading(basis, value, None, "single", False)
    assert (
        _exclusion(
            entity,
            requirements,
            negative=frozenset(),
            removed=set(),
            readings={count.id: reading},
        )
        == expected
    )


# Test-only digit families: the code point of the zero digit of each script (0 to 9 follow).
ZERO_DIGIT = {
    "latin": 0x30,
    "fullwidth": 0xFF10,
    "arabic_indic": 0x660,
    "devanagari": 0x966,
    "bengali": 0x9E6,
    "thai": 0xE50,
}
DIGITS = {
    name: "".join(chr(zero + value) for value in range(10)) for name, zero in ZERO_DIGIT.items()
}
# Test-only count phrases with no decimal digit, in several languages.
UNREADABLE = [
    "Một bát",
    "Một",
    "Une tasse",
    "Zwei Katzen",
    "Dos gatos",
    "三匹",
    "ثلاثة قطط",
    "तीन बिल्लियाँ",
    "สองตัว",
    "Два кота",
    "Several cats",
    "a few",
]


def _glyphs(*codes: int) -> str:
    return "".join(chr(code) for code in codes)


# Test-only: Han "zero", an ordinary character inside words such as "part" and "snack".
HAN_ZERO = chr(0x96F6)
# Test-only: the reviewer's F1 strings, each holding a non-``Nd`` zero or a second number.
THREE_PARTS = _glyphs(0x4E09, 0x4E2A, 0x96F6, 0x4EF6)
A_BAG_OF_SNACKS = _glyphs(0x4E00, 0x5305, 0x96F6, 0x98DF)


@pytest.mark.parametrize(
    "text",
    # Zero in Arabic-Indic, Devanagari, fullwidth and Thai digits (code points, not glyphs).
    [
        "0",
        "00",
        "0.0",
        "0 cats",
        "0 0",
        "0% cola",
        *(chr(code) for code in (0x660, 0x966, 0xFF10, 0xE50)),
        _glyphs(0x660, 0x66B, 0x660),
    ],
)
def test_zero_prose_without_model_evidence_excludes_nothing(text: str) -> None:
    assert _exclusion_of(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "1",
        "10",
        "2.0",
        "0.5",
        "0,5",
        "0.5 0",
        _glyphs(0x660, 0x66B, 0x665),
        _glyphs(0x660, 0x66C, 0x665),
        chr(0x663),
        chr(0xBD),
        HAN_ZERO,
        chr(0x3007),
        chr(0x2160),
        chr(0x2460),
        THREE_PARTS,
        A_BAG_OF_SNACKS,
        "3 cats and 0 dogs",
        "2 cans of 0% cola",
        "1 0 cats",
        "Một bát",
        "Several",
        "",
        "không có",
        "zero",
    ],
)
def test_anything_that_is_not_a_zero_number_is_not_one(text: str) -> None:
    assert _exclusion_of(text) is None


@pytest.mark.parametrize(
    "text",
    [THREE_PARTS, A_BAG_OF_SNACKS, "3 cats and 0 dogs", "2 cans of 0% cola", "1 0 cats", "0.5"],
)
def test_a_count_with_a_non_zero_number_or_a_zero_inside_a_word_excludes_nothing(
    text: str,
) -> None:
    assert _exclusion_of(text) is None


@pytest.mark.parametrize("text", UNREADABLE)
def test_an_unreadable_count_excludes_nothing(text: str) -> None:
    assert _exclusion_of(text) is None


MIXED_FAMILIES = ["latin", "fullwidth", "arabic_indic", "devanagari", "thai"]
# Test-only words that hold Han zero inside an ordinary word (part, snack) next to the others.
ZERO_IN_WORDS = [THREE_PARTS, A_BAG_OF_SNACKS, f"{HAN_ZERO}{HAN_ZERO}"]
_number = st.builds(
    lambda family, digits: "".join(DIGITS[family][value] for value in digits),
    st.sampled_from(MIXED_FAMILIES),
    st.lists(st.integers(min_value=0, max_value=9), min_size=1, max_size=3),
)
_word = st.sampled_from([*UNREADABLE, *ZERO_IN_WORDS])


@given(
    text=st.text(),
    value=st.integers(min_value=0, max_value=100),
    basis=st.sampled_from(["total", "at_least", "at_most", "added"]),
)
def test_zero_exclusion_uses_only_model_basis_and_integer(
    text: str, value: int, basis: str
) -> None:
    entity = SimpleNamespace(id="entity")
    count = SimpleNamespace(
        id="count", kind=RequirementKind.COUNT, depends_on=("entity",), text=text
    )
    result = _exclusion(
        entity,
        (count,),
        negative=frozenset(),
        removed=set(),
        readings={"count": CountReading(basis, value, None, "single", False)},
    )
    assert result == ("count_zero" if basis == "total" and value == 0 else None)


@given(words=st.lists(st.sampled_from(UNREADABLE), min_size=1, max_size=3))
def test_property_a_count_made_of_words_alone_never_excludes(words: list[str]) -> None:
    assert _exclusion_of(" ".join(words)) is None


def test_the_edit_path_shares_the_rule_and_a_judge_admits_a_foreign_count() -> None:
    envelope, ledger = _ledger(PHO, PHO_ITEMS)

    def judge(questions: tuple[NegationQuestion, ...]) -> dict[str, str]:
        return {item.requirement_id: "affirmed" for item in questions}

    result = extract_reference_keywords(
        ledger,
        None,
        original=envelope,
        planner_settings=PLANNER,
        max_keywords=8,
        negation_judge=judge,
    )
    assert "count_unproven" not in _reasons(result)
    first = result.candidates[0]
    assert first.status == "request"
    assert first.query.casefold().startswith("một bát phở bò")


def test_the_edit_path_without_a_judge_records_the_cap_instead_of_silence() -> None:
    # With no independent second reader the entity stays capped, in every language.
    envelope, ledger = _ledger(PHO, PHO_ITEMS)
    ledger = ledger.model_copy(update={"language_fields": None, "planner_attempts": ()})
    result = extract_reference_keywords(
        ledger, None, original=envelope, planner_settings=PLANNER, max_keywords=8
    )
    assert result.candidates == ()
    assert result.failure == "negation_scope_unproven"


@pytest.mark.asyncio
async def test_a_job_record_names_the_negated_entity_it_did_not_request(tmp_path: Path) -> None:
    text = "entity:table, entity:zero dogs"
    table = next(item for item in _keyword_set(text).keywords if item.query == "table")
    refs = {table.requirement_id: [Ref("table-1", raw=0.9)]}
    settings_, stages, _ = retrieval_setup(refs, text=text)
    # This served planner double explicitly denies this fixture's second entity.
    from image_correction.generation_pipeline import PlanOutcome
    from tests.unit.test_generation_retrieval import _tags, build_generation_keyword_set

    original, typed = _tags(text)
    # The served reply types the denial as NEGATIVE over the same source span as its entity.
    denied = next(item for item in typed.requirements if item.text == "zero dogs")
    negative = denied.model_copy(update={"id": "negative-dogs", "kind": RequirementKind.NEGATIVE})
    served = stated_ledger(
        typed.model_copy(update={"requirements": (*typed.requirements, negative)}),
        negative_ids={denied.id, negative.id},
    )
    keywords = build_generation_keyword_set(
        served, original=original, planner_settings=PLANNER, settings=settings_.retrieval
    )
    stages.plan_override = PlanOutcome(served, keywords, "local", "planner-double-model")
    service, _, store = dated(tmp_path, settings_, stages)
    job = await finished(service)
    assert job.state.value in {"completed", "completed_unverified"}, job.reason_code
    retrieval = job.record["retrieval"]
    bundle = read_verified_bundle(store, job.job_id)
    assert retrieval["excluded"] == _not_requested_of(bundle)
    assert [row["reason"] for row in retrieval["excluded"]] == ["negated"]
    assert set(retrieval["excluded"][0]) == {"source", "ledger_requirement_id", "reason"}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_with_nothing_left_out_keeps_the_record_keys_it_had(tmp_path: Path) -> None:
    settings_, stages, _ = retrieval_setup()
    service, _, _ = dated(tmp_path, settings_, stages)
    job = await finished(service)
    assert "excluded" not in job.record["retrieval"]
    await service.aclose()


def _bundle(
    excluded: Sequence[tuple[str, str, str]], keywords: Sequence[tuple[str, str, str]]
) -> Any:
    # A labelled test double: only the attributes ``_not_requested_of`` reads.
    return SimpleNamespace(
        excluded=tuple(
            SimpleNamespace(source=source, ledger_requirement_id=ident, reason=reason)
            for source, ident, reason in excluded
        ),
        keywords=tuple(
            SimpleNamespace(source=source, ledger_requirement_id=ident, status=status)
            for source, ident, status in keywords
        ),
    )


def test_every_exclusion_and_non_request_keyword_carries_its_reason() -> None:
    rows = _not_requested_of(
        _bundle(
            [("original", "r1", "negated"), ("caller_enhanced", "r2", "duplicate_of_original")],
            [
                ("original", "r3", "request"),
                ("original", "r4", "query_unsupported"),
                ("original", "r5", "keyword_limit_exceeded"),
            ],
        )
    )
    assert rows == [
        {"source": "original", "ledger_requirement_id": "r1", "reason": "negated"},
        {
            "source": "caller_enhanced",
            "ledger_requirement_id": "r2",
            "reason": "duplicate_of_original",
        },
        {"source": "original", "ledger_requirement_id": "r4", "reason": "query_unsupported"},
        {
            "source": "original",
            "ledger_requirement_id": "r5",
            "reason": "keyword_limit_exceeded",
        },
    ]
    assert _not_requested_of(_bundle([], [("original", "r3", "request")])) == []
