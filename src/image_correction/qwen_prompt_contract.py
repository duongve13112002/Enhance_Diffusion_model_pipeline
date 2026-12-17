"""Pinned Qwen-Image-2.1 prompt and position identity: the Qwen row of ``prompt_contract``."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final

from .prompt_contract import (
    ConditionSizePolicy,
    EvidenceRevisionRule,
    ProjectionSpec,
    PromptContract,
    PromptFamily,
    TokenizerPin,
    register_prompt_family,
)
from .qwen21_artifacts import _OFFICIAL_FILES, QWEN21_OFFICIAL_REPOSITORY, QWEN21_OFFICIAL_REVISION

QWEN_PROMPT_ALGORITHM_REVISION = "qwen21-raw-template-rope-v1"
# Protocol-bound: the SGLang Diffusion Qwen-Image-2.1 edit stage uses the same raw template
# and RoPE position accounting but sizes every condition image from the requested output
# area (N079 research, SGLang v0.5.21 qwen_image21.py); WeeLLM uses a fixed scalar.
QWEN_PROMPT_SGLANG_ALGORITHM_REVISION = "qwen21-raw-template-rope-sglang-v1"
QWEN_PROCESSOR_MANIFEST_SHA256 = "c6abd8954c582b2ac3bbb893c71dc37fbd8d9686dc5eed675d14ffe6b763e949"
# Only the pinned managed WeeLLM model/runtime pair has the verified raw-template
# algorithm. Another external runtime needs its own inspected mapping and evidence.
QWEN_PROMPT_MODEL_ID = "qwen-image-2.1-q4-k-m-qwen3vl-8b-int8-convrot-vae-f32"
# Artifact-bound: ``weellm:`` plus config.WEELLM_REVISION, written out because config
# imports this module. WeeLLM f9330d1 changed no prompt, template or text-encoder code
# on this route (N031 decision-158 addendum); the GPU requalification re-verifies it.
QWEN_PROMPT_RUNTIME_REVISION = "weellm:f9330d1edf9c93424ba156b278245f153abd6cf7"
# Artifact-bound: the exact SGLang release whose source this algorithm was derived from;
# the served model name and runtime id are the external-profile identities.
QWEN_PROMPT_SGLANG_RUNTIME_REVISION = "sglang:0.5.21"
QWEN_PROMPT_SGLANG_MODEL_ID = "qwen-image-2.1"
QWEN_PROMPT_SGLANG_RUNTIME_ID = "sglang-diffusion"
_ROPE_POSITION_LIMIT = 8192
QWEN_PROCESSOR_FILES = tuple(
    (name, size, digest)
    for _role, name, size, digest in _OFFICIAL_FILES
    if name.startswith("processor/")
)
QWEN_PROCESSOR_FILES_SHA256 = hashlib.sha256(
    json.dumps(QWEN_PROCESSOR_FILES, separators=(",", ":"), ensure_ascii=False).encode()
).hexdigest()
# Artifact-bound registry id of this family; the profile's ``prompt_contract.model_family``.
QWEN_MODEL_FAMILY: Final = "qwen-image-2.1"
# Protocol-bound identities this row serves.
QWEN_LISTENER_BACKEND: Final = "qwen_image_2_1"
QWEN_IMAGES_MODEL_VARIANT: Final = "qwen-image-2.1"
# Protocol-bound retired per-family key of stored evidence.
_QWEN_LEGACY_CONTRACT_KEY: Final = "qwen_prompt_contract"
_PROCESSOR_PREFIX: Final = "processor/"
QWEN_TOKENIZER_PIN: Final = TokenizerPin(
    repository=QWEN21_OFFICIAL_REPOSITORY,
    revision=QWEN21_OFFICIAL_REVISION,
    manifest_sha256=QWEN_PROCESSOR_MANIFEST_SHA256,
    files={
        name.removeprefix(_PROCESSOR_PREFIX): digest for name, _size, digest in QWEN_PROCESSOR_FILES
    },
)


def _check_qwen_contract(contract: PromptContract) -> None:
    if not 64 <= contract.max_prompt_tokens <= _ROPE_POSITION_LIMIT:
        raise ValueError("Qwen prompt token limit is outside its supported range")
    if contract.template_revision == QWEN_PROMPT_SGLANG_ALGORITHM_REVISION:
        if contract.condition_resolution is not None or contract.condition_size_policy != (
            "runtime_default"
        ):
            raise ValueError(
                "the SGLang Qwen algorithm sizes conditions from the output area: "
                "condition_resolution must be null and the policy runtime_default"
            )
    elif (
        contract.condition_resolution is None
        or contract.condition_resolution < 256
        or contract.condition_resolution % 32
    ):
        raise ValueError("Qwen condition resolution is outside its supported range")


def require_supported_qwen_prompt_mapping(
    model: str,
    runtime_revision: str,
    policy: str = "runtime_default",
    *,
    algorithm_revision: str = QWEN_PROMPT_ALGORITHM_REVISION,
    runtime_id: str | None = None,
) -> None:
    """Allow only an inspected (algorithm, model, runtime) triple; anything else is refused."""

    if algorithm_revision == QWEN_PROMPT_SGLANG_ALGORITHM_REVISION:
        if policy != "runtime_default":
            raise ValueError("condition_size_policy_unqualified")
        if (
            model != QWEN_PROMPT_SGLANG_MODEL_ID
            or runtime_revision != QWEN_PROMPT_SGLANG_RUNTIME_REVISION
            or runtime_id != QWEN_PROMPT_SGLANG_RUNTIME_ID
        ):
            raise ValueError("Qwen prompt algorithm mapping is unsupported for this model/runtime")
        return
    if (
        algorithm_revision != QWEN_PROMPT_ALGORITHM_REVISION
        or model != QWEN_PROMPT_MODEL_ID
        or runtime_revision != QWEN_PROMPT_RUNTIME_REVISION
    ):
        if policy != "runtime_default":
            raise ValueError("condition_size_policy_unqualified")
        raise ValueError("Qwen prompt algorithm mapping is unsupported for this model/runtime")


def require_supported_condition_transport(runtime_id: str, provider_id: str, policy: str) -> None:
    """Only the measured project Images Edit service implements these new policies."""
    if policy != "runtime_default" and (
        runtime_id != "editor-serve" or provider_id != "project-editor-serve"
    ):
        raise ValueError("condition_size_policy_unqualified")


# Artifact-bound Images Edit capability-evidence revisions a Qwen route may carry: v6 (V06
# prompt, no references) and v7 (indexed prompt, adds the reference tag style).
QWEN_V06_EVIDENCE_REVISION: Final = "openai_images_edit_probe_v6"
QWEN_EVIDENCE_REVISION: Final = "openai_images_edit_probe_v7"


def _check_qwen_runtime(
    contract: PromptContract, model: str, runtime_revision: str, runtime_id: str, provider_id: str
) -> None:
    require_supported_condition_transport(runtime_id, provider_id, contract.condition_size_policy)
    require_supported_qwen_prompt_mapping(
        model,
        runtime_revision,
        contract.condition_size_policy,
        algorithm_revision=contract.template_revision,
        runtime_id=runtime_id,
    )


def _check_qwen_listener(contract: PromptContract, listener: object) -> None:
    block = getattr(listener, "qwen_image", None)
    if (
        block is None
        or contract.condition_resolution != block.condition_resolution
        or contract.condition_size_policy != block.condition_size_policy
    ):
        raise ValueError("Qwen listener prompt contract differs from backend settings")


def _upgrade_legacy_qwen_contract(value: Mapping[str, Any]) -> dict[str, Any]:
    pin = QWEN_TOKENIZER_PIN
    recorded = (
        value.get("processor_repository"),
        value.get("processor_revision"),
        value.get("processor_manifest_sha256"),
        value.get("processor_files_sha256"),
    )
    approved = (pin.repository, pin.revision, pin.manifest_sha256, QWEN_PROCESSOR_FILES_SHA256)
    converted: dict[str, Any] = {
        "model_family": QWEN_MODEL_FAMILY,
        "max_prompt_tokens": value.get("max_prompt_tokens"),
        "template_revision": value.get("algorithm_revision"),
        "condition_resolution": value.get("condition_resolution"),
        # An unrecorded processor identity stays unapproved: it fails the family pin check.
        "tokenizer": pin.model_dump()
        if recorded == approved
        else {
            "repository": recorded[0],
            "revision": recorded[1],
            "manifest_sha256": recorded[2],
            "files": {},
        },
    }
    if "condition_size_policy" in value:
        converted["condition_size_policy"] = value["condition_size_policy"]
    return converted


register_prompt_family(
    PromptFamily(
        model_family=QWEN_MODEL_FAMILY,
        listener_backends=frozenset({QWEN_LISTENER_BACKEND}),
        model_variants=frozenset({QWEN_IMAGES_MODEL_VARIANT}),
        tokenizer=QWEN_TOKENIZER_PIN,
        template_revisions=frozenset(
            {QWEN_PROMPT_ALGORITHM_REVISION, QWEN_PROMPT_SGLANG_ALGORITHM_REVISION}
        ),
        check_contract=_check_qwen_contract,
        legacy_contract_key=_QWEN_LEGACY_CONTRACT_KEY,
        upgrade_legacy_contract=_upgrade_legacy_qwen_contract,
        check_runtime=_check_qwen_runtime,
        check_listener=_check_qwen_listener,
        reference_tags=True,
        source_size_multiple=32,
        route_characters_match_listener=True,
        contract_needs_listener_backend=True,
        evidence_revisions=MappingProxyType(
            {
                QWEN_V06_EVIDENCE_REVISION: EvidenceRevisionRule(projection="edit_instruction_v06"),
                QWEN_EVIDENCE_REVISION: EvidenceRevisionRule(
                    projection="qwen_image_indexed_v1", tag_style=True
                ),
            }
        ),
        current_evidence_revision=QWEN_EVIDENCE_REVISION,
    ),
    (ProjectionSpec("qwen_image_indexed_v1", QWEN_MODEL_FAMILY, "optional"),),
)


def qwen_prompt_contract(
    *,
    max_prompt_tokens: int,
    condition_resolution: int | None,
    template_revision: str = QWEN_PROMPT_ALGORITHM_REVISION,
    condition_size_policy: ConditionSizePolicy = "runtime_default",
) -> PromptContract:
    """The Qwen row's contract for the pinned processor (used by profiles' tests and tools)."""

    return PromptContract(
        model_family=QWEN_MODEL_FAMILY,
        max_prompt_tokens=max_prompt_tokens,
        tokenizer=QWEN_TOKENIZER_PIN,
        template_revision=template_revision,
        condition_resolution=condition_resolution,
        condition_size_policy=condition_size_policy,
    )
