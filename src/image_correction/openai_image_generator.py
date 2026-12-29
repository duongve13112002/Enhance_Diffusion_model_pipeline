"""The hosted OpenAI Images service as a generator of the normal generation pipeline.

A job of ``n`` candidates makes ``n`` paid calls, one after another, because each call continues
the count of its registered job. The provider takes no seed: a candidate keeps only its slot.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Final

from .image_generation import parse_size
from .openai_image_backend import (
    ImageCandidate,
    ImageCode,
    ImageRequest,
    OpenAIImageBackend,
    OpenAIImageError,
)
from .openai_image_settings import OpenAIImageSettings
from .openai_vlm_settings import SDK_VERSION
from .reference_dispatch import observe_generation_dispatch
from .resources import run_non_abandonable_thread

# Protocol-bound: identities and record codes of this provider's images.
OPENAI_IMAGE_PROVIDER_ID: Final = "openai"
OPENAI_IMAGE_RUNTIME_REVISION: Final = f"openai-images-sdk-{SDK_VERSION}"
CODE_PREFIX: Final = "openai_image_"


def failure_code(code: ImageCode) -> str:
    return CODE_PREFIX + code.value


def hosted_revision(settings: OpenAIImageSettings) -> str:
    """The provider pins no snapshot, so the revision only says which hosted model was asked."""
    return f"hosted:{settings.model_id}"


def openai_image_identity(settings: OpenAIImageSettings) -> dict[str, str]:
    """The delivery identity of the configured service. It opens no ledger and reads no key."""
    return {
        "provider_id": OPENAI_IMAGE_PROVIDER_ID,
        "model": settings.model_id,
        "model_revision": hosted_revision(settings),
        "runtime_revision": OPENAI_IMAGE_RUNTIME_REVISION,
    }


@dataclass(slots=True)
class OpenAIImageProgress:
    """What a request has paid for so far. It stays readable after a cancellation."""

    completed: list[ImageCandidate] = field(default_factory=list)
    # Ledger rows and requests handed to the transport. A retry adds to both without a new
    # candidate slot, and a refusal before the send adds to neither.
    debits: int = 0
    dispatches: int = 0

    def record_debits(self, debits: int) -> None:
        self.debits = debits

    def record_dispatch(self) -> None:
        self.dispatches += 1
        observe_generation_dispatch(())

    @property
    def images(self) -> tuple[bytes, ...]:
        return tuple(candidate.data for candidate in self.completed)

    def evidence(self) -> list[dict[str, Any]]:
        """Digests, identities and counts only: no prompt, picture or provider text."""
        return [asdict(candidate.evidence) for candidate in self.completed]


class OpenAIImageGenerator:
    """Runs generation jobs on the one shared service of the profile."""

    def __init__(self, backend: OpenAIImageBackend) -> None:
        self._backend = backend
        self.identity: Mapping[str, str] = openai_image_identity(backend.settings)

    async def remaining_calls(self) -> int:
        """Advisory only. The debit before each send stays the authority."""
        return await self._backend.remaining()

    async def generate(
        self,
        prompt: str,
        *,
        original_prompt: str,
        n: int,
        size: str,
        progress: OpenAIImageProgress,
        deadline: float | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Fill ``progress`` with ``n`` candidates, or raise ``OpenAIImageError`` at the first
        failure. Finished candidates stay in ``progress``.

        ``cancelled`` may read the job store. It is asked off the event loop, before each
        candidate and again before every debit."""
        grant = self._backend.registered("generation", original_prompt)
        if grant is None:
            raise OpenAIImageError(ImageCode.FORBIDDEN)
        for _ in range(n):
            if cancelled is not None and await run_non_abandonable_thread(cancelled):
                raise OpenAIImageError(ImageCode.CANCELLED, debits=progress.debits)
            candidate = await self._backend.run(
                ImageRequest(
                    job_id=grant.job_id,
                    operation="generation",
                    prompt=prompt,
                    original_prompt=original_prompt,
                    size=parse_size(size),
                    prior_debits=progress.debits,
                    cancelled=cancelled,
                    on_debit=progress.record_debits,
                    on_dispatch=progress.record_dispatch,
                ),
                timeout=None if deadline is None else deadline - time.monotonic(),
            )
            progress.completed.append(candidate)


__all__ = [
    "CODE_PREFIX",
    "OPENAI_IMAGE_PROVIDER_ID",
    "OPENAI_IMAGE_RUNTIME_REVISION",
    "OpenAIImageGenerator",
    "OpenAIImageProgress",
    "failure_code",
    "hosted_revision",
    "openai_image_identity",
]
