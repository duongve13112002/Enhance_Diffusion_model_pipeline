"""Reviewed correction jobs through the hosted OpenAI Images service.

The hosted executor owns authorization, deadlines, cancellation and cleanup. This module adds what
is specific to the paid OpenAI window: the registered job, the consent asked again before every
send, and the proof that a linked source is the candidate of this job's own generation leg.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from datetime import UTC, datetime

from .candidate_coordinator import CandidateExecutionContext
from .config import ResolvedRuntimeSettings
from .csv_glossary import require_optional_compiled_glossary
from .edit_compiler import CompiledEditorInstruction
from .editor_contracts import (
    SOFT_MASK_TRANSPORTS,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
)
from .gemini_correction_route import GeminiCorrectionRouteError, GeminiCorrectionRouteExecutor
from .openai_image_backend import ImageCode, OpenAIImageBackend, OpenAIImageError
from .openai_image_editor import (
    OPENAI_IMAGE_BACKEND_ID,
    OpenAIImageEditor,
    failed_result,
)
from .openai_image_generator import failure_code
from .planning_dispatch import is_generated_candidate
from .reference_prompt_compiler import compile_openai_image_instruction


class OpenAIImageCorrectionRouteError(GeminiCorrectionRouteError):
    """The OpenAI image route lost an exact safety or lifecycle binding."""


def openai_image_logical_edit_id(job_id: str, service_id: str, ordinal: int) -> str:
    digest = hashlib.sha256(
        f"openai-image-candidate-v1\0{job_id}\0{service_id}\0{ordinal}".encode()
    ).hexdigest()
    return f"openai-image-edit-{digest}"


class OpenAIImageCorrectionRouteExecutor(GeminiCorrectionRouteExecutor):
    """The hosted route executor over the ``openai_image`` service of the profile."""

    def _require_route(
        self, resolved: ResolvedRuntimeSettings, service_id: str, capabilities: EditorCapabilities
    ) -> None:
        selected = resolved.settings.editor.services[service_id]
        block = resolved.settings.openai_image
        if (
            selected.protocol != "openai_image_api"
            or not selected.enabled
            or block is None
            or block.mode == "disabled"
            or block.image_transfer_policy != "per_job_opt_in"
            or (selected.production_eligible and block.mode != "qualified")
            or not resolved.settings.policy.allow_cloud
            or capabilities.backend_id != OPENAI_IMAGE_BACKEND_ID
            or not capabilities.model_id == selected.model_id == block.model_id
            or capabilities.mask_transport.value != selected.openai_image_mask_transport
        ):
            raise OpenAIImageCorrectionRouteError(
                "OpenAI image route identity or cloud policy differs"
            )

    def _bind_service(self) -> int:
        try:
            backend = OpenAIImageBackend.shared(
                self._resolved.settings, self._resolved.project_paths
            )
        except OpenAIImageError as error:
            raise OpenAIImageCorrectionRouteError(failure_code(error.code)) from None
        self._settings = backend.settings
        self._editor = OpenAIImageEditor(
            backend,
            self._capabilities,
            glossary=require_optional_compiled_glossary(getattr(self._resolved, "glossary", None)),
        )
        # Calls each live job has made. A restarted process starts at zero, and the ledger then
        # refuses the job instead of paying again.
        self._debits: dict[str, int] = {}
        return self._capabilities.max_concurrent_requests

    def _attempts_agree(self, context: CandidateExecutionContext) -> bool:
        return context.max_safe_transport_attempts == 1 + self._settings.max_retries

    def _request_timeout_seconds(self) -> float:
        return self._settings.deadline_seconds

    def _check_sent_mask(self, request: EditRequest) -> None:
        soft = request.selected_mask_transport is MaskTransport.SOFT_ALPHA_MASK
        if (
            soft != (request.soft_mask is not None)
            or request.region_guide is not None
            or request.native_mask is not None
        ):
            raise OpenAIImageCorrectionRouteError("OpenAI image mask differs from its transport")

    def _soft_support(self, request: EditRequest) -> bytes | None:
        assert self._capabilities.mask_transport in SOFT_MASK_TRANSPORTS
        return None if request.soft_mask is None else request.soft_mask.image.data

    def _compiler(self) -> Callable[..., CompiledEditorInstruction]:
        return compile_openai_image_instruction

    def _logical_edit_id(self, context: CandidateExecutionContext) -> str:
        return openai_image_logical_edit_id(context.job_id, context.service_id, context.ordinal)

    def _cancelled_result(self, request: EditRequest) -> EditorResult:
        return failed_result(
            request, EditorResultStatus.CANCELLED, failure_code(ImageCode.CANCELLED)
        )

    async def _edit_once(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
        *,
        job_id: str,
        timeout_seconds: float,
        deadline: float,
        prepare: Callable[[], None],
        validate: Callable[[], None],
    ) -> EditorResult:
        assets = self._runtime_loader().load_request_assets(
            job_id, cloud_editor=True, evaluated_at=datetime.now(UTC)
        )
        metadata = assets.request.upstream_metadata or {}
        source_sha256 = hashlib.sha256(request.source.data).hexdigest()

        def opted_in() -> bool:
            """The job's own live permission. The backend asks before it reads an image, before
            the debit, inside the debit and between the debit and the send, so each answer
            loads and admits afresh."""

            try:
                prepare()
                validate()
            except Exception:
                return False
            return True

        result, self._debits[job_id] = await self._editor.edit(
            request,
            instruction,
            original_prompt=assets.request.original_prompt,
            # The HTTP entry refuses the reserved job id, so a client cannot claim this.
            # A handoff also carries uploads, so the leg must say that a generator made the picture.
            generated_source=(
                is_generated_candidate(job_id, metadata)
                and metadata.get("candidate_sha256") == source_sha256
            ),
            transfer_opt_in=opted_in,
            prior_debits=self._debits.get(job_id, 0),
            timeout=min(timeout_seconds, deadline - time.monotonic()),
        )
        return result


__all__ = [
    "OpenAIImageCorrectionRouteError",
    "OpenAIImageCorrectionRouteExecutor",
    "openai_image_logical_edit_id",
]
