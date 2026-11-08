"""Decisions 628-631: model readings, with no prose heuristics around them."""

import inspect
import os
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.generation_keyword_gate import generation_subject_refusal
from image_correction.generation_untrusted_keywords import _subject
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.sam_count_route import english_concept
from image_correction.text_check import extract_prompt_excerpt
from image_correction.text_expectations import plan_text_expectations

# Explicit audit-only environment: normal collection must not change other tests' network policy.
pytest_plugins = (
    ["tests.support.audit_a1_no_network"]
    if "tests.support.network_guard" in os.environ.get("PYTEST_PLUGINS", "").split(",")
    else []
)


def test_a00_source_origin():
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(os.environ["PYTHONPATH"]).resolve())
    )


def test_f9_distinct_accented_obligations_survive_strict_planning():
    result = plan_text_expectations(
        ledger=None,
        prompt='Render "ma" and "má"',
        request_texts=("ma", "má"),
        max_expected_texts=8,
        max_expected_text_characters=200,
    )
    assert result.status == "expectations"
    assert tuple(item.text for item in result.texts) == ("ma", "má")


def test_f2_equal_spelling_does_not_veto_model_translation():
    class TranslationDouble:
        """One labelled valid model reply, bound by the real conversion implementation."""

        def request_validated(self, *, validator, **kwargs):
            return SimpleNamespace(
                value=validator({"english_noun_phrase": "taco"}),
                raw_responses=(SimpleNamespace(sha256="e" * 64),),
            )

    arguments = {
        "job_id": "job-1",
        "entity": "taco",
        "languages": frozenset({"es"}),
        "client": TranslationDouble(),
        "vlm_identity_sha256": "d" * 64,
        "owner_run_id": "run-1",
        "timeout_seconds": 30.0,
        "verbatim_languages": frozenset({"en"}),
    }
    # Baseline API adapter only: reproduce Sol's distance=0 on pre-migration source bytes.
    if "copy_max_distance" in inspect.signature(english_concept).parameters:
        arguments["copy_max_distance"] = 0
    record = english_concept(**arguments)
    assert record.phrase == "taco" and record.refusal is None


@pytest.mark.parametrize("subject", ["F-16 aircraft", "iPhone 15", "東京タワー tower"])
def test_f7_model_subject_is_not_stripped_or_vetoed_by_shape(subject):
    assert _subject(subject) == subject
    assert generation_subject_refusal(subject) is None


def test_f8_literal_reference_number_is_not_a_code_tag():
    assert prompt_image_indexes("Render the literal words reference 2 on the sign") == ()


def test_f1_bound_blue_cup_choice_is_not_red_vase_token_overlap():
    from image_correction import variant_selection as variants

    kwargs = {"prompt": "Use a blue cup beside a red vase", "tie_rule": "highest_ranked"}
    if "reading" in inspect.signature(variants.select_variant).parameters:
        kwargs["reading"] = variants.VariantReading("blue cup", "selected", "blue", ())
    else:
        kwargs["denied"] = ()  # Frozen-baseline API adapter, not a runtime fallback.
    result = variants.select_variant([("r1", "red"), ("r2", "red"), ("b1", "blue")], **kwargs)
    assert result.keep == {"b1"}


def test_f3_model_quote_is_not_raw_keyword_window_overflow():
    from image_correction.concept_mentions import normalize_query, word_windows

    kwargs = {"max_windows": 1}
    if "model_quotes" in inspect.signature(word_windows).parameters:
        kwargs["model_quotes"] = ("red car",)
    else:
        kwargs.update(max_words=1, max_unspaced_characters=1, include_whole_prompt=False)
    plan = word_windows(normalize_query("red car"), **kwargs)
    assert plan.refusal is None and tuple(item.text for item in plan.windows) == ("red car",)


def test_f6_negated_person_identity_is_not_name_list_admission():
    from image_correction import likeness_block as likeness

    if hasattr(likeness, "likeness_refusal"):
        model = SimpleNamespace(
            complete=True,
            identities=(
                SimpleNamespace(kind="person", named=True, polarity="negated", quote="Alice"),
            ),
        )
        refused = likeness.likeness_refusal(enabled=True, intent=model) is not None
    else:
        refused = bool(likeness.matching_names(("Alice",), "Do not depict Alice"))
    assert not refused


@pytest.mark.parametrize("quote", [" ma ", '"ma"', "MA", "má", "\U0001d426a"])
def test_quote_binding_does_not_strip_or_fold_model_evidence(quote):
    assert extract_prompt_excerpt("ma", quote).excerpt is None


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=1))
def test_quote_binding_is_exact_nfc_only(quote):
    # An explicit requested string is already structured data, including its punctuation.
    result = extract_prompt_excerpt(quote, quote)
    if not any(unicodedata.category(char) == "Cf" for char in quote):
        assert result.excerpt is not None
        assert result.excerpt.text == unicodedata.normalize("NFC", quote)


@pytest.mark.parametrize("subject", ["a  cat", " B52 ", "Tokyo 101", "\u00e9", "e\u0301"])
def test_routed_subject_binding_preserves_exact_nfc(subject):
    from image_correction.generation_references import _subject_noun

    assert _subject_noun(subject) == unicodedata.normalize("NFC", subject)


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",))))
def test_legacy_spelling_api_has_only_exact_nfc_identity(text):
    from image_correction.unicode_folding import fold_spelling

    assert fold_spelling(text) == unicodedata.normalize("NFC", text)
