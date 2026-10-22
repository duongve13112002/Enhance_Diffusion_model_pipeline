"""Concept cards: settings, strict parsing, model-free acceptance and semantic_text_v4.

R3-CONCEPT-RETRIEVAL (R-258, R-261). No model runs here; responses are literal fixtures.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_cards import (
    CARD_SCHEMA_VERSION,
    CONCEPT_CARD_PROMPTS,
    FAIL_LANGUAGE_WITHOUT_NAME,
    REJECT_FOLDED_COLLISION,
    REJECT_SELF_RETRIEVAL,
    CardContent,
    ConceptCard,
    ConceptCardError,
    ConceptCardSettings,
    apply_rejections,
    card_failure,
    card_image_count,
    card_input_sha256,
    card_response_schema,
    folded_copies,
    folded_key,
    load_card_record,
    parse_card_response,
    reject_folded_collisions,
    self_retrieval_rejections,
    semantic_text_v4,
)
from image_correction.knowledge_text_projection import (
    MAX_PROJECTION_CHARACTERS,
    TextProjectionError,
)
from image_correction.language_tag import normalize_language_tag
from image_correction.rights_classes import RightsClassUse
from image_correction.vlm_selection import UnsupportedVlmSetupError, VlmSelectionSettings

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "configs/evaluation/r3-concept-cards.example.yaml"
SHA = "a" * 64


def raw_settings() -> dict[str, Any]:
    return dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))["concept_cards"])


def settings(**changes: Any) -> ConceptCardSettings:
    return ConceptCardSettings.model_validate({**raw_settings(), **changes})


def names_payload(card: ConceptCardSettings, **names: list[str]) -> dict[str, list[str]]:
    return {
        language: list(names.get(language, ["x" + language])) for language in card.language_list
    }


def test_committed_example_profile_loads_with_its_stated_values() -> None:
    card = settings()
    assert card.language_list == ("vi", "en", "zh", "ja", "ko", "fr", "th")
    assert card.folded_copy_languages == ("vi",)
    assert card.max_cloud_calls_per_run == 25
    assert card.max_cloud_calls_per_calendar_day == 40
    assert card.allows(RightsClassUse.LOCAL_VLM) and card.allows(RightsClassUse.CLOUD_VLM)
    assert card.prompt_text == CONCEPT_CARD_PROMPTS["CONCEPT_CARD_V01"]


@pytest.mark.parametrize("field", sorted(raw_settings()))
def test_every_missing_card_setting_is_refused(field: str) -> None:
    raw = raw_settings()
    del raw[field]
    with pytest.raises(ValidationError):
        ConceptCardSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("language_list", []),
        ("language_list", ["vi", "vi"]),
        ("language_list", ["vi-folded"]),
        ("language_list", ["Vietnamese"]),
        ("folded_copy_languages", ["de"]),
        ("max_names_per_language", 0),
        ("max_names_per_language", True),
        ("max_captions_per_concept", -1),
        ("neighbour_count", -1),
        ("acceptance_rules", []),
        ("acceptance_rules", ["no_folded_collision", "no_folded_collision"]),
        ("acceptance_rules", ["keyword_list"]),
        ("prompt_revision", "CONCEPT_CARD_V99"),
        ("local_attempts", 0),
        ("deadline_seconds", 0.0),
        ("deadline_seconds", float("inf")),
        ("deadline_seconds", "120"),
        ("cloud_route", "gemini"),
        ("max_cloud_calls_per_run", 41),
        ("calendar_day_zone", "Mars/Olympus"),
        ("card_store_path", "data/knowledge/cards"),
        ("card_store_path", "runs/../data"),
        ("card_store_path", "/runs/cards"),
        ("card_store_path", "C:/runs/cards"),
        ("source_rights_class", "undeclared"),
        ("rights_class_uses", None),
        ("rights_class_uses", {"rnd_noncommercial": ["teleport"]}),
    ],
)
def test_invalid_card_settings_are_refused(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        settings(**{field: value})


@pytest.mark.parametrize(
    ("tag", "stored"),
    [
        ("vi", "vi"),
        ("EN", "en"),
        ("zh-Hant", "zh-hant"),
        ("pt-BR", "pt-br"),
        ("en-Latn-US-posix", "en-latn-us-posix"),
        ("sr-Latn-RS-x-private", "sr-latn-rs-x-private"),
    ],
)
def test_a_card_language_is_a_well_formed_rfc_5646_tag_stored_case_folded(
    tag: str, stored: str
) -> None:
    assert settings(language_list=[tag], folded_copy_languages=[]).language_list == (stored,)


@pytest.mark.parametrize(
    "tag",
    ["ab-12", "e", "en_US", "en-", "", " en", "en ", "en-" + "a" * 9, chr(0x212A) + "a", "x-"],
)
def test_a_card_language_that_is_not_well_formed_is_refused(tag: str) -> None:
    with pytest.raises(ValidationError):
        settings(language_list=[tag], folded_copy_languages=[])


def test_two_spellings_of_one_card_language_are_a_duplicate() -> None:
    with pytest.raises(ValidationError, match="unique"):
        settings(language_list=["en", "EN"], folded_copy_languages=[])


@given(tag=st.text(max_size=12))
def test_the_card_language_grammar_is_the_shared_one_for_any_text(tag: str) -> None:
    """Two tag grammars for one concept is a defect class: the card list uses the shared one."""

    try:
        shared: str | None = normalize_language_tag(tag)
    except ValueError:
        shared = None
    if shared is not None and shared.endswith("-folded"):
        shared = None  # Folded copies are derived, never listed.
    try:
        card: str | None = settings(language_list=[tag], folded_copy_languages=[]).language_list[0]
    except ValidationError:
        card = None
    assert card == shared


def test_cloud_route_none_refuses_cloud_calls_and_accepts_zero() -> None:
    with pytest.raises(ValidationError, match="cloud_route none"):
        settings(cloud_route="none")
    assert settings(cloud_route="none", max_cloud_calls_per_run=0).max_cloud_calls_per_run == 0


def test_non_default_values_reach_the_schema_and_digest() -> None:
    card = settings(
        language_list=["en", "de"],
        folded_copy_languages=["de"],
        max_names_per_language=2,
        max_name_characters=20,
        max_caption_characters=50,
        calendar_day_zone="UTC",
    )
    schema = card_response_schema(card, 3)
    assert schema["properties"]["names"]["required"] == ["en", "de"]
    assert schema["properties"]["names"]["properties"]["de"]["maxItems"] == 2
    assert schema["properties"]["names"]["properties"]["de"]["items"]["maxLength"] == 20
    assert schema["properties"]["captions"]["minItems"] == 3
    assert schema["properties"]["captions"]["items"]["maxLength"] == 50
    assert card.digest() != settings().digest()
    assert (
        settings(rights_class_uses={"rnd_noncommercial": ["local_vlm"]}).allows(
            RightsClassUse.CLOUD_VLM
        )
        is False
    )


@pytest.mark.parametrize(
    "change",
    [
        {"max_cloud_calls_per_run": 3},
        {"max_cloud_calls_per_calendar_day": 80},
        {"calendar_day_zone": "UTC"},
    ],
)
def test_the_digest_ignores_budget_only_fields(change: dict[str, Any]) -> None:
    # Decision 372: a one-day cap change must not orphan the cards generated before it.
    changed = settings(**change)
    assert changed != settings() and changed.digest() == settings().digest()


def test_image_count_is_bounded_by_the_profile() -> None:
    card = settings(max_captions_per_concept=2)
    assert card_image_count(4, card) == 2
    assert card_image_count(1, card) == 1
    for bad in (-1, True, 1.0):
        with pytest.raises(ConceptCardError):
            card_image_count(bad, card)  # type: ignore[arg-type]


def test_parse_keeps_the_configured_order_and_deduplicates() -> None:
    card = settings()
    payload = {
        "names": names_payload(card, vi=["Phở bò", "phở  BÒ", "Pho bo"], zh=["牛肉粉"]),
        "captions": ["A bowl of beef noodle soup."],
    }
    content = parse_card_response(payload, settings=card, image_count=1)
    assert [language for language, _ in content.names] == list(card.language_list)
    assert content.names_for("vi") == ("Phở bò", "Pho bo")
    assert content.names_for("zh") == ("牛肉粉",)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.pop("captions"),
        lambda p: p.update(extra=1),
        lambda p: p["names"].pop("th"),
        lambda p: p["names"].update(de=["x"]),
        lambda p: p["names"].update(vi="Phở bò"),
        lambda p: p["names"].update(vi=["a", "b", "c", "d"]),
        lambda p: p["names"].update(vi=[""]),
        lambda p: p["names"].update(vi=["   "]),
        lambda p: p["names"].update(vi=[3]),
        lambda p: p["names"].update(vi=["phở; bò"]),
        lambda p: p["names"].update(vi=["ph\u200bở"]),
        lambda p: p["names"].update(vi=["ph\x00ở"]),
        lambda p: p["names"].update(vi=["x" * 81]),
        lambda p: p.update(captions=[]),
        lambda p: p.update(captions=["a", "b"]),
        lambda p: p.update(captions=["x" * 241]),
    ],
)
def test_parse_refuses_any_deviation(mutate: Any) -> None:
    card = settings()
    payload: dict[str, Any] = {"names": names_payload(card), "captions": ["One caption."]}
    mutate(payload)
    with pytest.raises(ConceptCardError):
        parse_card_response(payload, settings=card, image_count=1)


def test_parse_refuses_a_non_object() -> None:
    with pytest.raises(ConceptCardError):
        parse_card_response(["names"], settings=settings(), image_count=0)


def content_of(**names: tuple[str, ...]) -> CardContent:
    card = settings()
    return CardContent(
        names=tuple((language, names.get(language, ())) for language in card.language_list),
        captions=(),
    )


def test_folded_collision_rejects_both_claimants_and_keeps_own_keyword() -> None:
    keywords = {"pho_bo": "Phở bò", "pho_ga": "Phở gà", "cau_vang": "Cầu Vàng"}
    cards = {
        # "Pho Bo" folds to the own keyword: kept. "Pho ga" folds to another keyword.
        "pho_bo": content_of(vi=("Pho Bo", "Pho ga"), en=("Golden noodle",)),
        # "golden noodle" is also claimed by another card: both lose it.
        "cau_vang": content_of(en=("Golden Bridge", "Golden  NOODLE")),
    }
    result = reject_folded_collisions(cards, keywords)
    assert result["pho_bo"][0].names_for("vi") == ("Pho Bo",)
    assert result["pho_bo"][0].names_for("en") == ()
    assert result["cau_vang"][0].names_for("en") == ("Golden Bridge",)
    reasons = {(item.value, item.reason) for item in result["pho_bo"][1]}
    assert reasons == {
        ("Pho ga", REJECT_FOLDED_COLLISION),
        ("Golden noodle", REJECT_FOLDED_COLLISION),
    }


def test_folded_collision_refuses_a_card_without_a_keyword() -> None:
    with pytest.raises(ConceptCardError):
        reject_folded_collisions({"ghost": content_of(en=("x",))}, {"pho_bo": "Phở bò"})


NAME = st.sampled_from(
    ["Phở bò", "pho bo", "PHO  BO", "Cầu Vàng", "cau vang", "nón lá", "Non La", "Alpha", "đá"]
)


@given(
    st.dictionaries(
        st.sampled_from(["a", "b", "c"]), st.lists(NAME, max_size=3, unique=True), min_size=1
    ),
    st.randoms(use_true_random=False),
)
def test_folded_collision_is_order_free_and_leaves_no_shared_fold(
    assignment: dict[str, list[str]], rng: Any
) -> None:
    keywords = {"a": "alpha", "b": "beta", "c": "gamma", "d": "Phở bò", "e": "da"}
    cards = {cid: content_of(vi=tuple(names)) for cid, names in assignment.items()}
    shuffled = list(cards.items())
    rng.shuffle(shuffled)
    first = reject_folded_collisions(cards, keywords)
    second = reject_folded_collisions(dict(shuffled), keywords)
    assert {k: v[0] for k, v in first.items()} == {k: v[0] for k, v in second.items()}
    # Invariant: a kept name's fold is claimed by no other concept's keyword or input name.
    for concept_id, (content, rejected) in first.items():
        others = {folded_key(keywords[other]) for other in keywords if other != concept_id}
        others |= {
            folded_key(name)
            for other, names in assignment.items()
            if other != concept_id
            for name in names
        }
        assert not {folded_key(name) for name in content.names_for("vi")} & others
        assert len(content.names_for("vi")) + len(rejected) == len(assignment[concept_id])


def test_self_retrieval_keeps_only_unique_rank_one_names() -> None:
    scores = {
        "good": {"own": 0.9, "other": 0.5},
        "tie": {"own": 0.7, "other": 0.7},
        "lost": {"own": 0.4, "other": 0.8},
        "missing": {"other": 0.8},
        "nan": {"own": 0.9, "other": float("nan")},
    }
    assert self_retrieval_rejections("own", scores, 1) == {"tie", "lost", "missing", "nan"}
    content, rejected = apply_rejections(
        content_of(en=("good", "tie")), {"tie"}, REJECT_SELF_RETRIEVAL
    )
    assert content.names_for("en") == ("good",)
    assert [item.as_record() for item in rejected] == [
        {"field": "names.en", "value": "tie", "reason": REJECT_SELF_RETRIEVAL}
    ]


def test_self_retrieval_max_rank_counts_ties_against_the_name() -> None:
    scores = {
        "second": {"own": 0.7, "a": 0.8, "b": 0.6},
        "third_tied": {"own": 0.7, "a": 0.8, "b": 0.7},
        "fourth": {"own": 0.5, "a": 0.8, "b": 0.7, "c": 0.6},
        "missing": {"a": 0.8},
    }
    assert self_retrieval_rejections("own", scores, 2) == {"third_tied", "fourth", "missing"}
    assert self_retrieval_rejections("own", scores, 3) == {"fourth", "missing"}
    assert self_retrieval_rejections("own", scores, 4) == {"missing"}
    for bad in (0, True, 1.0):
        with pytest.raises(ValueError):
            self_retrieval_rejections("own", scores, bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "3"])
def test_invalid_self_retrieval_max_rank_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError):
        settings(self_retrieval_max_rank=value)


def test_the_self_retrieval_rank_is_accept_only() -> None:
    assert settings().self_retrieval_max_rank == 1
    changed = settings(self_retrieval_max_rank=3)
    assert changed.self_retrieval_max_rank == 3
    # Bound by the accepted manifest instead, so it never orphans generated cards.
    assert changed.digest() == settings().digest()


def test_card_failure_names_the_first_language_without_a_name() -> None:
    card = settings()
    full = content_of(**{language: ("n" + language,) for language in card.language_list})
    assert card_failure(full, card) is None
    partial = content_of(
        **{language: ("n",) for language in card.language_list if language != "ja"}
    )
    assert card_failure(partial, card) == f"{FAIL_LANGUAGE_WITHOUT_NAME}:ja"


def test_semantic_text_v4_adds_names_folded_copies_and_captions() -> None:
    card = settings()
    content = CardContent(
        names=tuple(
            (language, {"vi": ("Phở bò", "Phở Hà Nội"), "en": ("Beef pho",)}.get(language, ()))
            for language in card.language_list
        ),
        captions=("A bowl of pho.", "A bowl of pho."),
    )
    assert folded_copies(content, card) == (("vi-folded", ("pho bo", "pho ha noi")),)
    text = semantic_text_v4(
        "Phở bò\nDescription: noodle soup", content, settings=card, existing_names=["phở bò"]
    )
    assert text == (
        "Phở bò\nDescription: noodle soup\n"
        "Names (vi): Phở Hà Nội\n"
        "Names (en): Beef pho\n"
        "Names (vi-folded): pho bo; pho ha noi\n"
        "Image: A bowl of pho."
    )
    # An already folded name gets no copy; no language means no folded line.
    plain = CardContent(names=(("vi", ("pho",)),), captions=())
    assert folded_copies(plain, card) == ()


def test_semantic_text_v4_refuses_overflow_and_an_empty_base() -> None:
    card = settings()
    with pytest.raises(TextProjectionError):
        semantic_text_v4("", content_of(), settings=card, existing_names=[])
    with pytest.raises(TextProjectionError):
        semantic_text_v4(
            "x" * MAX_PROJECTION_CHARACTERS, content_of(en=("y",)), settings=card, existing_names=[]
        )


def test_input_hash_binds_concept_text_images_and_prompt() -> None:
    card = settings()
    base: dict[str, Any] = {
        "concept_id": "pho_bo",
        "keyword": "Phở bò",
        "description": "d",
        "image_sha256": [SHA],
        "settings": card,
    }
    digest = card_input_sha256(**base)
    for key, value in (("keyword", "Phở gà"), ("description", "e"), ("image_sha256", [])):
        assert card_input_sha256(**{**base, key: value}) != digest
    assert (
        card_input_sha256(
            **{**base, "settings": settings(language_list=["en"], folded_copy_languages=[])}
        )
        != digest
    )


def make_card(card: ConceptCardSettings, **changes: Any) -> ConceptCard:
    values: dict[str, Any] = {
        "concept_id": "pho_bo",
        "route": "local_vlm",
        "model_id": "qwen35-2b",
        "model_revision": "f" * 40,
        "prompt_revision": card.prompt_revision,
        "prompt_sha256": card.prompt_sha256,
        "input_sha256": SHA,
        "settings_sha256": card.digest(),
        "status": "accepted",
        "failure_reason": None,
        "content": content_of(vi=("Phở bò",)),
        "neighbours": ("pho_ga",),
        "rejections": (),
        "attempts": 1,
    }
    values.update(changes)
    return ConceptCard(**values)


def test_card_record_round_trips_and_binds_settings() -> None:
    card = settings()
    record = make_card(card).as_record()
    assert record["schema"] == CARD_SCHEMA_VERSION and record["generated"] is True
    loaded = load_card_record(json.loads(json.dumps(record)), settings=card)
    assert loaded.as_record() == record
    with pytest.raises(ConceptCardError, match="settings_mismatch"):
        load_card_record(record, settings=settings(max_names_per_language=2))
    for key, value in (("generated", False), ("schema", "concept_card_v0"), ("route", "cloud")):
        with pytest.raises(ConceptCardError):
            load_card_record({**record, key: value}, settings=card)
    with pytest.raises(ConceptCardError):
        load_card_record({**record, "neighbours": ["a b"]}, settings=card)
    with pytest.raises(ConceptCardError):
        load_card_record({k: v for k, v in record.items() if k != "attempts"}, settings=card)


@pytest.mark.parametrize(
    "changes",
    [
        {"concept_id": "a b"},
        {"input_sha256": "x"},
        {"status": "failed"},
        {"failure_reason": "no_valid_response"},
        {"status": "failed", "failure_reason": 3},
        {"status": "failed", "failure_reason": "no_valid_response"},
        {"model_id": ""},
        {"attempts": -1},
        {"attempts": True},
    ],
)
def test_inconsistent_card_records_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ConceptCardError):
        make_card(settings(), **changes)


def test_a_failed_card_carries_no_text() -> None:
    card = settings()
    failed = make_card(card, status="failed", failure_reason="x", content=content_of())
    assert failed.as_record()["names"]["vi"] == []


def selection(roles: dict[str, str]) -> VlmSelectionSettings:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))["vlm"]
    raw["roles"] = roles
    return VlmSelectionSettings.model_validate(raw)


def test_concept_cards_role_is_optional_and_refused_when_absent() -> None:
    provider = "qwen-requirement-planner"
    without = selection({"planner": provider, "prompt_enhancer": provider})
    with pytest.raises(UnsupportedVlmSetupError, match="concept_cards_role_not_configured"):
        without.descriptor("concept_cards")
    assert "concept_cards" not in without.model_dump()["roles"]
    chosen = selection(
        {"planner": provider, "prompt_enhancer": provider, "concept_cards": provider}
    )
    assert chosen.descriptor("concept_cards").provider_id == provider
    with pytest.raises(ValidationError):
        selection({"planner": provider, "prompt_enhancer": provider, "concept_cards": "missing"})
