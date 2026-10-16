"""The VLM arm label of an evaluation run (decision 412).

A run is exactly one arm: ``haiku_primary`` when the profile answers the merged call with the
primary Haiku route, ``default_route`` for any other profile. Evidence written before the label
existed has no arm and is ``unlabelled_legacy``. The label is evidence, not a switch: nothing here
changes what a job does, and the reports built on it never pool one arm with another, so a Haiku
result can never be read as Qwen 2B evidence. The label of a result comes from the profile and is
cross-checked against the planner attribution of each job, so a job whose ledger was authored by
the local VLM cannot sit in a Haiku arm.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from image_correction.claude_settings import CLAUDE_PRIMARY_VLM_ROLE, CLAUDE_PROVIDER_ID

if TYPE_CHECKING:
    from image_correction.config import RuntimeSettings

# Protocol-bound closed vocabulary of the arm label.
ARM_HAIKU_PRIMARY: Final = "haiku_primary"
ARM_DEFAULT_ROUTE: Final = "default_route"
ARM_UNLABELLED: Final = "unlabelled_legacy"
ARM_LABELS: Final = (ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE, ARM_UNLABELLED)
# The fixed header of a Haiku-arm section in every report.
ARM_HAIKU_BANNER: Final = "Haiku 5.5 primary VLM arm (decision 412), not Qwen 2B evidence"
# Planner attribution providers (``planner_attribution.PlannerProviderLabel``) a Haiku-arm job may
# carry: Claude authored the ledger, or no ledger was authored at all (a failed job).
_HAIKU_ARM_PROVIDERS: Final = frozenset({"claude_haiku", "none"})
# Parser bounds of a recorded role table (protocol-bound): a short identifier per cell, few rows.
_ROLE_TEXT: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_MAX_ROLE_ROWS: Final = 8


@dataclass(frozen=True, slots=True)
class VlmArm:
    """The arm of one run, with the provider of each VLM role the run used."""

    arm: str
    authorizing_decision: str | None
    arm_id: str | None
    window_ceiling: int | None
    roles: tuple[tuple[str, str, str | None], ...]

    def __post_init__(self) -> None:
        if self.arm not in {ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE}:
            raise ValueError("a run's arm is haiku_primary or default_route")
        haiku = self.arm == ARM_HAIKU_PRIMARY
        if haiku != (self.authorizing_decision is not None):
            raise ValueError("only the Haiku arm names its authorizing decision")

    def as_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "arm": self.arm,
            "roles": [
                {"role": role, "provider": provider, "model": model}
                for role, provider, model in self.roles
            ],
        }
        if self.arm == ARM_HAIKU_PRIMARY:
            record |= {
                "authorizing_decision": self.authorizing_decision,
                "arm_id": self.arm_id,
                "window_ceiling": self.window_ceiling,
                "banner": ARM_HAIKU_BANNER,
            }
        return record


def vlm_arm_from_settings(settings: RuntimeSettings) -> VlmArm:
    """The arm a profile runs: the Haiku primary arm exactly when its role switch is on."""

    claude = settings.claude
    verification = (
        "verification",
        settings.verification.provider_id,
        settings.verification.model_id,
    )
    count = settings.count_verification
    count_row = ("count", "none" if count is None else count.route, None)
    if claude is not None and claude.escalation.allows(CLAUDE_PRIMARY_VLM_ROLE):
        arm = claude.escalation.primary_vlm_arm
        return VlmArm(
            ARM_HAIKU_PRIMARY,
            arm.authorizing_decision,
            arm.arm_id,
            arm.max_window_calls,
            (
                ("merged_vlm", CLAUDE_PROVIDER_ID, claude.escalation.model_id),
                verification,
                count_row,
            ),
        )
    merged = settings.merged_vlm
    role = "merged_vlm" if merged is not None and merged.mode == "on" else "planner"
    return VlmArm(
        ARM_DEFAULT_ROUTE,
        None,
        None,
        None,
        ((role, "profile_vlm", None), verification, count_row),
    )


def arm_row_conflict(arm: VlmArm, row: Mapping[str, Any]) -> str | None:
    """Why a job row contradicts its run's arm, else ``None``.

    Only the Haiku arm makes a claim a row can contradict: a job whose planner attribution names a
    local or mixed author did not get its plan from the Haiku route.
    """

    if arm.arm != ARM_HAIKU_PRIMARY:
        return None
    attribution = row.get("planner_attribution")
    if attribution is None:
        return None
    provider = attribution.get("planner_provider") if isinstance(attribution, Mapping) else None
    return None if provider in _HAIKU_ARM_PROVIDERS else "planner_not_claude"


def arm_of(identity: Mapping[str, Any]) -> str:
    """The arm label of a case identity; a missing label is legacy, an unknown one is refused."""

    label = identity.get("vlm_arm", ARM_UNLABELLED)
    if label not in ARM_LABELS:
        raise ValueError("the case's vlm_arm is not a known arm label")
    return str(label)


def arm_roles_of(identity: Mapping[str, Any]) -> tuple[tuple[str, str, str | None], ...] | None:
    """The role-to-provider table a case identity records (``vlm_roles``), else ``None``.

    The shape is the ``roles`` list of ``VlmArm.as_record()``: closed keys and short identifier
    strings, so a report can print who answered each VLM role without trusting free text.
    """

    roles = identity.get("vlm_roles")
    if roles is None:
        return None
    if not isinstance(roles, list) or not 1 <= len(roles) <= _MAX_ROLE_ROWS:
        raise ValueError("the case's vlm_roles is not a role table")
    table: list[tuple[str, str, str | None]] = []
    for row in roles:
        if not isinstance(row, dict) or set(row) != {"role", "provider", "model"}:
            raise ValueError("the case's vlm_roles is not a role table")
        role, provider, model = row["role"], row["provider"], row["model"]
        if (
            not isinstance(role, str)
            or not isinstance(provider, str)
            or not _ROLE_TEXT.fullmatch(role)
            or not _ROLE_TEXT.fullmatch(provider)
            or not (model is None or (isinstance(model, str) and _ROLE_TEXT.fullmatch(model)))
        ):
            raise ValueError("the case's vlm_roles is not a role table")
        table.append((role, provider, model))
    return tuple(table)


__all__ = [
    "ARM_DEFAULT_ROUTE",
    "ARM_HAIKU_BANNER",
    "ARM_HAIKU_PRIMARY",
    "ARM_LABELS",
    "ARM_UNLABELLED",
    "VlmArm",
    "arm_of",
    "arm_roles_of",
    "arm_row_conflict",
    "vlm_arm_from_settings",
]
