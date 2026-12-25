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
    field_validator,
    model_validator,
)

from image_correction.call_limits import CALL_LIMIT_STORAGE_BOUND, CallLimit, fits_within
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .contracts import ENHANCER_LEDGER_CALLS, ENHANCER_REWRITE_CALLS
from .model_artifacts import (
    APPROVED_LLAMA_CPP_REVISION,
    APPROVED_QWEN_MODEL_ID,
    APPROVED_VLM_GGUF_IDENTITIES,
    QWEN4_LMF691_MODEL_ID,
)
from .vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    profile_provider_id,
)
from .vlm_served_identity import RUNTIME_SERVED_PROOFS, served_text_matches

VlmRole = Literal["planner", "prompt_enhancer", "concept_cards"]
# Protocol-bound role names; audit shares planner selection. The verification stage
# has no role here: its model and provider selection belongs to R3-VERIFIER-SELECT, and
# until then the verifier keeps the primary connection (``VERIFICATION_STAGE``).
STAGE_TO_ROLE: Mapping[str, VlmRole] = {
    "base": "planner",
    "planner": "planner",
    "audit": "planner",
    "prompt_enhancer": "prompt_enhancer",
    "concept_cards": "concept_cards",
}
VERIFICATION_STAGE = "verification"
# Validation-context key: the settings were derived from a validated profile for one role call.
LEGACY_VERIFIER_ROLE_MESSAGE = (
    "legacy vlm.roles.verifier is refused; remove it. The verifier keeps its own "
    "wiring on the primary vision connection until R3-VERIFIER-SELECT adds a "
    "verification selection"
)
EnhancementMode = Literal["off", "caller_supplied", "vlm"]
RewriteCheckOrder = Literal["reader_first", "same_intent_first"]
IdentityText = StrictStr


class SelectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def explicit(cls, value: Any) -> Any:
        # Only a setting without a default must be declared; an optional one (None while
        # absent, omitted from profile dumps) keeps the other profiles' digests unchanged.
        required = {name for name, field in cls.model_fields.items() if field.is_required()}
        if isinstance(value, Mapping) and required.difference(value):
            raise ValueError("VLM selection must declare every setting explicitly")
        return value


def require_vision_registry_identity(vision: Any, model_id: str) -> None:
    """Bind a vision connection to the registry entry for ``model_id`` (artifact-bound).

    The id string alone never proves which model serves: every artifact field the connection
    declares (repository, revision, filenames, SHA-256 values) must equal the registered
    artifact. An external connection may leave a field undeclared (its identity is then a
    configured expectation, like ``descriptor.require_supported``); a managed connection
    always declares all of them. A safetensors connection is pinned by its own validator to
    the Qwen3.5-2B repository revision, so only the 2B id can be bound to it.
    """

    approved = APPROVED_VLM_GGUF_IDENTITIES.get(model_id)
    if approved is None:
        raise UnsupportedVlmSetupError("unqualified_model_identity")
    if vision.required_weight_format != "gguf":
        if model_id != APPROVED_QWEN_MODEL_ID:
            raise UnsupportedVlmSetupError("vision_artifact_identity_differs_from_registry")
        return
    declared = (
        (vision.artifact_repository, approved.repository),
        (vision.artifact_revision, approved.revision),
        (vision.gguf_filename, approved.entrypoint_basename),
        (vision.gguf_sha256, approved.model_sha256),
        (vision.mmproj_filename, approved.projector_filename),
        (vision.mmproj_sha256, approved.projector_sha256),
    )
    if any(value is not None and value != expected for value, expected in declared):
        raise UnsupportedVlmSetupError("vision_artifact_identity_differs_from_registry")
    if model_id == QWEN4_LMF691_MODEL_ID and (
        vision.model_alias != model_id
        or vision.deployment_mode != "managed_local"
        or any(value != expected for value, expected in declared)
    ):
        raise UnsupportedVlmSetupError("measurement_requires_complete_managed_artifact_identity")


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
    endpoint_mode: Literal["managed_local", "external", "attached"]
    connection: IdentityText = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

    @model_validator(mode="after")
    def hashes(self) -> Self:
        import re

        # An empty table is structurally valid: a vLLM or SGLang model has no provable hash, so a
        # served-model descriptor may declare none (``require_supported`` refuses an empty table
        # on every registry path, which compares the exact registered hashes).
        if any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", key)
            or not re.fullmatch(r"[0-9a-f]{64}", value)
            for key, value in self.artifact_hashes.items()
        ):
            raise ValueError("VLM artifact hashes must be explicit SHA-256 identities")
        return self

    @property
    def digest(self) -> str:
        return identity_digest(self.model_dump(mode="json"))

    def require_hash_table_declared(self, vision: Any) -> None:
        """An empty hash table is a declared claim, allowed only beside a ``served_model`` block.

        Every other path (the registry GGUF, and the registry-pinned safetensors connection that
        never reaches ``require_supported``) binds the descriptor to exact SHA-256 values.
        """

        if not self.artifact_hashes and vision.served_model is None:
            raise ValueError("VLM artifact hashes must be explicit SHA-256 identities")

    def require_served_model(self, vision: Any) -> None:
        """R2: a descriptor of a connection with a ``served_model`` block matches it field by field.

        The id is compared byte-for-byte; nothing here proves the artifact (the block's
        ``artifact_proof`` names how far the runtime can), it only refuses a descriptor that
        claims another model, runtime, format, quantization, source or deployment.
        """

        expectation = vision.served_model
        if (
            vision.runtime not in RUNTIME_SERVED_PROOFS
            or not RUNTIME_SERVED_PROOFS[vision.runtime].supports_served_model
        ):
            raise UnsupportedVlmSetupError("served_model_runtime_unsupported")
        if not served_text_matches(
            self.model_id, expectation.served_model_id
        ) or not served_text_matches(self.model_id, vision.model_alias):
            raise UnsupportedVlmSetupError("served_model_id_differs")
        # ``family`` and ``variant`` are evidence labels with no registry entry to derive them
        # from, so the block declares them and the descriptor must carry the same text.
        if not served_text_matches(self.family, expectation.family) or not served_text_matches(
            self.variant, expectation.variant
        ):
            raise UnsupportedVlmSetupError("served_model_label_differs")
        if (
            self.task != "vision_chat"
            or self.runtime != vision.runtime
            or self.runtime_revision != vision.runtime_revision
            or self.endpoint_mode != vision.deployment_mode
            or self.format != vision.required_weight_format
            or self.quantization != vision.weight_quantization
            or self.artifact_repository != vision.artifact_repository
            or self.artifact_revision != vision.artifact_revision
        ):
            raise UnsupportedVlmSetupError("descriptor_connection_identity_mismatch")

    def require_supported(self, vision: Any) -> None:
        if getattr(vision, "served_model", None) is not None:
            self.require_served_model(vision)
            return
        # Artifact-bound: only a registered model identity (model_artifacts registry) whose
        # family, variant, quantization, repository, revision and hashes all match.
        qualified = {
            (item.family, item.variant, "vision_chat", "gguf", item.quantization, "llama_cpp")
            for item in APPROVED_VLM_GGUF_IDENTITIES.values()
        }
        if (
            self.family,
            self.variant,
            self.task,
            self.format,
            self.quantization,
            self.runtime,
        ) not in qualified:
            raise UnsupportedVlmSetupError("unqualified_model_runtime_format_quantization")
        approved = APPROVED_VLM_GGUF_IDENTITIES.get(self.model_id)
        if approved is None or (self.family, self.variant, self.quantization) != (
            approved.family,
            approved.variant,
            approved.quantization,
        ):
            raise UnsupportedVlmSetupError("unqualified_model_identity")
        expected = approved.artifact_hashes
        if (
            self.artifact_repository != approved.repository
            or self.artifact_revision != approved.revision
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
        if self.model_id == QWEN4_LMF691_MODEL_ID:
            if self.connection != "vision":
                raise UnsupportedVlmSetupError("measurement_requires_primary_vision_connection")
            require_vision_registry_identity(vision, self.model_id)


class UnsupportedVlmSetupError(ValueError):
    """Precise setup refusal before any client, credential, process or model load."""

    code = "unsupported"

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"unsupported VLM setup: {reason}")


class VlmRoleSelection(SelectionModel):
    planner: StrictStr
    prompt_enhancer: StrictStr
    # Offline concept-card builder (R3-CONCEPT-RETRIEVAL F2). Optional: only a profile that
    # builds cards names it, and ``descriptor("concept_cards")`` refuses a profile without it.
    concept_cards: StrictStr | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="before")
    @classmethod
    def refuse_verifier_role(cls, value: Any) -> Any:
        if isinstance(value, Mapping) and "verifier" in value:
            raise ValueError(LEGACY_VERIFIER_ROLE_MESSAGE)
        return value


class SameIntentSettings(SelectionModel):
    """Decision 787: activation and per-job bounds for the text-only rewrite verdict."""

    enabled: StrictBool
    max_calls_per_job: StrictInt = Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_output_tokens: StrictInt = Field(ge=1)
    # Characters kept of the judge's ``reason`` and of a rejected candidate prompt in the lineage
    # record (longer text is cut and flagged; the verdict never depends on either). The rejected
    # text is recorded only when ``generation_pipeline.prompt_text_record.enabled`` is true
    # (decision 567). Required while ``enabled``; absent when the check is off, so a disabled
    # profile keeps its identity.
    max_reason_characters: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    max_rejected_candidate_characters: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def record_bounds_are_declared(self) -> Self:
        if self.enabled and (
            self.max_reason_characters is None or self.max_rejected_candidate_characters is None
        ):
            raise ValueError(
                "vlm.enhancement.same_intent needs max_reason_characters and "
                "max_rejected_candidate_characters while enabled"
            )
        return self


class PromptEnhancementSettings(SelectionModel):
    """R-184 (210b) as amended by R-187 (211) and R-188 (212); committed profiles stay off."""

    # off: no enhancement; a supplied enhanced prompt is refused. caller_supplied: the
    # caller's enhanced prompt is used (trusted unless verify_caller_supplied). vlm: the
    # configured role rewrites the prompt and the R-187 ledger check must pass.
    mode: EnhancementMode
    verify_caller_supplied: StrictBool
    # Decision 555 (1A): who runs the enhancer role. ``local`` is the configured VLM role;
    # ``gemini`` is the ``prompt_enhancement`` stage of the ``gemini_vlm`` window (text only, no
    # local call and no fallback to another provider). ``claude`` is refused here: Claude stays
    # the decision-236 escalation, never a primary. Required in every profile (no default).
    provider_id: StrictStr
    # Decision 555 (1A) fix round 1: the per-job call limit of the Gemini prompt_enhancement
    # stage (rewrite plus ledger extraction), passed to the ledger as the stage role cap. An
    # integer of at least one, or an explicit null (unlimited; the window, day, stage and USD
    # caps still hold). Required in every profile; read only when provider_id is gemini.
    gemini_max_calls_per_job: CallLimit
    same_intent: SameIntentSettings
    # Decision 1081 (call cut B): which of the two model checks of a rewrite runs first where both
    # apply. ``reader_first``: the text reader, then the same-intent check. ``same_intent_first``:
    # the reverse, so a rewrite the judge refuses costs no reader call. Acceptance needs both in
    # either order. It sits outside ``same_intent`` because that block leaves the profile identity
    # while ``enabled`` is false, although the check still runs for an untrusted ledger.
    rewrite_check_order: RewriteCheckOrder
    # Capability-bound (protocol-bound in the le= inventory): the enhancer makes exactly one rewrite
    # call and one ledger-extraction call and has no repair loop, so the declared budget cannot
    # honestly be anything else. The bounds are the constants the call site uses
    # (``contracts.ENHANCER_*_CALLS``). Not a user choice; the call budget the user sets is the
    # ledger's.
    calls_per_request: StrictInt = Field(ge=ENHANCER_REWRITE_CALLS, le=ENHANCER_REWRITE_CALLS)
    verification_calls_per_request: StrictInt = Field(
        ge=ENHANCER_LEDGER_CALLS, le=ENHANCER_LEDGER_CALLS
    )
    # One call; the whole enhancement (all calls) must fit timeout_seconds.
    call_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Slack inside timeout_seconds beyond startup and the calls (cold-start jitter, scheduling).
    # Required when a generation profile enhances with the VLM (RuntimeSettings validates the
    # budget); absent in profiles that never use it, so their digests do not change.
    deadline_margin_seconds: StrictFloat | None = Field(
        default=None, gt=0, exclude_if=lambda value: value is None, allow_inf_nan=False
    )
    # Completion budget of every call of the enhancer role, ledger extraction included.
    max_output_tokens: StrictInt = Field(ge=1)
    # Decision 755 (D4): the completion bound of the rewrite call alone on the local or Gemini
    # route (a looping small VLM ends at it as ``rewrite_output_truncated``). RuntimeSettings
    # requires it when a generation profile rewrites with one of them; the Claude route's bound is
    # ``claude.escalation.named_primary_roles.rewrite_max_output_tokens`` (one key per provider).
    # Absent in profiles that never rewrite, so their digests do not change.
    rewrite_max_output_tokens: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_a_current_primary_provider(cls, value: object) -> str:
        # Exact spelling of a current id only (a retired alias is named and refused, never mapped).
        provider = profile_provider_id(value, field="vlm.enhancement.provider_id")
        # Decision 755: ``claude`` is the named-window primary rewrite; RuntimeSettings admits it
        # only with ``claude.escalation.named_primary_roles`` granting the rewrite role.
        if provider not in (PROVIDER_LOCAL, PROVIDER_GEMINI, PROVIDER_CLAUDE):
            raise ValueError(
                f"vlm.enhancement.provider_id must be {PROVIDER_LOCAL}, {PROVIDER_GEMINI} or "
                f"{PROVIDER_CLAUDE}"
            )
        return provider

    @model_validator(mode="before")
    @classmethod
    def refuse_legacy_and_untyped_mode(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            if "enabled" in value:
                raise ValueError(
                    "legacy vlm.enhancement.enabled is refused; migrate to mode "
                    "(off, caller_supplied or vlm)"
                )
            if "mode" in value and type(value["mode"]) is not str:
                raise ValueError(
                    "vlm.enhancement.mode must be the string off, caller_supplied or vlm "
                    "(quote off in YAML; an unquoted off is the boolean false)"
                )
        return value

    @model_validator(mode="after")
    def calls_fit_the_deadline(self) -> Self:
        check = self.same_intent
        if check.enabled and check.max_output_tokens > self.max_output_tokens:
            raise ValueError("vlm.enhancement.same_intent.max_output_tokens exceeds the role cap")
        if self.timeout_seconds < self.call_window_seconds:
            raise ValueError(
                "vlm.enhancement.timeout_seconds must cover the rewrite and verification "
                "calls (calls * call_timeout_seconds)"
            )
        bound = self.rewrite_max_output_tokens
        if bound is not None and (
            self.provider_id == PROVIDER_CLAUDE or bound > self.max_output_tokens
        ):
            raise ValueError(
                "vlm.enhancement.rewrite_max_output_tokens must be null on the claude route and "
                "at most vlm.enhancement.max_output_tokens otherwise"
            )
        if self.verify_caller_supplied and self.mode != "caller_supplied":
            raise ValueError("vlm.enhancement.verify_caller_supplied requires mode caller_supplied")
        if self.provider_id == PROVIDER_GEMINI and not fits_within(
            self.calls_per_request
            + max(
                self.verification_calls_per_request,
                check.max_calls_per_job if check.enabled else 0,
            ),
            self.gemini_max_calls_per_job,
        ):
            raise ValueError(
                "vlm.enhancement.gemini_max_calls_per_job must hold the rewrite and verification "
                "calls"
            )
        return self

    @property
    def call_window_seconds(self) -> float:
        check = self.same_intent
        check_seconds = self.verification_calls_per_request * self.call_timeout_seconds
        if check.enabled:
            check_seconds = max(check_seconds, check.max_calls_per_job * check.timeout_seconds)
        return self.calls_per_request * self.call_timeout_seconds + check_seconds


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
        if any(
            key not in self.providers for key in self.roles.model_dump().values() if key is not None
        ):
            raise ValueError("VLM role references an unknown provider")
        return self

    def descriptor(self, stage: str) -> VlmProviderDescriptor:
        if stage not in STAGE_TO_ROLE:
            raise ValueError("unknown VLM role")
        provider = getattr(self.roles, STAGE_TO_ROLE[stage])
        if provider is None:
            raise UnsupportedVlmSetupError(f"{STAGE_TO_ROLE[stage]}_role_not_configured")
        return self.providers[provider]


def identity_digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def connection_payload(vision: Any) -> dict[str, Any]:
    payload: dict[str, Any] = vision.model_dump(mode="json")
    payload["stage_overrides"] = vision.stage_overrides.model_dump(mode="json", exclude_unset=True)
    return payload


def backend_descriptor(
    settings: Any, stage: str, backend_role: str, *, member_index: int | None = None
) -> VlmProviderDescriptor:
    """The local descriptor of a bound backend, independent of the prompt stage."""
    from .vlm_backends import bound_backend

    backend = bound_backend(settings, backend_role, member_index=member_index)
    selection: VlmSelectionSettings | None = settings.vlm
    if backend is None or selection is None or backend.provider != PROVIDER_LOCAL:
        raise UnsupportedVlmSetupError("local_role_backend_not_configured")
    candidates = [
        descriptor
        for descriptor in selection.providers.values()
        if (descriptor.connection, descriptor.model_id) == (backend.connection, backend.model_id)
    ]
    if not candidates:
        raise UnsupportedVlmSetupError("local_role_backend_descriptor_missing")
    if stage in STAGE_TO_ROLE and getattr(selection.roles, STAGE_TO_ROLE[stage]) is not None:
        preferred = selection.descriptor(stage)
        if preferred in candidates:
            return preferred
    return min(candidates, key=lambda descriptor: descriptor.provider_id)


def validated_role_source(resolved: Any) -> tuple[Any, str]:
    """Revalidate the source and reject changes to any resolved role other than its connection."""
    from .config import RuntimeSettings, VisionSettings, runtime_settings_profile_payload

    source_json = resolved.vlm_source_config_json
    if source_json is None:
        source_json = json.dumps(runtime_settings_profile_payload(resolved.settings))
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
    return source_settings, source_json


def role_settings(
    resolved: Any,
    stage: str,
    *,
    backend_role: str | None = None,
    member_index: int | None = None,
) -> Any:
    """Resolve the selected transport; no provider lookup fallback exists."""
    from dataclasses import replace

    from .config import (
        VisionSettings,
        project_service_secret_loader,
        resolve_runtime_settings,
    )

    # Test-mode composition: only the typed, revalidated context may be read below.
    if getattr(getattr(resolved, "settings", None), "loopback_test_security", None) is not None:
        project_service_secret_loader(resolved)
    source_settings, source_json = validated_role_source(resolved)
    selection = source_settings.vlm
    if selection is None:
        raise UnsupportedVlmSetupError("role_selection_not_configured")
    descriptor: VlmProviderDescriptor | None
    if backend_role is not None:
        descriptor = backend_descriptor(
            source_settings, stage, backend_role, member_index=member_index
        )
        connection_name = descriptor.connection
        vision = (
            source_settings.require_vision()
            if connection_name == "vision"
            else VisionSettings.model_validate(selection.connections[connection_name])
        )
        descriptor.require_supported(vision)
    elif stage == VERIFICATION_STAGE:
        # No role selection: the verifier keeps the primary connection and its own
        # wiring, so it carries no descriptor and no call identity (VERIFIER-SELECT). The
        # source settings above were revalidated in full, which includes the registry check
        # of the connection against ``verification.model_id``; no stage skips it.
        descriptor, connection_name = None, "vision"
        vision = source_settings.require_vision()
    else:
        descriptor = selection.descriptor(stage)
        connection_name = descriptor.connection
        vision = (
            source_settings.require_vision()
            if connection_name == "vision"
            else VisionSettings.model_validate(selection.connections[connection_name])
        )
        descriptor.require_supported(vision)
    if vision.deployment_mode == "external":
        from urllib.parse import urlsplit

        if (
            any(urlsplit(entry.url).scheme != "https" for entry in vision.endpoints)
            or vision.service_api_key_file is None
        ):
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
            if other.endpoint_mode == "managed_local" and other.connection != connection_name:
                raise UnsupportedVlmSetupError("multiple_managed_role_topologies")
    if resolved.settings.vision == vision:
        return replace(resolved, vlm_source_config_json=source_json)
    selected = resolve_runtime_settings(
        source_settings, resolved.project_paths.root, role_vision=vision
    )
    return replace(
        selected,
        config_path=resolved.config_path,
        service_credential_root=resolved.service_credential_root,
        vlm_source_config_json=source_json,
    )


def role_call_identity(
    resolved: Any, stage: str, *, backend_role: str | None = None, member_index: int | None = None
) -> dict[str, Any]:
    if stage == VERIFICATION_STAGE:
        raise UnsupportedVlmSetupError("verifier_identity_not_owned_by_role_selection")
    selected = role_settings(resolved, stage, backend_role=backend_role, member_index=member_index)
    descriptor = (
        selected.settings.vlm.descriptor(stage)
        if backend_role is None
        else backend_descriptor(selected.settings, stage, backend_role, member_index=member_index)
    )
    identity: dict[str, Any] = {
        "identity_source": (
            "configured_external_expectation"
            if descriptor.endpoint_mode != "managed_local"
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
    labels = served_proof_labels(selected.settings.require_vision(), descriptor)
    if labels is not None:
        # R2: the proof the evidence rests on is a named field, not only part of the connection.
        identity["served_model_proof"] = labels
    return identity


def served_proof_labels(vision: Any, descriptor: VlmProviderDescriptor) -> dict[str, str] | None:
    """Proof labels of a connection with a ``served_model`` block, or ``None`` without one.

    No runtime proves a hash of a served model, so a hash table beside a block is only ever
    ``declared``; ``none`` says the descriptor claims no hash. Without a block the registry
    compares the exact hashes (managed artifacts by the supervisor manifest), so no label applies.
    """

    if vision.served_model is None:
        return None
    return {
        "name_proof": vision.served_model.name_proof,
        "artifact_proof": vision.served_model.artifact_proof,
        "hash_proof": "declared" if descriptor.artifact_hashes else "none",
    }


def validate_role_call_identity(identity: Mapping[str, Any], *, model: str, runtime: str) -> None:
    """Revalidate captured producing identity and connection before dispatch."""
    from .config import VisionSettings

    descriptor = VlmProviderDescriptor.model_validate(identity.get("descriptor"))
    connection = VisionSettings.model_validate(identity.get("connection"))
    descriptor.require_supported(connection)
    if identity.get("served_model_proof") != served_proof_labels(connection, descriptor):
        raise ValueError("VLM call identity is inconsistent")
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


def _configured_local_planner(resolved: Any) -> tuple[Any, VlmProviderDescriptor]:
    from .vlm_backends import bound_backend, local_backend_override, planner_writer_role

    role = planner_writer_role(resolved.settings)
    backend = bound_backend(resolved.settings, role)
    # Qwen-only reviewed authorizations retain the local planner identity even when the
    # merged author is cloud: the cloud receipt cannot match that local identity.
    if backend is None or backend.provider != PROVIDER_LOCAL:
        role = "edit_planner"
    override = local_backend_override(resolved.settings, role, "planner")
    selected = role_settings(resolved, "planner", backend_role=override)
    descriptor = (
        selected.settings.vlm.descriptor("planner")
        if override is None
        else backend_descriptor(selected.settings, "planner", override)
    )
    return selected, descriptor


def configured_planner_identity(resolved: Any) -> tuple[str, str]:
    """Existing provider/model identities; registry keys and wire aliases are not corroboration."""
    from .requirement_ledger import LOCAL_PLANNER_PROVIDER_ID

    _, descriptor = _configured_local_planner(resolved)
    return LOCAL_PLANNER_PROVIDER_ID, descriptor.model_id


def is_configured_planner_model(resolved: Any, model_id: str) -> bool:
    selected, descriptor = _configured_local_planner(resolved)
    return model_id in {
        descriptor.model_id,
        selected.settings.require_vision().model_alias,
    }
