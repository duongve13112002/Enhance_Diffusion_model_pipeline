"""Explicit Claude cloud configuration; no credentials or SDK imports."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.sqlite_driver import SqlitePolicy
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

# Artifact-bound SDK identity verified before every dispatch.
CLAUDE_SDK_VERSION = "1.12.1"
CLAUDE_RUNTIME_REVISION = "anthropic-1.12.1"
# Protocol-bound canonical provider lineage, shared by every Claude role/model.
CLAUDE_PROVIDER_ID = PROVIDER_CLAUDE
# Evaluation roles (decision 189): lifetime budgets bound into the ledger budget hash.
ClaudeRole = Literal["planner", "audit", "verification"]
CLAUDE_ROLES: tuple[ClaudeRole, ...] = ("planner", "audit", "verification")
# Escalation (decision 236). The admitted models are the profile's ``claude.approved_model_ids``
# (decision 316(3)), each with a USD price row. Every call count, error stop and the rolling
# window length are the user's configured values (decisions 312c, 314(1), R-254), not source
# constants: the budget and ledger fields below have no default and no upper bound; the USD
# guard is the spend cap.
# Storage-bound: the failure-rate window sizes are bound as SQLite integer parameters, so the
# upper limit is the signed 64-bit range, not a policy ceiling (decision 315).
CLAUDE_ESCALATION_STORAGE_BOUND = 2**63 - 1
# ``count`` is the primary Claude count route (R-256, decision 316(3)): one labelled reading
# per COUNT row, never a fallback of a local call. ``concept_card`` is the decision-236
# escalation of a failed local concept card (R3-CONCEPT-RETRIEVAL, decision 372).
ClaudeEscalationRole = Literal[
    "planner",
    "prompt_enhancement",
    "verification",
    "count",
    "concept_card",
    "merged_vlm",
    "merged_vlm_primary",
    "audit",
]
CLAUDE_ESCALATION_ROLES: tuple[ClaudeEscalationRole, ...] = (
    "planner",
    "prompt_enhancement",
    "verification",
    "count",
    "concept_card",
    "merged_vlm",
    "merged_vlm_primary",
    "audit",
)
# Roles the ledger may record for an escalation call; audit is refused (R-093, 202j).
# ``merged_vlm`` is the decision-236 escalation of the one merged VLM step (R3-MERGED-VLM M4);
# it replaces the planner and prompt-enhancement calls, so a profile enables either, not both.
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
]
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
)
ClaudeEscalationTrigger = Literal[
    "per_request", "failure_rate_window", "primary_count_route", "primary_vlm_route"
]
# The decision-236 fallback triggers: every escalation label except the count route's.
ClaudeFallbackTrigger = Literal["per_request", "failure_rate_window"]
CLAUDE_ESCALATION_TRIGGERS: tuple[ClaudeEscalationTrigger, ...] = (
    "per_request",
    "failure_rate_window",
    "primary_count_route",
    "primary_vlm_route",
)
# Safety-bound pairing (decision 316(3), CR6): the count role is admitted only under the
# primary-count-route label, and that label only for the count role, so a count reading can
# never be spent as, or mistaken for, a fallback escalation. Decision 412 adds the same pairing
# for the primary Haiku VLM arm: the role ``merged_vlm_primary`` only under ``primary_vlm_route``
# and that label only for it, so an arm call is never spent as, or mistaken for, a fallback.
CLAUDE_COUNT_ROLE: Final = "count"
CLAUDE_COUNT_TRIGGER: Final = "primary_count_route"
CLAUDE_PRIMARY_VLM_ROLE: Final = "merged_vlm_primary"
CLAUDE_PRIMARY_VLM_TRIGGER: Final = "primary_vlm_route"
# R3-GEN-VERIFIER-SELECT: the arm's generation verification calls. An internal ledger role, not a
# profile switch: it is enabled exactly when the arm switch (``merged_vlm_primary``) is on, and it
# takes the arm's label and window, so every arm call (merged or verification) is counted once.
CLAUDE_PRIMARY_VERIFY_ROLE: Final = "verification_primary"
# R3-ROUTE-A-W2 (decisions 439, 440): the experimental route-A concept pick. Like the verification
# role it has no profile switch of its own (the arm switch enables it) and takes the arm's label
# and window; the generation profile's ``concept_selection`` block decides whether it is ever used.
CLAUDE_CONCEPT_SELECT_ROLE: Final = "concept_select_primary"
CLAUDE_ARM_ROLES: Final = (
    CLAUDE_PRIMARY_VLM_ROLE,
    CLAUDE_PRIMARY_VERIFY_ROLE,
    CLAUDE_CONCEPT_SELECT_ROLE,
)


@dataclass(frozen=True, slots=True)
class ArmAuthorization:
    """What the user granted for one authorizing decision of the primary Haiku VLM arm.

    The window lives in one ledger file, so the grant names that file: another path would be
    another window and another ``ceiling`` of calls.
    """

    ceiling: int
    ledger_path: str


# Safety-bound spend authorization (decision 412), not a deployment choice: the call ceiling the
# user granted for each authorizing decision of the primary Haiku VLM arm and the one ledger that
# counts it. A profile may lower its window below the ceiling, never raise it, must name exactly
# this ledger, and a decision absent here grants nothing; a new window needs a new user decision,
# recorded in tasks/DECISIONS_INDEX.md and added here. Read-only at runtime (a mapping proxy).
# Decision 412 granted 40 calls; decision 423 widened that window to 60 before it was opened (the
# ledger keeps the key 412 and refuses a ceiling that differs from the one stored at opening).
# Decision 429 (user "Mình nghĩ C nha 60 ngân sách ok nha" to option C, about 60 more calls) is a
# separate window of 60 in the same ledger, because the opened 412 window cannot be widened; the 14
# calls left in 412 stay unused, so the run holds 60 + 60 = 120 (PM reading of 429, pending user
# review). Each window counts its own calls: the merged call and the generation verification.
# Decision 439 (user "Tui tăng hạn mức cho cái này là 300 call cho tất cả nha", "I raise the
# limit for this to 300 calls for all") is a third window of 300 in the same ledger, again a new
# key because an opened window cannot be widened; a profile sets its max_window_calls at run time
# (at most 300), to what remains after the other paid calls.
# Decision 451 (user "3 B nha tui tăng thêm total cho bạn 1000 call nha", "I add 1000 calls to your
# total", option A; PM answer: a separate window, window 439 keeps its own ceiling) is a fourth
# window of 1000 in the same ledger, again a new key because the opened 439 window cannot be
# widened. It covers the pc_r2 measurement (about 40 calls, first), the decision-446 rerun and any
# run-439 remainder the PM re-registers under it with a new job manifest. The day caps are profile
# values counted over the ledger's shared rolling 24 h, not a window property: decision 453 sets
# them to 40 in the measurement overlay only; every other profile keeps its own.
_ARM_LEDGER_PATH: Final = "runs/claude-provider/call-ledger.sqlite3"
AUTHORIZED_ARM_WINDOWS: Final[Mapping[str, ArmAuthorization]] = MappingProxyType(
    {
        "412": ArmAuthorization(ceiling=60, ledger_path=_ARM_LEDGER_PATH),
        "429": ArmAuthorization(ceiling=60, ledger_path=_ARM_LEDGER_PATH),
        "439": ArmAuthorization(ceiling=300, ledger_path=_ARM_LEDGER_PATH),
        "451": ArmAuthorization(ceiling=1000, ledger_path=_ARM_LEDGER_PATH),
    }
)
AUTHORIZED_ARM_CEILINGS: Final[Mapping[str, int]] = MappingProxyType(
    {decision: grant.ceiling for decision, grant in AUTHORIZED_ARM_WINDOWS.items()}
)
# Safety-bound spend authorization (user grants, not a deployment choice): which windows each arm
# role may be booked into. The merged call and the generation verification were granted windows
# 412, 429 and 439; the experimental route-A concept pick decision 439 (decisions 440-442), so a
# profile or a caller cannot spend it out of a window the user did not grant to it. Decision 451
# grants its window to all three roles (the rerun and the measurement book route A, the merged
# call and the verification of the same jobs). A role absent here, or a window absent for it, is
# refused at profile validation and at ledger admission; a new pairing needs a new user decision
# and an edit here.
ARM_ROLE_WINDOWS: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        CLAUDE_PRIMARY_VLM_ROLE: frozenset({"412", "429", "439", "451"}),
        CLAUDE_PRIMARY_VERIFY_ROLE: frozenset({"412", "429", "439", "451"}),
        CLAUDE_CONCEPT_SELECT_ROLE: frozenset({"439", "451"}),
    }
)
# Protocol-bound shapes: a window label and the manifest digest it is bound to.
CLAUDE_ARM_ID = re.compile(r"[a-z0-9_-]{3,64}")
CLAUDE_ARM_DECISION = re.compile(r"[0-9]{1,6}")


def escalation_label_admitted(role: str, trigger: str) -> bool:
    """Whether ``trigger`` may label an escalation call of ``role`` (the CR6 pairings).

    A closed table: the count role takes its own label and the three arm roles the arm's label,
    none any other; every other role takes only the two decision-236 fallback labels.
    """

    if role not in CLAUDE_ESCALATION_CALL_ROLES or trigger not in CLAUDE_ESCALATION_TRIGGERS:
        return False
    if role == CLAUDE_COUNT_ROLE:
        return trigger == CLAUDE_COUNT_TRIGGER
    if role in CLAUDE_ARM_ROLES:
        return trigger == CLAUDE_PRIMARY_VLM_TRIGGER
    return trigger in {"per_request", "failure_rate_window"}


# Protocol-bound shapes: a calendar month key and a Claude model id.
CLAUDE_USD_MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
CLAUDE_MODEL_ID = re.compile(r"claude-[a-z0-9.-]{3,64}")
CLAUDE_AUDIT_ESCALATION_UNSUPPORTED = (
    "claude-audit-escalation-unsupported: Claude audit is unsupported until a "
    "provider-neutral audit receipt exists (R-093, decision 202j)"
)


class ClaudeConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("Claude profile must declare every setting explicitly")
        return value


class ClaudeRoleSwitch(ClaudeConfigModel):
    enabled: StrictBool


class ClaudePlannerPrimarySwitch(ClaudeRoleSwitch):
    # Repair calls of a primary planner (0 = none, 1 = one). Each is a normal planner
    # call under the lifetime role and global budgets, never an escalation. Capability-bound:
    # the provider implements at most one repair.
    repair_attempts: Annotated[StrictInt, Field(ge=0, le=1)]

    @model_validator(mode="after")
    def repair_needs_enabled_role(self) -> Self:
        if self.repair_attempts and not self.enabled:
            raise ValueError("Claude planner repair needs the primary planner role enabled")
        return self


class ClaudeRoleSettings(ClaudeConfigModel):
    planner_primary: ClaudePlannerPrimarySwitch
    planner_fallback: ClaudeRoleSwitch
    audit: ClaudeRoleSwitch
    verification: ClaudeRoleSwitch

    @model_validator(mode="after")
    def one_planner_position(self) -> Self:
        if self.planner_primary.enabled and self.planner_fallback.enabled:
            raise ValueError("Claude planner cannot be both primary and fallback")
        return self

    def allows(self, role: ClaudeRole) -> bool:
        if role == "planner":
            return self.planner_primary.enabled or self.planner_fallback.enabled
        if role not in CLAUDE_ROLES:
            raise ValueError("unknown Claude role")
        return bool(getattr(self, role).enabled)


class ClaudeRoleLimits(ClaudeConfigModel):
    planner: StrictInt = Field(ge=1)
    audit: StrictInt = Field(ge=1)
    verification: StrictInt = Field(ge=1)


class ClaudeLedgerSettings(ClaudeConfigModel):
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: str
    sqlite_accepted_risk: str | None
    path: str = Field(min_length=1, max_length=512)
    busy_timeout_ms: StrictInt = Field(ge=1)
    max_successful_calls: StrictInt = Field(ge=1)
    max_api_errors: StrictInt = Field(ge=1)
    role_limits: ClaudeRoleLimits
    # Length of the rolling "per day" escalation window (seconds); operational, so it is not
    # part of the ledger budget hash and an existing ledger keeps opening. The cutoff is the float
    # ``now - window`` compared with the REAL ``reserved_at`` column; the protocol-bound upper
    # bound keeps that float finite, not a policy ceiling.
    escalation_window_seconds: StrictInt = Field(ge=1, le=2**62)

    @model_validator(mode="after")
    def limits_fit(self) -> Self:
        self.sqlite_policy()
        if any(
            getattr(self.role_limits, role) > self.max_successful_calls for role in CLAUDE_ROLES
        ):
            raise ValueError("Claude role limits must fit the global ceiling")
        _under(self.path, "runs")
        return self

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )


class ClaudeEscalationRoles(ClaudeConfigModel):
    planner: ClaudeRoleSwitch
    prompt_enhancement: ClaudeRoleSwitch
    verification: ClaudeRoleSwitch
    # The primary Claude count route (R-256); on exactly when count_verification uses claude.
    count: ClaudeRoleSwitch
    # Haiku concept cards for concepts whose local card failed (evaluation runner only).
    concept_card: ClaudeRoleSwitch
    # R3-MERGED-VLM M4: the merged VLM step's escalation (needs merged_vlm.mode on).
    merged_vlm: ClaudeRoleSwitch
    # Decision 412: the primary Haiku VLM arm of the merged step (no local call first); on exactly
    # when ``claude.escalation.primary_vlm_arm`` is declared, and never beside the fallback role.
    merged_vlm_primary: ClaudeRoleSwitch
    audit: ClaudeRoleSwitch

    @model_validator(mode="after")
    def audit_refused(self) -> Self:
        if self.audit.enabled:
            raise ValueError(CLAUDE_AUDIT_ESCALATION_UNSUPPORTED)
        return self


class ClaudeEscalationWindow(ClaudeConfigModel):
    """Trigger (b): route new jobs to Claude after a high local failure rate."""

    enabled: StrictBool
    # The user's values are 10 jobs, 0.5 and 10 jobs; a rate needs at least two jobs (semantic
    # lower bound), the upper bound is only the SQLite storage range.
    window_jobs: StrictInt = Field(ge=2, le=CLAUDE_ESCALATION_STORAGE_BOUND)
    failure_threshold: StrictFloat = Field(gt=0.0, le=1.0)
    cooldown_jobs: StrictInt = Field(ge=1, le=CLAUDE_ESCALATION_STORAGE_BOUND)


class ClaudeEscalationPerRequestSwitch(ClaudeRoleSwitch):
    # Strict Claude repairs after an untrusted escalation reply (0 = none, 1 = one,
    # decision 296b). Each is an escalation call under the per-job and per-day budgets.
    # Capability-bound: the escalation provider implements at most one repair.
    repair_attempts: Annotated[StrictInt, Field(ge=0, le=1)]

    @model_validator(mode="after")
    def repair_needs_enabled_trigger(self) -> Self:
        if self.repair_attempts and not self.enabled:
            raise ValueError("Claude escalation repair needs the per-request trigger enabled")
        return self


class ClaudeEscalationTriggers(ClaudeConfigModel):
    per_request: ClaudeEscalationPerRequestSwitch
    failure_rate_window: ClaudeEscalationWindow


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
    time_zone: str = Field(
        pattern=r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$", max_length=64
    )
    # ``even_daily`` caps each day at an even share of the credit left; ``off`` keeps the hard cap.
    pacing: Literal["off", "even_daily"]
    # Calendar month ``YYYY-MM`` -> credit in USD; a month that is absent refuses every call.
    monthly_credit_usd: dict[str, float]
    # Model id -> price row; an enabled model without a row is a setup error.
    prices_usd_per_mtok: dict[str, ClaudeUsdModelPrice]

    @field_validator("monthly_credit_usd", mode="before")
    @classmethod
    def credit(cls, value: object) -> dict[str, float]:
        if not isinstance(value, Mapping):
            raise ValueError("Claude monthly credit must be a mapping")
        result: dict[str, float] = {}
        for month, amount in value.items():
            if not isinstance(month, str) or not CLAUDE_USD_MONTH.fullmatch(month):
                raise ValueError("Claude monthly credit keys must be YYYY-MM")
            result[month] = _usd_amount(amount)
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
    max_calls_per_job: StrictInt = Field(ge=1)
    # The user's limit of escalation calls per API key in a rolling 24 h (decision 296a, 312c).
    # Hosts sharing one key split it, so their shares should sum to at most this value (an
    # operator rule, not enforced: the ledger of one host counts only its own rows; profiles name
    # the shares, decision 423 gives the 8 GB host the whole key for its run). USD is separate.
    max_calls_per_key_per_day: StrictInt = Field(ge=1)
    # This host's share of the per-key ceiling.
    max_calls_per_day: StrictInt = Field(ge=1)
    max_api_errors: StrictInt = Field(ge=1)
    usd: ClaudeUsdBudget

    @model_validator(mode="after")
    def job_fits_day(self) -> Self:
        if self.max_calls_per_day > self.max_calls_per_key_per_day:
            raise ValueError(
                "Claude escalation per-day share cannot exceed the per-key day ceiling"
            )
        if self.max_calls_per_job > self.max_calls_per_day:
            raise ValueError("Claude escalation per-job cap cannot exceed the per-day cap")
        return self


class ClaudePrimaryVlmArm(ClaudeConfigModel):
    """The window of the primary Haiku VLM arm (decision 412), all null while the arm is off.

    ``authorizing_decision`` names the user decision that granted the calls; the ledger keys the
    window on it, so a new ``arm_id`` never grants calls. ``max_window_calls`` is the profile's
    ceiling for the whole window (SDK retries are not counted, a strict repair is) and may not
    exceed ``AUTHORIZED_ARM_CEILINGS`` of its decision. ``job_manifest_path`` and its digest bind
    the pre-registered jobs: a job outside the manifest is refused before any call.
    """

    authorizing_decision: StrictStr | None
    arm_id: StrictStr | None
    max_window_calls: StrictInt | None
    repair_attempts: StrictInt | None
    job_manifest_path: StrictStr | None
    job_manifest_sha256: StrictStr | None

    @property
    def declared(self) -> bool:
        return self.authorizing_decision is not None

    @model_validator(mode="after")
    def all_or_none(self) -> Self:
        values = (
            self.authorizing_decision,
            self.arm_id,
            self.max_window_calls,
            self.repair_attempts,
            self.job_manifest_path,
            self.job_manifest_sha256,
        )
        if all(value is None for value in values):
            return self
        if any(value is None for value in values):
            raise ValueError("claude.escalation.primary_vlm_arm declares every field or none")
        assert self.authorizing_decision is not None and self.arm_id is not None
        assert self.max_window_calls is not None and self.repair_attempts is not None
        assert self.job_manifest_path is not None and self.job_manifest_sha256 is not None
        ceiling = AUTHORIZED_ARM_CEILINGS.get(self.authorizing_decision)
        if not CLAUDE_ARM_DECISION.fullmatch(self.authorizing_decision) or ceiling is None:
            raise ValueError(
                "claude.escalation.primary_vlm_arm.authorizing_decision grants no arm calls"
            )
        if not CLAUDE_ARM_ID.fullmatch(self.arm_id):
            raise ValueError("claude.escalation.primary_vlm_arm.arm_id is not a valid window id")
        if not 1 <= self.max_window_calls <= ceiling:
            raise ValueError(
                "claude.escalation.primary_vlm_arm.max_window_calls must be at least 1 and "
                "within the ceiling the authorizing decision granted"
            )
        if self.repair_attempts not in {0, 1}:
            raise ValueError("claude.escalation.primary_vlm_arm.repair_attempts is 0 or 1")
        _under(self.job_manifest_path, "configs")
        if not re.fullmatch(r"[0-9a-f]{64}", self.job_manifest_sha256):
            raise ValueError("claude.escalation.primary_vlm_arm.job_manifest_sha256 is invalid")
        return self


class ClaudeEscalationSettings(ClaudeConfigModel):
    """Explicit, labelled Claude calls: escalation when the local VLM fails (decision 236), the
    primary count route (R-256) and the primary Haiku VLM arm (decision 412), under one ledger
    budget."""

    enabled: StrictBool
    # One of ``claude.approved_model_ids`` with a price row (checked by ClaudeSettings).
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    roles: ClaudeEscalationRoles
    triggers: ClaudeEscalationTriggers
    budget: ClaudeEscalationBudget
    # Decision 412: the arm window; declared exactly when ``roles.merged_vlm_primary`` is on.
    primary_vlm_arm: ClaudePrimaryVlmArm
    # Decision 242: one review record per local/Claude verification disagreement.
    disagreement_directory: str = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def explicit_route(self) -> Self:
        _under(self.disagreement_directory, "runs")
        primary = self.roles.merged_vlm_primary.enabled
        if primary != self.primary_vlm_arm.declared:
            raise ValueError(
                "claude.escalation.roles.merged_vlm_primary is on exactly when "
                "claude.escalation.primary_vlm_arm is declared"
            )
        if primary:
            if not self.enabled:
                raise ValueError(
                    "the primary VLM arm requires claude.escalation.enabled (it would "
                    "otherwise be silently ignored)"
                )
            if any(
                getattr(self.roles, role).enabled
                for role in ("merged_vlm", "planner", "prompt_enhancement")
            ):
                raise ValueError(
                    "the primary VLM arm has no local fallback: the merged_vlm, planner and "
                    "prompt_enhancement escalation roles must be off"
                )
        if self.enabled:
            if not any(
                getattr(self.roles, role).enabled
                for role in CLAUDE_ESCALATION_ROLES
                if role != "audit"
            ):
                raise ValueError("enabled Claude escalation requires an explicit role")
            # The count role carries its own label (primary_count_route); every other role
            # needs an explicit trigger.
            fallback_roles = any(
                getattr(self.roles, role).enabled
                for role in CLAUDE_ESCALATION_ROLES
                if role not in {"audit", CLAUDE_COUNT_ROLE, CLAUDE_PRIMARY_VLM_ROLE}
            )
            if fallback_roles and not (
                self.triggers.per_request.enabled or self.triggers.failure_rate_window.enabled
            ):
                raise ValueError("enabled Claude escalation requires an explicit trigger")
        return self

    def allows(self, role: str) -> bool:
        """Whether this profile admits an escalation call for ``role`` (audit never)."""

        if role not in CLAUDE_ESCALATION_CALL_ROLES:
            return False
        # The arm's verification and concept-pick roles have no switch of their own: it is the
        # arm switch.
        switch = (
            CLAUDE_PRIMARY_VLM_ROLE
            if role in {CLAUDE_PRIMARY_VERIFY_ROLE, CLAUDE_CONCEPT_SELECT_ROLE}
            else role
        )
        return self.enabled and bool(getattr(self.roles, switch).enabled)


def arm_ledger_path_pinned(authorizing_decision: str, path: str) -> bool:
    """Whether ``path`` names, exactly, the ledger the decision's window was granted in.

    Compared as a normalized project path with the case kept, so a spelling that only a
    case-insensitive or alias-tolerant file system folds onto the same file (``Runs/...``,
    ``runs/./...``, a trailing dot) is not accepted as the pinned one either.
    """

    grant = AUTHORIZED_ARM_WINDOWS.get(authorizing_decision)
    if grant is None or not isinstance(path, str):
        return False
    return PurePosixPath(path.replace("\\", "/")).as_posix() == grant.ledger_path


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


class ClaudeSettings(ClaudeConfigModel):
    enabled: StrictBool = False
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    # The user's approved Claude identities (decision 316(3), N088 G5): the client model, the
    # escalation model and the count model must each be one of these and have a price row.
    approved_model_ids: Annotated[tuple[str, ...], Field(min_length=1)]
    api_key_file: str = Field(min_length=1, max_length=512, repr=False)
    base_url: str | None
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Anthropic SDK retries per logical call (decision 321(2): configurable, default 0). The
    # ledger reserves 1 + this many calls and worst cases for every call before it is sent.
    sdk_max_retries: StrictInt = Field(ge=0)
    max_response_bytes: StrictInt = Field(ge=1)
    max_prompt_bytes: StrictInt = Field(ge=1)
    max_output_tokens: StrictInt = Field(ge=1)
    thinking_mode: Literal["default", "adaptive", "disabled", "enabled"]
    thinking_budget_tokens: StrictInt | None = Field(ge=1024)
    thinking_display: Literal["omitted", "summarized"] | None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None
    sampling_temperature: StrictFloat | None = Field(ge=0, le=1)
    response_format_mode: Literal["json_schema", "prompt_only"]
    max_images: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1)
    inference_geo: Literal["us", "global"] | None
    prompt_cache: Literal["off", "system"]
    prompt_cache_ttl: Literal["5m", "1h"] | None
    capability_snapshot_path: str = Field(min_length=1, max_length=512)
    capability_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger: ClaudeLedgerSettings
    roles: ClaudeRoleSettings
    evidence_directory: str = Field(min_length=1, max_length=512)
    escalation: ClaudeEscalationSettings

    @field_validator("approved_model_ids")
    @classmethod
    def approved_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not CLAUDE_MODEL_ID.fullmatch(model) for model in value):
            raise ValueError("claude.approved_model_ids entries must be Claude model ids")
        if len(set(value)) != len(value):
            raise ValueError("claude.approved_model_ids must not repeat a model")
        return value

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
    def coherent_profile(self) -> Self:
        _under(self.capability_snapshot_path, "configs")
        _under(self.evidence_directory, "runs")
        if (self.prompt_cache == "system") != (self.prompt_cache_ttl is not None):
            raise ValueError("Claude cache TTL must be explicit exactly when system caching is on")
        if self.thinking_mode == "enabled":
            if (
                self.thinking_budget_tokens is None
                or self.thinking_budget_tokens >= self.max_output_tokens
            ):
                raise ValueError("enabled thinking needs a budget below max_output_tokens")
        elif self.thinking_budget_tokens is not None:
            raise ValueError("thinking budget applies only to enabled thinking")
        if self.thinking_mode in {"default", "disabled"} and self.thinking_display is not None:
            raise ValueError("thinking_display requires explicit adaptive or enabled thinking")
        escalation = self.escalation
        if (
            self.roles.verification.enabled or escalation.allows("verification")
        ) and self.max_images < 2:
            raise ValueError("Claude verification requires room for SOURCE and CANDIDATE")
        if self.model_id not in self.approved_model_ids:
            raise ValueError("claude.model_id is not in claude.approved_model_ids")
        if escalation.model_id not in self.approved_model_ids:
            raise ValueError("claude.escalation.model_id is not in claude.approved_model_ids")
        if escalation.enabled and self.model_id != escalation.model_id:
            raise ValueError("Claude escalation requires claude.model_id equal to its model_id")
        if escalation.enabled and escalation.budget.max_calls_per_job < self.attempts_per_call:
            # Decision 321(2): one call reserves 1 + sdk_max_retries; a smaller per-job cap
            # could never admit a call.
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold one call with its "
                "sdk_max_retries"
            )
        repairs = escalation.triggers.per_request.repair_attempts
        if (
            escalation.allows("merged_vlm")
            and repairs
            and escalation.budget.max_calls_per_job < (1 + repairs) * self.attempts_per_call
        ):
            # The merged call and its repair are two ledger calls of one job; a smaller per-job
            # cap could never admit the repair (R3-MERGED-VLM M4).
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the merged_vlm call and "
                "its repair with sdk_max_retries"
            )
        arm = escalation.primary_vlm_arm
        if arm.authorizing_decision is not None and not arm_ledger_path_pinned(
            arm.authorizing_decision, self.ledger.path
        ):
            # The window is counted in one ledger file; another path would open a fresh window.
            raise ValueError(
                "claude.ledger.path must be the ledger the authorizing decision of the primary "
                "VLM arm granted its window in"
            )
        if (
            escalation.allows(CLAUDE_PRIMARY_VLM_ROLE)
            and arm.repair_attempts is not None
            and escalation.budget.max_calls_per_job
            < (1 + arm.repair_attempts) * self.attempts_per_call
        ):
            # The arm call and its repair are two ledger calls of one job (decision 412).
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the primary VLM arm "
                "call and its repair with sdk_max_retries"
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
        active = any(self.roles.allows(role) for role in CLAUDE_ROLES) or escalation.enabled
        if active and not self.enabled:
            raise ValueError("Claude roles require claude.enabled")
        if self.enabled and not active:
            raise ValueError("enabled Claude requires an explicit role")
        return self
