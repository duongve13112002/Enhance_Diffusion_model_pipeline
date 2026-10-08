"""Tiny CPU fixtures and labelled feature doubles; no pretrained model inference."""

from __future__ import annotations

import contextlib
import csv
import gc
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

import image_correction.n4_pilot as pilot
import image_correction.n4_preservation as metric
from image_correction import n4_binding as binding_module
from image_correction.bounded_drift_calibration import CalibrationError
from image_correction.bounded_drift_realdata import (
    CSV_COLUMNS,
    LABEL_PACKAGE_SCHEMA_VERSION,
    LABEL_QUESTIONS,
    LOCAL_LABEL_QUESTION,
)
from image_correction.model_artifacts import ArtifactVerificationError

ROOT = Path(__file__).absolute().parents[2]
PROFILE = ROOT / "configs/evaluation/r3-n4-archive-pilot.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def profile(**overrides: Any) -> metric.N4PilotSettings:
    data = json.loads(PROFILE.read_bytes())
    data.update(overrides)
    return metric.N4PilotSettings.model_validate_json(json.dumps(data))


def support() -> metric.BoolArray:
    mask = np.zeros((224, 224), dtype=np.bool_)
    mask[84:140, 84:140] = True
    return mask


def synthetic_features(rgb: metric.RGBArray) -> metric.FloatArray:
    """Test-only patch-local angular encoder; does not model DINO attention."""
    h, w = rgb.shape[:2]
    result = np.zeros((h // 14 * (w // 14), metric.FEATURE_WIDTH), dtype=np.float64)
    for index, (y, x) in enumerate((y, x) for y in range(0, h, 14) for x in range(0, w, 14)):
        result[index, :2] = (1, float(np.mean(rgb[y : y + 14, x : x + 14])) / 255)
    return result


def test_import_origin() -> None:
    spec = importlib.util.find_spec("image_correction")
    assert spec is not None and spec.origin is not None
    assert Path(spec.origin).parent == ROOT / "src/image_correction"


@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_n4prec_explicit_overrides_and_resource_arithmetic(dtype: str, allow_tf32: bool) -> None:
    from image_correction import n4_gpu as gpu

    default = metric.N4PilotSettings.model_validate_json(
        (ROOT / "configs/evaluation/r3-n4-gpu-giant.json").read_bytes()
    )
    assert default.dtype == "bfloat16" and default.allow_tf32 is False
    selected = metric.select_precision(default, dtype, allow_tf32)
    assert selected.dtype == dtype and selected.allow_tf32 is allow_tf32
    policy = gpu.resource_policy(ROOT, selected, dtype)
    factor = 2 if dtype == "float32" else 1
    required = 6693489080 * factor
    admitted = gpu.admit_resources(ROOT, selected, policy, required)
    assert admitted["weight_reserve_bytes"] == 4546005432 * factor
    assert admitted["workspace_reserve_bytes"] == 2147483648 * factor
    assert admitted["required_free_bytes"] == required
    assert admitted["dtype"] == dtype and admitted["dtype_bytes"] == 2 * factor
    with pytest.raises(CalibrationError, match="insufficient warmed free VRAM"):
        gpu.admit_resources(ROOT, selected, policy, required - 1)
    if dtype == "float32":
        with pytest.raises(CalibrationError, match="insufficient warmed free VRAM"):
            gpu.admit_resources(ROOT, selected, policy, 8 * 1024**3)
    if dtype != "bfloat16":
        with pytest.raises(CalibrationError, match="resource profile"):
            gpu.resource_policy(ROOT, selected)


@pytest.mark.parametrize(
    "dtype", ["bf16", "fp16", "fp32", "half", "single", "BFloat16", "FLOAT16", "Float32", "", None]
)
def test_n4prec_alias_case_and_null_refused(dtype: Any) -> None:
    from image_correction import n4_gpu as gpu

    data = json.loads((ROOT / "configs/evaluation/r3-n4-gpu-base.json").read_bytes())
    data["dtype"] = dtype
    with pytest.raises(ValidationError):
        metric.N4PilotSettings.model_validate_json(json.dumps(data))
    resource = json.loads((ROOT / gpu.RESOURCE_PROFILE).read_bytes())["base"]
    resource["dtype"] = dtype
    with pytest.raises(ValidationError):
        gpu.GpuResourcePolicy.model_validate(resource)


@pytest.mark.parametrize("value", ["true", "false", 1, 0, None])
def test_n4prec_tf32_strict_boolean(value: Any) -> None:
    with pytest.raises(ValidationError):
        profile(allow_tf32=value)
    if value is not None:
        with pytest.raises(ValidationError):
            metric.select_precision(profile(), None, value)


def test_n4prec_resource_dtype_required() -> None:
    from image_correction import n4_gpu as gpu

    data = json.loads((ROOT / gpu.RESOURCE_PROFILE).read_bytes())["small"]
    del data["dtype"]
    with pytest.raises(ValidationError, match="dtype"):
        gpu.GpuResourcePolicy.model_validate(data)


def test_n4prec_cpu_tf32_refused() -> None:
    with pytest.raises(ValidationError, match="CPU cannot enable CUDA TF32"):
        profile(allow_tf32=True)


@pytest.mark.parametrize(
    "tamper",
    [
        "none",
        "report_precision",
        "label",
        "warmup_dtype",
        "environment_tf32",
        "metrics_precision",
        "metrics_dtype",
    ],
)
def test_n4prec_postrun_verifier_precision(tmp_path: Path, tamper: str) -> None:
    """Synthetic sealed reports; actual stdlib verifier, no runtime or GPU."""
    spec = importlib.util.spec_from_file_location(
        "n4prec_verify", ROOT / "scripts/n4_isolated_launch.py"
    )
    assert spec is not None and spec.loader is not None
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    selected = profile(device="cuda", dtype="bfloat16")
    precision = metric.precision_binding(selected)
    seal = {
        "precision": precision,
        "variant_label": "small-bfloat16",
        "gpu_execution": {"labelled_double": True},
        "base_commit": "test-only",
    }
    metrics = {
        "precision": precision.copy(),
        "gpu_execution": seal["gpu_execution"],
        "base_commit": seal["base_commit"],
        "settings": selected.model_dump(mode="json"),
    }
    numerical = {
        "dtype": "bfloat16",
        "allow_tf32": False,
        "matmul_allow_tf32": False,
        "cudnn_allow_tf32": False,
    }
    baseline = {"allocated_bytes": 0, "reserved_bytes": 0}
    report = {
        "allocator_returned_to_baseline": True,
        "device_free_returned_to_baseline": True,
        "status": "diagnostics_only",
        "gpu_execution": seal["gpu_execution"],
        "precision": precision.copy(),
        "variant_label": seal["variant_label"],
        "warmup": numerical | {"model_loaded": False, "post": baseline},
        "environment": numerical | {"startup": {"python_isolated": True}},
        "settings": selected.model_dump(mode="json"),
        "vram_before": baseline,
        "vram_after": baseline,
        "resource_admission": {"dtype": "bfloat16"},
        "pilot_report": ".tmp/calibration/test-small-bfloat16-metrics.json",
    }
    if tamper == "report_precision":
        report["precision"]["dtype"] = "float16"
    elif tamper == "label":
        report["variant_label"] = "small-float16"
    elif tamper == "warmup_dtype":
        report["warmup"]["dtype"] = "float16"
    elif tamper == "environment_tf32":
        report["environment"]["cudnn_allow_tf32"] = True
    elif tamper == "metrics_precision":
        metrics["precision"]["allow_tf32"] = True
    elif tamper == "metrics_dtype":
        metrics["settings"]["dtype"] = "float16"
    folder = tmp_path / ".tmp/calibration"
    folder.mkdir(parents=True)
    metrics_path = tmp_path / report["pilot_report"]
    metrics_path.write_text(json.dumps(metrics))
    report["pilot_report_sha256"] = sha(metrics_path.read_bytes())
    freeze_path, report_path = folder / "freeze.json", folder / "report.json"
    freeze_path.write_text(json.dumps(seal))
    report_path.write_text(json.dumps(report))
    if tamper == "none":
        verifier.verify_result(tmp_path, freeze_path, report_path)
    else:
        with pytest.raises(AssertionError):
            verifier.verify_result(tmp_path, freeze_path, report_path)


def test_n4prec_identity_and_output_collision_refusal() -> None:
    from image_correction import n4_gpu as gpu

    identities = []
    for dtype in ("float32", "float16", "bfloat16"):
        for tf32 in (False, True):
            selected = profile(device="cuda", dtype=dtype, allow_tf32=tf32)
            identities.append(metric.precision_binding(selected)["sha256"])
            assert gpu.precision_output(Path(f"test-small-{dtype}-report.json"), selected) == (
                f"small-{dtype}"
            )
    assert len(set(identities)) == 6
    with pytest.raises(CalibrationError, match="output name"):
        gpu.precision_output(
            Path("old-small-float16-report.json"), profile(device="cuda", dtype="bfloat16")
        )


@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_n4prec_loader_exact_dtype_and_tf32(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    library_double: Any,
    dtype: str,
    allow_tf32: bool,
) -> None:
    torch, _, _ = library_double
    before = metric.tf32_flags(torch)
    torch.get_num_threads = lambda: 8
    seen = []
    selected = profile(device="cuda", dtype=dtype, allow_tf32=allow_tf32)

    class ModelDouble:
        def to(self, *, device: str, dtype: Any = None) -> ModelDouble:
            if device == "cuda":
                assert dtype is getattr(torch, selected.dtype)
                assert metric.tf32_flags(torch) == (allow_tf32, allow_tf32)
                seen.append("to")
            return self

        def eval(self) -> None:
            pass

    def load(
        path: str,
        *,
        local_files_only: bool,
        use_safetensors: bool,
        attn_implementation: str,
        cache_dir: str,
        dtype: Any,
    ) -> ModelDouble:
        assert dtype is getattr(torch, selected.dtype)
        assert local_files_only and use_safetensors and attn_implementation == "eager"
        assert metric.tf32_flags(torch) == (allow_tf32, allow_tf32)
        seen.append("load")
        return ModelDouble()

    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(Dinov2Model=SimpleNamespace(from_pretrained=load)),
    )
    monkeypatch.setitem(sys.modules, "pytorch_msssim", SimpleNamespace(ms_ssim=lambda *a: 1))
    monkeypatch.setattr(metric, "prerequisites", lambda *a: [])
    monkeypatch.setattr(
        metric, "approved_manifest", lambda *a: SimpleNamespace(destination="models/test")
    )
    backend = metric.LocalMetrics(tmp_path, selected)
    try:
        assert seen == ["load", "to"]
        assert backend.warmup is not None
        assert backend.warmup["protocol"] == "dinov2-library-warmup-v1"
        assert backend.warmup["dtype"] == dtype
        assert backend.warmup["matmul_allow_tf32"] is allow_tf32
        assert backend.warmup["cudnn_allow_tf32"] is allow_tf32
    finally:
        backend.close()
    assert metric.tf32_flags(torch) == before


@pytest.mark.parametrize("backend", ["matmul", "cudnn"])
def test_n4prec_ignored_tf32_setting_refused(library_double: Any, backend: str) -> None:
    torch, _, events = library_double

    class IgnoredFlag:
        @property
        def allow_tf32(self) -> bool:
            return True

        @allow_tf32.setter
        def allow_tf32(self, value: bool) -> None:
            pass

    if backend == "matmul":
        torch.backends.cuda.matmul = IgnoredFlag()
    else:
        torch.backends.cudnn = IgnoredFlag()
    with pytest.raises(CalibrationError, match="readback mismatch"):
        metric.apply_cuda_precision(torch, profile(device="cuda", allow_tf32=False))
    assert "matmul" not in events and "conv2d" not in events


def test_n4prec_bfloat16_unsupported_no_fallback(library_double: Any) -> None:
    torch, _, events = library_double
    torch.cuda.is_bf16_supported = lambda *, including_emulation: False
    with pytest.raises(CalibrationError, match="native CUDA support; no fallback"):
        metric.warmup_cuda(torch, profile(device="cuda", dtype="bfloat16"))
    assert not any(event.startswith("zeros:") for event in events)


@pytest.mark.parametrize("allow_tf32", [False, True])
def test_n4prec_real_torch_flags_in_isolated_cpu_child(allow_tf32: bool) -> None:
    """Real backend setters/getters only; no CUDA discovery or compute."""
    source = f"""
import json, sys
from pathlib import Path
import torch
import image_correction.n4_preservation as metric
assert sys.flags.isolated
assert Path(metric.__file__).parent == Path({str(ROOT / "src/image_correction")!r})
before = metric.tf32_flags(torch)
metric.set_tf32(torch, {allow_tf32!r}, {allow_tf32!r})
print(json.dumps({{"matmul_allow_tf32": torch.backends.cuda.matmul.allow_tf32,
                  "cudnn_allow_tf32": torch.backends.cudnn.allow_tf32}}))
metric.set_tf32(torch, *before)
assert metric.tf32_flags(torch) == before
"""
    bootstrap = f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r});" + source
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", bootstrap],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(result.stdout) == {
        "matmul_allow_tf32": allow_tf32,
        "cudnn_allow_tf32": allow_tf32,
    }


@pytest.mark.parametrize("variant", ["small", "base", "large", "giant"])
@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16"])
def test_n4prec_all_variant_admission(variant: str, dtype: str) -> None:
    from image_correction import n4_gpu as gpu

    configured = metric.N4PilotSettings.model_validate_json(
        (ROOT / f"configs/evaluation/r3-n4-gpu-{variant}.json").read_bytes()
    )
    selected = metric.select_precision(configured, dtype, None)
    policy = gpu.resource_policy(ROOT, selected, dtype)
    manifest = metric.approved_manifest(
        ROOT, selected.model_manifest, selected.model_manifest_sha256, variant
    )
    pinned = next(
        item.size_bytes for item in manifest.files if item.filename == "model.safetensors"
    )
    assert pinned is not None
    factor = 2 if dtype == "float32" else 1
    required = (pinned + policy["workspace_bytes_per_batch"] * selected.batch_size) * factor
    assert gpu.admit_resources(ROOT, selected, policy, required)["required_free_bytes"] == required
    with pytest.raises(CalibrationError, match="insufficient warmed free VRAM"):
        gpu.admit_resources(ROOT, selected, policy, required - 1)


@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_n4prec_gpu_override_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    library_double: Any,
    dtype: str,
    allow_tf32: bool,
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    selected = metric.select_precision(
        metric.N4PilotSettings.model_validate_json(options["profile_path"].read_bytes()),
        dtype,
        allow_tf32,
    )
    seal = json.loads(options["freeze_path"].read_bytes())
    seal.update(
        precision=metric.precision_binding(selected),
        variant_label=f"small-{dtype}",
        gpu_resources=gpu.resource_policy(options["code_root"], selected, dtype),
    )
    options["freeze_path"].write_text(json.dumps(seal))
    options.update(
        freeze_sha256=sha(options["freeze_path"].read_bytes()),
        dtype=dtype,
        allow_tf32=allow_tf32,
        output=options["code_root"] / f".tmp/calibration/run-small-{dtype}-report.json",
    )
    torch, _, _ = library_double
    before = metric.tf32_flags(torch)
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    monkeypatch.setattr(gpu, "warmup_cuda", metric.warmup_cuda)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="test-driver"))

    def run(**kwargs: Any) -> dict[str, Any]:
        assert kwargs["dtype"] == dtype and kwargs["allow_tf32"] is allow_tf32
        assert metric.tf32_flags(torch) == (allow_tf32, allow_tf32)
        report = {"experiment_status": "diagnostics_only", "items": [], "strata": []}
        kwargs["output"].write_text(json.dumps(report))
        return report

    monkeypatch.setattr(gpu, "run_pilot", run)
    report = gpu.run_gpu(**options)
    assert report["status"] == "diagnostics_only"
    assert report["precision"] == seal["precision"]
    assert report["variant_label"] == f"small-{dtype}"
    for record in (report["environment"], report["warmup"]):
        assert record["dtype"] == dtype and record["allow_tf32"] is allow_tf32
        assert record["matmul_allow_tf32"] is allow_tf32
        assert record["cudnn_allow_tf32"] is allow_tf32
    assert metric.tf32_flags(torch) == before
    assert json.loads(options["output"].read_bytes())["precision"] == seal["precision"]


@pytest.mark.parametrize("field,value", [("dtype", "float16"), ("allow_tf32", True)])
def test_n4prec_rehashed_precision_mismatch_before_load(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: Any,
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    seal = json.loads(options["freeze_path"].read_bytes())
    seal["precision"][field] = value
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    monkeypatch.setattr(gpu, "_torch", lambda: pytest.fail("precision mismatch must precede torch"))
    with pytest.raises(CalibrationError, match="seal/profile mismatch"):
        gpu.run_gpu(**options)
    del options["driver_timeout_seconds"]
    monkeypatch.setattr(
        pilot, "prerequisites", lambda *a: pytest.fail("precision mismatch before prerequisites")
    )
    with pytest.raises(CalibrationError, match="GPU exploration identity mismatch"):
        pilot.run_pilot(**options, exploratory=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM parameter adapter")
@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16", "BFLOAT16", "bf16", "half"])
def test_n4prec_pm_dtype_parameter(tmp_path: Path, dtype: str) -> None:
    header = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text().split("# Invoke only", 1)[0]
    script = tmp_path / "parameters.ps1"
    script.write_text(header + "\nWrite-Output $Dtype\n")
    arguments = pm_arguments(tmp_path)
    arguments[arguments.index("-Dtype") + 1] = dtype
    result = subprocess.run(
        [
            str(Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
            "-NoProfile",
            "-File",
            str(script),
            *arguments,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (result.returncode == 0) is (dtype in {"float32", "float16", "bfloat16"})


def isolated_fixture(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """Trusted blob/Git and verifier doubles; actual isolated child interpreter."""
    root = tmp_path / "checkout"
    marker = tmp_path / "project-imported"
    files = {
        "scripts/n4_isolated_launch.py": (ROOT / "scripts/n4_isolated_launch.py").read_bytes(),
        "scripts/n4_gpu_comparison.py": (
            b"import image_correction\nfrom pathlib import Path\n"
            b"import json\nprint(json.dumps({'origin': image_correction.__file__}))\n"
        ),
        "scripts/n4_artifact_bootstrap.py": b"import image_correction\n",
        "src/image_correction/n4_binding.py": (
            b"def execution_binding(root, commit): return {}\n"
            b"def startup_provenance(): return {'labelled_double': True}\n"
        ),
        "scripts/n4_gpu_release_fix2.ps1": b"# labelled launcher closure\n",
        "src/image_correction/__init__.py": (
            f"from pathlib import Path\nPath({str(marker)!r}).write_text('imported')\n"
        ).encode(),
    }
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    blobs = {name: data.hex() for name, data in files.items()}
    blob_path = tmp_path / "trusted-blobs.json"
    blob_path.write_text(json.dumps(blobs))
    driver = tmp_path / "isolated-driver.py"
    driver.write_text(
        "import json, runpy, sys\nfrom pathlib import Path\nfrom types import SimpleNamespace\n"
        f"module = runpy.run_path({str(root / 'scripts/n4_isolated_launch.py')!r})\n"
        f"blobs = json.loads(Path({str(blob_path)!r}).read_text())\n"
        "def git_double(command, **kwargs):\n"
        "    assert command[0] == 'git' and command[-2] == 'show'\n"
        "    return SimpleNamespace(stdout=bytes.fromhex(blobs[command[-1].split(':', 1)[1]]))\n"
        "module['subprocess'].run = git_double\n"
        "sys.argv = ['isolated', *sys.argv[1:]]\n"
        "raise SystemExit(module['main']())\n"
    )
    return root, driver, blobs


def isolated_child(
    root: Path, driver: Path, *, isolated: bool = True, powershell_path: Path | None = None
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = (root / "src").as_posix()
    return subprocess.run(
        [
            sys.executable,
            *(["-I"] if isolated else []),
            "-B",
            str(driver),
            "--code-root",
            str(root),
            "--implementation-commit",
            "a" * 40,
            "--powershell-path",
            str(powershell_path or root / "scripts/n4_gpu_release_fix2.ps1"),
            "--entrypoint",
            "comparison",
        ],
        env=environment,
        cwd=root / "scripts",
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("location", ["src", "scripts"])
def test_n4var_isolated_child_ignores_worktree_sitecustomize(tmp_path: Path, location: str) -> None:
    root, driver, _ = isolated_fixture(tmp_path)
    hook_marker = tmp_path / "hook-executed"
    (root / location / "sitecustomize.py").write_text(
        f"from pathlib import Path\nPath({str(hook_marker)!r}).write_text('BAD')\n"
    )
    result = isolated_child(root, driver)
    assert result.returncode == 0, result.stderr
    assert not hook_marker.exists()
    assert (tmp_path / "project-imported").exists()
    origin = json.loads(result.stdout.splitlines()[-1])["origin"]
    assert Path(origin) == root / "src/image_correction/__init__.py"


@pytest.mark.parametrize(
    "target",
    [
        "scripts/n4_gpu_comparison.py",
        "scripts/n4_artifact_bootstrap.py",
        "src/image_correction/n4_binding.py",
        "scripts/n4_gpu_release_fix2.ps1",
    ],
)
def test_n4var_launch_hash_mismatch_before_project_import(tmp_path: Path, target: str) -> None:
    root, driver, _ = isolated_fixture(tmp_path)
    path = root / target
    path.write_bytes(path.read_bytes() + b"\nraise RuntimeError('unverified executed')\n")
    result = isolated_child(root, driver)
    assert result.returncode == 2
    assert "launch hash mismatch: " + target in result.stderr
    assert "unverified executed" not in result.stderr
    assert not (tmp_path / "project-imported").exists()


def test_n4var_requires_isolated_flag(tmp_path: Path) -> None:
    root, driver, _ = isolated_fixture(tmp_path)
    result = isolated_child(root, driver, isolated=False)
    assert result.returncode == 2 and "requires python -I" in result.stderr
    assert not (tmp_path / "project-imported").exists()


def test_n4var_executing_powershell_path_hash_is_checked(tmp_path: Path) -> None:
    root, driver, _ = isolated_fixture(tmp_path)
    executed = tmp_path / "executing.ps1"
    executed.write_bytes((root / "scripts/n4_gpu_release_fix2.ps1").read_bytes() + b"# drift\n")
    result = isolated_child(root, driver, powershell_path=executed)
    assert result.returncode == 2 and "executing PowerShell hash mismatch" in result.stderr
    assert not (tmp_path / "project-imported").exists()


def test_n4var_bootstrap_manifest_digest_refuses_before_acquisition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = importlib.util.spec_from_file_location(
        "n4_bootstrap_digest_test", ROOT / "scripts/n4_artifact_bootstrap.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def forbidden(*args: Any) -> Any:
        pytest.fail("manifest digest refusal must precede acquisition")

    monkeypatch.setattr(module.ArtifactBootstrapper, "ensure", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bootstrap",
            "--project-root",
            str(ROOT),
            "--code-root",
            str(ROOT),
            "--manifest",
            "configs/artifacts/dinov2-base.json",
            "--manifest-sha256",
            "0" * 64,
            "--variant",
            "base",
            "--lock-timeout-seconds",
            "0.4",
            "--stale-lock-seconds",
            "1.2",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        module.main()
    assert caught.value.code == 2


def test_n4var_startup_provenance_is_allowlisted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sysconfig, "get_path", lambda *a: str(tmp_path))
    (tmp_path / "approved.pth").write_bytes(b"# test-only startup declaration\n")
    monkeypatch.setenv("CUDA_MODULE_LOADING", "LAZY")
    monkeypatch.setenv("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    monkeypatch.setenv("UNRELATED_TEST_VALUE", "must-not-be-recorded")
    value = binding_module.startup_provenance()
    assert value["venv_pth"] == [
        {"name": "approved.pth", "sha256": sha((tmp_path / "approved.pth").read_bytes())}
    ]
    assert value["cuda_environment"]["CUDA_MODULE_LOADING"] == "LAZY"
    assert value["cuda_environment"]["PYTORCH_CUDA_ALLOC_CONF"] == "expandable_segments:True"
    assert "UNRELATED_TEST_VALUE" not in value["cuda_environment"]


def pm_arguments(root: Path, variant: str = "giant") -> list[str]:
    return [
        "-ProjectRoot",
        str(root),
        "-ImplementationCommit",
        "a" * 40,
        "-Variant",
        variant,
        "-Dtype",
        "bfloat16",
        "-RunWorktree",
        str(root / f".tmp/worktrees/run-{variant}-bfloat16"),
        "-OutputLog",
        str(root / f".tmp/calibration/run-{variant}-bfloat16-pm.log"),
        "-DriverTimeoutSeconds",
        "0.7",
        "-VisibleGpuId",
        "3",
        "-ArtifactLockTimeoutSeconds",
        "0.4",
        "-ArtifactStaleLockSeconds",
        "1.2",
    ]


def run_pm(script: Path, root: Path, variant: str = "giant") -> subprocess.CompletedProcess[str]:
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.run(
        [str(powershell), "-NoProfile", "-File", str(script), *pm_arguments(root, variant)],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM adapter")
def test_n4var_pm_existing_log_refused_without_overwrite(tmp_path: Path) -> None:
    log = tmp_path / ".tmp/calibration/run-giant-bfloat16-pm.log"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"ORIGINAL PROCESS-EXIT EVIDENCE\n")
    result = run_pm(ROOT / "scripts/n4_gpu_release_fix2.ps1", tmp_path)
    assert result.returncode != 0
    assert log.read_bytes() == b"ORIGINAL PROCESS-EXIT EVIDENCE\n"
    assert not (tmp_path / ".tmp/worktrees/run-giant-bfloat16").exists()
    assert not log.with_name(log.name + ".failure.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM adapter")
@pytest.mark.parametrize(
    "parameter",
    [
        "-OutputLog",
        "-RunWorktree",
        "-DriverTimeoutSeconds",
        "-ArtifactLockTimeoutSeconds",
        "-ArtifactStaleLockSeconds",
    ],
)
def test_n4var_pm_invalid_paths_and_timeouts_refuse_before_child(
    tmp_path: Path,
    parameter: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    arguments = pm_arguments(project)
    index = arguments.index(parameter) + 1
    if parameter == "-OutputLog":
        arguments[index] = str(tmp_path / "outside.log")
    elif parameter == "-RunWorktree":
        arguments[index] = str(project / ".tmp/worktrees/wrong-small")
    else:
        arguments[index] = "0"
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [
            str(powershell),
            "-NoProfile",
            "-File",
            str(ROOT / "scripts/n4_gpu_release_fix2.ps1"),
            *arguments,
        ],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert not (tmp_path / "outside.log").exists()
    assert not (project / ".tmp/worktrees").exists()
    if parameter != "-OutputLog":
        report_path = project / ".tmp/calibration/run-giant-bfloat16-pm.log.failure.json"
        assert json.loads(report_path.read_bytes())["status"] == "setup_failed"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM adapter")
def test_n4var_pm_setup_failure_retains_worktree_and_report(tmp_path: Path) -> None:
    script = tmp_path / "pm-double.ps1"
    source = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text()
    # No Git registration: a labelled setup double creates only the test-owned directory.
    double = """
function git {
    New-Item -ItemType Directory -Force $gpuWt | Out-Null
    Write-Output 'test-owned setup failed after directory creation'
    $global:LASTEXITCODE = 7
}
"""
    source = source.replace("try {\n    Write-PmLog", double + "\ntry {\n    Write-PmLog", 1)
    script.write_text(source)
    result = run_pm(script, tmp_path)
    assert result.returncode == 1, result.stderr
    worktree = tmp_path / ".tmp/worktrees/run-giant-bfloat16"
    assert worktree.is_dir()
    log = tmp_path / ".tmp/calibration/run-giant-bfloat16-pm.log"
    assert "setup failed after directory creation" in log.read_text()
    report = json.loads(log.with_name(log.name + ".failure.json").read_bytes())
    assert report["status"] == "setup_failed" and report["stage"] == "setup"
    assert report["worktree_retained"] is True and report["model_loaded"] is False
    assert report["variant"] == "giant" and report["implementation_commit"] == "a" * 40


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM adapter")
@pytest.mark.parametrize(
    "run_exit,smi_exit,memory", [(3, 0, ""), (0, 7, ""), (0, 0, "1, N/A"), (0, 0, "")]
)
def test_n4var_pm_streams_output_preserves_run_exit_and_offline_scope(
    tmp_path: Path,
    run_exit: int,
    smi_exit: int,
    memory: str,
) -> None:
    """Real child interpreter/stdout/stderr; Git and driver are labelled CPU doubles."""
    source = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text()
    source_root = tmp_path / ".tmp/worktrees/r3-bounded-drift/.tmp/calibration"
    source_root.mkdir(parents=True)
    for name in ("r3p-n4-pilot-cpu-freeze-20261008.json", "r3p-n4-cpu-profile-20261008.json"):
        (source_root / name).write_text("{}")
    driver = tmp_path / "python-driver.py"
    driver.write_text(
        "import json, os, sys\nfrom pathlib import Path\n"
        "entry = sys.argv[sys.argv.index('--entrypoint') + 1]\n"
        "print('CHILD stdout ' + entry)\nprint('CHILD stderr ' + entry, file=sys.stderr)\n"
        "assert sys.flags.isolated\n"
        "online = entry == 'bootstrap'\n"
        "assert os.environ['HF_HUB_OFFLINE'] == ('0' if online else '1')\n"
        "assert os.environ['TRANSFORMERS_OFFLINE'] == ('0' if online else '1')\n"
        "if entry == 'comparison':\n"
        "    assert sys.argv[sys.argv.index('--dtype') + 1] == 'bfloat16'\n"
        "    assert sys.argv[sys.argv.index('--allow-tf32') + 1] == 'true'\n"
        "if 'seal' in sys.argv:\n"
        "    Path(sys.argv[sys.argv.index('--output') + 1]).write_text('{}')\n"
        f"raise SystemExit({run_exit} if 'run' in sys.argv else 0)\n"
    )
    # Override only native tool selection and the launcher file in the scratch script.
    source = source.replace(
        "$py = Join-Path $project '.venv/Scripts/python.exe'", f"$py = '{sys.executable}'"
    )
    source = source.replace(
        "$launcher = Join-Path $gpuWt 'scripts/n4_isolated_launch.py'", f"$launcher = '{driver}'"
    )
    double = f"""
function git {{
    New-Item -ItemType Directory -Force (Join-Path $gpuWt 'configs/evaluation') | Out-Null
    @'
{{"model_variant":"giant",
"model_manifest":"configs/artifacts/test.json",
"model_manifest_sha256":"test"}}
'@ | Set-Content (Join-Path $gpuWt 'configs/evaluation/r3-n4-gpu-giant.json')
    $global:LASTEXITCODE = 0
}}
function nvidia-smi {{
    Write-Output '{memory}'
    $global:LASTEXITCODE = {smi_exit}
}}
"""
    source = source.replace("try {\n    Write-PmLog", double + "\ntry {\n    Write-PmLog", 1)
    script = tmp_path / "pm-double.ps1"
    script.write_text(source)
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [
            str(powershell),
            "-NoProfile",
            "-File",
            str(script),
            *pm_arguments(tmp_path),
            "-AllowTf32",
            "true",
            "-AllowDownload",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    log = tmp_path / ".tmp/calibration/run-giant-bfloat16-pm.log"
    text = log.read_text()
    assert "CHILD stdout bootstrap" in text and "CHILD stderr bootstrap" in text
    assert "CHILD stdout comparison" in text and "CHILD stderr comparison" in text
    assert f"PM Python exit code: {run_exit}" in text
    assert f"PM post-exit nvidia-smi exit code: {smi_exit}" in text
    assert result.returncode == (run_exit or (1 if smi_exit or memory else 0)), text
    if not (run_exit or smi_exit or memory):
        assert "CHILD stdout verify" in text and "PM post-exit no process memory: PASS" in text


@pytest.mark.parametrize("dtype", ["bfloat16", "float32"])
def test_n4var_giant_insufficient_memory_refuses_before_pilot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    library_double: Any,
    dtype: str,
) -> None:
    from image_correction import n4_gpu as gpu

    real_admission = gpu.admit_resources
    options = gpu_fixture(tmp_path, monkeypatch)
    code = options["code_root"]
    selected = metric.N4PilotSettings.model_validate_json(
        (ROOT / "configs/evaluation/r3-n4-gpu-giant.json").read_bytes()
    )
    selected = metric.select_precision(selected, dtype, None)
    options["dtype"] = dtype
    manifest = code / selected.model_manifest
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_bytes((ROOT / selected.model_manifest).read_bytes())
    options["output"] = code / f".tmp/calibration/test-giant-{dtype}-report.json"
    options["profile_path"].write_text(selected.model_dump_json())
    options["profile_sha256"] = sha(options["profile_path"].read_bytes())
    seal = json.loads(options["freeze_path"].read_bytes())
    seal.update(
        model_variant="giant",
        precision=metric.precision_binding(selected),
        variant_label=f"giant-{dtype}",
        profile_sha256=options["profile_sha256"],
        artifact_manifest_sha256=selected.model_manifest_sha256,
        gpu_resources=gpu.resource_policy(code, selected, dtype),
    )
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    monkeypatch.setattr(gpu, "admit_resources", real_admission)
    monkeypatch.setattr(gpu, "_torch", lambda: library_double[0])
    if dtype == "float32":
        library_double[0].cuda.mem_get_info = lambda: (8 * 1024**3, 8 * 1024**3)

    def forbidden(**kwargs: Any) -> Any:
        pytest.fail("resource refusal must precede pilot/model loading")

    monkeypatch.setattr(gpu, "run_pilot", forbidden)
    report = gpu.run_gpu(**options)
    assert report["status"] == "failed"
    assert report["resource_admission"] is None
    assert report["error"]["type"] == "CalibrationError"
    assert report["allocator_returned_to_baseline"] is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM adapter")
@pytest.mark.parametrize("variant", ["small", "base", "large", "giant", "all", "SMALL", "unknown"])
def test_n4var_pm_variant_validation(tmp_path: Path, variant: str) -> None:
    header = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text().split("# Invoke only", 1)[0]
    script = tmp_path / "parameters.ps1"
    script.write_text(header + "\nWrite-Output $Variant\n")
    result = run_pm(script, tmp_path, variant)
    if variant in {"all", "unknown", "SMALL"}:
        assert result.returncode != 0
    else:
        assert result.returncode == 0 and result.stdout.strip() == variant


@pytest.mark.parametrize(
    "change", [{"dtype": "float32"}, {"batch_size": 2}, {"global_long_side": 532}]
)
def test_n4var_giant_profile_refuses_incompatible_compute(change: dict[str, Any]) -> None:
    from image_correction import n4_gpu as gpu

    data = json.loads((ROOT / "configs/evaluation/r3-n4-gpu-giant.json").read_bytes())
    data.update(change)
    selected = metric.N4PilotSettings.model_validate_json(json.dumps(data))
    with pytest.raises(CalibrationError, match="resource profile"):
        gpu.resource_policy(ROOT, selected)


@pytest.mark.parametrize("variant", ["small", "base", "large", "giant"])
def test_n4var_resource_admission_pinned_variant_and_boundary(variant: str) -> None:
    from image_correction import n4_gpu as gpu

    selected = metric.N4PilotSettings.model_validate_json(
        (ROOT / f"configs/evaluation/r3-n4-gpu-{variant}.json").read_bytes()
    )
    policy = gpu.resource_policy(ROOT, selected)
    manifest = metric.approved_manifest(
        ROOT, selected.model_manifest, selected.model_manifest_sha256, variant
    )
    weights = next(
        item.size_bytes for item in manifest.files if item.filename == "model.safetensors"
    )
    assert weights is not None
    required = weights + policy["workspace_bytes_per_batch"] * selected.batch_size
    report = gpu.admit_resources(ROOT, selected, policy, required)
    assert report["required_free_bytes"] == required and report["peak_fit_verified"] is False
    with pytest.raises(CalibrationError, match="insufficient warmed free VRAM"):
        gpu.admit_resources(ROOT, selected, policy, required - 1)
    if variant == "giant":
        assert required == 6693489080 and required < 8 * 1024**3


@pytest.mark.parametrize("variant", ["small", "base", "large", "giant"])
def test_n4var_resource_config_nondefault_overrides(tmp_path: Path, variant: str) -> None:
    from image_correction import n4_gpu as gpu

    path = tmp_path / gpu.RESOURCE_PROFILE
    path.parent.mkdir(parents=True)
    data = json.loads((ROOT / gpu.RESOURCE_PROFILE).read_bytes())
    data[variant] = {
        "dtype": "float32",
        "max_batch_size": 3,
        "max_input_long_side": 532,
        "workspace_bytes_per_batch": 123456,
    }
    path.write_text(json.dumps(data))
    selected = profile(
        device="cuda", dtype="float32", model_variant=variant, batch_size=3, global_long_side=532
    )
    assert gpu.resource_policy(tmp_path, selected) == data[variant]
    data[variant]["workspace_bytes_per_batch"] = 0
    path.write_text(json.dumps(data))
    with pytest.raises(ValidationError):
        gpu.resource_policy(tmp_path, selected)


@given(st.integers(max_value=0))
def test_n4var_resource_budget_nonpositive_refused(value: int) -> None:
    from image_correction import n4_gpu as gpu

    with pytest.raises(ValidationError):
        gpu.GpuResourcePolicy(
            dtype="float16",
            max_batch_size=1,
            max_input_long_side=518,
            workspace_bytes_per_batch=value,
        )


def test_n4var_failure_path_postflight_drift_is_recorded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    events: list[str] = []

    def verify(*args: Any) -> dict[str, Any]:
        events.append("verify")
        if len(events) == 2:
            raise binding_module.N4BindingError("test-only postflight drift")
        return {"labelled_double": True}

    def fail() -> Any:
        raise RuntimeError("test-only pre-model setup failure")

    monkeypatch.setattr(gpu, "verify_execution", verify)
    monkeypatch.setattr(gpu, "_torch", fail)
    report = gpu.run_gpu(**options)
    assert events == ["verify", "verify"]
    assert report["status"] == "failed_release"
    assert report["error"]["type"] == "RuntimeError"
    assert report["cleanup_failures"] == [
        {"owner": "execution_postflight", "type": "N4BindingError"}
    ]
    assert report["release_error_reason"] == "owned release/postflight operation failed"
    assert json.loads(options["output"].read_bytes()) == report


def test_n4var_resource_seal_mismatch_refuses_before_torch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    seal = json.loads(options["freeze_path"].read_bytes())
    seal["gpu_resources"]["workspace_bytes_per_batch"] += 1
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())

    def forbidden() -> Any:
        pytest.fail("resource seal must be checked before torch/model loading")

    monkeypatch.setattr(gpu, "_torch", forbidden)
    report = gpu.run_gpu(**options)
    assert report["status"] == "failed"
    assert report["error"]["reason"] == "sealed GPU resource profile mismatch"


@pytest.fixture
def library_double(workspace_double: tuple[Any, dict[str, int], list[str]]) -> Any:
    """No CUDA calls: model library handles and allocator bytes are separate."""
    torch, state, events = workspace_double
    state["handles"] = 0
    state["leak"] = 0

    class TensorDouble:
        def transpose(self, *args: Any) -> TensorDouble:
            return self

        def __mul__(self, other: Any) -> TensorDouble:
            return self

    def operation(name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> TensorDouble:
            events.append(name)
            state.update(handles=38 * 1024**2, allocated=32 * 1024**2, reserved=32 * 1024**2)
            return TensorDouble()

        return call

    def zeros(shape: Any, *, device: str, dtype: Any) -> TensorDouble:
        assert device == "cuda" and dtype in {"float16 double", "float32 double", "bfloat16 double"}
        events.append(f"zeros:{shape}:{dtype}")
        return TensorDouble()

    def clear() -> None:
        events.append("workspaces")
        state["allocated"] = state["leak"]

    torch.zeros, torch.matmul = zeros, operation("matmul")
    torch.inference_mode = contextlib.nullcontext
    torch.float16, torch.float32 = "float16 double", "float32 double"
    torch.bfloat16 = "bfloat16 double"
    torch.nn = SimpleNamespace(
        functional=SimpleNamespace(
            **{name: operation(name) for name in ("linear", "conv2d", "layer_norm", "softmax")}
        )
    )
    torch._C._cuda_clearCublasWorkspaces = clear
    torch.cuda.mem_get_info = lambda: (
        128 * 1024**2 - state["handles"] - state["reserved"],
        128 * 1024**2,
    )
    return torch, state, events


@pytest.mark.parametrize("dtype", ["float16", "float32", "bfloat16"])
@pytest.mark.parametrize("variant", ["small", "base", "large", "giant"])
def test_fix2_warmup_separates_library_handles_from_allocator(
    library_double: Any, dtype: str, variant: str
) -> None:
    torch, state, events = library_double
    result = metric.warmup_cuda(torch, profile(device="cuda", dtype=dtype, model_variant=variant))
    assert result["pre"]["free_bytes"] - result["post"]["free_bytes"] == 38 * 1024**2
    assert result["post"]["allocated_bytes"] == result["post"]["reserved_bytes"] == 0
    assert result["model_loaded"] is False and result["dtype"] == dtype
    assert all(name in events for name in ("matmul", "linear", "conv2d", "layer_norm", "softmax"))
    assert events.index("workspaces") < events.index("empty")
    state.update(allocated=33554432, reserved=33554432)
    metric.release_cuda(torch)
    assert metric.cuda_memory(torch) == result["post"]


@pytest.mark.parametrize("stage", ["pre_allocated", "pre_reserved", "post_leak"])
def test_fix2_warmup_cannot_hide_allocator_ownership(library_double: Any, stage: str) -> None:
    torch, state, _ = library_double
    if stage == "pre_allocated":
        state["allocated"] = 1
    elif stage == "pre_reserved":
        state["reserved"] = 1
    else:
        state["leak"] = 1
    with pytest.raises(metric.N4ResourceError, match="allocator ownership"):
        metric.warmup_cuda(torch, profile(device="cuda"))


@pytest.mark.parametrize("later", ["threads", "workspace", "both"])
def test_fix2_close_cross_scope_first_interrupt(workspace_double: Any, later: str) -> None:
    torch, _, events = workspace_double
    first = KeyboardInterrupt("first move interrupt")

    def move(**kwargs: Any) -> None:
        events.append("move")
        raise first

    def fail() -> None:
        raise RuntimeError("later cleanup failure")

    backend = object.__new__(metric.LocalMetrics)
    backend.torch, backend.settings = torch, profile(device="cuda")
    backend.old_threads, backend.closed, backend.release = 8, False, {}
    backend.vram_before = metric.cuda_memory(torch)
    backend.model = SimpleNamespace(to=move)
    if later in {"threads", "both"}:
        torch.set_num_threads = lambda count: fail()
    if later in {"workspace", "both"}:
        torch._C._cuda_clearCublasWorkspaces = fail
    with pytest.raises(KeyboardInterrupt) as caught:
        backend.close()
    assert caught.value is first
    failures = caught.value.n4_cleanup_failures  # type: ignore[attr-defined]
    assert failures[0] == ("model_cpu", first)
    assert len(failures) >= 2 and "empty" in events
    assert not hasattr(backend, "model")


def test_fix2_pilot_cross_scope_first_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    first = KeyboardInterrupt("first extraction interrupt")
    events: list[str] = []

    class InterruptedDouble:
        def __init__(self, *args: Any) -> None:
            pass

        def extract(self, rgb: Any) -> Any:
            raise first

        def close(self) -> None:
            events.append("close")
            raise metric.N4ReleaseError("later release error")

    monkeypatch.setattr(pilot, "LocalMetrics", InterruptedDouble)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: [])
    with pytest.raises(KeyboardInterrupt) as caught:
        pilot.run_pilot(**options)
    assert caught.value is first and events == ["close"]
    assert first.n4_cleanup_failures[0][0] == "pilot_close"  # type: ignore[attr-defined]


def test_fix2_constructor_cross_scope_first_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace_double: Any
) -> None:
    torch, _, events = workspace_double
    first = KeyboardInterrupt("first load interrupt")

    def load(*args: Any, **kwargs: Any) -> None:
        raise first

    def fail() -> None:
        raise RuntimeError("later workspace error")

    torch.get_num_threads = lambda: 8
    torch.float32 = "labelled float32"
    torch._C._cuda_clearCublasWorkspaces = fail
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(Dinov2Model=SimpleNamespace(from_pretrained=load)),
    )
    monkeypatch.setitem(sys.modules, "pytorch_msssim", SimpleNamespace(ms_ssim=lambda *a: 1))
    monkeypatch.setattr(metric, "prerequisites", lambda *a: [])
    monkeypatch.setattr(
        metric, "approved_manifest", lambda *a: SimpleNamespace(destination="models/x")
    )
    monkeypatch.setattr(metric, "warmup_cuda", lambda *a: {"post": metric.cuda_memory(torch)})
    with pytest.raises(KeyboardInterrupt) as caught:
        metric.LocalMetrics(tmp_path, profile(device="cuda"))
    assert caught.value is first and "empty" in events and "threads:8" in events


def test_fix2_gpu_peak_interrupt_and_later_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace_double: Any
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    torch, _, events = workspace_double

    def peak() -> None:
        raise KeyboardInterrupt("first peak interrupt")

    def release() -> None:
        raise RuntimeError("later workspace error")

    torch.cuda.max_memory_allocated = peak
    torch._C._cuda_clearCublasWorkspaces = release
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="test-driver"))

    def run(**kwargs: Any) -> dict[str, Any]:
        report = {"experiment_status": "diagnostics_only", "items": [], "strata": []}
        kwargs["output"].write_text(json.dumps(report))
        return report

    monkeypatch.setattr(gpu, "run_pilot", run)
    report = gpu.run_gpu(**options)
    assert report["status"] == "failed_release" and report["error"]["type"] == "KeyboardInterrupt"
    assert (
        report["interrupt"] == "KeyboardInterrupt"
        and report["cleanup_failures"][0]["owner"] == "peak"
    )
    assert "empty" in events and report["vram_after"] is not None


@pytest.fixture
def binding_double(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Labelled Git blob/clean-tree double; no commits or project Git mutations."""
    files = {
        "src/image_correction/masking.py": (ROOT / "src/image_correction/masking.py").read_bytes(),
        "src/image_correction/extra.py": b"pass\n",
        "scripts/run.py": b"pass\n",
        "configs/evaluation/profile.json": b'{\n  "dtype": "float16"\n}\n',
    }
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    state = {"status": b"", "untracked": b""}
    tree = b""
    payload = b""
    for name, data in files.items():
        oid = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest().encode()
        tree += b"100644 blob " + oid + b"\t" + name.encode() + b"\0"
        payload += oid + b" blob " + str(len(data)).encode() + b"\n" + data + b"\n"

    def git(root: Path, *args: str) -> bytes:
        if args == ("rev-parse", "--show-toplevel"):
            return str(root).encode()
        return {
            "rev-parse": b"a" * 40,
            "status": state["status"],
            "ls-files": state["untracked"],
            "ls-tree": tree,
        }[args[0]]

    monkeypatch.setattr(binding_module, "_git", git)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=payload))
    return tmp_path, files, state


@pytest.mark.parametrize("attack", ["inverted_mask", "untracked", "modified", "commit", "map"])
def test_fix2_full_binding_refuses_class_attacks(binding_double: Any, attack: str) -> None:
    root, _, state = binding_double
    seal = {"gpu_execution": binding_module.execution_binding(root, "a" * 40)}
    assert "src/image_correction/extra.py" in seal["gpu_execution"]["files_sha256"]
    if attack == "inverted_mask":
        (root / "src/image_correction/masking.py").write_bytes(
            b"def decode(mask):\n    return ~mask\n"
        )
    elif attack == "untracked":
        state["untracked"] = b"src/image_correction/attack.py\n"
    elif attack == "modified":
        state["status"] = b" M configs/evaluation/profile.json\n"
    elif attack == "commit":
        seal["gpu_execution"]["implementation_commit"] = "b" * 40
    else:
        del seal["gpu_execution"]["files_sha256"]["src/image_correction/extra.py"]
    with pytest.raises(binding_module.N4BindingError):
        binding_module.verify_execution(root, seal)


def test_fix2_real_inverted_mask_attack_is_bound(
    binding_double: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import bounded_drift_calibration as calibration

    root, files, _ = binding_double
    seal = {"gpu_execution": binding_module.execution_binding(root, "a" * 40)}
    path = root / "src/image_correction/masking.py"
    attack = b"""
_original_validator = validate_mask_png
def validate_mask_png(png, *, width, height):
    original = _original_validator(png, width=width, height=height)
    with Image.open(io.BytesIO(original.png)) as image:
        inverse = ImageChops.invert(image.convert("L"))
        encoded = encode_binary_mask(inverse)
    return _original_validator(encoded, width=width, height=height)
"""
    path.write_bytes(files["src/image_correction/masking.py"] + attack)
    spec = importlib.util.spec_from_file_location("image_correction.masking_attack", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    assert module.__file__ is not None and Path(module.__file__) == path
    with Image.new("L", (4, 4), 0) as image, io.BytesIO() as stream:
        image.putpixel((0, 0), 255)
        image.save(stream, format="PNG")
        png = stream.getvalue()
    assert np.count_nonzero(calibration.decode_mask(png, width=4, height=4)) == 1
    monkeypatch.setattr(calibration, "validate_mask_png", module.validate_mask_png)
    assert np.count_nonzero(calibration.decode_mask(png, width=4, height=4)) == 15
    with pytest.raises(binding_module.N4BindingError, match=r"masking\.py"):
        binding_module.verify_execution(root, seal)


def test_fix2_committed_hashes_are_checkout_eol_independent(binding_double: Any) -> None:
    root, files, _ = binding_double
    original = binding_module.execution_binding(root, "a" * 40)
    for name, data in files.items():
        (root / name).write_bytes(data.replace(b"\n", b"\r\n"))
    assert binding_module.execution_binding(root, "a" * 40) == original
    name = "configs/evaluation/profile.json"
    assert binding_module.gpu_profile_bytes(root, Path(name), sha(files[name])) == files[name]


@pytest.mark.parametrize("target", ["primary_cpu_report", "prior_failed_gpu_report"])
@pytest.mark.parametrize("attack", ["missing", "changed", "wrong_identity"])
def test_fix2_predecessor_bytes_verified_before_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, attack: str
) -> None:
    frozen = "b" * 64
    predecessors = {}
    for name in ("primary_cpu_report", "prior_failed_gpu_report"):
        relative = f".tmp/canonical/{name}.json"
        data = json.dumps(
            {"freeze_sha256": frozen, "device": "cpu", "status": "failed_release"}
        ).encode()
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        predecessors[name] = (relative, sha(data))
    monkeypatch.setattr(binding_module, "PREDECESSORS", predecessors)
    assert binding_module.predecessor_binding(tmp_path, frozen)
    relative, _digest_value = predecessors[target]
    path = tmp_path / relative
    if attack == "missing":
        path.unlink()
    elif attack == "changed":
        # Keep every parsed identity unchanged: only the byte digest detects this.
        path.write_bytes(path.read_bytes() + b" \n")
    else:
        data = json.dumps({"device": "cuda", "status": "diagnostics_only"}).encode()
        path.write_bytes(data)
        predecessors[target] = (relative, sha(data))
    with pytest.raises((binding_module.N4BindingError, OSError)):
        binding_module.predecessor_binding(tmp_path, frozen)


def test_fix2_preimport_failure_records_binding_without_project_import(binding_double: Any) -> None:
    root, _, _ = binding_double
    seal: dict[str, Any] = {
        "base_commit": "archival-base",
        "gpu_execution": binding_module.execution_binding(root, "a" * 40),
    }
    path = root / "freeze.json"
    path.write_text(json.dumps(seal))
    del seal["gpu_execution"]["files_sha256"]["src/image_correction/extra.py"]
    path.write_text(json.dumps(seal))
    with pytest.raises(binding_module.N4BindingError):
        binding_module.preimport(
            [
                "run",
                "--code-root",
                str(root),
                "--implementation-commit",
                "a" * 40,
                "--freeze",
                str(path),
                "--freeze-sha256",
                sha(path.read_bytes()),
                "--output",
                ".tmp/calibration/failed.json",
            ],
            root,
        )
    report = json.loads((root / ".tmp/calibration/failed.json").read_bytes())
    assert report["status"] == "failed_binding" and report["model_loaded"] is False
    assert report["gpu_execution"] == seal["gpu_execution"] and report["observed_gpu_execution"]


def test_fix2_gpu_pilot_refuses_binding_before_prerequisites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = gpu_fixture(tmp_path, monkeypatch)
    del options["driver_timeout_seconds"]

    def refuse(*args: Any) -> Any:
        raise binding_module.N4BindingError("mask implementation changed")

    monkeypatch.setattr(pilot, "verify_execution", refuse)
    monkeypatch.setattr(
        pilot, "prerequisites", lambda *a: pytest.fail("binding must precede prerequisites")
    )
    with pytest.raises(binding_module.N4BindingError):
        pilot.run_pilot(**options, exploratory=True)


def test_fix2_pm_script_is_one_variant_with_after_exit_gate() -> None:
    script = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text()
    assert "$profile =" not in script.lower()
    assert "--detach $gpuWt $ImplementationCommit" in script
    assert "[ValidateSet('small','base','large','giant')]" in script
    assert "'configs/evaluation/r3-n4-gpu-' + $Variant + '.json'" in script
    assert script.index("$runExit = $ChildExit") < script.index("$processMemory = @(")
    assert "PM post-exit no process memory: PASS" in script
    assert "throw 'Post-exit process memory remains or is unmeasurable; stop'" in script
    assert "$env:CUDA_VISIBLE_DEVICES = [string]$VisibleGpuId" in script
    assert "'--driver-timeout-seconds', [string]$DriverTimeoutSeconds" in script


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PM script parameter adapter")
def test_fix2_pm_parameters_override_in_child_shell(tmp_path: Path) -> None:
    """Execute only the parameter header; no Git mutation, GPU or run command."""
    header = (ROOT / "scripts/n4_gpu_release_fix2.ps1").read_text().split("# Invoke only", 1)[0]
    script = tmp_path / "parameters-only.ps1"
    script.write_text(
        header + "\n@{root=$ProjectRoot; commit=$ImplementationCommit; "
        "worktree=$RunWorktree; timeout=$DriverTimeoutSeconds; "
        "gpu=$VisibleGpuId} | ConvertTo-Json\n"
    )
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [
            str(powershell),
            "-NoProfile",
            "-File",
            str(script),
            "-ProjectRoot",
            str(tmp_path),
            "-ImplementationCommit",
            "a" * 40,
            "-RunWorktree",
            str(tmp_path / "alternate"),
            "-Variant",
            "large",
            "-Dtype",
            "bfloat16",
            "-OutputLog",
            str(tmp_path / ".tmp/override.log"),
            "-ArtifactLockTimeoutSeconds",
            "0.4",
            "-ArtifactStaleLockSeconds",
            "1.2",
            "-DriverTimeoutSeconds",
            "0.7",
            "-VisibleGpuId",
            "3",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    values = json.loads(result.stdout)
    assert values == {
        "root": str(tmp_path),
        "commit": "a" * 40,
        "worktree": str(tmp_path / "alternate"),
        "timeout": 0.7,
        "gpu": 3,
    }


@pytest.mark.parametrize("residue", ["none", "device", "allocator"])
def test_fix2_gpu_warmed_baseline_remains_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, library_double: Any, residue: str
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    torch, state, _ = library_double
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    monkeypatch.setattr(gpu, "warmup_cuda", metric.warmup_cuda)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="test-driver"))

    def run(**kwargs: Any) -> dict[str, Any]:
        state.update(allocated=33554432, reserved=33554432)
        if residue == "device":
            state["handles"] += 1
        elif residue == "allocator":
            state["leak"] = 1
        report = {"experiment_status": "diagnostics_only", "items": [], "strata": []}
        kwargs["output"].write_text(json.dumps(report))
        return report

    monkeypatch.setattr(gpu, "run_pilot", run)
    report = gpu.run_gpu(**options)
    assert (
        report["warmup"]["pre"]["free_bytes"] - report["warmup"]["post"]["free_bytes"]
        == 38 * 1024**2
    )
    assert report["vram_before"] == report["warmup"]["post"]
    assert report["status"] == ("diagnostics_only" if residue == "none" else "failed_release")
    assert report["allocator_returned_to_baseline"] is (residue != "allocator")
    assert report["device_free_returned_to_baseline"] is (residue == "none")


def test_fix2_gpu_first_error_and_later_interrupt_both_retained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace_double: Any
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    torch, _, events = workspace_double

    def first(**kwargs: Any) -> Any:
        raise ValueError("first model error")

    def later() -> None:
        raise KeyboardInterrupt("later peak interrupt")

    torch.cuda.max_memory_allocated = later
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="test-driver"))
    monkeypatch.setattr(gpu, "run_pilot", first)
    report = gpu.run_gpu(**options)
    assert report["status"] == "failed_release" and report["error"]["type"] == "ValueError"
    assert report["interrupt"] == "KeyboardInterrupt" and "empty" in events


def test_fix2_gpu_failed_release_cli_is_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import n4_gpu as gpu

    monkeypatch.setattr(gpu, "execution_binding", lambda *a: {"test_only": True})
    monkeypatch.setattr(
        gpu, "run_gpu", lambda **kw: {"status": "failed_release", "variant": "small"}
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "n4",
            "run",
            *[
                part
                for name in (
                    "project-root",
                    "code-root",
                    "freeze",
                    "freeze-sha256",
                    "profile",
                    "profile-sha256",
                    "output",
                    "implementation-commit",
                )
                for part in ("--" + name, "unused")
            ],
            "--driver-timeout-seconds",
            "0.7",
        ],
    )
    assert gpu.main() == 3


def test_fix2_gpu_profile_accepts_crlf_with_committed_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace_double: Any
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    data = options["profile_path"].read_bytes()
    # Keep the seal/profile digest over LF bytes while materializing a CRLF checkout.
    decoded = json.loads(data)
    lf = (json.dumps(decoded, indent=2) + "\n").encode()
    options["profile_path"].write_bytes(lf.replace(b"\n", b"\r\n"))
    options["profile_sha256"] = sha(lf)
    seal = json.loads(options["freeze_path"].read_bytes())
    seal["profile_sha256"] = sha(lf)
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    torch, _, _ = workspace_double
    torch.cuda.is_available = lambda: False
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    assert gpu.run_gpu(**options)["status"] == "skipped_no_cuda"


@pytest.mark.parametrize("predecessor", ["primary_cpu_report", "prior_failed_gpu_report"])
def test_fix2_seal_verifies_predecessors_before_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, predecessor: str
) -> None:
    from image_correction import n4_gpu as gpu

    monkeypatch.setattr(gpu, "execution_binding", lambda *a: {"test_only": True})

    def refuse(*args: Any) -> Any:
        raise binding_module.N4BindingError("canonical predecessor digest mismatch: " + predecessor)

    monkeypatch.setattr(gpu, "predecessor_binding", refuse)
    monkeypatch.setattr(
        gpu, "approved_manifest", lambda *a: pytest.fail("predecessor gate is first")
    )
    with pytest.raises(binding_module.N4BindingError, match=predecessor):
        gpu.seal_gpu(
            project_root=tmp_path,
            code_root=tmp_path,
            implementation_commit="a" * 40,
            primary_freeze=Path("unread"),
            primary_freeze_sha256="b" * 64,
            primary_profile=Path("unread"),
            profile_path=Path("unread"),
            profile_sha256="b" * 64,
            output=Path("unwritten"),
        )


@pytest.mark.parametrize("field", list(json.loads(PROFILE.read_bytes())))
def test_every_setting_required(field: str) -> None:
    data = json.loads(PROFILE.read_bytes())
    del data[field]
    with pytest.raises(ValidationError):
        metric.N4PilotSettings.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    "key,value",
    [
        ("tile_px", 225),
        ("stride_px", 225),
        ("exterior_band_px", 0),
        ("max_native_long_side", 0),
        ("max_tiles", 0),
        ("global_long_side", 0),
        ("global_tile_quantile", 0),
        ("global_scene_quantile", 1.1),
        ("rgb_mean", [0, 0, 0]),
        ("rgb_std", [1, 1, 1]),
        ("norm_epsilon", 0),
        ("ms_range_tolerance", -1),
        ("ms_win_size", 12),
        ("ms_win_sigma", 0),
        ("ms_k", [0, 0.03]),
        ("ms_weights", [1]),
        ("device", "cuda:0"),
        ("batch_size", 0),
        ("model_variant", "unknown"),
        ("dtype", "float16"),
        ("cpu_threads", 0),
        ("max_image_pixels", 0),
        ("max_asset_bytes", 0),
        ("model_manifest", "models/manifest.json"),
        ("model_manifest_sha256", "X" * 64),
        ("attention_implementation", "sdpa"),
        ("model_cache_directory", "models/cache"),
        ("inference_authorized", "yes"),
        ("package_versions", {}),
        ("threshold", 0.5),
    ],
)
def test_setting_failures(key: str, value: Any) -> None:
    with pytest.raises((ValidationError, CalibrationError)):
        profile(**{key: value})


def test_grid_overrides_and_padding() -> None:
    assert metric.grid(100, 50, profile()) == ((0, 0),)
    assert metric.grid(350, 224, profile(stride_px=100)) == ((0, 0), (100, 0), (126, 0))
    assert len(metric.grid(448, 224, profile(tile_px=196, stride_px=196, ms_win_size=9))) == 6
    assert len(metric.grid(1536, 1024, profile())) == 117
    assert len(metric.grid(2048, 2048, profile())) == 324
    with pytest.raises(CalibrationError, match="side limit"):
        metric.grid(224, 225, profile(max_native_long_side=224))
    with pytest.raises(CalibrationError, match="count limit"):
        metric.grid(448, 448, profile(max_tiles=1))
    rgb = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)
    padded = metric.crop(rgb, 0, 0, 224)
    assert np.array_equal(padded[-1, -1], rgb[-1, -1])
    assert np.array_equal(padded[:2, :3], rgb)


@given(st.floats(min_value=-1e3, max_value=1e3, allow_nan=False, allow_infinity=False))
def test_identity_property(value: float) -> None:
    tokens = np.array([[1, value], [2, value]], dtype=np.float64)
    assert np.array_equal(metric.cosine_distance(tokens, tokens.copy(), 1e-12), [0, 0])


@given(st.integers(0, 254), st.integers(1, 255))
@settings(max_examples=24)
def test_injected_change_monotonic_property(base: int, increase: int) -> None:
    # Monotonicity is an angular/pixel-double invariant, not a claim about learned DINO.
    low, high = sorted((base, min(255, base + increase)))
    source = np.zeros((224, 224, 3), dtype=np.uint8)
    scores = [
        metric.primary_scores(
            source, np.full_like(source, v), support(), profile(), synthetic_features
        )
        for v in (low, high)
    ]
    for name in ("D_far", "D_band"):
        assert scores[1][name] >= scores[0][name]
        if high > 0:
            assert scores[1][name] > 0


@given(st.integers(40, 85), st.integers(1, 30), st.integers(4, 24))
@settings(max_examples=24)
def test_mask_containment_property(start: int, size: int, band: int) -> None:
    mask = np.zeros((224, 224), dtype=np.bool_)
    mask[start : start + size, start : start + size] = True
    try:
        tokens = metric.token_regions(mask, profile(exterior_band_px=band))
    except CalibrationError as error:
        assert "no far/band tokens" in str(error)
        return
    for token in tokens:
        if token.region in ("far", "band"):
            assert token.real_pixels == 196 and token.mask_pixels == 0
            assert not mask[token.y : token.y + 14, token.x : token.x + 14].any()
            if token.region == "far":
                assert token.band_pixels == 0


def test_inside_only_patch_double_and_coverage() -> None:
    source = np.zeros((224, 224, 3), dtype=np.uint8)
    candidate = source.copy()
    candidate[support()] = 255
    scores = metric.primary_scores(source, candidate, support(), profile(), synthetic_features)
    assert scores["D_far"] == scores["D_band"] == 0
    assert any(t["distance"] > 0 for t in scores["tokens"] if t["mask_pixels"] > 0)
    assert all(c["covered"] + c["omitted"] == c["pixels"] for c in scores["coverage"].values())
    assert metric.token_regions(support(), profile(exterior_band_px=28)) != metric.token_regions(
        support(), profile()
    )


@pytest.mark.parametrize("kind", ["empty", "full", "nonbinary"])
def test_unscorable_mask(kind: str) -> None:
    mask = (
        np.ones((224, 224), dtype=np.bool_)
        if kind == "full"
        else np.zeros((224, 224), dtype=np.bool_)
    )
    if kind == "nonbinary":
        mask = mask.astype(np.uint8)
    with pytest.raises(CalibrationError):
        metric.token_regions(mask, profile())


@pytest.mark.parametrize(
    "tokens", [np.zeros((1, 2)), np.array([[np.nan, 1]]), np.array([[np.inf, 1]]), np.empty((0, 2))]
)
def test_invalid_tokens(tokens: metric.FloatArray) -> None:
    with pytest.raises(CalibrationError):
        metric.cosine_distance(tokens, tokens, 1e-12)


def test_cosine_range_and_norm_override() -> None:
    source = np.array([[1.0, 0]])
    assert metric.cosine_distance(source, -source, 1e-12).tolist() == [1.0]
    with pytest.raises(CalibrationError, match="near-zero"):
        metric.cosine_distance(source, source, 2)
    with pytest.raises(CalibrationError, match="shape"):
        metric.cosine_distance(source, np.ones((2, 2)), 1e-12)


def test_auxiliary_absence_does_not_veto() -> None:
    rgb = np.zeros((224, 224, 3), dtype=np.uint8)
    scores = metric.primary_scores(rgb, rgb, support(), profile(), synthetic_features)

    def forbidden(*args: Any) -> float:
        pytest.fail("no protected crop must never invoke MS")

    auxiliary = metric.protected_ms(rgb, rgb, support(), profile(), forbidden)
    assert scores["D_far"] == 0 and auxiliary["M_out"] is None
    assert auxiliary["ms_status"] == "not_applicable"


def test_protected_crop_containment_and_tolerance() -> None:
    rgb = np.zeros((224, 448, 3), dtype=np.uint8)
    mask = np.zeros(rgb.shape[:2], dtype=np.bool_)
    mask[:, :224] = True
    changed = rgb.copy()
    changed[mask] = 255

    def measure(left: metric.RGBArray, right: metric.RGBArray) -> float:
        assert np.array_equal(left, right)
        return 1.0000001

    result = metric.protected_ms(rgb, changed, mask, profile(), measure)
    assert result["M_out"] == 0 and result["covered_pixels"] == 224**2
    assert result["crops"][0]["raw_ms_ssim"] > 1
    with pytest.raises(CalibrationError):
        metric.protected_ms(rgb, rgb, mask, profile(ms_range_tolerance=0), measure)
    for raw in (float("nan"), 1.1, -0.1):
        with pytest.raises(CalibrationError):
            metric.ms_drift(raw, 1e-6)


def test_real_ms_package_cpu_identity_and_override() -> None:
    # CPU library calculation on generated data; no DINO model construction.
    import torch

    backend = object.__new__(metric.LocalMetrics)
    from pytorch_msssim import ms_ssim  # type: ignore[import-untyped]

    backend.torch, backend.ms_ssim, backend.settings = torch, ms_ssim, profile()
    previous = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        rgb = np.random.default_rng(3).integers(0, 255, (224, 224, 3), dtype=np.uint8)
        assert backend.ms(rgb, rgb) == pytest.approx(1)
        changed = rgb.copy()
        changed[:, :30] = 0
        baseline = backend.ms(rgb, changed)
        backend.settings = profile(
            ms_win_size=9, ms_win_sigma=2, ms_k=[0.02, 0.04], ms_weights=[0.1, 0.2, 0.2, 0.2, 0.3]
        )
        assert backend.ms(rgb, changed) != baseline
    finally:
        torch.set_num_threads(previous)


def test_global_identity_quantile_and_resize_override() -> None:
    rgb = np.zeros((50, 100, 3), dtype=np.uint8)
    scores = metric.global_scores(rgb, rgb, profile(global_long_side=112), synthetic_features)
    assert scores["D_global_tile"] == scores["D_global_scene"] == 0
    assert scores["scene_real_size"] == (112, 56)
    assert metric.nearest_rank([0, 0.1, 1], 0.5) == 0.1
    assert metric.nearest_rank([0, 0.1, 1], 0.95) == 1
    for values in ([], [float("nan")], [2.0]):
        with pytest.raises(CalibrationError):
            metric.nearest_rank(values, 0.95)
    rgb = np.zeros((224, 224, 3), dtype=np.uint8)
    changed = rgb.copy()
    changed[:, 112:] = 255
    high = metric.global_scores(rgb, changed, profile(global_long_side=112), synthetic_features)
    low = metric.global_scores(
        rgb,
        changed,
        profile(global_long_side=112, global_tile_quantile=0.1, global_scene_quantile=0.1),
        synthetic_features,
    )
    assert high["D_global_tile"] > low["D_global_tile"]
    assert high["D_global_scene"] > low["D_global_scene"]


def test_decode_limits_colour_and_canvas() -> None:
    def encoded(mode: str) -> bytes:
        stream = io.BytesIO()
        Image.new(mode, (14, 14)).save(stream, format="PNG")
        return stream.getvalue()

    data = encoded("RGB")
    assert metric.decode_rgb(data, profile()).shape == (14, 14, 3)
    for data_, config in (
        (data, profile(max_image_pixels=100)),
        (data, profile(max_asset_bytes=1)),
        (encoded("RGBA"), profile()),
    ):
        with pytest.raises(CalibrationError):
            metric.decode_rgb(data_, config)
    with pytest.raises(CalibrationError, match="canvas"):
        metric.primary_scores(
            np.zeros((224, 224, 3), dtype=np.uint8),
            np.zeros((224, 225, 3), dtype=np.uint8),
            support(),
            profile(),
            synthetic_features,
        )


def archive(root: Path, count: int = 2, data: dict[str, bytes] | None = None) -> dict[str, Any]:
    """Small synthetic historical-label namespace, deliberately not N3's 36 registry."""
    root.mkdir(parents=True, exist_ok=True)
    for name in ("source", "raw", "mask", "request"):
        root.joinpath(name + ".blob").write_bytes(data[name] if data else name.encode())
    rows = []
    for index in range(count):
        row = dict.fromkeys(CSV_COLUMNS, "")
        row.update(
            item_id=f"tiny-{index}",
            group="test",
            case=str(index),
            route="flux2-klein-images-edit",
            role="native_raw",
            edit_request="test",
            global_edit="no",
            label_question=LOCAL_LABEL_QUESTION,
            held_out_3_seen="yes",
            split="calibration",
        )
        for asset, name in (
            ("source", "source"),
            ("output", "raw"),
            ("raw", "raw"),
            ("mask", "mask"),
            ("edit_request_evidence", "request"),
        ):
            row[asset + "_path"] = name + ".blob"
            row[asset + "_sha256"] = sha(root.joinpath(name + ".blob").read_bytes())
        rows.append(row)

    def write_csv(path: str, records: list[dict[str, str]], columns: tuple[str, ...]) -> None:
        with root.joinpath(path).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(records)

    write_csv("canonical.csv", rows, CSV_COLUMNS)
    package = sha(root.joinpath("canonical.csv").read_bytes())
    for index, row in enumerate(rows):
        row.update(label="good" if index == 0 else "bad", package_id=package)
    write_csv("returned.csv", rows, (*CSV_COLUMNS, "package_id"))
    items = [{**row, "global_edit": False, "held_out_3_seen": True} for row in rows]
    manifest = {
        "schema_version": LABEL_PACKAGE_SCHEMA_VERSION,
        "package_id": package,
        "labels_csv_sha256": package,
        "label_questions": LABEL_QUESTIONS,
        "items": items,
    }
    root.joinpath("manifest.json").write_text(json.dumps(manifest))
    n3 = {
        "package_id": package,
        "returned_sha256": sha(root.joinpath("returned.csv").read_bytes()),
        "manifest_sha256": sha(root.joinpath("manifest.json").read_bytes()),
    }
    root.joinpath("n3.json").write_text(json.dumps(n3))
    return {
        "schema_version": pilot.FREEZE_SCHEMA,
        "mode": "archive_calibration_only",
        "thresholds": None,
        "held_out": "not_run",
        "qualifying_fit": "insufficient_sample",
        "rows": [{"item_id": r["item_id"], "row_sha256": pilot.row_digest(r)} for r in rows],
        "inputs": {
            name: {"path": path, "sha256": sha(root.joinpath(path).read_bytes())}
            for name, path in (
                ("canonical_csv", "canonical.csv"),
                ("returned_csv", "returned.csv"),
                ("manifest", "manifest.json"),
                ("n3_report", "n3.json"),
            )
        },
    }


def test_generic_archive_ingestion(tmp_path: Path) -> None:
    freeze = archive(tmp_path, 3)
    rows, assets = pilot.ingest_archive(tmp_path, freeze, profile())
    assert len(rows) == 3 and len(assets) == 4


@pytest.mark.parametrize(
    "attack", ["row_order", "row_hash", "asset", "path", "manifest", "threshold", "input", "size"]
)
def test_archive_binding_failures(tmp_path: Path, attack: str) -> None:
    freeze = archive(tmp_path)
    config = profile()
    if attack == "row_order":
        freeze["rows"].reverse()
    elif attack == "row_hash":
        freeze["rows"][0]["row_sha256"] = "0" * 64
    elif attack == "asset":
        tmp_path.joinpath("raw.blob").write_bytes(b"tampered")
    elif attack == "path":
        freeze["inputs"]["canonical_csv"]["path"] = ".secrets/no-read"
    elif attack == "manifest":
        tmp_path.joinpath("manifest.json").write_text("{}")
    elif attack == "threshold":
        freeze["thresholds"] = {"far": 1}
    elif attack == "input":
        del freeze["inputs"]["n3_report"]
    else:
        config = profile(max_asset_bytes=1)
    with pytest.raises(CalibrationError):
        pilot.ingest_archive(tmp_path, freeze, config)


def test_strict_csv_and_ranks() -> None:
    for data in (b"", b"item_id\na\na\n", b'item_id\n"a\n', b"item_id\na,b\n"):
        with pytest.raises(CalibrationError):
            pilot.read_csv(data, ("item_id",))
    assert pilot.rank_summary([0, 0.5], [0.5])["pairwise_bad_greater"] == 0.75
    assert pilot.rank_summary([], [1])["pairwise_bad_greater"] is None
    summary = pilot.summarize(
        [
            {"route": "a", "role": "raw", "eligibility": "diagnostic", "label": "good", "D_far": 0},
            {"route": "b", "role": "raw", "eligibility": "diagnostic", "label": "bad", "D_far": 1},
        ]
    )
    assert len(summary) == 2
    assert all(s["metrics"]["D_far"]["pairwise_bad_greater"] is None for s in summary)


def pending_manifest(root: Path, variant: str) -> str:
    """Test-owned incomplete metadata, independent of PM-completed manifests."""
    name = f"configs/artifacts/dinov2-{variant}.json"
    data = json.loads((ROOT / name).read_bytes())
    data["revision"] = None
    for entry in data["files"]:
        entry.update(sha256=None, size_bytes=None)
    destination = root / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(data))
    return name


def test_manifest_metadata_pending_and_prerequisites(tmp_path: Path) -> None:
    name = pending_manifest(tmp_path, "base")
    with pytest.raises(CalibrationError, match="PM metadata"):
        metric.approved_manifest(tmp_path, name, None, "base")
    reasons = metric.prerequisites(
        ROOT, profile(inference_authorized=False, model_manifest_sha256=None)
    )
    assert "metric_model_inference_not_authorized" in reasons
    assert "approved_dino_manifest_digest_not_supplied" in reasons
    versions = profile().package_versions | {"numpy": "wrong-version"}
    assert "package_unavailable_or_mismatched:numpy" in metric.prerequisites(
        ROOT, profile(package_versions=versions, model_manifest_sha256=None)
    )


@pytest.mark.parametrize("variant", ["small", "base", "large", "giant"])
def test_manifest_verified_before_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    """Test-owned byte closure and patched weight identity; never real DINO artifacts."""
    width, layers, heads = metric.ARCHITECTURES[variant]
    manifest_path = (
        profile().model_manifest
        if variant == "small"
        else f"configs/artifacts/dinov2-{variant}.json"
    )
    config = {
        "model_type": "dinov2",
        "hidden_size": width,
        "patch_size": 14,
        "num_hidden_layers": layers,
        "num_attention_heads": heads,
    }
    files = {
        "config.json": json.dumps(config).encode(),
        "model.safetensors": b"synthetic-only",
        "preprocessor_config.json": json.dumps(
            {"image_mean": list(profile().rgb_mean), "image_std": list(profile().rgb_std)}
        ).encode(),
    }
    monkeypatch.setattr(metric, "WEIGHT_SHA256", sha(files["model.safetensors"]))
    template = json.loads(ROOT.joinpath(manifest_path).read_bytes())
    if variant != "small":
        template["revision"] = "1" * 40
    for entry in template["files"]:
        data = files[entry["filename"]]
        entry.update(sha256=sha(data), size_bytes=len(data))
    location = tmp_path / manifest_path
    location.parent.mkdir(parents=True)
    location.write_text(json.dumps(template))
    snapshot = tmp_path / template["destination"]
    snapshot.mkdir(parents=True)
    for name, data in files.items():
        snapshot.joinpath(name).write_bytes(data)
    snapshot.joinpath(".artifact-manifest.json").write_text(json.dumps(template))
    config_ = profile(
        model_variant=variant,
        model_manifest=manifest_path,
        model_manifest_sha256=sha(location.read_bytes()),
    )
    assert metric.prerequisites(tmp_path, config_) == []
    snapshot.joinpath("model.safetensors").write_bytes(b"bad")
    with pytest.raises(ArtifactVerificationError):
        metric.prerequisites(tmp_path, config_)
    template["repository"] = "other/model"
    location.write_text(json.dumps(template))
    with pytest.raises(CalibrationError, match="identity"):
        metric.approved_manifest(tmp_path, manifest_path, None, variant)


def test_backend_options_cpu_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch
    from transformers import Dinov2Model

    observed: dict[str, Any] = {}

    class SyntheticModel:
        def to(self, **kwargs: Any) -> SyntheticModel:
            observed["to"] = kwargs
            return self

        def eval(self) -> SyntheticModel:
            observed["eval"] = True
            return self

        def __call__(self, *, pixel_values: Any) -> Any:
            observed["input"] = pixel_values
            assert not torch.is_grad_enabled()
            return SimpleNamespace(last_hidden_state=torch.ones((1, 257, 384)))

    def load(path: str, **kwargs: Any) -> Any:
        observed["load"] = kwargs
        return SyntheticModel()

    monkeypatch.setattr(metric, "prerequisites", lambda *args: [])
    monkeypatch.setattr(
        metric, "approved_manifest", lambda *args: SimpleNamespace(destination="models/synthetic")
    )
    monkeypatch.setattr(Dinov2Model, "from_pretrained", load)
    previous = torch.get_num_threads()
    backend = metric.LocalMetrics(ROOT, profile(cpu_threads=2))
    try:
        assert torch.get_num_threads() == 2
        tokens = backend.extract(np.full((224, 224, 3), 128, dtype=np.uint8))
        assert tokens.shape == (256, 384)
        assert observed["load"] == {
            "local_files_only": True,
            "use_safetensors": True,
            "attn_implementation": "eager",
            "cache_dir": str(ROOT / ".cache/n4-pilot"),
            "dtype": torch.float32,
        }
        assert observed["to"] == {"device": "cpu", "dtype": torch.float32}
        assert observed["eval"] is True
        expected = (128 / 255 - torch.tensor(profile().rgb_mean)) / torch.tensor(profile().rgb_std)
        assert torch.allclose(observed["input"][0, :, 0, 0], expected)
    finally:
        backend.close()
        backend.close()
    assert not hasattr(backend, "model") and torch.get_num_threads() == previous

    def failed(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(Dinov2Model, "from_pretrained", failed)
    with pytest.raises(KeyboardInterrupt):
        metric.LocalMetrics(ROOT, profile(cpu_threads=2))
    assert torch.get_num_threads() == previous


def report_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    root, code = tmp_path / "archive", tmp_path / "code"
    rgb = np.zeros((224, 448, 3), dtype=np.uint8)
    mask = np.zeros((224, 448), dtype=np.uint8)
    mask[84:140, 84:140] = 255
    payload = {"request": b"synthetic request"}
    for name, pixels in (("source", rgb), ("raw", rgb), ("mask", mask)):
        stream = io.BytesIO()
        Image.fromarray(pixels).save(stream, format="PNG")
        payload[name] = stream.getvalue()
    freeze = archive(root, data=payload)
    for name in (
        *pilot.CODE_FILES,
        profile().model_manifest,
        "tasks/R3_N4_PREREGISTRATION_DRAFT.md",
        "tasks/R3_N4_PREREG_REVIEW_2_GEMINI.md",
    ):
        path = code / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic closure")
    config_path = code / "configs/evaluation/r3-n4-archive-pilot.json"
    config_path.write_bytes(PROFILE.read_bytes())
    freeze.update(
        stage="ready_for_cpu_pilot",
        base_commit="synthetic-base",
        profile_sha256=sha(config_path.read_bytes()),
        preregistration_sha256=sha(b"synthetic closure"),
        review_sha256=sha(b"synthetic closure"),
    )
    freeze_path = code / "freeze.json"
    freeze_path.write_text(json.dumps(freeze))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="synthetic-base"))
    return {
        "project_root": root,
        "code_root": code,
        "freeze_path": freeze_path,
        "freeze_sha256": sha(freeze_path.read_bytes()),
        "profile_path": config_path,
        "profile_sha256": sha(config_path.read_bytes()),
        "output": code / ".tmp/calibration/report.json",
    }


def test_report_lifecycle_immutability_and_single_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    events = []

    class SyntheticBackend:
        def __init__(self, *args: Any) -> None:
            events.append("load")

        def extract(self, rgb: metric.RGBArray) -> metric.FloatArray:
            return synthetic_features(rgb)

        def ms(self, *args: Any) -> float:
            raise RuntimeError("synthetic auxiliary failure")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(pilot, "LocalMetrics", SyntheticBackend)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: [])
    report = pilot.run_pilot(**options)
    assert events == ["load", "close"]
    assert report["row_count"] == 2 and report["thresholds"] is None
    assert report["held_out"] == "not_run" and report["adopted"] is False
    assert all(
        item["ms_status"] == "unavailable" and item["D_far"] == 0 for item in report["items"]
    )
    assert report["qualifying_fit"] == "insufficient_sample"
    assert (options["code_root"] / report["attempt_record"]).exists()
    with pytest.raises(CalibrationError, match="never overwrite"):
        pilot.run_pilot(**options)
    # Removing a report cannot grant another scoring attempt.
    options["output"].unlink()
    options["output"] = options["output"].with_name("different-output.json")
    with pytest.raises(FileExistsError):
        pilot.run_pilot(**options)
    assert events == ["load", "close"]


def test_report_build_freeze_and_stale_profile_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    seal = json.loads(options["freeze_path"].read_bytes())
    seal["stage"] = "decision173_build_only"
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    with pytest.raises(CalibrationError, match="build-only"):
        pilot.run_pilot(**options)
    assert not options["output"].exists()
    seal["profile_sha256"] = "0" * 64
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    with pytest.raises(CalibrationError, match="profile mismatch"):
        pilot.run_pilot(**options)


def test_report_missing_prerequisites_no_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: ["synthetic missing artifact"])
    monkeypatch.setattr(pilot, "LocalMetrics", lambda *a: pytest.fail("backend must not load"))
    report = pilot.run_pilot(**options)
    assert report["experiment_status"] == "not_run"
    assert all(item["D_far"] is None for item in report["items"])


def test_bootstrap_cli_pending_metadata_refuses_without_network(tmp_path: Path) -> None:
    name = pending_manifest(tmp_path, "base")
    environment = dict(
        os.environ,
        PYTHONPATH=(ROOT / "src").as_posix(),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/n4_artifact_bootstrap.py"),
            "--project-root",
            str(ROOT),
            "--code-root",
            str(tmp_path),
            "--manifest",
            name,
            "--variant",
            "base",
            "--lock-timeout-seconds",
            "60",
            "--stale-lock-seconds",
            "600",
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 2 and "PM metadata required" in result.stderr


def test_bootstrap_policy_and_lock_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location(
        "n4_bootstrap_test", ROOT / "scripts/n4_artifact_bootstrap.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    observed: dict[str, Any] = {}
    monkeypatch.setattr(
        module, "approved_manifest", lambda *a: SimpleNamespace(destination="models/synthetic")
    )

    def ensure(self: Any, manifest: Any) -> Any:
        observed.update(
            enabled=self.policy.enabled,
            wait=self.lock_timeout_seconds,
            stale=self.stale_lock_seconds,
        )
        return SimpleNamespace(manifest_sha256="0" * 64, downloaded=True)

    monkeypatch.setattr(module.ArtifactBootstrapper, "ensure", ensure)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bootstrap",
            "--project-root",
            str(ROOT),
            "--code-root",
            str(ROOT),
            "--manifest",
            profile().model_manifest,
            "--variant",
            "small",
            "--lock-timeout-seconds",
            "0.5",
            "--stale-lock-seconds",
            "75",
            "--allow-download",
        ],
    )
    assert module.main() == 0
    assert observed == {"enabled": True, "wait": 0.5, "stale": 75.0}


def test_report_primary_failure_cleanup_and_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    events = []

    class FailingSyntheticBackend:
        def __init__(self, *args: Any) -> None:
            pass

        def extract(self, rgb: metric.RGBArray) -> metric.FloatArray:
            raise RuntimeError("synthetic token failure")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(pilot, "LocalMetrics", FailingSyntheticBackend)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: [])
    report = pilot.run_pilot(**options)
    assert events == ["close"]
    assert all(
        item["primary_outcome"] == "unverifiable" and item["D_far"] is None
        for item in report["items"]
    )


# Decision 174 tests use only labelled CPU tensors and CUDA bookkeeping doubles.
@pytest.mark.parametrize(
    "variant,width", [("small", 384), ("base", 768), ("large", 1024), ("giant", 1536)]
)
def test_size_configuration_and_width_double(variant: str, width: int) -> None:
    cfg = profile(model_variant=variant, device="cuda", dtype="float16", batch_size=3)
    assert metric.ARCHITECTURES[cfg.model_variant][0] == width
    assert cfg.batch_size == 3
    assert profile(device="cuda", dtype="float32").dtype == "float32"


@given(st.integers(min_value=-1000, max_value=0))
def test_batch_validation_property(value: int) -> None:
    with pytest.raises(ValidationError):
        profile(batch_size=value)


def test_cpu_batching_override_and_cleanup_double(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch
    from transformers import Dinov2Model

    observed: list[int] = []

    class BatchDouble:
        def to(self, **kwargs: Any) -> BatchDouble:
            return self

        def eval(self) -> BatchDouble:
            return self

        def __call__(self, *, pixel_values: Any) -> Any:
            observed.append(pixel_values.shape[0])
            return SimpleNamespace(last_hidden_state=torch.ones((pixel_values.shape[0], 257, 384)))

    monkeypatch.setattr(metric, "prerequisites", lambda *args: [])
    monkeypatch.setattr(
        metric, "approved_manifest", lambda *args: SimpleNamespace(destination="models/test")
    )
    monkeypatch.setattr(Dinov2Model, "from_pretrained", lambda *a, **k: BatchDouble())
    backend = metric.LocalMetrics(ROOT, profile(batch_size=3))
    pixels = np.full((224, 448, 3), 128, dtype=np.uint8)
    mask = np.zeros((224, 448), dtype=np.bool_)
    mask[84:140, 84:140] = True
    try:
        values = metric.primary_scores(
            pixels, pixels.copy(), mask, backend.settings, backend.extract
        )
        assert values["D_far"] == 0 and observed == [3, 3]
        with pytest.raises(CalibrationError, match="batch size"):
            backend.extract_many([pixels] * 4)
        with pytest.raises(CalibrationError, match="matching image shapes"):
            backend.extract_many([pixels, pixels[:, :224]])
    finally:
        backend.close()
    with pytest.raises(CalibrationError, match="closed"):
        backend.extract(pixels)


@pytest.mark.parametrize("failure", [None, "load", "transfer", "forward", "interrupt", "oom"])
@pytest.mark.parametrize("dtype", ["float16", "float32", "bfloat16"])
def test_cuda_lifecycle_and_dtype_double(
    monkeypatch: pytest.MonkeyPatch, failure: str | None, dtype: str
) -> None:
    """No CUDA tensor is created: all device requests are intercepted onto CPU."""
    import torch
    from transformers import Dinov2Model

    memory = {"allocated": 0, "reserved": 0}
    workspace = {"bytes": 0}
    events: list[str] = []
    requested: list[dict[str, Any]] = []
    previous = torch.get_num_threads()
    original_to, original_tensor = torch.Tensor.to, torch.tensor
    tensor_dtype = getattr(torch, dtype)

    def cpu_to(self: Any, *args: Any, **kwargs: Any) -> Any:
        requested.append(dict(kwargs))
        if kwargs.get("device") == "cuda":
            kwargs = kwargs | {"device": "cpu"}
        return original_to(self, *args, **kwargs)

    def cpu_tensor(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("device") == "cuda":
            kwargs = kwargs | {"device": "cpu"}
        return original_tensor(*args, **kwargs)

    monkeypatch.setattr(metric, "warmup_cuda", lambda t, s: {"post": metric.cuda_memory(t)})
    monkeypatch.setattr(torch.Tensor, "to", cpu_to)
    monkeypatch.setattr(torch, "tensor", cpu_tensor)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 1)
    monkeypatch.setattr(torch.cuda, "is_bf16_supported", lambda **kw: True)
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: events.append("sync"))

    def empty_cache() -> None:
        events.append("empty")
        memory["reserved"] = memory["allocated"]

    def clear_workspaces() -> None:
        events.append("workspaces")
        memory["allocated"] -= workspace["bytes"]
        workspace["bytes"] = 0

    monkeypatch.setattr(torch.cuda, "empty_cache", empty_cache)
    monkeypatch.setattr(torch.cuda, "memory_allocated", lambda: memory["allocated"])
    monkeypatch.setattr(torch.cuda, "memory_reserved", lambda: memory["reserved"])
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda: (8000 - memory["reserved"], 8000))
    monkeypatch.setattr(torch._C, "_cuda_clearCublasWorkspaces", clear_workspaces, raising=False)
    monkeypatch.setattr(gc, "collect", lambda: events.append("gc"))
    monkeypatch.setattr(metric, "prerequisites", lambda *args: [])
    monkeypatch.setattr(
        metric, "approved_manifest", lambda *args: SimpleNamespace(destination="models/test")
    )

    class CudaDouble:
        def to(self, **kwargs: Any) -> CudaDouble:
            if kwargs["device"] == "cuda":
                assert kwargs["dtype"] == tensor_dtype
                workspace["bytes"] = 33554432
                memory.update(allocated=100 + workspace["bytes"], reserved=200 + workspace["bytes"])
                if failure == "transfer":
                    raise RuntimeError("test transfer failure")
            else:
                memory.update(allocated=workspace["bytes"], reserved=workspace["bytes"])
            return self

        def eval(self) -> CudaDouble:
            return self

        def __call__(self, *, pixel_values: Any) -> Any:
            assert pixel_values.device.type == "cpu" and pixel_values.dtype == tensor_dtype
            if failure == "forward":
                raise RuntimeError("test forward failure")
            if failure == "interrupt":
                raise KeyboardInterrupt
            if failure == "oom":
                raise torch.cuda.OutOfMemoryError("test-only OOM")
            return SimpleNamespace(last_hidden_state=torch.ones((2, 257, 768), dtype=tensor_dtype))

    def load(*args: Any, **kwargs: Any) -> CudaDouble:
        assert kwargs["local_files_only"] is True and kwargs["dtype"] == tensor_dtype
        if failure == "load":
            workspace["bytes"] = 33554432
            memory.update(allocated=workspace["bytes"], reserved=workspace["bytes"])
            raise RuntimeError("test load failure")
        return CudaDouble()

    monkeypatch.setattr(Dinov2Model, "from_pretrained", load)
    backend = None
    try:
        backend = metric.LocalMetrics(
            ROOT,
            profile(device="cuda", dtype=dtype, batch_size=2, model_variant="base", cpu_threads=2),
        )
        tokens = backend.extract_many([np.zeros((224, 224, 3), dtype=np.uint8)] * 2)
        assert failure is None and len(tokens) == 2 and tokens[0].shape == (256, 768)
        assert any(v.get("device") == "cuda" and v.get("dtype") == tensor_dtype for v in requested)
    except (RuntimeError, KeyboardInterrupt, metric.N4ResourceError):
        assert failure is not None
    finally:
        if backend is not None:
            backend.close()
            backend.close()
            assert backend.release["allocator_returned_to_baseline"] is True
    assert memory == {"allocated": 0, "reserved": 0}
    assert torch.get_num_threads() == previous
    assert "gc" in events and "empty" in events


def gpu_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from image_correction import n4_gpu as gpu

    options = report_fixture(tmp_path, monkeypatch)
    resource_path = options["code_root"] / gpu.RESOURCE_PROFILE
    resource_path.parent.mkdir(parents=True, exist_ok=True)
    resource_path.write_bytes((ROOT / gpu.RESOURCE_PROFILE).read_bytes())
    monkeypatch.setattr(gpu, "admit_resources", lambda *a: {"labelled_double": True})
    binding = {
        "implementation_commit": "synthetic-base",
        "files_sha256": {
            "src/image_correction/n4_gpu.py": "b" * 64,
            "src/image_correction/masking.py": "c" * 64,
        },
        "code_state_sha256": "d" * 64,
    }
    monkeypatch.setattr(gpu, "verify_execution", lambda *a: binding)
    monkeypatch.setattr(pilot, "verify_execution", lambda *a: binding)
    monkeypatch.setattr(
        gpu,
        "warmup_cuda",
        lambda torch, settings: {
            "pre": metric.cuda_memory(torch),
            "post": metric.cuda_memory(torch),
            "model_loaded": False,
        },
    )
    settings = profile(device="cuda", dtype="bfloat16", batch_size=2)
    options["output"] = options["code_root"] / ".tmp/calibration/test-small-bfloat16-report.json"
    options["profile_path"].write_text(settings.model_dump_json())
    options["profile_sha256"] = sha(options["profile_path"].read_bytes())
    seal = json.loads(options["freeze_path"].read_bytes())
    seal.update(
        stage="ready_for_gpu_comparison",
        gpu_execution=binding,
        continuation_protocol="n4-gpu-continuation-v3",
        precision=metric.precision_binding(settings),
        variant_label="small-bfloat16",
        profile_sha256=options["profile_sha256"],
        model_variant="small",
        exploratory=True,
        selected=False,
        promoted=False,
        model_revision=metric.MODEL_REVISION,
        model_repository=metric.MODEL_REPOSITORY,
        artifact_manifest_sha256=settings.model_manifest_sha256,
        gpu_resources=gpu.resource_policy(options["code_root"], settings),
    )
    options["freeze_path"].write_text(json.dumps(seal))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    return options | {"driver_timeout_seconds": 0.7}


@pytest.mark.parametrize(
    "outcome",
    ["success", "no_cuda", "two_devices", "failure", "interrupt", "release", "device_release"],
)
def test_gpu_reporting_lifecycle_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    from image_correction import n4_gpu as gpu

    options = gpu_fixture(tmp_path, monkeypatch)
    events: list[str] = []
    state = {"after": False}
    cuda = SimpleNamespace(
        is_bf16_supported=lambda **kw: True,
        is_available=lambda: outcome != "no_cuda",
        device_count=lambda: 2 if outcome == "two_devices" else 1,
        synchronize=lambda: events.append("sync"),
        empty_cache=lambda: events.append("empty"),
        mem_get_info=lambda: (
            7000 if outcome == "device_release" and state["after"] else 7900,
            8000,
        ),
        memory_allocated=lambda: 100 if outcome == "release" and state["after"] else 0,
        memory_reserved=lambda: 100 if outcome == "release" and state["after"] else 0,
        max_memory_allocated=lambda: 200,
        max_memory_reserved=lambda: 300,
        reset_peak_memory_stats=lambda: events.append("reset"),
        get_device_name=lambda: "labelled GPU double",
    )
    monkeypatch.setattr(
        gpu,
        "_torch",
        lambda: SimpleNamespace(
            cuda=cuda,
            backends=SimpleNamespace(
                cuda=SimpleNamespace(matmul=SimpleNamespace(allow_tf32=False)),
                cudnn=SimpleNamespace(allow_tf32=True),
            ),
            _C=SimpleNamespace(_cuda_clearCublasWorkspaces=lambda: events.append("workspaces")),
            __version__="test",
            version=SimpleNamespace(cuda="test"),
        ),
    )
    monkeypatch.setattr(gc, "collect", lambda: events.append("gc"))

    def driver(*a: Any, **kwargs: Any) -> Any:
        assert kwargs["timeout"] == 0.7
        return SimpleNamespace(stdout="test-driver\n")

    monkeypatch.setattr(subprocess, "run", driver)

    def run(**kwargs: Any) -> dict[str, Any]:
        events.append("model")
        assert kwargs["exploratory"] is True
        state["after"] = True
        if outcome == "failure":
            raise RuntimeError("labelled runtime failure")
        if outcome == "interrupt":
            raise KeyboardInterrupt
        report = {"experiment_status": "diagnostics_only", "items": [], "strata": []}
        kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
        kwargs["output"].write_text(json.dumps(report))
        return report

    monkeypatch.setattr(gpu, "run_pilot", run)
    report = gpu.run_gpu(**options)
    assert (
        report["selected"] is False
        and report["promoted"] is False
        and report["held_out"] == "not_run"
    )
    if outcome in {"no_cuda", "two_devices"}:
        assert "model" not in events and report["vram_before"] is None
        assert report["status"] == ("skipped_no_cuda" if outcome == "no_cuda" else "failed")
    else:
        assert report["environment"]["driver"] == "test-driver"
        assert report["vram_peak"] == {"allocated_bytes": 200, "reserved_bytes": 300}
        assert "gc" in events and "empty" in events
        assert (
            report["status"]
            == {
                "success": "diagnostics_only",
                "failure": "failed",
                "interrupt": "interrupted",
                "release": "failed_release",
                "device_release": "failed_release",
            }[outcome]
        )
        assert report["allocator_returned_to_baseline"] is (outcome != "release")
        assert report["device_free_returned_to_baseline"] is (outcome != "device_release")
    options["output"] = options["output"].with_name("different-small-bfloat16-report.json")
    with pytest.raises(FileExistsError):
        gpu.run_gpu(**options)


@pytest.mark.parametrize("dtype", ["float32", "float16", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
def test_gpu_seal_definitions_and_digest_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dtype: str, allow_tf32: bool
) -> None:
    from image_correction import n4_gpu as gpu

    root = tmp_path
    resource_path = root / gpu.RESOURCE_PROFILE
    resource_path.parent.mkdir(parents=True, exist_ok=True)
    resource_path.write_bytes((ROOT / gpu.RESOURCE_PROFILE).read_bytes())
    monkeypatch.setattr(gpu, "execution_binding", lambda *a: {"implementation_commit": "a" * 40})
    monkeypatch.setattr(gpu, "predecessor_binding", lambda *a: {"test_only": True})
    primary = profile().model_dump(mode="json")
    primary_path = root / "primary-profile.json"
    primary_path.write_text(json.dumps(primary))
    freeze = {"stage": "ready_for_cpu_pilot", "profile_sha256": sha(primary_path.read_bytes())}
    freeze_path = root / "primary.json"
    freeze_path.write_text(json.dumps(freeze))
    selected = profile(device="cuda", dtype="bfloat16", batch_size=2)
    selected_path = root / "profile.json"
    selected_path.write_text(selected.model_dump_json())
    monkeypatch.setattr(
        gpu,
        "approved_manifest",
        lambda *a: SimpleNamespace(
            repository="facebook/dinov2-small", revision=metric.MODEL_REVISION
        ),
    )
    options: dict[str, Any] = {
        "code_root": root,
        "project_root": root,
        "implementation_commit": "a" * 40,
        "primary_freeze": freeze_path,
        "primary_freeze_sha256": sha(freeze_path.read_bytes()),
        "primary_profile": primary_path,
        "profile_path": selected_path,
        "profile_sha256": sha(selected_path.read_bytes()),
        "output": root / f".tmp/calibration/test-small-{dtype}-seal.json",
        "dtype": dtype,
        "allow_tf32": allow_tf32,
    }
    seal = gpu.seal_gpu(**options)
    assert seal["promoted"] is False and seal["model_revision"] == metric.MODEL_REVISION
    assert seal["precision"] == metric.precision_binding(
        metric.select_precision(selected, dtype, allow_tf32)
    )
    assert seal["gpu_resources"]["dtype"] == dtype
    assert metric.N4PilotSettings.model_validate_json(selected_path.read_bytes()) == selected
    options["output"] = options["output"].with_name(f"changed-small-{dtype}-seal.json")
    selected_path.write_text(
        profile(device="cuda", dtype="float16", global_tile_quantile=0.5).model_dump_json()
    )
    options["profile_sha256"] = sha(selected_path.read_bytes())
    with pytest.raises(CalibrationError, match="metric definitions"):
        gpu.seal_gpu(**options)
    options["profile_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        gpu.seal_gpu(**options)


@pytest.mark.parametrize("variant", ["base", "large", "giant"])
def test_exploratory_null_manifest_refuses_before_use(tmp_path: Path, variant: str) -> None:
    name = pending_manifest(tmp_path, variant)
    data = json.loads((tmp_path / name).read_bytes())
    assert data["revision"] is None
    assert all(entry["sha256"] is None and entry["size_bytes"] is None for entry in data["files"])
    with pytest.raises(CalibrationError, match="PM metadata"):
        metric.approved_manifest(tmp_path, name, None, variant)


@pytest.mark.parametrize(
    "change", [{"device": "cuda"}, {"batch_size": 2}, {"model_variant": "base"}]
)
def test_registered_cpu_seal_cannot_authorize_exploration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    options["profile_path"].write_text(profile(**change).model_dump_json())
    options["profile_sha256"] = sha(options["profile_path"].read_bytes())
    freeze = json.loads(options["freeze_path"].read_bytes())
    freeze["profile_sha256"] = options["profile_sha256"]
    options["freeze_path"].write_text(json.dumps(freeze))
    options["freeze_sha256"] = sha(options["freeze_path"].read_bytes())
    with pytest.raises(CalibrationError, match="registered primary"):
        pilot.run_pilot(**options)


def test_resource_failure_stops_rows_and_closes_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = report_fixture(tmp_path, monkeypatch)
    events: list[str] = []

    class ResourceDouble:
        def __init__(self, *args: Any) -> None:
            pass

        def extract(self, rgb: metric.RGBArray) -> metric.FloatArray:
            events.append("extract")
            raise metric.N4ResourceError("test-only out of memory")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(pilot, "LocalMetrics", ResourceDouble)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: [])
    with pytest.raises(metric.N4ResourceError):
        pilot.run_pilot(**options)
    assert events == ["extract", "close"] and not options["output"].exists()


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_gpu_driver_deadline_validation(timeout: float) -> None:
    from image_correction import n4_gpu as gpu

    with pytest.raises(CalibrationError, match="driver timeout"):
        gpu.run_gpu(
            project_root=ROOT,
            code_root=ROOT,
            freeze_path=Path("unused"),
            freeze_sha256="0" * 64,
            profile_path=PROFILE,
            profile_sha256="0" * 64,
            output=Path("unused"),
            driver_timeout_seconds=timeout,
        )


@pytest.mark.parametrize("stale_identity", [False, True])
def test_exploratory_pilot_identity_and_code_closure_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stale_identity: bool
) -> None:
    options = gpu_fixture(tmp_path, monkeypatch)
    del options["driver_timeout_seconds"]
    for path in ("src/image_correction/n4_gpu.py", "scripts/n4_gpu_comparison.py"):
        location = options["code_root"] / path
        location.parent.mkdir(parents=True, exist_ok=True)
        location.write_bytes(b"labelled test-only closure")
    events: list[str] = []

    class ExploratoryDouble:
        def __init__(self, *args: Any) -> None:
            events.append("load")

        def extract(self, rgb: metric.RGBArray) -> metric.FloatArray:
            return synthetic_features(rgb)

        def ms(self, *args: Any) -> float:
            return 1.0

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(pilot, "LocalMetrics", ExploratoryDouble)
    monkeypatch.setattr(pilot, "prerequisites", lambda *a: [])
    monkeypatch.setattr(
        pilot,
        "approved_manifest",
        lambda *a: SimpleNamespace(
            repository=metric.MODEL_REPOSITORY,
            revision="2" * 40 if stale_identity else metric.MODEL_REVISION,
        ),
    )
    if stale_identity:
        with pytest.raises(CalibrationError, match="artifact identity"):
            pilot.run_pilot(**options, exploratory=True)
        assert not events
    else:
        report = pilot.run_pilot(**options, exploratory=True)
        assert report["device"] == "cuda" and report["exploratory"] is True
        assert report["model_revision"] == metric.MODEL_REVISION
        assert "src/image_correction/n4_gpu.py" in report["code_files_sha256"]
        assert report["selected"] is False and report["promoted"] is False
        assert events == ["load", "close"]


@pytest.fixture
def workspace_double(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Any, dict[str, int], list[str]]:
    """CPU-only torch double: empty_cache cannot free a live BLAS workspace."""
    state = {"allocated": 0, "reserved": 0}
    events: list[str] = []

    def clear() -> None:
        events.append("workspaces")
        state["allocated"] = 0

    def empty() -> None:
        events.append("empty")
        state["reserved"] = state["allocated"]

    cuda = SimpleNamespace(
        synchronize=lambda: events.append("sync"),
        empty_cache=empty,
        memory_allocated=lambda: state["allocated"],
        memory_reserved=lambda: state["reserved"],
        mem_get_info=lambda: (128 * 1024**2 - state["reserved"], 128 * 1024**2),
        is_available=lambda: True,
        device_count=lambda: 1,
        is_bf16_supported=lambda **kw: True,
        reset_peak_memory_stats=lambda: None,
        max_memory_allocated=lambda: 64 * 1024**2,
        max_memory_reserved=lambda: 64 * 1024**2,
        get_device_name=lambda: "CPU workspace double",
    )
    torch = SimpleNamespace(
        cuda=cuda,
        backends=SimpleNamespace(
            cuda=SimpleNamespace(matmul=SimpleNamespace(allow_tf32=False)),
            cudnn=SimpleNamespace(allow_tf32=True),
        ),
        _C=SimpleNamespace(_cuda_clearCublasWorkspaces=clear),
        set_num_threads=lambda count: events.append(f"threads:{count}"),
        __version__="CPU double",
        version=SimpleNamespace(cuda="CPU double"),
    )
    monkeypatch.setattr(gc, "collect", lambda: events.append("gc"))
    return torch, state, events


@pytest.mark.parametrize("transfer_error", [None, RuntimeError, KeyboardInterrupt])
def test_close_releases_live_workspace_double(
    workspace_double: tuple[Any, dict[str, int], list[str]],
    transfer_error: type[BaseException] | None,
) -> None:
    torch, state, events = workspace_double
    backend = object.__new__(metric.LocalMetrics)
    backend.torch, backend.settings = torch, profile(device="cuda", dtype="float16")
    backend.old_threads, backend.closed, backend.release = 8, False, {}
    backend.vram_before = metric.cuda_memory(torch)
    state.update(allocated=32 * 1024**2, reserved=32 * 1024**2)
    torch.cuda.empty_cache()
    assert state["allocated"] == state["reserved"] == 33554432
    events.clear()

    class ModelDouble:
        def to(self, *, device: str) -> None:
            assert device == "cpu"
            events.append("model_cpu")
            if transfer_error is not None:
                raise transfer_error("test-only transfer error")

    backend.model = ModelDouble()
    if transfer_error is None:
        backend.close()
    else:
        with pytest.raises(transfer_error, match="test-only transfer error"):
            backend.close()
    assert not hasattr(backend, "model")
    assert state == {"allocated": 0, "reserved": 0}
    assert events == ["model_cpu", "threads:8", "gc", "sync", "workspaces", "empty", "sync"]
    assert backend.release["allocator_returned_to_baseline"] is True
    backend.close()
    assert events.count("workspaces") == 1


@pytest.mark.parametrize(
    "fault", ["missing_C", "missing_api", "noncallable", "allocated", "reserved"]
)
def test_close_workspace_failure_remains_strict_double(
    workspace_double: tuple[Any, dict[str, int], list[str]], fault: str
) -> None:
    torch, state, events = workspace_double
    backend = object.__new__(metric.LocalMetrics)
    backend.torch, backend.settings = torch, profile(device="cuda")
    backend.old_threads, backend.closed, backend.release = 8, False, {}
    backend.vram_before = metric.cuda_memory(torch)
    state.update(allocated=33554432, reserved=33554432)
    if fault == "missing_C":
        del torch._C
    elif fault == "missing_api":
        del torch._C._cuda_clearCublasWorkspaces
    elif fault == "noncallable":
        torch._C._cuda_clearCublasWorkspaces = None
    elif fault == "allocated":
        torch._C._cuda_clearCublasWorkspaces = lambda: events.append("workspaces")
    else:
        torch.cuda.empty_cache = lambda: events.append("empty")
    api_missing = fault in {"missing_C", "missing_api", "noncallable"}
    error_type = metric.N4ReleaseError if api_missing else metric.N4ResourceError
    message = "_cuda_clearCublasWorkspaces" if api_missing else "did not return to baseline"
    with pytest.raises(error_type, match=message):
        backend.close()
    assert "threads:8" in events and "empty" in events
    if not api_missing:
        assert backend.release["allocator_returned_to_baseline"] is False
    else:
        assert backend.release["cleanup_failures"]
        assert backend.release["allocator_returned_to_baseline"] is False


@pytest.mark.parametrize("stage", ["collect", "synchronize", "workspaces", "empty_cache"])
@pytest.mark.parametrize("error_type", [RuntimeError, KeyboardInterrupt])
def test_workspace_release_attempts_all_owners_double(
    monkeypatch: pytest.MonkeyPatch,
    workspace_double: tuple[Any, dict[str, int], list[str]],
    stage: str,
    error_type: type[BaseException],
) -> None:
    torch, _, events = workspace_double
    interrupt = error_type("test-only release error")

    def fail() -> None:
        events.append("fault")
        raise interrupt

    if stage == "collect":
        monkeypatch.setattr(gc, "collect", fail)
    elif stage == "workspaces":
        torch._C._cuda_clearCublasWorkspaces = fail
    else:
        setattr(torch.cuda, stage, fail)
    with pytest.raises(
        KeyboardInterrupt if error_type is KeyboardInterrupt else metric.N4ReleaseError
    ) as caught:
        metric.release_cuda(torch)
    if error_type is KeyboardInterrupt:
        assert caught.value is interrupt
    else:
        assert caught.value.__cause__ is interrupt
    expected = ["gc", "sync", "workspaces", "empty"]
    expected[["collect", "synchronize", "workspaces", "empty_cache"].index(stage)] = "fault"
    assert events == expected


@pytest.mark.parametrize("outcome", ["success", "failure", "interrupt", "peak_interrupt"])
@pytest.mark.parametrize("release_fault", [None, "missing", "persist", "interrupt"])
def test_gpu_finally_releases_workspace_double(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    workspace_double: tuple[Any, dict[str, int], list[str]],
    outcome: str,
    release_fault: str | None,
) -> None:
    from image_correction import n4_gpu as gpu

    torch, state, events = workspace_double
    options = gpu_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(gpu, "_torch", lambda: torch)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="test-driver"))

    def interrupt() -> None:
        raise KeyboardInterrupt("test-only cleanup interrupt")

    def run(**kwargs: Any) -> dict[str, Any]:
        state.update(allocated=33554432, reserved=33554432)
        if release_fault == "missing":
            del torch._C._cuda_clearCublasWorkspaces
        elif release_fault == "persist":
            torch._C._cuda_clearCublasWorkspaces = lambda: events.append("workspaces")
        elif release_fault == "interrupt":
            torch.cuda.synchronize = interrupt
        if outcome == "failure":
            raise RuntimeError("test-only model failure")
        if outcome == "interrupt":
            raise KeyboardInterrupt("test-only model interrupt")
        if outcome == "peak_interrupt":
            torch.cuda.max_memory_allocated = interrupt
        report = {"experiment_status": "diagnostics_only", "items": [], "strata": []}
        kwargs["output"].write_text(json.dumps(report))
        return report

    monkeypatch.setattr(gpu, "run_pilot", run)
    report = gpu.run_gpu(**options)
    assert options["output"].exists() and json.loads(options["output"].read_bytes()) == report
    assert "gc" in events and "empty" in events
    if release_fault is not None or outcome == "peak_interrupt":
        assert report["status"] == "failed_release"
        if release_fault == "missing":
            assert any(
                "_cuda_clearCublasWorkspaces" in f["owner"] for f in report["cleanup_failures"]
            )
        elif release_fault == "persist" and outcome != "peak_interrupt":
            assert report["allocator_returned_to_baseline"] is False
            assert report["device_free_returned_to_baseline"] is False
        else:
            assert report["interrupt"] == "KeyboardInterrupt"
    else:
        assert (
            report["status"]
            == {"success": "diagnostics_only", "failure": "failed", "interrupt": "interrupted"}[
                outcome
            ]
        )
        assert report["allocator_returned_to_baseline"] is True
        assert report["device_free_returned_to_baseline"] is True
    if release_fault not in {"missing", "persist"}:
        assert state == {"allocated": 0, "reserved": 0}
        assert events.index("workspaces") < events.index("empty")
