"""Explicit Claude cloud configuration; no credentials or SDK imports."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Annotated, Any, ClassVar, Final, Literal, NamedTuple, Self, get_args
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.call_limits import (
    CALL_LIMIT_STORAGE_BOUND,
    CallLimit,
    CallLimitOrZero,
    admits,
    fits_within,
)
from image_correction.image_transfer import ImageTransferSettings
from image_correction.job_manifest import reject_constant, reject_duplicate_keys
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.sqlite_driver import SqlitePolicy
from image_correction.vlm_provider_ids import PRIMARY_VLM_ROUTE_TRIGGER, PROVIDER_CLAUDE

# Safety-bound: only named-edit profile validation can retain another arm's budget ceilings.
CLAUDE_NAMED_EDIT_PROFILE_CONTEXT: Final = object()

# Artifact-bound SDK identity verified before every dispatch.
CLAUDE_SDK_VERSION = "1.12.1"
CLAUDE_RUNTIME_REVISION = "anthropic-1.12.1"
# Protocol-bound canonical provider lineage, shared by every Claude role/model.
CLAUDE_PROVIDER_ID = PROVIDER_CLAUDE
# Evaluation roles (decision 189): lifetime budgets bound into the ledger budget hash.
# ``reader`` is the independent language reader of a cloud provider (decision 589): its own role,
# so its calls are a window of their own and never share the audit's.
ClaudeRole = Literal["planner", "audit", "verification", "reader"]
CLAUDE_ROLES: tuple[ClaudeRole, ...] = ("planner", "audit", "verification", "reader")
# Escalation (decision 236). The admitted models are the profile's ``claude.approved_model_ids``
# (decision 316(3)), each with a USD price row. Every call count, error stop and the rolling
# window length are the user's configured values (decisions 312c, 314(1), R-254), not source
# constants: the budget and ledger fields below have no default and no upper bound; the USD
# guard is the spend cap.
# Storage-bound: the failure-rate window sizes are bound as SQLite integer parameters, so the
# upper limit is the signed 64-bit range, not a policy ceiling (decision 315).
CLAUDE_ESCALATION_STORAGE_BOUND = CALL_LIMIT_STORAGE_BOUND
# ``count`` is the primary Claude count route (R-256, decision 316(3)): one labelled reading
# per COUNT row, never a fallback of a local call. Decision 1011 retired the decision-236 fallback
# roles (prompt enhancement, verification, concept card, merged VLM, audit): the two profile
# switches left are the grants of the two primary routes.
ClaudeEscalationRole = Literal["count", "merged_vlm_primary"]
CLAUDE_ESCALATION_ROLES: tuple[ClaudeEscalationRole, ...] = ("count", "merged_vlm_primary")
# Roles the ledger may record for an escalation call. The list keeps the retired fallback names
# (``prompt_enhancement``, ``verification``, ``concept_card``, ``merged_vlm``) only so a ledger
# file written before decision 1011 still reads; ``ClaudeEscalationSettings.allows`` admits none.
ClaudeCallRole = Literal[
    "planner",
    "audit",
    "verification",
    "prompt_enhancement",
    "count",
    "concept_card",
    "merged_vlm",
    "merged_vlm_primary",
    "verification_primary",
    "concept_select_primary",
    "edit_concept_select",
    "reference_judge",
    "reference_verify_primary",
    "model_memory_confirm",
    "sam_concept",
    "reader",
    "prompt_enhancement_primary",
    "mark_inventory",
]
# Every role a Claude call can carry; ``claude.role_inference`` has exactly one row per entry
# (decision 540), so a role added here is refused in every profile until its row is written. Only
# the opt-in rows (``mark_inventory`` and the two edit planning roles) may be absent, and then the
# role cannot be granted.
CLAUDE_CALL_ROLES: tuple[ClaudeCallRole, ...] = get_args(ClaudeCallRole)
CLAUDE_ESCALATION_CALL_ROLES: tuple[ClaudeCallRole, ...] = (
    "planner",
    "prompt_enhancement",
    "verification",
    "count",
    "concept_card",
    "merged_vlm",
    "merged_vlm_primary",
    "verification_primary",
    "concept_select_primary",
    "edit_concept_select",
    "reference_judge",
    "reference_verify_primary",
    "model_memory_confirm",
    "sam_concept",
    "prompt_enhancement_primary",
    "reader",
    "mark_inventory",
)
ClaudeResponseFormatMode = Literal["json_schema", "prompt_only"]
CLAUDE_RESPONSE_FORMAT_MODES: tuple[ClaudeResponseFormatMode, ...] = get_args(
    ClaudeResponseFormatMode
)
# The ledger's label vocabulary. ``per_request`` and ``failure_rate_window`` are the retired
# decision-236 fallback labels (decision 1011): they stay only so a ledger written before still
# reads; ``escalation_label_admitted`` admits neither for any role.
ClaudeEscalationTrigger = Literal[
    "per_request",
    "failure_rate_window",
    "primary_count_route",
    "primary_vlm_route",
    "named_sam_concept",
    "named_primary_route",
]
CLAUDE_ESCALATION_TRIGGERS: tuple[ClaudeEscalationTrigger, ...] = (
    "per_request",
    "failure_rate_window",
    "primary_count_route",
    "primary_vlm_route",
    "named_sam_concept",
    "named_primary_route",
)
# Safety-bound pairing (decision 316(3), CR6): the count role is admitted only under the
# primary-count-route label, and that label only for the count role, so a count reading can
# never be spent as, or mistaken for, a fallback escalation. Decision 412 adds the same pairing
# for the primary Haiku VLM arm: the role ``merged_vlm_primary`` only under ``primary_vlm_route``
# and that label only for it, so an arm call is never spent as, or mistaken for, a fallback.
CLAUDE_COUNT_ROLE: Final = "count"
CLAUDE_COUNT_TRIGGER: Final = "primary_count_route"
CLAUDE_PRIMARY_VLM_ROLE: Final = "merged_vlm_primary"
CLAUDE_PRIMARY_VLM_TRIGGER: Final = PRIMARY_VLM_ROUTE_TRIGGER
# R3-GEN-VERIFIER-SELECT: the arm's generation verification calls. An internal ledger role, not a
# profile switch: it is enabled exactly when the arm switch (``merged_vlm_primary``) is on, and it
# takes the arm's label and window, so every arm call (merged or verification) is counted once.
CLAUDE_PRIMARY_VERIFY_ROLE: Final = "verification_primary"
# R3-ROUTE-A-W2 (decisions 439, 440): the experimental route-A concept pick. Like the verification
# role it has no profile switch of its own (the arm switch enables it) and takes the arm's label
# and window; the generation profile's ``concept_selection`` block decides whether it is ever used.
CLAUDE_CONCEPT_SELECT_ROLE: Final = "concept_select_primary"
CLAUDE_EDIT_CONCEPT_SELECT_ROLE: Final = "edit_concept_select"
CLAUDE_REFERENCE_JUDGE_ROLE: Final = "reference_judge"
CLAUDE_EDIT_PLANNING_ROLES: Final[tuple[ClaudeCallRole, ...]] = (
    CLAUDE_EDIT_CONCEPT_SELECT_ROLE,
    CLAUDE_REFERENCE_JUDGE_ROLE,
)
# R3-REFVERIFY-B (decisions 454, 457, 477): the reference verifier's Claude calls. Its own role, so
# the arm verifier's ``ledger_calls`` (role ``verification_primary``) never counts them and the
# client does not treat the images as spatial evidence (an EXIF-rotated reference is transposed).
CLAUDE_REFERENCE_VERIFY_ROLE: Final = "reference_verify_primary"
# T-E2f (decisions 347, 352, 514): the optional model-memory confirmation of a no-record identity.
# Its own role, so no other role's ledger count includes it, and a window grants it by name; the
# legacy windows (412, 429, 439, 451) never granted it.
CLAUDE_MODEL_MEMORY_ROLE: Final = "model_memory_confirm"
# T-VLM-GAPS-1B (decision 555): the sam count route's English-concept call. Its own role, so the
# count route's reading calls (role ``count``) and the concept translations are never mixed in one
# ledger count; a window grants it by name and the legacy windows never did.
CLAUDE_SAM_CONCEPT_ROLE: Final = "sam_concept"
CLAUDE_NAMED_SAM_CONCEPT_TRIGGER: Final = "named_sam_concept"
# Decision 1214: the non-text source-mark inventory of an edit. Its own role, so its two calls per
# edit are never mixed with the arm verifier's; a window grants it by name.
CLAUDE_MARK_INVENTORY_ROLE: Final = "mark_inventory"
# Decision 755: the primary Claude rewrite. Its own role (never the decision-236 fallback role
# ``prompt_enhancement``), booked only in a named window through ``named_primary_roles``, with no
# trigger, no local fallback and no recheck; a failure is the plain prompt (decision 186).
CLAUDE_PRIMARY_REWRITE_ROLE: Final = "prompt_enhancement_primary"
CLAUDE_NAMED_PRIMARY_TRIGGER: Final = "named_primary_route"
# Safety-bound (decisions 755, C5): the only roles a named primary grant may list. The model-memory
# role is never among them (its verdict lifts a cap).
ClaudeNamedPrimaryRole = Literal[
    "prompt_enhancement_primary", "reference_verify_primary", "concept_select_primary"
]
CLAUDE_NAMED_PRIMARY_ROLES: tuple[ClaudeNamedPrimaryRole, ...] = get_args(ClaudeNamedPrimaryRole)
CLAUDE_ARM_ROLES: Final = (
    CLAUDE_PRIMARY_VLM_ROLE,
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_CONCEPT_SELECT_ROLE,
    *CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_REFERENCE_VERIFY_ROLE,
    CLAUDE_MODEL_MEMORY_ROLE,
    CLAUDE_SAM_CONCEPT_ROLE,
    CLAUDE_MARK_INVENTORY_ROLE,
)
CLAUDE_STANDALONE_ARM_ROLES: Final = ("planner", "reader")


# Decisions 315, 457: the call limit of the primary Haiku VLM arm window is the profile's
# ``max_window_calls`` (an integer or an explicit ``null`` for no limit), not a source table. The
# ledger keys one window on ``authorizing_decision``, counts every call of it whatever the limit,
# and records the limit in force with each call (``claude_call_limits``) and every change to an
# open window (``claude_arm_window_limits``). Which user decision granted which number is in
# tasks/DECISIONS_INDEX.md (412, 423, 429, 439, 451); the committed overlays keep those numbers.
# Which arm roles may book a window is the profile's ``primary_vlm_arm.granted_roles`` (a spend
# authorization the administrator writes down; the ledger refuses a role the window does not grant).
ClaudeArmRole = Literal[
    "merged_vlm_primary",
    "verification_primary",
    "concept_select_primary",
    "edit_concept_select",
    "reference_judge",
    "reference_verify_primary",
    "model_memory_confirm",
    "sam_concept",
    "mark_inventory",
    "planner",
    "reader",
]
# Protocol-bound shapes: a window label and the manifest digest it is bound to.
CLAUDE_ARM_ID = re.compile(r"[a-z0-9_-]{3,64}")
CLAUDE_ARM_DECISION = re.compile(r"[0-9]{1,6}")
CLAUDE_MODEL_ID = re.compile(r"claude-[a-z0-9.-]{3,64}")
# Artifact-bound (decisions 529, 530): the committed overlays of windows 412, 429, 439 and 451 are
# byte-pinned and carry no ``granted_roles`` key, so these four decisions resolve to the grants
# they had before the grant became a profile value. The table is the data file
# ``legacy_arm_grants.json`` beside this module, read at import and refused unless its bytes match
# ``LEGACY_ARM_GRANTS_SHA256``; no window gets a grant from source, and a missing, unreadable or
# altered file stops the import instead of leaving an empty table. No other decision has a
# default; a new window lists its roles in its profile and never edits the file.
LEGACY_ARM_GRANTS_FILE: Final = "legacy_arm_grants.json"
LEGACY_ARM_GRANTS_SCHEMA: Final = "r3-legacy-arm-grants-v1"
LEGACY_ARM_GRANTS_SHA256: Final = "35e10695b591950639bf8093e5b82264945bb6a6e0afabf6a45d31db8571bc61"
# Parser-bound: the committed file is well under 1 KiB; a larger one is not that file.
LEGACY_ARM_GRANTS_MAX_BYTES: Final = 4096


class LegacyArmGrantsError(ValueError):
    """The legacy-grants data file is missing, unreadable, altered or malformed."""


class StandaloneArmBinding(NamedTuple):
    arm_id: str
    limits_sha256: str
    manifest_sha256: str
    model_id: str


def _parse_arm_grant_artifact(
    data: bytes, *, pinned_sha256: str
) -> tuple[dict[str, tuple[ClaudeArmRole, ...]], dict[str, StandaloneArmBinding]]:
    """The decision-to-roles table of the pinned data file's bytes, or a refusal.

    The digest is checked before the bytes are parsed. The schema is closed: exactly the keys
    ``schema`` and ``grants``, each decision a ``CLAUDE_ARM_DECISION`` shape, each value a
    non-empty list of distinct ``ClaudeArmRole`` names (the file's order is kept).
    """

    if len(data) > LEGACY_ARM_GRANTS_MAX_BYTES:
        raise LegacyArmGrantsError("the legacy arm grants file is too large")
    if hashlib.sha256(data).hexdigest() != pinned_sha256:
        raise LegacyArmGrantsError("the legacy arm grants file does not match its pinned digest")
    try:
        document = loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        raise LegacyArmGrantsError("the legacy arm grants file is not valid JSON") from None
    if (
        not isinstance(document, dict)
        or set(document) - {"standalone"} != {"schema", "grants"}
        or document["schema"] != LEGACY_ARM_GRANTS_SCHEMA
        or not isinstance(document["grants"], dict)
        or not document["grants"]
    ):
        raise LegacyArmGrantsError("the legacy arm grants file has the wrong schema")
    allowed = frozenset(CLAUDE_ARM_ROLES)
    table: dict[str, tuple[ClaudeArmRole, ...]] = {}
    for decision, roles in document["grants"].items():
        if (
            not CLAUDE_ARM_DECISION.fullmatch(decision)
            or not isinstance(roles, list)
            or not roles
            or any(not isinstance(role, str) or role not in allowed for role in roles)
            or len(set(roles)) != len(roles)
        ):
            raise LegacyArmGrantsError("the legacy arm grants file has a malformed entry")
        table[decision] = tuple(roles)
    raw_bindings = document.get("standalone", {})
    if not isinstance(raw_bindings, dict):
        raise LegacyArmGrantsError("the standalone arm bindings must be a mapping")
    bindings = {}
    for decision, binding in raw_bindings.items():
        if (
            decision not in table
            or not isinstance(binding, dict)
            or set(binding) != set(StandaloneArmBinding._fields)
            or any(not isinstance(value, str) for value in binding.values())
            or not CLAUDE_ARM_ID.fullmatch(binding["arm_id"])
            or not re.fullmatch(r"[0-9a-f]{64}", binding["limits_sha256"])
            or not re.fullmatch(r"[0-9a-f]{64}", binding["manifest_sha256"])
            or not CLAUDE_MODEL_ID.fullmatch(binding["model_id"])
        ):
            raise LegacyArmGrantsError("the standalone arm binding is malformed")
        bindings[decision] = StandaloneArmBinding(**binding)
    return table, bindings


def parse_legacy_arm_grants(
    data: bytes, *, pinned_sha256: str
) -> dict[str, tuple[ClaudeArmRole, ...]]:
    return _parse_arm_grant_artifact(data, pinned_sha256=pinned_sha256)[0]


def _read_arm_grant_artifact(
    path: Path | None = None, *, pinned_sha256: str = LEGACY_ARM_GRANTS_SHA256
) -> tuple[dict[str, tuple[ClaudeArmRole, ...]], dict[str, StandaloneArmBinding]]:
    """Read and verify the data file (the file beside this module unless ``path`` is given)."""

    source = Path(__file__).with_name(LEGACY_ARM_GRANTS_FILE) if path is None else path
    try:
        data = source.read_bytes()
    except OSError:
        raise LegacyArmGrantsError("the legacy arm grants file cannot be read") from None
    return _parse_arm_grant_artifact(data, pinned_sha256=pinned_sha256)


def read_legacy_arm_grants(
    path: Path | None = None, *, pinned_sha256: str = LEGACY_ARM_GRANTS_SHA256
) -> dict[str, tuple[ClaudeArmRole, ...]]:
    return _read_arm_grant_artifact(path, pinned_sha256=pinned_sha256)[0]


_legacy_grants, _standalone_bindings = _read_arm_grant_artifact()
LEGACY_ARM_GRANTS: Final = MappingProxyType(_legacy_grants)
STANDALONE_ARM_BINDINGS: Final = MappingProxyType(_standalone_bindings)


def escalation_label_admitted(role: str, trigger: str) -> bool:
    """Whether ``trigger`` may label an escalation call of ``role`` (the CR6 pairings).

    A closed table: the count role takes its own label and the three arm roles the arm's label,
    none any other; every other role takes only the two decision-236 fallback labels.
    """

    if role not in CLAUDE_ESCALATION_CALL_ROLES or trigger not in CLAUDE_ESCALATION_TRIGGERS:
        return False
    if role == CLAUDE_COUNT_ROLE:
        return trigger == CLAUDE_COUNT_TRIGGER
    if trigger == CLAUDE_NAMED_SAM_CONCEPT_TRIGGER:
        return role == CLAUDE_SAM_CONCEPT_ROLE
    # Named primary calls carry the shared named grant. Dual-route roles also use the arm label.
    if trigger == CLAUDE_NAMED_PRIMARY_TRIGGER:
        return role in CLAUDE_NAMED_PRIMARY_ROLES
    if role == CLAUDE_PRIMARY_REWRITE_ROLE:
        return False
    if trigger == CLAUDE_PRIMARY_VLM_TRIGGER and role in CLAUDE_STANDALONE_ARM_ROLES:
        return True
    if role == "reader":
        return False
    if role in CLAUDE_ARM_ROLES:
        return trigger == CLAUDE_PRIMARY_VLM_TRIGGER
    # Decision 1011: the decision-236 fallback labels are ledger vocabulary only; no role takes one.
    return False


# Protocol-bound shapes: a calendar month key and a Claude model id.
CLAUDE_USD_MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")


class ClaudeConfigModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )

    # Settings that may be absent because one opt-in role needs them (the block says when).
    role_only_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        required = set(cls.model_fields) - cls.role_only_fields
        if isinstance(value, Mapping) and required.difference(value):
            raise ValueError("Claude profile must declare every setting explicitly")
        return value


class ClaudeRoleSwitch(ClaudeConfigModel):
    enabled: StrictBool


class ClaudePlannerPrimarySwitch(ClaudeRoleSwitch):
    # Repair calls of a primary planner (0 = none, 1 = one). Each is a normal planner
    # call under the lifetime role and global budgets, never an escalation. Capability-bound:
    # the provider implements at most one repair.
    repair_attempts: Annotated[StrictInt, Field(ge=0, le=1)]
    # Further identical normal calls one planning request may make after its first reply was
    # unusable (no plan) and the repair was skipped, failed or not due (Q114 option A). Each is a
    # planner call under the same job, window and lifetime budgets as the first; none repairs a
    # negative row or switches provider. 0 = never. The profile's planner chain sum against
    # ``requirement_planner.max_attempts`` (itself bounded by the evidence sequence) caps it.
    max_fresh_attempts_after_unusable_reply: Annotated[StrictInt, Field(ge=0)]
    # Decision 1083: further identical normal calls after a call the provider's safety filter
    # refused, counted apart from the key above and under the same budgets and chain cap. A request
    # that still has no plan then stops with ``planner_safety_blocked``. 0 = it stops at once.
    max_fresh_attempts_after_safety_block: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def repair_needs_enabled_role(self) -> Self:
        if self.repair_attempts and not self.enabled:
            raise ValueError("Claude planner repair needs the primary planner role enabled")
        if self.fresh_attempts and not self.enabled:
            raise ValueError("Claude planner fresh attempts need the primary planner role enabled")
        return self

    @property
    def fresh_attempts(self) -> int:
        """Fresh calls one request may spend, whichever outcome each of them follows."""

        return (
            self.max_fresh_attempts_after_unusable_reply
            + self.max_fresh_attempts_after_safety_block
        )

    @property
    def calls_per_job(self) -> int:
        """Planner calls one request may spend: the first, its repair and its fresh calls."""

        return 1 + self.repair_attempts + self.fresh_attempts


class ClaudeRoleSettings(ClaudeConfigModel):
    # Decision 1011: the planner role is bound to one backend; there is no fallback position, so
    # the switch is the Claude grant of a planner bound to a ``claude`` backend.
    planner_primary: ClaudePlannerPrimarySwitch
    audit: ClaudeRoleSwitch
    verification: ClaudeRoleSwitch
    # The cloud reader of ``language_fields`` (decision 589): on exactly when a configured reader
    # names ``claude``; independent of the audit provider.
    reader: ClaudeRoleSwitch

    def allows(self, role: ClaudeRole) -> bool:
        if role == "planner":
            return self.planner_primary.enabled
        if role not in CLAUDE_ROLES:
            raise ValueError("unknown Claude role")
        return bool(getattr(self, role).enabled)


class ClaudeRoleLimits(ClaudeConfigModel):
    # Lifetime evaluation calls per role; ``null`` is no limit (decisions 315, 457).
    # ``0`` admits nothing; an enabled role never has it. In a named window every ceiling is finite
    # (decision 658) and profiles that share the window declare the same values, a role that is off
    # included (the budget hash binds them). Outside a named window a role that is off may keep
    # any ceiling, ``null`` included.
    planner: CallLimitOrZero
    audit: CallLimitOrZero
    verification: CallLimitOrZero
    # The reader's own window (decision 589). ``0`` is the documented "no reader window" value
    # and only that: ``claude.roles.reader`` is on exactly when this is not ``0``. A window of
    # ``0`` stays out of the ledger budget hash, so a ledger opened before the reader existed
    # keeps its hash; a non-zero window is a new hash and needs a fresh ledger path.
    reader: CallLimitOrZero


class ClaudeNamedEscalationRoleLimits(ClaudeConfigModel):
    """Weighted lifetime grants for the escalation roles of a shared named window.

    Decision 755 (C2, C6): the three named primary ceilings and ``role_ceilings_partition`` are
    required in every profile (``0``/``false`` where unused); a ``0`` ceiling and a ``false``
    partition stay out of every hashed dump (``named_limits_dump``), so each window declared before
    them keeps its budget hash and its decision-687 raise digests. With ``role_ceilings_partition``
    the sum of all role ceilings must fit the window total; without it each ceiling must fit alone.
    """

    merged_vlm: StrictInt = Field(ge=0)
    sam_concept: StrictInt = Field(ge=0)
    prompt_enhancement_primary: StrictInt = Field(ge=0)
    reference_verify_primary: StrictInt = Field(ge=0)
    # Required like its siblings (decisions 315, 755 C2): ``0`` stays out of every hashed dump, so
    # declaring it leaves each window's budget hash unchanged. A grant needs a positive ceiling.
    concept_select_primary: StrictInt = Field(ge=0)
    role_ceilings_partition: StrictBool

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("Claude profile must declare every setting explicitly")
        return value

    def ceiling(self, role: str) -> int | None:
        # Unknown roles have no ceiling. The ledger refuses them in a named window.
        if role == "merged_vlm":
            return self.merged_vlm
        if role == CLAUDE_SAM_CONCEPT_ROLE:
            return self.sam_concept
        if role == CLAUDE_PRIMARY_REWRITE_ROLE:
            return self.prompt_enhancement_primary
        if role == CLAUDE_REFERENCE_VERIFY_ROLE:
            return self.reference_verify_primary
        if role == CLAUDE_CONCEPT_SELECT_ROLE:
            return self.concept_select_primary
        return None

    def ceilings(self) -> dict[str, int]:
        return {
            "merged_vlm": self.merged_vlm,
            CLAUDE_SAM_CONCEPT_ROLE: self.sam_concept,
            CLAUDE_PRIMARY_REWRITE_ROLE: self.prompt_enhancement_primary,
            CLAUDE_REFERENCE_VERIFY_ROLE: self.reference_verify_primary,
            CLAUDE_CONCEPT_SELECT_ROLE: self.concept_select_primary,
        }


# Decision 755 (C2): fields added after windows were hashed; their unused value is stripped.
_NAMED_LIMITS_ADDED_CEILINGS: Final = (
    CLAUDE_PRIMARY_REWRITE_ROLE,
    CLAUDE_REFERENCE_VERIFY_ROLE,
    CLAUDE_CONCEPT_SELECT_ROLE,
)


def named_limits_dump(
    limits: ClaudeNamedEscalationRoleLimits, *, ceilings_only: bool = False
) -> dict[str, object]:
    """The hashed form of named limits: unused added fields stripped (decision 755, C2).

    ``ceilings_only`` drops the partition flag whatever its value (a raise record maps roles to
    integer ceilings only); otherwise a ``true`` partition is part of the window identity.
    """

    value: dict[str, object] = limits.model_dump()
    for role in _NAMED_LIMITS_ADDED_CEILINGS:
        if value[role] == 0:
            del value[role]
    if ceilings_only or value["role_ceilings_partition"] is False:
        del value["role_ceilings_partition"]
    return value


class ClaudePredecessorWindow(ClaudeConfigModel):
    """Decision 755 (C1): the closed window a new named window continues.

    The new window loads only when the predecessor ledger carries a ``closed`` record with this
    budget hash and spend (checked when the ledger opens), and ``spent_at_close`` plus the new
    window's total fits ``combined_ceiling``, so old and new windows together never exceed it.
    """

    window: StrictStr
    ledger_path: StrictStr = Field(min_length=1)
    budget_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    spent_at_close: StrictInt = Field(ge=0)
    combined_ceiling: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def shapes(self) -> Self:
        _under(self.ledger_path, "runs")
        if (
            not CLAUDE_ARM_ID.fullmatch(self.window)
            or PurePosixPath(normalized_ledger_path(self.ledger_path)).stem != self.window
        ):
            raise ValueError("claude.ledger.predecessor_window.window must name its ledger file")
        return self


class ClaudeRoleCeilingBase(ClaudeConfigModel):
    """The ceilings a named window's stored budget hash was computed with (its identity)."""

    role_limits: ClaudeRoleLimits
    named_escalation_role_limits: ClaudeNamedEscalationRoleLimits


class ClaudeRoleCeilingRaise(ClaudeConfigModel):
    """Decision 687: one link of the chain that raises role ceilings inside a named window.

    The profile's ``role_limits`` and ``named_escalation_role_limits`` hold the raised absolute
    values; ``base`` holds the identity ceilings, so the window keeps its stored budget hash
    (``window_budget_sha256``) while the ledger's appended chain proves the ceilings in force.
    The record is hash-bound and chained (``previous_raise_sha256``), not signed: it lives and is
    checked inside one project root, and an operator applies it explicitly.
    """

    authorizing_decision: StrictStr
    window_budget_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    base: ClaudeRoleCeilingBase
    previous_raise_sha256: StrictStr | None = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("authorizing_decision")
    @classmethod
    def decision_number(cls, value: str) -> str:
        # ``[0-9]`` is ASCII only, so a full-width or other script digit never names a decision.
        if not CLAUDE_ARM_DECISION.fullmatch(value):
            raise ValueError(
                "claude.ledger.role_ceiling_raise.authorizing_decision is not a decision number"
            )
        return value


class ClaudeWindowShare(ClaudeConfigModel):
    """Decision 1088: a labelled, capped part of a named window for one profile's calls.

    The ledger tags every reservation made through the profile with ``share_id`` and refuses the
    call that would pass ``max_calls``; the window's own limits still apply to it. The share only
    narrows what the profile may spend, so it is outside the budget hash and the profile opens the
    window it shares.
    """

    share_id: StrictStr
    # Bounded above by the window total (``ClaudeLedgerSettings.limits_fit``).
    max_calls: StrictInt = Field(ge=1)

    @field_validator("share_id")
    @classmethod
    def label(cls, value: str) -> str:
        if not CLAUDE_ARM_ID.fullmatch(value):
            raise ValueError("claude.ledger.window_share.share_id is not a valid share id")
        return value


# Protocol-bound: the ledger fields a window budget hash never covers (connection policy, the
# rolling period, the migration pointer, the decision-687 raise record and the decision-1088 share,
# which only narrows the profile that declares it).
_WINDOW_HASH_EXCLUDED: Final = frozenset(
    {
        "path",
        "escalation_window_seconds",
        "busy_timeout_ms",
        "sqlite_driver",
        "sqlite_minimum_version",
        "sqlite_accepted_risk",
        "budget_binding_migration_from_sha256",
        "role_ceiling_raise",
        "window_share",
    }
)
# Protocol-bound domain tag of a decision-687 raise digest.
CLAUDE_CEILING_RAISE_SCHEMA: Final = "claude-role-ceiling-raise/1"


def claude_window_identity_sha256(settings: ClaudeLedgerSettings) -> str:
    """The window budget hash; under a declared raise it is computed with the base ceilings."""

    value = settings.model_dump(exclude=set(_WINDOW_HASH_EXCLUDED))
    ceiling_raise = settings.role_ceiling_raise
    named = (
        settings.named_escalation_role_limits
        if ceiling_raise is None
        else ceiling_raise.base.named_escalation_role_limits
    )
    if ceiling_raise is not None:
        value["role_limits"] = ceiling_raise.base.role_limits.model_dump()
    if named is not None:
        value["named_escalation_role_limits"] = named_limits_dump(named)
    if value["role_limits"]["reader"] == 0:
        del value["role_limits"]["reader"]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def claude_ledger_ceilings(settings: ClaudeLedgerSettings) -> dict[str, dict[str, int | None]]:
    """The role ceilings in force, as the exact mapping a raise record stores."""

    named = settings.named_escalation_role_limits
    return {
        "role_limits": settings.role_limits.model_dump(),
        "named_escalation_role_limits": (
            {} if named is None else named_limits_dump(named, ceilings_only=True)
        ),
    }


def claude_ceiling_raise_digest(
    *,
    window_budget_sha256: str,
    previous_raise_sha256: str | None,
    authorizing_decision: str,
    ceilings: Mapping[str, Mapping[str, int | None]],
) -> str:
    record = {
        "schema": CLAUDE_CEILING_RAISE_SCHEMA,
        "window_budget_sha256": window_budget_sha256,
        "previous_raise_sha256": previous_raise_sha256,
        "authorizing_decision": authorizing_decision,
        "ceilings": {key: dict(value) for key, value in ceilings.items()},
    }
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def claude_ceiling_raise_sha256(settings: ClaudeLedgerSettings) -> str | None:
    """The digest of the profile's declared raise (``None`` when it declares none)."""

    ceiling_raise = settings.role_ceiling_raise
    if ceiling_raise is None:
        return None
    return claude_ceiling_raise_digest(
        window_budget_sha256=ceiling_raise.window_budget_sha256,
        previous_raise_sha256=ceiling_raise.previous_raise_sha256,
        authorizing_decision=ceiling_raise.authorizing_decision,
        ceilings=claude_ledger_ceilings(settings),
    )


class ClaudeLedgerSettings(ClaudeConfigModel):
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: str
    sqlite_accepted_risk: str | None
    path: str = Field(min_length=1)
    busy_timeout_ms: StrictInt = Field(ge=1)
    # Lifetime evaluation calls in total; ``null`` is no limit, every call is still counted. The
    # lifetime limits are part of the ledger budget hash: a ledger refuses a changed value.
    max_successful_calls: CallLimit
    max_api_errors: StrictInt = Field(ge=1)
    role_limits: ClaudeRoleLimits
    # An explicit name binds the window (the store-transfer reader's grant and any other enabled
    # evaluation role, decision 658) to its ledger filename and budget hash.
    reader_window: StrictStr | None = Field(default=None, exclude_if=lambda value: value is None)
    named_escalation_role_limits: ClaudeNamedEscalationRoleLimits | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    budget_binding_migration_from_sha256: StrictStr | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda value: value is None
    )
    # Decision 687: a declared in-place raise of this named window's role ceilings (outside the
    # budget hash; the ledger's appended chain must end in exactly this record).
    role_ceiling_raise: ClaudeRoleCeilingRaise | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 755 (C1): the closed window this named window continues (inside the budget hash).
    predecessor_window: ClaudePredecessorWindow | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1088: the capped share this profile's calls are counted in (outside the budget
    # hash); absent means the profile has no share and its rows carry no share id.
    window_share: ClaudeWindowShare | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Length of the rolling "per day" escalation window (seconds); operational, so it is not
    # part of the ledger budget hash and an existing ledger keeps opening. The cutoff is the float
    # ``now - window`` compared with the REAL ``reserved_at`` column; the protocol-bound upper
    # bound keeps that float finite, not a policy ceiling.
    escalation_window_seconds: StrictInt = Field(ge=1, le=2**62)

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping):
            optional = {
                "reader_window",
                "named_escalation_role_limits",
                "budget_binding_migration_from_sha256",
                "role_ceiling_raise",
                "predecessor_window",
                "window_share",
            }
            if (set(cls.model_fields) - optional) - set(value):
                raise ValueError("Claude profile must declare every setting explicitly")
            if "role_ceiling_raise" in value and value["role_ceiling_raise"] is None:
                raise ValueError("claude.ledger.role_ceiling_raise must be a mapping")
            if "predecessor_window" in value and value["predecessor_window"] is None:
                raise ValueError("claude.ledger.predecessor_window must be a mapping")
            if "window_share" in value and value["window_share"] is None:
                raise ValueError("claude.ledger.window_share must be a mapping")
            if (
                "named_escalation_role_limits" in value
                and value["named_escalation_role_limits"] is None
            ):
                raise ValueError("claude.ledger.named_escalation_role_limits must be a mapping")
            if (
                "budget_binding_migration_from_sha256" in value
                and value["budget_binding_migration_from_sha256"] is None
            ):
                raise ValueError("claude.ledger.budget_binding_migration_from_sha256 must be a SHA")
        return value

    @model_validator(mode="after")
    def limits_fit(self) -> Self:
        self.sqlite_policy()
        if any(
            not fits_within(getattr(self.role_limits, role), self.max_successful_calls)
            for role in CLAUDE_ROLES
        ):
            raise ValueError("Claude role limits must fit the global ceiling")
        _under(self.path, "runs")
        if self.reader_window is not None:
            if (
                not CLAUDE_ARM_ID.fullmatch(self.reader_window)
                or PurePosixPath(normalized_ledger_path(self.path)).stem != self.reader_window
            ):
                raise ValueError("claude.ledger.reader_window must name its ledger file")
            if self.role_limits.reader is None or self.role_limits.reader == 0:
                raise ValueError("claude.ledger.reader_window requires a finite reader ceiling")
        limits = self.named_escalation_role_limits
        if limits is not None and (
            self.reader_window is None
            or self.max_successful_calls is None
            or any(
                not fits_within(ceiling, self.max_successful_calls)
                for ceiling in limits.ceilings().values()
            )
        ):
            raise ValueError(
                "claude.ledger.named_escalation_role_limits need a finite named window total "
                "that holds each role ceiling"
            )
        if limits is not None and limits.role_ceilings_partition:
            # Decision 755 (C6): the ceilings partition the total; ``None`` cannot be summed.
            evaluation = [getattr(self.role_limits, role) for role in CLAUDE_ROLES]
            if any(value is None for value in evaluation) or self.max_successful_calls is None:
                raise ValueError("a partitioned Claude window needs finite role ceilings")
            total = sum(value for value in evaluation if value is not None)
            if total + sum(limits.ceilings().values()) > self.max_successful_calls:
                raise ValueError(
                    "claude.ledger role ceilings must sum to at most max_successful_calls when "
                    "role_ceilings_partition is true"
                )
        self._check_predecessor()
        # A share is part of a named window with a finite total (``limits`` implies both).
        if self.window_share is not None and (
            limits is None
            or not fits_within(self.window_share.max_calls, self.max_successful_calls)
        ):
            raise ValueError(
                "claude.ledger.window_share needs a named window with "
                "named_escalation_role_limits whose max_successful_calls holds its max_calls"
            )
        if self.budget_binding_migration_from_sha256 is not None and limits is None:
            raise ValueError(
                "claude.ledger.budget_binding_migration_from_sha256 requires "
                "named_escalation_role_limits"
            )
        self._check_ceiling_raise()
        return self

    def _check_predecessor(self) -> None:
        """Decision 755 (C1): old plus new window never exceed the combined ceiling."""

        predecessor = self.predecessor_window
        if predecessor is None:
            return
        if (
            self.reader_window is None
            or self.named_escalation_role_limits is None
            or self.max_successful_calls is None
            or self.role_ceiling_raise is not None
            or predecessor.window == self.reader_window
            or normalized_ledger_path(predecessor.ledger_path) == normalized_ledger_path(self.path)
        ):
            raise ValueError(
                "claude.ledger.predecessor_window needs a new named window with finite named "
                "limits in another ledger file"
            )
        if predecessor.spent_at_close + self.max_successful_calls > predecessor.combined_ceiling:
            raise ValueError(
                "claude.ledger.predecessor_window.spent_at_close plus max_successful_calls "
                "exceeds combined_ceiling"
            )

    def _check_ceiling_raise(self) -> None:
        """Decision 687: a raise keeps the window's identity and only lifts finite ceilings."""

        ceiling_raise = self.role_ceiling_raise
        if ceiling_raise is None:
            return
        if (
            self.reader_window is None
            or self.named_escalation_role_limits is None
            or self.budget_binding_migration_from_sha256 is None
        ):
            raise ValueError(
                "claude.ledger.role_ceiling_raise needs a named window with its escalation role "
                "limits and budget binding migration source"
            )
        base: dict[str, dict[str, object]] = {
            "role_limits": ceiling_raise.base.role_limits.model_dump(),
            "named_escalation_role_limits": named_limits_dump(
                ceiling_raise.base.named_escalation_role_limits, ceilings_only=True
            ),
        }
        pairs: list[tuple[int, int]] = []
        finite = True
        for group, ceilings in claude_ledger_ceilings(self).items():
            for role, new in ceilings.items():
                # A stripped added ceiling (decision 755) was ``0`` in the base.
                old = base[group].get(role, 0)
                # ``StrictInt`` fields already refuse a bool; ``None`` (no limit) is refused here.
                if not isinstance(new, int) or not isinstance(old, int):
                    finite = False
                    continue
                pairs.append((new, old))
        # The total and the per-ceiling ``<= total`` rule are checked above; every ceiling of a
        # raise is a finite integer, none falls and at least one rises.
        if (
            not finite
            or any(new < old for new, old in pairs)
            or not any(new > old for new, old in pairs)
        ):
            raise ValueError(
                "claude.ledger.role_ceiling_raise must keep every ceiling finite and at least its "
                "base value, and raise at least one"
            )
        if claude_window_identity_sha256(self) != ceiling_raise.window_budget_sha256:
            raise ValueError(
                "claude.ledger.role_ceiling_raise.base does not reproduce the window budget hash"
            )

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )


# Decision 1011: the decision-236 fallback switches are retired. A role never falls back from one
# backend to another; ``count`` and ``merged_vlm_primary`` stay as the grants of the two primary
# routes a ``claude`` backend serves (count verification, the merged VLM step). The ledger's role
# and trigger vocabularies (``CLAUDE_ESCALATION_CALL_ROLES``, ``CLAUDE_ESCALATION_TRIGGERS``) keep
# the retired names only so an existing ledger file still reads; no profile switch admits them.
CLAUDE_RETIRED_ESCALATION_KEYS: Final = frozenset(
    {
        "triggers",
        "planner",
        "prompt_enhancement",
        "verification",
        "concept_card",
        "merged_vlm",
        "audit",
    }
)
CODE_FALLBACK_REFUSED: Final = "vlm_backend_fallback_refused"


def _refuse_retired_escalation_keys(value: object, where: str) -> None:
    if isinstance(value, Mapping):
        retired = sorted(CLAUDE_RETIRED_ESCALATION_KEYS.intersection(value))
        if retired:
            raise ValueError(
                f"{CODE_FALLBACK_REFUSED}: {where}.{', '.join(retired)} is retired (decision "
                "1011): a role runs on the one backend vlm_role_backends names and never falls "
                "back to Claude"
            )


class ClaudeEscalationRoles(ClaudeConfigModel):
    # The primary Claude count route (R-256); on exactly when count_verification uses claude.
    count: ClaudeRoleSwitch
    # Decision 412: the primary Haiku VLM arm of the merged step (no local call first); on exactly
    # when ``claude.escalation.primary_vlm_arm`` is declared.
    merged_vlm_primary: ClaudeRoleSwitch
    edit_concept_select: ClaudeRoleSwitch | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reference_judge: ClaudeRoleSwitch | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(
            value, CLAUDE_EDIT_PLANNING_ROLES
        ):
            raise ValueError("Claude profile must declare every setting explicitly")
        return value

    def grants_edit_planning(self, role: str) -> bool:
        if role not in CLAUDE_EDIT_PLANNING_ROLES:
            return False
        switch = getattr(self, role)
        return switch is not None and switch.enabled is True

    @model_validator(mode="before")
    @classmethod
    def no_retired_switch(cls, value: object) -> object:
        _refuse_retired_escalation_keys(value, "claude.escalation.roles")
        return value


def _usd_amount(value: object) -> float:
    """A finite, non-negative USD number; a bool, string or NaN is refused."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Claude USD amounts must be numbers")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("Claude USD amounts must be finite and not negative") from None
    if not math.isfinite(number) or number < 0:
        raise ValueError("Claude USD amounts must be finite and not negative")
    return number


class ClaudeUsdTier(ClaudeConfigModel):
    """USD per million tokens for one prompt-length tier (Anthropic pricing page)."""

    input: float
    cache_write_5m: float
    cache_write_1h: float
    cache_read: float
    output: float

    @field_validator(
        "input", "cache_write_5m", "cache_write_1h", "cache_read", "output", mode="before"
    )
    @classmethod
    def amount(cls, value: object) -> float:
        return _usd_amount(value)


class ClaudeUsdLongPromptTier(ClaudeUsdTier):
    # Prompts over this many tokens (input plus cache reads and writes) pay these prices.
    over_prompt_tokens: StrictInt = Field(ge=1)


class ClaudeUsdModelPrice(ClaudeConfigModel):
    standard: ClaudeUsdTier
    long_prompt: ClaudeUsdLongPromptTier | None
    # Multiplier when ``claude.inference_geo`` is ``us`` (documented 1.1x on Claude 4.6+).
    us_inference_multiplier: float

    @field_validator("us_inference_multiplier", mode="before")
    @classmethod
    def multiplier(cls, value: object) -> float:
        number = _usd_amount(value)
        if number < 1:
            raise ValueError("Claude US inference multiplier cannot be below 1")
        return number


class ClaudeUsdBudget(ClaudeConfigModel):
    """Monthly USD spend guard of every Claude call (decisions 297c, 301b, R-094)."""

    # IANA zone whose calendar fixes the month and day boundaries.
    time_zone: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$")
    # ``even_daily`` caps each day at an even share of the credit left; ``off`` keeps the hard cap.
    pacing: Literal["off", "even_daily"]
    # Calendar month ``YYYY-MM`` -> credit in USD, or an explicit ``null`` for no USD cap that
    # month (decisions 315, 457; spend is still counted); a month that is absent refuses every call.
    monthly_credit_usd: dict[str, float | None]
    # Model id -> price row; an enabled model without a row is a setup error.
    prices_usd_per_mtok: dict[str, ClaudeUsdModelPrice]

    @field_validator("monthly_credit_usd", mode="before")
    @classmethod
    def credit(cls, value: object) -> dict[str, float | None]:
        if not isinstance(value, Mapping):
            raise ValueError("Claude monthly credit must be a mapping")
        result: dict[str, float | None] = {}
        for month, amount in value.items():
            if not isinstance(month, str) or not CLAUDE_USD_MONTH.fullmatch(month):
                raise ValueError("Claude monthly credit keys must be YYYY-MM")
            result[month] = None if amount is None else _usd_amount(amount)
        return result

    @field_validator("prices_usd_per_mtok")
    @classmethod
    def price_model_ids(
        cls, value: dict[str, ClaudeUsdModelPrice]
    ) -> dict[str, ClaudeUsdModelPrice]:
        if any(not CLAUDE_MODEL_ID.fullmatch(model) for model in value):
            raise ValueError("Claude price table keys must be Claude model ids")
        return value


class ClaudeEscalationBudget(ClaudeConfigModel):
    # Every call cap is an integer or an explicit ``null`` (no limit; the ledger still counts
    # every call, decisions 315, 457). An absent key is refused.
    max_calls_per_job: CallLimit
    # The user's limit of escalation calls per API key in a rolling 24 h (decision 296a, 312c).
    # Hosts sharing one key split it, so their shares should sum to at most this value (an
    # operator rule, not enforced: the ledger of one host counts only its own rows; profiles name
    # the shares, decision 423 gives the 8 GB host the whole key for its run). USD is separate.
    max_calls_per_key_per_day: CallLimit
    # This host's share of the per-key ceiling.
    max_calls_per_day: CallLimit
    max_api_errors: StrictInt = Field(ge=1)
    usd: ClaudeUsdBudget

    def has_finite_call_caps(self) -> bool:
        return (
            self.max_calls_per_job is not None
            and self.max_calls_per_day is not None
            and self.max_calls_per_key_per_day is not None
        )

    @model_validator(mode="after")
    def job_fits_day(self) -> Self:
        # ``null`` is the largest limit: an unlimited share needs an unlimited key ceiling.
        if not fits_within(self.max_calls_per_day, self.max_calls_per_key_per_day):
            raise ValueError(
                "Claude escalation per-day share cannot exceed the per-key day ceiling"
            )
        if not fits_within(self.max_calls_per_job, self.max_calls_per_day):
            raise ValueError("Claude escalation per-job cap cannot exceed the per-day cap")
        return self


class ClaudePrimaryVlmArm(ClaudeConfigModel):
    """The window of the primary Haiku VLM arm (decision 412), all null while the arm is off.

    ``authorizing_decision`` names the user decision that granted the calls; the ledger keys the
    window on it, so a new ``arm_id`` never grants calls. ``max_window_calls`` is the call limit
    of the whole window (SDK retries are not counted, a strict repair is): an integer of at least
    one, or an explicit ``null`` for no limit once the arm is declared (decisions 315, 457); the
    ledger counts every call either way. ``job_manifest_path`` and its digest bind the
    pre-registered jobs and, from manifest schema v2, the limits in force: a job outside the
    manifest is refused before any call. ``granted_roles`` lists the arm roles that may book the
    window (the merged call, the generation verification, the route-A concept pick); the ledger
    refuses any other role, and the committed overlays of windows 412, 429, 439 and 451 (which
    cannot change) resolve to the grants they had (``LEGACY_ARM_GRANTS``).
    """

    authorizing_decision: StrictStr | None
    arm_id: StrictStr | None
    max_window_calls: CallLimit
    repair_attempts: StrictInt | None
    job_manifest_path: StrictStr | None
    job_manifest_sha256: StrictStr | None
    granted_roles: tuple[ClaudeArmRole, ...] | None

    @property
    def declared(self) -> bool:
        return self.authorizing_decision is not None

    @model_validator(mode="before")
    @classmethod
    def legacy_grants(cls, value: object) -> object:
        """Fill the grants of a byte-pinned legacy window that predates the ``granted_roles`` key.

        The four legacy decisions have fixed grants (their v1 manifests bind none): an absent or
        null ``granted_roles`` is filled, and a list that differs from the fixed grants is refused,
        so a profile cannot widen or narrow a window it cannot pin. Any other decision must write
        its own list.
        """

        if not isinstance(value, Mapping):
            return value
        decision = value.get("authorizing_decision")
        if not isinstance(decision, str) or decision not in LEGACY_ARM_GRANTS:
            return value
        fixed = LEGACY_ARM_GRANTS[decision]
        explicit = value.get("granted_roles")
        if explicit is None:
            return {**value, "granted_roles": fixed}
        # The same roles in any order are what a dump of a resolved profile holds, so they pass.
        if isinstance(explicit, (list, tuple)) and (
            sorted(map(str, explicit)) == sorted(fixed)
            or (
                decision in STANDALONE_ARM_BINDINGS
                and sorted(map(str, explicit)) == sorted((*fixed, *CLAUDE_STANDALONE_ARM_ROLES))
            )
        ):
            return value
        raise ValueError(
            f"claude.escalation.primary_vlm_arm.granted_roles of decision {decision} is fixed "
            "by its pre-registered window and cannot be set"
        )

    @property
    def standalone(self) -> bool:
        return self.grants("planner") and self.grants("reader")

    def grants(self, role: str) -> bool:
        """Whether the window's profile lets ``role`` book it."""

        return self.granted_roles is not None and role in self.granted_roles

    @property
    def legacy_window(self) -> bool:
        """Whether this is one of the byte-pinned windows of decisions 412, 429, 439 and 451."""

        return self.authorizing_decision in LEGACY_ARM_GRANTS

    def grants_explicitly(self, role: str) -> bool:
        """Whether the profile itself wrote the grant of ``role`` (decisions 526, 527).

        A byte-pinned legacy window (``LEGACY_ARM_GRANTS``) gets its list filled by the loader, so
        its grants say what was authorized then, never what a profile asks for now; the edit
        verifier is not among them. Any other decision lists its roles in the profile.
        """

        return self.grants(role) and not self.legacy_window

    @model_validator(mode="after")
    def all_or_none(self) -> Self:
        # ``max_window_calls`` is null in two cases: the arm is not declared (every field null) or
        # it is declared with no window limit. ``authorizing_decision`` tells them apart.
        others = (
            self.arm_id,
            self.repair_attempts,
            self.job_manifest_path,
            self.job_manifest_sha256,
            self.granted_roles,
        )
        if self.authorizing_decision is None:
            if self.max_window_calls is not None or any(value is not None for value in others):
                raise ValueError("claude.escalation.primary_vlm_arm declares every field or none")
            return self
        if any(value is None for value in others):
            raise ValueError("claude.escalation.primary_vlm_arm declares every field or none")
        assert self.arm_id is not None and self.repair_attempts is not None
        assert self.job_manifest_path is not None and self.job_manifest_sha256 is not None
        assert self.granted_roles is not None
        if any(self.grants(role) for role in CLAUDE_STANDALONE_ARM_ROLES):
            binding = STANDALONE_ARM_BINDINGS.get(self.authorizing_decision)
            if (
                not self.standalone
                or binding is None
                or binding.arm_id != self.arm_id
                or binding.manifest_sha256 != self.job_manifest_sha256
            ):
                raise ValueError("the standalone arm does not match its pinned window and manifest")
        if len(set(self.granted_roles)) != len(self.granted_roles) or not (
            CLAUDE_PRIMARY_VLM_ROLE in self.granted_roles
            or (self.granted_roles and set(self.granted_roles) <= set(CLAUDE_EDIT_PLANNING_ROLES))
        ):
            raise ValueError(
                "claude.escalation.primary_vlm_arm.granted_roles lists each role once and "
                "grants the merged role or only edit planning roles"
            )
        if not CLAUDE_ARM_DECISION.fullmatch(self.authorizing_decision):
            raise ValueError(
                "claude.escalation.primary_vlm_arm.authorizing_decision is not a decision number"
            )
        if not CLAUDE_ARM_ID.fullmatch(self.arm_id):
            raise ValueError("claude.escalation.primary_vlm_arm.arm_id is not a valid window id")
        if self.repair_attempts not in {0, 1}:
            raise ValueError("claude.escalation.primary_vlm_arm.repair_attempts is 0 or 1")
        _under(self.job_manifest_path, "configs")
        if not re.fullmatch(r"[0-9a-f]{64}", self.job_manifest_sha256):
            raise ValueError("claude.escalation.primary_vlm_arm.job_manifest_sha256 is invalid")
        return self


class ClaudeNamedSamConcept(ClaudeConfigModel):
    """Explicit job authorization for the text-only named-window SAM route."""

    authorizing_decision: StrictStr = Field(pattern=r"^[1-9][0-9]*$")
    job_manifest_path: StrictStr = Field(min_length=1)
    job_manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("job_manifest_path")
    @classmethod
    def project_manifest(cls, value: str) -> str:
        _under(value, "configs")
        return value


class ClaudeNamedEditCallDemand(ClaudeConfigModel):
    """The most calls of each role one edit through the generation pipeline may need.

    A quote for the confirmation of a paid edit, stated by the profile: an edit also audits, which
    ``RuntimeSettings.named_generation_call_demand`` (a generation job) does not count. It is never
    a grant; the ledger still admits every call. ``0`` is a role the edit does not call.
    """

    planner: StrictInt = Field(ge=0)
    audit: StrictInt = Field(ge=0)
    verification: StrictInt = Field(ge=0)
    reader: StrictInt = Field(ge=0)
    prompt_enhancement_primary: StrictInt = Field(ge=0)
    reference_verify_primary: StrictInt = Field(ge=0)
    concept_select_primary: StrictInt = Field(ge=0)

    def calls(self) -> dict[tuple[str, str], int]:
        """``(purpose, role) -> calls``, the key shape of the ledger's own spend."""

        return {
            ("evaluation", "planner"): self.planner,
            ("evaluation", "audit"): self.audit,
            ("evaluation", "verification"): self.verification,
            ("evaluation", "reader"): self.reader,
            ("escalation", CLAUDE_PRIMARY_REWRITE_ROLE): self.prompt_enhancement_primary,
            ("escalation", CLAUDE_REFERENCE_VERIFY_ROLE): self.reference_verify_primary,
            ("escalation", CLAUDE_CONCEPT_SELECT_ROLE): self.concept_select_primary,
        }


class ClaudeNamedPrimaryRoles(ClaudeConfigModel):
    """The named-window grant of the primary rewrite, reference verification and Route A.

    Booked in the named window (``claude.ledger.reader_window``) under the named primary label,
    beside the Claude planner and without ``merged_vlm_primary``; each granted role needs its own
    non-zero ceiling in ``named_escalation_role_limits`` and a job of the pinned manifest, or, with
    ``unregistered_prompts: admit_in_share``, room in the profile's window share.
    """

    authorizing_decision: StrictStr = Field(pattern=r"^[1-9][0-9]{0,5}$")
    granted_roles: tuple[ClaudeNamedPrimaryRole, ...] = Field(min_length=1)
    job_manifest_path: StrictStr = Field(min_length=1)
    job_manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    # Decision 755 (PM answers 1, 2): the rewrite's calls per job and its completion bound. Both
    # are required and non-null exactly when the rewrite role is granted (explicit null otherwise);
    # the bound may not exceed ``claude.max_output_tokens`` (checked by ``ClaudeSettings``).
    rewrite_max_calls_per_job: StrictInt | None = Field(ge=1)
    rewrite_max_output_tokens: StrictInt | None = Field(ge=1)
    concept_select_max_calls_per_job: StrictInt | None = Field(default=None, ge=1)
    # What to do with a prompt the pinned manifest does not list (decision 1087): refuse the job, or
    # admit it inside ``claude.ledger.window_share``. Required: never admitted by omission.
    unregistered_prompts: Literal["refuse", "admit_in_share"]
    # The quote of one edit; required with ``admit_in_share`` (the UI confirms each paid edit).
    edit_call_demand: ClaudeNamedEditCallDemand | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping):
            if set(cls.model_fields).difference(
                value, {"concept_select_max_calls_per_job", "edit_call_demand"}
            ):
                raise ValueError("Claude profile must declare every setting explicitly")
            if "edit_call_demand" in value and value["edit_call_demand"] is None:
                raise ValueError(
                    "claude.escalation.named_primary_roles.edit_call_demand must be a mapping"
                )
        return value

    @model_validator(mode="after")
    def distinct_roles(self) -> Self:
        _under(self.job_manifest_path, "configs")
        if len(set(self.granted_roles)) != len(self.granted_roles):
            raise ValueError("claude.escalation.named_primary_roles lists each role once")
        rewrite = self.grants(CLAUDE_PRIMARY_REWRITE_ROLE)
        if rewrite != (self.rewrite_max_calls_per_job is not None) or rewrite != (
            self.rewrite_max_output_tokens is not None
        ):
            raise ValueError(
                "claude.escalation.named_primary_roles.rewrite_max_calls_per_job and "
                "rewrite_max_output_tokens are set exactly when the rewrite role is granted"
            )
        if self.grants(CLAUDE_CONCEPT_SELECT_ROLE) != (
            self.concept_select_max_calls_per_job is not None
        ):
            raise ValueError(
                "claude.escalation.named_primary_roles.concept_select_max_calls_per_job "
                "is set exactly when concept_select_primary is granted"
            )
        if self.admits_unregistered and self.edit_call_demand is None:
            raise ValueError(
                "claude.escalation.named_primary_roles.edit_call_demand is required with "
                "unregistered_prompts admit_in_share"
            )
        return self

    @property
    def admits_unregistered(self) -> bool:
        return self.unregistered_prompts == "admit_in_share"

    def grants(self, role: str) -> bool:
        return role in self.granted_roles


class ClaudeEscalationSettings(ClaudeConfigModel):
    """Explicit, labelled Claude calls of the roles a ``claude`` backend serves: the primary count
    route (R-256), the primary Haiku VLM arm (decision 412) and the named windows, under one ledger
    budget. The decision-236 fallback (local first, then Claude) is retired (decision 1011)."""

    enabled: StrictBool
    # One of ``claude.approved_model_ids`` with a price row (checked by ClaudeSettings).
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    roles: ClaudeEscalationRoles
    budget: ClaudeEscalationBudget
    # Decision 412: the arm window; declared exactly when ``roles.merged_vlm_primary`` is on.
    primary_vlm_arm: ClaudePrimaryVlmArm
    named_sam_concept: ClaudeNamedSamConcept | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 755: the named-window primary rewrite and reference verification grant.
    named_primary_roles: ClaudeNamedPrimaryRoles | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 242: one review record per local/Claude verification disagreement.
    disagreement_directory: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping):
            _refuse_retired_escalation_keys(value, "claude.escalation")
            optional = {"named_sam_concept", "named_primary_roles"}
            if (set(cls.model_fields) - optional) - set(value):
                raise ValueError("Claude profile must declare every setting explicitly")
            for key in optional:
                if key in value and value[key] is None:
                    raise ValueError(f"claude.escalation.{key} must be a mapping")
        return value

    @model_validator(mode="after")
    def explicit_route(self) -> Self:
        _under(self.disagreement_directory, "runs")
        primary = self.roles.merged_vlm_primary.enabled
        arm = self.primary_vlm_arm
        standalone = arm.standalone
        edit_planning = any(arm.grants(role) for role in CLAUDE_EDIT_PLANNING_ROLES)
        for role in CLAUDE_EDIT_PLANNING_ROLES:
            if self.roles.grants_edit_planning(role) != arm.grants_explicitly(role):
                raise ValueError(
                    f"Claude {role} requires its explicit switch and reviewed arm grant"
                )
        if (
            edit_planning
            and not primary
            and (arm.grants(CLAUDE_PRIMARY_VLM_ROLE) or arm.repair_attempts)
        ):
            raise ValueError("an edit-only Claude arm cannot grant merged planning or its repairs")
        if primary and standalone:
            raise ValueError("standalone Claude arm excludes the merged role switch")
        if self.named_sam_concept is not None and (
            self.primary_vlm_arm.declared or not self.enabled
        ):
            raise ValueError("named SAM concept needs enabled escalation outside the primary arm")
        if self.named_primary_roles is not None and (
            self.primary_vlm_arm.declared or not self.enabled
        ):
            raise ValueError(
                "claude.escalation.named_primary_roles needs enabled escalation outside the "
                "primary arm"
            )
        if (primary or standalone or edit_planning) != arm.declared:
            raise ValueError(
                "claude.escalation.roles.merged_vlm_primary is on exactly when "
                "claude.escalation.primary_vlm_arm is declared"
            )
        if arm.declared and not self.enabled:
            raise ValueError(
                "the primary VLM arm requires claude.escalation.enabled (it would "
                "otherwise be silently ignored)"
            )
        if standalone and any(
            getattr(self.roles, role).enabled for role in CLAUDE_ESCALATION_ROLES
        ):
            raise ValueError("the standalone arm excludes independent Claude escalation roles")
        if (
            self.enabled
            and self.named_sam_concept is None
            and self.named_primary_roles is None
            and not standalone
            and not edit_planning
            and not any(getattr(self.roles, role).enabled for role in CLAUDE_ESCALATION_ROLES)
        ):
            raise ValueError("enabled Claude escalation requires an explicit role")
        return self

    def allows(self, role: str) -> bool:
        """Whether this profile admits an escalation call for ``role`` (audit never)."""

        if role not in CLAUDE_ESCALATION_CALL_ROLES or role == "reader":
            return False
        if role == CLAUDE_SAM_CONCEPT_ROLE and self.named_sam_concept is not None:
            return self.enabled
        # Decision 755: the named grant, never the arm, admits these roles when it is declared;
        # the rewrite role has no other route.
        named = self.named_primary_roles
        if named is not None and role in CLAUDE_NAMED_PRIMARY_ROLES:
            return self.enabled and named.grants(role)
        if role == CLAUDE_PRIMARY_REWRITE_ROLE:
            return False
        if role in CLAUDE_EDIT_PLANNING_ROLES:
            return (
                self.enabled
                and self.roles.grants_edit_planning(role)
                and (self.primary_vlm_arm.grants_explicitly(role))
            )
        # The arm's verification and concept-pick roles have no switch of their own: it is the
        # arm switch.
        # The window's profile grants each arm role by name (``primary_vlm_arm.granted_roles``).
        if role in CLAUDE_ARM_ROLES:
            return (
                self.enabled
                and (
                    self.roles.merged_vlm_primary.enabled
                    or (self.primary_vlm_arm.standalone and role != CLAUDE_PRIMARY_VLM_ROLE)
                )
                and self.primary_vlm_arm.grants(role)
            )
        if role not in CLAUDE_ESCALATION_ROLES:
            # Decision 1011: ``planner`` stays a ledger call role (a primary planner books it) but
            # is never an escalation; no profile switch admits it.
            return False
        return role == "count" and self.enabled and self.roles.count.enabled


@dataclass(frozen=True, slots=True)
class ArmLimits:
    """The call limits in force for the primary VLM arm (``None`` is unlimited).

    The anti-self-authorization record (decisions 412, 457): the table is written into the
    pre-registered job manifest (schema v2), so raising or removing a limit needs a new manifest
    and a new pinned digest, and the ledger stores the table's digest with every call and with
    every change to an open window. Only call counts, the ledger file and the role grants are
    bound; the monthly USD credit changes with the calendar and is recorded per call instead.
    ``ledger_path`` is the normalized ``claude.ledger.path``: a window is counted in one ledger
    file, so a profile that names another file (which would open a fresh window) no longer
    matches the manifest. ``granted_roles`` is the sorted list of arm roles allowed to book it.
    """

    window_calls: int | None
    calls_per_job: int | None
    calls_per_day: int | None
    calls_per_key_per_day: int | None
    ledger_path: str
    granted_roles: tuple[str, ...]

    @classmethod
    def of(cls, claude: ClaudeSettings) -> Self:
        escalation = claude.escalation
        arm = escalation.primary_vlm_arm
        if not arm.declared or arm.granted_roles is None:
            raise ValueError("the primary VLM arm is not declared")
        budget = escalation.budget
        return cls(
            window_calls=arm.max_window_calls,
            calls_per_job=budget.max_calls_per_job,
            calls_per_day=budget.max_calls_per_day,
            calls_per_key_per_day=budget.max_calls_per_key_per_day,
            ledger_path=normalized_ledger_path(claude.ledger.path),
            granted_roles=tuple(sorted(arm.granted_roles)),
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "calls_per_day": self.calls_per_day,
            "calls_per_job": self.calls_per_job,
            "calls_per_key_per_day": self.calls_per_key_per_day,
            "granted_roles": list(self.granted_roles),
            "ledger_path": self.ledger_path,
            "window_calls": self.window_calls,
        }

    def sha256(self) -> str:
        raw = json.dumps(self.as_record(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def normalized_ledger_path(value: str) -> str:
    """The profile's ledger path in its one spelling (``/`` separators, no ``.`` or empty parts)."""

    return PurePosixPath(value.replace("\\", "/")).as_posix()


def _under(value: str, directory: str) -> None:
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] != directory
        or ":" in value
    ):
        raise ValueError("Claude path must be a relative child of its project directory")


class ClaudeRoleInference(ClaudeConfigModel):
    """How the model thinks for one call role (decision 540): the wire ``thinking`` object and
    ``output_config.effort`` of that role's requests. The capability snapshot bounds every row."""

    thinking_mode: Literal["default", "adaptive", "disabled", "enabled"]
    # Protocol-bound: 1024 is the Messages API's documented minimum ``budget_tokens`` of
    # enabled thinking (docs/note/N069-claude-api-provider.md); the profile picks the budget
    # above it and ``max_output_tokens`` bounds it from above (checked below, no source cap).
    thinking_budget_tokens: StrictInt | None = Field(ge=1024)
    thinking_display: Literal["omitted", "summarized"] | None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None

    @model_validator(mode="after")
    def coherent_thinking(self) -> Self:
        if self.thinking_mode == "enabled":
            if self.thinking_budget_tokens is None:
                raise ValueError("enabled thinking needs a budget")
        elif self.thinking_budget_tokens is not None:
            raise ValueError("thinking budget applies only to enabled thinking")
        if self.thinking_mode in {"default", "disabled"} and self.thinking_display is not None:
            raise ValueError("thinking_display requires explicit adaptive or enabled thinking")
        return self


class ClaudeRoleInferenceTable(ClaudeConfigModel):
    """One row per ``ClaudeCallRole``: no inherited default, no fallback row.

    Every row is required but those of the opt-in roles (``role_only_fields``): a profile without
    such a row cannot grant that role (``ClaudeSettings`` refuses the grant by name), so an older
    reviewed profile keeps its bytes.
    """

    role_only_fields: ClassVar[frozenset[str]] = frozenset(
        {CLAUDE_MARK_INVENTORY_ROLE, *CLAUDE_EDIT_PLANNING_ROLES}
    )

    planner: ClaudeRoleInference
    audit: ClaudeRoleInference
    verification: ClaudeRoleInference
    prompt_enhancement: ClaudeRoleInference
    count: ClaudeRoleInference
    concept_card: ClaudeRoleInference
    merged_vlm: ClaudeRoleInference
    merged_vlm_primary: ClaudeRoleInference
    verification_primary: ClaudeRoleInference
    concept_select_primary: ClaudeRoleInference
    edit_concept_select: ClaudeRoleInference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reference_judge: ClaudeRoleInference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reference_verify_primary: ClaudeRoleInference
    model_memory_confirm: ClaudeRoleInference
    sam_concept: ClaudeRoleInference
    reader: ClaudeRoleInference
    # Decision 755: the named primary rewrite.
    prompt_enhancement_primary: ClaudeRoleInference
    mark_inventory: ClaudeRoleInference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def declared_roles(self) -> tuple[ClaudeCallRole, ...]:
        """The roles this profile states a row for: the only ones a call may use."""

        return tuple(role for role in CLAUDE_CALL_ROLES if getattr(self, role) is not None)

    def for_role(self, role: ClaudeCallRole) -> ClaudeRoleInference:
        if role not in CLAUDE_CALL_ROLES:
            raise ValueError("unknown Claude role")
        row: ClaudeRoleInference | None = getattr(self, role)
        if row is None:
            raise ValueError(
                f"claude.role_inference has no row for {role}: a granted role needs an explicit "
                "inference row"
            )
        return row


class ClaudeThinkingEvidenceSettings(ClaudeConfigModel):
    """Thinking summaries stored beside the call evidence (decision 540).

    ``enabled`` must match the rows: a role asking for ``summarized`` thinking needs the store,
    and the store with no such role is a dead setting. The size bound caps the stored text only.
    """

    enabled: StrictBool
    max_bytes_per_call: StrictInt = Field(ge=1)


def resolve_response_format_mode(
    base: ClaudeResponseFormatMode,
    overrides: Mapping[ClaudeCallRole, ClaudeResponseFormatMode],
    role: ClaudeCallRole,
) -> ClaudeResponseFormatMode:
    """The one rule that turns the base mode and the per-role overrides into a role's mode.

    Every consumer, including a reader of a raw profile, resolves through this function or
    ``ClaudeSettings.effective_response_format_mode`` so a gate never binds a different value than
    the one the call sends.
    """

    if role not in CLAUDE_CALL_ROLES:
        raise ValueError("unknown Claude role")
    return overrides.get(role, base)


class ClaudeSettings(ClaudeConfigModel):
    enabled: StrictBool = False
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    # The user's approved Claude identities (decision 316(3), N088 G5): the client model, the
    # escalation model and the count model must each be one of these and have a price row.
    approved_model_ids: Annotated[tuple[str, ...], Field(min_length=1)]
    api_key_file: str = Field(min_length=1, repr=False)
    base_url: str | None
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Anthropic SDK retries per logical call (decision 321(2): configurable, default 0). The
    # ledger reserves 1 + this many calls and worst cases for every call before it is sent.
    sdk_max_retries: StrictInt = Field(ge=0)
    max_response_bytes: StrictInt = Field(ge=1)
    max_prompt_bytes: StrictInt = Field(ge=1)
    # Thinking counts toward it; the worst-case USD reserve of a call is priced at this value.
    max_output_tokens: StrictInt = Field(ge=1)
    role_inference: ClaudeRoleInferenceTable
    thinking_evidence: ClaudeThinkingEvidenceSettings
    sampling_temperature: StrictFloat | None = Field(ge=0, le=1)
    response_format_mode: ClaudeResponseFormatMode
    role_response_format_modes: dict[ClaudeCallRole, ClaudeResponseFormatMode]
    max_optional_parameters_per_object: StrictInt = Field(ge=1)
    max_images: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1)
    # The bound every image is fitted to before it is sent (run 439); never above the snapshot.
    image_transfer: ImageTransferSettings
    inference_geo: Literal["us", "global"] | None
    prompt_cache: Literal["off", "system"]
    prompt_cache_ttl: Literal["5m", "1h"] | None
    capability_snapshot_path: str = Field(min_length=1)
    capability_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger: ClaudeLedgerSettings
    roles: ClaudeRoleSettings
    evidence_directory: str = Field(min_length=1)
    escalation: ClaudeEscalationSettings

    @field_validator("approved_model_ids")
    @classmethod
    def approved_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not CLAUDE_MODEL_ID.fullmatch(model) for model in value):
            raise ValueError("claude.approved_model_ids entries must be Claude model ids")
        if len(set(value)) != len(value):
            raise ValueError("claude.approved_model_ids must not repeat a model")
        return value

    @field_validator("role_response_format_modes", mode="before")
    @classmethod
    def validate_role_response_format_modes(
        cls, value: object
    ) -> dict[ClaudeCallRole, ClaudeResponseFormatMode]:
        if not isinstance(value, Mapping):
            raise ValueError("Claude role_response_format_modes must be a mapping")
        validated: dict[ClaudeCallRole, ClaudeResponseFormatMode] = {}
        for role, mode_value in value.items():
            if type(role) is not str or role not in CLAUDE_CALL_ROLES:
                raise ValueError("Claude role_response_format_modes keys must be Claude call roles")
            if type(mode_value) is not str or mode_value not in CLAUDE_RESPONSE_FORMAT_MODES:
                raise ValueError(
                    "Claude role_response_format_modes values must be json_schema or prompt_only"
                )
            validated[role] = mode_value
        return validated

    def effective_response_format_mode(self, role: ClaudeCallRole) -> ClaudeResponseFormatMode:
        """Return the configured response format mode for ``role``."""

        return resolve_response_format_mode(
            self.response_format_mode, self.role_response_format_modes, role
        )

    @property
    def attempts_per_call(self) -> int:
        """HTTP attempts one logical call may make (the SDK's first try plus its retries)."""

        return 1 + self.sdk_max_retries

    @field_validator("api_key_file")
    @classmethod
    def direct_secret(cls, value: str) -> str:
        _under(value, ".secrets")
        if len(PurePosixPath(value.replace("\\", "/")).parts) != 2:
            raise ValueError("Claude credential must be a direct project secret child")
        return value

    @field_validator("base_url")
    @classmethod
    def https_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("Claude base_url must be an HTTPS origin without credentials")
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError("Claude base_url port is invalid")
        return value.rstrip("/")

    @model_validator(mode="after")
    def coherent_profile(self, info: ValidationInfo) -> Self:
        _under(self.capability_snapshot_path, "configs")
        _under(self.evidence_directory, "runs")
        if (self.prompt_cache == "system") != (self.prompt_cache_ttl is not None):
            raise ValueError("Claude cache TTL must be explicit exactly when system caching is on")
        if (
            self.escalation.primary_vlm_arm.declared
            and self.escalation.primary_vlm_arm.grants(CLAUDE_MARK_INVENTORY_ROLE)
            and self.role_inference.mark_inventory is None
        ):
            raise ValueError(
                "claude.role_inference.mark_inventory is required while "
                "claude.escalation.primary_vlm_arm grants mark_inventory"
            )
        # An edit planning role that the profile grants without a row is refused by ``for_role``.
        rows = [
            self.role_inference.for_role(role)
            for role in CLAUDE_CALL_ROLES
            if role in self.role_inference.declared_roles
            or (role in CLAUDE_EDIT_PLANNING_ROLES and self.escalation.allows(role))
        ]
        if any(
            row.thinking_budget_tokens is not None
            and row.thinking_budget_tokens >= self.max_output_tokens
            for row in rows
        ):
            raise ValueError("enabled thinking needs a budget below max_output_tokens")
        asks_summary = any(row.thinking_display == "summarized" for row in rows)
        if self.thinking_evidence.enabled != asks_summary:
            raise ValueError(
                "claude.thinking_evidence.enabled must be on exactly when a role_inference row "
                "asks for summarized thinking"
            )
        escalation = self.escalation
        arm = escalation.primary_vlm_arm
        if arm.standalone:
            assert arm.authorizing_decision is not None
            binding = STANDALONE_ARM_BINDINGS[arm.authorizing_decision]
            if (
                ArmLimits.of(self).sha256() != binding.limits_sha256
                or self.model_id != binding.model_id
                or self.sdk_max_retries != 0
                or self.ledger.reader_window is not None
                or self.ledger.role_limits.reader != 0
                or not self.roles.planner_primary.enabled
                or not self.roles.reader.enabled
                or self.roles.audit.enabled
                or self.roles.verification.enabled
            ):
                raise ValueError(
                    "standalone Claude arm requires its pinned model, budget and roles"
                )
        if self.roles.verification.enabled and self.max_images < 2:
            raise ValueError("Claude verification requires room for SOURCE and CANDIDATE")
        if self.model_id not in self.approved_model_ids:
            raise ValueError("claude.model_id is not in claude.approved_model_ids")
        if escalation.model_id not in self.approved_model_ids:
            raise ValueError("claude.escalation.model_id is not in claude.approved_model_ids")
        if escalation.enabled and self.model_id != escalation.model_id:
            raise ValueError("Claude escalation requires claude.model_id equal to its model_id")
        if escalation.enabled and not admits(
            self.attempts_per_call, escalation.budget.max_calls_per_job
        ):
            # Decision 321(2): one call reserves 1 + sdk_max_retries; a smaller per-job cap
            # could never admit a call.
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold one call with its "
                "sdk_max_retries"
            )
        arm = escalation.primary_vlm_arm
        if (
            escalation.allows(CLAUDE_PRIMARY_VLM_ROLE)
            and arm.repair_attempts is not None
            and not admits(
                (1 + arm.repair_attempts) * self.attempts_per_call,
                escalation.budget.max_calls_per_job,
            )
        ):
            # The arm call and its repair are two ledger calls of one job (decision 412).
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the primary VLM arm "
                "call and its repair with sdk_max_retries"
            )
        planner_primary = self.roles.planner_primary
        if (
            arm.standalone
            and planner_primary.fresh_attempts
            and not admits(
                planner_primary.calls_per_job * self.attempts_per_call,
                escalation.budget.max_calls_per_job,
            )
        ):
            # The planner call, its repair and its fresh calls are ledger calls of one job.
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the standalone arm "
                "planner call, its repair and its fresh calls with sdk_max_retries"
            )
        # Every Claude call is priced into the monthly credit (decision 301b), so the enabled
        # model needs a price row whatever the call's purpose.
        if self.enabled and self.model_id not in escalation.budget.usd.prices_usd_per_mtok:
            raise ValueError("Claude model has no USD price row")
        if (
            escalation.enabled
            and escalation.model_id not in escalation.budget.usd.prices_usd_per_mtok
        ):
            raise ValueError("Claude escalation model has no USD price row")
        if not arm.standalone and self.roles.reader.enabled != (
            self.ledger.role_limits.reader != 0
        ):
            # A granted role needs a window and a window needs its role: ``0`` is the only value
            # of a role that is off, and a reader window of ``0`` calls could never admit one.
            raise ValueError(
                "claude.roles.reader.enabled exactly when claude.ledger.role_limits.reader is not 0"
            )
        active = any(self.roles.allows(role) for role in CLAUDE_ROLES) or escalation.enabled
        # Decision 658: a named window hosts every enabled evaluation role, each under its own
        # finite ceiling (a call counts against that ceiling and the window total). Every role
        # ceiling is finite there, a role that is off included, so that profiles which enable
        # different roles declare identical ``role_limits`` and open the same window; the client's
        # role gate, not the ceiling, keeps an off role from calling. Decision 664 adds only
        # the two separately granted escalation roles, still subject to their escalation caps.
        named_limits = self.ledger.named_escalation_role_limits
        if self.ledger.reader_window is not None and escalation.enabled:
            if named_limits is None:
                raise ValueError(
                    "claude.ledger.reader_window cannot host the escalation budget without "
                    "named_escalation_role_limits"
                )
            budget = escalation.budget
            if not budget.has_finite_call_caps() or any(
                value is None for value in budget.usd.monthly_credit_usd.values()
            ):
                raise ValueError(
                    "named Claude escalation requires finite job, day, key and USD caps"
                )
            for role in CLAUDE_ESCALATION_CALL_ROLES:
                if escalation.allows(role):
                    ceiling = named_limits.ceiling(role)
                    needed = self.attempts_per_call
                    if ceiling is None or ceiling < needed:
                        raise ValueError(
                            f"claude.ledger.named_escalation_role_limits.{role} cannot hold "
                            "the enabled role with its repairs and SDK retries"
                        )
        if escalation.named_sam_concept is not None and named_limits is None:
            raise ValueError(
                "named SAM concept requires claude.ledger.named_escalation_role_limits"
            )
        named_primary = escalation.named_primary_roles
        if named_primary is not None and named_limits is None:
            raise ValueError(
                "claude.escalation.named_primary_roles requires "
                "claude.ledger.named_escalation_role_limits"
            )
        if (
            named_primary is not None
            and named_primary.admits_unregistered
            and self.ledger.window_share is None
        ):
            raise ValueError(
                "claude.escalation.named_primary_roles.unregistered_prompts admit_in_share "
                "requires claude.ledger.window_share"
            )
        self._check_edit_call_demand()
        if named_limits is not None:
            # The named edit arm carries the generation ceilings in its shared ledger identity.
            # Its separate profile guard refuses any local grant for those roles.
            for role in CLAUDE_NAMED_PRIMARY_ROLES:
                granted = named_primary is not None and named_primary.grants(role)
                has_ceiling = named_limits.ceiling(role) != 0
                if granted != has_ceiling and (
                    granted or info.context is not CLAUDE_NAMED_EDIT_PROFILE_CONTEXT
                ):
                    raise ValueError(
                        f"claude.ledger.named_escalation_role_limits.{role} is non-zero exactly "
                        "when claude.escalation.named_primary_roles grants it"
                    )
        if (
            named_primary is not None
            and named_primary.grants(CLAUDE_PRIMARY_REWRITE_ROLE)
            and self.sdk_max_retries != 0
        ):
            # Decisions 482, 755 (C8): an SDK retry would weigh as a call; the rewrite has none.
            raise ValueError("the named primary rewrite requires claude.sdk_max_retries 0")
        if (
            named_primary is not None
            and named_primary.rewrite_max_output_tokens is not None
            and named_primary.rewrite_max_output_tokens > self.max_output_tokens
        ):
            raise ValueError(
                "claude.escalation.named_primary_roles.rewrite_max_output_tokens exceeds "
                "claude.max_output_tokens"
            )
        for role in CLAUDE_ROLES:
            if arm.standalone and role in CLAUDE_STANDALONE_ARM_ROLES:
                continue  # These roles debit the arm rather than the evaluation ledger.
            ceiling = getattr(self.ledger.role_limits, role)
            if self.roles.allows(role) and ceiling == 0:
                # ``0`` admits nothing: an enabled role with it could never make a call.
                raise ValueError(
                    f"claude.ledger.role_limits.{role} is 0 while the {role} role is enabled"
                )
            if self.ledger.reader_window is not None and ceiling is None:
                raise ValueError(
                    f"claude.ledger.role_limits.{role} must be a finite ceiling while "
                    "claude.ledger.reader_window is named (0 is allowed for a role that is off)"
                )
        if active and not self.enabled:
            raise ValueError("Claude roles require claude.enabled")
        if self.enabled and not active:
            raise ValueError("enabled Claude requires an explicit role")
        return self

    @property
    def unregistered_share_id(self) -> str | None:
        """The share that may hold an unregistered named primary job (``None``: refuse the job)."""

        named = self.escalation.named_primary_roles
        share = self.ledger.window_share
        if named is None or not named.admits_unregistered or share is None:
            return None
        return share.share_id

    def _check_edit_call_demand(self) -> None:
        """The quoted edit names exactly the roles the profile can call, and one edit fits."""

        named = self.escalation.named_primary_roles
        limits = self.ledger.named_escalation_role_limits
        if named is None or named.edit_call_demand is None or limits is None:
            return
        where = "claude.escalation.named_primary_roles.edit_call_demand"
        weight = self.attempts_per_call
        demand = named.edit_call_demand.calls()
        enabled_roles = {
            *(("evaluation", role) for role in CLAUDE_ROLES if self.roles.allows(role)),
            *(("escalation", role) for role in named.granted_roles),
        }
        for (purpose, role), calls in demand.items():
            enabled = (purpose, role) in enabled_roles
            evaluation = purpose == "evaluation"
            ceiling = getattr(self.ledger.role_limits, role) if evaluation else limits.ceiling(role)
            if evaluation and enabled and not calls:
                # An enabled role left at 0 would quote the user too few calls.
                raise ValueError(f"{where}.{role} is 0 while the {role} role is enabled")
            if calls and not enabled:
                raise ValueError(f"{where}.{role} names a role the profile does not enable")
            if not fits_within(calls * weight, ceiling):
                raise ValueError(f"{where}.{role} exceeds the role's ceiling")
        total = sum(demand.values()) * weight
        escalation = weight * sum(
            calls for (purpose, _), calls in demand.items() if purpose == "escalation"
        )
        share = self.ledger.window_share
        if (
            not fits_within(total, self.ledger.max_successful_calls)
            or (share is not None and total > share.max_calls)
            or not fits_within(escalation, self.escalation.budget.max_calls_per_job)
        ):
            raise ValueError(f"{where} does not fit the window, its share or the calls of one job")
