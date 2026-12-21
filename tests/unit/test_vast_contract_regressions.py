"""Offline regression checks for the committed Vast and named-window inputs."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import yaml

from image_correction import vast_flow_profile, vast_host, vast_remote, vast_remote_session
from image_correction.claude_arm_manifest import (
    load_named_primary_manifest,
    parse_named_primary_manifest,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.paths import ProjectPaths
from image_correction.test_ui.settings import load_ui_settings
from scripts.count_verifier_qualification import _parser as count_parser
from scripts.r3_e2e.run_followup_edits import build_parser as followup_parser
from scripts.r3_e2e.run_generation_e2e import build_parser as generation_parser
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_named_reference_verify_755 import load, r6e_document

ROOT = Path(__file__).resolve().parents[2]
HOSTS = ("configs/vast/l40s-host.json", "configs/vast/rtx5090-host.json")


def _plan(host: str) -> tuple[vast_host.HostProfile, dict[str, str]]:
    profile = vast_host.load_host_profile(ROOT / host)
    args = argparse.Namespace(
        python="python",
        config="configs/dev.yaml",
        embedding_config="configs/services/embedding.example.yaml",
        host_profile=host,
    )
    return profile, vast_host._plan_context(profile, ROOT, ROOT / "runs/vast/contract", args)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("step_id", ["flow-profiles", "comparison-specs"])
def test_vast_committed_render_and_compare_use_real_parser(host: str, step_id: str) -> None:
    profile, context = _plan(host)
    step = next(step for step in profile.steps if step.step_id == step_id)
    words = vast_host.format_command(step.command, context)
    module = words.index("image_correction.vast_flow_profile")
    parsed = vast_flow_profile.build_parser().parse_args(words[module + 1 :])
    assert parsed.base_config == context["config"]


@pytest.mark.parametrize("host", HOSTS)
def test_vast_embedding_service_probe_and_knowledge_client_agree(host: str) -> None:
    profile, _ = _plan(host)
    flow_spec = vast_flow_profile.load_spec(ROOT)
    overlay = yaml.safe_load((ROOT / "configs/overlays/vast-knowledge-service.yaml").read_bytes())
    endpoint = overlay["knowledge"]["embedding"]["endpoints"][0]["url"]
    port = profile.embedding_port
    assert flow_spec.services["embedding"].port == port
    assert endpoint == f"http://127.0.0.1:{port}/v1"


def test_non_default_embedding_binding_and_collision() -> None:
    spec = vast_flow_profile.load_spec(ROOT)
    derived = "configs/evaluation/vast-rtx5090-embedding.local.yaml"
    rows = vast_flow_profile.flow_service_table(spec, "edit", embedding=(8199, derived))
    embedding = next(row for row in rows if row["service_id"] == "embedding")
    assert (embedding["port"], embedding["config"]) == (8199, derived)
    with pytest.raises(vast_flow_profile.FlowProfileError, match="share a port"):
        vast_flow_profile.flow_service_table(
            spec, "edit", embedding=(spec.services["knowledge"].port, derived)
        )


def test_rendered_listener_and_embedding_client_must_match_probes(tmp_path: Path) -> None:
    embedding = tmp_path / "embedding.yaml"
    knowledge = tmp_path / "knowledge.yaml"
    embedding.write_text("embedding: {api: {port: 8199}}\n", encoding="utf-8")
    knowledge.write_text(
        "knowledge: {api: {port: 8092}, "
        "embedding: {endpoints: [{url: 'http://127.0.0.1:8199/v1'}]}}\n",
        encoding="utf-8",
    )
    rows = [
        {
            "serve": "embedding-serve",
            "service_id": "embedding",
            "config": embedding.name,
            "port": 8199,
        },
        {
            "serve": "knowledge-serve",
            "service_id": "knowledge",
            "config": knowledge.name,
            "port": 8092,
        },
    ]
    vast_flow_profile.validate_listener_bindings(tmp_path, rows)
    knowledge.write_text(
        knowledge.read_text(encoding="utf-8").replace(":8199/", ":8093/"), encoding="utf-8"
    )
    with pytest.raises(vast_flow_profile.FlowProfileError, match="knowledge client port"):
        vast_flow_profile.validate_listener_bindings(tmp_path, rows)
    rows[0]["port"] = 8093
    with pytest.raises(vast_flow_profile.FlowProfileError, match="readiness probe port"):
        vast_flow_profile.validate_listener_bindings(tmp_path, rows)


@pytest.mark.parametrize("host", HOSTS)
def test_vast_count_result_belongs_to_selected_run(host: str) -> None:
    profile, context = _plan(host)
    count = next(step for step in profile.steps if step.step_id == "set-count-verify")
    words = vast_host.format_command(count.command, context)
    assert Path(words[words.index("--output") + 1]).is_relative_to(context["run_dir"])


def test_named_overlay_manifest_pins_resolve() -> None:
    observed: set[str] = set()
    for path in tracked_configs(ROOT, subdir="configs/overlays", recursive=False):
        for name, digest in _manifest_pins(yaml.safe_load(path.read_bytes())):
            if digest == "0" * 64:
                # An unbound example or retired grant fails closed at the real loader.
                continue
            _assert_manifest(name, digest)
            observed.add(name)
    assert "configs/claude-named-primary/c11-haiku-laptop-3-jobs.json" in observed


def _manifest_pins(document: Any) -> list[tuple[str, str]]:
    if not isinstance(document, dict):
        return []
    name = document.get("job_manifest_path")
    digest = document.get("job_manifest_sha256")
    pins = [(name, digest)] if isinstance(name, str) and isinstance(digest, str) else []
    for child in document.values():
        pins.extend(_manifest_pins(child))
    return pins


def _assert_manifest(name: str, digest: str) -> None:
    manifest = (ROOT / name).resolve()
    assert manifest.is_relative_to(ROOT / "configs")
    assert manifest.is_file(), name
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == digest


def test_issued_historical_and_edit_manifest_bytes_are_present() -> None:
    _assert_manifest(
        "configs/claude-named-primary/c11-haiku-laptop-2-jobs.json",
        "4aeaec4fe47338d22f2485ab3bfab5dc83c24e1dcae201c52413dca80e9f7443",
    )
    _assert_manifest(
        "configs/claude-named-edit/c11-haiku-laptop-3-jobs.json",
        # Decisions 854 and 858 authorize the per-job planner rerun grants in this manifest.
        "dd7f521cbaace47b6806a67ea2f3727cb7cfa33932b51234471a048f96217c20",
    )


def test_paid_catalog_binds_successor_decision() -> None:
    paths = ProjectPaths(ROOT)
    catalog = load_ui_settings(paths, "configs/evaluation/r3-test-ui.example.yaml")
    successor = yaml.safe_load(
        (ROOT / "configs/overlays/c11-haiku-laptop-3-gen.example.yaml").read_bytes()
    )
    document = r6e_document()
    vast_flow_profile.merge_overlay(document, successor)
    claude = load(document).claude
    assert claude is not None
    grant = claude.escalation.named_primary_roles
    assert grant is not None
    entry = next(row for row in catalog.profiles if row.profile_id == "haiku-primary-arm")
    assert entry.paid is not None and entry.flows == ("generation",)
    assert entry.paid.window_decision == grant.authorizing_decision
    assert claude.ledger.reader_window == "c11-haiku-laptop-3"
    manifest = load_named_primary_manifest(paths, claude)
    assert manifest.jobs
    data = (ROOT / grant.job_manifest_path).read_bytes()
    with pytest.raises(ClaudeSetupError):
        parse_named_primary_manifest(data + b"\n", claude)
    mismatched = claude.model_copy(
        update={"ledger": claude.ledger.model_copy(update={"reader_window": "offline-other"})}
    )
    with pytest.raises(ClaudeSetupError):
        parse_named_primary_manifest(data, mismatched)


def _check_shell(words: list[str]) -> subprocess.CompletedProcess[str]:
    program_files = os.environ.get("PROGRAMFILES")
    windows_bash = Path(program_files) / "Git/bin/bash.exe" if program_files else None
    bash = str(windows_bash) if windows_bash and windows_bash.is_file() else shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    return subprocess.run(
        [bash, "--noprofile", "--norc", *words],
        cwd=ROOT,
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )


@pytest.mark.parametrize("host", HOSTS)
def test_bootstrap_and_nested_flow_contracts_use_committed_argv(host: str) -> None:
    profile, context = _plan(host)
    failures = []
    for step in profile.steps:
        argv = vast_host.format_command(step.command, context)
        if argv[:2] == ["bash", "scripts/vast/bootstrap.sh"]:
            shell = _check_shell([*argv[1:], "--check-args"])
        elif argv[:2] == ["bash", "scripts/vast/run_flow.sh"]:
            split = argv.index("--")
            shell = _check_shell([*argv[1:split], "--check-args", *argv[split:]])
            _, _, driver, *driver_args = argv[split + 1 :]
            parser = {
                "scripts/r3_e2e/run_generation_e2e.py": generation_parser,
                "scripts/r3_e2e/run_followup_edits.py": followup_parser,
                "scripts/count_verifier_qualification.py": count_parser,
            }[driver]
            parser().parse_args(driver_args)
        else:
            continue
        if shell.returncode != 0:
            failures.append((step.step_id, shell.stderr))
    assert not failures


@pytest.mark.parametrize(
    ("extra", "refusal"),
    [
        (["--only", "profile"], "--base-config is required"),
        (["--only", "artifacts-flux"], "--flux-route-id is required"),
        (["--only", "artifacts-qwen21"], "--qwen-bootstrap-profile is required"),
        (["--only", "artifacts-vlm,artifacts-pool"], "--fetch-jobs is required"),
        (["--only", "preflight", "--fetch-jobs", "-1"], "non-negative integer"),
    ],
)
def test_bootstrap_argument_refusals(extra: list[str], refusal: str) -> None:
    result = _check_shell(
        ["scripts/vast/bootstrap.sh", "--check-args", "--host-profile", HOSTS[0], *extra]
    )
    assert result.returncode != 0
    assert refusal in result.stderr


@pytest.mark.parametrize("name", ["vlm", "sglang"])
def test_hold_and_stop_pass_selected_profiles_to_real_shell_parser(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    default_profile = "configs/vast/l40s-remote.json"
    profile = vast_remote.load_remote_profile(ROOT, default_profile)
    service = profile.services[name]
    picked_profile = "configs/vast/contract-alternate.json"
    timer = Mock(return_value=0.0)
    runtime = vast_remote_session.Runtime(monotonic=timer, wall=lambda: 1_700_000_000, live=False)
    connection = vast_remote_session.Connection(
        endpoints=(
            vast_remote.make_endpoint("direct", "192.0.2.10", 22, "root"),
            vast_remote.make_endpoint("proxy", "192.0.2.20", 22, "root"),
        ),
        identity=ROOT / "fixture-identity",
    )
    session = vast_remote_session.VastSession(
        ROOT,
        profile,
        vast_host.load_host_profile(ROOT / profile.host_profile),
        connection,
        remote_profile_path=picked_profile,
        deadline_minutes=360,
        run_id="contract",
        runtime=runtime,
        rental_start_epoch="1700000000",
    )
    session._start_clock()
    remote = Mock(return_value=(0, "", ""))
    monkeypatch.setattr(session, "remote", remote)
    monkeypatch.setattr(session, "_remote_raw", Mock(return_value=(0, "123", "")))
    captured: list[list[str]] = []

    def capture(_root: str, words: list[str], _log: str, **kwargs: Any) -> str:
        captured.append(words)
        return "recorded"

    monkeypatch.setattr(vast_remote_session, "remote_background", capture)
    session._start_hold(service, probe=False, weights_format=None)
    hold = captured[0]
    assert hold[hold.index("--remote-profile") + 1] == picked_profile
    assert hold[hold.index("--host-profile") + 1] == profile.host_profile
    assert _check_shell([*hold[1:], "--check-args"]).returncode == 0

    timer.side_effect = [0.0, 1000.0, 1000.0]
    helper = Mock(side_effect=[(0, "123 running", ""), (0, "123 exited", ""), (0, "", "")])
    monkeypatch.setattr(session, "helper", helper)
    session.stop_service(name)
    stop = next(call.args[0] for call in remote.call_args_list if "stop" in call.args[0])
    assert stop[stop.index("--host-profile") + 1] == profile.host_profile
    assert stop[stop.index("--remote-profile") + 1] == picked_profile
    assert _check_shell([*stop[1:], "--check-args"]).returncode == 0
    assert [call.args[0] for call in helper.call_args_list] == [
        "holder-state",
        "holder-state",
        "gpu-free",
    ]
    assert name not in session.holder_pids and not session.issues
