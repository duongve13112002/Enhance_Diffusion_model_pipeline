"""The VLM arm label of an evaluation run (decision 412).

A run is exactly one arm: ``haiku_primary`` when the profile uses the primary Haiku route for
merged or standalone planning, ``default_route`` for any other profile. Evidence written before
the label existed has no arm and is ``unlabelled_legacy``. The label is evidence, not a switch.
The reports built on it never pool one arm with another, so a Haiku
result can never be read as Qwen 2B evidence. The label of a result comes from the profile and is
cross-checked against the planner attribution of each job, so a job whose ledger was authored by
the local VLM cannot sit in a Haiku arm. A report never takes the label from a hand-written field:
the blind-page and unblinding tools read it from the run directory's ``vlm-arm.json`` and refuse
a manifest or key that omits or contradicts it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from image_correction.call_limits import limit_label
from image_correction.claude_settings import CLAUDE_PRIMARY_VLM_ROLE, CLAUDE_PROVIDER_ID
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    same_provider,
)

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
_MAX_ROLE_ROWS: Final = 12
# The files an evaluation run writes beside its cases (protocol-bound names) and the parser bound
# of reading them back (artifact-bound: a run summary of a few thousand cases is far smaller).
RUN_ARM_FILE: Final = "vlm-arm.json"
RUN_SUMMARY_FILE: Final = "run-summary.json"
_MAX_RUN_FILE_BYTES: Final = 16 * 1024 * 1024
# The attempt-sequence entries (``planner_attribution``) that only the primary arm writes: its
# first call is the "normal" escalation attempt, every other escalation label is a fallback.
_PRIMARY_ROUTE_ENTRY: Final = "escalation:normal:"
_ESCALATION_ENTRY: Final = "escalation:"
# The entry prefixes a Claude-only sequence can carry: a triggered call or a primary Claude attempt.
# Any other prefix names another provider (or a retired ``local:`` label), so it is not Claude-only.
_CLAUDE_ENTRIES: Final = (_ESCALATION_ENTRY, f"{PROVIDER_CLAUDE}:")


@dataclass(frozen=True, slots=True)
class VlmArm:
    """The arm of one run, with the provider of each VLM role the run used."""

    arm: str
    authorizing_decision: str | None
    arm_id: str | None
    # The window's call limit; for the Haiku arm ``None`` is an explicit no-limit window.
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
                # Added with decisions 457/461 (older run reports lack it): the same limit as a
                # string, ``unlimited`` for a ``null`` window limit (``window_ceiling`` is null).
                "window_limit": limit_label(self.window_ceiling),
                "banner": ARM_HAIKU_BANNER,
            }
        return record


def vlm_arm_from_settings(settings: RuntimeSettings, *, generation: bool = False) -> VlmArm:
    """The arm a profile runs: the Haiku primary arm exactly when its role switch is on."""

    claude = settings.claude
    verifier = settings.generation_verification if generation else settings.verification
    verification = (
        "verification",
        verifier.provider_id,
        verifier.model_id,
    )
    count = settings.count_verification
    merged = settings.merged_vlm
    diagnostic = settings.vlm_diagnostic
    placement = settings.placement_planning
    diagnostic_on = diagnostic is not None and diagnostic.enabled
    primary_claude = claude is not None and claude.escalation.allows(CLAUDE_PRIMARY_VLM_ROLE)
    gemini = getattr(settings, "gemini_vlm", None)
    primary_gemini = gemini is not None and gemini.enabled and "edit_planner" in gemini.stages
    check_role: tuple[str, str | None] = ("none", None)
    if (
        merged is not None
        and merged.mode == "on"
        and merged.candidate_check == "structured_then_vlm"
    ):
        if primary_claude and claude is not None:
            check_role = (PROVIDER_CLAUDE, claude.escalation.model_id)
        elif primary_gemini and gemini is not None:
            check_role = (PROVIDER_GEMINI, gemini.model)
        else:
            check_role = ("profile_vlm", None)
    # Every other VLM role of the pipeline, so "only the merged call moved" is read off the table
    # and not assumed: the role is served by the profile's own VLM, a named provider, or not run.
    others = (
        verification,
        ("count", "none" if count is None else count.route, None),
        (
            "placement",
            "profile_vlm" if placement is not None and placement.enabled else "none",
            None,
        ),
        ("candidate_check", *check_role),
        (
            "diagnostic",
            diagnostic.provider if diagnostic is not None and diagnostic_on else "none",
            diagnostic.model if diagnostic is not None and diagnostic_on else None,
        ),
    )
    # Decisions 454, 456: a route A served by Gemini is a paid cloud role of its own; the table
    # names it so a report never reads its picks as the default route's (Qwen) evidence. The two
    # merged-call arm labels stay as they are: this role does not change which arm answers it.
    pipeline = settings.generation_pipeline
    selection = None if pipeline is None else pipeline.retrieval.concept_selection
    route_a: tuple[tuple[str, str, str | None], ...] = (
        (("concept_select", selection.provider_id, selection.model_id),)
        if selection is not None and selection.provider_id in (PROVIDER_GEMINI, PROVIDER_OPENAI)
        else ()
    )
    if claude is not None and (primary_claude or claude.escalation.primary_vlm_arm.standalone):
        arm = claude.escalation.primary_vlm_arm
        model = claude.escalation.model_id
        planners = (
            (("planner", CLAUDE_PROVIDER_ID, model), ("reader", CLAUDE_PROVIDER_ID, model))
            if arm.standalone
            else (("merged_vlm", CLAUDE_PROVIDER_ID, model),)
        )
        if arm.standalone and selection is not None and not route_a:
            route_a = (("concept_select", selection.provider_id, selection.model_id),)
        return VlmArm(
            ARM_HAIKU_PRIMARY,
            arm.authorizing_decision,
            arm.arm_id,
            arm.max_window_calls,
            (*planners, *others, *route_a),
        )
    role = "merged_vlm" if merged is not None and merged.mode == "on" else "planner"
    planner_provider = PROVIDER_GEMINI if primary_gemini else "profile_vlm"
    planner_model = gemini.model if primary_gemini and gemini is not None else None
    return VlmArm(
        ARM_DEFAULT_ROUTE,
        None,
        None,
        None,
        ((role, planner_provider, planner_model), *others, *route_a),
    )


def row_arm_label(arm: VlmArm, row: Mapping[str, Any]) -> tuple[str, str | None]:
    """The arm a job row belongs to by the route that planned it, with the conflict if any.

    The route comes from the row's planner attribution, not from the profile: only the primary arm
    writes a ``normal`` escalation attempt, so a row authored by Claude through it is Haiku
    evidence and a row with any local or fallback attempt is not. A row with no attribution (the
    job never reached planning) or none authored (a failed job) has no route to contradict and
    keeps its run's label. A contradiction is returned as ``(label by route, code)``.
    """

    attribution = row.get("planner_attribution")
    if attribution is None:
        return arm.arm, None
    # A malformed attribution names no author, so it is read as not the arm route (fail closed).
    fields: Mapping[str, Any] = attribution if isinstance(attribution, Mapping) else {}
    provider = fields.get("planner_provider")
    sequence = fields.get("attempt_sequence")
    entries = (
        [item for item in sequence if isinstance(item, str)] if isinstance(sequence, list) else []
    )
    primary = any(item.startswith(_PRIMARY_ROUTE_ENTRY) for item in entries)
    only_escalation = all(item.startswith(_ESCALATION_ENTRY) for item in entries)
    # The ``escalation:`` entry names the route, not the provider: the deciding attempt's provider
    # says whether Claude made the call. A record written before the field existed has none (legacy)
    # and keeps its reading; a present value that is not Claude is another provider's call.
    deciding = fields.get("deciding_provider")
    claude_decided = deciding is None or same_provider(deciding, PROVIDER_CLAUDE)
    standalone = arm.arm == ARM_HAIKU_PRIMARY and any(
        role == "planner" and provider == PROVIDER_CLAUDE for role, provider, _model in arm.roles
    )
    standalone_sequence = bool(entries) and all(
        item.startswith(f"{PROVIDER_CLAUDE}:") for item in entries
    )
    if standalone and standalone_sequence and provider in _HAIKU_ARM_PROVIDERS and claude_decided:
        by_route = ARM_HAIKU_PRIMARY
    elif provider == "none" and only_escalation:
        # Nothing was authored: a failed job keeps its run's label unless it called the arm route
        # (a non-Claude call through that route is not the Haiku arm).
        if primary:
            by_route = ARM_HAIKU_PRIMARY if claude_decided else ARM_DEFAULT_ROUTE
        else:
            by_route = arm.arm
    elif provider == "claude_haiku" and only_escalation and primary and claude_decided:
        by_route = ARM_HAIKU_PRIMARY
    else:
        by_route = ARM_DEFAULT_ROUTE
    if by_route == arm.arm:
        return by_route, None
    if arm.arm == ARM_HAIKU_PRIMARY:
        claude_only = (
            provider in _HAIKU_ARM_PROVIDERS
            and claude_decided
            and all(item.startswith(_CLAUDE_ENTRIES) for item in entries)
        )
        return by_route, ("route_not_primary" if claude_only else "planner_not_claude")
    return by_route, "route_is_primary"


def arm_row_conflict(arm: VlmArm, row: Mapping[str, Any]) -> str | None:
    """Why a job row contradicts its run's arm, else ``None`` (see ``row_arm_label``)."""

    return row_arm_label(arm, row)[1]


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


class RunArmError(ValueError):
    """A run directory, its arm record and a case's identity do not agree."""


def _read_run_json(path: Path) -> Any:
    try:
        if path.is_symlink() or path.stat().st_size > _MAX_RUN_FILE_BYTES:
            raise RunArmError(f"{path.name} is a link or too large")
        text = path.read_text(encoding="utf-8")
        return loads_bounded(text, max_depth=MAX_STORED_JSON_DEPTH)
    except RunArmError:
        raise
    except (OSError, ValueError):
        raise RunArmError(f"{path.name} is unreadable") from None


def run_arm_identity(run_dir: Path, case_id: str) -> dict[str, Any] | None:
    """The identity ``{vlm_arm, vlm_roles}`` a run directory records for ``case_id``, else ``None``.

    ``None`` means the run predates the label (no ``vlm-arm.json`` and a summary that names no
    arm): an honest ``unlabelled_legacy``. A run with an arm file must have a summary that records
    the same arm and a row for the case stamped with it; a run summary that names an arm without
    the arm file is refused. Nothing here trusts a hand-written field.
    """

    arm_path = run_dir / RUN_ARM_FILE
    summary_path = run_dir / RUN_SUMMARY_FILE
    summary = _read_run_json(summary_path) if summary_path.is_file() else None
    stated = summary.get("vlm_arm") if isinstance(summary, dict) else None
    stated_arm = stated.get("arm") if isinstance(stated, dict) else None
    if not arm_path.is_file():
        if stated_arm in {ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE}:
            raise RunArmError("the run summary names an arm but the run has no vlm-arm.json")
        return None
    record = _read_run_json(arm_path)
    if (
        not isinstance(record, dict)
        or record.get("arm") not in {ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE}
        or (record["arm"] == ARM_HAIKU_PRIMARY) != ("authorizing_decision" in record)
    ):
        raise RunArmError("vlm-arm.json is not an arm record")
    try:
        roles_ok = arm_roles_of({"vlm_roles": record.get("roles")}) is not None
    except ValueError:
        roles_ok = False
    if not roles_ok:
        raise RunArmError("vlm-arm.json has no valid role table")
    if not isinstance(summary, dict) or summary.get("vlm_arm") != record:
        raise RunArmError("the run summary does not record the run's arm")
    rows = summary.get("cases")
    row = None
    if isinstance(rows, list):
        row = next(
            (item for item in rows if isinstance(item, dict) and item.get("case_id") == case_id),
            None,
        )
    if row is None or row.get("vlm_arm") != record["arm"]:
        raise RunArmError("the run has no row of this case in the run's arm")
    return {"vlm_arm": record["arm"], "vlm_roles": record["roles"]}


def bound_identity(
    identity: Mapping[str, Any], run_arm: Mapping[str, Any] | None, *, require_claim: bool
) -> dict[str, Any]:
    """A case identity made consistent with its run's recorded arm, or refused.

    ``run_arm`` is ``run_arm_identity``'s result. A hand-written ``vlm_arm`` or ``vlm_roles`` must
    equal it; without a run record any arm other than ``unlabelled_legacy`` is unverifiable and
    refused. The blind-page generator fills the fields (``require_claim`` false); the unblinder
    requires the key to state them already, so a key that dropped the label is refused.
    """

    if run_arm is None:
        if identity.get("vlm_arm", ARM_UNLABELLED) != ARM_UNLABELLED or "vlm_roles" in identity:
            raise RunArmError("the case names an arm that no run record backs")
        return dict(identity)
    for field in ("vlm_arm", "vlm_roles"):
        if field in identity and identity[field] != run_arm[field]:
            raise RunArmError(f"the case's {field} contradicts its run's recorded arm")
        if require_claim and field not in identity:
            raise RunArmError(f"the case omits {field} although its run recorded an arm")
    return {**identity, **run_arm}


__all__ = [
    "ARM_DEFAULT_ROUTE",
    "ARM_HAIKU_BANNER",
    "ARM_HAIKU_PRIMARY",
    "ARM_LABELS",
    "ARM_UNLABELLED",
    "RUN_ARM_FILE",
    "RUN_SUMMARY_FILE",
    "RunArmError",
    "VlmArm",
    "arm_of",
    "arm_roles_of",
    "arm_row_conflict",
    "bound_identity",
    "row_arm_label",
    "run_arm_identity",
    "vlm_arm_from_settings",
]
