"""Opt-in, ledger-accounted Gemini image-and-text compatibility diagnostic."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import re
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from PIL import Image, UnidentifiedImageError

from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings
from image_correction.contracts import require_supported_cloud_logical_calls
from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
from image_correction.gemini_client_pin import pinned_gemini_client_from_options
from image_correction.gemini_flash_lite_planner import (
    GeminiClientFactory,
    _api_error_status_code,
    _close_client,
    _http_options,
    _safe_api_rejection_kind,
    _safe_schema_field_violation,
)
from image_correction.gemini_models import GeminiModelKind, require_reviewed_gemini_model
from image_correction.paths import ProjectPathError, resolve_project_path
from image_correction.requirement_runtime import gemini_call_ledger_from_runtime
from image_correction.resources import wait_non_abandonable_task
from image_correction.secrets import SecretLoader

_PROBE_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
_PROBE_TEXT = "Describe the main visible scene in one short sentence."
# Ten MiB raw leaves room for base64 expansion and JSON framing below the provider's
# documented twenty-MiB inline request ceiling.
_MAX_INLINE_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_IMAGE_PIXELS = 50_000_000
_MIME_BY_FORMAT = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
}


@dataclass(frozen=True, slots=True)
class _SourceImage:
    data: bytes
    media_type: str
    sha256: str


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Fixed-vocabulary result; never includes response or request content."""

    status: str
    planner_sequence: int
    physical_attempts: int
    image_sha256: str
    http_status: int | None
    schema_field: str
    rejection_kind: str


def _load_source_image(
    project_root: Path,
    image_path: str | Path,
    expected_sha256: str,
) -> _SourceImage:
    """Validate project containment, regular-file identity, media, size and hash."""

    if re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
        raise ValueError("expected_sha256 must be a lowercase SHA-256 digest")
    try:
        resolved = resolve_project_path(
            project_root,
            image_path,
            approved_directories={"runs"},
            require_exists=True,
        )
    except ProjectPathError as error:
        raise ValueError("source image must remain inside project runs storage") from error
    try:
        before = resolved.stat()
        if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= _MAX_INLINE_IMAGE_BYTES:
            raise ValueError("source image must be a bounded regular file")
        with resolved.open("rb") as source:
            opened = os.fstat(source.fileno())
            if (before.st_dev, before.st_ino, before.st_size) != (
                opened.st_dev,
                opened.st_ino,
                opened.st_size,
            ):
                raise ValueError("source image changed during validation")
            data = source.read(_MAX_INLINE_IMAGE_BYTES + 1)
        after = resolved.stat()
        if (
            len(data) != before.st_size
            or len(data) > _MAX_INLINE_IMAGE_BYTES
            or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        ):
            raise ValueError("source image changed during validation")
        try:
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                width, height = image.size
                image.verify()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
            raise ValueError("source image is invalid") from error
        media_type = _MIME_BY_FORMAT.get(image_format or "")
        if media_type is None or width <= 0 or height <= 0 or width * height > _MAX_IMAGE_PIXELS:
            raise ValueError("source image type or dimensions are unsupported")
        digest = hashlib.sha256(data).hexdigest()
        if digest != expected_sha256:
            raise ValueError("source image SHA-256 does not match the approved value")
        try:
            current = resolve_project_path(
                project_root,
                resolved,
                approved_directories={"runs"},
                require_exists=True,
            )
        except ProjectPathError as error:
            raise ValueError("source image path changed outside project storage") from error
        if current != resolved:
            raise ValueError("source image path changed during validation")
        return _SourceImage(data=data, media_type=media_type, sha256=digest)
    except OSError as error:
        raise ValueError("source image could not be read safely") from error


def _validate_profile(
    resolved: ResolvedRuntimeSettings,
    probe_id: str,
) -> tuple[str, float, bool, str]:
    if _PROBE_ID.fullmatch(probe_id) is None:
        raise ValueError("probe_id must be a bounded lowercase identifier")
    settings = resolved.settings
    planner = settings.requirement_planner
    editor = settings.editor.gemini
    correction = settings.correction
    if (
        settings.profile != "r1_gemini_planner_e2e"
        or planner is None
        or not planner.gemini_fallback.enabled
        or planner.gemini_planner_logical_call_limit != 11
        or planner.gemini_fallback.transport_retries != 0
        or not settings.policy.allow_cloud
        or editor is None
        or not editor.enabled
        or correction is None
        or editor.transport_retries != 0
    ):
        raise ValueError("multimodal Gemini probe requires the approved eleven-call R1 profile")
    require_supported_cloud_logical_calls(
        "fallback planner", correction.cloud_budget.max_planner_logical_calls
    )
    require_supported_cloud_logical_calls(
        "Gemini cloud editor", correction.cloud_budget.max_editor_logical_calls
    )
    # The model is the profile's value, accepted only if the profile approves it and the project
    # reviewed it as a text model (a refusal names the model, never a hard-wired id).
    require_reviewed_gemini_model(
        planner.gemini_fallback.model,
        approved=settings.gemini.approved_models if settings.gemini is not None else (),
        kind=GeminiModelKind.TEXT,
        what="multimodal Gemini probe model",
    )
    return (
        editor.api_key_file,
        planner.request_timeout_seconds,
        planner.gemini_fallback.trust_env,
        planner.gemini_fallback.model,
    )


def _has_generated_text(response: object) -> bool:
    feedback = getattr(response, "prompt_feedback", None)
    if getattr(feedback, "block_reason", None) is not None:
        return False
    candidates = getattr(response, "candidates", None)
    if not isinstance(candidates, list) or not candidates:
        return False
    for candidate in candidates:
        finish = getattr(candidate, "finish_reason", None)
        if getattr(finish, "value", finish) != "STOP":
            continue
        parts = getattr(getattr(candidate, "content", None), "parts", None)
        if isinstance(parts, list):
            for part in parts:
                value = getattr(part, "text", None)
                if isinstance(value, str) and value.strip():
                    return True
    return False


async def run_probe(
    resolved: ResolvedRuntimeSettings,
    probe_id: str,
    image_path: str | Path,
    expected_sha256: str,
    *,
    secret_loader: SecretLoader | None = None,
    client_factory: GeminiClientFactory | None = None,
    call_ledger: GeminiCallLedger | None = None,
) -> ProbeResult:
    """Make at most one paid image-plus-text request, without retaining output."""

    image = _load_source_image(resolved.project_paths.root, image_path, expected_sha256)
    secret_path, timeout_seconds, trust_env, model_id = _validate_profile(resolved, probe_id)
    ledger = call_ledger or gemini_call_ledger_from_runtime(resolved)
    if (
        ledger.limit_for(GeminiCallRole.PLANNER) != 11
        or ledger.limit_for(GeminiCallRole.IMAGE_EDIT) != 5
        or await ledger.used(GeminiCallRole.PLANNER) != 9
        or await ledger.used(GeminiCallRole.IMAGE_EDIT) != 4
    ):
        raise ValueError("multimodal Gemini probe requires nine planner and four image-edit rows")
    loaded = (secret_loader or SecretLoader(resolved.project_paths)).load(secret_path)
    options = _http_options(timeout_seconds, trust_env=trust_env)
    factory = client_factory or cast(GeminiClientFactory, pinned_gemini_client_from_options)
    client = factory(api_key=loaded.value, http_options=options)
    reservation = None
    claimed = False
    outcome = "failed"
    status = "local_failure"
    http_status: int | None = None
    schema_field = "unavailable"
    rejection_kind = "unavailable"
    try:
        reservation = await ledger.reserve(
            GeminiCallRole.PLANNER,
            f"multimodal-generate-probe:{probe_id}",
            expected_sequence=10,
        )
        if not reservation.created:
            raise ValueError("probe_id already exists; no transport was dispatched")
        claimed = await ledger.claim_transport_attempt(reservation)
        if not claimed:
            raise RuntimeError("multimodal Gemini probe could not claim its transport attempt")
        try:
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model_id,
                    contents=types.Content(
                        role="user",
                        parts=[
                            types.Part.from_text(text=_PROBE_TEXT),
                            types.Part.from_bytes(data=image.data, mime_type=image.media_type),
                        ],
                    ),
                ),
                timeout=timeout_seconds,
            )
            if not _has_generated_text(response):
                status = "response_invalid"
            else:
                outcome = "completed"
                status = "generated"
        except TimeoutError:
            outcome = "timed_out"
            status = "timed_out"
        except (genai_errors.APIError, nextgen_errors.APIError) as error:
            http_status = _api_error_status_code(error)
            if http_status == 400:
                schema_field = _safe_schema_field_violation(error)
                rejection_kind = _safe_api_rejection_kind(error)
            status = "provider_rejected"
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except Exception:
            status = "transport_failure"
        return ProbeResult(
            status=status,
            planner_sequence=reservation.sequence_number,
            physical_attempts=1,
            image_sha256=image.sha256,
            http_status=http_status,
            schema_field=schema_field,
            rejection_kind=rejection_kind,
        )
    finally:
        try:
            await _close_client(client)
        finally:
            if reservation is not None and claimed:
                settle_task = asyncio.create_task(ledger.settle(reservation, outcome))
                await wait_non_abandonable_task(settle_task)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Accounted, image-and-text Gemini planner compatibility diagnostic"
    )
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--probe-id", required=True)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    arguments = parser.parse_args(argv)
    try:
        resolved = load_runtime_settings(arguments.config, arguments.project_root)
        result = asyncio.run(
            run_probe(
                resolved,
                arguments.probe_id,
                arguments.image,
                arguments.sha256,
            )
        )
    except Exception:
        print(json.dumps({"status": "setup_or_accounting_failure"}))
        return 2
    print(json.dumps(asdict(result), sort_keys=True))
    return 0 if result.status == "generated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
