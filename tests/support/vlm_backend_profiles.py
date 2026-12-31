"""Test support (decision 1011): derive the two backend blocks from a legacy profile.

``backend_blocks`` reads the validated legacy settings of a profile and returns the
``vlm_backends`` and ``vlm_role_backends`` mappings that bind every used role to the backend the
legacy fields already say it runs on. The profile with those blocks added must load to the same
settings plus the two blocks, so the derivation doubles as the T6 migration seed and as the
oracle of the compile layer tests.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

from image_correction.vlm_backends import family_facts, role_readings
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL

# Images per call a derived local backend declares (test-only; the connection's own limit caps it).
_LOCAL_TEST_IMAGES = 4


def _definition(
    settings: Any, provider: str, model: str | None, connection: str | None, role: str
) -> dict[str, Any]:
    facts = family_facts(settings)
    if provider == PROVIDER_LOCAL:
        selection = settings.vlm
        connection = connection or (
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
                # The declared capability may not exceed what the connection serves (P3-3).
                "max_images": min(
                    _LOCAL_TEST_IMAGES, facts.local_max_images.get(connection, _LOCAL_TEST_IMAGES)
                ),
            },
        }
    if provider == PROVIDER_CLAUDE:
        return {
            "provider": provider,
            "model_id": model or facts.claude_model,
            "connection": None,
            "capabilities": {
                "image_input": True,
                "structured_output": facts.claude_structured,
                "max_images": facts.claude_max_images,
            },
        }
    assert provider == PROVIDER_GEMINI
    direct = role == "edit_planner"
    images = 1 if direct else facts.gemini_max_images
    return {
        "provider": provider,
        "model_id": model or (facts.gemini_planner_model if direct else facts.gemini_model),
        "connection": None,
        "capabilities": {
            "image_input": images >= 1,
            "structured_output": facts.gemini_planner_structured if direct else "json_schema",
            "max_images": images,
        },
    }


def backend_blocks(settings: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """The two blocks that reproduce the legacy role bindings (names ``b0``, ``b1``...)."""

    backends: dict[str, dict[str, Any]] = {}
    names: dict[tuple[str, str | None, str | None, bool], str] = {}

    def name_of(member: Any, role: str) -> str:
        model = member.model
        facts = family_facts(settings)
        if model is None and member.provider == PROVIDER_CLAUDE:
            model = facts.claude_model
        if model is None and member.provider == PROVIDER_GEMINI:
            model = facts.gemini_planner_model if role == "edit_planner" else facts.gemini_model
        key = (
            member.provider,
            model,
            member.connection,
            member.provider == PROVIDER_GEMINI and role == "edit_planner",
        )
        if key not in names:
            names[key] = f"b{len(names)}"
            backends[names[key]] = _definition(
                settings, member.provider, model, member.connection, role
            )
        return names[key]

    bindings: dict[str, Any] = {}
    for role, reading in role_readings(settings).items():
        chosen = [name_of(member, role) for member in reading.members]
        if reading.shared:
            chosen = chosen[:1]
        bindings[role] = (
            chosen
            if role in {"model_memory", "count"} and (not reading.shared or len(chosen) > 1)
            else chosen[0]
        )
    return backends, bindings


GEMINI_PLANNER_NAME = "gemini_planner"
CLAUDE_PLANNER_NAME = "claude_haiku"


def with_gemini_planner(payload: Mapping[str, Any], **overrides: Any) -> dict[str, Any]:
    """Rebind the ``edit_planner`` role of a profile dump to a Gemini backend alone (decision 1011).

    The dump keeps every other role on its backend; ``overrides`` set ``gemini_planner`` fields (a
    non-default value for an override test). Cloud is allowed because a cloud planner needs it.
    """

    result = copy.deepcopy(dict(payload))
    planner = result["requirement_planner"]
    block = {
        "trust_env": False,
        "model": "gemini-3.1-flash-lite",
        "repair_attempts": 0,
        "transport_retries": 0,
        "sampling_temperature": None,
        "response_format_mode": "provider_json_schema",
        "max_output_tokens": 8192,
        "image_transfer": {
            "max_transfer_bytes": 4_194_304,
            "max_edge_px": 1024,
            "min_edge_px": 256,
            "max_aspect_error": 0.01,
        },
    } | overrides
    planner["planner_provider_id"] = "gemini"
    planner["local_attempts"] = None
    planner["gemini_planner"] = block
    result["vlm_backends"][GEMINI_PLANNER_NAME] = {
        "provider": "gemini",
        "model_id": block["model"],
        "connection": None,
        "capabilities": {
            "image_input": True,
            "structured_output": (
                "json_schema"
                if block["response_format_mode"] == "provider_json_schema"
                else "prompt_only"
            ),
            "max_images": 1,
        },
    }
    result["vlm_role_backends"]["edit_planner"] = GEMINI_PLANNER_NAME
    result["policy"]["allow_cloud"] = True
    return result


def with_claude_planner(payload: Mapping[str, Any], *, repair_attempts: int = 1) -> dict[str, Any]:
    """Rebind the ``edit_planner`` role of a profile dump to the Claude backend alone."""

    result = copy.deepcopy(dict(payload))
    planner = result["requirement_planner"]
    planner["planner_provider_id"] = "claude"
    planner["local_attempts"] = None
    planner["gemini_planner"] = None
    claude = result["claude"]
    claude["enabled"] = True
    claude["roles"]["planner_primary"] = {
        "enabled": True,
        "repair_attempts": repair_attempts,
        "max_fresh_attempts_after_unusable_reply": 0,
        "max_fresh_attempts_after_safety_block": 0,
    }
    result["vlm_backends"][CLAUDE_PLANNER_NAME] = {
        "provider": "claude",
        "model_id": claude["model_id"],
        "connection": None,
        "capabilities": {"image_input": True, "structured_output": "json_schema", "max_images": 20},
    }
    result["vlm_role_backends"]["edit_planner"] = CLAUDE_PLANNER_NAME
    result["policy"]["allow_cloud"] = True
    return result


def with_blocks(raw: Mapping[str, Any], settings: Any) -> dict[str, Any]:
    backends, bindings = backend_blocks(settings)
    result = copy.deepcopy(dict(raw))
    result["vlm_backends"] = backends
    result["vlm_role_backends"] = bindings
    return result


_MISSING_ROLE = re.compile(r"vlm_role_backend_missing: role (\w+) is used")
_MISMATCHED_ROLE = re.compile(
    r"vlm_backend_binding_mismatch: role (\w+) binds backend '[^']*' \([^)]*\) "
    r"but the role fields say (claude|gemini)"
)


def _cloud_backend(payload: dict[str, Any], provider: str) -> str:
    """Add (once) the named backend of a cloud provider to a profile dump and return its name."""

    if provider == "claude":
        name, model = CLAUDE_PLANNER_NAME, payload["claude"]["model_id"]
        images = 20
    else:
        name, model = "gemini_vlm", payload["gemini_vlm"]["model"]
        block = payload["gemini_vlm"]["images"]
        images = 0 if block is None else int(block["max_images_per_call"])
    payload["vlm_backends"].setdefault(
        name,
        {
            "provider": provider,
            "model_id": model,
            "connection": None,
            "capabilities": {
                "image_input": images >= 1,
                "structured_output": "json_schema",
                "max_images": images,
            },
        },
    )
    return name


def bind_role_to_cloud(
    payload: dict[str, Any], role: str, provider: str = "claude"
) -> dict[str, Any]:
    """Bind one role of a profile dump to the named cloud provider's backend (in place)."""

    payload["vlm_role_backends"][role] = _cloud_backend(payload, provider)
    return payload


def move_reference_check_off_cloud_stage(payload: dict[str, Any]) -> str | None:
    """Put a local reference check off a verification stage whose model moved to a cloud provider.

    Test-only (decision 1011). The byte-frozen 439/451 overlays move ``verification`` to Claude and
    leave the reference check as ``provider_id: local`` on that same ``verification`` stage, which
    the role binding refuses (a local provider on a cloud-model stage). The loader sees the
    ``audit`` stage instead; the returned stage name is the frozen value for
    ``restore_reference_check_stage``. ``None`` when the profile needs no move.
    """

    pipeline = payload.get("generation_pipeline")
    if not pipeline or payload["verification"]["provider_id"] in ("local", "vlm-role", "qwen"):
        return None
    check = pipeline["retrieval"]["reference_verification"]
    if check["provider_id"] != "local" or check["vlm_stage"] != "verification":
        return None
    check["vlm_stage"] = "audit"
    return "verification"


def restore_reference_check_stage(settings: Any, stage: str | None) -> Any:
    """Put the frozen reference-check stage back on loaded settings (no re-validation)."""

    pipeline = settings.generation_pipeline
    if stage is None or pipeline is None:
        return settings
    retrieval = pipeline.retrieval
    check = retrieval.reference_verification.model_copy(update={"vlm_stage": stage})
    return settings.model_copy(
        update={
            "generation_pipeline": pipeline.model_copy(
                update={"retrieval": retrieval.model_copy(update={"reference_verification": check})}
            )
        }
    )


def _memory_members(payload: dict[str, Any], local: str) -> str | list[str] | None:
    """The backend(s) of the model-memory confirmers: one name when they share a provider."""

    pipeline = payload.get("generation_pipeline") or {}
    memory = pipeline.get("model_memory_pass") or {}
    confirmers = memory.get("confirmers") or []
    names: list[str] = []
    for item in confirmers:
        provider = item["provider_id"]
        names.append(local if provider == "local" else _cloud_backend(payload, provider))
    if not names:
        return None
    return names[0] if len(set(names)) == 1 else names


def bind_used_roles(payload: dict[str, Any], backend: str = "local_vlm") -> dict[str, Any]:
    """Bind every used role of a profile dump that the load refuses by name (in place).

    Test-only (decision 1011). A fixture that turns a feature on (references, readers, a judge)
    uses a role the committed profile leaves unbound, and a fixture that moves a verifier to a
    cloud provider leaves that role bound to the local backend; the load refuses both by role
    name. This loops on those two refusals: an unbound role is bound to ``backend``, a role the
    fields say is cloud is bound to that provider's backend. Any other refusal stops the loop and
    is left for the caller's own validation to raise.
    """

    from pydantic import ValidationError

    from image_correction.config import RuntimeSettings

    for _ in range(32):
        try:
            RuntimeSettings.model_validate(payload)
        except ValidationError as error:
            missing = _MISSING_ROLE.search(str(error))
            if missing is not None:
                role = missing.group(1)
                members = _memory_members(payload, backend) if role == "model_memory" else None
                payload["vlm_role_backends"][role] = members or backend
                continue
            moved = _MISMATCHED_ROLE.search(str(error))
            if moved is None:
                return payload
            payload["vlm_role_backends"][moved.group(1)] = _cloud_backend(payload, moved.group(2))
        else:
            return payload
    return payload
