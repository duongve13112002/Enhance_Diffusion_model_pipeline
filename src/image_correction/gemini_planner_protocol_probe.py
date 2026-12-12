"""Opt-in, ledger-accounted text-only Gemini generation diagnostic."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from google.genai import errors as genai_errors
from google.genai._gaos.lib import compat_errors as nextgen_errors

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
from image_correction.requirement_runtime import gemini_call_ledger_from_runtime
from image_correction.resources import wait_non_abandonable_task
from image_correction.secrets import SecretLoader

_PROBE_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
_PROBE_TEXT = "Reply with OK."


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Fixed-vocabulary diagnostic with no provider or credential content."""

    status: str
    planner_sequence: int
    physical_attempts: int
    http_status: int | None
    schema_field: str
    rejection_kind: str


def _validate_profile(
    resolved: ResolvedRuntimeSettings, probe_id: str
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
        or planner.gemini_planner_logical_call_limit != 9
        or planner.gemini_fallback.transport_retries != 0
        or not settings.policy.allow_cloud
        or editor is None
        or not editor.enabled
        or correction is None
        or editor.transport_retries != 0
    ):
        raise ValueError("minimal Gemini probe requires the approved R1 evaluation profile")
    require_supported_cloud_logical_calls(
        "fallback planner", correction.cloud_budget.max_planner_logical_calls
    )
    # The model is the profile's value, accepted only if the profile approves it and the project
    # reviewed it as a text model (a refusal names the model, never a hard-wired id).
    require_reviewed_gemini_model(
        planner.gemini_fallback.model,
        approved=settings.gemini.approved_models if settings.gemini is not None else (),
        kind=GeminiModelKind.TEXT,
        what="minimal Gemini probe model",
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
                if isinstance(value, str) and value:
                    return True
    return False


async def run_probe(
    resolved: ResolvedRuntimeSettings,
    probe_id: str,
    *,
    secret_loader: SecretLoader | None = None,
    client_factory: GeminiClientFactory | None = None,
    call_ledger: GeminiCallLedger | None = None,
) -> ProbeResult:
    """Make at most one paid text-only request; never return its content."""

    secret_path, timeout_seconds, trust_env, model_id = _validate_profile(resolved, probe_id)
    ledger = call_ledger or gemini_call_ledger_from_runtime(resolved)
    if ledger.limit_for(GeminiCallRole.PLANNER) != 9:
        raise ValueError("minimal Gemini probe requires the nine-call planner ledger")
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
            f"minimal-generate-probe:{probe_id}",
            expected_sequence=8,
        )
        if not reservation.created:
            raise ValueError("probe_id already exists; no transport was dispatched")
        claimed = await ledger.claim_transport_attempt(reservation)
        if not claimed:
            raise RuntimeError("minimal Gemini probe could not claim its transport attempt")
        try:
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model_id,
                    contents=_PROBE_TEXT,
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
    parser = argparse.ArgumentParser(description="Accounted, text-only Gemini planner diagnostic")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--probe-id", required=True)
    arguments = parser.parse_args(argv)
    try:
        resolved = load_runtime_settings(arguments.config, arguments.project_root)
        result = asyncio.run(run_probe(resolved, arguments.probe_id))
    except Exception:
        print(json.dumps({"status": "setup_or_accounting_failure"}))
        return 2
    print(json.dumps(asdict(result), sort_keys=True))
    return 0 if result.status == "generated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
