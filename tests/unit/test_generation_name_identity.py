# ruff: noqa: RUF001 (lookalike digits, spaces and dashes are the fixtures under test)
"""R3-NAME-IDENTITY: numeral-bearing names (P3) and unreferenced identities (P4), decision 355.

Fail-closed invariants under test:

- P3: an ASCII digit run is lifted from the numeral refusal only where the trusted ledger
  and ``digit_in_name_position`` prove it part of one ENTITY name; the keyword then carries
  a ``name-key-v1`` key and counts as matched only when the knowledge service echoes that
  key for an approved concept label or alias. Anything else is refused or capped.
- P4: under ``identity_without_reference: cap`` a trusted in-scope IDENTITY passes only
  when an approved reference of an ENTITY it depends on was SENT to the generator.

Gemini pre-mortem (``.tmp/pm-state/name-identity-pm-g.md``) top-10 map:

1. test_an_index_noun_name_never_reaches_the_roster, test_index_noun_names_are_refused
2. test_p4_caps_a_job_with_retrieval_off
3. test_p4_inspects_sent_references_not_matched_keywords,
   test_p4_caps_a_job_whose_matched_reference_the_generator_limit_dropped
4. test_an_identity_with_no_entity_dependency_caps
5. test_null_and_absent_name_keys_parse_and_digest_alike
6. test_name_key_pins_unicode_spaces_and_dashes
7. test_eth_never_folds_to_d
8. test_identities_in_the_negative_scope_never_cap
9. test_index_noun_names_are_refused (zero and ordinal rows)
10. test_the_acceptance_keys_are_required_and_validated (retrieval key:
    test_generation_retrieval_config.py)

Labelled doubles only; nothing here is live inference or a live knowledge service.
"""

from __future__ import annotations

import itertools
import json
import unicodedata
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import GenerationAcceptanceSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_keyword_gate import (
    _SUBJECT_PUNCTUATION,
    NUMERAL,
    SUBJECT_CHARACTER,
    digit_in_name_position,
    digit_runs,
    generation_subject_is_safe,
    generation_subject_refusal,
)
from image_correction.generation_pipeline import PlanOutcome
from image_correction.generation_references import (
    GenerationKeyword,
    GenerationReferenceError,
    compile_generation_roster,
)
from image_correction.generation_retrieval import (
    IDENTITY_UNREFERENCED,
    build_generation_keyword_set,
    build_retrieval_request,
    check_identity_unreferenced,
)
from image_correction.generation_retrieval import _wholly_quoted as wholly_quoted
from image_correction.knowledge_auto_bundles import (
    AutoBundleError,
    AutoBundleRequest,
    auto_bundle_request_sha256,
    normalize_auto_bundle_request,
)
from image_correction.knowledge_name_match import (
    NameMatchError,
    concept_name_keys,
    is_name_key,
    name_key,
)
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import RequirementLedger
from tests.config_factories import generation_acceptance_payload
from tests.unit.auto_reference_doubles import JOB_ID, Ref, _concept_evidence
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.generation_retrieval_doubles import allocate, built_bundle, material_for
from tests.unit.test_generation_pipeline_failures import dated, finished
from tests.unit.test_generation_retrieval import (
    PLANNER,
    Service,
    _client,
    _keyword_set,
    _retrieve,
    retrieval_settings,
)
from tests.unit.test_generation_retrieval_attacks import _prose

LANDMARK = "entity:Landmark 81"


def _acceptance(**overrides: Any) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**overrides))


# Committed profiles: cap, quoted text exempt (decision 374); both values are tested.
EXEMPT = _acceptance()
CAP = _acceptance(quoted_identity_exempt=False)
UNCAPPED = _acceptance(identity_without_reference="uncapped", quoted_identity_exempt=False)


def _ids(ledger: RequirementLedger, kind: str) -> list[str]:
    return [item.id for item in ledger.requirements if item.kind.value == kind]


# name-key-v1 (knowledge_name_match).


@pytest.mark.parametrize(
    "text", ["Landmark 81", "landmark81", "LANDMARK 81", "Landmark-81", "landmark - 81"]
)
def test_name_key_folds_case_spaces_and_hyphens(text: str) -> None:
    assert name_key(text) == "landmark|81|"


def test_name_key_folds_d_with_stroke_and_marks() -> None:
    assert name_key("Đường 9") == "duong|9|"
    assert name_key("ĐƯỜNG-9") == "duong|9|"


def test_eth_never_folds_to_d() -> None:
    # Pre-mortem 1.2: Latin Eth (U+00D0, Icelandic) is a different letter from D with stroke.
    eth, stroke = name_key("Ðuong 9"), name_key("Đuong 9")
    assert stroke == "duong|9|" and eth is not None and eth != stroke


@pytest.mark.parametrize(
    "text",
    [
        "81",  # no letter
        "Landmark #81",
        "Landmark 8.1",
        "Landmark 81!",
        "Landmark ８１",  # fullwidth digits
        "Landmark ٨١",  # Arabic-Indic digits
        "Landmark ¹",  # superscript one
        "Landmark Ⅷ",  # Roman numeral eight
        "Landmark 8⃝",  # enclosing circle mark (pre-mortem 1.4)
        "Landmark 81⃣",  # enclosing keycap
        "Landmark 8ः",  # a spacing mark on a digit
        "ःLandmark 8",  # a mark with no base
        "五 81",  # a numeric letter
        "",
    ],
)
def test_name_key_refuses_anything_outside_the_allowlist(text: str) -> None:
    assert name_key(text) is None


_UNICODE_SEPARATORS = sorted(
    char
    for char in map(chr, range(0x80, 0x3100))
    if unicodedata.category(char) in {"Zs", "Pd"} or char in {"​", "‌", "‍", "⁠", "﻿"}
)


@pytest.mark.parametrize("separator", _UNICODE_SEPARATORS, ids=lambda char: f"U+{ord(char):04X}")
def test_name_key_pins_unicode_spaces_and_dashes(separator: str) -> None:
    # Pre-mortem 1.3: only ASCII space and hyphen are dropped; every other space (Zs), dash
    # (Pd) or zero-width character keeps the key from matching the ASCII label's key.
    assert name_key(f"Landmark{separator}81") != "landmark|81|"


def test_concept_name_keys_read_only_active_concept_labels_and_aliases() -> None:
    active = Ref("lm-1", concept_labels=("Landmark 81", "Vincom-81", "Bitexco Tower"))
    document = json.dumps({"evidence": [*_concept_evidence(active), {"subject": {"x": 1}}]})
    assert concept_name_keys(document) == {"landmark|81|", "vincom|81|", "bitexcotower"}
    retired = Ref("lm-2", concept_labels=("Landmark 81",), concept_state="withdrawn")
    assert concept_name_keys(json.dumps({"evidence": _concept_evidence(retired)})) == set()
    assert concept_name_keys(json.dumps({"evidence": []})) == set()


@pytest.mark.parametrize(
    "document",
    [
        "not json",
        "{}",
        '{"evidence": {}}',
        '{"evidence": [1]}',
        '{"evidence": [{"subject": []}]}',
        '{"evidence": [{"subject": {"concept_id": "c"}}]}',
    ],
)
def test_an_unreadable_concept_list_raises(document: str) -> None:
    with pytest.raises(NameMatchError):
        concept_name_keys(document)


@given(st.text(max_size=40))
def test_name_key_is_an_ascii_digit_fixpoint_property(text: str) -> None:
    key = name_key(text)
    if key is None:
        return
    assert is_name_key(key)
    assert " " not in key and "-" not in key
    digits = [char for char in key if unicodedata.numeric(char, None) is not None]
    assert all(char in "0123456789" for char in digits)
    assert any(unicodedata.category(char).startswith("L") for char in key)
    categories = [unicodedata.category(char) for char in key]
    assert "Me" not in categories and not categories[0].startswith("M")
    assert not any(
        before in "0123456789" and unicodedata.category(after).startswith("M")
        for before, after in itertools.pairwise(key)
    )


# P3 keyword extraction (generation_keywords, generation_keyword_gate).


@pytest.mark.parametrize(
    ("tags", "key", "digits"),
    [
        (LANDMARK, "landmark|81|", {"81"}),
        ("entity:landmark81", "landmark|81|", {"81"}),
        ("entity:LANDMARK 81", "landmark|81|", {"81"}),
        ("entity:Landmark-81", "landmark|81|", {"81"}),
        ("entity:Landmark 081", "landmark|081|", {"081"}),
        ("entity:Đường 9", "duong|9|", {"9"}),
        # Typo or ordinary noun: a candidate only; no approved label matches it, so it caps.
        ("entity:landmak81", "landmak|81|", {"81"}),
        ("entity:dog 2", "dog|2|", {"2"}),
    ],
)
def test_a_proven_name_digit_becomes_a_name_keyed_request(
    tags: str, key: str, digits: set[str]
) -> None:
    keyword_set = _keyword_set(tags)
    (item,) = keyword_set.keywords
    assert (item.status, item.name_key, set(item.waived_digits)) == ("request", key, digits)
    assert keyword_set.cap_reasons == ()


@pytest.mark.parametrize(
    "tags",
    [
        "entity:Landmark 81",  # NBSP
        "entity:Landmark​81",  # ZWSP
        "entity:Landmark–81",  # en dash
        "entity:Landmark ８１",
        "entity:Landmark ٨١",
        "entity:Landmark 8⃝",
        "entity:Landmark 8¹",
        "entity:Landmark 0",  # zero is a quantity, never lifted
        "entity:Landmark 00",
        "entity:Landmark 81st",
        "entity:Route 81-82",
        "entity:Boeing 737-800",
        "entity:Version 8.1",
        "entity:Landmark #81",
        "entity:81",
        "entity:Quoc lo 1A",
        "entity:Landmark 81 Tower",  # residual: a mid-name digit is not a name position
        "entity:image 81",
        "entity:Picture 81",
        "entity:Image 2",
        "entity:Reference 81",
        "entity:Photo 2",
        "entity:Figure 2",
        "entity:img 3",
    ],
)
def test_index_noun_names_are_refused(tags: str) -> None:
    keyword_set = _keyword_set(tags)
    assert not keyword_set.requested
    assert all(item.name_key is None and not item.waived_digits for item in keyword_set.keywords)
    assert keyword_set.cap_reasons


@pytest.mark.parametrize(("text", "named"), [("Landmark 81", True), ("Landmark 0", False)])
def test_an_all_zero_run_is_never_in_name_position(text: str, named: bool) -> None:
    # The zero-quantity denial refuses "Landmark 0" first; the P3 veto refuses it on its own.
    end = len(text)
    assert digit_in_name_position(text, 9, end, entity=(0, end), segment=(0, end)) is named
    assert digit_in_name_position("Landmark 00", 9, 11, entity=(0, 11), segment=(0, 11)) is False


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("「Landmark 81」", True),
        ("（Landmark 81）", True),
        ("Landmark 81’s", False),  # U+2019 is an apostrophe (Pf), not a closing bracket
        ("Landmark 81。", False),  # a sentence mark is no bracket (the segmenter ends the clause)
    ],
)
def test_f01_the_digit_veto_reads_closing_brackets_but_not_apostrophes(
    text: str, named: bool
) -> None:
    start = text.index("81")
    first = text.index("L")
    assert (
        digit_in_name_position(
            text, start, start + 2, entity=(first, start + 2), segment=(0, len(text))
        )
        is named
    )


def test_refuse_mode_keeps_every_digit_a_numeral_refusal() -> None:
    keyword_set = _keyword_set(LANDMARK, source_settings=retrieval_settings(name_numerals="refuse"))
    assert [(item.status, item.name_key) for item in keyword_set.keywords] == [
        ("query_unsupported", None)
    ]
    assert keyword_set.cap_reasons == ("query_unsupported",)


def test_a_name_beside_a_plain_entity_keeps_both() -> None:
    keyword_set = _keyword_set("entity:girl, entity:Landmark 81")
    assert [(item.query, item.name_key) for item in keyword_set.requested] == [
        ("girl", None),
        ("landmark 81", "landmark|81|"),
    ]


def _prose_set(text: str, items: Any, **updates: Any) -> Any:
    original, ledger = _prose(text, items)
    return build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=retrieval_settings(**updates)
    )


def test_a_name_in_prose_is_lifted() -> None:
    keyword_set = _prose_set(
        "bird past Landmark 81",
        [("entity", "bird", None), ("entity", "Landmark 81", None), ("relation", "past", [0, 1])],
    )
    assert [(item.query, item.name_key) for item in keyword_set.requested] == [
        ("bird", None),
        ("landmark 81", "landmark|81|"),
    ]


def test_a_negated_name_is_never_requested() -> None:
    keyword_set = _prose_set(
        "park without Landmark 81",
        [
            ("entity", "park", None),
            ("entity", "Landmark 81", None),
            ("negative", "without Landmark 81", [1]),
        ],
    )
    assert [item.query for item in keyword_set.requested] == ["park"]
    assert all(item.name_key is None for item in keyword_set.keywords)


def test_a_dependent_count_on_the_digit_vetoes_the_lift() -> None:
    # R-239 rule d: the planner read "81" as a count of the entity, so it is not a name.
    keyword_set = _prose_set("Landmark 81", [("entity", "Landmark 81", None), ("count", "81", [0])])
    assert all(item.name_key is None for item in keyword_set.keywords)
    assert not keyword_set.requested


_NAMED_LANDMARKS = [
    ("Landmark 81", [("entity", "Landmark 81", None), ("identity", "Landmark 81", [0])]),
    (
        "girl at Landmark 81",
        [
            ("entity", "girl", None),
            ("entity", "Landmark 81", None),
            ("identity", "Landmark 81", [1]),
            ("relation", "at Landmark 81", [0, 1]),
        ],
    ),
]


@pytest.mark.parametrize(("text", "items"), _NAMED_LANDMARKS)
def test_an_identity_naming_exactly_the_entity_confirms_the_name(text: str, items: Any) -> None:
    # B6: planner V14 types a named landmark as an ENTITY plus an IDENTITY on the same span.
    keyword_set = _prose_set(text, items)
    assert ("landmark 81", "landmark|81|") in [
        (item.query, item.name_key) for item in keyword_set.requested
    ]
    assert _p4(text, items) is True
    assert _p4(text, items, sent=("Landmark 81",)) is False


_BRACKETED_NAMES = [
    ("「Landmark 81」", "Landmark 81", "landmark 81", "landmark|81|"),
    ("girl at 「Landmark 81」", "Landmark 81", "landmark 81", "landmark|81|"),
    ("『Landmark 81』", "Landmark 81", "landmark 81", "landmark|81|"),
    ("（Landmark 81）", "Landmark 81", "landmark 81", "landmark|81|"),
    ("「Henry VIII」", "Henry VIII", "henry viii", "henry viii"),
]


def _bracketed_items(text: str, name: str) -> list[Any]:
    if text.startswith("girl"):
        return [
            ("entity", "girl", None),
            ("entity", name, None),
            ("identity", name, [1]),
            ("relation", f"at 「{name}」", [0, 1]),
        ]
    return [("entity", name, None), ("identity", name, [0])]


@pytest.mark.parametrize(("text", "name", "query", "key"), _BRACKETED_NAMES)
def test_f01_a_name_in_cjk_or_fullwidth_brackets_gets_the_name_waiver(
    text: str, name: str, query: str, key: str
) -> None:
    # F-01: "」" and the other closing brackets close the name clause like ")" does; the
    # opening "「" before the name is no counting position.
    keyword_set = _prose_set(text, _bracketed_items(text, name))
    assert query in [item.query for item in keyword_set.requested]
    assert any(item.query == query and item.status == "request" for item in keyword_set.keywords)


@pytest.mark.parametrize(
    ("text", "items"),
    [
        # A count of the entity, a negation, a possessive or a following word keeps the refusal.
        (
            "「Landmark 81」",
            [("entity", "Landmark 81", None), ("count", "81", [0])],
        ),
        (
            "park without 「Landmark 81」",
            [
                ("entity", "park", None),
                ("entity", "Landmark 81", None),
                ("negative", "without 「Landmark 81」", [1]),
            ],
        ),
        (
            "「Landmark 81 towers」",
            [
                ("entity", "Landmark 81", None),
                ("identity", "Landmark 81", [0]),
                ("entity", "towers", None),
            ],
        ),
    ],
)
def test_f01_a_count_negation_or_counting_position_beside_brackets_still_refuses(
    text: str, items: Any
) -> None:
    keyword_set = _prose_set(text, items)
    assert all(item.name_key is None for item in keyword_set.keywords)
    assert not any(item.query == "landmark 81" for item in keyword_set.requested)


def test_an_identity_over_the_digit_alone_still_vetoes_the_name() -> None:
    keyword_set = _prose_set(
        "Landmark 81", [("entity", "Landmark 81", None), ("identity", "81", [0])]
    )
    assert not keyword_set.requested
    assert all(item.name_key is None for item in keyword_set.keywords)


def test_number_words_refuse_an_identity_on_the_name_under_refuse_mode() -> None:
    # R-239 rule c is unchanged under ``refuse``; ``record_match`` admits the naming
    # IDENTITY for name numerals (decision 380, test_generation_name_numerals.py).
    keyword_set = _prose_set(
        "Henry VIII.",
        [("entity", "Henry VIII", None), ("identity", "Henry VIII", [0])],
        name_numerals="refuse",
    )
    assert not keyword_set.requested


# The gate's lift (generation_subject_refusal).

_SUBJECT_ALPHABET = st.sampled_from(
    list("abLmk ") + list("0123456789") + ["-", ".", "#", "８", "٨", " ", "–"]
)
_SUBJECTS = st.text(_SUBJECT_ALPHABET, min_size=1, max_size=16)


@given(_SUBJECTS, st.data())
def test_a_digit_lift_only_lifts_the_numeral_refusal_property(subject: str, data: Any) -> None:
    runs = sorted({subject[start:end] for start, end in digit_runs(subject)})
    waived = frozenset(data.draw(st.lists(st.sampled_from(runs), unique=True)) if runs else [])
    wider = waived | frozenset(
        data.draw(st.lists(st.sampled_from(runs), unique=True)) if runs else []
    )
    plain = generation_subject_refusal(subject)
    lifted = generation_subject_refusal(subject, waived_digits=waived)
    # A refusal for any other reason is never lifted (its code may differ: a lifted run can
    # meet a later rule first); an admitted subject stays admitted. Without a waiver an
    # ASCII digit refuses as a subject character, so that code counts as a numeral one only
    # when every other character is allowed.
    foreign = any(
        unicodedata.category(char)[0] not in {"L", "M"}
        and char not in _SUBJECT_PUNCTUATION
        and char not in "0123456789"
        for char in subject
    )
    if plain is not None and (plain not in {NUMERAL, SUBJECT_CHARACTER} or foreign):
        assert lifted is not None
    if plain is None:
        assert lifted is None
    # Monotone: more waived runs never refuse what fewer admitted.
    if lifted is None:
        assert generation_subject_refusal(subject, waived_digits=wider) is None
        # Admitted only when every numeral is an ASCII digit of a waived run.
        assert all(
            char in "0123456789" for char in subject if unicodedata.numeric(char, None) is not None
        )
        assert {subject[start:end] for start, end in digit_runs(subject)} <= waived


@pytest.mark.parametrize("subject", ["Picture 81", "Image 2", "image 81", "Reference 81", "img 3"])
def test_an_index_noun_subject_is_unsafe_even_with_its_digits_waived(subject: str) -> None:
    run = subject.rsplit(" ", 1)[1]
    assert not generation_subject_is_safe(subject, waived_digits=frozenset({run}))


# P3 allocation: the echoed name key binds the match (generation_references).


def _named_keyword(subject: str, key: str | None, digits: frozenset[str]) -> GenerationKeyword:
    return GenerationKeyword(
        keyword_id="G1",
        requirement_id="R1",
        ledger_requirement_id="R1",
        source="original",
        query=subject.casefold(),
        status="request",
        subject=subject,
        name_key=key,
        waived_digits=digits,
    )


def test_a_name_key_and_its_waived_digits_come_together() -> None:
    with pytest.raises(GenerationReferenceError):
        _named_keyword("Landmark 81", "landmark|81|", frozenset())
    with pytest.raises(GenerationReferenceError):
        _named_keyword("Landmark 81", None, frozenset({"81"}))


def _allocation(subject: str, *, key: str | None, echo: str | None, labels: tuple[str, ...]) -> Any:
    keyword = _named_keyword(subject, key, frozenset({"81"}) if key else frozenset())
    built = built_bundle(
        [("R1", keyword.query, [Ref("lm-1", concept_labels=labels)])],
        name_keys=None if echo is None else {"R1": echo},
    )
    return allocate(material_for(built, [keyword]))


def test_an_echoed_name_match_sends_the_reference_with_the_name_subject() -> None:
    allocation = _allocation(
        "Landmark 81", key="landmark|81|", echo="landmark|81|", labels=("Landmark 81",)
    )
    assert [(item.record_id, item.subject) for item in allocation.references] == [
        ("lm-1", "Landmark 81")
    ]
    assert allocation.resolutions == {"G1": "matched"} and allocation.cap_reasons == ()


@pytest.mark.parametrize(
    ("key", "echo", "labels"),
    [
        ("landmark|81|", None, ("Landmark 81",)),  # a v1 bundle never proves a name
        ("landmark|81|", "landmark|81|", ("Landmark 72",)),  # service dropped every candidate
        (None, "landmark|81|", ("Landmark 81",)),  # an echo the keyword never asked for
    ],
)
def test_a_missing_or_foreign_name_echo_is_no_match_and_caps(
    key: str | None, echo: str | None, labels: tuple[str, ...]
) -> None:
    allocation = _allocation(
        "Landmark 81" if key else "landmark tower", key=key, echo=echo, labels=labels
    )
    assert allocation.references == ()
    assert allocation.resolutions == {"G1": "no_match_above_threshold"}
    assert allocation.cap_reasons == ("query_unsupported",)


def test_a_v1_bundle_without_name_keys_still_allocates_as_before() -> None:
    # Resume of a stored pre-P3 bundle: no keyword and no resolution holds a key.
    allocation = _allocation("cat", key=None, echo=None, labels=())
    assert [item.record_id for item in allocation.references] == ["lm-1"]
    assert allocation.cap_reasons == ()


@pytest.mark.parametrize("subject", ["Picture 81", "Image 81", "Reference 81"])
def test_an_index_noun_name_never_reaches_the_roster(subject: str) -> None:
    # Pre-mortem 4.1/4.2: even a forged name-keyed keyword whose approved label matches is
    # dropped before the roster, so the compiled prompt names no foreign image index.
    key = name_key(subject)
    allocation = _allocation(subject, key=key, echo=key, labels=(subject,))
    assert allocation.references == ()
    assert {item.outcome for item in allocation.allocations} == {"dropped_subject_unresolved"}
    for style in ("qwen_angle", "picture_n", "image_n", "caption"):
        compile_generation_roster(allocation.references, style=style)


# P3 end to end over the real client and freezer (labelled service double).


def _landmark(labels: tuple[str, ...], **ref: Any) -> tuple[Any, Service]:
    keyword_set = _keyword_set(LANDMARK)
    (item,) = keyword_set.keywords
    service = Service({item.requirement_id: [Ref("lm-1", concept_labels=labels, **ref)]})
    return _retrieve(keyword_set, lambda: _client(service)), service


@pytest.mark.parametrize("labels", [("Landmark 81",), ("Vincom Tower", "LANDMARK-81")])
def test_an_approved_label_or_alias_with_the_name_key_sends_the_reference(
    labels: tuple[str, ...],
) -> None:
    outcome, service = _landmark(labels)
    body = json.loads(service.requests[0].content)
    assert body["request_version"] == "auto-bundle-request-v2"
    assert [item["name_key"] for item in body["keywords"]] == ["landmark|81|"]
    bundle = outcome.bundle
    assert [item.record_id for item in bundle.references] == ["lm-1"]
    assert bundle.cap_reasons == ()


@pytest.mark.parametrize(
    ("labels", "state"),
    [((), "active"), (("Landmark 72",), "active"), (("Landmark 81",), "withdrawn")],
)
def test_no_approved_label_with_the_key_is_text_only_and_capped(
    labels: tuple[str, ...], state: str
) -> None:
    outcome, service = _landmark(labels, concept_state=state)
    resolution = service.built.bundle.keywords[0]
    assert resolution.name_key == "landmark|81|" and resolution.status == "no_match_above_threshold"
    assert {drop.reason for drop in resolution.drops} == {"dropped_name_mismatch"}
    assert outcome.bundle.references == ()
    assert outcome.bundle.cap_reasons == ("query_unsupported",)


def test_a_keyword_without_digits_keeps_the_v1_body() -> None:
    keyword_set = _keyword_set("entity:cat")
    (item,) = keyword_set.keywords
    service = Service({item.requirement_id: [Ref("cat-1")]})
    _retrieve(keyword_set, lambda: _client(service))
    body = json.loads(service.requests[0].content)
    assert body["request_version"] == "auto-bundle-request-v1"
    assert all("name_key" not in keyword for keyword in body["keywords"])


class _StrippingService(Service):
    """Labelled double of a tampering intermediary: removes the echoed name key."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        response = super().__call__(request)
        if request.method != "POST":
            return response
        document = json.loads(response.content)
        for item in document["keywords"]:
            item.pop("name_key", None)
        return httpx.Response(200, json=document)


def test_a_stripped_name_echo_fails_the_bundle_and_caps() -> None:
    # Pre-mortem 6.2: the echo is inside the bundle digest, so removing it is refused.
    keyword_set = _keyword_set(LANDMARK)
    (item,) = keyword_set.keywords
    service = _StrippingService(
        {item.requirement_id: [Ref("lm-1", concept_labels=("Landmark 81",))]}
    )
    outcome = _retrieve(keyword_set, lambda: _client(service))
    assert outcome.bundle.references == () and outcome.bundle.retrieval_failure is not None
    assert outcome.bundle.cap_reasons


def _request(keyword: dict[str, Any], version: str = "auto-bundle-request-v2") -> AutoBundleRequest:
    return AutoBundleRequest.model_validate(
        {
            "request_version": version,
            "job_id": JOB_ID,
            "ledger_sha256": "a" * 64,
            "destination": "local",
            "keywords": [
                {
                    "requirement_id": "R1",
                    "requirement_kind": "entity",
                    "polarity": "positive",
                    "facets": [],
                    **keyword,
                }
            ],
        }
    )


def _digest(request: AutoBundleRequest) -> str:
    keywords = normalize_auto_bundle_request(request, max_keywords=4, max_query_characters=128)
    return auto_bundle_request_sha256("generation_retrieval", request, keywords)


def test_null_and_absent_name_keys_parse_and_digest_alike() -> None:
    absent = _request({"query": "cat"})
    null = _request({"query": "cat", "name_key": None})
    assert absent == null and _digest(absent) == _digest(null)
    # The serialized body never carries a null key, and v1 bytes never mention it.
    assert "name_key" not in absent.model_dump_json()
    v1 = _request({"query": "cat"}, "auto-bundle-request-v1")
    assert _digest(v1) != _digest(absent)
    assert "name_key" not in v1.model_dump_json()
    named = _request({"query": "Landmark 81", "name_key": "landmark|81|"})
    assert _digest(named) != _digest(_request({"query": "Landmark 81"}))


def test_the_client_request_matches_the_server_digest_rule() -> None:
    keyword_set = _keyword_set("entity:girl, entity:Landmark 81")
    request = build_retrieval_request(keyword_set, job_id=JOB_ID)
    reparsed = AutoBundleRequest.model_validate_json(request.model_dump_json())
    assert reparsed == request and _digest(reparsed) == _digest(request)
    assert [item.name_key for item in request.keywords] == [None, "landmark|81|"]


def test_a_v1_request_with_a_name_key_is_refused() -> None:
    with pytest.raises(ValidationError, match="needs auto-bundle-request-v2"):
        _request({"query": "Landmark 81", "name_key": "landmark|81|"}, "auto-bundle-request-v1")


@pytest.mark.parametrize(
    ("query", "key", "code"),
    [
        ("Landmark 81", "Landmark81", "name_key_invalid"),  # not a fixpoint
        ("Landmark 81", "81", "name_key_invalid"),  # no letter
        ("Landmark 81", "landmark|82|", "name_key_not_in_query"),
        ("cat", "landmark|81|", "name_key_not_in_query"),
    ],
)
def test_the_server_refuses_a_name_key_its_query_does_not_hold(
    query: str, key: str, code: str
) -> None:
    with pytest.raises(AutoBundleError) as caught:
        _digest(_request({"query": query, "name_key": key}))
    assert caught.value.code == code


# P4: check_identity_unreferenced (generation_retrieval).


def _p4(text: str, items: Any, *, sent: tuple[str, ...] = (), settings: Any = CAP) -> bool:
    """``sent`` names the excerpts of the requirements a reference was sent for (an entity
    excerpt, else any requirement's)."""

    original, ledger = _prose(text, items)
    by_excerpt = {
        text[item.source.start : item.source.end]: item.id
        for item in sorted(ledger.requirements, key=lambda item: item.kind.value == "entity")
    }
    return check_identity_unreferenced(
        ledger,
        original=original,
        sent_requirement_ids={by_excerpt[excerpt] for excerpt in sent},
        settings=settings,
    )


NIKE = [("entity", "cap", None), ("identity", "Nike", [0])]


def test_p4_passes_only_when_a_dependency_reference_was_sent() -> None:
    assert _p4("Nike cap", NIKE)
    assert not _p4("Nike cap", NIKE, sent=("cap",))
    # The identity's own id is not an entity: sending "for" it proves nothing.
    assert _p4("Nike cap", NIKE, sent=("Nike",))
    assert not _p4("Nike cap", NIKE, settings=UNCAPPED)


def test_p4_inspects_sent_references_not_matched_keywords() -> None:
    items = [*NIKE, ("entity", "shoe", None)]
    assert _p4("Nike cap, shoe", items, sent=("shoe",))
    assert not _p4("Nike cap, shoe", items, sent=("cap", "shoe"))


def test_an_identity_with_no_entity_dependency_caps() -> None:
    assert _p4("Nike cap", [("entity", "cap", None), ("identity", "Nike", [])], sent=("cap",))
    assert _p4("Nike", [("identity", "Nike", None)])


def test_a_ledger_without_identity_is_never_capped() -> None:
    assert not _p4("red cap", [("entity", "cap", None), ("attribute", "red", [0])])


@pytest.mark.parametrize(
    ("text", "items"),
    [
        # Direct: the identity lies inside the negative excerpt.
        (
            "cap without Nike logo",
            [
                ("entity", "cap", None),
                ("entity", "logo", None),
                ("identity", "Nike", [1]),
                ("negative", "without Nike logo", [1]),
            ],
        ),
        # Transitive (pre-mortem 5.3): the identity depends on a negated entity only.
        (
            "Nike logo not shown",
            [
                ("entity", "logo", None),
                ("identity", "Nike", [0]),
                ("negative", "logo not shown", [0]),
            ],
        ),
    ],
)
def test_identities_in_the_negative_scope_never_cap(text: str, items: Any) -> None:
    assert not _p4(text, items)


def test_an_untrusted_ledger_gets_no_extra_cap() -> None:
    from image_correction.requirement_ledger import CoverageVerdict

    original, ledger = _prose("Nike cap", NIKE)
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    assert not check_identity_unreferenced(
        untrusted, original=original, sent_requirement_ids=(), settings=CAP
    )


def test_an_unprovable_negative_scope_caps() -> None:
    original, ledger = _prose("Nike cap", NIKE)
    other: PromptEnvelope = original.model_copy(update={"raw_content": "Nike hat"})
    assert check_identity_unreferenced(
        ledger, original=other, sent_requirement_ids={ledger.requirements[0].id}, settings=CAP
    )


@pytest.mark.parametrize(
    ("raw", "excerpt", "quoted"),
    [
        ('cap reading "Nike"', "Nike", True),
        ('cap reading "Nike"', '"Nike"', True),
        ("cap reading “Nike”", "Nike", True),
        ("cap reading «Nike»", "Nike", True),
        ("cap reading 「Nike」", "Nike", True),
        ('cap reading “Nike"', "Nike", False),  # mismatched pair
        ("cap reading »Nike«", "Nike", False),  # reversed pair
        ('cap reading "Nike', "Nike", False),
        ("cap reading Nike", "Nike", False),
        ('"cap" Nike" logo"', "Nike", False),  # odd straight-quote parity: Nike is outside
        ('"cap" "Nike"', "Nike", True),
        ('cap "Nike" and "Puma"', "Nike", True),
        ('cap "Nike and Puma"', "Nike", False),  # only part of the quoted text
        ('cap " "', " ", False),  # blank inner text
    ],
)
def test_wholly_quoted_needs_one_matched_pair_around_the_exact_span(
    raw: str, excerpt: str, quoted: bool
) -> None:
    start = raw.index(excerpt, 4)
    item = SimpleNamespace(source=SimpleNamespace(start=start, end=start + len(excerpt)))
    prompt_format = PromptFormat.NATURAL_LANGUAGE
    assert wholly_quoted(raw, prompt_format, item) is quoted  # type: ignore[arg-type]


def test_a_quoted_identity_is_exempt_only_when_the_profile_says_so() -> None:
    items = [("entity", "cap", None), ("identity", '"Nike"', [0])]
    assert _p4('cap "Nike"', items)
    assert not _p4('cap "Nike"', items, settings=EXEMPT)
    # An unquoted identity is never exempt.
    assert _p4("Nike cap", NIKE, settings=EXEMPT)


def test_the_acceptance_keys_are_required_and_validated() -> None:
    assert (EXEMPT.identity_without_reference, EXEMPT.quoted_identity_exempt) == ("cap", True)
    committed = pipeline_settings().acceptance
    assert (committed.identity_without_reference, committed.quoted_identity_exempt) == ("cap", True)
    assert (CAP.quoted_identity_exempt, UNCAPPED.identity_without_reference) == (False, "uncapped")
    for field in ("identity_without_reference", "quoted_identity_exempt"):
        payload = generation_acceptance_payload()
        del payload[field]
        with pytest.raises(ValidationError, match="declare every setting explicitly"):
            GenerationAcceptanceSettings.model_validate(payload)
    for override in (
        {"identity_without_reference": "off"},
        {"identity_without_reference": None},
        {"quoted_identity_exempt": "yes"},
        {"identity_without_reference": "uncapped", "quoted_identity_exempt": True},
    ):
        with pytest.raises(ValidationError):
            _acceptance(**override)


# P4 in the pipeline (generation_pipeline): retrieval off, dropped references, the control.


@pytest.mark.asyncio
async def test_p4_caps_a_job_with_retrieval_off(tmp_path: Any) -> None:
    text = "entity:cap, identity:Nike"
    for acceptance, state in ((CAP, GenerationJobState.COMPLETED_UNVERIFIED), (UNCAPPED, None)):
        settings = pipeline_settings(acceptance=acceptance)
        assert settings.retrieval.mode == "off"
        stages = ScriptedStages(settings)
        stages.plan_text = text
        service, _, _ = make_service(
            tmp_path / acceptance.identity_without_reference, stages, settings=settings
        )
        job = await finished(service, n=1)
        caps = job.record["caps"]
        if state is None:
            assert IDENTITY_UNREFERENCED not in caps
        else:
            assert job.state is state and IDENTITY_UNREFERENCED in caps, job.record
        await service.aclose()


def _prose_plan(settings: Any) -> tuple[PlanOutcome, str, str]:
    text = "Nike cap"
    original, ledger = _prose(text, NIKE)
    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings.retrieval
    )
    (entity,) = _ids(ledger, "entity")
    return PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner"), text, entity


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "capped"), [(0, True), (4, False)])
async def test_p4_caps_a_job_whose_matched_reference_the_generator_limit_dropped(
    tmp_path: Any, limit: int, capped: bool
) -> None:
    settings = pipeline_settings(retrieval=retrieval_settings())
    plan, text, entity = _prose_plan(settings)
    knowledge = Service({entity: [Ref("cap-1")]})
    stages = ScriptedStages(
        settings, reference_limit=limit, retrieval_client_factory=lambda: _client(knowledge)
    )
    stages.plan_text = text
    stages.plan_override = plan
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert knowledge.built.bundle.keywords[0].status == "matched"
    assert (IDENTITY_UNREFERENCED in job.record["caps"]) is capped, job.record
    if capped:
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    await service.aclose()


def test_tags_ledgers_declare_identity_without_a_binding() -> None:
    # A structured "identity:" tag binds no entity, so it always caps (fail-closed).
    _, ledger = tags_ledger("entity:cap, identity:Nike")
    (identity,) = [item for item in ledger.requirements if item.kind.value == "identity"]
    assert identity.depends_on == ()
