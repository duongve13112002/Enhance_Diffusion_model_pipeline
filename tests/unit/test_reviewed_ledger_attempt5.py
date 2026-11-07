"""Attempt-5 class tests: structural denial metadata must be fully bound.

CPU only, no inference. A segment keeps non-removal authority only when every name on its
root-to-leaf path is allowlisted and every `kind`-like declaration on the path decodes
exactly to a non-NEGATIVE kind that the segmenter bound to that very leaf; and a prompt
declared JSON, XML or tags must parse strictly. The application-level checks run the
real `construct_reviewed_ledger` and `require_reviewed_negative_operations`; the
end-to-end tests drive the real fork, registration and registry paths. Narrow namespaces
stand in for an `AuditPlan` only where the attempt-3 `_guard` helper isolates the guard.
"""

from __future__ import annotations

import hashlib
import json
import re
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import event, example, given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.prompts import (
    ParseStatus,
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    ledger_from_planner_payload,
)
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import (
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    _json_leaves,
    _structure_tainted,
    _typed_segments,
    _xml_leaves,
)
from tests.support.reviewed_fork_profile import affirmative_items, required_language_fields
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _refuse_fork, _register
from tests.unit.test_reviewed_ledger_attempt3 import (
    BS,
    NOT_ALLOWED,
    _fields_ledger,
    _forbidden_child,
    _wide,
)
from tests.unit.test_reviewed_ledger_attempt4 import (
    _full_authority,
    _no_free_edit,
    _structure_packet,
)
from tests.unit.test_reviewed_ledger_simulation import (
    _build,
    _envelope,
    _parent,
    _settings,
    fork_reviewed_child,
)

UNPARSED = "ledger_structure_unparsed"
DENIED = "red logo"


def _typed_for(original: PromptEnvelope, text: str) -> Any:
    matches = [item for item in _typed_segments(original, _wide()) if item.segment.text == text]
    assert len(matches) == 1, [item.segment.text for item in _typed_segments(original, _wide())]
    return matches[0]


def _segment_is_removal_only(raw: str, fmt: PromptFormat, text: str = DENIED) -> None:
    """The segment holding `text` gives no proof: it is tainted or the ledger refuses."""

    original = _envelope(raw, fmt)
    try:
        typed = _typed_for(original, text)
        tainted = _structure_tainted(typed)
    except ReviewedLedgerError:
        return
    assert tainted, raw


def _all_items(original: PromptEnvelope, edited_text: str) -> list[dict[str, Any]]:
    """One attribute requirement per untyped segment, so coverage is complete."""

    return [
        {"segment": item.segment.index, "kind": "attribute", "excerpt": item.segment.text}
        for item in _typed_segments(original, _wide())
        if item.segment.declared_kind is None
    ]


def _ledger_removal_only(raw: str, fmt: PromptFormat, text: str = DENIED) -> None:
    """At ledger level the requirement on `text` admits removal only (or refuses)."""

    original = _envelope(raw, fmt)
    typed = _typed_for(original, text)
    if typed.segment.declared_kind is not None:
        # A typed segment cannot carry a reviewed requirement; its proof is segment level.
        assert _structure_tainted(typed), raw
        return
    try:
        ledger = _fields_ledger(original, _all_items(original, text))
    except ReviewedLedgerError as error:
        assert str(error) != "ledger_coverage_not_trusted", raw
        return
    _no_free_edit(ledger, original, text)


# R4-F1 and S-F1: every declaration on the path must be exact, non-NEGATIVE and bound.

R4F1_FORMS: dict[str, tuple[str, PromptFormat]] = {
    # Opus R4-F1 end-to-end forms.
    "xml_kind_negation": (
        '<request><subject>mug</subject><item kind="negation">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_ancestor_items_negative": (
        '<request><subject>mug</subject><items kind="negative"><item>red logo</item></items>'
        "</request>",
        PromptFormat.XML,
    ),
    "json_kind_negative_text_list": (
        '{"kind":"negative","text":["red logo","blue hat"]}',
        PromptFormat.JSON,
    ),
    # Opus R4-F1 sibling sweep: inexact XML `kind` values on the element.
    "xml_kind_Negative": (
        '<request><item kind="Negative">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_kind_NEGATIVE": (
        '<request><item kind="NEGATIVE">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_kind_forbidden": (
        '<request><item kind="forbidden">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_kind_excluded": (
        '<request><item kind="excluded">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_kind_space_negative": (
        '<request><item kind=" negative">red logo</item></request>',
        PromptFormat.XML,
    ),
    # Opus R4-F1 sibling sweep: ancestor declarations.
    "xml_root_kind_negative": (
        '<request kind="negative"><subject>mug</subject><item>red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_item_kind_over_description": (
        '<request><item kind="negative"><description>red logo</description></item></request>',
        PromptFormat.XML,
    ),
    "xml_upper_KIND_attribute": (
        '<request><item KIND="negative">red logo</item></request>',
        PromptFormat.XML,
    ),
    "json_kind_Negative": ('{"kind":"Negative","text":"red logo"}', PromptFormat.JSON),
    "json_kind_negation": ('{"kind":"negation","text":"red logo"}', PromptFormat.JSON),
    # Sol S-F1 forms and siblings.
    "sol_root_kind_negative": (
        '<request kind="negative"><item>red logo</item></request>',
        PromptFormat.XML,
    ),
    "sol_entity_encoded_kind": (
        '<request><item kind="neg&#97;tive">red logo</item></request>',
        PromptFormat.XML,
    ),
    "sol_nested_group_description": (
        '<request kind="negative"><group><description>red logo</description></group></request>',
        PromptFormat.XML,
    ),
    "sol_encoded_first_letter": (
        '<request><item kind="&#110;egative">red logo</item></request>',
        PromptFormat.XML,
    ),
    "sol_encoded_middle_hex": (
        '<request><item kind="nega&#x74;ive">red logo</item></request>',
        PromptFormat.XML,
    ),
    # Own sibling sweep: case, compatibility and escaped declaration names.
    "json_upper_KIND_member": ('{"KIND":"negative","text":"red logo"}', PromptFormat.JSON),
    "json_title_Kind_entity": ('{"Kind":"entity","text":"red logo"}', PromptFormat.JSON),
    "json_kelvin_kind": (
        '{"' + chr(0x212A) + 'ind":"negative","text":"red logo"}',
        PromptFormat.JSON,
    ),
    "json_fullwidth_kind": (
        '{"' + "".join(chr(ord(c) + 0xFEE0) for c in "kind") + '":"negative","text":"red logo"}',
        PromptFormat.JSON,
    ),
    "json_zero_width_kind": (
        '{"k' + chr(0x200B) + 'ind":"negative","text":"red logo"}',
        PromptFormat.JSON,
    ),
    "json_spaced_kind": ('{"kind ":"negative","text":"red logo"}', PromptFormat.JSON),
    "json_underscore_kind": ('{"_kind":"negative","text":"red logo"}', PromptFormat.JSON),
    "json_at_kind": ('{"@kind":"negative","text":"red logo"}', PromptFormat.JSON),
    "json_hyphen_kind": ('{"k-i-n-d":"negative","text":"red logo"}', PromptFormat.JSON),
    "xml_kelvin_kind": (
        "<request><item " + chr(0x212A) + 'ind="negative">red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_namespaced_kind": (
        '<request xmlns:x="urn:x"><item x:kind="negative">red logo</item></request>',
        PromptFormat.XML,
    ),
    # Own sibling sweep: non-scalar, null, numeric and misplaced JSON declarations.
    "json_kind_list_negative": ('{"kind":["negative"],"text":"red logo"}', PromptFormat.JSON),
    "json_kind_list_entity": ('{"kind":["entity"],"text":"red logo"}', PromptFormat.JSON),
    "json_kind_object": ('{"kind":{"item":"entity"},"text":"red logo"}', PromptFormat.JSON),
    "json_kind_null": ('{"kind":null,"text":"red logo"}', PromptFormat.JSON),
    "json_kind_number": ('{"kind":7,"text":"red logo"}', PromptFormat.JSON),
    "json_kind_escaped_value": (
        '{"kind":"neg' + BS + 'u0061tive","text":"red logo"}',
        PromptFormat.JSON,
    ),
    "json_kind_text_in_list": ('{"kind":"entity","text":["red logo"]}', PromptFormat.JSON),
    "json_ancestor_kind": ('{"kind":"negative","item":{"text":"red logo"}}', PromptFormat.JSON),
    "json_kind_not_on_text": (
        '{"item":{"kind":"negative","description":"red logo"}}',
        PromptFormat.JSON,
    ),
    "json_kind_after_text": ('{"text":"red logo","kind":"negative"}', PromptFormat.JSON),
    # Own sibling sweep: a non-NEGATIVE declaration that is not bound to the leaf.
    "xml_ancestor_kind_entity": (
        '<request kind="entity"><item>red logo</item></request>',
        PromptFormat.XML,
    ),
    "xml_declared_ancestor_tag": ("<subject><item>red logo</item></subject>", PromptFormat.XML),
    "json_declared_ancestor_key": ('{"subject":{"item":"red logo"}}', PromptFormat.JSON),
    "xml_conflicting_tag_and_kind": (
        '<request><subject kind="attribute">red logo</subject></request>',
        PromptFormat.XML,
    ),
    "xml_attribute_under_declared_element": (
        '<request><subject description="red logo">mug</subject></request>',
        PromptFormat.XML,
    ),
    # Own sibling sweep: tags keys.
    "tags_kind_key": ("white mug, kind: red logo", PromptFormat.TAGS),
    "tags_title_Negative_key": ("white mug, Negative: red logo", PromptFormat.TAGS),
    # Opus note N1: a numeric JSON key is a name, not an array index.
    "json_numeric_key": ('{"0":"red logo"}', PromptFormat.JSON),
    # Own sibling sweep: markup the segmenter skips, so a declaration in it is never read.
    "xml_processing_instruction_kind": (
        "<request><item><?kind negative?>red logo</item></request>",
        PromptFormat.XML,
    ),
    "xml_processing_instruction_after_root": (
        "<request><item>red logo</item></request><?kind negative?>",
        PromptFormat.XML,
    ),
    "xml_comment_in_element": (
        "<request><item><!-- negative -->red logo</item></request>",
        PromptFormat.XML,
    ),
    "xml_comment_before_root": (
        "<!-- not this --><request><item>red logo</item></request>",
        PromptFormat.XML,
    ),
    "xml_stylesheet_instruction": (
        '<?xml-stylesheet href="a.xsl"?><request><item>red logo</item></request>',
        PromptFormat.XML,
    ),
}


# The tags key `kind` is not a declared key, so its token is one untyped segment.
FORM_TEXT = {"tags_kind_key": "kind: red logo"}


@pytest.mark.parametrize("name", sorted(R4F1_FORMS))
def test_a_declaration_that_is_not_exactly_bound_gives_no_proof(name: str) -> None:
    raw, fmt = R4F1_FORMS[name]
    _segment_is_removal_only(raw, fmt, FORM_TEXT.get(name, DENIED))


@pytest.mark.parametrize("name", sorted(R4F1_FORMS))
def test_a_declaration_that_is_not_exactly_bound_is_removal_only_in_the_ledger(name: str) -> None:
    raw, fmt = R4F1_FORMS[name]
    _ledger_removal_only(raw, fmt, FORM_TEXT.get(name, DENIED))


BOUND_CONTROLS: dict[str, tuple[str, PromptFormat, RequirementKind | None]] = {
    # Non-vacuity: exact, bound, non-NEGATIVE declarations and undeclared paths prove.
    "xml_bound_entity": (
        '<request><item kind="entity">red logo</item></request>',
        PromptFormat.XML,
        RequirementKind.ENTITY,
    ),
    "xml_bound_matching_tag": (
        '<request><subject kind="entity">red logo</subject></request>',
        PromptFormat.XML,
        RequirementKind.ENTITY,
    ),
    "xml_declared_tag": (
        "<request><subject>red logo</subject></request>",
        PromptFormat.XML,
        RequirementKind.ENTITY,
    ),
    "json_bound_attribute": (
        '{"kind":"attribute","text":"red logo"}',
        PromptFormat.JSON,
        RequirementKind.ATTRIBUTE,
    ),
    "json_bound_escaped_value": (
        '{"kind":"ent' + BS + 'u0069ty","text":"red logo"}',
        PromptFormat.JSON,
        RequirementKind.ENTITY,
    ),
    "json_declared_key_through_array": (
        '{"subject":["red logo","blue hat"]}',
        PromptFormat.JSON,
        RequirementKind.ENTITY,
    ),
    "json_plain_nested": ('{"item":{"text":"red logo"}}', PromptFormat.JSON, None),
    "json_plain_array": ('{"items":["red logo"]}', PromptFormat.JSON, None),
    "xml_plain_nested": (
        "<request><group><item>red logo</item></group></request>",
        PromptFormat.XML,
        None,
    ),
    "xml_plain_attribute": (
        '<request><item description="red logo"/></request>',
        PromptFormat.XML,
        None,
    ),
    "tags_declared_key": (
        "white mug, subject: red logo",
        PromptFormat.TAGS,
        RequirementKind.ENTITY,
    ),
    "natural_language": ("A red logo on a white mug.", PromptFormat.NATURAL_LANGUAGE, None),
    "xml_with_prolog": (
        '<?xml version="1.0" encoding="UTF-8"?><request><item>red logo</item></request>',
        PromptFormat.XML,
        None,
    ),
}


@pytest.mark.parametrize("name", sorted(BOUND_CONTROLS))
def test_only_prose_keeps_the_proof_whatever_the_structure_is_bound_to(name: str) -> None:
    # G5i: no structure-name list is kept, so every named structure is removal-only, even one
    # whose declaration is exact and bound; prose has no name on its path and keeps the proof.
    raw, fmt, kind = BOUND_CONTROLS[name]
    original = _envelope(raw, fmt)
    text = raw if fmt is PromptFormat.NATURAL_LANGUAGE else DENIED
    typed = _typed_for(original, text)
    assert typed.declared is kind
    prose = fmt is PromptFormat.NATURAL_LANGUAGE
    assert typed.structured is prose
    assert _structure_tainted(typed) is not prose
    if prose:
        _full_authority(_fields_ledger(original, _all_items(original, text)), original, text)


# Opus note N2 (P3): the taint-only absence words in value position.

VALUE_TAINT_WORDS = (
    "negative",
    "negatives",
    "negation",
    "neg",
    "exclusion",
    "exclusions",
    "unwanted",
    "undesired",
    "remove",
    "removes",
    "removed",
    "removing",
    "removal",
)


def _value_prompt(word: str, fmt: PromptFormat) -> str:
    value = f"{word} red logo"
    if fmt is PromptFormat.JSON:
        return json.dumps({"description": value})
    if fmt is PromptFormat.XML:
        return f"<request><description>{value}</description></request>"
    return value


@pytest.mark.parametrize(
    "fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.NATURAL_LANGUAGE]
)
@pytest.mark.parametrize("word", VALUE_TAINT_WORDS)
def test_taint_words_in_value_position_are_removal_only(word: str, fmt: PromptFormat) -> None:
    raw = _value_prompt(word, fmt)
    original = _envelope(raw, fmt)
    text = f"{word} red logo"
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    # The taint-word list is deleted with the lexicon, so such a word in a value is ordinary text
    # to the source; the second reader judges what it means. Under a JSON key or XML tag the
    # structure name alone leaves the value removal-only (G5i).
    if fmt is PromptFormat.NATURAL_LANGUAGE:
        _full_authority(ledger, original, text)
    else:
        _no_free_edit(ledger, original, text)


@pytest.mark.parametrize(
    "fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.NATURAL_LANGUAGE]
)
def test_value_position_control_differs_only_by_the_structure_name(fmt: PromptFormat) -> None:
    raw = _value_prompt("bright", fmt)
    original = _envelope(raw, fmt)
    text = "bright red logo"
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    if fmt is PromptFormat.NATURAL_LANGUAGE:
        _full_authority(ledger, original, text)
    else:
        _no_free_edit(ledger, original, text)


# R4-F2: a declared structured format must parse strictly; no prose fallback for authority.

UNPARSED_FORMS: dict[str, tuple[str, PromptFormat]] = {
    "json_trailing_comma": ('{"subject":"mug","dislikes":"red logo",}', PromptFormat.JSON),
    "json_duplicate_key": ('{"subject":"mug","subject":"red logo"}', PromptFormat.JSON),
    "json_non_finite": ('{"subject":"mug","count":NaN}', PromptFormat.JSON),
    "json_trailing_text": ('{"subject":"mug"} red logo', PromptFormat.JSON),
    "json_legacy_brace_prose": ("{red} logo on a mug", PromptFormat.JSON),
    "xml_bare_ampersand": (
        "<request><subject>mug & cup</subject><dislikes>red logo</dislikes></request>",
        PromptFormat.XML,
    ),
    "xml_unbalanced": ("<request><dislikes>red logo</request>", PromptFormat.XML),
    "xml_two_roots": ("<subject>mug</subject><dislikes>red logo</dislikes>", PromptFormat.XML),
    "xml_unquoted_attribute": (
        "<request><item kind=negative>red logo</item></request>",
        PromptFormat.XML,
    ),
    "xml_invalid_reference": ("<request><item>red &#0; logo</item></request>", PromptFormat.XML),
    "tags_empty_segment": ("white mug,, dislikes: red logo", PromptFormat.TAGS),
    "xml_doctype": ("<!DOCTYPE request><request><item>red logo</item></request>", PromptFormat.XML),
    "xml_late_prolog_after_comment": (
        '<!-- c --><?xml version="1.0"?><request><item>red logo</item></request>',
        PromptFormat.XML,
    ),
    "opaque_json": ('{"subject":"mug","dislikes":"red logo"}', PromptFormat.OPAQUE),
    "opaque_xml": ("<request><dislikes>red logo</dislikes></request>", PromptFormat.OPAQUE),
    "opaque_prose": ("red logo on a mug", PromptFormat.OPAQUE),
}


@pytest.mark.parametrize("name", sorted(UNPARSED_FORMS))
def test_a_structured_declaration_that_does_not_parse_strictly_refuses(name: str) -> None:
    raw, fmt = UNPARSED_FORMS[name]
    original = _envelope(raw, fmt)
    assert original.parse_status is not ParseStatus.PARSED
    with pytest.raises(ReviewedLedgerError, match=UNPARSED):
        _build(original, [{"segment": 0, "kind": "attribute", "excerpt": "red logo"}])
    # The guard refuses on its own as well (registry revalidation of a stale ledger).
    with pytest.raises(ReviewedLedgerError, match=UNPARSED):
        _typed_segments(original, _settings())


def test_legacy_wire_routing_of_malformed_structure_refuses() -> None:
    # Wire 0.5 routes a leading brace or angle bracket to JSON or XML; malformed content
    # then refuses rather than being proven as prose.
    from image_correction.production_prompt_formats import build_verified_prompt_envelope

    for raw in ('{"subject":"mug","dislikes":"red logo",}', "<request>mug & red logo</request>"):
        original = build_verified_prompt_envelope(
            request_id="legacy", role=PromptRole.ORIGINAL, raw_content=raw, evidence=None
        )
        assert original.declared_format in {PromptFormat.JSON, PromptFormat.XML}
        with pytest.raises(ReviewedLedgerError, match=UNPARSED):
            _typed_segments(original, _settings())


@pytest.mark.parametrize(
    "raw",
    [
        '{"subject":"mug","dislikes":"red logo"}',
        "<request><subject>mug</subject><dislikes>red logo</dislikes></request>",
    ],
)
def test_well_formed_controls_parse_and_taint_the_foreign_name(raw: str) -> None:
    fmt = PromptFormat.JSON if raw.startswith("{") else PromptFormat.XML
    assert _envelope(raw, fmt).parse_status is ParseStatus.PARSED
    _segment_is_removal_only(raw, fmt)


# Hypothesis: any path declaration that is not exactly a bound non-NEGATIVE kind taints.

PATH_NAMES = ("item", "items", "group", "description", "request", "root", "style", "prompt")
KIND_VALUES = tuple(item.value for item in RequirementKind)
DECLARATION_KEYS = ("kind", "Kind", "KIND", chr(0x212A) + "ind")
JSON_RAW_VALUES = ('["entity"]', '["negative"]', "7", "null", '{"item":"entity"}', "true")


@st.composite
def _declared_paths(draw: st.DrawFn) -> tuple[str, PromptFormat, bool, RequirementKind | None]:
    """A structured prompt, its format, whether the oracle proves it, and the bound kind."""

    fmt = draw(st.sampled_from((PromptFormat.JSON, PromptFormat.XML)))
    names = draw(st.lists(st.sampled_from(PATH_NAMES), min_size=1, max_size=3))
    # Exact `kind` on the leaf's owner is drawn often, so the bound case is exercised.
    key = draw(st.one_of(st.none(), st.just("kind"), st.sampled_from(DECLARATION_KEYS)))
    value = draw(
        st.one_of(
            st.sampled_from(KIND_VALUES),
            st.sampled_from(("Negative", "ENTITY", " entity", "negation", "forbidden", "type", "")),
            st.text(alphabet="abcdefghijklmnopqrstuvwxyz", max_size=8),
        )
    )
    encoded = draw(st.booleans()) and bool(value)
    first = draw(st.booleans())
    exact = value in KIND_VALUES and value != RequirementKind.NEGATIVE.value
    if fmt is PromptFormat.JSON:
        depth = len(names)
        position = draw(st.one_of(st.just(depth), st.integers(0, depth)))
        raw_value: str | None = None
        if key is not None and draw(st.booleans()):
            raw_value = draw(st.sampled_from(JSON_RAW_VALUES))
        if raw_value is None:
            literal = (f"{BS}u{ord(value[0]):04x}" + value[1:]) if encoded else value
            raw_value = '"' + literal + '"'
        inner = '"text":"red cup"'
        for level in range(depth, -1, -1):
            members = [inner] if level == depth else ['"' + names[level] + '":' + inner]
            if key is not None and level == position:
                declaration = '"' + key + '":' + raw_value
                members = [declaration, *members] if first else [*members, declaration]
            inner = "{" + ",".join(members) + "}"
        string_value = raw_value.startswith('"')
        bound = key == "kind" and position == depth and string_value and exact
        return inner, fmt, key is None or bound, RequirementKind(value) if bound else None
    position = draw(st.one_of(st.just(len(names) - 1), st.integers(0, len(names) - 1)))
    literal = (f"&#{ord(value[0])};" + value[1:]) if encoded else value
    inner = "red cup"
    for level in range(len(names) - 1, -1, -1):
        attribute = f' {key}="{literal}"' if key is not None and level == position else ""
        inner = f"<{names[level]}{attribute}>{inner}</{names[level]}>"
    bound = key == "kind" and position == len(names) - 1 and not encoded and exact
    return inner, fmt, key is None or bound, RequirementKind(value) if bound else None


# The derandomized `ci` seed may not draw a bound case, so both are pinned as examples.
@given(_declared_paths())
@example(
    ('{"item":{"kind":"entity","text":"red cup"}}', PromptFormat.JSON, True, RequirementKind.ENTITY)
)
@example(
    (
        '<group><item kind="attribute">red cup</item></group>',
        PromptFormat.XML,
        True,
        RequirementKind.ATTRIBUTE,
    )
)
def test_property_a_named_path_never_proves_whatever_its_declaration_is(
    case: tuple[str, PromptFormat, bool, RequirementKind | None],
) -> None:
    # G5i: every drawn prompt has a structure name on its path and no name list is kept, so
    # none proves, bound or not; the exact bound declaration is still read as the segmenter's.
    raw, fmt, bound_or_undeclared, kind = case
    label = "unbound" if not bound_or_undeclared else "undeclared" if kind is None else "bound"
    event(f"{fmt.value} {label}")
    original = _envelope(raw, fmt)
    try:
        typed = _typed_for(original, "red cup")
        tainted = _structure_tainted(typed)
    except ReviewedLedgerError:
        # A refusal grants no authority either.
        return
    assert tainted, raw
    if kind is not None:
        assert typed.declared is kind, raw


# End to end through the real fork, registration and registry paths.

E2E_FORMS = (
    "xml_kind_negation",
    "xml_ancestor_items_negative",
    "json_kind_negative_text_list",
    "sol_root_kind_negative",
    "sol_entity_encoded_kind",
    "xml_upper_KIND_attribute",
    "json_kelvin_kind",
    "xml_processing_instruction_kind",
)


def _e2e_items(raw: str, fmt: PromptFormat) -> list[dict[str, Any]]:
    original = _envelope(raw, fmt)
    items: list[dict[str, Any]] = []
    for item in _typed_segments(original, _settings()):
        if item.segment.declared_kind is not None:
            continue
        index = item.segment.index
        if item.segment.text == DENIED:
            items.append({"segment": index, "kind": "entity", "excerpt": "logo"})
            items.append(
                {
                    "segment": index,
                    "kind": "attribute",
                    "excerpt": "red",
                    "depends_on": [len(items) - 1],
                }
            )
        else:
            items.append({"segment": index, "kind": "attribute", "excerpt": item.segment.text})
    return items


async def _e2e_parent(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, raw: str, fmt: Any
) -> Any:
    # ``required`` profile: with a human packet and an affirming reader only the structure
    # proof can refuse the non-removal edit.
    return await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=raw,
        fmt=fmt,
        requirements=affirmative_items(_e2e_items(raw, fmt)),
        language_fields=required_language_fields(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", E2E_FORMS)
async def test_operator_denies_non_removal_edit_under_an_unbound_declaration(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    raw, fmt = R4F1_FORMS[name]
    h, proposal = await _e2e_parent(project_tmp, project_root, monkeypatch, raw, fmt)
    try:
        packet = _structure_packet(h, proposal, "declaration", edited="red")
        with pytest.raises(OperatorReviewError, match=NOT_ALLOWED):
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def _registry_refusal(caught: BaseException, code: str) -> None:
    chain: list[BaseException] = []
    link: BaseException | None = caught
    while link is not None:
        chain.append(link)
        link = link.__cause__ or link.__context__
    assert any(re.search(code, str(item)) for item in chain)
    assert any(
        frame.filename.endswith("reviewed_authorizations.py")
        for item in chain
        for frame in traceback.extract_tb(item.__traceback__)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", E2E_FORMS)
async def test_registry_repeats_the_declaration_proof_when_the_operator_is_stale(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    raw, fmt = R4F1_FORMS[name]
    h, proposal = await _e2e_parent(project_tmp, project_root, monkeypatch, raw, fmt)
    try:
        packet = _structure_packet(h, proposal, "stale-declaration", edited="red")
        # Labelled double: an operator build without the guard. The registry must still refuse.
        with monkeypatch.context() as scope:
            scope.setattr(
                "image_correction.correction_review_operator.require_reviewed_negative_operations",
                lambda *args, **kwargs: None,
            )
            result = fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
            with pytest.raises((ReviewedLedgerError, ReviewedAuthorizationError)) as caught:
                _register(h, _decision(h, result.child_job_id, "stale-declaration"))
        _registry_refusal(caught.value, NOT_ALLOWED)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def _stale_construct(
    proposal: ReviewedLedgerProposal,
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    settings: Any,
    policy: Any,
    provider_id: str,
) -> RequirementLedger:
    """Labelled double: an admission build without any structural proof (pre-attempt 5).

    It is used only to create a test-owned parent fixture and a stale operator; the real
    operator and the real registry must refuse.
    """

    del policy
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=original,
        enhanced=enhanced,
        payload=proposal.payload,
        extraction_method=ExtractionMethod.REVIEWED_REPLAY,
        provider_id=provider_id,
        attempts=(),
        max_atomic_excerpt_units=settings.max_atomic_excerpt_units,
        min_blocking_uncovered_run_units=settings.min_blocking_uncovered_run_units,
        max_uncovered_unit_fraction=settings.max_uncovered_unit_fraction,
        order_verdicts=None,
    )
    digest = hashlib.sha256(
        json.dumps(
            proposal.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    return RequirementLedger.model_validate(
        {**ledger.model_dump(mode="python"), "reviewed_proposal_sha256": digest}
    )


UNPARSED_E2E: dict[str, tuple[str, PromptFormat, list[dict[str, Any]]]] = {
    # Opus R4-F2 end-to-end forms: one prose segment after the parser fallback.
    "json_trailing_comma": (
        '{"subject":"mug","dislikes":"red logo",}',
        PromptFormat.JSON,
        [
            {"segment": 0, "kind": "attribute", "excerpt": 'subject":"mug'},
            {"segment": 0, "kind": "attribute", "excerpt": "dislikes"},
            {"segment": 0, "kind": "entity", "excerpt": "logo"},
            {"segment": 0, "kind": "attribute", "excerpt": "red", "depends_on": [2]},
        ],
    ),
    "xml_bare_ampersand": (
        "<request><subject>mug & cup</subject><dislikes>red logo</dislikes></request>",
        PromptFormat.XML,
        [
            {"segment": 0, "kind": "attribute", "excerpt": "request><subject"},
            {"segment": 0, "kind": "attribute", "excerpt": "mug & cup"},
            {"segment": 0, "kind": "attribute", "excerpt": "subject><dislikes"},
            {"segment": 0, "kind": "entity", "excerpt": "logo"},
            {"segment": 0, "kind": "attribute", "excerpt": "red", "depends_on": [3]},
            {"segment": 0, "kind": "attribute", "excerpt": "dislikes></request"},
        ],
    ),
}


async def _unparsed_parent(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> Any:
    raw, fmt, items = UNPARSED_E2E[name]
    assert _envelope(raw, fmt).parse_status is not ParseStatus.PARSED
    with monkeypatch.context() as scope:
        # Labelled double: the test-owned parent fixture needs a plan built from a ledger
        # that the real admission now refuses; the double stands in only here.
        scope.setattr(
            "tests.unit.test_reviewed_ledger_simulation.construct_reviewed_ledger",
            _stale_construct,
        )
        return await _parent(
            project_tmp, project_root, monkeypatch, text=raw, fmt=fmt, requirements=items
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(UNPARSED_E2E))
async def test_operator_refuses_a_structured_prompt_that_does_not_parse(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    h, proposal = await _unparsed_parent(project_tmp, project_root, monkeypatch, name)
    try:
        packet = await _forbidden_child(h, proposal, "unparsed", edited="red")
        _refuse_fork(h, packet, UNPARSED)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(UNPARSED_E2E))
async def test_registry_refuses_a_structured_prompt_that_does_not_parse(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    h, proposal = await _unparsed_parent(project_tmp, project_root, monkeypatch, name)
    try:
        packet = await _forbidden_child(h, proposal, "stale-unparsed", edited="red")
        # Labelled doubles: an operator build without the structural proof or the guard.
        with monkeypatch.context() as scope:
            scope.setattr(
                "image_correction.correction_review_operator.construct_reviewed_ledger",
                _stale_construct,
            )
            scope.setattr(
                "image_correction.correction_review_operator.require_reviewed_negative_operations",
                lambda *args, **kwargs: None,
            )
            result = fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
            with pytest.raises((ReviewedLedgerError, ReviewedAuthorizationError)) as caught:
                _register(h, _decision(h, result.child_job_id, "stale-unparsed"))
        _registry_refusal(caught.value, UNPARSED)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def test_a_natural_language_declaration_still_proves_prose() -> None:
    # Over-refusal is bounded: prose keeps its proof when the prompt is declared prose.
    raw = "A red logo on a white mug."
    original = build_prompt_envelope(
        prompt_id="nl",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    (typed,) = _typed_segments(original, _settings())
    assert typed.structured and not _structure_tainted(typed)


# Mutant-backed binding facts: each guard below is redundant with another check today, so
# it is pinned directly rather than left to a single line of defence.


@pytest.mark.parametrize(
    "raw",
    [
        '{"kind":"entity","color":"red logo"}',
        '{"kind":"entity","text":"blue hat","color":"red logo"}',
        '{"kind":"entity","text":{"item":"red logo"}}',
    ],
)
def test_a_json_declaration_binds_only_its_own_text_member(raw: str) -> None:
    leaves = [leaf for leaf in _json_leaves(raw) if raw[leaf.start : leaf.end] == DENIED]
    assert len(leaves) == 1
    assert leaves[0].declarations
    assert not any(item.bound for item in leaves[0].declarations)


def test_an_encoded_kind_attribute_gives_no_proof_even_when_the_tag_agrees() -> None:
    # The segmenter reads the raw attribute, so `&#101;ntity` is not its declaration even
    # though it decodes to the tag's own kind; the encoded declaration stays unbound.
    raw = '<request><entity kind="&#101;ntity">red logo</entity></request>'
    original = _envelope(raw, PromptFormat.XML)
    typed = _typed_for(original, DENIED)
    assert typed.declared is RequirementKind.ENTITY
    assert not typed.structured
    assert _structure_tainted(typed)
    # G5i: the named structure is unproven either way, so the binding is read at the leaf.
    leaves = [leaf for leaf in _xml_leaves(raw) if raw[leaf.start : leaf.end] == DENIED]
    assert len(leaves) == 1
    assert not all(item.bound for item in leaves[0].declarations)
    control = '<request><entity kind="entity">red logo</entity></request>'
    (control_leaf,) = [
        leaf for leaf in _xml_leaves(control) if control[leaf.start : leaf.end] == DENIED
    ]
    assert control_leaf.declarations
    assert all(item.bound for item in control_leaf.declarations)


def test_a_structural_leaf_the_segmenter_omits_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    # Labelled double: a segmenter that silently drops a value. Only a consumed `kind`
    # declaration may be absent, so the ledger refuses rather than proving the rest.
    import image_correction.reviewed_ledger as module

    real_sources, real_segments = module.segment_prompt, module.planner_segments
    monkeypatch.setattr(module, "segment_prompt", lambda envelope: real_sources(envelope)[:-1])
    monkeypatch.setattr(
        module,
        "planner_segments",
        lambda envelope, **kwargs: real_segments(envelope, **kwargs)[:-1],
    )
    original = _envelope('{"item":"white mug","style":"red logo"}', PromptFormat.JSON)
    with pytest.raises(ReviewedLedgerError, match=UNPARSED):
        _typed_segments(original, _wide())


def test_a_structured_prompt_that_is_not_parsed_refuses_whatever_the_segmenter_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Labelled double: the envelope says NEEDS_REVIEW, but a segmenter double segments the
    # content structurally. The strict-parse refusal must not rely on the real segmenter's
    # prose fallback for unparsed prompts.
    import image_correction.reviewed_ledger as module

    parsed = _envelope('{"item":"white mug","style":"red logo"}', PromptFormat.JSON)
    assert parsed.parse_status is ParseStatus.PARSED
    unparsed = parsed.model_copy(update={"parse_status": ParseStatus.NEEDS_REVIEW})
    real_sources, real_segments = module.segment_prompt, module.planner_segments
    monkeypatch.setattr(module, "segment_prompt", lambda envelope: real_sources(parsed))
    monkeypatch.setattr(
        module,
        "planner_segments",
        lambda envelope, **kwargs: real_segments(parsed, **kwargs),
    )
    assert _typed_segments(parsed, _wide())
    with pytest.raises(ReviewedLedgerError, match=UNPARSED):
        _typed_segments(unparsed, _wide())
