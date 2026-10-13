"""Decision 302c (R-073, R-195, R-248): a relative edit count is verified as M + change.

A removal or addition of the bound entity ("remove one of the cups", "add two more mugs")
names no total, so its item also reads the SOURCE count M in the same call. The application
reads the change from the text; a pass needs a typed SOURCE count and a candidate count
equal to M + change. CPU only: every reply here is a hand-written labelled double.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.count_claims import ClaimKind, read_change, read_claim
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    CountObservation,
    application_change,
    attested_change,
    attested_total,
    count_check_status,
    expected_total,
    observe_count,
)
from image_correction.count_removal import (
    CountBinding,
    count_bindings,
    removal_attested,
    stored_count_bindings,
    stored_removal_source,
)
from image_correction.observation_verify import (
    COUNT_REVISIONS,
    OTHER_KEY,
    SOURCE_COUNT_SYSTEM_TEXT,
    SOURCE_COUNT_VERIFY_REVISION,
    SOURCE_REVISIONS,
    ObservationVerifyError,
    assemble_verification_payload,
    render_verification_user_text,
    verification_schema,
)
from image_correction.verification_contracts import RequirementCheck
from image_correction.visual_composition import _count_fields
from image_correction.visual_verifier import (
    VerificationRequirementInput,
    VisualVerificationRequest,
)
from tests.unit.test_count_entities_plumbing import _request as generation_request
from tests.unit.test_count_removal import T1_PROMPT, T2_PROMPT, count_plan, t1_ledger, t2_ledger
from tests.unit.test_observation_verify import _observation_settings
from tests.unit.test_visual_verifier import RecordingTransport, verification_request, verifier

SAT = RequirementStatus.SATISFIED
UNV = RequirementStatus.UNVERIFIABLE
CUPS = ("cups",)
REMOVE = "Remove one of the cups"
RELATIVE_FORM = "more or fewer than in SOURCE"

# One removal of one instance per supported language; the entity is the SAM target text.
REMOVALS = [
    ("en", "remove one of the cups", "cups"),
    ("vi", "xóa một trong những cốc", "cốc"),
    ("id", "hapus satu cangkir", "cangkir"),
    ("ru", "удали одну из чашек", "чашек"),
    ("de", "Entferne eine der Tassen", "Tassen"),
    ("es", "quita una de las tazas", "tazas"),
    ("pt", "remova uma das xícaras", "xícaras"),
    ("it", "rimuovi una delle tazze", "tazze"),
    ("fr", "supprime une des tasses", "tasses"),
    ("zh", "去掉其中一个杯子", "杯子"),
    ("ja", "猫を1匹削除して", "猫"),
    ("ko", "컵을 하나 제거해", "컵"),
    ("th", "ลบแก้วออก 1 ใบ", "แก้ว"),
]
ADDITIONS = [
    ("en", "add two more mugs", "mugs"),
    ("vi", "thêm hai cái cốc nữa", "cốc"),
    ("id", "tambahkan dua cangkir lagi", "cangkir"),
    ("ru", "добавь ещё две чашки", "чашки"),
    ("de", "Füge zwei weitere Tassen hinzu", "Tassen"),
    ("es", "añade dos tazas más", "tazas"),
    ("pt", "adicione mais duas xícaras", "xícaras"),
    ("it", "aggiungi altre due tazze", "tazze"),
    ("fr", "ajoute deux tasses de plus", "tasses"),
    ("zh", "再加两个杯子", "杯子"),
    ("ja", "猫をもう2匹追加して", "猫"),
    ("ko", "컵을 두 개 더 추가해", "컵"),
    ("th", "เพิ่มแก้วอีก 2 ใบ", "แก้ว"),
]
# Pre-mortem attack classes: each text has no single typed change of the bound entity.
REFUSED = [
    ("negation", "do not remove one of the cups", "cups"),
    ("negation", "nicht eine der Tassen entfernen", "Tassen"),
    ("negation", "không xóa một cốc", "cốc"),
    ("two numbers", "remove one of the two cups", "cups"),
    ("two numbers", "remove 1 of the 2 cups", "cups"),
    ("mixed language", "remove eine der cups", "cups"),
    ("mixed language", "Entferne one of the Tassen", "Tassen"),
    ("entity's own number", "remove one of the cups", "3 cups"),
    ("zero", "remove 0 cups", "cups"),
    ("zero", "remove zero cups", "cups"),
    ("another noun", "remove one of the mugs", "cups"),
    ("a total", "keep one cup", "cup"),
    ("a total", "2 cups", "cups"),
    ("invisible tail", "remove one of the cups​", "cups"),
    ("over the maximum", "remove 1000 cups", "cups"),
    ("both directions", "remove one cup and add two cups", "cups"),
    # PM decision (fail-closed): bare Vietnamese "bỏ" also means "put".
    ("ambiguous verb", "bỏ một trong những cốc", "cốc"),
    ("ambiguous verb", "bỏ 1 cốc", "cốc"),
    ("ambiguous verb", "bỏ hai cốc", "cốc"),
    # P3-c: a written "one" agrees with a noun only where the grammar can see it.
    ("number agreement", "ein Tassen mehr", "Tassen"),
    ("number agreement", "un vasos menos", "vasos"),
    ("number agreement", "quita un vasos", "vasos"),
    ("written one without a partitive", "Entferne eine Tasse", "Tasse"),
    ("written one without a partitive", "eine Tasse mehr", "Tasse"),
]
# Sibling forms that still read: an unambiguous Vietnamese removal word, and a digit, whose
# agreement no language marks.
STILL_READ = [
    ("vi", "bỏ đi một cốc", "cốc", -1),
    ("vi", "bỏ bớt một cốc", "cốc", -1),
    ("vi", "bớt đi một cốc", "cốc", -1),
    ("vi", "xóa bỏ một cốc", "cốc", -1),
    ("vi", "loại bỏ 2 cốc", "cốc", -2),
    ("de", "Entferne 1 Tasse", "Tasse", -1),
    ("es", "quita 1 vaso", "vaso", -1),
    ("es", "quita uno de los vasos", "vasos", -1),
    ("ru", "удали 1 чашку", "чашку", -1),
    ("fr", "retire 1 tasse", "tasse", -1),
]


@pytest.mark.parametrize(("language", "text", "entity"), REMOVALS)
def test_a_removal_reads_as_minus_one_in_every_language(
    language: str, text: str, entity: str
) -> None:
    assert read_change(text, (entity,)) == -1, language
    assert application_change(text, (entity,)) == -1, language


@pytest.mark.parametrize(("language", "text", "entity"), ADDITIONS)
def test_an_addition_reads_as_plus_two_in_every_language(
    language: str, text: str, entity: str
) -> None:
    assert read_change(text, (entity,)) == 2, language
    assert application_change(text, (entity,)) == 2, language


@pytest.mark.parametrize(("attack", "text", "entity"), REFUSED)
def test_a_text_without_one_typed_change_is_refused(attack: str, text: str, entity: str) -> None:
    assert application_change(text, (entity,)) is None, attack


@pytest.mark.parametrize(("language", "text", "entity", "change"), STILL_READ)
def test_an_unambiguous_sibling_form_still_reads(
    language: str, text: str, entity: str, change: int
) -> None:
    assert application_change(text, (entity,)) == change, language


@pytest.mark.parametrize(("language", "text", "entity"), REMOVALS + ADDITIONS)
def test_a_change_text_never_reads_as_a_total(language: str, text: str, entity: str) -> None:
    # F4 refuses a relative COUNT item by its binding (F-A4-1); this is the second wall: no
    # change text also reads as an exact total that could attest it.
    assert attested_total(text, (entity,)) is None, language


def test_a_numeral_no_reader_reads_leaves_the_change_untyped() -> None:
    # I2: the grammar folds fullwidth letters, but the numeral readers do not read them.
    fullwidth = "remove \uff4f\uff4e\uff45 of the cups"  # "one" in fullwidth Latin letters
    assert read_change(fullwidth, CUPS) == -1
    assert application_change(fullwidth, CUPS) is None


@pytest.mark.parametrize("entities", [(), ("cups", "mugs")])
def test_a_change_needs_exactly_one_bound_subject(entities: tuple[str, ...]) -> None:
    assert application_change(REMOVE, entities) is None


@pytest.mark.parametrize(
    ("source", "change", "total"),
    [
        (3, -1, 2),
        (2, -1, 1),
        # P3-b: removing every instance is an absence, as the T2 selection rule (M > k) has it.
        (1, -1, None),
        (0, -1, None),
        (COUNT_VALUE_MAX, 1, None),
        (None, -1, None),
        (3, 0, None),
        (3, None, None),
        (True, -1, None),
        (-1, 2, None),
    ],
)
def test_the_target_is_source_plus_change_in_range(
    source: Any, change: Any, total: int | None
) -> None:
    assert expected_total(source, change) == total


def relative(
    text: str = REMOVE,
    *,
    requested: int | None = 1,
    observed: int | None = 2,
    source: int | None = 3,
    entities: tuple[str, ...] = CUPS,
) -> CountObservation:
    return observe_count(text, CountBound.RELATIVE, requested, observed, entities, source)


def test_a_typed_relative_reading_shows_source_minus_k() -> None:
    record = relative()
    assert (record.typed, record.source, record.change) == (True, 3, -1)
    assert record.direction is CountDirection.MATCH
    assert count_check_status(SAT, REMOVE, record, CUPS) is SAT
    assert attested_change(REMOVE, record, CUPS) == -1
    added = relative("add two more cups", requested=2, observed=5)
    assert (added.typed, added.change) == (True, 2)
    assert attested_change("add two more cups", added, CUPS) == 2


@pytest.mark.parametrize(
    ("case", "changes"),
    [
        ("untyped source", {"source": None}),
        ("M - k below zero", {"source": 0, "observed": 0}),
        ("reply k differs", {"requested": 2}),
        ("reply states no k", {"requested": None}),
        ("candidate is not M - k", {"observed": 3}),
        ("candidate count unknown", {"observed": None}),
        ("unbound entity", {"entities": ()}),
        ("change text unread", {"entities": ("mugs",)}),
    ],
)
def test_a_relative_reading_short_of_the_typed_target_is_unverifiable(
    case: str, changes: dict[str, Any]
) -> None:
    entities = changes.get("entities", CUPS)
    record = relative(**changes)
    assert count_check_status(SAT, REMOVE, record, entities) is UNV, case
    assert attested_change(REMOVE, record, entities) is None, case


def test_a_total_form_on_a_change_text_is_untyped() -> None:
    # I1: the reply cannot turn "remove one" into "exactly 2".
    record = observe_count(REMOVE, CountBound.EXACT, 2, 2, CUPS)
    assert not record.typed
    assert count_check_status(SAT, REMOVE, record, CUPS) is UNV


def test_a_forged_record_cannot_lift_a_relative_check() -> None:
    record = relative()
    for update in (
        {"change": -2},
        {"source": None},
        {"typed": False},
        {"observed": True},
        {"source": None, "observed": None},
    ):
        forged = record.model_copy(update=update)
        assert count_check_status(SAT, REMOVE, forged, CUPS) is UNV, update
        assert attested_change(REMOVE, forged, CUPS) is None, update
    # M = 2 minus one is 1, which a bool compares equal to; the record is attested until forged.
    two = relative(observed=1, source=2)
    assert attested_change(REMOVE, two, CUPS) == -1
    forged = two.model_copy(update={"observed": True})
    assert count_check_status(SAT, REMOVE, forged, CUPS) is UNV
    assert attested_change(REMOVE, forged, CUPS) is None


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            {"form": "exact", "requested": 2, "observed": 2, "typed": True, "source": 3},
            "relative form only",
        ),
        (
            {"form": "relative", "requested": 1, "observed": 2, "typed": True, "source": 3},
            "comparable form",
        ),
        (
            {"form": "relative", "requested": 1, "observed": 3, "source": 3, "change": -1},
            "application comparison",
        ),
    ],
)
def test_the_record_refuses_an_inconsistent_relative_reading(
    fields: dict[str, Any], message: str
) -> None:
    form = CountBound(fields["form"])
    direction, delta = (CountDirection.MATCH, 0)
    if form is CountBound.RELATIVE and fields.get("change") is None:
        direction, delta = (CountDirection.UNKNOWN, None)
    values = {"typed": False, "direction": direction, "delta": delta} | fields
    with pytest.raises(ValidationError, match=message):
        CountObservation.model_validate(values)


def test_a_satisfied_check_needs_a_typed_relative_match() -> None:
    untyped = relative(source=None)
    assert untyped.direction is CountDirection.UNKNOWN
    with pytest.raises(ValidationError, match="count"):
        RequirementCheck(requirement_id="q1", status=SAT, evidence="Two cups.", count=untyped)
    RequirementCheck(requirement_id="q1", status=SAT, evidence="Two cups.", count=relative())


TEXTS = (
    REMOVE,
    "remove two of the cups",
    "add two more cups",
    "remove one of the two cups",
    "two cups",
    "keep one cup",
    "xóa một trong những cốc",
    "猫を1匹削除して",
)
ENTITY_SETS = ((), CUPS, ("cốc",), ("猫",), ("cups", "mugs"))
NUMBERS = st.one_of(st.none(), st.booleans(), st.integers(-2, 6), st.just(COUNT_VALUE_MAX))


@given(
    text=st.sampled_from(TEXTS),
    entities=st.sampled_from(ENTITY_SETS),
    form=st.sampled_from(CountBound),
    requested=NUMBERS,
    observed=NUMBERS,
    source=NUMBERS,
    change=NUMBERS,
    typed=st.booleans(),
    direction=st.sampled_from(CountDirection),
)
def test_property_a_relative_pass_shows_typed_source_plus_the_read_change(
    text: str,
    entities: tuple[str, ...],
    form: CountBound,
    requested: Any,
    observed: Any,
    source: Any,
    change: Any,
    typed: bool,
    direction: CountDirection,
) -> None:
    # Any record, forged or not: a relative pass needs a typed integer SOURCE count M and an
    # integer candidate count equal to M plus the change the application reads.
    record = CountObservation.model_construct(
        form=form,
        requested=requested,
        observed=observed,
        typed=typed,
        direction=direction,
        delta=None,
        source=source,
        change=change,
    )
    passed = form is CountBound.RELATIVE and count_check_status(SAT, text, record, entities) is SAT
    if passed or attested_change(text, record, entities) is not None:
        read = application_change(text, entities)
        assert read is not None and record.typed
        assert type(record.source) is int and type(record.observed) is int
        assert record.source >= 0 and record.observed == record.source + read >= 0


@given(
    text=st.one_of(st.sampled_from(TEXTS), st.text(max_size=24)),
    form=st.sampled_from(CountBound),
    requested=st.one_of(st.none(), st.integers(0, COUNT_VALUE_MAX)),
    observed=st.one_of(st.none(), st.integers(0, COUNT_VALUE_MAX)),
    source=st.one_of(st.none(), st.integers(0, COUNT_VALUE_MAX)),
)
def test_property_no_count_is_typed_without_a_bound_entity(
    text: str, form: CountBound, requested: Any, observed: Any, source: Any
) -> None:
    record = observe_count(
        text, form, requested, observed, (), source if form is CountBound.RELATIVE else None
    )
    assert not record.typed
    assert count_check_status(SAT, text, record, ()) is not SAT


IDS = ("q0", "q1", "q2")
PLAN_TEXTS = ("cups", "two cups", REMOVE, "remove two of the cups", "add two more cups")
_requirement = st.fixed_dictionaries(
    {
        "id": st.sampled_from(IDS),
        "kind": st.sampled_from(("entity", "count", "attribute", "negative")),
        "text": st.sampled_from(PLAN_TEXTS),
        "depends_on": st.lists(st.sampled_from(IDS), max_size=2),
    }
)
_region = st.fixed_dictionaries(
    {
        "id": st.sampled_from(("r1", "r2")),
        "selection": st.sampled_from((None, "count", "one")),
        "sam_text": st.sampled_from((None, "cups", "mugs")),
        "selection_count": st.sampled_from((None, 1, 2)),
    }
)
_edit = st.fixed_dictionaries(
    {
        "operation": st.sampled_from(("remove", "add")),
        "region_ids": st.lists(st.sampled_from(("r1", "r2")), max_size=2),
        "requirement_ids": st.lists(st.sampled_from(IDS), max_size=2),
    }
)
PLANS = st.fixed_dictionaries(
    {
        "requirements": st.lists(_requirement, max_size=3, unique_by=lambda item: item["id"]),
        "regions": st.lists(_region, max_size=2, unique_by=lambda item: item["id"]),
        "edits": st.lists(_edit, max_size=2),
    }
)


T2_STORED: dict[str, Any] = {
    "requirements": [{"id": "q1", "kind": "attribute", "text": REMOVE, "depends_on": []}],
    "regions": [{"id": "r1", "selection": "count", "sam_text": "cups", "selection_count": 1}],
    "edits": [{"operation": "remove", "region_ids": ["r1"], "requirement_ids": ["q1"]}],
}
ADD_STORED: dict[str, Any] = {
    "requirements": [
        {"id": "q0", "kind": "entity", "text": "cups", "depends_on": []},
        {"id": "q1", "kind": "count", "text": "add two more cups", "depends_on": ["q0"]},
    ],
    "regions": [],
    "edits": [],
}
TWO_REGIONS: dict[str, Any] = {
    **T2_STORED,
    "regions": [*T2_STORED["regions"], {**T2_STORED["regions"][0], "id": "r2"}],
    "edits": [*T2_STORED["edits"], {**T2_STORED["edits"][0], "region_ids": ["r2"]}],
}


def test_the_stored_plan_binds_t2_and_a_relative_count_but_not_two_regions() -> None:
    assert stored_count_bindings(T2_STORED) == {"q1": CountBinding(CUPS, True, 1, "r1")}
    assert stored_count_bindings(ADD_STORED) == {"q1": CountBinding(CUPS, True)}
    assert stored_count_bindings(TWO_REGIONS) == {}
    shared = {**T2_STORED, "edits": [{**T2_STORED["edits"][0], "requirement_ids": ["q1", "q2"]}]}
    assert stored_count_bindings(shared) == {}


@given(plan=PLANS)
@example(plan=T2_STORED)
@example(plan=ADD_STORED)
@example(plan=TWO_REGIONS)
def test_property_every_binding_comes_from_plan_ids(plan: dict[str, Any]) -> None:
    requirements = {item["id"]: item for item in plan["requirements"]}
    entities = {key: item["text"] for key, item in requirements.items() if item["kind"] == "entity"}
    for key, binding in stored_count_bindings(plan).items():
        item = requirements[key]
        if item["kind"] == "count":
            # A COUNT is bound to the ENTITY items it depends on, never to free text.
            assert item["depends_on"]
            assert binding.entities == tuple(entities[target] for target in item["depends_on"])
            assert binding.removed is None
            assert binding.source is (
                application_change(item["text"], binding.entities) is not None
            )
            continue
        # A T2 item is bound by exactly one count region whose one REMOVE edit names it alone.
        assert item["kind"] != "negative" and binding.source and binding.removed is not None
        binders = [
            region
            for region in plan["regions"]
            if region["selection"] == "count"
            and region["sam_text"] is not None
            and region["selection_count"] is not None
            and [
                (edit["operation"], edit["requirement_ids"])
                for edit in plan["edits"]
                if region["id"] in edit["region_ids"]
            ]
            == [("remove", [key])]
            and application_change(item["text"], (region["sam_text"],))
            == -region["selection_count"]
        ]
        assert len(binders) == 1
        assert binding == CountBinding(
            (binders[0]["sam_text"],), True, binders[0]["selection_count"], binders[0]["id"]
        )


REMOVE_WORDS = {1: "one", 2: "two", 3: "three"}


def stored_selection(
    candidates: int, k: int, requirement_id: str, region_id: str
) -> dict[str, Any]:
    """A test-only ``support_request.evidence`` dump: SAM found ``candidates``, k go."""

    ids = [f"c{n}" for n in range(1, candidates + 1)]
    digest = "0" * 64
    approval = {
        "region_id": region_id,
        "candidate_ids": ids,
        "sam_response_sha256": digest,
        "approve_envelope": False,
        "count_selection": {
            "requirement_id": requirement_id,
            "selection_count": k,
            "selected_candidate_ids": sorted(ids[:k]),
            "selected_mask_sha256s": [digest] * k,
            "union_mask_sha256": digest,
            "request_sha256": digest,
            "selection_evidence_sha256": digest,
        },
    }
    return {"plural_candidates": {region_id: approval}}


@given(
    k=st.integers(1, 3),
    text_k=st.integers(1, 3),
    stored_k=st.integers(1, 3),
    candidates=st.integers(1, 8),
    requirement_id=st.sampled_from(("q1", "q2")),
    region_id=st.sampled_from(("r1", "r2")),
    source=st.one_of(st.none(), st.integers(0, 8)),
    observed=st.one_of(st.none(), st.integers(0, 8)),
)
@example(
    k=1,
    text_k=1,
    stored_k=1,
    candidates=3,
    requirement_id="q1",
    region_id="r1",
    source=3,
    observed=2,
)
# Review F-A4-1: SAM stored 5, the verifier reads 4 and the 3 an over-removal left.
@example(
    k=1,
    text_k=1,
    stored_k=1,
    candidates=5,
    requirement_id="q1",
    region_id="r1",
    source=4,
    observed=3,
)
# The text removes one where the stored selection and binding remove two (mutant B4).
@example(
    k=2,
    text_k=1,
    stored_k=2,
    candidates=3,
    requirement_id="q1",
    region_id="r1",
    source=3,
    observed=2,
)
def test_property_a_t2_pass_shows_the_stored_m_minus_k(
    k: int,
    text_k: int,
    stored_k: int,
    candidates: int,
    requirement_id: str,
    region_id: str,
    source: int | None,
    observed: int | None,
) -> None:
    # F-A4-1: a pass implies verifier M == stored M == candidate count + k, for the bound
    # requirement, region and k only; every such reading passes.
    text = f"remove {REMOVE_WORDS[text_k]} of the cups"
    binding = CountBinding(CUPS, True, k, "r1")
    evidence = stored_selection(candidates, stored_k, requirement_id, region_id)
    stored = stored_removal_source(evidence, "q1", binding)
    reading = observe_count(text, CountBound.RELATIVE, text_k, observed, CUPS, source)
    passed = removal_attested(text, reading, binding, stored)
    if passed:
        assert source == stored == candidates
        assert observed is not None and observed + k == source and observed >= 1
    bound = (text_k, stored_k, requirement_id, region_id) == (k, k, "q1", "r1")
    assert passed is (bound and source == candidates and observed == candidates - k >= 1)


def test_a_repeated_requirement_id_is_structural_doubt() -> None:
    item = {"id": "q1", "kind": "count", "text": "two cups", "depends_on": []}
    with pytest.raises(ValueError, match="repeat"):
        stored_count_bindings({"requirements": [item, item], "regions": [], "edits": []})


@pytest.mark.parametrize(
    "damage",
    [
        {"depends_on": "q0"},
        {"text": 2},
    ],
)
def test_a_malformed_stored_requirement_raises(damage: dict[str, Any]) -> None:
    item = {"id": "q1", "kind": "count", "text": "two cups", "depends_on": ["q0"]} | damage
    with pytest.raises(ValueError):
        stored_count_bindings({"requirements": [item], "regions": [], "edits": []})


def test_the_audit_plan_binds_t1_to_its_entity_and_t2_to_the_sam_target() -> None:
    t2 = count_plan(t2_ledger(), T2_PROMPT)
    (removal,) = (item for item in t2.requirements if item.text == REMOVE)
    (region,) = (item for item in t2.regions if item.selection_count is not None)
    assert count_bindings(t2) == {removal.id: CountBinding(CUPS, True, 1, region.id)}
    t1 = count_plan(t1_ledger(), T1_PROMPT)
    (count,) = (item for item in t1.requirements if item.kind is RequirementKind.COUNT)
    assert count_bindings(t1) == {count.id: CountBinding(CUPS, False)}
    # A k the text does not read leaves the removal unbound (the edit is refused elsewhere).
    assert count_bindings(count_plan(t2_ledger(), T2_PROMPT, k=2)) == {}


def test_the_request_row_carries_the_binding_only_for_the_plan_text() -> None:
    bindings = {"q1": CountBinding(CUPS, True, 1)}
    fields = _count_fields(bindings, {"q1": REMOVE}, "q1", REMOVE)
    assert fields == {"count_text": REMOVE, "count_entities": CUPS, "count_source": True}
    row = VerificationRequirementInput(
        requirement_id="q1", kind=RequirementKind.ATTRIBUTE, text=REMOVE, mandatory=True, **fields
    )
    assert row.model_dump(mode="json")["count_source"] is True
    # A request text other than the plan's, or an unbound id, carries nothing.
    assert _count_fields(bindings, {"q1": REMOVE}, "q1", "Remove two of the cups") == {}
    assert _count_fields(bindings, {"q1": REMOVE}, "q2", REMOVE) == {}


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": RequirementKind.NEGATIVE},
        {"count_text": None, "count_entities": ()},
        {"count_entities": ()},
    ],
)
def test_a_source_count_needs_a_bound_non_negative_row(fields: dict[str, Any]) -> None:
    values: dict[str, Any] = {
        "requirement_id": "q1",
        "kind": RequirementKind.ATTRIBUTE,
        "text": REMOVE,
        "mandatory": True,
        "count_text": REMOVE,
        "count_entities": CUPS,
        "count_source": True,
    }
    with pytest.raises(ValidationError):
        VerificationRequirementInput(**(values | fields))


def test_an_unasked_source_count_stays_off_the_wire() -> None:
    row = VerificationRequirementInput(
        requirement_id="q1", kind=RequirementKind.ATTRIBUTE, text=REMOVE, mandatory=True
    )
    assert "count_source" not in row.model_dump(mode="json")


def test_generation_has_no_source_count() -> None:
    request = generation_request()
    rows = tuple(
        item.model_copy(update={"count_source": True})
        if item.kind is RequirementKind.COUNT
        else item
        for item in request.requirements
    )
    values = {name: getattr(request, name) for name in type(request).model_fields}
    with pytest.raises(ValidationError, match="no SOURCE count"):
        type(request)(**(values | {"requirements": rows}))


ROW = (("q1", REMOVE, True, True, RequirementKind.ATTRIBUTE),)


def source_reply(**fields: Any) -> dict[str, Any]:
    item = {
        "requirement": REMOVE,
        "evidence": "Two cups remain on the table.",
        "requested_form": RELATIVE_FORM,
        "requested_number": 1,
        "source_counted": 3,
        "counted": 2,
        "answer": "yes - clearly shown",
    }
    return {
        "r0": item | fields,
        OTHER_KEY: {"evidence": "Nothing else.", "answer": "no other damage"},
    }


def assemble_source(reply: dict[str, Any], **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "requirements": ROW,
        "preservation_goals": (),
        "count_entities": {"q1": CUPS},
        "count_sources": frozenset({"q1"}),
    }
    return assemble_verification_payload(reply, **(values | changes))


def test_the_source_count_comes_before_the_candidate_count() -> None:
    rows = ((REMOVE, True, RequirementKind.ATTRIBUTE),)
    schema = verification_schema(rows, (), sources=frozenset({0}))
    assert list(schema["properties"]["r0"]["properties"]) == [
        "requirement",
        "evidence",
        "requested_form",
        "requested_number",
        "source_counted",
        "counted",
        "answer",
    ]
    text = render_verification_user_text(
        original_prompt=REMOVE,
        requirements=rows,
        preservation_goals=(),
        change_scope={},
        image_manifest=[],
        schema=schema,
        sources=frozenset({0}),
    )
    assert json.loads(text)["protocol_revision"] == SOURCE_COUNT_VERIFY_REVISION
    assert SOURCE_REVISIONS < COUNT_REVISIONS


@pytest.mark.parametrize(
    ("rows", "sources", "generation"),
    [
        (((REMOVE, True, RequirementKind.COUNT),), frozenset({0}), True),
        (((REMOVE, True, RequirementKind.NEGATIVE),), frozenset({0}), False),
        (((REMOVE, True, RequirementKind.ATTRIBUTE),), frozenset({1}), False),
    ],
)
def test_a_source_count_belongs_to_a_known_non_negative_edit_row(
    rows: Any, sources: frozenset[int], generation: bool
) -> None:
    with pytest.raises(ObservationVerifyError, match="non-negative edit row"):
        verification_schema(rows, (), generation=generation, sources=sources)


def test_the_assembly_records_the_source_and_the_read_change() -> None:
    (check,) = assemble_source(source_reply())["checks"]
    assert check["status"] == "satisfied"
    assert (check["count"]["source"], check["count"]["change"]) == (3, -1)


@pytest.mark.parametrize(
    "fields",
    [
        {"source_counted": "unknown"},
        {"source_counted": 1},
        {"counted": 3},
        {"requested_form": "exactly", "requested_number": 2},
        {"requested_number": 2},
    ],
)
def test_the_assembly_demotes_a_reading_off_the_typed_target(fields: dict[str, Any]) -> None:
    (check,) = assemble_source(source_reply(**fields))["checks"]
    assert check["status"] == "unverifiable"


def test_the_assembly_refuses_a_missing_source_or_an_unknown_id() -> None:
    reply = source_reply()
    del reply["r0"]["source_counted"]
    with pytest.raises(ObservationVerifyError, match="malformed"):
        assemble_source(reply)
    with pytest.raises(ObservationVerifyError, match="unknown requirement"):
        assemble_source(source_reply(), count_sources=frozenset({"q9"}))


ADD_MORE = "add two more cups"


@pytest.mark.parametrize("counted", [5, 4])
def test_the_assembly_keeps_a_relative_count_row_unverifiable(counted: int) -> None:
    # F-A4-1: no stored SOURCE count backs the reply's own M, so even 3 + 2 == 5 stays
    # unverifiable; the record keeps the reading for review. A T2 row keeps its status.
    reply = source_reply(requirement=ADD_MORE, requested_number=2, counted=counted)
    rows = (("q1", ADD_MORE, True, True, RequirementKind.COUNT),)
    (check,) = assemble_source(reply, requirements=rows)["checks"]
    assert check["status"] == "unverifiable"
    assert (check["count"]["source"], check["count"]["change"]) == (3, 2)
    assert assemble_source(source_reply())["checks"][0]["status"] == "satisfied"


def edit_request(*rows: VerificationRequirementInput) -> VisualVerificationRequest:
    base = verification_request()
    values = {name: getattr(base, name) for name in VisualVerificationRequest.model_fields}
    return VisualVerificationRequest(**(values | {"requirements": rows, "references": ()}))


@pytest.mark.asyncio
async def test_a_live_edit_call_asks_the_source_count_and_records_v06() -> None:
    row = VerificationRequirementInput(
        requirement_id="q1",
        kind=RequirementKind.ATTRIBUTE,
        text=REMOVE,
        mandatory=True,
        **_count_fields({"q1": CountBinding(CUPS, True, 1)}, {"q1": REMOVE}, "q1", REMOVE),
    )
    request = edit_request(row)
    reply = source_reply()
    reply["p0"] = {
        "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
        "evidence": "Identity and background are unchanged.",
        "answer": "yes - still the same",
    }
    transport = RecordingTransport(json.dumps(reply))
    report = await verifier(transport, settings=_observation_settings()).verify_live(request)
    (call,) = transport.calls
    assert json.loads(call.user_text)["protocol_revision"] == SOURCE_COUNT_VERIFY_REVISION
    assert SOURCE_COUNT_SYSTEM_TEXT in call.system_text
    assert "source_counted" in call.response_schema["properties"]["r0"]["properties"]
    assert report.provenance.prompt_revision == SOURCE_COUNT_VERIFY_REVISION
    (check,) = report.payload.checks
    assert check.status is SAT
    assert check.count is not None and (check.count.source, check.count.change) == (3, -1)


@pytest.mark.parametrize(
    ("text", "entity"),
    [
        ("exactly two or more mugs", "mugs"),
        ("exactly 2 or more mugs", "mugs"),
        ("chính xác 2 cốc trở lên", "cốc"),
    ],
)
def test_an_exact_marker_with_an_open_end_reads_no_claim(text: str, entity: str) -> None:
    # Attempt-3 P3: "exactly N or more" is never read as the lenient "at least N".
    assert read_claim(text, (entity,)) is None


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("three red tulips", ClaimKind.EXACT),
        ("3 red tulips", ClaimKind.EXACT),
        ("five red tulips", None),
        ("at least three red tulips", None),
    ],
)
def test_an_entity_that_states_a_number_binds_only_that_number(
    text: str, kind: ClaimKind | None
) -> None:
    # Mutant x1: the entity's own number must equal the claim's.
    claim = read_claim(text, ("three red tulips",))
    assert (claim and claim.kind) == kind
    if claim is not None:
        assert claim.low == 3


@pytest.mark.parametrize(
    ("text", "entity"),
    [
        ("3个杯子以上", "杯子以上"),
        ("杯子以上3个", "杯子以上"),
        ("3匹の猫以上", "猫以上"),
        ("3 이상 컵", "이상 컵"),
        ("3个至少杯子", "至少杯子"),
    ],
)
def test_an_entity_carrying_a_comparison_mark_reads_no_claim(text: str, entity: str) -> None:
    # Mutant x2: a comparison mark inside the bound noun never becomes an exact count.
    assert read_claim(text, (entity,)) is None
