"""The merged call states the counted noun like the planner call does (T-LANG-MODEL-FIRST G2i).

A merged plan in ``language_fields: required`` mode is wire-v13: its items may carry
``count_noun_quote``, and the reply goes through the same mint check as a planner reply
(``attach_language_record``), so a merged count in any language binds the noun SAM is asked about.
The languages are fixtures of the claim, not rules of the code: no word list is read here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import merged_vlm_contract, merged_vlm_service
from image_correction.language_fields import attach_language_record, ledger_count_readings
from image_correction.merged_vlm_contract import (
    MERGED_VLM_TEMPLATE_ID,
    MERGED_VLM_TEMPLATE_ID_V2,
    MERGED_VLM_TEMPLATE_SHA256_V2,
    MergedVlmLimits,
    build_merged_request,
    merged_template_sha256,
    render_merged_request,
    template_identity,
    validate_merged_payload,
)
from image_correction.planner_wire_schema import PLANNER_WIRE_SCHEMA_REVISION
from image_correction.prompt_segments import nfc_occurrences
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    ledger_from_planner_payload,
)

LIMITS = MergedVlmLimits(
    max_concepts_per_call=4, description_max_characters=200, max_reason_characters=200
)
MAX_QUOTE = 64

# (language tag, prompt, the number as written, the noun quote)
ROWS = [
    ("en", "3 cats", "3", "cats"),
    ("vi", "3 con mèo", "3", "con mèo"),
    ("de", "drei Katzen", "drei", "Katzen"),
    ("ru", "3 кошки", "3", "кошки"),
    ("tr", "3 kedi", "3", "kedi"),
    ("zh", "三只猫", "三只", "猫"),
    ("ar", "٣ قطط", "٣", "قطط"),
    # A mixed prompt: Vietnamese frame, English noun.
    ("vi-en", "3 con cat", "3", "con cat"),
]
IDS = [row[0] for row in ROWS]


def original(prompt: str) -> Any:
    return build_prompt_envelope(
        prompt_id="merged-noun",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def request(prompt: str, *, language_fields: bool = True, plan_required: bool = True) -> Any:
    return build_merged_request(
        original(prompt),
        (),
        mode="edit",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=plan_required,
        limits=LIMITS,
        language_fields=language_fields,
    )


def reply_payload(prompt: str, number: str, noun: str | None, tag: str = "und") -> dict[str, Any]:
    item: dict[str, Any] = {
        "atomic": True,
        "segment": 0,
        "kind": "entity",
        "excerpt": prompt,
        "polarity": "affirmative",
        "count_basis": "total",
        "count_value": 3,
        "count_unit": "single",
        "count_quote": number,
    }
    if noun is not None:
        item["count_noun_quote"] = noun
    return {
        "contract_version": "merged-vlm-v5",
        "plan": {
            "coverage_complete": True,
            "requirements": [item],
            "non_visual": [],
            "source_selectors": [],
            "language": [tag],
        },
        "concepts": [],
        "prompt": prompt,
        "image_references": [],
        "intent": {"complete": True, "identities": [], "variants": []},
    }


def minted_noun(prompt: str, payload: dict[str, Any]) -> tuple[str, ...]:
    """The nouns the merged plan's ledger carries after the planner path's own mint check."""

    merged = request(prompt)
    reply = validate_merged_payload(payload, merged, reply_sha256="0" * 64)
    assert reply.plan is not None
    source = original(prompt)
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=source,
        enhanced=None,
        payload=reply.plan,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="merged-vlm",
        attempts=(),
        order_verdicts=None,
    )
    ledger = attach_language_record(ledger, reply.plan, source, max_quote_characters=MAX_QUOTE)
    return tuple(reading.noun for reading in ledger_count_readings(ledger).values() if reading.noun)


def test_the_intent_contract_has_distinct_required_and_base_templates() -> None:
    assert MERGED_VLM_TEMPLATE_ID_V2 == "merged_vlm_v27"
    assert MERGED_VLM_TEMPLATE_ID == "merged_vlm_v26"
    # n7fix8: v24 and v25 keep the digests their stored evidence was written under.
    assert template_identity("merged_vlm_v24") == (
        "merged_vlm_v24",
        "4ae57165aa77668dd16d6ad6521943953bec7300419d39c542d328de37417dbb",
    )
    assert template_identity("merged_vlm_v25") == (
        "merged_vlm_v25",
        "0bc5579a51f3c96f76eab1431cb0867817a7eaae34b78441f215d8fb1c3f85b0",
    )
    # n7fix7: v22 and v23 keep the digests their stored evidence was written under.
    assert template_identity("merged_vlm_v22") == (
        "merged_vlm_v22",
        "9c964ed010d73307e87efbb171583f71bc921105fe08ae864da55a0f1b919607",
    )
    assert template_identity("merged_vlm_v23") == (
        "merged_vlm_v23",
        "a5716fed086bf76d0d6520e7807c50b7ff4d8a45aab8daa50fc83239515469f1",
    )
    # n7fix6: v20 and v21 keep the digests their stored evidence was written under.
    assert template_identity("merged_vlm_v20") == (
        "merged_vlm_v20",
        "f14464b7e7a1f11be4d2a28dc44d16f04ec0a0026e262d41cb337be74a13b21f",
    )
    assert template_identity("merged_vlm_v21") == (
        "merged_vlm_v21",
        "086a86ae6a93f75702e2f147dec1bfe3c668839db09e18ed94b665d7ae97bf53",
    )
    assert template_identity("merged_vlm_v15") == (
        "merged_vlm_v15",
        "7b8e84f8f045385a8f73abcc36fbf80e05d9182b944cebc865349a285e566cbd",
    )
    assert template_identity("merged_vlm_v17") == (
        "merged_vlm_v17",
        "7d6a39f6bd649e0febc3acd10e3e59ae4e3b58d7d5497a2e0bcf3cf4c10dbac0",
    )
    assert template_identity("merged_vlm_v18") == (
        "merged_vlm_v18",
        "ed75d3a91e1fedd73c3a1b96b5b10dac7f422484ea40afaf33b6e991339a2c37",
    )
    assert template_identity("merged_vlm_v19") == (
        "merged_vlm_v19",
        "e9f45f9bcd0179d350113d59effb2b142a197b75f30784b7b900a36799667df8",
    )
    assert (
        MERGED_VLM_TEMPLATE_SHA256_V2
        == "d89043d32981c77a0e5dae753a4a427c2d507524c5d1e3c6894a54f7c7e0fb38"
    )
    assert merged_template_sha256(False) != MERGED_VLM_TEMPLATE_SHA256_V2
    for retired in (
        "merged_vlm_v03",
        "merged_vlm_v04",
        "merged_vlm_v05",
        "merged_vlm_v06",
        "merged_vlm_v07",
        "merged_vlm_v08",
        "merged_vlm_v09",
        "merged_vlm_v10",
        "merged_vlm_v11",
        "merged_vlm_v12",
        "merged_vlm_v13",
        "merged_vlm_v14",
    ):
        with pytest.raises(ValueError, match="unknown"):
            template_identity(retired)


@pytest.mark.parametrize(("lang", "prompt", "number", "noun"), ROWS, ids=IDS)
def test_the_merged_wire_is_v14_and_asks_for_the_noun(
    lang: str, prompt: str, number: str, noun: str
) -> None:
    rendered = render_merged_request(request(prompt))
    payload = json.loads(rendered.user_text)
    assert payload["output_schema_revision"] == "merged-vlm-v5+requirement-planner-wire-v15"
    branches = payload["output_schema"]["properties"]["plan"]["properties"]["requirements"][
        "items"
    ]["anyOf"]
    assert branches and all("count_noun_quote" in branch["properties"] for branch in branches)
    assert "count_noun_quote" in rendered.system_text
    assert PLANNER_WIRE_SCHEMA_REVISION in rendered.system_text
    assert rendered.prompt_revision == MERGED_VLM_TEMPLATE_ID_V2


@pytest.mark.parametrize(("lang", "prompt", "number", "noun"), ROWS, ids=IDS)
def test_mode_off_keeps_the_noun_off_the_merged_wire(
    lang: str, prompt: str, number: str, noun: str
) -> None:
    rendered = render_merged_request(request(prompt, language_fields=False))
    assert "count_noun_quote" not in rendered.user_text
    assert "count_noun_quote" not in rendered.system_text
    assert rendered.prompt_revision == MERGED_VLM_TEMPLATE_ID
    assert PLANNER_WIRE_SCHEMA_REVISION in rendered.user_text


@pytest.mark.parametrize(("lang", "prompt", "number", "noun"), ROWS, ids=IDS)
def test_a_merged_reply_mints_its_noun_in_every_language(
    lang: str, prompt: str, number: str, noun: str
) -> None:
    assert minted_noun(prompt, reply_payload(prompt, number, noun, lang)) == (noun,)


@pytest.mark.parametrize(("lang", "prompt", "number", "noun"), ROWS, ids=IDS)
def test_a_merged_reply_without_a_noun_reads_none(
    lang: str, prompt: str, number: str, noun: str
) -> None:
    # A reply that leaves the optional field out stays an ENTITY-text binding (fail closed for SAM).
    assert minted_noun(prompt, reply_payload(prompt, number, None, lang)) == ()


@pytest.mark.parametrize(
    ("prompt", "number", "noun"),
    [
        # Absent from the item: another noun is not a span of it.
        ("3 cats", "3", "dogs"),
        # Not an exact NFC span: case differs, or equal only under NFKC.
        ("3 cats", "3", "Cats"),
        ("3 cats", "3", "ｃａｔｓ"),  # noqa: RUF001 (fullwidth on purpose)
        # Ambiguous: two occurrences of the noun in the item.
        ("3 cats, 4 cats", "3", "cats"),
    ],
)
def test_a_merged_noun_that_fails_the_mint_check_binds_nothing(
    prompt: str, number: str, noun: str
) -> None:
    assert minted_noun(prompt, reply_payload(prompt, number, noun)) == ()


def test_the_merged_service_mints_through_the_one_planner_path() -> None:
    # One implementation of the check: the merged service calls ``attach_language_record`` (the
    # planner path's mint) and neither merged module carries a noun check of its own.
    source = Path(merged_vlm_service.__file__).read_text(encoding="utf-8")
    assert "attach_language_record(" in source
    for module in (merged_vlm_service, merged_vlm_contract):
        text = Path(module.__file__).read_text(encoding="utf-8")
        assert "_noun_problem" not in text and "count_noun_not_in_item" not in text


def test_a_noun_under_mode_off_is_refused_not_kept() -> None:
    payload = reply_payload("3 cats", "3", "cats")
    merged = request("3 cats", language_fields=False)
    with pytest.raises(Exception, match="plan_invalid"):
        validate_merged_payload(payload, merged, reply_sha256="0" * 64)


@pytest.mark.parametrize(
    ("prompt", "number", "noun"),
    [
        # Decision 644: the noun may name more than any entity label; the only rule is one exact
        # NFC span of the item, so a more specific noun binds as written.
        ("3 red cats", "3", "red cats"),
        ("3 con mèo đen", "3", "con mèo đen"),
        # The exact-span rule has no word edge and no number rule (decisions 631, 576): the
        # model's quote is data, so these bind exactly as quoted.
        ("3 cupcakes", "3", "cup"),
    ],
)
def test_a_merged_noun_that_is_one_exact_span_binds_as_quoted(
    prompt: str, number: str, noun: str
) -> None:
    assert minted_noun(prompt, reply_payload(prompt, number, noun)) == (noun,)


@pytest.mark.parametrize(
    ("prompt", "number", "noun"), [("3 cats", "3", "3 cats"), ("three cats", "three", "three cats")]
)
def test_a_merged_noun_overlapping_the_count_quote_binds_nothing(
    prompt: str, number: str, noun: str
) -> None:
    # Decision 940: the verifier is shown the noun, so a noun that carries the quantity is refused.
    assert minted_noun(prompt, reply_payload(prompt, number, noun)) == ()


@given(
    noun=st.text(min_size=1, max_size=12).filter(lambda text: text.strip() == text),
)
def test_a_merged_noun_never_binds_unless_it_is_one_exact_span_of_the_item(noun: str) -> None:
    prompt = "3 cats and a hat"
    payload = reply_payload(prompt, "3", noun)
    try:
        nouns = minted_noun(prompt, payload)
    except Exception:  # a refused reply binds nothing
        return
    for bound in nouns:
        assert bound == noun
        assert len(nfc_occurrences(prompt, bound)) == 1
