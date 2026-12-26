"""Strict, context-bound domain contracts for the wire-schema 0.5 AuditPlan."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    PrivateAttr,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from image_correction.add_counts import COUNT_VALUE_MAX, AuditCountAuthority
from image_correction.change_kinds import ChangeKind, ChangeKindGate, ChangeScope
from image_correction.contracts import CorrectionPolicy, RegistryId
from image_correction.immutables import deep_freeze, deep_thaw

# Protocol-bound parser limits of one AuditPlan record (the versioned wire schema): a larger
# plan or text is refused, never truncated. They bound memory while a plan is read; they decide
# no budget, route or pass rule (call and spend budgets are profile values).
MAX_PLAN_ITEMS = 512
MAX_SHORT_TEXT = 2_048
MAX_LONG_TEXT = 4_096
_AUDIT_CONTEXT_KEY = "audit_plan_validation_context"
_URI_WITH_AUTHORITY = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://")


class AuditModel(BaseModel):
    """Base model for immutable AuditPlan records."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class RequirementKind(StrEnum):
    ENTITY = "entity"
    ATTRIBUTE = "attribute"
    COUNT = "count"
    IDENTITY = "identity"
    RELATION = "relation"
    EVENT = "event"
    GLOBAL = "global"
    NEGATIVE = "negative"


class SourceKind(StrEnum):
    USER_PROMPT = "user_prompt"
    USER_SELECTION = "user_selection"
    APPROVED_STANDARD = "approved_standard"
    SYSTEM_DEFAULT = "system_default"


class RequirementStatus(StrEnum):
    SATISFIED = "satisfied"
    VIOLATED = "violated"
    UNVERIFIABLE = "unverifiable"
    NOT_APPLICABLE = "not_applicable"


class ObservationType(StrEnum):
    VISIBLE = "visible"
    NOT_OBSERVED = "not_observed"
    OCCLUDED = "occluded"
    OUT_OF_FRAME = "out_of_frame"
    TOO_SMALL = "too_small"
    INFERRED_RELATION = "inferred_relation"
    NOT_APPLICABLE = "not_applicable"


class EntityVisibility(StrEnum):
    VISIBLE = "visible"
    PARTIAL = "partial"
    OUT_OF_FRAME = "out_of_frame"
    NOT_OBSERVED = "not_observed"


class KnowledgeApplicability(StrEnum):
    APPLIED = "applied"
    EXCLUDED = "excluded"
    UNRESOLVED = "unresolved"


class RegionKind(StrEnum):
    EXISTING = "existing"
    HOST_SUBREGION = "host_subregion"
    PLACEMENT = "placement"
    GLOBAL = "global"
    # Schema 0.6 (decision 289a): the editor chooses where an added object goes. Never a
    # GLOBAL region: no global permission, ADD edits only, application-assembled only.
    EDITOR_PLACED = "editor_placed"


# Protocol-bound: the wire version that admits ``editor_placed``; 0.5 plans never carry it.
EDITOR_PLACED_SCHEMA_VERSION: Literal["0.6"] = "0.6"


# Protocol-bound: the wire version that admits a ``count`` selection (F2, decision 295).
COUNT_SELECTION_SCHEMA_VERSION: Literal["0.7"] = "0.7"
# Plan fields only the application sets (hidden from the model-facing schema); a VLM reply that
# names one is refused by ``AuditPlan.validate_model_reply`` (protocol-bound: the wire contract).
APPLICATION_OWNED_PLAN_FIELDS: Final = frozenset({"edit_job"})
# Protocol-bound refusal name (decision 303b): two counted removals of one target.
COUNT_REMOVAL_SAME_ENTITY: Final = "count_removal_same_entity"


def count_removal_names(
    requirement_id: str,
    depends_on: Iterable[str],
    sam_text: str,
    entity_ids: Iterable[str] = (),
) -> frozenset[tuple[str, str]]:
    """Decision 303b: the names one counted removal's target goes by.

    Two counted removals whose names meet remove from one target: the same requirement or
    bound requirement item, the same plan entity, or the same NFKC-casefolded SAM text
    (``count_removals_meet`` also joins texts the count grammar reads against each other). Their
    independent selections over one SAM set could double-count or contradict, so the
    application merges change-form removals of one target into one counted removal of the
    summed k (decision 306a) and otherwise refuses them by name (``count_removal_same_entity``),
    never coupled or picked. Removals of different targets are never refused for overlapping
    instances (decision 306b): each removal's count check and the keep rows decide the run.
    """

    folded = " ".join(unicodedata.normalize("NFKC", sam_text).casefold().split())
    return frozenset(
        {
            ("item", requirement_id),
            ("text", folded),
            *(("item", item) for item in depends_on),
            *(("entity", item) for item in entity_ids),
        }
    )


@dataclass(frozen=True, slots=True)
class CountRemovalIdentity:
    """What one counted removal's target goes by: its names, member texts and SAM text."""

    names: frozenset[tuple[str, str]]
    texts: tuple[str, ...]
    sam_text: str


def count_removals_meet(left: CountRemovalIdentity, right: CountRemovalIdentity) -> bool:
    """R3-COUNT-SAME-TARGET: whether two counted removals name one target.

    Their names meet (``count_removal_names``). No word of a member text is read (decisions 576,
    577): "remove one cup" against "cups", other spellings and synonyms are left to the SAM
    instance check (``count_removal.check_removals_distinct``).
    """

    return bool(left.names & right.names)


class RegionSelection(StrEnum):
    ONE = "one"
    ALL = "all"
    ROI = "roi"
    # Schema 0.7 (F2): remove exactly ``selection_count`` of the segmented instances.
    # Application-assembled only; the instances are chosen at automatic authorization.
    COUNT = "count"


# Selections that retrieve every SAM instance of the query (preview, limits, frozen set).
PLURAL_SELECTIONS: frozenset[RegionSelection] = frozenset(
    {RegionSelection.ALL, RegionSelection.COUNT}
)


class EditOperationKind(StrEnum):
    ATTRIBUTE = "attribute"
    ADD = "add"
    REMOVE = "remove"
    REPLACE = "replace"
    RESHAPE_POSE = "reshape_pose"
    INTERACTION = "interaction"
    RELATION = "relation"
    GLOBAL = "global"


class Recommendation(StrEnum):
    EDIT = "edit"
    UNCHANGED = "unchanged"
    REVIEW = "review"


def _validate_box(value: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = value
    if not all(0.0 <= coordinate <= 1.0 for coordinate in value):
        raise ValueError("normalized box coordinates must be in the inclusive range [0, 1]")
    if x0 >= x1 or y0 >= y1:
        raise ValueError("normalized box must have ordered, nonzero bounds")
    return value


NormalizedBox = Annotated[
    tuple[StrictFloat, StrictFloat, StrictFloat, StrictFloat],
    AfterValidator(_validate_box),
]
BoundedText = Annotated[str, Field(min_length=1, max_length=MAX_SHORT_TEXT)]
LongText = Annotated[str, Field(min_length=1, max_length=MAX_LONG_TEXT)]
FrozenTextMapping = Annotated[
    Mapping[RegistryId, LongText],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, str]),
]
FrozenIdSetMapping = Annotated[
    Mapping[RegistryId, frozenset[RegistryId]],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, list[str]]),
]


def _require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("text must contain at least one non-whitespace character")
    return value


class RequirementSource(AuditModel):
    kind: SourceKind
    ref: RegistryId
    span: LongText
    start: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    end: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def require_paired_offsets(self) -> Self:
        if (self.start is None) != (self.end is None) or (
            self.start is not None and self.end is not None and self.end <= self.start
        ):
            raise ValueError("requirement source offsets must identify a nonempty span")
        return self

    @field_validator("span")
    @classmethod
    def require_nonblank_span(cls, value: str) -> str:
        return _require_nonblank(value)


Source = RequirementSource


class Requirement(AuditModel):
    id: RegistryId
    kind: RequirementKind
    text: LongText
    source: RequirementSource
    # Application-bound display evidence. Absent on old plans and on unnamed
    # entities so their stored authorization digests retain the same bytes.
    reference_subject: SkipJsonSchema[LongText | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )
    depends_on: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_PLAN_ITEMS)]
    negative_target: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)
    requested_edit: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    status: RequirementStatus
    evidence: BoundedText
    observation_type: ObservationType

    @field_validator("text", "evidence")
    @classmethod
    def require_nonblank_text(cls, value: str) -> str:
        return _require_nonblank(value)

    @field_validator("depends_on")
    @classmethod
    def require_unique_dependencies(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("requirement dependencies must be unique")
        return value

    @model_validator(mode="after")
    def validate_observation_status(self) -> Self:
        if self.reference_subject is not None and self.kind is not RequirementKind.ENTITY:
            raise ValueError("only an entity can carry a bound reference subject")
        if self.negative_target is not None and (
            self.kind is not RequirementKind.NEGATIVE
            or self.negative_target == "none"
            or (
                self.negative_target == "predicate" and (not self.depends_on or self.requested_edit)
            )
            or (
                self.negative_target not in ("predicate", "text")
                and self.negative_target not in self.depends_on
            )
        ):
            raise ValueError("audit negative_target is incompatible with its requirement")
        if self.requested_edit and self.negative_target is None:
            raise ValueError("audit removal requires a typed negative target")
        if (self.status is RequirementStatus.NOT_APPLICABLE) != (
            self.observation_type is ObservationType.NOT_APPLICABLE
        ):
            raise ValueError("not_applicable status and observation_type must be used together")
        if (
            self.observation_type
            in {
                ObservationType.OCCLUDED,
                ObservationType.OUT_OF_FRAME,
                ObservationType.TOO_SMALL,
            }
            and self.status is not RequirementStatus.UNVERIFIABLE
        ):
            raise ValueError("occluded, out-of-frame, or too-small evidence is unverifiable")
        if self.kind is RequirementKind.NEGATIVE:
            if (
                self.status is RequirementStatus.SATISFIED
                and self.observation_type is not ObservationType.NOT_OBSERVED
            ):
                raise ValueError("a satisfied negative requirement must be not_observed")
            if self.status is RequirementStatus.VIOLATED and self.observation_type not in {
                ObservationType.VISIBLE,
                ObservationType.INFERRED_RELATION,
            }:
                raise ValueError("a violated negative requirement must be observed")
        elif (
            self.status is RequirementStatus.SATISFIED
            and self.observation_type is ObservationType.NOT_OBSERVED
        ):
            raise ValueError("a satisfied positive requirement cannot be not_observed")
        return self


class Entity(AuditModel):
    id: RegistryId
    description: BoundedText
    visibility: EntityVisibility
    box_xyxy_norm: NormalizedBox | None

    @field_validator("description")
    @classmethod
    def require_nonblank_description(cls, value: str) -> str:
        return _require_nonblank(value)

    @model_validator(mode="after")
    def validate_visibility_box(self) -> Self:
        observed = self.visibility in {EntityVisibility.VISIBLE, EntityVisibility.PARTIAL}
        if not observed and self.box_xyxy_norm is not None:
            raise ValueError("absent or out-of-frame entities forbid an observed box")
        return self


class KnowledgeDecision(AuditModel):
    record_id: RegistryId
    applicability: KnowledgeApplicability
    reason: BoundedText

    @field_validator("reason")
    @classmethod
    def require_nonblank_reason(cls, value: str) -> str:
        return _require_nonblank(value)


class RegionProposal(AuditModel):
    id: RegistryId
    kind: RegionKind
    target_entity_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_PLAN_ITEMS)]
    sam_text: Annotated[str, Field(min_length=1, max_length=256)] | None
    selection: RegionSelection | None
    selector_box_xyxy_norm: NormalizedBox | None
    parent_region_id: RegistryId | None
    box_xyxy_norm: NormalizedBox | None
    purpose: BoundedText
    # Schema 0.7 only, required exactly for a ``count`` selection. Left out of dumps when
    # None so every pre-0.7 plan keeps its canonical bytes and digest.
    selection_count: Annotated[int, Field(strict=True, ge=1, le=COUNT_VALUE_MAX)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # G2h, a ``count`` selection of a language-fields job: what the English ``sam_text`` renders,
    # one verbatim source quote per member of the owning edit, in member order, as the reply row
    # that wrote it stated. Compared with the ledger's noun quote; never a spelling of ``sam_text``.
    target_quotes: tuple[BoundedText, ...] | None = Field(
        default=None, max_length=MAX_PLAN_ITEMS, exclude_if=lambda value: value is None
    )
    source_selector_box_xyxy_norm: NormalizedBox | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Optional relation between a hosted PLACEMENT region and its parent EXISTING host;
    # omitted when None so unhosted and pre-existing plans keep identical canonical hashes.
    host_relation: Literal["on", "in"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("sam_text", "purpose")
    @classmethod
    def require_nonblank_region_text(cls, value: str | None) -> str | None:
        return None if value is None else _require_nonblank(value)

    @field_validator("target_entity_ids")
    @classmethod
    def require_unique_target_entities(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("region target entity IDs must be unique")
        return value

    @model_validator(mode="after")
    def validate_kind_shape(self) -> Self:
        if self.source_selector_box_xyxy_norm is not None and (
            self.kind is not RegionKind.EXISTING
            or self.selection not in {RegionSelection.ROI, RegionSelection.COUNT}
            or len(self.target_entity_ids) != 1
            or (
                self.selection is RegionSelection.ROI
                and self.selector_box_xyxy_norm != self.source_selector_box_xyxy_norm
            )
        ):
            raise ValueError("source selector region must bind one grounded target")
        # Non-existing kinds forbid ``selection``, so this also confines the count field.
        if (self.selection is RegionSelection.COUNT) != (self.selection_count is not None):
            raise ValueError("selection_count is required exactly for a count selection")
        if self.kind is RegionKind.EXISTING:
            if not self.target_entity_ids:
                raise ValueError("existing regions require at least one target entity")
            if self.sam_text is None or self.selection is None:
                raise ValueError("existing regions require sam_text and selection")
            if self.parent_region_id is not None or self.box_xyxy_norm is not None:
                raise ValueError("existing regions forbid parent_region_id and box_xyxy_norm")
            if self.selection is RegionSelection.COUNT and (
                len(self.target_entity_ids) != 1 or self.selector_box_xyxy_norm is not None
            ):
                raise ValueError("a count selection targets one entity without a selector box")
        elif self.kind is RegionKind.HOST_SUBREGION:
            if not self.target_entity_ids:
                raise ValueError("host_subregion regions require at least one target entity")
            if self.parent_region_id is None or self.box_xyxy_norm is None:
                raise ValueError("host_subregion regions require a parent and proposed box")
            if self.sam_text is not None or self.selection is not None:
                raise ValueError("host_subregion regions forbid SAM query fields")
            if self.selector_box_xyxy_norm is not None:
                raise ValueError("host_subregion regions forbid selector boxes")
        elif self.kind is RegionKind.PLACEMENT:
            if not self.target_entity_ids:
                raise ValueError("placement regions require at least one target entity")
            if self.box_xyxy_norm is None:
                raise ValueError("placement regions require a future box")
            if self.sam_text is not None or self.selection is not None:
                raise ValueError("placement regions forbid SAM query fields")
            if self.selector_box_xyxy_norm is not None:
                raise ValueError("placement regions forbid selector boxes")
        elif self.kind is RegionKind.EDITOR_PLACED:
            if not self.target_entity_ids:
                raise ValueError("editor_placed regions require at least one target entity")
            if any(
                value is not None
                for value in (
                    self.sam_text,
                    self.selection,
                    self.selector_box_xyxy_norm,
                    self.parent_region_id,
                    self.box_xyxy_norm,
                )
            ):
                raise ValueError("editor_placed regions forbid query, parent, and box fields")
        elif self.kind is RegionKind.GLOBAL:
            if self.target_entity_ids:
                raise ValueError("global regions must not claim target entities")
            if any(
                value is not None
                for value in (
                    self.sam_text,
                    self.selection,
                    self.selector_box_xyxy_norm,
                    self.parent_region_id,
                    self.box_xyxy_norm,
                )
            ):
                raise ValueError("global regions forbid query, parent, and box fields")
        else:
            # Fail closed: a new kind adds its own branch instead of inheriting one.
            raise ValueError("region kind is unsupported")
        if self.host_relation is not None and (
            self.kind is not RegionKind.PLACEMENT or self.parent_region_id is None
        ):
            raise ValueError("host_relation requires a hosted placement region")
        return self


class EditOperation(AuditModel):
    id: RegistryId
    requirement_ids: Annotated[
        tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_PLAN_ITEMS)
    ]
    operation: EditOperationKind
    target_entity_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_PLAN_ITEMS)]
    region_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_PLAN_ITEMS)]
    reference_ids: Annotated[tuple[RegistryId, ...], Field(max_length=MAX_PLAN_ITEMS)]
    change_instruction: LongText
    preserve_content: Annotated[
        tuple[BoundedText, ...], Field(min_length=1, max_length=MAX_PLAN_ITEMS)
    ]
    # Application-owned provenance, parallel to preserve_content. An empty group is an
    # independent goal; an omitted field is a legacy plan with no such proof.
    preserve_requirement_ids: SkipJsonSchema[tuple[tuple[RegistryId, ...], ...] | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R-259: must equal the change kind of the bound intent; checked
    # against the trusted ledger when the validation context carries a ``change_kind_gate``
    # (every production audit does). Omitted from dumps while None, so stored plans keep
    # their bytes, and hidden from the model-facing JSON schema: the application stamps it from
    # the ledger and the model never emits it.
    change_kind: SkipJsonSchema[ChangeKind | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Application-owned ledger identity of the visible entity consumed by a grouped replacement.
    replacement_source_id: SkipJsonSchema[RegistryId | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("change_instruction")
    @classmethod
    def require_nonblank_instruction(cls, value: str) -> str:
        return _require_nonblank(value)

    @field_validator("preserve_content")
    @classmethod
    def validate_preservation_items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("preserve_content entries must be unique")
        for item in value:
            _require_nonblank(item)
        return value

    @field_validator("requirement_ids", "target_entity_ids", "region_ids", "reference_ids")
    @classmethod
    def require_unique_edit_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("edit identifier collections must be unique")
        return value

    @model_validator(mode="after")
    def require_local_targets(self) -> Self:
        if self.preserve_requirement_ids is not None and len(self.preserve_requirement_ids) != len(
            self.preserve_content
        ):
            raise ValueError("preservation provenance must cover every goal")
        if self.operation is not EditOperationKind.GLOBAL and not self.target_entity_ids:
            raise ValueError("non-global edits require at least one target entity")
        if self.operation is EditOperationKind.GLOBAL and self.target_entity_ids:
            raise ValueError("global edits must not claim target entities")
        return self


# A review note whose text grants no search, network or credential authority.
class QueryRequest(AuditModel):
    query: BoundedText
    reason: BoundedText

    @field_validator("query", "reason")
    @classmethod
    def reject_uri_locators(cls, value: str) -> str:
        _require_nonblank(value)
        if _URI_WITH_AUTHORITY.search(value):
            raise ValueError("retrieval review text must not select a URL")
        return value


class AuditPlanValidationContext(AuditModel):
    """Trusted application data used to validate untrusted AuditPlan JSON."""

    original_prompt: Annotated[str, Field(min_length=1)]
    user_selection_sources: FrozenTextMapping = Field(default_factory=dict)
    approved_standard_sources: FrozenTextMapping = Field(default_factory=dict)
    system_default_sources: FrozenTextMapping = Field(default_factory=dict)
    knowledge_candidate_ids: frozenset[RegistryId] = frozenset()
    reference_ids: frozenset[RegistryId] = frozenset()
    reference_requirement_allowlist: FrozenIdSetMapping = Field(default_factory=dict)
    policy: CorrectionPolicy
    # Decision 289a: only a builder on the configured ``placement_mode: editor_placed`` path
    # sets this; every other context refuses ``editor_placed`` regions. Left out of dumps at
    # False so stored authorization digests keep their bytes.
    editor_placed_permitted: StrictBool = Field(
        default=False, exclude_if=lambda value: value is False
    )
    # R-259: the trusted change-kind inputs (request grants, deployment ceiling and the ledger's
    # requirement tags). None only for harnesses that predate the model; the production audit
    # invocation always sets it from the deployment ceiling.
    change_kind_gate: ChangeKindGate | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 943: the requirement ids a generation verifier attested violated, as the request's
    # own digest binds them (``observation_audit.bound_attested_violations``). Only a context that
    # re-validates a stored plan WITHOUT a gate carries them; a gated audit reads the gate's own.
    # Omitted from dumps while empty, so stored authorization digests keep their bytes.
    attested_requirement_ids: frozenset[RegistryId] = Field(
        default=frozenset(), exclude_if=lambda value: not value
    )
    removed_count_requirement_ids: frozenset[RegistryId] = Field(
        default=frozenset(), exclude_if=lambda value: not value
    )

    @field_validator("original_prompt")
    @classmethod
    def require_nonblank_original_prompt(cls, value: str) -> str:
        return _require_nonblank(value)

    @model_validator(mode="after")
    def validate_registry_namespaces(self) -> Self:
        source_sets = (
            set(self.user_selection_sources),
            set(self.approved_standard_sources),
            set(self.system_default_sources),
        )
        has_overlap = (
            bool(source_sets[0] & source_sets[1])
            or bool(source_sets[0] & source_sets[2])
            or bool(source_sets[1] & source_sets[2])
        )
        if has_overlap:
            raise ValueError("trusted source registry IDs must belong to exactly one source kind")
        if not set(self.approved_standard_sources).issubset(self.knowledge_candidate_ids):
            raise ValueError("approved standards must be supplied knowledge candidates")
        if set(self.reference_requirement_allowlist) != set(self.reference_ids):
            raise ValueError("reference requirement scope must cover every supplied reference")
        return self

    def global_removal_requirement_ids(self) -> frozenset[str]:
        """Ids whose whole-image removal this context admits; empty unless the request allows it.

        A gated context reads the gate's attested ids (and only when the gate allows the route);
        a gate-less one (an operator re-validation of a stored plan) reads the ids its request
        digest binds. Either way the request flag alone admits nothing.
        """

        if not self.policy.attested_global_removal:
            return frozenset()
        gate = self.change_kind_gate
        if gate is None:
            return self.attested_requirement_ids
        return (
            gate.attested_violation_requirement_ids if gate.attested_global_removal else frozenset()
        )

    def source_text(self, source: RequirementSource) -> str:
        """Resolve a source through trusted registries without accepting model paths."""

        if source.kind is SourceKind.USER_PROMPT:
            if source.ref != "original_prompt":
                raise ValueError("user_prompt sources must reference original_prompt")
            return self.original_prompt
        if source.ref == "original_prompt":
            raise ValueError("only user_prompt may reference original_prompt")
        source_maps: dict[SourceKind, Mapping[str, str]] = {
            SourceKind.USER_SELECTION: self.user_selection_sources,
            SourceKind.APPROVED_STANDARD: self.approved_standard_sources,
            SourceKind.SYSTEM_DEFAULT: self.system_default_sources,
        }
        trusted_text = source_maps[source.kind].get(source.ref)
        if trusted_text is None:
            raise ValueError(f"unknown {source.kind.value} source reference")
        return trusted_text


def _require_unique(items: tuple[Any, ...], attribute: str, label: str) -> None:
    values = [getattr(item, attribute) for item in items]
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must be unique")


def _require_acyclic(graph: Mapping[str, tuple[str, ...]], label: str) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ValueError(f"{label} must be acyclic")
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)


class _PlanData(AuditModel):
    # ``0.6`` exists only for an application-assembled editor-placed plan, ``0.7`` only for
    # an application-assembled count-removal plan.
    schema_version: Literal["0.5", "0.6", "0.7"]
    stage: Literal["audit_plan"]
    requirements: Annotated[tuple[Requirement, ...], Field(min_length=1, max_length=MAX_PLAN_ITEMS)]
    entities: Annotated[tuple[Entity, ...], Field(max_length=MAX_PLAN_ITEMS)]
    knowledge_decisions: Annotated[tuple[KnowledgeDecision, ...], Field(max_length=MAX_PLAN_ITEMS)]
    regions: Annotated[tuple[RegionProposal, ...], Field(max_length=MAX_PLAN_ITEMS)]
    edits: Annotated[tuple[EditOperation, ...], Field(max_length=MAX_PLAN_ITEMS)]
    retrieval_requests: Annotated[tuple[QueryRequest, ...], Field(max_length=MAX_PLAN_ITEMS)]
    recommendation: Recommendation
    open_questions: Annotated[tuple[BoundedText, ...], Field(max_length=MAX_PLAN_ITEMS)]
    coverage_notes: LongText
    # T-FOLD-RISKS open point 1: application-assembled only (hidden from the model-facing schema);
    # says the plan came from an edit job, so the replaced-entity exemption applies. Left out of
    # dumps at None so stored authorization digests keep their bytes.
    edit_job: Literal["edit-v1"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("coverage_notes")
    @classmethod
    def require_nonblank_coverage(cls, value: str) -> str:
        return _require_nonblank(value)

    @field_validator("open_questions")
    @classmethod
    def validate_open_questions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("open questions must be unique")
        for item in value:
            _require_nonblank(item)
        return value

    @classmethod
    def validate_payload(
        cls,
        payload: object,
        *,
        context: AuditPlanValidationContext,
        placement_authority: object = None,
    ) -> Self:
        """Validate model output against trusted request registries and policy."""

        return cls.model_validate(
            payload,
            context={_AUDIT_CONTEXT_KEY: context, "placement_authority": placement_authority},
        )

    @model_validator(mode="after")
    def validate_against_trusted_context(self, info: ValidationInfo) -> Self:
        if isinstance(info.context, AuditPlanValidationContext):
            context_value: object | None = info.context
        elif isinstance(info.context, Mapping):
            context_value = info.context.get(_AUDIT_CONTEXT_KEY)
        else:
            context_value = None
        if not isinstance(context_value, AuditPlanValidationContext):
            raise ValueError("AuditPlan validation requires trusted application context")
        context = context_value

        _require_unique(self.requirements, "id", "requirement IDs")
        _require_unique(self.entities, "id", "entity IDs")
        _require_unique(self.knowledge_decisions, "record_id", "knowledge decision IDs")
        _require_unique(self.regions, "id", "region IDs")
        _require_unique(self.edits, "id", "edit IDs")

        all_domain_ids = [item.id for item in self.requirements]
        all_domain_ids += [item.id for item in self.entities]
        all_domain_ids += [item.id for item in self.regions]
        all_domain_ids += [item.id for item in self.edits]
        if len(all_domain_ids) != len(set(all_domain_ids)):
            raise ValueError("requirement, entity, region, and edit IDs must be globally unique")

        requirement_by_id = {item.id: item for item in self.requirements}
        entity_by_id = {item.id: item for item in self.entities}
        decision_by_id = {item.record_id: item for item in self.knowledge_decisions}
        region_by_id = {item.id: item for item in self.regions}

        for requirement in self.requirements:
            if requirement.id in requirement.depends_on:
                raise ValueError("requirements may not depend on themselves")
            unknown = set(requirement.depends_on) - requirement_by_id.keys()
            if unknown:
                raise ValueError("requirement dependencies must reference supplied requirement IDs")
            if requirement.negative_target is not None and any(
                requirement_by_id[identifier].kind is not RequirementKind.ENTITY
                for identifier in requirement.depends_on
            ):
                raise ValueError("audit negative participants must be entities")
            trusted_source = context.source_text(requirement.source)
            if requirement.source.span not in trusted_source:
                raise ValueError("requirement source span must occur exactly in its trusted source")
            if (
                requirement.source.start is not None
                and trusted_source[requirement.source.start : requirement.source.end]
                != requirement.source.span
            ):
                raise ValueError("requirement offsets must bind the exact trusted source span")
        _require_acyclic(
            {item.id: item.depends_on for item in self.requirements},
            "requirement dependency graph",
        )

        supplied_candidates = set(context.knowledge_candidate_ids)
        if set(decision_by_id) != supplied_candidates:
            raise ValueError("knowledge decisions must cover exactly the supplied candidate IDs")
        for requirement in self.requirements:
            if requirement.source.kind is SourceKind.APPROVED_STANDARD:
                decision = decision_by_id.get(requirement.source.ref)
                if decision is None or decision.applicability is not KnowledgeApplicability.APPLIED:
                    raise ValueError("approved-standard requirements require applied applicability")

        for region in self.regions:
            unknown_entities = set(region.target_entity_ids) - entity_by_id.keys()
            if unknown_entities:
                raise ValueError("region targets must reference supplied entity IDs")
            if region.parent_region_id is not None and region.parent_region_id not in region_by_id:
                raise ValueError("region parents must reference supplied region IDs")
            if region.parent_region_id == region.id:
                raise ValueError("regions may not parent themselves")
            if region.kind in {RegionKind.EXISTING, RegionKind.HOST_SUBREGION} and any(
                entity_by_id[target].visibility
                not in {EntityVisibility.VISIBLE, EntityVisibility.PARTIAL}
                for target in region.target_entity_ids
            ):
                raise ValueError("SAM-backed regions may target only observed entities")
            if region.kind is RegionKind.HOST_SUBREGION:
                parent = region_by_id[region.parent_region_id]  # type: ignore[index]
                if parent.kind is not RegionKind.EXISTING:
                    raise ValueError("host_subregion parent must be an existing region")
                if not set(region.target_entity_ids).issubset(parent.target_entity_ids):
                    raise ValueError("host_subregion targets must belong to its existing host")
            if (
                region.kind is RegionKind.PLACEMENT
                and region.parent_region_id is not None
                and region_by_id[region.parent_region_id].kind is RegionKind.GLOBAL
            ):
                raise ValueError("placement parent cannot be a global region")
        _require_acyclic(
            {
                item.id: (() if item.parent_region_id is None else (item.parent_region_id,))
                for item in self.regions
            },
            "region parent graph",
        )

        referenced_regions: set[str] = set()
        referenced_violations: set[str] = set()
        replacement_sources: set[str] = set()
        for edit in self.edits:
            unknown_requirements = set(edit.requirement_ids) - requirement_by_id.keys()
            if edit.preserve_requirement_ids is not None:
                for content, group in zip(
                    edit.preserve_content, edit.preserve_requirement_ids, strict=True
                ):
                    if len(set(group)) != len(group) or any(
                        identifier not in requirement_by_id
                        or requirement_by_id[identifier].text != content
                        or requirement_by_id[identifier].kind is RequirementKind.NEGATIVE
                        for identifier in group
                    ):
                        raise ValueError("preservation provenance must bind the stated requirement")
            unknown_entities = set(edit.target_entity_ids) - entity_by_id.keys()
            unknown_regions = set(edit.region_ids) - region_by_id.keys()
            unknown_references = set(edit.reference_ids) - context.reference_ids
            if unknown_requirements:
                raise ValueError("edit requirements must reference supplied requirement IDs")
            if unknown_entities:
                raise ValueError("edit targets must reference supplied entity IDs")
            if unknown_regions:
                raise ValueError("edit regions must reference supplied region IDs")
            if unknown_references:
                raise ValueError("edit references must come from the supplied reference allowlist")
            for reference_id in edit.reference_ids:
                allowed_requirements = context.reference_requirement_allowlist.get(
                    reference_id,
                    frozenset(),
                )
                if not (allowed_requirements & set(edit.requirement_ids)):
                    raise ValueError("edit reference is not allowed for any addressed requirement")

            violated_ids = {
                requirement_id
                for requirement_id in edit.requirement_ids
                if requirement_by_id[requirement_id].status is RequirementStatus.VIOLATED
            }
            if not violated_ids:
                raise ValueError(
                    "every edit must directly address at least one violated requirement"
                )
            referenced_violations.update(violated_ids)
            for requirement_id in edit.requirement_ids:
                requirement = requirement_by_id[requirement_id]
                if requirement.status is RequirementStatus.VIOLATED:
                    continue
                if requirement.status is not RequirementStatus.UNVERIFIABLE:
                    raise ValueError(
                        "edits may include only violated or dependent unverifiable requirements"
                    )
                stack = list(requirement.depends_on)
                seen: set[str] = set()
                while stack:
                    dependency = stack.pop()
                    if dependency in seen:
                        continue
                    seen.add(dependency)
                    stack.extend(requirement_by_id[dependency].depends_on)
                if not (seen & violated_ids):
                    raise ValueError(
                        "an unverifiable edit requirement must depend on its violated requirement"
                    )

            edit_regions = [region_by_id[region_id] for region_id in edit.region_ids]
            if (source := edit.replacement_source_id) is not None:
                source_requirement = requirement_by_id.get(source)
                if (
                    self.edit_job is None
                    or source_requirement is None
                    or source_requirement.kind is not RequirementKind.ENTITY
                    or source_requirement.observation_type is not ObservationType.VISIBLE
                    or edit.operation is not EditOperationKind.REPLACE
                    or edit.change_kind is not ChangeKind.OBJECT_REPLACE
                    or len(edit.target_entity_ids) != 1
                    or len(edit_regions) != 1
                    or edit_regions[0].kind is not RegionKind.EXISTING
                    or source in replacement_sources
                ):
                    raise ValueError("invalid grouped replacement source")
                replacement_sources.add(source)
            referenced_regions.update(edit.region_ids)
            if edit.operation is EditOperationKind.RESHAPE_POSE:
                if not context.policy.allow_pose_change:
                    raise ValueError("reshape_pose requires trusted pose-change permission")
                if not any(region.kind is RegionKind.PLACEMENT for region in edit_regions):
                    raise ValueError(
                        "reshape_pose requires placement support for the future footprint"
                    )
            if (
                any(region.kind is RegionKind.PLACEMENT for region in edit_regions)
                and context.policy.placement_approval != "approved_scope"
            ):
                # Candidate data cannot enter an executable AuditPlan by deserialization.
                # Only registry resolution can grant the exact proposal's permission.
                from image_correction.placement_authority import placement_authorizes_plan

                authority = (
                    info.context.get("placement_authority")
                    if isinstance(info.context, Mapping)
                    else None
                )
                if type(self) is not PlacementPlanData and not placement_authorizes_plan(
                    authority, self, context.policy
                ):
                    raise ValueError("placement support requires trusted placement approval")
            if (
                edit.operation
                in {
                    EditOperationKind.INTERACTION,
                    EditOperationKind.RELATION,
                    EditOperationKind.RESHAPE_POSE,
                }
                and not context.policy.allow_layout_change
            ):
                raise ValueError("spatial edit requires trusted layout-change permission")
            uses_global = any(region.kind is RegionKind.GLOBAL for region in edit_regions)
            if context.change_kind_gate is not None:
                kind_decision = context.change_kind_gate.decide(
                    edit_kind=edit.change_kind,
                    scope=(
                        ChangeScope.WHOLE_IMAGE
                        if uses_global or edit.operation is EditOperationKind.GLOBAL
                        else ChangeScope.TARGET
                    ),
                    requirement_ids=edit.requirement_ids,
                    operation=edit.operation.value,
                    replacement_source_id=edit.replacement_source_id,
                )
                if not kind_decision.allowed:
                    raise ValueError(f"{kind_decision.code}: {kind_decision.detail}")
            if uses_global or edit.operation is EditOperationKind.GLOBAL:
                if not context.policy.allow_global_edit:
                    raise ValueError("global edits require trusted global-edit permission")
                if edit.operation is not EditOperationKind.GLOBAL or not all(
                    region.kind is RegionKind.GLOBAL for region in edit_regions
                ):
                    raise ValueError("global operations and global regions must be used together")

        _validate_editor_placed(self, context, entity_by_id)
        _validate_count_regions(self, removed_count_ids=context.removed_count_requirement_ids)

        from image_correction.global_edits import approved_global_regions

        approved_global_regions(
            self,
            request_permission=context.policy.allow_global_edit,
            deployment_permission=True,
            attested_global_removal=context.policy.attested_global_removal,
            attested_requirement_ids=context.global_removal_requirement_ids(),
        )
        if set(region_by_id) != referenced_regions:
            raise ValueError("every region proposal must be assigned to an edit")

        violated = {
            item.id for item in self.requirements if item.status is RequirementStatus.VIOLATED
        }
        unverifiable = any(
            item.status is RequirementStatus.UNVERIFIABLE for item in self.requirements
        )
        unresolved_knowledge = any(
            item.applicability is KnowledgeApplicability.UNRESOLVED
            for item in self.knowledge_decisions
        )
        if self.recommendation is Recommendation.EDIT:
            if not self.edits:
                raise ValueError("edit recommendation requires at least one edit")
            if violated - referenced_violations:
                raise ValueError("edit recommendation must bind every violated requirement")
            if self.open_questions or self.retrieval_requests:
                raise ValueError(
                    "edit recommendation cannot hide unresolved questions or retrieval"
                )
        elif self.recommendation is Recommendation.UNCHANGED:
            if self.edits or self.regions or self.open_questions or self.retrieval_requests:
                raise ValueError("unchanged recommendation must be a complete no-op")
            if violated or unverifiable or unresolved_knowledge:
                raise ValueError("unchanged requires adequate evidence and resolved applicability")
        else:
            has_review_reason = bool(
                self.open_questions
                or self.retrieval_requests
                or violated - referenced_violations
                or unverifiable
                or unresolved_knowledge
            )
            if not has_review_reason:
                raise ValueError("review recommendation requires an explicit unresolved condition")
        return self


def _validate_editor_placed(
    plan: _PlanData,
    context: AuditPlanValidationContext,
    entity_by_id: Mapping[str, Entity],
) -> None:
    """Fail-closed allowlist for ``editor_placed`` regions (decision 289a).

    Admitted only on schema 0.6, only under the trusted configured permission, only in a
    plan whose every edit is an ADD on its own ``editor_placed`` regions targeting absent
    entities. Schema 0.6 carries nothing else, so a 0.6 plan without one is refused too.
    """

    editor_regions = {
        region.id: region for region in plan.regions if region.kind is RegionKind.EDITOR_PLACED
    }
    if not editor_regions:
        if plan.schema_version == EDITOR_PLACED_SCHEMA_VERSION:
            raise ValueError("schema 0.6 requires editor_placed regions")
        return
    if plan.schema_version != EDITOR_PLACED_SCHEMA_VERSION:
        raise ValueError("editor_placed regions require schema 0.6")
    if not context.editor_placed_permitted:
        raise ValueError("editor_placed regions require the configured editor-placed mode")
    if type(plan) is not AuditPlan:
        raise ValueError("editor_placed regions belong only to an executable AuditPlan")
    if len(editor_regions) != len(plan.regions):
        raise ValueError("an editor_placed plan carries only editor_placed regions")
    owned: list[str] = []
    for edit in plan.edits:
        if edit.operation is not EditOperationKind.ADD:
            raise ValueError("editor_placed regions are permitted only on ADD edits")
        if edit.reference_ids:
            raise ValueError("editor_placed ADD edits carry no references")
        owned.extend(edit.region_ids)
        for region_id in edit.region_ids:
            region = editor_regions[region_id]
            if set(region.target_entity_ids) != set(edit.target_entity_ids):
                raise ValueError("an editor_placed region must target exactly its edit's entities")
        if any(
            entity_by_id[target].visibility is not EntityVisibility.NOT_OBSERVED
            for target in edit.target_entity_ids
        ):
            raise ValueError("editor_placed ADD edits target only absent entities")
    if len(owned) != len(set(owned)):
        raise ValueError("every editor_placed region belongs to exactly one edit")


def _validate_count_regions(
    plan: _PlanData, *, removed_count_ids: frozenset[str] = frozenset()
) -> None:
    """Fail-closed allowlist for ``count`` selections (F2, decision 295).

    Admitted only on schema 0.7 and only in an executable AuditPlan. Each is owned by
    exactly one REMOVE edit whose only region it is and which addresses one non-negative
    requirement, or (decision 306a) merges distinct non-COUNT, non-negative removals of one
    target. Decision 302b: that edit is one plan edit and may share the plan, and an editor
    request, with other edits. Decision 303b: a plan may carry several, each on its own
    target; two of one target refuse by name (``count_removals_meet``). The plan grants
    no instance: the automatic authorization selects and binds them, and every other path
    refuses the selection.
    """

    count_regions = [region for region in plan.regions if region.selection is RegionSelection.COUNT]
    if not count_regions:
        if plan.schema_version == COUNT_SELECTION_SCHEMA_VERSION:
            raise ValueError("schema 0.7 requires a count selection")
        return
    if plan.schema_version != COUNT_SELECTION_SCHEMA_VERSION:
        raise ValueError("a count selection requires schema 0.7")
    if type(plan) is not AuditPlan:
        raise ValueError("a count selection belongs only to an executable AuditPlan")
    requirement_by_id = {item.id: item for item in plan.requirements}
    seen: list[CountRemovalIdentity] = []
    for region in count_regions:
        owners = [edit for edit in plan.edits if region.id in edit.region_ids]
        if len(owners) != 1:
            raise ValueError("a count selection belongs to exactly one edit")
        edit = owners[0]
        if (
            edit.operation is not EditOperationKind.REMOVE
            or edit.region_ids != (region.id,)
            or edit.target_entity_ids != region.target_entity_ids
            or edit.reference_ids
        ):
            raise ValueError("a count selection is the only region of its own REMOVE edit")
        members = [requirement_by_id[item] for item in edit.requirement_ids]
        # Decision 306a: several requirements only as a merged removal of one target, every
        # member a non-COUNT, non-negative removal item (T2) named once.
        single = len(members) == 1 and members[0].kind is not RequirementKind.NEGATIVE
        merged = (
            len(members) > 1
            and len(set(edit.requirement_ids)) == len(members)
            and all(
                item.kind is not RequirementKind.NEGATIVE
                and (item.kind is not RequirementKind.COUNT or item.id in removed_count_ids)
                for item in members
            )
        )
        if not single and not merged:
            raise ValueError(
                "a count removal addresses one non-negative requirement or merges removals"
            )
        names = frozenset().union(
            *(
                count_removal_names(
                    item.id, item.depends_on, region.sam_text or "", region.target_entity_ids
                )
                for item in members
            )
        )
        identity = CountRemovalIdentity(
            names, tuple(item.text for item in members), region.sam_text or ""
        )
        if any(count_removals_meet(identity, other) for other in seen):
            raise ValueError(f"{COUNT_REMOVAL_SAME_ENTITY}: two counted removals of one target")
        seen.append(identity)


class AuditPlan(_PlanData):
    """An executable plan whose contextual placement permission was checked."""

    _prompt_count_authority: AuditCountAuthority | None = PrivateAttr(default=None)

    @classmethod
    def validate_model_reply(cls, payload: object, *, context: AuditPlanValidationContext) -> Self:
        """Validate a plan a VLM replied with: the application-owned fields are refused.

        ``edit_job`` is set by the application only (it gates the replaced-entity exemption), so a
        reply naming it fails like any field outside the model-facing schema (``extra_forbidden``,
        repairable). Application-assembled and stored plans use ``validate_payload``.
        """

        if isinstance(payload, Mapping):
            owned: list[tuple[tuple[str | int, ...], Any]] = [
                ((name,), payload[name])
                for name in sorted(APPLICATION_OWNED_PLAN_FIELDS & payload.keys())
            ]
            for container, field in (
                ("requirements", "reference_subject"),
                ("regions", "host_relation"),
                ("edits", "preserve_requirement_ids"),
            ):
                items = payload.get(container)
                if isinstance(items, (list, tuple)):
                    owned.extend(
                        ((container, index, field), item[field])
                        for index, item in enumerate(items)
                        if isinstance(item, Mapping) and field in item
                    )
            if owned:
                raise ValidationError.from_exception_data(
                    cls.__name__,
                    [
                        {"type": "extra_forbidden", "loc": location, "input": value}
                        for location, value in owned
                    ],
                )
        return cls.validate_payload(payload, context=context)

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """The model-facing schema: the 0.5 plan a VLM may emit.

        ``editor_placed`` regions and schema 0.6 (decision 289a), like ``count`` selections
        and schema 0.7 (F2), are assembled by the application only; a model reply carrying
        them is refused by the trusted context or the authorization. Dropping them keeps the
        rendered audit prompts byte-identical to schema 0.5.
        """

        schema = super().model_json_schema(*args, **kwargs)
        kinds = schema["$defs"]["RegionKind"]
        kinds["enum"] = [item for item in kinds["enum"] if item != RegionKind.EDITOR_PLACED]
        selections = schema["$defs"]["RegionSelection"]
        selections["enum"] = [item for item in selections["enum"] if item != RegionSelection.COUNT]
        region_properties = schema["$defs"]["RegionProposal"]["properties"]
        region_properties.pop("selection_count")
        region_properties.pop("host_relation")
        schema["properties"].pop("edit_job")
        version = schema["properties"]["schema_version"]
        title = version["title"]
        version.clear()
        version.update({"const": "0.5", "title": title, "type": "string"})
        return schema


class PlacementPlanData(_PlanData):
    """Non-executable candidate data sharing every structural plan validation."""

    @model_validator(mode="after")
    def require_add_placement_groups(self) -> Self:
        # Safety-bound: every edit is an ADD on its own placement footprints, so no other
        # operation inherits a placement acceptance. One group per object kind; only a
        # count-reading plan carries more than one (decision 282b), the F4 human path
        # still re-derives exactly one group.
        placement_ids = {
            region.id for region in self.regions if region.kind is RegionKind.PLACEMENT
        }
        owned = [
            [region_id for region_id in edit.region_ids if region_id in placement_ids]
            for edit in self.edits
        ]
        flattened = [region_id for item in owned for region_id in item]
        if (
            self.recommendation is not Recommendation.EDIT
            or not self.edits
            or any(edit.operation is not EditOperationKind.ADD for edit in self.edits)
            or any(not item for item in owned)
            or len(flattened) != len(set(flattened))
            or set(flattened) != placement_ids
        ):
            raise ValueError("placement proposal requires ADD groups only")
        return self
