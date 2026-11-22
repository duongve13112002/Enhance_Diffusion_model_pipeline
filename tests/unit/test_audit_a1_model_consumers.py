"""Labelled model readings exercise identity, variant and quote-binding consumers."""

import unicodedata
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_request_images import (
    LABEL_PLACE_IDENTITY_UNVERIFIED,
    place_label_document,
)
from image_correction.merged_vlm_contract import MergedReplyError, validate_intent_reading
from image_correction.references import ConceptKind, ReferenceConcept
from image_correction.variant_selection import VariantReading, select_variant, tag_key
from tests.unit.test_batch_e1b_units import record, settings


@pytest.mark.parametrize("character", ["\ue000", "\U000f0000", "\u0378"])
def test_catalogue_description_does_not_treat_assignment_as_a_control(character: str) -> None:
    description = f"Model-readable catalogue field {character}"
    concept = ReferenceConcept(
        concept_id="concept-1",
        version_id="concept-version-1",
        kind=ConceptKind.INSIGNIA,
        preferred_label="Fixture concept",
        description=description,
    )
    assert concept.description == description


def choose(
    reading: VariantReading | None,
    *,
    prompt: str = "Use a blue cup beside a red vase",
    tie_rule: str = "highest_ranked",
):
    return select_variant(
        [("r1", "red"), ("r2", "red"), ("b1", "blue")],
        prompt=prompt,
        reading=reading,
        tie_rule=tie_rule,
    )


def test_f1_a_model_entity_choice_beats_unrelated_variant_word_frequency() -> None:
    result = choose(VariantReading("blue cup", "selected", "blue", ()))
    assert result.chosen == "blue" and result.keep == {"b1"}


def test_missing_unknown_and_invalid_variant_readings_drop_and_cap() -> None:
    for reading in (
        None,
        VariantReading("blue cup", "unknown", None, ()),
        VariantReading("BLUE CUP", "selected", "blue", ()),
        VariantReading("blue cup", "selected", "BLUE", ()),
        VariantReading("blue cup", "selected", "blue", ("blue",)),
    ):
        decision = choose(reading)
        assert decision.ambiguous and not decision.keep


def test_only_explicit_unspecified_allows_configured_allocation_policy() -> None:
    reading = VariantReading("blue cup", "unspecified", None, ())
    assert choose(reading).chosen == "red"
    assert choose(replace(reading, excluded_tags=("red",))).chosen == "blue"
    assert choose(replace(reading, excluded_tags=("red", "blue"))).reason == "all_negated"
    tied = [("r", "red"), ("b", "blue")]
    for policy, expected in (("highest_ranked", "red"), ("drop_keyword", None)):
        decision = select_variant(
            tied, prompt="cup", reading=replace(reading, entity_quote="cup"), tie_rule=policy
        )
        assert decision.chosen == expected


@pytest.mark.parametrize("name", ["F-16", "iPhone 15", "東京タワー tower", "3OH!3"])
def test_numeric_and_mixed_script_variant_tags_are_opaque_ids(name: str) -> None:
    result = select_variant(
        [("r1", name)],
        prompt=name,
        reading=VariantReading(name, "selected", name, ()),
        tie_rule="highest_ranked",
    )
    assert result.chosen == name and result.keep == {"r1"}


@given(st.text())
def test_variant_tag_identity_is_exact_nfc(tag: str) -> None:
    assert tag_key(tag) == unicodedata.normalize("NFC", tag)


@pytest.mark.parametrize(
    "polarity,named,label",
    [
        ("affirmed", True, None),
        ("negated", True, LABEL_PLACE_IDENTITY_UNVERIFIED),
        ("affirmed", False, LABEL_PLACE_IDENTITY_UNVERIFIED),
    ],
)
def test_place_identity_uses_only_the_bound_model_field(
    polarity: str, named: bool, label: str | None
) -> None:
    prompt = "Không có Landmark 81"
    reading = validate_intent_reading(
        {
            "complete": True,
            "variants": [],
            "identities": [
                {"kind": "place", "quote": "Landmark 81", "polarity": polarity, "named": named}
            ],
        },
        prompt,
    )
    doc = place_label_document(
        prompt,
        [record(kind="landmark")],
        settings(),
        {"q1": reading.identities[0]},
        reading_complete=True,
    )
    assert doc is not None and doc["label"] == label


def test_reference_kind_or_raw_name_does_not_replace_a_missing_identity_reading() -> None:
    doc = place_label_document("Landmark 81", [record(kind="landmark")], settings())
    assert doc is not None and doc["reading_status"] == "unverified"
    assert doc["label"] == LABEL_PLACE_IDENTITY_UNVERIFIED


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"complete": False, "identities": [], "variants": []},
        {
            "complete": True,
            "identities": [
                {"kind": "place", "quote": "ALICE", "named": True, "polarity": "affirmed"}
            ],
            "variants": [],
        },
    ],
)
def test_absent_incomplete_or_unbound_intent_is_refused(value: object) -> None:
    with pytest.raises(MergedReplyError):
        validate_intent_reading(value, "Alice")


def test_conflicting_identity_fields_cannot_be_resolved_by_last_write() -> None:
    identities = [
        {"kind": "place", "quote": "東京 101", "named": True, "polarity": polarity}
        for polarity in ("affirmed", "negated")
    ]
    for ordered in (identities, identities[::-1]):
        with pytest.raises(MergedReplyError):
            validate_intent_reading(
                {"complete": True, "identities": ordered, "variants": []}, "東京 101"
            )


def test_complete_reply_with_no_identity_field_for_a_place_stays_unverified() -> None:
    doc = place_label_document(
        "東京 101", [record(kind="landmark")], settings(), {}, reading_complete=True
    )
    assert doc is not None and doc["reading_status"] == "unverified"


@pytest.mark.parametrize("polarity", ["affirmed", "negated"])
def test_pipeline_place_annotation_executes_bound_model_fields(polarity: str) -> None:
    from types import SimpleNamespace

    from image_correction.generation_pipeline import GenerationPipelineService

    prompt = "東京 101"
    intent = validate_intent_reading(
        {
            "complete": True,
            "variants": [],
            "identities": [{"kind": "place", "named": True, "quote": prompt, "polarity": polarity}],
        },
        prompt,
    )
    # Labelled protocol views isolate this real consumer; no model result is claimed.
    service = object.__new__(GenerationPipelineService)
    service._settings = SimpleNamespace(place_identity=settings())
    run = SimpleNamespace(submission=SimpleNamespace(prompt=prompt), record={}, caps=set())
    plan = SimpleNamespace(
        merged=SimpleNamespace(call=SimpleNamespace(reply=SimpleNamespace(intent=intent))),
        ledger=SimpleNamespace(
            requirements=(SimpleNamespace(id="q1", source=SimpleNamespace(excerpt=prompt)),)
        ),
    )
    service._annotate_place_label(run, (record(kind="landmark"),), None, plan)
    document = run.record["place_identity"]
    assert document["reading_status"] == "read"
    assert document["named_by"] == ("model" if polarity == "affirmed" else None)
    assert document["landmarks_named"] == (polarity == "affirmed")
    assert document["landmarks_denied"] == (polarity == "negated")


def test_pipeline_retrieval_adapter_executes_the_model_variant_api() -> None:
    import asyncio

    from image_correction.generation_pipeline import PlanOutcome
    from image_correction.generation_retrieval import build_generation_keyword_set
    from tests.unit.generation_pipeline_doubles import NOW
    from tests.unit.test_generation_pipeline_failures import PAIR, retrieval_setup
    from tests.unit.test_generation_pipeline_runtime import context
    from tests.unit.test_generation_retrieval import PLANNER, _tags

    _, stages, _ = retrieval_setup()
    original, ledger = _tags(PAIR)
    keywords = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=stages.settings.retrieval
    )
    assert keywords.requested and keywords.failure is None
    stages.plan_override = PlanOutcome(ledger, keywords, "qwen", "qwen-planner")

    async def run() -> None:
        ctx = context(PAIR)
        plan = await stages.plan(ctx)
        result = stages.retrieve(ctx, plan, generator_max_reference_images=8, now=NOW, horizon=NOW)
        assert result.bundle.references

    asyncio.run(run())
