"""R-261/631 replaces word-edge and width inference with exact NFC/model evidence."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.prompt_segments import (
    excerpt_is_ambiguous,
    excerpt_occurrences,
    locate_excerpt,
    segment_prompt,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    RequirementPlannerPayload,
    resolve_planner_payload,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]


def committed_profiles() -> list[Path]:
    result = []
    for path in tracked_configs(ROOT, "*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("requirement_planner"), dict):
            vision = data.get("vision")
            if (
                isinstance(vision, dict)
                and vision.get("context_size")
                and vision.get("server_parallel_slots")
            ):
                result.append(path)
    return result


PROFILES = committed_profiles()


def envelope(text: str):
    return build_prompt_envelope(
        prompt_id="wf_fix",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


@pytest.mark.parametrize(
    ("raw", "quote", "expected"),
    [
        ("carpet car", "car", (0, 7)),
        ("TEA CUP", "tea cup", ()),
        ("tea_cup", "tea cup", ()),
        ("aaaa", "aaa", (0, 1)),
        ("東京タワーtower", "tower", (5,)),
        ("cafe\u0301", "café", (0,)),
    ],
)
def test_only_exact_nfc_occurrences_bind(raw, quote, expected):
    segment = segment_prompt(envelope(raw))[0]
    found = excerpt_occurrences(raw, segment, quote)
    assert tuple(start for start, _ in found) == expected
    assert excerpt_is_ambiguous(raw, segment, quote) == (len(found) > 1)


@given(st.text(min_size=1).filter(lambda value: bool(value.strip())))
def test_quote_offsets_preserve_canonical_text(quote):
    from image_correction.prompt_segments import nfc_occurrences

    raw = "(" + unicodedata.normalize("NFD", quote) + ")"
    found = nfc_occurrences(raw, quote)
    assert found
    for start, end in found:
        assert unicodedata.normalize("NFC", raw[start:end]) == unicodedata.normalize("NFC", quote)


def test_model_dependencies_do_not_require_lexical_containment():
    original = envelope("cup blue")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "excerpt": "cup", "kind": "entity", "atomic": True},
                {
                    "segment": 0,
                    "excerpt": "blue",
                    "kind": "attribute",
                    "atomic": True,
                    "depends_on": [0],
                },
            ],
        }
    )
    bound, issues = resolve_planner_payload(original, payload)
    assert not any(item.blocking for item in issues)
    assert bound[1].explicit_dependencies == ((0, 3, bound[0].kind),)


def test_missing_model_dependency_declaration_reviews():
    original = envelope("blue cup")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "excerpt": "cup", "kind": "entity", "atomic": True},
                {"segment": 0, "excerpt": "blue", "kind": "attribute", "atomic": True},
            ],
        }
    )
    _, issues = resolve_planner_payload(original, payload)
    assert any(item.blocking and item.code == "binding_unbound" for item in issues)


@pytest.mark.parametrize("quote", ["car", "café", "F-16", "東京tower"])
def test_ambiguous_model_quotes_are_never_assigned_by_reply_order(quote):
    raw = quote + " " + quote
    original = envelope(raw)
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": quote, "atomic": True},
                {"segment": 0, "kind": "entity", "excerpt": quote, "atomic": True},
            ],
        }
    )
    _, issues = resolve_planner_payload(original, payload)
    assert any(item.blocking and item.code == "binding_ambiguous" for item in issues)


def test_unquoted_case_variants_are_unbound():
    raw = "CUP"
    segment = segment_prompt(envelope(raw))[0]
    assert locate_excerpt(raw, segment, "cup") is None
