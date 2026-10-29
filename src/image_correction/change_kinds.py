"""Closed change-kind permission model (R-259).

An edit is permitted per change kind and per scope (one target or the whole image). A kind is
named by the user's prompt (the planner binds it to a verbatim excerpt of the prompt in the
requirement ledger) and is capped by the deployment ceiling. Everything here is pure: no
configuration, no I/O, no import of the plan or contract modules, so every layer can use it.

Fail-closed invariant (``authorize_change``): an edit is authorised only if every requirement
bound to it is a known, non-negative, tagged requirement of exactly the edit's kind, and the
pair (kind, scope) is in the requested grants and in the deployment ceiling. Every other input
(unknown id, untagged requirement, mixed kinds, negative requirement, scope outside the kind's
table, empty grants) is refused with a stable reason code and never grants.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Final, Self

from pydantic import BaseModel, ConfigDict, PlainSerializer, model_validator


class ChangeKind(StrEnum):
    """The R-259 list. Protocol-bound: adding a kind is a schema change, never a profile string."""

    ATTRIBUTE = "attribute"
    OBJECT_ADD = "object_add"
    OBJECT_REMOVE = "object_remove"
    OBJECT_REPLACE = "object_replace"
    COUNT = "count"
    IDENTITY = "identity"
    AGE_OR_GENDER = "age_or_gender"
    EXPRESSION = "expression"
    POSE = "pose"
    VIEWPOINT = "viewpoint"
    BACKGROUND = "background"
    LIGHTING_OR_TIME = "lighting_or_time"
    STYLE = "style"
    TEXT = "text"
    LAYOUT = "layout"


class ChangeScope(StrEnum):
    TARGET = "target"
    WHOLE_IMAGE = "whole_image"


CHANGE_KIND_UNTAGGED: Final = "change_kind_untagged"
CHANGE_KIND_MISMATCH: Final = "change_kind_mismatch"
CHANGE_KIND_BINDING_AMBIGUOUS: Final = "change_kind_binding_ambiguous"
CHANGE_KIND_NOT_PERMITTED: Final = "change_kind_not_permitted"
CHANGE_KIND_ABOVE_CEILING: Final = "change_kind_above_ceiling"
CHANGE_KIND_SCOPE_NOT_PERMITTED: Final = "change_kind_scope_not_permitted"
CHANGE_KIND_REASON_CODES: Final = frozenset(
    {
        CHANGE_KIND_UNTAGGED,
        CHANGE_KIND_MISMATCH,
        CHANGE_KIND_BINDING_AMBIGUOUS,
        CHANGE_KIND_NOT_PERMITTED,
        CHANGE_KIND_ABOVE_CEILING,
        CHANGE_KIND_SCOPE_NOT_PERMITTED,
    }
)

_TARGET = frozenset({ChangeScope.TARGET})
_WHOLE = frozenset({ChangeScope.WHOLE_IMAGE})
_BOTH = frozenset({ChangeScope.TARGET, ChangeScope.WHOLE_IMAGE})
# Protocol-bound: the scopes a kind can physically mean. Whether a kind is permitted at all
# is a profile value; this table only rejects a nonsensical pair such as a whole-image
# expression change.
SCOPES_BY_KIND: Final[Mapping[ChangeKind, frozenset[ChangeScope]]] = {
    ChangeKind.ATTRIBUTE: _BOTH,
    ChangeKind.OBJECT_ADD: _TARGET,
    ChangeKind.OBJECT_REMOVE: _TARGET,
    ChangeKind.OBJECT_REPLACE: _TARGET,
    ChangeKind.COUNT: _BOTH,
    ChangeKind.IDENTITY: _TARGET,
    ChangeKind.AGE_OR_GENDER: _TARGET,
    ChangeKind.EXPRESSION: _TARGET,
    ChangeKind.POSE: _BOTH,
    ChangeKind.VIEWPOINT: _WHOLE,
    ChangeKind.BACKGROUND: _WHOLE,
    ChangeKind.LIGHTING_OR_TIME: _WHOLE,
    ChangeKind.STYLE: _WHOLE,
    ChangeKind.TEXT: _TARGET,
    ChangeKind.LAYOUT: _BOTH,
}


class ChangeKindGrant(BaseModel):
    """One permission: a kind at a scope. The wire form of a ceiling or request entry."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    kind: ChangeKind
    scope: ChangeScope

    @model_validator(mode="after")
    def scope_fits_kind(self) -> Self:
        if self.scope not in SCOPES_BY_KIND[self.kind]:
            raise ValueError(
                f"change kind {self.kind.value} cannot apply at scope {self.scope.value}"
            )
        return self

    @property
    def pair(self) -> tuple[ChangeKind, ChangeScope]:
        return (self.kind, self.scope)


def _unique_grants(value: tuple[ChangeKindGrant, ...]) -> tuple[ChangeKindGrant, ...]:
    if len({item.pair for item in value}) != len(value):
        raise ValueError("change kind entries must be unique")
    return value


def _serialize_grants(value: tuple[ChangeKindGrant, ...]) -> list[dict[str, str]]:
    return [{"kind": item.kind.value, "scope": item.scope.value} for item in value]


GrantList = Annotated[
    tuple[ChangeKindGrant, ...],
    PlainSerializer(_serialize_grants, return_type=list[dict[str, str]]),
]


def validate_grants(value: tuple[ChangeKindGrant, ...]) -> tuple[ChangeKindGrant, ...]:
    """Reject duplicate entries; the caller owns the model type."""

    return _unique_grants(value)


def grant_pairs(grants: Iterable[ChangeKindGrant]) -> frozenset[tuple[ChangeKind, ChangeScope]]:
    return frozenset((item.kind, item.scope) for item in grants)


def grants_from_pairs(
    pairs: Iterable[tuple[ChangeKind, ChangeScope]],
) -> tuple[ChangeKindGrant, ...]:
    """Canonical order: enum order, then scope order."""

    wanted = set(pairs)
    return tuple(
        ChangeKindGrant(kind=kind, scope=scope)
        for kind in ChangeKind
        for scope in ChangeScope
        if (kind, scope) in wanted
    )


# Protocol-bound: wire 0.5 clients carry no kinds. Their three flags translate to these kinds
# (the mapping of today's behaviour: attribute, add, remove, replace and count needed no
# permission). The deployment ceiling still caps the result.
LEGACY_UNGATED_KINDS: Final = (
    ChangeKind.ATTRIBUTE,
    ChangeKind.OBJECT_ADD,
    ChangeKind.OBJECT_REMOVE,
    ChangeKind.OBJECT_REPLACE,
    ChangeKind.COUNT,
)
LEGACY_GLOBAL_KINDS: Final = (
    ChangeKind.BACKGROUND,
    ChangeKind.LIGHTING_OR_TIME,
    ChangeKind.STYLE,
)


def legacy_pairs(
    *, pose: bool, layout: bool, global_edit: bool
) -> frozenset[tuple[ChangeKind, ChangeScope]]:
    """The kinds today's three flags permit."""

    pairs = {(kind, ChangeScope.TARGET) for kind in LEGACY_UNGATED_KINDS}
    if pose:
        pairs.add((ChangeKind.POSE, ChangeScope.TARGET))
    if layout:
        pairs.add((ChangeKind.LAYOUT, ChangeScope.TARGET))
    if global_edit:
        pairs.update((kind, ChangeScope.WHOLE_IMAGE) for kind in LEGACY_GLOBAL_KINDS)
    return frozenset(pairs)


def flags_from_pairs(
    pairs: Collection[tuple[ChangeKind, ChangeScope]],
) -> tuple[bool, bool, bool]:
    """(pose, layout, global_edit) implied by a kind set, for the consistency check."""

    return (
        any(kind is ChangeKind.POSE for kind, _ in pairs),
        any(kind is ChangeKind.LAYOUT for kind, _ in pairs),
        any(scope is ChangeScope.WHOLE_IMAGE for _, scope in pairs),
    )


@dataclass(frozen=True, slots=True)
class RequirementTag:
    """The trusted ledger fact about one requirement an edit is bound to."""

    change_kind: ChangeKind | None
    negative: bool = False


@dataclass(frozen=True, slots=True)
class ChangeDecision:
    allowed: bool
    code: str | None = None
    detail: str = ""


_ALLOWED = ChangeDecision(True)


def _refuse(code: str, detail: str) -> ChangeDecision:
    return ChangeDecision(False, code, detail)


def authorize_change(
    *,
    requested: Collection[tuple[ChangeKind, ChangeScope]],
    ceiling: Collection[tuple[ChangeKind, ChangeScope]],
    edit_kind: ChangeKind | None,
    scope: ChangeScope,
    bound: Sequence[RequirementTag | None],
) -> ChangeDecision:
    """Decide one edit. ``bound`` holds one entry per bound requirement; None is unknown."""

    if not bound or any(item is None for item in bound):
        return _refuse(CHANGE_KIND_UNTAGGED, "an edit needs known ledger requirements")
    tags: list[RequirementTag] = [item for item in bound if item is not None]
    if any(item.negative for item in tags):
        return _refuse(
            CHANGE_KIND_NOT_PERMITTED, "a negative requirement authorises no change kind"
        )
    kinds = {item.change_kind for item in tags if item.change_kind is not None}
    if any(item.change_kind is None for item in tags):
        return _refuse(CHANGE_KIND_UNTAGGED, "a bound requirement carries no change kind")
    if len(kinds) != 1:
        return _refuse(
            CHANGE_KIND_BINDING_AMBIGUOUS, "bound requirements name more than one change kind"
        )
    kind = next(iter(kinds))
    if edit_kind is None:
        return _refuse(CHANGE_KIND_UNTAGGED, "the edit carries no change kind")
    if edit_kind is not kind:
        return _refuse(
            CHANGE_KIND_MISMATCH, f"the edit names {edit_kind.value}, its requirements {kind.value}"
        )
    if scope not in SCOPES_BY_KIND[edit_kind]:
        return _refuse(
            CHANGE_KIND_SCOPE_NOT_PERMITTED, f"{edit_kind.value} cannot apply at {scope.value}"
        )
    if (edit_kind, scope) not in ceiling:
        if any(item_kind is edit_kind for item_kind, _ in ceiling):
            return _refuse(
                CHANGE_KIND_SCOPE_NOT_PERMITTED,
                f"{edit_kind.value} is not allowed at {scope.value}",
            )
        return _refuse(CHANGE_KIND_ABOVE_CEILING, f"{edit_kind.value} is above the ceiling")
    if (edit_kind, scope) not in requested:
        return _refuse(CHANGE_KIND_NOT_PERMITTED, f"the request does not permit {edit_kind.value}")
    return _ALLOWED


class ChangeKindGate(BaseModel):
    """Trusted inputs for the plan validator: grants, ceiling and the ledger's requirement tags."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    requested: GrantList
    ceiling: GrantList
    # Requirement id -> ledger change kind (None: untagged); negative ids never authorise.
    requirement_kinds: Annotated[
        Mapping[str, ChangeKind | None],
        PlainSerializer(
            lambda value: {
                key: (None if item is None else item.value) for key, item in value.items()
            },
            return_type=dict[str, str | None],
        ),
    ]
    negative_requirement_ids: frozenset[str] = frozenset()

    def decide(
        self, *, edit_kind: ChangeKind | None, scope: ChangeScope, requirement_ids: Sequence[str]
    ) -> ChangeDecision:
        bound = [
            RequirementTag(self.requirement_kinds[item], item in self.negative_requirement_ids)
            if item in self.requirement_kinds
            else None
            for item in requirement_ids
        ]
        return authorize_change(
            requested=grant_pairs(self.requested),
            ceiling=grant_pairs(self.ceiling),
            edit_kind=edit_kind,
            scope=scope,
            bound=bound,
        )
