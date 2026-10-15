"""Evidence isolation and DINO admission regressions; no models, GPU or sockets."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    load_runtime_settings,
)
from image_correction.config import (
    DinoSettings as DinoProfileShape,
)
from image_correction.dino_service import DinoService
from image_correction.dino_settings import (
    DinoSettings,
    load_dino_service_settings,
    require_dino_service_settings,
)
from image_correction.resource_settings import ResourceSettings
from tests.support.resource_profiles import gpu_resource_overrides
from tests.unit.test_dino_artifacts_backend import variant_settings
from tests.unit.test_dino_service import ROOT


@pytest.mark.parametrize("family", ["dinov2", "dinov3"])
@pytest.mark.parametrize("mode", ["native", "processor"])
@pytest.mark.parametrize("device", ["cpu", "cuda:0"])
def test_activation_refusal_discriminates_budget_and_processor_geometry(
    family: str, mode: str, device: str
) -> None:
    variant = (
        ("giant" if family == "dinov2" else "vitl16")
        if mode == "processor"
        else ("small" if family == "dinov2" else "vits16")
    )
    reference = variant_settings(family, variant)
    raw = reference.model_dump()
    raw["api"].update(max_concurrent_requests=2, max_request_bytes=1024, max_response_bytes=1024)
    patch = 14 if family == "dinov2" else 16  # Approved artifact geometry, test-only selection.
    raw.update(
        preprocessing_mode=mode,
        max_batch_size=64 if mode == "processor" else 2,
        max_queue_depth=2,
        max_images_per_request=1,
        max_image_pixels=patch**2 if mode == "processor" else (patch * 64) ** 2,
        max_patch_tokens=4096,
        **gpu_resource_overrides([] if device == "cpu" else [0], ram=128 << 20, vram=128 << 20),
    )
    if device != "cpu":
        raw["resources"]["ram_budget_bytes"] = 8 << 30
    # Deliberately separate admission from activation. CUDA host RAM exceeds
    # the envelope, so substituting it for VRAM must turn this refusal into a pass.
    tokens = (224 // patch) ** 2 if mode == "processor" else raw["max_patch_tokens"]
    estimate = reference.activation_bytes(raw["max_batch_size"], tokens)
    budget = raw["resources"]["ram_budget_bytes"] if device == "cpu" else 128 << 20
    assert estimate > budget
    # model_copy does not recursively validate the nested API and resources mappings.
    admission = reference.model_copy(
        update={
            **raw,
            "api": reference.api.model_validate(raw["api"]),
            "resources": ResourceSettings.model_validate(raw["resources"]),
        }
    )
    assert admission.admission_ram_bytes() < raw["resources"]["ram_budget_bytes"]
    if device != "cpu":
        assert estimate < raw["resources"]["ram_budget_bytes"]
    with pytest.raises(ValidationError, match=r"max_batch_size.*activation.*budget"):
        DinoSettings.model_validate(raw)
    if device == "cpu":
        raw["resources"]["ram_budget_bytes"] = estimate
    else:
        raw["resources"]["gpu_vram_budget_bytes"] = {0: estimate}
    assert DinoSettings.model_validate(raw).preprocessing_mode == mode


def write_profile(root: Path, **changes: Any) -> Path:
    raw = yaml.safe_load((ROOT / "configs/services/dino.example.yaml").read_text(encoding="utf-8"))
    raw["dino"].update(changes)
    path = root / "configs/dino.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "field,value",
    [
        ("model", "unapproved/repository"),
        ("revision", "0" * 40),
        ("manifest_sha256", "0" * 64),
        ("dimensions", 385),
        ("rgb_mean", [0.4851, 0.456, 0.406]),
        ("max_batch_size", 1),
    ],
)
def test_owned_loader_refuses_semantics_before_service_admission(
    tmp_path: Path, field: str, value: Any
) -> None:
    path = write_profile(tmp_path, **{field: value})
    shared = load_runtime_settings(path, tmp_path)
    assert isinstance(shared.settings.dino, DinoProfileShape)
    with pytest.raises(ConfigurationError, match="DINO service configuration") as refused:
        load_dino_service_settings(path, tmp_path)
    # The operator must see which DINO rule rejected the profile.
    assert isinstance(refused.value.__cause__, ValueError)
    with pytest.raises(ConfigurationError, match="validated service settings loader"):
        require_dino_service_settings(shared)
    assert shared.settings.dino is not None
    with pytest.raises(ValidationError):
        DinoService(shared.settings.dino, tmp_path)  # type: ignore[arg-type]


def test_owned_loader_preserves_values_and_resolved_context(tmp_path: Path) -> None:
    path = write_profile(tmp_path)
    shared = load_runtime_settings(path, tmp_path)
    owned = load_dino_service_settings(path, tmp_path)
    assert isinstance(require_dino_service_settings(owned), DinoSettings)
    assert owned.settings.model_dump() == shared.settings.model_dump()
    assert owned.config_path == shared.config_path
    assert owned.project_paths == shared.project_paths
    assert owned.credential_paths == shared.credential_paths
    assert owned.service_credential_root == shared.service_credential_root
    with pytest.raises(ConfigurationError, match="dino service kind"):
        load_dino_service_settings(path, tmp_path, "editor")


@pytest.mark.parametrize("entry", ["server", "smoke"])
def test_dino_entries_validate_before_environment_or_compute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    from image_correction import dino_server, dino_smoke

    module = dino_server if entry == "server" else dino_smoke
    path = write_profile(tmp_path, model="unapproved/repository")
    monkeypatch.setattr(
        module,
        "dino_environment",
        lambda *_: pytest.fail("invalid identity reached runtime environment"),
    )
    args = ["--project-root", str(tmp_path), "--config", str(path)]
    if entry == "smoke":
        args += [
            "--variants",
            "dinov2/small",
            "--images",
            "runs/absent.png",
            "--output",
            "runs/absent.json",
        ]
    with pytest.raises(ConfigurationError, match="DINO service configuration"):
        module.main(args)


def test_shared_diagnostic_cli_refuses_dino_command(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from image_correction import owned_service_diagnostics

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "diagnostic",
            "dino-serve",
            "--log",
            "runs/log",
            "--project-root",
            str(ROOT),
            "--config",
            "configs/services/dino.example.yaml",
        ],
    )
    with pytest.raises(SystemExit) as failure:
        owned_service_diagnostics.main()
    assert failure.value.code == 2
    assert "invalid choice: 'dino-serve'" in capsys.readouterr().err


def test_dino_diagnostics_validate_before_preflight_or_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import dino_diagnostics, owned_service_diagnostics

    path = write_profile(tmp_path, model="unapproved/repository")
    monkeypatch.setattr(
        owned_service_diagnostics,
        "preflight_credentials",
        lambda *_args, **_kwargs: pytest.fail("invalid identity reached credential preflight"),
    )
    monkeypatch.setattr(
        dino_diagnostics, "serve_main", lambda *_: pytest.fail("invalid identity reached launcher")
    )
    log = tmp_path / "runs/dino.log"
    assert (
        dino_diagnostics.main(
            ["--project-root", str(tmp_path), "--config", str(path), "--log", str(log)]
        )
        == 2
    )
    events = set(log.read_text(encoding="utf-8").splitlines())
    assert "startup_phase_configuration" in events
    assert "child_started" not in events
