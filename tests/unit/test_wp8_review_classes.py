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
from test_wp8_contracts import score
from test_wp8_evaluation import (  # noqa: F401
    FLUX,
    NOW,
    SDXL,
    _executed,
    prepare,
    receipts,
    wp8_root,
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
    ScoreRecord,
    Stratum,
    ThinkingArm,
    WP8ContractError,
    canonical_json,
)
from image_correction.wp8_evaluation import (
    DILATION_SELECTION_NAME,
    WP8EvaluationError,
    bind_comparison,
    load_comparison,
    load_score,
    parse_plan_decision,
    record_phase,
    require_matched_comparison,
    reviewer_file_path,
    score_path,
    seal_run,
    select_dilation,
    unit_id_for,
)
from image_correction.wp8_live import import_step_baseline, run_execute_phase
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
    result = wp8_report.render_report(run, now=NOW)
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
