"""CPU composition regressions; synthetic profiles/doubles, no listener or model."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_wp8_evaluation import (
    FLUX,
    QWEN_PROFILE,
    QWEN_ROUTE,
    ROUTE_PROFILES,
    SDXL,
    _dump,
    include_qwen,
    load_frozen_settings,
    prepare,
    write_qwen_profile,
    write_settings,
)
from test_wp8_live import C03, fork_row, live

import image_correction
from image_correction.config import (
    ResolvedRuntimeSettings,
    SegmentationSettings,
    load_runtime_settings,
)
from image_correction.endpoint_settings import EndpointEntry, set_section_url
from image_correction.qwen_client import endpoint_is_loopback
from image_correction.wp8_contracts import OwnedServiceSettings, RouteSettings, ServeCommand
from image_correction.wp8_evaluation import (
    WP8DependencyError,
    load_debits,
    validate_loopback_dependencies,
    validate_route_profile,
)
from image_correction.wp8_live import run_execute_phase, run_plan_phase
from image_correction.wp8_live_process import production_route_facts

pytest_plugins = ("test_wp8_evaluation",)


def test_worktree_import_origin() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


def route_without(route: RouteSettings, command: ServeCommand) -> RouteSettings:
    return route.model_copy(
        update={
            "owned_services": tuple(x for x in route.owned_services if x.command is not command)
        }
    )


def synthetic_settings(
    resolved: ResolvedRuntimeSettings, **changes: Any
) -> ResolvedRuntimeSettings:
    """Test-owned typed composition seam; never passed to a production service."""

    return dataclasses.replace(resolved, settings=resolved.settings.model_copy(update=changes))


@pytest.mark.parametrize("route_id", [SDXL, FLUX, QWEN_ROUTE])
def test_all_active_routes_own_sam_before_correction(wp8_root: Path, route_id: str) -> None:
    write_settings(wp8_root, include_qwen)
    write_qwen_profile(wp8_root)
    profile = QWEN_PROFILE if route_id == QWEN_ROUTE else ROUTE_PROFILES[route_id]
    settings_ = load_frozen_settings(wp8_root)
    route = settings_.route(route_id)
    resolved = load_runtime_settings(profile, wp8_root)
    validate_route_profile(resolved, route, settings_, reference=False)
    assert [x.command for x in route.owned_services][-2:] == [
        ServeCommand.SAM3,
        ServeCommand.CORRECTION,
    ]
    with pytest.raises(WP8DependencyError, match=r"^loopback_dependency_invalid$"):
        validate_route_profile(
            resolved, route_without(route, ServeCommand.SAM3), settings_, reference=False
        )


def test_missing_sam_refuses_before_prepare_creates_a_run(wp8_root: Path) -> None:
    def omit(raw: dict[str, Any]) -> None:
        raw["routes"][0]["owned_services"] = [
            x for x in raw["routes"][0]["owned_services"] if x["command"] != "sam3-serve"
        ]

    write_settings(wp8_root, omit)
    with pytest.raises(WP8DependencyError) as error:
        prepare(wp8_root)
    assert error.value.reason_code == "loopback_dependency_invalid"
    assert not (wp8_root / "runs/r2-editor-comparison/t1").exists()


def test_nondefault_sam_host_port_are_consumed_from_validated_profiles(wp8_root: Path) -> None:
    def move(raw: dict[str, Any]) -> None:
        raw["routes"][0]["owned_services"][1]["readiness_base_url"] = "http://[::1]:8190"

    write_settings(wp8_root, move)
    path = wp8_root / ROUTE_PROFILES[SDXL]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    set_section_url(raw["segmentation"], "http://[::1]:8190/v1")
    raw["segmentation"]["service"].update(bind_host="::1", port=8190)
    path.write_bytes(_dump(raw))
    settings_ = load_frozen_settings(wp8_root)
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    validate_route_profile(resolved, settings_.route(SDXL), settings_, reference=False)


@pytest.mark.parametrize("fault", ["missing", "wrong-port", "wrong-host", "duplicate"])
def test_sam_ownership_is_exact_and_unique(wp8_root: Path, fault: str) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    route = load_frozen_settings(wp8_root).route(SDXL)
    sam = next(x for x in route.owned_services if x.command is ServeCommand.SAM3)
    services = list(route_without(route, ServeCommand.SAM3).owned_services)
    if fault != "missing":
        changed = sam.model_copy(
            update={
                "readiness_base_url": (
                    "http://[::1]:8090" if fault == "wrong-host" else "http://127.0.0.1:8190"
                )
            }
        )
        services.insert(-1, changed if fault != "duplicate" else sam)
    if fault == "duplicate":
        services.insert(-1, sam)
    bad = route.model_copy(update={"owned_services": tuple(services)})
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(resolved, bad)


@pytest.mark.parametrize(
    "fault", ["listener-port", "client-port", "external", "keyed", "tls", "missing-listener"]
)
def test_matching_sam_url_does_not_prove_a_launchable_owner(wp8_root: Path, fault: str) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    sam = resolved.settings.segmentation
    assert sam is not None
    assert sam.service is not None
    service = sam.service
    if fault == "listener-port":
        service = service.model_copy(update={"port": 8190})
    elif fault == "keyed":
        service = service.model_copy(update={"inbound_api_key_file": "test-owned-never-read"})
    elif fault == "tls":
        service = service.model_copy(
            update={"tls": service.tls.model_copy(update={"mode": "service"})}
        )
    changed = sam.model_copy(
        update={
            "service": None if fault == "missing-listener" else service,
            "endpoints": [EndpointEntry(url="http://127.0.0.1:8190/v1")]
            if fault == "client-port"
            else sam.endpoints,
            "deployment_mode": "external" if fault == "external" else "managed_local",
        }
    )
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(
            synthetic_settings(resolved, segmentation=changed),
            load_frozen_settings(wp8_root).route(SDXL),
        )


@pytest.mark.parametrize("section", ["correction", "segmentation"])
def test_absent_composition_settings_refuse_with_a_fixed_code(wp8_root: Path, section: str) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(
            synthetic_settings(resolved, **{section: None}),
            load_frozen_settings(wp8_root).route(SDXL),
        )


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    port=st.integers(min_value=1, max_value=65535),
    owner_port=st.integers(min_value=1, max_value=65535),
    host=st.sampled_from(["127.0.0.1", "::1"]),
    owner_host=st.sampled_from(["127.0.0.1", "::1"]),
    expanded=st.booleans(),
    matching=st.booleans(),
)
def test_sam_origin_invariant(
    wp8_root: Path,
    port: int,
    owner_port: int,
    host: str,
    owner_host: str,
    expanded: bool,
    matching: bool,
) -> None:
    # Each example constructs fresh typed objects; no fixture state changes.
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    if matching:
        owner_port, owner_host = port, host
    sam = resolved.settings.segmentation
    assert sam is not None
    assert sam.service is not None
    endpoint_host = (
        "[0:0:0:0:0:0:0:1]" if host == "::1" and expanded else ("[::1]" if host == "::1" else host)
    )
    owner_origin = f"http://{'[::1]' if owner_host == '::1' else owner_host}:{owner_port}"
    changed = sam.model_copy(
        update={
            "endpoints": [EndpointEntry(url=f"http://{endpoint_host}:{port}/v1/")],
            "service": sam.service.model_copy(update={"bind_host": host, "port": port}),
        }
    )
    route = load_frozen_settings(wp8_root).route(SDXL)
    services = tuple(
        x.model_copy(update={"readiness_base_url": owner_origin})
        if x.command is ServeCommand.SAM3
        else x
        for x in route.owned_services
    )
    changed_route = route.model_copy(update={"owned_services": services})
    changed_settings = synthetic_settings(resolved, segmentation=changed)
    if (port, host) == (owner_port, owner_host):
        validate_loopback_dependencies(changed_settings, changed_route)
    else:
        with pytest.raises(WP8DependencyError):
            validate_loopback_dependencies(changed_settings, changed_route)


@pytest.mark.parametrize("dependency", ["vision", "knowledge"])
@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.0.0.2",
        "[::1]",
        "[::ffff:127.0.0.1]",
        "localhost",
        "LOCALHOST.",
        "remote.example",
    ],
)
def test_external_sibling_loopback_refuses_and_remote_https_is_allowed(
    wp8_root: Path, dependency: str, host: str
) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    runtime = resolved.settings
    url = f"https://{host}:8443/v1"
    changed: object
    # Configuration validation belongs to config.py; this test injects only typed
    # endpoint settings to exercise the harness's composition boundary independently.
    if dependency == "vision":
        assert runtime.vision is not None
        changed = runtime.vision.model_copy(
            update={"deployment_mode": "external", "endpoints": [EndpointEntry(url=url)]}
        )
    else:
        assert runtime.knowledge is not None
        changed = runtime.knowledge.model_copy(
            update={
                "enabled": True,
                "embedding": runtime.knowledge.embedding.model_copy(
                    update={"provider": "openai_embeddings", "endpoints": [EndpointEntry(url=url)]}
                ),
            }
        )
    bound = synthetic_settings(resolved, **{dependency: changed})
    route = load_frozen_settings(wp8_root).route(SDXL)
    # The vision endpoint is read by the correction child, so an unowned loopback one is refused;
    # the knowledge embedding is read by no owned child (decision 426), so it never is.
    if host == "remote.example" or dependency == "knowledge":
        validate_loopback_dependencies(bound, route)
    else:
        with pytest.raises(WP8DependencyError):
            validate_loopback_dependencies(bound, route)


def test_the_shipped_external_loopback_embedding_is_not_a_wp8_dependency(wp8_root: Path) -> None:
    """The route profile derived from ``configs/dev.yaml`` keeps its external loopback embedding."""

    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    knowledge = resolved.settings.knowledge
    assert knowledge is not None and knowledge.enabled
    assert knowledge.embedding.provider == "openai_embeddings"
    assert knowledge.embedding.allow_remote_endpoint is False
    assert all(endpoint_is_loopback(x.url) for x in knowledge.embedding.endpoints)
    validate_loopback_dependencies(resolved, load_frozen_settings(wp8_root).route(SDXL))


def test_managed_vlm_has_one_correction_owned_pool(wp8_root: Path) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    route = load_frozen_settings(wp8_root).route(SDXL)
    validate_loopback_dependencies(resolved, route)
    extra = OwnedServiceSettings(
        command=ServeCommand.VLM, service_id=None, readiness_base_url="http://127.0.0.1:8080"
    )
    doubled = route.model_copy(
        update={"owned_services": (*route.owned_services[:-1], extra, route.owned_services[-1])}
    )
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(resolved, doubled)


def test_remote_sam_stays_unowned(wp8_root: Path) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    settings_ = load_frozen_settings(wp8_root)
    route = settings_.route(SDXL)
    raw = yaml.safe_load(
        (wp8_root / "configs/external-sam3.example.yaml").read_text(encoding="utf-8")
    )
    # Validate the real remote schema without loading a credential or contacting it.
    remote = synthetic_settings(
        resolved, segmentation=SegmentationSettings.model_validate(raw["segmentation"])
    )
    validate_loopback_dependencies(remote, route_without(route, ServeCommand.SAM3))
    validate_route_profile(
        remote, route_without(route, ServeCommand.SAM3), settings_, reference=False
    )
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(remote, route)


@pytest.mark.parametrize(
    "fault",
    [
        "missing-editor",
        "editor-origin",
        "images-origin",
        "editor-service-id",
        "listener-port",
        "external",
        "keyed",
        "tls",
    ],
)
def test_images_edit_sibling_requires_the_real_listener(wp8_root: Path, fault: str) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    route = load_frozen_settings(wp8_root).route(SDXL)
    if fault == "missing-editor":
        route = route_without(route, ServeCommand.EDITOR)
    elif fault == "editor-service-id":
        services = tuple(
            x.model_copy(update={"service_id": "test-unbound-listener"})
            if x.command is ServeCommand.EDITOR
            else x
            for x in route.owned_services
        )
        route = route.model_copy(update={"owned_services": services})
    elif fault == "editor-origin":
        services = tuple(
            x.model_copy(update={"readiness_base_url": "http://127.0.0.1:8199"})
            if x.command is ServeCommand.EDITOR
            else x
            for x in route.owned_services
        )
        route = route.model_copy(update={"owned_services": services})
    elif fault == "images-origin":
        editor = resolved.settings.editor
        binding = editor.openai_images_routes[SDXL]
        resolved = synthetic_settings(
            resolved,
            editor=editor.model_copy(
                update={
                    "openai_images_routes": {
                        SDXL: binding.model_copy(update={"base_url": "http://127.0.0.1:8199/v1"})
                    }
                }
            ),
        )
    else:
        editor = resolved.settings.editor
        listener = editor.local_services["sdxl"]
        assert listener.service is not None
        service = listener.service
        if fault == "listener-port":
            service = service.model_copy(update={"port": 8199})
        elif fault == "keyed":
            service = service.model_copy(update={"inbound_api_key_file": "test-owned-never-read"})
        elif fault == "tls":
            service = service.model_copy(
                update={"tls": service.tls.model_copy(update={"mode": "service"})}
            )
        changed = listener.model_copy(
            update={
                "service": service,
                "deployment_mode": "external" if fault == "external" else "managed_local",
            }
        )
        resolved = synthetic_settings(
            resolved,
            editor=editor.model_copy(
                update={"local_services": {**editor.local_services, "sdxl": changed}}
            ),
        )
    with pytest.raises(WP8DependencyError):
        validate_loopback_dependencies(resolved, route)


def test_disabled_knowledge_does_not_activate_an_external_dependency(wp8_root: Path) -> None:
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    knowledge = resolved.settings.knowledge
    assert knowledge is not None
    changed = knowledge.model_copy(
        update={
            "enabled": False,
            "embedding": knowledge.embedding.model_copy(
                update={
                    "provider": "openai_embeddings",
                    "endpoints": [EndpointEntry(url="https://localhost:8443/v1")],
                }
            ),
        }
    )
    validate_loopback_dependencies(
        synthetic_settings(resolved, knowledge=changed), load_frozen_settings(wp8_root).route(SDXL)
    )


@pytest.mark.parametrize("phase", ["plan", "execute"])
def test_legacy_run_refuses_before_effects_and_zero_debit(wp8_root: Path, phase: str) -> None:
    env = live(wp8_root)
    if phase == "execute":
        fork_row(env, C03)
    resolved = load_runtime_settings(ROUTE_PROFILES[SDXL], wp8_root)
    legacy = route_without(env.run.settings.route(SDXL), ServeCommand.SAM3)
    env.with_context(facts=lambda _profile: production_route_facts(resolved, legacy))
    calls, operator_calls, logs = len(env.sim.calls), len(env.operator.calls), len(env.log)
    before_phases = env.run.store.list("phases")
    before_debits = load_debits(env.run.store, env.run.run_id)
    with pytest.raises(WP8DependencyError):
        (run_plan_phase if phase == "plan" else run_execute_phase)(env.run, env.ctx, env.inputs)
    assert len(env.sim.calls) == calls
    assert len(env.operator.calls) == operator_calls
    assert len(env.log) == logs
    assert env.run.store.list("phases") == before_phases
    assert load_debits(env.run.store, env.run.run_id) == before_debits == ()
