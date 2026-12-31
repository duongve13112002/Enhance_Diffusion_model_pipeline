# Copyright 2026 Ideogram AI and The HuggingFace Team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Restore unchanged pixels, adapted from Diffusers' Ideogram 4.6 snapback.

Use the displayed sRGB canvas, reuse the distance map for the LAB ring, keep
strong exterior edits visible, and record restoration and verification evidence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from dataclasses import dataclass
from typing import Final, Literal, NamedTuple, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, model_validator

from image_correction.contracts import Sha256Digest
from image_correction.deterministic_composite import (
    CompositeCode,
    CompositeRefusalError,
    canonical_rgba8,
    decode_support_mask,
    encode_color_png,
)
from image_correction.editor_contracts import ImagePayload
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationReport,
    UnitRatio,
    is_editor_placed_shape,
)

# Protocol-bound constants for the snapback algorithm and lossless artifact encoding.
_RGB_MAX = 255
_CHAMFER_MASK_SIZE = 5
_PNG_COMPRESSION = 1
_SCHEMA: Final = "keep-unchanged/1"
# Protocol-bound: the skip reason in the evidence, the label and the response header.
SKIP_GLOBAL_EDIT: Final = "global_edit"
SKIP_REQUESTED_OFF: Final = "requested_off"
# The delivered picture is the edit's own composite, which already keeps every outside pixel.
SKIP_COMPOSITE: Final = "deterministic_composite"
RESTORE_OVERRIDE_REFUSED: Final = "keep_unchanged_override_refused"
RESTORE_OFF_REFUSED: Final = CompositeCode.KEEP_UNCHANGED_OFF_REFUSED.value


class KeepUnchangedOverrideError(ValueError):
    """A request supplied a restore value that the deployment does not admit."""

    def __init__(self, code: str = RESTORE_OVERRIDE_REFUSED) -> None:
        super().__init__(code)
        self.code = code


class EditDelivery(NamedTuple):
    """What one edit may deliver: its own composite or not, and the refusal of the choice."""

    composited: bool
    refusal: str | None


def edit_delivery(
    *,
    composite_route: bool,
    has_user_mask: bool,
    whole_picture: bool | None,
    requested: bool | None,
    override_refused: bool = False,
) -> EditDelivery:
    """The one decision on whether an edit is composited and whether Off can be honoured.

    Admission, the route and pass preflights, the result record and the job store all call it.
    ``whole_picture`` is the scope of the reviewed plan (some region is the whole picture);
    ``None`` means no plan exists yet. A composite route composites every edit without such a
    region. Off is refused there for every bounded edit: the composite, or for a masked
    whole-picture plan the restoration, is what keeps the picture outside the bounds.
    """

    refusal = None
    if requested is not None and override_refused:
        refusal = RESTORE_OVERRIDE_REFUSED
    elif requested is False and composite_route and (has_user_mask or whole_picture is False):
        refusal = RESTORE_OFF_REFUSED
    return EditDelivery(composite_route and whole_picture is False, refusal)


def off_refused(reason_codes: Collection[str]) -> bool:
    """Whether a recorded result carries the Off refusal of ``edit_delivery``."""

    return RESTORE_OFF_REFUSED in reason_codes


class LegacyKeepUnchangedSettings(BaseModel):
    """Read stored evidence from before global restoration was measured against a limit."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    enabled: StrictBool
    difference_threshold: StrictFloat = Field(gt=0, le=_RGB_MAX, allow_inf_nan=False)
    blur_sigma: StrictFloat = Field(ge=0, allow_inf_nan=False)
    transition_width: StrictFloat = Field(ge=0, allow_inf_nan=False)
    color_match: StrictBool


class LimitedKeepUnchangedSettings(LegacyKeepUnchangedSettings):
    """Read stored evidence from before a route chose its policy for global edits."""

    max_global_restored_fraction: UnitRatio


class GlobalKeepUnchangedSettings(LimitedKeepUnchangedSettings):
    global_edit_policy: Literal["restore_with_limit", "skip_restore"]


class KeepUnchangedSettings(GlobalKeepUnchangedSettings):
    request_override: Literal["allow", "refuse"]


# Evidence and replay keys keep the settings shape of the version that wrote them.
StoredKeepUnchangedSettings = (
    KeepUnchangedSettings
    | GlobalKeepUnchangedSettings
    | LimitedKeepUnchangedSettings
    | LegacyKeepUnchangedSettings
)


def _restores_with_limit(settings: StoredKeepUnchangedSettings) -> bool:
    """Whether the global limit applies; it was the only behaviour before the policy."""
    return (
        not isinstance(settings, GlobalKeepUnchangedSettings)
        or settings.global_edit_policy == "restore_with_limit"
    )


def skips_global_restore(
    settings: StoredKeepUnchangedSettings, *, global_edit: bool, has_user_mask: bool
) -> bool:
    """Whether a whole-picture edit keeps the raw picture on this route.

    A user mask bounds the edit: restoration never rolls back pixels inside it, and the
    pixels outside it stay the source's, so a masked edit is restored under both policies.
    """
    return not _restores_with_limit(settings) and global_edit and not has_user_mask


def require_opencv(
    settings: KeepUnchangedSettings, *, setting_path: str, requested: bool = False
) -> None:
    if settings.enabled or requested:
        try:
            import cv2  # noqa: F401
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise ValueError(
                f"{setting_path} requires an importable opencv-python-headless (cv2)"
            ) from error


def restoration_enabled(
    settings: StoredKeepUnchangedSettings,
    requested: bool | None,
    *,
    global_edit: bool,
    has_user_mask: bool,
) -> bool:
    if requested is not None:
        if not isinstance(settings, KeepUnchangedSettings) or settings.request_override != "allow":
            raise KeepUnchangedOverrideError(RESTORE_OVERRIDE_REFUSED)
        return requested
    return settings.enabled and not skips_global_restore(
        settings, global_edit=global_edit, has_user_mask=has_user_mask
    )


@dataclass(frozen=True, slots=True)
class RestoredPixels:
    image: Image.Image
    restored_fraction: float
    lost_edit: bool
    strong_outside_mask: bool


@dataclass(frozen=True, slots=True)
class KeepUnchangedLimits:
    settings: KeepUnchangedSettings
    max_image_pixels: int
    max_candidate_bytes: int


def restore_pixels(
    source: Image.Image,
    candidate: Image.Image,
    settings: KeepUnchangedSettings,
    mask: Image.Image | None = None,
) -> RestoredPixels:
    """Blend same-canvas opaque RGB(A) pixels while preserving the candidate's mode."""
    if source.size != candidate.size or candidate.mode not in ("RGB", "RGBA"):
        raise ValueError("restoration requires matching RGB(A) canvases")
    if not settings.enabled:
        return RestoredPixels(candidate, 0.0, False, False)
    import cv2
    import numpy as np

    source_samples = np.asarray(source.convert("RGB"))
    ref = source_samples.astype(np.float32)
    raw = np.asarray(candidate.convert("RGB"), dtype=np.float32)
    difference = np.abs(raw - ref).mean(axis=-1)
    if not difference.any():
        return RestoredPixels(candidate, 0.0, True, False)
    blurred = (
        cv2.GaussianBlur(difference, (0, 0), settings.blur_sigma)
        if settings.blur_sigma
        else difference
    )
    core = blurred >= settings.difference_threshold
    outside = None
    if mask is not None:
        if mask.size != source.size or mask.mode != "L":
            raise ValueError("restoration requires a same-canvas grayscale mask")
        inside = np.asarray(mask) == _RGB_MAX
        outside = (~inside) & (difference >= settings.difference_threshold)
        core |= inside | outside

    output = raw
    if not core.any():
        result = ref.astype(np.uint8)
    elif core.all():
        result = raw.astype(np.uint8)
    else:
        width = settings.transition_width
        if width:
            distance = cv2.distanceTransform(
                (~core).astype(np.uint8), cv2.DIST_L2, _CHAMFER_MASK_SIZE
            )
            ring = (~core) & (distance <= width)
            if settings.color_match and ring.any():
                candidate_lab = cv2.cvtColor(raw / _RGB_MAX, cv2.COLOR_RGB2LAB)
                # Convert only the reference samples used to estimate the shift.
                source_ring = (ref[ring] / _RGB_MAX)[None, :, :]
                source_lab = cv2.cvtColor(source_ring, cv2.COLOR_RGB2LAB)[0]
                candidate_lab += source_lab.mean(axis=0) - candidate_lab[ring].mean(axis=0)
                output = np.rint(cv2.cvtColor(candidate_lab, cv2.COLOR_LAB2RGB) * _RGB_MAX)
            weight = np.clip(1 - distance / width, 0, 1)
            weight = weight * weight * (3 - 2 * weight)
        else:
            weight = core.astype(np.float32)
        weight = weight[..., None]
        result = (ref * (1 - weight) + output * weight).clip(0, _RGB_MAX).astype(np.uint8)
    strong_outside = outside is not None and bool(outside.any())
    if outside is not None:
        # Decision 1200: preserve visible exterior drift for verification.
        result[outside] = raw[outside].astype(np.uint8)
    np.copyto(result, source_samples, where=(difference == 0)[..., None])
    same_as_source = (result == ref).all(axis=-1)
    restored = same_as_source & (difference != 0)
    return RestoredPixels(
        image=Image.fromarray(result).convert(candidate.mode),
        restored_fraction=float(restored.mean()),
        lost_edit=bool(same_as_source.all()),
        strong_outside_mask=strong_outside,
    )


class KeepUnchangedEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["keep-unchanged/1"] = _SCHEMA
    settings: StoredKeepUnchangedSettings
    global_edit: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    requested: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    effective: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    source_sha256: Sha256Digest
    raw_sha256: Sha256Digest
    final_sha256: Sha256Digest
    user_mask_sha256: Sha256Digest | None
    restored_fraction: StrictFloat = Field(ge=0, le=1, allow_inf_nan=False)
    skip_reason: str | None
    lost_edit: StrictBool
    strong_outside_mask: StrictBool
    raw_technical_report: TechnicalVerificationReport

    @model_validator(mode="after")
    def global_scope_is_recorded(self) -> Self:
        limited = isinstance(self.settings, LimitedKeepUnchangedSettings)
        if limited != (self.global_edit is not None):
            raise ValueError("restoration settings and recorded global scope differ")
        # A skip waives every restoration gate, so this one must follow from the bound policy.
        skips = self.requested is None and skips_global_restore(
            self.settings,
            global_edit=bool(self.global_edit),
            has_user_mask=self.user_mask_sha256 is not None,
        )
        if (skips and self.skip_reason is None) or (
            self.skip_reason == SKIP_GLOBAL_EDIT and not skips
        ):
            raise ValueError("recorded restoration skip differs from the global edit policy")
        if isinstance(self.settings, KeepUnchangedSettings):
            enabled = restoration_enabled(
                self.settings,
                self.requested,
                global_edit=bool(self.global_edit),
                has_user_mask=self.user_mask_sha256 is not None,
            )
            if enabled is not self.effective or (not enabled and self.skip_reason is None):
                raise ValueError("recorded restoration choice differs from the bound policy")
            if self.requested is True and self.skip_reason == "disabled":
                raise ValueError("an enabled request cannot record a disabled route")
        elif self.requested is not None or self.effective is not None:
            raise ValueError("legacy restoration settings cannot record a request override")
        if (self.skip_reason == SKIP_REQUESTED_OFF) != (self.requested is False):
            raise ValueError("recorded restoration skip differs from the requested value")
        if self.requested is False and (
            self.restored_fraction or self.lost_edit or self.strong_outside_mask
        ):
            raise ValueError("requested-off restoration cannot change pixels")
        return self

    @property
    def delivery_skip_reason(self) -> str | None:
        # Older labels have no advisory field. Disabled routes are an explicit choice.
        if self.global_edit is None or self.skip_reason == "disabled":
            return None
        return self.skip_reason

    @property
    def edit_restored_away(self) -> bool:
        """The editor did edit, and the restoration brought every pixel back to the source.

        ``lost_edit`` alone also holds for an editor that returned the source itself; that
        candidate is a source reuse and stays rejected.
        """
        return self.lost_edit and any(
            check.check_id is TechnicalCheckId.SOURCE_REUSE
            and check.status is TechnicalCheckStatus.PASSED
            for check in self.raw_technical_report.checks
        )

    @property
    def blocking_reasons(self) -> tuple[str, ...]:
        if self.skip_reason is not None:
            return ()
        reasons = []
        if self.lost_edit:
            reasons.append("keep_unchanged_edit_lost")
        elif (
            self.global_edit
            and isinstance(self.settings, LimitedKeepUnchangedSettings)
            and (self.requested is True or _restores_with_limit(self.settings))
            and self.restored_fraction > self.settings.max_global_restored_fraction
        ):
            reasons.append("keep_unchanged_global_edit_partially_lost")
        if self.strong_outside_mask:
            reasons.append("keep_unchanged_outside_user_mask")
        raw = self.raw_technical_report
        if raw.outcome is not TechnicalOutcome.PASSED and not is_editor_placed_shape(raw):
            reasons.append("keep_unchanged_raw_check_unresolved")
        return tuple(reasons)


def restore_candidate(
    source: ImagePayload,
    raw: ImagePayload,
    settings: KeepUnchangedSettings,
    *,
    max_image_pixels: int,
    max_candidate_bytes: int,
    user_mask_png: bytes | None,
) -> tuple[bytes, RestoredPixels | None, str | None]:
    """Apply the pure transform under the route's existing byte and pixel bounds."""
    if source.descriptor.size != raw.descriptor.size:
        return raw.data, None, "canvas_mismatch"
    try:
        src = canonical_rgba8(
            source.data, max_image_pixels=max_image_pixels, role="source", normalize_srgb=True
        )
        candidate = canonical_rgba8(
            raw.data, max_image_pixels=max_image_pixels, role="candidate", normalize_srgb=True
        )
        if src.size != candidate.size:
            return raw.data, None, "canvas_mismatch"
        mask = (
            None
            if user_mask_png is None
            else decode_support_mask(user_mask_png, width=src.size[0], height=src.size[1]).image
        )
    except CompositeRefusalError as error:
        return raw.data, None, error.code.value
    decoded = candidate.rgba.convert(candidate.decoded_mode)
    result = restore_pixels(src.rgba, decoded, settings, mask)
    if result.image.tobytes() == decoded.tobytes():
        return raw.data, result, None
    final = encode_color_png(result.image, src.color, _PNG_COMPRESSION)
    if len(final) > max_candidate_bytes:
        return raw.data, None, "final_byte_limit"
    return final, result, None


def evidence_for(
    source: ImagePayload,
    raw: ImagePayload,
    final: ImagePayload,
    settings: KeepUnchangedSettings,
    raw_technical_report: TechnicalVerificationReport,
    user_mask_png: bytes | None,
    pixels: RestoredPixels | None,
    reason: str | None,
    *,
    global_edit: bool,
    requested: bool | None = None,
) -> KeepUnchangedEvidence:
    user_mask_sha256 = hashlib.sha256(user_mask_png).hexdigest() if user_mask_png else None
    return KeepUnchangedEvidence(
        settings=settings,
        global_edit=global_edit,
        requested=requested,
        effective=restoration_enabled(
            settings, requested, global_edit=global_edit, has_user_mask=user_mask_sha256 is not None
        ),
        source_sha256=source.descriptor.sha256,
        raw_sha256=raw.descriptor.sha256,
        final_sha256=final.descriptor.sha256,
        user_mask_sha256=user_mask_sha256,
        restored_fraction=0.0 if pixels is None else pixels.restored_fraction,
        skip_reason=reason,
        lost_edit=pixels is not None and pixels.lost_edit,
        strong_outside_mask=pixels is not None and pixels.strong_outside_mask,
        raw_technical_report=raw_technical_report,
    )
