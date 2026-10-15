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
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Request
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, ValidationError
from starlette.responses import Response

from image_correction.correction_jobs_api import (
    CorrectionAuthenticationError,
    CorrectionJobsApiLimits,
)
from image_correction.generation_jobs import CANDIDATE_INDEX_DIGITS, GenerationJob
from image_correction.generation_pipeline import (
    REQUEST_CONTRACT,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    RequestImage,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

_LOGGER = logging.getLogger(__name__)
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_JOB_ID_PATH = re.compile(r"^gen-[0-9a-f]{24}$")
_IMAGE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
ROUTE_PREFIX = "/v1/generation/jobs"
SERVICE_INFO_PATH = "/v1/generation/service-info"


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True, strict=True)


class GenerationRequestImage(_ApiModel):
    """A request image declared by the SHA-256 of its exact bytes, never by a path."""

    sha256: StrictStr
    media_type: StrictStr


class GenerationUserReference(GenerationRequestImage):
    label: StrictStr | None = None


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
    input_image: GenerationRequestImage | None = None
    # Ordered: the position of a reference is part of the request (and of its digest).
    user_references: list[GenerationUserReference] | None = None

    def submission(self) -> GenerationSubmission:
        image = self.input_image
        references = self.user_references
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
            input_image=None if image is None else RequestImage(image.sha256, image.media_type),
            user_references=(
                None
                if references is None
                else tuple(
                    RequestImage(item.sha256, item.media_type, item.label) for item in references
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
    deadline_at: datetime
    terminal_at: datetime | None
    record: dict[str, Any]


def _receipt(job: GenerationJob) -> GenerationJobReceipt:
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
        record=dict(job.record),
    )


class _OwnedOperations:
    """Run mutations as owned tasks: a request timeout abandons the wait, never the work."""

    def __init__(self, shutdown_timeout_seconds: float) -> None:
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._tasks: set[asyncio.Task[Any]] = set()

    async def run[T](self, awaitable: Awaitable[T], *, timeout_seconds: float) -> T:
        task: asyncio.Task[T] = asyncio.ensure_future(awaitable)
        self._tasks.add(task)
        task.add_done_callback(self._done)
        done, _ = await asyncio.wait((task,), timeout=timeout_seconds)
        if not done:
            raise TimeoutError
        return task.result()

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            task.exception()

    async def close(self) -> None:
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

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
    if content_type != "application/json":
        raise _body_error("generation_content_type_invalid", 415)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise _body_error("generation_request_too_large", 413)
        body.extend(chunk)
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
            bytes(body),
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


def _json_response(
    content: dict[str, Any], status: int, limits: CorrectionJobsApiLimits
) -> Response:
    encoded = json.dumps(content, separators=(",", ":"), default=str).encode()
    if len(encoded) > limits.max_response_bytes:
        return _error(500, "generation_response_too_large", limits)
    return Response(status_code=status, content=encoded, media_type="application/json")


def _receipt_response(job: GenerationJob, status: int, limits: CorrectionJobsApiLimits) -> Response:
    """The job receipt; a record too large for the response limit is replaced by a marker so
    the state, reason and deadlines of a job stay readable (never a permanent 500)."""

    content = _receipt(job).model_dump(mode="json")
    if len(json.dumps(content, separators=(",", ":"), default=str).encode()) > (
        limits.max_response_bytes
    ):
        content["record"] = {"record_omitted": "response_limit"}
    return _json_response(content, status, limits)


def _error(status: int, code: str, limits: CorrectionJobsApiLimits, detail: str = "") -> Response:
    body = {"error": code, "detail": detail} if detail else {"error": code}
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
            return _error(error.status, error.code, limits, error.detail)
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
        created_flag: list[bool] = []

        async def action(actor_id: str) -> GenerationJob:
            body = await _json_body(
                request, GenerationJobRequest, body_limit, contract=REQUEST_CONTRACT
            )
            job, created = await operations.run(
                service.submit(
                    actor_id=actor_id,
                    idempotency_key=key,
                    submission=body.submission(),
                ),
                timeout_seconds=timeout,
            )
            created_flag.append(created)
            return job

        return await handled(
            request,
            action,
            success=lambda job: _receipt_response(job, 202 if created_flag[0] else 200, limits),
        )

    @router.get(ROUTE_PREFIX + "/{job_id}")
    async def status(job_id: str, request: Request) -> Response:
        return await handled(
            request,
            lambda actor_id: service.get(actor_id, _checked_job_id(job_id)),
            success=lambda job: _receipt_response(job, 200, limits),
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
        def success(result: tuple[bytes, str]) -> Response:
            data, media_type = result
            if media_type not in _IMAGE_MEDIA_TYPES:
                return _error(500, "generation_deliverable_media_invalid", limits)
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
            lambda actor_id: service.deliverable_bytes(actor_id, _checked_job_id(job_id)),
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

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        async with inner(application):
            recovered = await service.start()
            if recovered:
                _LOGGER.warning("generation_jobs_recovered", extra={"count": len(recovered)})
            try:
                yield
            finally:
                try:
                    await operations.close()
                finally:
                    await service.aclose()

    app.router.lifespan_context = lifespan


__all__ = [
    "ROUTE_PREFIX",
    "SERVICE_INFO_PATH",
    "GenerationJobReceipt",
    "GenerationJobRequest",
    "GenerationSelectionRequest",
    "create_generation_jobs_router",
    "mount_generation_routes",
]
