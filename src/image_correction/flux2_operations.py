"""FLUX unmasked operation policy and independently bound capability evidence."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, StrictFloat, StrictInt, StrictStr, model_validator

from .editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    MaskTransport,
    ReferenceSupport,
)
from .image_generation import (
    GenerationModel,
    implementation_digest,
    json_digest,
    strict_generation_json,
)
from .paths import resolve_project_path

# Protocol-bound operation identity. No checkpoint/model allowlist belongs here.
GLOBAL_EDIT_CAPABILITY_SUFFIX = "-global"
GLOBAL_EDIT_EVIDENCE_SCHEMA = "flux2-global-edit-v1"


class FluxGlobalEditSettings(GenerationModel):
    """Independent global inference policy; resource and deadline bounds remain shared."""

    mode: Literal["disabled", "qualification", "qualified"]
    # Artifact-bound (class artifact-bound, decision 589 check): the pinned FLUX.2 Klein
    # checkpoint is step-wise distilled. The loader refuses a pipeline whose
    # ``config.is_distilled`` is not true (``flux2_image_backend._load``), the WeeLLM builder is
    # constructed with ``is_distilled=True`` (``flux2_editor``), and diffusers 0.41.0.dev0
    # ``Flux2KleinPipeline`` disables classifier-free guidance for a distilled model and ignores
    # ``guidance_scale > 1`` (``do_classifier_free_guidance``, ``check_inputs`` warning). Any other
    # value would be silently ineffective, so the single value is the model's, not a user choice.
    guidance_scale: StrictFloat = Field(ge=1.0, le=1.0)
    inference_steps: StrictInt = Field(ge=1)
    reference_hard_limit: StrictInt = Field(ge=0)
    reference_soft_limit: StrictInt = Field(ge=0)
    reference_overflow_mode: Literal["strict", "warning"]
    max_total_reference_pixels: StrictInt = Field(ge=1)
    evidence_path: StrictStr | None
    evidence_sha256: StrictStr | None = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def evidence_pair(self) -> Self:
        if self.reference_soft_limit > self.reference_hard_limit:
            raise ValueError("global reference soft limit exceeds hard limit")
        if (self.evidence_path is None) != (self.evidence_sha256 is None):
            raise ValueError("global edit evidence pair incomplete")
        if self.mode == "qualified" and self.evidence_path is None:
            raise ValueError("qualified global edit requires evidence")
        return self


def parse_global_edit_settings(value: str) -> FluxGlobalEditSettings:
    return FluxGlobalEditSettings.model_validate(strict_generation_json(value.encode()))


def global_edit_capability(
    base: EditorCapabilities, *, reference_cap: int | None = None
) -> EditorCapabilities:
    """Build the internal semantic-only projection; caller owns qualification gating."""
    values = base.model_dump()
    values.update(
        capability_id=hashlib.sha256(base.capability_id.encode()).hexdigest()
        + GLOBAL_EDIT_CAPABILITY_SUFFIX,
        mask_transport=MaskTransport.NONE,
        mask_execution_evidence=None,
        pixel_exact_evidence=None,
        # Native-mask micro-batch evidence cannot qualify unmasked conditioning.
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        concurrency_evidence=None,
    )
    if reference_cap is not None:
        values.update(
            max_reference_images=reference_cap,
            reference_support=(
                ReferenceSupport.NONE
                if reference_cap == 0
                else ReferenceSupport.SINGLE
                if reference_cap == 1
                else ReferenceSupport.MULTIPLE
            ),
        )
    return EditorCapabilities.model_validate(values)


def require_global_edit_evidence(
    root: Path,
    settings: FluxGlobalEditSettings,
    *,
    identity: dict[str, str],
    configuration: dict[str, Any],
    deployment: dict[str, Any],
) -> dict[str, Any] | None:
    if settings.mode != "qualified":
        return None
    try:
        assert settings.evidence_path is not None
        path = resolve_project_path(
            root, settings.evidence_path, approved_directories={"runs"}, require_exists=True
        )
        with path.open("rb") as handle:
            data = handle.read((1 << 20) + 1)
        if len(data) > 1 << 20 or hashlib.sha256(data).hexdigest() != settings.evidence_sha256:
            raise ValueError
        report = strict_generation_json(data)
        expected = {
            "schema": GLOBAL_EDIT_EVIDENCE_SCHEMA,
            "evidence_type": "gpu_live",
            "identity": identity,
            "configuration_sha256": json_digest(configuration),
            "implementation_sha256": implementation_digest(),
            "deployment": deployment,
            "passed": True,
        }
        if not isinstance(report, dict) or json_digest(report) != json_digest(expected):
            raise ValueError
        return report
    except (OSError, ValueError, TypeError, AssertionError):
        raise ValueError("global edit evidence invalid") from None
