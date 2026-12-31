"""HTTP client of the correction service's edit entry (R-267, decision 542).

:class:`HttpEditService` implements the slice of ``CorrectionEditService`` the R3-E2E driver
calls for an edit plan (submit, get, cancel, outputs), over the versioned HTTP routes of
``correction-serve`` only: ``POST /v1/correction/edit-jobs`` (the Images Edit entry, which types
the job ``edit-v1`` exactly as the in-process entry does), ``GET /v1/correction/jobs/{id}``, its
``/deliverable`` bytes, ``/details`` and ``/cancel``. No store, path or model is touched here.

It follows ``generation_http_client``: one validated settings model with no source defaults, a
Bearer key read from a direct ``.secrets`` child, an optional project CA bundle, bounded reads, no
redirect, proxy or environment trust, and fixed error codes that never carry a key or a body. A
submission is sent with its idempotency key (the request id), so a re-send after a lost reply
returns the stored job and never starts a second one.

Error contract with the driver (the same as the in-process service): :class:`EditRefusedError`
only for a refusal the service proved before any job of the case ran; every call whose outcome is
unknown (timeout, transport error, 5xx, an unparseable reply, a refusal that follows a lost
attempt) is :class:`EditServiceError`, which stops the run.

What the job receipt does not carry (creation, update and deadline times, request digest) is
``None`` in :class:`EditJob`, never invented. A pass is read only from a ``completed`` job whose
deliverable label is ``passed`` and whose downloaded bytes match the label's digest.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, ClassVar, Final, Literal, Self, cast

import httpx
import yaml
from pydantic import Field, StrictBool, StrictFloat, StrictInt, model_validator

from image_correction.config import (
    MAX_CONFIG_BYTES,
    ConfigurationError,
    FrozenConfigModel,
    ResolvedRuntimeSettings,
    UniqueKeySafeLoader,
    _require_direct_secret_child,
    outbound_ca_forbidden_secret_root,
    project_service_secret_loader,
    validate_knowledge_client_url,
)
from image_correction.correction_jobs import CorrectionJobState, correction_receipt_agrees
from image_correction.deliverable_label import MAX_REASON_CODES, SHA256_HEX
from image_correction.edit_e2e_service import (
    EditImage,
    EditJob,
    EditOutputs,
    EditRefusedError,
    EditServiceError,
    EditSubmission,
    build_edit_request,
)
from image_correction.generation_http_client import (
    GenerationHttpClientError,
    _error_code,
    _json_object,
    _read_bounded,
    bearer_authorization,
    loopback_endpoint,
    require_deliverable_headers,
)
from image_correction.generation_pipeline import GenerationPipelineError
from image_correction.outbound_tls import (
    client_verify,
    resolve_ca_bundle,
    validate_ca_bundle_setting,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.planner_attribution import MAX_EDIT_PROVIDER_FAILURES, EditProviderFailure
from image_correction.secrets import SecretLoadError
from image_correction.wait_limits import bounded_wait

# Protocol-bound: the version token of this client configuration (the wire is the server's
# ``correction-job-v1`` envelope; this names the client contract the file is written for).
CONTRACT: Final = "correction-edit-jobs/1"
_SUBMIT_PATH: Final = "/v1/correction/edit-jobs"
_JOBS_PREFIX: Final = "/v1/correction/jobs"
_SERVICE_INFO_PATH: Final = "/v1/service-info"
# Protocol-bound: the request-id grammar of the driver (``<run id>-<case id>``) and of the server's
# registry id; a job id outside it is never put in a URL.
_JOB_ID: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ETAG: Final = re.compile(r"^[0-9a-f]{64}$")
_RETRYABLE_STATUSES: Final = frozenset({429, 502, 503, 504})
_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
_JSON: Final = frozenset({"application/json"})
# Safety-bound: an error or identity body is read only to this size; its code is all that is kept.
_MAX_SMALL_BODY_BYTES: Final = 65_536
_RECEIPT_REQUIRED: Final = frozenset(
    {"job_id", "state", "reason_code", "candidate_index", "cancel_requested", "etag", "version"}
)
_DELIVERABLE_KEYS: Final = frozenset(
    {"kind", "sha256", "label", "reason_codes", "unmet_requirement_ids"}
)
_DETAILS_KEYS: Final = frozenset(
    {
        "schema",
        "job_id",
        "state",
        "verdict",
        "requirements",
        "preservation",
        "stage_timings",
    }
)
DETAILS_SCHEMA: Final = "correction-job-details/1"
_PLANNING_DETAILS_SCHEMA: Final = "correction-job-details/2"


def _planning_shape(value: object) -> bool:
    """Check the bounded v2 projection before forwarding it into an edit run row."""
    required = {
        "status",
        "planner_attribution",
        "audit_codes",
    }
    if not isinstance(value, dict) or not (
        required <= set(value) <= required | {"provider_failures", "first_stop_reasons"}
    ):
        return False
    stops = value.get("first_stop_reasons")
    if stops is not None and not (
        isinstance(stops, list)
        and len(stops) <= MAX_REASON_CODES
        and all(
            isinstance(code, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", code) is not None
            for code in stops
        )
    ):
        return False
    failures = value.get("provider_failures", [])
    if not isinstance(failures, list) or len(failures) > MAX_EDIT_PROVIDER_FAILURES:
        return False
    try:
        for item in failures:
            EditProviderFailure.model_validate(item)
    except ValueError:
        return False
    status, attribution, codes = value["status"], value["planner_attribution"], value["audit_codes"]
    if status not in ("available", "missing", "unreadable") or not isinstance(codes, list):
        return False
    if not all(
        isinstance(code, str)
        and len(code) <= 128
        and re.fullmatch(r"audit_(?:execution_failed|(?:error|reply):[A-Za-z0-9._:-]+)", code)
        for code in codes
    ):
        return False
    if status != "available":
        return attribution is None and not codes and not failures
    if attribution is None:
        return True
    text_fields = {"untrusted_reason", "untrusted_cause", "deciding_scope", "deciding_provider"}
    if not isinstance(attribution, dict) or set(attribution) != text_fields | {
        "planner_provider",
        "attempt_sequence",
        "deciding_attempt",
        "standing_ledger",
    }:
        return False
    attempts = attribution["attempt_sequence"]
    index = attribution["deciding_attempt"]
    standing = attribution["standing_ledger"]
    return (
        isinstance(attribution["planner_provider"], str)
        and isinstance(attempts, list)
        and all(isinstance(attempt, str) for attempt in attempts)
        and (index is None or (type(index) is int and 0 <= index < len(attempts)))
        and all(
            attribution[key] is None or isinstance(attribution[key], str) for key in text_fields
        )
        and (
            standing is None
            or (
                isinstance(standing, dict)
                and set(standing) == {"provider", "reason", "cause"}
                and isinstance(standing["provider"], str)
                and all(
                    standing[key] is None or isinstance(standing[key], str)
                    for key in ("reason", "cause")
                )
            )
        )
    )


Sleep = Callable[[float], Awaitable[None]]
Monotonic = Callable[[], float]


class CorrectionHttpClientSettings(FrozenConfigModel):
    """Outbound client of one ``correction-serve`` correction listener (the edit entry).

    Every field is required: endpoint, credential, TLS, timeouts, retries and byte bounds are
    deployment choices, not source defaults. ``api_key_file`` may be ``null`` only for a loopback
    endpoint (the listener then runs in development-actor mode). ``request_deadline_seconds``
    bounds one call including its retries and backoff; the job deadline and the polling cadence
    belong to the run plan. ``max_attempts`` is the total number of sends of one request.
    """

    _label: ClassVar[str] = "correction service client"

    contract: Literal["correction-edit-jobs/1"]
    expected_service_id: str = Field(min_length=1, max_length=128)
    url: str
    allow_remote_endpoint: StrictBool
    api_key_file: str | None = Field(min_length=1, max_length=4_096)
    tls_ca_bundle_file: str | None
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    read_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    request_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    retry_backoff_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    max_attempts: StrictInt = Field(ge=1)
    max_receipt_bytes: StrictInt = Field(ge=4_096)
    max_image_bytes: StrictInt = Field(ge=1_024)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        label = self._label
        normalized = validate_knowledge_client_url(
            self.url, allow_remote_endpoint=self.allow_remote_endpoint, label=label
        )
        if normalized != self.url:
            raise ValueError(f"{label} endpoint URL must be in canonical form")
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.url, label=label)
        if self.api_key_file is None and not loopback_endpoint(self.url):
            raise ValueError(f"a non-loopback {label} endpoint requires an API key")
        if self.api_key_file is not None:
            _require_direct_secret_child(self.api_key_file, f"{label} API key file")
        if self.request_deadline_seconds <= self.retry_backoff_seconds * (self.max_attempts - 1):
            raise ValueError(f"{label} deadline cannot cover its retries")
        return self


def load_correction_http_client_settings(
    paths: ProjectPaths, config_path: str | Path
) -> CorrectionHttpClientSettings:
    """Load one client configuration file under ``configs/`` (no credential is read)."""

    try:
        resolved = paths.resolve(config_path, approved_directories={"configs"}, require_exists=True)
        with resolved.open("rb") as handle:
            encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise ConfigurationError("correction service client configuration is too large")
        raw = yaml.load(encoded.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigurationError("correction service client configuration is unreadable") from error
    if not isinstance(raw, dict):
        raise ConfigurationError("correction service client configuration must be a mapping")
    try:
        return CorrectionHttpClientSettings.model_validate(raw)
    except ValueError as error:
        raise ConfigurationError(f"correction service client configuration: {error}") from error


class _Reply:
    __slots__ = ("body", "headers", "media_type", "resent", "status")

    def __init__(
        self,
        body: bytes,
        status: int,
        media_type: str,
        headers: Mapping[str, str],
        *,
        resent: bool,
    ):
        self.body = body
        self.status = status
        self.media_type = media_type
        self.headers = headers
        # True when an earlier send of this request may have reached the service.
        self.resent = resent


class _RefusedError(Exception):
    """A 4xx the service answered with its own error code (internal; mapped by the caller)."""

    def __init__(self, code: str, status: int, *, after_lost_attempt: bool) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.after_lost_attempt = after_lost_attempt


def _unreadable() -> EditServiceError:
    return EditServiceError("edit_reply_malformed")


def _checked(job_id: str) -> str:
    if not isinstance(job_id, str) or _JOB_ID.fullmatch(job_id) is None:
        raise EditServiceError("edit_job_missing")
    return job_id


class HttpEditService:
    """The driver's ``EditServiceLike`` over HTTP, plus the read-only ``details`` document.

    ``start`` opens one pooled ``httpx.AsyncClient`` and verifies the endpoint's service id;
    ``aclose`` closes it (idempotent, also after a failed start). ``actor_id`` arguments are
    accepted for protocol compatibility and ignored: the server derives the actor from the
    credential (or its development actor) and the key alone scopes the jobs.
    """

    def __init__(
        self,
        settings: CorrectionHttpClientSettings,
        *,
        authorization: str | None,
        ca_bundle: Path | None,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        monotonic: Monotonic = time.monotonic,
        max_source_bytes: int,
        max_source_pixels: int,
        expected_config_sha256: str,
    ) -> None:
        if not isinstance(settings, CorrectionHttpClientSettings):
            raise TypeError("correction service client settings are invalid")
        if (
            not isinstance(expected_config_sha256, str)
            or _ETAG.fullmatch(expected_config_sha256) is None
        ):
            raise ValueError("expected_config_sha256 must be a lowercase SHA-256 hex digest")
        if (authorization is None) != (settings.api_key_file is None):
            raise GenerationHttpClientError("service_key_mismatch")
        if authorization is not None and not authorization.startswith("Bearer "):
            raise GenerationHttpClientError("service_key_invalid")
        for label, value in (
            ("max_source_bytes", max_source_bytes),
            ("max_source_pixels", max_source_pixels),
        ):
            if type(value) is not int or value < 1:
                raise ValueError(f"{label} must be a positive integer")
        self._settings = settings
        self._authorization = authorization
        self._ca_bundle = ca_bundle
        self._transport = transport
        self._sleep = sleep
        self._monotonic = monotonic
        self._max_source_bytes = max_source_bytes
        self._max_source_pixels = max_source_pixels
        self._expected_config_sha256 = expected_config_sha256
        self._served_config_sha256: str | None = None
        self._client: httpx.AsyncClient | None = None
        self._etags: dict[str, str] = {}

    @classmethod
    def from_resolved(
        cls,
        settings: CorrectionHttpClientSettings,
        resolved: ResolvedRuntimeSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> Self:
        """Load the key and CA bundle through the project's strict loaders; the source bounds
        are the profile's own ``correction.service`` limits (not duplicated in a client file)."""

        correction = resolved.settings.correction
        if correction is None or not correction.service.enabled:
            raise EditServiceError("correction_service_disabled")
        authorization: str | None = None
        if settings.api_key_file is not None:
            try:
                secret = project_service_secret_loader(resolved).load(settings.api_key_file)
            except SecretLoadError:
                raise GenerationHttpClientError("service_key_unavailable") from None
            authorization = bearer_authorization(secret)
        ca_bundle = resolve_ca_bundle(
            resolved.project_paths,
            settings.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
        from image_correction.reviewed_authorizations import runtime_config_sha256

        return cls(
            settings,
            authorization=authorization,
            ca_bundle=ca_bundle,
            transport=transport,
            max_source_bytes=correction.service.max_image_bytes,
            max_source_pixels=correction.service.max_image_pixels,
            expected_config_sha256=runtime_config_sha256(resolved),
        )

    def __repr__(self) -> str:
        return "HttpEditService(url=<configured>, authorization=<redacted>)"

    @property
    def served_config_sha256(self) -> str | None:
        """The runtime profile digest the endpoint reported at ``start`` (None before it)."""

        return self._served_config_sha256

    async def start(self) -> str:
        """Open the client and refuse an endpoint that is not the configured service."""

        if self._client is not None:
            raise GenerationHttpClientError("service_already_started")
        settings = self._settings
        kwargs: dict[str, Any] = {
            "base_url": settings.url,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx.Timeout(
                bounded_wait(settings.read_timeout_seconds),
                connect=bounded_wait(settings.connect_timeout_seconds),
            ),
            "verify": client_verify(self._ca_bundle),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        self._client = httpx.AsyncClient(**kwargs)
        try:
            reply = await self._exchange(
                "GET", _SERVICE_INFO_PATH, expected=(200,), limit=_MAX_SMALL_BODY_BYTES
            )
            try:
                document = _json_object(reply.body)
            except GenerationPipelineError:
                raise GenerationHttpClientError("service_identity_mismatch") from None
            if document.get("service") != settings.expected_service_id:
                raise GenerationHttpClientError("service_identity_mismatch")
            served = document.get("config_sha256")
            if served != self._expected_config_sha256:
                # Another runtime profile (editor, provider, model) serves this URL, or the
                # service reports none: the run would be attributed to a profile that did not
                # serve it (the generation path refuses the same way, ``server_profile_mismatch``).
                raise GenerationHttpClientError("server_profile_mismatch")
            self._served_config_sha256 = served
        except EditServiceError as error:
            await self.aclose()
            raise GenerationHttpClientError("service_unreachable") from error
        except BaseException:
            await self.aclose()
            raise
        return settings.expected_service_id

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    # --- EditServiceLike --------------------------------------------------------------

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob:
        del actor_id
        request, media_type = build_edit_request(
            submission,
            max_source_bytes=self._max_source_bytes,
            max_source_pixels=self._max_source_pixels,
        )
        metadata = json.dumps(
            {
                "schema_version": "correction-job-v1",
                "idempotency_key": submission.request_id,
                "request": request.model_dump(mode="json"),
                "source_media_type": media_type,
                "source_byte_count": len(submission.source_bytes),
            },
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        body, content_type = _encode_multipart(metadata, submission.source_bytes, media_type)
        try:
            reply = await self._exchange(
                "POST",
                _SUBMIT_PATH,
                expected=(200, 202),
                limit=self._settings.max_receipt_bytes,
                content=body,
                headers={"Content-Type": content_type},
                refusable=True,
            )
        except _RefusedError as refused:
            if refused.after_lost_attempt:
                raise EditServiceError("edit_submission_ambiguous") from None
            raise EditRefusedError(_refusal_code(refused.code)) from None
        job = self._job(reply.body, expected_job_id=submission.request_id)
        if reply.status == 200 and not reply.resent:
            # The key named an earlier job (a reused run id): never reported as this run's. After
            # a lost reply the same 200 is this run's own job and is accepted.
            raise EditRefusedError("edit_job_exists")
        return job

    async def get(self, actor_id: str, job_id: str) -> EditJob:
        del actor_id
        return await self._receipt("GET", f"{_JOBS_PREFIX}/{_checked(job_id)}", job_id)

    async def cancel(self, actor_id: str, job_id: str) -> EditJob:
        """Request a cancel of a job that is not settled; a settled job is returned as is."""

        del actor_id
        for _ in range(3):
            current = await self.get("", job_id)
            if current.terminal:
                return current
            try:
                reply = await self._exchange(
                    "POST",
                    f"{_JOBS_PREFIX}/{_checked(job_id)}/cancel",
                    expected=(200, 202),
                    limit=self._settings.max_receipt_bytes,
                    content=json.dumps({"expected_etag": current.etag}).encode(),
                    headers={"Content-Type": "application/json"},
                    refusable=True,
                )
            except _RefusedError as refused:
                if refused.status == 409:
                    continue  # the row moved on between read and write: read it again
                raise EditServiceError("edit_cancel_failed") from None
            except EditServiceError:
                raise EditServiceError("edit_cancel_failed") from None
            return self._job(reply.body, expected_job_id=job_id)
        return await self.get("", job_id)

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs:
        """What a settled job delivered: the pass flag, the deliverable bytes (digest-checked
        against the label) and the stage timings of its details document."""

        del actor_id
        receipt = await self._receipt_document("GET", f"{_JOBS_PREFIX}/{_checked(job_id)}", job_id)
        state = receipt["state"]
        deliverable = receipt.get("deliverable")
        images: list[EditImage] = []
        error: str | None = None
        delivered_sha: str | None = None
        passed = False
        reason: str | None = receipt["reason_code"] if receipt["reason_code"] else None
        caps: tuple[str, ...] = ()
        if deliverable is not None:
            document = _deliverable_document(deliverable)
            try:
                reply = await self._exchange(
                    "GET",
                    f"{_JOBS_PREFIX}/{job_id}/deliverable",
                    expected=(200,),
                    limit=self._settings.max_image_bytes,
                    media_types=_IMAGE_MEDIA_TYPES,
                )
            except EditServiceError:
                error = "final_image_unreadable"
            else:
                digest = hashlib.sha256(reply.body).hexdigest()
                try:
                    require_deliverable_headers(reply.headers, digest, declared=document)
                except GenerationPipelineError as label_error:
                    if label_error.code == "deliverable_label_invalid":
                        raise _unreadable() from None
                    raise EditServiceError("edit_deliverable_mismatch") from None
                if document["kind"] != "source":
                    images.append(EditImage(document["kind"], digest, reply.media_type, reply.body))
                passed = state == "completed" and document["label"] == "passed"
                if passed:
                    delivered_sha = digest
                else:
                    caps = tuple(document["reason_codes"])
                    reason = document["label"]
        elif state == "completed":
            error = "final_image_unreadable"
        details = await self.details(job_id, planning=True, diagnostics=diagnostics)
        timings = None if details is None else details["stage_timings"]
        report: dict[str, Any] = {
            "report_sha256": None,
            "stage_timings": None,
            "error": "details_unavailable",
        }
        if isinstance(timings, list):
            report = {"report_sha256": None, "stage_timings": timings, "error": None}
        planning = None if details is None else details.get("planning")
        return EditOutputs(
            passed=passed,
            unverified_reason=None if passed else reason,
            cap_reasons=caps,
            delivered_sha256=delivered_sha,
            images=tuple(images),
            final_reports=(report,),
            error=error,
            planning=planning if isinstance(planning, dict) else None,
        )

    async def details(
        self,
        job_id: str,
        *,
        planning: bool = False,
        diagnostics: bool = False,
        restoration: bool = False,
    ) -> dict[str, Any] | None:
        """The read-only details document of the job, or ``None`` when the service has none
        (an older server, a refusal) or it is not exactly the documented shape."""

        try:
            suffix = "?version=2" if planning else ""
            if planning and diagnostics:
                suffix += "&diagnostics=1"
            if restoration:
                suffix += "&restoration=1" if suffix else "?restoration=1"
            reply = await self._exchange(
                "GET",
                f"{_JOBS_PREFIX}/{_checked(job_id)}/details{suffix}",
                expected=(200,),
                limit=self._settings.max_receipt_bytes,
                refusable=True,
            )
        except (_RefusedError, EditServiceError):
            return None
        try:
            document = _json_object(reply.body)
        except GenerationPipelineError:
            return None
        if document.get("job_id") != job_id:
            return None
        keys = set(document)
        if restoration:
            keys.discard("keep_unchanged")
        schema = document.get("schema")
        if schema == DETAILS_SCHEMA and keys == _DETAILS_KEYS:
            return document
        if planning and schema == _PLANNING_DETAILS_SCHEMA and keys == _DETAILS_KEYS | {"planning"}:
            evidence = document["planning"]
            if not _planning_shape(evidence):
                return {key: value for key, value in document.items() if key != "planning"}
            if not diagnostics:
                evidence.pop("provider_failures", None)
                evidence.pop("first_stop_reasons", None)
            return document
        return None

    # --- internals --------------------------------------------------------------------

    def _job(self, body: bytes, *, expected_job_id: str) -> EditJob:
        document = _receipt_document(body, expected_job_id)
        self._etags[expected_job_id] = document["etag"]
        return _edit_job(document)

    async def _receipt_document(self, method: str, path: str, job_id: str) -> dict[str, Any]:
        reply = await self._exchange(
            method, path, expected=(200,), limit=self._settings.max_receipt_bytes
        )
        return _receipt_document(reply.body, job_id)

    async def _receipt(self, method: str, path: str, job_id: str) -> EditJob:
        return _edit_job(await self._receipt_document(method, path, job_id))

    async def _exchange(
        self,
        method: str,
        path: str,
        *,
        expected: tuple[int, ...],
        limit: int,
        media_types: frozenset[str] = _JSON,
        content: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        refusable: bool = False,
    ) -> _Reply:
        """One bounded exchange with bounded retries. A 4xx with the service's own error code
        raises :class:`_RefusedError` when ``refusable``; everything else that is not the expected
        answer is an :class:`EditServiceError` (outcome unknown)."""

        client = self._client
        if client is None:
            raise GenerationHttpClientError("service_not_started")
        settings = self._settings
        sent: dict[str, str] = {
            "Accept": ", ".join(sorted(media_types)),
            "Accept-Encoding": "identity",
            **(headers or {}),
        }
        if self._authorization is not None:
            sent["Authorization"] = self._authorization
        deadline = self._monotonic() + settings.request_deadline_seconds
        lost_attempt = False
        last_code = "edit_service_unavailable"
        for attempt in range(settings.max_attempts):
            if attempt:
                pause = min(settings.retry_backoff_seconds, deadline - self._monotonic())
                if pause > 0:
                    await self._sleep(pause)
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise EditServiceError("edit_deadline_exceeded")
            timeout = httpx.Timeout(
                bounded_wait(min(settings.read_timeout_seconds, remaining)),
                connect=bounded_wait(min(settings.connect_timeout_seconds, remaining)),
            )
            try:
                async with client.stream(
                    method, path, content=content, headers=sent, timeout=timeout
                ) as response:
                    status = response.status_code
                    if status in expected:
                        return await self._accept(
                            response, limit, media_types, deadline, resent=lost_attempt
                        )
                    if status in _RETRYABLE_STATUSES:
                        last_code = f"edit_http_{status}"
                        # Only a 429 proves the service did nothing (rate limit before dispatch).
                        lost_attempt = lost_attempt or status != 429
                        continue
                    if 300 <= status < 400:
                        raise EditServiceError("edit_redirect_refused")
                    served = await _error_code(response, deadline, self._monotonic)
                    if refusable and served is not None and 400 <= status < 500 and status != 408:
                        raise _RefusedError(served, status, after_lost_attempt=lost_attempt)
                    raise EditServiceError(served or f"edit_http_{status}")
            except (EditServiceError, _RefusedError):
                raise
            except GenerationPipelineError as error:
                raise EditServiceError(error.code) from None
            except httpx.TimeoutException:
                last_code, lost_attempt = "edit_timeout", True
            except httpx.HTTPError:
                last_code, lost_attempt = "edit_transport_failed", True
        raise EditServiceError(last_code)

    async def _accept(
        self,
        response: httpx.Response,
        limit: int,
        media_types: frozenset[str],
        deadline: float,
        *,
        resent: bool,
    ) -> _Reply:
        media = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
        if media not in media_types:
            raise EditServiceError("edit_media_type_mismatch")
        if response.headers.get("content-encoding", "identity") != "identity":
            raise EditServiceError("edit_encoding_refused")
        data = await _read_bounded(response, limit, deadline, self._monotonic)
        if not data:
            raise EditServiceError("edit_reply_empty")
        labelled = {
            name: value
            for name, value in response.headers.items()
            if name.lower().startswith("x-image-")
        }
        return _Reply(data, response.status_code, media, labelled, resent=resent)


def _refusal_code(code: str) -> str:
    """The service's own refusal code, or a generic one when it is not a well-formed token."""

    return code if _ERROR_CODE.fullmatch(code) else "edit_submission_refused"


def _receipt_document(body: bytes, expected_job_id: str) -> dict[str, Any]:
    try:
        document = _json_object(body)
    except GenerationPipelineError:
        raise _unreadable() from None
    if not set(document) >= _RECEIPT_REQUIRED or document["job_id"] != expected_job_id:
        raise _unreadable()
    state, etag = document["state"], document["etag"]
    version, cancel = document["version"], document["cancel_requested"]
    reason = document["reason_code"]
    try:
        CorrectionJobState(state)
    except ValueError:
        raise _unreadable() from None
    if (
        not isinstance(etag, str)
        or _ETAG.fullmatch(etag) is None
        or type(version) is not int
        or version < 0
        or type(cancel) is not bool
        or not (reason is None or isinstance(reason, str))
        or (
            "queue" in document and not correction_receipt_agrees(document["queue"], state, version)
        )
    ):
        raise _unreadable()
    return document


def _deliverable_document(value: object) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or set(value) != _DELIVERABLE_KEYS
        or value["kind"]
        not in {"source", "raw_candidate", "composite_candidate", "restored_candidate"}
        or not isinstance(value["sha256"], str)
        or SHA256_HEX.fullmatch(value["sha256"]) is None
        or not isinstance(value["label"], str)
        or not isinstance(value["reason_codes"], list)
        or not all(isinstance(item, str) for item in value["reason_codes"])
    ):
        raise _unreadable()
    return cast("dict[str, Any]", value)


def _edit_job(document: Mapping[str, Any]) -> EditJob:
    return EditJob(
        job_id=document["job_id"],
        # The server never echoes the actor; the key alone scopes the jobs.
        actor_id="",
        state=CorrectionJobState(document["state"]),
        reason_code=document["reason_code"],
        version=document["version"],
        etag=document["etag"],
        created_at=None,
        updated_at=None,
        deadline_at=None,
        cancel_requested=document["cancel_requested"],
        request_sha256=None,
        candidate_review_mode=document.get("candidate_review_mode"),
    )


def _encode_multipart(metadata: bytes, source: bytes, media_type: str) -> tuple[bytes, str]:
    """The submit body: part ``metadata`` (JSON) then part ``source`` with its media type."""

    parts = [
        ("metadata", "metadata.json", "application/json", metadata),
        ("source", "source", media_type, source),
    ]
    boundary = secrets.token_hex(24)
    while any(boundary.encode("ascii") in data for *_, data in parts):
        boundary = secrets.token_hex(24)
    body = bytearray()
    for name, filename, part_type, data in parts:
        body += (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: {part_type}\r\n\r\n"
        ).encode("ascii")
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode("ascii")
    return bytes(body), f"multipart/form-data; boundary={boundary}"


__all__ = [
    "CONTRACT",
    "DETAILS_SCHEMA",
    "CorrectionHttpClientSettings",
    "HttpEditService",
    "load_correction_http_client_settings",
]
