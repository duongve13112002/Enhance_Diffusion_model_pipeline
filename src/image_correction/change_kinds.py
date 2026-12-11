"""Closed change-kind permission model (R-259).

An edit is permitted per change kind and per scope (one target or the whole image). A kind is
named by the user's prompt (the planner binds it to a verbatim excerpt of the prompt in the
requirement ledger) and is capped by the deployment ceiling. Everything here is pure: no
configuration, no I/O, no import of the plan or contract modules, so every layer can use it.

Fail-closed invariant (``authorize_change``): an edit is authorised only if every requirement
bound to it is a known, tagged requirement of exactly the edit's kind, and the pair (kind,
scope) is in the requested grants and in the deployment ceiling. A negative requirement is bound
only when the planner flagged it as an instruction to edit (``requested_edit``), its kind is in
``ALLOWED_NEGATIVE_CHANGE_KINDS`` and the edit operation is remove or replace; every bound
negative must satisfy that. Every other input (unknown id, untagged requirement, mixed kinds, an
unflagged negative, scope outside the kind's table, empty grants) is refused with a stable
reason code and never grants.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Final, Self

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator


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


# Protocol/safety-bound (F-REMOVAL, decision 514): the only kinds a flagged negation may lift,
# and the only edit operations it may drive. Whether a kind runs at all stays the deployment
# ceiling and the request grants; this set only bounds what an explicit removal instruction can
# mean (never an add, an identity change or a whole-image change).
ALLOWED_NEGATIVE_CHANGE_KINDS: Final = frozenset(
    {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE, ChangeKind.TEXT}
)
NEGATIVE_LIFT_OPERATIONS: Final = frozenset({"remove", "replace"})
# Protocol-bound (decision 943, route ``prompt_only``): the operation value of the one mask-free
# whole-image removal edit. It exists only for an attested ordinary prompt negative.
GLOBAL_REMOVAL_OPERATION: Final = "global"


@dataclass(frozen=True, slots=True)
class RequirementTag:
    """The trusted ledger fact about one requirement an edit is bound to.

    ``requested_edit`` is the planner's flag that a negative item is an instruction to edit the
    image (remove, erase, replace) rather than a description of what must be absent.
    """

    change_kind: ChangeKind | None
    negative: bool = False
    requested_edit: bool = False
    # Corfix (RCA corrca fix 2): a listed, trusted generation verifier attested this ordinary
    # negative as violated, so its excluded entity is present and may be removed. Never a ledger
    # fact: the correction handoff carries it per job.
    attested_violation: bool = False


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
    operation: str | None = None,
    attested_global_removal: bool = False,
) -> ChangeDecision:
    """Decide one edit. ``bound`` holds one entry per bound requirement; None is unknown.

    ``operation`` is the edit's operation value. It matters only when a negative requirement is
    bound: that needs every negative flagged ``requested_edit`` with a kind in
    ``ALLOWED_NEGATIVE_CHANGE_KINDS``, and a remove or replace operation, or (corfix) an
    ``attested_violation`` negative removed by a ``remove`` operation of kind OBJECT_REMOVE only.
    None is refused. The ceiling and grants below still decide whether OBJECT_REMOVE runs at all.

    Decision 943 (route ``prompt_only``): with ``attested_global_removal`` an attested ordinary
    negative may also be removed by a ``global`` operation at whole-image scope, only when
    EVERY bound requirement is such a negative and the edit kind is OBJECT_REMOVE; the ceiling and
    the request grants are then read at the kind's own ``target`` pair (the route is the
    widening, a ceiling listing ``object_remove`` the permission). Without the flag a ``global``
    operation over a negative stays refused.
    """

    if not bound or any(item is None for item in bound):
        return _refuse(CHANGE_KIND_UNTAGGED, "an edit needs known ledger requirements")
    tags: list[RequirementTag] = [item for item in bound if item is not None]
    negatives = [item for item in tags if item.negative]
    grant_scope = scope
    if negatives and operation == GLOBAL_REMOVAL_OPERATION:
        if not (
            attested_global_removal
            and len(negatives) == len(tags)
            and edit_kind is ChangeKind.OBJECT_REMOVE
            and scope is ChangeScope.WHOLE_IMAGE
            and all(
                item.attested_violation
                and not item.requested_edit
                and item.change_kind is ChangeKind.OBJECT_REMOVE
                for item in negatives
            )
        ):
            return _refuse(
                CHANGE_KIND_NOT_PERMITTED,
                "a whole-image removal is only for attested violated prompt negatives",
            )
        grant_scope = ChangeScope.TARGET
    elif negatives:
        if any(
            not (
                (item.requested_edit and item.change_kind in ALLOWED_NEGATIVE_CHANGE_KINDS)
                or (
                    item.attested_violation
                    and not item.requested_edit
                    and item.change_kind is ChangeKind.OBJECT_REMOVE
                )
            )
            for item in negatives
        ):
            return _refuse(
                CHANGE_KIND_NOT_PERMITTED,
                "a negative requirement authorises an edit only when flagged as a removal request "
                "or attested violated by the generation verifier",
            )
        if (
            operation not in NEGATIVE_LIFT_OPERATIONS
            or (
                operation != "remove"
                and any(item.attested_violation and not item.requested_edit for item in negatives)
            )
            # Route ``prompt_only`` never serves an attested negative through a masked removal.
            or (
                attested_global_removal
                and any(item.attested_violation and not item.requested_edit for item in negatives)
            )
        ):
            return _refuse(
                CHANGE_KIND_NOT_PERMITTED,
                "a negative requirement drives only a remove or replace operation",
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
    if grant_scope not in SCOPES_BY_KIND[edit_kind]:
        return _refuse(
            CHANGE_KIND_SCOPE_NOT_PERMITTED, f"{edit_kind.value} cannot apply at {scope.value}"
        )
    if (edit_kind, grant_scope) not in ceiling:
        if any(item_kind is edit_kind for item_kind, _ in ceiling):
            return _refuse(
                CHANGE_KIND_SCOPE_NOT_PERMITTED,
                f"{edit_kind.value} is not allowed at {scope.value}",
            )
        return _refuse(CHANGE_KIND_ABOVE_CEILING, f"{edit_kind.value} is above the ceiling")
    if (edit_kind, grant_scope) not in requested:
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
    # Negative ids the planner flagged as an instruction to edit (F-REMOVAL); a subset of the above.
    requested_edit_requirement_ids: frozenset[str] = frozenset()
    # Corfix: unflagged negative ids a trusted generation verifier attested as violated (a subset
    # of ``negative_requirement_ids``); omitted from dumps while empty so digests keep their bytes.
    attested_violation_requirement_ids: frozenset[str] = Field(
        default=frozenset(), exclude_if=lambda value: not value
    )
    # Ledger-derived aliases for one target-scoped replace. Other operations use raw tags.
    replacement_source_ids: Mapping[str, str] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    # Decision 943: the profile's removal route is ``prompt_only``, so an attested ordinary
    # negative may be removed by a whole-image ``global`` edit. Omitted from dumps while false.
    attested_global_removal: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def attested_ids_are_unflagged_negatives(self) -> Self:
        attested = self.attested_violation_requirement_ids
        if not attested <= self.negative_requirement_ids or attested & (
            self.requested_edit_requirement_ids
        ):
            raise ValueError("attested violations must name unflagged negative requirements")
        if self.attested_global_removal and not attested:
            raise ValueError("a global removal route needs attested violated negatives")
        return self

    def decide(
        self,
        *,
        edit_kind: ChangeKind | None,
        scope: ChangeScope,
        requirement_ids: Sequence[str],
        operation: str | None = None,
        replacement_source_id: str | None = None,
    ) -> ChangeDecision:
        if replacement_source_id is not None and (
            edit_kind is not ChangeKind.OBJECT_REPLACE
            or operation != "replace"
            or scope is not ChangeScope.TARGET
            or self.replacement_source_ids.get(replacement_source_id) != replacement_source_id
            or any(
                self.replacement_source_ids.get(item) != replacement_source_id
                for item in requirement_ids
            )
        ):
            return _refuse(
                CHANGE_KIND_BINDING_AMBIGUOUS, "replacement does not bind one trusted source"
            )
        bound = [
            RequirementTag(
                ChangeKind.OBJECT_REPLACE
                if replacement_source_id is not None and item not in self.negative_requirement_ids
                else ChangeKind.OBJECT_REMOVE
                if item in self.attested_violation_requirement_ids
                and item in self.negative_requirement_ids
                and item not in self.requested_edit_requirement_ids
                else self.requirement_kinds[item],
                item in self.negative_requirement_ids,
                item in self.requested_edit_requirement_ids,
                item in self.attested_violation_requirement_ids
                and item in self.negative_requirement_ids
                and item not in self.requested_edit_requirement_ids,
            )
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
            operation=operation,
            attested_global_removal=self.attested_global_removal,
        )
