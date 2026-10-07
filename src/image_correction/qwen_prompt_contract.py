"""Pinned Qwen-Image-2.1 prompt and position contract."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    SerializerFunctionWrapHandler,
    StrictInt,
    model_serializer,
    model_validator,
)

from .qwen21_artifacts import _OFFICIAL_FILES, QWEN21_OFFICIAL_REPOSITORY, QWEN21_OFFICIAL_REVISION

QWEN_PROMPT_ALGORITHM_REVISION = "qwen21-raw-template-rope-v1"
QWEN_PROCESSOR_MANIFEST_SHA256 = "c6abd8954c582b2ac3bbb893c71dc37fbd8d9686dc5eed675d14ffe6b763e949"
# Only the pinned managed WeeLLM model/runtime pair has the verified raw-template
# algorithm. Another external runtime needs its own inspected mapping and evidence.
QWEN_PROMPT_MODEL_ID = "qwen-image-2.1-q4-k-m-qwen3vl-8b-int8-convrot-vae-f32"
# Artifact-bound: ``weellm:`` plus config.WEELLM_REVISION, written out because config
# imports this module. WeeLLM f9330d1 changed no prompt, template or text-encoder code
# on this route (N031 decision-158 addendum); the GPU requalification re-verifies it.
QWEN_PROMPT_RUNTIME_REVISION = "weellm:f9330d1edf9c93424ba156b278245f153abd6cf7"
_ROPE_POSITION_LIMIT = 8192
QWEN_PROCESSOR_FILES = tuple(
    (name, size, digest)
    for _role, name, size, digest in _OFFICIAL_FILES
    if name.startswith("processor/")
)
QWEN_PROCESSOR_FILES_SHA256 = hashlib.sha256(
    json.dumps(QWEN_PROCESSOR_FILES, separators=(",", ":"), ensure_ascii=False).encode()
).hexdigest()


class QwenPromptContract(BaseModel):
    """Exact approved processor, algorithm and configured admission limits."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    processor_repository: Literal["Qwen/Qwen-Image-2.1"]
    processor_revision: Literal["b3179ad355be050328e483a9dfdd9e60cd62adfa"]
    processor_manifest_sha256: str
    processor_files_sha256: str
    algorithm_revision: Literal["qwen21-raw-template-rope-v1"]
    max_prompt_tokens: StrictInt
    condition_resolution: StrictInt
    condition_size_policy: Literal["runtime_default", "match_output", "match_condition"] = (
        "runtime_default"
    )

    @model_serializer(mode="wrap")
    def compatibility_dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        payload: dict[str, object] = handler(self)
        if self.condition_size_policy == "runtime_default":
            payload.pop("condition_size_policy", None)
        return payload

    @model_validator(mode="after")
    def validate_pinned_contract(self) -> QwenPromptContract:
        if (
            self.processor_repository != QWEN21_OFFICIAL_REPOSITORY
            or self.processor_revision != QWEN21_OFFICIAL_REVISION
            or self.processor_manifest_sha256 != QWEN_PROCESSOR_MANIFEST_SHA256
            or self.processor_files_sha256 != QWEN_PROCESSOR_FILES_SHA256
            or self.algorithm_revision != QWEN_PROMPT_ALGORITHM_REVISION
        ):
            raise ValueError("Qwen prompt contract differs from the approved processor")
        if not 64 <= self.max_prompt_tokens <= _ROPE_POSITION_LIMIT:
            raise ValueError("Qwen prompt token limit is outside its supported range")
        if not 256 <= self.condition_resolution <= 2048 or self.condition_resolution % 32:
            raise ValueError("Qwen condition resolution is outside its supported range")
        return self


def require_supported_qwen_prompt_mapping(
    model: str, runtime_revision: str, policy: str = "runtime_default"
) -> None:
    if model != QWEN_PROMPT_MODEL_ID or runtime_revision != QWEN_PROMPT_RUNTIME_REVISION:
        if policy != "runtime_default":
            raise ValueError("condition_size_policy_unqualified")
        raise ValueError("Qwen prompt algorithm mapping is unsupported for this model/runtime")


def require_supported_condition_transport(runtime_id: str, provider_id: str, policy: str) -> None:
    """Only the measured project Images Edit service implements these new policies."""
    if policy != "runtime_default" and (
        runtime_id != "editor-serve" or provider_id != "project-editor-serve"
    ):
        raise ValueError("condition_size_policy_unqualified")
