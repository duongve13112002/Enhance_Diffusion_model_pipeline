"""WP8 support preview phase and accounting tests with labelled CPU service doubles."""

from __future__ import annotations

import pytest

from image_correction.wp8_evaluation import WP8EvaluationError, debit_for_row, record_phase
from image_correction.wp8_live import run_support_preview_phase
from image_correction.wp8_live_io import InfrastructureStopError
from image_correction.wp8_residency import RESIDENCY_CAP_EXCEEDED
from tests.support.residency import unit_free_reservation
from tests.unit.test_wp8_evaluation import wp8_root  # noqa: F401
from tests.unit.test_wp8_live import C03, fork_row, hold_residue, live, phase_names
from tests.unit.test_wp8_live_runtime import Child, Launcher, Readiness


def test_support_preview_at_the_residency_cap_stops_before_the_job(
    wp8_root,  # noqa: F811
    monkeypatch,
):
    import image_correction.wp8_live as module

    env = live(wp8_root)
    fork_row(env, C03)
    # fork_row already froze a preview; drop it so the phase reaches its heavy section.
    env.run.store.path(f"support-previews/{C03}.json").unlink()
    # Labelled test double: the fixture plan has no `existing` region, so force the owned SAM
    # listener the preview starts for such a plan.
    real_specs = module._support_preview_specs
    monkeypatch.setattr(
        module,
        "_support_preview_specs",
        lambda run, profile, *, existing: real_specs(run, profile, existing=True),
    )
    hold_residue(env)
    env.log.clear()
    begun = phase_names(env.run).count("job-begin")
    with pytest.raises(InfrastructureStopError) as refused:
        run_support_preview_phase(env.run, env.ctx, env.inputs)
    assert refused.value.reason_code == RESIDENCY_CAP_EXCEEDED
    assert env.log == [] and phase_names(env.run).count("job-begin") == begun
    assert debit_for_row(env.run, C03) is None
    assert env.ctx.residency.reservation_count() == 1


def test_preview_rerun_is_integrity_checked_idempotent_and_pre_debit(wp8_root):  # noqa: F811
    env = live(wp8_root)
    fork = fork_row(env, C03)
    etag = env.sim.jobs[fork.child_job_id].etag
    names = phase_names(env.run)
    path = env.run.store.path(f"support-previews/{C03}.json")
    before = (path.read_bytes(), path.stat().st_mtime_ns, list(env.operator.calls))
    result = run_support_preview_phase(env.run, env.ctx, env.inputs)
    assert C03 in result["previewed"]
    assert (path.read_bytes(), path.stat().st_mtime_ns, list(env.operator.calls)) == before
    assert phase_names(env.run) == names
    assert debit_for_row(env.run, C03) is None
    assert env.sim.jobs[fork.child_job_id].etag == etag
    artifact = env.sim.records[fork.child_job_id][-1]
    env.sim.blobs[artifact.artifact_id] = b"changed test-owned frozen preview"
    with pytest.raises(WP8EvaluationError, match="artifact changed"):
        run_support_preview_phase(env.run, env.ctx, env.inputs)
    assert debit_for_row(env.run, C03) is None


def test_phase_spelling_and_sequence_are_dynamic(wp8_root):  # noqa: F811
    env = live(wp8_root)
    record_phase(env.run, "fork", {})
    record_phase(env.run, "support-preview", {})
    record_phase(env.run, "execute", {})
    assert env.run.store.list("phases") == (
        "001-fork.json",
        "002-support-preview.json",
        "003-execute.json",
    )
    with pytest.raises(WP8EvaluationError, match="phase name is invalid"):
        record_phase(env.run, "support_preview", {})
    empty = live(wp8_root, "skip")
    record_phase(empty.run, "execute", {})
    assert empty.run.store.list("phases") == ("001-execute.json",)
    assert run_support_preview_phase(empty.run, empty.ctx, empty.inputs)["previewed"] == []


def test_owned_sam_preview_lifecycle_closes_five_sessions_and_failure(wp8_root):  # noqa: F811
    from image_correction.wp8_live import _support_preview_specs
    from image_correction.wp8_live_io import InfrastructureStopError
    from image_correction.wp8_live_runtime import owned_services

    env = live(wp8_root)
    profile = env.run.profile("sdxl-images-edit-plan")
    specs = _support_preview_specs(env.run, profile, existing=True)
    assert len(specs) == 1 and specs[0].command.value == "sam3-serve"
    assert _support_preview_specs(env.run, profile, existing=False) == ()
    ready = Readiness({specs[0].readiness_base_url + "/health": [200] * 6})
    for _ in range(5):
        with owned_services(
            env.ctx.launcher,
            env.ctx.ports,
            env.run.settings.resources,
            env.ctx.clock,
            specs,
            ready,
            reservation=unit_free_reservation(specs),
        ):
            pass
    assert len([line for line in env.log if line.startswith("stop:sam3-serve:")]) == 5
    log = []
    stuck = Child("sam3-serve", log)
    stuck.stop_result = False
    with (
        pytest.raises(InfrastructureStopError),
        owned_services(
            Launcher(log, **{"sam3-serve": stuck}),
            env.ctx.ports,
            env.run.settings.resources,
            env.ctx.clock,
            specs,
            ready,
            reservation=unit_free_reservation(specs),
        ),
    ):
        pass


def test_gallery_carries_envelope_geometry_and_digest(wp8_root):  # noqa: F811
    from image_correction.support_preview import EnvelopeSupportEvidence
    from image_correction.wp8_contracts import Outcome
    from image_correction.wp8_evaluation import make_row
    from image_correction.wp8_report import _row_details, _RowView

    env = live(wp8_root)
    slot = env.run.slot(C03)
    envelope = EnvelopeSupportEvidence(
        region_id="r-host", envelope_sha256="a" * 64, area_pixels=16, box_xyxy=(1, 2, 5, 6)
    )
    record = make_row(env.run, slot, stage="execute", outcome="review", reason_code="test_review")
    view = _RowView(slot, Outcome.REVIEW, "test_review", 0, record, (), None, (envelope,))
    markup = _row_details(view)
    assert "interaction envelopes" in markup and "a" * 64 in markup
    assert "&quot;area_pixels&quot;: 16" in markup
    assert "&quot;box_xyxy&quot;: [1, 2, 5, 6]" in markup
