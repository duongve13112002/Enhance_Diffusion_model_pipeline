"""Claude visual transport, with explicit cloud provenance and owned cancellation."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Mapping, Sequence
from threading import Lock
from typing import TYPE_CHECKING, Any

from image_correction.claude_client import ClaudeImage, ClaudeStageClient, ClaudeStageRequest
from image_correction.qwen_client import InlineImageAttachment, OwnedRawResponse
from image_correction.visual_verifier import VisualVerifierCall

if TYPE_CHECKING:
    from image_correction.visual_composition import VisualEvidenceStore


class ClaudeVisualVerifierTransport:
    def __init__(
        self,
        client: ClaudeStageClient,
        evidence_store: VisualEvidenceStore | None = None,
        *,
        allow_cloud: bool = False,
    ) -> None:
        from image_correction.visual_composition import VisualEvidenceStore

        self._client = client
        self._allow_cloud = allow_cloud is True
        self._evidence = evidence_store or VisualEvidenceStore()
        self._closed = False
        self._lock = Lock()
        self._active: dict[asyncio.Task[Any], asyncio.AbstractEventLoop] = {}

    @property
    def evidence_store(self) -> VisualEvidenceStore:
        return self._evidence

    async def __call__(self, call: VisualVerifierCall) -> object:
        from image_correction.visual_composition import VisualRawEvidence

        if not self._allow_cloud or call.allow_cloud is not True:
            raise ValueError("Request policy forbids cloud verification")
        if call.evidence_source != "claude_live" or call.model_id != self._client.settings.model_id:
            raise ValueError("Claude visual call identity mismatch")
        # Automatic-reference authority requires a qualified transport handoff.
        # This new route refuses it, preserving mandatory references rather than
        # dropping or directly reading an AutomaticReferenceImage.
        if any(not isinstance(image.content, bytes) for image in call.images):
            raise ValueError("Claude automatic-reference transport is unsupported")
        images = tuple(
            ClaudeImage(
                image.label,
                image.image_id,
                image.media_type,
                image.width,
                image.height,
                image.sha256,
                image.data,
            )
            for image in call.images
        )
        task = asyncio.current_task()
        assert task is not None
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
            self._active[task] = asyncio.get_running_loop()
        try:
            request = ClaudeStageRequest(
                "verification",
                f"claude-verify:{hashlib.sha256(call.request_id.encode()).hexdigest()}",
                call.prompt_revision,
                call.system_text,
                call.user_text,
                call.response_schema,
                images,
            )
            completed = await self._client.complete(request, dict)
            response = OwnedRawResponse(
                owner_run_id=call.request_id,
                stage="verify",
                content=completed.content,
                sha256=completed.sha256,
                utf8_bytes=len(completed.content.encode()),
                response_id=None,
                model=self._client.settings.model_id,
                finish_reason="end_turn",
            )
            with self._lock:
                if self._closed:
                    raise ValueError("Claude visual transport is closed")
                self._evidence.register(
                    VisualRawEvidence(
                        call.request_id, call.prompt_sha256, call.image_manifest_sha256, response
                    )
                )
            return completed.content
        finally:
            with self._lock:
                self._active.pop(task, None)

    def complete_inline(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        if not self._allow_cloud:
            raise ValueError("Request policy forbids cloud verification")
        # Inline identity judgments with ordinary owned bytes share verification
        # accounting. Guarded automatic-reference objects refuse on .data access.
        attachments = tuple(
            ClaudeImage(
                image.label,
                image.image_id,
                image.media_type,
                image.width,
                image.height,
                image.sha256,
                image.data,
            )
            for image in images
        )
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
        identity = hashlib.sha256((owner_run_id + system_text + user_text).encode()).hexdigest()
        request = ClaudeStageRequest(
            "verification",
            f"claude-identity:{identity}",
            "V06",
            system_text,
            user_text,
            response_schema,
            attachments,
        )

        async def run_inline() -> Any:
            task = asyncio.current_task()
            assert task is not None
            with self._lock:
                if self._closed:
                    raise ValueError("Claude visual transport is closed")
                self._active[task] = asyncio.get_running_loop()
            try:
                if deadline_monotonic is None:
                    return await self._client.complete(request, dict)
                remaining = deadline_monotonic - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Claude identity deadline expired")
                return await asyncio.wait_for(
                    self._client.complete(request, dict), timeout=remaining
                )
            finally:
                with self._lock:
                    self._active.pop(task, None)

        completed = asyncio.run(run_inline())
        with self._lock:
            if self._closed:
                raise ValueError("Claude visual transport is closed")
        return completed.content, completed.sha256

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for task, loop in self._active.items():
                loop.call_soon_threadsafe(task.cancel)
