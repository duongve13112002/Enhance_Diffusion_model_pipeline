"""B3 catalogue regressions: pure arithmetic and labelled CPU lifecycle doubles."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import pytest
import test_b3_cluster_smoke as harness
import yaml
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_b3_cluster_smoke import RuntimeDouble, _share_gpu_zero, job_inputs, run_double

import image_correction
from image_correction import b3_cluster_smoke as b3

labelled_windows_acl_double = harness.labelled_windows_acl_double
root = harness.root
settings = harness.settings


def test_source_origin() -> None:
    expected = Path(os.environ.get("B3_EXPECTED_SRC", str(Path(__file__).parents[2] / "src")))
    assert Path(image_correction.__file__).resolve().is_relative_to(expected.resolve())
    assert Path(b3.__file__).resolve().is_relative_to(expected.resolve())


@pytest.mark.parametrize("policy", ["guaranteed", "best_effort"])
@pytest.mark.parametrize("drift", ["topology", "sam3", "editor", "embedding", "invalid_yaml"])
@pytest.mark.parametrize("entrypoint", ["api", "cli"])
def test_overlays_use_preflight_snapshot(
    root: Path, monkeypatch: Any, policy: str, drift: str, entrypoint: str
) -> None:
    selected = shipped(root, policy)
    before = b3.load_launcher_profiles(selected, root)
    expected = b3.server_lease_budgets(selected, before)
    real_material = b3.generate_material
    real_load = b3.load_launcher_profiles
    real_build = b3.build_overlays
    reads = 0

    def load(*args: Any) -> Any:
        nonlocal reads
        reads += 1
        assert reads == 1, "profiles re-read after preflight"
        return real_load(*args)

    def material(owned: Any, host: Any) -> None:
        real_material(owned, host)
        if drift == "topology":
            _share_gpu_zero(root, selected, b3.GPU_SERVICES)
            return
        service = "knowledge" if drift == "embedding" else "correction"
        path = root / selected.profile_paths[service]
        if drift == "invalid_yaml":
            path.write_text("[invalid: yaml", encoding="utf-8")
            return
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if drift == "sam3":
            raw["segmentation"]["request_deadline_seconds"] = 100.0
        elif drift == "editor":
            raw["editor"]["openai_images_routes"]["editor-images-edit"][
                "request_timeout_seconds"
            ] = 100.0
        else:
            raw["knowledge"]["embedding"]["request_timeout_seconds"] = 10.0
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    def build(s: Any, owned: Any, profiles: Any) -> Any:
        assert profiles == before
        assert b3.server_lease_budgets(s, profiles) == expected
        overlays = real_build(s, owned, profiles)
        rebuilt = {name: overlay.resolved for name, overlay in overlays.items()}
        assert b3.server_lease_budgets(s, rebuilt) == expected
        return overlays

    monkeypatch.setattr(b3, "load_launcher_profiles", load)
    monkeypatch.setattr(b3, "generate_material", material)
    monkeypatch.setattr(b3, "build_overlays", build)
    if entrypoint == "cli":
        path = root / "scripts/snapshot.json"
        path.write_text(selected.model_dump_json(), encoding="utf-8")
        assert b3.main(["--project-root", str(root), "--settings", str(path), "--dry-run"]) == 0
        report = b3.ClusterReport.model_validate_json((root / selected.report_path).read_bytes())
    else:
        report = b3.run_cluster(
            selected,
            root,
            dry_run=True,
            confirm_live=False,
            qualify_editor=False,
            runtime_factory=RuntimeDouble,
        )
    assert report.outcome == "dry_run_validated"
    assert report.lease_budget == ("guaranteed" if policy == "guaranteed" else "not_guaranteed")
    assert not report.lease_budget_uncovered_pairs
    assert reads == 1
    assert (
        b3.ClusterReport.model_validate_json((root / selected.report_path).read_bytes()) == report
    )


@pytest.mark.parametrize("policy", ["guaranteed", "best_effort"])
@pytest.mark.parametrize("late", [False, True])
def test_budget_refusal_preserves_runtime_evidence_and_valid_report(
    root: Path, monkeypatch: Any, policy: str, late: bool
) -> None:
    selected = shipped(root, policy)
    if late:

        def refuse(*_args: Any) -> Any:
            raise b3.LauncherError("shared_gpu_lease_budget_unsatisfiable", ("embedding",))

        monkeypatch.setattr(b3, "build_overlays", refuse)
    else:
        raw = selected.model_dump()
        raw["service_lease_timeout_seconds"]["embedding"] = 60.0
        selected = b3.LauncherSettings.model_validate(raw)
        monkeypatch.setattr(b3.OwnedScratch, "create", lambda *_: pytest.fail("scratch created"))
    report = b3.run_cluster(
        selected,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=RuntimeDouble,
    )
    assert report.evidence_type == "cpu_process_double"
    assert report.outcome == "failed" and report.lease_budget == "not_evaluated"
    assert report.lease_budget_services == ("embedding",)
    assert (
        b3.ClusterReport.model_validate_json((root / selected.report_path).read_bytes()) == report
    )


@pytest.mark.parametrize("policy", ["guaranteed", "best_effort"])
def test_finite_own_deadline_names_waiter_and_gap_kind(policy: Any) -> None:
    budgets = {name: b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0) for name in b3.GPU_SERVICES}
    budgets["embedding"] = b3.ServiceLeaseBudget((0,), 1.0, 4.0, 4.0)
    with pytest.raises(b3.LauncherError) as caught:
        b3.validate_shared_gpu_budgets(budgets, policy)
    assert caught.value.services == ("embedding",)
    assert {gap.kind for gap in caught.value.uncovered_pairs} == {"own_deadline"}


@pytest.mark.parametrize(
    "service,rise", [("editor", "embedding"), ("editor", "editor"), ("correction", "vlm")]
)
@pytest.mark.parametrize(
    "code",
    [
        "response_invalid",
        "boundary_refused",
        "jobs_refused",
        "request_timeout",
        "jobs_timeout",
        "probe_refused",
    ],
)
def test_counter_rise_preserves_failure_provenance(
    root: Path, settings: Any, monkeypatch: Any, service: Any, rise: Any, code: Any
) -> None:
    selected = job_inputs(
        root,
        b3.LauncherSettings.model_validate(
            settings.model_dump() | {"lease_budget_policy": "best_effort"}
        ),
    )

    class CounterRuntime(RuntimeDouble):
        timed_out = False

        def request(self, target: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            status, doc = super().request(target, method, path, **kwargs)
            if path == "/v1/service-info" and status == 200:
                doc["gpu_lease"]["timeouts_total"] = int(self.timed_out and target == rise)
            return status, doc

    def exercise(
        runtime: Any, _s: Any, _o: Any, _p: Any, checks: Any, _c: Any, _a: Any, diagnostics: Any
    ) -> Any:
        for name in b3.GPU_SERVICES:
            checks[name] = checks[name].model_copy(update={"device_observation": "observed"})

        def action() -> None:
            runtime.timed_out = True
            if code == "probe_refused":
                raise b3.ProbeRefusedError("service_http_refused")
            raise b3.LauncherError(code)

        diagnostics.run(service, "failing-request", action)

    monkeypatch.setattr(b3, "exercise", exercise)
    report = b3.run_cluster(
        selected,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=CounterRuntime,
    )
    plausible = code in {"request_timeout", "jobs_timeout", "probe_refused"}
    tied = service == "correction" or service == rise
    expected = "lease_wait_timed_out" if plausible and tied else code
    assert report.reason == expected
    assert report.outcome == ("incomplete" if expected == "lease_wait_timed_out" else "failed")
    record = next(p for p in report.probes if p.probe_id == "failing-request")
    assert record.reason == (
        "lease_wait_timed_out"
        if plausible and tied
        else b3.LAUNCHER_PROBE_REASONS.get(code, "service_http_refused")
    )
    assert record.lease_timeout_services == ((rise,) if tied else ())


def test_unwrapped_timeout_cannot_borrow_another_probe_rise(
    root: Path, settings: Any, monkeypatch: Any
) -> None:
    selected = job_inputs(
        root,
        b3.LauncherSettings.model_validate(
            settings.model_dump() | {"lease_budget_policy": "best_effort"}
        ),
    )

    class CounterRuntime(RuntimeDouble):
        timed_out = False

        def request(self, target: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            status, doc = super().request(target, method, path, **kwargs)
            if path == "/v1/service-info" and status == 200:
                doc["gpu_lease"]["timeouts_total"] = int(self.timed_out and target == "embedding")
            return status, doc

    def exercise(
        runtime: Any, _s: Any, _o: Any, _p: Any, _ch: Any, _c: Any, _a: Any, diagnostics: Any
    ) -> Any:
        diagnostics.run("embedding", "other-request", lambda: setattr(runtime, "timed_out", True))
        raise b3.LauncherError("jobs_timeout")

    monkeypatch.setattr(b3, "exercise", exercise)
    report = b3.run_cluster(
        selected,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=CounterRuntime,
    )
    assert report.reason == "jobs_timeout" and report.outcome == "failed"
    assert report.probes[-1].reason == "lease_wait_timed_out"


@pytest.mark.parametrize("policy", ["guaranteed", "best_effort"])
def test_malformed_preflight_profile_produces_valid_refusal(
    root: Path, monkeypatch: Any, policy: str
) -> None:
    selected = shipped(root, policy)
    (root / selected.profile_paths["editor"]).write_text("malformed: [", encoding="utf-8")
    monkeypatch.setattr(b3.OwnedScratch, "create", lambda *_: pytest.fail("scratch created"))
    report = b3.run_cluster(
        selected,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=RuntimeDouble,
    )
    assert report.reason == "setup_refused" and report.outcome == "failed"
    assert report.lease_budget == "not_evaluated"
    assert report.evidence_type == "cpu_process_double"
    assert (
        b3.ClusterReport.model_validate_json((root / selected.report_path).read_bytes()) == report
    )


def shipped(root: Path, policy: str = "guaranteed") -> b3.LauncherSettings:
    document = json.loads((root / "scripts/b3-launcher.example.json").read_text(encoding="utf-8"))
    document["lease_budget_policy"] = policy
    return b3.LauncherSettings.model_validate(document)


@pytest.mark.parametrize("value", ["best-effort", "BEST_EFFORT", " best_effort", "", None, True, 1])
def test_policy_strict_invalid(settings: b3.LauncherSettings, value: Any) -> None:
    with pytest.raises(ValidationError):
        b3.LauncherSettings.model_validate(settings.model_dump() | {"lease_budget_policy": value})


def test_policy_omitted_defaults_guaranteed(settings: b3.LauncherSettings) -> None:
    raw = settings.model_dump()
    del raw["lease_budget_policy"]
    assert b3.LauncherSettings.model_validate(raw).lease_budget_policy == "guaranteed"


budget_values = st.sampled_from([0.0, 1.0, 2.0, 4.0, 8.0, float("nan"), float("inf")])
budget_strategy = st.builds(
    b3.ServiceLeaseBudget,
    gpu_ids=st.sets(st.integers(0, 2), max_size=3).map(lambda ids: tuple(sorted(ids))),
    hold_seconds=st.one_of(st.none(), budget_values),
    deadline_seconds=budget_values,
    wait_seconds=budget_values,
    queue_bounded=st.booleans(),
)


@given(
    values=st.lists(budget_strategy, min_size=4, max_size=4),
    order=st.permutations(b3.GPU_SERVICES),
    policy=st.sampled_from(["guaranteed", "best_effort"]),
)
@example(
    values=[b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0)] * 4,
    order=b3.GPU_SERVICES,
    policy="guaranteed",
)
@example(
    values=[
        b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0),
        b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0, queue_bounded=False),
        b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0),
        b3.ServiceLeaseBudget((0,), 1.0, 8.0, 4.0),
    ],
    order=b3.GPU_SERVICES,
    policy="guaranteed",
)
def test_budget_oracle_all_pairs(
    values: list[b3.ServiceLeaseBudget], order: Any, policy: Any
) -> None:
    """A1/A6-A12/B4-B6/E5: independent directed intersection/sum oracle."""
    budgets = dict(zip(b3.GPU_SERVICES, values, strict=True))
    expected = []
    own_bad = False
    own_waiter = None
    impossible = False
    for waiter in b3.GPU_SERVICES:
        w = budgets[waiter]
        valid = (
            math.isfinite(w.wait_seconds)
            and math.isfinite(w.deadline_seconds)
            and (0 < w.wait_seconds < w.deadline_seconds)
        )
        own_bad |= not valid
        if not valid and own_waiter is None:
            own_waiter = waiter
        sharers = [
            h for h in b3.GPU_SERVICES if h != waiter and set(w.gpu_ids) & set(budgets[h].gpu_ids)
        ]
        holds = [budgets[h].hold_seconds for h in sharers]
        complete = all(h is not None and math.isfinite(h) and h >= 0 for h in holds)
        total = sum(h for h in holds if h is not None) if complete else None
        if sharers and (
            not w.queue_bounded
            or total is None
            or not math.isfinite(total)
            or not total < w.deadline_seconds
        ):
            impossible = True
        for holder in sharers:
            h = budgets[holder].hold_seconds
            if h is None:
                kind = "hold_unbounded"
            elif (
                not math.isfinite(w.wait_seconds)
                or not math.isfinite(w.deadline_seconds)
                or not math.isfinite(h)
                or h < 0
            ):
                kind = "non_finite"
            elif not valid:
                kind = "own_deadline"
            elif not w.queue_bounded:
                kind = "queue_unbounded"
            elif h > min(w.wait_seconds, w.deadline_seconds):
                kind = "pair_hold"
            elif (
                total is None
                or not math.isfinite(total)
                or total > min(w.wait_seconds, w.deadline_seconds)
            ):
                kind = "multi_hold"
            else:
                continue
            expected.append(
                (waiter, holder, tuple(sorted(set(w.gpu_ids) & set(budgets[holder].gpu_ids))), kind)
            )
    reason = (
        "shared_gpu_lease_budget_unsatisfiable"
        if own_bad or (policy == "guaranteed" and impossible)
        else ("lease_timeout_below_probe_hold" if policy == "guaranteed" and expected else None)
    )
    shuffled = {name: budgets[name] for name in order}
    if reason is None:
        gaps = b3.validate_shared_gpu_budgets(shuffled, policy)
    else:
        with pytest.raises(b3.LauncherError) as caught:
            b3.validate_shared_gpu_budgets(shuffled, policy)
        assert caught.value.code == reason
        gaps = caught.value.uncovered_pairs
        if own_waiter is not None:
            assert caught.value.services == (own_waiter,)
        elif expected:
            assert caught.value.services == expected[0][:2]
    assert [(g.waiter, g.holder, g.gpu_ids, g.kind) for g in gaps] == expected


def test_exact_boundary_sum_and_own_deadline() -> None:
    budgets = {name: b3.ServiceLeaseBudget((0,), 4.0, 16.0, 8.0) for name in b3.GPU_SERVICES[:3]}
    assert b3.validate_shared_gpu_budgets(budgets) == ()
    budgets["vlm"] = b3.ServiceLeaseBudget((0,), 4.0, 16.0, math.nextafter(8.0, 0.0))
    assert len(b3.validate_shared_gpu_budgets(budgets, "best_effort")) == 2
    assert {g.kind for g in b3.validate_shared_gpu_budgets(budgets, "best_effort")} == {
        "multi_hold"
    }
    with pytest.raises(b3.LauncherError, match="lease_timeout_below_probe_hold"):
        b3.validate_shared_gpu_budgets(budgets)
    budgets["vlm"] = b3.ServiceLeaseBudget((0,), 4.0, 16.0, 16.0)
    for policy in ("guaranteed", "best_effort"):
        with pytest.raises(b3.LauncherError, match="shared_gpu_lease_budget_unsatisfiable"):
            b3.validate_shared_gpu_budgets(budgets, policy)
    budgets["vlm"] = b3.ServiceLeaseBudget((0,), 4.0, 16.0, math.nextafter(16.0, 0.0))
    assert b3.validate_shared_gpu_budgets(budgets) == ()


def test_mixed_reason_precedence_and_first_pair() -> None:
    budgets = {name: b3.ServiceLeaseBudget((0,), 4.0, 16.0, 2.0) for name in b3.GPU_SERVICES}
    budgets["embedding"] = b3.ServiceLeaseBudget((0,), None, 2.0, 2.0)
    with pytest.raises(b3.LauncherError) as caught:
        b3.validate_shared_gpu_budgets(budgets)
    assert caught.value.code == "shared_gpu_lease_budget_unsatisfiable"
    assert len(caught.value.uncovered_pairs) == 12
    assert caught.value.services == ("embedding",)


@pytest.mark.parametrize("idle,admission", [(0.0, 1), (10.0, 2)])
def test_chain_orphans_idle_and_drains_remain_unbounded(
    root: Path, idle: float, admission: int
) -> None:
    selected = shipped(root)
    path = root / selected.profile_paths["vlm"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["vision"]["service"]["max_concurrent_requests"] = admission
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    path = root / selected.profile_paths["embedding"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    lifecycle = raw["embedding"]["engine"]["resources"]["lifecycle"]
    lifecycle.update(unload="warm" if idle > 0.0 else "on_drain")
    lifecycle["idle_timeout_seconds"] = idle if idle > 0.0 else None
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    profiles = b3.load_launcher_profiles(selected, root)
    for count in (2, 3, 64):
        altered = b3.LauncherSettings.model_validate(selected.model_dump() | {"job_count": count})
        budgets = b3.server_lease_budgets(altered, profiles)
        assert budgets["vlm"].owned_request_count == count
        assert budgets["embedding"].owned_request_count == count + 1
        assert budgets["vlm"].hold_seconds is None
        assert budgets["embedding"].hold_seconds is None
        assert not budgets["sam3"].queue_bounded
    overridden = b3.LauncherSettings.model_validate(
        selected.model_dump()
        | {
            "concurrency": 3,
            "job_count": 3,
            "sam_probe": selected.sam_probe.model_dump() | {"request_count": 2},
            "editor_probe": selected.editor_probe.model_dump() | {"request_count": 3},
        }
    )
    assert b3.owned_request_counts(overridden) == {
        "vlm": 3,
        "sam3": 5,
        "editor": 6,
        "embedding": 4,
    }
    # Admission one cannot bound orphaned work or a busy period's chain length.
    filled = b3.LauncherSettings.model_validate(
        selected.model_dump()
        | {
            "jobs": [{"source_path": "runs/test.png", "envelope_path": "runs/test.json"}]
            * selected.job_count
        }
    )
    assert b3.server_lease_budgets(filled, profiles) == b3.server_lease_budgets(selected, profiles)


@pytest.mark.parametrize(
    "service,expected", [("vlm", 60.0), ("sam3", 300.0), ("editor", 300.0), ("embedding", 60.0)]
)
def test_caller_deadline_sweep(root: Path, service: str, expected: float) -> None:
    selected = shipped(root)
    profiles = b3.load_launcher_profiles(selected, root)
    assert b3.server_lease_budgets(selected, profiles)[service].deadline_seconds == expected
    altered = selected.model_dump()
    altered["service_lease_timeout_seconds"][service] = expected
    with pytest.raises(b3.LauncherError, match="shared_gpu_lease_budget_unsatisfiable"):
        b3.load_launcher_profiles(b3.LauncherSettings.model_validate(altered), root)


def test_sam_probe_deadline_override_clamps_correction_and_server(root: Path) -> None:
    selected = shipped(root)
    altered = selected.model_dump()
    altered["sam_probe"]["deadline_seconds"] = 250.0
    selected = b3.LauncherSettings.model_validate(altered)
    profiles = b3.load_launcher_profiles(selected, root)
    assert b3.server_lease_budgets(selected, profiles)["sam3"].deadline_seconds == 250.0
    altered["service_lease_timeout_seconds"]["sam3"] = 250.0
    with pytest.raises(b3.LauncherError):
        b3.load_launcher_profiles(b3.LauncherSettings.model_validate(altered), root)


@pytest.mark.parametrize(
    "service,path,value,expected",
    [
        ("correction", "placement_planning.request_timeout_seconds", 45.0, 45.0),
        ("correction", "vision.request_timeout_seconds", 90.0, 60.0),
        ("correction", "requirement_planner.request_timeout_seconds", 50.0, 25.0),
        ("correction", "segmentation.request_deadline_seconds", 260.0, 260.0),
        ("correction", "correction.service.support_timeout_seconds", 250.0, 250.0),
        (
            "correction",
            "editor.openai_images_routes.editor-images-edit.request_timeout_seconds",
            250.0,
            250.0,
        ),
        ("knowledge", "knowledge.embedding.request_timeout_seconds", 40.0, 40.0),
    ],
)
def test_caller_bound_nondefault_profile_override(
    root: Path,
    service: str,
    path: str,
    value: float,
    expected: float,
) -> None:
    selected = shipped(root)
    profile = root / selected.profile_paths[service]
    raw = yaml.safe_load(profile.read_text(encoding="utf-8"))
    section = raw
    parts = path.split(".")
    for part in parts[:-1]:
        section = section[part]
    section[parts[-1]] = value
    if path == "vision.request_timeout_seconds":
        # The Qwen verifier deadline may not exceed the vision deadline it reuses.
        raw["verification"]["timeout_seconds"] = value
    if path.startswith("requirement_planner"):
        # Placement planning otherwise requires the earlier 180 s planner budget.
        raw["placement_planning"]["enabled"] = False
        # Automatic ADD (R-193) requires placement planning, so it goes off with it.
        raw["correction"]["review"]["automatic_add"]["enabled"] = False
    if path == "correction.service.support_timeout_seconds":
        raw["segmentation"]["request_deadline_seconds"] = value
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    selected = b3.LauncherSettings.model_validate(
        selected.model_dump()
        | {
            "service_lease_timeout_seconds": dict.fromkeys(b3.GPU_SERVICES, 1.0),
        }
    )
    profiles = b3.load_launcher_profiles(selected, root)
    target = (
        "embedding"
        if service == "knowledge"
        else (
            "sam3"
            if "segmentation" in path or "support_timeout" in path
            else "editor"
            if "editor." in path
            else "vlm"
        )
    )
    assert b3.server_lease_budgets(selected, profiles)[target].deadline_seconds == expected


def test_refusal_before_scratch_api_and_cli(root: Path, monkeypatch: Any, capsys: Any) -> None:
    selected = shipped(root)
    _share_gpu_zero(root, selected, b3.GPU_SERVICES)
    monkeypatch.setattr(b3.OwnedScratch, "create", lambda *_: pytest.fail("scratch created"))
    report = b3.run_cluster(selected, root, dry_run=True, confirm_live=False, qualify_editor=False)
    assert report.lease_budget == "not_evaluated" and report.outcome == "failed"
    assert len(report.lease_budget_uncovered_pairs) == 12
    assert not list((root / ".tmp").glob("b3-*"))
    assert (
        b3.main(
            [
                "--project-root",
                str(root),
                "--settings",
                "scripts/b3-launcher.example.json",
                "--dry-run",
            ]
        )
        == 2
    )
    summary = json.loads(capsys.readouterr().out)
    assert summary["lease_budget"] == "not_evaluated" and summary["uncovered_pair_count"] == 12


@pytest.mark.parametrize(
    "mutation",
    [
        "gemini_null",
        "planner_null",
        "planner_omitted",
        "policy_omitted",
        "sam_omitted",
        "route_omitted",
    ],
)
def test_optional_overlay_shapes(root: Path, mutation: str, monkeypatch: Any) -> None:
    selected = shipped(root)
    path = root / selected.profile_paths["correction"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if mutation == "gemini_null":
        raw["editor"]["gemini"] = None
    elif mutation == "planner_null":
        raw["requirement_planner"] = None
    elif mutation == "planner_omitted":
        del raw["requirement_planner"]
    elif mutation == "policy_omitted":
        del raw["policy"]
    elif mutation == "sam_omitted":
        del raw["segmentation"]
    else:
        del raw["editor"]["openai_images_routes"]["editor-images-edit"]
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    if mutation != "gemini_null":
        monkeypatch.setattr(b3.OwnedScratch, "create", lambda *_: pytest.fail("scratch created"))
    report = b3.run_cluster(
        selected,
        root,
        dry_run=True,
        confirm_live=False,
        qualify_editor=False,
        runtime_factory=RuntimeDouble,
    )
    assert report.outcome == ("dry_run_validated" if mutation == "gemini_null" else "failed")
    assert report.reason is None or report.reason == "setup_refused"


def test_single_gpu_example_and_cli_round_trip(root: Path, project_root: Path, capsys: Any) -> None:
    raw = json.loads(
        (project_root / "scripts/b3-launcher.single-gpu.example.json").read_text(encoding="utf-8")
    )
    selected = b3.LauncherSettings.model_validate(raw)
    profiles = b3.load_launcher_profiles(selected, root)
    budgets = b3.server_lease_budgets(selected, profiles)
    assert all(b.gpu_ids == (0,) and b.wait_seconds < b.deadline_seconds for b in budgets.values())
    report = b3.run_cluster(
        selected,
        root,
        dry_run=True,
        confirm_live=False,
        qualify_editor=False,
        runtime_factory=RuntimeDouble,
    )
    assert (
        report.lease_budget == "not_guaranteed" and len(report.lease_budget_uncovered_pairs) == 12
    )
    assert (
        b3.ClusterReport.model_validate_json((root / selected.report_path).read_bytes()) == report
    )
    raw["report_path"] = ".tmp/cli.json"
    (root / "scripts/single.json").write_text(json.dumps(raw), encoding="utf-8")
    assert (
        b3.main(["--project-root", str(root), "--settings", "scripts/single.json", "--dry-run"])
        == 0
    )
    summary = json.loads(capsys.readouterr().out)
    assert summary["lease_budget_policy"] == "best_effort" and summary["uncovered_pair_count"] == 12
    report2 = b3.ClusterReport.model_validate_json((root / ".tmp/cli.json").read_bytes())
    assert report2.lease_budget_uncovered_pairs == report.lease_budget_uncovered_pairs


def historical_document() -> dict[str, Any]:
    return {
        "evidence_type": "cpu_dry_run",
        "outcome": "failed",
        "reason": "lease_timeout_below_probe_hold",
        "services": {name: {} for name in b3.SERVICES},
        "children": [],
        "jobs": [],
        "concurrent_submission": False,
        "gpu_returned": "not_run",
        "ports_free": True,
        "scratch_removed": True,
        "reclaimed_bytes": 0,
    }


def test_historical_report_missing_fields_and_old_reason() -> None:
    report = b3.ClusterReport.model_validate(historical_document())
    assert report.lease_budget == "not_recorded" and report.lease_budget_policy is None


@pytest.mark.parametrize("field", ["lease_budget_evaluated", "cleanup_completed"])
@pytest.mark.parametrize("value", ["true", 1])
def test_report_proof_booleans_are_strict(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        b3.ClusterReport.model_validate(historical_document() | {field: value})


@pytest.mark.parametrize(
    "reason", ["shared_gpu_lease_budget_unsatisfiable", "lease_timeout_below_probe_hold"]
)
def test_budget_refusal_cannot_be_guaranteed(reason: Any) -> None:
    with pytest.raises(ValidationError, match="complete coverage"):
        b3.ClusterReport.model_validate(
            historical_document()
            | {
                "reason": reason,
                "lease_budget_policy": "guaranteed",
                "lease_budget_evaluated": True,
                "lease_budget": "guaranteed",
            }
        )


@given(
    policy=st.sampled_from(["guaranteed", "best_effort"]),
    evaluated=st.booleans(),
    label=st.sampled_from(["guaranteed", "not_guaranteed", "not_evaluated", "not_recorded"]),
)
def test_report_labels_fail_closed(policy: Any, evaluated: bool, label: Any) -> None:
    raw = historical_document() | {
        "reason": None,
        "lease_budget_policy": policy,
        "lease_budget_evaluated": evaluated,
        "lease_budget": label,
    }
    expected = (
        "not_evaluated"
        if not evaluated
        else "guaranteed"
        if policy == "guaranteed"
        else "not_guaranteed"
    )
    if label == expected:
        assert b3.ClusterReport.model_validate(raw).lease_budget == expected
    else:
        with pytest.raises(ValidationError):
            b3.ClusterReport.model_validate(raw)


@pytest.mark.parametrize("names", [("vlm", "vlm"), ("vlm", "sam3", "editor"), ("untrusted",)])
def test_service_identity_and_gap_allowlists(names: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        b3.LauncherError("shared_gpu_lease_budget_unsatisfiable", names)
    with pytest.raises(ValidationError):
        b3.LeaseBudgetGap(waiter="vlm", holder="vlm", gpu_ids=(0,), kind="pair_hold")
    with pytest.raises(ValidationError):
        b3.LeaseBudgetGap(waiter="vlm", holder="sam3", gpu_ids=(0,), kind="cause")
    assert b3.LAUNCHER_PROBE_REASONS["lease_wait_timed_out"] == "lease_wait_timed_out"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ({"mode": "host_lease", "timeouts_total": 0}, 0),
        ([{"mode": "host_lease", "timeouts_total": 2}] * 3, 2),
        (
            [
                {"mode": "host_lease", "timeouts_total": 0},
                {"mode": "host_lease", "timeouts_total": 1},
            ],
            None,
        ),
        ({"mode": "host_lease", "timeouts_total": True}, None),
        ({"mode": "host_lease", "timeouts_total": -1}, None),
        ({"mode": "host_lease"}, None),
        (None, None),
        ([], None),
    ],
)
def test_counter_projection_unknown_and_replica_deduplication(raw: Any, expected: Any) -> None:
    assert b3.lease_timeout_counter("vlm", {"gpu_lease": raw}) == expected


def test_counter_interrupt_aborts_work_and_cannot_interrupt_cleanup(settings: Any) -> None:
    class InterruptedObserver:
        def request(self, *_args: Any, **_kwargs: Any) -> Any:
            raise KeyboardInterrupt

    runtime = InterruptedObserver()
    with pytest.raises(KeyboardInterrupt):
        b3.read_lease_counter(runtime, settings, "sam3")  # type: ignore[arg-type]
    assert (
        b3.read_lease_counter(
            runtime,
            settings,
            "sam3",
            during_cleanup=True,  # type: ignore[arg-type]
        )
        is None
    )


@pytest.mark.parametrize("policy", ["guaranteed", "best_effort"])
@pytest.mark.parametrize(
    "flags,expected,reason,bounds",
    [
        ({"ignore": True}, "boundary_observed", None, {}),
        ({"miss": True}, "incomplete", None, {}),
        ({"wrong_device": True}, "failed", "device_mismatch", {}),
        # The device-return bound expiring is the behaviour under test; no other bound may.
        ({"gpu_leak": True}, "failed", "gpu_not_returned", {"gpu_return_seconds": 0.03}),
    ],
)
def test_both_policies_preserve_lifecycle_and_observation(
    root: Path, settings: Any, policy: str, flags: Any, expected: str, reason: Any, bounds: Any
) -> None:
    selected = b3.LauncherSettings.model_validate(
        settings.model_dump() | {"lease_budget_policy": policy} | bounds
    )
    report, runtime = run_double(root, job_inputs(root, selected), **flags)
    # The reason is asserted too: a bound expiring under load also reports `failed`.
    assert (report.outcome, report.reason) == (expected, reason)
    assert report.scratch_removed and report.ports_free
    assert all(child.reaped and child.tree_reaped for child in report.children)
    if flags.get("ignore"):
        assert all(child.process.kills for child in runtime.children)


def test_typed_wrapper_without_counter_proof_is_failed(
    root: Path,
    settings: Any,
    monkeypatch: Any,
) -> None:
    class AmbiguousQualification(RuntimeDouble):
        def qualify(self, *args: Any) -> None:
            raise b3.LauncherError("lease_wait_timed_out", ("editor",))

    selected = b3.LauncherSettings.model_validate(
        settings.model_dump()
        | {
            "lease_budget_policy": "best_effort",
        }
    )
    report = b3.run_cluster(
        job_inputs(root, selected),
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=AmbiguousQualification,
    )
    assert report.outcome == "failed" and report.reason == "probe_refused"
    assert not report.lease_timeout_services


def test_passed_probe_rejects_counter_rise_and_non_finite_report() -> None:
    observation = b3.ProbeServiceObservation(
        before=b3.DeviceMemoryObservation(status="not_observed"),
        after=b3.DeviceMemoryObservation(status="not_observed"),
        lease_timeouts_before=0,
        lease_timeouts_after=1,
    )
    with pytest.raises(ValidationError, match="passed probe"):
        b3.ProbeCheck(
            probe_id="counter",
            service="sam3",
            outcome="passed",
            reason=None,
            services=dict.fromkeys(b3.GPU_SERVICES, observation),
        )
    with pytest.raises(ValidationError):
        b3.ClusterReport.model_validate(historical_document() | {"reclaimed_bytes": float("inf")})


@pytest.mark.parametrize("raised", [False, True])
@pytest.mark.parametrize("waiter", ["sam3", "editor", "embedding"])
def test_probe_timeout_counter_normal_return_or_ambiguous_http(
    root: Path,
    settings: Any,
    raised: bool,
    waiter: Any,
) -> None:
    owned = b3.OwnedScratch.create(root)
    try:
        b3.generate_material(owned, settings.bind_host)
        overlays = b3.build_overlays(settings, owned)
        runtime = RuntimeDouble(settings, owned)
        runtime.overlays = overlays
        count = 0
        original = runtime.request

        def request(service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            status, doc = original(service, method, path, **kwargs)
            if path == "/v1/service-info" and status == 200:
                doc["gpu_lease"]["timeouts_total"] = count if service == waiter else 0
            return status, doc

        runtime.request = request  # type: ignore[method-assign]
        diagnostics = b3.ProbeDiagnostics(runtime, settings, owned, overlays)

        def action() -> None:
            nonlocal count
            count += 1
            if raised:
                raise b3.ProbeRefusedError("service_http_refused")

        if raised:
            with pytest.raises(b3.ProbeRefusedError):
                diagnostics.run(waiter, "probe", action)
        else:
            diagnostics.run(waiter, "probe", action)
        record = diagnostics.snapshot()[0]
        assert record.outcome == "incomplete" and record.reason == "lease_wait_timed_out"
        assert record.lease_timeout_services == (waiter,)
        assert not record.sharing_services  # Distinct IDs; no causal holder claim.
    finally:
        owned.remove()


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "ambiguous_http",
        "missing_counter",
        "no_timeout",
        "gpu",
        "ports",
        "unreaped",
        "handle_close",
        "scratch",
        "tls",
    ],
)
def test_cluster_timeout_requires_every_proof(
    root: Path, settings: Any, monkeypatch: Any, failure: Any
) -> None:
    # The gpu and ports cases are the return and release bounds expiring; no other bound may.
    expiring_bounds = {
        "gpu": {"gpu_return_seconds": 0.03},
        "ports": {"port_release_seconds": 0.03},
    }.get(failure, {})
    selected = b3.LauncherSettings.model_validate(
        settings.model_dump() | {"lease_budget_policy": "best_effort"} | expiring_bounds
    )
    selected = job_inputs(root, selected)

    class CounterRuntime(RuntimeDouble):
        timed_out = False

        def request(self, service: Any, method: Any, path: Any, **kwargs: Any) -> Any:
            status, doc = super().request(service, method, path, **kwargs)
            if path == "/v1/service-info" and status == 200:
                if failure == "missing_counter":
                    doc["gpu_lease"].pop("timeouts_total", None)
                else:
                    doc["gpu_lease"]["timeouts_total"] = int(self.timed_out and service == "sam3")
            return status, doc

    holder: list[CounterRuntime] = []

    def factory(s: Any, owned: Any) -> CounterRuntime:
        runtime = CounterRuntime(s, owned)
        holder.append(runtime)
        return runtime

    def exercise(
        runtime: Any,
        _settings: Any,
        _owned: Any,
        _overlays: Any,
        checks: Any,
        _children: Any,
        *_args: Any,
    ) -> Any:
        runtime.timed_out = failure not in {"ambiguous_http", "missing_counter", "no_timeout"}
        runtime.gpu_leak = failure == "gpu"
        runtime.busy_port = failure == "ports"
        for name in b3.GPU_SERVICES:
            checks[name] = checks[name].model_copy(update={"device_observation": "observed"})
        if failure == "tls":
            checks["sam3"] = checks["sam3"].model_copy(update={"tls_verified": False})
        if failure in {"ambiguous_http", "handle_close"}:

            def refusal() -> None:
                runtime.timed_out = failure == "handle_close"
                raise b3.ProbeRefusedError("service_http_refused")

            runtime.timed_out = False
            _args[-1].run("sam3", "test-refusal", refusal)
        return [
            b3.JobCheck(job_id=f"job-{index}", state="awaiting_plan_review", durable_readback=True)
            for index in range(2)
        ]

    monkeypatch.setattr(b3, "exercise", exercise)
    if failure == "unreaped":
        monkeypatch.setattr(
            b3,
            "stop_child",
            lambda child, *_: b3.ChildCheck(
                service=child.service, pid=child.process.pid, reaped=False, tree_reaped=False
            ),
        )
    if failure == "scratch":
        monkeypatch.setattr(b3.OwnedScratch, "remove", lambda *_: (_ for _ in ()).throw(OSError()))
    if failure == "handle_close":
        real_stop = b3.stop_child

        def closed_with_error(child: Any, owned: Any, bounds: Any) -> Any:
            real_stop(child, owned, bounds)
            raise OSError("test-owned handle close failed after reaping")

        monkeypatch.setattr(b3, "stop_child", closed_with_error)
    report = b3.run_cluster(
        selected,
        root,
        dry_run=False,
        confirm_live=True,
        qualify_editor=True,
        runtime_factory=factory,
    )
    assert report.outcome == (
        "boundary_observed"
        if failure == "no_timeout"
        else "incomplete"
        if failure in {None, "missing_counter"}
        else "failed"
    )
    if failure in {"missing_counter", "no_timeout"}:
        assert report.reason is None and not report.lease_timeout_services
    elif failure == "ambiguous_http":
        assert report.reason == "probe_refused" and not report.lease_timeout_services
    else:
        assert report.lease_timeout_services == ("sam3",)
    if failure == "unreaped":
        assert not report.scratch_removed
        # Reap test-owned handles before tmp_path teardown; no real process exists.
        for child in holder[0].children:
            child.process.kill()
