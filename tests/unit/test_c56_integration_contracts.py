"""Integration regressions with explicitly declared model fields; CPU doubles only."""

from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.language_fields import CountReading
from tests.unit import count_qualification_doubles as counts


def test_source_origin() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


@given(st.text())
def test_carrier_uses_declared_ids_independently_of_prompt_words(text: str) -> None:
    plan = {"requirements": [{"id": "req-1", "text": text}]}
    reading = CountReading("total", 7, None, "single", False, "apples")
    fields = counts.fixture_carrier_fields(plan, ("en",), readings={"req-1": reading})
    assert fields["count_readings"] == [
        {
            "requirement_id": "req-1",
            "basis": "total",
            "value": 7,
            "unit": "single",
            "digit_bound": False,
            "noun_quote": "apples",
        }
    ]


def test_missing_model_reading_is_not_reconstructed_from_a_known_fixture_sentence() -> None:
    plan = {"requirements": [{"id": "req-1", "text": "two apples"}]}
    fields = counts.fixture_carrier_fields(plan, ("en",), readings={})
    assert fields["count_readings"] == []


def test_carrier_refuses_implicit_readings_and_prose_keys() -> None:
    plan = {"requirements": [{"id": "req-1", "text": "two apples"}]}
    with pytest.raises(TypeError):
        cast(Any, counts.fixture_carrier_fields)(plan, ("en",))
    with pytest.raises(ValueError):
        counts.fixture_carrier_fields(
            plan,
            ("en",),
            readings={"two apples": CountReading("total", 2, None, "single", False, "apples")},
        )


def test_carrier_wrappers_preserve_explicit_model_fields() -> None:
    plan = {"requirements": [{"id": "req-1", "text": "unrelated prose"}]}
    readings = {"req-1": CountReading("total", 3, None, "single", False, "cups")}
    request = {"reviewed_plan": {"plan": plan}, "evidence": {"test_binding": "explicit"}}
    result = counts.with_english_request(request, ("fr",), readings=readings)
    assert result["evidence"]["count_languages"] == ["fr"]
    assert result["evidence"]["count_readings"][0]["value"] == 3
    assert result["evidence"]["test_binding"] == "explicit"


def test_verifier_status_double_refuses_a_prompt_classifier_callback() -> None:
    with pytest.raises(ValueError, match="request-ID"):
        counts.ScriptedVerifier({}, status=cast(Any, lambda _text: None))


def test_lmf_oracle_transports_only_an_explicit_count_noun() -> None:
    from scripts import lmf1_scoring as scoring

    label: dict[str, Any] = {
        "basis": "total",
        "value": 2,
        "unit": "single",
        "quote": "Two",
        "noun_quote": "birds",
    }
    row: dict[str, Any] = {
        "id": "labelled-noun",
        "prompt": "Two birds",
        "langs": ["en"],
        "items": [
            {"role": "count", "start": 0, "end": 9, "polarity": "affirmative", "count": label}
        ],
    }
    payload = scoring.oracle_payload(row)
    assert payload.requirements[0].count_noun_quote == "birds"
    prediction = scoring.make_prediction(
        row["id"], row["prompt"], payload.model_dump_json(), max_quote_characters=37
    )
    assert prediction.evaluation is not None
    assert prediction.evaluation.items[0].status.value == "ok"
    del label["noun_quote"]
    missing = scoring.oracle_payload(row)
    assert missing.requirements[0].count_noun_quote is None
    refused = scoring.make_prediction(
        row["id"], row["prompt"], missing.model_dump_json(), max_quote_characters=37
    )
    assert refused.evaluation is not None
    assert "count_noun_missing" in refused.evaluation.items[0].reasons
