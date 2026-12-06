# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""R-261, decisions 628-631: labelled model readings, never live model evidence."""

import unicodedata
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import CountForm, CountReading, reading_supported
from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_keywords import _exclusion, _query
from image_correction.config import PlacementSemanticGuardSettings
from image_correction.count_observation import (
    CountBound,
    noun_without_numeral,
    quotes_bound,
    reading_agrees,
)
from image_correction.generation_keywords import _model_field_refusal
from image_correction.language_fields import (
    CountReading as ModelCount,
)
from image_correction.language_fields import (
    FieldStatus,
    evaluate_fields,
)
from image_correction.observation_audit import _bind_group
from image_correction.polarity_authority import model_negative_scope
from image_correction.requirement_ledger import RequirementPlannerPayload


def test_model_receives_the_complete_original_prompt_including_structure():
    import json

    from image_correction.requirement_ledger import PlannerAttemptKind
    from image_correction.requirement_planner import render_requirement_planner_prompt
    from tests.unit.test_requirement_planner import invocation

    raw = '{"No cats": {"scene": "東京15 café"}, "notes": null}'
    rendered = render_requirement_planner_prompt(
        invocation(raw=raw),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    assert json.loads(rendered.user_text)["original_prompt"] == raw


def test_planner_projection_refuses_a_prose_alphabet_gate():
    from image_correction.planner_wire_schema import project_requirement_planner_wire_schema

    with pytest.raises(ValueError, match="may not filter source characters"):
        project_requirement_planner_wire_schema([0], r"^[ a-z]+$")


def test_reference_query_binds_canonically_equivalent_model_quote():
    raw = unicodedata.normalize("NFD", "café")
    original = SimpleNamespace(raw_content=raw, sha256="bound")
    entity = SimpleNamespace(
        id="entity",
        text="café",
        kind=RequirementKind.ENTITY,
        source=SimpleNamespace(
            start=0,
            end=len(raw),
            excerpt="café",
            prompt_sha256="bound",
        ),
    )
    query = _query(entity, (entity,), original, frozenset(), 64)
    assert query.supported and query.text == "café"


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        (
            " three iPhone 15 ",
            {
                "kind": "count",
                "polarity": "affirmative",
                "count_basis": "total",
                "count_value": 3,
                "count_unit": "single",
                "count_quote": " three ",
                "count_noun_quote": " iPhone 15 ",
            },
        ),
        (
            " no dogs ",
            {"kind": "negative", "polarity": "negative", "negation_quote": " no "},
        ),
        (
            " image two ",
            {
                "kind": "entity",
                "polarity": "affirmative",
                "image_index": 2,
                "image_index_quote": " image two ",
            },
        ),
    ],
)
def test_bound_model_quote_padding_is_preserved(text, fields):
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "requirements": [{"segment": 0, "excerpt": text, **fields}],
        }
    )
    result = evaluate_fields(payload, {0: text}, max_quote_characters=256)
    assert result.items[0].status is FieldStatus.OK


@pytest.mark.parametrize(
    "fields",
    [
        {
            "kind": "count",
            "polarity": "affirmative",
            "count_basis": "total",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "iPhone 15",
        },
        {
            "kind": "entity",
            "polarity": "affirmative",
            "image_index": 2,
            "image_index_quote": "two",
        },
        {"kind": "negative", "polarity": "negative", "negation_quote": "not"},
    ],
)
def test_field_quote_binding_uses_the_full_prompt_without_a_neighbor_radius(fields):
    from image_correction.language_fields import segment_windows

    raw = "iPhone 15, alpha, beta, not two"
    segments = tuple(
        SimpleNamespace(index=index, start=raw.index(text), end=raw.index(text) + len(text))
        for index, text in enumerate(("iPhone 15", "alpha", "beta", "not two"))
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "requirements": [{"segment": 0, "excerpt": "iPhone 15", **fields}],
        }
    )
    evaluation = evaluate_fields(
        payload,
        {0: "iPhone 15"},
        max_quote_characters=256,
        windows=segment_windows(raw, segments),
    )
    assert evaluation.items[0].status is FieldStatus.OK


@pytest.mark.parametrize(
    "kind", ["attribute", "count", "identity", "relation", "event", "negative"]
)
def test_model_participant_ids_bind_across_source_segments(kind):
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import (
        ExtractionMethod,
        RequirementLedger,
        ledger_from_planner_payload,
    )

    reply = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": "cat", "atomic": True},
                {
                    "segment": 3,
                    "kind": kind,
                    "excerpt": "remote evidence",
                    "atomic": True,
                    "depends_on": [0],
                },
            ],
        }
    )
    assert reply.requirements[1].depends_on == (0,)
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="cat, alpha, beta, remote evidence",
        declared_format=PromptFormat.TAGS,
    )
    # The middle segments are explicitly nonvisual model declarations in this double.
    reply = RequirementPlannerPayload.model_validate(
        {
            **reply.model_dump(mode="python"),
            "non_visual": [
                {"segment": 1, "excerpt": "alpha"},
                {"segment": 2, "excerpt": "beta"},
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=reply,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="fixture_model",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    assert ledger.status.value == "complete"
    assert ledger.requirements[1].depends_on == (ledger.requirements[0].id,)
    assert RequirementLedger.model_validate(ledger.model_dump(mode="json")).sha256 == ledger.sha256


def test_order_check_receives_complete_source_and_all_declared_entities():
    from image_correction.audit_plan import ChangeKind
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import planner_order_candidates

    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="cat, add",
        declared_format=PromptFormat.TAGS,
    )
    reply = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": "cat", "atomic": True},
                {
                    "segment": 1,
                    "kind": "event",
                    "excerpt": "add",
                    "atomic": True,
                    "depends_on": [0],
                    "covered_by": [0],
                    "requested_edit": True,
                    "change_kind": ChangeKind.OBJECT_ADD.value,
                },
            ],
        }
    )
    (candidate,) = planner_order_candidates(original, reply)
    assert candidate.segment_text == original.raw_content
    assert candidate.entities == ((0, 3, "cat"),)


@pytest.mark.parametrize("raw", ["iPhone 15", "東京15 tower", "A\ue000 B", "red  hat", "A\u00a0B"])
def test_reference_query_preserves_model_bound_spelling_and_shape(raw):
    original = SimpleNamespace(raw_content=raw, sha256="bound")
    entity = SimpleNamespace(
        id="entity",
        text=raw,
        kind=RequirementKind.ENTITY,
        source=SimpleNamespace(start=0, end=len(raw), excerpt=raw, prompt_sha256="bound"),
    )
    query = _query(entity, (entity,), original, frozenset(), 64)
    assert query.supported and query.text == unicodedata.normalize("NFC", raw)


def test_affirmative_attribute_is_not_negated_by_another_dependency():
    original = SimpleNamespace(raw_content="car blue vase", sha256="bound")
    entity = SimpleNamespace(
        id="entity",
        text="car",
        kind=RequirementKind.ENTITY,
        source=SimpleNamespace(start=0, end=3, excerpt="car", prompt_sha256="bound"),
    )
    attribute = SimpleNamespace(
        id="attribute",
        kind=RequirementKind.ATTRIBUTE,
        depends_on=("entity", "denied"),
        source=SimpleNamespace(start=4, end=8, excerpt="blue", prompt_sha256="bound"),
    )
    query = _query(entity, (entity, attribute), original, frozenset({"denied"}), 64)
    assert query.supported and query.stated_attributes == ("blue",)


def test_legacy_payload_cannot_claim_current_semantic_declarations():
    with pytest.raises(ValidationError, match="semantic declarations require payload v3"):
        RequirementPlannerPayload.model_validate(
            {
                "contract_version": "2",
                "coverage_complete": True,
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "iPhone 15", "atomic": True}
                ],
            }
        )


@pytest.mark.parametrize("plain", [None, False])
def test_missing_or_denied_model_plain_noun_field_cannot_admit_generation_keyword(plain):
    entity = SimpleNamespace(source=SimpleNamespace(start=0, end=9))
    ledger = SimpleNamespace(
        language_fields=SimpleNamespace(
            items=(SimpleNamespace(start=0, end=9, plain_noun_phrase=plain, image_index=None),)
        )
    )
    assert _model_field_refusal(ledger, entity, ("iPhone 15",)) == "not_plain_noun_phrase"


def test_missing_model_item_cannot_admit_generation_keyword():
    entity = SimpleNamespace(source=SimpleNamespace(start=0, end=9))
    ledger = SimpleNamespace(language_fields=None)
    assert _model_field_refusal(ledger, entity, ("iPhone 15",)) == "no_planner_item"


@pytest.mark.parametrize(
    ("text", "noun"),
    [
        ("no water in vase", "vase"),
        ("không có nước trong bình", "bình"),
        ("花瓶里没有水", "花瓶"),
    ],
)
def test_overlapping_exclusion_does_not_override_model_affirmative_identity(
    text: str, noun: str
) -> None:
    # Labelled model-record double: dependency and prose overlap carry no polarity.
    original = SimpleNamespace(sha256="same", raw_content=text)
    start, end = text.index(noun), text.index(noun) + len(noun)
    outer = SimpleNamespace(
        id="negative",
        source=SimpleNamespace(start=0, end=len(text), excerpt=text, prompt_sha256="same"),
        depends_on=("entity",),
    )
    entity = SimpleNamespace(
        id="entity",
        source=SimpleNamespace(start=start, end=end, excerpt=noun, prompt_sha256="same"),
        depends_on=(),
    )
    ledger = SimpleNamespace(
        original_prompt_sha256="same",
        requirements=(outer, entity),
        negative_carrier_ids=frozenset,
        language_fields=SimpleNamespace(
            items=(
                SimpleNamespace(start=0, end=len(text), status="ok", polarity="negative"),
                SimpleNamespace(start=start, end=end, status="ok", polarity="affirmative"),
            )
        ),
    )
    assert model_negative_scope(ledger, original) == frozenset({"negative"})
    ledger.language_fields.items = ledger.language_fields.items[:1]
    assert model_negative_scope(ledger, original) is None
    ledger.language_fields = None
    assert model_negative_scope(ledger, original) is None


def test_sol_f4_spelled_count_uses_model_integer() -> None:
    assert reading_supported(CountReading(CountForm.TOTAL, 3, "three mugs"), "three mugs")


@pytest.mark.parametrize("noun", ["iPhone 15", "F-16 aircraft", "東京タワー tower"])
def test_model_noun_identity_preserves_numbers_and_scripts(noun: str) -> None:
    assert noun_without_numeral(noun, plain_noun_phrase=True)
    assert not noun_without_numeral(noun, plain_noun_phrase=None)
    assert not noun_without_numeral(noun, plain_noun_phrase=False)


def test_sol_f4_zero_lower_bound_does_not_exclude_entity() -> None:
    entity = SimpleNamespace(id="cats")
    count = SimpleNamespace(
        id="count", kind=RequirementKind.COUNT, depends_on=("cats",), text="at least 0 cats"
    )
    assert _exclusion(entity, (count,), negative=frozenset(), removed=set(), readings={}) is None
    assert (
        _exclusion(
            entity,
            (count,),
            negative=frozenset(),
            removed=set(),
            readings={"count": ModelCount("at_least", 0, None, "single", False)},
        )
        is None
    )
    assert (
        _exclusion(
            entity,
            (count,),
            negative=frozenset(),
            removed=set(),
            readings={"count": ModelCount("total", 0, None, "single", False)},
        )
        == "count_zero"
    )


def test_sol_f5_distinct_car_and_carpet_do_not_conflict() -> None:
    ledger = SimpleNamespace(
        language_fields=None,
        requirements=(
            SimpleNamespace(id="car", kind=RequirementKind.ENTITY, text="car"),
            SimpleNamespace(id="negative", kind=RequirementKind.NEGATIVE, text="No carpet"),
        ),
    )
    bound = _bind_group(ledger, (0,), "car")
    assert not isinstance(bound, str)


@pytest.mark.parametrize("label", ["iPhone\u00a015", "東京\ue00015"])
def test_placement_target_does_not_override_model_from_printable_shape(label: str) -> None:
    ledger = SimpleNamespace(
        language_fields=None,
        requirements=(SimpleNamespace(id="target", kind=RequirementKind.ENTITY, text=label),),
    )
    assert not isinstance(_bind_group(ledger, (0,), label), str)


@pytest.mark.parametrize("label", ['Museum "15"', "C:\\gallery", "東京\ue00015"])
def test_checked_anchor_identity_allows_json_escaping_and_private_use(
    label: str, monkeypatch
) -> None:
    # Labelled reading double isolates identity validation after the model chose IDs.
    import image_correction.language_fields as fields

    monkeypatch.setattr(
        fields,
        "ledger_relation_readings",
        lambda ledger: {"relation": SimpleNamespace(relation="on", anchor_id="anchor")},
    )
    ledger = SimpleNamespace(
        requirements=(
            SimpleNamespace(id="relation", kind=RequirementKind.RELATION),
            SimpleNamespace(id="anchor", kind=RequirementKind.ENTITY, text=label),
            SimpleNamespace(id="target", kind=RequirementKind.ENTITY, text="cup"),
        )
    )
    bound = _bind_group(ledger, (0, 2), "cup")
    assert not isinstance(bound, str)
    assert bound.anchor_name == label


@pytest.mark.parametrize("label", ["Alex", "iPhone 15", "東京15"])
@pytest.mark.parametrize("same_id", [False, True])
def test_anchor_names_cannot_merge_distinct_model_identities(label, same_id, monkeypatch):
    import image_correction.language_fields as fields
    from image_correction.observation_audit import PlacementCode

    # Labelled reading double: matching display text does not establish identity.
    monkeypatch.setattr(
        fields,
        "ledger_relation_readings",
        lambda ledger: {
            "first-relation": SimpleNamespace(relation="on", anchor_id="first-anchor"),
            "second-relation": SimpleNamespace(
                relation="on", anchor_id="first-anchor" if same_id else "second-anchor"
            ),
        },
    )
    ledger = SimpleNamespace(
        requirements=(
            SimpleNamespace(id="first-relation", kind=RequirementKind.RELATION),
            SimpleNamespace(id="second-relation", kind=RequirementKind.RELATION),
            SimpleNamespace(id="first-anchor", kind=RequirementKind.ENTITY, text=label),
            SimpleNamespace(id="second-anchor", kind=RequirementKind.ENTITY, text=label),
            SimpleNamespace(id="target", kind=RequirementKind.ENTITY, text="cup"),
        )
    )
    bound = _bind_group(ledger, (0, 1, 4), "cup")
    if same_id:
        assert not isinstance(bound, str)
        assert bound.anchor_name == label
    else:
        assert bound is PlacementCode.RELATION_UNESTABLISHED


@pytest.mark.parametrize("label", ["cup\n", "cup\u200b", "cup\ud800"])
def test_placement_still_refuses_actual_transport_controls(label: str) -> None:
    from image_correction.observation_audit import PlacementCode

    assert _bind_group(SimpleNamespace(), (0,), label) is PlacementCode.TARGET_UNBOUND


def command_fixture(covered_by):
    """Hand-declared model reply; no intent is read from these fixture words."""
    from tests.support.planner_payload import current_planner_reply

    entries = [
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "car",
            "change_kind": "object_replace",
            "atomic": True,
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "bicycle",
            "change_kind": "object_add",
            "atomic": True,
        },
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "car",
            "change_kind": "object_replace",
            "atomic": True,
            "requested_edit": True,
            "depends_on": [0],
            "negative_target": 0,
        },
        {
            "segment": 0,
            "kind": "event",
            "excerpt": "Swap",
            "change_kind": "object_replace",
            "atomic": True,
            "requested_edit": True,
            "depends_on": [0, 1],
        },
    ]
    if covered_by is not None:
        entries[3]["covered_by"] = covered_by
    return current_planner_reply(
        {
            "coverage_complete": True,
            "requirements": entries,
            "non_visual": [{"segment": 0, "excerpt": "for"}],
        }
    )


def command_ledger(reply):
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import ExtractionMethod, ledger_from_planner_payload

    original = build_prompt_envelope(
        prompt_id="command",
        role=PromptRole.ORIGINAL,
        raw_content="Swap car for bicycle",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    return ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(reply),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="model_double",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )


@pytest.mark.parametrize("covered_by", [None, []])
def test_missing_model_command_coverage_reviews_without_inferred_carriers(covered_by):
    ledger = command_ledger(command_fixture(covered_by))
    assert ledger.coverage_verdict.value == "needs_review"
    assert ledger.folded_fragments == ()
    assert ledger.requirements == ()
    assert "planner_binding_unbound" in {item.code for item in ledger.diagnostics}


def test_command_coverage_is_durable_model_evidence_and_missing_ids_review():
    from image_correction.requirement_ledger import RequirementLedger

    ledger = command_ledger(command_fixture([2, 1]))
    assert ledger.coverage_verdict.value == "trusted"
    (fragment,) = ledger.folded_fragments
    assert fragment.model_carriers == tuple(
        next(item.id for item in ledger.requirements if (item.kind.value, item.text) == key)
        for key in (("negative", "car"), ("entity", "bicycle"))
    )
    record = ledger.model_dump(mode="json")
    assert RequirementLedger.model_validate(record).sha256 == ledger.sha256
    record["folded_fragments"][0].pop("model_carriers")
    assert RequirementLedger.model_validate(record).coverage_verdict.value == "needs_review"
    record["folded_fragments"][0]["model_carriers"] = ["unknown_carrier"]
    with pytest.raises(ValidationError, match="retained requirements"):
        RequirementLedger.model_validate(record)


@given(st.lists(st.integers(min_value=-5, max_value=8), max_size=6))
def test_command_carrier_indexes_cannot_escape_the_model_reply(indexes):
    valid = len(indexes) == len(set(indexes)) and set(indexes) <= {0, 1, 2}
    if not valid:
        with pytest.raises(ValidationError):
            command_ledger(command_fixture(indexes))
    else:
        ledger = command_ledger(command_fixture(indexes))
        # A folded swap needs both the flagged exclusion and a bound destination carrier.
        assert (ledger.coverage_verdict.value == "trusted") is ({1, 2} <= set(indexes))
        known = {item.id for item in ledger.requirements}
        assert all(
            set(fragment.model_carriers or ()) <= known for fragment in ledger.folded_fragments
        )


@pytest.mark.parametrize("noun", ["iPhone 15", "東京タワーtower"])
def test_sol_f4_f7_fields_do_not_reread_noun_shape(noun: str) -> None:
    text = "three " + noun
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "requirements": [
                {
                    "segment": 0,
                    "kind": "count",
                    "excerpt": text,
                    "polarity": "affirmative",
                    "count_basis": "total",
                    "count_value": 3,
                    "count_unit": "single",
                    "count_quote": "three",
                    "count_noun_quote": noun,
                }
            ],
        }
    )
    result = evaluate_fields(payload, {0: text}, max_quote_characters=256)
    assert result.items[0].status is FieldStatus.OK


def test_model_count_is_not_contradicted_by_numeric_name() -> None:
    reading = ModelCount("total", 3, None, "single", False, "iPhone 15")
    assert reading_agrees(reading, "three iPhone 15", CountBound.EXACT, 3) is not None
    assert reading_agrees(None, "three iPhone 15", CountBound.EXACT, 3) is None


@pytest.mark.parametrize(
    ("prompt", "quote"), [("CATS", "cats"), ("red  cats", "red cats"), ("𝐀", "A")]
)
def test_quote_binding_never_case_space_or_compatibility_folds(prompt: str, quote: str) -> None:
    assert not quotes_bound(prompt, (quote,))


@given(st.text(min_size=1).filter(lambda value: bool(value.strip())))
def test_quote_binding_is_exact_nfc(text: str) -> None:
    assert quotes_bound(text, (unicodedata.normalize("NFD", text),))


@pytest.mark.parametrize("key", ["veto_synonyms", "veto_hypernyms"])
@pytest.mark.parametrize("value", [None, []])
def test_obsolete_synonym_config_is_refused(key: str, value: object) -> None:
    with pytest.raises(ValidationError, match="synonym/hypernym veto settings were removed"):
        PlacementSemanticGuardSettings.model_validate(
            {
                "supported_languages": ["en"],
                key: value,
            }
        )


@pytest.mark.parametrize("complete", [None, False, True])
@pytest.mark.parametrize("atomic", [None, False, True])
def test_coverage_requires_explicit_model_declarations(
    complete: bool | None, atomic: bool | None
) -> None:
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import (
        CoverageVerdict,
        ExtractionMethod,
        ledger_from_planner_payload,
    )

    text = "東京タワーtower beside iPhone 15"
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": complete,
            "requirements": [{"segment": 0, "kind": "entity", "excerpt": text, "atomic": atomic}],
        }
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="model_double",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    assert (ledger.coverage_verdict is CoverageVerdict.TRUSTED) == (
        complete is True and atomic is True
    )
    if complete is True and atomic is True:
        from image_correction.requirement_ledger import RequirementLedger

        stored = ledger.model_dump(mode="json")
        assert RequirementLedger.model_validate(stored).sha256 == ledger.sha256
        old_coverage = {**stored}
        old_coverage.pop("model_coverage_complete")
        assert (
            RequirementLedger.model_validate(old_coverage).coverage_verdict
            is CoverageVerdict.NEEDS_REVIEW
        )
        stored["requirements"][0].pop("model_atomic")
        assert (
            RequirementLedger.model_validate(stored).coverage_verdict
            is CoverageVerdict.NEEDS_REVIEW
        )


@given(st.text(min_size=1).filter(lambda value: bool(value.strip())))
def test_nfc_raw_offsets_round_trip(text: str) -> None:
    from image_correction.prompt_segments import nfc_occurrences

    source = "(" + unicodedata.normalize("NFD", text) + ")"
    found = nfc_occurrences(source, text)
    assert found
    assert all(
        unicodedata.normalize("NFC", source[start:end]) == unicodedata.normalize("NFC", text)
        for start, end in found
    )


def test_hangul_quote_offsets_compose_across_jamo() -> None:
    from image_correction.prompt_segments import nfc_occurrences

    assert nfc_occurrences("x\u1100\u1161\u11a8y", "각") == ((1, 4),)


@pytest.mark.parametrize("text", ["😀", "☂", "\ue000"])
def test_non_alphanumeric_prompts_reach_the_model(text: str) -> None:
    from image_correction.prompt_segments import segment_prompt
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    assert tuple(item.text for item in segment_prompt(original)) == (text,)


@pytest.mark.parametrize("tags", [("vi",), ("en", "ja")])
def test_guard_language_override_and_missing_refusal(tags: tuple[str, ...]) -> None:
    assert PlacementSemanticGuardSettings(supported_languages=tags).supported_languages == tags
    with pytest.raises(ValidationError, match="supported_languages"):
        PlacementSemanticGuardSettings.model_validate({})


@pytest.mark.parametrize(
    "quote", ["東京タワーtower", "F-16 aircraft", "iPhone 15", "😀", "line\nbreak", '"quoted"']
)
def test_schema_alphabet_does_not_filter_model_quotes(quote: str) -> None:
    import re

    from image_correction.planner_wire_schema import excerpt_character_pattern

    assert re.fullmatch(excerpt_character_pattern([quote]), quote)


@pytest.mark.parametrize(
    "key",
    [
        "max_atomic_excerpt_units",
        "min_blocking_uncovered_run_units",
        "max_uncovered_unit_fraction",
    ],
)
@pytest.mark.parametrize("old_value", [None, 1, 0.34, "legacy"])
def test_obsolete_planner_measurements_are_explicitly_refused(key: str, old_value: object) -> None:
    from image_correction.config import RequirementPlannerSettings

    assert key not in RequirementPlannerSettings.model_fields
    with pytest.raises(ValidationError, match="obsolete planner measurement settings"):
        RequirementPlannerSettings.model_validate({key: old_value})


@pytest.mark.parametrize(
    ("raw", "quote"),
    [
        ("cafe\u0301", "café"),
        ("iPhone 15", "iPhone 15"),
        ("東京タワー tower", "東京タワー tower"),
        (
            "the extraordinarily detailed historic ceramic vessel",
            "the extraordinarily detailed historic ceramic vessel",
        ),
    ],
)
def test_reviewed_admission_uses_model_atomicity_and_exact_nfc(raw: str, quote: str) -> None:
    from image_correction.contracts import CorrectionPolicy
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import CoverageVerdict
    from image_correction.reviewed_ledger import (
        ReviewedLedgerError,
        ReviewedLedgerProposal,
        construct_reviewed_ledger,
        structural_negative_scope,
    )

    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    # Labelled profile double: no provider, report, model or network access.
    settings = SimpleNamespace(
        language_fields=SimpleNamespace(mode="off"), count_verdict=SimpleNamespace(route="none")
    )
    body = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": quote, "atomic": True},
        ],
    }

    def proposal(value):
        return ReviewedLedgerProposal(
            schema_version="reviewed-ledger-proposal-v1",
            original_prompt_id=original.prompt_id,
            original_prompt_sha256=original.sha256,
            enhanced_prompt_id=None,
            enhanced_prompt_sha256=None,
            payload=RequirementPlannerPayload.model_validate(value),
        )

    ledger = construct_reviewed_ledger(
        proposal(body),
        original=original,
        enhanced=None,
        settings=settings,
        policy=CorrectionPolicy(),
        provider_id="model_double",
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        structural_negative_scope(ledger, original=original, settings=settings)
    for incomplete in (
        {**body, "coverage_complete": False},
        {**body, "requirements": [{**body["requirements"][0], "atomic": None}]},
    ):
        with pytest.raises(ReviewedLedgerError):
            construct_reviewed_ledger(
                proposal(incomplete),
                original=original,
                enhanced=None,
                settings=settings,
                policy=CorrectionPolicy(),
                provider_id="model_double",
            )
