"""The hosted OpenAI Images service as a generator of the normal generation pipeline.

A job of ``n`` candidates makes ``n`` paid calls. Their places are reserved together before the
first one is sent, and at most ``candidate_concurrency`` of them are on the wire at once. The
provider takes no seed: a candidate keeps only its slot.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Final
from uuid import uuid4

from .image_generation import parse_size
from .openai_image_backend import (
    ImageCandidate,
    ImageCode,
    ImageRequest,
    OpenAIImageBackend,
    OpenAIImageError,
    _as_stop,
)
from .openai_image_ledger import ImageReservation, LedgerError
from .openai_image_settings import ImageGrant, OpenAIImageSettings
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

    # Calls that were or may have been sent, and requests handed to the transport. A retry adds
    # to both without a new candidate slot, and a refusal before the send adds to neither.
    debits: int = 0
    dispatches: int = 0
    _slots: dict[int, ImageCandidate] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_debit(self) -> int:
        """Count one debit and return the total. The debit threads of several candidates call it."""
        with self._lock:
            self.debits += 1
            return self.debits

    def record_dispatch(self) -> None:
        self.dispatches += 1
        observe_generation_dispatch(())

    def record_candidate(self, slot: int, candidate: ImageCandidate) -> None:
        self._slots[slot] = candidate

    @property
    def slots(self) -> tuple[int, ...]:
        """The finished slots in order, whatever order they finished in."""
        return tuple(sorted(self._slots))

    @property
    def completed(self) -> list[ImageCandidate]:
        return [self._slots[slot] for slot in self.slots]

    @property
    def images(self) -> tuple[bytes, ...]:
        return tuple(candidate.data for candidate in self.completed)

    def evidence(self) -> list[dict[str, Any]]:
        """Digests, identities and counts only: no prompt, picture or provider text."""
        return [{"slot": slot} | self._slots[slot].evidence.as_record() for slot in self.slots]


class OpenAIImageGenerator:
    """Runs generation jobs on the one shared service of the profile."""

    def __init__(self, backend: OpenAIImageBackend) -> None:
        self._backend = backend
        self.identity: Mapping[str, str] = openai_image_identity(backend.settings)

    async def remaining_calls(self) -> int:
        """Advisory only. The reservation of the batch stays the authority."""
        return await self._backend.remaining()

    async def _reserve(
        self,
        call_ids: Sequence[str],
        grant: ImageGrant,
        *,
        owner: str,
        prior: int,
        deadline: float | None,
    ) -> tuple[ImageReservation, ...]:
        latest = time.monotonic() + self._backend.settings.deadline_seconds
        try:
            return await run_non_abandonable_thread(
                self._backend.ledger.reserve,
                call_ids,
                grant,
                owner=owner,
                prior=prior,
                deadline=latest if deadline is None else min(latest, deadline),
            )
        except LedgerError as error:
            raise OpenAIImageError(_as_stop(error).code) from None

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
        """Fill ``progress`` with ``n`` candidates, or raise the first failure.

        A batch that does not fit every cap is refused as a whole. After a failure no further
        request leaves, requests already on the wire still finish, and every finished candidate
        stays in ``progress``. A place that was never used for a send is returned at the end.

        ``cancelled`` may read the job store. It is asked off the event loop, before each
        candidate, before every debit and between that debit and its send."""
        grant = self._backend.registered("generation", original_prompt)
        if grant is None:
            raise OpenAIImageError(ImageCode.FORBIDDEN)
        ledger = self._backend.ledger
        # Made here, so that a caller cancelled during the reservation can still return it.
        call_ids = tuple(uuid4().hex for _ in range(n))
        owner = uuid4().hex
        stop = threading.Event()
        failure: Exception | None = None

        def halted() -> bool:
            return stop.is_set() or (cancelled is not None and cancelled())

        async def require_running() -> None:
            if await run_non_abandonable_thread(halted):
                raise OpenAIImageError(ImageCode.CANCELLED)

        async def candidate(slot: int, reservation: ImageReservation) -> None:
            debits = 0

            def count_debit(_: int) -> None:
                # The backend sees one candidate only. ``progress`` knows the whole job.
                nonlocal debits
                debits = progress.record_debit()

            await require_running()
            with ledger.spending(reservation):
                result = await self._backend.run(
                    ImageRequest(
                        job_id=grant.job_id,
                        operation="generation",
                        prompt=prompt,
                        original_prompt=original_prompt,
                        size=parse_size(size),
                        cancelled=halted,
                        stopped=stop.is_set,
                        on_debit=count_debit,
                        on_dispatch=progress.record_dispatch,
                    ),
                    timeout=None if deadline is None else deadline - time.monotonic(),
                )
            evidence = replace(result.evidence, debits=debits)
            progress.record_candidate(slot, replace(result, evidence=evidence))

        async def work() -> None:
            nonlocal failure
            for slot, reservation in waiting:
                if stop.is_set():
                    return
                try:
                    await candidate(slot, reservation)
                except Exception as error:
                    # A sibling stopped by this failure also ends here. Only the cause is kept.
                    if not stop.is_set():
                        failure = error
                        stop.set()
                    return
                except BaseException:
                    # A worker cancelled alone ends the job too: the task group would ignore it.
                    stop.set()
                    raise

        try:
            await require_running()
            reserved = await self._reserve(
                call_ids, grant, owner=owner, prior=progress.debits, deadline=deadline
            )
            waiting = iter(enumerate(reserved))
            async with asyncio.TaskGroup() as group:
                for _ in range(min(self._backend.settings.candidate_concurrency, n)):
                    group.create_task(work())
        except OpenAIImageError as error:
            failure = error
        finally:
            # A refused release keeps the places charged, which never overspends.
            with suppress(LedgerError):
                await run_non_abandonable_thread(ledger.release, call_ids, grant, owner=owner)
        if failure is None and len(progress.slots) != n:
            failure = OpenAIImageError(ImageCode.CANCELLED)
        if isinstance(failure, OpenAIImageError):
            failure.debits = progress.debits
        if failure is not None:
            raise failure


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
