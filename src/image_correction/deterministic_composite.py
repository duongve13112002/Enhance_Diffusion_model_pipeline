"""Transparent deterministic composite of a raw editor candidate over its source.

This is the narrow, user-selected exception to the no-reinsertion rule (CLAUDE.md
section 10). The final image takes candidate pixels only inside the reviewed binary
support mask and source pixels everywhere else. The raw candidate bytes are never
modified; the final is a separate lossless PNG whose provenance binds the source,
mask, raw and final hashes and states that the editor itself did not preserve the
outside pixels. Every comparison uses decoded, EXIF-corrected RGBA8 pixels.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import struct
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Self

import PIL
from PIL import Image, ImageChops, ImageFilter, PngImagePlugin
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    RegionKind,
    RegionSelection,
)
from image_correction.contracts import Sha256Digest
from image_correction.editor_contracts import MAX_MASK_IMAGE_BYTES
from image_correction.image_headers import (
    ImageOrientationError,
    displayed_image,
    read_image_orientation,
    read_png_structure,
)

if TYPE_CHECKING:
    from numpy.typing import NDArray

COMPOSITE_PROVENANCE_SCHEMA: Literal["deterministic_composite_v1"] = "deterministic_composite_v1"
# Protocol identity emitted only after decoded-pixel verification, never by a default.
COMPOSITE_VERIFICATION_SCHEMA: Literal["decoded_composite_verification_v1"] = (
    "decoded_composite_verification_v1"
)
# Bounded validation limit of zlib/PNG compression levels (protocol-bound).
MAX_PNG_COMPRESS_LEVEL = 9
# Resampling filters (R2 WP12-A2 decision 35; Pillow 12.3.0, N039). The route's
# ``restore_resample`` (R3-EXPLICIT-CONFIG, decision 314) names the filter that restores a
# downscaled candidate: the allowlist is the Pillow ``Resampling`` members that interpolate
# without a mode-specific caveat (protocol-bound names); profiles state ``bicubic``, the
# decision 35 value. Masks use nearest so they stay binary.
RestoreResample = Literal["bilinear", "bicubic", "lanczos"]
RESTORE_RESAMPLE_FILTERS: dict[str, Image.Resampling] = {
    "bilinear": Image.Resampling.BILINEAR,
    "bicubic": Image.Resampling.BICUBIC,
    "lanczos": Image.Resampling.LANCZOS,
}
# Edit operation kinds a profile may select for mask dilation (protocol-bound: the planner's
# ``EditOperationKind`` wire values; a test pins the two lists together).
MaskDilationOperation = Literal[
    "attribute", "add", "remove", "replace", "reshape_pose", "interaction", "relation", "global"
]
# ``all`` dilates every edit; ``remove_only`` is the decision 973 shorthand for ``("remove",)``;
# a non-empty tuple of operation kinds dilates only a plan whose every edit is one of them.
MaskDilationScope = Literal["all", "remove_only"] | tuple[EditOperationKind, ...]
# EXIF orientation tag (protocol-bound, EXIF 2.32 table 4).
# Only these decoded modes map to RGBA8 without an interpretation choice (safety-bound).
_CANONICAL_MODES = frozenset({"RGB", "RGBA"})
_DECODABLE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Pillow ``point`` lookup table: any nonzero value becomes 255.
_BINARY_TABLE = [0] + [255] * 255
# PNG wire facts (protocol-bound, PNG 3rd edition): signature, IHDR bit-depth offset and
# the colour-interpretation chunks. Canonical RGBA8 needs 8-bit samples; Pillow would
# otherwise silently keep only the high byte of a 16-bit sample.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_REQUIRED_BIT_DEPTH = 8
# Colour chunks carried from the source into the final and compared with the candidate.
_PNG_CARRIED_COLOR_CHUNKS = (b"gAMA", b"cHRM", b"sRGB")
# Colour chunks this composite cannot reproduce exactly are refused as ambiguous.
_PNG_REFUSED_COLOR_CHUNKS = frozenset({b"cICP", b"mDCV", b"cLLI", b"sBIT"})


class PreservationStrategyName(StrEnum):
    """Explicit per-route preservation strategy; there is no implicit fallback."""

    NATIVE_ONLY = "native_only"
    DETERMINISTIC_COMPOSITE = "deterministic_composite"


class CandidateColorMetadata(StrEnum):
    """What a composite route declares about the colour metadata of its raw candidates.

    ``untagged``: the editor writes candidates without iCCP, gAMA, cHRM or sRGB, so a
    source that carries an ICC profile, gAMA or cHRM cannot match and is refused before
    the editor call. Only a source whose sole colour metadata is an sRGB chunk accepts
    an untagged candidate, read as sRGB (decision 25).
    ``undeclared``: nothing is known in advance; only the post-call comparison applies.
    """

    UNTAGGED = "untagged"
    UNDECLARED = "undeclared"


@dataclass(frozen=True, slots=True)
class PreservationStrategy:
    """Validated route strategy plus the composite limits taken from its profile."""

    name: PreservationStrategyName
    inner_feather_px: int | None
    png_compress_level: int | None
    max_final_bytes: int | None
    max_image_pixels: int | None
    # The route's CPU budget for the seam and dilation passes over one request's pixels
    # (``(inner_feather_px + 2 * mask_dilation_px) * pixels``); null for ``native_only``.
    max_feather_pixel_passes: int | None
    candidate_color_metadata: CandidateColorMetadata | None
    # R3-EXPLICIT-CONFIG: the filter that restores a downscaled candidate; null for
    # ``native_only``, required for ``deterministic_composite`` (no source default).
    restore_resample: RestoreResample | None
    source_resample: RestoreResample | None
    # R2 WP12-A2 decision 30: square (chessboard) dilation of the reviewed support mask
    # for both the editor mask and the composite; the band is edit-permitted only here.
    mask_dilation_px: int
    # R2 WP12-A2 decision 35: the longest side sent to the editor; None sends the source
    # size. The candidate is resized back and composited inside the mask only.
    max_resolution: int | None
    # Decision 973: ``all`` dilates every edit; ``remove_only`` dilates only pure REMOVE
    # edits without forbidden region kinds, COUNT selections, active envelopes, or object_fit.
    # Decision 1004: a tuple of operation kinds generalises ``remove_only`` to any set of kinds.
    mask_dilation_scope: MaskDilationScope

    def __post_init__(self) -> None:
        if not isinstance(self.name, PreservationStrategyName):
            raise TypeError("preservation strategy name is invalid")
        scope = self.mask_dilation_scope
        if isinstance(scope, tuple):
            if (
                not scope
                or len(set(scope)) != len(scope)
                or not all(isinstance(kind, EditOperationKind) for kind in scope)
            ):
                raise ValueError("composite mask dilation scope is invalid")
        elif scope not in {"all", "remove_only"}:
            raise ValueError("composite mask dilation scope is invalid")
        values = (
            self.inner_feather_px,
            self.png_compress_level,
            self.max_final_bytes,
            self.max_image_pixels,
            self.max_feather_pixel_passes,
        )
        if type(self.mask_dilation_px) is not int or self.mask_dilation_px < 0:
            raise ValueError("composite mask dilation is out of bounds")
        if self.max_resolution is not None and (
            type(self.max_resolution) is not int or self.max_resolution < 1
        ):
            raise ValueError("route max resolution is out of bounds")
        if self.name is PreservationStrategyName.NATIVE_ONLY:
            if (
                any(value is not None for value in values)
                or self.candidate_color_metadata is not None
                or self.restore_resample is not None
                or self.source_resample is not None
                or self.mask_dilation_px
                or self.max_resolution is not None
                or self.mask_dilation_scope != "all"
            ):
                raise ValueError("native_only preservation takes no composite settings")
            return
        if any(type(value) is not int for value in values):
            raise ValueError("deterministic composite requires every integer setting")
        if not isinstance(self.candidate_color_metadata, CandidateColorMetadata):
            raise ValueError("deterministic composite requires a candidate colour declaration")
        if self.restore_resample not in RESTORE_RESAMPLE_FILTERS:
            raise ValueError("deterministic composite requires a restore resample filter")
        if self.source_resample not in RESTORE_RESAMPLE_FILTERS:
            raise ValueError("deterministic composite requires a source resample filter")
        assert self.inner_feather_px is not None
        assert self.png_compress_level is not None
        assert self.max_final_bytes is not None
        assert self.max_image_pixels is not None
        assert self.max_feather_pixel_passes is not None
        if self.inner_feather_px < 0:
            raise ValueError("composite inner feather width is out of bounds")
        if not 0 <= self.png_compress_level <= MAX_PNG_COMPRESS_LEVEL:
            raise ValueError("composite PNG compression level is out of bounds")
        if self.max_final_bytes < 1 or self.max_image_pixels < 1:
            raise ValueError("composite byte and pixel bounds must be positive")
        if self.max_feather_pixel_passes < 0:
            raise ValueError("composite feather pass budget cannot be negative")
        if dilation_inside_feather(
            self.mask_dilation_scope, self.mask_dilation_px, self.inner_feather_px
        ):
            raise ValueError(DILATION_BELOW_FEATHER_MESSAGE)

    @property
    def is_composite(self) -> bool:
        return self.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE


NATIVE_ONLY_PRESERVATION = PreservationStrategy(
    name=PreservationStrategyName.NATIVE_ONLY,
    inner_feather_px=None,
    png_compress_level=None,
    max_final_bytes=None,
    max_image_pixels=None,
    max_feather_pixel_passes=None,
    candidate_color_metadata=None,
    restore_resample=None,
    source_resample=None,
    mask_dilation_px=0,
    max_resolution=None,
    mask_dilation_scope="all",
)


_DILATION_FORBIDDEN_REGION_KINDS = frozenset(
    {RegionKind.PLACEMENT, RegionKind.GLOBAL, RegionKind.EDITOR_PLACED}
)
DILATION_BELOW_FEATHER_MESSAGE = (
    "a selective mask_dilation_scope needs mask_dilation_px >= inner_feather_px, so the seam "
    "ramp lies inside the grown band and not on the old object edge"
)


def dilation_inside_feather(
    scope: str | tuple[str, ...], dilation_px: int, feather_px: int
) -> bool:
    """Whether a selective scope grows the support by less than the seam ramp is wide.

    The ramp keeps ``1 - min(d, f + 1) / (f + 1)`` of the source at inside-distance ``d``; a band
    narrower than the ramp leaves the old edge colour in the composite (decision 1004). ``all``
    and a zero dilation are exempt: they never opt in to growing the support.
    """

    return scope != "all" and 0 < dilation_px < feather_px


def dilation_scope_operations(scope: MaskDilationScope) -> frozenset[EditOperationKind] | None:
    """Return the operation kinds ``scope`` dilates, or ``None`` for ``all``."""

    if scope == "all":
        return None
    if scope == "remove_only":
        return frozenset({EditOperationKind.REMOVE})
    assert isinstance(scope, tuple)
    return frozenset(scope)


def effective_mask_dilation_px(
    strategy: PreservationStrategy,
    plan: AuditPlan | None,
    evidence: object | None = None,
    *,
    object_fit_active: bool = False,
) -> int:
    """Return the active ``mask_dilation_px`` for ``plan`` under ``strategy.mask_dilation_scope``.

    ``all`` returns ``strategy.mask_dilation_px`` unchanged. A selective scope (``remove_only``
    or a tuple of operation kinds, decision 1004) applies it only when every edit's operation
    is one of the scope's kinds, no region uses ``PLACEMENT``, ``GLOBAL``, ``EDITOR_PLACED``,
    or ``COUNT``, and no plural/relation envelope or ``object_fit`` is active; otherwise it
    returns ``0``.
    """

    kinds = dilation_scope_operations(strategy.mask_dilation_scope)
    if kinds is None or strategy.mask_dilation_px == 0:
        return strategy.mask_dilation_px
    if plan is None or not plan.edits or not all(edit.operation in kinds for edit in plan.edits):
        return 0
    if any(region.kind in _DILATION_FORBIDDEN_REGION_KINDS for region in plan.regions):
        return 0
    if any(region.selection is RegionSelection.COUNT for region in plan.regions):
        return 0
    if object_fit_active:
        return 0
    if evidence is not None:
        plural_candidates = getattr(evidence, "plural_candidates", None)
        if plural_candidates and any(
            approval.approve_envelope for approval in plural_candidates.values()
        ):
            return 0
        if getattr(evidence, "support_envelopes", None):
            return 0
        if getattr(evidence, "relation_envelopes", None):
            return 0
        if getattr(evidence, "object_fit", None):
            return 0
    return strategy.mask_dilation_px


def effective_preservation_strategy(
    strategy: PreservationStrategy,
    plan: AuditPlan | None,
    evidence: object | None = None,
    *,
    object_fit_active: bool = False,
) -> PreservationStrategy:
    """Return ``strategy`` with ``mask_dilation_px`` set to :func:`effective_mask_dilation_px`."""

    effective_dilation = effective_mask_dilation_px(
        strategy,
        plan,
        evidence,
        object_fit_active=object_fit_active,
    )
    if effective_dilation == strategy.mask_dilation_px:
        return strategy
    return replace(strategy, mask_dilation_px=effective_dilation)


class CompositeCode(StrEnum):
    """Stable, data-free refusal and outcome codes of the composite boundary."""

    CANVAS_UNSUPPORTED = "composite_canvas_unsupported"
    SUPPORT_MASK_MISSING = "composite_support_mask_missing"
    SUPPORT_MASK_INVALID = "composite_support_mask_invalid"
    SUPPORT_MASK_MISMATCH = "composite_support_mask_mismatch"
    SUPPORT_MASK_FULL = "composite_support_mask_full"
    SUPPORT_MASK_EMPTY = "composite_support_mask_empty"
    SOURCE_UNDECODABLE = "composite_source_undecodable"
    SOURCE_PIXEL_BOUND_EXCEEDED = "composite_source_pixel_bound_exceeded"
    SOURCE_PIXEL_FORMAT_UNSUPPORTED = "composite_source_pixel_format_unsupported"
    SOURCE_ALPHA_AMBIGUOUS = "composite_source_alpha_ambiguous"
    SOURCE_EXIF_AMBIGUOUS = "composite_source_exif_ambiguous"
    SOURCE_MULTIFRAME = "composite_source_multiframe"
    SOURCE_COLOR_AMBIGUOUS = "composite_source_color_ambiguous"
    CANDIDATE_UNDECODABLE = "composite_candidate_undecodable"
    CANDIDATE_PIXEL_BOUND_EXCEEDED = "composite_candidate_pixel_bound_exceeded"
    CANDIDATE_PIXEL_FORMAT_UNSUPPORTED = "composite_candidate_pixel_format_unsupported"
    CANDIDATE_ALPHA_AMBIGUOUS = "composite_candidate_alpha_ambiguous"
    CANDIDATE_EXIF_AMBIGUOUS = "composite_candidate_exif_ambiguous"
    CANDIDATE_MULTIFRAME = "composite_candidate_multiframe"
    CANDIDATE_COLOR_AMBIGUOUS = "composite_candidate_color_ambiguous"
    CANDIDATE_COLOR_MISMATCH = "composite_candidate_color_mismatch"
    ROUTE_OUTPUT_COLOR_MISMATCH = "composite_route_output_color_mismatch"
    CANDIDATE_CANVAS_MISMATCH = "composite_candidate_canvas_mismatch"
    FINAL_UNDECODABLE = "composite_final_undecodable"
    FINAL_TOO_LARGE = "composite_final_too_large"
    HASH_MISSING = "composite_hash_missing"
    HASH_MISMATCH = "composite_hash_mismatch"
    VERIFICATION_FAILED = "composite_verification_failed"
    # R2 WP12-A2 decisions 30 and 35.
    RESOLUTION_UNSUPPORTED = "composite_resolution_unsupported"
    RESOLUTION_MASK_LOST = "composite_resolution_mask_lost"
    DILATION_MISMATCH = "composite_dilation_mismatch"
    # R3-CONFIG-EFFECT-FOLLOWUP Batch 5: the request's seam and dilation passes over its
    # pixels exceed the route's ``max_feather_pixel_passes``.
    FEATHER_BUDGET_EXCEEDED = "composite_feather_budget_exceeded"
    # Decision 1211: the request asks for the picture as the editor painted it, but this local
    # edit is delivered only as a composite (``keep_unchanged.RESTORE_OFF_REFUSED``).
    KEEP_UNCHANGED_OFF_REFUSED = "keep_unchanged_off_refused_by_composite"


# Proven pre-call rejections: no editor call happened, so the ordered candidate policy
# may advance to the next configured route exactly as for a capability rejection.
COMPOSITE_PRECALL_REFUSALS = frozenset(
    {
        CompositeCode.CANVAS_UNSUPPORTED.value,
        CompositeCode.SUPPORT_MASK_FULL.value,
        CompositeCode.SOURCE_PIXEL_BOUND_EXCEEDED.value,
        CompositeCode.SOURCE_PIXEL_FORMAT_UNSUPPORTED.value,
        CompositeCode.SOURCE_ALPHA_AMBIGUOUS.value,
        CompositeCode.SOURCE_EXIF_AMBIGUOUS.value,
        CompositeCode.SOURCE_MULTIFRAME.value,
        CompositeCode.SOURCE_COLOR_AMBIGUOUS.value,
        CompositeCode.ROUTE_OUTPUT_COLOR_MISMATCH.value,
        CompositeCode.RESOLUTION_UNSUPPORTED.value,
        CompositeCode.RESOLUTION_MASK_LOST.value,
        CompositeCode.FEATHER_BUDGET_EXCEEDED.value,
        CompositeCode.KEEP_UNCHANGED_OFF_REFUSED.value,
    }
)


# SUPPORT-stage refusal codes that route facts alone decide before any editor call (R-025,
# R-182): the coordinator skips such a route, the operator never authorizes it and the
# ``_may_advance`` backstop admits the same codes only for a result without editor output.
PIXEL_EXACT_UNSUPPORTED = "pixel_exact_unsupported"
# Decision 289a: an editor-placed ADD has no box, so a route that sends a mask cannot run it.
EDITOR_PLACED_ROUTE_MASK_BOUND = "editor_placed_route_mask_bound"
# Decision 300: a capacity-one Images Edit route (the managed FLUX global projection) is
# admitted only for an editor-placed ADD job; every other job skips it with this code.
CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY = "capacity_one_route_editor_placed_only"
# Protocol-bound terminal reason of a chain no configured route can serve.
CANDIDATE_ROUTE_UNSUPPORTED = "candidate_route_unsupported"
EDITOR_ENVELOPE_UNPROVEN = "editor_envelope_unproven"
# Edf1008b: a route found no verifier slot before any editor work, so nothing was sent. The
# slot's own cause stays in the raised error's message, never in this closed job reason.
VERIFIER_SLOT_UNAVAILABLE = "verifier_slot_unavailable"
ROUTE_ELIGIBILITY_REFUSALS = frozenset(
    {
        PIXEL_EXACT_UNSUPPORTED,
        EDITOR_PLACED_ROUTE_MASK_BOUND,
        CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY,
        EDITOR_ENVELOPE_UNPROVEN,
        VERIFIER_SLOT_UNAVAILABLE,
    }
)


class RouteFacts(NamedTuple):
    """Route facts eligibility reads: configured strategy, qualified capability."""

    strategy: PreservationStrategyName
    supports_pixel_exact: bool
    # The qualified capability's mask transport is NONE (the route sends no mask).
    mask_free: bool
    # The configured binding is a capacity-one Images Edit route (decision 300).
    editor_placed_only: bool


def route_ineligibility(
    *,
    strategy: PreservationStrategyName,
    supports_pixel_exact: bool,
    preservation_mode: str | None,
    global_edit: bool,
    editor_placed: bool,
    mask_free: bool,
    editor_placed_only: bool,
    global_removal: bool = False,
) -> str | None:
    """Return the refusal code that makes a route unable to serve a job, else ``None``.

    Allowlist invariant: a route is eligible only if its own strategy and advertised
    capability can satisfy the job's effective preservation mode and edit scope. Under
    ``pixel_exact`` that means a certified native backend, or a composite route on a
    local edit (a composite cannot make a global edit exact). ``None`` for the mode means
    the fact is unknown, which this function cannot decide (the backstop then applies).
    An editor-placed plan (289a) runs only on a mask-free route, and a capacity-one route
    (decision 300) serves only an editor-placed plan: per job, never per profile, so a
    remove, replace, attribute, count or reviewed job skips it for the next route in the
    order and is never serialized behind it. This is the only route eligibility predicate:
    the operator mint, the coordinator skip, the coordinator's authorization check and the
    support preflight all call it, so they cannot disagree on the facts they pass. The
    support preflight holds no route binding and passes ``editor_placed_only=False``: the
    capacity-one rule is decided by the other three callers and by the route executor's
    own plan check (MASKFREE N1).

    Decision 943: a plan with an attested whole-image removal (``global_removal``) is one
    maskless instruction edit, so a mask-bound route cannot run it (it would turn the removal
    into a masked edit under another name) and a capacity-one route may (it serves that job
    like an editor-placed ADD).
    """

    if (editor_placed or global_removal) and not mask_free:
        return EDITOR_PLACED_ROUTE_MASK_BOUND
    if editor_placed_only and not editor_placed and not global_removal:
        return CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY
    if preservation_mode is None or preservation_mode == "semantic":
        return None
    if preservation_mode != "pixel_exact":
        raise ValueError("preservation mode is invalid")
    if supports_pixel_exact:
        return None
    if strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE and not global_edit:
        return None
    return PIXEL_EXACT_UNSUPPORTED


def first_eligible_route_index(
    routes: Sequence[RouteFacts],
    *,
    start: int,
    preservation_mode: str | None,
    global_edit: bool,
    editor_placed: bool,
    global_removal: bool = False,
) -> int | None:
    """Index of the first eligible route at or after ``start`` (coordinator and operator)."""

    for index in range(start, len(routes)):
        facts = routes[index]
        if (
            route_ineligibility(
                strategy=facts.strategy,
                supports_pixel_exact=facts.supports_pixel_exact,
                preservation_mode=preservation_mode,
                global_edit=global_edit,
                editor_placed=editor_placed,
                mask_free=facts.mask_free,
                editor_placed_only=facts.editor_placed_only,
                global_removal=global_removal,
            )
            is None
        ):
            return index
    return None


class CompositeRefusalError(ValueError):
    """The composite cannot be produced without an interpretation choice."""

    def __init__(self, code: CompositeCode) -> None:
        super().__init__(code.value)
        self.code = code


class CompositeInterruptedError(RuntimeError):
    """Cancellation or the deadline stopped the composite before it finished."""


StopPredicate = Callable[[], bool]


def _check_stop(should_stop: StopPredicate | None) -> None:
    if should_stop is not None and should_stop() is not False:
        # Anything but an explicit ``False`` (including an error value) stops the work.
        raise CompositeInterruptedError("composite interrupted")


_ROLE_CODES: dict[str, dict[str, CompositeCode]] = {
    "source": {
        "undecodable": CompositeCode.SOURCE_UNDECODABLE,
        "pixel_bound": CompositeCode.SOURCE_PIXEL_BOUND_EXCEEDED,
        "format": CompositeCode.SOURCE_PIXEL_FORMAT_UNSUPPORTED,
        "alpha": CompositeCode.SOURCE_ALPHA_AMBIGUOUS,
        "exif": CompositeCode.SOURCE_EXIF_AMBIGUOUS,
        "frames": CompositeCode.SOURCE_MULTIFRAME,
        "color": CompositeCode.SOURCE_COLOR_AMBIGUOUS,
    },
    "candidate": {
        "undecodable": CompositeCode.CANDIDATE_UNDECODABLE,
        "pixel_bound": CompositeCode.CANDIDATE_PIXEL_BOUND_EXCEEDED,
        "format": CompositeCode.CANDIDATE_PIXEL_FORMAT_UNSUPPORTED,
        "alpha": CompositeCode.CANDIDATE_ALPHA_AMBIGUOUS,
        "exif": CompositeCode.CANDIDATE_EXIF_AMBIGUOUS,
        "frames": CompositeCode.CANDIDATE_MULTIFRAME,
        "color": CompositeCode.CANDIDATE_COLOR_AMBIGUOUS,
    },
    # A final that fails canonical decoding is a composite defect, never a user input.
    "final": {
        "undecodable": CompositeCode.FINAL_UNDECODABLE,
        "pixel_bound": CompositeCode.FINAL_UNDECODABLE,
        "format": CompositeCode.FINAL_UNDECODABLE,
        "alpha": CompositeCode.FINAL_UNDECODABLE,
        "exif": CompositeCode.FINAL_UNDECODABLE,
        "frames": CompositeCode.FINAL_UNDECODABLE,
        "color": CompositeCode.FINAL_UNDECODABLE,
    },
}


ColorChunkName = Literal["iCCP", "gAMA", "cHRM", "sRGB"]
CandidateColorInterpretation = Literal["identical", "untagged_as_srgb"]


@dataclass(frozen=True, slots=True)
class ColorSignature:
    """The metadata that decides how stored RGB samples are interpreted.

    ``icc_profile`` is the decompressed embedded profile (PNG iCCP, JPEG APP2 or WebP
    ICCP); ``png_chunks`` are the raw gAMA, cHRM and sRGB chunk bodies in that order.
    Two images whose signatures differ must not be mixed pixel by pixel.
    """

    icc_profile: bytes | None
    png_chunks: tuple[tuple[bytes, bytes], ...]

    @property
    def chunk_names(self) -> tuple[ColorChunkName, ...]:
        names: list[ColorChunkName] = ["iCCP"] if self.icc_profile is not None else []
        lookup: dict[bytes, ColorChunkName] = {b"gAMA": "gAMA", b"cHRM": "cHRM", b"sRGB": "sRGB"}
        names.extend(lookup[kind] for kind, _ in self.png_chunks)
        return tuple(names)

    @property
    def sha256(self) -> str:
        digest = hashlib.sha256()
        items = list(self.png_chunks)
        if self.icc_profile is not None:
            items.insert(0, (b"iCCP", self.icc_profile))
        for kind, body in items:
            digest.update(kind + struct.pack(">I", len(body)) + body)
        return digest.hexdigest()


class _ColorAmbiguityError(ValueError):
    """Colour metadata this composite cannot reproduce or compare exactly."""


class _BitDepthError(ValueError):
    """PNG samples are not 8-bit."""


def _png_color_facts(data: bytes) -> tuple[tuple[tuple[bytes, bytes], ...], bool]:
    """Walk the PNG chunks before IDAT; return carried colour chunks and iCCP presence."""

    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError("PNG signature is missing")
    offset = len(_PNG_SIGNATURE)
    seen: dict[bytes, bytes] = {}
    header_seen = False
    while True:
        if offset + 8 > len(data):
            raise ValueError("PNG chunk header is truncated")
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        body_end = offset + 8 + length
        if body_end + 4 > len(data):
            raise ValueError("PNG chunk body is truncated")
        if not header_seen:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG must start with IHDR")
            header_seen = True
            # IHDR body: width (4), height (4), then the bit depth byte.
            if data[offset + 16] != _PNG_REQUIRED_BIT_DEPTH:
                raise _BitDepthError("PNG bit depth is not 8")
        elif kind in (b"IDAT", b"IEND"):
            break
        elif kind in _PNG_REFUSED_COLOR_CHUNKS:
            raise _ColorAmbiguityError("PNG carries colour metadata that cannot be reproduced")
        elif kind in _PNG_CARRIED_COLOR_CHUNKS or kind == b"iCCP":
            if kind in seen:
                raise _ColorAmbiguityError("PNG repeats a colour chunk")
            seen[kind] = data[offset + 8 : body_end]
        offset = body_end + 4
    if b"iCCP" in seen and b"sRGB" in seen:
        # PNG forbids both; Pillow would also drop sRGB when writing an ICC profile.
        raise _ColorAmbiguityError("PNG carries both iCCP and sRGB")
    carried = tuple((kind, seen[kind]) for kind in _PNG_CARRIED_COLOR_CHUNKS if kind in seen)
    return carried, b"iCCP" in seen


@dataclass(frozen=True, slots=True)
class CanonicalImage:
    """Decoded RGBA8 pixels plus the unambiguous decoded mode and colour metadata."""

    rgba: Image.Image
    decoded_mode: Literal["RGB", "RGBA"]
    color: ColorSignature

    @property
    def size(self) -> tuple[int, int]:
        return self.rgba.size


# Protocol-bound PNG values from the sRGB chunk specification. Rendering intent 0 is perceptual.
_SRGB_CHROMATICITIES = struct.pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)
_SRGB_COLOR = ColorSignature(None, ((b"sRGB", b"\x00"),))


def _srgb_gamma_sample(sample: int, gamma: float) -> int:
    # PNG gAMA encodes the file exponent. IEC 61966-2-1 defines the sRGB transfer curve.
    linear = math.pow(sample / 255, 1 / gamma)
    srgb = 12.92 * linear if linear <= 0.0031308 else 1.055 * math.pow(linear, 1 / 2.4) - 0.055
    return round(srgb * 255)


def _normalize_srgb(rgba: Image.Image, color: ColorSignature) -> Image.Image:
    chunks = dict(color.png_chunks)
    if color.icc_profile is not None:
        from PIL import ImageCms

        try:
            with rgba.convert("RGB") as rgb:
                converted = ImageCms.profileToProfile(
                    rgb,
                    ImageCms.ImageCmsProfile(io.BytesIO(color.icc_profile)),
                    ImageCms.createProfile("sRGB"),
                    renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                )
                assert converted is not None  # Pillow returns None only for inPlace=True.
                with converted:
                    return converted.convert("RGBA")
        except (ImageCms.PyCMSError, OSError, ValueError) as error:
            raise _ColorAmbiguityError("ICC conversion to sRGB failed") from error
    if b"sRGB" in chunks:
        return rgba
    chromaticities = chunks.get(b"cHRM")
    if chromaticities is not None and chromaticities != _SRGB_CHROMATICITIES:
        raise _ColorAmbiguityError("PNG primaries need a supported colour profile")
    gamma_chunk = chunks.get(b"gAMA")
    if gamma_chunk is None:
        return rgba
    if len(gamma_chunk) != 4:
        raise _ColorAmbiguityError("PNG gamma is invalid")
    (encoded_gamma,) = struct.unpack(">I", gamma_chunk)
    if encoded_gamma == 0:
        raise _ColorAmbiguityError("PNG gamma is zero")
    table = [_srgb_gamma_sample(sample, encoded_gamma / 100000) for sample in range(256)]
    return rgba.point(table * 3 + list(range(256)))


def canonical_rgba8(
    data: bytes,
    *,
    max_image_pixels: int,
    role: Literal["source", "candidate", "final"],
    normalize_srgb: bool = False,
) -> CanonicalImage:
    """Decode bytes to EXIF-corrected RGBA8 or refuse any ambiguous interpretation.

    Only single-frame 8-bit RGB or RGBA images with an absent or identity EXIF
    orientation, no palette transparency, fully opaque alpha and reproducible colour
    metadata are accepted. Under those rules the EXIF correction is the identity, so the
    canonical canvas equals the stored canvas. Restoration opts into a comparison
    in the displayed frame with samples converted to sRGB. Composite callers keep
    the exact-sample interpretation required by their preservation claim.
    """

    codes = _ROLE_CODES[role]
    if type(data) is not bytes or not data:
        raise CompositeRefusalError(codes["undecodable"])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                if opened.format not in _DECODABLE_FORMATS:
                    raise CompositeRefusalError(codes["format"])
                png_chunks: tuple[tuple[bytes, bytes], ...] = ()
                has_iccp = False
                png = read_png_structure(data) if opened.format == "PNG" else None
                if png is not None:
                    if png.animated:
                        # Any APNG chunk makes the default image ambiguous.
                        raise CompositeRefusalError(codes["frames"])
                    if png.alternate_orientation:
                        raise CompositeRefusalError(codes["exif"])
                    try:
                        png_chunks, has_iccp = _png_color_facts(data)
                    except _BitDepthError as error:
                        raise CompositeRefusalError(codes["format"]) from error
                    except _ColorAmbiguityError as error:
                        raise CompositeRefusalError(codes["color"]) from error
                icc_profile = opened.info.get("icc_profile")
                if icc_profile is not None and (type(icc_profile) is not bytes or not icc_profile):
                    raise CompositeRefusalError(codes["color"])
                if has_iccp and icc_profile is None:
                    # An iCCP chunk Pillow could not read is an unknown interpretation.
                    raise CompositeRefusalError(codes["color"])
                color = ColorSignature(icc_profile=icc_profile, png_chunks=png_chunks)
                if opened.width * opened.height > max_image_pixels:
                    raise CompositeRefusalError(codes["pixel_bound"])
                if getattr(opened, "n_frames", 1) != 1:
                    raise CompositeRefusalError(codes["frames"])
                orientation = (
                    png.orientation if png is not None else read_image_orientation(data, opened)
                )
                if orientation != 1 and not normalize_srgb:
                    raise CompositeRefusalError(codes["exif"])
                if opened.mode not in _CANONICAL_MODES:
                    raise CompositeRefusalError(codes["format"])
                if "transparency" in opened.info:
                    raise CompositeRefusalError(codes["alpha"])
                opened.load()
                decoded_mode: Literal["RGB", "RGBA"] = "RGBA" if opened.mode == "RGBA" else "RGB"
                if orientation == 1:
                    rgba = opened.convert("RGBA")
                else:
                    with displayed_image(data, opened) as displayed:
                        rgba = displayed.convert("RGBA")
    except ImageOrientationError as error:
        raise CompositeRefusalError(codes["exif"]) from error
    except CompositeRefusalError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ) as error:
        raise CompositeRefusalError(codes["undecodable"]) from error
    if rgba.getchannel("A").getextrema() != (255, 255):
        raise CompositeRefusalError(codes["alpha"])
    if normalize_srgb:
        try:
            normalized = _normalize_srgb(rgba, color)
        except _ColorAmbiguityError as error:
            raise CompositeRefusalError(codes["color"]) from error
        rgba, color = normalized, _SRGB_COLOR
    return CanonicalImage(rgba=rgba, decoded_mode=decoded_mode, color=color)


@dataclass(frozen=True, slots=True)
class SupportMask:
    """A strictly binary, source-canvas support mask bound by its PNG digest."""

    image: Image.Image
    sha256: str
    support_pixels: int
    outside_pixels: int


def decode_support_mask(png: bytes, *, width: int, height: int) -> SupportMask:
    """Decode a lossless 0/255 grayscale PNG mask; an empty mask is valid here."""

    if type(png) is not bytes or not png or len(png) > MAX_MASK_IMAGE_BYTES:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(png)) as opened:
                if (
                    opened.format != "PNG"
                    or opened.mode != "L"
                    or getattr(opened, "n_frames", 1) != 1
                    or opened.size != (width, height)
                ):
                    raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
                opened.load()
                mask = opened.copy()
    except CompositeRefusalError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ) as error:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID) from error
    histogram = mask.histogram()
    if sum(histogram[1:255]) != 0:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_INVALID)
    return SupportMask(
        image=mask,
        sha256=hashlib.sha256(png).hexdigest(),
        support_pixels=histogram[255],
        outside_pixels=histogram[0],
    )


def band_weights(
    mask: Image.Image,
    inner_feather_px: int,
    *,
    should_stop: StopPredicate | None = None,
) -> Image.Image:
    """Return candidate weights: 0 outside, 255 in the core, a ramp in the inner band.

    A mask pixel whose 8-connected (chessboard) distance to the nearest outside pixel
    is ``d`` receives ``round(255 * min(d, f + 1) / (f + 1))`` for ``f`` band pixels.
    Only in-frame outside pixels contribute to the distance. Integer half-up rounding
    preserves the original ramp. Both distance scans check ``should_stop`` on each row.
    """

    if type(inner_feather_px) is not int or inner_feather_px < 0:
        raise ValueError("inner feather width is out of bounds")
    binary = mask.point(_BINARY_TABLE)
    if inner_feather_px == 0:
        return binary
    return _chessboard_band(binary, inner_feather_px + 1, should_stop)


def _chessboard_band(
    binary: Image.Image, denominator: int, should_stop: StopPredicate | None
) -> Image.Image:
    """Apply the exact integer ramp after two in-frame chessboard scans."""

    _check_stop(should_stop)
    width, height = binary.size
    if not width or not height:
        return binary
    low, high = binary.getextrema()
    if low == high:
        return binary

    import numpy as np

    # Finite distances are smaller than this geometric sentinel. If even the
    # largest distance rounds to zero, there is no candidate contribution.
    extent = max(width, height)
    if denominator > 510 * (extent - 1):
        return Image.new("L", binary.size)

    pixels = np.asarray(binary)
    columns = np.arange(width, dtype=np.int64)
    distance_dtype = np.int32 if extent <= np.iinfo(np.int32).max else np.int64
    distances = np.empty((height, width), dtype=distance_dtype)
    weights = np.empty((height, width), dtype=np.uint8)

    def extend(
        row: NDArray[np.signedinteger[Any]], neighbor: NDArray[np.signedinteger[Any]]
    ) -> None:
        # One vertical or diagonal step from the adjacent row.
        steps = neighbor.astype(np.int64) + 1
        np.minimum(row, steps, out=row)
        np.minimum(row[1:], steps[:-1], out=row[1:])
        np.minimum(row[:-1], steps[1:], out=row[:-1])

    # A shortest route to an outside pixel can move monotonically between rows,
    # then finish horizontally on that pixel's row. Seed each row's horizontal
    # distances and propagate the three adjacent positions in each direction.
    for y in range(height):
        _check_stop(should_stop)
        outside = pixels[y] == 0
        left = columns - np.maximum.accumulate(np.where(outside, columns, -extent))
        right = np.minimum.accumulate(np.where(outside, columns, extent + width)[::-1])[::-1]
        row = distances[y]
        row[:] = np.minimum(np.minimum(left, right - columns), extent)
        if y:
            extend(row, distances[y - 1])

    # The array path uses widened integers. Python integers preserve the
    # quantizer if a raster's numeric range exceeds the array arithmetic.
    fits_int64 = 510 * (extent - 1) + 2 * denominator <= np.iinfo(np.int64).max
    for y in range(height - 1, -1, -1):
        _check_stop(should_stop)
        row = distances[y]
        if y + 1 < height:
            extend(row, distances[y + 1])
        if fits_int64:
            numerator = 510 * np.minimum(row, denominator, dtype=np.int64)
            weights[y] = (numerator + denominator) // (2 * denominator)
        else:
            weights[y] = [
                (510 * min(int(distance), denominator) + denominator) // (2 * denominator)
                for distance in row
            ]
    _check_stop(should_stop)
    return Image.fromarray(weights)


def dilate_mask(
    mask: Image.Image,
    dilation_px: int,
    *,
    should_stop: StopPredicate | None = None,
) -> Image.Image:
    """Grow a binary mask by ``dilation_px`` chessboard pixels (decision 30).

    One 3x3 maximum pass per pixel, the dual of the erosion in :func:`band_weights`;
    it never grows past the image border. ``should_stop`` is checked before each pass.
    """

    if type(dilation_px) is not int or dilation_px < 0:
        raise ValueError("mask dilation is out of bounds")
    current = mask.point(_BINARY_TABLE)
    for _ in range(dilation_px):
        _check_stop(should_stop)
        current = current.filter(ImageFilter.MaxFilter(3))
    return current


def encode_mask_png(mask: Image.Image, compress_level: int) -> bytes:
    """Encode a binary L mask as a lossless PNG."""

    with io.BytesIO() as buffer:
        mask.point(_BINARY_TABLE).save(
            buffer, format="PNG", optimize=False, compress_level=compress_level
        )
        return buffer.getvalue()


def sent_geometry(
    width: int,
    height: int,
    max_resolution: int | None,
    size_multiple: int,
    *,
    max_pixels: int | None = None,
) -> tuple[int, int]:
    """Return the shrink-only canvas sent to the editor under route geometry bounds.

    Preserves legacy no-op behavior when both ``max_resolution`` and ``max_pixels`` are
    ``None``. When either bound is active, returns ``(width, height)`` unchanged only if it
    already satisfies every active bound and is aligned to ``size_multiple``; otherwise
    shrinks/floors down to multiples of ``size_multiple`` within all active bounds. A side
    that would drop below ``size_multiple`` is refused.
    """

    if type(size_multiple) is not int or size_multiple < 1:
        raise ValueError("route size multiple is invalid")
    if max_resolution is not None and (type(max_resolution) is not int or max_resolution < 1):
        raise ValueError("route max resolution is invalid")
    if max_pixels is not None and (type(max_pixels) is not int or max_pixels < 1):
        raise ValueError("route max pixels is invalid")
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ValueError("source canvas dimensions are invalid")
    if max_resolution is None and max_pixels is None:
        return width, height
    longest = max(width, height)
    within_resolution = max_resolution is None or longest <= max_resolution
    within_pixels = max_pixels is None or width * height <= max_pixels
    aligned = width % size_multiple == 0 and height % size_multiple == 0
    if within_resolution and within_pixels and aligned:
        return width, height
    if not within_resolution:
        assert max_resolution is not None
        scaled_w = width * max_resolution // longest
        scaled_h = height * max_resolution // longest
    else:
        scaled_w, scaled_h = width, height
    sent_w = scaled_w // size_multiple * size_multiple
    sent_h = scaled_h // size_multiple * size_multiple
    if min(sent_w, sent_h) < size_multiple:
        raise CompositeRefusalError(CompositeCode.RESOLUTION_UNSUPPORTED)
    if max_pixels is not None and sent_w * sent_h > max_pixels:
        scale = math.sqrt(max_pixels / (width * height))
        if max_resolution is not None:
            scale = min(scale, max_resolution / longest)
        scaled_w = min(width, math.floor(width * scale))
        scaled_h = min(height, math.floor(height * scale))
        if max_resolution is not None:
            scaled_w = min(scaled_w, max_resolution)
            scaled_h = min(scaled_h, max_resolution)
        sent_w = scaled_w // size_multiple * size_multiple
        sent_h = scaled_h // size_multiple * size_multiple
        while sent_w * sent_h > max_pixels:
            can_shrink_w = sent_w - size_multiple >= size_multiple
            can_shrink_h = sent_h - size_multiple >= size_multiple
            if not can_shrink_w and not can_shrink_h:
                raise CompositeRefusalError(CompositeCode.RESOLUTION_UNSUPPORTED)
            if can_shrink_w and (not can_shrink_h or sent_w * height >= sent_h * width):
                sent_w -= size_multiple
            else:
                sent_h -= size_multiple
    if min(sent_w, sent_h) < size_multiple:
        raise CompositeRefusalError(CompositeCode.RESOLUTION_UNSUPPORTED)
    return sent_w, sent_h


def resize_rgb(image: Image.Image, size: tuple[int, int], resample: RestoreResample) -> Image.Image:
    """Resize opaque pixels with the named filter; alpha is dropped so no
    premultiplication runs."""

    rgb = image.convert("RGB") if image.mode != "RGB" else image
    return rgb.resize(size, RESTORE_RESAMPLE_FILTERS[resample])


def resize_mask(mask: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Nearest-neighbour resize, so a 0/255 mask stays strictly binary."""

    return mask.point(_BINARY_TABLE).resize(size, Image.Resampling.NEAREST)


@dataclass(frozen=True, slots=True)
class CompositeResize:
    """The downscaled canvas the editor received (decision 35)."""

    sent_width: int
    sent_height: int
    size_multiple: int
    max_resolution: int | None
    sent_source_sha256: str
    source_resample: RestoreResample
    max_pixels: int | None = None


def downscaled_png(
    image: CanonicalImage,
    size: tuple[int, int],
    compress_level: int,
    *,
    source_resample: RestoreResample,
) -> bytes:
    """Configured downscale of opaque pixels with the image's own colour metadata.

    Deterministic for one Pillow build, so re-verification re-derives the exact sent
    source bytes from the reviewed source and binds the raw candidate to them.
    """

    if source_resample not in RESTORE_RESAMPLE_FILTERS:
        raise ValueError("source resample filter is invalid")
    resized = resize_rgb(image.rgba, size, source_resample)
    if image.decoded_mode == "RGBA":
        resized = resized.convert("RGBA")
    return encode_color_png(resized, image.color, compress_level)


def _restored_candidate(
    candidate: CanonicalImage,
    source: CanonicalImage,
    resize: CompositeResize | None,
    max_resolution: int | None,
    compress_level: int,
    restore_resample: RestoreResample | None,
    source_resample: RestoreResample | None,
    *,
    max_pixels: int | None = None,
) -> tuple[CanonicalImage, str | None]:
    """Return the candidate on the source canvas, resized back when it was downscaled.

    The sent source is re-derived from the reviewed source, so a candidate produced from
    any other image than the bound downscale is refused.
    """

    if resize is None:
        if max_resolution is not None and max(source.size) > max_resolution:
            # The route bounds the sent canvas, so a full-size call is not this route's.
            raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
        if max_pixels is not None and source.size[0] * source.size[1] > max_pixels:
            raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
        if candidate.size != source.size:
            raise CompositeRefusalError(CompositeCode.CANDIDATE_CANVAS_MISMATCH)
        return candidate, None
    expected = sent_geometry(
        *source.size, resize.max_resolution, resize.size_multiple, max_pixels=resize.max_pixels
    )
    resolution_mismatch = max_resolution is not None and (
        resize.max_resolution is None or resize.max_resolution > max_resolution
    )
    pixels_mismatch = max_pixels is not None and (
        resize.max_pixels is None or resize.max_pixels > max_pixels
    )
    if (
        resolution_mismatch
        or pixels_mismatch
        or source_resample != resize.source_resample
        or expected != (resize.sent_width, resize.sent_height)
        or expected == source.size
        or hashlib.sha256(
            downscaled_png(source, expected, compress_level, source_resample=resize.source_resample)
        ).hexdigest()
        != resize.sent_source_sha256
    ):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    if candidate.size != expected:
        raise CompositeRefusalError(CompositeCode.CANDIDATE_CANVAS_MISMATCH)
    if restore_resample is None:
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    restored = resize_rgb(candidate.rgba, source.size, restore_resample).convert("RGBA")
    digest = hashlib.sha256(struct.pack(">II", *restored.size) + restored.tobytes()).hexdigest()
    return (
        CanonicalImage(rgba=restored, decoded_mode=candidate.decoded_mode, color=candidate.color),
        digest,
    )


def _dilation_band(
    mask: SupportMask,
    reviewed_png: bytes | None,
    dilation_px: int,
    *,
    clip_png: bytes | None = None,
    should_stop: StopPredicate | None,
) -> tuple[SupportMask | None, Image.Image | None]:
    """Check the support is exactly the reviewed mask dilated, then clipped; return the band."""

    if dilation_px == 0:
        if reviewed_png is not None or clip_png is not None:
            raise CompositeRefusalError(CompositeCode.DILATION_MISMATCH)
        return None, None
    if reviewed_png is None:
        raise CompositeRefusalError(CompositeCode.DILATION_MISMATCH)
    width, height = mask.image.size
    reviewed = decode_support_mask(reviewed_png, width=width, height=height)
    support = mask.image.point(_BINARY_TABLE)
    expected = dilate_mask(reviewed.image, dilation_px, should_stop=should_stop)
    if clip_png is not None:
        clip = decode_support_mask(clip_png, width=width, height=height)
        expected = ImageChops.darker(expected, clip.image.point(_BINARY_TABLE))
    if expected.tobytes() != support.tobytes():
        raise CompositeRefusalError(CompositeCode.DILATION_MISMATCH)
    band = ImageChops.subtract(support, reviewed.image.point(_BINARY_TABLE))
    return reviewed, band


def _any_channel_nonzero(image: Image.Image) -> Image.Image:
    bands = image.split()
    combined = bands[0]
    for band in bands[1:]:
        combined = ImageChops.lighter(combined, band)
    return combined


def _count_nonzero(image: Image.Image, where: Image.Image | None = None) -> int:
    selected = image if where is None else ImageChops.darker(image, where)
    histogram = selected.histogram()
    return sum(histogram) - histogram[0]


class CompositeMeasurements(BaseModel):
    """Exact decoded-pixel counts measured from the encoded final bytes."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    support_pixels: StrictInt = Field(ge=0)
    outside_pixels: StrictInt = Field(ge=0)
    feather_band_pixels: StrictInt = Field(ge=0)
    inside_changed_pixels: StrictInt = Field(ge=0)
    raw_outside_changed_pixels: StrictInt = Field(ge=0)
    outside_mismatch_pixels: StrictInt = Field(ge=0)
    core_mismatch_pixels: StrictInt = Field(ge=0)
    band_out_of_range_pixels: StrictInt = Field(ge=0)


def measure_composite(
    *,
    source: CanonicalImage,
    candidate: CanonicalImage,
    final: CanonicalImage,
    mask: SupportMask,
    inner_feather_px: int,
    weights: Image.Image | None = None,
    should_stop: StopPredicate | None = None,
) -> CompositeMeasurements:
    """Compare decoded final pixels with the source outside and the candidate inside.

    ``weights`` may pass the band already computed for this mask and feather width, so
    the erosion loop runs once per composite; re-verification recomputes it.
    """

    if not source.size == candidate.size == final.size == mask.image.size:
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    binary = mask.image.point(_BINARY_TABLE)
    outside = ImageChops.invert(binary)
    if weights is None:
        weights = band_weights(mask.image, inner_feather_px, should_stop=should_stop)
    elif weights.size != mask.image.size or weights.mode != "L":
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    core = weights.point([0] * 255 + [255])
    band = weights.point([0] + [255] * 254 + [0])
    final_vs_source = _any_channel_nonzero(ImageChops.difference(final.rgba, source.rgba))
    final_vs_candidate = _any_channel_nonzero(ImageChops.difference(final.rgba, candidate.rgba))
    raw_vs_source = _any_channel_nonzero(ImageChops.difference(candidate.rgba, source.rgba))
    lower = ImageChops.darker(source.rgba, candidate.rgba)
    upper = ImageChops.lighter(source.rgba, candidate.rgba)
    out_of_range = ImageChops.lighter(
        _any_channel_nonzero(ImageChops.subtract(lower, final.rgba)),
        _any_channel_nonzero(ImageChops.subtract(final.rgba, upper)),
    )
    return CompositeMeasurements(
        support_pixels=mask.support_pixels,
        outside_pixels=mask.outside_pixels,
        feather_band_pixels=_count_nonzero(band),
        inside_changed_pixels=_count_nonzero(final_vs_source, binary),
        raw_outside_changed_pixels=_count_nonzero(raw_vs_source, outside),
        outside_mismatch_pixels=_count_nonzero(final_vs_source, outside),
        core_mismatch_pixels=_count_nonzero(final_vs_candidate, core),
        band_out_of_range_pixels=_count_nonzero(out_of_range),
    )


class CompositeProvenance(BaseModel):
    """Hash-bound record of one transparent composite; never a backend capability."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["deterministic_composite_v1"] = COMPOSITE_PROVENANCE_SCHEMA
    strategy: Literal["deterministic_composite"] = "deterministic_composite"
    outcome: Literal["composited", "no_op"]
    source_sha256: Sha256Digest
    support_mask_sha256: Sha256Digest
    raw_candidate_sha256: Sha256Digest
    final_sha256: Sha256Digest
    final_media_type: Literal["image/png"] = "image/png"
    final_byte_count: StrictInt = Field(ge=1)
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    comparison_format: Literal["rgba8_exif_corrected"] = "rgba8_exif_corrected"
    decoder: str = Field(min_length=1, max_length=64)
    source_decoded_mode: Literal["RGB", "RGBA"]
    candidate_decoded_mode: Literal["RGB", "RGBA"]
    final_decoded_mode: Literal["RGB", "RGBA"]
    # Source colour metadata carried into the final.
    color_chunks: tuple[ColorChunkName, ...] = Field(max_length=4)
    color_signature_sha256: Sha256Digest
    # How the candidate's samples were read in the source colour space (decision 25).
    # Records written before R2 WP12-A2 lack the field and had identical metadata.
    candidate_color_interpretation: CandidateColorInterpretation = "identical"
    # Decision 30: ``support_mask_sha256`` names the dilated mask; the reviewed mask and
    # the band between them are recorded separately. Absent before R2 WP12-A2 (no band).
    reviewed_support_mask_sha256: Sha256Digest | None = None
    mask_dilation_px: StrictInt = Field(default=0, ge=0)
    dilation_band_pixels: StrictInt = Field(default=0, ge=0)
    dilation_band_changed_pixels: StrictInt = Field(default=0, ge=0)
    # Decision 384 (fix 1 Q2): the person's mask the dilated support was clipped back to.
    # Omitted from dumps when absent, so every unclipped record keeps its bytes.
    dilation_clip_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 35: the downscaled canvas sent to the editor, the exact scales, the sent
    # source digest bound by the pipeline and the digest of the bicubic restoration
    # (big-endian width and height, then the RGBA8 samples). All null without a resize.
    sent_width: StrictInt | None = Field(default=None, gt=0)
    sent_height: StrictInt | None = Field(default=None, gt=0)
    sent_scale_x: StrictFloat | None = Field(default=None, gt=0, le=1)
    sent_scale_y: StrictFloat | None = Field(default=None, gt=0, le=1)
    max_resolution: StrictInt | None = Field(default=None, ge=1)
    max_pixels: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    size_multiple: StrictInt | None = Field(default=None, ge=1)
    sent_source_sha256: Sha256Digest | None = None
    restored_candidate_sha256: Sha256Digest | None = None
    restore_resample: RestoreResample | None = None
    # Required configuration binding, including when the source already fits.
    source_resample: RestoreResample
    inner_feather_px: StrictInt = Field(ge=0)
    png_compress_level: StrictInt = Field(ge=0, le=MAX_PNG_COMPRESS_LEVEL)
    support_pixels: StrictInt = Field(ge=0)
    outside_pixels: StrictInt = Field(ge=1)
    feather_band_pixels: StrictInt = Field(ge=0)
    inside_changed_pixels: StrictInt = Field(ge=0)
    raw_outside_changed_pixels: StrictInt = Field(ge=0)
    verification_schema: Literal["decoded_composite_verification_v1"] | None = None
    # Legacy/omitted measurements stay absent through dump/reconstruction.
    outside_mismatch_pixels: Literal[0] | None = None
    core_mismatch_pixels: Literal[0] | None = None
    band_out_of_range_pixels: Literal[0] | None = None
    editor_outside_preservation_claimed: Literal[False] = False

    @model_validator(mode="after")
    def counts_are_consistent(self) -> Self:
        if self.support_pixels + self.outside_pixels != self.width * self.height:
            raise ValueError("composite mask counts do not cover the canvas")
        if self.feather_band_pixels > self.support_pixels:
            raise ValueError("composite band exceeds the support mask")
        if self.inside_changed_pixels > self.support_pixels:
            raise ValueError("composite inside changes exceed the support mask")
        if self.raw_outside_changed_pixels > self.outside_pixels:
            raise ValueError("raw outside changes exceed the outside area")
        if (self.outcome == "no_op") != (self.support_pixels == 0):
            raise ValueError("only an empty support mask is a composite no-op")
        if self.final_decoded_mode != self.source_decoded_mode:
            raise ValueError("composite final must keep the source pixel mode")
        if len(set(self.color_chunks)) != len(self.color_chunks):
            raise ValueError("composite colour chunks must be unique")
        if self.candidate_color_interpretation == "untagged_as_srgb" and self.color_chunks != (
            "sRGB",
        ):
            raise ValueError("an untagged candidate is read as sRGB only for an sRGB source")
        if (self.mask_dilation_px == 0) != (self.reviewed_support_mask_sha256 is None):
            raise ValueError("a reviewed mask is recorded exactly when the mask is dilated")
        if self.mask_dilation_px == 0 and self.dilation_band_pixels:
            raise ValueError("an undilated composite has no dilation band")
        if self.dilation_clip_sha256 is not None and self.mask_dilation_px == 0:
            raise ValueError("a dilation clip is recorded only for a dilated mask")
        if not (
            self.dilation_band_changed_pixels <= self.dilation_band_pixels <= self.support_pixels
        ):
            raise ValueError("composite dilation band counts are inconsistent")
        resize_bound_present = (
            True if (self.max_resolution is not None or self.max_pixels is not None) else None
        )
        resize = (
            self.sent_width,
            self.sent_height,
            self.sent_scale_x,
            self.sent_scale_y,
            resize_bound_present,
            self.size_multiple,
            self.sent_source_sha256,
            self.restored_candidate_sha256,
            self.restore_resample,
        )
        if any(value is None for value in resize) and any(value is not None for value in resize):
            raise ValueError("composite resize evidence must be complete or absent")
        if self.sent_width is not None:
            assert self.sent_height is not None
            assert self.size_multiple is not None
            assert self.max_resolution is not None or self.max_pixels is not None
            try:
                expected = sent_geometry(
                    self.width,
                    self.height,
                    self.max_resolution,
                    self.size_multiple,
                    max_pixels=self.max_pixels,
                )
            except CompositeRefusalError:
                raise ValueError("composite resize geometry is inconsistent") from None
            if (
                expected != (self.sent_width, self.sent_height)
                or expected == (self.width, self.height)
                or self.sent_width > self.width
                or self.sent_height > self.height
                or self.sent_scale_x != self.sent_width / self.width
                or self.sent_scale_y != self.sent_height / self.height
            ):
                raise ValueError("composite resize geometry is inconsistent")
        return self


@dataclass(frozen=True, slots=True)
class CompositeOutcome:
    """Final PNG bytes and their provenance; the raw candidate is not part of it."""

    final_png: bytes
    provenance: CompositeProvenance


@dataclass(frozen=True, slots=True)
class CompositeInputs:
    """Exact bytes and the hashes they must match; a missing hash is a refusal."""

    source_bytes: bytes
    raw_candidate_bytes: bytes
    support_mask_png: bytes | None
    expected_source_sha256: str | None
    expected_raw_candidate_sha256: str | None
    expected_support_mask_sha256: str | None
    # Decision 30: the reviewed mask before dilation; ``support_mask_png`` is then the
    # dilated mask both the editor and the composite used. None without dilation.
    reviewed_support_mask_png: bytes | None = None
    # Decision 384: the person's mask the dilated support is clipped back to (``AND``);
    # None when the dilated mask is the whole support.
    dilation_clip_png: bytes | None = None
    # Decision 35: the downscaled canvas the raw candidate was produced on.
    resize: CompositeResize | None = None


def composite_source_facts(
    source_bytes: bytes,
    support_mask_png: bytes | None,
    *,
    max_image_pixels: int,
) -> tuple[CanonicalImage, SupportMask]:
    """Pre-call validation of the source canvas and support mask."""

    if support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    source = canonical_rgba8(source_bytes, max_image_pixels=max_image_pixels, role="source")
    width, height = source.size
    mask = decode_support_mask(support_mask_png, width=width, height=height)
    if mask.outside_pixels == 0:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_FULL)
    return source, mask


def feather_budget_refusal(strategy: PreservationStrategy, pixels: int) -> CompositeCode | None:
    """Refuse a request whose seam and dilation passes exceed the route's CPU budget.

    The dilation runs twice (editor mask and the composite's own check), so the work is
    ``(inner_feather_px + 2 * mask_dilation_px) * pixels``; refused, never reduced.
    """

    assert strategy.inner_feather_px is not None
    assert strategy.max_feather_pixel_passes is not None
    passes = strategy.inner_feather_px + 2 * strategy.mask_dilation_px
    if passes * pixels > strategy.max_feather_pixel_passes:
        return CompositeCode.FEATHER_BUDGET_EXCEEDED
    return None


def _is_srgb_chunk_only(color: ColorSignature) -> bool:
    """True when the only colour metadata is one PNG sRGB chunk (no ICC, gAMA or cHRM)."""

    return color.icc_profile is None and tuple(kind for kind, _ in color.png_chunks) == (b"sRGB",)


def _is_untagged(color: ColorSignature) -> bool:
    return color.icc_profile is None and not color.png_chunks


def candidate_color_interpretation(
    source: ColorSignature, candidate: ColorSignature
) -> CandidateColorInterpretation | None:
    """Return how candidate samples are read in the source colour space, or None.

    ``identical``: both carry the same colour metadata. ``untagged_as_srgb`` (R2 WP12-A2
    decision 25; PM decision pending user review): the source carries only a PNG sRGB
    chunk and the candidate carries no colour metadata, which PNG and CSS read as sRGB.
    The reverse pairing and every ICC, gAMA or cHRM difference stay refused.
    """

    if candidate == source:
        return "identical"
    if _is_srgb_chunk_only(source) and _is_untagged(candidate):
        return "untagged_as_srgb"
    return None


def route_output_color_refusal(
    strategy: PreservationStrategy,
    source_color: ColorSignature,
) -> CompositeCode | None:
    """Pre-call refusal when the route's declared output cannot match the source colour.

    Only a certain mismatch is refused: an ``untagged`` route against a source that
    carries an ICC profile, gAMA or cHRM. A source with only an sRGB chunk is compatible
    with an untagged candidate (decision 25). The post-call comparison of the actual
    candidate stays in force for every route.
    """

    if (
        strategy.candidate_color_metadata is CandidateColorMetadata.UNTAGGED
        and not _is_untagged(source_color)
        and not _is_srgb_chunk_only(source_color)
    ):
        return CompositeCode.ROUTE_OUTPUT_COLOR_MISMATCH
    return None


def encode_color_png(output: Image.Image, color: ColorSignature, compress_level: int) -> bytes:
    """Write a lossless PNG carrying exactly the given colour metadata.

    Used for the composite final and for the downscaled source and references sent to a
    ``max_resolution`` route (decision 35), so their samples keep their interpretation.
    """

    options: dict[str, Any] = {
        "format": "PNG",
        "optimize": False,
        "compress_level": compress_level,
    }
    if color.png_chunks:
        info = PngImagePlugin.PngInfo()
        for kind, body in color.png_chunks:
            info.add(kind, body)
        options["pnginfo"] = info
    if color.icc_profile is not None:
        options["icc_profile"] = color.icc_profile
    with io.BytesIO() as buffer:
        output.save(buffer, **options)
        return buffer.getvalue()


def deterministic_composite(
    inputs: CompositeInputs,
    strategy: PreservationStrategy,
    *,
    should_stop: StopPredicate | None = None,
) -> CompositeOutcome:
    """Build and independently verify the final lossless PNG, or refuse precisely.

    ``should_stop`` (cancellation or deadline) is checked between the costly steps and
    inside the feather loop; it raises :class:`CompositeInterruptedError`.
    """

    if not isinstance(strategy, PreservationStrategy) or not strategy.is_composite:
        raise TypeError("deterministic composite requires its explicit strategy")
    assert strategy.inner_feather_px is not None
    assert strategy.png_compress_level is not None
    assert strategy.max_final_bytes is not None
    assert strategy.max_image_pixels is not None
    assert strategy.source_resample is not None
    expected = (
        inputs.expected_source_sha256,
        inputs.expected_raw_candidate_sha256,
        inputs.expected_support_mask_sha256,
    )
    if any(value is None or _SHA256.fullmatch(value) is None for value in expected):
        raise CompositeRefusalError(CompositeCode.HASH_MISSING)
    if inputs.support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    actual = (
        hashlib.sha256(inputs.source_bytes).hexdigest(),
        hashlib.sha256(inputs.raw_candidate_bytes).hexdigest(),
        hashlib.sha256(inputs.support_mask_png).hexdigest(),
    )
    if actual != expected:
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    source, mask = composite_source_facts(
        inputs.source_bytes,
        inputs.support_mask_png,
        max_image_pixels=strategy.max_image_pixels,
    )
    budget_refusal = feather_budget_refusal(strategy, source.size[0] * source.size[1])
    if budget_refusal is not None:
        raise CompositeRefusalError(budget_refusal)
    raw_candidate = canonical_rgba8(
        inputs.raw_candidate_bytes,
        max_image_pixels=strategy.max_image_pixels,
        role="candidate",
    )
    candidate, restored_sha256 = _restored_candidate(
        raw_candidate,
        source,
        inputs.resize,
        strategy.max_resolution,
        strategy.png_compress_level,
        strategy.restore_resample,
        strategy.source_resample,
        max_pixels=None if inputs.resize is None else inputs.resize.max_pixels,
    )
    interpretation = candidate_color_interpretation(source.color, candidate.color)
    if interpretation is None:
        # Inside-mask samples would otherwise be read in another colour space.
        raise CompositeRefusalError(CompositeCode.CANDIDATE_COLOR_MISMATCH)
    _check_stop(should_stop)
    reviewed, dilation_band = _dilation_band(
        mask,
        inputs.reviewed_support_mask_png,
        strategy.mask_dilation_px,
        clip_png=inputs.dilation_clip_png,
        should_stop=should_stop,
    )
    _check_stop(should_stop)
    weights = band_weights(mask.image, strategy.inner_feather_px, should_stop=should_stop)
    _check_stop(should_stop)
    blended = Image.composite(candidate.rgba, source.rgba, weights)
    output = blended if source.decoded_mode == "RGBA" else blended.convert("RGB")
    final_png = encode_color_png(output, source.color, strategy.png_compress_level)
    if len(final_png) > strategy.max_final_bytes:
        raise CompositeRefusalError(CompositeCode.FINAL_TOO_LARGE)
    final = canonical_rgba8(final_png, max_image_pixels=strategy.max_image_pixels, role="final")
    _check_stop(should_stop)
    measurements = measure_composite(
        source=source,
        candidate=candidate,
        final=final,
        mask=mask,
        inner_feather_px=strategy.inner_feather_px,
        weights=weights,
    )
    if (
        measurements.outside_mismatch_pixels
        or measurements.core_mismatch_pixels
        or measurements.band_out_of_range_pixels
        or final.decoded_mode != source.decoded_mode
        or final.color != source.color
    ):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    width, height = source.size
    band_pixels, band_changed = _band_counts(dilation_band, final, source)
    resize = inputs.resize
    provenance = CompositeProvenance(
        outcome="composited" if mask.support_pixels else "no_op",
        source_sha256=actual[0],
        support_mask_sha256=actual[2],
        raw_candidate_sha256=actual[1],
        final_sha256=hashlib.sha256(final_png).hexdigest(),
        final_byte_count=len(final_png),
        width=width,
        height=height,
        decoder=f"Pillow {PIL.__version__}",
        source_decoded_mode=source.decoded_mode,
        candidate_decoded_mode=candidate.decoded_mode,
        final_decoded_mode=final.decoded_mode,
        color_chunks=source.color.chunk_names,
        color_signature_sha256=source.color.sha256,
        candidate_color_interpretation=interpretation,
        reviewed_support_mask_sha256=None if reviewed is None else reviewed.sha256,
        mask_dilation_px=strategy.mask_dilation_px,
        dilation_band_pixels=band_pixels,
        dilation_band_changed_pixels=band_changed,
        dilation_clip_sha256=(
            None
            if inputs.dilation_clip_png is None
            else hashlib.sha256(inputs.dilation_clip_png).hexdigest()
        ),
        sent_width=None if resize is None else resize.sent_width,
        sent_height=None if resize is None else resize.sent_height,
        sent_scale_x=None if resize is None else resize.sent_width / width,
        sent_scale_y=None if resize is None else resize.sent_height / height,
        max_resolution=None if resize is None else resize.max_resolution,
        max_pixels=None if resize is None else resize.max_pixels,
        size_multiple=None if resize is None else resize.size_multiple,
        sent_source_sha256=None if resize is None else resize.sent_source_sha256,
        restored_candidate_sha256=restored_sha256,
        restore_resample=None if resize is None else strategy.restore_resample,
        source_resample=strategy.source_resample,
        inner_feather_px=strategy.inner_feather_px,
        png_compress_level=strategy.png_compress_level,
        support_pixels=measurements.support_pixels,
        outside_pixels=measurements.outside_pixels,
        feather_band_pixels=measurements.feather_band_pixels,
        inside_changed_pixels=measurements.inside_changed_pixels,
        raw_outside_changed_pixels=measurements.raw_outside_changed_pixels,
        # Explicit measured evidence: schema defaults alone cannot authorize automation.
        verification_schema=COMPOSITE_VERIFICATION_SCHEMA,
        outside_mismatch_pixels=measurements.outside_mismatch_pixels,
        core_mismatch_pixels=measurements.core_mismatch_pixels,
        band_out_of_range_pixels=measurements.band_out_of_range_pixels,
    )
    return CompositeOutcome(final_png=final_png, provenance=provenance)


def _band_counts(
    band: Image.Image | None, final: CanonicalImage, source: CanonicalImage
) -> tuple[int, int]:
    """Dilation band size and how many of its pixels the final changed (decision 30)."""

    if band is None:
        return 0, 0
    changed = _any_channel_nonzero(ImageChops.difference(final.rgba, source.rgba))
    return _count_nonzero(band), _count_nonzero(changed, band)


def _resize_from_provenance(provenance: CompositeProvenance) -> CompositeResize | None:
    if provenance.sent_width is None:
        return None
    assert provenance.sent_height is not None
    assert provenance.size_multiple is not None
    assert provenance.max_resolution is not None or provenance.max_pixels is not None
    assert provenance.sent_source_sha256 is not None
    return CompositeResize(
        sent_width=provenance.sent_width,
        sent_height=provenance.sent_height,
        size_multiple=provenance.size_multiple,
        max_resolution=provenance.max_resolution,
        sent_source_sha256=provenance.sent_source_sha256,
        source_resample=provenance.source_resample,
        max_pixels=provenance.max_pixels,
    )


def verify_composite_outcome(
    inputs: CompositeInputs,
    outcome: CompositeOutcome,
    *,
    max_image_pixels: int,
    should_stop: StopPredicate | None = None,
) -> CompositeMeasurements:
    """Re-verify a stored final against its bound inputs from bytes alone."""

    provenance = outcome.provenance
    if inputs.support_mask_png is None:
        raise CompositeRefusalError(CompositeCode.SUPPORT_MASK_MISSING)
    if (
        hashlib.sha256(inputs.source_bytes).hexdigest() != provenance.source_sha256
        or hashlib.sha256(inputs.raw_candidate_bytes).hexdigest() != provenance.raw_candidate_sha256
        or hashlib.sha256(inputs.support_mask_png).hexdigest() != provenance.support_mask_sha256
        or hashlib.sha256(outcome.final_png).hexdigest() != provenance.final_sha256
        or len(outcome.final_png) != provenance.final_byte_count
    ):
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    reviewed_png = inputs.reviewed_support_mask_png
    if (reviewed_png is None) != (provenance.reviewed_support_mask_sha256 is None) or (
        reviewed_png is not None
        and hashlib.sha256(reviewed_png).hexdigest() != provenance.reviewed_support_mask_sha256
    ):
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    clip_png = inputs.dilation_clip_png
    if (clip_png is None) != (provenance.dilation_clip_sha256 is None) or (
        clip_png is not None
        and hashlib.sha256(clip_png).hexdigest() != provenance.dilation_clip_sha256
    ):
        raise CompositeRefusalError(CompositeCode.HASH_MISMATCH)
    resize = _resize_from_provenance(provenance)
    if inputs.resize is not None and inputs.resize != resize:
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    source = canonical_rgba8(inputs.source_bytes, max_image_pixels=max_image_pixels, role="source")
    raw_candidate = canonical_rgba8(
        inputs.raw_candidate_bytes, max_image_pixels=max_image_pixels, role="candidate"
    )
    candidate, restored_sha256 = _restored_candidate(
        raw_candidate,
        source,
        resize,
        provenance.max_resolution,
        provenance.png_compress_level,
        provenance.restore_resample,
        provenance.source_resample,
        max_pixels=provenance.max_pixels,
    )
    final = canonical_rgba8(outcome.final_png, max_image_pixels=max_image_pixels, role="final")
    interpretation = candidate_color_interpretation(source.color, candidate.color)
    if interpretation is None:
        raise CompositeRefusalError(CompositeCode.CANDIDATE_COLOR_MISMATCH)
    width, height = source.size
    mask = decode_support_mask(inputs.support_mask_png, width=width, height=height)
    _, dilation_band = _dilation_band(
        mask,
        reviewed_png,
        provenance.mask_dilation_px,
        clip_png=clip_png,
        should_stop=should_stop,
    )
    if restored_sha256 != provenance.restored_candidate_sha256 or _band_counts(
        dilation_band, final, source
    ) != (provenance.dilation_band_pixels, provenance.dilation_band_changed_pixels):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    measurements = measure_composite(
        source=source,
        candidate=candidate,
        final=final,
        mask=mask,
        inner_feather_px=provenance.inner_feather_px,
        should_stop=should_stop,
    )
    if (
        measurements.outside_mismatch_pixels
        or measurements.core_mismatch_pixels
        or measurements.band_out_of_range_pixels
        or measurements.support_pixels != provenance.support_pixels
        or measurements.feather_band_pixels != provenance.feather_band_pixels
        or final.color != source.color
        or source.color.sha256 != provenance.color_signature_sha256
        or source.color.chunk_names != provenance.color_chunks
        or interpretation != provenance.candidate_color_interpretation
    ):
        raise CompositeRefusalError(CompositeCode.VERIFICATION_FAILED)
    return measurements


__all__ = [
    "CANDIDATE_ROUTE_UNSUPPORTED",
    "COMPOSITE_PRECALL_REFUSALS",
    "COMPOSITE_PROVENANCE_SCHEMA",
    "DILATION_BELOW_FEATHER_MESSAGE",
    "MAX_PNG_COMPRESS_LEVEL",
    "NATIVE_ONLY_PRESERVATION",
    "RESTORE_RESAMPLE_FILTERS",
    "CandidateColorInterpretation",
    "CandidateColorMetadata",
    "CanonicalImage",
    "ColorSignature",
    "CompositeCode",
    "CompositeInputs",
    "CompositeInterruptedError",
    "CompositeMeasurements",
    "CompositeOutcome",
    "CompositeProvenance",
    "CompositeRefusalError",
    "CompositeResize",
    "MaskDilationOperation",
    "MaskDilationScope",
    "PreservationStrategy",
    "PreservationStrategyName",
    "RestoreResample",
    "SupportMask",
    "band_weights",
    "candidate_color_interpretation",
    "canonical_rgba8",
    "composite_source_facts",
    "decode_support_mask",
    "deterministic_composite",
    "dilate_mask",
    "dilation_inside_feather",
    "dilation_scope_operations",
    "downscaled_png",
    "effective_mask_dilation_px",
    "effective_preservation_strategy",
    "encode_color_png",
    "encode_mask_png",
    "measure_composite",
    "resize_mask",
    "resize_rgb",
    "route_output_color_refusal",
    "sent_geometry",
    "verify_composite_outcome",
]
