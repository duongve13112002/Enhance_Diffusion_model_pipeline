"""Offline contracts for the per-request planner wire schema (requirement-planner-wire-v7)."""

from __future__ import annotations

import hashlib
import json
import re
import runpy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.planner_wire_schema import (
    PLANNER_WIRE_SCHEMA_REVISION,
    excerpt_character_pattern,
    project_requirement_planner_wire_schema,
    requirement_planner_wire_schema_sha256,
)
from image_correction.requirement_ledger import RequirementPlannerPayload


def _schema(indices: list[int] | None = None, texts: list[str] | None = None) -> dict[str, Any]:
    return project_requirement_planner_wire_schema(
        [0, 2] if indices is None else indices,
        excerpt_character_pattern(["red car", "twilight_lighting"] if texts is None else texts),
    )


def test_schema_admits_only_listed_segments_kinds_and_required_fields() -> None:
    schema = _schema()
    independent, item = schema["properties"]["requirements"]["items"]["anyOf"]
    assert PLANNER_WIRE_SCHEMA_REVISION == "requirement-planner-wire-v15"
    assert schema["required"] == [
        "contract_version",
        "stage",
        "requirements",
        "non_visual",
        "coverage_complete",
        "source_selectors",
    ]
    assert schema["additionalProperties"] is False
    assert item["properties"]["segment"]["enum"] == [0, 2]
    assert independent["properties"]["kind"]["enum"] == ["entity", "global"]
    assert "depends_on" not in independent["properties"]
    assert independent["additionalProperties"] is False
    assert item["additionalProperties"] is False
    assert item["properties"]["kind"]["enum"] == [
        "attribute",
        "count",
        "identity",
        "relation",
        "event",
        "negative",
    ]
    assert item["required"] == [
        "segment",
        "excerpt",
        "kind",
        "change_kind",
        "atomic",
        "depends_on",
        "negative_target",
    ]
    assert independent["required"] == ["segment", "excerpt", "kind", "change_kind", "atomic"]
    # wire-v7: the optional requested_edit boolean is on the dependent branch only, not required.
    assert list(item["properties"]) == [
        "segment",
        "atomic",
        "excerpt",
        "kind",
        "change_kind",
        "requested_edit",
        "depends_on",
        "covered_by",
        "negative_target",
    ]
    assert list(independent["properties"]) == [
        "segment",
        "atomic",
        "excerpt",
        "kind",
        "change_kind",
    ]
    # R-259: a closed enum on both branches, the 15 kinds of the requirement, nothing else.
    for branch in (independent, item):
        assert branch["properties"]["change_kind"] == {
            "type": "string",
            "enum": [
                "attribute",
                "object_add",
                "object_remove",
                "object_replace",
                "count",
                "identity",
                "age_or_gender",
                "expression",
                "pose",
                "viewpoint",
                "background",
                "lighting_or_time",
                "style",
                "text",
                "layout",
            ],
        }
    assert schema["properties"]["requirements"]["minItems"] == 1
    assert "offset" not in json.dumps(schema)
    assert item["properties"]["depends_on"]["items"] == {
        "type": "integer",
        "minimum": 0,
        "maximum": 511,
    }
    assert item["properties"]["depends_on"]["maxItems"] == 512
    assert schema["properties"]["contract_version"]["const"] == "5"


def test_schema_sha_binds_revision_and_changes_with_request_segments() -> None:
    first = _schema()
    assert requirement_planner_wire_schema_sha256(first) == requirement_planner_wire_schema_sha256(
        _schema()
    )
    assert requirement_planner_wire_schema_sha256(first) != requirement_planner_wire_schema_sha256(
        _schema([1])
    )


@pytest.mark.parametrize(
    ("indices", "pattern"),
    [([], "^[a]+$"), ([0, 0], "^[a]+$"), ([-1], "^[a]+$"), ([True], "^[a]+$"), ([0], "")],
)
def test_schema_rejects_invalid_segment_indices_or_pattern(
    indices: list[Any], pattern: str
) -> None:
    with pytest.raises(ValueError):
        project_requirement_planner_wire_schema(indices, pattern)


@pytest.mark.parametrize(
    ("texts", "value", "accepted"),
    [
        (["lakeside_house"], "lakeside_house", True),
        (["lakeside_house"], "Lakeside House", True),
        (["cốc sứ màu xanh dương"], "màu xanh dương", True),
        (["cốc sứ màu xanh dương"], "blue", False),
        (["一个蓝色的杯子"], "蓝色", True),
        (["一个蓝色的杯子"], "a blue cup", False),
        (["a-b]c\\d^e"], "a-b]cd^e", True),
        (["a-b]c\\d^e"], "x", False),
        (["a-b]c\\d^e"], "c\\d", False),
        (['say "hi"'], "say hi", True),
        (['say "hi"'], 'say "hi', False),
    ],
)
def test_excerpt_pattern_admits_any_nonempty_unicode_quote(
    texts: list[str], value: str, accepted: bool
) -> None:
    # The wire accepts nonempty text; exact source occurrence is checked locally.
    assert re.fullmatch(excerpt_character_pattern(texts), value)


def test_excerpt_pattern_ignores_control_whitespace_and_requires_text() -> None:
    pattern = excerpt_character_pattern(["red\ncar\t"])
    assert "\n" not in pattern and "\t" not in pattern
    assert re.fullmatch(excerpt_character_pattern(["\n\t"]), "任意 text")


def test_legacy_reply_remains_accepted_by_the_local_model() -> None:
    reply = {
        "contract_version": "2",
        "stage": "requirement_planning",
        "requirements": [{"segment": 0, "kind": "attribute", "excerpt": "red car"}],
        "non_visual": [],
    }
    assert RequirementPlannerPayload.model_validate(reply).requirements[0].excerpt == "red car"
    for mutation in (
        {"contract_version": "1"},
        {"extra": True},
        {"requirements": [{"segment": 0, "kind": "entity", "excerpt": "   "}]},
        {"requirements": [{"segment": 0, "kind": "entity", "excerpt": "car", "extra": 1}]},
    ):
        with pytest.raises(ValidationError):
            RequirementPlannerPayload.model_validate({**reply, **mutation})


def test_new_grammar_shaped_reply_has_versioned_explicit_binding() -> None:
    reply = {
        "contract_version": "5",
        "source_selectors": [],
        "stage": "requirement_planning",
        "non_visual": [],
        "requirements": [
            {"segment": 0, "excerpt": "car", "kind": "entity"},
            {
                "segment": 0,
                "excerpt": "red",
                "kind": "attribute",
                "depends_on": [0],
                "negative_target": "none",
            },
        ],
    }
    parsed = RequirementPlannerPayload.model_validate(reply)
    assert parsed.contract_version == _schema()["properties"]["contract_version"]["const"]
    assert parsed.requirements[1].depends_on == (0,)


def test_pinned_python_converter_compiles_segment_enum_and_character_class_when_available() -> None:
    root = Path(__file__).resolve().parents[2]
    converter_path = root / ".cache" / "research" / "llama-b10883" / "json_schema_to_grammar.py"
    if not converter_path.is_file():
        pytest.skip("ignored pinned research converter is unavailable on this checkout")
    assert hashlib.sha256(converter_path.read_bytes()).hexdigest() == (
        "574c9571b0200718f570a5fc702f08358c23134adaeb1ff7b1c7d214aa01b545"
    )
    converter_class = runpy.run_path(str(converter_path))["SchemaConverter"]
    converter = converter_class(prop_order={}, allow_fetch=False, dotall=False, raw_pattern=False)
    converter.visit(_schema([0, 3], ["cốc sứ", "蓝色", "a-b]"]), "")
    grammar = converter.format_grammar()
    rules = dict(line.split(" ::= ", 1) for line in grammar.splitlines())
    assert rules["requirements-item"] == "requirements-item-0 | requirements-item-1"
    assert "depends-on" not in rules["requirements-item-0"]
    assert "entity" in rules["requirements-item-0-kind"]
    assert "global" in rules["requirements-item-0-kind"]
    assert json.dumps(json.dumps("entity")) not in rules["requirements-item-1-kind"]
    assert json.dumps(json.dumps("global")) not in rules["requirements-item-1-kind"]
    assert "requirements-item-1-depends-on-kv" in rules["requirements-item-1"]
    assert '"0" | "3"' in grammar or '("0" | "3")' in grammar
    assert "蓝" in grammar and "ố" in grammar


# The accepted strings of the language tag before part 6, which wrote its groups as ``(?:``.
_OLD_LANGUAGE_TAG = re.compile(r"^(?:und|[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8}){0,3})$")


@settings(max_examples=500, deadline=None)
@given(st.text(alphabet="undabzAZ09-_ é\n", max_size=40))
def test_the_language_tag_pattern_accepts_the_same_strings_without_a_non_capturing_group(
    text: str,
) -> None:
    from image_correction.requirement_ledger import LANGUAGE_TAG_PATTERN

    assert "(?" not in LANGUAGE_TAG_PATTERN
    assert (re.search(LANGUAGE_TAG_PATTERN, text) is not None) == (
        _OLD_LANGUAGE_TAG.search(text) is not None
    )


@pytest.mark.parametrize(
    ("tag", "accepted"),
    [
        ("und", True),
        ("en", True),
        ("zh-Hans-CN", True),
        ("sr-Latn-RS-x", True),
        ("a", False),
        ("en_US", False),
        ("und-", False),
        ("en-toolongsubtag1", False),
        ("a-b-c-d-e-f", False),
    ],
)
def test_the_language_tag_pattern_keeps_its_accepted_shapes(tag: str, accepted: bool) -> None:
    from image_correction.requirement_ledger import LANGUAGE_TAG_PATTERN

    assert (re.search(LANGUAGE_TAG_PATTERN, tag) is not None) is accepted


def test_the_pinned_converter_reads_the_local_required_schema_when_available() -> None:
    """Part 6: ``(?:`` made the whole ``required`` schema unconvertible for the local grammar."""

    root = Path(__file__).resolve().parents[2]
    converter_path = root / ".cache" / "research" / "llama-b10883" / "json_schema_to_grammar.py"
    if not converter_path.is_file():
        pytest.skip("ignored pinned research converter is unavailable on this checkout")
    converter_class = runpy.run_path(str(converter_path))["SchemaConverter"]
    converter = converter_class(prop_order={}, allow_fetch=False, dotall=False, raw_pattern=False)
    converter.visit(
        project_requirement_planner_wire_schema(
            [0, 3], excerpt_character_pattern(["cốc sứ", "蓝色"]), language_fields=True
        ),
        "",
    )
    rules = dict(line.split(" ::= ", 1) for line in converter.format_grammar().splitlines())
    assert any(name.startswith("language") for name in rules)
