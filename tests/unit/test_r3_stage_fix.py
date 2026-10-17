"""R3 staging fix regressions (F1, F6, F7); CPU contracts with labelled Torch/pipeline doubles.

No model, GPU or provider is used; the precision selector double never proves real Torch
restoration (the native precision probes own that evidence).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_flux2_generation import (
    RegularPipeline,
    backend,
    fake_torch,
    global_request,
    work,
)

import image_correction.resources as resources
from image_correction import editor_safetensors
from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.editor_model_packages import EditorModelPackageError
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.managed_service_server import (
    generation_listener_digest,
    global_edit_listener_projection,
)
from image_correction.resources import configured_tf32

ROOT = Path(__file__).resolve().parents[2]
assert Path(__import__("image_correction").__file__).resolve().is_relative_to(ROOT / "src")


@pytest.fixture
def owned_precision(monkeypatch: pytest.MonkeyPatch):
    """Fresh simulated owned process per test; production module state is restored."""
    for name, value in {
        "_TF32_OWNER": None,
        "_TF32_STARTED": False,
        "_TF32_POISONED": False,
        "_TF32_BASELINE": None,
        "_TF32_ACTIVE": None,
        "_TF32_LEASES": set(),
        "_TF32_USERS": 0,
        "_TF32_POLICY": None,
        "_TF32_TORCH": None,
    }.items():
        monkeypatch.setattr(resources, name, value)
    for name in ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE"):
        monkeypatch.delenv(name, raising=False)

    def start(torch: Any, policy: bool) -> None:
        resources.initialize_owned_torch_precision((policy,), "cli", torch=torch)

    return start


class _CallRecorder:
    """Pipeline ``entered`` hook: records selector state at the moment of the call."""

    def __init__(self, torch: Any) -> None:
        self.torch = torch
        self.observed: list[tuple[str, int]] = []

    def set(self) -> None:
        self.observed.append(
            (self.torch.backends.cuda.matmul.fp32_precision, len(resources._TF32_LEASES))
        )


def _run(core: Any, operation: str) -> Any:
    if operation == "generation":
        return core.generate_batch((work({"prompt": "a mug"}),))
    return core.edit_batch((EditorWorkItem(global_request()),))


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize("operation", ["generation", "global_edit"])
def test_regular_operations_run_inside_owned_precision_scope(
    project_tmp: Path, owned_precision: Any, operation: str, policy: bool
) -> None:
    torch = fake_torch()
    owned_precision(torch, policy)
    pipe = RegularPipeline()
    recorder = _CallRecorder(torch)
    pipe.entered = recorder  # type: ignore[assignment]
    core = backend(project_tmp, pipe, torch_double=torch, allow_tf32=policy)
    try:
        (result,) = _run(core, operation)
    finally:
        core.unload()
    # Inside the call: the owned CUDA matmul selector and one active lease.
    assert recorder.observed == [("tf32" if policy else "ieee", 1)]
    # After the call: the selector is restored and the lease released.
    assert torch.backends.cuda.matmul.fp32_precision == "none"
    assert not resources._TF32_LEASES and resources._TF32_BASELINE is None
    assert core._precision == configured_tf32(policy)
    assert core._precision_owner == resources.torch_precision_ownership(torch, policy)
    assert core._precision_environment == {
        "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": None,
        "NVIDIA_TF32_OVERRIDE": None,
    }
    if operation == "global_edit":
        precision = result.provenance.execution_precision.model_dump(mode="json")
        assert precision["tf32"] == configured_tf32(policy)
        assert precision["precision_owner"] == core._precision_owner
        assert precision["tf32_environment"] == core._precision_environment


@pytest.mark.parametrize("operation", ["generation", "global_edit"])
@pytest.mark.parametrize("failure", ["runtime", "cancelled"])
def test_regular_operation_failure_and_cancellation_restore_precision(
    project_tmp: Path, owned_precision: Any, operation: str, failure: str
) -> None:
    torch = fake_torch()
    owned_precision(torch, False)
    pipe = RegularPipeline()
    pipe.raise_error = (
        RuntimeError("test-owned failure") if failure == "runtime" else asyncio.CancelledError()
    )
    core = backend(project_tmp, pipe, torch_double=torch)
    expected: type[BaseException] = (
        LocalEditorError if failure == "runtime" else asyncio.CancelledError
    )
    try:
        with pytest.raises(expected) as caught:
            _run(core, operation)
    finally:
        core.unload()
    if failure == "runtime":
        assert caught.value.code == "runtime_failed"  # type: ignore[attr-defined]
    assert torch.backends.cuda.matmul.fp32_precision == "none"
    assert not resources._TF32_LEASES and resources._TF32_BASELINE is None
    assert not resources._TF32_POISONED and not core.loaded


@pytest.mark.parametrize("operation", ["generation", "global_edit"])
def test_regular_operation_without_owned_precision_refuses_before_inference(
    project_tmp: Path, owned_precision: Any, operation: str
) -> None:
    torch = fake_torch()
    pipe = RegularPipeline()
    core = backend(project_tmp, pipe, torch_double=torch)
    try:
        with pytest.raises(LocalEditorError) as caught:
            _run(core, operation)
    finally:
        core.unload()
    assert caught.value.code == "unsupported_precision_baseline"
    assert pipe.calls == [] and torch.backends.cuda.matmul.fp32_precision == "none"


def _dev_listener(key: str) -> LocalEditorSettings:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[key]


def _edit_projection(local: LocalEditorSettings) -> Any:
    return local.edit_evidence_projection()


@pytest.mark.parametrize("listener", ["flux2-klein", "qwen-image", "sdxl"])
@pytest.mark.parametrize(
    "digest",
    [generation_listener_digest, global_edit_listener_projection, _edit_projection],
    ids=["generation", "global_edit", "native_and_reference_edit"],
)
def test_listener_evidence_digests_bind_selected_tf32_policy(listener: str, digest: Any) -> None:
    local = _dev_listener(listener)
    flipped = local.model_copy(update={"allow_tf32": not local.allow_tf32})
    assert digest(flipped) != digest(local)


@pytest.mark.parametrize(
    "field,value",
    [
        ("weights_variant", "test-only-variant"),
        ("artifact_manifest_sha256", "1" * 64),
        ("enable_model_cpu_offload", None),  # None selects the flipped boolean below
    ],
)
@pytest.mark.parametrize("listener", ["flux2-klein", "qwen-image", "sdxl"])
def test_generation_digest_binds_selected_loader_leaves(
    listener: str, field: str, value: Any
) -> None:
    local = _dev_listener(listener)
    if value is None:
        value = not getattr(local, field)
    assert getattr(local, field) != value
    changed = local.model_copy(update={field: value})
    assert generation_listener_digest(changed) != generation_listener_digest(local)


@pytest.mark.parametrize("field,value", [("guidance_scale", 3.5), ("strength", 0.5)])
def test_generation_digest_still_ignores_native_edit_inference(field: str, value: float) -> None:
    local = _dev_listener("flux2-klein")
    assert getattr(local, field) != value
    changed = local.model_copy(update={field: value})
    assert generation_listener_digest(changed) == generation_listener_digest(local)


def _streaming_config(tmp_path: Path, device: Any, ram_bytes: int, usable_vram_bytes: int) -> Any:
    snapshot = tmp_path / "models"
    snapshot.mkdir(exist_ok=True)
    (snapshot / "test-only.safetensors").write_bytes(b"test-only")
    # Labelled config double: only the fields the admission reads (B3 bytes; the VRAM budget
    # already excludes the reserve).
    return SimpleNamespace(
        dtype="float32",
        device=device,
        component_snapshot_path=snapshot,
        transformer_gguf_path=tmp_path / "t",
        text_encoder_gguf_path=tmp_path / "te",
        text_encoder_path=tmp_path / "te",
        vae_path=tmp_path / "v",
        ram_budget_bytes=ram_bytes,
        vram_budget_bytes=usable_vram_bytes,
        vram_reserve_bytes=1 << 30,
    )


@pytest.mark.parametrize("backend_id", ["flux2_klein_native_mask", "qwen_image_2_1"])
@pytest.mark.parametrize(
    "device,ram,vram,code",
    [
        ("cpu", 24, 8, None),  # fits host RAM, not nominal VRAM: RAM-only bound admits
        ("cpu", 23, 64, "resource_budget_exceeded"),  # above host RAM still refuses
        ("cuda", 24, 8, "resource_budget_exceeded"),  # unchanged joint minimum
        ("cuda", 24, 24, None),
        ("cuda", 23, 64, "resource_budget_exceeded"),
        ("mps", 64, 64, "unsupported_runtime"),  # unknown device refuses
        (None, 64, 64, "unsupported_runtime"),
    ],
)
def test_float32_streaming_admission_bound_follows_validated_device(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend_id: str,
    device: Any,
    ram: int,
    vram: int,
    code: str | None,
) -> None:
    from image_correction import qwen21_artifacts
    from image_correction.qwen21_artifacts import TensorHeader

    # Labelled metadata doubles: three components of two F32 elements = 24 bytes.
    monkeypatch.setattr(
        qwen21_artifacts, "read_gguf_header", lambda _: {"weight": TensorHeader((2,), "Q4_K")}
    )
    monkeypatch.setattr(
        editor_safetensors, "_headers", lambda _: {"weight": TensorHeader((2,), "BF16")}
    )
    config = _streaming_config(tmp_path, device, ram, vram)
    if code is None:
        editor_safetensors.admit_float32_streaming(config, backend_id)
        return
    with pytest.raises(EditorModelPackageError) as refusal:
        editor_safetensors.admit_float32_streaming(config, backend_id)
    assert refusal.value.code == code


def _owned_torch_import(torch: Any):
    def import_module(name: str) -> Any:
        if name == "torch":
            return torch
        pytest.fail(f"model import reached: {name}")

    return import_module


def test_safetensors_load_refuses_unknown_device_before_model_import(
    monkeypatch: pytest.MonkeyPatch, project_tmp: Path, owned_precision: Any
) -> None:
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "DIFFUSERS_OFFLINE"):
        monkeypatch.setenv(name, "1")
    torch = fake_torch()
    owned_precision(torch, False)
    proof = SimpleNamespace(materialized_weight_bytes=1)
    monkeypatch.setattr(editor_safetensors, "preflight_safetensors_package", lambda *_: proof)
    monkeypatch.setattr(editor_safetensors.importlib, "import_module", _owned_torch_import(torch))
    from test_editor_safetensors import _local_settings

    _, local = _local_settings(ROOT, "flux2_klein_native_mask", "complete_diffusers_snapshot")
    config = SimpleNamespace(
        project_root=project_tmp,
        device="mps",
        dtype="float32",
        allow_tf32=False,
        safetensors_package_json=local.safetensors_package.model_dump_json(),
        ram_budget_bytes=64 << 30,
        vram_budget_bytes=63 << 30,
        vram_reserve_bytes=1 << 30,
    )
    with pytest.raises(EditorModelPackageError) as refusal:
        editor_safetensors.load_safetensors_pipeline(config, "flux2_klein_native_mask")
    assert refusal.value.code == "unsupported_runtime"
