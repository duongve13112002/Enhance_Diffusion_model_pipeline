"""Synthetic CPU proof for the decision-835 Qwen4 measurement arm."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction import cli, model_artifacts, qwen_service
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.count_qualification import (
    CountQualificationError,
    _translator_identity,
    vlm_route_identity,
)
from image_correction.gpu_preflight import _verify_vlm_qwen_gguf, verification_mode
from image_correction.language_fields import LanguageFieldsAuthorityError, verify_authority_entries
from image_correction.model_artifacts import (
    APPROVED_LLAMA_CPP_REVISION,
    APPROVED_QWEN38_27B_MODEL_ID,
    APPROVED_VLM_GGUF_IDENTITIES,
    QWEN4_LMF691_MODEL_ID,
    AcceleratorRuntime,
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactManifest,
    ArtifactPlatform,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadPolicy,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    approved_llama_cpp_manifest,
    approved_qwen_manifest,
    configured_qwen_manifest,
    verify_llama_cpp_runtime,
    verify_qwen_manifest,
)
from image_correction.paths import ProjectPaths
from image_correction.vast_host import (
    VastHostError,
    load_host_profile,
    registry_weight_bytes,
    render_vast_profile,
)
from image_correction.vast_remote import VastRemoteError, load_remote_profile, render_local_profile
from scripts import lmf691_negation as measure

ROOT = Path(__file__).resolve().parents[2]
ARM_PATH = Path("configs/evaluation/lmf691-negation-l40s-qwen4.example.yaml")
NATIVE_PLATFORM = ArtifactPlatform(
    RuntimeOperatingSystem.LINUX, RuntimeArchitecture.X86_64, AcceleratorRuntime.CUDA
)
INSTALLED_CONFIG = Path("configs/evaluation/prepared.local.yaml")
NATIVE_BYTES = b"synthetic llama-server"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def install_native(root: Path, source: ArtifactSource = ArtifactSource.GITHUB_SOURCE) -> Path:
    manifest = approved_llama_cpp_manifest(
        (
            ArtifactFile(
                ArtifactRole.RUNTIME_EXECUTABLE,
                "llama-server",
                digest(NATIVE_BYTES),
                len(NATIVE_BYTES),
            ),
        ),
        NATIVE_PLATFORM,
        source=source,
    )
    directory = root / manifest.destination
    directory.mkdir(parents=True)
    (directory / "llama-server").write_bytes(NATIVE_BYTES)
    marker = directory / ".artifact-manifest.json"
    marker.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    return marker


class SyntheticHub:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads
        self.requests: list[ArtifactDownloadRequest] = []

    def download(self, request: ArtifactDownloadRequest) -> Path:
        self.requests.append(request)
        target = request.destination_file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.payloads[request.artifact.filename])
        return target


class SyntheticChild:
    def __init__(self) -> None:
        self.exited = False

    def poll(self) -> int | None:
        return 0 if self.exited else None

    def terminate(self) -> None:
        self.exited = True

    def wait(self, *, timeout: float) -> int:
        assert timeout > 0 and self.exited
        return 0


class MutatingSizing:
    def __init__(self, shard: Path) -> None:
        self.shard = shard

    def admit(self) -> dict[int, int]:
        self.shard.write_bytes(b"wrong shard!")
        return {}

    def verify(self, _used: dict[int, int]) -> None:
        pytest.fail("bad launch reached readiness")


@pytest.fixture
def arm(tmp_path: Path) -> tuple[Path, measure.Profile]:
    profile = measure.load_profile(ROOT / ARM_PATH)
    host = load_host_profile(ROOT / "configs/vast/l40s-host.json")
    base = tmp_path / profile.base_profile
    base.parent.mkdir(parents=True)
    base.write_text(
        render_vast_profile((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"), host),
        encoding="utf-8",
    )
    for overlay in profile.overlays:
        target = tmp_path / overlay
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / overlay, target)
    return tmp_path, profile


@pytest.fixture
def bundle(
    arm: tuple[Path, measure.Profile], monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub]:
    root, arm_profile = arm
    identity = APPROVED_VLM_GGUF_IDENTITIES[QWEN4_LMF691_MODEL_ID]
    second_name = identity.additional_parts[0][0]
    first, second, projector = b"checkpoint 1", b"checkpoint 2", b"fake projector"
    synthetic = replace(
        identity,
        model_sha256=digest(first),
        model_size_bytes=len(first),
        additional_parts=((second_name, digest(second), len(second)),),
        projector_sha256=digest(projector),
        projector_size_bytes=len(projector),
    )
    monkeypatch.setitem(APPROVED_VLM_GGUF_IDENTITIES, QWEN4_LMF691_MODEL_ID, synthetic)
    raw = measure.merged_runtime(root, arm_profile)
    raw["vision"]["gguf_sha256"] = synthetic.model_sha256
    raw["vision"]["mmproj_sha256"] = synthetic.projector_sha256
    raw["vlm"]["providers"]["qwen-requirement-planner"]["artifact_hashes"] = (
        synthetic.artifact_hashes
    )
    (root / INSTALLED_CONFIG).write_text(yaml.safe_dump(raw), encoding="utf-8")
    hub = SyntheticHub(
        {
            synthetic.model_filename: first,
            second_name: second,
            synthetic.projector_filename: projector,
        }
    )
    manifest = approved_qwen_manifest(QWEN4_LMF691_MODEL_ID)
    bootstrap = ArtifactBootstrapper(
        ProjectPaths(root),
        hub,
        policy=DownloadPolicy(enabled=True),
        lock_timeout_seconds=1,
        stale_lock_seconds=10,
        lock_poll_seconds=0.1,
        max_extracted_bytes=128,
    )
    verified = bootstrap.ensure(manifest)
    assert verified.downloaded
    assert [request.artifact for request in hub.requests] == list(manifest.files)
    assert all(request.revision == identity.revision for request in hub.requests)
    install_native(root)
    return root, arm_profile, manifest, hub


def load(root: Path) -> Any:
    return load_runtime_settings(INSTALLED_CONFIG, root)


def test_composes_frozen_measurement_example(arm: tuple[Path, measure.Profile]) -> None:
    root, profile = arm
    frozen = measure.load_set(ROOT, profile, require_frozen=True)
    legacy = measure.load_profile(ROOT / "configs/evaluation/lmf691-negation-l40s.example.yaml")
    assert frozen.manifest_sha256 == legacy.manifest_sha256
    assert len(frozen.rows) * profile.calls_per_row == profile.max_calls == 222
    resolved = measure.resolve_settings(root, root, profile, row_count=len(frozen.rows))
    settings = resolved.settings
    assert settings.require_vision().required_quantization_bits == 3
    assert settings.generation_pipeline is None
    assert settings.correction is None and settings.count_verification is None
    assert settings.verification.attesting_providers == ()
    assert settings.require_vision().resources.gpu_vram_budget_bytes == {0: 45_000_000_000}
    assert not (root / profile.runtime_profile_path).exists()


def test_legacy_count_proof_readers_refuse_split_even_if_called_directly(
    arm: tuple[Path, measure.Profile],
) -> None:
    root, profile = arm
    settings = measure.resolve_settings(root, root, profile, row_count=74).settings
    with pytest.raises(CountQualificationError, match="cannot qualify count roles"):
        vlm_route_identity(settings)
    base = load_runtime_settings(profile.base_profile, root).settings
    with pytest.raises(CountQualificationError, match="cannot qualify count roles"):
        _translator_identity(
            settings.model_copy(update={"count_verification": base.count_verification})
        )


def test_split_measurement_refuses_missing_audit_backend(arm: tuple[Path, measure.Profile]) -> None:
    root, profile = arm
    settings = measure.resolve_settings(root, root, profile, row_count=74).settings
    bindings = settings.vlm_role_backends.model_copy(update={"audit": None})
    with pytest.raises(measure.Lmf691Error, match="local on-drain runtime"):
        measure.check_runtime(
            settings.model_copy(update={"vlm_role_backends": bindings}), profile, row_count=74
        )


def test_prepare_is_create_only_and_never_opens_the_model(
    arm: tuple[Path, measure.Profile], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, profile = arm
    shutil.copytree(ROOT / "tests/fixtures/lmf691", root / "tests/fixtures/lmf691")
    monkeypatch.setattr(measure, "check_code_origin", lambda _root: None)
    monkeypatch.setattr(
        qwen_service, "verify_qwen_measurement_artifacts", lambda *_args: pytest.fail("model read")
    )
    output = measure.prepare_split_runtime(root, root, profile, INSTALLED_CONFIG.as_posix())
    original = output.read_bytes()
    assert original == measure._runtime_payload(root, profile)
    assert not (root / profile.runtime_profile_path).exists()
    with pytest.raises(measure.Lmf691Error):
        measure.prepare_split_runtime(root, root, profile, INSTALLED_CONFIG.as_posix())
    assert output.read_bytes() == original
    with pytest.raises(measure.Lmf691Error):
        measure.prepare_split_runtime(root, root, profile, profile.runtime_profile_path)


def test_roles_preflight_and_launch_bind_full_set(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, profile, manifest, _ = bundle
    resolved = load(root)
    assert "shards, projector and launcher" in _verify_vlm_qwen_gguf(resolved, True)
    with (
        verification_mode("size_and_manifest"),
        pytest.raises(ConfigurationError, match="full artifact"),
    ):
        _verify_vlm_qwen_gguf(resolved, False)
    proof = qwen_service.verify_qwen_measurement_artifacts(resolved)
    report = measure.split_evidence(resolved, proof)
    assert report["manifest_sha256"] == manifest.sha256
    assert report["launcher"]["artifact_revision"] == APPROVED_LLAMA_CPP_REVISION
    assert report["launcher"]["ordered_files"][0]["measured_sha256"] == digest(NATIVE_BYTES)
    assert [row["filename"] for row in report["ordered_files"]] == [
        entry.filename for entry in manifest.files
    ]
    assert [row["measured_sha256"] for row in report["ordered_files"]] == [
        entry.sha256 for entry in manifest.files
    ]
    hashes = APPROVED_VLM_GGUF_IDENTITIES[profile.model_id].artifact_hashes
    for binding in report["roles"].values():
        assert binding["descriptor"]["artifact_hashes"] == hashes

    monkeypatch.setattr(qwen_service.platform, "system", lambda: "Linux")
    with pytest.raises(ValueError, match="split measurement artifacts"):
        qwen_service.managed_qwen_server_config(resolved)
    with pytest.raises(measure.Lmf691Error, match="verified local launch proof"):
        measure.compose_runtime(root, resolved, profile)
    (config,) = qwen_service.managed_qwen_server_configs(resolved, measurement_artifacts=proof)
    argv = config.command()
    assert Path(argv[argv.index("--model") + 1]) == proof.weights.files[0]
    assert Path(argv[argv.index("--mmproj") + 1]) == proof.weights.files[-1]
    assert str(proof.weights.files[1]) not in argv

    shutil.copytree(ROOT / "prompts", root / "prompts")
    incomplete = replace(proof, weights=replace(proof.weights, files=proof.weights.files[:1]))
    with pytest.raises(model_artifacts.ArtifactManifestError):
        measure.compose_runtime(root, resolved, profile, measurement_artifacts=incomplete)
    assert not (root / profile.gemini_call_ledger_path).exists()
    runtime = measure.compose_runtime(root, resolved, profile, measurement_artifacts=proof)
    try:
        assert runtime.second_reader is not None
    finally:
        asyncio.run(runtime.aclose())
    with pytest.raises(ValueError, match="unused isolated ledger"):
        measure.compose_runtime(root, resolved, profile, measurement_artifacts=proof)

    spawned = []

    def spawn(command: tuple[str, ...], **_kwargs: Any) -> Any:
        spawned.append(command)
        return SyntheticChild()

    monkeypatch.setattr(
        qwen_service.QwenServerSupervisor, "_require_available_port", lambda _: None
    )
    supervisor = qwen_service.QwenServerSupervisor(
        resolved.project_paths,
        config,
        process_factory=spawn,
        readiness_probe=lambda _url, alias, _timeout: alias == profile.model_id,
    )
    try:
        supervisor.start()
        assert spawned == [argv]
    finally:
        supervisor.stop()
    assert not supervisor.running

    # A normal factory was blocked above. This owned synthetic launch must also refuse an
    # incomplete witness before an effect, even if all files happen to be on disk.
    bad_config = replace(config, measurement_artifacts=incomplete)
    supervisor = qwen_service.QwenServerSupervisor(
        resolved.project_paths,
        bad_config,
        process_factory=lambda *_args, **_kwargs: pytest.fail("spawn"),
    )
    with pytest.raises(qwen_service.QwenServiceError, match="artifact verification failed"):
        supervisor.start()
    proof.weights.files[1].write_bytes(b"wrong shard!")
    supervisor = qwen_service.QwenServerSupervisor(
        resolved.project_paths,
        config,
        process_factory=lambda *_args, **_kwargs: pytest.fail("spawn"),
    )
    with pytest.raises(qwen_service.QwenServiceError, match="artifact verification failed"):
        supervisor.start()


@pytest.mark.parametrize(
    "damage",
    ["missing", "extra", "reordered", "duplicate", "schema_type", "size_type", "restored_mtime"],
)
def test_exact_bundle_rejects_damage(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub], damage: str
) -> None:
    root, _, manifest, _ = bundle
    paths = ProjectPaths(root)
    first = verify_qwen_manifest(paths, manifest, fresh=True)
    second = first.files[1]
    marker = first.directory / ".artifact-manifest.json"
    if damage == "missing":
        second.unlink()
    elif damage == "extra":
        (second.parent / "extra.gguf").write_bytes(b"extra")
    elif damage == "reordered":
        raw = manifest.as_dict()
        raw["files"] = list(reversed(raw["files"]))
        marker.write_text(json.dumps(raw), encoding="utf-8")
    elif damage == "duplicate":
        size = marker.read_text(encoding="utf-8")
        marker.write_text('{"revision":"ignored",' + size[1:], encoding="utf-8")
    elif damage in {"schema_type", "size_type"}:
        raw = manifest.as_dict()
        if damage == "schema_type":
            raw["schema_version"] = True
        else:
            raw["files"][1]["size_bytes"] = float(manifest.files[1].size_bytes)
        marker.write_text(json.dumps(raw), encoding="utf-8")
    else:
        original = second.stat()
        second.write_bytes(b"bad bytes 2!")
        os.utime(second, ns=(original.st_atime_ns, original.st_mtime_ns))
    with pytest.raises(ArtifactVerificationError):
        verify_qwen_manifest(paths, manifest, fresh=True)


def test_acquisition_does_not_replace_an_incompatible_split_marker(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
) -> None:
    root, _, manifest, hub = bundle
    root_marker = root / manifest.destination / ".artifact-manifest.json"
    reordered = manifest.as_dict()
    reordered["files"] = list(reversed(reordered["files"]))
    data = json.dumps(reordered).encode()
    root_marker.write_bytes(data)
    requests = len(hub.requests)
    bootstrap = ArtifactBootstrapper(ProjectPaths(root), hub, policy=DownloadPolicy(enabled=True))
    with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
        bootstrap.ensure(manifest)
    assert root_marker.read_bytes() == data and len(hub.requests) == requests


def settled_snapshot(paths: tuple[Path, ...]) -> None:
    # An old stable timestamp exercises reuse; Windows creation time is unchanged by a rewrite.
    old_ns = 1_600_000_000_000_000_000
    for path in paths:
        os.utime(path, ns=(old_ns, old_ns))


def rewrite_preserving_timestamp(path: Path) -> bytes:
    old = path.stat()
    damage = bytes(value ^ 1 for value in path.read_bytes())
    path.write_bytes(damage)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    return damage


@pytest.mark.parametrize("boundary", ["verify", "ensure", "adoption"])
def test_split_setup_refuses_settled_shard_with_restored_mtime(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    boundary: str,
) -> None:
    root, _, manifest, hub = bundle
    bootstrapper = ArtifactBootstrapper(ProjectPaths(root), hub)
    files = tuple(root / manifest.destination / item.filename for item in manifest.files)
    settled_snapshot(files)
    assert bootstrapper.ensure(manifest).files == files
    marker = root / manifest.destination / ".artifact-manifest.json"
    if boundary == "adoption":
        marker.unlink()
    damage = rewrite_preserving_timestamp(files[1])
    requests = len(hub.requests)
    if boundary == "verify":
        with pytest.raises(ArtifactVerificationError, match="sha256 mismatch"):
            bootstrapper.verify(manifest)
    else:
        with pytest.raises(ArtifactBootstrapError, match="download is disabled"):
            bootstrapper.ensure(manifest)
    assert files[1].read_bytes() == damage and len(hub.requests) == requests
    assert marker.exists() is (boundary != "adoption")


def test_exact_unmarked_split_bundle_can_be_adopted_offline(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
) -> None:
    root, _, manifest, hub = bundle
    marker = root / manifest.destination / ".artifact-manifest.json"
    marker.unlink()
    requests = len(hub.requests)
    bootstrapper = ArtifactBootstrapper(ProjectPaths(root), hub)
    assert not bootstrapper.ensure(manifest).downloaded
    assert bootstrapper.verify(manifest).manifest == manifest
    assert len(hub.requests) == requests


@pytest.mark.parametrize("arrival", ["damaged_shard", "incompatible_marker"])
def test_split_setup_refuses_existing_data_arriving_during_lock_wait(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
    arrival: str,
) -> None:
    root, _, manifest, hub = bundle
    destination = root / manifest.destination
    file_paths = tuple(destination / item.filename for item in manifest.files)
    settled_snapshot(file_paths)
    ArtifactBootstrapper(ProjectPaths(root), hub).verify(manifest)
    holding = destination.with_name("temporarily-held-synthetic-bundle")
    destination.rename(holding)
    marker = destination / ".artifact-manifest.json"
    lock_type = model_artifacts.InterProcessArtifactLock
    enter = lock_type.__enter__
    retained: dict[Path, bytes] = {}

    def acquired(
        lock: model_artifacts.InterProcessArtifactLock,
    ) -> model_artifacts.InterProcessArtifactLock:
        result = enter(lock)
        holding.rename(destination)
        if arrival == "damaged_shard":
            retained[file_paths[1]] = rewrite_preserving_timestamp(file_paths[1])
        else:
            marker.write_bytes(b'{"local":"incompatible"}')
            retained[marker] = marker.read_bytes()
        return result

    monkeypatch.setattr(lock_type, "__enter__", acquired)
    requests = len(hub.requests)
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        hub,
        policy=DownloadPolicy(enabled=True),
        lock_timeout_seconds=1,
        stale_lock_seconds=10,
        lock_poll_seconds=0.1,
        max_extracted_bytes=128,
    )
    with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
        bootstrapper.ensure(manifest)
    assert len(hub.requests) == requests and not holding.exists()
    for path, data in retained.items():
        assert path.read_bytes() == data


@pytest.mark.parametrize("arrival", ["lock", "promotion"])
def test_split_setup_refuses_late_destination_redirection(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
    arrival: str,
) -> None:
    root, _, manifest, hub = bundle
    destination = root / manifest.destination
    elsewhere = destination.with_name("other-owned-synthetic-bundle")
    destination.rename(elsewhere)
    marker_bytes = (elsewhere / ".artifact-manifest.json").read_bytes()
    lock_type = model_artifacts.InterProcessArtifactLock
    enter = lock_type.__enter__
    ensure_held = lock_type.ensure_held

    def redirect() -> None:
        if destination.exists():
            destination.rmdir()
        if sys.platform == "win32":
            subprocess.run(
                ("cmd.exe", "/d", "/c", "mklink", "/J", str(destination), str(elsewhere)),
                check=True,
                capture_output=True,
            )
        else:
            destination.symlink_to(elsewhere, target_is_directory=True)

    def during_lock(
        lock: model_artifacts.InterProcessArtifactLock,
    ) -> model_artifacts.InterProcessArtifactLock:
        result = enter(lock)
        redirect()
        return result

    def during_promotion(lock: model_artifacts.InterProcessArtifactLock) -> None:
        ensure_held(lock)
        redirect()

    if arrival == "lock":
        monkeypatch.setattr(lock_type, "__enter__", during_lock)
    else:
        destination.mkdir()
        monkeypatch.setattr(lock_type, "ensure_held", during_promotion)
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        hub,
        policy=DownloadPolicy(enabled=True),
        lock_timeout_seconds=1,
        stale_lock_seconds=10,
        lock_poll_seconds=0.1,
        max_extracted_bytes=128,
    )
    requests = len(hub.requests)
    try:
        with pytest.raises(ArtifactBootstrapError, match="destination changed"):
            bootstrapper.ensure(manifest)
        assert destination.is_junction() or destination.is_symlink()
        assert (elsewhere / ".artifact-manifest.json").read_bytes() == marker_bytes
        for item in manifest.files:
            assert (elsewhere / item.filename).read_bytes() == hub.payloads[item.filename]
        assert len(hub.requests) == requests + (
            len(manifest.files) if arrival == "promotion" else 0
        )
    finally:
        if destination.is_junction():
            destination.rmdir()
        elif destination.is_symlink():
            destination.unlink()


def test_tampering_between_admission_and_spawn_refuses_before_process(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, _, _ = bundle
    resolved = load(root)
    proof = qwen_service.verify_qwen_measurement_artifacts(resolved)
    monkeypatch.setattr(qwen_service.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        qwen_service.QwenServerSupervisor, "_require_available_port", lambda _: None
    )
    (config,) = qwen_service.managed_qwen_server_configs(resolved, measurement_artifacts=proof)
    supervisor = qwen_service.QwenServerSupervisor(
        resolved.project_paths,
        config,
        sizing=MutatingSizing(proof.weights.files[1]),
        process_factory=lambda *_args, **_kwargs: pytest.fail("tampered file reached spawn"),
    )
    with pytest.raises(qwen_service.QwenServiceError, match="artifact verification failed"):
        supervisor.start()
    assert not supervisor.running


@given(positions=st.permutations((0, 1, 2)))
def test_split_manifest_only_admits_exact_order(positions: list[int]) -> None:
    # No filesystem fixtures needed for permutation semantics: the marker comparison is an
    # ordered equality and the manifest digest covers that same sequence.
    manifest = approved_qwen_manifest(QWEN4_LMF691_MODEL_ID)
    alternate = replace(manifest, files=tuple(manifest.files[index] for index in positions))
    assert (alternate.sha256 == manifest.sha256) == (positions == [0, 1, 2])


@pytest.mark.parametrize(
    "mode",
    [
        ["--download"],
        ["--use-hf-token"],
        ["--build-jobs", "1"],
        ["--build-timeout-seconds", "5"],
        ["--cuda-architecture", "89"],
    ],
)
def test_verify_only_refuses_mixed_intent(mode: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cli, "load_runtime_settings", lambda *_args: pytest.fail("configuration loaded")
    )
    assert cli.main(["qwen-bootstrap", "--verify-only", *mode]) == 2


def test_cli_verify_only_source_runtime_works_without_build_flags_or_secrets(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, _, manifest, _ = bundle
    monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
    for effect in ("HuggingFaceHubDownloader", "LlamaSourceBuilder", "SecretLoader"):
        monkeypatch.setattr(cli, effect, lambda *_args, **_kwargs: pytest.fail("offline effect"))
    command = [
        "qwen-bootstrap",
        "--verify-only",
        "--project-root",
        str(root),
        "--config",
        str(INSTALLED_CONFIG),
    ]
    assert cli.main(command) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["runtime"]["mode"] == "source_build" and not output["runtime"]["acquired"]
    assert output["qwen"]["manifest_sha256"] == manifest.sha256
    (root / manifest.destination / manifest.files[1].filename).unlink()
    assert cli.main(command) == 2


def test_split_acquisition_refuses_missing_build_budget_before_download(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, _, _ = bundle
    monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
    monkeypatch.setattr(cli, "HuggingFaceHubDownloader", lambda: pytest.fail("unbudgeted download"))
    assert (
        cli.main(
            [
                "qwen-bootstrap",
                "--download",
                "--project-root",
                str(root),
                "--config",
                str(INSTALLED_CONFIG),
            ]
        )
        == 2
    )


def test_shared_27b_source_verify_uses_read_only_helpers(
    arm: tuple[Path, measure.Profile],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from types import SimpleNamespace

    root, profile = arm
    calls = []

    def runtime_proof(**kwargs: Any) -> Any:
        assert kwargs["distribution"] == "source_build"
        calls.append("runtime")
        return SimpleNamespace(manifest_sha256="a" * 64)

    def pair_proof(_paths: ProjectPaths, manifest: ArtifactManifest, *, fresh: bool) -> Any:
        assert manifest == approved_qwen_manifest(APPROVED_QWEN38_27B_MODEL_ID)
        assert fresh
        calls.append("pair")
        return SimpleNamespace(manifest_sha256=manifest.sha256, downloaded=False)

    monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
    monkeypatch.setattr(
        cli, "verify_llama_cpp_runtime", lambda _paths, **kwargs: runtime_proof(**kwargs)
    )
    monkeypatch.setattr(cli, "verify_qwen_manifest", pair_proof)
    for effect in ("ArtifactBootstrapper", "LlamaSourceBuilder", "SecretLoader"):
        monkeypatch.setattr(
            cli, effect, lambda *_args, **_kwargs: pytest.fail("verify-only effect")
        )
    assert (
        cli.main(
            [
                "qwen-bootstrap",
                "--verify-only",
                "--project-root",
                str(root),
                "--config",
                profile.base_profile,
            ]
        )
        == 0
    )
    assert calls == ["runtime", "pair"]
    assert json.loads(capsys.readouterr().out)["status"] == "ok"


def test_runtime_manifest_rejects_wrong_platform_and_pinned_binary(tmp_path: Path) -> None:
    marker = install_native(tmp_path)
    executable = marker.with_name("llama-server")
    paths = ProjectPaths(tmp_path)
    cpu = replace(NATIVE_PLATFORM, accelerator=AcceleratorRuntime.CPU)
    with pytest.raises(model_artifacts.ArtifactManifestError):
        verify_llama_cpp_runtime(
            paths,
            distribution="source_build",
            manifest_path=marker,
            executable_path=executable,
            target=cpu,
        )
    original_marker = marker.read_bytes()
    wrong_revision = json.loads(original_marker)
    wrong_revision["revision"] = "0" * 40
    marker.write_text(json.dumps(wrong_revision), encoding="utf-8")
    with pytest.raises(model_artifacts.ArtifactManifestError):
        verify_llama_cpp_runtime(
            paths,
            distribution="source_build",
            manifest_path=marker,
            executable_path=executable,
            target=NATIVE_PLATFORM,
        )
    marker.write_bytes(original_marker)
    executable.write_bytes(NATIVE_BYTES[::-1])
    with pytest.raises(ArtifactVerificationError):
        verify_llama_cpp_runtime(
            paths,
            distribution="source_build",
            manifest_path=marker,
            executable_path=executable,
            target=NATIVE_PLATFORM,
        )


@pytest.mark.parametrize("bad_size", [None, 0, -1, False, 2.0, "missing"])
def test_native_source_runtime_requires_positive_integer_size(
    tmp_path: Path, bad_size: object
) -> None:
    marker = install_native(tmp_path)
    raw = json.loads(marker.read_bytes())
    if bad_size == "missing":
        del raw["files"][0]["size_bytes"]
    else:
        raw["files"][0]["size_bytes"] = bad_size
    marker.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(model_artifacts.ArtifactManifestError):
        verify_llama_cpp_runtime(
            ProjectPaths(tmp_path),
            distribution="source_build",
            manifest_path=marker,
            executable_path=marker.with_name("llama-server"),
            target=NATIVE_PLATFORM,
        )


def test_native_source_runtime_setup_refuses_missing_size_and_restored_mtime(
    tmp_path: Path,
) -> None:
    marker = install_native(tmp_path)
    executable = marker.with_name("llama-server")
    paths = ProjectPaths(tmp_path)
    manifest = model_artifacts._load_artifact_manifest(paths, marker, approved_directory="models")
    bootstrapper = ArtifactBootstrapper(
        paths, model_artifacts.OfflineArtifactDownloader(), target_platform=NATIVE_PLATFORM
    )
    missing_size = replace(manifest, files=(replace(manifest.files[0], size_bytes=None),))
    marker.write_text(json.dumps(missing_size.as_dict()), encoding="utf-8")
    with pytest.raises(model_artifacts.ArtifactManifestError, match="requires a byte length"):
        bootstrapper.ensure(missing_size)
    marker.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")
    settled_snapshot((executable,))
    assert bootstrapper.ensure(manifest).files == (executable,)
    rewrite_preserving_timestamp(executable)
    with pytest.raises(ArtifactVerificationError, match="sha256 mismatch"):
        bootstrapper.verify(manifest)


def test_native_release_archive_path_also_verifies_without_acquisition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = install_native(tmp_path, source=ArtifactSource.GITHUB_RELEASE)
    config = tmp_path / "configs" / "release.json"
    config.parent.mkdir()
    shutil.copyfile(marker, config)
    manifest = model_artifacts.load_artifact_manifest(ProjectPaths(tmp_path), config)
    monkeypatch.setitem(
        model_artifacts.APPROVED_LLAMA_CPP_RELEASE_MANIFEST_SHA256,
        ("linux", "x86_64", "cuda"),
        manifest.sha256,
    )
    verified = verify_llama_cpp_runtime(
        ProjectPaths(tmp_path),
        distribution="release_archive",
        manifest_path=config,
        executable_path=marker.with_name("llama-server"),
        target=NATIVE_PLATFORM,
    )
    assert verified.manifest == manifest and not verified.downloaded


def test_relocated_bundle_and_wrong_entrypoint(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    manifest = approved_qwen_manifest(QWEN4_LMF691_MODEL_ID)
    root = Path("models") / "my-models" / "comparison"
    fields = {
        "model_id": QWEN4_LMF691_MODEL_ID,
        "projector_path": root / manifest.files[-1].filename,
        "marker_path": root / ".artifact-manifest.json",
    }
    relocated = configured_qwen_manifest(
        paths, model_path=root / manifest.files[0].filename, **fields
    )
    assert relocated.destination == root.as_posix()
    assert relocated.files == manifest.files
    with pytest.raises(model_artifacts.ArtifactManifestError):
        configured_qwen_manifest(paths, model_path=root / manifest.files[1].filename, **fields)


def test_split_root_directory_redirect_is_refused(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
) -> None:
    root, _, manifest, _ = bundle
    alias = root / "models" / "redirected"
    target = root / manifest.destination
    if sys.platform == "win32":
        subprocess.run(
            ("cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(target)),
            check=True,
            capture_output=True,
        )
    else:
        alias.symlink_to(target, target_is_directory=True)
    try:
        with pytest.raises(model_artifacts.ArtifactManifestError, match="must not redirect"):
            configured_qwen_manifest(
                ProjectPaths(root),
                model_id=QWEN4_LMF691_MODEL_ID,
                model_path=alias / manifest.files[0].filename,
                projector_path=alias / manifest.files[-1].filename,
                marker_path=alias / ".artifact-manifest.json",
            )
    finally:
        if sys.platform == "win32":
            alias.rmdir()
        else:
            alias.unlink()


def test_split_profile_operational_overrides_reach_sizing_and_argv(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, _, _ = bundle
    config_path = root / INSTALLED_CONFIG
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    vision = raw["vision"]
    vision.update(
        context_size=32_768, server_parallel_slots=3, server_gpu_layers=42, mmproj_offload=False
    )
    vision["endpoints"][0]["url"] = "http://127.0.0.1:18080/v1"
    vision["resources"].update(
        gpu_vram_budget_bytes={0: 44_000_000_000}, ram_budget_bytes=32_000_000_000, cpu_threads=3
    )
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    resolved = load(root)
    proof = qwen_service.verify_qwen_measurement_artifacts(resolved)
    monkeypatch.setattr(qwen_service.platform, "system", lambda: "Linux")
    (config,) = qwen_service.managed_qwen_server_configs(resolved, measurement_artifacts=proof)
    command = config.command()
    for flag, value in (
        ("--ctx-size", "32768"),
        ("--parallel", "3"),
        ("--n-gpu-layers", "42"),
        ("--port", "18080"),
        ("--threads", "3"),
    ):
        assert command[command.index(flag) + 1] == value
    assert "--no-mmproj-offload" in command
    sizing = qwen_service.qwen_replica_sizing(
        resolved.settings.require_vision(),
        (0,),
        lambda *_args, **_kwargs: pytest.fail("live inventory"),
    )
    assert (
        sizing.vram_budget_bytes == {0: 44_000_000_000}
        and sizing.ram_budget_bytes == 32_000_000_000
    )
    del vision["resources"]["gpu_vram_budget_bytes"]
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load(root)


def test_diagnostic_pass_cannot_be_authority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = measure.load_profile(ROOT / ARM_PATH)
    frozen = measure.load_set(ROOT, profile, require_frozen=True)
    monkeypatch.setattr(measure, "verdict", lambda *_args, **_kwargs: (True, False))
    identity = APPROVED_VLM_GGUF_IDENTITIES[profile.model_id]
    legacy_artifacts = {
        "gguf_sha256": identity.model_sha256,
        "gguf_sha256_pinned": identity.model_sha256,
        "mmproj_sha256": identity.projector_sha256,
        "mmproj_sha256_pinned": identity.projector_sha256,
    }
    report = measure.build_report(
        profile=profile,
        frozen_set=frozen,
        rows=(),
        runs={},
        artifacts=legacy_artifacts,
        smoke=False,
        stopped=None,
        run_id="synthetic",
    )
    assert report["report_only"] and not report["passed"] and report["diagnostic_thresholds_met"]
    forged = json.dumps({**report, "report_only": False, "passed": True}).encode()
    report_path = tmp_path / "runs" / "forged.json"
    report_path.parent.mkdir()
    report_path.write_bytes(forged)
    with pytest.raises(LanguageFieldsAuthorityError, match="cannot grant"):
        verify_authority_entries(
            [("local", profile.model_id, "runs/forged.json", digest(forged))],
            ProjectPaths(tmp_path),
            local_artifacts=(identity.model_sha256, identity.projector_sha256),
            gemini_client_pin=None,
        )


@pytest.mark.parametrize("model", [QWEN4_LMF691_MODEL_ID, APPROVED_QWEN38_27B_MODEL_ID])
def test_split_reader_must_return_the_measured_model(
    model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from image_correction import auto_reference_negation_judge, generation_planning

    profile = measure.load_profile(ROOT / ARM_PATH)
    row = measure.load_set(ROOT, profile, require_frozen=True).rows[0]
    ledger = SimpleNamespace(planner_attempts=[object()])

    async def synthetic_planner(*_args: Any, **_kwargs: Any) -> Any:
        return ledger

    judged = SimpleNamespace(
        failure=None, model=model, verdicts={"synthetic": "affirmed"}, replies=[], calls=1
    )
    monkeypatch.setattr(generation_planning, "plan_generation_prompt", synthetic_planner)
    monkeypatch.setattr(measure, "ledger_detail", lambda _: {})
    monkeypatch.setattr(
        auto_reference_negation_judge, "reviewed_second_reader_questions", lambda _: [object()]
    )
    monkeypatch.setattr(
        auto_reference_negation_judge, "run_negation_judgement", lambda *_args, **_kwargs: judged
    )
    runtime = SimpleNamespace(planner=object(), second_reader=object())
    received = asyncio.run(measure.live_executor(runtime, profile)(row))
    assert received.detail["reader"]["model"] == model
    if model == profile.model_id:
        assert received.complete and received.verdicts == judged.verdicts
    else:
        assert not received.complete and received.verdicts is None
        assert (
            received.reader_status == "failed"
            and received.detail["reader"]["failure"] == "reader_model_mismatch"
        )


@pytest.mark.parametrize("bad", ["bits", "descriptor", "attester", "attachment"])
def test_composition_refuses_split_drift(arm: tuple[Path, measure.Profile], bad: str) -> None:
    root, profile = arm
    raw = measure.merged_runtime(root, profile)
    if bad == "bits":
        raw["vision"]["required_quantization_bits"] = 2
    elif bad == "descriptor":
        del raw["vlm"]["providers"]["qwen-requirement-planner"]["artifact_hashes"]["checkpoint_2"]
    elif bad == "attester":
        raw["verification"]["attesting_providers"] = ["local"]
    else:
        raw["vision"]["deployment_mode"] = "external"
    (root / INSTALLED_CONFIG).write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load(root)


def test_27b_artifact_schema_keeps_legacy_two_hashes() -> None:
    approved = APPROVED_VLM_GGUF_IDENTITIES[APPROVED_QWEN38_27B_MODEL_ID]
    manifest = approved_qwen_manifest(APPROVED_QWEN38_27B_MODEL_ID)
    assert [file.filename for file in manifest.files] == [
        approved.model_filename,
        approved.projector_filename,
    ]
    assert approved.artifact_hashes == {
        "checkpoint": approved.model_sha256,
        "projector": approved.projector_sha256,
    }


def test_qwen4_registry_manifest_contains_both_exact_shards_and_projector() -> None:
    manifest = approved_qwen_manifest(QWEN4_LMF691_MODEL_ID)
    assert [entry.role for entry in manifest.files] == [
        ArtifactRole.MODEL,
        ArtifactRole.MODEL,
        ArtifactRole.PROJECTOR,
    ]
    assert [entry.size_bytes for entry in manifest.files] == [
        17_214_963_808,
        11_520_258_240,
        899_283_200,
    ]
    assert [entry.sha256 for entry in manifest.files] == [
        "baf836c679dd4613b4a91948a70e9aa7ca7ce4f5195083f9e46b60b6c0cd9f30",
        "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4",
        "3805de49141d2695d7d399ec67766b9f9d9b5f7b00050c1f3e78b3793be77ac6",
    ]


def test_measurement_report_detects_tampering_after_a_synthetic_row(
    bundle: tuple[Path, measure.Profile, ArtifactManifest, SyntheticHub],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, profile, manifest, _ = bundle
    resolved = load(root)
    shutil.copytree(ROOT / "tests/fixtures/lmf691", root / "tests/fixtures/lmf691")
    shutil.copytree(ROOT / "prompts", root / "prompts")
    monkeypatch.setattr(measure, "check_code_origin", lambda _: None)
    monkeypatch.setattr(measure, "resolve_settings", lambda *_args, **_kwargs: resolved)
    monkeypatch.setattr(qwen_service.platform, "system", lambda: "Linux")
    measure.check_runtime(resolved.settings, profile, row_count=74)

    async def synthetic_row(row: measure.Row) -> measure.RowRun:
        (root / manifest.destination / manifest.files[1].filename).write_bytes(b"wrong shard!")
        return measure.RowRun(row.id, None, None, "error", "not_run", 0, 0, {})

    monkeypatch.setattr(measure, "live_executor", lambda _runtime, _profile: synthetic_row)
    report_path = asyncio.run(measure.live_run(root, root, profile, smoke_rows=1))
    report = json.loads(report_path.read_bytes())
    assert report["report_only"] and not report["passed"] and not report["complete"]
    assert report["artifacts"]["final_verification"] == "failed"


def test_normal_vast_profile_and_estimator_refuse_split_arm() -> None:
    host = load_host_profile(ROOT / "configs/vast/l40s-host.json")
    with pytest.raises(VastHostError, match="split VLM measurements"):
        registry_weight_bytes(QWEN4_LMF691_MODEL_ID)
    with pytest.raises(VastHostError, match="split VLM measurements"):
        render_vast_profile(
            (ROOT / "configs/dev.yaml").read_text(encoding="utf-8"),
            host,
            model_id=QWEN4_LMF691_MODEL_ID,
        )


def test_legacy_remote_profile_refuses_local_split_measurement() -> None:
    remote = load_remote_profile(ROOT, "configs/vast/l40s-remote.json")
    services = dict(remote.services)
    services["vlm"] = replace(services["vlm"], model=QWEN4_LMF691_MODEL_ID)
    remote = replace(remote, services=services)
    with pytest.raises(VastRemoteError, match="cannot use the remote service profile"):
        render_local_profile(
            remote,
            (ROOT / remote.local_profile.base_config).read_text(encoding="utf-8"),
            (ROOT / remote.local_profile.vision_config).read_text(encoding="utf-8"),
        )
