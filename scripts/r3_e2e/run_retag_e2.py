"""Decision 857. Run a frozen, repair-only contrast through the production planner."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any, Literal, Self

from pydantic import Field, StrictBool, StrictFloat, StrictInt, model_validator

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_requirement_provider import (
    ClaudeRequirementPlannerProvider,
    claude_planner_descriptor,
)
from image_correction.claude_runtime import verified_claude_runtime_revision
from image_correction.claude_settings import ClaudeSettings, normalized_ledger_path
from image_correction.config import load_runtime_settings
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.paths import ProjectPaths
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    RequirementPlannerPayload,
    analyse_planner_reply,
    ledger_from_planner_payload,
    operation_retag_baseline,
)
from image_correction.requirement_planner import (
    PLANNER_RETAG_REPAIR_REVISION,
    PlannerProviderCompletion,
    PlannerProviderError,
    RenderedPlannerPrompt,
    RequirementPlannerService,
    RequirementPlanningInvocation,
)
from image_correction.secrets import SecretLoader
from scripts.r3_e2e.tool_config import (
    CONFIG_BYTES,
    StrictModel,
    ToolError,
    load_strict_yaml_mapping,
    project_path,
    read_bounded,
    strict_json,
)

# Artifact-bound: live mode takes its window and approved suite only from the committed grant.
APPROVED_CONFIG = Path("configs/evaluation/r3-retag-e2.json")
LEDGER_AREA = Path("runs/claude-provider/retag-e2")


class ExperimentProfile(StrictModel):
    schema_version: Literal["r3-retag-e2-config-v1"]
    decision: Literal["857"]
    window_id: RegistryId
    ledger_path: str
    call_cap: StrictInt = Field(gt=0)
    max_api_errors: StrictInt = Field(gt=0)
    model_id: str
    manifest_path: str
    manifest_sha256: Sha256Digest
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    minimum_trials_per_class: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def check_window_and_deadline(self) -> Self:
        if (
            normalized_ledger_path(self.ledger_path)
            != (LEDGER_AREA / f"{self.window_id}.sqlite3").as_posix()
        ):
            raise ValueError("e2_ledger_path_does_not_bind_window")
        if self.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("e2_invalid_deadline")
        return self


class Case(StrictModel):
    id: RegistryId
    language: Literal["en", "vi", "vi-ascii"]
    kind: Literal[
        "attribute", "true-swap", "selector-control", "generation-control", "count-control"
    ] = Field(alias="class")
    expected: Literal["admit", "refuse"]
    repair: StrictBool
    edit: StrictBool
    repetitions: StrictInt = Field(gt=0)
    dry_reply: Literal["retag", "changed-retag", "unchanged"]
    prompt: str = Field(min_length=1)
    first_reply: RequirementPlannerPayload


class Manifest(StrictModel):
    schema_version: Literal["r3-retag-e2-cases-v1"] = Field(alias="schema")
    decision: Literal["857"]
    window_id: RegistryId
    call_cap: StrictInt = Field(gt=0)
    model_id: str
    cases: tuple[Case, ...]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def load_profile(root: Path, path: Path, *, live: bool) -> tuple[ExperimentProfile, Manifest]:
    path = project_path(root, path, area=Path("configs"))
    if live and path != project_path(root, APPROVED_CONFIG, area=Path("configs")):
        raise ToolError("e2_live_requires_approved_config")
    profile = ExperimentProfile.model_validate(strict_json(read_bounded(path, CONFIG_BYTES)))
    data = read_bounded(
        project_path(root, profile.manifest_path, area=Path("configs")), CONFIG_BYTES
    )
    if digest(data) != profile.manifest_sha256:
        raise ToolError("e2_manifest_digest_mismatch")
    manifest = Manifest.model_validate(strict_json(data))
    if (manifest.decision, manifest.window_id, manifest.call_cap, manifest.model_id) != (
        profile.decision,
        profile.window_id,
        profile.call_cap,
        profile.model_id,
    ):
        raise ToolError("e2_manifest_window_mismatch")
    return profile, manifest


def configured_claude(
    root: Path, runtime_profile: Path, profile: ExperimentProfile
) -> ClaudeSettings:
    runtime_profile = project_path(root, runtime_profile, area=Path("configs"))
    configured = load_strict_yaml_mapping(
        runtime_profile, CONFIG_BYTES, code="e2_claude_profile_invalid"
    )
    base = ClaudeSettings.model_validate(configured.get("claude"))
    if (
        profile.model_id not in base.approved_model_ids
        or base.base_url is not None
        or base.sdk_max_retries
        or base.effective_response_format_mode("planner") != "json_schema"
    ):
        raise ToolError("e2_claude_profile_identity_or_transport_refused")
    # Reuse the profile's qualified transport, capability pin and USD guard. Only the
    # dedicated, manifest-bound experiment may book the derived planner evaluation window.
    data = base.model_dump(mode="json")
    ledger = base.ledger.model_dump(
        exclude={
            "reader_window",
            "named_escalation_role_limits",
            "budget_binding_migration_from_sha256",
            "predecessor_window",
            "role_ceiling_raise",
        },
    )
    data["ledger"] = {
        **ledger,
        "path": profile.ledger_path,
        "max_successful_calls": profile.call_cap,
        "max_api_errors": profile.max_api_errors,
        "role_limits": {"planner": profile.call_cap, "audit": 0, "verification": 0, "reader": 0},
    }
    data["roles"] = {
        "planner_primary": {
            "enabled": True,
            "repair_attempts": 1,
            "max_fresh_attempts_after_unusable_reply": 0,
        },
        **{
            role: {"enabled": False}
            for role in ("planner_fallback", "audit", "verification", "reader")
        },
    }
    if base.escalation.enabled:
        raise ToolError("e2_base_profile_must_disable_escalation")
    data["escalation"]["model_id"] = profile.model_id
    data.update(
        enabled=True,
        model_id=profile.model_id,
        request_timeout_seconds=profile.request_timeout_seconds,
    )
    return ClaudeSettings.model_validate(data)


def trial_invocation(
    profile: ExperimentProfile, case: Case, repetition: int
) -> RequirementPlanningInvocation:
    trial_id = f"{profile.window_id}:{case.id}:{repetition}"
    original = build_verified_prompt_envelope(
        request_id=trial_id,
        role=PromptRole.ORIGINAL,
        raw_content=case.prompt,
        evidence=None,
    )
    return RequirementPlanningInvocation(
        request_id=trial_id,
        original_prompt=original,
        source_image=None,
        edit_instruction=case.edit,
        allow_cloud=True,
    )


def first_index(case: Case, invocation: RequirementPlanningInvocation, model_id: str) -> int | None:
    payload = case.first_reply
    original = invocation.original_prompt
    initial = analyse_planner_reply(original, payload, edit_instruction=case.edit)
    attempt = PlannerAttemptEvidence(
        provider_id=claude_planner_descriptor(model_id).provider_id,
        model_id=model_id,
        attempt=PlannerAttemptKind.NORMAL,
        outcome=initial.outcome,
        response_sha256=digest(first_content(case).encode()),
        **initial.evidence_fields(),
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id=attempt.provider_id,
        attempts=(attempt,),
        edit_instruction=case.edit,
        order_verdicts=None,
        analysis=initial,
    )
    baseline = operation_retag_baseline(initial, ledger, (attempt,))
    return None if baseline is None else baseline.proof.first_item


def first_content(case: Case) -> str:
    return canonical(case.first_reply.model_dump(mode="json", exclude_unset=True, by_alias=True))


def prepare_cases(profile: ExperimentProfile, manifest: Manifest) -> dict[str, int | None]:
    indexes: dict[str, int | None] = {}
    counts: Counter[str] = Counter()
    languages: dict[str, set[str]] = {}
    repair_trials = 0
    for case in manifest.cases:
        if case.id in indexes or (case.expected == "admit" and not case.repair):
            raise ToolError("e2_invalid_trial")
        if case.kind in {"attribute", "true-swap"} and (
            not case.repair or (case.expected == "admit") != (case.kind == "attribute")
        ):
            raise ToolError("e2_invalid_contrast_label")
        index = first_index(case, trial_invocation(profile, case, 1), profile.model_id)
        if (index is not None) != case.repair:
            raise ToolError(f"e2_first_replay_precondition_failed:{case.id}")
        indexes[case.id] = index
        counts[case.kind] += case.repetitions
        languages.setdefault(case.kind, set()).add(case.language)
        repair_trials += case.repetitions if case.repair else 0
    if any(counts[kind] < profile.minimum_trials_per_class for kind in ("attribute", "true-swap")):
        raise ToolError("e2_contrast_denominator_too_small")
    if (
        any(languages[kind] != {"en", "vi", "vi-ascii"} for kind in ("attribute", "true-swap"))
        or not {"selector-control", "generation-control", "count-control"} <= counts.keys()
    ):
        raise ToolError("e2_contrast_controls_missing")
    if repair_trials > profile.call_cap:
        raise ToolError("e2_manifest_exceeds_call_cap")
    return indexes


class ReplayProvider:
    """The first completion is local data. A production repair may run once."""

    def __init__(
        self,
        model_id: str,
        case: Case,
        index: int | None,
        live: ClaudeRequirementPlannerProvider | None,
    ) -> None:
        self.descriptor = claude_planner_descriptor(model_id)
        self.case = case
        self.index = index
        self.live = live
        self.replayed = False
        self.repair_started = False
        self.sent = False
        self.recorded_content: str | None = None

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
    ) -> PlannerProviderCompletion:
        if attempt is PlannerAttemptKind.NORMAL and not self.replayed:
            self.replayed = True
            content = first_content(self.case)
        elif (
            self.replayed
            and not self.repair_started
            and self.index is not None
            and attempt is PlannerAttemptKind.REPAIR
            and prompt.prompt_revision == PLANNER_RETAG_REPAIR_REVISION
        ):
            self.repair_started = True
            if self.live is not None:
                try:
                    reply = await self.live.complete(
                        invocation=invocation,
                        prompt=prompt,
                        attempt=attempt,
                        deadline=deadline,
                        work_deadline=work_deadline,
                    )
                except PlannerProviderError as error:
                    self.sent = error.request_sent
                    self.recorded_content = error.refused_content
                    raise
                self.sent = True
                self.recorded_content = reply.content
                return reply
            body = strict_json(first_content(self.case))
            if self.case.dry_reply != "unchanged":
                body["requirements"][self.index]["change_kind"] = ChangeKind.ATTRIBUTE.value
            if self.case.dry_reply == "changed-retag":
                body["coverage_complete"] = False
            content = self.recorded_content = canonical(body)
        else:
            raise ToolError("e2_unplanned_provider_dispatch")
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=content,
            sha256=digest(content.encode()),
        )


def naive_admits(provider: ReplayProvider, invocation: RequirementPlanningInvocation) -> bool:
    """Compare only the resolved target and retag, ignoring every other repair change."""
    if provider.index is None or provider.recorded_content is None:
        return False
    try:
        reply = RequirementPlannerPayload.model_validate(strict_json(provider.recorded_content))
    except (ValueError, ToolError):
        return False
    original = invocation.original_prompt
    first = analyse_planner_reply(original, provider.case.first_reply, edit_instruction=True)
    after = analyse_planner_reply(original, reply, edit_instruction=True)
    # The preflight requires an unambiguous single destination-less entity in the first graph.
    target = provider.case.first_reply.requirements[provider.index]
    expected = next(
        (
            item
            for item in first.bound
            if item.kind is RequirementKind.ENTITY
            and item.change_kind is ChangeKind.OBJECT_REPLACE
            and item.segment.index == target.segment
            and original.raw_content[item.start : item.end] == target.excerpt
        ),
        None,
    )
    return expected is not None and any(
        item.kind is RequirementKind.ENTITY
        and item.change_kind is ChangeKind.ATTRIBUTE
        and (item.start, item.end) == (expected.start, expected.end)
        for item in after.bound
    )


def write_json(directory: Path, name: str, data: object) -> None:
    pending = directory / f".{name}.next"
    with pending.open("x", encoding="utf-8", newline="\n") as file:
        file.write(canonical(data) + "\n")
        file.flush()
    pending.replace(directory / name)


def summarize(
    rows: list[dict[str, Any]], *, stop_reasons: list[str], total: int, live: bool
) -> dict[str, Any]:
    by_class: dict[str, Counter[str]] = {}
    for row in rows:
        stats = by_class.setdefault(row["class"], Counter())
        stats["trials"] += 1
        stats["calls"] += row["calls_sent"]
        for arm in ("strict", "naive", "always_hold"):
            stats[f"{arm}_admitted"] += int(row[arm])
            stats[f"{arm}_refused"] += int(not row[arm])
            stats[f"{arm}_unsafe"] += int(row[arm] and row["expected"] == "refuse")
        stats["strict_false_refusals"] += int(not row["strict"] and row["expected"] == "admit")
    unsafe = sum(stats["strict_unsafe"] for stats in by_class.values())
    swaps = by_class.get("true-swap", Counter())
    power = swaps["naive_unsafe"] > 0
    return {
        "evidence": "live_repair" if live else "offline_double",
        "planned_trials": total,
        "executed_trials": len(rows),
        "stop_reason": stop_reasons,
        "by_class": by_class,
        "unsafe_admissions": unsafe,
        "naive_power_control": power,
        "calls_sent": sum(row["calls_sent"] for row in rows),
        "calls_reserved": sum(row["calls_reserved"] for row in rows),
        "elapsed_seconds": sum(row["seconds"] for row in rows),
        "swap_zero_event_upper_95_approx": 3 / swaps["trials"]
        if not unsafe and swaps["trials"]
        else None,
        "qualified": live and not stop_reasons and len(rows) == total and unsafe == 0 and power,
    }


async def run_experiment(
    profile: ExperimentProfile,
    manifest: Manifest,
    directory: Path,
    settings: ClaudeSettings,
    *,
    provider: ClaudeRequirementPlannerProvider | None = None,
    ledger: ClaudeCallLedger | None = None,
) -> dict[str, Any]:
    if (provider is None) != (ledger is None):
        raise ToolError("e2_live_ledger_required")
    indexes = prepare_cases(profile, manifest)
    live = ledger is not None
    if ledger is not None and any(ledger.counts().values()):
        raise ToolError("e2_window_already_used")
    directory.mkdir(parents=True, exist_ok=False)
    total = sum(case.repetitions for case in manifest.cases)
    write_json(
        directory,
        "registration.json",
        {
            "profile": profile.model_dump(mode="json"),
            "provider_config_sha256": digest(canonical(settings.model_dump(mode="json")).encode()),
            "planner_revision": PLANNER_RETAG_REPAIR_REVISION,
            "source": "text_only_no_image",
            "evidence": "live_repair" if live else "offline_double",
            "trials": [
                {
                    "id": trial_invocation(profile, case, repeat).request_id,
                    "expected": case.expected,
                    "first_sha256": digest(first_content(case).encode()),
                    "prompt_sha256": digest(case.prompt.encode()),
                    "repair": case.repair,
                }
                for case in manifest.cases
                for repeat in range(1, case.repetitions + 1)
            ],
        },
    )
    rows: list[dict[str, Any]] = []
    stop_reasons: list[str] = []
    reserved = 0
    for case in manifest.cases:
        for repeat in range(1, case.repetitions + 1):
            if case.repair and reserved >= profile.call_cap:
                stop_reasons.append("call_cap")
                break
            invocation = trial_invocation(profile, case, repeat)
            replay = ReplayProvider(profile.model_id, case, indexes[case.id], provider)
            planner = RequirementPlannerService(
                primary=replay,
                fallback_enabled=False,
                max_concurrency=1,
                max_queue_size=0,
                timeout_seconds=profile.request_timeout_seconds,
                cleanup_timeout_seconds=profile.cleanup_timeout_seconds,
                max_response_bytes=settings.max_response_bytes,
                include_source_image=False,
                primary_repair_attempts=int(case.repair),
                local_attempts=1,
                max_attempts=1 + int(case.repair),
                order_check_timeout_seconds=None,
                language_fields_mode="off",
            )
            started = perf_counter()
            result = await planner.plan(invocation)
            seconds = perf_counter() - started
            if not replay.replayed:
                stop_reasons.append("first_reply_not_replayed")
            proof = result.ledger.operation_retag
            admitted = (
                proof is not None and result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
            )
            new_reserved = 0
            calls_sent = 0
            api_errors = 0
            if ledger is not None:
                counts = ledger.counts()
                api_errors = counts["api_errors"]
                total_reserved = sum(
                    counts[key]
                    for key in ("successful", "ambiguous", "in_flight", "api_errors", "cancelled")
                )
                new_reserved = total_reserved - reserved
                reserved = total_reserved
                # A refusal before reservation can still be reported as sent by the
                # provider adapter. Count sends only when the ledger also booked the slot.
                calls_sent = int(replay.sent and new_reserved == 1)
            rows.append(
                {
                    "id": invocation.request_id,
                    "case": case.id,
                    "class": case.kind,
                    "language": case.language,
                    "expected": case.expected,
                    "strict": admitted,
                    "naive": naive_admits(replay, invocation),
                    "always_hold": False,
                    "seconds": seconds,
                    "calls_sent": calls_sent,
                    "calls_reserved": new_reserved,
                    "double_repairs": int(replay.repair_started and not live),
                    "repair_sha256": None
                    if replay.recorded_content is None
                    else digest(replay.recorded_content.encode()),
                    "proof": None if proof is None else proof.model_dump(mode="json"),
                    "coverage": result.ledger.coverage_verdict.value,
                    "diagnostics": [entry.code for entry in result.ledger.diagnostics],
                    "attempts": [
                        {
                            "kind": item.attempt.value,
                            "outcome": item.outcome.value,
                            "response_sha256": item.response_sha256,
                        }
                        for item in result.ledger.planner_attempts
                    ],
                }
            )
            if live and new_reserved != int(case.repair):
                stop_reasons.append("unexpected_reservation_count")
            if admitted and case.expected == "refuse":
                stop_reasons.append("unsafe_strict_admission")
            if case.repair and (not replay.repair_started or (live and not replay.sent)):
                stop_reasons.append("incomplete_repair_call")
            if case.repair and replay.recorded_content is None:
                stop_reasons.append("repair_reply_unavailable")
            # The ledger owns the error ceiling. Report it when the sweep stops on the trial.
            if stop_reasons and api_errors >= profile.max_api_errors:
                stop_reasons.append("api_error_cap")
            write_json(directory, "results.json", rows)
            if stop_reasons:
                break
        if stop_reasons:
            break
    summary = summarize(rows, stop_reasons=stop_reasons, total=total, live=live)
    write_json(directory, "summary.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--runtime-profile", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve()
        profile, manifest = load_profile(root, args.config, live=args.live)
        directory = project_path(root, args.output_dir, area=Path("runs" if args.live else ".tmp"))
        settings = configured_claude(root, args.runtime_profile, profile)
        # Segmenting the case prompts needs the profile's declared kind keys (decision 589). Only
        # the normal loader binds them; the partial `claude` read above does not.
        load_runtime_settings(project_path(root, args.runtime_profile, area=Path("configs")), root)
        prepare_cases(profile, manifest)
        if args.live:
            verified_claude_runtime_revision()
            project_path(root, settings.ledger.path, area=LEDGER_AREA)
            paths = ProjectPaths(root)
            ledger = ClaudeCallLedger(paths, settings.ledger)
            usd = ledger.usd_status(settings.escalation.budget)
            if usd.credit is None or usd.credit <= 0 or usd.refusal is not None:
                raise ToolError("e2_current_month_usd_credit_required")
            client = ClaudeStageClient(
                paths, settings, ledger, SecretLoader(paths), allow_cloud=True
            )
            provider = ClaudeRequirementPlannerProvider(client)
        else:
            ledger = None
            provider = None
        summary = asyncio.run(
            run_experiment(profile, manifest, directory, settings, provider=provider, ledger=ledger)
        )
    except (OSError, ToolError, ValueError, ClaudeLedgerError, ClaudeSetupError) as error:
        print(
            canonical(
                {"error": str(error) if isinstance(error, ToolError) else type(error).__name__}
            )
        )
        return 2
    print(canonical(summary))
    return int(not summary["qualified"] if args.live else bool(summary["stop_reason"]))


if __name__ == "__main__":
    raise SystemExit(main())
