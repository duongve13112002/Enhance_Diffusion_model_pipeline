"""Asking the model-memory confirmers (T-E2f; decisions 347, 352, 514).

``model_memory_pass`` holds the pure rules; this module makes the calls. A confirmer is an
image-capable ``ReferenceVerifyCallable`` (the local stage client or the metered Claude choke
point under its own ledger role), so no parallel client exists. For every candidate and every
unreferenced keyword all confirmers are asked at once (one thread each); the first cell in which
any confirmer does not answer ``recognised`` ends the stage (spending nothing more), and every
failure, refusal, timeout or odd reply is a non-confirmation recorded as such. Nothing here raises
for a confirmer's fault and nothing is cached: each call is bound to the keyword and the exact
candidate bytes it was asked about.

Fail-closed invariant: the stage returns a ``confirmed`` record only when
``model_memory_pass.judge`` confirms every cell; a refused admission, an exceeded call cap, an
unusable image, a spent deadline or a cancellation return ``not_confirmed`` before the calls they
would have blocked.
"""

from __future__ import annotations

import contextvars
import hashlib
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from image_correction.call_limits import admits
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    ReferenceVerifyCallable,
)
from image_correction.image_headers import EncodedImageHeader, read_encoded_image_header
from image_correction.model_memory_pass import (
    FAILED,
    MODEL_UNVERIFIED,
    PROMPT_ID,
    REASON_CALL_CAP,
    REASON_CANCELLED,
    REASON_DEADLINE,
    REASON_IMAGE,
    REASON_INELIGIBLE,
    REASON_NOT_RECOGNISED,
    REASON_REFUSED,
    RESPONSE_SCHEMA,
    SYSTEM_TEXT,
    UNPARSEABLE,
    Confirmer,
    Item,
    Reading,
    build_record,
    parse_verdict,
    record_is_bound,
    user_text,
)
from image_correction.qwen_client import InlineImageAttachment


@dataclass(frozen=True, slots=True)
class ConfirmerHandle:
    """A composed confirmer: its profile identity, the call and (cloud only) the admission rule."""

    provider_id: str
    model_id: str
    ask: ReferenceVerifyCallable
    admission: Callable[..., str | None] | None
    timeout_seconds: int


@dataclass(frozen=True, slots=True)
class StageLimits:
    """The profile values of the stage (every one is a validated profile value)."""

    min_confirmers: int | None
    require_distinct_providers: bool
    max_calls_per_job: int | None
    stage_seconds: int
    max_image_pixels: int
    max_image_bytes: int


@dataclass(frozen=True, slots=True)
class CandidateImage:
    index: int
    data: bytes
    sha256: str


class ModelMemoryStage:
    """The confirmers of a profile with ``model_memory_pass.mode: on``."""

    def __init__(self, handles: Sequence[ConfirmerHandle], limits: StageLimits) -> None:
        self._handles = tuple(handles)
        self._limits = limits

    @property
    def confirmers(self) -> tuple[Confirmer, ...]:
        return tuple(Confirmer(item.provider_id, item.model_id) for item in self._handles)

    def is_bound(
        self,
        record: object,
        *,
        job_id: str,
        ledger_sha256: str,
        original_prompt_sha256: str,
        items: Sequence[Item],
        candidate_sha256s: Sequence[str],
    ) -> bool:
        """Whether a stored record may be replayed by a resumed job (see ``record_is_bound``)."""

        return record_is_bound(
            record,
            job_id=job_id,
            ledger_sha256=ledger_sha256,
            original_prompt_sha256=original_prompt_sha256,
            confirmers=self.confirmers,
            items=items,
            candidate_sha256s=candidate_sha256s,
            min_confirmers=self._limits.min_confirmers,
            require_distinct_providers=self._limits.require_distinct_providers,
        )

    def confirm(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        ledger_sha256: str,
        original_prompt_sha256: str,
        items: Sequence[Item],
        candidates: Sequence[CandidateImage],
        remaining: Callable[[], float],
        cancelled: Callable[[], bool],
    ) -> dict[str, Any]:
        """Ask every confirmer about every keyword on every candidate; return the waiver record."""

        confirmers = self.confirmers
        limits = self._limits
        shas = [item.sha256 for item in candidates]

        def record(readings: Sequence[Reading], calls: int, stopped: str | None) -> dict[str, Any]:
            return build_record(
                job_id=job_id,
                ledger_sha256=ledger_sha256,
                original_prompt_sha256=original_prompt_sha256,
                confirmers=confirmers,
                items=items,
                candidate_sha256s=shas,
                readings=readings,
                min_confirmers=limits.min_confirmers,
                require_distinct_providers=limits.require_distinct_providers,
                calls=calls,
                stopped=stopped,
            )

        planned = len(candidates) * len(items) * len(self._handles)
        if (
            not candidates
            or not items
            or len(self._handles) < 2
            or len({image.sha256 for image in candidates}) != len(candidates)
        ):
            return record((), 0, REASON_INELIGIBLE)
        if not admits(planned, limits.max_calls_per_job):
            return record((), 0, REASON_CALL_CAP)
        for handle in self._handles:
            if handle.admission is not None and (
                handle.admission(
                    allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
                )
                is not None
            ):
                return record((), 0, REASON_REFUSED)
        headers: dict[str, EncodedImageHeader] = {}
        for image in candidates:
            header = self._header(image)
            if header is None:
                return record((), 0, REASON_IMAGE)
            headers[image.sha256] = header

        stage_end = time.monotonic() + limits.stage_seconds
        readings: list[Reading] = []
        calls = 0
        with ThreadPoolExecutor(max_workers=len(self._handles)) as pool:
            for image in candidates:
                for item_index, item in enumerate(items):
                    if cancelled():
                        return record(readings, calls, REASON_CANCELLED)
                    budget = min(stage_end - time.monotonic(), remaining())
                    if budget <= 0:
                        return record(readings, calls, REASON_DEADLINE)
                    # Each task runs in its own copy of the caller's context: a cloud confirmer's
                    # admission (``admission``, answered above in this thread) is bound to the
                    # context and must reach the pool's worker threads.
                    futures = [
                        pool.submit(
                            contextvars.copy_context().run,
                            _ask_one,
                            handle,
                            _cell_attachment(image, headers[image.sha256], item_index),
                            image.sha256,
                            item,
                            job_id,
                            min(float(handle.timeout_seconds), budget),
                        )
                        for handle in self._handles
                    ]
                    calls += len(futures)
                    cell = [future.result() for future in futures]
                    readings.extend(cell)
                    if any(row.verdict != "recognised" for row in cell):
                        # The first dissent decides: asking further would only spend calls, and
                        # the unasked cells must not read as an incomplete plan.
                        return record(readings, calls, REASON_NOT_RECOGNISED)
        return record(readings, calls, None)

    def _header(self, image: CandidateImage) -> EncodedImageHeader | None:
        limits = self._limits
        if len(image.data) > limits.max_image_bytes or (
            hashlib.sha256(image.data).hexdigest() != image.sha256
        ):
            return None
        try:
            return read_encoded_image_header(image.data, max_image_pixels=limits.max_image_pixels)
        except ValueError:
            return None


def _cell_attachment(
    image: CandidateImage, header: EncodedImageHeader, item_index: int
) -> InlineImageAttachment:
    """The candidate as one cell's attachment.

    The wire id names the candidate and the keyword position, so two cells never share a call
    id (a Claude call id digests the texts and the image ids) while a resumed job rebuilds the
    same ids: two identical keyword texts are still two separately bound calls.
    """

    return InlineImageAttachment(
        "candidate",
        f"candidate-{image.index}-item-{item_index}",
        image.sha256,
        header.media_type,
        header.width,
        header.height,
        image.data,
    )


def _ask_one(
    handle: ConfirmerHandle,
    attachment: InlineImageAttachment,
    candidate_sha256: str,
    item: Item,
    job_id: str,
    seconds: float,
) -> Reading:
    """One call; any fault is a non-confirmation reading, never an exception."""

    def reading(
        verdict: str,
        response_sha256: str | None = None,
        call_id: str | None = None,
        served: str | None = None,
    ) -> Reading:
        return Reading(
            candidate_sha256,
            item.requirement_id,
            handle.provider_id,
            handle.model_id,
            verdict,
            response_sha256,
            call_id,
            served,
        )

    try:
        reply = handle.ask(
            system_text=SYSTEM_TEXT,
            user_text=user_text(item.text),
            images=(attachment,),
            owner_run_id=job_id,
            response_schema=RESPONSE_SCHEMA,
            timeout_seconds=seconds,
        )
    except ReferenceVerifierError as error:
        received = error.reply_sha256s[-1:]
        return reading(FAILED, received[0] if received else None, error.call_id)
    except Exception:
        return reading(FAILED)
    content = getattr(reply, "content", None)
    digest = getattr(reply, "sha256", None)
    served = getattr(reply, "model", None)
    call_id = getattr(reply, "call_id", None)
    if (
        type(content) is not str
        or type(digest) is not str
        or hashlib.sha256(content.encode("utf-8")).hexdigest() != digest
    ):
        return reading(UNPARSEABLE, None, call_id if type(call_id) is str else None)
    served_model = served if type(served) is str else None
    if served_model != handle.model_id:
        return reading(
            MODEL_UNVERIFIED, digest, call_id if type(call_id) is str else None, served_model
        )
    return reading(
        parse_verdict(content), digest, call_id if type(call_id) is str else None, served_model
    )


__all__ = [
    "PROMPT_ID",
    "CandidateImage",
    "ConfirmerHandle",
    "ModelMemoryStage",
    "StageLimits",
]
