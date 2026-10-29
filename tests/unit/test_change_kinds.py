"""R-259 change-kind permission model: the pure authorisation function and its invariants.

Fail-closed allowlist invariant under test: an edit is authorised only if every bound
requirement is known and tagged with exactly the edit's kind, every bound negative is flagged
``requested_edit`` with a kind in ``ALLOWED_NEGATIVE_CHANGE_KINDS`` and the edit's operation is a
remove or replace (F-REMOVAL), and (kind, scope) is in both the requested grants and the
deployment ceiling. Each refusal carries a stable code.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.change_kinds import (
    ALLOWED_NEGATIVE_CHANGE_KINDS,
    CHANGE_KIND_ABOVE_CEILING,
    CHANGE_KIND_BINDING_AMBIGUOUS,
    CHANGE_KIND_MISMATCH,
    CHANGE_KIND_NOT_PERMITTED,
    CHANGE_KIND_REASON_CODES,
    CHANGE_KIND_SCOPE_NOT_PERMITTED,
    CHANGE_KIND_UNTAGGED,
    NEGATIVE_LIFT_OPERATIONS,
    SCOPES_BY_KIND,
    ChangeKind,
    ChangeKindGate,
    ChangeKindGrant,
    ChangeScope,
    RequirementTag,
    authorize_change,
    flags_from_pairs,
    grant_pairs,
    grants_from_pairs,
    legacy_pairs,
    validate_grants,
)

T, W = ChangeScope.TARGET, ChangeScope.WHOLE_IMAGE
ALL_PAIRS = frozenset((kind, scope) for kind in ChangeKind for scope in SCOPES_BY_KIND[kind])


def decide(
    *,
    requested: Any = ALL_PAIRS,
    ceiling: Any = ALL_PAIRS,
    edit_kind: ChangeKind | None = ChangeKind.ATTRIBUTE,
    scope: ChangeScope = T,
    bound: Any = None,
    operation: str | None = None,
) -> Any:
    if bound is None:
        bound = (RequirementTag(ChangeKind.ATTRIBUTE),)
    return authorize_change(
        requested=requested,
        ceiling=ceiling,
        edit_kind=edit_kind,
        scope=scope,
        bound=bound,
        operation=operation,
    )


def test_the_enum_is_the_closed_r259_list() -> None:
    assert [kind.value for kind in ChangeKind] == [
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
    ]
    assert [scope.value for scope in ChangeScope] == ["target", "whole_image"]
    assert set(SCOPES_BY_KIND) == set(ChangeKind)


@pytest.mark.parametrize(
    "bad",
    [
        "p\u043ese",  # Cyrillic o in "pose"
        "\u0440ose",  # Cyrillic er
        "pose ",
        " pose",
        "Pose",
        "POSE",
        "pose​",
        "pos\u0435",  # Cyrillic ie
        "*",
        "deepfake",
        "alter_face",
        "",
        None,
        1,
        ["pose"],
    ],
)
def test_a_misspelled_or_unknown_kind_is_refused(bad: object) -> None:
    with pytest.raises(ValidationError):
        ChangeKindGrant.model_validate({"kind": bad, "scope": "target"})


@pytest.mark.parametrize("bad", ["Target", "whole image", "whole_image ", "image", "", None, 0])
def test_a_misspelled_or_unknown_scope_is_refused(bad: object) -> None:
    with pytest.raises(ValidationError):
        ChangeKindGrant.model_validate({"kind": "attribute", "scope": bad})


def test_a_grant_rejects_unknown_fields_and_scopes_the_kind_cannot_mean() -> None:
    with pytest.raises(ValidationError):
        ChangeKindGrant.model_validate({"kind": "pose", "scope": "target", "any": True})
    for kind in ChangeKind:
        for scope in ChangeScope:
            payload = {"kind": kind.value, "scope": scope.value}
            if scope in SCOPES_BY_KIND[kind]:
                assert ChangeKindGrant.model_validate(payload).pair == (kind, scope)
            else:
                with pytest.raises(ValidationError, match="cannot apply"):
                    ChangeKindGrant.model_validate(payload)


def test_duplicate_grants_are_refused() -> None:
    grant = ChangeKindGrant(kind=ChangeKind.POSE, scope=T)
    with pytest.raises(ValueError, match="unique"):
        validate_grants((grant, grant))


def test_grants_round_trip_in_canonical_order() -> None:
    pairs = {(ChangeKind.STYLE, W), (ChangeKind.ATTRIBUTE, T), (ChangeKind.POSE, T)}
    grants = grants_from_pairs(pairs)
    assert [item.pair for item in grants] == [
        (ChangeKind.ATTRIBUTE, T),
        (ChangeKind.POSE, T),
        (ChangeKind.STYLE, W),
    ]
    assert grant_pairs(grants) == frozenset(pairs)


def test_the_legacy_flags_translate_to_the_documented_kinds() -> None:
    base = {
        (kind, T)
        for kind in (
            ChangeKind.ATTRIBUTE,
            ChangeKind.OBJECT_ADD,
            ChangeKind.OBJECT_REMOVE,
            ChangeKind.OBJECT_REPLACE,
            ChangeKind.COUNT,
        )
    }
    assert legacy_pairs(pose=False, layout=False, global_edit=False) == base
    assert legacy_pairs(pose=True, layout=False, global_edit=False) == base | {(ChangeKind.POSE, T)}
    assert legacy_pairs(pose=False, layout=True, global_edit=False) == base | {
        (ChangeKind.LAYOUT, T)
    }
    assert legacy_pairs(pose=False, layout=False, global_edit=True) == base | {
        (ChangeKind.BACKGROUND, W),
        (ChangeKind.LIGHTING_OR_TIME, W),
        (ChangeKind.STYLE, W),
    }
    # The kinds the user kept off never come from a flag.
    everything = legacy_pairs(pose=True, layout=True, global_edit=True)
    for kind in (
        ChangeKind.IDENTITY,
        ChangeKind.AGE_OR_GENDER,
        ChangeKind.EXPRESSION,
        ChangeKind.VIEWPOINT,
        ChangeKind.TEXT,
    ):
        assert not any(item_kind is kind for item_kind, _ in everything)


@given(st.booleans(), st.booleans(), st.booleans())
def test_flags_and_kinds_agree_both_ways(pose: bool, layout: bool, global_edit: bool) -> None:
    pairs = legacy_pairs(pose=pose, layout=layout, global_edit=global_edit)
    assert flags_from_pairs(pairs) == (pose, layout, global_edit)


def test_an_allowed_edit_is_the_only_unconditional_pass() -> None:
    assert decide().allowed
    assert decide().code is None


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"bound": ()}, CHANGE_KIND_UNTAGGED),
        ({"bound": (None,)}, CHANGE_KIND_UNTAGGED),
        ({"bound": (RequirementTag(None),)}, CHANGE_KIND_UNTAGGED),
        ({"edit_kind": None}, CHANGE_KIND_UNTAGGED),
        (
            {"bound": (RequirementTag(ChangeKind.ATTRIBUTE), RequirementTag(None))},
            CHANGE_KIND_UNTAGGED,
        ),
        (
            {"bound": (RequirementTag(ChangeKind.ATTRIBUTE, negative=True),)},
            CHANGE_KIND_NOT_PERMITTED,
        ),
        (
            {
                "bound": (
                    RequirementTag(ChangeKind.ATTRIBUTE),
                    RequirementTag(ChangeKind.STYLE),
                )
            },
            CHANGE_KIND_BINDING_AMBIGUOUS,
        ),
        (
            {
                "edit_kind": ChangeKind.ATTRIBUTE,
                "bound": (RequirementTag(ChangeKind.AGE_OR_GENDER),),
            },
            CHANGE_KIND_MISMATCH,
        ),
        (
            {
                "edit_kind": ChangeKind.STYLE,
                "scope": T,
                "bound": (RequirementTag(ChangeKind.STYLE),),
            },
            CHANGE_KIND_SCOPE_NOT_PERMITTED,
        ),
        ({"ceiling": frozenset()}, CHANGE_KIND_ABOVE_CEILING),
        ({"ceiling": frozenset({(ChangeKind.ATTRIBUTE, W)})}, CHANGE_KIND_SCOPE_NOT_PERMITTED),
        ({"requested": frozenset()}, CHANGE_KIND_NOT_PERMITTED),
    ],
)
def test_every_other_input_is_refused_with_its_code(kwargs: dict[str, Any], code: str) -> None:
    result = decide(**kwargs)
    assert not result.allowed
    assert result.code == code
    assert code in CHANGE_KIND_REASON_CODES


def test_a_negative_requirement_never_authorises_whatever_its_tag() -> None:
    for kind in ChangeKind:
        result = decide(
            edit_kind=kind,
            scope=next(iter(SCOPES_BY_KIND[kind])),
            bound=(RequirementTag(kind, negative=True),),
        )
        assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def flagged(kind: ChangeKind) -> RequirementTag:
    return RequirementTag(kind, negative=True, requested_edit=True)


@pytest.mark.parametrize("kind", sorted(ALLOWED_NEGATIVE_CHANGE_KINDS, key=lambda k: k.value))
@pytest.mark.parametrize("operation", sorted(NEGATIVE_LIFT_OPERATIONS))
def test_a_flagged_negative_of_an_allowed_kind_authorises_a_remove_or_replace(
    kind: ChangeKind, operation: str
) -> None:
    result = decide(edit_kind=kind, bound=(flagged(kind),), operation=operation)
    assert result.allowed and result.code is None


def test_the_negative_allowlist_is_exactly_the_removal_type_kinds() -> None:
    allowed = {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE, ChangeKind.TEXT}
    assert set(ALLOWED_NEGATIVE_CHANGE_KINDS) == allowed
    assert set(NEGATIVE_LIFT_OPERATIONS) == {"remove", "replace"}


@pytest.mark.parametrize(
    "kind", [kind for kind in ChangeKind if kind not in ALLOWED_NEGATIVE_CHANGE_KINDS]
)
def test_a_flagged_negative_of_any_other_kind_is_refused(kind: ChangeKind) -> None:
    # Adversarial prompt wording cannot grant identity, background, style ...: the allowlist holds.
    result = decide(
        edit_kind=kind,
        scope=next(iter(SCOPES_BY_KIND[kind])),
        bound=(flagged(kind),),
        operation="replace",
    )
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


@pytest.mark.parametrize(
    "operation",
    [None, "", "add", "attribute", "reshape_pose", "interaction", "relation", "global", "REMOVE"],
)
def test_a_flagged_negative_refuses_every_other_operation(operation: str | None) -> None:
    result = decide(
        edit_kind=ChangeKind.OBJECT_REMOVE,
        bound=(flagged(ChangeKind.OBJECT_REMOVE),),
        operation=operation,
    )
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


@pytest.mark.parametrize("kind", sorted(ALLOWED_NEGATIVE_CHANGE_KINDS, key=lambda k: k.value))
def test_an_unflagged_negative_refuses_even_with_a_removal_operation(kind: ChangeKind) -> None:
    result = decide(
        edit_kind=kind,
        bound=(RequirementTag(kind, negative=True),),
        operation="remove",
    )
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_one_unflagged_negative_beside_a_flagged_one_refuses_the_whole_edit() -> None:
    kind = ChangeKind.OBJECT_REMOVE
    for bound in (
        (flagged(kind), RequirementTag(kind, negative=True)),
        (RequirementTag(kind, negative=True), flagged(kind)),
    ):
        result = decide(edit_kind=kind, bound=bound, operation="remove")
        assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_a_flagged_negative_beside_a_positive_of_the_same_kind_still_needs_the_grants() -> None:
    kind = ChangeKind.OBJECT_REMOVE
    bound = (flagged(kind), RequirementTag(kind))
    assert decide(edit_kind=kind, bound=bound, operation="remove").allowed
    above = decide(edit_kind=kind, bound=bound, operation="remove", ceiling=frozenset())
    assert not above.allowed and above.code == CHANGE_KIND_ABOVE_CEILING
    unasked = decide(edit_kind=kind, bound=bound, operation="remove", requested=frozenset())
    assert not unasked.allowed and unasked.code == CHANGE_KIND_NOT_PERMITTED
    mixed = decide(
        edit_kind=kind, bound=(flagged(kind), RequirementTag(ChangeKind.TEXT)), operation="remove"
    )
    assert not mixed.allowed and mixed.code == CHANGE_KIND_BINDING_AMBIGUOUS


def test_a_flagged_negative_still_obeys_the_scope_table() -> None:
    # Whole-image removal or text stays impossible: those kinds are target-only.
    for kind in ALLOWED_NEGATIVE_CHANGE_KINDS:
        result = decide(edit_kind=kind, scope=W, bound=(flagged(kind),), operation="remove")
        assert not result.allowed and result.code == CHANGE_KIND_SCOPE_NOT_PERMITTED


def test_a_flagged_negative_without_a_kind_is_refused() -> None:
    bound = (RequirementTag(None, negative=True, requested_edit=True),)
    result = decide(edit_kind=ChangeKind.OBJECT_REMOVE, bound=bound, operation="remove")
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_one_negative_among_positive_requirements_refuses_the_edit() -> None:
    result = decide(
        bound=(RequirementTag(ChangeKind.ATTRIBUTE), RequirementTag(ChangeKind.ATTRIBUTE, True))
    )
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_an_edit_bound_only_to_positive_requirements_passes_beside_a_negative_one() -> None:
    # Decision 514, the obeyed "no X": the job's ledger holds a negative, the edit binds none.
    gate = ChangeKindGate(
        requested=grants_from_pairs(ALL_PAIRS),
        ceiling=grants_from_pairs(ALL_PAIRS),
        requirement_kinds={"r1": ChangeKind.ATTRIBUTE, "r2": None},
        negative_requirement_ids=frozenset({"r2"}),
    )
    assert gate.decide(edit_kind=ChangeKind.ATTRIBUTE, scope=T, requirement_ids=("r1",)).allowed
    result = gate.decide(edit_kind=ChangeKind.ATTRIBUTE, scope=T, requirement_ids=("r1", "r2"))
    assert not result.allowed and result.code == CHANGE_KIND_NOT_PERMITTED


def test_the_gate_treats_an_unknown_requirement_id_as_untagged() -> None:
    gate = ChangeKindGate(
        requested=grants_from_pairs(ALL_PAIRS),
        ceiling=grants_from_pairs(ALL_PAIRS),
        requirement_kinds={"r1": ChangeKind.ATTRIBUTE},
    )
    assert gate.decide(edit_kind=ChangeKind.ATTRIBUTE, scope=T, requirement_ids=("r1",)).allowed
    for ids in (("r2",), ("r1", "r2"), ()):
        result = gate.decide(edit_kind=ChangeKind.ATTRIBUTE, scope=T, requirement_ids=ids)
        assert not result.allowed and result.code == CHANGE_KIND_UNTAGGED


def test_the_gate_serialises_to_plain_json_values() -> None:
    gate = ChangeKindGate(
        requested=grants_from_pairs({(ChangeKind.POSE, T)}),
        ceiling=grants_from_pairs({(ChangeKind.POSE, T)}),
        requirement_kinds={"r1": ChangeKind.POSE, "r2": None},
    )
    dumped = gate.model_dump(mode="json")
    assert dumped["requested"] == [{"kind": "pose", "scope": "target"}]
    assert dumped["requirement_kinds"] == {"r1": "pose", "r2": None}


KINDS = st.sampled_from(list(ChangeKind))
SCOPES = st.sampled_from(list(ChangeScope))
PAIRS = st.frozensets(st.tuples(KINDS, SCOPES))
TAGS = st.builds(RequirementTag, st.one_of(st.none(), KINDS), st.booleans(), st.booleans())
BOUND = st.lists(st.one_of(st.none(), TAGS), max_size=4)
OPERATIONS = st.one_of(
    st.none(),
    st.sampled_from(
        ["attribute", "add", "remove", "replace", "reshape_pose", "interaction", "relation"]
    ),
    st.text(max_size=8),
)


@given(PAIRS, PAIRS, st.one_of(st.none(), KINDS), SCOPES, BOUND, OPERATIONS)
def test_property_authorised_implies_every_condition(
    requested: Any, ceiling: Any, edit_kind: Any, scope: Any, bound: Any, operation: Any
) -> None:
    result = authorize_change(
        requested=requested,
        ceiling=ceiling,
        edit_kind=edit_kind,
        scope=scope,
        bound=bound,
        operation=operation,
    )
    if result.allowed:
        assert edit_kind is not None
        assert (edit_kind, scope) in requested and (edit_kind, scope) in ceiling
        assert scope in SCOPES_BY_KIND[edit_kind]
        assert bound and all(item is not None and item.change_kind is edit_kind for item in bound)
        # F-REMOVAL: no ledger that binds an unflagged negative to an edit is ever authorised.
        negatives = [item for item in bound if item.negative]
        assert all(item.requested_edit for item in negatives)
        assert all(item.change_kind in ALLOWED_NEGATIVE_CHANGE_KINDS for item in negatives)
        assert not negatives or operation in NEGATIVE_LIFT_OPERATIONS
    else:
        assert result.code in CHANGE_KIND_REASON_CODES


@given(PAIRS, PAIRS, PAIRS, KINDS, SCOPES, BOUND)
def test_property_shrinking_the_ceiling_or_the_request_never_adds_an_edit(
    requested: Any, ceiling: Any, smaller: Any, kind: Any, scope: Any, bound: Any
) -> None:
    wide = authorize_change(
        requested=requested, ceiling=ceiling, edit_kind=kind, scope=scope, bound=bound
    )
    narrow = authorize_change(
        requested=requested & smaller,
        ceiling=ceiling & smaller,
        edit_kind=kind,
        scope=scope,
        bound=bound,
    )
    assert not (narrow.allowed and not wide.allowed)


@given(PAIRS, PAIRS, KINDS, KINDS, SCOPES)
def test_property_a_tag_moved_away_from_the_requirement_kind_is_a_mismatch(
    requested: Any, ceiling: Any, edit_kind: Any, tag_kind: Any, scope: Any
) -> None:
    result = authorize_change(
        requested=requested,
        ceiling=ceiling,
        edit_kind=edit_kind,
        scope=scope,
        bound=(RequirementTag(tag_kind),),
    )
    if edit_kind is not tag_kind:
        assert not result.allowed and result.code == CHANGE_KIND_MISMATCH


@given(PAIRS, KINDS, SCOPES, st.lists(KINDS, min_size=2, max_size=4))
def test_property_requirements_of_more_than_one_kind_never_authorise(
    pairs: Any, kind: Any, scope: Any, kinds: Any
) -> None:
    if len(set(kinds)) < 2:
        return
    result = authorize_change(
        requested=pairs,
        ceiling=pairs,
        edit_kind=kind,
        scope=scope,
        bound=tuple(RequirementTag(item) for item in kinds),
    )
    assert not result.allowed and result.code == CHANGE_KIND_BINDING_AMBIGUOUS


@given(KINDS, SCOPES)
def test_property_an_empty_request_or_ceiling_authorises_nothing(kind: Any, scope: Any) -> None:
    bound = (RequirementTag(kind),)
    for requested, ceiling in itertools.product((frozenset(), ALL_PAIRS), repeat=2):
        if requested and ceiling:
            continue
        assert not authorize_change(
            requested=requested, ceiling=ceiling, edit_kind=kind, scope=scope, bound=bound
        ).allowed
