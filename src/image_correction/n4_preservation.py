"""Registered N4 feature metrics, isolated from production preservation gates.

All mathematical literals are protocol-bound; DINO geometry/normalization are
artifact-bound. Deployment and numerical choices require the explicit profile.
Test feature extractors are labelled doubles, never archive evidence.
"""

from __future__ import annotations

import gc
import hashlib
import importlib.metadata
import io
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self, cast

import numpy as np
import numpy.typing as npt
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from image_correction.bounded_drift_calibration import CalibrationError, dilate
from image_correction.bounded_drift_scoring import _digest, _guard, _object, _read
from image_correction.model_artifacts import (
    ArtifactBootstrapper,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactSource,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths

FloatArray = npt.NDArray[np.float64]
RGBArray = npt.NDArray[np.uint8]
BoolArray = npt.NDArray[np.bool_]
Extractor = Callable[[RGBArray], FloatArray]
PositiveInt = Annotated[int, Field(gt=0)]
PositiveFloat = Annotated[float, Field(gt=0)]
Quantile = Annotated[float, Field(gt=0, le=1)]
# Protocol-bound canonical torch names; no aliases or case normalization.
Precision = Literal["float32", "float16", "bfloat16"]

# Artifact-bound: selected DINOv2-S/14 without registers, final normalized tokens.
PATCH_PX = 14
FEATURE_WIDTH = 384
WEIGHT_SHA256 = "ae1e99fcefd534ed978cdeb8326f08030c96e28b7a81ffcbc98a857c84d14be1"
MODEL_REVISION = "ed25f3a31f01632728cabb09d1542f84ab7b0056"
MODEL_REPOSITORY = "facebook/dinov2-small"
MODEL_FILES = frozenset({"config.json", "preprocessor_config.json", "model.safetensors"})


class N4PilotSettings(BaseModel):
    """Required, frozen experiment settings; no implicit defaults or fit fields."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
    tile_px: PositiveInt
    stride_px: PositiveInt
    exterior_band_px: PositiveInt
    max_native_long_side: PositiveInt
    max_tiles: PositiveInt
    global_long_side: PositiveInt
    global_tile_quantile: Quantile
    global_scene_quantile: Quantile
    rgb_mean: tuple[float, float, float]
    rgb_std: tuple[PositiveFloat, PositiveFloat, PositiveFloat]
    norm_epsilon: PositiveFloat
    ms_range_tolerance: Annotated[float, Field(ge=0, lt=1)]
    ms_win_size: PositiveInt
    ms_win_sigma: PositiveFloat
    ms_k: tuple[PositiveFloat, PositiveFloat]
    ms_weights: tuple[PositiveFloat, PositiveFloat, PositiveFloat, PositiveFloat, PositiveFloat]
    device: Literal["cpu", "cuda"]
    dtype: Precision
    allow_tf32: bool
    batch_size: PositiveInt
    model_variant: Literal["small", "base", "large", "giant"]
    cpu_threads: PositiveInt
    max_image_pixels: PositiveInt
    max_asset_bytes: PositiveInt
    inference_authorized: bool
    model_manifest: str
    model_manifest_sha256: str | None
    model_cache_directory: str
    attention_implementation: Literal["eager"]
    package_versions: dict[str, str]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.device == "cpu" and self.dtype != "float32":
            raise ValueError("CPU requires float32; no implicit dtype substitution")
        if self.device == "cpu" and self.allow_tf32:
            raise ValueError("CPU cannot enable CUDA TF32")
        if self.tile_px % PATCH_PX or self.stride_px > self.tile_px:
            raise ValueError("crop must be patch-compatible and stride cannot leave gaps")
        if self.ms_win_size % 2 != 1 or self.tile_px <= (self.ms_win_size - 1) * 2**4:
            raise ValueError("crop must support the registered five MS-SSIM scales")
        if self.rgb_mean != (0.485, 0.456, 0.406) or self.rgb_std != (0.229, 0.224, 0.225):
            raise ValueError("normalization must match selected DINO artifact")
        required = {"numpy", "pillow", "torch", "transformers", "pytorch-msssim"}
        if set(self.package_versions) != required or any(
            not value for value in self.package_versions.values()
        ):
            raise ValueError("exact selected package versions required")
        if self.package_versions["pytorch-msssim"] != "1.0.0":
            raise ValueError("MS-SSIM implementation identity must remain 1.0.0")
        if not self.model_manifest.startswith("configs/artifacts/"):
            raise ValueError("model manifest must be in configs/artifacts")
        if not self.model_cache_directory.startswith(".cache/"):
            raise ValueError("model cache must be under .cache")
        if self.model_manifest_sha256 is not None:
            _digest(self.model_manifest_sha256, "model manifest digest")
        return self


def select_precision(
    settings: N4PilotSettings, dtype: str | None, allow_tf32: bool | None
) -> N4PilotSettings:
    """Explicit invocation overrides; revalidate rather than unchecked model_copy."""
    values = settings.model_dump()
    if dtype is not None:
        values["dtype"] = dtype
    if allow_tf32 is not None:
        values["allow_tf32"] = allow_tf32
    return N4PilotSettings.model_validate(values)


def precision_binding(settings: N4PilotSettings) -> dict[str, Any]:
    """Protocol-bound numerical identity, independent of the artifact's stored dtype."""
    values = {"dtype": settings.dtype, "allow_tf32": settings.allow_tf32}
    return values | {
        "sha256": hashlib.sha256(
            json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    }


def tf32_flags(torch: Any) -> tuple[bool, bool]:
    return torch.backends.cuda.matmul.allow_tf32, torch.backends.cudnn.allow_tf32


def set_tf32(torch: Any, matmul: bool, cudnn: bool) -> None:
    """Set both backends and refuse any ignored setting before computation."""
    torch.backends.cuda.matmul.allow_tf32 = matmul
    torch.backends.cudnn.allow_tf32 = cudnn
    actual_matmul, actual_cudnn = tf32_flags(torch)
    if actual_matmul is not matmul or actual_cudnn is not cudnn:
        raise CalibrationError("CUDA TF32 setting readback mismatch")


def apply_cuda_precision(torch: Any, settings: N4PilotSettings) -> dict[str, Any]:
    if settings.dtype == "bfloat16" and not torch.cuda.is_bf16_supported(including_emulation=False):
        raise CalibrationError("selected bfloat16 requires native CUDA support; no fallback")
    set_tf32(torch, settings.allow_tf32, settings.allow_tf32)
    matmul, cudnn = tf32_flags(torch)
    return precision_binding(settings) | {
        "matmul_allow_tf32": matmul,
        "cudnn_allow_tf32": cudnn,
    }


# Artifact-bound published non-register DINOv2 architectures; verify actual config.
ARCHITECTURES = {
    "small": (384, 12, 6),
    "base": (768, 12, 12),
    "large": (1024, 24, 16),
    "giant": (1536, 40, 24),
}


class N4ResourceError(CalibrationError):
    """A resource failure ends the invocation; never retry on other rows."""


def approved_manifest(
    code_root: Path, path: str, digest: str | None = None, variant: str = "small"
) -> ArtifactManifest:
    """Bind publisher/revision/closure before either verification or PM acquisition."""
    if variant not in ARCHITECTURES:
        raise CalibrationError("unsupported DINO variant")
    sealed = _object(_read(code_root, _guard(code_root, path, asset=True), digest))
    try:
        manifest = load_artifact_manifest(ProjectPaths(code_root), path)
    except ArtifactManifestError as error:
        raise CalibrationError(
            "DINO manifest incomplete or invalid; PM metadata required"
        ) from error
    if manifest.as_dict() != sealed:
        raise CalibrationError("manifest changed during parsing")
    if (
        manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != f"facebook/dinov2-{variant}"
        or (variant == "small" and manifest.revision != MODEL_REVISION)
        or manifest.platform is not None
        or manifest.archives
        or {item.filename for item in manifest.files} != MODEL_FILES
        or any(item.size_bytes is None for item in manifest.files)
        or (
            variant == "small"
            and next(item.sha256 for item in manifest.files if item.filename == "model.safetensors")
            != WEIGHT_SHA256
        )
    ):
        raise CalibrationError("selected DINO manifest identity mismatch")
    return manifest


def validate_rgb(rgb: RGBArray) -> None:
    if rgb.ndim != 3 or rgb.shape[2] != 3 or min(rgb.shape[:2]) <= 0 or rgb.dtype != np.uint8:
        raise CalibrationError("nonempty uint8 RGB required")


def grid(width: int, height: int, settings: N4PilotSettings) -> tuple[tuple[int, int], ...]:
    """Pad short axes before generating a complete native crop grid."""
    if min(width, height) <= 0:
        raise CalibrationError("invalid canvas")
    if max(width, height) > settings.max_native_long_side:
        raise CalibrationError("ineligible_resource_scope: native side limit")

    def axis(length: int) -> list[int]:
        length = max(length, settings.tile_px)
        return sorted(
            {
                *range(0, length - settings.tile_px + 1, settings.stride_px),
                length - settings.tile_px,
            }
        )

    coordinates = tuple((x, y) for y in axis(height) for x in axis(width))
    if len(coordinates) > settings.max_tiles:
        raise CalibrationError("ineligible_resource_scope: crop count limit")
    return coordinates


def crop(rgb: RGBArray, x: int, y: int, side: int) -> RGBArray:
    """Native bottom/right edge replication; never a resize or masked input."""
    height, width = rgb.shape[:2]
    extended = np.pad(
        rgb, ((0, max(0, side - height)), (0, max(0, side - width)), (0, 0)), mode="edge"
    )
    return extended[y : y + side, x : x + side].copy()


def cosine_distance(source: FloatArray, candidate: FloatArray, epsilon: float) -> FloatArray:
    """Corresponding normalized DINO patch distance; unavailable is never zero."""
    if source.shape != candidate.shape or source.ndim != 2 or source.shape[0] == 0:
        raise CalibrationError("invalid corresponding token shape")
    if not math.isfinite(epsilon) or epsilon <= 0:
        raise CalibrationError("invalid norm guard")
    if not np.isfinite(source).all() or not np.isfinite(candidate).all():
        raise CalibrationError("nonfinite DINO token")
    left = np.linalg.norm(source, axis=1)
    right = np.linalg.norm(candidate, axis=1)
    if not np.isfinite(left).all() or not np.isfinite(right).all():
        raise CalibrationError("nonfinite DINO norm")
    if np.any(left <= epsilon) or np.any(right <= epsilon):
        raise CalibrationError("zero or near-zero DINO norm")
    # Normalize before the dot product to avoid overflowing the norm product.
    similarity = np.sum((source / left[:, None]) * (candidate / right[:, None]), axis=1)
    result = np.asarray((1 - np.clip(similarity, -1, 1)) / 2, dtype=np.float64)
    # Exactly identical validated tokens have mathematically zero distance.
    result[np.all(source == candidate, axis=1)] = 0.0
    return result


def nearest_rank(values: list[float], quantile: float) -> float:
    if (
        not values
        or not 0 < quantile <= 1
        or any(not math.isfinite(value) or not 0 <= value <= 1 for value in values)
    ):
        raise CalibrationError("unavailable quantile")
    return sorted(values)[max(0, math.ceil(quantile * len(values)) - 1)]


@dataclass(frozen=True)
class TokenRegion:
    crop_x: int
    crop_y: int
    token_index: int
    x: int
    y: int
    real_pixels: int
    mask_pixels: int
    band_pixels: int
    far_pixels: int
    region: str


def token_regions(mask: BoolArray, settings: N4PilotSettings) -> tuple[TokenRegion, ...]:
    """Exclude mixed mask/outside and padded patches before region aggregation."""
    if mask.ndim != 2 or mask.dtype != np.bool_:
        raise CalibrationError("binary support required")
    height, width = mask.shape
    outside = ~mask
    band = dilate(mask, settings.exterior_band_px) & outside
    far = outside & ~band
    if not all(np.any(region) for region in (mask, outside, band, far)):
        raise CalibrationError("ineligible_geometry: empty required region")
    regions = []
    patches = settings.tile_px // PATCH_PX
    for cx, cy in grid(width, height, settings):
        for index in range(patches**2):
            x, y = cx + (index % patches) * PATCH_PX, cy + (index // patches) * PATCH_PX
            sl = np.s_[y : min(y + PATCH_PX, height), x : min(x + PATCH_PX, width)]
            real = max(0, min(PATCH_PX, width - x)) * max(0, min(PATCH_PX, height - y))
            m, b, f = (int(np.count_nonzero(region[sl])) for region in (mask, band, far))
            region = "diagnostic"
            if real == PATCH_PX**2 and m == 0:
                if f == PATCH_PX**2:
                    region = "far"
                elif b > 0:
                    region = "band"
            regions.append(TokenRegion(cx, cy, index, x, y, real, m, b, f, region))
    if not all(any(token.region == name for token in regions) for name in ("far", "band")):
        raise CalibrationError("ineligible_geometry: no far/band tokens")
    return tuple(regions)


def decode_rgb(data: bytes, settings: N4PilotSettings) -> RGBArray:
    """Accept the registered RGB convention without implicit alpha conversion."""
    if len(data) > settings.max_asset_bytes:
        raise CalibrationError("image byte limit")
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > settings.max_image_pixels:
            raise CalibrationError("image pixel limit")
        if image.mode != "RGB" or image.info.get("icc_profile"):
            raise CalibrationError("unsupported colour convention")
        image.load()
        return np.asarray(image, dtype=np.uint8).copy()


def extract_group(extract: Extractor, pixels: list[RGBArray]) -> list[FloatArray]:
    """Use the backend batch API; labelled callable doubles may remain scalar."""
    batched = getattr(getattr(extract, "__self__", None), "extract_many", None)
    results = list(batched(pixels)) if batched is not None else [extract(rgb) for rgb in pixels]
    if len(results) != len(pixels):
        raise CalibrationError("DINO batch cardinality mismatch")
    return results


def tile_distances(
    source: RGBArray, candidate: RGBArray, settings: N4PilotSettings, extract: Extractor
) -> dict[tuple[int, int], FloatArray]:
    coordinates = grid(source.shape[1], source.shape[0], settings)
    distances = {}
    expected = ((settings.tile_px // PATCH_PX) ** 2, ARCHITECTURES[settings.model_variant][0])
    for start in range(0, len(coordinates), settings.batch_size):
        group = coordinates[start : start + settings.batch_size]
        sides = [
            extract_group(extract, [crop(rgb, x, y, settings.tile_px) for x, y in group])
            for rgb in (source, candidate)
        ]
        for coordinate, left, right in zip(group, *sides, strict=True):
            if left.shape != expected or right.shape != expected:
                raise CalibrationError("DINO token identity/geometry mismatch")
            distances[coordinate] = cosine_distance(left, right, settings.norm_epsilon)
    return distances


def primary_scores(
    source: RGBArray,
    candidate: RGBArray,
    mask: BoolArray,
    settings: N4PilotSettings,
    extract: Extractor,
) -> dict[str, Any]:
    validate_rgb(source)
    validate_rgb(candidate)
    if source.shape != candidate.shape or source.shape[:2] != mask.shape:
        raise CalibrationError("canvas mismatch")
    tokens = token_regions(mask, settings)
    distances = tile_distances(source, candidate, settings, extract)
    observations = []
    covers = {name: np.zeros(mask.shape, dtype=np.bool_) for name in ("far", "band")}
    scores: dict[str, float] = {}
    for token in tokens:
        value = float(distances[token.crop_x, token.crop_y][token.token_index])
        observations.append({**vars(token), "distance": value})
        if token.region in covers:
            scores[token.region] = max(scores.get(token.region, 0.0), value)
            covers[token.region][token.y : token.y + PATCH_PX, token.x : token.x + PATCH_PX] = True
    outside = ~mask
    band = dilate(mask, settings.exterior_band_px) & outside
    far = outside & ~band
    coverage = {}
    for name, region in (("far", far), ("band", band)):
        total = int(np.count_nonzero(region))
        covered = int(np.count_nonzero(covers[name] & region))
        coverage[name] = {"pixels": total, "covered": covered, "omitted": total - covered}
    return {
        "D_far": scores["far"],
        "D_band": scores["band"],
        "coverage": coverage,
        "tokens": observations,
    }


def ms_drift(raw: float, tolerance: float) -> float:
    if not math.isfinite(tolerance) or not 0 <= tolerance < 1:
        raise CalibrationError("invalid MS-SSIM range tolerance")
    if not math.isfinite(raw) or not -tolerance <= raw <= 1 + tolerance:
        raise CalibrationError("MS-SSIM outside mathematical range")
    return 1 - min(1.0, max(0.0, raw))


def protected_ms(
    source: RGBArray,
    candidate: RGBArray,
    mask: BoolArray,
    settings: N4PilotSettings,
    measure: Callable[[RGBArray, RGBArray], float],
) -> dict[str, Any]:
    validate_rgb(source)
    validate_rgb(candidate)
    if mask.dtype != np.bool_ or mask.ndim != 2:
        raise CalibrationError("binary support required")
    if source.shape != candidate.shape or source.shape[:2] != mask.shape:
        raise CalibrationError("canvas mismatch")
    height, width = mask.shape
    coverage = np.zeros(mask.shape, dtype=np.bool_)
    values = []
    for x, y in grid(width, height, settings):
        side = settings.tile_px
        if x + side > width or y + side > height or mask[y : y + side, x : x + side].any():
            continue
        raw = measure(source[y : y + side, x : x + side], candidate[y : y + side, x : x + side])
        drift = ms_drift(raw, settings.ms_range_tolerance)
        values.append({"x": x, "y": y, "raw_ms_ssim": raw, "drift": drift})
        coverage[y : y + side, x : x + side] = True
    return {
        "M_out": max((item["drift"] for item in values), default=None),
        "ms_status": "available" if values else "not_applicable",
        "reason": None if values else "no_protected_crop",
        "crops": values,
        "covered_pixels": int(np.count_nonzero(coverage)),
    }


def global_scores(
    source: RGBArray, candidate: RGBArray, settings: N4PilotSettings, extract: Extractor
) -> dict[str, Any]:
    validate_rgb(source)
    validate_rgb(candidate)
    if source.shape != candidate.shape:
        raise CalibrationError("canvas mismatch")
    height, width = source.shape[:2]
    values = []
    observations = []
    for (cx, cy), distances in tile_distances(source, candidate, settings, extract).items():
        patches = settings.tile_px // PATCH_PX
        if distances.shape != (patches**2,):
            raise CalibrationError("global token geometry mismatch")
        for index, distance in enumerate(distances):
            x, y = cx + (index % patches) * PATCH_PX, cy + (index // patches) * PATCH_PX
            if x < width and y < height:
                value = float(distance)
                values.append(value)
                observations.append({"crop_x": cx, "crop_y": cy, "x": x, "y": y, "distance": value})
    size = (
        max(1, round(width * settings.global_long_side / max(width, height))),
        max(1, round(height * settings.global_long_side / max(width, height))),
    )

    def scene(rgb: RGBArray) -> FloatArray:
        with (
            Image.fromarray(rgb) as image,
            image.resize(size, resample=Image.Resampling.BICUBIC) as resized,
        ):
            pixels = np.asarray(resized, dtype=np.uint8).copy()
        pixels = np.pad(
            pixels, ((0, -size[1] % PATCH_PX), (0, -size[0] % PATCH_PX), (0, 0)), mode="edge"
        )
        return extract(pixels)

    scene_distances = cosine_distance(scene(source), scene(candidate), settings.norm_epsilon)
    expected = math.ceil(size[0] / PATCH_PX) * math.ceil(size[1] / PATCH_PX)
    if len(scene_distances) != expected:
        raise CalibrationError("scene token geometry mismatch")
    return {
        "D_global_tile": nearest_rank(values, settings.global_tile_quantile),
        "D_global_scene": nearest_rank(scene_distances.tolist(), settings.global_scene_quantile),
        "tile_max": max(values),
        "tile_tokens": observations,
        "scene_distances": scene_distances.tolist(),
        "scene_real_size": size,
    }


def prerequisites(
    root: Path, settings: N4PilotSettings, code_root: Path | None = None
) -> list[str]:
    """Read metadata/verified closure only. Never install, download or load here."""
    reasons = []
    if not settings.inference_authorized:
        reasons.append("metric_model_inference_not_authorized")
    for name, expected in settings.package_versions.items():
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = None
        if actual != expected:
            reasons.append(f"package_unavailable_or_mismatched:{name}")
    if settings.model_manifest_sha256 is None:
        reasons.append("approved_dino_manifest_digest_not_supplied")
    else:
        manifest = approved_manifest(
            code_root or root,
            settings.model_manifest,
            settings.model_manifest_sha256,
            settings.model_variant,
        )
        snapshot = _guard(root, manifest.destination, asset=True)
        # Verify only: never adopt, download, repair or rewrite artifact evidence.
        ArtifactBootstrapper(
            ProjectPaths(root), HuggingFaceHubDownloader(), policy=DownloadPolicy(enabled=False)
        ).verify(manifest)
        config = _object(_read(root, snapshot / "config.json"))
        width, layers, heads = ARCHITECTURES[settings.model_variant]
        if any(
            config.get(key) != value
            for key, value in {
                "model_type": "dinov2",
                "hidden_size": width,
                "patch_size": 14,
                "num_hidden_layers": layers,
                "num_attention_heads": heads,
            }.items()
        ):
            raise CalibrationError("DINO architecture closure mismatch")
        processor = _object(_read(root, snapshot / "preprocessor_config.json"))
        if processor.get("image_mean") != list(settings.rgb_mean) or (
            processor.get("image_std") != list(settings.rgb_std)
        ):
            raise CalibrationError("DINO preprocessing closure mismatch")
    return reasons


def cuda_memory(torch: Any) -> dict[str, int]:
    """Measure current process allocator plus device-wide free/total bytes."""
    torch.cuda.synchronize()
    free, total = torch.cuda.mem_get_info()
    return {
        "allocated_bytes": int(torch.cuda.memory_allocated()),
        "reserved_bytes": int(torch.cuda.memory_reserved()),
        "free_bytes": int(free),
        "total_bytes": int(total),
    }


class N4ReleaseError(N4ResourceError):
    """An owned CUDA release operation failed or is unavailable."""


def cleanup_step(
    failures: list[tuple[str, BaseException]], name: str, operation: Callable[[], Any]
) -> None:
    """Attempt an owner and flatten its ordered release diagnostics."""
    try:
        operation()
    except BaseException as error:
        nested = getattr(error, "n4_cleanup_failures", None)
        if nested:
            failures.extend((name + "." + label, failure) for label, failure in nested)
        else:
            failures.append((name, error))


def finish_errors(primary: BaseException | None, failures: list[tuple[str, BaseException]]) -> None:
    """Preserve the first interrupt across scopes, and retain the first error."""
    prior = list(getattr(primary, "n4_cleanup_failures", []))
    ordered = prior + failures
    errors = ([primary] if primary is not None else []) + [error for _, error in ordered]
    if not errors:
        return
    selected: BaseException | None = next(
        (error for error in errors if isinstance(error, (KeyboardInterrupt, SystemExit))), None
    )
    if selected is None:
        if primary is not None:
            selected = primary
        elif isinstance(errors[0], N4ResourceError) or ordered[0][0] == "model_cpu":
            selected = errors[0]
        else:
            selected = N4ReleaseError(
                "CUDA release failed: " + ", ".join(name for name, _ in ordered)
            )
    diagnostic_error: Any = selected
    diagnostic_error.n4_cleanup_failures = ordered
    first = getattr(primary, "n4_primary_error", None)
    diagnostic_error.n4_primary_error = first or primary or errors[0]
    if selected is not errors[0]:
        raise selected from errors[0]
    raise selected


def error_evidence(error: BaseException) -> dict[str, Any]:
    first = getattr(error, "n4_primary_error", error)
    return {
        "type": type(first).__name__,
        "reason": str(first)
        if isinstance(first, CalibrationError)
        else "GPU/setup execution failed",
    }


def release_cuda(torch: Any) -> None:
    """Release on the inference thread before measuring the strict baseline.

    The pinned torch runtime retains BLAS workspaces independently of tensors.
    Emptying its allocator cache alone cannot release those live allocations.
    """

    def clear_workspaces() -> None:
        clear = getattr(getattr(torch, "_C", None), "_cuda_clearCublasWorkspaces", None)
        if not callable(clear):
            raise N4ReleaseError(
                "CUDA workspace release API unavailable: _cuda_clearCublasWorkspaces"
            )
        clear()

    failures: list[tuple[str, BaseException]] = []
    # Safety-bound lifecycle order; attempt every owner even after an interrupt.
    for name, operation in (
        ("collect", gc.collect),
        ("synchronize", lambda: torch.cuda.synchronize()),
        ("_cuda_clearCublasWorkspaces", clear_workspaces),
        ("empty_cache", lambda: torch.cuda.empty_cache()),
    ):
        cleanup_step(failures, name, operation)
    finish_errors(None, failures)


def warmup_cuda(torch: Any, settings: N4PilotSettings) -> dict[str, Any]:
    """Create model-path library residency before the strict device baseline.

    No model/artifact is loaded. Shapes are artifact-derived, with two synthetic
    attention tokens and one convolution patch (protocol-bound minimal probes).
    Persistent allocator ownership is forbidden both before and after the probe.
    """
    pre = cuda_memory(torch)
    evidence: dict[str, Any] = {
        "protocol": "dinov2-library-warmup-v1",
        "dtype": settings.dtype,
        "allow_tf32": settings.allow_tf32,
        "variant": settings.model_variant,
        "operations": ["matmul", "linear", "conv2d", "layer_norm", "eager_attention"],
        "pre": pre,
        "post": None,
        "model_loaded": False,
        "status": "started",
    }
    if pre["allocated_bytes"] != 0 or pre["reserved_bytes"] != 0:
        refusal = N4ResourceError("warm-up requires zero pre-model CUDA allocator ownership")
        refusal.n4_warmup_report = evidence  # type: ignore[attr-defined]
        raise refusal
    width, _, heads = ARCHITECTURES[settings.model_variant]
    dtype = getattr(torch, settings.dtype)
    primary: BaseException | None = None
    failures: list[tuple[str, BaseException]] = []
    previous_tf32 = tf32_flags(torch)
    x = weight = bias = image = kernel = q = attention = value = None
    try:
        evidence.update(apply_cuda_precision(torch, settings))
        with torch.inference_mode():
            x = torch.zeros((2, width), device="cuda", dtype=dtype)
            weight = torch.zeros((width, width), device="cuda", dtype=dtype)
            bias = torch.zeros((width,), device="cuda", dtype=dtype)
            value = torch.matmul(x, weight)
            value = torch.nn.functional.linear(x, weight, bias)
            image = torch.zeros((1, 3, PATCH_PX, PATCH_PX), device="cuda", dtype=dtype)
            kernel = torch.zeros((width, 3, PATCH_PX, PATCH_PX), device="cuda", dtype=dtype)
            value = torch.nn.functional.conv2d(image, kernel, bias, stride=PATCH_PX)
            value = torch.nn.functional.layer_norm(x, (width,))
            q = torch.zeros((1, heads, 2, width // heads), device="cuda", dtype=dtype)
            # The profile supports only eager DINO attention: bmm -> softmax -> bmm.
            attention = torch.matmul(q, q.transpose(2, 3)) * (width // heads) ** -0.5
            attention = torch.nn.functional.softmax(attention, dim=-1)
            value = torch.matmul(attention, q)
    except BaseException as error:
        primary = error
    finally:
        del x, weight, bias, image, kernel, q, attention, value
        cleanup_step(failures, "warmup_release", lambda: release_cuda(torch))
        cleanup_step(failures, "warmup_tf32_restore", lambda: set_tf32(torch, *previous_tf32))

    def measure() -> None:
        post = cuda_memory(torch)
        evidence["post"] = post
        if post["allocated_bytes"] != 0 or post["reserved_bytes"] != 0:
            raise N4ResourceError("warm-up retained CUDA allocator ownership")

    cleanup_step(failures, "warmup_measurement", measure)
    try:
        finish_errors(primary, failures)
    except BaseException as error:
        evidence["status"] = "failed"
        error.n4_warmup_report = evidence  # type: ignore[attr-defined]
        raise
    evidence["status"] = "completed"
    return evidence


class LocalMetrics:
    """On-demand verified local DINO; MS auxiliary remains registered CPU/FP32."""

    def __init__(
        self, root: Path, settings: N4PilotSettings, code_root: Path | None = None
    ) -> None:
        if prerequisites(root, settings, code_root):
            raise CalibrationError("selected metric prerequisites unavailable")
        import torch
        from pytorch_msssim import ms_ssim  # type: ignore[import-untyped]
        from transformers import Dinov2Model

        self.torch = torch
        self.ms_ssim = ms_ssim
        self.settings = settings
        self.old_threads = torch.get_num_threads()
        self.closed = False
        self.release: dict[str, Any] = {}
        self.vram_before: dict[str, int] | None = None
        self.tensor_dtype = getattr(torch, settings.dtype)
        self.warmup: dict[str, Any] | None = None
        self.previous_tf32: tuple[bool, bool] | None = None
        try:
            if settings.device == "cuda":
                if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
                    raise CalibrationError("exactly one visible CUDA device required")
                self.previous_tf32 = tf32_flags(torch)
                apply_cuda_precision(torch, settings)
                self.warmup = warmup_cuda(torch, settings)
                self.vram_before = self.warmup["post"]
            torch.set_num_threads(settings.cpu_threads)
            manifest = approved_manifest(
                code_root or root,
                settings.model_manifest,
                settings.model_manifest_sha256,
                settings.model_variant,
            )
            cache = _guard(code_root or root, settings.model_cache_directory, asset=True)
            if not cache.is_relative_to((code_root or root) / ".cache"):
                raise CalibrationError("model cache must be under worktree .cache")
            # Installed Transformers classmethod typing does not match its inspected API.
            load_model = cast(Callable[..., Any], Dinov2Model.from_pretrained)
            self.model: Any = load_model(
                str(_guard(root, manifest.destination, asset=True)),
                local_files_only=True,
                use_safetensors=True,
                attn_implementation=settings.attention_implementation,
                cache_dir=str(cache),
                dtype=self.tensor_dtype,
            )
            self.model.to(device=settings.device, dtype=self.tensor_dtype)
            self.model.eval()
        except BaseException as error:
            failures: list[tuple[str, BaseException]] = []
            cleanup_step(failures, "constructor_close", self.close)
            finish_errors(error, failures)

    def extract_many(self, images: list[RGBArray]) -> list[FloatArray]:
        if self.closed:
            raise CalibrationError("metric backend is closed")
        if not images or len(images) > self.settings.batch_size:
            raise CalibrationError("invalid inference batch size")
        for rgb in images:
            validate_rgb(rgb)
        if any(rgb.shape != images[0].shape for rgb in images):
            raise CalibrationError("inference batch requires matching image shapes")
        torch = self.torch
        pixels = mean = std = result = None
        try:
            pixels = (
                torch.from_numpy(np.stack(images))
                .permute(0, 3, 1, 2)
                .to(device=self.settings.device, dtype=self.tensor_dtype)
                / 255
            )
            mean = torch.tensor(
                self.settings.rgb_mean, device=self.settings.device, dtype=self.tensor_dtype
            ).reshape(1, 3, 1, 1)
            std = torch.tensor(
                self.settings.rgb_std, device=self.settings.device, dtype=self.tensor_dtype
            ).reshape(1, 3, 1, 1)
            with torch.inference_mode():
                result = self.model(pixel_values=(pixels - mean) / std).last_hidden_state[:, 1:, :]
                result = result.to(device="cpu", dtype=torch.float32)
            expected = (
                len(images),
                images[0].shape[0] // PATCH_PX * (images[0].shape[1] // PATCH_PX),
                ARCHITECTURES[self.settings.model_variant][0],
            )
            if tuple(result.shape) != expected:
                raise CalibrationError("DINO output batch/architecture mismatch")
            return [np.asarray(item.numpy(), dtype=np.float64).copy() for item in result]
        except torch.cuda.OutOfMemoryError as error:
            raise N4ResourceError("CUDA out of memory; invocation stopped") from error
        finally:
            del pixels, mean, std, result

    def extract(self, rgb: RGBArray) -> FloatArray:
        return self.extract_many([rgb])[0]

    def ms(self, source: RGBArray, candidate: RGBArray) -> float:
        torch = self.torch
        tensors = [
            torch.from_numpy(rgb.copy()).permute(2, 0, 1).unsqueeze(0).to(torch.float32) / 255
            for rgb in (source, candidate)
        ]
        with torch.inference_mode():
            result = self.ms_ssim(
                *tensors,
                data_range=1,
                size_average=False,
                win_size=self.settings.ms_win_size,
                win_sigma=self.settings.ms_win_sigma,
                K=self.settings.ms_k,
                weights=list(self.settings.ms_weights),
            )
        if tuple(result.shape) != (1,):
            raise CalibrationError("MS-SSIM return shape mismatch")
        return float(result.item())

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        failures: list[tuple[str, BaseException]] = []
        if hasattr(self, "model"):
            if self.settings.device == "cuda":
                cleanup_step(failures, "model_cpu", lambda: self.model.to(device="cpu"))
            del self.model
        cleanup_step(failures, "threads", lambda: self.torch.set_num_threads(self.old_threads))
        baseline = self.vram_before
        cleanup_step(
            failures,
            "cuda_release" if baseline is not None else "collect",
            (lambda: release_cuda(self.torch)) if baseline is not None else gc.collect,
        )

        def measure() -> None:
            if baseline is None:
                return
            after = cuda_memory(self.torch)
            released = all(
                after[name] <= baseline[name] for name in ("allocated_bytes", "reserved_bytes")
            )
            self.release = {
                "before": baseline,
                "after": after,
                "allocator_returned_to_baseline": released,
            }
            if not released:
                raise N4ResourceError("CUDA allocator did not return to baseline")

        cleanup_step(failures, "measurement", measure)
        previous_tf32 = getattr(self, "previous_tf32", None)
        if previous_tf32 is not None:
            cleanup_step(failures, "tf32_restore", lambda: set_tf32(self.torch, *previous_tf32))
        self.release["cleanup_failures"] = [
            {"owner": name, "type": type(error).__name__} for name, error in failures
        ]
        finish_errors(None, failures)
