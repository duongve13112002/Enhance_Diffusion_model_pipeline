"""Round-1 class regressions: CPU only, typed fixture evidence and labelled doubles."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_wp8_contracts import PLAN, score
from test_wp8_contracts import row as row_payload
from test_wp8_evaluation import (  # noqa: F401
    FLUX,
    NOW,
    SDXL,
    _executed,
    include_qwen,
    main_unit,
    plan_unit,
    prepare,
    receipts,
    wp8_root,
    write_settings,
)
from test_wp8_live import (
    C03,
    baseline_import_document,
    fork_row,
    import_sdxl_baseline,
    live,
    sdxl_identity,
)
from test_wp8_live_runtime import BEFORE, idle, snap, tw, watchdog
from test_wp8_report import (
    _only_measured,
    _thinking_run,
    candidate,
    import_doc,
    score_doc,
)

from image_correction import wp8_report
from image_correction.wp8_contracts import (
    Disposition,
    EditorFamily,
    GenerationPhase,
    MatrixSlot,
    Outcome,
    ReferenceVariant,
    RowRecord,
    ScoreRecord,
    Stratum,
    ThinkingArm,
    WP8ContractError,
    canonical_json,
)
from image_correction.wp8_evaluation import (
    DILATION_SELECTION_NAME,
    FrozenRun,
    WP8EvaluationError,
    append_receipt,
    bind_comparison,
    is_zero_call,
    load_comparison,
    load_receipts,
    load_score,
    load_unit_plan,
    make_row,
    parse_plan_decision,
    plan_receipt,
    qwen_phase_slot,
    record_phase,
    require_matched_comparison,
    reviewer_file_path,
    score_path,
    seal_editor_families,
    seal_run,
    select_dilation,
    unit_id_for,
)
from image_correction.wp8_live import (
    import_step_baseline,
    load_live_inputs,
    placement_case_ids,
    run_execute_phase,
    run_ground_phase,
)
from image_correction.wp8_live_io import InfrastructureStopError
from image_correction.wp8_live_runtime import load_baseline


@pytest.mark.parametrize("phase", ["finishing", "idle", "decoding"])
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"first": 7.0}, "first_step_stall"),
        ({"max_step": 4.0}, "step_stall"),
        ({"tail": 5.0}, "tail_stall"),
        ({"since": 901.0}, "generation_deadline"),
    ],
)
def test_final_watchdog_checks_all_history(phase: str, change: dict[str, Any], reason: str) -> None:
    values: dict[str, Any] = {
        "phase": phase,
        "steps": 4,
        "call": 4,
        "since": 10.0,
        "tail": 1.0,
        "completed": True,
    }
    values.update(change)
    decision = watchdog().finalize(snap(tw(**values), idle(1)), 20.0)
    assert (decision.action, decision.trigger) == ("trigger", reason)


@pytest.mark.parametrize("missing", ["first", "max_step", "tail", "since", "total"])
def test_final_watchdog_requires_complete_telemetry(missing: str) -> None:
    values: dict[str, Any] = {
        "phase": "idle",
        "steps": 4,
        "call": 4,
        "total": 4,
        "since": 10.0,
        "tail": 1.0,
        "completed": True,
    }
    values[missing] = None
    assert watchdog().finalize(snap(tw(**values), idle(1)), 20.0).trigger == "telemetry_unavailable"
    assert watchdog().finalize(None, 20.0).trigger == "telemetry_unavailable"
    assert watchdog().finalize(BEFORE, 20.0).trigger == "telemetry_unavailable"


@pytest.mark.parametrize("mode", ["slow", "missing"])
def test_durable_completion_cannot_bypass_watchdog(
    wp8_root: Path,  # noqa: F811
    mode: str,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    import_sdxl_baseline(env)
    env.sim.dispatch = [("awaiting_candidate_review", None)]
    final = tw(
        phase="finishing", steps=4, call=4, first=4.0, max_step=2.0, tail=0.8, completed=True
    )
    env.sim.telemetry = [snap(idle(0)), 503 if mode == "missing" else snap(final)]
    with pytest.raises(InfrastructureStopError, match="watchdog"):
        run_execute_phase(env.run, env.ctx, env.inputs)
    row = receipts(env.run, C03)[-1]
    assert row.outcome.value == "failed"
    assert row.watchdog is not None and row.watchdog.triggered
    assert row.watchdog.trigger_reason == (
        "telemetry_unavailable" if mode == "missing" else "first_step_stall"
    )
    assert not env.run.store.exists(f"review-requests/{C03}.candidate.json")


@given(
    st.sampled_from(["source", "semantic", "support", "references", "seed"]),
    st.integers(min_value=1, max_value=1000),
    st.booleans(),
)
def test_comparison_equality_property(field: str, delta: int, projection: bool) -> None:
    original = {
        "source": 0,
        "semantic": 0,
        "support": 0,
        "references": [0, 1],
        "seed": 0,
        "reference_assignments": ["a"],
    }
    changed = copy.deepcopy(original)
    changed[field] = delta
    with pytest.raises(WP8EvaluationError, match="identity differs"):
        require_matched_comparison(original, changed, reference_projection=projection)
    changed = {**original, "reference_assignments": ["b"]}
    if projection:
        require_matched_comparison(original, changed, reference_projection=True)
    else:
        with pytest.raises(WP8EvaluationError):
            require_matched_comparison(original, changed, reference_projection=False)


def test_comparison_revalidates_changed_support_and_packet(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    slot = env.run.slot(C03)
    data = env.run.store.read_bytes(reviewer_file_path(C03, "decision"), max_bytes=65_536)
    decision = parse_plan_decision(data, max_bytes=65_536)
    bind_comparison(env.run, slot, fork, decision, case=env.inputs.case_for(slot))
    assert load_comparison(env.run, C03)["seed"] == slot.seed
    changed = dataclasses.replace(
        decision,
        support_evidence=dataclasses.replace(
            decision.support_evidence, approved_global_region_ids=frozenset({"other"})
        ),
    )
    body = json.loads(data)
    body["support_evidence"]["approved_global_region_ids"] = ["other"]
    env.run.store.path(reviewer_file_path(C03, "decision")).write_bytes(json.dumps(body).encode())
    with pytest.raises(WP8EvaluationError, match="identity differs"):
        bind_comparison(env.run, slot, fork, changed, case=env.inputs.case_for(slot))
    env.run.store.path(reviewer_file_path(C03, "fork")).write_bytes(b"{}")
    with pytest.raises(WP8EvaluationError, match="packet changed"):
        bind_comparison(env.run, slot, fork, decision, case=env.inputs.case_for(slot))


@given(st.sets(st.sampled_from(["a", "b", "c"])), st.sets(st.sampled_from(["a", "b", "c"])))
def test_preservation_coverage_property(required: set[str], supplied: set[str]) -> None:
    payload = score(
        preservation_verdicts=[
            {"goal_id": item, "verdict": "preserved", "rationale": "test"}
            for item in sorted(supplied)
        ]
    )
    record = ScoreRecord.model_validate(payload)
    if required and required == supplied:
        record.require_coverage(frozenset(required), frozenset({"canonical", "final_display"}))
    else:
        with pytest.raises(WP8ContractError, match="preservation goals"):
            record.require_coverage(frozenset(required), frozenset({"canonical", "final_display"}))


@pytest.mark.parametrize("role", ["raw", "final"])
@pytest.mark.parametrize("kind", ["empty", "substituted", "canonical_only", "display_only"])
def test_score_import_and_reload_require_context(
    wp8_root: Path,  # noqa: F811
    role: Literal["raw", "final"],
    kind: str,
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C03", SDXL)
    payload = score_doc(run, row, role)
    if kind == "empty":
        payload["preservation_verdicts"] = []
    elif kind == "substituted":
        payload["preservation_verdicts"][0]["goal_id"] = "unrelated"
    else:
        payload["inspection_scale"] = "canonical" if kind == "canonical_only" else "final_display"
    with pytest.raises(WP8EvaluationError, match=r"preservation goals|inspection scales"):
        wp8_report.import_scores(run, import_doc(run, [payload]))
    path = score_path(run, run.settings.scoring.primary_scorer.scorer_id, row, role)
    assert not run.store.exists(path)
    run.store.create_json(path, payload)
    with pytest.raises(WP8EvaluationError, match=r"preservation goals|inspection scales"):
        load_score(run, run.settings.scoring.primary_scorer.scorer_id, row, role)


def test_aggregate_planning_time_never_enables_a_stage(
    wp8_root: Path,  # noqa: F811
) -> None:
    model = _only_measured(
        _thinking_run(
            wp8_root, "t1", off_missing=("q1",), on_missing=(), on=13.0, stage_evidence=False
        )
    )
    planner = wp8_report.thinking_summary(model)[0]
    assert planner.max_time_ratio is None and planner.fixed == 0
    assert planner.gate.startswith("keep off:")


def test_prepare_seal_report_does_not_claim_measured_or_complete(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    seal_run(run, now=NOW)
    result: dict[str, Any] = dict(wp8_report.render_report(run, now=NOW))
    assert result["gallery_complete"] is False and result["comparison_complete"] is False
    assert result["completeness"] == {
        "run_accounting": False,
        "scoring": True,
        "lifecycle": True,
        "delivery": False,
    }
    text = (wp8_root / str(result["gallery"])).read_text(encoding="utf-8")
    assert "PM sample: not applicable" in text and "SDXL: not measured in this run" in text


@pytest.mark.parametrize("with_native", [False, True])
def test_reference_dilation_has_truthful_exclusion(
    wp8_root: Path,  # noqa: F811
    with_native: bool,
) -> None:
    run = prepare(wp8_root)
    _executed(run, "C01", FLUX, variant="W", severity=4)
    if with_native:
        _executed(run, "C03", FLUX, severity=2)
    select_dilation(run, now=NOW)
    record, _ = run.store.read_json(DILATION_SELECTION_NAME)
    flux = next(item for item in record["families"] if item["route_id"] == FLUX)
    assert any(item["reason"] == "reference_dilation_unsupported" for item in flux["excluded"])
    assert flux["reason"] == (None if with_native else "reference_dilation_unsupported")
    assert flux["calls"] == (2 if with_native else 0)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "unknown"},
        {"identity_sha256": "1" * 64},
        {"route_id": FLUX},
        {"source": "imported"},
        {"status": "unusable"},
        {"tail_seconds": 0.0},
        {"first_step_seconds": -1.0},
        {"total_steps": True},
        {"telemetry_generation": None},
        {"job_id": None},
    ],
)
def test_baseline_import_refuses_unverified_calibration(
    wp8_root: Path,  # noqa: F811
    change: dict[str, Any],
) -> None:
    env = live(wp8_root)
    body = baseline_import_document(env, **change)
    with pytest.raises(WP8EvaluationError):
        import_step_baseline(env.run, env.ctx, json.dumps(body).encode(), now=NOW)
    assert load_baseline(env.run, *sdxl_identity(env)).state == "absent"


def test_baseline_import_retains_verified_source(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    body = baseline_import_document(env, first_step_seconds=2.5)
    stored = import_step_baseline(env.run, env.ctx, json.dumps(body).encode(), now=NOW)
    record, _ = env.run.store.read_json(stored.relative_path)
    assert record["first_step_seconds"] == 2.5
    assert record["source_report_path"] == body["source_report_path"]
    assert record["source_report_sha256"] == body["source_report_sha256"]


def test_reload_rederives_preservation_context_despite_rehashed_claim(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C03", SDXL)
    path = f"comparisons/{row}--binding.json"
    binding, _ = run.store.read_json(path)
    context, _ = run.store.read_json(binding["comparison_path"])
    context["identity"]["preservation_goal_ids"] = ["substituted"]
    encoded = canonical_json(context)
    run.store.path(binding["comparison_path"]).write_bytes(encoded)
    binding["comparison_sha256"] = hashlib.sha256(encoded).hexdigest()
    run.store.path(path).write_bytes(canonical_json(binding))
    with pytest.raises(WP8EvaluationError, match="identity differs"):
        load_comparison(run, row)


def test_pm_sample_cannot_omit_preservation_evidence(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C03", SDXL)
    wp8_report.import_scores(
        run, import_doc(run, [score_doc(run, row, role) for role in ("raw", "final")])
    )
    seal_run(run, now=NOW)
    wp8_report.select_pm_sample(run, now=NOW)
    payload = score_doc(run, row, "final", pm=True)
    payload["preservation_verdicts"] = []
    with pytest.raises(WP8EvaluationError, match="preservation goals"):
        wp8_report.import_scores(run, import_doc(run, [payload]))


@pytest.mark.parametrize("phase", ["job-begin", "phase-stop"])
def test_active_or_unreleased_work_blocks_lifecycle(
    wp8_root: Path,  # noqa: F811
    phase: str,
) -> None:
    run = prepare(wp8_root)
    payload = (
        {"label": "active"}
        if phase == "job-begin"
        else {"reason_code": "resource_release_unverified"}
    )
    record_phase(run, phase, payload)
    seal_run(run, now=NOW)
    result = wp8_report.render_report(run, now=NOW)
    completeness = result["completeness"]
    assert isinstance(completeness, dict) and completeness["lifecycle"] is False
    assert result["comparison_complete"] is False


def test_audit_gate_uses_audit_time_and_matched_inputs(
    wp8_root: Path,  # noqa: F811
) -> None:
    model = _only_measured(
        _thinking_run(wp8_root, "t1", off_missing=("q1",), on_missing=(), on=110.0)
    )
    rows = {}
    for slug, row in model.rows.items():
        if row.record is None or row.record.planning is None:
            continue
        is_on = row.slot.key.experiment_stratum is Stratum.THINKING
        if is_on and row.slot.key.thinking_arm is not ThinkingArm.PLANNER_ON:
            continue
        payload = row.record.model_dump(mode="json")
        payload["timings"]["planning_seconds"] = 110.0 if is_on else 101.0
        payload["planning"]["stage_measurements"] = [
            {
                "stage": "audit",
                "input_sha256": "a" * 64,
                "attempts": 1,
                "seconds": 10.0 if is_on else 1.0,
                "failed": not is_on,
            }
        ]
        slot = row.slot
        if is_on:
            slot = dataclasses.replace(
                slot, key=dataclasses.replace(slot.key, thinking_arm=ThinkingArm.AUDIT_ON)
            )
        rows[slug] = dataclasses.replace(
            row, slot=slot, record=type(row.record).model_validate(payload)
        )
    model = dataclasses.replace(model, rows=rows)
    [audit] = wp8_report.thinking_summary(model)
    assert audit.fixed == 1 and audit.max_time_ratio == 10.0
    assert audit.gate.startswith("keep off:")
    for slug, row in list(rows.items()):
        if row.slot.key.thinking_arm is ThinkingArm.AUDIT_ON:
            assert row.record is not None
            payload = row.record.model_dump(mode="json")
            payload["planning"]["stage_measurements"][0]["input_sha256"] = "b" * 64
            rows[slug] = dataclasses.replace(row, record=type(row.record).model_validate(payload))
    [audit] = wp8_report.thinking_summary(dataclasses.replace(model, rows=rows))
    assert audit.unpaired == 1 and audit.max_time_ratio is None


def test_first_variant_must_match_the_shared_anchor(
    wp8_root: Path,  # noqa: F811
) -> None:
    env = live(wp8_root)
    fork = fork_row(env, C03)
    slot = env.run.slot(C03)
    data = env.run.store.read_bytes(reviewer_file_path(C03, "decision"), max_bytes=65_536)
    decision = parse_plan_decision(data, max_bytes=65_536)
    # Another writer froze its common identity, but has not written its variant yet.
    env.run.store.create_json(
        f"comparisons/{unit_id_for(slot)}--shared.json",
        {
            "schema_version": "r2-wp8-comparison-shared-v1",
            "run_id": env.run.run_id,
            "unit_id": unit_id_for(slot),
            "identity": {"seed": -1},
        },
    )
    with pytest.raises(WP8EvaluationError, match="shared identity differs"):
        bind_comparison(env.run, slot, fork, decision, case=env.inputs.case_for(slot))
    assert not env.run.store.exists(f"comparisons/{C03}--binding.json")


def test_changed_context_after_registration_refuses_before_debit(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = live(wp8_root)
    fork_row(env, C03)
    original = env.operator.run

    def changed(kind: str, **kwargs: Any) -> Any:
        result = original(kind, **kwargs)
        if kind == "register":
            path = env.run.store.path(reviewer_file_path(C03, "fork"))
            path.write_bytes(path.read_bytes() + b" ")
        return result

    monkeypatch.setattr(env.operator, "run", changed)
    with pytest.raises(WP8EvaluationError, match="reviewed inputs changed"):
        run_execute_phase(env.run, env.ctx, env.inputs)
    assert env.run.store.list("debits") == ()
    assert "stop:editor-serve:60.0" in env.log


def _f5_close_rows(run: FrozenRun, pending_kind: str = "none") -> None:
    """Sol's reproduction: real storage/phases, explicitly synthetic planning stops."""
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    for case_id in placement_case_ids(run, inputs):
        plan_unit(
            run,
            main_unit(case_id),
            state="needs_review",
            reason="placement_review_required",
            bundle=None,
            audit_plan=None,
            reason_codes=(),
        )
    for slot in run.slots:
        if is_zero_call(slot) or load_receipts(run.store, slot.key.slug):
            continue
        if pending_kind == "qwen" and qwen_phase_slot(run.settings, slot):
            continue
        selected = slot.generation_phase is not None and (
            (
                pending_kind == "native"
                and slot.key.experiment_stratum is Stratum.MAIN
                and slot.key.reference_variant is ReferenceVariant.WITHOUT
            )
            or (
                pending_kind == "reference"
                and slot.key.experiment_stratum is Stratum.MAIN
                and slot.key.reference_variant is ReferenceVariant.WITH
            )
            or (pending_kind == "cancel" and slot.generation_phase is GenerationPhase.CANCEL_PROBE)
        )
        if selected:
            unit = unit_id_for(slot)
            record = load_unit_plan(run, unit) or plan_unit(run, unit)
            append_receipt(run, plan_receipt(run, slot, record, case=None))
        else:
            append_receipt(
                run,
                make_row(
                    run,
                    slot,
                    stage="plan",
                    outcome="review",
                    reason_code="placement_review_required",
                ),
            )
    if pending_kind != "ground":
        run_ground_phase(run, inputs)
    if pending_kind != "selection":
        select_dilation(run, now=NOW)


def _f5_report_and_deliver(run: FrozenRun, *, complete: bool) -> dict[str, Any]:
    seal_run(run, now=NOW)
    result: dict[str, Any] = dict(wp8_report.render_report(run, now=NOW))
    assert result["completeness"]["run_accounting"] is complete
    assert result["gallery_complete"] is complete
    assert result["comparison_complete"] is False
    html = (run.store.project_root / result["gallery"]).read_text(encoding="utf-8")
    assert ("Gallery complete;" in html) is complete
    assert ("Gallery INCOMPLETE:" in html) is not complete
    report, _ = run.store.read_json("reports/v001/report.json")
    packet, _ = run.store.read_json(report["packet"]["path"])
    assert report["completeness"] == result["completeness"]
    packet_html = run.store.read_bytes(
        str(Path(report["packet"]["path"]).parent.as_posix()) + "/" + packet["html"]["path"],
        max_bytes=run.settings.limits.max_report_bytes,
    ).decode("utf-8")
    assert ("Gallery complete;" in packet_html) is complete
    # This writes local JSON only. No publishing, network or real artifact is involved.
    stored = wp8_report.record_delivery(
        run, "v001", "https://claude.ai/artifact/test-only-f5", now=NOW
    )
    delivery, _ = run.store.read_json(stored.relative_path)
    assert delivery["completeness"] == {**result["completeness"], "delivery": True}
    assert delivery["comparison_complete"] is complete
    return result


@pytest.mark.parametrize(
    ("pending_kind", "count"), [("native", 14), ("reference", 1), ("cancel", 3)]
)
def test_f5_plans_without_decisions_cannot_complete(
    wp8_root: Path,  # noqa: F811
    pending_kind: str,
    count: int,
) -> None:
    run = prepare(wp8_root)
    _f5_close_rows(run, pending_kind)
    _f5_report_and_deliver(run, complete=False)
    manifest, _ = run.store.read_json("manifest.json")
    mapped = [
        r for r in manifest["rows"] if r["final_reason_code"] == "plan_review_decision_absent"
    ]
    assert len(mapped) == count
    assert all(
        load_receipts(run.store, r["slug"])[-1][2].outcome is Outcome.PLAN_READY for r in mapped
    )


@pytest.mark.parametrize("missing", ["ground", "selection", "qwen", "candidate"])
def test_f5_missing_work_cannot_complete(wp8_root: Path, missing: str) -> None:  # noqa: F811
    if missing == "qwen":
        write_settings(wp8_root, include_qwen)
    run = prepare(wp8_root)
    if missing == "candidate":
        candidate(run, "C03", SDXL)
    _f5_close_rows(run, missing)
    if missing == "qwen":
        seal_editor_families(run, now=NOW)
    _f5_report_and_deliver(run, complete=False)


@pytest.mark.parametrize(
    "event", ["job-begin", "owned_cleanup_unverified", "resource_release_unverified"]
)
def test_f5_terminal_rows_do_not_hide_unfinished_lifecycle(
    wp8_root: Path,  # noqa: F811
    event: str,
) -> None:
    run = prepare(wp8_root)
    _f5_close_rows(run)
    record_phase(run, "job-begin" if event == "job-begin" else "phase-stop", {"reason_code": event})
    seal_run(run, now=NOW)
    result: dict[str, Any] = dict(wp8_report.render_report(run, now=NOW))
    assert result["completeness"]["run_accounting"] is True
    assert result["completeness"]["lifecycle"] is False
    assert result["gallery_complete"] is False
    stored = wp8_report.record_delivery(
        run, "v001", "https://claude.ai/artifact/test-only-f5", now=NOW
    )
    assert run.store.read_json(stored.relative_path)[0]["comparison_complete"] is False


def test_f5_all_terminal_review_stops_are_complete(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    _f5_close_rows(run)
    _f5_report_and_deliver(run, complete=True)


def test_f5_processed_reviewed_execution_is_complete(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    slug = candidate(run, "C03", SDXL)
    last = load_receipts(run.store, slug)[-1][2]
    # Labelled CPU evidence, not live telemetry or visual acceptance.
    reviewed = RowRecord.model_validate(
        {
            **last.model_dump(mode="json"),
            "stage": "review",
            "outcome": "review",
            "reason_code": wp8_report.EVALUATION_ACCEPTED_REASON,
            "watchdog": watchdog().evidence(
                elapsed_seconds=12.0, trigger=None, cancel_acknowledged=None, escalated=False
            ),
            "release": {
                "cancel_requested": False,
                "acknowledged_seconds": None,
                "terminal_state": "needs_review",
                "resources_returned": True,
                "host_available_delta_bytes": 0,
                "gpu_used_delta_mib": None,
                "devices": [],
                "waited_seconds": 0.0,
            },
        }
    )
    append_receipt(run, reviewed)
    wp8_report.import_scores(
        run, import_doc(run, [score_doc(run, slug, role) for role in ("raw", "final")])
    )
    _f5_close_rows(run)
    seal_run(run, now=NOW)
    wp8_report.select_pm_sample(run, now=NOW)
    wp8_report.import_scores(
        run, import_doc(run, [score_doc(run, slug, role, pm=True) for role in ("raw", "final")])
    )
    result: dict[str, Any] = dict(wp8_report.render_report(run, now=NOW))
    assert result["gallery_complete"] is True
    assert result["completeness"]["run_accounting"] is True
    stored = wp8_report.record_delivery(
        run, "v001", "https://claude.ai/artifact/test-only-f5", now=NOW
    )
    assert run.store.read_json(stored.relative_path)[0]["comparison_complete"] is True


# Independent oracle cases: labels carry the expected meaning, not the production set.
_F5_CASES = (
    ("review", "placement_review_required", "plan", 0, True),
    ("review", "planning_requires_review", "plan", 0, True),
    ("review", "plan_ready_not_authorized_for_frozen_disposition", "plan", 0, True),
    ("review", "candidate_routes_exhausted", "execute", 1, True),
    ("no_op", "planning_no_op", "plan", 0, True),
    ("completed", "candidate_accepted_by_review", "review", 1, True),
    ("completed", "candidate_accepted_automatically", "execute", 1, True),
    ("review", "evaluation_candidate_not_production_eligible", "review", 1, True),
    ("rejected", "candidate_rejected_by_review", "review", 1, True),
    ("rejected", "candidate_rejected_by_gate", "execute", 1, True),
    ("rejected", "evaluation_candidate_not_production_eligible", "execute", 1, True),
    ("unsupported", "candidate_route_unsupported", "plan", 0, True),
    ("failed", "watchdog_triggered", "execute", 1, True),
    ("failed", "watchdog_escalated", "execute", 1, True),
    ("failed", "candidate_artifact_invalid", "execute", 1, True),
    ("failed", "plan_review_dispatch_refused", "execute", 0, True),
    ("failed", "candidate_support_probe_failed", "execute", 0, True),
    ("timed_out", "job_deadline_exceeded", "plan", 0, True),
    ("timed_out", "candidate_deadline_exceeded", "execute", 1, True),
    ("cancelled", "cancellation_acknowledged", "execute", 1, True),
    ("plan_ready", None, "plan", 0, False),
    ("candidate_pending_review", None, "execute", 1, False),
    ("not_run", "plan_review_decision_absent", "plan", 0, False),
    ("not_run", "phase_not_reached", "prepare", 0, False),
    ("not_run", "qwen_admission_not_reached", "prepare", 0, False),
    ("not_run", "step_baseline_missing", "execute", 0, False),
    ("review", "candidate_review_required", "execute", 1, False),
    ("completed", "candidate_accepted_by_review", "execute", 1, False),
    ("review", "evaluation_candidate_not_production_eligible", "plan", 0, False),
    ("failed", None, "execute", 0, False),
)


def _f5_receipt_case(
    case: tuple[str, str | None, str, int, bool],
    index: int = 0,
) -> tuple[MatrixSlot, RowRecord]:
    outcome, reason, stage, calls, _ = case
    record = RowRecord.model_validate(
        row_payload(
            outcome=outcome,
            reason_code=reason,
            stage=stage,
            generation_calls=calls,
            job_id=f"synthetic-{index}" if calls or outcome == "plan_ready" else None,
            planning=PLAN if outcome == "plan_ready" else None,
        )
    )
    key = dataclasses.replace(record.row_key, case_id=f"case-{index}")
    record = RowRecord.model_validate({**record.model_dump(mode="json"), "key": key.as_json()})
    slot = MatrixSlot(
        key,
        record.family,
        record.lane,
        Disposition.EDIT,
        None,
        None,
        None,
        GenerationPhase.INITIAL,
        7,
    )
    return slot, record


@pytest.mark.parametrize("case", _F5_CASES)
def test_f5_terminal_receipt_allowlist(case: tuple[str, str | None, str, int, bool]) -> None:
    slot, record = _f5_receipt_case(case)
    assert wp8_report._row_processed(slot, record, ground=None, admission=None) is case[-1]


@given(
    cases=st.lists(st.sampled_from(_F5_CASES), max_size=30),
    missing=st.booleans(),
    ground=st.booleans(),
    selection=st.booleans(),
    unknown=st.one_of(st.none(), st.from_regex(r"unknown_[a-z]{1,16}", fullmatch=True)),
    unknown_case=st.sampled_from(_F5_CASES),
)
def test_f5_accounting_iff_allowlisted_and_delivery_cannot_upgrade(
    cases: list[tuple[str, str | None, str, int, bool]],
    missing: bool,
    ground: bool,
    selection: bool,
    unknown: str | None,
    unknown_case: tuple[str, str | None, str, int, bool],
) -> None:
    receipts_to_classify: list[tuple[MatrixSlot, RowRecord | None]] = [
        _f5_receipt_case(case, index) for index, case in enumerate(cases)
    ]
    processed = [case[-1] for case in cases]
    slot, _ = _f5_receipt_case(_F5_CASES[0], len(cases))
    if missing:
        receipts_to_classify.append((slot, None))
        processed.append(False)
    if unknown is not None:
        receipts_to_classify.append(
            _f5_receipt_case(
                (unknown_case[0], unknown, unknown_case[2], unknown_case[3], False), len(cases) + 1
            )
        )
        processed.append(False)
    # Check every generated row independently: another pending row or missing phase
    # must not mask a classifier defect in the aggregate conjunction.
    for (slot, record), expected_row in zip(receipts_to_classify, processed, strict=True):
        assert wp8_report._row_processed(slot, record, ground=None, admission=None) is expected_row
    assert wp8_report._accounting_verdict(
        receipts_to_classify, ground={}, selection={}, admission=None
    ).complete is all(processed)
    verdict = wp8_report._accounting_verdict(
        receipts_to_classify,
        ground={} if ground else None,
        selection={} if selection else None,
        admission=None,
    )
    expected = (
        all(case[-1] for case in cases) and not missing and unknown is None and ground and selection
    )
    assert verdict.complete is expected
    gates = {
        "run_accounting": verdict.complete,
        "scoring": True,
        "lifecycle": True,
        "delivery": False,
    }
    assert wp8_report._comparison_complete(gates) is False
    delivered = {**gates, "delivery": True}
    assert delivered["run_accounting"] is expected
    assert wp8_report._work_complete(delivered) is expected
    assert wp8_report._comparison_complete(delivered) is expected


@pytest.mark.parametrize("gate", ["run_accounting", "scoring", "lifecycle"])
@pytest.mark.parametrize("value", [None, False, "true", 1])
def test_f5_delivery_requires_each_named_boolean_gate(gate: str, value: object) -> None:
    gates: dict[str, object] = {
        "run_accounting": True,
        "scoring": True,
        "lifecycle": True,
        "delivery": True,
    }
    gates[gate] = value
    assert wp8_report._comparison_complete(gates) is False
    del gates[gate]
    assert wp8_report._comparison_complete(gates) is False


@pytest.mark.parametrize(
    "reason",
    [
        "stale_evidence_decision_121",
        "qwen_main_cases_only_decision_131",
        "reference_evidence_stale",
        "c2_blocked_no_continuation",
        "no_verification_replay_seam",
        "thinking_stage_not_measured",
        "phase_not_reached",
        "plan_review_decision_absent",
        "qwen_admission_not_reached",
        "step_baseline_missing",
        "unknown_reason",
    ],
)
def test_f5_not_run_needs_explicit_frozen_exclusion(reason: str) -> None:
    slot, record = _f5_receipt_case(("not_run", reason, "prepare", 0, False))
    assert not wp8_report._row_processed(slot, record, ground=None, admission=None)
    excluded = dataclasses.replace(
        slot, disposition=Disposition.NOT_RUN, reason_code=reason, generation_phase=None
    )
    expected = reason in {
        "stale_evidence_decision_121",
        "qwen_main_cases_only_decision_131",
        "reference_evidence_stale",
        "c2_blocked_no_continuation",
        "no_verification_replay_seam",
        "thinking_stage_not_measured",
    }
    assert wp8_report._row_processed(excluded, record, ground=None, admission=None) is expected
    assert not wp8_report._row_processed(excluded, None, ground=None, admission=None)


@pytest.mark.parametrize(
    "reason",
    [
        "c2_blocked_no_continuation",
        "c2_grounding_gate_not_passed",
        "continuation_requires_separate_freeze",
        "requalification_failed",
        "qwen_profile_invalid",
        "qwen_planning_identity_differs",
    ],
)
def test_f5_phase_stop_requires_matching_phase_and_receipt(reason: str) -> None:
    slot, record = _f5_receipt_case(("not_run", reason, "prepare", 0, False))
    placement = reason in {
        "c2_blocked_no_continuation",
        "c2_grounding_gate_not_passed",
        "continuation_requires_separate_freeze",
    }
    slot = dataclasses.replace(
        slot,
        key=dataclasses.replace(
            slot.key, experiment_stratum=Stratum.PLACEMENT if placement else Stratum.MAIN
        ),
        family=slot.family if placement else EditorFamily.QWEN_IMAGE_2_1,
    )
    ground = {"continuation_reason": reason} if placement else None
    admission = None if placement else {"status": "refused", "reason_code": reason}
    assert wp8_report._row_processed(slot, record, ground=ground, admission=admission)
    assert not wp8_report._row_processed(slot, record, ground=None, admission=None)
    assert not wp8_report._row_processed(
        slot,
        record,
        ground={"continuation_reason": "unknown"},
        admission={"status": "refused", "reason_code": "unknown"},
    )


def test_f5_planning_only_plan_ready_is_still_unprocessed() -> None:
    slot, record = _f5_receipt_case(("plan_ready", None, "plan", 0, False))
    slot = dataclasses.replace(slot, disposition=Disposition.PLANNING, generation_phase=None)
    assert not wp8_report._row_processed(slot, record, ground=None, admission=None)


@pytest.mark.parametrize(
    ("outcome", "reason"),
    [
        ("unsupported", "references_unsupported"),
        ("unsupported", "references_not_qualified"),
        ("review", "reference_applicability_wrong_version"),
    ],
)
def test_f5_frozen_terminal_refusal_requires_matching_disposition(
    outcome: str, reason: str
) -> None:
    slot, record = _f5_receipt_case((outcome, reason, "prepare", 0, True))
    frozen = dataclasses.replace(
        slot, disposition=Disposition(outcome), reason_code=reason, generation_phase=None
    )
    assert wp8_report._row_processed(frozen, record, ground=None, admission=None)
    assert not wp8_report._row_processed(slot, record, ground=None, admission=None)
