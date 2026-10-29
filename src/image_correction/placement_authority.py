"""Non-serializable authority resolved from an accepted durable placement fork."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from image_correction.audit_plan import _PlanData
    from image_correction.contracts import CorrectionPolicy

# Safety-bound capability sentinel, never a persisted or model-supplied value.
_PLACEMENT_RESOLUTION_KEY = object()

# R3 invariant I1 (user decision 148), safety-bound allowlists. Only these entity
# visibilities count as observed in SOURCE; only these operations may move existing,
# observed content onto a placement footprint or host subregion without F4 authority.
_OBSERVED_VISIBILITIES: frozenset[str] = frozenset({"visible", "partial"})
_SPATIAL_OPERATIONS: frozenset[str] = frozenset({"reshape_pose", "relation", "interaction"})
_FOOTPRINT_REGION_KINDS: frozenset[str] = frozenset({"placement", "host_subregion"})

PlanContent = Literal["ordinary", "introduces", "forbidden"]


@dataclass(frozen=True)
class EditContentFacts:
    """The label-independent facts of one edit that decide whether it adds content.

    ``None`` marks an entity or region the plan does not define, which the predicates
    below treat as doubt (an introduction), never as observed content.
    """

    operation: str
    target_visibilities: tuple[str | None, ...]
    region_kinds: tuple[str | None, ...]


def edit_introduces_content(facts: EditContentFacts) -> bool:
    """I1: an edit introduces content when it is ADD or touches any unobserved entity.

    The entities are the edit's own targets and the targets of every region it uses. The
    instruction text is never read: the plan author chooses both the operation label and
    the wording, so only the declared ADD and the declared visibility decide.
    """

    from image_correction.audit_plan import EditOperationKind

    known_operations = {item.value for item in EditOperationKind}
    return (
        facts.operation == EditOperationKind.ADD.value
        or facts.operation not in known_operations
        or any(kind is None for kind in facts.region_kinds)
        or any(visibility not in _OBSERVED_VISIBILITIES for visibility in facts.target_visibilities)
    )


def plan_content(edits: Iterable[EditContentFacts]) -> PlanContent:
    """Classify a plan for the addition gates (I1, fail-closed allowlist).

    ``introduces``: some edit introduces content, so the plan executes only under the
    registry authority of an attested v2 F4 decision (which admits exactly one ADD edit
    on its placement footprint), with its SOURCE attestation and final count.
    ``forbidden``: no edit introduces content, but some edit uses a placement footprint or
    a host subregion without being a spatial edit of observed content.
    ``ordinary``: neither; the pre-R3 policy and review gates apply unchanged.
    """

    listed = tuple(edits)
    if any(edit_introduces_content(edit) for edit in listed):
        return "introduces"
    if any(
        edit.operation not in _SPATIAL_OPERATIONS
        and any(kind in _FOOTPRINT_REGION_KINDS for kind in edit.region_kinds)
        for edit in listed
    ):
        return "forbidden"
    return "ordinary"


def plan_edit_facts(plan: _PlanData) -> tuple[EditContentFacts, ...]:
    """Facts of every edit of a validated plan."""

    entities = {entity.id: entity.visibility.value for entity in plan.entities}
    regions = {region.id: region for region in plan.regions}
    facts: list[EditContentFacts] = []
    for edit in plan.edits:
        targets: list[str | None] = [entities.get(item) for item in edit.target_entity_ids]
        kinds: list[str | None] = []
        for region_id in edit.region_ids:
            region = regions.get(region_id)
            kinds.append(None if region is None else region.kind.value)
            if region is not None:
                targets.extend(entities.get(item) for item in region.target_entity_ids)
        facts.append(EditContentFacts(edit.operation.value, tuple(targets), tuple(kinds)))
    return tuple(facts)


def payload_edit_facts(plan: object) -> tuple[EditContentFacts, ...]:
    """Facts of every edit of a stored plan payload; any structural doubt raises.

    Read-only counterpart of :func:`plan_edit_facts` for stored authorization bytes. A
    caller that cannot obtain facts must treat the plan as introducing content.
    """

    from image_correction.audit_plan import RegionKind

    known_region_kinds = {item.value for item in RegionKind}

    def strings(value: object) -> tuple[str, ...]:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError("plan identifiers are not a list of strings")
        return tuple(value)

    def mapping(value: object) -> Mapping[str, object]:
        if not isinstance(value, Mapping):
            raise ValueError("plan member is not an object")
        return value

    def members(body: Mapping[str, object], key: str) -> list[object]:
        value = body.get(key)
        if not isinstance(value, list):
            raise ValueError("plan member list is missing")
        return value

    body = mapping(plan)
    entities: dict[str, str] = {}
    for raw in members(body, "entities"):
        entity = mapping(raw)
        identifier, visibility = entity.get("id"), entity.get("visibility")
        if not isinstance(identifier, str) or not isinstance(visibility, str):
            raise ValueError("plan entity is invalid")
        if identifier in entities:
            raise ValueError("plan entity identifiers repeat")
        entities[identifier] = visibility
    regions: dict[str, tuple[str, tuple[str, ...]]] = {}
    for raw in members(body, "regions"):
        region = mapping(raw)
        identifier, kind = region.get("id"), region.get("kind")
        if not isinstance(identifier, str) or kind not in known_region_kinds:
            raise ValueError("plan region is invalid")
        if identifier in regions:
            raise ValueError("plan region identifiers repeat")
        regions[identifier] = (str(kind), strings(region.get("target_entity_ids")))
    facts: list[EditContentFacts] = []
    for raw in members(body, "edits"):
        edit = mapping(raw)
        operation = edit.get("operation")
        if not isinstance(operation, str):
            raise ValueError("plan edit operation is invalid")
        targets: list[str | None] = [
            entities.get(item) for item in strings(edit.get("target_entity_ids"))
        ]
        kinds: list[str | None] = []
        for region_id in strings(edit.get("region_ids")):
            known = regions.get(region_id)
            kinds.append(None if known is None else known[0])
            if known is not None:
                targets.extend(entities.get(item) for item in known[1])
        facts.append(EditContentFacts(operation, tuple(targets), tuple(kinds)))
    return tuple(facts)


class RegistryResolvedPlacement:
    """One immutable, process-local resolution; wire decoding cannot produce it."""

    __slots__ = (
        "_expires_monotonic",
        "_key",
        "actor_id",
        "automatic",
        "capability_id",
        "config_sha256",
        "deadline_at",
        "edit_ids",
        "editor_seed",
        "job_id",
        "plan_sha256",
        "policy_sha256",
        "proposal_id",
        "proposal_sha256",
        "region_ids",
        "service_id",
    )

    # Safety-bound: True only when the registry resolved an automatic boxes placement (decision
    # 502); an F4 child resolution keeps False, so it never reaches the placer-not_applicable
    # state. Minted with the rest of the authority, never decoded from the wire.
    automatic: bool
    job_id: str
    actor_id: str
    proposal_id: str
    proposal_sha256: str
    config_sha256: str
    policy_sha256: str
    plan_sha256: str
    edit_ids: frozenset[str]
    region_ids: frozenset[str]
    deadline_at: datetime
    service_id: str
    capability_id: str
    editor_seed: int | None
    _expires_monotonic: float
    _key: object

    def __init__(
        self,
        *,
        job_id: str,
        actor_id: str,
        proposal_id: str,
        proposal_sha256: str,
        config_sha256: str,
        policy_sha256: str,
        plan_sha256: str,
        edit_ids: frozenset[str],
        region_ids: frozenset[str],
        deadline_at: datetime,
        evaluated_at: datetime,
        service_id: str,
        capability_id: str,
        editor_seed: int | None,
        automatic: bool = False,
        _key: object = None,
    ) -> None:
        if _key is not _PLACEMENT_RESOLUTION_KEY:
            raise TypeError("placement authority requires registry resolution")
        if type(automatic) is not bool:
            raise TypeError("placement authority automatic flag must be a bool")
        if deadline_at <= evaluated_at:
            raise ValueError("placement authority has expired")
        values = locals()
        for name in self.__slots__:
            if name != "_expires_monotonic":
                object.__setattr__(self, name, values[name])
        object.__setattr__(
            self,
            "_expires_monotonic",
            time.monotonic() + (deadline_at - evaluated_at).total_seconds(),
        )

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("registry-resolved placement is immutable")

    def __reduce__(self) -> Any:
        raise TypeError("placement authority is not serializable")


class RegistryResolvedEditorPlacement:
    """Process-local authority of an editor-placed ADD plan (decisions 148, 289a).

    The registry resolves it only for an automatic job of a deployment whose configured
    ADD placement mode is ``editor_placed``; it binds the job's one durable plan bundle.
    It authorizes no box, footprint, proposal or editor seed: the editor places content.
    """

    __slots__ = (
        "_expires_monotonic",
        "_key",
        "actor_id",
        "config_sha256",
        "deadline_at",
        "edit_ids",
        "job_id",
        "plan_sha256",
        "policy_sha256",
        "region_ids",
    )

    job_id: str
    actor_id: str
    config_sha256: str
    policy_sha256: str
    plan_sha256: str
    edit_ids: frozenset[str]
    region_ids: frozenset[str]
    deadline_at: datetime
    _expires_monotonic: float
    _key: object

    def __init__(
        self,
        *,
        job_id: str,
        actor_id: str,
        config_sha256: str,
        policy_sha256: str,
        plan_sha256: str,
        edit_ids: frozenset[str],
        region_ids: frozenset[str],
        deadline_at: datetime,
        evaluated_at: datetime,
        _key: object = None,
    ) -> None:
        if _key is not _PLACEMENT_RESOLUTION_KEY:
            raise TypeError("placement authority requires registry resolution")
        if deadline_at <= evaluated_at:
            raise ValueError("placement authority has expired")
        values = locals()
        for name in self.__slots__:
            if name != "_expires_monotonic":
                object.__setattr__(self, name, values[name])
        object.__setattr__(
            self,
            "_expires_monotonic",
            time.monotonic() + (deadline_at - evaluated_at).total_seconds(),
        )

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("registry-resolved placement is immutable")

    def __reduce__(self) -> Any:
        raise TypeError("placement authority is not serializable")


def plan_sha256_of(plan: _PlanData) -> str:
    """Digest of a validated plan in the canonical encoding the authorities bind."""

    encoded = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def editor_placement_authorizes_plan(
    authority: object,
    plan: _PlanData,
    policy: CorrectionPolicy,
) -> bool:
    """Require the exact editor-placed authority, an all-ADD editor-placed plan and policy."""
    from image_correction.audit_plan import EditOperationKind, RegionKind
    from image_correction.support_assembly import policy_sha256

    if type(authority) is not RegistryResolvedEditorPlacement:
        return False
    if (
        getattr(authority, "_key", None) is not _PLACEMENT_RESOLUTION_KEY
        or time.monotonic() >= authority._expires_monotonic
        or policy_sha256(policy) != authority.policy_sha256
        or not plan.edits
        or not plan.regions
        or any(edit.operation is not EditOperationKind.ADD for edit in plan.edits)
        or any(region.kind is not RegionKind.EDITOR_PLACED for region in plan.regions)
        or frozenset(edit.id for edit in plan.edits) != authority.edit_ids
        or frozenset(region.id for region in plan.regions) != authority.region_ids
    ):
        return False
    return plan_sha256_of(plan) == authority.plan_sha256


def authority_authorizes_plan(
    authority: object,
    plan: _PlanData,
    policy: CorrectionPolicy,
) -> bool:
    """I1: either registry-resolved authority admits the exact plan."""

    return placement_authorizes_plan(authority, plan, policy) or (
        editor_placement_authorizes_plan(authority, plan, policy)
    )


def placement_authorizes_plan(
    authority: object,
    plan: _PlanData,
    policy: CorrectionPolicy,
) -> bool:
    """Require the exact immutable capability, full plan and unchanged policy."""
    from image_correction.audit_plan import EditOperationKind, RegionKind
    from image_correction.support_assembly import policy_sha256

    if type(authority) is not RegistryResolvedPlacement:
        return False
    if (
        getattr(authority, "_key", None) is not _PLACEMENT_RESOLUTION_KEY
        or time.monotonic() >= authority._expires_monotonic
        or policy.placement_approval != "review_required"
        or policy_sha256(policy) != authority.policy_sha256
        or not plan.edits
        or any(edit.operation is not EditOperationKind.ADD for edit in plan.edits)
        or frozenset(edit.id for edit in plan.edits) != authority.edit_ids
        or frozenset(region.id for region in plan.regions if region.kind is RegionKind.PLACEMENT)
        != authority.region_ids
    ):
        return False
    return plan_sha256_of(plan) == authority.plan_sha256
