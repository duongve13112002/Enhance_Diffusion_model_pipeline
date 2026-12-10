"""GPU roster admission of the Vast rental flows (AUD-PERF-002; decisions 399, 400, 455).

Every flow of ``configs/vast/flow-profiles.json`` names the GPU members that share the one rented
card (the VLM, the concept pool, DINO and the editor listener of the flow) and how each one holds
it. This module turns those rows into ``resource_admission`` claims and runs the same static
admission the host service sets use, so a roster whose co-resident budgets, or whose time-shared
phase plus the bytes the idle members keep resident, exceed the card is refused before a rental
starts. A byte figure is read from the profile that declares it (its ``resources`` block or the
pool's warm-pool budget), never copied into the spec; the declared residency must equal the
profile's own ``share``. Nothing here touches a GPU, a process or the network, and the real peak
VRAM stays unmeasured until the L40S run (``plan-report.json measured[]``).

This module needs pydantic (through ``resource_admission``), so ``vast_flow_profile`` imports it
inside the function that checks a roster, never at module level (the host python3 imports that
module before the project venv exists).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .host_service_set import HostServiceSetError, load_host_service_set
from .resource_admission import (
    AdmissionError,
    GpuBudgetClaim,
    admit_static,
    claim_from_resources,
)
from .resource_settings import ResourceSettings

if TYPE_CHECKING:
    from pathlib import Path

    from .vast_flow_profile import GpuRoster, GpuRosterMember


class GpuRosterError(ValueError):
    """A roster that names no card, contradicts a profile or does not fit the card."""


def _claim(member: GpuRosterMember, value: object, gpu: int) -> GpuBudgetClaim:
    label = member.member_id
    if member.form == "resources":
        try:
            resources = ResourceSettings.model_validate(value)
        except ValueError as error:
            raise GpuRosterError(f"{label}: its resources block is invalid") from error
        claim = claim_from_resources(label, resources)
        if claim is None:
            raise GpuRosterError(f"{label}: a CPU member holds no GPU bytes")
        if claim.share != member.share:
            raise GpuRosterError(
                f"{label}: the roster declares share {member.share} but its profile says "
                f"{claim.share}"
            )
        if gpu not in claim.budgets:
            raise GpuRosterError(f"{label}: its profile holds no budget on GPU {gpu}")
        return claim
    if type(value) is not int or value < 1:
        raise GpuRosterError(f"{label}: the declared byte budget must be a positive integer")
    assert member.idle is not None and member.reserve_bytes is not None
    try:
        return GpuBudgetClaim(
            member=label,
            share=member.share,  # type: ignore[arg-type]
            budgets={gpu: value},
            reserve_bytes=member.reserve_bytes,
            workers_per_gpu=1,
            idle_residency=member.idle,  # type: ignore[arg-type]
        )
    except AdmissionError as error:
        raise GpuRosterError(str(error)) from error


def admit_roster(
    root: Path,
    roster: GpuRoster,
    flow_id: str,
    member_ids: Sequence[str],
    values: Mapping[str, object],
) -> dict[str, Any]:
    """Admit one flow's members against the card; return the admitted figures or refuse.

    ``values`` maps each member id to the node its source points at (a ``resources`` mapping or a
    byte count). A member whose handoff is ``host_lease`` must be listed in the host file by every
    kind it names, so the lease that serialises its phases is declared where the services read it.
    """

    try:
        host = load_host_service_set(root, roster.host_file)
    except (HostServiceSetError, OSError, ValueError) as error:
        raise GpuRosterError(f"the roster host file {roster.host_file} is unusable") from error
    totals = host.vram_totals()
    if roster.gpu not in totals:
        raise GpuRosterError(f"GPU {roster.gpu} is not declared by {roster.host_file}")
    listed = {member.kind for member in host.members}
    claims: list[GpuBudgetClaim] = []
    for member_id in member_ids:
        member = roster.members.get(member_id)
        if member is None:
            raise GpuRosterError(f"flow {flow_id} names the unknown GPU member {member_id}")
        missing = [kind for kind in member.host_kinds if kind not in listed]
        if missing:
            raise GpuRosterError(
                f"{member_id}: handoff host_lease needs {missing} in {roster.host_file}"
            )
        claims.append(_claim(member, values[member_id], roster.gpu))
    try:
        admitted = admit_static(totals, claims)[roster.gpu]
    except AdmissionError as error:
        raise GpuRosterError(
            f"flow {flow_id}: its GPU roster does not fit GPU {roster.gpu} "
            f"({totals[roster.gpu]} B): {error}"
        ) from error
    return {
        "gpu": roster.gpu,
        "vram_total_bytes": admitted.vram_total_bytes,
        "time_shared_peak_bytes": admitted.time_shared_peak_bytes,
        "budgeted_sum_bytes": admitted.budgeted_sum_bytes,
        "members": {
            claim.member: {
                "share": claim.share,
                "need_bytes": claim.need_bytes(roster.gpu),
                "idle_bytes": claim.idle_bytes(roster.gpu),
            }
            for claim in claims
        },
    }
