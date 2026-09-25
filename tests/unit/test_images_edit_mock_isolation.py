"""The loopback Images Edit mocks stay test-only and no tracked profile can reach them (R2 WP7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from image_correction.config import load_runtime_settings
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_config_from_settings,
)

ROOT = Path(__file__).resolve().parents[2]
MOCK_MARKERS = ("images_edit_mocks", "tests.support", "tests/support", "ImagesEditMockServer")
ZERO_DIGEST = "0" * 64


def _runtime_sources() -> list[Path]:
    sources = [*sorted((ROOT / "src").rglob("*.py")), *sorted((ROOT / "scripts").rglob("*.py"))]
    sources.extend(sorted((ROOT / "configs").glob("*.yaml")))
    return sources


def test_no_runtime_module_script_or_profile_references_the_test_mocks() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in _runtime_sources()
        if any(marker in path.read_text(encoding="utf-8") for marker in MOCK_MARKERS)
    ]
    assert offenders == []


def _images_profiles() -> list[Path]:
    profiles = []
    for path in sorted((ROOT / "configs").glob("*.yaml")):
        if load_runtime_settings(path, ROOT).settings.editor.openai_images is not None:
            profiles.append(path)
    return profiles


def test_tracked_images_profiles_point_at_remote_https_placeholders_only() -> None:
    profiles = _images_profiles()
    assert {path.name for path in profiles} == {
        "external-openai-images.example.yaml",
        "external-sglang-qwen-image-2-1.example.yaml",
        "external-vllm-omni-flux2-klein.example.yaml",
        "external-vllm-omni-flux2-klein-9b.example.yaml",
    }
    for path in profiles:
        images = load_runtime_settings(path, ROOT).settings.editor.openai_images
        assert images is not None
        assert images.base_url.startswith("https://"), path.name
        assert ".example" in images.base_url, path.name
        assert "127.0.0.1" not in images.base_url and "localhost" not in images.base_url
        assert images.capability_evidence_sha256 == ZERO_DIGEST, path.name


@pytest.mark.parametrize(
    "profile",
    [
        "external-openai-images.example.yaml",
        "external-sglang-qwen-image-2-1.example.yaml",
        "external-vllm-omni-flux2-klein.example.yaml",
        "external-vllm-omni-flux2-klein-9b.example.yaml",
    ],
)
def test_example_profiles_cannot_build_an_adapter_without_real_evidence(profile: str) -> None:
    resolved = load_runtime_settings(ROOT / "configs" / profile, ROOT)
    with pytest.raises(ExternalServiceConfigurationError):
        openai_images_config_from_settings(resolved)
