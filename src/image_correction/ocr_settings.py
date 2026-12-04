"""OCR-owned configuration authority; the shared DTO alone is never service admission."""

from __future__ import annotations

import math
import os
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Final

from pydantic import model_validator

from .claude_capabilities import load_capabilities
from .claude_usd_budget import price_for, resolve_time_zone
from .config import (
    ConfigurationError,
    OcrPaddleSettings,
    OcrSuryaSettings,
    ResolvedOcrClaudeOwner,
    ResolvedRuntimeSettings,
    ServiceProfileKind,
    load_runtime_settings,
    load_service_settings,
    validate_resource_lease,
)
from .config import OcrSettings as OcrProfileShape
from .ocr_call_window import grant_bounds
from .ocr_identity import (
    ReaderIdentity,
    cloud_identity_sha256,
    identity_sha256,
    reader_identity,
    vlm_identity_sha256,
)
from .paths import ProjectPaths
from .resource_settings import ResourceCapabilities, check_capabilities
from .sqlite_driver import SqliteDriver, SqliteSetupError, sqlite_ledger_file_identity
from .wait_limits import bounded_wait

# What the OCR service can honour today (decisions 364, 366): the worker caps the CUDA
# allocator or runs on the CPU, drains on idle, and proves release by process exit.
# ``budgeted`` (B2, PM answer Q2): each worker's allocator-fraction cap bounds it beside
# co-resident members; the front holds one ledger hold for all its workers.
OCR_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"allocator_fraction", "none"}),
    shares=frozenset({"exclusive", "time_shared", "budgeted"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"process_exit"}),
)
# Protocol-bound estimates of the PNG a worker is sent: filter byte per row, chunk framing.
_PNG_FRAME_OVERHEAD_BYTES: Final = 64 * 1024
# Protocol-bound: JSON carries the PNG as base64, 4 output bytes per 3 input bytes.
_BASE64_NUMERATOR, _BASE64_DENOMINATOR = 4, 3
# Safety-bound: project areas a reader interpreter may not live in (writable artifacts), and
# the front's own ``.venv``, which must never double as a reader environment.
_VENV_FORBIDDEN_PARTS: Final = frozenset({"models", ".cache", ".tmp", "runs", ".secrets", ".venv"})


def check_resolved_venv(root: Path, resolved: Path) -> None:
    """Refuse a reader venv whose real location is a writable or evidence area of the project.

    Applies to the link-resolved path with the filesystem's own case rule, so a junction or a
    case variant (``.VENV`` on Windows) cannot name the front's ``.venv``, ``models`` or ``runs``.
    """
    try:
        relative = Path(os.path.normcase(resolved)).relative_to(Path(os.path.normcase(root)))
    except ValueError:
        raise ValueError("OCR venv_path must resolve inside the project root") from None
    forbidden = {os.path.normcase(part) for part in _VENV_FORBIDDEN_PARTS}
    if not relative.parts or relative.parts[0] in forbidden:
        raise ValueError("OCR venv_path requires a project-local interpreter directory")


def _project_child(value: str, required: str, label: str) -> None:
    parts = PurePosixPath(value.replace("\\", "/")).parts
    expected = PurePosixPath(required).parts
    if (
        parts[: len(expected)] != expected
        or len(parts) <= len(expected)
        or ".." in parts
        or ":" in value
    ):
        raise ValueError(f"OCR {label} requires a project-local {required} child")


@dataclass(frozen=True, slots=True)
class LocalReaderFields:
    """The worker fields of a local reader profile, all present (the VLM reader has none)."""

    weights_path: str
    venv_path: str
    dtype: str
    attention_implementation: str
    worker_frame_max_bytes: int
    cache_path: str
    temp_path: str
    block: OcrSuryaSettings | OcrPaddleSettings


class OcrSettings(OcrProfileShape):
    """Complete service validation of one OCR reader profile."""

    @model_validator(mode="after")
    def validate_contract(self) -> OcrSettings:
        if (
            (self.surya is None) != (self.reader != "surya")
            or (self.paddle is None) != (self.reader != "paddleocr_vl")
            or (self.vlm is None) != (self.reader != "vlm")
            or (self.cloud is None) != (self.reader not in {"gemini", "claude"})
        ):
            raise ValueError("OCR profile must hold exactly the settings block of its reader")
        remote = self.vlm or self.cloud
        if remote is not None:
            self._validate_remote_reader(remote.call_timeout_seconds)
            if self.cloud is not None and (self.cloud.claude_usd is not None) != (
                self.reader == "claude"
            ):
                raise ValueError("OCR Claude requires its shared USD role and owner profile")
            if self.cloud is not None and (self.cloud.temperature is None) != (
                self.reader == "claude"
            ):
                raise ValueError(
                    "OCR Gemini requires temperature and OCR Claude requires null temperature"
                )
        else:
            self._validate_local_reader()
        if not self.allowed_image_media_types or len(set(self.allowed_image_media_types)) != len(
            self.allowed_image_media_types
        ):
            raise ValueError("OCR media types must be nonempty and unique")
        for name in (
            "batch_window_seconds",
            "request_timeout_seconds",
            "worker_start_timeout_seconds",
            "worker_close_timeout_seconds",
        ):
            if not math.isfinite(getattr(self, name)):
                raise ValueError("OCR deadlines must be finite")
        if not math.isfinite(self.api.cleanup_timeout_seconds):
            raise ValueError("OCR deadlines must be finite")
        if self.api.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("OCR cleanup must fit inside the request deadline")
        if self.worker_start_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("OCR worker start must fit inside the request deadline")
        if self.batch_window_seconds >= self.request_timeout_seconds:
            raise ValueError("OCR batch window must fit inside the request deadline")
        if self.worker_close_timeout_seconds >= self.api.server_graceful_shutdown_seconds:
            raise ValueError("OCR worker close must fit inside the graceful shutdown")
        if self.admission_ram_bytes() > self.resources.ram_budget_bytes:
            raise ValueError("OCR RAM budget cannot cover configured admission bounds")
        return self

    def _validate_local_reader(self) -> None:
        local = self.local()
        identity = self.identity
        if (self.model, self.revision) != (identity.model_id, identity.revision):
            raise ValueError("OCR approved artifact identity mismatch")
        if local.dtype == "float16":
            # Surya remaps float16 to bfloat16 itself and PaddleOCR-VL float16 is unmeasured.
            raise ValueError("OCR float16 is not qualified for either reader")
        cuda = self.resources.device == "cuda"
        if not cuda and local.dtype != "float32":
            raise ValueError("OCR on the CPU is qualified with float32 only")
        check_capabilities(self.resources, OCR_CAPABILITIES)
        if cuda and self.resources.cap != "allocator_fraction":
            raise ValueError("OCR on CUDA requires an enforced allocator cap")
        if cuda and self.resources.share == "exclusive":
            # The supervisor takes the host lease per load and drops it on drain: time sharing
            # or a budgeted ledger hold; a lifetime-exclusive GPU is not what it implements.
            raise ValueError("OCR on CUDA supports resources.share time_shared or budgeted")
        if self.resources.cpu_threads < self.resources.worker_count:
            raise ValueError("OCR needs at least one CPU thread per worker")
        validate_resource_lease(
            self.resources,
            self.gpu_lease,
            deadline_seconds=self.request_timeout_seconds,
            label="OCR",
        )
        if self.paddle is not None:
            if self.paddle.do_sample:
                raise ValueError("OCR sampling is not qualified; PaddleOCR-VL is measured greedy")
            if self.paddle.min_pixels > self.paddle.max_pixels:
                raise ValueError("OCR min_pixels cannot exceed max_pixels")
            if not math.isfinite(self.paddle.max_time_seconds):
                raise ValueError("OCR deadlines must be finite")
        if local.worker_frame_max_bytes < self.required_frame_bytes():
            raise ValueError("OCR worker_frame_max_bytes cannot carry a full configured batch")
        _project_child(local.weights_path, "models/ocr", "weights_path")
        _project_child(local.cache_path, ".cache", "cache_path")
        _project_child(local.temp_path, ".tmp", "temp_path")
        venv_parts = PurePosixPath(local.venv_path.replace("\\", "/")).parts
        if (
            not venv_parts
            or ".." in venv_parts
            or ":" in local.venv_path
            or PurePosixPath(local.venv_path.replace("\\", "/")).is_absolute()
            or venv_parts[0].casefold() in _VENV_FORBIDDEN_PARTS
        ):
            raise ValueError("OCR venv_path requires a project-local interpreter directory")

    def _validate_remote_reader(self, call_timeout_seconds: float) -> None:
        """Remote readers run as CPU clients with a finite upstream request budget."""
        if any(
            value is not None
            for value in (
                self.weights_path,
                self.venv_path,
                self.dtype,
                self.attention_implementation,
                self.worker_frame_max_bytes,
                self.cache_path,
                self.temp_path,
            )
        ):
            raise ValueError("the OCR vlm reader declares no weights, venv, dtype or worker fields")
        if self.resources.device != "cpu" or self.gpu_lease is not None:
            # The VLM service owns its GPU; this client uses none.
            raise ValueError("the OCR vlm reader runs on the cpu resource block with no GPU lease")
        check_capabilities(self.resources, OCR_CAPABILITIES)
        if self.vlm is not None and self.vlm.thinking:
            raise ValueError("OCR with VLM thinking is not qualified; grounding is measured off")
        if call_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("OCR VLM call timeout must fit inside the request deadline")

    def local(self) -> LocalReaderFields:
        """The worker fields of a local reader; the VLM reader has none to give."""
        block = self.surya if self.reader == "surya" else self.paddle
        if (
            block is None
            or self.weights_path is None
            or self.venv_path is None
            or self.dtype is None
            or self.attention_implementation is None
            or self.worker_frame_max_bytes is None
            or self.cache_path is None
            or self.temp_path is None
        ):
            raise ValueError("this OCR reader has no local worker fields")
        return LocalReaderFields(
            weights_path=self.weights_path,
            venv_path=self.venv_path,
            dtype=self.dtype,
            attention_implementation=self.attention_implementation,
            worker_frame_max_bytes=self.worker_frame_max_bytes,
            cache_path=self.cache_path,
            temp_path=self.temp_path,
            block=block,
        )

    @property
    def identity(self) -> ReaderIdentity:
        return reader_identity(self.reader)

    def identity_digest(self) -> str:
        """Digest returned with every answer: the approved artifact set, or the VLM binding."""
        if self.cloud is not None:
            return cloud_identity_sha256(self.reader, self.model, self.revision, self.cloud)
        if self.vlm is None:
            return identity_sha256(self.identity)
        return vlm_identity_sha256(
            model=self.model,
            revision=self.revision,
            runtime=self.vlm.runtime,
            model_alias=self.vlm.model_alias,
            expected_upstream_model=self.vlm.expected_upstream_model,
            prompt=self.vlm.prompt,
            thinking=self.vlm.thinking,
            temperature=self.vlm.temperature,
            max_output_tokens=self.vlm.max_output_tokens,
            coordinate_scale=self.vlm.coordinate_scale,
        )

    def png_worst_case_bytes(self) -> int:
        """Largest PNG a prepared image can occupy: raw RGB plus filter bytes and framing."""
        side = self.max_long_side
        return 3 * side * side + side + _PNG_FRAME_OVERHEAD_BYTES

    def required_frame_bytes(self) -> int:
        """Worst-case ``run`` frame: a full batch of base64 PNGs plus envelope text."""
        if self.vlm is not None or self.cloud is not None:
            return 0
        per_image = (
            self.png_worst_case_bytes() * _BASE64_NUMERATOR + _BASE64_DENOMINATOR - 1
        ) // _BASE64_DENOMINATOR + _PNG_FRAME_OVERHEAD_BYTES
        return self.max_batch_images * per_image + _PNG_FRAME_OVERHEAD_BYTES

    def weights_bytes(self) -> int:
        """Safetensors bytes one worker maps; activations are measured in the live round."""
        if self.vlm is not None or self.cloud is not None:
            return 0
        return sum(
            size
            for pin in self.identity.components
            for name, size, _ in pin.files
            if name.endswith(".safetensors")
        )

    def admission_ram_bytes(self) -> int:
        """Host RAM the front may hold at once, plus one set of weights per worker."""
        api = self.api
        decode = api.max_concurrent_requests * self.max_image_pixels * 7
        queued = (
            self.max_queue_depth + self.max_images_per_request * api.max_concurrent_requests
        ) * self.png_worst_case_bytes()
        buffers = api.max_concurrent_requests * (2 * api.max_request_bytes + api.max_response_bytes)
        remote = self.vlm or self.cloud
        if remote is not None:
            # One in-flight reply per slot replaces the worker frames; no weights are mapped.
            frames = self.resources.worker_count * remote.max_response_bytes
        else:
            frames = self.resources.worker_count * 2 * self.local().worker_frame_max_bytes
        return (
            decode + queued + buffers + frames + self.resources.worker_count * self.weights_bytes()
        )

    def worker_vram_cap_bytes(self, gpu_id: int) -> int:
        """Per-worker allocator cap: ``gpu_vram_budget_bytes`` is one worker's budget (decision
        373, F-S1); the service needs ``workers_per_gpu * (budget + reserve)`` on the GPU."""
        return self.resources.gpu_vram_budget_bytes[gpu_id]

    def worker_cpu_threads(self) -> int:
        return max(1, self.resources.cpu_threads // self.resources.worker_count)


def load_ocr_service_settings(
    config_path: str | Path, project_root: str | Path, kind: ServiceProfileKind = "ocr"
) -> ResolvedRuntimeSettings:
    """Preserve shared path/security checks, then admit every OCR semantic field."""
    if kind != "ocr":
        raise ConfigurationError("OCR loader requires the ocr service kind")
    resolved = load_service_settings(config_path, project_root, kind)
    raw = resolved.settings.ocr
    if raw is None:
        raise ConfigurationError("OCR service profile requires an ocr block")
    try:
        validated = OcrSettings.model_validate(raw.model_dump(mode="python"))
    except ValueError as error:
        # Keep the rejecting rule in the chain, as the shared loader does.
        raise ConfigurationError("OCR service configuration did not pass validation") from error
    # model_copy performs no validation: only install the freshly validated subtype.
    settings = resolved.settings.model_copy(update={"ocr": validated})
    owner = _resolve_claude_ocr_owner(resolved.project_paths, validated)
    return replace(resolved, settings=settings, ocr_claude_owner=owner)


def _resolve_claude_ocr_owner(
    paths: ProjectPaths, settings: OcrSettings
) -> ResolvedOcrClaudeOwner | None:
    if settings.reader != "claude":
        return None
    grant = settings.cloud
    if grant is None or grant.claude_usd is None:
        raise ConfigurationError("OCR Claude requires its shared USD role and owner profile")
    profile = paths.resolve(
        grant.claude_usd.owner_profile, approved_directories={"configs"}, require_exists=True
    )
    owner = load_runtime_settings(profile, paths.root).settings.claude
    if (
        owner is None
        or settings.model != owner.model_id
        or grant.expected_upstream_model != owner.model_id
        or owner.ledger.sqlite_policy() != grant.sqlite_policy
    ):
        raise ConfigurationError("OCR Claude model or SQLite policy does not match its USD owner")
    usd = owner.escalation.budget.usd
    if owner.model_id not in usd.prices_usd_per_mtok:
        raise ConfigurationError("OCR Claude USD owner has no price for the configured model")
    try:
        price_for(usd, owner.model_id)
        resolve_time_zone(usd.time_zone)
        capability = load_capabilities(paths, owner)
    except ValueError as error:
        raise ConfigurationError(
            "OCR Claude USD pricing or capability snapshot is invalid"
        ) from error
    if grant.max_output_tokens > capability.max_output_tokens:
        raise ConfigurationError("OCR Claude output limit exceeds the approved model capability")
    historical = paths.resolve(grant.ledger_path, approved_directories={"runs"})
    if historical == paths.resolve(owner.ledger.path, approved_directories={"runs"}):
        raise ConfigurationError("OCR Claude historical path must differ from its USD ledger")
    if historical.exists():
        driver = None
        try:
            sqlite_ledger_file_identity(historical)
            driver = SqliteDriver(grant.sqlite_policy)
            start, end = grant_bounds(grant)
            with closing(
                driver.connect(
                    f"{historical.as_uri()}?mode=ro",
                    uri=True,
                    timeout=bounded_wait(grant.call_timeout_seconds),
                )
            ) as db:
                table = db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='ocr_windows'"
                ).fetchone()
                if (
                    table is not None
                    and db.execute(
                        "SELECT 1 FROM ocr_windows WHERE provider='claude' "
                        "AND (window_id=? OR (starts < ? AND ends > ?)) LIMIT 1",
                        (grant.window_id, end, start),
                    ).fetchone()
                    is not None
                ):
                    raise ConfigurationError(f"OCR Claude historical grant exists in {historical}")
        except (OSError, SqliteSetupError) as error:
            raise ConfigurationError(f"OCR Claude cannot inspect {historical}") from error
        except Exception as error:
            if driver is not None and isinstance(error, driver.Error):
                raise ConfigurationError(f"OCR Claude cannot inspect {historical}") from error
            raise
    return ResolvedOcrClaudeOwner(profile, owner, capability)


def require_ocr_service_settings(resolved: ResolvedRuntimeSettings) -> OcrSettings:
    """Refuse a structural-only settings view at OCR composition entry points."""
    settings = resolved.settings.ocr
    if not isinstance(settings, OcrSettings):
        raise ConfigurationError("OCR requires its validated service settings loader")
    return settings
