"""Non-serializable authority resolved from an accepted durable placement fork."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from image_correction.audit_plan import _PlanData
    from image_correction.contracts import CorrectionPolicy

# Safety-bound capability sentinel, never a persisted or model-supplied value.
_PLACEMENT_RESOLUTION_KEY = object()


class RegistryResolvedPlacement:
    """One immutable, process-local resolution; wire decoding cannot produce it."""

    __slots__ = (
        "_expires_monotonic",
        "_key",
        "actor_id",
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
        or len(plan.edits) != 1
        or plan.edits[0].operation is not EditOperationKind.ADD
        or frozenset(edit.id for edit in plan.edits) != authority.edit_ids
        or frozenset(region.id for region in plan.regions if region.kind is RegionKind.PLACEMENT)
        != authority.region_ids
    ):
        return False
    encoded = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest() == authority.plan_sha256
