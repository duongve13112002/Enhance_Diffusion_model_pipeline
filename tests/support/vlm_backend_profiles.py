"""Test support (decision 1011): derive the two backend blocks from a legacy profile.

``backend_blocks`` reads the validated legacy settings of a profile and returns the
``vlm_backends`` and ``vlm_role_backends`` mappings that bind every used role to the backend the
legacy fields already say it runs on. The profile with those blocks added must load to the same
settings plus the two blocks, so the derivation doubles as the T6 migration seed and as the
oracle of the compile layer tests.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from image_correction.vlm_backends import family_facts, role_readings
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL


def _definition(settings: Any, provider: str, model: str | None) -> dict[str, Any]:
    facts = family_facts(settings)
    if provider == PROVIDER_LOCAL:
        selection = settings.vlm
        connection = (
            "vision"
            if selection is None
            else next(
                descriptor.connection
                for descriptor in selection.providers.values()
                if descriptor.model_id == model
            )
        )
        return {
            "provider": provider,
            "model_id": model,
            "connection": connection,
            "capabilities": {
                "image_input": True,
                "structured_output": facts.local_structured[connection],
                "max_images": 4,
            },
        }
    if provider == PROVIDER_CLAUDE:
        return {
            "provider": provider,
            "model_id": facts.claude_model,
            "connection": None,
            "capabilities": {
                "image_input": True,
                "structured_output": facts.claude_structured,
                "max_images": facts.claude_max_images,
            },
        }
    assert provider == PROVIDER_GEMINI
    return {
        "provider": provider,
        "model_id": facts.gemini_model,
        "connection": None,
        "capabilities": {
            "image_input": True,
            "structured_output": "json_schema",
            "max_images": facts.gemini_max_images or 1,
        },
    }


def backend_blocks(settings: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """The two blocks that reproduce the legacy role bindings (names ``b0``, ``b1``...)."""

    backends: dict[str, dict[str, Any]] = {}
    names: dict[tuple[str, str | None], str] = {}

    def name_of(member: Any) -> str:
        model = member.model
        facts = family_facts(settings)
        if model is None and member.provider == PROVIDER_CLAUDE:
            model = facts.claude_model
        if model is None and member.provider == PROVIDER_GEMINI:
            model = facts.gemini_model
        key = (member.provider, model)
        if key not in names:
            names[key] = f"b{len(names)}"
            backends[names[key]] = _definition(settings, member.provider, model)
        return names[key]

    bindings: dict[str, Any] = {}
    for role, reading in role_readings(settings).items():
        chosen = [name_of(member) for member in reading.members]
        if reading.shared:
            chosen = chosen[:1]
        bindings[role] = (
            chosen
            if role in {"model_memory", "count"} and (not reading.shared or len(chosen) > 1)
            else chosen[0]
        )
    return backends, bindings


def with_blocks(raw: Mapping[str, Any], settings: Any) -> dict[str, Any]:
    backends, bindings = backend_blocks(settings)
    result = copy.deepcopy(dict(raw))
    result["vlm_backends"] = backends
    result["vlm_role_backends"] = bindings
    return result
