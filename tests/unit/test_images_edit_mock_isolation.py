"""The loopback Images Edit and VLM chat mocks stay test-only; no tracked profile reaches them.

R2 WP7 added the Images Edit mocks; R2 WP10 added the vLLM and SGLang chat mocks.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from image_correction.config import load_runtime_settings
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_config_from_settings,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import (
    NONCOMPOSABLE_TRACKED_PROFILES,
    is_non_runtime,
    is_noncomposable,
)

ROOT = Path(__file__).resolve().parents[2]
MOCK_MARKERS = (
    "images_edit_mocks",
    "vlm_chat_mocks",
    "tests.support",
    "tests/support",
    "ImagesEditMockServer",
    "ChatCompletionsMockServer",
)
ZERO_DIGEST = "0" * 64


def _runtime_sources() -> list[Path]:
    sources = [*sorted((ROOT / "src").rglob("*.py")), *sorted((ROOT / "scripts").rglob("*.py"))]
    sources.extend(sorted(tracked_configs(ROOT, "*.yaml", recursive=False)))
    return sources


def test_no_runtime_module_script_or_profile_references_the_test_mocks() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in _runtime_sources()
        if any(marker in path.read_text(encoding="utf-8") for marker in MOCK_MARKERS)
    ]
    assert offenders == []


def _composable_profiles() -> list[Path]:
    # Registered refusals cannot load; their raw placeholders are checked separately.
    return [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml", recursive=False))
        if not is_noncomposable(str(path)) and not is_non_runtime(str(path))
    ]


def _images_profiles() -> list[Path]:
    profiles = []
    for path in _composable_profiles():
        if load_runtime_settings(path, ROOT).settings.editor.openai_images is not None:
            profiles.append(path)
    return profiles


def test_noncomposable_profiles_still_carry_only_remote_https_placeholders() -> None:
    for name in NONCOMPOSABLE_TRACKED_PROFILES:
        payload = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        for section in (payload["editor"].get("openai_images"), payload.get("vision")):
            if not section or section.get("deployment_mode") == "managed_local":
                continue
            assert section["base_url"].startswith("https://"), name
            assert ".example" in section["base_url"], name


def test_tracked_images_profiles_point_at_remote_https_placeholders_only() -> None:
    profiles = _images_profiles()
    assert {path.name for path in profiles} == {
        "external-openai-images.example.yaml",
        "external-vllm-omni-flux2-klein.example.yaml",
        "external-vllm-omni-flux2-klein-9b.example.yaml",
        "external-sglang-qwen-image-2-1.example.yaml",
    }
    for path in profiles:
        images = load_runtime_settings(path, ROOT).settings.editor.openai_images
        assert images is not None
        assert images.base_url.startswith("https://"), path.name
        assert ".example" in images.base_url, path.name
        assert "127.0.0.1" not in images.base_url and "localhost" not in images.base_url
        assert images.capability_evidence_sha256 == ZERO_DIGEST, path.name


def test_tracked_vlm_profiles_are_managed_loopback_or_remote_https_placeholders() -> None:
    external_runtimes = {}
    for path in _composable_profiles():
        vision = load_runtime_settings(path, ROOT).settings.vision
        if vision is None:
            continue
        if vision.deployment_mode == "managed_local":
            assert vision.runtime == "llama_cpp", path.name
            continue
        assert vision.base_url.startswith("https://"), path.name
        assert ".example" in vision.base_url, path.name
        assert "127.0.0.1" not in vision.base_url and "localhost" not in vision.base_url
        external_runtimes[path.name] = vision.runtime
    assert external_runtimes == {
        "external-qwen.example.yaml": "llama_cpp",
        "vlm-llamacpp.example.yaml": "llama_cpp",
        "vlm-sglang.example.yaml": "sglang",
        "vlm-vllm-served-model.example.yaml": "vllm",
        "vlm-vllm.example.yaml": "vllm",
    }


@pytest.mark.parametrize(
    "profile",
    [
        "external-openai-images.example.yaml",
        "external-vllm-omni-flux2-klein.example.yaml",
        "external-vllm-omni-flux2-klein-9b.example.yaml",
    ],
)
def test_example_profiles_cannot_build_an_adapter_without_real_evidence(profile: str) -> None:
    resolved = load_runtime_settings(ROOT / "configs" / profile, ROOT)
    with pytest.raises(ExternalServiceConfigurationError):
        openai_images_config_from_settings(resolved)
