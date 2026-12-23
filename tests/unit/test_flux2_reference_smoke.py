"""Bounded CPU validation of the opt-in FLUX ordered-reference probe."""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

import image_correction.flux2_reference_smoke as probe
from image_correction.flux2_editor import Flux2BackendConfig
from image_correction.flux2_reference_smoke import (
    FluxReferenceProbeError,
    _child,
    _input_image,
    _read_image,
    _reap_child,
    _run_case,
    _validate_prompt_seed,
    run_probe,
)
from image_correction.qwen_smoke import MissedSamples
from tests.config_factories import make_flux2_backend_config
from tests.support.module_view import ModuleView
from tests.support.qualification import TEST_QUALIFICATION


def _png(size: tuple[int, int] = (64, 64), mode: str = "RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, 32).save(buffer, format="PNG")
    return buffer.getvalue()


def test_probe_accepts_bounded_project_local_rgb_png(project_tmp: Path) -> None:
    image = project_tmp / "runs" / "case" / "source.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(_png())

    entry = _input_image(project_tmp, image, max_bytes=10_000, max_pixels=4_096)

    assert entry["width"] == 64
    assert entry["height"] == 64
    assert entry["bytes"] == image.stat().st_size
    assert len(entry["sha256"]) == 64


@pytest.mark.parametrize(
    ("payload", "max_bytes", "max_pixels"),
    [
        (_png(mode="L"), 10_000, 4_096),
        (_png(), 1, 4_096),
        (_png(size=(64, 80)), 10_000, 4_096),
        (_png(size=(48, 64)), 10_000, 4_096),
    ],
)
def test_probe_rejects_invalid_or_overbudget_image(
    project_tmp: Path, payload: bytes, max_bytes: int, max_pixels: int
) -> None:
    image = project_tmp / "runs" / "case" / "source.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(payload)

    with pytest.raises((FluxReferenceProbeError, ValueError)):
        _input_image(project_tmp, image, max_bytes=max_bytes, max_pixels=max_pixels)


def test_probe_rejects_input_outside_runs(project_tmp: Path) -> None:
    image = project_tmp / "source.png"
    image.write_bytes(_png())

    with pytest.raises(ValueError):
        _input_image(project_tmp, image, max_bytes=10_000, max_pixels=4_096)


def test_failed_atomic_spawn_closes_empty_job() -> None:
    class EmptyJob:
        closed = False

        def close(self) -> None:
            self.closed = True

    job = EmptyJob()
    _reap_child(
        None,
        job,  # type: ignore[arg-type]
        process=SimpleNamespace(shutdown_seconds=2.0, kill_seconds=2.0),
    )
    assert job.closed


def test_linux_live_probe_fails_before_config_or_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("image_correction.flux2_reference_smoke.sys.platform", "linux")

    with pytest.raises(FluxReferenceProbeError, match="Linux GPU child ownership"):
        run_probe(argparse.Namespace())


def test_probe_prompt_and_seed_use_configured_limit() -> None:
    _validate_prompt_seed("neutral scene", 240913, max_prompt_characters=20)

    for prompt, seed, limit in (
        ("", 1, 20),
        ("oversized prompt", 1, 8),
        ("neutral scene", True, 20),
        ("neutral scene", -1, 20),
        ("neutral scene", 1 << 63, 20),
    ):
        with pytest.raises(FluxReferenceProbeError):
            _validate_prompt_seed(prompt, seed, max_prompt_characters=limit)


def test_probe_cli_rejects_incomplete_child_before_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["flux2-reference-smoke", "--child"])

    assert probe.main() == 2


def test_probe_child_rechecks_hash_and_geometry(project_tmp: Path) -> None:
    image = project_tmp / "runs" / "case" / "source.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(_png())
    entry = _input_image(project_tmp, image, max_bytes=10_000, max_pixels=4_096)

    assert _read_image(project_tmp, entry).size == (64, 64)
    with pytest.raises(FluxReferenceProbeError, match="digest changed"):
        _read_image(project_tmp, {**entry, "sha256": "0" * 64})
    with pytest.raises(FluxReferenceProbeError, match="geometry changed"):
        _read_image(project_tmp, {**entry, "width": 80})
    with pytest.raises(FluxReferenceProbeError, match="input changed"):
        _read_image(project_tmp, {**entry, "bytes": 1})


def _child_launch(project_tmp: Path) -> tuple[Path, Path]:
    root = project_tmp
    (root / ".venv").mkdir()
    components = root / "models" / "flux" / "components"
    transformer = root / "models" / "flux" / "transformer.gguf"
    encoder = root / "models" / "flux" / "encoder.gguf"
    components.mkdir(parents=True)
    transformer.write_bytes(b"test-owned transformer")
    encoder.write_bytes(b"test-owned encoder")
    backend = make_flux2_backend_config(
        allow_tf32=False,
        prompt_max_tokens=512,
        project_root=root,
        component_snapshot_path=components,
        transformer_gguf_path=transformer,
        text_encoder_gguf_path=encoder,
        device="cuda",
        dtype="bfloat16",
        gpu_id=0,
        source_min_side=64,
        source_max_side=512,
        source_max_pixels=512 * 512,
        source_size_multiple=16,
        inference_steps=4,
        guidance_scale=8.0,
        strength=0.8,
        max_output_bytes=10_000,
        enable_vae_tiling=True,
        enable_vae_slicing=True,
        prefetch=False,
        cache_to_ram=False,
        vram_budget_bytes=5 << 28,
        vram_reserve_bytes=1 << 28,
        ram_budget_bytes=4 << 30,
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
        reference_hard_limit=2,
        reference_soft_limit=1,
        reference_overflow_mode="warning",
        max_total_reference_pixels=8_192,
    )
    output = root / "runs" / "trial"
    output.mkdir(parents=True)
    entries: dict[str, dict[str, Any]] = {}
    for name, color in (("source", (1, 2, 3)), ("a", (4, 5, 6)), ("b", (7, 8, 9))):
        image_path = output / f"{name}.png"
        image = Image.new("RGB", (64, 64), color)
        image.save(image_path)
        entries[name] = _input_image(root, image_path, max_bytes=10_000, max_pixels=4_096)
    raw_backend = asdict(backend)
    raw_backend = {
        key: str(value) if isinstance(value, Path) else value for key, value in raw_backend.items()
    }
    launch = output / "launch-a_b.json"
    launch.write_text(
        json.dumps(
            {
                "root": str(root),
                "output": str(output),
                "backend": raw_backend,
                "source": entries["source"],
                "references": {"a": entries["a"], "b": entries["b"]},
                "case": "a_b",
                "reference_order": ["a", "b"],
                "prompt": "Use both test references",
                "seed": 8,
            }
        ),
        encoding="utf-8",
    )
    return launch, output


def test_probe_child_writes_raw_two_reference_candidate_and_unloads(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch, output = _child_launch(project_tmp)
    monkeypatch.setattr(probe.sys, "platform", "win32")
    monkeypatch.setattr(probe.sys, "prefix", str(project_tmp / ".venv"))
    monkeypatch.setattr(probe.sys, "base_prefix", str(project_tmp / "base"))
    seen: list[tuple[int, int]] = []

    class FakeBackend:
        def __init__(self, config: Flux2BackendConfig) -> None:
            assert config.reference_evaluation_enabled

        def infer_raw_batch(self, items: tuple[Any, ...]) -> tuple[Image.Image, ...]:
            seen.append((len(items), len(items[0].references)))
            return (Image.new("RGB", (64, 64), (10, 20, 30)),)

        def unload(self) -> None:
            seen.append((0, 0))

    monkeypatch.setattr(probe, "Flux2KleinNativeMaskBackend", FakeBackend)

    assert _child(launch, parent_pid=123) == 0
    report = json.loads((output / "child-a_b.json").read_text(encoding="utf-8"))
    assert report["reference_order"] == ["a", "b"]
    assert report["raw_output_sha256"] == probe._digest((output / "candidate-a_b.png").read_bytes())
    assert seen == [(1, 2), (0, 0)]


@pytest.mark.parametrize("failure", ["tampered_reference", "invalid_case", "backend_failure"])
def test_probe_child_fails_closed_and_unloads_when_needed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    launch, output = _child_launch(project_tmp)
    payload = json.loads(launch.read_text(encoding="utf-8"))
    if failure == "tampered_reference":
        payload["references"]["b"]["sha256"] = "0" * 64
    elif failure == "invalid_case":
        payload["reference_order"] = ["b", "a"]
    launch.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(probe.sys, "platform", "win32")
    monkeypatch.setattr(probe.sys, "prefix", str(project_tmp / ".venv"))
    monkeypatch.setattr(probe.sys, "base_prefix", str(project_tmp / "base"))
    unloaded: list[bool] = []

    class FakeBackend:
        def __init__(self, _config: Flux2BackendConfig) -> None:
            pass

        def infer_raw_batch(self, _items: tuple[Any, ...]) -> tuple[Image.Image, ...]:
            raise RuntimeError("test-owned inference failure")

        def unload(self) -> None:
            unloaded.append(True)

    monkeypatch.setattr(probe, "Flux2KleinNativeMaskBackend", FakeBackend)

    assert _child(launch, parent_pid=123) == 1
    report = json.loads((output / "child-a_b-failure.json").read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["exception_message_recorded"] is False
    assert unloaded == ([True] if failure == "backend_failure" else [])


def test_probe_parent_case_measures_and_reaps_fake_owned_child(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = project_tmp / "runs" / "trial"
    output.mkdir(parents=True)
    candidate = _png()
    jobs: list[Any] = []

    class FakeJob:
        closed = False
        spawned = False

        def __init__(self) -> None:
            jobs.append(self)

        def spawn_project_python(self, **kwargs: Any) -> FakeOwned:
            assert kwargs["cleanup_timeout_seconds"] == 2
            assert kwargs["stdin"] == subprocess.DEVNULL
            assert kwargs["stdout"] == subprocess.DEVNULL
            self.spawned = True
            (output / "candidate-a.png").write_bytes(candidate)
            (output / "child-a.json").write_text(
                json.dumps({"raw_output_sha256": probe._digest(candidate)}), encoding="utf-8"
            )
            return FakeOwned()

        def process_ids(self) -> tuple[int, ...]:
            return (123,)

        def terminate(self) -> None:
            raise AssertionError("completed child should not be terminated")

        def close(self) -> None:
            self.closed = True

    class FakeOwned:
        pid = 123
        polls = 0
        closed = False

        def poll(self) -> int | None:
            self.polls += 1
            return None if self.polls == 1 else 0

        def wait(self, **_kwargs: Any) -> int:
            return 0

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(probe.sys, "platform", "win32")
    monkeypatch.setattr(probe.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(probe, "WindowsJob", FakeJob)
    monkeypatch.setattr(
        probe.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unsafe Popen")),
    )
    monkeypatch.setattr(probe, "project_editor_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(probe, "project_editor_environment", lambda _process: {})
    monkeypatch.setattr(probe, "_process_tree_rss_bytes", lambda _pids: 100)
    monkeypatch.setattr(probe, "_gpu_sample", lambda _backend: SimpleNamespace(memory_used_mib=2))
    monkeypatch.setattr(probe, "time", ModuleView(probe.time, sleep=lambda _seconds: None))

    result = _run_case(
        project_tmp,
        output,
        "a",
        {"test": True},
        SimpleNamespace(request_timeout_seconds=10, shutdown_seconds=1, kill_seconds=1),
        SimpleNamespace(  # type: ignore[arg-type]
            ram_budget_bytes=1 << 30, vram_budget_bytes=1 << 30, vram_reserve_bytes=0
        ),
        SimpleNamespace(memory_used_mib=0),
        MissedSamples(0),
    )

    assert result["process_reaped"] is True
    assert result["peak_process_tree_rss_bytes"] == 100
    assert jobs[0].spawned and jobs[0].closed


def test_probe_parent_closes_job_when_atomic_spawn_fails(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = project_tmp / "runs" / "trial"
    output.mkdir(parents=True)
    jobs: list[Any] = []

    class RejectingJob:
        closed = False

        def __init__(self) -> None:
            jobs.append(self)

        def spawn_project_python(self, **kwargs: Any) -> None:
            assert kwargs["cleanup_timeout_seconds"] == 2
            raise RuntimeError("test-owned atomic spawn failure")

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(probe.sys, "platform", "win32")
    monkeypatch.setattr(probe.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(probe, "WindowsJob", RejectingJob)
    monkeypatch.setattr(
        probe.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unsafe Popen")),
    )
    monkeypatch.setattr(probe, "project_editor_python", lambda _root: Path(sys.executable))
    monkeypatch.setattr(probe, "project_editor_environment", lambda _process: {})

    with pytest.raises(RuntimeError, match="atomic spawn failure"):
        _run_case(
            project_tmp,
            output,
            "a",
            {"test": True},
            SimpleNamespace(request_timeout_seconds=1, shutdown_seconds=1, kill_seconds=1),
            SimpleNamespace(  # type: ignore[arg-type]
                ram_budget_bytes=1 << 30, vram_budget_bytes=1 << 30, vram_reserve_bytes=0
            ),
            SimpleNamespace(memory_used_mib=0),
            MissedSamples(0),
        )

    assert jobs[0].closed


@dataclass(frozen=True)
class _ProbeBackendSettings:
    project_root: Path
    reference_evaluation_enabled: bool = False
    reference_size_policy: str | None = None
    reference_hard_limit: int = 0
    reference_soft_limit: int = 0
    reference_overflow_mode: str = "strict"
    max_total_reference_pixels: int = 1
    max_prompt_characters: int = 1_024


@dataclass(frozen=True)
class _ProbeResolved:
    project_paths: Any
    settings: Any


class _Copyable:
    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)

    def model_copy(self, *, update: dict[str, Any]) -> _Copyable:
        return _Copyable(**(self.__dict__ | update))


class _EditorSettings(_Copyable):
    def local_for_route(self, _route_id: str) -> Any:
        return self.selected_local


def _probe_setup(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, *, input_variant: str = "normal"
) -> tuple[argparse.Namespace, Any]:
    root = project_tmp
    (root / ".venv").mkdir()
    configs = root / "configs"
    configs.mkdir()
    (configs / "probe.yaml").write_text("test-owned profile", encoding="utf-8")
    inputs = root / "runs" / "inputs"
    inputs.mkdir(parents=True)
    paths: dict[str, Path] = {}
    for name, color in (("source", (1, 2, 3)), ("a", (4, 5, 6)), ("b", (7, 8, 9))):
        image_path = inputs / f"{name}.png"
        Image.new("RGB", (64, 64), color).save(image_path)
        paths[name] = image_path
    if input_variant == "duplicate":
        paths["b"] = paths["a"]
    local = _Copyable(
        backend="flux2_klein_native_mask",
        deployment_mode="managed_local",
        device="cuda",
        reference_evaluation_enabled=True,
        reference_size_policy="one_size",
        reference_hard_limit=2,
        reference_soft_limit=1,
        reference_overflow_mode="warning",
        gpu_count=1,
        max_gpu_workers=1,
        gpu_ids=(0,),
        model_snapshot_path="models/components",
        transformer_gguf_path="models/transformer.gguf",
        text_encoder_gguf_path="models/encoder.gguf",
        max_image_pixels=4_096,
        max_image_bytes=10_000,
        max_total_reference_pixels=8_192,
        max_request_body_bytes=30_000,
        model_package_id="test-flux-package",
        artifact_revision="test-revision",
        weellm_revision="test-runtime",
    )
    route = _Copyable(
        reference_evaluation_enabled=True,
        production_eligible=False,
        evaluation_only=True,
    )
    editor = _EditorSettings(selected_local=local, local=None, services={"flux2": route})
    resolved = _ProbeResolved(
        project_paths=_Copyable(root=root),
        settings=_Copyable(editor=editor, qualification=TEST_QUALIFICATION),
    )
    monkeypatch.setattr(probe.sys, "platform", "win32")
    monkeypatch.setattr(probe.sys, "prefix", str(root / ".venv"))
    monkeypatch.setattr(probe.sys, "base_prefix", str(root / "base"))
    monkeypatch.setattr(probe, "load_runtime_settings", lambda _config, _root: resolved)
    monkeypatch.setattr(
        probe,
        "editor_resource_envelope_from_settings",
        lambda _resolved: SimpleNamespace(
            effective_device_vram_bytes=4 * (1 << 30),
            per_worker_host_ram_bytes=8 * (1 << 30),
        ),
    )
    monkeypatch.setattr(probe, "verify_flux2_artifact_bundle", lambda *_args, **_kw: object())
    monkeypatch.setattr(
        probe,
        "_backend_config",
        lambda *_args, **_kw: _ProbeBackendSettings(project_root=root),
    )
    monkeypatch.setattr(
        probe,
        "_process_config",
        lambda *_args: SimpleNamespace(shutdown_seconds=1, kill_seconds=1),
    )
    monkeypatch.setattr(
        probe,
        "_gpu_sample",
        lambda _backend: _Copyable(
            memory_used_mib=0, model_dump=lambda **_kw: {"memory_used_mib": 0}
        ),
    )
    monkeypatch.setattr(probe, "_resources_returned", lambda _before, _after, **_kw: True)
    args = argparse.Namespace(
        confirm_live=True,
        project_root=root,
        config=Path("configs/probe.yaml"),
        route_id="flux2",
        source=paths["source"],
        reference_a=paths["a"],
        reference_b=paths["b"],
        output_dir=Path("runs/probe-output"),
        prompt="Use supplied references without invented details.",
        seed=19,
    )
    return args, local


def test_probe_parent_reports_cpu_contract_ablation_without_gpu(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args, _local = _probe_setup(project_tmp, monkeypatch)
    calls: list[str] = []

    def fake_case(
        _root: Path,
        output: Path,
        case: str,
        launch: dict[str, Any],
        _process: Any,
        _backend: Any,
        _baseline: Any,
        misses: MissedSamples,
    ) -> dict[str, Any]:
        assert misses.total == 0
        calls.append(case)
        assert launch["reference_order"] == dict(probe._CASES)[case]
        Image.new("RGB", (64, 64), (len(calls) * 30, 0, 0)).save(output / f"candidate-{case}.png")
        return {
            "case": case,
            "peak_gpu_used_mib": 0,
            "peak_process_tree_rss_bytes": 100,
            "process_reaped": True,
        }

    monkeypatch.setattr(probe, "_run_case", fake_case)

    report = run_probe(args)

    assert calls == ["a", "b", "a_b"]
    assert report["extra_reference_counts"] == (1, 2)
    assert report["all_children_reaped"] and report["resource_returned"]
    assert report["ablation_mae"]["a_vs_b"] > 0
    assert report["production_capability_minted"] is False
    assert (project_tmp / "runs" / "probe-output" / "flux2-multiref-live.json").is_file()


@pytest.mark.parametrize(
    ("variant", "error_text"),
    [
        ("duplicate", "distinct images"),
        ("tiny_pixels", "pixel budget"),
        ("tiny_body", "body limit"),
        ("normal_route", "one-GPU evaluation FLUX"),
        ("production_route", "one-GPU evaluation FLUX"),
        ("unconfirmed", "requires --confirm-live"),
    ],
)
def test_probe_parent_rejects_invalid_reference_or_route_before_gpu(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
    error_text: str,
) -> None:
    args, local = _probe_setup(
        project_tmp, monkeypatch, input_variant="duplicate" if variant == "duplicate" else "normal"
    )
    if variant == "tiny_pixels":
        local.max_total_reference_pixels = 4_095
    elif variant == "tiny_body":
        local.max_request_body_bytes = 1
    elif variant == "normal_route":
        local.reference_evaluation_enabled = False
    elif variant == "production_route":
        route = probe.load_runtime_settings(
            args.config, args.project_root
        ).settings.editor.services["flux2"]
        route.production_eligible = True
        route.evaluation_only = False
    elif variant == "unconfirmed":
        args.confirm_live = False
    monkeypatch.setattr(
        probe,
        "_run_case",
        lambda *_args: pytest.fail("invalid input must not invoke inference"),
    )

    with pytest.raises(FluxReferenceProbeError, match=error_text):
        run_probe(args)


def test_probe_parent_records_failure_after_first_child(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args, _local = _probe_setup(project_tmp, monkeypatch)

    def fail_case(*_args: Any) -> dict[str, Any]:
        raise FluxReferenceProbeError("test-owned child failure")

    monkeypatch.setattr(probe, "_run_case", fail_case)

    with pytest.raises(FluxReferenceProbeError, match="child failure"):
        run_probe(args)

    failure = json.loads(
        (project_tmp / "runs" / "probe-output" / "flux2-multiref-live-failure.json").read_text(
            encoding="utf-8"
        )
    )
    assert failure["passed"] is False
    assert failure["completed_cases"] == []
    assert failure["resource_returned"] is True
    assert failure["production_capability_minted"] is False
