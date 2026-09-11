from __future__ import annotations

from pathlib import Path

import pytest

import image_correction.config as config_module
from image_correction.config import (
    ConfigurationError,
    ExecutionSettings,
    ModelSetupSettings,
    PathSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)


def test_dev_configuration_resolves_without_reading_credentials(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    assert resolved.settings.schema_version == "0.5"
    assert resolved.settings.policy.preservation_mode == "pixel_exact"
    assert resolved.settings.execution.resource_residency == "unload_when_idle"
    assert resolved.credential_paths["huggingface"].name == "huggingface.token"
    assert resolved.credential_paths["gemini"].name == "gemini.api-key"
    assert resolved.component_paths["knowledge"].is_relative_to(project_root)
    assert resolved.settings.vision.artifact_revision == (
        "f6d5376be1edb4d416d56da11e5397a961aca8ae"
    )
    assert resolved.settings.vision.runtime_os == "windows"
    assert resolved.component_paths["vision_runtime_executable"].is_relative_to(project_root)


def test_config_rejects_path_outside_project(project_root: Path) -> None:
    settings = RuntimeSettings(profile="bad", paths=PathSettings(model_root="C:/outside"))

    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_component_model_path_outside_project(project_root: Path) -> None:
    settings = RuntimeSettings.model_validate(
        {
            "profile": "bad-component",
            "segmentation": {"model_path": "C:/outside/sam3"},
        }
    )

    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_download_without_network_permission() -> None:
    with pytest.raises(ValueError):
        ModelSetupSettings(download_missing=True, allow_network=False)


def test_config_rejects_gpu_count_mismatch() -> None:
    with pytest.raises(ValueError):
        ExecutionSettings(gpu_ids=(0,), gpu_count=2, max_gpu_workers=1)


def test_config_rejects_warm_pool() -> None:
    with pytest.raises(ValueError):
        ExecutionSettings(allow_warm_pool=True)  # type: ignore[arg-type]


def test_model_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {"schema_version": "0.5", "profile": "test", "unknown": True}
        )


def test_loader_rejects_config_outside_configs_directory(
    project_root: Path, project_tmp: Path
) -> None:
    config = project_tmp / "valid.yaml"
    config.write_text('schema_version: "0.5"\nprofile: test\n', encoding="utf-8")

    with pytest.raises(ValueError):
        load_runtime_settings(config, project_root)


def test_loader_applies_a_file_size_bound(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config_module, "MAX_CONFIG_BYTES", 10)

    with pytest.raises(ConfigurationError, match="size limit"):
        load_runtime_settings("configs/dev.yaml", project_root)


def test_resolved_path_maps_are_immutable(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    with pytest.raises(TypeError):
        resolved.managed_paths["model_root"] = project_root  # type: ignore[index]


@pytest.mark.parametrize(
    "payload",
    [
        {"profile": "strict", "policy": {"allow_cloud": "yes"}},
        {"profile": "strict", "policy": {"allow_global_edit": 1}},
        {"profile": "strict", "execution": {"gpu_count": True}},
        {"profile": "strict", "execution": {"allow_warm_pool": 0}},
        {"profile": "strict", "vision": {"thinking": 0}},
        {"profile": "strict", "segmentation": {"local_files_only": 1}},
    ],
)
def test_configuration_rejects_policy_type_coercion(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_linux_profile_uses_platform_specific_runtime_without_changing_contracts(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/linux-h200.yaml", project_root)

    assert resolved.settings.vision.runtime_os == "linux"
    assert resolved.settings.vision.runtime_accelerator == "cuda"
    assert resolved.settings.vision.runtime_executable_path is not None
    assert not resolved.settings.vision.runtime_executable_path.endswith(".exe")
    assert resolved.settings.schema_version == "0.5"


def test_external_qwen_profile_requires_https_and_opaque_service_key_path(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", project_root)

    assert resolved.settings.vision.deployment_mode == "external"
    assert resolved.settings.vision.base_url.startswith("https://")
    assert resolved.settings.vision.runtime_os is None
    assert resolved.settings.vision.server_device is None
    assert "vision_gguf" not in resolved.component_paths
    assert resolved.credential_paths["qwen_service"].name == "qwen-service.api-key"


def test_external_qwen_profile_rejects_insecure_or_unpinned_local_claims() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "profile": "bad-external",
                "vision": {
                    "deployment_mode": "external",
                    "base_url": "http://qwen.internal.example:8080/v1",
                    "allow_remote_endpoint": True,
                    "service_api_key_file": ".secrets/qwen-service.api-key",
                },
            }
        )


@pytest.mark.parametrize(
    "vision",
    [
        {"transport_retries": 1},
        {"image_min_tokens": 2_000, "image_max_tokens": 1_000},
        {"runtime_os": "windows", "runtime_accelerator": "rocm"},
    ],
)
def test_vision_profile_rejects_invalid_runtime_invariants(
    vision: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate({"profile": "invalid-vision", "vision": vision})


def test_cpu_vision_placement_is_authoritative() -> None:
    settings = RuntimeSettings.model_validate(
        {
            "profile": "cpu-qwen",
            "vision": {
                "placement": "cpu",
                "server_gpu_layers": 0,
                "server_device": None,
                "mmproj_offload": False,
            },
        }
    )
    assert settings.vision.server_gpu_layers == 0
    assert settings.vision.server_device is None
    assert settings.vision.mmproj_offload is False

    with pytest.raises(ValueError, match="cannot allocate GPU"):
        RuntimeSettings.model_validate({"profile": "bad-cpu-qwen", "vision": {"placement": "cpu"}})
