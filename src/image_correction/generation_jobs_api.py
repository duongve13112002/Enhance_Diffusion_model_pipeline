"""HTTP routes of the generation pipeline, mounted on the correction service listener.

The routes carry no model logic: they authenticate, bound and parse the request, call
:class:`GenerationPipelineService` and map its refusals to fixed error codes. The request
body is closed (``extra="forbid"``), so selection mode, deadlines and correction can never be
set by a caller; they are profile settings. A submit runs as an owned task that a request
timeout never cancels, so a created job always gets its runner.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Callable, Coroutine, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Request
from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)
from starlette.responses import Response
from starlette.types import Scope

from image_correction.contracts import explicit_restore_choice
from image_correction.correction_api import (
    CorrectionApiLimits,
    MultipartLimitError,
    _read_multipart,
)
from image_correction.correction_jobs_api import (
    CorrectionAuthenticationError,
    CorrectionJobsApiLimits,
)
from image_correction.generation_jobs import CANDIDATE_INDEX_DIGITS, GenerationJob
from image_correction.generation_pipeline import (
    REQUEST_CONTRACT,
    GenerationDeliverableImage,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    PromptTexts,
    RequestImage,
    RequestMask,
    ResolvedSubmission,
    deliverable_record,
)
from image_correction.image_headers import (
    ImageFrameError,
    ImagePixelBoundError,
    read_encoded_image_header,
    require_single_frame_image,
)
from image_correction.job_queue import UploadLane, UploadTurn, queue_document
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.service_drain import DrainParticipant

_LOGGER = logging.getLogger(__name__)
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_JOB_ID_PATH = re.compile(r"^gen-[0-9a-f]{24}$")
# Multipart submit part names (protocol-bound): the request JSON and the declared images by
# position; a reference index is canonical decimal (no sign, no leading zero). The listener's
# ``max_parts`` bounds how many are read.
_REQUEST_PART_NAMES = re.compile(r"metadata|input_image|user_reference-(?:0|[1-9][0-9]{0,8})|mask")
_IMAGE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
ROUTE_PREFIX = "/v1/generation/jobs"
SERVICE_INFO_PATH = "/v1/generation/service-info"
# Protocol-bound: the schema id of the read-only details document (decision 567).
DETAILS_SCHEMA = "generation-job-details/2"


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True, strict=True)


class GenerationRequestImage(_ApiModel):
    """A request image declared by the SHA-256 of its exact bytes, never by a path."""

    sha256: StrictStr
    media_type: StrictStr


class GenerationUserReference(GenerationRequestImage):
    label: StrictStr | None = None
    allow_cloud_comparison: StrictBool = False


class GenerationEditScope(_ApiModel):
    """The user's own scope of an ``input_image`` edit (decision 1052)."""

    kind: Literal["whole_image"]


class GenerationJobRequest(_ApiModel):
    """The only caller-controlled fields (strict types; an unknown field is refused).

    ``schema_version`` names the contract and is checked before any other field. The
    optional geometry, text-check and image fields are admitted only when the service
    consumes them (service-info ``unsupported_fields``); values are checked by the pipeline.
    """

    schema_version: Literal["generation-jobs/2"]
    prompt: StrictStr
    enhanced_prompt: StrictStr | None = None
    n: StrictInt | None = None
    generator_id: StrictStr | None = None
    seed: StrictInt | None = None
    # None takes the profile default (decision 296d).
    allow_cloud: StrictBool | None = None
    aspect_ratio: StrictStr | None = None
    size: StrictStr | None = None
    text_check: Literal["lenient", "strict", "off"] | None = None
    # Verbatim prompt excerpts the final image must show (decision 524); checked by the pipeline.
    expected_text: list[StrictStr] | None = None
    input_image: GenerationRequestImage | None = None
    # Ordered: the position of a reference is part of the request (and of its digest).
    user_references: list[GenerationUserReference] | None = None
    edit_scope: GenerationEditScope | None = None
    user_mask: GenerationRequestImage | None = None
    # Decision 1211: the user's own restore choice for an ``input_image`` edit; omitted follows
    # the correction route's profile.
    keep_unchanged: StrictBool | None = None

    @field_validator("keep_unchanged", mode="before")
    @classmethod
    def require_explicit_restore_boolean(cls, value: object) -> object:
        return explicit_restore_choice(value)

    def submission(self) -> GenerationSubmission:
        image = self.input_image
        references = self.user_references
        mask = self.user_mask
        return GenerationSubmission(
            prompt=self.prompt,
            enhanced_prompt=self.enhanced_prompt,
            n=self.n,
            generator_id=self.generator_id,
            seed=self.seed,
            allow_cloud=self.allow_cloud,
            aspect_ratio=self.aspect_ratio,
            size=self.size,
            text_check=self.text_check,
            expected_text=None if self.expected_text is None else tuple(self.expected_text),
            edit_scope=None if self.edit_scope is None else self.edit_scope.kind,
            keep_unchanged=self.keep_unchanged,
            input_image=None if image is None else RequestImage(image.sha256, image.media_type),
            user_mask=None if mask is None else RequestMask(mask.sha256, mask.media_type),
            user_references=(
                None
                if references is None
                else tuple(
                    RequestImage(
                        item.sha256, item.media_type, item.label, item.allow_cloud_comparison
                    )
                    for item in references
                )
            ),
        )


class GenerationSelectionRequest(_ApiModel):
    candidate_index: StrictInt


class GenerationJobReceipt(_ApiModel):
    job_id: str
    state: str
    reason_code: str | None
    version: int
    # The digests that bind the job to its request and to the server's runtime profile; a
    # client records them as the server-reported identity (the actor id is never echoed).
    request_sha256: str
    config_sha256: str
    cancel_requested: bool
    created_at: datetime
    updated_at: datetime
    # Null while the job waits: its working time starts when it leaves the queue.
    deadline_at: datetime | None
    terminal_at: datetime | None
    # ``job-queue/1``; null for a job that never went through the queue.
    queue: dict[str, Any] | None
    record: dict[str, Any]


def _receipt(job: GenerationJob) -> GenerationJobReceipt:
    record = dict(job.record)
    if "deliverable" in record:
        # Only a record written for the state the job is in now (a wait's view is not one).
        record["deliverable"] = deliverable_record(job)
    return GenerationJobReceipt(
        job_id=job.job_id,
        state=job.state.value,
        reason_code=job.reason_code,
        version=job.version,
        request_sha256=job.request_sha256,
        config_sha256=job.config_sha256,
        cancel_requested=job.cancel_requested,
        created_at=job.created_at,
        updated_at=job.updated_at,
        deadline_at=job.deadline_at,
        terminal_at=job.terminal_at,
        queue=None if job.queue is None else queue_document(job.queue, datetime.now(UTC)),
        record=record,
    )


class _OwnedOperations:
    """Run mutations as owned tasks: a request timeout abandons the wait, never the work.

    Work that holds an upload's bytes carries that upload's ``turn`` until it has ended.
    """

    def __init__(self, shutdown_timeout_seconds: float) -> None:
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closing = False

    async def run[T](
        self,
        awaitable: Coroutine[Any, Any, T],
        *,
        timeout_seconds: float,
        turn: UploadTurn | None = None,
    ) -> T:
        if self._closing:
            awaitable.close()
            raise GenerationPipelineError("service_closing", 503)
        task = asyncio.create_task(awaitable)
        self._tasks.add(task)
        task.add_done_callback(self._done)
        if turn is not None:
            turn.carry(task)
        done, _ = await asyncio.wait((task,), timeout=timeout_seconds)
        if not done:
            raise TimeoutError
        return task.result()

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            task.exception()

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._tasks)

    async def close(self) -> None:
        self._closing = True
        pending = tuple(self._tasks)
        if not pending:
            return
        _, still = await asyncio.wait(pending, timeout=self._shutdown_timeout_seconds)
        for task in still:
            task.cancel()
        if still:
            await asyncio.gather(*still, return_exceptions=True)


def _body_error(
    code: str = "generation_request_invalid", status: int = 422
) -> GenerationPipelineError:
    return GenerationPipelineError(code, status)


async def _json_body[T: BaseModel](
    request: Request, model: type[T], limit: int, *, contract: str | None = None
) -> T:
    """The bounded, strictly parsed body; with ``contract``, an object body whose
    ``schema_version`` is missing or names another contract is refused by name first."""

    if _content_type(request) != "application/json":
        raise _body_error("generation_content_type_invalid", 415)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise _body_error("generation_request_too_large", 413)
        body.extend(chunk)
    return _parse_json(bytes(body), model, contract=contract)


def _content_type(request: Request) -> str:
    return request.headers.get("content-type", "").split(";", 1)[0].strip().casefold()


def _parse_json[T: BaseModel](body: bytes, model: type[T], *, contract: str | None) -> T:
    if not body:
        raise _body_error()

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = item
        return value

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON value")

    try:
        payload = loads_bounded(
            body,
            parse_constant=reject_constant,
            object_pairs_hook=unique,
            max_depth=MAX_REQUEST_JSON_DEPTH,
        )
    except (ValueError, UnicodeError):
        raise _body_error() from None
    if contract is not None and isinstance(payload, dict):
        version = payload.get("schema_version")
        if type(version) is not str or version != contract:
            raise _body_error("generation_contract_unsupported", 400)
    try:
        return model.model_validate(payload)
    except ValidationError:
        raise _body_error() from None


async def _multipart_body(
    request: Request, limits: CorrectionApiLimits
) -> tuple[GenerationJobRequest, dict[str, bytes], dict[str, str]]:
    """The request JSON (part ``metadata``) and the image parts of a multipart submit, read
    under the listener's multipart bounds; image parts are checked against the request by
    :func:`request_image_parts`."""

    try:
        metadata, parts, media = await _read_multipart(
            request, limits, part_names=_REQUEST_PART_NAMES
        )
    except MultipartLimitError:
        raise _body_error("generation_request_too_large", 413) from None
    except ValueError:
        raise _body_error("generation_multipart_invalid") from None
    if media.get("metadata") != "application/json":
        raise _body_error("generation_multipart_invalid")
    body = _parse_json(metadata, GenerationJobRequest, contract=REQUEST_CONTRACT)
    return body, parts, media


def request_image_part_names(resolved: ResolvedSubmission) -> tuple[str, ...]:
    """The part name of each declared upload, in ``request_parts()`` order."""

    head = () if resolved.input_image is None else ("input_image",)
    count = len(resolved.user_references or ())
    tail = () if resolved.requested.user_mask is None else ("mask",)
    return head + tuple(f"user_reference-{index}" for index in range(count)) + tail


def request_image_parts(
    resolved: ResolvedSubmission,
    parts: Mapping[str, bytes],
    media: Mapping[str, str],
    *,
    max_image_pixels: int,
) -> tuple[bytes, ...]:
    """The image parts in declaration order, each exactly the declared set of parts, of its
    declared media type (part header and encoded bytes), within the pixel bound and a single
    still frame. Header reads only, never ``load()``; the bytes are returned unchanged (no
    re-encoding, so EXIF, alpha and colour mode reach the consumer as sent), and the service
    binds each to its declared digest."""

    names = request_image_part_names(resolved)
    if set(parts) != set(names):
        raise GenerationPipelineError("request_image_parts_mismatch")
    images: list[bytes] = []
    for name, image in zip(names, resolved.request_parts(), strict=True):
        data = parts[name]
        if media.get(name) != image.media_type:
            raise GenerationPipelineError("request_image_media_type_mismatch")
        try:
            header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
        except ImagePixelBoundError:
            raise GenerationPipelineError("request_image_too_large", 413) from None
        except ValueError:
            # A multi-frame JPEG (Pillow format ``MPO``) has no media type here; within the
            # pixel bound, name it as the frame refusal it is before calling it invalid.
            _require_single_frame(data)
            raise GenerationPipelineError("request_image_invalid", 422) from None
        if header.media_type != image.media_type:
            raise GenerationPipelineError("request_image_media_type_mismatch")
        _require_single_frame(data)
        images.append(data)
    return tuple(images)


def _require_single_frame(data: bytes) -> None:
    try:
        require_single_frame_image(data)
    except ImageFrameError:
        raise GenerationPipelineError("request_image_not_single_frame", 422) from None
    except ValueError:
        raise GenerationPipelineError("request_image_invalid", 422) from None


def _json_response(
    content: dict[str, Any], status: int, limits: CorrectionJobsApiLimits
) -> Response:
    encoded = _encode_document(content)
    if len(encoded) > limits.max_response_bytes:
        return _error(500, "generation_response_too_large", limits)
    return Response(status_code=status, content=encoded, media_type="application/json")


def _encode_document(content: dict[str, Any]) -> bytes:
    return json.dumps(content, separators=(",", ":"), default=str).encode()


def _receipt_response(job: GenerationJob, status: int, limits: CorrectionJobsApiLimits) -> Response:
    """The job receipt; a record too large for the response limit is replaced by a marker so
    the state, reason and deadlines of a job stay readable (never a permanent 500)."""

    content = _receipt(job).model_dump(mode="json")
    if len(_encode_document(content)) > limits.max_response_bytes:
        record = content.get("record")
        if isinstance(record, dict) and "requirement_verdicts" in record:
            # The optional rows do not displace the rest of a readable receipt.
            content["record"] = {
                key: value for key, value in record.items() if key != "requirement_verdicts"
            }
        if len(_encode_document(content)) > limits.max_response_bytes:
            content["record"] = {"record_omitted": "response_limit"}
    return _json_response(content, status, limits)


def _details_response(
    job: GenerationJob, texts: PromptTexts | None, limits: CorrectionJobsApiLimits
) -> Response:
    """The read-only details of one job: its state and the held rewritten prompt text, or
    ``available: false`` once the service no longer holds it (never an empty or invented text).
    The text is sent ``no-store`` and appears nowhere else."""

    rewritten: dict[str, Any] = (
        {"available": False}
        if texts is None
        else {
            "available": True,
            "generator_prompt": texts.generator_prompt,
            "enhanced_prompt": texts.enhanced_prompt,
        }
    )
    document: dict[str, Any] = {
        "schema": DETAILS_SCHEMA,
        "job_id": job.job_id,
        "state": job.state.value,
        "rewritten_prompt": rewritten,
        "requirements": {"available": False},
    }
    if texts is not None:
        document["requirements"] = {
            "available": True,
            "items": [
                {"id": identifier, "kind": kind, "text": text, "folded_carrier": folded}
                for identifier, kind, text, folded in texts.requirements
            ],
        }
        if len(_encode_document(document)) > limits.max_response_bytes:
            document["requirements"] = {"available": False, "omitted": "response_limit"}
            if len(_encode_document(document)) > limits.max_response_bytes:
                document["requirements"] = {"available": False}
    response = _json_response(document, 200, limits)
    response.headers["Cache-Control"] = "no-store"
    return response


def _error(
    status: int,
    code: str,
    limits: CorrectionJobsApiLimits,
    detail: str = "",
    fields: Mapping[str, str | int | None] | None = None,
) -> Response:
    body: dict[str, str | int | None] = {"error": code}
    if detail:
        body["detail"] = detail
    body.update(fields or {})
    encoded = json.dumps(body, separators=(",", ":")).encode()
    return Response(status_code=status, content=encoded, media_type="application/json")


def _authorize(authorizer: Callable[[Request], str], request: Request) -> str:
    try:
        actor_id = authorizer(request)
    except CorrectionAuthenticationError:
        raise
    except Exception as error:
        raise CorrectionAuthenticationError(401, "generation_authentication_required") from error
    if not isinstance(actor_id, str) or not actor_id:
        raise CorrectionAuthenticationError(401, "generation_authentication_required")
    return actor_id


async def _resolved[T](value: T) -> T:
    return value


def _checked_job_id(job_id: str) -> str:
    if _JOB_ID_PATH.fullmatch(job_id) is None:
        raise GenerationPipelineError("generation_job_not_found", 404)
    return job_id


def create_generation_jobs_router(
    *,
    service: GenerationPipelineService,
    limits: CorrectionJobsApiLimits,
    authorize_request: Callable[[Request], str],
    identity: Mapping[str, Any],
) -> tuple[APIRouter, _OwnedOperations]:
    """The routes plus the owned-operation registry the host closes at shutdown."""

    router = APIRouter()
    operations = _OwnedOperations(limits.shutdown_timeout_seconds)
    timeout = limits.request_timeout_seconds
    body_limit = limits.multipart.max_metadata_bytes
    # Bodies held in memory at once. Status and cancel routes never pass through this lane.
    uploads = UploadLane(service.max_concurrent_uploads)

    async def handled(
        request: Request, action: Callable[[str], Any], *, success: Callable[[Any], Response]
    ) -> Response:
        try:
            async with asyncio.timeout(timeout):
                actor_id = _authorize(authorize_request, request)
                return success(await action(actor_id))
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except GenerationPipelineError as error:
            return _error(error.status, error.code, limits, error.detail, error.fields)
        except TimeoutError:
            return _error(408, "generation_request_timeout", limits)
        except Exception as error:
            # The exception text may carry prompt content; log only the type.
            _LOGGER.error("generation_route_failed", extra={"error_type": type(error).__name__})
            return _error(500, "generation_internal_error", limits)

    @router.get(SERVICE_INFO_PATH)
    async def service_info(request: Request) -> Response:
        return await handled(
            request,
            lambda _actor_id: _resolved(dict(identity)),
            success=lambda document: _json_response(document, 200, limits),
        )

    @router.post(ROUTE_PREFIX)
    async def submit(request: Request) -> Response:
        key = request.headers.get("idempotency-key", "")
        if _IDEMPOTENCY_KEY.fullmatch(key) is None:
            return _error(400, "idempotency_key_invalid", limits)
        try:
            # Before the lane, so an unauthenticated caller never takes a turn in it.
            _authorize(authorize_request, request)
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        created_flag: list[bool] = []

        async def action(actor_id: str, turn: UploadTurn) -> GenerationJob:
            images: tuple[bytes, ...] = ()
            if _content_type(request) == "multipart/form-data":
                body, parts, media = await _multipart_body(request, limits.multipart)
                submission = body.submission()
                # Field and capability refusals come before any image header is read.
                resolved = service.validate_submission(submission)
                images = await operations.run(
                    run_non_abandonable_thread(
                        request_image_parts,
                        resolved,
                        parts,
                        media,
                        max_image_pixels=limits.multipart.max_image_pixels,
                    ),
                    timeout_seconds=timeout,
                    turn=turn,
                )
            else:
                body = await _json_body(
                    request, GenerationJobRequest, body_limit, contract=REQUEST_CONTRACT
                )
                submission = body.submission()
            job, created = await operations.run(
                service.submit(
                    actor_id=actor_id,
                    idempotency_key=key,
                    submission=submission,
                    images=images,
                    turn=turn,
                ),
                timeout_seconds=timeout,
                turn=turn,
            )
            created_flag.append(created)
            return job

        async with uploads.turn() as turn:
            # The request timeout starts inside: a turn that comes late is never a refusal.
            return await handled(
                request,
                lambda actor_id: action(actor_id, turn),
                success=lambda job: _receipt_response(job, 202 if created_flag[0] else 200, limits),
            )

    @router.get(ROUTE_PREFIX + "/{job_id}")
    async def status(job_id: str, request: Request) -> Response:
        return await handled(
            request,
            lambda actor_id: service.get(actor_id, _checked_job_id(job_id)),
            success=lambda job: _receipt_response(job, 200, limits),
        )

    @router.get(ROUTE_PREFIX + "/{job_id}/details")
    async def details(job_id: str, request: Request) -> Response:
        """R-267 (decision 567): the rewritten prompt text while the service still holds it."""

        return await handled(
            request,
            lambda actor_id: service.prompt_text_view(actor_id, _checked_job_id(job_id)),
            success=lambda view: _details_response(view[0], view[1], limits),
        )

    @router.post(ROUTE_PREFIX + "/{job_id}/cancel")
    async def cancel(job_id: str, request: Request) -> Response:
        return await handled(
            request,
            lambda actor_id: operations.run(
                service.cancel(actor_id, _checked_job_id(job_id)), timeout_seconds=timeout
            ),
            success=lambda job: _receipt_response(job, 200 if job.terminal else 202, limits),
        )

    @router.post(ROUTE_PREFIX + "/{job_id}/select")
    async def select(job_id: str, request: Request) -> Response:
        async def action(actor_id: str) -> GenerationJob:
            body = await _json_body(request, GenerationSelectionRequest, body_limit)
            return await operations.run(
                service.select(actor_id, _checked_job_id(job_id), body.candidate_index),
                timeout_seconds=timeout,
            )

        return await handled(
            request,
            action,
            success=lambda job: _receipt_response(job, 200, limits),
        )

    @router.get(ROUTE_PREFIX + "/{job_id}/candidates/{index}")
    async def candidate(job_id: str, index: str, request: Request) -> Response:
        if not index.isascii() or not index.isdigit() or len(index) > CANDIDATE_INDEX_DIGITS:
            return _error(400, "candidate_index_invalid", limits)

        def success(result: tuple[bytes, str]) -> Response:
            data, media_type = result
            if media_type not in _IMAGE_MEDIA_TYPES:
                return _error(500, "generation_candidate_media_invalid", limits)
            if len(data) > limits.multipart.max_image_bytes:
                return _error(500, "generation_response_too_large", limits)
            return Response(
                status_code=200,
                content=data,
                media_type=media_type,
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
            )

        return await handled(
            request,
            lambda actor_id: service.candidate_bytes(actor_id, _checked_job_id(job_id), int(index)),
            success=success,
        )

    @router.get(ROUTE_PREFIX + "/{job_id}/deliverable")
    async def deliverable(job_id: str, request: Request) -> Response:
        def success(image: GenerationDeliverableImage) -> Response:
            if image.media_type not in _IMAGE_MEDIA_TYPES:
                return _error(500, "generation_deliverable_media_invalid", limits)
            if len(image.data) > limits.multipart.max_image_bytes:
                return _error(500, "generation_response_too_large", limits)
            return Response(
                status_code=200,
                content=image.data,
                media_type=image.media_type,
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    # Built from the stored record: header and record cannot disagree.
                    **image.label.headers(image.sha256),
                },
            )

        return await handled(
            request,
            lambda actor_id: service.deliverable_image(actor_id, _checked_job_id(job_id)),
            success=success,
        )

    return router, operations


def mount_generation_routes(
    app: FastAPI,
    *,
    service: GenerationPipelineService,
    limits: CorrectionJobsApiLimits,
    authorize_request: Callable[[Request], str],
    identity: Mapping[str, Any],
) -> None:
    """Add the routes and chain the service lifecycle into the app lifespan.

    Startup first recovers jobs a previous process left open (PM-2) and purges expired
    bytes; shutdown drains owned operations, then cancels running jobs and closes the stages.
    """

    router, operations = create_generation_jobs_router(
        service=service, limits=limits, authorize_request=authorize_request, identity=identity
    )
    app.include_router(router)
    inner = app.router.lifespan_context
    close_task: asyncio.Task[None] | None = None

    async def close() -> None:
        service.stop_dispatch()
        try:
            await operations.close()
        finally:
            await service.aclose()

    async def close_once() -> None:
        nonlocal close_task
        if close_task is None:
            close_task = asyncio.create_task(close(), name="generation-listener-close")
        await wait_non_abandonable_task(close_task)

    def released() -> bool:
        return (
            close_task is not None
            and close_task.done()
            and not close_task.cancelled()
            and close_task.exception() is None
            and not operations.busy
            and service.released
        )

    drain = getattr(app.state, "correction_drain", None)
    if drain is not None:
        drain.attach_participant(
            DrainParticipant(
                busy=lambda: operations.busy or service.has_owned_work,
                close=close_once,
                released=released,
                stops_work=_stops_work,
            )
        )
        # Waiting jobs stay on disk for the next start; a drain only finishes started ones.
        service.bind_dispatch_drain(drain)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        async with inner(application):
            try:
                recovered = await service.start()
            except BaseException:
                # A refused or failed startup stops what it started and releases the
                # store's instance lock now, not at garbage collection (review S4 F8).
                await close_once()
                raise
            if recovered:
                _LOGGER.warning("generation_jobs_recovered", extra={"count": len(recovered)})
            try:
                yield
            finally:
                await close_once()

    app.router.lifespan_context = lifespan


def _stops_work(scope: Scope) -> bool:
    path = scope.get("path")
    if scope.get("method") != "POST" or not isinstance(path, str):
        return False
    prefix, suffix = ROUTE_PREFIX + "/", "/cancel"
    return (
        path.startswith(prefix)
        and path.endswith(suffix)
        and _JOB_ID_PATH.fullmatch(path[len(prefix) : -len(suffix)]) is not None
    )


__all__ = [
    "ROUTE_PREFIX",
    "SERVICE_INFO_PATH",
    "GenerationJobReceipt",
    "GenerationJobRequest",
    "GenerationSelectionRequest",
    "create_generation_jobs_router",
    "mount_generation_routes",
]
