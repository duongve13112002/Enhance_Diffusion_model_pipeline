"""One-shot generation command: run one job through the pipeline in this process.

``generation-run`` is the operator and evaluation entry point (the HTTP service is
``correction-serve``). It starts real stages, so it needs ``--confirm-live``, an enabled
``generation_pipeline`` and the project virtual environment. The prompt is read from a UTF-8
file (strict, a byte-order mark is refused, never a lossy re-encode), candidates are written
under ``runs/`` without overwriting, and the exit code is 0 only for a verified pass.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from image_correction.config import ResolvedRuntimeSettings
from image_correction.generation_jobs import GenerationJob, GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    StageFailureError,
)
from image_correction.generation_pipeline_runtime import generation_service_from_runtime
from image_correction.image_generation import freeze_source_scope
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.reviewed_authorizations import runtime_config_sha256

# The command is a single local operator, not a tenant; the job store still scopes by actor.
CLI_ACTOR_ID = "cli-operator"
# Protocol-bound: a prompt file larger than this is not a prompt (the service enforces its
# own character limit on the decoded text).
MAX_PROMPT_FILE_BYTES = 1_048_576
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"
_MEDIA_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


class GenerationRunError(RuntimeError):
    """A setup or input refusal of the command, with a fixed ``code``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class GenerationRunRequest:
    prompt_file: Path
    enhanced_prompt_file: Path | None
    n: int | None
    generator_id: str | None
    seed: int | None
    allow_cloud: bool | None
    idempotency_key: str
    output_dir: Path


def read_prompt_file(resolved: ResolvedRuntimeSettings, path: Path) -> str:
    """Read one UTF-8 prompt exactly: strict decoding, no BOM, no normalization."""

    target = resolved.project_paths.resolve(
        path, approved_directories={"data", "runs", ".tmp"}, require_exists=True
    )
    with target.open("rb") as handle:
        data = handle.read(MAX_PROMPT_FILE_BYTES + 1)
    if len(data) > MAX_PROMPT_FILE_BYTES:
        raise GenerationRunError("prompt_file_too_large")
    if data.startswith(_BYTE_ORDER_MARK):
        raise GenerationRunError("prompt_file_has_bom")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise GenerationRunError("prompt_file_not_utf8") from None


def _write_candidates(
    resolved: ResolvedRuntimeSettings, output_dir: Path, job: GenerationJob, items: list[Any]
) -> list[str]:
    directory = resolved.project_paths.resolve(output_dir, approved_directories={"runs"})
    directory.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for index, (data, media_type) in enumerate(items):
        extension = _MEDIA_EXTENSIONS.get(media_type)
        if extension is None:
            raise GenerationRunError("candidate_media_unsupported")
        target = directory / f"{job.job_id}-candidate-{index}.{extension}"
        # Exclusive create: an existing file is never overwritten.
        with target.open("xb") as handle:
            handle.write(data)
        written.append(target.relative_to(resolved.project_paths.root).as_posix())
    return written


async def run_generation(
    resolved: ResolvedRuntimeSettings, request: GenerationRunRequest
) -> tuple[int, dict[str, Any]]:
    """Run one job and return ``(exit_code, summary)``; exit 0 only for ``completed``."""

    pipeline = resolved.settings.generation_pipeline
    if pipeline is None or not pipeline.enabled:
        raise GenerationRunError("generation_pipeline_disabled")
    # Decision 449: the stages build their generation client per call, so without this the
    # served-code identity would be taken at the first job. A scope that cannot be hashed is a
    # setup error (GenerationError and UnicodeDecodeError are ValueErrors).
    try:
        freeze_source_scope()
    except (ValueError, OSError, SyntaxError):
        raise GenerationRunError("generation_run_setup") from None
    if pipeline.acceptance.selection != "automatic":
        # A manual wait needs a live service; this process would end it as a restart does.
        raise GenerationRunError("manual_selection_needs_the_service")
    prompt = read_prompt_file(resolved, request.prompt_file)
    enhanced = (
        None
        if request.enhanced_prompt_file is None
        else read_prompt_file(resolved, request.enhanced_prompt_file)
    )
    runtime = requirement_audit_runtime_from_settings(resolved)
    try:
        try:
            service = generation_service_from_runtime(
                resolved,
                requirement_runtime=runtime,
                config_sha256=runtime_config_sha256(resolved),
            )
        except StageFailureError as error:
            # e.g. correction_not_wired: a profile asking for generate-then-correct needs the
            # service process (this one-shot run mounts no correction dispatcher).
            raise GenerationRunError(error.code) from None
        if service is None:
            raise GenerationRunError("generation_pipeline_disabled")
        try:
            await service.start()
            try:
                job, _ = await service.submit(
                    actor_id=CLI_ACTOR_ID,
                    idempotency_key=request.idempotency_key,
                    submission=GenerationSubmission(
                        prompt=prompt,
                        enhanced_prompt=enhanced,
                        n=request.n,
                        generator_id=request.generator_id,
                        seed=request.seed,
                        allow_cloud=request.allow_cloud,
                    ),
                )
            except GenerationPipelineError as error:
                raise GenerationRunError(error.code) from None
            await service.wait_idle()
            job = await service.get(CLI_ACTOR_ID, job.job_id)
            items: list[Any] = []
            produced = job.record.get("generation", {}).get("produced", 0)
            for index in range(produced if isinstance(produced, int) else 0):
                try:
                    items.append(await service.candidate_bytes(CLI_ACTOR_ID, job.job_id, index))
                except GenerationPipelineError:
                    break
        finally:
            await service.aclose()
    finally:
        runtime.close()
    files = await asyncio.to_thread(_write_candidates, resolved, request.output_dir, job, items)
    summary = {
        "status": job.state.value,
        "job_id": job.job_id,
        "reason_code": job.reason_code,
        "passed": job.state is GenerationJobState.COMPLETED,
        "caps": job.record.get("caps", []),
        "result": job.record.get("result"),
        "candidate_files": files,
    }
    return (0 if summary["passed"] else 1), summary


__all__ = [
    "CLI_ACTOR_ID",
    "MAX_PROMPT_FILE_BYTES",
    "GenerationRunError",
    "GenerationRunRequest",
    "read_prompt_file",
    "run_generation",
]
