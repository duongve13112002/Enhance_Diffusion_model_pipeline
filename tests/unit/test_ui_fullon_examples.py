"""WEBUI-S5 (R-267, decisions 1087 and 1088): the examples of the round flow on the test page.

The catalog, the launch profile and the web-profile overlay go through the real loaders, and the
catalog's ``calls_per_run`` is checked against the quote of the composed tracked runtime example.
CPU only: nothing is started, sent or read from ``.secrets``; every ledger is under ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from image_correction import cli
from image_correction.claude_arm_manifest import named_primary_manifest_document
from image_correction.claude_call_ledger import ClaudeCallLedger, claude_window_budget_hash
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.generation_http_client import load_generation_http_client_settings
from image_correction.paths import ProjectPaths
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
from image_correction.test_ui.settings import ProfileSettings, load_ui_settings
from image_correction.vast_flow_profile import merge_overlay
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.claude_fixtures import unrestricted_usd

ROOT = Path(__file__).resolve().parents[2]
CATALOG = "configs/evaluation/r3-test-ui-fullon.example.yaml"
LAUNCH = "configs/evaluation/r3-test-ui-launch-fullon.example.yaml"
OVERLAY = "configs/overlays/fullon-ui.example.yaml"
WEB_PROFILE = "configs/evaluation/fullon-ui.local.yaml"
MANIFEST = "configs/claude-named-primary/ui-fullon-test-jobs.json"
# The tracked chain the overlay's header names.
CHAIN = (
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    "configs/overlays/demo-8gb-generation-flow.yaml",
    "configs/overlays/demo-8gb-store-reader.yaml",
    "configs/overlays/c11-haiku-laptop-gen.example.yaml",
    "configs/overlays/c11-haiku-laptop-2-gen.example.yaml",
    "configs/overlays/c11-haiku-laptop-3-gen.example.yaml",
)


def expected_services() -> list[tuple[str, int, float]]:
    """(name, port, start limit) in start order (design section 3, "Service order")."""

    return [
        ("embedding", 8099, 1500.0),
        ("knowledge", 8092, 1500.0),
        ("flux-editor", 8101, 600.0),
        ("sam3", 8090, 600.0),
        ("correction", 8070, 600.0),
        ("test-ui", 8765, 420.0),
    ]


def _module(name: str) -> ModuleType:
    path = ROOT / "scripts" / "r3_e2e" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_fullon", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass in the script looks its module up there
    spec.loader.exec_module(module)
    return module


launcher = _module("test_ui_launch")
serve = _module("test_ui_serve")
probe = _module("concept_pool_ready")


def document(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def chain() -> dict[str, Any]:
    """The tracked runtime chain, with the two steps a test tree needs and the round's decision."""

    composed = document(CHAIN[0])
    for name in CHAIN[1:]:
        merge_overlay(composed, document(name))
        if name.endswith("demo-8gb-store-reader.yaml"):
            # That raise belongs to the decision-649 window (the overlay header says so).
            composed["claude"]["ledger"].pop("role_ceiling_raise", None)
    # Test-only: a new tree has no closed predecessor ledger, and the round's pinned manifest is a
    # local file, so ``project`` pins a test manifest for the catalog's decision number.
    del composed["claude"]["ledger"]["predecessor_window"]
    composed["claude"]["ledger"].pop("budget_binding_migration_from_sha256", None)
    grant = composed["claude"]["escalation"]["named_primary_roles"]
    grant["authorizing_decision"] = "1062"
    grant["job_manifest_path"] = MANIFEST
    return composed


def web_document() -> dict[str, Any]:
    composed = chain()
    merge_overlay(composed, document(OVERLAY))
    # The one key the user states by hand: credit for the month of the run (test-only amounts).
    budget = composed["claude"]["escalation"]["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    return composed


def write(root: Path, relative: str, value: dict[str, Any]) -> Path:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")
    return target


def write_web_profile(project: Path, value: dict[str, Any]) -> None:
    """Write the web profile and pin a manifest (one test job) for the limits it states."""

    write(project, WEB_PROFILE, value)
    claude = load_runtime_settings(project / WEB_PROFILE, project).settings.claude
    assert claude is not None
    data = named_primary_manifest_document("1062", [("generate", "a" * 64)], claude)
    (project / MANIFEST).write_bytes(data)
    grant = value["claude"]["escalation"]["named_primary_roles"]
    grant["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    write(project, WEB_PROFILE, value)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project tree of the tracked configs, the two examples and the composed web profile."""

    copy_tracked_tree(ROOT, tmp_path)
    for name in (CATALOG, LAUNCH, OVERLAY):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, tmp_path / name)
    write_web_profile(tmp_path, web_document())
    claude = load_runtime_settings(tmp_path / WEB_PROFILE, tmp_path).settings.claude
    assert claude is not None
    ClaudeCallLedger(ProjectPaths(tmp_path), claude.ledger)  # a new, unused window file
    return tmp_path


def round_flow() -> ProfileSettings:
    (entry,) = load_ui_settings(ProjectPaths(ROOT), CATALOG).profiles
    return entry


def gate(project: Path) -> PaidGate:
    return PaidGate(serve.make_window_reader(None, ProjectPaths(project)), lifetime_seconds=30)


# --- the catalog ------------------------------------------------------------------------------


def test_the_catalog_loads_with_one_pipeline_entry_for_the_three_flows() -> None:
    ui = load_ui_settings(ProjectPaths(ROOT), CATALOG)
    entry = round_flow()
    assert entry.profile_id == "round-flow"
    assert entry.flows == ("generation", "edit", "generate_edit")
    assert entry.edit_route == "pipeline"
    assert entry.generation_runtime_profile == entry.edit_runtime_profile == WEB_PROFILE
    assert (entry.allow_cloud, entry.reference_cloud_comparison) == (True, True)
    assert entry.generator_id == "flux2-klein"
    assert entry.paid is not None
    assert (entry.paid.provider, entry.paid.window_decision) == ("claude", "1062")
    assert (entry.max_reference_images, entry.ocr_service_profile) == (2, None)
    assert ui.max_upload_bytes == ui.max_reference_bytes == 16_777_216
    assert ui.max_upload_pixels == ui.max_reference_pixels == 16_777_216
    images = ui.max_upload_bytes + entry.max_reference_images * ui.max_reference_bytes
    assert ui.max_request_bytes >= images * 4 // 3 + ui.max_prompt_characters


@pytest.mark.parametrize(
    "path",
    [
        ("max_request_bytes",),
        ("max_reference_bytes",),
        ("accepted_image_media_types",),
        ("profiles", 0, "edit_route"),
        ("profiles", 0, "reference_cloud_comparison"),
        ("profiles", 0, "max_reference_images"),
        ("profiles", 0, "ocr_service_profile"),
        ("profiles", 0, "allow_cloud"),
        ("profiles", 0, "paid", "window_decision"),
        ("profiles", 0, "paid", "calls_per_run"),
        ("profiles", 0, "paid", "calls_per_run", "generate_edit"),
    ],
)
def test_a_catalog_without_a_required_key_is_refused(
    tmp_path: Path, path: tuple[str | int, ...]
) -> None:
    value = document(CATALOG)
    parent: Any = value
    for part in path[:-1]:
        parent = parent[part]
    del parent[path[-1]]
    write(tmp_path, CATALOG, value)
    with pytest.raises(ConfigurationError):
        load_ui_settings(ProjectPaths(tmp_path), CATALOG)


# --- the launch profile -----------------------------------------------------------------------


def test_the_launch_profile_lists_the_services_in_the_rounds_order() -> None:
    settings = launcher.load_settings(ProjectPaths(ROOT), Path(LAUNCH))
    rows = [(item.name, item.port, item.health_timeout_seconds) for item in settings.services]
    assert rows == expected_services()
    assert all(item.environment == {"PYTHONHASHSEED": "0"} for item in settings.services)
    assert [item.name for item in settings.services if item.ready_probe is not None] == [
        "knowledge"
    ]
    assert settings.gates.min_free_ram_mb == 12288
    ports = [item.port for item in settings.services]
    assert len(set(ports)) == len(ports)
    assert not set(settings.sample.ports) & set(ports)
    assert settings.watched_ports() == sorted({*ports, 8080})


def test_the_launch_ports_match_the_catalog_and_its_client_configuration(project: Path) -> None:
    paths = ProjectPaths(project)
    ui = load_ui_settings(paths, CATALOG)
    ports = {name: port for name, port, _ in expected_services()}
    services = launcher.load_settings(paths, Path(LAUNCH)).services
    for service in services:
        assert f":{service.port}/" in service.health_url
    assert ports["test-ui"] == ui.port
    client = load_generation_http_client_settings(paths, round_flow().generation_client_config)
    assert client.base_url.rstrip("/").endswith(f":{ports['correction']}")
    settings = load_runtime_settings(project / WEB_PROFILE, project).settings
    local = settings.editor.local_for_route("flux2-klein")
    assert local is not None and settings.correction is not None
    assert settings.segmentation is not None and settings.knowledge is not None
    assert (
        settings.correction.service.port,
        local.service.port,
        settings.segmentation.service.port,
        settings.knowledge.api.port,
    ) == (ports["correction"], ports["flux-editor"], ports["sam3"], ports["knowledge"])
    (embedding,) = settings.knowledge.embedding.endpoints
    assert embedding.url.startswith(f"http://127.0.0.1:{ports['embedding']}/")


def local_tree(tmp_path: Path) -> Path:
    """The files the launch commands name: the two scripts and empty local profiles."""

    scripts = tmp_path / "scripts" / "r3_e2e"
    scripts.mkdir(parents=True)
    for name in ("test_ui_serve.py", "concept_pool_ready.py"):
        shutil.copy2(ROOT / "scripts" / "r3_e2e" / name, scripts / name)
    for name in (
        WEB_PROFILE,
        "configs/evaluation/fullon-embedding.local.yaml",
        "configs/evaluation/r3-test-ui-fullon.local.yaml",
    ):
        write(tmp_path, name, {})
    return tmp_path


def test_every_launch_command_is_accepted_by_the_program_it_starts(tmp_path: Path) -> None:
    paths = ProjectPaths(local_tree(tmp_path))
    services = launcher.load_settings(ProjectPaths(ROOT), Path(LAUNCH)).services
    for service in services:
        command = launcher.resolve_command(paths, service)
        if command[:2] == ["-m", "image_correction"]:
            cli._build_parser().parse_args(command[2:])
        else:
            assert command[0] == "scripts/r3_e2e/test_ui_serve.py"
            assert serve.build_parser().parse_args(command[1:]).confirm_live
        if service.ready_probe is not None:
            check = launcher.resolve_command(paths, service.ready_probe)
            assert check[0] == "scripts/r3_e2e/concept_pool_ready.py"
            args = probe._parser().parse_args(check[1:])
            assert args.wait_seconds < service.ready_probe.timeout_seconds
            assert args.text == "nón lá"


@pytest.mark.parametrize(
    "missing",
    [
        "configs/evaluation/fullon-ui.local.yaml",
        "configs/evaluation/fullon-embedding.local.yaml",
        "configs/evaluation/r3-test-ui-fullon.local.yaml",
    ],
)
def test_a_missing_local_file_refuses_the_launch(tmp_path: Path, missing: str) -> None:
    paths = ProjectPaths(local_tree(tmp_path))
    (tmp_path / missing).unlink()
    services = launcher.load_settings(ProjectPaths(ROOT), Path(LAUNCH)).services
    with pytest.raises(launcher.LaunchError, match="command_path_refused"):
        for service in services:
            launcher.resolve_command(paths, service)


def drop(*path: str | int) -> Callable[[dict[str, Any]], None]:
    def change(value: dict[str, Any]) -> None:
        parent: Any = value
        for part in path[:-1]:
            parent = parent[part]
        del parent[path[-1]]

    return change


@pytest.mark.parametrize(
    "change",
    [
        drop("gates", "min_free_ram_mb"),
        drop("sample", "ports"),
        drop("services", 0, "environment"),
        drop("services", 1, "ready_probe"),
        drop("services", 1, "ready_probe", "timeout_seconds"),
        drop("services", 4, "port"),
        drop("services", 4, "health_timeout_seconds"),
    ],
)
def test_a_launch_profile_without_a_required_key_is_refused(
    tmp_path: Path, change: Callable[[dict[str, Any]], None]
) -> None:
    value = document(LAUNCH)
    change(value)
    write(tmp_path, LAUNCH, value)
    with pytest.raises(launcher.LaunchError, match="launch_profile_invalid"):
        launcher.load_settings(ProjectPaths(tmp_path), Path(LAUNCH))


# --- the web profile and its quote ------------------------------------------------------------


def test_the_overlay_adds_the_share_and_keeps_the_window(project: Path) -> None:
    web = load_runtime_settings(project / WEB_PROFILE, project).settings
    write(project, "configs/evaluation/chain.yaml", chain())
    base = load_runtime_settings(project / "configs/evaluation/chain.yaml", project).settings
    assert web.claude is not None and base.claude is not None
    assert claude_window_budget_hash(web.claude.ledger) == claude_window_budget_hash(
        base.claude.ledger
    )
    share = web.claude.ledger.window_share
    assert share is not None and (share.share_id, share.max_calls) == ("webui-typed", 120)
    grant = web.claude.escalation.named_primary_roles
    assert grant is not None and grant.admits_unregistered
    assert web.requirement_planner is not None and web.requirement_planner.include_source_image
    pipeline = web.generation_pipeline
    assert pipeline is not None and pipeline.enabled and pipeline.correction is not None
    assert pipeline.correction.mode == "after_generation"
    assert pipeline.admission.default_allow_cloud
    assert base.generation_pipeline is not None and base.correction is not None
    assert web.correction is not None
    assert pipeline.store.database_path != base.generation_pipeline.store.database_path
    assert web.correction.store.database_path != base.correction.store.database_path


@pytest.mark.parametrize(
    "path",
    [
        ("claude", "ledger", "window_share"),
        ("claude", "ledger", "window_share", "share_id"),
        ("claude", "ledger", "window_share", "max_calls"),
        ("claude", "escalation", "named_primary_roles", "unregistered_prompts"),
        ("claude", "escalation", "named_primary_roles", "edit_call_demand"),
        ("claude", "escalation", "named_primary_roles", "edit_call_demand", "reader"),
    ],
)
def test_a_web_profile_without_a_required_key_is_refused(
    project: Path, path: tuple[str, ...]
) -> None:
    value = web_document()
    drop(*path)(value)
    write(project, WEB_PROFILE, value)
    with pytest.raises(ConfigurationError):
        load_runtime_settings(project / WEB_PROFILE, project)


def test_the_entry_is_ready_on_the_composed_profile(project: Path) -> None:
    backend = serve.DriverBackend(None, ProjectPaths(project), None, root=project / "runs" / "ui")
    status = backend.profile_status(round_flow())
    assert (status.reason, set(status.paid_providers)) == (None, {"claude"})


def test_calls_per_run_covers_the_quote_of_each_flow(project: Path) -> None:
    entry = round_flow()
    assert entry.paid is not None
    reader = gate(project)
    quoted = {flow: reader.quote(entry, flow).calls for flow in entry.flows}
    # Equal, so the arithmetic in the catalog's comment stays true; a larger quote is refused.
    assert quoted == entry.paid.calls_per_run


@pytest.mark.parametrize("flow", ["generation", "edit", "generate_edit"])
def test_one_call_below_the_quote_is_refused(project: Path, flow: str) -> None:
    entry = round_flow()
    assert entry.paid is not None
    calls = dict(entry.paid.calls_per_run)
    calls[flow] -= 1  # type: ignore[index]
    lower = entry.model_copy(
        update={"paid": entry.paid.model_copy(update={"calls_per_run": calls})}
    )
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate(project).quote(lower, flow)


def test_the_share_and_window_are_shown_with_the_quote(project: Path) -> None:
    room = gate(project).quote(round_flow(), "generate_edit").room
    assert room is not None
    assert (room.share_left, room.share_cap) == (120, 120)
    assert (room.window_left, room.window_cap) == (262, 262)


def test_another_decision_number_is_not_granted(project: Path) -> None:
    entry = round_flow()
    assert entry.paid is not None
    other = entry.paid.model_copy(update={"window_decision": "798"})
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        gate(project).quote(entry.model_copy(update={"paid": other}), "generation")


def test_a_later_per_job_limit_that_outgrows_the_catalog_refuses_the_run(project: Path) -> None:
    value = web_document()
    value["claude"]["escalation"]["named_primary_roles"]["edit_call_demand"]["verification"] = 3
    write_web_profile(project, value)
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate(project).quote(round_flow(), "generation")


def test_a_non_default_reference_count_above_the_runtime_is_not_ready(project: Path) -> None:
    backend = serve.DriverBackend(None, ProjectPaths(project), None, root=project / "runs" / "ui")
    status = backend.profile_status(round_flow().model_copy(update={"max_reference_images": 5}))
    assert status.reason == "reference_limit_above_runtime"
