"""Attempt-4 class tests: structure-name allowlist and the exact character view.

CPU only, no inference. Every application-level check runs the real
`construct_reviewed_ledger` and `require_reviewed_negative_operations`; the end-to-end tests
drive the real fork and registration paths. Narrow namespaces stand in for an `AuditPlan`
only where a test isolates the operation guard (labelled in the attempt-3 helper).

T-LANG-MODEL-FIRST (decision 588, ### S4f): the character allowlist and the cue-boundary reader
were deleted with the denial lexicon. Retired here, each for that reason (the behaviour no
longer exists by design, the intent lives in ``test_reviewed_ledger_attempt3``):
``test_character_outside_the_allowlist_refuses_in_every_encoding``,
``test_round_three_bidi_and_small_capital_reproductions_refuse``,
``test_combining_marks_are_composed_or_refused_never_stripped``,
``test_property_no_forbidden_character_is_admitted_or_ignored``,
``test_apostrophe_spellings_all_read_as_one_apostrophe``,
``test_cue_touching_a_script_change_or_digit_is_recognized``,
``test_a_cue_inside_a_longer_latin_word_is_not_a_cue`` and the two cue-boundary properties.
The structure-name, declared-negative and end-to-end tests are migrated: they now run under the
``required`` profile with an affirming authority, so the structure taint is the only thing that
can keep a segment removal-only.
"""

from __future__ import annotations

import traceback
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import (
    _REFUSED_CATEGORIES,
    ReviewedLedgerError,
    _build_view,
    _identity_characters,
    _structure_tainted,
    _typed_segments,
    require_reviewed_negative_operations,
)
from tests.support.reviewed_fork_profile import (
    HUMAN_REVIEWED_PACKET,
    affirmative_items,
    required_language_fields,
)
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _register
from tests.unit.test_reviewed_ledger_attempt3 import (
    AFFIRMED,
    BS,
    NO_AUTHORITY,
    NON_REMOVAL,
    NOT_ALLOWED,
    _fields_ledger,
    _fields_wide,
    _forbidden_plan,
    _guard,
    _requirement_id,
)
from tests.unit.test_reviewed_ledger_authority import _default_settings as fields_settings
from tests.unit.test_reviewed_ledger_simulation import (
    _build,
    _envelope,
    _parent,
    _settings,
    _v2,
    fork_reviewed_child,
)

UNSUPPORTED = "ledger_recognition_unsupported"


def _full_authority(ledger: Any, original: PromptEnvelope, text: str) -> None:
    identifier = _requirement_id(ledger, text)
    for operation in EditOperationKind:
        _guard(ledger, original, identifier, operation, authority=AFFIRMED, settings=_fields_wide())


def _no_free_edit(ledger: Any, original: PromptEnvelope, text: str) -> None:
    # Fails closed even with an affirming authority: the structure path is not proven affirmative.
    identifier = _requirement_id(ledger, text)
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NO_AUTHORITY):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=AFFIRMED,
                settings=_fields_wide(),
            )


# The exact character view survives for structure names only: it refuses what cannot be read
# (control, format, private-use, unassigned, surrogate) and drops nothing.
UNREADABLE = tuple(
    value
    for value in (
        0x61C,
        0x200E,
        0x200F,
        *range(0x202A, 0x202F),
        *range(0x2066, 0x206A),
        0x00AD,
        0x200B,
        0x200C,
        0x200D,
        0x2060,
        0xFEFF,
        0xE000,
        0xE0001,
        0xE0020,
    )
    if unicodedata.category(chr(value)) in _REFUSED_CATEGORIES
)


@pytest.mark.parametrize("value", UNREADABLE, ids=lambda value: f"U+{value:04X}")
def test_the_view_refuses_an_unreadable_character_anywhere(value: int) -> None:
    char = chr(value)
    for template in ("{c}red cup", "red{c} cup", "red cup{c}"):
        text = template.format(c=char)
        with pytest.raises(ReviewedLedgerError) as caught:
            _build_view(_identity_characters(text, 0, len(text)))
        assert str(caught.value) == UNSUPPORTED


def _reference_fold(text: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())


VIEW_TEXT = st.lists(
    st.one_of(
        st.characters(),
        st.characters(min_codepoint=0x20, max_codepoint=0x24F),
        st.characters(min_codepoint=0x2B0, max_codepoint=0x36F),
        st.characters(min_codepoint=0x4E00, max_codepoint=0x4E40),
        st.characters(min_codepoint=0xFF00, max_codepoint=0xFF5F),
    ),
    max_size=10,
).map("".join)


@given(VIEW_TEXT)
def test_property_a_view_is_exact_or_refused(text: str) -> None:
    # Migrated from test_property_a_view_is_complete_allowlisted_or_refused: the oracle is now
    # the category rule (whitespace, or not control/format/private-use/unassigned/surrogate).
    try:
        view = _build_view(_identity_characters(text, 0, len(text)))
    except ReviewedLedgerError as error:
        assert str(error) == UNSUPPORTED
        return
    # Nothing is dropped: the view is exactly the folded text with an exact range per character.
    assert view.text == _reference_fold(text)
    assert len(view.ranges) == len(view.text)
    assert all(
        char in " \t\n\r" or unicodedata.category(char) not in _REFUSED_CATEGORIES
        for char in view.text
    )


# F1: closed affirmative structure-name allowlist for JSON, XML and tags.

PLAIN_NAMES = (
    "text",
    "description",
    "item",
    "items",
    "root",
    "style",
    "caption",
    "target",
)
DENIAL_NAMES = (
    "negative_prompt",
    "negatives",
    "neg",
    "exclusions",
    "exclusion",
    "unwanted",
    "undesired",
    "remove",
    "avoid",
    "no_logo",
    "without",
    "free",
    "none",
    "zero",
    "nothing",
    "NEGATIVE_PROMPT",
    "notes",
    "misc",
    "xyz",
    "cap-version",
)


def _structured(name: str, fmt: PromptFormat, value: str = "red cup") -> tuple[str, str]:
    """A one-leaf prompt keyed by `name`, and the excerpt that covers it."""

    if fmt is PromptFormat.JSON:
        return '{"' + name + '":"' + value + '"}', value
    if fmt is PromptFormat.XML:
        return f"<root><{name}>{value}</{name}></root>", value
    token = f"{name}: {value}"
    return f"white mug, {token}", token


def _structure_ledger(raw: str, fmt: PromptFormat, excerpt: str) -> Any:
    original = _envelope(raw, fmt)
    segment = 1 if fmt is PromptFormat.TAGS else 0
    items: list[dict[str, Any]] = [{"segment": segment, "kind": "attribute", "excerpt": excerpt}]
    if fmt is PromptFormat.TAGS:
        items.insert(0, {"segment": 0, "kind": "attribute", "excerpt": "white mug"})
    return original, _fields_ledger(original, items), excerpt


@pytest.mark.parametrize("fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.TAGS])
@pytest.mark.parametrize("name", DENIAL_NAMES)
def test_a_name_outside_the_allowlist_makes_its_subtree_removal_only(
    name: str, fmt: PromptFormat
) -> None:
    # The tags cue-name branch is gone: a key word no longer refuses the build by itself.
    raw, excerpt = _structured(name, fmt)
    original, ledger, text = _structure_ledger(raw, fmt, excerpt)
    _no_free_edit(ledger, original, text)


@pytest.mark.parametrize("fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.TAGS])
@pytest.mark.parametrize("name", PLAIN_NAMES)
def test_no_structure_name_keeps_authority_whatever_it_reads_like(
    name: str, fmt: PromptFormat
) -> None:
    # G5i: no name list is kept, so an affirmative-looking name earns nothing either.
    raw, excerpt = _structured(name, fmt)
    original, ledger, text = _structure_ledger(raw, fmt, excerpt)
    _no_free_edit(ledger, original, text)


def test_a_json_string_with_no_name_on_its_path_keeps_full_authority() -> None:
    # A bare JSON string has no key, tag or attribute on its path, so no name taints it.
    original = _envelope('"red cup"', PromptFormat.JSON)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}])
    _full_authority(ledger, original, "red cup")


def test_a_prose_prompt_keeps_full_authority_when_no_cue_is_in_it() -> None:
    # Non-vacuity: the removal-only result above comes from the structure, not the text.
    original = _envelope("red cup", PromptFormat.NATURAL_LANGUAGE)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}])
    _full_authority(ledger, original, "red cup")


ANCESTOR_FORMS = (
    ('{"negative_prompt":{"item":"red cup"}}', PromptFormat.JSON),
    ('{"without":{"item":"red cup"}}', PromptFormat.JSON),
    ('{"item":{"negative_prompt":{"item":"red cup"}}}', PromptFormat.JSON),
    ('{"negatives":["red cup"]}', PromptFormat.JSON),
    ('{"edits":[{"neg":"red cup"}]}', PromptFormat.JSON),
    ("<root><negative><item>red cup</item></negative></root>", PromptFormat.XML),
    ("<root><exclusions><item>red cup</item></exclusions></root>", PromptFormat.XML),
    ("<negative_prompt><item>red cup</item></negative_prompt>", PromptFormat.XML),
    ("<root><item><unwanted>red cup</unwanted></item></root>", PromptFormat.XML),
    ('<root><item alt="red cup"/></root>', PromptFormat.XML),
    ('<root><item negative="red cup"/></root>', PromptFormat.XML),
    ('{"' + chr(0x441) + chr(0x446) + chr(0x435) + 'na":"red cup"}', PromptFormat.JSON),
    ('{"neg' + BS + 'u0061tive_prompt":"red cup"}', PromptFormat.JSON),
    ('{"a~0b":"red cup"}', PromptFormat.JSON),
    ('{"":"red cup"}', PromptFormat.JSON),
    ('{"item":{"":"red cup"}}', PromptFormat.JSON),
)


@pytest.mark.parametrize("raw,fmt", ANCESTOR_FORMS)
def test_an_ancestor_or_attribute_name_outside_the_allowlist_taints_the_leaf(
    raw: str, fmt: PromptFormat
) -> None:
    original = _envelope(raw, fmt)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}])
    _no_free_edit(ledger, original, "red cup")


AFFIRMATIVE_STRUCTURES = (
    ('{"item":"red cup"}', PromptFormat.JSON),
    ('{"it' + BS + 'u0065m":"red cup"}', PromptFormat.JSON),
    ('{"Item":"red cup"}', PromptFormat.JSON),
    ('{"items":["red cup"]}', PromptFormat.JSON),
    ('{"edits":[{"target":"red cup"}]}', PromptFormat.JSON),
    ('{"group":{"description":"red cup"}}', PromptFormat.JSON),
    ("<root><item>red cup</item></root>", PromptFormat.XML),
    ("<Root><Item>red cup</Item></Root>", PromptFormat.XML),
    ('<root><item description="red cup"/></root>', PromptFormat.XML),
    ("<request><description>red cup</description></request>", PromptFormat.XML),
)


@pytest.mark.parametrize("raw,fmt", AFFIRMATIVE_STRUCTURES)
def test_an_affirmative_looking_structure_path_gets_no_authority(
    raw: str, fmt: PromptFormat
) -> None:
    original = _envelope(raw, fmt)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}])
    _no_free_edit(ledger, original, "red cup")


LONG = "red logo text watermark border"
LONG_NEGATIVES: tuple[tuple[str, PromptFormat], ...] = (
    ('{"subject":"mug","negative":"' + LONG + '"}', PromptFormat.JSON),
    ('{"subject":"mug","negation":"' + LONG + '"}', PromptFormat.JSON),
    ('{"subject":"mug","forbidden":"' + LONG + '"}', PromptFormat.JSON),
    ('{"kind":"negative","text":"' + LONG + '"}', PromptFormat.JSON),
    ("<root><negative>" + LONG + "</negative></root>", PromptFormat.XML),
    ('<root><item kind="negative">' + LONG + "</item></root>", PromptFormat.XML),
    ("white mug, negative: " + LONG, PromptFormat.TAGS),
    ("white mug, forbidden: " + LONG, PromptFormat.TAGS),
)


def _long_items(segment: int) -> list[dict[str, Any]]:
    # The over-long value is decomposed into atomic requirements, as a planner must.
    return [
        {"segment": segment, "kind": "entity", "excerpt": "logo"},
        {"segment": segment, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        {"segment": segment, "kind": "entity", "excerpt": "text watermark border"},
    ]


@pytest.mark.parametrize("raw,fmt", LONG_NEGATIVES)
def test_a_declared_negative_value_over_the_atomic_bound_refuses(
    raw: str, fmt: PromptFormat
) -> None:
    # The planner drops a declared kind from an over-long value; the ledger must not
    # let a free typing of that value escape the prompt's own declaration.
    original = _envelope(raw, fmt)
    segments = _typed_segments(original, _settings())
    target = next(
        item.segment for item in segments if item.declared is not None and LONG in item.segment.text
    )
    assert target.declared_kind is None
    items = _long_items(target.index)
    if fmt is PromptFormat.TAGS:
        # The leading untyped tag still needs coverage before the denial proof is reached.
        items.append({"segment": 0, "kind": "attribute", "excerpt": "white mug"})
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        _build(original, items)


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ('{"kind":"negative","text":"red logo"}', PromptFormat.JSON),
        ('{"subject":"mug","negation":"red logo"}', PromptFormat.JSON),
        ('<root><item kind="negative">red logo</item></root>', PromptFormat.XML),
        ("white mug, negative: red logo", PromptFormat.TAGS),
        ("white mug, forbidden=red logo", PromptFormat.TAGS),
    ],
)
def test_a_value_the_prompt_declares_negative_is_always_tainted(
    raw: str, fmt: PromptFormat
) -> None:
    # The kind is read from the parser's own declaration, whatever names are on the path
    # (`kind` and `text` are allowlisted structure names). ``_structure_tainted`` replaces the
    # deleted ``_analyse_segment(...).tainted``.
    original = _envelope(raw, fmt)
    declared = [
        item
        for item in _typed_segments(original, _settings())
        if item.declared is RequirementKind.NEGATIVE
    ]
    assert declared
    for item in declared:
        assert _structure_tainted(item)


def test_a_declared_non_negative_value_over_the_atomic_bound_is_removal_only() -> None:
    raw = '{"subject":"mug","scene":"' + LONG + '"}'
    original = _envelope(raw, PromptFormat.JSON)
    # The default atomic bound (not the wide one) is what makes the value "over the bound".
    settings = fields_settings().model_copy(
        update={"max_atomic_excerpt_units": _settings().max_atomic_excerpt_units}
    )
    segments = _typed_segments(original, settings)
    target = next(item.segment for item in segments if LONG in item.segment.text)
    ledger = _build(original, affirmative_items(_long_items(target.index)), settings=settings)
    for operation in EditOperationKind:
        # Labelled narrow double isolating the guard, with an affirming authority.
        plan = cast(
            AuditPlan,
            SimpleNamespace(
                edits=(
                    SimpleNamespace(
                        requirement_ids=(_requirement_id(ledger, "red"),), operation=operation
                    ),
                )
            ),
        )
        if operation is EditOperationKind.REMOVE:
            require_reviewed_negative_operations(
                ledger, plan, original=original, settings=settings, authority=AFFIRMED
            )
            continue
        # G5i: the `scene` key is a structure name, and no name earns non-removal authority.
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            require_reviewed_negative_operations(
                ledger, plan, original=original, settings=settings, authority=AFFIRMED
            )


# WP8 structured prompts keep authority; documented over-refusals stay removal-only.

WP8_PROMPTS: dict[str, tuple[str, PromptFormat, bool]] = {
    # case: (prompt, format, structure-tainted); any JSON key, XML tag or `key:` taints (G5i)
    "C01": (
        "A portrait of a uniformed person wearing a peaked cap with the approved gold "
        "circular eight-ray sun emblem centered on the cap front.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C02": (
        "lakeside_house, two_story, balcony, mountains, lake",
        PromptFormat.TAGS,
        False,
    ),
    "C03": (
        '{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}',
        PromptFormat.JSON,
        True,
    ),
    "C04": (
        "<request><subjects>children</subjects><action>playing together</action></request>",
        PromptFormat.XML,
        True,
    ),
    "C05": (
        "Exactly three children are playing together in the yard.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C07": (
        '{"subject":"person","object":"umbrella","relation":"person holding the umbrella handle"}',
        PromptFormat.JSON,
        True,
    ),
    "C08": (
        "<request><subject>peaked cap</subject><detail>gold circular eight-ray sun emblem"
        "</detail></request>",
        PromptFormat.XML,
        True,
    ),
    # Was tainted by the denial lexicon ("no modern insignia"); the structure reads no word, so
    # the denial is now the second reader's job (see test_reviewed_ledger_attempt2).
    "C09": (
        "An officer cap with historically correct rank insignia and no modern insignia.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C10": (
        '{"group":"exactly eight adults","edits":[{"target":"far-left light-gray shirt",'
        '"color":"navy"},{"target":"far-right light-gray shirt","color":"red"}],'
        '"preserve":"the six middle people and their clothing"}',
        PromptFormat.JSON,
        True,
    ),
    "C11": (
        "Change only the shirt of the rightmost person to red; preserve the other shirt.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C12": (
        "portrait, peaked_cap, centered_gold_eight_ray_sun_emblem, preserve_face",
        PromptFormat.TAGS,
        False,
    ),
    "C13": (
        "<request><cap-version>approved current gold circular eight-ray sun design"
        "</cap-version></request>",
        PromptFormat.XML,
        True,
    ),
    "C14": (
        "The cap must show the exact tiny gold circular eight-ray sun symbol at final output size.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "zh-mug": ("一个红色的陶瓷杯子放在木桌上", PromptFormat.NATURAL_LANGUAGE, False),
    "json-lake": (
        '{"scene":"quiet lake","weather":"clear sky at dawn"}',
        PromptFormat.JSON,
        True,
    ),
}


@pytest.mark.parametrize("case", sorted(WP8_PROMPTS))
def test_wp8_prose_and_keyless_tags_keep_authority_and_named_structure_does_not(
    case: str,
) -> None:
    raw, fmt, expected = WP8_PROMPTS[case]
    original: PromptEnvelope = _envelope(raw, fmt)
    segments = _typed_segments(original, _settings())
    assert segments
    tainted = [_structure_tainted(item) for item in segments]
    assert any(tainted) is expected, tainted


# End to end through the real fork, registration and registry paths, under the ``required``
# profile with a human packet and an affirming reader: only the structure taint can refuse.

STRUCTURE_E2E: dict[str, tuple[str, PromptFormat, list[dict[str, Any]], str]] = {
    # name: (prompt, format, reviewed items, edited requirement text)
    "json_negative_prompt": (
        '{"subject":"mug","negative_prompt":"red logo"}',
        PromptFormat.JSON,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
    "xml_negative_container": (
        "<root><subject>mug</subject><negative><item>red logo</item></negative></root>",
        PromptFormat.XML,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
            # `root` is an undeclared ancestor: the mug is the planner's to type, not the key's.
            {"segment": 0, "kind": "entity", "excerpt": "mug"},
        ],
        "red",
    ),
    "json_exclusions_array": (
        '{"subject":"mug","exclusions":["red logo"]}',
        PromptFormat.JSON,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
    "xml_unwanted_attribute": (
        '<root><subject>mug</subject><item unwanted="red logo"/></root>',
        PromptFormat.XML,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
            {"segment": 0, "kind": "entity", "excerpt": "mug"},
        ],
        "red",
    ),
}
ROUND_FOUR_CUES: dict[str, tuple[str, str, str, str]] = {
    # name: (prompt, entity, denial clause typed as affirmative, edited text)
    "cjk_before_no": ("杯子no logo", "杯子", "no logo", "logo"),
    # A space keeps "logo" a whole word: since decision 533 an excerpt cut inside "logo2not"
    # is refused as ledger_excerpt_not_exact before any other check can run.
    "digit_before_not": ("logo 2not shown", "logo", "2not shown", "shown"),
    "cjk_around_not": ("标志not出现", "标志", "not出现", "出现"),
}


def _cue_items(name: str) -> list[dict[str, Any]]:
    _, entity, clause, edited = ROUND_FOUR_CUES[name]
    return affirmative_items(
        [
            {"segment": 0, "kind": "entity", "excerpt": entity},
            {"segment": 0, "kind": "attribute", "excerpt": clause, "depends_on": [0]},
            {"segment": 0, "kind": "attribute", "excerpt": edited, "depends_on": [0]},
        ]
    )


def _structure_packet(h: Any, proposal: Any, name: str, *, edited: str) -> Any:
    target = next(
        item
        for item in h.ledger.requirements
        if item.text == edited and item.kind is not RequirementKind.NEGATIVE
    )
    return _v2(
        h,
        proposal,
        name,
        reviewed_plan=_forbidden_plan(h, target.id),
        **HUMAN_REVIEWED_PACKET,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STRUCTURE_E2E))
async def test_operator_denies_non_removal_edit_under_a_foreign_structure_name(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, items, edited = STRUCTURE_E2E[name]
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        fmt=fmt,
        requirements=affirmative_items(items),
        language_fields=required_language_fields(),
    )
    try:
        packet = _structure_packet(h, proposal, "foreign-name", edited=edited)
        with pytest.raises(OperatorReviewError, match=NOT_ALLOWED):
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STRUCTURE_E2E))
async def test_registry_repeats_the_structure_proof_when_the_operator_is_stale(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, items, edited = STRUCTURE_E2E[name]
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        fmt=fmt,
        requirements=affirmative_items(items),
        language_fields=required_language_fields(),
    )
    try:
        packet = _structure_packet(h, proposal, "stale-name", edited=edited)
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
                _register(h, _decision(h, result.child_job_id, "stale-name"))
        chain: list[BaseException] = []
        link: BaseException | None = caught.value
        while link is not None:
            chain.append(link)
            link = link.__cause__ or link.__context__
        assert any(NOT_ALLOWED in str(item) for item in chain)
        assert any(
            frame.filename.endswith("reviewed_authorizations.py")
            for item in chain
            for frame in traceback.extract_tb(item.__traceback__)
        )
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ROUND_FOUR_CUES))
async def test_operator_refuses_a_boundary_cue_the_reader_does_not_affirm(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Migrated from test_operator_refuses_boundary_cue_reproductions (``ledger_negation_unbound``
    # came from the deleted cue reader): the denial typed as affirmative builds, the second
    # reader disagrees, and the required-profile fork refuses before any write.
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=ROUND_FOUR_CUES[name][0],
        requirements=_cue_items(name),
        language_fields=required_language_fields(),
    )
    try:
        packet = _v2(h, proposal, **HUMAN_REVIEWED_PACKET)
        with pytest.raises(OperatorReviewError, match="not_affirmed"):
            fork_reviewed_child(
                h.composition,
                packet,
                evaluated_at=datetime.now(UTC),
                second_reader=Judge("negated"),
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()
