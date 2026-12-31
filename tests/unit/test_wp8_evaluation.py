"""WP8 offline run tests: freeze, profiles, planning units, receipts, debits and seal.

Everything runs on CPU in a project-local copy of ``configs/`` and ``prompts/``. No
model, provider, GPU, network or durable correction service runs here; durable job
states are typed inputs, and reviewer files are test-owned documents.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import shutil
import sys
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml

import image_correction
from image_correction import wp8_grounding
from image_correction.config import load_runtime_settings
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.evaluation_cases import load_evaluation_suite
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    NO_VERIFICATION_REPLAY_SEAM,
    PHASE_NOT_REACHED,
    QWEN_MAIN_ONLY_REASON,
    QWEN_REQUALIFICATION_FAILED,
    REFERENCES_UNSUPPORTED,
    STALE_QWEN_REASON,
    SUITE_ID,
    ActualLane,
    Disposition,
    EditorFamily,
    GenerationPhase,
    Lane,
    MatrixSlot,
    Outcome,
    PlacementPhase,
    ReferenceVariant,
    RowKey,
    Stratum,
    ThinkingArm,
    parse_wp8_settings,
)
from image_correction.wp8_evaluation import (
    DILATION_SELECTION_NAME,
    FORKABLE_REVIEW_REASON,
    PLAN_DECISION_ABSENT,
    PLAN_NOT_AUTHORIZED,
    QWEN_ADMISSION_NOT_REACHED,
    QWEN_PLANNING_IDENTITY_DIFFERS,
    QWEN_PROFILE_INVALID,
    UNMAPPED_JOB_STATE,
    ForkRecord,
    FrozenRun,
    ProfileRole,
    RunStore,
    UnitPlanRecord,
    WP8EvaluationError,
    actual_lane_for,
    admit_qwen,
    all_slots,
    append_receipt,
    bind_comparison,
    case_unit_request,
    decision_expectation,
    final_outcome,
    fork_expectation,
    fork_record,
    load_frozen_run,
    load_ledger,
    load_qwen_admission,
    load_receipts,
    load_supplement,
    load_unit_plan,
    make_row,
    owned_listener,
    parse_candidate_review,
    parse_fork_packet,
    parse_plan_decision,
    persist_debit,
    plan_outcome,
    plan_receipt,
    planning_identity,
    prepare_run,
    qwen_phase_status,
    record_phase,
    row_job_id,
    row_profile_id,
    score_path,
    seal_editor_families,
    seal_run,
    select_dilation,
    supplement_unit_request,
    unit_id_for,
    url_origin,
    validate_fork_packet,
    validate_plan_decision,
    validate_route_profile,
    validate_run,
    verify_family_seal,
    write_fork_record,
    write_review_request,
    write_unit_plan,
)
from tests.config_factories import keep_unchanged_off_payload
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import copy_tracked_tree

WORKTREE = Path(__file__).resolve().parents[2]
SETTINGS_PATH = "configs/evaluation/wp8.test.yaml"
SDXL = "sdxl-images-edit"
FLUX = "flux2-klein-images-edit"
QWEN_ROUTE = "qwen-image-images-edit"
PLANNER = "planner-only"
ROUTE_PROFILES = {
    SDXL: "configs/evaluation/wp8-sdxl.local.yaml",
    FLUX: "configs/evaluation/wp8-flux2.local.yaml",
}
FLUX_REFERENCE_PROFILE = "configs/evaluation/wp8-flux2-reference.local.yaml"
NOW = datetime(2026, 10, 3, 12, 0, tzinfo=UTC)
CAPABILITY = "test-capability"
QWEN_PROVIDER = "configured_vision"
QWEN_MODEL = "qwen35-2b"
SIMULATOR = "claude-opus-5-5"
DIGEST = "a" * 64


def test_suite_imports_this_worktree_source() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(WORKTREE / "src")


@pytest.mark.parametrize("decision", ["accept", "reject"])
def test_fork_packet_refuses_an_f4_placement_decision(decision: str) -> None:
    # The shared operator parser also decodes F4 accept/reject packets; WP8 must refuse them.
    data = json.dumps(
        {
            "schema_version": "correction-placement-decision-v1",
            "proposal_id": "proposal-1",
            "proposal_sha256": "a" * 64,
            "decision": decision,
        }
    ).encode()
    with pytest.raises(WP8EvaluationError, match="reviewer fork packet is invalid"):
        parse_fork_packet(data, max_bytes=65_536)


class _NoAliasDumper(yaml.SafeDumper):  # type: ignore[misc]  # PyYAML is untyped
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _dump(value: object) -> bytes:
    return cast(
        str, yaml.dump(value, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True)
    ).encode()


def dev_payload(root: Path) -> dict[str, Any]:
    loaded = yaml.safe_load((root / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def single_route(
    payload: dict[str, Any], route_id: str, *, references: bool = False
) -> dict[str, Any]:
    """Derive the PM's selected-B single-route profile shape from dev.yaml (test-owned)."""

    raw = copy.deepcopy(payload)
    editor = raw["editor"]
    editor["openai_images_routes"] = {route_id: editor["openai_images_routes"][route_id]}
    qwen = route_id == QWEN_ROUTE
    editor["services"] = {
        name: service
        for name, service in editor["services"].items()
        if name == route_id
        or (
            service["protocol"] == "project_editor_v1"
            and (qwen or service["backend"] != "qwen_image_2_1")
        )
    }
    correction = raw["correction"]
    correction["candidate_policy"] = {
        "fallback_service_ids": (),
        "mode": "single",
        "ordered_service_ids": [route_id],
    }
    # WP8 keeps candidate review human (R3-AUTO-MODE: dev.yaml itself is automatic).
    review = correction["review"]
    review["mode"] = "policy_selectable"
    review.pop("automatic_protected_evidence", None)
    review.pop("automatic_global_pass", None)
    review.pop("automatic_plural_approval", None)
    review.pop("automatic_add", None)
    review.pop("automatic_count_removal", None)
    without_partial_results(raw)  # a partial result needs the automatic review mode
    # Without automatic count reading one object kind is placed (I1, decision 282b), so
    # the frozen WP8 deadlines keep the single-kind 240 s planning stage.
    raw["placement_planning"]["max_placements_per_audit"] = 1
    correction["service"]["planning_timeout_seconds"] = 240.0
    for field in ("technical_verification", "preservation"):
        correction[field] = {route_id: correction[field][route_id]}
    # Decision 301d: every verified route has its own edit-batching maximum.
    batching = correction["edit_batching"]["max_edits_per_request_by_route"]
    correction["edit_batching"]["max_edits_per_request_by_route"] = {route_id: batching[route_id]}
    # R-024/R-172: dev.yaml now runs the Qwen and FLUX routes native_only, but the WP8
    # harness freezes a 0-px, 0-feather deterministic-composite baseline, so the
    # test-owned single-route profile selects that strategy explicitly.
    correction["preservation"][route_id] = {
        "strategy": "deterministic_composite",
        "inner_feather_px": 0,
        "png_compress_level": 6,
        "max_feather_pixel_passes": 1073741824,
        "candidate_color_metadata": "untagged",
        "restore_resample": "bicubic",
        "mask_dilation_px": 0,
        "mask_dilation_scope": "all",
        "max_resolution": None,
        "source_resample": "bicubic",
        "keep_unchanged": keep_unchanged_off_payload(),
    }
    if qwen:
        # The decision-131 Qwen route sends no references (decision 73: not qualified),
        # and its candidate stage covers the 1080 s Images Edit bound plus support and
        # cleanup (the config validator requires it).
        editor["openai_images_routes"][route_id]["max_reference_images"] = 0
        correction["service"]["candidate_timeout_seconds"] = 1800.0
        # S2: the drain covers the longer candidate stage.
        raw["scaling"]["drain_deadline_seconds"] = 1800
        # Decision 282c: each edit round needs its own 1080 s editor budget; the WP8
        # harness evaluates one candidate, so one round keeps the 1800 s stage valid.
        raw["execution"]["max_edit_rounds"] = 1
    if references:
        binding = editor["openai_images_routes"][route_id]
        binding.update(
            max_reference_images=1,
            prompt_projection="flux_reference_compact_v2",
            reference_max_pixels=65_536,
            reference_size_policy="one_size",
            max_raw_reference_pixels=1_048_576,
        )
        # R3-A1: a route's projection must be one its managed listener accepts; dev's
        # listener keeps the v1 list its evidence binds, so the reference profile
        # widens it to the position-indexed v2 projection the route now selects.
        editor["local_services"]["flux2-klein"].update(
            prompt_projections=[
                "flux_correction_compact_v1",
                "flux_reference_compact_v2",
            ],
            reference_evaluation_enabled=True,
            reference_hard_limit=1,
            reference_soft_limit=1,
            max_total_reference_pixels=65_536,
            max_pixels_per_reference=65_536,
            reference_size_policy="one_size",
            worker_max_frame_bytes=536_870_912,
        )
        editor["services"]["flux2-klein"]["reference_evaluation_enabled"] = True
    return raw


def write_route_profiles(root: Path) -> list[str]:
    payload = dev_payload(root)
    written = []
    for route_id, relative in ROUTE_PROFILES.items():
        (root / relative).write_bytes(_dump(single_route(payload, route_id)))
        written.append(relative)
    (root / FLUX_REFERENCE_PROFILE).write_bytes(_dump(single_route(payload, FLUX, references=True)))
    written.append(FLUX_REFERENCE_PROFILE)
    return written


def block_c2(raw: dict[str, Any]) -> None:
    raw["c2"] = {
        "disposition": "blocked",
        "accepted_revision": None,
        "initial_placement_policy": "review_required",
    }


def write_settings(
    root: Path,
    mutate: Callable[[dict[str, Any]], None] | None = None,
    *,
    blocked_c2: bool = True,
) -> None:
    """Write the run profile from the tracked example.

    The tracked example binds the merged, accepted C2 (V09). The default fixture still
    configures the BLOCKED branch, which the contract keeps as a fail-closed choice, so
    most phase tests use the 44-row sheet; ``blocked_c2=False`` runs the example's
    accepted branch, which has its own freeze, grounding and continuation tests.
    """

    raw = yaml.safe_load((root / "configs/evaluation/wp8.example.yaml").read_text(encoding="utf-8"))
    if blocked_c2:
        block_c2(raw)
    if mutate is not None:
        mutate(raw)
    target = root / SETTINGS_PATH
    target.unlink(missing_ok=True)
    target.write_bytes(_dump(raw))


QWEN_PROFILE = "configs/evaluation/wp8-qwen.local.yaml"


def include_qwen(raw: dict[str, Any]) -> None:
    """Decision 131 include mode, configured exactly as the example's comment says."""

    raw["authority"]["qwen_selection_decision"] = "131"
    raw["qwen_mode"] = "include_after_requalification"
    qwen = raw["routes"][2]
    qwen["runtime_profile"] = QWEN_PROFILE
    qwen["owned_services"] = [
        {
            "command": "editor-serve",
            "service_id": "qwen-image-editor",
            "readiness_base_url": "http://127.0.0.1:8102",
        },
        {
            "command": "sam3-serve",
            "service_id": None,
            "readiness_base_url": "http://127.0.0.1:8090",
        },
        {
            "command": "correction-serve",
            "service_id": None,
            "readiness_base_url": "http://127.0.0.1:8070",
        },
    ]
    raw["budget"]["phase_caps"]["qwen_image_2_1"] = {
        "initial": 7,
        "placement": 0,
        "diagnostic": 0,
        "cancel_probe": 0,
        "dilation": 0,
    }
    raw["budget"]["max_generation_invocations"] = 51


def write_qwen_profile(root: Path, mutate: Callable[[dict[str, Any]], None] | None = None) -> None:
    raw = single_route(dev_payload(root), QWEN_ROUTE)
    if mutate is not None:
        mutate(raw)
    target = root / QWEN_PROFILE
    target.unlink(missing_ok=True)
    target.write_bytes(_dump(raw))


@pytest.fixture
def wp8_root(project_tmp: Path) -> Iterator[Path]:
    root = project_tmp / "wp8-project"
    root.mkdir()
    for directory in ("configs", "prompts"):
        copy_tracked_tree(WORKTREE, root, directory)
    write_route_profiles(root)
    write_settings(root)
    try:
        yield root
    finally:
        shutil.rmtree(project_tmp)


def prepare(
    root: Path,
    run_id: str = "t1",
    checker: Callable[[str], dict[str, object]] | None = None,
) -> FrozenRun:
    return prepare_run(
        root,
        SETTINGS_PATH,
        run_id,
        verify_fixture_bytes=False,
        evidence_checker=checker,
        now=lambda: NOW,
    )


def slug(
    case: str,
    route: str,
    *,
    variant: str = "N",
    stratum: str = "main",
    arm: str = "off",
    phase: str = "initial",
    px: int = 0,
) -> str:
    return f"{stratum}--{case}--{variant}--{route}--{arm}--{phase}--{px}px"


def main_unit(case: str) -> str:
    return f"plan--{SUITE_ID}--{case}"


def receipts(run: FrozenRun, row: str) -> list[Any]:
    return [record for _, _, record in load_receipts(run.store, row)]


def plan_unit(
    run: FrozenRun,
    unit_id: str,
    *,
    state: str = "awaiting_plan_review",
    reason: str | None = None,
    bundle: bytes | None = b'{"bundle":"test-owned"}',
    audit_plan: str | None = DIGEST,
    reason_codes: tuple[str, ...] = (),
    evidence_bytes: bytes | None = None,
) -> UnitPlanRecord:
    """A settled shared planning job as the live phase records it (typed input).

    ``evidence_bytes`` copies a real gate outcome as the job's planning evidence;
    otherwise a test-owned stand-in carries ``reason_codes`` only.
    """

    unit = run.unit(unit_id)
    bundle_path = bundle_sha = None
    if bundle is not None:
        stored = run.store.create_bytes(f"plan/{unit_id}.bundle.json", bundle)
        bundle_path, bundle_sha = stored.relative_path, stored.sha256
    evidence_path = f"plan/{unit_id}.evidence.json"
    if (
        evidence_bytes is None
        and state == "needs_review"
        and reason == FORKABLE_REVIEW_REASON
        and not reason_codes
    ):
        # Explicit labelled trusted-ledger/audit-failure input, rather than a
        # success-shaped source offer based on an empty evidence object.
        ledger = annotated_model_ledger(
            build_prompt_envelope(
                prompt_id=f"{unit.job_id}-original",
                role=PromptRole.ORIGINAL,
                raw_content="entity:cup",
                declared_format=PromptFormat.TAGS,
            ),
        )
        restored = RequirementLedger.model_validate_json(ledger.model_dump_json())
        assert restored.status is LedgerStatus.COMPLETE
        assert restored.coverage_verdict is CoverageVerdict.TRUSTED
        evidence_bytes = (
            PreEditorOutcome(
                request_id=unit.job_id,
                status=PreEditorStatus.NEEDS_REVIEW,
                reason_codes=("audit_execution_failed",),
                ledger=ledger,
                ledger_sha256=ledger.sha256,
            )
            .model_dump_json()
            .encode()
        )
    evidence = (
        run.store.create_json(evidence_path, {"reason_codes": list(reason_codes)})
        if evidence_bytes is None
        else run.store.create_bytes(evidence_path, evidence_bytes)
    )
    record = UnitPlanRecord(
        schema_version="r2-wp8-unit-plan-v1",
        run_id=run.run_id,
        unit_id=unit_id,
        job_id=unit.job_id,
        profile_id=unit.profile_id,
        state=state,
        reason_code=reason,
        etag="c" * 64,
        bundle_sha256=bundle_sha,
        bundle_path=bundle_path,
        planning_evidence_sha256=evidence.sha256,
        planning_evidence_path=evidence.relative_path,
        audit_plan_sha256=audit_plan,
        recommendation="edit",
        expectation_status="scored",
        missing_expectations=(),
        mismatched_expectations=(),
        route_safe=True,
        planning_seconds=12.5,
        submitted_at="2026-10-03T12:00:00+00:00",
        settled_at="2026-10-03T12:01:00+00:00",
    )
    write_unit_plan(run, record)
    return record


def packet_payload(
    expectation: dict[str, object],
    *,
    source: str = "qwen_live_parent",
    provider: str = QWEN_PROVIDER,
    model: str = QWEN_MODEL,
) -> dict[str, object]:
    bound = (
        "lineage_id",
        "parent_job_id",
        "parent_actor_id",
        "parent_expected_etag",
        "parent_evidence_sha256",
        "child_job_id",
        "child_output_dir",
        "child_idempotency_key",
        "explicit_reference_ids",
        "reference_bundle_path",
        "service_id",
        "capability_id",
    )
    return {
        "schema_version": "correction-reviewed-fork-v1",
        "fork_confirmed": True,
        "reviewed_plan_confirmed": True,
        "rights_confirmed": True,
        **{name: expectation[name] for name in bound},
        "plan_source": source,
        "planner_provider_id": provider,
        "planner_model_id": model,
        "reviewer_id": "test-reviewer",
        "reviewed_at": "2026-10-03T12:05:00+00:00",
        "reviewed_plan": {
            "edits": [{"id": "edit-test", "reference_ids": [], "preserve_content": ["Keep scene."]}]
        },
    }


def decision_payload(
    expectation: Mapping[str, object],
    *,
    global_regions: tuple[str, ...] = (),
    references: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "schema_version": "correction-operator-review-v2",
        "reviewed_plan_confirmed": True,
        "support_scope_confirmed": True,
        "rights_confirmed": True,
        "job_id": expectation["job_id"],
        "actor_id": expectation["actor_id"],
        "reviewer_id": "test-reviewer",
        "expected_job_etag": expectation["expected_job_etag"],
        "expected_bundle_sha256": expectation["expected_bundle_sha256"],
        "approved_plan_sha256": expectation["approved_plan_sha256"],
        "authorization_id": expectation["authorization_id"],
        "idempotency_key": expectation["idempotency_key"],
        "service_id": expectation["service_id"],
        "capability_id": expectation["capability_id"],
        "reviewed_at": "2026-10-03T12:10:00+00:00",
        "support_evidence": {
            "evidence_id": "support-test",
            "plan_sha256": expectation["approved_plan_sha256"],
            "source_image_id": "source-test",
            "source_sha256": DIGEST,
            "config_sha256": expectation["config_sha256"],
            "policy_sha256": DIGEST,
            "reviewed_by": "test-reviewer",
            "reviewed": True,
            "frozen": True,
            "accepted_candidates": {},
            "approved_placement_region_ids": [],
            "approved_global_region_ids": list(global_regions),
            "protected_masks": [],
            "protected_evidence_complete": True,
        },
        "expected_sam_provenance": None,
        "editor_seed": expectation["editor_seed"],
        "reference_images": [
            {"reference_asset_id": item, "image_id": f"{item}-image", "path": f"runs/r/{item}.png"}
            for item in references
        ],
    }


def freeze_test_comparison(run: FrozenRun, slot: MatrixSlot) -> None:
    """Labelled typed operator/decision inputs; real create-only comparison binding."""
    suite = load_evaluation_suite(run.store.project_root)
    case = suite.case(slot.key.case_id)
    unit = load_unit_plan(run, unit_id_for(slot))
    assert unit is not None
    expectation = fork_expectation(
        run,
        slot,
        unit,
        case=case,
        capability_id=CAPABILITY,
        qwen_provider_id=QWEN_PROVIDER,
        qwen_model_id=QWEN_MODEL,
    )
    data = json.dumps(packet_payload(expectation)).encode()
    packet = parse_fork_packet(data, max_bytes=65_536)
    run.store.create_bytes(f"review/{slot.key.slug}.fork.json", data)
    fork = ForkRecord(
        schema_version="r2-wp8-fork-v1",
        run_id=run.run_id,
        row_slug=slot.key.slug,
        unit_id=unit.unit_id,
        profile_id=row_profile_id(slot, run.settings),
        parent_job_id=unit.job_id,
        child_job_id=row_job_id(run.run_id, slot.key.slug),
        child_etag=DIGEST,
        child_state="awaiting_plan_review",
        review_bundle_sha256=DIGEST,
        plan_sha256=DIGEST,
        semantic_content_sha256=DIGEST,
        lineage_sha256=DIGEST,
        plan_source=packet.plan_source,
        planner_model_id=packet.planner_model_id,
        reviewer_id=packet.reviewer_id,
        packet_sha256=hashlib.sha256(data).hexdigest(),
        created_at=NOW.isoformat(),
    )
    write_fork_record(run, fork)
    expected = decision_expectation(run, slot, fork, case=case, capability_id=CAPABILITY)
    path = f"review/{slot.key.slug}.decision.json"
    body = (
        json.loads(run.store.read_bytes(path, max_bytes=65_536))
        if run.store.exists(path)
        else decision_payload(expected)
    )
    body["support_evidence"]["source_image_id"] = case.source.asset_id
    body["support_evidence"]["source_sha256"] = case.source.sha256
    # Construct the test-owned review input before freezing any evidence.
    run.store.path(path).write_bytes(json.dumps(body).encode())
    decision = parse_plan_decision(json.dumps(body).encode(), max_bytes=65_536)
    bind_comparison(run, slot, fork, decision, case=case)


def test_prepare_freezes_profiles_units_and_zero_call_receipts(wp8_root: Path) -> None:
    checked: list[str] = []

    def checker(path: str) -> dict[str, object]:
        checked.append(path)
        return {"status": "labelled-test-double"}

    run = prepare(wp8_root, checker=checker)
    routes = {
        f"{SDXL}-plan",
        f"{SDXL}-dilation-2px",
        f"{SDXL}-dilation-4px",
        f"{FLUX}-plan",
        f"{FLUX}-reference",
        f"{FLUX}-dilation-2px",
        f"{FLUX}-dilation-4px",
    }
    assert set(run.profiles) == routes | {"thinking-planner-on", "thinking-audit-on"}
    assert sorted(checked) == sorted(run.profile(item).relative_path for item in routes)
    assert run.freeze["route_evidence"] == {
        route: {"status": "labelled-test-double"} for route in routes
    }
    identities = {run.profile(item).planning_identity_sha256 for item in routes}
    assert identities == {run.freeze["planning_identity_sha256"]}
    assert run.freeze["development_actor_id"] == "local-developer"
    assert run.sheet.total == 44 and run.freeze["call_sheet"]["total"] == 44

    units = {item.unit_id: item for item in run.units}
    assert len([item for item in units if item.startswith(f"plan--{SUITE_ID}--")]) == 14
    assert len([item for item in units if item.startswith("plan--wp9-diagnostic--")]) == 5
    assert len([item for item in units if item.startswith("thinking--")]) == 38
    c01 = units[main_unit("C01")]
    assert c01.profile_id == f"{SDXL}-plan" and c01.thinking_arm is ThinkingArm.OFF
    assert c01.job_id == row_job_id("t1", c01.unit_id)
    assert c01.output_dir == f"{run.run_root_relative}/jobs/{c01.unit_id}"
    assert set(c01.row_slugs) == {
        slug("C01", SDXL),
        slug("C01", FLUX),
        slug("C01", FLUX, variant="W"),
        slug("C01", FLUX, variant="W", stratum="cancel_probe"),
    }
    thinking = units[f"thinking--planner_on--{SUITE_ID}--C03"]
    assert thinking.profile_id == "thinking-planner-on"
    assert thinking.row_slugs == (slug("C03", PLANNER, stratum="thinking", arm="planner_on"),)

    [qwen] = receipts(run, slug("C01", QWEN_ROUTE))
    assert (qwen.stage, qwen.outcome, qwen.reason_code) == (
        "prepare",
        Outcome.NOT_RUN,
        STALE_QWEN_REASON,
    )
    [unsupported] = receipts(run, slug("C01", SDXL, variant="W"))
    assert unsupported.outcome is Outcome.UNSUPPORTED
    assert unsupported.reason_code == REFERENCES_UNSUPPORTED
    [c13] = receipts(run, slug("C13", FLUX, variant="W"))
    assert c13.outcome is Outcome.REVIEW and c13.actual_lane is ActualLane.REVIEW
    assert c13.applicability_annotation == "wrong_version"
    [placement] = receipts(run, slug("C02", SDXL, stratum="placement", phase="continuation"))
    assert placement.reason_code == C2_BLOCKED_REASON
    [verification] = receipts(run, slug("C01", PLANNER, stratum="thinking", arm="verification_on"))
    assert verification.reason_code == NO_VERIFICATION_REPLAY_SEAM
    assert receipts(run, slug("C03", SDXL)) == []
    assert receipts(run, slug("C02", SDXL)) == []


def test_derived_profiles_change_only_store_dilation_and_one_thinking_stage(
    wp8_root: Path,
) -> None:
    def budgets(raw: dict[str, Any]) -> None:
        raw["thinking"]["thinking_budget_tokens"] = 1024
        raw["thinking"]["max_output_tokens"] = 3072

    write_settings(wp8_root, budgets)
    run = prepare(wp8_root)
    plan = load_runtime_settings(run.profile(f"{FLUX}-plan").relative_path, wp8_root)
    wider = load_runtime_settings(run.profile(f"{FLUX}-dilation-4px").relative_path, wp8_root)
    thinking = load_runtime_settings(run.profile("thinking-audit-on").relative_path, wp8_root)
    assert plan.settings.correction is not None and wider.settings.correction is not None
    assert run.run_root_relative in str(plan.settings.correction.store.database_path)
    assert run.run_root_relative in str(plan.settings.correction.store.artifact_root)
    assert plan.settings.correction.preservation[FLUX].mask_dilation_px == 0
    assert wider.settings.correction.preservation[FLUX].mask_dilation_px == 4
    assert planning_identity(plan, include_store=True) == planning_identity(
        wider, include_store=True
    )
    assert run.profile(f"{FLUX}-dilation-4px").config_sha256 != (
        run.profile(f"{FLUX}-plan").config_sha256
    )
    assert thinking.settings.vision is not None
    audit = thinking.settings.vision.stage_overrides.audit
    assert audit is not None
    assert (audit.thinking, audit.thinking_budget_tokens, audit.max_output_tokens) == (
        True,
        1024,
        3072,
    )
    assert thinking.settings.vision.stage_overrides.planner is None
    record = run.profile("thinking-audit-on")
    assert record.role is ProfileRole.THINKING and record.thinking_arm is ThinkingArm.AUDIT_ON
    assert record.planning_identity_sha256 != run.freeze["planning_identity_sha256"]
    sdxl = run.profile(f"{SDXL}-plan")
    assert sdxl.max_metadata_bytes == 2_097_152
    assert sdxl.source_profile == ROUTE_PROFILES[SDXL]


def test_prepare_never_resumes_a_run_root(wp8_root: Path) -> None:
    prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="never resumed"):
        prepare(wp8_root)


def test_accepted_c2_freeze_binds_the_running_placement_revision(
    wp8_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_settings(wp8_root, blocked_c2=False)
    # Labelled test double: a missing or different running revision must refuse the
    # freeze; the real merged revision is bound by the next test without a double.
    for running in (None, "PLACEMENT_REFINE_V07"):
        monkeypatch.setattr(wp8_grounding, "c2_code_revision", lambda value=running: value)
        with pytest.raises(WP8EvaluationError, match="accepted C2 revision"):
            prepare(wp8_root)
        assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()
    monkeypatch.setattr(wp8_grounding, "c2_code_revision", lambda: "PLACEMENT_REFINE_V09")
    run = prepare(wp8_root)
    assert run.freeze["c2_code_revision"] == "PLACEMENT_REFINE_V09"
    assert run.freeze["c2"]["disposition"] == "accepted"
    assert run.sheet.total == 48
    continuation = run.slot(slug("C02", SDXL, stratum="placement", phase="continuation"))
    assert continuation.disposition is Disposition.EDIT
    assert continuation.generation_phase is GenerationPhase.PLACEMENT
    # Initial C02/C05 stay review-required; no receipt is decided before planning.
    assert receipts(run, slug("C02", SDXL)) == []
    assert receipts(run, continuation.key.slug) == []


def test_main_accepted_c2_example_is_refused_as_stale_without_a_double(wp8_root: Path) -> None:
    # Decision 638 (tests/fixtures/stale_evidence_638.json): the accepted V09 qualification stays
    # as recorded and is stale against the running V12 code, so the real, unpatched revision
    # refuses the freeze with the exact code until a live re-qualification.
    write_settings(wp8_root, blocked_c2=False)
    assert wp8_grounding.c2_code_revision() == "PLACEMENT_REFINE_V12"
    with pytest.raises(
        WP8EvaluationError,
        match=r"^the accepted C2 revision is not the running code's revision$",
    ):
        prepare(wp8_root)
    assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()


def test_include_mode_freezes_only_base_profiles_and_defers_qwen_rows(wp8_root: Path) -> None:
    write_settings(wp8_root, include_qwen)
    # The Qwen profile is not even read at the freeze; it is validated at admission.
    run = prepare(wp8_root)
    assert run.freeze["base_routes"] == [SDXL, FLUX]
    assert run.freeze["qwen_phase"] == {
        "status": "pending_admission",
        "route_id": QWEN_ROUTE,
        "runtime_profile": QWEN_PROFILE,
        "reference_profile": None,
        "profile_ids": [f"{QWEN_ROUTE}-plan"],
    }
    assert not any(item.startswith(QWEN_ROUTE) for item in run.profiles)
    assert run.sheet.reservations[EditorFamily.QWEN_IMAGE_2_1][GenerationPhase.INITIAL] == 7
    assert run.sheet.total == 51
    qwen_main = run.slot(slug("C03", QWEN_ROUTE))
    assert qwen_main.disposition is Disposition.EDIT
    assert receipts(run, qwen_main.key.slug) == []
    assert receipts(run, slug("C01", QWEN_ROUTE, variant="W")) == []
    [diagnostic] = receipts(run, slug("vi-mug", QWEN_ROUTE, stratum="diagnostic"))
    assert diagnostic.reason_code == QWEN_MAIN_ONLY_REASON
    assert run.unit(main_unit("C03")).profile_id == f"{SDXL}-plan"
    assert qwen_main.key.slug in run.unit(main_unit("C03")).row_slugs
    record = plan_unit(run, main_unit("C03"))
    with pytest.raises(WP8EvaluationError, match="wait for the SDXL/FLUX family seal"):
        append_receipt(run, plan_receipt(run, qwen_main, record, case=None))
    with pytest.raises(WP8EvaluationError, match="wait for the SDXL/FLUX family seal"):
        persist_debit(
            run,
            slot=qwen_main,
            job_id="job-q",
            authorization_id="auth-q",
            profile_id=f"{QWEN_ROUTE}-plan",
            now=NOW,
        )
    with pytest.raises(WP8EvaluationError, match="follows the SDXL/FLUX family seal"):
        admit_qwen(run, evidence_checker=lambda path: {"status": "unused"}, now=NOW)
    with pytest.raises(WP8EvaluationError, match="seals the SDXL/FLUX families first"):
        seal_run(run, now=NOW)


def _base_work(run: FrozenRun) -> str:
    """One debited SDXL baseline row with its plan receipt (test-owned typed inputs)."""

    edit = run.slot(slug("C03", SDXL))
    record = plan_unit(run, main_unit("C03"))
    append_receipt(run, plan_receipt(run, edit, record, case=None))
    job = row_job_id(run.run_id, edit.key.slug)
    persist_debit(
        run, slot=edit, job_id=job, authorization_id=f"{job}-a", profile_id=f"{SDXL}-plan", now=NOW
    )
    append_receipt(
        run,
        make_row(
            run,
            edit,
            stage="execute",
            outcome="failed",
            reason_code="candidate_failed",
            generation_calls=1,
            job_id=job,
        ),
    )
    return edit.key.slug


def test_qwen_admission_with_fresh_evidence_runs_a_separate_phase(wp8_root: Path) -> None:
    write_settings(wp8_root, include_qwen)
    write_qwen_profile(wp8_root)
    run = prepare(wp8_root)
    base_row = _base_work(run)
    seal_editor_families(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match="already sealed"):
        seal_editor_families(run, now=NOW)
    flux = run.slot(slug("C03", FLUX))
    for write in (
        lambda: append_receipt(run, make_row(run, flux, stage="prepare", reason_code="late_write")),
        lambda: persist_debit(
            run, slot=flux, job_id="j", authorization_id="a", profile_id=f"{FLUX}-plan", now=NOW
        ),
        lambda: write_review_request(run, flux.key.slug, "fork", {}),
    ):
        with pytest.raises(WP8EvaluationError, match="sealed SDXL/FLUX families"):
            write()
    with pytest.raises(WP8EvaluationError, match="shared records are frozen"):
        plan_unit(run, main_unit("C04"))
    with pytest.raises(WP8EvaluationError, match="shared records are frozen"):
        select_dilation(run, now=NOW)
    checked: list[str] = []

    def fresh(path: str) -> dict[str, object]:
        checked.append(path)
        return {"bindings": "OK", "composition": "OK"}

    admission = admit_qwen(run, evidence_checker=fresh, now=NOW)
    assert admission["status"] == "admitted" and admission["reason_code"] is None
    assert admission["family_seal_sha256"] == verify_family_seal(run)
    assert checked == [f"configs/evaluation/wp8-t1-{QWEN_ROUTE}-plan.local.yaml"]
    assert admission["evidence"] == {f"{QWEN_ROUTE}-plan": {"bindings": "OK", "composition": "OK"}}
    with pytest.raises(WP8EvaluationError, match="already recorded"):
        admit_qwen(run, evidence_checker=fresh, now=NOW)
    run = load_frozen_run(wp8_root, run.run_root_relative)
    qwen_profile = run.profile(f"{QWEN_ROUTE}-plan")
    assert qwen_profile.planning_identity_sha256 == run.freeze["planning_identity_sha256"]
    [unsupported] = receipts(run, slug("C01", QWEN_ROUTE, variant="W"))
    assert unsupported.outcome is Outcome.UNSUPPORTED
    qwen_main = run.slot(slug("C03", QWEN_ROUTE))
    shared = load_unit_plan(run, main_unit("C03"))
    assert shared is not None
    append_receipt(run, plan_receipt(run, qwen_main, shared, case=None))
    job = row_job_id(run.run_id, qwen_main.key.slug)
    debit = persist_debit(
        run,
        slot=qwen_main,
        job_id=job,
        authorization_id=f"{job}-a",
        profile_id=f"{QWEN_ROUTE}-plan",
        now=NOW,
    )
    assert debit.family is EditorFamily.QWEN_IMAGE_2_1
    append_receipt(
        run,
        make_row(
            run,
            qwen_main,
            stage="execute",
            outcome="failed",
            reason_code="candidate_failed",
            generation_calls=1,
            job_id=job,
        ),
    )
    # The base rows are exactly what the family seal froze.
    assert verify_family_seal(run) == admission["family_seal_sha256"]
    seal_run(run, now=NOW)
    manifest, _ = run.store.read_json(run.settings.paths.manifest_name)
    assert manifest["qwen_phase_status"] == "ran"
    assert manifest["delivery_label"] == "three_editor"
    rows = {item["slug"]: item for item in manifest["rows"]}
    assert rows[base_row]["generation_calls"] == 1
    assert rows[slug("C04", QWEN_ROUTE)]["final_reason_code"] == PHASE_NOT_REACHED
    report = validate_run(wp8_root, run.run_root_relative)
    assert report["qwen_phase_status"] == "ran"


@pytest.mark.parametrize(
    ("failure", "detail"),
    [
        (WP8EvaluationError("MISMATCH qwen-base-1536x1024 capability evidence"), "MISMATCH"),
        (OSError("bound evidence is missing"), "missing"),
        (ValueError("implementation hash scope is stale"), "stale"),
    ],
    ids=["stale-digest", "missing-report", "stale-scope"],
)
def test_qwen_admission_refusal_closes_only_qwen_rows(
    wp8_root: Path, failure: Exception, detail: str
) -> None:
    write_settings(wp8_root, include_qwen)
    write_qwen_profile(wp8_root)
    run = prepare(wp8_root)
    base_row = _base_work(run)
    seal_editor_families(run, now=NOW)
    sealed = verify_family_seal(run)
    before = load_receipts(run.store, base_row)

    def refuse(path: str) -> dict[str, object]:
        raise failure

    admission = admit_qwen(run, evidence_checker=refuse, now=NOW)
    assert (admission["status"], admission["reason_code"]) == (
        "refused",
        QWEN_REQUALIFICATION_FAILED,
    )
    assert detail in str(admission["detail"]) and admission["evidence"] is None
    for case_id, variant in (("C03", "N"), ("C01", "W"), ("C08", "N")):
        [closed] = receipts(run, slug(case_id, QWEN_ROUTE, variant=variant))
        assert (closed.outcome, closed.reason_code) == (
            Outcome.NOT_RUN,
            QWEN_REQUALIFICATION_FAILED,
        )
        assert closed.generation_calls == 0
    qwen_main = run.slot(slug("C03", QWEN_ROUTE))
    with pytest.raises(WP8EvaluationError, match="refused Qwen admission"):
        persist_debit(
            run,
            slot=qwen_main,
            job_id="j",
            authorization_id="a",
            profile_id=f"{QWEN_ROUTE}-plan",
            now=NOW,
        )
    # Phase independence: the base results and the family seal are unchanged.
    assert load_receipts(run.store, base_row) == before
    assert verify_family_seal(run) == sealed
    seal_run(run, now=NOW)
    manifest, _ = run.store.read_json(run.settings.paths.manifest_name)
    assert (manifest["qwen_phase_status"], manifest["delivery_label"]) == ("refused", "two_editor")
    assert validate_run(wp8_root, run.run_root_relative)["status"] == "valid"


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda raw: raw["policy"].update(allow_cloud=True), QWEN_PROFILE_INVALID),
        (
            lambda raw: raw["editor"]["local_services"]["qwen-image"].update(
                concurrency_mode="capacity_one"
            ),
            QWEN_PROFILE_INVALID,
        ),
        (lambda raw: raw["vision"].update(sampling_top_k=41), QWEN_PLANNING_IDENTITY_DIFFERS),
    ],
    ids=["cloud-on", "capacity-one-listener", "other-planner-sampling"],
)
def test_qwen_admission_refuses_an_invalid_or_divergent_profile(
    wp8_root: Path, mutate: Callable[[dict[str, Any]], None], reason: str
) -> None:
    write_settings(wp8_root, include_qwen)
    write_qwen_profile(wp8_root, mutate)
    run = prepare(wp8_root)
    seal_editor_families(run, now=NOW)
    calls: list[str] = []

    def checker(path: str) -> dict[str, object]:
        calls.append(path)
        return {}

    admission = admit_qwen(run, evidence_checker=checker, now=NOW)
    assert (admission["status"], admission["reason_code"]) == ("refused", reason)
    assert calls == []
    [closed] = receipts(run, slug("C03", QWEN_ROUTE))
    assert closed.reason_code == reason


def test_unreached_qwen_phase_is_recorded_and_family_tampering_detected(wp8_root: Path) -> None:
    write_settings(wp8_root, include_qwen)
    run = prepare(wp8_root)
    base_row = _base_work(run)
    seal_editor_families(run, now=NOW)
    assert load_qwen_admission(run) is None and qwen_phase_status(run) == "not_reached"
    seal_run(run, now=NOW)
    manifest, _ = run.store.read_json(run.settings.paths.manifest_name)
    rows = {item["slug"]: item for item in manifest["rows"]}
    assert rows[slug("C03", QWEN_ROUTE)]["final_reason_code"] == QWEN_ADMISSION_NOT_REACHED
    assert rows[slug("vi-mug", QWEN_ROUTE, stratum="diagnostic")]["final_reason_code"] == (
        QWEN_MAIN_ONLY_REASON
    )
    assert (manifest["qwen_phase_status"], manifest["delivery_label"]) == (
        "not_reached",
        "two_editor",
    )
    assert manifest["family_seal_sha256"] == verify_family_seal(run)
    # A write that bypasses the store API after the family seal is still detected.
    run.store.create_bytes(f"receipts/{base_row}/03-review.json", b"{}")
    with pytest.raises(WP8EvaluationError):
        verify_family_seal(run)


def test_family_seal_detects_a_changed_sealed_file(wp8_root: Path) -> None:
    write_settings(wp8_root, include_qwen)
    run = prepare(wp8_root)
    plan_unit(run, main_unit("C03"))
    seal_editor_families(run, now=NOW)
    target = run.store.path(f"plan/{main_unit('C03')}.bundle.json")
    target.write_bytes(b'{"bundle":"tampered"}')
    with pytest.raises(WP8EvaluationError, match="changed in plan"):
        verify_family_seal(run)


def test_defer_mode_has_no_family_seal_or_admission(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="include-mode step"):
        seal_editor_families(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match="include-mode step"):
        admit_qwen(run, evidence_checker=lambda path: {}, now=NOW)
    assert qwen_phase_status(run) == "excluded"


def _placement_off(raw: dict[str, Any]) -> None:
    raw["placement_planning"] = None


def _placement_disabled(raw: dict[str, Any]) -> None:
    raw["placement_planning"]["enabled"] = False


def _placement_occlusion(raw: dict[str, Any]) -> None:
    raw["placement_planning"]["max_occlusion_fraction"] = 0.1


def _another_vision_alias(raw: dict[str, Any]) -> None:
    raw["vision"]["model_alias"] = "another-qwen"


@pytest.mark.parametrize(
    "mutate", [_another_vision_alias, _placement_off, _placement_disabled, _placement_occlusion]
)
def test_prepare_refuses_another_planner_identity_before_creating_the_run(
    wp8_root: Path, mutate: Callable[[dict[str, Any]], None]
) -> None:
    path = wp8_root / ROUTE_PROFILES[FLUX]
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    # C2 placement settings decide the shared audit's placement codes, so a route whose
    # placement block differs cannot share planning with the others.
    mutate(payload)
    path.write_bytes(_dump(payload))
    with pytest.raises(WP8EvaluationError, match="planning identity"):
        prepare(wp8_root)
    assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()


@pytest.mark.parametrize(
    ("section", "source", "message"),
    [
        ("suite", "configs/evaluation/sprint4-cases.yaml", "Sprint 4 fixture digest differs"),
        (
            "supplement",
            "configs/evaluation/wp9-diagnostic-cases.yaml",
            "diagnostic supplement digest differs",
        ),
    ],
)
def test_prepare_binds_the_configured_fixture_files_and_refuses_another(
    wp8_root: Path, section: str, source: str, message: str
) -> None:
    alternate = source.replace(".yaml", "-alternate.yaml")
    data = (wp8_root / source).read_bytes() + b"# alternate copy\n"
    (wp8_root / alternate).write_bytes(data)

    def fixture(digest: str | None) -> Callable[[dict[str, Any]], None]:
        def mutate(settings: dict[str, Any]) -> None:
            settings["suite"][f"{section}_path"] = alternate
            if digest is not None:
                settings["suite"][f"{section}_sha256"] = digest

        return mutate

    write_settings(wp8_root, fixture(None))
    with pytest.raises(WP8EvaluationError, match=message):
        prepare(wp8_root)
    assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()
    write_settings(wp8_root, fixture(hashlib.sha256(data).hexdigest()))
    run = prepare(wp8_root)
    assert getattr(run.settings.suite, f"{section}_path") == alternate


def test_non_default_supplement_case_list_selects_the_diagnostic_units(wp8_root: Path) -> None:
    def supplement(order: list[str]) -> Callable[[dict[str, Any]], None]:
        def mutate(raw: dict[str, Any]) -> None:
            raw["suite"]["supplement_case_ids"] = order
            raw["generation"]["supplement_seeds"] = dict.fromkeys(order, 5)

        return mutate

    write_settings(wp8_root, supplement(["zh-mug", "vi-mug"]))
    with pytest.raises(WP8EvaluationError, match="file order"):
        prepare(wp8_root)
    write_settings(wp8_root, supplement(["vi-mug", "zh-mug"]))
    run = prepare(wp8_root)
    diagnostic = [unit.case_id for unit in run.units if unit.suite_id == "wp9-diagnostic"]
    assert diagnostic and set(diagnostic) == {"vi-mug", "zh-mug"}


@pytest.mark.parametrize(
    ("key", "section", "path_key"),
    [
        ("max_rubric_bytes", "scoring", "rubric_path"),
        ("max_supplement_bytes", "suite", "supplement_path"),
        ("max_suite_bytes", "suite", "suite_path"),
    ],
)
def test_prepare_uses_the_required_input_byte_limit(
    wp8_root: Path, key: str, section: str, path_key: str
) -> None:
    profile = wp8_root / SETTINGS_PATH
    raw = yaml.safe_load(profile.read_bytes())
    budget = (wp8_root / raw[section][path_key]).stat().st_size
    raw["limits"][key] = budget - 1
    profile.write_bytes(_dump(raw))
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        prepare(wp8_root)
    del raw["limits"][key]
    profile.write_bytes(_dump(raw))
    with pytest.raises(WP8EvaluationError, match="profile is invalid"):
        prepare(wp8_root)
    raw["limits"][key] = budget
    profile.write_bytes(_dump(raw))
    assert getattr(prepare(wp8_root).settings.limits, key) == budget


def test_load_supplement_uses_the_required_max_supplement_cases_limit(wp8_root: Path) -> None:
    supplement = yaml.safe_load(
        (wp8_root / "configs/evaluation/wp9-diagnostic-cases.yaml").read_bytes()
    )
    case_count = len(supplement["cases"])
    assert case_count > 1

    def with_cap(limit: int) -> Callable[[dict[str, Any]], None]:
        def mutate(raw: dict[str, Any]) -> None:
            case_id = supplement["cases"][0]["case_id"]
            raw["suite"]["supplement_case_ids"] = [case_id]
            raw["generation"]["supplement_seeds"] = {case_id: 20261003}
            raw["limits"]["max_supplement_cases"] = limit

        return mutate

    write_settings(wp8_root, with_cap(case_count - 1))
    settings = parse_wp8_settings((wp8_root / SETTINGS_PATH).read_bytes())
    with pytest.raises(WP8EvaluationError, match="exceeds max_supplement_cases"):
        load_supplement(wp8_root, settings, verify_fixture_bytes=False)
    with pytest.raises(WP8EvaluationError, match="exceeds max_supplement_cases"):
        prepare(wp8_root)
    write_settings(wp8_root, with_cap(case_count))
    run = prepare(wp8_root)
    assert len(load_supplement(wp8_root, run.settings, verify_fixture_bytes=False)) == 1
    assert run.settings.limits.max_supplement_cases == case_count


def test_run_store_uses_the_configured_default_record_budget(wp8_root: Path) -> None:
    profile = wp8_root / SETTINGS_PATH
    raw = yaml.safe_load(profile.read_bytes())
    raw["limits"]["max_record_bytes"] = 32
    profile.write_bytes(_dump(raw))
    run = prepare(wp8_root)
    record = {"payload": "x" * run.settings.limits.max_record_bytes}
    stored = run.store.create_json("test-limit.json", record)
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        run.store.read_json(stored.relative_path)
    assert run.store.read_json(stored.relative_path, max_bytes=stored.byte_count)[0] == record


def test_prepare_binds_the_configured_rubric_file_and_refuses_another(wp8_root: Path) -> None:
    raw = yaml.safe_load((wp8_root / "configs/evaluation/wp8-rubric.yaml").read_bytes())
    raw["naturalness_threshold"] = 2
    alternate = _dump(raw)
    invalid = _dump({**raw, "requirement_verdicts": ["met", "failed"]})
    paths = {
        "alternate": "configs/evaluation/wp8-rubric-alternate.yaml",
        "invalid": "configs/evaluation/wp8-rubric-invalid.yaml",
    }
    (wp8_root / paths["alternate"]).write_bytes(alternate)
    (wp8_root / paths["invalid"]).write_bytes(invalid)

    def scoring(path: str, data: bytes | None) -> Callable[[dict[str, Any]], None]:
        def mutate(settings: dict[str, Any]) -> None:
            settings["scoring"]["rubric_path"] = path
            if data is not None:
                settings["scoring"]["rubric_sha256"] = hashlib.sha256(data).hexdigest()

        return mutate

    for mutate, message in (
        (scoring(paths["alternate"], None), "rubric digest differs"),
        (scoring(paths["invalid"], invalid), "rubric is invalid"),
    ):
        write_settings(wp8_root, mutate)
        with pytest.raises(WP8EvaluationError, match=message):
            prepare(wp8_root)
        assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()
    write_settings(wp8_root, scoring(paths["alternate"], alternate))
    run = prepare(wp8_root)
    assert run.settings.scoring.rubric_path == paths["alternate"]
    assert run.settings.scoring.rubric_sha256 == hashlib.sha256(alternate).hexdigest()


def _mutated_profile(root: Path, mutate: Callable[[dict[str, Any]], None]) -> Any:
    payload = yaml.safe_load((root / ROUTE_PROFILES[SDXL]).read_text(encoding="utf-8"))
    mutate(payload)
    (root / "configs/evaluation/mutant.yaml").write_bytes(_dump(payload))
    return load_runtime_settings("configs/evaluation/mutant.yaml", root)


def _qwen_listener_service(raw: dict[str, Any]) -> None:
    raw["editor"]["services"]["qwen-image"] = dev_payload(WORKTREE)["editor"]["services"][
        "qwen-image"
    ]


def _keyed_editor_listener(raw: dict[str, Any]) -> None:
    # Path strings only: the profile validators check the .secrets shape and never read
    # the files, and this test never creates them.
    editor = raw["editor"]
    # dev.yaml's legacy ``editor.local`` is the same SDXL listener (a YAML alias there,
    # an expanded copy in the dumped profile), so both copies change together.
    for listener in (editor["local_services"]["sdxl"], editor.get("local")):
        if listener is not None:
            listener["service"]["inbound_api_key_file"] = ".secrets/wp8-test-editor-inbound.key"
    editor["openai_images_routes"][SDXL]["service_api_key_file"] = (
        ".secrets/wp8-test-editor-client.key"
    )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda raw: raw["correction"]["review"].update(
                mode="automatic",
                automatic_protected_evidence="refuse",
                automatic_global_pass="completed_unverified_only",
                automatic_plural_approval="refuse",
            ),
            "automatic candidate acceptance",
        ),
        (
            lambda raw: raw["correction"]["preservation"][SDXL].update(mask_dilation_px=2),
            "configured dilation.baseline_mask_dilation_px",
        ),
        (lambda raw: raw["policy"].update(allow_cloud=True), "cloud-off"),
        (
            lambda raw: raw["correction"]["service"].update(development_actor_id=None),
            "development-actor",
        ),
        (lambda raw: raw["correction"]["service"].update(port=8071), "correction-serve origin"),
        (_qwen_listener_service, "decision 125"),
        (
            lambda raw: raw["vision"]["stage_overrides"].update(
                audit={"thinking": True, "thinking_budget_tokens": 64}
            ),
            "stage thinking must be off",
        ),
        (_keyed_editor_listener, "keyless loopback"),
        (
            lambda raw: raw["editor"]["openai_images_routes"][SDXL].update(transport_retries=1),
            "Images Edit binding retries disagree",
        ),
    ],
    ids=[
        "automatic-review",
        "dilated-baseline",
        "cloud",
        "no-development-actor",
        "correction-origin",
        "qwen-service",
        "stage-thinking",
        "keyed-editor-listener",
        "images-edit-retry",
    ],
)
def test_route_profile_validation_refuses_non_selected_b_profiles(
    wp8_root: Path, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    settings = load_frozen_settings(wp8_root)
    resolved = _mutated_profile(wp8_root, mutate)
    with pytest.raises(WP8EvaluationError, match=message):
        validate_route_profile(resolved, settings.route(SDXL), settings, reference=False)


def test_route_profile_follows_non_default_edit_retry_policy(wp8_root: Path) -> None:
    settings = load_frozen_settings(wp8_root)
    generation = type(settings.generation).model_validate(
        settings.generation.model_dump() | {"images_edit_retries": 3}
    )
    configured = settings.model_copy(update={"generation": generation})
    resolved = _mutated_profile(
        wp8_root,
        lambda raw: raw["editor"]["openai_images_routes"][SDXL].update(transport_retries=3),
    )
    validate_route_profile(resolved, configured.route(SDXL), configured, reference=False)
    with pytest.raises(WP8EvaluationError, match="retries disagree"):
        validate_route_profile(resolved, settings.route(SDXL), settings, reference=False)


def test_route_profile_follows_the_configured_baseline_dilation(wp8_root: Path) -> None:
    settings = load_frozen_settings(wp8_root)
    widened = settings.model_copy(
        update={"dilation": settings.dilation.model_copy(update={"baseline_mask_dilation_px": 2})}
    )
    resolved = _mutated_profile(
        wp8_root, lambda raw: raw["correction"]["preservation"][SDXL].update(mask_dilation_px=2)
    )
    validate_route_profile(resolved, widened.route(SDXL), widened, reference=False)
    with pytest.raises(WP8EvaluationError, match="configured dilation"):
        validate_route_profile(resolved, settings.route(SDXL), settings, reference=False)


def load_frozen_settings(root: Path) -> Any:
    from image_correction.wp8_contracts import parse_wp8_settings

    return parse_wp8_settings((root / SETTINGS_PATH).read_bytes())


def test_reference_capability_is_bound_to_the_selected_profile(wp8_root: Path) -> None:
    settings = load_frozen_settings(wp8_root)
    base = load_runtime_settings(ROUTE_PROFILES[FLUX], wp8_root)
    reference = load_runtime_settings(FLUX_REFERENCE_PROFILE, wp8_root)
    validate_route_profile(base, settings.route(FLUX), settings, reference=False)
    validate_route_profile(reference, settings.route(FLUX), settings, reference=True)
    with pytest.raises(WP8EvaluationError, match="must admit reference images"):
        validate_route_profile(base, settings.route(FLUX), settings, reference=True)
    with pytest.raises(WP8EvaluationError, match="must send no reference images"):
        validate_route_profile(reference, settings.route(FLUX), settings, reference=False)
    with pytest.raises(WP8EvaluationError, match="its own single candidate route"):
        validate_route_profile(base, settings.route(SDXL), settings, reference=False)


def test_owned_editor_origin_must_match_the_profile_listener(wp8_root: Path) -> None:
    def move(raw: dict[str, Any]) -> None:
        raw["routes"][0]["owned_services"][0]["readiness_base_url"] = "http://127.0.0.1:8105"

    write_settings(wp8_root, move)
    with pytest.raises(WP8EvaluationError, match="origins differ"):
        prepare(wp8_root)


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"candidate_timeout_seconds": 1500.0}, "Qwen candidate deadline"),
        ({"job_timeout_seconds": 2060.0}, "Qwen job deadline"),
    ],
)
def test_qwen_profile_refuses_deadline_without_generation_dispatch_cleanup_slack(
    wp8_root: Path,
    changes: dict[str, float],
    reason: str,
) -> None:
    write_settings(wp8_root, include_qwen)
    write_qwen_profile(wp8_root, lambda raw: raw["correction"]["service"].update(changes))
    settings_ = parse_wp8_settings((wp8_root / SETTINGS_PATH).read_bytes())
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    with pytest.raises(WP8EvaluationError, match=reason):
        validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)


def test_qwen_deadline_floor_uses_configured_overrides_and_inclusive_boundary(
    wp8_root: Path,
) -> None:
    write_settings(wp8_root, include_qwen)

    def override(raw: dict[str, Any]) -> None:
        raw["correction"]["service"].update(
            planning_timeout_seconds=200.0,
            support_timeout_seconds=350.0,
            reference_timeout_seconds=30.0,
            cleanup_timeout_seconds=25.0,
            candidate_timeout_seconds=1605.0,
            job_timeout_seconds=1835.0,
        )

    write_qwen_profile(wp8_root, override)
    settings_ = parse_wp8_settings((wp8_root / SETTINGS_PATH).read_bytes())
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)


def test_qwen_deadline_floor_consumes_transport_and_local_dispatch_overrides(
    wp8_root: Path,
) -> None:
    def selected(raw: dict[str, Any]) -> None:
        include_qwen(raw)
        raw["resources"]["local_http_timeout_seconds"] = 7.5

    write_settings(wp8_root, selected)
    settings_ = parse_wp8_settings((wp8_root / SETTINGS_PATH).read_bytes())

    def short(raw: dict[str, Any]) -> None:
        raw["editor"]["openai_images_routes"][QWEN_ROUTE]["request_timeout_seconds"] = 1200.0
        raw["correction"]["service"]["candidate_timeout_seconds"] = 1640.0

    write_qwen_profile(wp8_root, short)
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    with pytest.raises(WP8EvaluationError, match="Qwen candidate deadline"):
        validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)

    def complete(raw: dict[str, Any]) -> None:
        short(raw)
        raw["correction"]["service"].update(
            candidate_timeout_seconds=1760.0,
            job_timeout_seconds=2027.5,
        )

    write_qwen_profile(wp8_root, complete)
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)
    complete_raw = resolved.settings.model_dump(mode="python")
    complete_raw["correction"]["service"]["job_timeout_seconds"] = 2025.0
    from image_correction.config import RuntimeSettings, resolve_runtime_settings

    short_job = resolve_runtime_settings(RuntimeSettings.model_validate(complete_raw), wp8_root)
    with pytest.raises(WP8EvaluationError, match="Qwen job deadline"):
        validate_route_profile(short_job, settings_.route(QWEN_ROUTE), settings_, reference=False)


def test_owned_listener_follows_the_editor_serve_selection(wp8_root: Path) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    editor = resolved.settings.editor
    sdxl_service = owned_listener(resolved, "sdxl-editor").service
    flux_service = owned_listener(resolved, "flux2-klein-editor").service
    assert sdxl_service is not None and sdxl_service.port == 8100
    assert flux_service is not None and flux_service.port == 8101
    with pytest.raises(WP8EvaluationError, match="no named listener"):
        owned_listener(resolved, "missing-editor")
    duplicated = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                local_services={
                    "a": editor.local_services["sdxl"],
                    "b": editor.local_services["sdxl"],
                },
                local=None,
            )
        )
    )
    with pytest.raises(WP8EvaluationError, match="ambiguous"):
        owned_listener(duplicated, "sdxl-editor")  # type: ignore[arg-type]
    single = SimpleNamespace(
        settings=SimpleNamespace(editor=SimpleNamespace(local_services={}, local=editor.local))
    )
    assert owned_listener(single, "sdxl-editor") is editor.local  # type: ignore[arg-type]
    with pytest.raises(WP8EvaluationError, match="managed listener"):
        owned_listener(single, "flux2-klein-editor")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("http://127.0.0.1:8100/v1", "http://127.0.0.1:8100"),
        ("http://[::1]:8100/v1", "http://[::1]:8100"),
        ("https://127.0.0.1:443", "https://127.0.0.1:443"),
        ("http://127.0.0.1/v1", ""),
        ("http://127.0.0.1:99999/v1", ""),
        ("http://127.0.0.1:port/v1", ""),
    ],
)
def test_url_origin_requires_an_explicit_valid_port(url: str, origin: str) -> None:
    assert url_origin(url) == origin


def test_unit_requests_are_reference_free_review_required_parents(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    suite = load_evaluation_suite(wp8_root, run.settings.suite.suite_path)
    case = suite.case("C01")
    unit = run.unit(main_unit("C01"))
    request = case_unit_request(case, unit, run_id=run.run_id)
    assert request.schema_version == "0.6" and request.request_id == unit.job_id
    assert request.explicit_reference_ids == () and request.reference_bundle is None
    assert request.output_dir == unit.output_dir
    assert request.policy.allow_cloud is False
    assert request.policy.placement_approval == "review_required"
    envelope = build_prompt_envelope(
        prompt_id=f"{unit.job_id}-original",
        role=PromptRole.ORIGINAL,
        raw_content=case.prompt.original_prompt,
        declared_format=case.prompt.declared_format,
    )
    assert request.prompt_evidence.original.sha256 == envelope.sha256
    assert request.prompt_evidence.original.prompt_id == f"{unit.job_id}-original"
    assert request.upstream_metadata["wp8_unit_id"] == unit.unit_id
    placement = suite.case("C02")
    assert placement.policy.placement_approval == "approved_scope"
    c02 = case_unit_request(placement, run.unit(main_unit("C02")), run_id=run.run_id)
    assert c02.policy.placement_approval == "review_required"
    assert c02.policy.allow_layout_change == placement.policy.allow_layout_change
    [first, *_] = load_supplement(wp8_root, run.settings, verify_fixture_bytes=False)
    diagnostic = run.unit(f"plan--wp9-diagnostic--{first.case_id}")
    with pytest.raises(WP8EvaluationError, match="verified"):
        supplement_unit_request(first, run.settings, diagnostic, run_id=run.run_id)


def test_non_default_supplement_policy_reaches_the_diagnostic_request(wp8_root: Path) -> None:
    def custom(raw: dict[str, Any]) -> None:
        raw["suite"]["supplement_policy"].update(
            allow_pose_change=True,
            allow_layout_change=True,
            allow_global_edit=True,
            preservation_mode="pixel_exact",
            require_same_size=False,
            max_edit_rounds=2,
            max_reference_images=2,
            max_extra_vlm_calls=0,
        )
        seeds = raw["generation"]["supplement_seeds"]
        raw["generation"]["supplement_seeds"] = dict.fromkeys(seeds, 77)

    write_settings(wp8_root, custom)
    run = prepare(wp8_root)
    [first, *_] = load_supplement(wp8_root, run.settings, verify_fixture_bytes=False)
    verified = dataclasses.replace(first, source_sha256="a" * 64, width=8, height=8)
    unit = run.unit(f"plan--wp9-diagnostic--{first.case_id}")
    request = supplement_unit_request(verified, run.settings, unit, run_id=run.run_id)
    policy = request.policy
    assert policy == run.settings.suite.supplement_policy
    assert (policy.max_edit_rounds, policy.preservation_mode) == (2, "pixel_exact")
    assert policy.allow_pose_change and not policy.require_same_size
    assert policy.allow_partial_result is False
    assert policy.max_reference_images == 2 and request.explicit_reference_ids == ()
    diagnostic = [item for item in run.slots if item.generation_phase is GenerationPhase.DIAGNOSTIC]
    assert diagnostic and {item.seed for item in diagnostic} == {77}
    assert policy.allow_cloud is False and policy.placement_approval == "review_required"


def test_supplement_policy_cannot_request_a_partial_result(wp8_root: Path) -> None:
    # The supplement names every policy field; a diagnostic run never asks for a partial
    # result (the evaluation compares full outcomes).
    write_settings(
        wp8_root, lambda raw: raw["suite"]["supplement_policy"].update(allow_partial_result=True)
    )
    with pytest.raises(WP8EvaluationError, match="profile is invalid") as caught:
        prepare(wp8_root)
    causes = []
    error: BaseException | None = caught.value
    while error is not None:
        causes.append(str(error))
        error = error.__cause__
    assert any("asks for no partial result" in item for item in causes), causes


def _slot(disposition: Disposition, *, thinking: bool = False) -> MatrixSlot:
    key = RowKey(
        SUITE_ID,
        "C03",
        ReferenceVariant.WITHOUT,
        PLANNER if thinking else SDXL,
        ThinkingArm.PLANNER_ON if thinking else ThinkingArm.OFF,
        PlacementPhase.INITIAL,
        Stratum.THINKING if thinking else Stratum.MAIN,
        0,
    )
    generation = disposition is Disposition.EDIT and not thinking
    return MatrixSlot(
        key,
        None if thinking else EditorFamily.SDXL,
        Lane.AUTONOMOUS,
        disposition,
        None,
        None,
        None,
        GenerationPhase.INITIAL if generation else None,
        20261003 if generation else None,
    )


def _record(state: str, reason: str | None) -> UnitPlanRecord:
    return UnitPlanRecord(
        schema_version="r2-wp8-unit-plan-v1",
        run_id="t1",
        unit_id="plan--x",
        job_id="job",
        profile_id="sdxl-images-edit-plan",
        state=state,
        reason_code=reason,
        etag=DIGEST,
        bundle_sha256=None,
        bundle_path=None,
        planning_evidence_sha256=None,
        planning_evidence_path=None,
        audit_plan_sha256=None,
        recommendation=None,
        expectation_status="no_plan",
        missing_expectations=(),
        mismatched_expectations=(),
        route_safe=None,
        planning_seconds=1.0,
        submitted_at="2026-10-03T12:00:00+00:00",
        settled_at="2026-10-03T12:00:01+00:00",
    )


@pytest.mark.parametrize(
    ("disposition", "state", "reason", "expected"),
    [
        (
            Disposition.EDIT,
            "awaiting_plan_review",
            None,
            (Outcome.PLAN_READY, None, ActualLane.AUTONOMOUS_PLANNING),
        ),
        (
            Disposition.NO_OP,
            "awaiting_plan_review",
            None,
            (Outcome.REVIEW, PLAN_NOT_AUTHORIZED, ActualLane.REVIEW),
        ),
        (
            Disposition.REVIEW,
            "awaiting_plan_review",
            None,
            (Outcome.REVIEW, PLAN_NOT_AUTHORIZED, ActualLane.REVIEW),
        ),
        (
            Disposition.EDIT,
            "completed",
            "planning_no_op",
            (Outcome.NO_OP, "planning_no_op", ActualLane.AUTONOMOUS_PLANNING),
        ),
        (
            Disposition.EDIT,
            "needs_review",
            FORKABLE_REVIEW_REASON,
            (Outcome.REVIEW, FORKABLE_REVIEW_REASON, ActualLane.REVIEW),
        ),
        (
            Disposition.EDIT,
            "failed",
            "planning_failed",
            (Outcome.FAILED, "planning_failed", ActualLane.NONE),
        ),
        (Disposition.EDIT, "cancelled", None, (Outcome.CANCELLED, None, ActualLane.NONE)),
        (
            Disposition.EDIT,
            "awaiting_candidate_review",
            None,
            (Outcome.FAILED, UNMAPPED_JOB_STATE, ActualLane.NONE),
        ),
        (
            Disposition.EDIT,
            "completed",
            "candidate_accepted_by_review",
            (Outcome.FAILED, UNMAPPED_JOB_STATE, ActualLane.NONE),
        ),
        (Disposition.EDIT, "queued", None, (Outcome.FAILED, UNMAPPED_JOB_STATE, ActualLane.NONE)),
    ],
    ids=[
        "edit-plan-ready",
        "no-op-not-authorized",
        "review-not-authorized",
        "planning-no-op",
        "needs-review",
        "failed",
        "cancelled",
        "candidate-state-is-integrity-failure",
        "accepted-candidate-is-integrity-failure",
        "unmapped",
    ],
)
def test_plan_outcome_maps_only_typed_states(
    disposition: Disposition,
    state: str,
    reason: str | None,
    expected: tuple[Outcome, str | None, ActualLane],
) -> None:
    assert plan_outcome(_slot(disposition), _record(state, reason)) == expected


def test_receipts_move_forward_only_and_close_terminal_rows(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    record = plan_unit(run, main_unit("C03"))
    edit = run.slot(slug("C03", SDXL))
    first = plan_receipt(run, edit, record, case=None)
    assert first.outcome is Outcome.PLAN_READY and first.planning is not None
    assert first.planning.bundle_sha256 == record.bundle_sha256
    assert [item.kind for item in first.artifacts] == ["plan_review_bundle"]
    assert first.profile_sha256 == run.profile(f"{SDXL}-plan").bytes_sha256
    append_receipt(run, first)
    with pytest.raises(WP8EvaluationError, match="cannot move to stage plan"):
        append_receipt(run, first)
    child = row_job_id(run.run_id, edit.key.slug)
    execute = make_row(
        run,
        edit,
        stage="execute",
        outcome="candidate_pending_review",
        generation_calls=1,
        job_id=child,
        parent_job_id=record.job_id,
        actual_lane="reviewed_plan",
        operator_assisted=True,
    )
    append_receipt(run, execute)
    chain = load_receipts(run.store, edit.key.slug)
    assert [item[2].stage for item in chain] == ["plan", "execute"]
    assert chain[1][2].previous_receipt_sha256 == chain[0][1]
    with pytest.raises(WP8EvaluationError, match="cannot decrease"):
        append_receipt(
            run,
            make_row(
                run,
                edit,
                stage="review",
                outcome="failed",
                reason_code="candidate_review_refused",
                job_id=child,
            ),
        )
    review = make_row(
        run,
        edit,
        stage="review",
        outcome="rejected",
        reason_code="candidate_rejected_by_review",
        generation_calls=1,
        job_id=child,
    )
    append_receipt(run, review)
    with pytest.raises(WP8EvaluationError, match="already terminal"):
        append_receipt(run, review)
    # A no-op row closes at its plan receipt, a prepared row never takes another stage.
    noop_record = plan_unit(run, main_unit("C08"), state="completed", reason="planning_no_op")
    noop = run.slot(slug("C08", SDXL))
    append_receipt(run, plan_receipt(run, noop, noop_record, case=None))
    with pytest.raises(WP8EvaluationError, match="already terminal"):
        append_receipt(run, make_row(run, noop, stage="execute", outcome="failed", reason_code="x"))
    unsupported = run.slot(slug("C01", SDXL, variant="W"))
    with pytest.raises(WP8EvaluationError, match="already terminal"):
        append_receipt(
            run, make_row(run, unsupported, stage="plan", outcome="failed", reason_code="x")
        )
    # A Qwen planning stop that needs review stays forkable (simulation lineage).
    failed = plan_unit(
        run, main_unit("C04"), state="needs_review", reason=FORKABLE_REVIEW_REASON, bundle=None
    )
    forkable = run.slot(slug("C04", SDXL))
    append_receipt(run, plan_receipt(run, forkable, failed, case=None))
    append_receipt(
        run,
        make_row(
            run,
            forkable,
            stage="execute",
            outcome="failed",
            reason_code="fork_refused",
            job_id=row_job_id(run.run_id, forkable.key.slug),
        ),
    )


def test_receipt_size_and_run_identity_are_bounded(wp8_root: Path) -> None:
    def small(raw: dict[str, Any]) -> None:
        raw["limits"]["max_row_bytes"] = 1_024

    write_settings(wp8_root, small)
    run = prepare(wp8_root)
    record = plan_unit(run, main_unit("C03"))
    with pytest.raises(WP8EvaluationError, match="max_row_bytes"):
        append_receipt(run, plan_receipt(run, run.slot(slug("C03", SDXL)), record, case=None))
    other = make_row(run, run.slot(slug("C03", SDXL)), stage="plan", outcome="failed")
    with pytest.raises(WP8EvaluationError, match="another run"):
        append_receipt(run, other.model_copy(update={"run_id": "t9"}))


def test_debits_are_create_only_contiguous_and_bound_to_the_row_profile(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    probe = run.slot(slug("C03", SDXL, stratum="cancel_probe"))
    debit = persist_debit(
        run,
        slot=probe,
        job_id="job-1",
        authorization_id="auth-1",
        profile_id=f"{SDXL}-plan",
        now=NOW,
    )
    assert (debit.sequence, debit.phase) == (1, GenerationPhase.CANCEL_PROBE)
    assert load_ledger(run).remaining(EditorFamily.SDXL, GenerationPhase.CANCEL_PROBE) == 0
    with pytest.raises(WP8EvaluationError, match="never regenerated"):
        persist_debit(
            run,
            slot=probe,
            job_id="job-1",
            authorization_id="auth-1",
            profile_id=f"{SDXL}-plan",
            now=NOW,
        )
    with pytest.raises(WP8EvaluationError, match="another profile"):
        persist_debit(
            run,
            slot=run.slot(slug("C01", FLUX, variant="W")),
            job_id="job-2",
            authorization_id="auth-2",
            profile_id=f"{FLUX}-plan",
            now=NOW,
        )
    with pytest.raises(WP8EvaluationError, match="no generation reservation"):
        persist_debit(
            run,
            slot=run.slot(slug("C08", SDXL)),
            job_id="job-3",
            authorization_id="auth-3",
            profile_id=f"{SDXL}-plan",
            now=NOW,
        )
    second = persist_debit(
        run,
        slot=run.slot(slug("C01", FLUX, variant="W")),
        job_id="job-2",
        authorization_id="auth-2",
        profile_id=f"{FLUX}-reference",
        now=NOW,
    )
    assert (
        second.sequence == 2
        and load_ledger(run).used(EditorFamily.FLUX2_KLEIN, GenerationPhase.INITIAL) == 1
    )


@pytest.mark.parametrize(
    "proof",
    [
        "complete",
        "missing_attempt",
        "nonplanner",
        "bad_provider",
        "single_terminal",
        "repair_terminal",
        "reevaluation_terminal",
        "outage",
        "unhashed",
        "timeout",
    ],
)
def test_fork_expectation_advertises_only_proven_ledger_failure(wp8_root: Path, proof: str) -> None:
    run = prepare(wp8_root)
    unit_id = main_unit("C03")
    unit = run.unit(unit_id)
    original = build_prompt_envelope(
        prompt_id=f"{unit.job_id}-original",
        role=PromptRole.ORIGINAL,
        raw_content="cup" if proof.endswith("terminal") else "red cup",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = build_structured_requirement_ledger(original)
    attempts = tuple(
        PlannerAttemptEvidence(
            provider_id=LOCAL_PLANNER_PROVIDER_ID if proof != "bad_provider" else "other",
            model_id=QWEN_MODEL,
            attempt=kind,
            outcome=PlannerAttemptOutcome.SCHEMA_FAILURE,
            response_sha256="a" * 64,
        )
        for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR)
    )
    if proof == "single_terminal":
        attempts = (attempts[0].model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED}),)
    elif proof in {"repair_terminal", "reevaluation_terminal"}:
        attempts = (
            attempts[0],
            attempts[1].model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED}),
        )
    if proof in {"outage", "unhashed", "timeout", "reevaluation_terminal"}:
        from image_correction.requirement_ledger import PlannerQwenFailureCode

        attempts = tuple(
            item.model_copy(
                update={
                    "attempt": PlannerAttemptKind.NORMAL
                    if index == 0
                    else PlannerAttemptKind.REEVALUATION,
                    "outcome": PlannerAttemptOutcome.SUCCEEDED
                    if proof == "reevaluation_terminal" and index == 1
                    else PlannerAttemptOutcome.DEADLINE_EXCEEDED
                    if proof == "timeout"
                    else PlannerAttemptOutcome.RESPONSE_FAILURE,
                    "response_sha256": "a" * 64 if proof == "reevaluation_terminal" else None,
                    "qwen_failure_code": None
                    if proof == "timeout" or (proof == "reevaluation_terminal" and index == 1)
                    else PlannerQwenFailureCode.SERVICE_UNAVAILABLE
                    if proof == "outage"
                    else PlannerQwenFailureCode.INVALID_COMPLETION,
                }
            )
            for index, item in enumerate(attempts)
        )
    if proof.endswith("terminal"):
        from image_correction.requirement_ledger import (
            ExtractionMethod,
            RequirementPlannerPayload,
            ledger_from_planner_payload,
        )

        ledger = ledger_from_planner_payload(
            edit_instruction=False,
            original=original,
            enhanced=None,
            payload=RequirementPlannerPayload.model_validate(
                {
                    "contract_version": "3",
                    "coverage_complete": True,
                    "requirements": [
                        {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True}
                    ],
                }
            ),
            extraction_method=ExtractionMethod.LOCAL,
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            attempts=attempts,
            order_verdicts=None,
        )
        # This branch has a successful extraction whose coverage still needs independent review.
        ledger = RequirementLedger.model_validate(
            ledger.model_dump(mode="python") | {"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        )
        assert ledger.status is LedgerStatus.COMPLETE
        assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    ledger = type(ledger).model_validate(
        {
            **ledger.model_dump(mode="python"),
            "planner_attempts": attempts[:1] if proof == "missing_attempt" else attempts,
        }
    )
    outcome = PreEditorOutcome(
        request_id=unit.job_id,
        status=PreEditorStatus.NEEDS_REVIEW,
        reason_codes=("planner_incomplete",)
        if proof != "nonplanner"
        else ("source_image_corrupt",),
        ledger=ledger,
        ledger_sha256=ledger.sha256,
    )
    record = plan_unit(
        run,
        unit_id,
        state="needs_review",
        reason=FORKABLE_REVIEW_REASON,
        bundle=None,
        evidence_bytes=outcome.model_dump_json().encode(),
    )
    suite = load_evaluation_suite(wp8_root, run.settings.suite.suite_path)
    expectation = fork_expectation(
        run,
        run.slot(slug("C03", SDXL)),
        record,
        case=suite.case("C03"),
        capability_id=CAPABILITY,
        qwen_provider_id=QWEN_PROVIDER,
        qwen_model_id=QWEN_MODEL,
    )
    assert expectation["allowed_ledger_sources"] == (
        ["stronger_model_simulation", "reviewer_corrected"]
        if proof == "complete" or proof.endswith("terminal")
        else []
    )
    if proof == "complete" or proof.endswith("terminal"):
        assert expectation["packet_schema_version"] == "correction-reviewed-fork-v2"
    else:
        assert expectation["allowed_plan_sources"] == []


def test_fork_and_decision_files_bind_to_the_frozen_row(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    suite = load_evaluation_suite(wp8_root, run.settings.suite.suite_path)
    case = suite.case("C01")
    record = plan_unit(run, main_unit("C01"))
    n_slot = run.slot(slug("C01", FLUX))
    w_slot = run.slot(slug("C01", FLUX, variant="W"))

    def expect(slot: MatrixSlot, parent: UnitPlanRecord) -> dict[str, object]:
        return fork_expectation(
            run,
            slot,
            parent,
            case=suite.case(slot.key.case_id),
            capability_id=CAPABILITY,
            qwen_provider_id=QWEN_PROVIDER,
            qwen_model_id=QWEN_MODEL,
        )

    n = expect(n_slot, record)
    assert n["allowed_ledger_sources"] == []
    assert n["profile_id"] == f"{FLUX}-plan"
    assert n["child_job_id"] == row_job_id(run.run_id, n_slot.key.slug)
    assert n["child_output_dir"] == f"{run.run_root_relative}/jobs/{n_slot.key.slug}"
    assert n["parent_evidence_sha256"] == record.bundle_sha256
    assert n["allowed_plan_sources"] == ["qwen_live_parent", "reviewer_corrected"]
    assert n["explicit_reference_ids"] == [] and n["reference_bundle_path"] is None
    w = expect(w_slot, record)
    references = [item.asset.asset_id for item in case.references if item.send_to_editor]
    assert w["profile_id"] == f"{FLUX}-reference" and w["explicit_reference_ids"] == references
    assert str(w["reference_bundle_path"]).endswith(f"{w_slot.key.slug}.references.json")
    assert w["allowed_plan_sources"] == ["reviewer_corrected"]

    packet = parse_fork_packet(json.dumps(packet_payload(n)).encode(), max_bytes=65_536)
    validate_fork_packet(packet, n)
    for change, message in (
        ({"child_job_id": "other-child"}, "child_job_id"),
        ({"capability_id": "other-capability"}, "capability_id"),
        ({"planner_model_id": "other-model"}, "configured Qwen"),
        ({"explicit_reference_ids": ["extra"]}, "references"),
        ({"plan_source": "stronger_model_simulation", "planner_model_id": SIMULATOR}, "allowed"),
    ):
        changed = parse_fork_packet(
            json.dumps({**packet_payload(n), **change}).encode(), max_bytes=65_536
        )
        with pytest.raises(WP8EvaluationError, match=message):
            validate_fork_packet(changed, n)
    unchanged_w = parse_fork_packet(json.dumps(packet_payload(w)).encode(), max_bytes=65_536)
    with pytest.raises(WP8EvaluationError, match="allowed"):
        validate_fork_packet(unchanged_w, w)
    corrected_w = parse_fork_packet(
        json.dumps(packet_payload(w, source="reviewer_corrected")).encode(), max_bytes=65_536
    )
    validate_fork_packet(corrected_w, w)

    failed = plan_unit(
        run, main_unit("C03"), state="needs_review", reason=FORKABLE_REVIEW_REASON, bundle=None
    )
    simulated = expect(run.slot(slug("C03", SDXL)), failed)
    assert simulated["allowed_ledger_sources"] == []
    assert simulated["parent_evidence_sha256"] == failed.planning_evidence_sha256
    assert simulated["allowed_plan_sources"] == ["stronger_model_simulation"]
    as_qwen = parse_fork_packet(
        json.dumps(packet_payload(simulated, source="stronger_model_simulation")).encode(),
        max_bytes=65_536,
    )
    with pytest.raises(WP8EvaluationError, match="simulating model"):
        validate_fork_packet(as_qwen, simulated)
    as_simulator = parse_fork_packet(
        json.dumps(
            packet_payload(
                simulated,
                source="stronger_model_simulation",
                provider="claude-code",
                model=SIMULATOR,
            )
        ).encode(),
        max_bytes=65_536,
    )
    validate_fork_packet(as_simulator, simulated)
    stopped = plan_unit(run, main_unit("C04"), state="failed", reason="planning_failed")
    with pytest.raises(WP8EvaluationError, match="forkable"):
        expect(run.slot(slug("C04", SDXL)), stopped)

    result = {
        "status": "imported",
        "child_job_id": n["child_job_id"],
        "child_etag": "1" * 64,
        "child_state": "awaiting_plan_review",
        "review_bundle_sha256": "2" * 64,
        "plan_sha256": "3" * 64,
        "semantic_content_sha256": "4" * 64,
        "lineage_sha256": "5" * 64,
        "created": True,
        "model_or_editor_invoked": False,
    }
    with pytest.raises(WP8EvaluationError, match="another child"):
        fork_record(
            run,
            n_slot,
            expectation=n,
            packet=packet,
            packet_sha256=DIGEST,
            result={**result, "child_job_id": "other"},
            now=NOW,
        )
    with pytest.raises(WP8EvaluationError, match="did not import"):
        fork_record(
            run,
            n_slot,
            expectation=n,
            packet=packet,
            packet_sha256=DIGEST,
            result={**result, "model_or_editor_invoked": True},
            now=NOW,
        )
    fork = fork_record(
        run, n_slot, expectation=n, packet=packet, packet_sha256=DIGEST, result=result, now=NOW
    )
    write_fork_record(run, fork)
    assert actual_lane_for(fork, record) is ActualLane.REVIEWED_PLAN
    unchanged = fork.model_copy(update={"plan_sha256": DIGEST})
    assert actual_lane_for(unchanged, record) is ActualLane.AUTONOMOUS_PLANNING

    expected = decision_expectation(run, n_slot, fork, case=case, capability_id=CAPABILITY)
    assert expected["authorization_id"] == f"{n['child_job_id']}-authorization"
    assert expected["idempotency_key"] == f"{n['child_job_id']}-register"
    assert expected["editor_seed"] == n_slot.seed
    assert expected["expected_bundle_sha256"] == fork.review_bundle_sha256
    decision = parse_plan_decision(
        json.dumps(decision_payload(expected)).encode(), max_bytes=65_536
    )
    validate_plan_decision(decision, expected)
    widened = decision_payload(expected)
    widened["support_evidence"]["config_sha256"] = run.profile(f"{FLUX}-dilation-2px").config_sha256
    with pytest.raises(WP8EvaluationError, match="another profile configuration"):
        validate_plan_decision(
            parse_plan_decision(json.dumps(widened).encode(), max_bytes=65_536), expected
        )
    reseeded = {**decision_payload(expected), "editor_seed": 7}
    with pytest.raises(WP8EvaluationError, match="editor_seed"):
        validate_plan_decision(
            parse_plan_decision(json.dumps(reseeded).encode(), max_bytes=65_536), expected
        )
    with_reference = decision_payload(expected, references=("extra",))
    with pytest.raises(WP8EvaluationError, match="references"):
        validate_plan_decision(
            parse_plan_decision(json.dumps(with_reference).encode(), max_bytes=65_536), expected
        )


def _executed(
    run: FrozenRun,
    case_id: str,
    route: str,
    *,
    severity: int | None,
    scored: bool = True,
    global_regions: tuple[str, ...] = (),
    raw_sha: str | None = None,
    variant: str = "N",
) -> str:
    """Record one debited 0-px baseline row with its candidates and primary scores."""

    slot = run.slot(slug(case_id, route, variant=variant))
    unit_id = unit_id_for(slot)
    record = load_unit_plan(run, unit_id) or plan_unit(run, unit_id)
    append_receipt(run, plan_receipt(run, slot, record, case=None))
    profile_id = row_profile_id(slot, run.settings)
    job = row_job_id(run.run_id, slot.key.slug)
    persist_debit(
        run,
        slot=slot,
        job_id=job,
        authorization_id=f"{job}-authorization",
        profile_id=profile_id,
        now=NOW,
    )
    profile = run.profile(profile_id)
    expected = {
        "job_id": job,
        "actor_id": profile.development_actor_id,
        "expected_job_etag": DIGEST,
        "expected_bundle_sha256": DIGEST,
        "approved_plan_sha256": DIGEST,
        "authorization_id": f"{job}-authorization",
        "idempotency_key": f"{job}-register",
        "service_id": route,
        "capability_id": CAPABILITY,
        "editor_seed": slot.seed,
        "config_sha256": profile.config_sha256,
    }
    run.store.create_bytes(
        f"review/{slot.key.slug}.decision.json",
        json.dumps(decision_payload(expected, global_regions=global_regions)).encode(),
    )
    digests = {
        role: hashlib.sha256(f"{slot.key.slug}-{role}".encode()).hexdigest()
        for role in ("raw", "final")
    }
    freeze_test_comparison(run, slot)
    artifacts = [
        {
            "kind": kind,
            "relative_path": f"jobs/{slot.key.slug}/{role}.png",
            "sha256": digests[role],
            "byte_count": 16,
            "media_type": "image/png",
        }
        for kind, role in (("raw_candidate", "raw"), ("composite_candidate", "final"))
    ]
    append_receipt(
        run,
        make_row(
            run,
            slot,
            stage="execute",
            outcome="candidate_pending_review",
            generation_calls=1,
            job_id=job,
            parent_job_id=record.job_id,
            authorization_id=f"{job}-authorization",
            actual_lane="reviewed_plan",
            operator_assisted=True,
            seed=slot.seed,
            artifacts=artifacts,
        ),
    )
    if scored:
        scorer = run.settings.scoring.primary_scorer
        for role in ("raw", "final"):
            candidate = digests[role] if raw_sha is None or role == "final" else raw_sha
            run.store.create_json(
                score_path(run, scorer.scorer_id, slot.key.slug, role),
                {
                    "schema_version": "r2-wp8-score-v1",
                    "run_id": run.run_id,
                    "row_slug": slot.key.slug,
                    "image_role": role,
                    "candidate_sha256": candidate,
                    "rubric_sha256": run.settings.scoring.rubric_sha256,
                    "scorer": scorer.model_dump(mode="json"),
                    "review_label": "agent review under user delegation",
                    "scored_at": "2026-10-03T13:00:00+00:00",
                    "inspection_scale": "canonical_and_final_display",
                    "viewed": True,
                    "semantic": 3,
                    "preservation": 3,
                    "naturalness": 3,
                    "defect_severity": severity if role == "raw" else 0,
                    "requirement_verdicts": [],
                    "preservation_verdicts": [
                        {
                            "goal_id": "preserve-"
                            + hashlib.sha256(b"Keep scene.").hexdigest()[:24],
                            "verdict": "preserved",
                            "rationale": "test-owned",
                        }
                    ],
                    "rationale": "test-owned score",
                },
            )
    return slot.key.slug


def test_dilation_selection_freezes_a_ranked_subset_after_the_baseline(wp8_root: Path) -> None:
    def one_per_family(raw: dict[str, Any]) -> None:
        raw["dilation"]["max_case_variants_per_editor"] = 1

    write_settings(wp8_root, one_per_family)
    run = prepare(wp8_root)
    assert run.sheet.reservations[EditorFamily.SDXL][GenerationPhase.DILATION] == 2
    worst = _executed(run, "C03", SDXL, severity=3)
    capped = _executed(run, "C04", SDXL, severity=1)
    global_edit = _executed(run, "C06", SDXL, severity=4, global_regions=("region-global",))
    unscored = _executed(run, "C07", SDXL, severity=None, scored=False)
    clean = _executed(run, "C10", SDXL, severity=0)
    select_dilation(run, now=NOW)
    selection, _ = run.store.read_json(DILATION_SELECTION_NAME)
    sdxl, flux = selection["families"]
    assert sdxl["status"] == "selected" and sdxl["calls"] == 2
    assert [item["baseline_slug"] for item in sdxl["selected"]] == [worst]
    assert sdxl["selected"][0]["severity"] == 3
    reasons = {item["baseline_slug"]: item["reason"] for item in sdxl["excluded"]}
    assert reasons[capped] == "beyond_subset_cap"
    assert reasons[global_edit] == "global_edit_excluded"
    assert reasons[unscored] == "score_missing"
    assert reasons[clean] == "below_defect_minimum"
    assert reasons[slug("C12", SDXL)] == "no_generation"
    assert (flux["status"], flux["reason"]) == ("not_run", "no_eligible_defect")
    flux_reasons = {item["baseline_slug"]: item["reason"] for item in flux["excluded"]}
    assert flux_reasons[slug("C01", FLUX, variant="W")] == "no_generation"
    rows = [item for item in all_slots(run) if item.key.experiment_stratum is Stratum.DILATION]
    assert [item.key.slug for item in rows] == [
        slug("C03", SDXL, stratum="dilation", px=2),
        slug("C03", SDXL, stratum="dilation", px=4),
    ]
    assert {item.generation_phase for item in rows} == {GenerationPhase.DILATION}
    assert {item.seed for item in rows} == {run.slot(worst).seed}
    assert row_profile_id(rows[1], run.settings) == f"{SDXL}-dilation-4px"
    with pytest.raises(WP8EvaluationError, match="already frozen"):
        select_dilation(run, now=NOW)


def test_dilation_selection_refuses_a_score_of_another_candidate(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    _executed(run, "C03", SDXL, severity=3, raw_sha="9" * 64)
    with pytest.raises(WP8EvaluationError, match="binds another candidate"):
        select_dilation(run, now=NOW)
    assert not run.store.exists(DILATION_SELECTION_NAME)


def test_non_default_defect_minimum_excludes_milder_defects(wp8_root: Path) -> None:
    def stricter(raw: dict[str, Any]) -> None:
        raw["dilation"]["defect_min_score"] = 3

    write_settings(wp8_root, stricter)
    run = prepare(wp8_root)
    mild = _executed(run, "C04", SDXL, severity=2)
    severe = _executed(run, "C03", SDXL, severity=3)
    select_dilation(run, now=NOW)
    selection, _ = run.store.read_json(DILATION_SELECTION_NAME)
    sdxl = selection["families"][0]
    assert selection["defect_min_score"] == 3
    # Severity 2 would be selected under the example's minimum of 1.
    assert [item["baseline_slug"] for item in sdxl["selected"]] == [severe]
    reasons = {item["baseline_slug"]: item["reason"] for item in sdxl["excluded"]}
    assert reasons[mild] == "below_defect_minimum"


def test_non_default_manifest_bound_refuses_the_seal_and_writes_nothing(wp8_root: Path) -> None:
    def small(raw: dict[str, Any]) -> None:
        raw["limits"]["max_manifest_bytes"] = 1_024

    write_settings(wp8_root, small)
    run = prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="exceeds max_manifest_bytes"):
        seal_run(run, now=NOW)
    assert not run.store.exists(run.settings.paths.manifest_name)


def test_seal_lists_every_row_and_validation_detects_later_changes(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    thinking_unit = f"thinking--planner_on--{SUITE_ID}--C03"
    thinking = run.slot(slug("C03", PLANNER, stratum="thinking", arm="planner_on"))
    append_receipt(run, plan_receipt(run, thinking, plan_unit(run, thinking_unit), case=None))
    edit = run.slot(slug("C03", SDXL))
    append_receipt(run, plan_receipt(run, edit, plan_unit(run, main_unit("C03")), case=None))
    record_phase(run, "plan", {"units": 2})
    assert final_outcome(edit, load_receipts(run.store, edit.key.slug)) == (
        Outcome.NOT_RUN,
        PLAN_DECISION_ABSENT,
    )
    seal_run(run, now=NOW)
    manifest, _ = run.store.read_json(run.settings.paths.manifest_name)
    rows = {item["slug"]: item for item in manifest["rows"]}
    assert len(rows) == len(run.slots)
    assert rows[thinking.key.slug]["final_outcome"] == "plan_ready"
    assert rows[edit.key.slug]["final_reason_code"] == PLAN_DECISION_ABSENT
    assert rows[slug("C04", SDXL)]["final_reason_code"] == PHASE_NOT_REACHED
    assert manifest["counts"]["main_slots"] == 48
    assert manifest["counts"]["main_active_slots"] == 32
    assert manifest["counts"]["main_excluded_slots"] == 16
    assert (manifest["qwen_phase_status"], manifest["delivery_label"]) == ("excluded", "two_editor")
    assert manifest["family_seal_sha256"] is None and manifest["qwen_admission_sha256"] is None
    assert [item["path"] for item in manifest["sealed_files"]["phases"]] == ["phases/001-plan.json"]
    report = validate_run(wp8_root, run.run_root_relative)
    assert report["status"] == "valid" and report["rows"] == len(run.slots)
    writers: tuple[Callable[[], object], ...] = (
        lambda: seal_run(run, now=NOW),
        lambda: record_phase(run, "late", {}),
        lambda: select_dilation(run, now=NOW),
    )
    for write in writers:
        with pytest.raises(WP8EvaluationError, match="sealed"):
            write()
    # Writes that bypass the store API are still detected by validation.
    run.store.create_json("phases/002-late.json", {"tampered": True})
    with pytest.raises(WP8EvaluationError, match="sealed run file changed"):
        validate_run(wp8_root, run.run_root_relative)
    run.store.create_bytes(f"receipts/{edit.key.slug}/02-execute.json", b"{}")
    with pytest.raises(WP8EvaluationError):
        validate_run(wp8_root, run.run_root_relative)


def test_reload_reverifies_settings_profiles_and_implementation(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    again = load_frozen_run(wp8_root, run.run_root_relative)
    assert again.freeze_sha256 == run.freeze_sha256 and again.units == run.units
    assert set(again.profiles) == set(run.profiles)
    assert run.freeze["implementation"]["scripts/wp8_editor_comparison.py"] is None
    assert "image_correction/wp8_evaluation.py" in run.freeze["implementation"]
    # The run script appearing, and any prompt byte changing, both count as drift.
    harness = wp8_root / "scripts/wp8_editor_comparison.py"
    harness.parent.mkdir(parents=True)
    harness.write_text("changed\n", encoding="utf-8")
    with pytest.raises(WP8EvaluationError, match="implementation changed"):
        load_frozen_run(wp8_root, run.run_root_relative)
    harness.unlink()
    prompt = next(path for path in sorted((wp8_root / "prompts").rglob("*")) if path.is_file())
    prompt_bytes = prompt.read_bytes()
    prompt.write_bytes(prompt_bytes + b"\n")
    with pytest.raises(WP8EvaluationError, match="implementation changed"):
        load_frozen_run(wp8_root, run.run_root_relative)
    prompt.write_bytes(prompt_bytes)
    assert load_frozen_run(wp8_root, run.run_root_relative).freeze_sha256 == run.freeze_sha256
    profile = wp8_root / run.profile(f"{SDXL}-plan").relative_path
    original = profile.read_bytes()
    profile.write_bytes(original + b"# edited\n")
    with pytest.raises(WP8EvaluationError, match="changed after its receipt"):
        load_frozen_run(wp8_root, run.run_root_relative)
    profile.write_bytes(original)
    settings = wp8_root / SETTINGS_PATH
    settings.write_bytes(settings.read_bytes() + b"# edited\n")
    with pytest.raises(WP8EvaluationError, match="changed after its freeze"):
        load_frozen_run(wp8_root, run.run_root_relative)


def test_candidate_review_file_is_strict_and_bounded() -> None:
    body = {
        "schema_version": "r2-wp8-candidate-review-v1",
        "run_id": "t1",
        "row_slug": slug("C03", SDXL),
        "job_id": "job",
        "expected_etag": DIGEST,
        "decision": "accept",
        "reviewer_id": "test-reviewer",
        "reviewed_at": "2026-10-03T12:00:00+00:00",
        "rationale": "visible edit matches",
    }
    review = parse_candidate_review(json.dumps(body).encode(), max_bytes=4_096, max_text=64)
    assert review.decision == "accept"
    for change, kwargs in (
        ({"reviewed_at": "2026-10-03T12:00:00"}, {}),
        ({"decision": "maybe"}, {}),
        ({"extra": True}, {}),
        ({}, {"max_text": 4}),
        ({}, {"max_bytes": 16}),
    ):
        bounds = {"max_bytes": 4_096, "max_text": 64, **kwargs}
        with pytest.raises(WP8EvaluationError):
            parse_candidate_review(json.dumps({**body, **change}).encode(), **bounds)


def test_run_store_is_create_only_contained_and_canonical(wp8_root: Path) -> None:
    run = prepare(wp8_root)
    store = run.store
    store.create_json("notes/one.json", {"a": 1})
    with pytest.raises(WP8EvaluationError, match="already exists"):
        store.create_json("notes/one.json", {"a": 1})
    for bad in ("../escape.json", "a\\b.json", "/abs.json", "a/./b.json", "c:x.json", ""):
        with pytest.raises(WP8EvaluationError, match="normalized relative"):
            store.create_json(bad, {})
    store.create_bytes("notes/spaced.json", b'{"a": 1}')
    with pytest.raises(WP8EvaluationError, match="not canonical"):
        store.read_json("notes/spaced.json")
    with pytest.raises(WP8EvaluationError, match="outside runs"):
        RunStore.open(wp8_root, "configs", max_record_bytes=4096)
    target = wp8_root / "runs/elsewhere"
    target.mkdir()
    link = store.run_root / "notes" / "linked"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"cannot create a test link here: {error}")
    try:
        with pytest.raises(WP8EvaluationError, match="links or junctions"):
            store.create_json("notes/linked/x.json", {})
        with pytest.raises(WP8EvaluationError, match="never contain links"):
            store.list("notes")
    finally:
        # Remove the link itself, never its target's contents.
        if sys.platform == "win32":
            link.rmdir()
        else:
            link.unlink()
    assert not (target / "x.json").exists()


@pytest.mark.parametrize("verification_seconds", [120.0, 240.0])
def test_qwen_candidate_floor_reserves_post_generation_verification(
    wp8_root: Path,
    verification_seconds: float,
) -> None:
    write_settings(wp8_root, include_qwen)
    floor = 1485.0 + verification_seconds

    def selected(raw: dict[str, Any]) -> None:
        raw["vision"]["request_timeout_seconds"] = verification_seconds
        raw["correction"]["service"].update(
            planning_timeout_seconds=200.0,
            support_timeout_seconds=350.0,
            reference_timeout_seconds=30.0,
            cleanup_timeout_seconds=25.0,
            candidate_timeout_seconds=floor,
            job_timeout_seconds=floor + 230.0,
        )

    write_qwen_profile(wp8_root, selected)
    settings_ = parse_wp8_settings((wp8_root / SETTINGS_PATH).read_bytes())
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)

    def too_short(raw: dict[str, Any]) -> None:
        selected(raw)
        raw["correction"]["service"]["candidate_timeout_seconds"] = floor - 1.0

    write_qwen_profile(wp8_root, too_short)
    resolved = load_runtime_settings(QWEN_PROFILE, wp8_root)
    with pytest.raises(WP8EvaluationError, match="Qwen candidate deadline"):
        validate_route_profile(resolved, settings_.route(QWEN_ROUTE), settings_, reference=False)
