# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""Per-item polarity admission of generation keywords (T-LANG-MODEL-FIRST G5e, PM decision 591).

Invariant: a requirement earns non-removal authority only from the planner ITEM that covers it,
never from its whole segment. It needs (1) at least one fully checked affirmative item overlapping
its source span, (2) no denied item overlapping it, (3) a listed planner identity and (4) the
judge's ``affirmed`` on that keyword. No word is read, so a segment that mixes a wanted and a
denied entity keeps the wanted one and withholds the denied one. Planner replies and the judge are
labelled doubles (``tests/support/generation_polarity.py``), never live evidence. Languages: en, vi,
zh, tr, ru and a mixed-script prompt, each in one clause and split by a comma.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keywords import (
    admitted,
    extract_generation_keywords,
    original_denied_texts,
    polarity_decisions,
    polarity_ok,
)
from image_correction.generation_retrieval import keyword_gate
from image_correction.language_fields import (
    AuthorityScope,
    ledger_requirement_decisions,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    FieldStatusName,
    LanguageFieldsRecord,
    LanguageItemRecord,
    LanguageShapeRecord,
    PolarityName,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from tests.support.generation_polarity import carry, with_fields
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings

# (kind, verbatim excerpt, polarity override or None).
Entry = tuple[str, str, str | None]
ATOMIC_LIMIT = 64


def _ledger(
    text: str,
    entries: Sequence[Entry],
    *,
    negation_quotes: dict[int, str] | None = None,
    scopes: dict[int, tuple[int | str, list[int]]] | None = None,
    inventories: dict[int, tuple[str, ...]] | None = None,
) -> tuple[PromptEnvelope, RequirementLedger]:
    """A labelled planner double: an explicit payload with model-stated polarity, bound by the
    real ledger code; a typed ENTITY may be stated negative (the model's reading, not a word).
    ``scopes`` maps a NEGATIVE item index to its declared (negative_target, participant item
    indexes) and projects the payload to v4; without it the payload is the legacy v3 shape."""

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = planner_segments(envelope)
    requirements: list[dict[str, Any]] = []
    for kind, excerpt, polarity in entries:
        segment = next(item.index for item in segments if excerpt in item.text)
        entry: dict[str, Any] = {"segment": segment, "kind": kind, "excerpt": excerpt}
        if polarity is not None:
            entry["polarity"] = polarity
        requirements.append(entry)
    for index, (target, participants) in (scopes or {}).items():
        requirements[index].update(negative_target=target, depends_on=participants)
    body: dict[str, Any] = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": with_fields(requirements, negation_quotes=negation_quotes),
    }
    response = current_planner_reply(body) if scopes is not None else body
    if inventories is not None:
        for index, row in enumerate(response["requirements"]):
            old = row.pop("negation_quote", None)
            quotes = inventories.get(index, () if old is None else (old,))
            row["negation_evidence"] = {
                "complete": True,
                "count": len(quotes),
                "quotes": list(quotes),
            }
    payload = RequirementPlannerPayload.model_validate(response)
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        order_verdicts=None,
    )
    return envelope, carry(ledger, payload, envelope)


def _decided(envelope: PromptEnvelope, ledger: RequirementLedger) -> dict[str, tuple[bool, str]]:
    """Excerpt text -> (admitted by polarity, requirement kind value)."""

    decisions = polarity_decisions(ledger, envelope, PLANNER)
    return {
        item.text: (polarity_ok(decisions.get(item.id)), item.kind.value)
        for item in ledger.requirements
    }


def _requested(envelope: PromptEnvelope, ledger: RequirementLedger) -> list[str]:
    extraction = extract_generation_keywords(
        ledger,
        original=envelope,
        planner_settings=PLANNER,
        gate=keyword_gate(retrieval_settings()),
        max_keywords=8,
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    return [by_id[item.requirement_id] for item in extraction.candidates]


# (language, one-clause prompt, comma prompt, wanted entity, denied entity text, bystander).
# The denied entity is a typed ENTITY the model states negative; the wanted and the bystander are
# affirmative entities of the same segment.
MIXED = [
    (
        "en",
        "A girl in ao dai no hat a lamp",
        "A girl in ao dai, no hat, a lamp",
        "A girl in ao dai",
        "no hat",
        "a lamp",
    ),
    (
        "vi",
        "Cô gái mặc áo dài không mũ cái đèn",
        "Cô gái mặc áo dài, không mũ, cái đèn",
        "Cô gái mặc áo dài",
        "không mũ",
        "cái đèn",
    ),
    ("zh", "黑猫没有狗灯", "黑猫，没有狗，灯", "黑猫", "没有狗", "灯"),
    (
        "tr",
        "Sarı bir köpek kedi yok lamba",
        "Sarı bir köpek, kedi yok, lamba",
        "Sarı bir köpek",
        "kedi yok",
        "lamba",
    ),
    (
        "ru",
        "Рыжая собака без кошки лампа",
        "Рыжая собака, без кошки, лампа",
        "Рыжая собака",
        "без кошки",
        "лампа",
    ),
    ("mixed", "A cat 没有 собака lamp", "A cat, 没有 собака, lamp", "A cat", "没有 собака", "lamp"),
]


@pytest.mark.parametrize("comma", [False, True], ids=["one_clause", "comma"])
@pytest.mark.parametrize(("language", "clause", "commas", "wanted", "denied", "bystander"), MIXED)
def test_a_mixed_segment_keeps_wanted_and_bystander_and_withholds_the_denied_entity(
    language: str, clause: str, commas: str, wanted: str, denied: str, bystander: str, comma: bool
) -> None:
    text = commas if comma else clause
    envelope, ledger = _ledger(
        text,
        [("entity", wanted, None), ("entity", denied, "negative"), ("entity", bystander, None)],
        negation_quotes={1: denied},
    )
    decided = _decided(envelope, ledger)
    assert decided[wanted][0] and decided[bystander][0], (language, decided)
    assert not decided[denied][0], (language, decided)
    assert denied in (
        original_denied_texts(ledger, original=envelope, planner_settings=PLANNER) or ()
    ), language
    requested = _requested(envelope, ledger)
    assert denied not in requested, (language, requested)
    if language != "mixed":  # a mixed-script query stays unsupported by the surface gate
        assert wanted in requested and bystander in requested, (language, requested)


@pytest.mark.parametrize("comma", [False, True], ids=["one_clause", "comma"])
def test_a_typed_negative_beside_an_affirmative_entity_in_one_segment_keeps_the_entity(
    comma: bool,
) -> None:
    # The PM's example: "a girl in ao dai, no hat" as one segment keeps the ao dai reference.
    text = "A girl in ao dai, no hat" if comma else "A girl in ao dai no hat"
    envelope, ledger = _ledger(
        text,
        [("entity", "A girl in ao dai", None), ("negative", "no hat", None)],
        negation_quotes={1: "no hat"},
        scopes={1: ("predicate", [0])},
    )
    decided = _decided(envelope, ledger)
    assert decided["A girl in ao dai"][0] and not decided["no hat"][0]
    assert _requested(envelope, ledger) == ["A girl in ao dai"]
    denied = original_denied_texts(ledger, original=envelope, planner_settings=PLANNER)
    assert denied is not None and "no hat" in denied and "A girl in ao dai" not in denied


def test_an_item_the_model_left_unlocated_denies_its_whole_segment() -> None:
    # Fail closed: an item with no span could deny any requirement of its segment.
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)]
    )
    record = ledger.language_fields
    assert record is not None
    blind = record.items[0].model_copy(update={"start": None, "end": None})
    carried = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": (blind, *record.items[1:])})}
    )
    decisions = polarity_decisions(carried, envelope, PLANNER)
    assert decisions and not any(polarity_ok(item) for item in decisions.values())


def test_a_record_minted_without_spans_grants_no_per_item_authority() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)]
    )
    record = ledger.language_fields
    assert record is not None
    legacy = tuple(
        item.model_copy(update={"polarity": None, "start": None, "end": None})
        for item in record.items
    )
    carried = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": legacy})}
    )
    assert not any(
        polarity_ok(item) for item in polarity_decisions(carried, envelope, PLANNER).values()
    )
    assert _requested(envelope, carried) == []


def test_a_refused_item_over_an_entity_denies_it_but_not_its_neighbour() -> None:
    envelope, ledger = _ledger(
        "A cat, a lamp",
        [("entity", "A cat", None), ("entity", "a lamp", "mixed")],
    )
    decided = _decided(envelope, ledger)
    assert decided["A cat"][0] and not decided["a lamp"][0]


def test_an_affirmative_item_that_carries_a_reason_is_not_affirmative_enough() -> None:
    # Fail closed on a hand-edited or stored record: an "ok" item that still lists a reason code.
    envelope, ledger = _ledger(
        "A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)]
    )
    record = ledger.language_fields
    assert record is not None
    flagged = record.items[0].model_copy(update={"reasons": ("quote_ambiguous",)})
    items = (flagged, *record.items[1:])
    carried = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": items})}
    )
    decided = _decided(envelope, carried)
    assert not decided["A cat"][0] and decided["a lamp"][0]


def test_overlapping_item_does_not_change_model_affirmative_entity() -> None:
    envelope, ledger = _ledger(
        "A cat on a mat, no hat",
        [("entity", "A cat on a mat", None), ("negative", "no hat", None)],
        negation_quotes={1: "no hat"},
        scopes={1: ("predicate", [0])},
    )
    # Forged overlap cannot replace that entity's own model reading.
    record = ledger.language_fields
    assert record is not None
    item = record.items[1].model_copy(update={"start": 0})
    stretched = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": (record.items[0], item)})}
    )
    decided = _decided(envelope, stretched)
    assert decided["A cat on a mat"][0]
    # Planner v4 (decision 789, contracts/REQUIREMENT_PLANNER.md lines 46-48): a predicate target
    # still needed by an affirmative obligation requires review, so once the forged overlap breaks
    # the negative's own binding nothing is requested from the entity it scopes. Withholding is the
    # contract's fail-closed result; the pre-789 "an unproven item never withholds another" is gone.
    assert _requested(envelope, stretched) == []


def test_mode_off_or_no_record_admits_nothing_and_is_reported() -> None:
    envelope, ledger = _ledger(
        "A cat, no hat",
        [("entity", "A cat", None), ("negative", "no hat", None)],
        negation_quotes={1: "no hat"},
        scopes={1: ("predicate", [0])},
    )
    off = PLANNER.model_copy(
        update={"language_fields": PLANNER.language_fields.model_copy(update={"mode": "off"})}
    )
    assert not any(polarity_ok(d) for d in polarity_decisions(ledger, envelope, off).values())
    bare = ledger.model_copy(update={"language_fields": None})
    assert polarity_decisions(bare, envelope, PLANNER) == {}
    extraction = extract_generation_keywords(
        bare,
        original=envelope,
        planner_settings=PLANNER,
        gate=keyword_gate(retrieval_settings()),
        max_keywords=4,
    )
    assert extraction.candidates == ()
    assert extraction.failure == "negation_scope_unproven"


# Property: admission iff the item conditions and ``affirmed`` all hold (a hand-built record, no
# planner reply: the rule over its inputs).

_POLARITIES: st.SearchStrategy[PolarityName | None] = st.sampled_from(
    ["affirmative", "negative", "mixed", "unknown", None]
)
_STATUSES: st.SearchStrategy[FieldStatusName] = st.sampled_from(
    ["ok", "absent", "unknown", "mixed", "refused"]
)
_REASONS = st.sampled_from([(), ("item_not_located",)])
_VERDICTS = st.sampled_from(["affirmed", "negated", "unknown", None])


@st.composite
def _item(draw: st.DrawFn) -> LanguageItemRecord:
    located = draw(st.booleans())
    start = draw(st.integers(0, 12))
    return LanguageItemRecord(
        item=0,
        segment=0,
        status=draw(_STATUSES),
        reasons=draw(_REASONS),
        polarity=draw(_POLARITIES),
        start=start if located else None,
        end=start + draw(st.integers(1, 6)) if located else None,
    )


def _affirmative(item: LanguageItemRecord) -> bool:
    return item.status == "ok" and not item.reasons and item.polarity == "affirmative"


@given(st.lists(_item(), min_size=1, max_size=3), _VERDICTS, st.booleans())
def test_property_a_keyword_is_admitted_iff_the_item_conditions_and_affirmed_hold(
    drawn: list[LanguageItemRecord], verdict: str | None, listed: bool
) -> None:
    _, base = _ledger("A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)])
    record = base.language_fields
    assert record is not None
    items = tuple(item.model_copy(update={"item": index}) for index, item in enumerate(drawn))
    carried = base.model_copy(
        update={
            "language_fields": LanguageFieldsRecord(
                max_quote_characters=record.max_quote_characters,
                items=items,
                shapes=(LanguageShapeRecord(segment=0, shape="affirmative"),),
            )
        }
    )
    identity = (base.planner_attempts[0].provider_id, base.planner_attempts[0].model_id)
    target = carried.requirements[0]
    start, end = target.source.start, target.source.end
    assert start is not None and end is not None
    decisions = ledger_requirement_decisions(
        carried,
        mode="required",
        listed=[identity] if listed else [],
        requirement_segments={item.id: 0 for item in carried.requirements},
        verdicts={target.id: verdict} if verdict else None,
    )
    hits = [
        item
        for item in items
        if item.start is not None and item.end is not None and item.start < end and start < item.end
    ]
    unlocated = any(item.start is None for item in items)
    expected = (
        listed
        and bool(hits)
        and not unlocated
        and all(_affirmative(item) for item in hits)
        and verdict == "affirmed"
    )
    decision = decisions[target.id]
    assert admitted(decision, verdict) is expected
    assert polarity_ok(decision) is expected
    assert (decision.scope is AuthorityScope.NON_REMOVAL) is expected
