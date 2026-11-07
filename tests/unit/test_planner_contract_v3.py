"""R3 planner contract: superset binding, atomic coverage, ledger v3 and Claude repair.

Pre-mortem rows (tasks/R3_PLANNER_CONTRACT_PREMORTEM_GEMINI.md) are named in the test ids.
"""

from __future__ import annotations

import asyncio
import json
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.claude_requirement_provider import (
    ClaudeRequirementPlannerProvider,
    claude_planner_descriptor,
)
from image_correction.claude_settings import ClaudePlannerPrimarySwitch
from image_correction.config import RequirementPlannerSettings, load_runtime_settings
from image_correction.prompt_segments import excerpt_units
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    _QWEN_REPAIR_OUTCOMES,
    PLANNER_PROMPT_REVISION,
    PlannerProviderKind,
    RequirementPlannerService,
    _trusted,
    render_requirement_planner_prompt,
)
from image_correction.requirement_reconciliation import reconcile_qwen_observations
from image_correction.reviewed_ledger import ReviewedAuthority, reviewed_negative_scope
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, profile, settings
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

ROOT = Path(__file__).resolve().parents[2]
VASE = "A tall glass vase with three red tulips on a stone shelf, no water inside."
CHALKBOARD = 'A chalkboard menu shows the word "SOUP" beside two potted ferns.'
# V19 second worked example (Chinese, an unspaced script with a classifier; the prompt set is
# English plus Chinese, decision 534; not a registered set prompt, decision 392).
CAT_CHAIR = "一只猫坐在红色椅子旁边。"

Item = tuple[str, str, list[int] | None]

VASE_ITEMS: list[Item] = [
    ("A tall glass vase", "entity", None),
    ("tall", "attribute", [0]),
    ("glass", "attribute", [0]),
    ("three red tulips", "entity", None),
    ("three", "count", [3]),
    ("red", "attribute", [3]),
    ("with", "relation", [0, 3]),
    ("a stone shelf", "entity", None),
    ("stone", "attribute", [7]),
    ("on a stone shelf", "relation", [0, 7]),
    ("no water inside", "negative", [0]),
]
CHALKBOARD_ITEMS: list[Item] = [
    ("A chalkboard menu", "entity", None),
    ("chalkboard", "attribute", [0]),
    ("the word", "entity", None),
    ("shows", "event", [0, 2]),
    ('"SOUP"', "identity", [2]),
    ("two potted ferns", "entity", None),
    ("two", "count", [5]),
    ("potted", "attribute", [5]),
    ("beside", "relation", [0, 5]),
]


def env(text: str) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def planner_settings() -> RequirementPlannerSettings:
    value = load_runtime_settings("configs/dev.yaml", ROOT).settings.requirement_planner
    assert value is not None
    return value


def wire(items: list[Item], *, segment: int = 0, version: str = "3") -> dict[str, Any]:
    requirements: list[dict[str, Any]] = []
    for excerpt, kind, deps in items:
        entry: dict[str, Any] = {"segment": segment, "kind": kind, "excerpt": excerpt}
        if deps is not None:
            entry["depends_on"] = deps
        requirements.append(entry)
    return {"contract_version": version, "requirements": requirements}


def build(
    text: str,
    items: list[Item],
    *,
    units: int = 4,
    non_visual: list[str] | None = None,
    payload_version: str = "3",
) -> RequirementLedger:
    body = wire(items, version=payload_version)
    if non_visual:
        body["non_visual"] = [{"segment": 0, "excerpt": item} for item in non_visual]
    return ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=env(text),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=units,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
    )


def issues(text: str, items: list[Item], *, units: int = 4) -> list[str]:
    payload = RequirementPlannerPayload.model_validate(wire(items))
    return [
        item.code
        for item in resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=units)[1]
    ]


def blocking(text: str, items: list[Item], *, units: int = 4) -> list[str]:
    return [code for code in issues(text, items, units=units) if code in BLOCKING_PLANNER_ISSUES]


def is_trusted(value: RequirementLedger) -> bool:
    return (
        value.status is LedgerStatus.COMPLETE and value.coverage_verdict is CoverageVerdict.TRUSTED
    )


def test_revision_and_prompt_carry_the_two_worked_examples() -> None:
    assert PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V22"
    prompt = render_requirement_planner_prompt(
        invocation(),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
        max_atomic_excerpt_units=4,
    )
    # V19 swapped the English chalkboard example for a Chinese one: the worked examples are
    # mixed-language, not Vietnamese (decisions 533, 534).
    assert "红色椅子" in prompt.system_text and "tulips" in prompt.system_text
    assert "chalkboard" not in prompt.system_text
    assert VASE not in prompt.user_text


def test_v14_types_named_places_and_cultural_items_as_identity() -> None:
    # Decision 374 (B6): the P4 cap and the P3 name match need these names typed identity.
    prompt = render_requirement_planner_prompt(
        invocation(),
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
        max_atomic_excerpt_units=4,
    )
    kinds = "identity = named person/character/brand/logo/design/place/landmark/insignia/"
    assert kinds + "cultural item" in prompt.system_text
    assert "a bare name is also its own entity, same excerpt" in prompt.system_text


@pytest.mark.parametrize(
    ("text", "items"),
    [
        ("Landmark 81", [("Landmark 81", "entity", None), ("Landmark 81", "identity", [0])]),
        (
            "A girl waves at Landmark 81.",
            [
                ("A girl", "entity", None),
                ("waves", "event", [0]),
                ("Landmark 81", "entity", None),
                ("Landmark 81", "identity", [2]),
                ("at Landmark 81", "relation", [0, 2]),
            ],
        ),
    ],
    ids=["bare", "sentence"],
)
def test_a_bare_name_as_entity_and_identity_is_trusted(text: str, items: list[Item]) -> None:
    assert is_trusted(build(text, items))
    assert blocking(text, items) == []


@pytest.mark.parametrize(
    ("text", "items"), [(VASE, VASE_ITEMS), (CHALKBOARD, CHALKBOARD_ITEMS)], ids=["A", "B"]
)
def test_worked_examples_are_trusted(text: str, items: list[Item]) -> None:
    assert is_trusted(build(text, items))
    assert blocking(text, items) == []


def test_worked_examples_are_not_registered_probe_prompts() -> None:
    # The examples must not be an answer key for the registered measurement prompts.
    registered = (ROOT / "tasks").glob("*.md")
    for path in registered:
        if path.name.startswith("R3_PLANNER_CONTRACT"):
            continue
        body = path.read_text(encoding="utf-8")
        assert "chalkboard menu shows the word" not in body
        assert "tall glass vase with three red tulips" not in body


def test_global_catch_all_is_never_trusted() -> None:
    result = build(CHALKBOARD, [(CHALKBOARD.rstrip("."), "global", None)])
    assert not is_trusted(result)
    assert "segment_not_atomic" in issues(CHALKBOARD, [(CHALKBOARD.rstrip("."), "global", None)])


def test_long_planner_span_does_not_excuse_its_words() -> None:
    # Eight words in one entity span exceed the atomic limit of 4: the words stay uncovered.
    text = "weathered wooden fishing boat moored beside the old harbour wall."
    long_span = "weathered wooden fishing boat moored beside the old harbour"
    items: list[Item] = [("harbour wall", "entity", None), (long_span, "entity", None)]
    assert not is_trusted(build(text, items, units=4))
    assert "words_uncovered" in issues(text, items)
    # A limit that admits the whole span makes the same reply cover its words.
    assert "words_uncovered" not in issues(text, items, units=12)


def test_atomic_limit_override_changes_the_verdict() -> None:
    text = "weathered wooden fishing boat"
    items: list[Item] = [(text, "entity", None)]
    assert not is_trusted(build(text, items, units=3))
    # The same reply is atomic once the configured limit admits four units.
    assert is_trusted(build(text, items, units=4))


def test_limit_boundary_is_inclusive() -> None:
    text = "red cup plate"
    items: list[Item] = [("red cup", "entity", None), ("plate", "entity", None)]
    assert is_trusted(build(text, items, units=2))
    assert not is_trusted(build(text, [("red cup plate", "entity", None)], units=2))


def test_non_visual_audit_covers_no_words() -> None:
    text = "A red cup with a handle."
    items: list[Item] = [("red cup", "entity", None), ("handle", "entity", None)]
    bare = build(text, items)
    excused = build(text, items, non_visual=["A", "with", "a"])
    assert bare.coverage_verdict is excused.coverage_verdict is CoverageVerdict.NEEDS_REVIEW


def test_planner_payload_rejects_a_non_positive_unit_limit() -> None:
    with pytest.raises(ValueError, match="atomic excerpt unit limit"):
        build("red cup", [("red cup", "entity", None)], units=0)


def test_superset_binding_accepts_a_participant_list_for_relation_event_and_negative() -> None:
    text = "A red sports car and a blue truck parked by a warehouse."
    items: list[Item] = [
        ("red sports car", "entity", None),
        ("blue truck", "entity", None),
        ("warehouse", "entity", None),
        ("parked by", "relation", [0, 1, 2]),
        ("parked", "event", [0, 1, 2]),
    ]
    assert blocking(text, items) == []
    stored = build(text, items).model_dump(mode="json")
    assert RequirementLedger.model_validate(stored).model_dump(mode="json") == stored


def test_missing_contained_entity_still_conflicts() -> None:
    text = "A red cup beside a blue plate."
    items: list[Item] = [("red cup", "entity", None), ("blue plate", "entity", None)]
    # The excerpt spans the plate but the dependency names only the cup.
    wrong = [*items, ("cup beside a blue plate", "relation", [0])]
    assert "binding_inference_conflict" in issues(text, wrong)


def test_participant_over_binding_routes_more_to_review_and_authorizes_nothing() -> None:
    # Only a relation, event or negative may list participants beyond its excerpt (attribute,
    # count and identity fan-out is refused: test_planner_binding_fan_out). The wide binding
    # adds entities to the set that must hold, so a violation can only route to review.
    text = "cup near plate"
    strict = build(
        text,
        [("cup", "entity", None), ("plate", "entity", None), ("near", "relation", [0])],
    )
    wide = build(
        text,
        [("cup", "entity", None), ("plate", "entity", None), ("near", "relation", [0, 1])],
    )
    assert is_trusted(strict) and is_trusted(wide)

    def observed(value: RequirementLedger, violated: str | None) -> Any:
        return reconcile_qwen_observations(
            value,
            {
                "contract_version": "1",
                "stage": "requirement_observation",
                "ledger_sha256": value.sha256,
                "observations": [
                    {
                        "requirement_id": item.id,
                        "status": "violated" if item.text == violated else "satisfied",
                        "observation_type": "not_observed" if item.text == violated else "visible",
                        "evidence": "Synthetic contract observation.",
                    }
                    for item in value.requirements
                ],
                "recommendation": "unchanged",
                "edit_requirement_ids": [],
                "coverage_notes": "Synthetic complete coverage.",
            },
        )

    # A violated extra target never passes under either binding; the wide binding adds the
    # dependent attribute to the set that must hold, so it can only route more to review.
    for violated in ("cup", "plate", "near"):
        assert observed(strict, violated).outcome.value == "needs_review"
        assert observed(wide, violated).outcome.value == "needs_review"
        assert observed(wide, violated).edit_authorized is False
    assert "observation_dependency_conflict" in observed(wide, "plate").reason_codes
    assert "observation_dependency_conflict" not in observed(strict, "plate").reason_codes
    near = next(item for item in wide.requirements if item.text == "near")
    assert len(near.depends_on) == 2


@pytest.mark.parametrize(
    ("text", "items"),
    [
        (
            "A sunny garden without any weeds.",
            [("A sunny garden", "entity", None)],
        ),
        (
            "An urban street with strictly no motorized vehicles allowed.",
            [
                ("urban street", "entity", None),
                ("strictly no motorized vehicles allowed", "negative", [0]),
            ],
        ),
        ("A ceramic plate, but strictly no cracks.", [("ceramic plate", "entity", None)]),
    ],
    ids=["NEG-03", "NEG-05", "NEG-02"],
)
def test_negation_rows_never_reach_trusted(text: str, items: list[Item]) -> None:
    result = build(text, items)
    assert not is_trusted(result)
    # Migrated by G1 (decision 576): the old assertion read a denial cue in the words. The scope
    # now comes from model fields: a ledger with no checked fields (no record) and a reader
    # that affirms nothing keeps every requirement removal-only, with or without a reader.
    for authority in (None, ReviewedAuthority.live(second_reader_affirmed=True)):
        scope = reviewed_negative_scope(
            result, original=env(text), settings=planner_settings(), authority=authority
        )
        assert {item.id for item in result.requirements} <= scope


@pytest.mark.parametrize(
    ("text", "entity"),
    [
        ("Một khu vườn đầy nắng không có cỏ dại.", "Một khu vườn đầy nắng"),
        ("晴れた庭に雑草はない。", "晴れた庭"),
        ("Güneşli bir bahçe, yabani ot olmadan.", "Güneşli bir bahçe"),
        ("Солнечный сад без сорняков.", "Солнечный сад"),
        ("Un jardin ensoleillé 没有 weeds.", "Un jardin ensoleillé"),
    ],
)
def test_a_denial_in_any_language_without_checked_fields_stays_removal_only(
    text: str, entity: str
) -> None:
    # Same intent as the NEG rows above in other languages and a mixed-language sentence: no
    # word list decides, so a segment without a model record is never granted add or change
    # authority, whatever language it is written in.
    result = build(text, [(entity, "entity", None)])
    scope = reviewed_negative_scope(
        result, original=env(text), settings=planner_settings(), authority=None
    )
    assert {item.id for item in result.requirements} <= scope


def test_neg_03_non_visual_listing_does_not_excuse_a_negation() -> None:
    text = "A sunny garden without any weeds."
    items: list[Item] = [("A sunny garden", "entity", None)]
    assert not is_trusted(build(text, items, non_visual=["without any weeds"]))


def test_neg_01_negation_absorbed_into_an_attribute_keeps_removal_only_authority() -> None:
    text = "A red mug with no logos on it."
    items: list[Item] = [
        ("A red mug", "entity", None),
        ("with no logos", "attribute", [0]),
        ("on it", "attribute", [0]),
    ]
    result = build(text, items)
    scope = reviewed_negative_scope(
        result, original=env(text), settings=planner_settings(), authority=None
    )
    # Atomic coverage may accept the wording, but a segment with no checked model fields
    # (migrated by G1: no cue word is read) carries no add or change authority.
    assert {item.id for item in result.requirements} <= scope


def test_neg_02_the_blocking_gap_threshold_is_profile_configured() -> None:
    text = "A ceramic plate, but strictly no cracks."
    items: list[Item] = [("ceramic plate", "entity", None), ("cracks", "entity", None)]
    strict = build(text, items)
    assert not is_trusted(strict)
    for name in ("configs/dev.yaml", "configs/linux-h200.yaml"):
        loaded = load_runtime_settings(name, ROOT).settings.requirement_planner
        assert loaded is not None and loaded.min_blocking_uncovered_run_units == 1


QUANTITY = "Exactly three red apples in a bowl."


def test_quantity_row_uncovered_qualifier_never_reaches_trusted() -> None:
    # NEG-04 variant the contract does catch: the qualifier "Exactly" sits in no atomic
    # excerpt, so its word stays uncovered and the verdict is needs_review.
    items: list[Item] = [
        ("three red apples", "entity", None),
        ("a bowl", "entity", None),
        ("in", "relation", [0, 1]),
    ]
    result = build(QUANTITY, items)
    assert not is_trusted(result)
    assert "words_uncovered" in issues(QUANTITY, items)


def test_quantity_row_absorbed_into_an_entity_is_the_recorded_neg_04_residual() -> None:
    # RESIDUAL NEG-04 (R3_PLANNER_CONTRACT_DESIGN.md): with every word inside an atomic
    # excerpt and no word list, "Exactly three" absorbed into an entity title with no count
    # item is trusted. The contract cannot tell a quantity from an adjective structurally;
    # the downstream observation stage and count verification are the only guard. A count
    # item changes the ledger (it adds an obligation) but not the verdict.
    absorbed: list[Item] = [
        ("Exactly three red apples", "entity", None),
        ("a bowl", "entity", None),
        ("in", "relation", [0, 1]),
    ]
    explicit: list[Item] = [*absorbed, ("three", "count", [0])]
    plain = build(QUANTITY, absorbed)
    counted = build(QUANTITY, explicit)
    assert issues(QUANTITY, absorbed) == [] and is_trusted(plain) and is_trusted(counted)
    assert RequirementKind.COUNT not in {item.kind for item in plain.requirements}
    assert RequirementKind.COUNT in {item.kind for item in counted.requirements}


UNICODE_CONTROLS: dict[str, list[Item]] = {
    "Một tách cà phê nóng": [
        ("Một tách", "entity", None),
        ("cà phê", "entity", None),
        ("nóng", "attribute", [0]),
    ],
    "Ein weißes Pferd": [
        ("Ein", "count", [2]),
        ("weißes", "attribute", [2]),
        ("Pferd", "entity", None),
    ],
    "A cat on the porch and a dog on the grass.": [
        ("A cat", "entity", None),
        ("the porch", "entity", None),
        ("on the porch", "relation", [0, 1]),
        ("and a dog", "entity", None),
        ("the grass", "entity", None),
        ("on the grass", "relation", [3, 4]),
    ],
}


@pytest.mark.parametrize(
    ("text", "items", "code"),
    [
        (
            # UNI-01: an NFD excerpt of an NFC prompt does not locate; the rest is covered.
            "Một tách cà phê nóng",
            [
                ("Một tách", "entity", None),
                (unicodedata.normalize("NFD", "cà phê"), "entity", None),
                ("nóng", "attribute", [0]),
            ],
            "excerpt_not_found",
        ),
        (
            # UNI-04: "WEISSES" does not fold onto "weißes"; "Ein" and "Pferd" are covered.
            "Ein weißes Pferd",
            [
                ("Ein", "count", [2]),
                ("WEISSES", "attribute", [2]),
                ("Pferd", "entity", None),
            ],
            "excerpt_not_found",
        ),
        (
            # UNI-05: "on" is a whole word twice, so the relation endpoint is ambiguous (the
            # "on" inside "afternoon" never counted, see the next test).
            "A cat on the porch and a dog on the grass.",
            [
                ("A cat", "entity", None),
                ("on", "relation", [0, 2]),
                ("the porch", "entity", None),
            ],
            "binding_ambiguous",
        ),
    ],
    ids=["UNI-01", "UNI-04", "UNI-05"],
)
def test_unicode_rows_fail_closed(text: str, items: list[Item], code: str) -> None:
    assert code in issues(text, items)
    assert not is_trusted(build(text, items))
    # Control: the same prompt with located, unambiguous excerpts is trusted.
    assert is_trusted(build(text, UNICODE_CONTROLS[text]))


def test_uni_02_an_excerpt_inside_another_word_is_no_occurrence() -> None:
    # Decision 533 (defect 1): "on" inside "afternoon" is not a place of the word "on", so the
    # relation binds to the whole word instead of being refused as ambiguous.
    text = "A single cat on the afternoon porch."
    items: list[Item] = [
        ("single cat", "entity", None),
        ("on", "relation", [0, 2]),
        ("afternoon porch", "entity", None),
    ]
    assert "binding_ambiguous" not in issues(text, items)
    bound, _issues = resolve_planner_payload(
        env(text),
        RequirementPlannerPayload.model_validate(wire(items)),
        max_atomic_excerpt_units=4,
    )
    relation = next(item for item in bound if item.kind is RequirementKind.RELATION)
    assert text[relation.start : relation.end] == "on"
    assert relation.start == text.index(" on ") + 1


def test_uni_03_fullwidth_latin_cannot_under_count() -> None:
    assert excerpt_units("\uff32\uff25\uff24\u3000\uff23\uff35\uff30") >= 2
    assert excerpt_units("\uff32\uff25\uff24") >= 1


def test_repeated_entity_excerpt_is_ambiguous_and_never_trusted() -> None:
    # BIND-03 shape: "cup" occurs twice, so an entity typed on the bare word cannot be
    # located to one instance. Every prompt word is inside an atomic excerpt.
    text = "A red cup beside another cup."
    items: list[Item] = [
        ("cup", "entity", None),
        ("A red cup", "entity", None),
        ("beside", "relation", [0, 1]),
        ("another cup", "entity", None),
    ]
    assert "binding_ambiguous" in issues(text, items)
    assert not is_trusted(build(text, items))
    located: list[Item] = [
        ("A red cup", "entity", None),
        ("red", "attribute", [0]),
        ("beside", "relation", [0, 3]),
        ("another cup", "entity", None),
    ]
    assert is_trusted(build(text, located))


def test_quoted_text_typed_as_an_entity_is_a_recorded_residual() -> None:
    # RESIDUAL (no word list): quoted text that the planner types as an entity, rather than
    # as identity, is trusted when it holds no nested entity. The nested case is refused
    # (test_planner_binding_invariants.py::test_entity_inside_identity_text_is_refused).
    text = 'A sign that says "no entry" above a door.'
    typed_entity: list[Item] = [
        ("A sign", "entity", None),
        ("that says", "event", [0]),
        ('"no entry"', "entity", None),
        ("above", "relation", [0, 4]),
        ("a door", "entity", None),
    ]
    typed_identity: list[Item] = [
        ("A sign", "entity", None),
        ("that says", "event", [0]),
        ('"no entry"', "identity", [0]),
        ("above", "relation", [0, 4]),
        ("a door", "entity", None),
    ]
    assert is_trusted(build(text, typed_entity)) and is_trusted(build(text, typed_identity))
    nested = [*typed_identity, ("entry", "entity", None)]
    assert "binding_entity_in_identity" in issues(text, nested)
    assert not is_trusted(build(text, nested))


def test_pronoun_referent_mis_binding_is_the_recorded_bind_02_residual() -> None:
    # RESIDUAL BIND-02: "it" is the ball, but the event is bound to the dog. The binding is
    # inside the explicit contract (targets exist, one subject) and no structural rule can
    # read a pronoun, so the ledger is trusted; the guard is the observation stage.
    text = "A dog chasing a ball while it rolls away."
    wrong: list[Item] = [
        ("A dog", "entity", None),
        ("chasing", "event", [0, 2]),
        ("a ball", "entity", None),
        ("while", "relation", [0, 2]),
        ("it rolls away", "event", [0]),
    ]
    assert blocking(text, wrong) == [] and is_trusted(build(text, wrong))
    # Dropping the pronoun clause leaves its words uncovered, which the contract refuses.
    uncovered = [item for item in wrong if item[0] != "it rolls away"]
    assert not is_trusted(build(text, uncovered))


def test_uni_01_fixture_excerpt_is_real_nfd_text() -> None:
    nfc = "cà phê"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfd != nfc and unicodedata.normalize("NFC", nfd) == nfc
    assert "\\" not in nfd and len(nfd) == len(nfc) + 2


def test_quoted_text_split_across_items_is_a_recorded_residual() -> None:
    # RESIDUAL N3 (no word list, no quote taxonomy): the span rule only sees identity items,
    # so a quote cut between an identity item and an entity, or an entity that crosses out of
    # the quote, is trusted. Each needs a malformed excerpt; the observation stage is the guard.
    text = 'A sign reading "NO SMOKING" above a door.'
    head: list[Item] = [("A sign", "entity", None), ("reading", "event", [0])]
    split: list[Item] = [
        *head,
        ('"NO', "identity", [0]),
        ('SMOKING"', "entity", None),
        ("above", "relation", [0, 5]),
        ("a door", "entity", None),
    ]
    crossing: list[Item] = [
        *head,
        ('"NO', "identity", [0]),
        ('SMOKING" above a', "entity", None),
        ("door", "entity", None),
    ]
    assert is_trusted(build(text, split))
    assert blocking(text, crossing) == [] and is_trusted(build(text, crossing))
    whole: list[Item] = [
        *head,
        ('"NO SMOKING"', "identity", [0]),
        ("above", "relation", [0, 4]),
        ("a door", "entity", None),
    ]
    assert is_trusted(build(text, whole))
    nested = [*whole, ("SMOKING", "entity", None)]
    assert "binding_entity_in_identity" in issues(text, nested)


def test_one_word_bound_to_two_entities_by_overlapping_excerpts_is_a_recorded_residual() -> None:
    # RESIDUAL N5 (the BIND-02 class): "green" bound to the bowl and "a green" bound to the
    # cup are two single-subject bindings, each inside the contract; no structural rule can
    # tell which noun the colour belongs to. A single mis-binding is trusted the same way.
    text = "A red cup beside a green bowl."
    base: list[Item] = [
        ("A red cup", "entity", None),
        ("a green bowl", "entity", None),
        ("beside", "relation", [0, 1]),
        ("red", "attribute", [0]),
    ]
    overlapping: list[Item] = [*base, ("green", "attribute", [1]), ("a green", "attribute", [0])]
    single: list[Item] = [*base, ("green", "attribute", [0])]
    assert blocking(text, overlapping) == [] and is_trusted(build(text, overlapping))
    assert blocking(text, single) == [] and is_trusted(build(text, single))


def downgrade(value: RequirementLedger, version: str) -> dict[str, Any]:
    stored = value.model_dump(mode="json")
    stored["contract_version"] = version
    return stored


def test_v2_ledger_is_forced_to_review_with_a_marker() -> None:
    fresh = build(VASE, VASE_ITEMS)
    assert is_trusted(fresh) and fresh.contract_version == "3"
    old = RequirementLedger.model_validate(downgrade(fresh, "2"))
    assert old.contract_version == "3"
    assert old.upgraded_from_version == "2"
    assert old.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert not _trusted(old)
    again = RequirementLedger.model_validate(old.model_dump(mode="json"))
    assert again == old


def test_ver_forged_markers_are_rejected() -> None:
    fresh = build(VASE, VASE_ITEMS)
    forged = fresh.model_dump(mode="json")
    forged["upgraded_from_version"] = "2"
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate(forged)
    stale = downgrade(fresh, "2")
    stale["upgraded_from_version"] = "2"
    stale["coverage_verdict"] = "trusted"
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate(stale)


def test_unknown_ledger_version_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate(downgrade(build(VASE, VASE_ITEMS), "4"))


def planner_service(provider: Any, *, repair: int = 0) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=repair,
        max_attempts=4,
        timeout_seconds=30.0,
    )


class SequenceClient(FakeClient):
    def __init__(self, replies: list[Any]) -> None:
        super().__init__()
        self.replies = list(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.replies.pop(0)


def reply(text: str, items: list[Item]) -> Any:
    del text
    return message(json.dumps(wire(items)))


def without(items: list[Item], *excerpts: str) -> list[Item]:
    """Drop items by excerpt (and every dependent of a dropped item), renumbering indexes."""

    dropped = {index for index, item in enumerate(items) if item[0] in excerpts}
    changed = True
    while changed:
        changed = False
        for index, item in enumerate(items):
            if index not in dropped and item[2] and dropped & set(item[2]):
                dropped.add(index)
                changed = True
    kept = [index for index in range(len(items)) if index not in dropped]
    position = {old: new for new, old in enumerate(kept)}
    return [
        (items[old][0], items[old][1], None if deps is None else [position[d] for d in deps])
        for old in kept
        for deps in [items[old][2]]
    ]


GLOBAL_VASE: list[Item] = [(VASE.rstrip("."), "global", None)]
# The first reply resolves into items but leaves the shelf words uncovered: complete, not
# trusted, so a Claude primary repairs it. Its non-entity obligations are tall, glass,
# three, red, with and "no water inside".
PARTIAL_VASE: list[Item] = [
    ("A tall glass vase", "entity", None),
    ("tall", "attribute", [0]),
    ("glass", "attribute", [0]),
    ("three red tulips", "entity", None),
    ("three", "count", [3]),
    ("red", "attribute", [3]),
    ("with", "relation", [0, 3]),
    ("no water inside", "negative", [0]),
]
# Covers every word on its own (trusted if it were the only reply) but drops "three"
# and "red": the Opus F3 form.
DROPPED_VASE: list[Item] = without(VASE_ITEMS, "three", "red")


def claude_settings(repair: int) -> Any:
    raw = profile()
    raw["roles"]["planner_primary"]["repair_attempts"] = repair
    return settings(**raw)


def vase_invocation() -> Any:
    return invocation(raw=VASE, allow_cloud=True).model_copy(update={"enhanced_prompt": None})


def run_claude(
    tmp_path: Path, replies: list[Any], *, repair: int
) -> tuple[Any, SequenceClient, Any]:
    fake = SequenceClient(replies)
    transport, ledger, _ = client(tmp_path, configured=claude_settings(repair), fake=fake)
    service = planner_service(ClaudeRequirementPlannerProvider(transport), repair=repair)
    result = asyncio.run(service.plan(vase_invocation()))
    return result, fake, ledger


def test_rep_disabled_makes_exactly_one_call(tmp_path: Path) -> None:
    result, fake, _ = run_claude(tmp_path, [reply(VASE, GLOBAL_VASE)], repair=0)
    assert len(fake.calls) == 1
    assert not _trusted(result.ledger)
    assert [a.attempt for a in result.ledger.planner_attempts] == [PlannerAttemptKind.NORMAL]


def test_rep_provider_refuses_a_repair_the_profile_does_not_permit(tmp_path: Path) -> None:
    from image_correction.requirement_planner import PlannerProviderError

    fake = SequenceClient([])
    transport, _, _ = client(tmp_path, configured=claude_settings(0), fake=fake)
    provider = ClaudeRequirementPlannerProvider(transport)
    with pytest.raises(PlannerProviderError):
        asyncio.run(
            provider.complete(
                invocation=vase_invocation(),
                prompt=None,  # type: ignore[arg-type]
                attempt=PlannerAttemptKind.REPAIR,
            )
        )
    assert fake.calls == []


def test_rep_nothing_to_replay_is_never_repaired(tmp_path: Path) -> None:
    transport, _, _ = client(tmp_path, configured=claude_settings(1), fake=SequenceClient([]))
    service = planner_service(ClaudeRequirementPlannerProvider(transport), repair=1)
    outcome = next(iter(_QWEN_REPAIR_OUTCOMES))
    assert service._primary_repair_due(outcome, None, "{", [])
    assert not service._primary_repair_due(outcome, None, None, [])


def test_rep_one_repair_settles_an_untrusted_first_reply(tmp_path: Path) -> None:
    result, fake, ledger = run_claude(
        tmp_path, [reply(VASE, GLOBAL_VASE), reply(VASE, VASE_ITEMS)], repair=1
    )
    assert len(fake.calls) == 2 and ledger.counts()["successful"] == 2
    assert _trusted(result.ledger)
    assert [a.attempt for a in result.ledger.planner_attempts] == [
        PlannerAttemptKind.NORMAL,
        PlannerAttemptKind.REPAIR,
    ]
    assert not result.fallback_used


def test_rep_exactly_one_repair_even_if_the_repair_is_still_untrusted(tmp_path: Path) -> None:
    result, fake, _ = run_claude(
        tmp_path,
        [reply(VASE, GLOBAL_VASE), reply(VASE, GLOBAL_VASE), reply(VASE, VASE_ITEMS)],
        repair=1,
    )
    assert len(fake.calls) == 2
    assert not _trusted(result.ledger)
    assert len(result.ledger.planner_attempts) == 2


def test_rep_repair_that_drops_a_requirement_is_not_trusted(tmp_path: Path) -> None:
    result, fake, _ = run_claude(
        tmp_path, [reply(VASE, VASE_ITEMS), reply(VASE, DROPPED_VASE)], repair=1
    )
    # The first reply is already trusted: no repair is spent and nothing is dropped.
    assert len(fake.calls) == 1 and _trusted(result.ledger)
    # The first reply resolved into items but is untrusted, so the repair fires; the
    # repaired reply alone would be trusted, yet it lost the count and the colour.
    assert is_trusted(build(VASE, DROPPED_VASE))
    result, fake, _ = run_claude(
        tmp_path / "second", [reply(VASE, PARTIAL_VASE), reply(VASE, DROPPED_VASE)], repair=1
    )
    assert len(fake.calls) == 2
    assert not _trusted(result.ledger)
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_repair_dropped_requirement" in {d.code for d in result.ledger.diagnostics}
    kinds = {item.kind for item in result.ledger.requirements}
    assert RequirementKind.COUNT not in kinds and RequirementKind.NEGATIVE in kinds


def test_rep_repair_that_keeps_every_requirement_is_trusted(tmp_path: Path) -> None:
    result, fake, _ = run_claude(
        tmp_path, [reply(VASE, PARTIAL_VASE), reply(VASE, VASE_ITEMS)], repair=1
    )
    assert len(fake.calls) == 2 and _trusted(result.ledger)
    assert "planner_repair_dropped_requirement" not in {d.code for d in result.ledger.diagnostics}


def test_rep_succeeded_but_untrusted_first_reply_is_repaired(tmp_path: Path) -> None:
    # The first outcome is SUCCEEDED (only advisory issues) yet the verdict is untrusted:
    # the repair trigger must fire on the verdict, not only on a failure outcome.
    result, fake, _ = run_claude(
        tmp_path, [reply(VASE, PARTIAL_VASE), reply(VASE, VASE_ITEMS)], repair=1
    )
    first = result.ledger.planner_attempts[0]
    assert first.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert first.attempt is PlannerAttemptKind.NORMAL and len(fake.calls) == 2
    assert not _trusted(build(VASE, PARTIAL_VASE))


def test_rep_unparsable_reply_has_nothing_to_repair(tmp_path: Path) -> None:
    # The Claude client validates the wire schema itself, so no reply text survives.
    result, fake, _ = run_claude(tmp_path, [message("{"), reply(VASE, VASE_ITEMS)], repair=1)
    assert len(fake.calls) == 1
    assert not _trusted(result.ledger)


def test_rep_domain_failure_is_repaired_once(tmp_path: Path) -> None:
    unbound: list[Item] = [("unicorn", "entity", None)]
    result, fake, _ = run_claude(
        tmp_path, [reply(VASE, unbound), reply(VASE, VASE_ITEMS)], repair=1
    )
    assert len(fake.calls) == 2
    assert _trusted(result.ledger)


def test_rep_refused_repair_is_recorded_and_the_first_ledger_stands(tmp_path: Path) -> None:
    raw = profile()
    raw["roles"]["planner_primary"]["repair_attempts"] = 1
    raw["roles"]["planner_primary"]["enabled"] = True
    fake = SequenceClient([reply(VASE, GLOBAL_VASE), reply(VASE, VASE_ITEMS)])
    configured = settings(**raw)
    transport, ledger, _ = client(tmp_path, configured=configured, fake=fake)
    provider = ClaudeRequirementPlannerProvider(transport)
    # A budget exhausted after the first call refuses the repair before any request.
    original = provider.complete
    state = {"calls": 0}

    async def refusing(**kwargs: Any) -> Any:
        state["calls"] += 1
        if kwargs["attempt"] is PlannerAttemptKind.REPAIR:
            from image_correction.requirement_planner import PlannerProviderError

            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
        return await original(**kwargs)

    provider.complete = refusing  # type: ignore[method-assign]
    result = asyncio.run(planner_service(provider, repair=1).plan(vase_invocation()))
    assert len(fake.calls) == 1 and state["calls"] == 2
    assert not _trusted(result.ledger)
    assert [a.attempt for a in result.ledger.planner_attempts] == [
        PlannerAttemptKind.NORMAL,
        PlannerAttemptKind.REPAIR,
    ]
    assert result.ledger.planner_attempts[-1].outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert ledger.counts()["successful"] == 1


def test_cfg_primary_repair_attempts_are_validated() -> None:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    with pytest.raises(ValueError, match="apply only to a Claude or Gemini primary"):
        planner_service(provider, repair=1)
    claude = SimpleNamespace(descriptor=claude_planner_descriptor("claude-haiku-5-5"))
    for bad in (2, -1, True, 1.0):
        with pytest.raises(ValueError, match="must be 0 or 1"):
            planner_service(claude, repair=bad)  # type: ignore[arg-type]
    assert planner_service(claude, repair=1) is not None


def test_cfg_provider_permits_repair_only_when_configured(tmp_path: Path) -> None:
    for repair, expected in (
        (0, {PlannerAttemptKind.NORMAL}),
        (
            1,
            {
                PlannerAttemptKind.NORMAL,
                PlannerAttemptKind.REPAIR,
            },
        ),
    ):
        transport, _, _ = client(tmp_path / str(repair), configured=claude_settings(repair))
        provider = ClaudeRequirementPlannerProvider(transport)
        prompts = {}
        for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR):
            prompts[kind] = render_requirement_planner_prompt(
                vase_invocation(),
                attempt=kind,
                previous_content="{}" if kind is PlannerAttemptKind.REPAIR else None,
                include_source_image=False,
                max_atomic_excerpt_units=4,
            )

        async def attempt(
            kind: PlannerAttemptKind,
            provider: Any = provider,
            prompts: Any = prompts,
        ) -> bool:
            from image_correction.requirement_planner import PlannerProviderError

            try:
                await provider.complete(
                    invocation=vase_invocation(), prompt=prompts[kind], attempt=kind
                )
            except PlannerProviderError:
                return False
            return True

        outcomes = {kind: asyncio.run(attempt(kind)) for kind in prompts}
        assert {kind for kind, allowed in outcomes.items() if allowed} <= expected
        if repair == 0:
            assert outcomes[PlannerAttemptKind.REPAIR] is False


def test_cfg_switch_range_and_profiles() -> None:
    assert ClaudePlannerPrimarySwitch(enabled=True, repair_attempts=1).repair_attempts == 1
    with pytest.raises(ValidationError):
        ClaudePlannerPrimarySwitch(enabled=True, repair_attempts=2)
    with pytest.raises(ValidationError):
        ClaudePlannerPrimarySwitch(enabled=True, repair_attempts=-1)
    for name in (
        "configs/claude-vlm.example.yaml",
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "repair_attempts: 0" in text, name


WORDS = st.text(
    alphabet=st.sampled_from(
        list("abcde\u00e9\u00f1\u00df\u00fc\u3042\u8bed ,.'-\"\uff32\uff25\uff24\u01c6\u03a9")
    ),
    min_size=1,
    max_size=40,
)


def _alnum_runs(text: str) -> int:
    runs = 0
    inside = False
    for char in text:
        if char.isalnum():
            if not inside:
                runs += 1
            inside = True
        else:
            inside = False
    return runs


@given(WORDS)
def test_property_units_never_undercount_alphanumeric_runs(text: str) -> None:
    assert excerpt_units(text) >= _alnum_runs(text)


SENTENCES = st.lists(
    st.sampled_from(
        ["red", "cup", "blue", "plate", "no", "three", "on", "a", "the", "tall", "glass", "vase"]
    ),
    min_size=3,
    max_size=9,
)


@given(SENTENCES, st.integers(min_value=1, max_value=6))
def test_property_trusted_implies_every_word_sits_in_an_atomic_excerpt(
    words: list[str], units: int
) -> None:
    text = " ".join(words) + "."
    for width in (1, 2, 3, 5, 9):
        chunks = [" ".join(words[index : index + width]) for index in range(0, len(words), width)]
        try:
            result = build(text, [(chunk, "entity", None) for chunk in chunks], units=units)
        except (ValueError, ValidationError):
            continue
        if is_trusted(result):
            assert all(excerpt_units(item.text) <= units for item in result.requirements)
            assert sum(excerpt_units(item.text) for item in result.requirements) >= excerpt_units(
                " ".join(words)
            )


@given(SENTENCES)
def test_property_non_visual_never_changes_the_verdict(words: list[str]) -> None:
    text = " ".join(words) + "."
    items: list[Item] = [(words[0], "entity", None)]
    try:
        bare = build(text, items)
        excused = build(text, items, non_visual=list(dict.fromkeys(words)))
    except (ValueError, ValidationError):
        return
    assert bare.coverage_verdict is excused.coverage_verdict


@given(SENTENCES, st.integers(min_value=1, max_value=4))
def test_property_a_long_span_never_improves_the_verdict(words: list[str], units: int) -> None:
    text = " ".join(words) + "."
    atoms: list[Item] = [(word, "entity", None) for word in dict.fromkeys(words)]
    long_span = " ".join(words)
    if excerpt_units(long_span) <= units:
        return
    try:
        base = build(text, atoms, units=units)
        extended = build(text, [*atoms, (long_span, "global", None)], units=units)
    except (ValueError, ValidationError):
        return
    assert extended.coverage_verdict is base.coverage_verdict or not is_trusted(extended)


@given(st.lists(st.integers(min_value=0, max_value=2), min_size=1, max_size=3, unique=True))
def test_property_strict_valid_binding_is_superset_valid_and_missing_entity_conflicts(
    extra: list[int],
) -> None:
    text = "A red cup beside a blue plate near a green bowl."
    base: list[Item] = [
        ("cup", "entity", None),
        ("plate", "entity", None),
        ("bowl", "entity", None),
    ]
    assert blocking(text, [*base, ("red", "attribute", [0])]) == []
    widened = sorted({0, *extra})
    # A relation lists participants; the same widening on an attribute is a fan-out.
    assert blocking(text, [*base, ("beside", "relation", widened)]) == []
    assert (blocking(text, [*base, ("red", "attribute", widened)]) == []) is (len(widened) == 1)
    spanning = [*base, ("cup beside a blue plate", "relation", [0])]
    assert "binding_inference_conflict" in issues(text, spanning)
