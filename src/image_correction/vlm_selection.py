"""Explicit role descriptors; structural validity never grants runtime eligibility."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .model_artifacts import (
    APPROVED_LLAMA_CPP_REVISION,
    APPROVED_QWEN_MODEL_SHA256,
    APPROVED_QWEN_PROJECTOR_SHA256,
    APPROVED_QWEN_REPOSITORY,
    APPROVED_QWEN_REVISION,
)

VlmRole = Literal["planner", "verifier", "prompt_enhancer"]
# Protocol-bound role names; audit shares planner selection.
STAGE_TO_ROLE: Mapping[str, VlmRole] = {
    "base": "planner",
    "planner": "planner",
    "audit": "planner",
    "verification": "verifier",
    "prompt_enhancer": "prompt_enhancer",
}
# Artifact-bound application model identity, distinct from a server's wire alias.
APPROVED_QWEN_VLM_MODEL_ID = "qwen3.5-2b"
IdentityText = StrictStr


class SelectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def explicit(cls, value: Any) -> Any:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("VLM selection must declare every setting explicitly")
        return value


class VlmProviderDescriptor(SelectionModel):
    provider_id: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
    family: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    variant: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    task: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    format: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    quantization: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    model_id: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
    artifact_repository: IdentityText = Field(pattern=r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
    artifact_revision: IdentityText = Field(pattern=r"^[0-9a-f]{40}$")
    artifact_hashes: dict[StrictStr, StrictStr]
    runtime: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    runtime_revision: IdentityText = Field(pattern=r"^[0-9a-f]{40}$")
    endpoint_mode: Literal["managed_local", "external"]
    connection: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

    @model_validator(mode="after")
    def hashes(self) -> Self:
        import re

        if not self.artifact_hashes or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", key)
            or not re.fullmatch(r"[0-9a-f]{64}", value)
            for key, value in self.artifact_hashes.items()
        ):
            raise ValueError("VLM artifact hashes must be explicit SHA-256 identities")
        return self

    @property
    def digest(self) -> str:
        return identity_digest(self.model_dump(mode="json"))

    def require_supported(self, vision: Any) -> None:
        # Artifact-bound: only this existing locally qualified model tuple.
        if (self.family, self.variant, self.task, self.format, self.quantization, self.runtime) != (
            "qwen3.5",
            "2b",
            "vision_chat",
            "gguf",
            "UD-Q2_K_XL",
            "llama_cpp",
        ):
            raise UnsupportedVlmSetupError("unqualified_model_runtime_format_quantization")
        if self.model_id != APPROVED_QWEN_VLM_MODEL_ID:
            raise UnsupportedVlmSetupError("unqualified_model_identity")
        expected = {
            "checkpoint": APPROVED_QWEN_MODEL_SHA256,
            "projector": APPROVED_QWEN_PROJECTOR_SHA256,
        }
        if (
            self.artifact_repository != APPROVED_QWEN_REPOSITORY
            or self.artifact_revision != APPROVED_QWEN_REVISION
            or self.artifact_hashes != expected
            or self.runtime_revision != APPROVED_LLAMA_CPP_REVISION
        ):
            raise UnsupportedVlmSetupError("unqualified_artifact_or_runtime_identity")
        if (
            self.runtime != vision.runtime
            or self.runtime_revision != vision.runtime_revision
            or self.endpoint_mode != vision.deployment_mode
            or self.format != vision.required_weight_format
            or self.quantization != vision.quantization_variant
            or (
                vision.artifact_repository is not None
                and self.artifact_repository != vision.artifact_repository
            )
            or (
                vision.artifact_revision is not None
                and self.artifact_revision != vision.artifact_revision
            )
            or (
                vision.gguf_sha256 is not None
                and self.artifact_hashes["checkpoint"] != vision.gguf_sha256
            )
            or (
                vision.mmproj_sha256 is not None
                and self.artifact_hashes["projector"] != vision.mmproj_sha256
            )
        ):
            raise UnsupportedVlmSetupError("descriptor_connection_identity_mismatch")


class UnsupportedVlmSetupError(ValueError):
    """Precise setup refusal before any client, credential, process or model load."""

    code = "unsupported"

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"unsupported VLM setup: {reason}")


class VlmRoleSelection(SelectionModel):
    planner: StrictStr
    verifier: StrictStr
    prompt_enhancer: StrictStr


class PromptEnhancementSettings(SelectionModel):
    enabled: StrictBool
    # Safety-bound ceiling: one call, no repair, separately owned from correction.
    calls_per_request: StrictInt = Field(ge=1, le=1)
    timeout_seconds: StrictFloat = Field(gt=0, le=600)
    max_output_tokens: StrictInt = Field(ge=1, le=65536)


class VlmSelectionSettings(SelectionModel):
    providers: dict[StrictStr, VlmProviderDescriptor]
    roles: VlmRoleSelection
    enhancement: PromptEnhancementSettings
    # Connections are parsed through the existing VisionSettings at the config boundary.
    connections: dict[StrictStr, dict[str, Any]]

    @model_validator(mode="after")
    def references(self) -> Self:
        if not self.providers or "vision" in self.connections:
            raise ValueError("VLM connections cannot shadow primary vision")
        for key, descriptor in self.providers.items():
            if key != descriptor.provider_id:
                raise ValueError("VLM registry key must equal descriptor provider_id")
            if descriptor.connection != "vision" and descriptor.connection not in self.connections:
                raise ValueError("VLM descriptor connection is not configured")
        if any(key not in self.providers for key in self.roles.model_dump().values()):
            raise ValueError("VLM role references an unknown provider")
        return self

    def descriptor(self, stage: str) -> VlmProviderDescriptor:
        if stage not in STAGE_TO_ROLE:
            raise ValueError("unknown VLM role")
        return self.providers[getattr(self.roles, STAGE_TO_ROLE[stage])]


def identity_digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def ledger_cache_key(prompt_sha256: str, planner: VlmProviderDescriptor, config_digest: str) -> str:
    import re

    if any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in (prompt_sha256, config_digest)):
        raise ValueError("ledger cache key requires prompt and configuration SHA-256")
    return identity_digest(
        {
            "original_prompt_sha256": prompt_sha256,
            "planner_identity": planner.digest,
            "config_digest": config_digest,
        }
    )


def connection_payload(vision: Any) -> dict[str, Any]:
    payload: dict[str, Any] = vision.model_dump(mode="json")
    payload["stage_overrides"] = vision.stage_overrides.model_dump(mode="json", exclude_unset=True)
    return payload


def role_settings(resolved: Any, stage: str) -> Any:
    """Resolve the selected transport; no provider lookup fallback exists."""
    from dataclasses import replace

    from .config import (
        RuntimeSettings,
        VisionSettings,
        resolve_runtime_settings,
        runtime_settings_profile_payload,
    )

    source_json = resolved.vlm_source_config_json or json.dumps(
        runtime_settings_profile_payload(resolved.settings)
    )
    source_settings = validate_json_bounded(
        RuntimeSettings, source_json, max_depth=MAX_STORED_JSON_DEPTH
    )
    if resolved.vlm_source_config_json is not None:
        current = runtime_settings_profile_payload(resolved.settings)
        original = runtime_settings_profile_payload(source_settings)
        current.pop("vision", None)
        original.pop("vision", None)
        if current != original:
            raise UnsupportedVlmSetupError("resolved_role_config_mutation")
        allowed = [source_settings.require_vision()]
        if source_settings.vlm is not None:
            allowed.extend(
                VisionSettings.model_validate(item)
                for item in source_settings.vlm.connections.values()
            )
        if resolved.settings.vision not in allowed:
            raise UnsupportedVlmSetupError("resolved_role_connection_mutation")
    selection = source_settings.vlm
    if selection is None:
        raise UnsupportedVlmSetupError("role_selection_not_configured")
    descriptor = selection.descriptor(stage)
    vision = (
        source_settings.require_vision()
        if descriptor.connection == "vision"
        else VisionSettings.model_validate(selection.connections[descriptor.connection])
    )
    descriptor.require_supported(vision)
    if vision.deployment_mode == "external":
        from urllib.parse import urlsplit

        if urlsplit(vision.base_url).scheme != "https" or vision.service_api_key_file is None:
            raise UnsupportedVlmSetupError("external_role_requires_https_and_project_credential")
    if stage == "prompt_enhancer":
        from dataclasses import replace as replace_parameters

        from .vlm_runtime import runtime_adapter

        try:
            runtime_adapter(vision.runtime).validate(
                replace_parameters(
                    vision.request_parameters("planner"),
                    max_output_tokens=selection.enhancement.max_output_tokens,
                )
            )
        except ValueError:
            raise UnsupportedVlmSetupError("enhancer_request_budget_incompatible") from None
        if (
            vision.context_size is not None
            and vision.server_parallel_slots is not None
            and selection.enhancement.max_output_tokens
            >= vision.context_size // vision.server_parallel_slots
        ):
            raise UnsupportedVlmSetupError("enhancer_output_context_overflow")
    if vision.deployment_mode == "managed_local":
        for other in selection.providers.values():
            if other.endpoint_mode == "managed_local" and other.connection != descriptor.connection:
                raise UnsupportedVlmSetupError("multiple_managed_role_topologies")
    if resolved.settings.vision == vision:
        return replace(resolved, vlm_source_config_json=source_json)
    settings = RuntimeSettings.model_validate(
        runtime_settings_profile_payload(source_settings, mode="python")
        | {"vision": connection_payload(vision)}
    )
    selected = resolve_runtime_settings(settings, resolved.project_paths.root)
    return replace(
        selected,
        config_path=resolved.config_path,
        service_credential_root=resolved.service_credential_root,
        vlm_source_config_json=source_json,
    )


def role_call_identity(resolved: Any, stage: str) -> dict[str, Any]:
    selected = role_settings(resolved, stage)
    descriptor = selected.settings.vlm.descriptor(stage)
    return {
        "identity_source": (
            "configured_external_expectation"
            if descriptor.endpoint_mode == "external"
            else "configured_managed_artifact"
        ),
        "descriptor": descriptor.model_dump(mode="json"),
        "descriptor_sha256": descriptor.digest,
        "connection": connection_payload(selected.settings.require_vision()),
        "connection_sha256": identity_digest(
            connection_payload(selected.settings.require_vision())
        ),
        "config_sha256": source_config_digest(selected),
    }


def validate_role_call_identity(identity: Mapping[str, Any], *, model: str, runtime: str) -> None:
    """Revalidate captured producing identity and connection before dispatch."""
    from .config import VisionSettings

    descriptor = VlmProviderDescriptor.model_validate(identity.get("descriptor"))
    connection = VisionSettings.model_validate(identity.get("connection"))
    descriptor.require_supported(connection)
    if (
        connection.model_alias != model
        or descriptor.runtime != runtime
        or descriptor.digest != identity.get("descriptor_sha256")
        or identity_digest(connection_payload(connection)) != identity.get("connection_sha256")
    ):
        raise ValueError("VLM call identity is inconsistent")


def source_config_digest(resolved: Any) -> str:
    from dataclasses import replace

    from .config import RuntimeSettings
    from .reviewed_authorizations import runtime_config_sha256

    original = validate_json_bounded(
        RuntimeSettings, resolved.vlm_source_config_json, max_depth=MAX_STORED_JSON_DEPTH
    )
    return runtime_config_sha256(replace(resolved, settings=original))


def configured_planner_identity(resolved: Any) -> tuple[str, str]:
    """Existing provider/model identities; registry keys and wire aliases are not corroboration."""
    from .requirement_ledger import QWEN_PLANNER_PROVIDER_ID

    selected = role_settings(resolved, "planner")
    return QWEN_PLANNER_PROVIDER_ID, selected.settings.vlm.descriptor("planner").model_id


def is_configured_planner_model(resolved: Any, model_id: str) -> bool:
    selected = role_settings(resolved, "planner")
    return model_id in {
        selected.settings.vlm.descriptor("planner").model_id,
        selected.settings.require_vision().model_alias,
    }
