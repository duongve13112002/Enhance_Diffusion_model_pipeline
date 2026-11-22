"""Model identity/polarity drives the configured policy; labelled readings only."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import GenerationLikenessSettings, GenerationPipelineSettings
from image_correction.generation_pipeline import StageReviewError
from image_correction.likeness_block import (
    LIKENESS_REFUSAL_CODE,
    LIKENESS_UNVERIFIED_CODE,
    likeness_refusal,
)
from image_correction.merged_vlm_contract import IntentReading, validate_intent_reading
from tests.unit.generation_pipeline_doubles import ROOT, make_service, pipeline_settings


def reading(
    quote: str, polarity: str, *, kind: str = "person", named: bool = True
) -> IntentReading:
    return validate_intent_reading(
        {
            "complete": True,
            "identities": [{"kind": kind, "named": named, "quote": quote, "polarity": polarity}],
            "variants": [],
        },
        f"Do not depict {quote}",
    )


@pytest.mark.parametrize("quote", ["Alice", "Sơn Tùng M-TP", "東京2", "3OH!3", "أحمد"])
def test_model_negation_permits_a_named_person(quote: str) -> None:
    assert likeness_refusal(enabled=True, intent=reading(quote, "negated")) is None
    assert (
        likeness_refusal(enabled=True, intent=reading(quote, "affirmed")) == LIKENESS_REFUSAL_CODE
    )


def test_missing_incomplete_or_unknown_reading_requires_review() -> None:
    assert likeness_refusal(enabled=True, intent=None) == LIKENESS_UNVERIFIED_CODE
    intent = IntentReading(complete=False, identities=(), variants=())
    assert likeness_refusal(enabled=True, intent=intent) == LIKENESS_UNVERIFIED_CODE
    intent = reading("Alice", "affirmed").model_copy(update={"identities": ()})
    assert likeness_refusal(enabled=True, intent=intent) is None
    assert likeness_refusal(enabled=False, intent=None) is None


def test_place_or_unnamed_person_is_not_named_person_policy() -> None:
    assert likeness_refusal(enabled=True, intent=reading("Paris", "affirmed", kind="place")) is None
    assert (
        likeness_refusal(enabled=True, intent=reading("a person", "affirmed", named=False)) is None
    )


def test_policy_config_is_explicit_and_refuses_the_retired_name_list() -> None:
    assert GenerationLikenessSettings(block_named_persons=True).block_named_persons
    for values in ({}, {"block_named_persons": "true"}, {"block_named_persons": 0}):
        with pytest.raises(ValidationError):
            GenerationLikenessSettings.model_validate(values)
    with pytest.raises(ValidationError, match="retired"):
        GenerationLikenessSettings.model_validate(
            {"block_named_persons": False, "named_person_names": []}
        )


@pytest.mark.parametrize(
    "profile",
    [
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/external-sglang-qwen-image-2-1.example.yaml",
        "configs/qwen-image-2-1.example.yaml",
    ],
)
def test_profiles_declare_only_the_policy(profile: str) -> None:
    raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    assert raw["generation_pipeline"]["likeness"] == {"block_named_persons": False}


def test_missing_policy_section_is_refused() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))[
        "generation_pipeline"
    ]
    del raw["likeness"]
    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(raw)


def test_pipeline_propagates_missing_identity_to_review(tmp_path: Path) -> None:
    service = make_service(
        tmp_path,
        settings=pipeline_settings(likeness=GenerationLikenessSettings(block_named_persons=True)),
    )[0]
    with pytest.raises(StageReviewError, match=LIKENESS_UNVERIFIED_CODE):
        service._require_likeness_intent(SimpleNamespace(merged=None))
    for polarity, expected in (("negated", None), ("affirmed", LIKENESS_REFUSAL_CODE)):
        plan: Any = SimpleNamespace(
            merged=SimpleNamespace(
                call=SimpleNamespace(reply=SimpleNamespace(intent=reading("Alice", polarity)))
            )
        )
        if expected is None:
            service._require_likeness_intent(plan)
        else:
            with pytest.raises(StageReviewError, match=expected):
                service._require_likeness_intent(plan)
