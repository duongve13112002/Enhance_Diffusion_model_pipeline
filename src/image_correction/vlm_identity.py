"""Approved Qwen3.5-2B weight identity for each VLM runtime (R2 WP12-A2, decisions 31-33).

llama.cpp serves the approved Unsloth GGUF plus its ``mmproj`` projector. Neither vLLM
v0.30.0 nor SGLang v0.5.20 can load that GGUF as a vision-language model (N038 parts A
and B), so both serve a separate pinned official safetensors identity instead
(N038 Addendum A). Online FP8 of that BF16 checkpoint keeps the vision tower in BF16 on
both runtimes: SGLang never passes a quantization config to it, and vLLM needs the
``fp8_per_tensor`` shorthand with an explicit ``visual.*`` ignore list (N038 Addenda B
and C).

These are declared expectations for an external server. No live vLLM or SGLang run
has been made; the operator of that server applies the arguments below.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from .vlm_runtime import VlmRuntime

VlmWeightFormat = Literal["gguf", "safetensors"]
VlmWeightQuantization = Literal["none", "fp8"]

# Artifact-bound: the only weight format each runtime may declare for Qwen3.5-2B.
RUNTIME_WEIGHT_FORMAT: dict[VlmRuntime, VlmWeightFormat] = {
    "llama_cpp": "gguf",
    "vllm": "safetensors",
    "sglang": "safetensors",
}
# Artifact-bound: bits of each approved identity (2-bit GGUF; BF16 safetensors).
WEIGHT_FORMAT_BITS: dict[VlmWeightFormat, int] = {"gguf": 2, "safetensors": 16}

# Artifact-bound: the official repository and the commit N038 Addendum A read.
QWEN35_2B_SAFETENSORS_REPOSITORY = "Qwen/Qwen3.5-2B"
QWEN35_2B_SAFETENSORS_REVISION = "15852e8c16360a2fea060d615a32b45270f8a8fc"


@dataclass(frozen=True, slots=True)
class PinnedHubFile:
    """One file of a pinned Hub revision, as the Hub tree API reported it (N038 A.3).

    ``sha256`` is the Git LFS content digest; ``git_blob_sha1`` is the Git object ID of
    a small non-LFS file. ``served`` marks the files vLLM and SGLang load.
    """

    path: str
    size_bytes: int
    hash_kind: Literal["sha256", "git_blob_sha1"]
    digest: str
    served: bool


# Artifact-bound: the complete tree of ``Qwen/Qwen3.5-2B`` at the pinned revision.
QWEN35_2B_SAFETENSORS_FILES: tuple[PinnedHubFile, ...] = (
    PinnedHubFile(
        "config.json", 2_908, "git_blob_sha1", "d30a15be1bbfd610f58ad80f1fbeb6778f58a80f", True
    ),
    PinnedHubFile(
        "model.safetensors-00001-of-00001.safetensors",
        4_548_221_488,
        "sha256",
        "aa33250c4fc64891ddfaba3a314fd9542ea371843c387178b425fbcc5ed680b1",
        True,
    ),
    PinnedHubFile(
        "model.safetensors.index.json",
        64_460,
        "git_blob_sha1",
        "69a41758e1138259916d08b99b56fada441fd502",
        True,
    ),
    PinnedHubFile(
        "tokenizer.json",
        12_807_982,
        "sha256",
        "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42",
        True,
    ),
    PinnedHubFile(
        "tokenizer_config.json",
        16_709,
        "git_blob_sha1",
        "fae3ce993e07c092ad024dde45e592379fde91bb",
        True,
    ),
    PinnedHubFile(
        "chat_template.jinja",
        7_755,
        "git_blob_sha1",
        "0ef09f214eaa6d9bca297988afc1454b5827b2c7",
        True,
    ),
    PinnedHubFile(
        "preprocessor_config.json",
        390,
        "git_blob_sha1",
        "2ea84a437d448ff71b08df68fdd949d5cc4ebb64",
        True,
    ),
    PinnedHubFile(
        "video_preprocessor_config.json",
        385,
        "git_blob_sha1",
        "3ba673a5ad7d4d13f54155ecd38b2a94a6dac8fe",
        True,
    ),
    PinnedHubFile(
        "vocab.json", 6_722_759, "git_blob_sha1", "0aa0ce0658d60ac4a5d609f4eadb0e8e43514176", True
    ),
    PinnedHubFile(
        "merges.txt", 3_353_259, "git_blob_sha1", "a494e019ca1502219fd0128658b979e5f05ae8e8", True
    ),
    PinnedHubFile(
        "LICENSE", 11_544, "git_blob_sha1", "f938136e3adacfd92be087f6e113b5d6d97f678f", False
    ),
    PinnedHubFile(
        "README.md", 62_814, "git_blob_sha1", "2efa49d346c547ea81cd3d1310f414df25934f45", False
    ),
    PinnedHubFile(
        ".gitattributes", 1_570, "git_blob_sha1", "52373fe24473b1aa44333d318f578ae6bf04b49b", False
    ),
)

# Protocol-bound: vLLM's module prefix of the Qwen3.5 vision tower (N038 C.3).
VLLM_VISION_TOWER_IGNORE = ("visual.*",)


def expected_server_quantization_arguments(
    runtime: VlmRuntime, weight_quantization: VlmWeightQuantization
) -> tuple[str, ...]:
    """Return the server launch arguments an external runtime must use (decisions 32-33).

    vLLM's bare ``--quantization fp8`` has no ignore list on an unquantized checkpoint,
    so its FP8 uses the equivalent ``fp8_per_tensor`` shorthand with the vision tower
    excluded. SGLang's Qwen3.5 class never quantizes the vision tower.
    """

    if RUNTIME_WEIGHT_FORMAT[runtime] != "safetensors":
        raise ValueError("only vLLM and SGLang take a server weight quantization")
    if weight_quantization == "none":
        return ()
    if weight_quantization != "fp8":
        raise ValueError("VLM weight quantization is not supported")
    if runtime == "vllm":
        config = json.dumps({"ignore": list(VLLM_VISION_TOWER_IGNORE)})
        return ("--quantization", "fp8_per_tensor", "--quantization-config", config)
    return ("--quantization", "fp8")


__all__ = [
    "QWEN35_2B_SAFETENSORS_FILES",
    "QWEN35_2B_SAFETENSORS_REPOSITORY",
    "QWEN35_2B_SAFETENSORS_REVISION",
    "RUNTIME_WEIGHT_FORMAT",
    "VLLM_VISION_TOWER_IGNORE",
    "WEIGHT_FORMAT_BITS",
    "PinnedHubFile",
    "VlmWeightFormat",
    "VlmWeightQuantization",
    "expected_server_quantization_arguments",
]
