"""HTTP contract discovery endpoints for the unconfigured Sprint 1 foundation."""

from __future__ import annotations

import hashlib

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict
from starlette.responses import JSONResponse

from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    RegistryId,
    Sha256Digest,
)
from image_correction.service_contracts import ServiceInfo, ServiceStatus, unconfigured_service_info

_PUBLIC_LOCATION_NAMES = frozenset(
    {"body", "path", "query"}
    | set(CorrectionRequest.model_fields)
    | set(CorrectionRequestV06.model_fields)
    | set(ServiceInfo.model_fields)
)


def _redact_error_location(location: object) -> tuple[str, ...]:
    if not isinstance(location, (list, tuple)):
        return ("<field>",)
    return tuple(
        item
        if isinstance(item, str) and item in _PUBLIC_LOCATION_NAMES
        else "<index>"
        if isinstance(item, int)
        else "<field>"
        for item in location
    )


class CorrectionRequestReceipt(BaseModel):
    """Redacted validation receipt that never echoes prompt or policy contents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: RegistryId
    schema_version: str
    source_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_present: bool


def create_app(*, service_info: ServiceInfo | None = None) -> FastAPI:
    """Build an app without starting a worker, loading a model, or making a network call."""

    info = service_info or unconfigured_service_info()
    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Image Correction Service Contracts",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(RequestValidationError)
    async def redact_validation_error(
        _request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        """Return useful locations and messages without echoing untrusted payload values."""

        details = [
            {
                "type": item.get("type", "validation_error"),
                "loc": _redact_error_location(item.get("loc", ())),
                "msg": item.get("msg", "Request validation failed."),
            }
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": details})

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        """Report only that this HTTP process can answer a liveness request."""

        return {"status": "live"}

    @app.get("/health/ready")
    def readiness() -> JSONResponse:
        """Report configured readiness without implying any unconfigured model exists."""

        status_code = 200 if info.status is ServiceStatus.READY else 503
        return JSONResponse(status_code=status_code, content={"status": info.status.value})

    @app.get("/v1/service-info", response_model=ServiceInfo)
    def get_service_info() -> ServiceInfo:
        """Return evidence-bearing discovery data with no paths or credentials."""

        return info

    @app.post("/v1/contracts/service-info/validate", response_model=ServiceInfo)
    def validate_service_info(candidate: ServiceInfo) -> ServiceInfo:
        """Validate a service-info payload; validation does not contact a model."""

        return candidate

    @app.post(
        "/v1/contracts/correction-request/validate",
        response_model=CorrectionRequestReceipt,
    )
    def validate_correction_request(candidate: CorrectionRequest) -> CorrectionRequestReceipt:
        """Validate wire schema 0.5 and return a prompt-redacted receipt."""

        return CorrectionRequestReceipt(
            request_id=candidate.request_id,
            schema_version=candidate.schema_version,
            source_sha256=candidate.source_sha256,
            original_prompt_sha256=hashlib.sha256(
                candidate.original_prompt.encode("utf-8")
            ).hexdigest(),
            enhanced_prompt_present=candidate.enhanced_prompt is not None,
        )

    @app.post(
        "/v1/contracts/correction-request-0.6/validate",
        response_model=CorrectionRequestReceipt,
    )
    def validate_correction_request_v06(
        candidate: CorrectionRequestV06,
    ) -> CorrectionRequestReceipt:
        """Validate additive wire schema 0.6 without changing schema 0.5 semantics."""

        return CorrectionRequestReceipt(
            request_id=candidate.request_id,
            schema_version=candidate.schema_version,
            source_sha256=candidate.source_sha256,
            original_prompt_sha256=candidate.prompt_evidence.original.sha256,
            enhanced_prompt_present=candidate.enhanced_prompt is not None,
        )

    return app


app = create_app()
