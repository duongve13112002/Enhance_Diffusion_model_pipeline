"""Shared safety invariants for OpenAI-compatible SDK transports."""

from __future__ import annotations

import os

FORBIDDEN_AMBIENT_OPENAI_VARIABLES = (
    "OPENAI_API_KEY",
    "OPENAI_ADMIN_KEY",
    "OPENAI_ORG_ID",
    "OPENAI_PROJECT_ID",
    "OPENAI_BASE_URL",
    "OPENAI_WEBHOOK_SECRET",
    "OPENAI_CUSTOM_HEADERS",
)


def reject_ambient_openai_configuration() -> None:
    """Reject SDK environment inputs outside the validated project profile."""

    if any(name in os.environ for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES):
        raise RuntimeError("Ambient OpenAI SDK configuration is forbidden.")


def validate_openai_model_identifier(value: str, *, max_length: int = 256) -> str:
    """Require one visible whitespace-free model identity for protocol matching."""

    if (
        not value
        or len(value) > max_length
        or any(character.isspace() or not character.isprintable() for character in value)
    ):
        raise ValueError("model must be an explicit bounded identifier")
    return value
