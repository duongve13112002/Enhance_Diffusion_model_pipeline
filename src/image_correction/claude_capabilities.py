"""Hash-bound Claude model capabilities from dated primary-document summaries."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Final, Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from image_correction.claude_settings import CLAUDE_CALL_ROLES, ClaudeSettings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, validate_json_bounded
from image_correction.paths import ProjectPaths

# Safety-bound parser limit: capability inventory is small and contains no payloads.
MAX_SNAPSHOT_BYTES = 262_144


class ClaudeSetupError(ValueError):
    """Fixed setup refusal which cannot reflect credentials or provider text.

    ``code`` is the closed reason a caller may record; the message is never recorded.
    """

    code: str = "claude_setup_refused"


# Closed diagnostic vocabulary. These values describe execution and never grant a call.
ClaudeRefusalStage = Literal[
    "request_admission",
    "request_preparation",
    "client_setup",
    "ledger_reservation",
    "ledger_dispatch",
]
ClaudeRefusalCode = Literal[
    "named_edit_binding_refused",
    "named_edit_call_refused",
    "named_edit_registration_refused",
    "named_edit_job_not_registered",
    "named_edit_candidate_refused",
    "named_edit_role_refused",
    "named_edit_slot_refused",
    "named_edit_attachment_refused",
    "named_edit_slot_already_reserved",
    "claude_arm_job_unbound",
    "claude_arm_job_refused",
    "claude_request_preparation_refused",
    "claude_setup_refused",
    "claude_ledger_refused",
]
NAMED_EDIT_SLOT_RESERVED: Final = "named_edit_slot_already_reserved"


class ClaudePreDispatchError(ClaudeSetupError):
    """A closed local refusal observed before transport authorization was used."""

    def __init__(
        self, stage: ClaudeRefusalStage, code: ClaudeRefusalCode, cause: BaseException | None = None
    ) -> None:
        super().__init__(code)
        self.stage = stage
        self.refusal_code = code
        self.code = code
        self.failure_type = type(cause if cause is not None else self).__name__


WINDOW_EXHAUSTED_CODE: Final = "window_exhausted"
# Protocol-bound: why an arm-window call (an edit verification) was not made; every one of them
# leaves the result unverified, never a pass and never a local fallback (decisions 412, 527).
ARM_WINDOW_REFUSAL_CODES: Final = frozenset(
    {WINDOW_EXHAUSTED_CODE, "arm_job_not_registered", NAMED_EDIT_SLOT_RESERVED}
)


class ClaudeWindowRefusedError(ClaudeSetupError):
    """The arm window did not admit the call (spent, refused or unregistered); nothing was sent."""

    def __init__(self, code: str = WINDOW_EXHAUSTED_CODE) -> None:
        if code not in ARM_WINDOW_REFUSAL_CODES:
            raise ValueError("unknown arm window refusal code")
        super().__init__("The primary VLM arm window did not admit the call.")
        self.code = code


class ClaudeImageTransferError(ClaudeSetupError):
    """An image the transfer fit refused (``image_transfer_unfittable`` or ``..._undecodable``)."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


class ClaudeSpatialEvidenceError(ClaudeSetupError):
    def __init__(self) -> None:
        super().__init__(
            "Claude spatial evidence requires canonical EXIF orientation; "
            "canonicalize the source upstream"
        )


def refuse_noncanonical_spatial_exif(data: bytes) -> None:
    """Inspect EXIF metadata only; never transpose or decode spatial pixels."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            orientation = opened.getexif().get(274, 1)
            if type(orientation) is not int or orientation not in range(1, 9):
                raise ClaudeSetupError("Claude EXIF orientation is invalid")
            if orientation != 1:
                raise ClaudeSpatialEvidenceError()
    except ClaudeSetupError:
        raise
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ClaudeSetupError("Claude spatial image metadata is invalid") from None


class CapabilityModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ClaudeModelCapabilities(CapabilityModel):
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    lifecycle: Literal["active", "deprecated", "retired"]
    vision: StrictBool
    structured_output: StrictBool
    thinking_types: tuple[Literal["adaptive", "enabled", "disabled"], ...]
    effort_levels: tuple[Literal["low", "medium", "high", "xhigh", "max"], ...]
    default_effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_input_tokens: StrictInt = Field(ge=1)
    max_output_tokens: StrictInt = Field(ge=1)
    max_images: StrictInt = Field(ge=1)
    max_base64_image_bytes: StrictInt = Field(ge=1)
    max_request_bytes: StrictInt = Field(ge=1)
    max_image_edge: StrictInt = Field(ge=1)
    many_images_threshold: StrictInt = Field(ge=1)
    many_images_max_edge: StrictInt = Field(ge=1)
    allowed_temperatures: tuple[StrictFloat, ...]
    retirement_not_before: str | None
    source_urls: tuple[str, ...] = Field(min_length=1)
    checked_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    evidence_class: Literal["primary_documentation_summary"]
    qualification: Literal["not_live_qualified"]
    unconfirmed: tuple[str, ...]


class ClaudeDocumentedExclusion(CapabilityModel):
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    thinking_always_on: Literal[True]
    reason: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    checked_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    evidence_class: Literal["primary_documentation_summary"]


class ClaudeCapabilitySnapshot(CapabilityModel):
    schema_version: Literal["claude-capabilities-v1"]
    documented_exclusions: tuple[ClaudeDocumentedExclusion, ...]
    models: tuple[ClaudeModelCapabilities, ...] = Field(min_length=1)


def load_capabilities(paths: ProjectPaths, settings: ClaudeSettings) -> ClaudeModelCapabilities:
    """Refuse uncovered models or incompatible settings before budget admission."""
    path = paths.resolve(
        settings.capability_snapshot_path.replace("\\", "/"),
        approved_directories={"configs"},
        require_exists=True,
    )
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
        if (
            len(raw) > MAX_SNAPSHOT_BYTES
            or hashlib.sha256(raw).hexdigest() != settings.capability_snapshot_sha256
        ):
            raise ClaudeSetupError("Claude capability snapshot integrity failed")
        snapshot = validate_json_bounded(
            ClaudeCapabilitySnapshot, raw, max_depth=MAX_REQUEST_JSON_DEPTH
        )
    except (OSError, ValueError):
        raise ClaudeSetupError("Claude capability snapshot integrity failed") from None
    identities = [item.model_id for item in snapshot.models]
    if len(identities) != len(set(identities)):
        raise ClaudeSetupError("Claude capability snapshot has duplicate model identities")
    matches = [item for item in snapshot.models if item.model_id == settings.model_id]
    if not matches:
        raise ClaudeSetupError("Configured Claude model is not covered by the capability snapshot")
    model = matches[0]
    validate_capabilities(model, settings)
    return model


def validate_capabilities(model: ClaudeModelCapabilities, settings: ClaudeSettings) -> None:
    if model.model_id != settings.model_id or model.lifecycle == "retired":
        raise ClaudeSetupError("Claude model identity is unavailable")
    if not model.vision:
        raise ClaudeSetupError("Claude model snapshot does not cover vision")
    if (
        any(
            settings.effective_response_format_mode(role) == "json_schema"
            for role in CLAUDE_CALL_ROLES
        )
        and not model.structured_output
    ):
        raise ClaudeSetupError("Claude model snapshot does not cover structured output")
    # Every row of the table is checked, whether or not its role is enabled (decision 540): the
    # profile is one reviewed artifact, and a row for a disabled role must not rot unnoticed.
    for role in CLAUDE_CALL_ROLES:
        row = settings.role_inference.for_role(role)
        if row.thinking_mode != "default" and row.thinking_mode not in model.thinking_types:
            raise ClaudeSetupError(f"Claude model snapshot does not cover the {role} thinking type")
        if row.effort is not None and row.effort not in model.effort_levels:
            raise ClaudeSetupError(f"Claude model snapshot does not cover the {role} effort level")
        effective_effort = row.effort or model.default_effort
        if row.thinking_mode == "disabled" and effective_effort in {"xhigh", "max"}:
            raise ClaudeSetupError(
                f"Claude disabled thinking is incompatible with the {role} effort"
            )
    if settings.max_output_tokens > model.max_output_tokens:
        raise ClaudeSetupError("Claude output token budget exceeds the snapshot limit")
    if (
        settings.max_images > model.max_images
        or settings.max_total_image_bytes > model.max_request_bytes
    ):
        raise ClaudeSetupError("Claude image budget exceeds the snapshot limit")
    transfer = settings.image_transfer
    # The profile states the bound the deployment works to; the documented API limit (the
    # snapshot) is the ceiling it may not exceed, on the base64 form that is actually sent.
    if (
        4 * ((transfer.max_transfer_bytes + 2) // 3) > model.max_base64_image_bytes
        or transfer.max_edge_px > model.max_image_edge
    ):
        raise ClaudeSetupError("Claude image transfer bound exceeds the snapshot limit")
    if (
        settings.sampling_temperature is not None
        and settings.sampling_temperature not in model.allowed_temperatures
    ):
        raise ClaudeSetupError("Claude model snapshot does not cover this temperature")


def resolve_claude_storage(paths: ProjectPaths, settings: ClaudeSettings) -> dict[str, Path]:
    """Resolve paths without opening a credential or creating durable storage."""
    return {
        "claude_call_ledger": paths.resolve(
            settings.ledger.path.replace("\\", "/"), approved_directories={"runs"}
        ),
        "claude_evidence": paths.resolve(
            settings.evidence_directory.replace("\\", "/"), approved_directories={"runs"}
        ),
        "claude_capability_snapshot": paths.resolve(
            settings.capability_snapshot_path.replace("\\", "/"), approved_directories={"configs"}
        ),
        "claude_escalation_disagreements": paths.resolve(
            settings.escalation.disagreement_directory.replace("\\", "/"),
            approved_directories={"runs"},
        ),
    }
