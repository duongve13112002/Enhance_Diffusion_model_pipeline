"""Exact FLUX.2 Klein text encoder and chat-template identity for correction routes."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, StrictInt, model_validator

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
FLUX_QUALIFIED_PROJECT_CEILING_TOKENS = (
    512  # Pinned Klein pipeline default; higher values need GPU qualification.
)
FLUX_TOKENIZER_REPOSITORY = "black-forest-labs/FLUX.2-klein-4B"
FLUX_TOKENIZER_REVISION = "e7b7dc27f91deacad38e78976d1f2b499d76a294"
FLUX_TOKENIZER_MANIFEST_SHA256 = "7319c7e1226218780b5dc529d570dfcf3b8e5a379a24e9e77174b19616335e4d"
FLUX_CHAT_TEMPLATE_REVISION = "transformers-5.17.0-flux-chat-v1"


class FluxPromptContract(BaseModel):
    """Explicit route/listener value; only its lower token ceiling can vary."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    max_tokens: StrictInt
    repository: str
    revision: str
    manifest_sha256: str
    files: dict[str, str]
    chat_template_revision: Literal["transformers-5.17.0-flux-chat-v1"]

    @model_validator(mode="after")
    def validate_approved_identity(self) -> Self:
        if (
            type(self.max_tokens) is not int
            or not 1 <= self.max_tokens <= FLUX_QUALIFIED_PROJECT_CEILING_TOKENS
        ):
            raise ValueError("FLUX token ceiling exceeds the currently qualified project ceiling")
        if (
            self.repository != FLUX_TOKENIZER_REPOSITORY
            or self.revision != FLUX_TOKENIZER_REVISION
            or self.manifest_sha256 != FLUX_TOKENIZER_MANIFEST_SHA256
            or self.files != FLUX_TOKENIZER_FILES
            or self.chat_template_revision != FLUX_CHAT_TEMPLATE_REVISION
        ):
            raise ValueError("FLUX tokenizer or chat template differs from the approved artifact")
        return self
