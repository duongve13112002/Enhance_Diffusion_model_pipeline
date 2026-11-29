"""Unicode, encodability and text safety of the merged call (R3-MERGED-VLM M3a).

Pre-mortem attack class 3 of ``.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md`` and the carried
findings D1 to D4. Invariant under test: a text no UTF-8 writer, hash or evidence file can hold
(a lone surrogate) is a closed refusal and never a codec error, in every prompt format and whatever
the ``merged_vlm`` mode; every free-text field of the call refuses the control and invisible
classes it has no use for and lets letters of every language through.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_planning import generation_prompt_envelope
from image_correction.merged_vlm_contract import (
    MergedReplyError,
    MergedRequestError,
    MergedVlmLimits,
    RetrievedConcept,
    _text_is_safe,
    build_merged_request,
    parse_merged_reply,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from tests.unit.merged_vlm_service_doubles import natural

LONE_SURROGATES = ["\ud800", "\udbff", "\udc00", "\udfff"]
LIMITS = MergedVlmLimits(8, 600, 160)
# Built from code points so the source stays free of ambiguous and invisible characters.
LINE_SEPARATOR = chr(0x2028)
PARAGRAPH_SEPARATOR = chr(0x2029)
ZERO_WIDTH_SPACE = chr(0x200B)
ZERO_WIDTH_NON_JOINER = chr(0x200C)
ZERO_WIDTH_JOINER = chr(0x200D)
RIGHT_TO_LEFT_OVERRIDE = chr(0x202E)
POP_DIRECTIONAL = chr(0x202C)
FIRST_STRONG_ISOLATE = chr(0x2068)
TAG_LATIN_A = chr(0xE0041)
NEXT_LINE = chr(0x85)
MULTILINGUAL = {
    "vietnamese": "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng",
    "thai": "ไม่เอาแมว เอาหมา",
    "chinese": "一个穿着越南五身袄的男人正在吃牛肉河粉",
    "japanese": "赤い帽子をかぶった猫",
    "cyrillic": "Мальчик держит миску супа",
    "arabic_joiner": "می" + ZERO_WIDTH_NON_JOINER + "خواهم",
    "hindi_joiner": "क" + ZERO_WIDTH_JOINER + "ष",
}


def _request(prompt: str = "a red cat", concepts: tuple[RetrievedConcept, ...] = ()) -> Any:
    return build_merged_request(
        natural(prompt),
        concepts,
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=LIMITS,
    )


CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")


def _reply(*, reason: str = "the user asked for it", prompt: str = "a red cat") -> str:
    return json.dumps(
        {
            "contract_version": "merged-vlm-v5",
            "concepts": [{"concept_id": "cat_c", "reason": reason, "verdict": "wanted"}],
            "prompt": prompt,
            "image_references": [],
            "intent": {"complete": True, "identities": [], "variants": []},
        }
    )


def _parse(content: str) -> Any:
    return parse_merged_reply(content, _request(concepts=(CAT,)), max_response_bytes=65_536)


# ----------------------------------------------------------------------------- D4 envelope


@pytest.mark.parametrize("surrogate", LONE_SURROGATES)
@pytest.mark.parametrize("declared", list(PromptFormat))
def test_build_prompt_envelope_lone_surrogate_raises_closed_value_error_all_modes(
    surrogate: str, declared: PromptFormat
) -> None:
    for text in (f"Portrait of a child {surrogate} in Hanoi", surrogate, "entity:cat" + surrogate):
        with pytest.raises(ValueError, match=r"^prompt is not valid text$") as caught:
            build_prompt_envelope(
                prompt_id="job-1-original",
                role=PromptRole.ORIGINAL,
                raw_content=text,
                declared_format=declared,
            )
        assert not isinstance(caught.value, UnicodeError)


@pytest.mark.parametrize("surrogate", LONE_SURROGATES)
def test_the_generation_envelope_refuses_a_lone_surrogate_with_the_same_closed_error(
    surrogate: str,
) -> None:
    with pytest.raises(ValueError, match=r"^prompt is not valid text$") as caught:
        generation_prompt_envelope("job-1", PromptRole.ORIGINAL, f"a red cat {surrogate}")

    assert not isinstance(caught.value, UnicodeError)


def test_valid_prompts_with_astral_and_combining_text_are_unchanged_by_the_refusal() -> None:
    for text in ("a red cat", "emoji " + chr(0x1F431), "e" + chr(0x301), *MULTILINGUAL.values()):
        envelope = build_prompt_envelope(
            prompt_id="job-1-original",
            role=PromptRole.ORIGINAL,
            raw_content=text,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
        assert envelope.raw_content == text


# ----------------------------------------------------------------------------- D1, D2, D3 names


@pytest.mark.parametrize("separator", [LINE_SEPARATOR, PARAGRAPH_SEPARATOR, "\n", "\r", NEXT_LINE])
def test_concept_name_refuses_line_and_paragraph_separators(separator: str) -> None:
    with pytest.raises(MergedRequestError, match="request_text"):
        RetrievedConcept("c1", f"Ao Dai{separator}Traditional")


@pytest.mark.parametrize(
    "name",
    [
        ZERO_WIDTH_SPACE + ZERO_WIDTH_NON_JOINER + ZERO_WIDTH_JOINER,
        chr(0x2060),
        RIGHT_TO_LEFT_OVERRIDE,
        " " + ZERO_WIDTH_SPACE + chr(0xA0),
        chr(0x3000),
    ],
)
def test_concept_name_of_only_invisible_characters_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match=r"request_text|a concept needs a name"):
        RetrievedConcept("c1", name)


def test_concept_name_keeps_the_joiners_a_script_needs() -> None:
    for name in ("Khan Dong", MULTILINGUAL["arabic_joiner"], MULTILINGUAL["hindi_joiner"]):
        assert RetrievedConcept("c1", name).name == name


def test_concept_name_length_strictly_enforces_200_character_boundary() -> None:
    assert RetrievedConcept("c1", "n" * 200).name == "n" * 200
    for size in (201, 1_000):
        with pytest.raises(MergedRequestError, match="request_text"):
            RetrievedConcept("c1", "n" * size)
    # Surrounding whitespace is not part of the label: 200 characters plus padding passes.
    assert RetrievedConcept("c1", "  " + "n" * 200 + "  ").name.strip() == "n" * 200


@pytest.mark.parametrize("field", ["name", "description"])
def test_tag_characters_hide_text_and_are_refused_in_every_concept_field(field: str) -> None:
    values = {"name": "Cat", "description": "A cat."}
    values[field] = values[field] + TAG_LATIN_A

    with pytest.raises(MergedRequestError, match="request_text"):
        RetrievedConcept("c1", values["name"], values["description"])


@pytest.mark.parametrize("surrogate", LONE_SURROGATES)
def test_a_lone_surrogate_in_a_concept_field_is_a_closed_request_refusal(surrogate: str) -> None:
    with pytest.raises(MergedRequestError, match="request_text"):
        RetrievedConcept("c1", "Cat" + surrogate)
    with pytest.raises(MergedRequestError, match="request_text"):
        RetrievedConcept("c1", "Cat", "A cat " + surrogate)


# ----------------------------------------------------------------------------- reply fields


@pytest.mark.parametrize(
    "reason",
    [
        f"User intends {RIGHT_TO_LEFT_OVERRIDE}excluded{POP_DIRECTIONAL} wanted",
        f"hidden{FIRST_STRONG_ISOLATE}text",
        f"zero{ZERO_WIDTH_SPACE}width",
        f"joined{ZERO_WIDTH_JOINER}reason",
        "line\nbreak",
        "carriage\rreturn",
        "tab\there",
        f"separator{LINE_SEPARATOR}here",
        f"tagged{TAG_LATIN_A}",
        "nul\x00byte",
        "escape\x1b[31m",
        "del\x7f",
        f"next{NEXT_LINE}line",
    ],
)
def test_reason_field_refuses_bidi_controls_zero_width_and_newlines(reason: str) -> None:
    with pytest.raises(MergedReplyError) as caught:
        _parse(_reply(reason=reason))

    assert caught.value.code == "concept_reason"


@pytest.mark.parametrize(
    "prompt",
    [
        "Steaming bowl of pho\x00with beef\x1b[31m",
        "bell\x07",
        "del\x7f",
        f"next{NEXT_LINE}line",
        "carriage\rreturn",
        f"tagged{TAG_LATIN_A}",
        "   ",
        "",
    ],
)
def test_reply_prompt_refuses_c0_controls_tag_characters_and_blank_text(prompt: str) -> None:
    with pytest.raises(MergedReplyError) as caught:
        _parse(_reply(prompt=prompt))

    assert caught.value.code == "prompt_invalid"


@pytest.mark.parametrize("surrogate", LONE_SURROGATES)
def test_reply_fields_refuse_escaped_lone_surrogates_with_a_closed_code(surrogate: str) -> None:
    escaped = "\\u" + f"{ord(surrogate):04x}"
    in_prompt = _reply().replace('"a red cat"', f'"a boy {escaped} with pho"')
    in_reason = _reply().replace('"the user asked for it"', f'"user said no {escaped}"')
    in_id = _reply().replace('"cat_c"', f'"cat_{escaped}"')

    for content, codes in (
        (in_prompt, {"prompt_invalid", "not_json"}),
        (in_reason, {"concept_reason", "not_json"}),
        (in_id, {"concept_id_set", "not_json"}),
    ):
        with pytest.raises(MergedReplyError) as caught:
            _parse(content)
        assert caught.value.code in codes
    # A raw surrogate in the reply text itself is never encodable.
    with pytest.raises(MergedReplyError) as caught:
        _parse(_reply().replace("a red cat", "a boy " + surrogate))
    assert caught.value.code == "not_json"


@pytest.mark.parametrize("script", sorted(MULTILINGUAL))
def test_valid_multilingual_unicode_scripts_pass_prompt_and_reason(script: str) -> None:
    text = MULTILINGUAL[script]
    # A reason may name any script a letter exists in; only invisible formatting is refused there.
    reason = text if script not in {"arabic_joiner", "hindi_joiner"} else "the user wrote a word"

    reply = _parse(_reply(reason=reason, prompt=text))

    assert reply.prompt == text and reply.judgements[0].reason == reason


# ----------------------------------------------------------------------------- property 3

FORBIDDEN_CONTROLS = ["\x00", "\x07", "\x1b", "\x7f", NEXT_LINE, "\x9f", "\r"]


@settings(max_examples=150, deadline=None)
@given(
    head=st.text(max_size=20),
    tail=st.text(max_size=20),
    bad=st.sampled_from([*LONE_SURROGATES, *FORBIDDEN_CONTROLS]),
    layout=st.sampled_from(["", "\n\t", "\n\t\r"]),
    invisible=st.booleans(),
)
def test_text_is_safe_rejects_all_lone_surrogates_and_unauthorized_controls(
    head: str, tail: str, bad: str, layout: str, invisible: bool
) -> None:
    text = head + bad + tail

    safe = _text_is_safe(text, layout=layout, invisible=invisible)

    if bad in LONE_SURROGATES or bad not in layout:
        assert not safe
    # Independent oracle for the converse: a safe text has none of the refused classes.
    if safe:
        assert all(character not in LONE_SURROGATES for character in text)
        assert all(
            (ord(character) >= 0x20 and not 0x7F <= ord(character) <= 0x9F) or character in layout
            for character in text
        )


@settings(max_examples=150, deadline=None)
@given(
    head=st.text(max_size=30),
    tail=st.text(max_size=30),
    surrogate=st.sampled_from(LONE_SURROGATES),
    declared=st.sampled_from(list(PromptFormat)),
)
def test_the_envelope_never_leaks_a_codec_error_for_a_lone_surrogate(
    head: str, tail: str, surrogate: str, declared: PromptFormat
) -> None:
    text = head + surrogate + tail
    try:
        build_prompt_envelope(
            prompt_id="job-1-original",
            role=PromptRole.ORIGINAL,
            raw_content=text,
            declared_format=declared,
        )
    except ValueError as error:
        assert not isinstance(error, UnicodeError)
        # Either the closed text refusal or a limit/blank refusal that came first; never a codec.
        assert "codec" not in str(error) and "surrogate" not in str(error)
    else:
        pytest.fail("a lone surrogate must never build an envelope")
