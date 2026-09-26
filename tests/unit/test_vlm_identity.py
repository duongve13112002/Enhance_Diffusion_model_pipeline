"""CPU contract for the per-runtime Qwen3.5-2B weight identity (R2 WP12-A2 decisions 31-33).

Only configuration loading and pure functions are exercised: no vLLM or SGLang server,
model download, GPU or network call. Live use of the safetensors identity is not_run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.vlm_identity import (
    QWEN35_2B_SAFETENSORS_FILES,
    QWEN35_2B_SAFETENSORS_REPOSITORY,
    QWEN35_2B_SAFETENSORS_REVISION,
    expected_server_quantization_arguments,
)

_EXAMPLES = {
    "vllm": "configs/vlm-vllm.example.yaml",
    "sglang": "configs/vlm-sglang.example.yaml",
}
_GGUF_IDENTITY = {
    "required_weight_format": "gguf",
    "required_quantization_bits": 2,
    "quantization_variant": "UD-Q2_K_XL",
    "weight_quantization": None,
    "artifact_repository": None,
    "artifact_revision": None,
}


def _payload(project_root: Path, profile: str) -> dict[str, Any]:
    # ``exclude_unset`` keeps stage overrides partial, exactly as the profile wrote them.
    settings = load_runtime_settings(profile, project_root).settings
    return settings.model_dump(mode="python", exclude_unset=True)


@pytest.mark.parametrize("runtime", ["vllm", "sglang"])
def test_external_examples_declare_the_pinned_safetensors_identity(
    project_root: Path, runtime: str
) -> None:
    vision = load_runtime_settings(_EXAMPLES[runtime], project_root).settings.vision
    assert vision.runtime == runtime
    assert vision.required_weight_format == "safetensors"
    assert vision.required_quantization_bits == 16
    assert vision.quantization_variant is None
    assert vision.weight_quantization == "fp8"
    assert vision.artifact_repository == QWEN35_2B_SAFETENSORS_REPOSITORY == "Qwen/Qwen3.5-2B"
    assert vision.artifact_revision == QWEN35_2B_SAFETENSORS_REVISION
    # No local artifact is claimed for an external server.
    assert vision.gguf_model_path is None and vision.artifact_manifest_path is None


def test_fp8_maps_to_each_runtime_with_the_vision_tower_in_bf16(project_root: Path) -> None:
    vllm = load_runtime_settings(_EXAMPLES["vllm"], project_root).settings.vision
    arguments = vllm.expected_server_arguments()
    assert arguments[:3] == ("--quantization", "fp8_per_tensor", "--quantization-config")
    assert json.loads(arguments[3]) == {"ignore": ["visual.*"]}
    sglang = load_runtime_settings(_EXAMPLES["sglang"], project_root).settings.vision
    assert sglang.expected_server_arguments() == ("--quantization", "fp8")
    assert expected_server_quantization_arguments("vllm", "none") == ()
    assert expected_server_quantization_arguments("sglang", "none") == ()
    with pytest.raises(ValueError, match="only vLLM and SGLang"):
        expected_server_quantization_arguments("llama_cpp", "fp8")
    with pytest.raises(ValueError, match="not supported"):
        expected_server_quantization_arguments("vllm", "int4")  # type: ignore[arg-type]


@pytest.mark.parametrize("runtime", ["vllm", "sglang"])
def test_unquantized_override_loads_and_needs_no_server_arguments(
    project_root: Path, runtime: str
) -> None:
    payload = _payload(project_root, _EXAMPLES[runtime])
    payload["vision"]["weight_quantization"] = "none"
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision.weight_quantization == "none"
    assert vision.expected_server_arguments() == ()


@pytest.mark.parametrize("runtime", ["vllm", "sglang"])
def test_vllm_and_sglang_reject_the_gguf_identity(project_root: Path, runtime: str) -> None:
    payload = _payload(project_root, _EXAMPLES[runtime])
    payload["vision"].update(_GGUF_IDENTITY)
    with pytest.raises(ValueError, match="cannot serve the GGUF and mmproj identity"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"weight_quantization": None}, "requires an explicit weight_quantization"),
        ({"weight_quantization": "int8"}, "weight_quantization"),
        ({"required_quantization_bits": 2}, "bits do not match"),
        ({"required_quantization_bits": 8}, "safety invariant"),
        ({"quantization_variant": "UD-Q2_K_XL"}, "no GGUF quantization variant"),
        ({"artifact_revision": "0" * 40}, "pinned repository revision"),
        ({"artifact_repository": "someone/Qwen3.5-2B-FP8"}, "pinned repository revision"),
        ({"gguf_model_path": "./models/qwen35-2b/model.gguf"}, "cannot claim local artifacts"),
    ],
)
def test_safetensors_identity_fails_closed(
    project_root: Path, changes: dict[str, Any], message: str
) -> None:
    payload = _payload(project_root, _EXAMPLES["vllm"])
    payload["vision"].update(changes)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_llama_cpp_keeps_the_gguf_identity(project_root: Path) -> None:
    payload = _payload(project_root, "configs/dev.yaml")
    vision = RuntimeSettings.model_validate(payload).vision
    assert vision.required_weight_format == "gguf" and vision.weight_quantization is None
    assert vision.expected_server_arguments() == ()
    for changes, message in (
        ({"weight_quantization": "fp8"}, "cannot set a server weight quantization"),
        (
            {"required_weight_format": "safetensors", "required_quantization_bits": 16},
            "llama.cpp serves only the approved Qwen3.5-2B GGUF identity",
        ),
    ):
        changed = _payload(project_root, "configs/dev.yaml")
        changed["vision"].update(changes)
        with pytest.raises(ValueError, match=message):
            RuntimeSettings.model_validate(changed)


def test_profiles_written_before_the_key_still_load(project_root: Path) -> None:
    payload = _payload(project_root, "configs/dev.yaml")
    payload["vision"].pop("weight_quantization", None)
    assert RuntimeSettings.model_validate(payload).vision.weight_quantization is None
    payload = _payload(project_root, _EXAMPLES["vllm"])
    del payload["vision"]["weight_quantization"]
    with pytest.raises(ValueError, match="requires an explicit weight_quantization"):
        RuntimeSettings.model_validate(payload)


def test_pinned_file_table_matches_n038_addendum_a() -> None:
    paths = [item.path for item in QWEN35_2B_SAFETENSORS_FILES]
    assert len(paths) == len(set(paths)) == 13
    assert "generation_config.json" not in paths
    for item in QWEN35_2B_SAFETENSORS_FILES:
        pattern = r"[0-9a-f]{64}" if item.hash_kind == "sha256" else r"[0-9a-f]{40}"
        assert re.fullmatch(pattern, item.digest), item.path
        assert item.size_bytes > 0
    weights = [item for item in QWEN35_2B_SAFETENSORS_FILES if item.path.endswith(".safetensors")]
    assert [(item.size_bytes, item.hash_kind) for item in weights] == [(4_548_221_488, "sha256")]
    assert {item.path for item in QWEN35_2B_SAFETENSORS_FILES if not item.served} == {
        "LICENSE",
        "README.md",
        ".gitattributes",
    }
