"""Exact FLUX.2 Klein text encoder and chat-template identity (the FLUX row of the registry)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final

from .prompt_contract import (
    EvidenceRevisionRule,
    ProjectionSpec,
    PromptContract,
    PromptFamily,
    TokenizerPin,
    register_prompt_family,
)

# Artifact-bound to the approved 4B component manifest. Every tokenizer file is named;
# the manifest verifier and token-counter loader recheck these bytes before counting.
FLUX_TOKENIZER_FILES = {
    "added_tokens.json": "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680",
    "chat_template.jinja": "a55ee1b1660128b7098723e0abcd92caa0788061051c62d51cbe87d9cf1974d8",
    "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    "special_tokens_map.json": "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd",
    "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    "tokenizer_config.json": "443bfa629eb16387a12edbf92a76f6a6f10b2af3b53d87ba1550adfcf45f7fa0",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
}
FLUX_TOKENIZER_REPOSITORY = "black-forest-labs/FLUX.2-klein-4B"
FLUX_TOKENIZER_REVISION = "e7b7dc27f91deacad38e78976d1f2b499d76a294"
FLUX_TOKENIZER_MANIFEST_SHA256 = "7319c7e1226218780b5dc529d570dfcf3b8e5a379a24e9e77174b19616335e4d"
FLUX_CHAT_TEMPLATE_REVISION = "transformers-5.17.0-flux-chat-v1"
# Artifact-bound Images Edit capability-evidence revision a FLUX route binds.
FLUX_EVIDENCE_REVISION: Final = "openai_images_edit_probe_v5"
# Artifact-bound registry id of this family; the profile's ``prompt_contract.model_family``.
FLUX_MODEL_FAMILY: Final = "flux2-klein"
# Protocol-bound identities this row serves: the managed listener backend and the Images Edit
# variants of the pinned FLUX.2 Klein pipeline.
FLUX_LISTENER_BACKEND: Final = "flux2_klein_native_mask"
FLUX_IMAGES_MODEL_VARIANTS: Final = frozenset({"flux2-klein-4b", "flux2-klein-9b"})
# Protocol-bound retired per-family key of stored evidence.
_FLUX_LEGACY_CONTRACT_KEY: Final = "flux_prompt_contract"


def _check_flux_contract(contract: PromptContract) -> None:
    if contract.condition_resolution is not None or contract.condition_size_policy != (
        "runtime_default"
    ):
        raise ValueError("a FLUX prompt contract has no condition sizing")


def _upgrade_legacy_flux_contract(value: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "model_family": FLUX_MODEL_FAMILY,
        "max_prompt_tokens": value.get("max_tokens"),
        "tokenizer": {
            "repository": value.get("repository"),
            "revision": value.get("revision"),
            "manifest_sha256": value.get("manifest_sha256"),
            "files": value.get("files"),
        },
        "template_revision": value.get("chat_template_revision"),
    }


FLUX_TOKENIZER_PIN: Final = TokenizerPin(
    repository=FLUX_TOKENIZER_REPOSITORY,
    revision=FLUX_TOKENIZER_REVISION,
    manifest_sha256=FLUX_TOKENIZER_MANIFEST_SHA256,
    files=FLUX_TOKENIZER_FILES,
)


def flux_prompt_contract(*, max_prompt_tokens: int) -> PromptContract:
    """The FLUX row's contract for the pinned tokenizer (used by profiles' tests and tools)."""

    return PromptContract(
        model_family=FLUX_MODEL_FAMILY,
        max_prompt_tokens=max_prompt_tokens,
        tokenizer=FLUX_TOKENIZER_PIN,
        template_revision=FLUX_CHAT_TEMPLATE_REVISION,
    )


register_prompt_family(
    PromptFamily(
        model_family=FLUX_MODEL_FAMILY,
        listener_backends=frozenset({FLUX_LISTENER_BACKEND}),
        model_variants=FLUX_IMAGES_MODEL_VARIANTS,
        tokenizer=FLUX_TOKENIZER_PIN,
        template_revisions=frozenset({FLUX_CHAT_TEMPLATE_REVISION}),
        check_contract=_check_flux_contract,
        legacy_contract_key=_FLUX_LEGACY_CONTRACT_KEY,
        upgrade_legacy_contract=_upgrade_legacy_flux_contract,
        evidence_revisions=MappingProxyType({FLUX_EVIDENCE_REVISION: EvidenceRevisionRule()}),
        current_evidence_revision=FLUX_EVIDENCE_REVISION,
        contractless_evidence_revisions=frozenset({"openai_images_edit_probe_v4"}),
    ),
    (
        ProjectionSpec("flux_correction_compact_v1", FLUX_MODEL_FAMILY, "forbidden"),
        # Stays valid on a listener because existing listener evidence binds the list.
        ProjectionSpec(
            "flux_reference_compact_v1", FLUX_MODEL_FAMILY, "required", route_selectable=False
        ),
        ProjectionSpec("flux_reference_compact_v2", FLUX_MODEL_FAMILY, "required"),
    ),
)
