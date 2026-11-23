"""Decision 636 residency cap (R-261): bound, reservation lifecycle, units, freeze; CPU doubles."""

from __future__ import annotations

import ast
import itertools
import os
import threading
import time
import tracemalloc
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from test_wp8_evaluation import (  # noqa: F401  (wp8_root fixture import)
    FLUX,
    ROUTE_PROFILES,
    SDXL,
    SETTINGS_PATH,
    _dump,
    wp8_root,
)
from test_wp8_live_runtime import (
    CORRECTION_URL,
    EDITOR_URL,
    Child,
    FakeClock,
    Launcher,
    Ports,
    Readiness,
    example_resources,
    specs,
)

from image_correction import wp8_evaluation, wp8_live_runtime, wp8_residency
from image_correction.config import load_runtime_settings
from image_correction.paths import ProjectPaths
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.wp8_contracts import ServeCommand, parse_wp8_settings
from image_correction.wp8_evaluation import WP8EvaluationError, validate_route_profile
from image_correction.wp8_live import _support_preview_specs
from image_correction.wp8_live_io import (
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_PORT_IN_USE,
    InfrastructureStopError,
)
from image_correction.wp8_live_runtime import ServiceSpec, owned_services, service_specs
from image_correction.wp8_residency import (
    HEAVY_PHASES,
    RESIDENCY_CAP_EXCEEDED,
    ResidencyError,
    ResidencyPhase,
    ResidencyRegistry,
    ResidencyUnit,
    co_residency_bound,
    co_residency_total,
    phase_owned_services,
    preflight_gpu_ids,
    require_route_residency,
    reserve_residency,
    route_residency_units,
    spec_key,
    units_for,
)

WORKTREE = Path(__file__).resolve().parents[2]


def unit(domain: str | None, *gpus: int, owner: str = "u") -> ResidencyUnit:
    return ResidencyUnit(owner, domain, frozenset(gpus))


# Bound (PM D1: exact per-domain maximum set packing).


@pytest.mark.parametrize(
    ("units", "bound"),
    [
        ([], 0),
        ([unit("d", 0)], 1),
        ([unit("d", 0), unit("d", 0)], 1),
        ([unit("d", 0), unit("d", 1)], 2),
        ([unit("d", 0), unit("e", 0)], 2),
        ([unit(None), unit(None), unit("d", 0)], 3),
        ([unit("d", 0, 1), unit("d", 0), unit("d", 1)], 2),
        # min(units, distinct GPUs) would say 3; no two of these can co-reside.
        ([unit("d", 0, 1), unit("d", 0, 2), unit("d", 1, 2)], 1),
        ([unit("d", 0, 1), unit("d", 1, 2), unit("d", 2, 3)], 2),
        ([unit("d", 0, 1), unit("d", 2), unit("d", 3), unit("d", 0, 2, 3)], 3),
    ],
    ids=[
        "none",
        "one",
        "same-gpu",
        "disjoint",
        "two-domains",
        "lease-free",
        "sharded-and-singles",
        "triangle",
        "chain",
        "greedy-trap",
    ],
)
def test_bound_is_the_exact_packing_per_domain(units: list[ResidencyUnit], bound: int) -> None:
    assert co_residency_bound(units) == bound


def brute_force(units: Sequence[ResidencyUnit]) -> int:
    best = 0
    for size in range(len(units) + 1):
        for chosen in itertools.combinations(units, size):
            if all(
                a.domain is None or b.domain is None or a.domain != b.domain or not a.gpus & b.gpus
                for a, b in itertools.combinations(chosen, 2)
            ):
                best = max(best, size)
    return best


_leased = st.builds(
    lambda domain, gpus: ResidencyUnit("u", domain, frozenset(gpus)),
    st.sampled_from(["a", "b"]),
    st.sets(st.integers(0, 4), min_size=1, max_size=3),
)
_units = st.lists(st.one_of(_leased, st.just(ResidencyUnit("u", None, frozenset()))), max_size=8)


@given(units=_units, extra=st.one_of(_leased, st.just(ResidencyUnit("u", None, frozenset()))))
def test_bound_equals_brute_force_and_is_monotone(
    units: list[ResidencyUnit], extra: ResidencyUnit
) -> None:
    bound = co_residency_bound(units)
    assert bound == brute_force(units)
    assert co_residency_bound([*units, extra]) >= bound
    assert bound <= len(units)


@given(sessions=st.lists(_units, max_size=4))
def test_cross_session_total_is_the_sum_of_per_session_maxima(
    sessions: list[list[ResidencyUnit]],
) -> None:
    """D6: the registry total of held sessions equals the sum of each session's brute force."""

    expected = sum(brute_force(units) for units in sessions)
    assert co_residency_total(sessions) == expected
    registry = ResidencyRegistry()
    for units in sessions:
        registry.reserve([tuple(units)], expected)
    assert registry.total() == expected
    # One more same-GPU session never packs into a held one.
    with pytest.raises(ResidencyError):
        registry.reserve([(unit("a", 0),)], expected)


# Registry: atomic check-and-reserve (PM D6: exact packing inside one session, sessions add).


def test_one_time_shared_session_on_one_gpu_and_directory_is_one_model() -> None:
    registry = ResidencyRegistry()
    shared = [(unit("d", 0, owner=name),) for name in ("editor", "sam", "vision")]
    assert len(registry.reserve(shared, 1)) == 3
    assert registry.total() == 1


def test_an_unverified_residue_on_the_same_gpu_and_directory_blocks_cap_one() -> None:
    """FC-3.3: lease custody of an unverified residue is unproven, so it still counts."""

    registry = ResidencyRegistry()
    registry.reserve([(unit("d", 0, owner="residue"),)], 1)
    with pytest.raises(ResidencyError, match="2 heavy models could be resident; the cap is 1"):
        registry.reserve([(unit("d", 0),)], 1)
    assert registry.reservation_count() == 1


def test_registry_admits_up_to_the_cap_and_refuses_all_or_nothing() -> None:
    registry = ResidencyRegistry()
    registry.reserve([(unit("d", 0),), (unit("d", 1),)], 2)
    # D6: the held session (2) plus this one (2); packing never spans sessions.
    with pytest.raises(ResidencyError, match="4 heavy models could be resident; the cap is 2"):
        registry.reserve([(unit("d", 0),), (unit("d", 2),)], 2)
    # The refused groups reserved nothing: one more GPU-0 session fits a cap of 3 exactly.
    assert registry.reservation_count() == 2 and registry.total() == 2
    with pytest.raises(ResidencyError, match="3 heavy models could be resident; the cap is 2"):
        registry.reserve([(unit("d", 0),)], 2)
    (token,) = registry.reserve([(unit("d", 0),)], 3)
    assert registry.total() == 3
    registry.release(token)
    registry.release(token)  # releasing twice is a no-op
    assert registry.reservation_count() == 2 and registry.total() == 2


def test_concurrent_reservations_admit_exactly_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = ResidencyRegistry()
    workers = 8
    barrier = threading.Barrier(workers)
    real_total = wp8_residency.co_residency_total

    def slow_total(*args: Any, **kwargs: Any) -> int:
        # Widen the check-then-reserve window so a non-atomic registry admits every worker.
        total = real_total(*args, **kwargs)
        time.sleep(0.02)
        return total

    monkeypatch.setattr(wp8_residency, "co_residency_total", slow_total)
    admitted: list[int] = []
    refused: list[int] = []

    def attempt(index: int) -> None:
        barrier.wait()
        try:
            registry.reserve([(unit("d", index),)], 3)
        except ResidencyError:
            refused.append(index)
        else:
            admitted.append(index)

    threads = [threading.Thread(target=attempt, args=(index,)) for index in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(admitted) == 3 and len(refused) == workers - 3
    assert registry.total() == 3


def test_a_huge_cap_allocates_nothing_proportional_to_it() -> None:
    registry = ResidencyRegistry()
    tracemalloc.start()
    try:
        registry.reserve([(unit("d", 0),), (unit(None),)], 10**9)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 256 * 1024
    assert registry.reservation_count() == 2


def test_residency_module_imports_no_network_process_or_service_code() -> None:
    tree = ast.parse(
        (WORKTREE / "src/image_correction/wp8_residency.py").read_text(encoding="utf-8")
    )
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert imported <= {
        "__future__",
        "os",
        "threading",
        "collections.abc",
        "dataclasses",
        "typing",
        "pathlib",
        "image_correction.config",
        "image_correction.paths",
        "image_correction.wp8_contracts",
        "image_correction.wp8_evaluation",
    }


# Reservation lifecycle (PM D2) through the real ServiceSession with labelled doubles.

EDITOR_KEY = spec_key(ServeCommand.EDITOR, "sdxl-editor")
CORRECTION_KEY = spec_key(ServeCommand.CORRECTION, None)


@pytest.fixture
def no_global_unverified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wp8_live_runtime, "_UNVERIFIED_SERVICE_SESSIONS", [])


def ready() -> Readiness:
    return Readiness({f"{EDITOR_URL}/health": [200], f"{CORRECTION_URL}/health/live": [200]})


def session_units() -> dict[Any, tuple[ResidencyUnit, ...]]:
    return {
        EDITOR_KEY: (unit("d", 0, owner="editor"),),
        CORRECTION_KEY: (unit("d", 1, owner="vision"),),
    }


def same_gpu_units() -> dict[Any, tuple[ResidencyUnit, ...]]:
    """One session time-shared on GPU 0 under one lease directory (its own bound is 1)."""

    return {
        EDITOR_KEY: (unit("d", 0, owner="editor"),),
        CORRECTION_KEY: (unit("d", 0, owner="vision"),),
    }


def run_reserved(
    registry: ResidencyRegistry,
    launcher: Launcher,
    ports: Ports,
    *,
    body: Callable[[Any], None] = lambda _session: None,
    units: dict[Any, tuple[ResidencyUnit, ...]] | None = None,
    cap: int = 2,
) -> None:
    with (
        reserve_residency(units or session_units(), cap, registry=registry) as reservation,
        owned_services(
            launcher,
            ports,
            example_resources(),
            FakeClock().clock,
            specs(),
            ready(),
            reservation=reservation,
        ) as session,
    ):
        body(session)


@pytest.mark.usefixtures("no_global_unverified")
def test_a_verified_session_releases_every_reservation() -> None:
    registry = ResidencyRegistry()
    held: list[int] = []
    run_reserved(
        registry, Launcher([]), Ports(), body=lambda _s: held.append(registry.reservation_count())
    )
    assert held == [2] and registry.reservation_count() == 0


@pytest.mark.usefixtures("no_global_unverified")
def test_a_pre_launch_failure_leaves_no_reservation() -> None:
    registry = ResidencyRegistry()
    log: list[str] = []
    with pytest.raises(InfrastructureStopError) as busy:
        run_reserved(registry, Launcher(log), Ports(busy={CORRECTION_URL}))
    assert busy.value.reason_code == OWNED_PORT_IN_USE and log == []
    assert registry.reservation_count() == 0


class FailingLauncher(Launcher):
    """Labelled test double: the correction-serve launch raises after the editor started."""

    def launch(self, spec: ServiceSpec) -> Child:
        if spec.command is ServeCommand.CORRECTION:
            raise OSError("test-owned launch failure")
        return super().launch(spec)


@pytest.mark.usefixtures("no_global_unverified")
def test_a_failed_second_launch_keeps_only_the_unverified_first_spec() -> None:
    registry = ResidencyRegistry()
    log: list[str] = []
    editor = Child("editor-serve", log)
    editor.stop_result = False
    with pytest.raises(InfrastructureStopError) as cleanup:
        run_reserved(registry, FailingLauncher(log, **{"editor-serve": editor}), Ports())
    assert cleanup.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert [item.owner for item in registry.held_units()] == ["editor"]
    # A verified stop releases it.
    editor.stop_result = True
    # The residue session (1) plus this session (2) needs cap 3 (D6: sessions add).
    with pytest.raises(OSError, match="launch failure"):
        run_reserved(registry, FailingLauncher(log), Ports(), cap=3)
    assert [item.owner for item in registry.held_units()] == ["editor"]
    (session,) = wp8_live_runtime._UNVERIFIED_SERVICE_SESSIONS
    session.stop()
    assert registry.reservation_count() == 0


@pytest.mark.usefixtures("no_global_unverified")
def test_an_unverified_port_release_keeps_both_units_counted() -> None:
    registry = ResidencyRegistry()
    with pytest.raises(InfrastructureStopError) as cleanup:
        run_reserved(registry, Launcher([]), Ports(stuck={EDITOR_URL, CORRECTION_URL}))
    assert cleanup.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert sorted(item.owner for item in registry.held_units()) == ["editor", "vision"]
    # The residue counts against any later session of this process.
    with pytest.raises(ResidencyError):
        reserve_residency({CORRECTION_KEY: (unit("e", 0),)}, 2, registry=registry)


@pytest.mark.usefixtures("no_global_unverified")
def test_a_nested_session_counts_the_outer_session_and_refuses_first() -> None:
    registry = ResidencyRegistry()
    log: list[str] = []

    def nested(_session: Any) -> None:
        with pytest.raises(ResidencyError, match="3 heavy models"):
            reserve_residency({CORRECTION_KEY: (unit("other", 0),)}, 2, registry=registry)
        log.append("refused-before-launch")

    run_reserved(registry, Launcher(log), Ports(), body=nested)
    assert log.count("launch:correction-serve") == 1 and "refused-before-launch" in log
    assert registry.reservation_count() == 0


@pytest.mark.usefixtures("no_global_unverified")
def test_a_nested_session_on_the_outer_gpu_and_directory_refuses_at_cap_one() -> None:
    """FC-2.3 (D6): a nested session would wait on its own process's lease; it refuses."""

    registry = ResidencyRegistry()
    seen: list[int] = []

    def nested(_session: Any) -> None:
        with pytest.raises(ResidencyError, match="2 heavy models could be resident; the cap is 1"):
            reserve_residency({CORRECTION_KEY: (unit("d", 0),)}, 1, registry=registry)
        seen.append(registry.reservation_count())

    run_reserved(registry, Launcher([]), Ports(), body=nested, units=same_gpu_units(), cap=1)
    assert seen == [2]  # the outer reservation stayed intact
    assert registry.reservation_count() == 0


@pytest.mark.usefixtures("no_global_unverified")
def test_an_unverified_same_gpu_residue_blocks_the_next_session_at_cap_one() -> None:
    """FC-3.3 (D6) through the real ServiceSession: the stuck residue still counts."""

    registry = ResidencyRegistry()
    with pytest.raises(InfrastructureStopError) as cleanup:
        run_reserved(
            registry, Launcher([]), Ports(stuck={EDITOR_URL}), units=same_gpu_units(), cap=1
        )
    assert cleanup.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert [item.owner for item in registry.held_units()] == ["editor"]
    with pytest.raises(ResidencyError, match="2 heavy models could be resident; the cap is 1"):
        reserve_residency({CORRECTION_KEY: (unit("d", 0),)}, 1, registry=registry)


def test_a_session_refuses_a_spec_without_its_reservation() -> None:
    registry = ResidencyRegistry()
    log: list[str] = []
    with (
        reserve_residency({EDITOR_KEY: ()}, 1, registry=registry) as reservation,
        pytest.raises(InfrastructureStopError) as missing,
        owned_services(
            Launcher(log),
            Ports(),
            example_resources(),
            FakeClock().clock,
            specs(),
            ready(),
            reservation=reservation,
        ),
    ):
        pass
    assert missing.value.reason_code == RESIDENCY_CAP_EXCEEDED and log == []
    assert registry.reservation_count() == 0


# Units from profile sections (labelled configuration doubles plus real profiles).


def section(
    *,
    device: str = "cuda",
    gpu_ids: tuple[int, ...] = (0,),
    workers_per_gpu: int = 1,
    worker_count: int = 1,
    share: str = "time_shared",
    mode: str = "host_lease",
    lease: str = ".tmp/gpu-leases",
    deployment_mode: str = "managed_local",
) -> SimpleNamespace:
    return SimpleNamespace(
        deployment_mode=deployment_mode,
        resources=SimpleNamespace(
            device=device,
            gpu_ids=gpu_ids,
            workers_per_gpu=workers_per_gpu,
            worker_count=worker_count,
            share=share,
        ),
        gpu_sharing=SimpleNamespace(mode=mode, lease_directory=lease),
    )


def resolved_double(root: Path, **sections: Any) -> Any:
    settings = SimpleNamespace(
        segmentation=sections.get("segmentation"), vision=sections.get("vision")
    )
    return SimpleNamespace(project_paths=ProjectPaths(root), settings=settings)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, [frozenset({0})]),
        ({"gpu_ids": (0, 1)}, [frozenset({0}), frozenset({1})]),
        ({"device": "cpu", "worker_count": 3}, [frozenset()] * 3),
        ({"share": "budgeted", "mode": "budgeted"}, []),
        ({"deployment_mode": "external"}, []),
    ],
    ids=["one-gpu", "two-gpus", "cpu-workers", "budgeted", "external"],
)
def test_sam_units_follow_the_section(
    project_tmp: Path, changes: dict[str, Any], expected: list[frozenset[int]]
) -> None:
    resolved = resolved_double(project_tmp, segmentation=section(**changes))
    found = units_for(resolved, ServeCommand.SAM3, None)
    assert [item.gpus for item in found] == expected
    if changes.get("device") == "cpu":
        assert all(item.domain is None for item in found)


@pytest.mark.parametrize(
    "changes",
    [{"gpu_ids": ()}, {"workers_per_gpu": 2}, {"device": "mps"}],
    ids=["no-gpu", "two-workers-per-gpu", "unknown-device"],
)
def test_unclassifiable_sections_refuse(project_tmp: Path, changes: dict[str, Any]) -> None:
    resolved = resolved_double(project_tmp, segmentation=section(**changes))
    with pytest.raises(ResidencyError):
        units_for(resolved, ServeCommand.SAM3, None)


def test_a_cuda_section_without_a_lease_refuses(project_tmp: Path) -> None:
    sam = section()
    sam.gpu_sharing = None
    with pytest.raises(ResidencyError, match="without a GPU lease"):
        units_for(resolved_double(project_tmp, segmentation=sam), ServeCommand.SAM3, None)


@pytest.mark.parametrize("mode", ["managed_local", "attached"])
def test_vision_units_follow_the_replica_groups(project_tmp: Path, mode: str) -> None:
    vision = section(deployment_mode=mode, gpu_ids=(0, 1, 2))
    vision.placement = "cuda"
    vision.replica_device_groups = lambda: ((0, 1), (2,))
    resolved = resolved_double(project_tmp, vision=vision)
    for command in (ServeCommand.CORRECTION, ServeCommand.VLM):
        found = units_for(resolved, command, None)
        assert [item.gpus for item in found] == [frozenset({0, 1}), frozenset({2})]
    vision.deployment_mode = "external"
    assert units_for(resolved, ServeCommand.CORRECTION, None) == ()


def test_editor_units_need_an_owned_listener_binding(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listener = section(gpu_ids=(1,))
    monkeypatch.setattr(wp8_evaluation, "owned_listener", lambda _resolved, _service: listener)
    resolved = resolved_double(project_tmp)
    assert [item.gpus for item in units_for(resolved, ServeCommand.EDITOR, "e")] == [frozenset({1})]
    listener.deployment_mode = "external"
    assert units_for(resolved, ServeCommand.EDITOR, "e") == ()
    with pytest.raises(ResidencyError, match="names no service"):
        units_for(resolved, ServeCommand.EDITOR, None)

    def unbound(_resolved: Any, _service: str) -> Any:
        raise WP8EvaluationError("test-owned: no listener")

    monkeypatch.setattr(wp8_evaluation, "owned_listener", unbound)
    with pytest.raises(ResidencyError, match="no owned listener"):
        units_for(resolved, ServeCommand.EDITOR, "e")


# Lease domains (PM D3): one resolved, root-contained, case-normalised directory.


@pytest.mark.parametrize(
    "spelling",
    [".tmp/gpu-leases", "./.tmp/gpu-leases", ".tmp/gpu-leases/", ".tmp/./gpu-leases"],
)
def test_equivalent_lease_spellings_share_one_domain(project_tmp: Path, spelling: str) -> None:
    resolved = resolved_double(project_tmp, segmentation=section(lease=spelling))
    (found,) = units_for(resolved, ServeCommand.SAM3, None)
    reference = resolved_double(project_tmp, segmentation=section())
    assert found.domain == units_for(reference, ServeCommand.SAM3, None)[0].domain
    assert co_residency_bound([found, unit(found.domain, 0)]) == 1


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive paths are a Windows property")
def test_windows_lease_spellings_differing_in_case_or_separator_share_one_domain(
    project_tmp: Path,
) -> None:
    def domain(lease: str) -> str | None:
        resolved = resolved_double(project_tmp, segmentation=section(lease=lease))
        return units_for(resolved, ServeCommand.SAM3, None)[0].domain

    assert len({domain(lease) for lease in (".tmp/gpu-leases", ".tmp\\GPU-Leases")}) == 1
    # The approved first component is matched exactly by the path policy: fail closed.
    with pytest.raises(ValueError, match="approved project directory"):
        domain(".TMP/gpu-leases")


def test_lease_directories_outside_the_root_refuse(project_tmp: Path) -> None:
    for lease in ("../gpu-leases", "models/gpu-leases"):
        resolved = resolved_double(project_tmp, segmentation=section(lease=lease))
        with pytest.raises(ValueError):
            units_for(resolved, ServeCommand.SAM3, None)


# Real generated profiles: freeze check, phase specs (PM D5) and preflight GPUs (PM D4).


def frozen_settings(root: Path) -> Any:
    return parse_wp8_settings((root / SETTINGS_PATH).read_bytes())


def with_cap(settings: Any, cap: int) -> Any:
    resources = settings.resources.model_copy(update={"max_resident_heavy_models": cap})
    return settings.model_copy(update={"resources": resources})


@pytest.mark.parametrize("route_id", [SDXL, FLUX])
def test_fixture_routes_fit_the_example_cap_in_every_phase(
    wp8_root: Path,  # noqa: F811
    route_id: str,
) -> None:
    settings = frozen_settings(wp8_root)
    route = settings.route(route_id)
    resolved = load_runtime_settings(ROUTE_PROFILES[route_id], wp8_root)
    units = route_residency_units(resolved, route)
    assert all(len(found) == 1 for found in units.values())
    assert require_route_residency(resolved, route, 1) == dict.fromkeys(HEAVY_PHASES, 1)
    # The freeze lists are the runtime spec lists (service_specs in wp8_live).
    cases: tuple[tuple[ResidencyPhase, bool], ...] = (("plan", False), ("execute", True))
    for phase, include_editor in cases:
        assert service_specs(
            phase_owned_services(route, phase), profile_path="p", include_editor=True, label="u"
        ) == service_specs(
            route.owned_services, profile_path="p", include_editor=include_editor, label="u"
        )
    # Candidate review: the runtime specs (no editor) are the freeze list, and each has a
    # classified freeze unit.
    review_specs = service_specs(
        phase_owned_services(route, "candidate-review"),
        profile_path="p",
        include_editor=False,
        label="u",
    )
    freeze_review = tuple(
        (item.command, item.service_id) for item in phase_owned_services(route, "candidate-review")
    )
    assert freeze_review == tuple((item.command, item.service_id) for item in review_specs)
    assert review_specs and all(
        spec_key(item.command, item.service_id) in units for item in review_specs
    )
    assert all(item.command is not ServeCommand.EDITOR for item in review_specs)
    # Support preview: the runtime lists the managed SAM listener only when the plan has an
    # existing region, so its specs are a subset of the freeze list (never an under-count).
    profile = SimpleNamespace(
        relative_path=ROUTE_PROFILES[route_id],
        config_sha256=runtime_config_sha256(resolved),
        profile_id="p",
    )
    run = SimpleNamespace(store=SimpleNamespace(project_root=wp8_root))
    frozen = {
        (item.command, item.profile_path)
        for item in service_specs(
            phase_owned_services(route, "support-preview"),
            profile_path=profile.relative_path,
            include_editor=True,
            label="u",
        )
    }
    assert _support_preview_specs(run, profile, existing=False) == ()  # type: ignore[arg-type]
    runtime = _support_preview_specs(run, profile, existing=True)  # type: ignore[arg-type]
    assert {(item.command, item.profile_path) for item in runtime} <= frozen


def mutated_sdxl(root: Path, lease: str) -> Any:
    payload = yaml.safe_load((root / ROUTE_PROFILES[SDXL]).read_text(encoding="utf-8"))
    payload["segmentation"]["gpu_lease"]["lease_directory"] = lease
    target = root / "configs/evaluation/residency.yaml"
    target.unlink(missing_ok=True)
    target.write_bytes(_dump(payload))
    return load_runtime_settings("configs/evaluation/residency.yaml", root)


def test_freeze_refuses_a_second_lease_domain_above_the_cap(
    wp8_root: Path,  # noqa: F811
) -> None:
    settings = frozen_settings(wp8_root)
    split = mutated_sdxl(wp8_root, "./.tmp/gpu-leases-sam")
    with pytest.raises(WP8EvaluationError, match=r"residency: .* 2 heavy models"):
        validate_route_profile(split, settings.route(SDXL), settings, reference=False)
    validate_route_profile(split, settings.route(SDXL), with_cap(settings, 2), reference=False)
    same = mutated_sdxl(wp8_root, ".tmp/gpu-leases/")
    validate_route_profile(same, settings.route(SDXL), settings, reference=False)


def route_double(*commands: tuple[ServeCommand, str | None]) -> Any:
    return SimpleNamespace(
        route_id="test-route",
        owned_services=tuple(
            SimpleNamespace(command=command, service_id=service) for command, service in commands
        ),
    )


def test_preflight_gpus_come_from_route_owned_units(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import config

    vision = section(gpu_ids=(2, 3))
    vision.placement = "cuda"
    vision.replica_device_groups = lambda: ((2, 3),)
    profiles = {
        "managed.yaml": resolved_double(project_tmp, vision=vision, segmentation=section()),
        "external.yaml": resolved_double(
            project_tmp, vision=section(deployment_mode="external", gpu_ids=(5,))
        ),
    }

    def load(relative: str, _root: Path) -> Any:
        if relative not in profiles:
            raise config.ConfigurationError("test-owned: missing profile")
        return profiles[relative]

    monkeypatch.setattr(config, "load_runtime_settings", load)
    route = route_double((ServeCommand.SAM3, None), (ServeCommand.CORRECTION, None))
    assert preflight_gpu_ids(project_tmp, [(route, "managed.yaml")]) == (0, 2, 3)
    # An external VLM is not route-owned: no GPU and no error.
    external = route_double((ServeCommand.CORRECTION, None))
    assert preflight_gpu_ids(project_tmp, [(external, "external.yaml")]) == ()
    assert preflight_gpu_ids(project_tmp, [(route, "missing.yaml")]) is None
    duplicated = route_double((ServeCommand.SAM3, None), (ServeCommand.SAM3, None))
    assert preflight_gpu_ids(project_tmp, [(duplicated, "managed.yaml")]) is None
