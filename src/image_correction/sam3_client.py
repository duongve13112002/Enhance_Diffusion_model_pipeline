"""Provider-neutral HTTPS multipart client for an external SAM 3 service."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait

from .client_dispatch import (
    PROBE_BODY_MAX_BYTES,
    DispatchRun,
    DispatchStep,
    EndpointPool,
    connect_failed,
    probe_body,
    ready_url,
    service_info_url,
)
from .endpoint_identity import sam3_identity_of
from .endpoint_settings import DispatchSettings, endpoint_urls
from .image_headers import validate_encoded_image_header
from .masking import validate_mask_png
from .outbound_tls import client_verify, require_https_for_bundle, resolve_ca_bundle
from .qwen_client import validate_base_url
from .sam3_contracts import SamRequest, SamResponse, SamWorkItem
from .service_dispatch import AttemptOutcome

# Protocol-bound: the statuses a SAM 3 service answers before it started any work.
_REFUSAL_STATUSES = frozenset({429, 503})


class Sam3ClientError(RuntimeError):
    """A redacted, non-retryable external-service failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = False


MultipartPart = tuple[str, tuple[str, bytes, str]]


@dataclass(frozen=True, slots=True)
class MultipartResponse:
    """Bounded transport result independent of one HTTP library."""

    status_code: int
    content_type: str
    body: bytes
    # The ``Retry-After`` header text of the answer, if the transport kept it.
    retry_after: str | None = None


class Sam3MultipartTransport(Protocol):
    """Injectable HTTPS seam used by the provider-neutral external client."""

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse: ...

    def get(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        """A bounded read of ``/ready`` or service-info (multi-endpoint pools only)."""
        ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True, repr=False)
class Sam3ExternalClientConfig:
    """Explicit endpoint(s) and finite binary payload limits.

    ``endpoints`` lists every replica URL (empty: just ``base_url``); ``dispatch`` is the
    section's validated dispatch block. Without a block (a direct construction in a test or
    tool) the client makes exactly one attempt to ``base_url``, the pre-S3 behaviour.
    """

    base_url: str
    authorization_value: str | None
    timeout_seconds: float
    max_image_bytes: int
    max_image_pixels: int
    max_request_body_bytes: int
    max_response_bytes: int
    # Safety-bound: plain HTTP is allowed only on loopback and only when the caller says so.
    allow_loopback_http: bool = False
    # Resolved, preflighted CA bundle (``segmentation.tls_ca_bundle_file``); None keeps
    # the default trust store.
    tls_ca_bundle: Path | None = None
    endpoints: tuple[str, ...] = ()
    dispatch: DispatchSettings | None = None

    def __post_init__(self) -> None:
        urls = tuple(
            validate_base_url(url, allow_remote_endpoint=True)
            for url in (self.endpoints or (self.base_url,))
        )
        normalized = urls[0]
        if (
            self.endpoints
            and validate_base_url(self.base_url, allow_remote_endpoint=True) != normalized
        ):
            raise ValueError("external SAM 3 base_url must be the first endpoint")
        if type(self.allow_loopback_http) is not bool:
            raise TypeError("SAM loopback HTTP policy must be boolean")
        # Authorization may be absent only when every endpoint is a loopback HTTP one.
        all_loopback_http = True
        for url in urls:
            require_https_for_bundle(self.tls_ca_bundle, url, "external SAM 3")
            parsed = urlsplit(url)
            loopback_http = (
                self.allow_loopback_http
                and parsed.scheme == "http"
                and parsed.hostname in {"127.0.0.1", "::1"}
            )
            if parsed.scheme != "https" and not loopback_http:
                raise ValueError("external SAM 3 endpoint must use HTTPS")
            all_loopback_http = all_loopback_http and loopback_http
        object.__setattr__(self, "base_url", normalized)
        object.__setattr__(self, "endpoints", urls)
        if self.authorization_value is None and not all_loopback_http:
            raise ValueError("external SAM 3 authorization is required")
        if self.authorization_value is not None and (
            not self.authorization_value
            or len(self.authorization_value) > 8_192
            or any(character in self.authorization_value for character in "\r\n\x00")
        ):
            raise ValueError("external SAM 3 authorization value is invalid")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or not self.timeout_seconds > 0
        ):
            raise ValueError("external SAM 3 timeout is invalid")
        for value in (
            self.max_image_bytes,
            self.max_request_body_bytes,
            self.max_response_bytes,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("external SAM 3 byte budget is invalid")
        if type(self.max_image_pixels) is not int or self.max_image_pixels < 1:
            raise ValueError("external SAM 3 pixel budget is invalid")
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("external SAM 3 request budget is smaller than its image budget")

    def __repr__(self) -> str:
        return (
            "Sam3ExternalClientConfig(base_url=<configured>, "
            "authorization_value=<redacted>, timeout_seconds="
            f"{self.timeout_seconds!r}, max_image_bytes={self.max_image_bytes}, "
            f"max_image_pixels={self.max_image_pixels}, "
            f"max_request_body_bytes={self.max_request_body_bytes}, "
            f"max_response_bytes={self.max_response_bytes}, "
            f"custom_ca={self.tls_ca_bundle is not None})"
        )


class _HttpxMultipartTransport:
    """HTTPX transport with redirects, environment proxies and retries disabled."""

    def __init__(self, ca_bundle: Path | None = None) -> None:
        import httpx

        # ``verify`` is a verifying context (hostname and chain checks stay on) or the
        # default store; there is no unverified path.
        self._client = httpx.Client(
            follow_redirects=False, trust_env=False, verify=client_verify(ca_bundle)
        )

    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        try:
            with self._client.stream(
                "POST",
                url,
                headers=dict(headers),
                files=list(files),
                timeout=bounded_wait(timeout_seconds),
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > max_response_bytes:
                        raise Sam3ClientError(
                            "response_too_large", "External SAM 3 response exceeded its bound."
                        )
                return MultipartResponse(
                    status_code=response.status_code,
                    content_type=response.headers.get("content-type", ""),
                    body=bytes(body),
                    retry_after=response.headers.get("retry-after"),
                )
        except Sam3ClientError:
            raise
        except Exception as error:
            raise Sam3ClientError(
                "transport_failed", "External SAM 3 transport failed with unknown completion."
            ) from error

    def get(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse:
        try:
            with self._client.stream(
                "GET", url, headers=dict(headers), timeout=bounded_wait(timeout_seconds)
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > max_response_bytes:
                        raise Sam3ClientError(
                            "response_too_large", "External SAM 3 probe exceeded its bound."
                        )
                return MultipartResponse(
                    status_code=response.status_code,
                    content_type=response.headers.get("content-type", ""),
                    body=bytes(body),
                    retry_after=response.headers.get("retry-after"),
                )
        except Sam3ClientError:
            raise
        except Exception as error:
            raise Sam3ClientError("transport_failed", "External SAM 3 probe failed.") from error

    def close(self) -> None:
        self._client.close()


class Sam3ExternalClient:
    """Exchange the versioned SAM contract with any compatible HTTPS provider."""

    def __init__(
        self,
        config: Sam3ExternalClientConfig,
        *,
        transport: Sam3MultipartTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self._transport = transport or _HttpxMultipartTransport(config.tls_ca_bundle)
        self._clock = clock
        self._sleep = sleep
        dispatch = config.dispatch
        if dispatch is None:
            # No profile block: one attempt to the one URL (the pre-S3 behaviour); the pool's
            # other values are never consulted with one endpoint, one attempt and no readings.
            self._pool = EndpointPool(
                config.endpoints,
                retry_class="pure_compute",
                idempotent=False,
                policy="ordered",
                readings="none",
                capacity_poll_seconds=1.0,
                capacity_ttl_seconds=1.0,
                cooldown_seconds=1.0,
                max_endpoint_attempts=1,
                clock=clock,
                service="sam3-segmentation",
            )
        else:
            self._pool = EndpointPool(
                config.endpoints,
                retry_class="pure_compute",
                idempotent=dispatch.idempotent,
                policy=dispatch.policy,
                readings=dispatch.readings,
                capacity_poll_seconds=dispatch.capacity_poll_seconds,
                capacity_ttl_seconds=dispatch.capacity_ttl_seconds,
                cooldown_seconds=dispatch.cooldown_seconds,
                max_endpoint_attempts=dispatch.max_endpoint_attempts,
                identity_of=sam3_identity_of,
                clock=clock,
                service="sam3-segmentation",
            )

    def segment(self, work_item: SamWorkItem) -> SamResponse:
        """Upload metadata plus source bytes once and validate every returned mask."""

        image_media_type, image_filename = _validate_source(
            work_item,
            self.config.max_image_bytes,
            self.config.max_image_pixels,
        )
        metadata = json.dumps(
            work_item.request.model_dump(mode="json"),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        if len(metadata) + len(work_item.image_bytes) > self.config.max_request_body_bytes:
            raise Sam3ClientError(
                "request_too_large", "External SAM 3 request exceeded its body bound."
            )
        headers = {
            "Accept": "application/json",
            "X-SAM3-Contract-Version": work_item.request.schema_version,
        }
        if self.config.authorization_value is not None:
            headers["Authorization"] = self.config.authorization_value
        response = self._post_with_dispatch(
            headers=headers,
            files=(
                ("metadata", ("request.json", metadata, "application/json")),
                ("image", (image_filename, work_item.image_bytes, image_media_type)),
            ),
            call_timeout=min(work_item.request.timeout_seconds, self.config.timeout_seconds),
        )
        if 300 <= response.status_code < 400:
            raise Sam3ClientError("redirect_rejected", "External SAM 3 redirect was rejected.")
        if response.status_code != 200:
            raise _service_error(response)
        if not response.content_type.casefold().split(";", 1)[0].strip() == "application/json":
            raise Sam3ClientError("invalid_content_type", "External SAM 3 response was not JSON.")
        if not response.body or len(response.body) > self.config.max_response_bytes:
            raise Sam3ClientError(
                "response_too_large", "External SAM 3 response exceeded its bound."
            )
        payload = _parse_json_object(response.body)
        try:
            result = SamResponse.model_validate(payload)
        except ValidationError as error:
            raise Sam3ClientError(
                "invalid_response", "External SAM 3 returned an invalid response."
            ) from error
        validate_sam_response(result, work_item.request)
        return result

    def _post_with_dispatch(
        self,
        *,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        call_timeout: float,
    ) -> MultipartResponse:
        """Send the upload to an endpoint the pool chooses; re-send only as the class allows.

        SAM 3 is pure compute: a 429 or 503 (the service refused before starting) moves on
        once the endpoint's ``Retry-After`` or cooldown allows; a lost reply is re-sent only
        when the profile marks the call idempotent, and then to another endpoint.
        """
        deadline = self._clock() + call_timeout
        run = self._pool.run(deadline)
        last_response: MultipartResponse | None = None
        last_error: Sam3ClientError | None = None
        while True:
            step = run.step()
            if step.kind == "wait":
                assert step.until is not None
                try:
                    self._sleep(max(step.until - self._clock(), 0.0))
                except BaseException:
                    run.close()
                    raise
                continue
            if step.kind == "probe":
                self._probe(run, step, headers)
                continue
            if step.kind == "stop":
                if last_error is not None:
                    raise last_error
                if last_response is not None:
                    return last_response
                raise Sam3ClientError(
                    "service_unavailable", "External SAM 3 has no endpoint to send to in time."
                )
            assert step.url is not None
            outcome: AttemptOutcome = "ambiguous"
            retry_after: str | None = None
            remaining = deadline - self._clock()
            if remaining <= 0:
                run.finish(step.url, "not_sent", None)
                run.close()
                raise Sam3ClientError(
                    "service_unavailable", "SAM request deadline expired before dispatch."
                )
            try:
                response = self._transport.post(
                    url=f"{step.url}/segment",
                    headers=headers,
                    files=files,
                    timeout_seconds=min(call_timeout, remaining),
                    max_response_bytes=self.config.max_response_bytes,
                )
            except Sam3ClientError as error:
                if error.code != "transport_failed":
                    outcome = "completed"
                    raise
                if connect_failed(error):
                    outcome = "not_sent"
                last_error = error
                continue
            else:
                if response.status_code in _REFUSAL_STATUSES:
                    outcome = "refused_before_start"
                    retry_after = response.retry_after
                    last_response, last_error = response, None
                    continue
                outcome = "completed"
                return response
            finally:
                run.finish(step.url, outcome, retry_after)

    def _probe(self, run: DispatchRun, step: DispatchStep, headers: Mapping[str, str]) -> None:
        """One bounded ``/ready`` or service-info read; anything unreadable is unknown."""
        assert step.url is not None and step.probe is not None and step.timeout is not None
        target = ready_url(step.url) if step.probe == "ready" else service_info_url(step.url)
        probe_headers = {key: value for key, value in headers.items() if key == "Authorization"}
        probe_headers["Accept"] = "application/json"
        try:
            response = self._transport.get(
                url=target,
                headers=probe_headers,
                timeout_seconds=step.timeout,
                max_response_bytes=PROBE_BODY_MAX_BYTES,
            )
        except Sam3ClientError:
            run.probe_failed(step.url)
            return
        except BaseException:
            run.abandon_probe(step.url)
            raise
        run.probe_done(
            step.url,
            step.probe,
            response.status_code,
            probe_body(response.body),
            response.retry_after,
        )

    def close(self) -> None:
        """Release the owned connection pool."""

        self._transport.close()

    def __enter__(self) -> Sam3ExternalClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def validate_sam_response(response: SamResponse, request: SamRequest) -> None:
    """Bind one managed/external response to its request and source canvas."""

    if response.request_id != request.request_id or response.image_id != request.image_id:
        raise Sam3ClientError("invalid_response", "SAM 3 response identity does not match request.")
    if response.schema_version != request.schema_version:
        raise Sam3ClientError("invalid_response", "SAM 3 response contract does not match request.")
    query_ids = tuple(query.query_id for query in request.queries)
    result_ids = tuple(result.query_id for result in response.results)
    if result_ids != query_ids:
        raise Sam3ClientError("invalid_response", "SAM 3 response query order is invalid.")
    for result in response.results:
        ordering: list[tuple[float, tuple[int, int, int, int], str]] = []
        for candidate in result.candidates:
            if candidate.box.x1 > request.image_width or candidate.box.y1 > request.image_height:
                raise Sam3ClientError(
                    "invalid_response", "SAM 3 candidate box exceeds the source canvas."
                )
            try:
                png = base64.b64decode(candidate.mask_png_base64, validate=True)
            except ValueError as error:
                raise Sam3ClientError(
                    "invalid_response", "SAM 3 candidate mask encoding is invalid."
                ) from error
            if hashlib.sha256(png).hexdigest() != candidate.mask_sha256:
                raise Sam3ClientError(
                    "invalid_response", "SAM 3 candidate mask digest does not match."
                )
            try:
                mask = validate_mask_png(
                    png,
                    width=request.image_width,
                    height=request.image_height,
                )
            except ValueError as error:
                raise Sam3ClientError(
                    "invalid_response", "SAM 3 candidate mask is invalid."
                ) from error
            if mask.area_pixels != candidate.area_pixels:
                raise Sam3ClientError(
                    "invalid_response", "SAM 3 candidate mask area does not match."
                )
            ordering.append(
                (
                    -candidate.score,
                    (
                        candidate.box.x0,
                        candidate.box.y0,
                        candidate.box.x1,
                        candidate.box.y1,
                    ),
                    candidate.mask_sha256,
                )
            )
        if ordering != sorted(ordering):
            raise Sam3ClientError(
                "invalid_response", "SAM 3 candidates are not deterministically ordered."
            )


def sam3_client_config_from_settings(
    resolved: object,
    *,
    authorization_value: str,
) -> Sam3ExternalClientConfig:
    """Build an external client without opening the configured credential file."""

    from .config import outbound_ca_forbidden_secret_root

    settings = resolved.settings.segmentation  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("segmentation is not configured in this profile")
    if settings.deployment_mode != "external":
        raise ValueError("managed-local SAM 3 deployment has no external client")
    return Sam3ExternalClientConfig(
        base_url=settings.endpoints[0].url,
        endpoints=endpoint_urls(settings.endpoints),
        dispatch=settings.dispatch,
        authorization_value=authorization_value,
        timeout_seconds=settings.end_to_end_deadline_seconds,
        max_image_bytes=settings.max_image_bytes,
        max_image_pixels=settings.max_image_pixels,
        max_request_body_bytes=settings.max_request_body_bytes,
        max_response_bytes=settings.max_request_body_bytes,
        tls_ca_bundle=(
            None
            if settings.tls_ca_bundle_file is None
            else resolve_ca_bundle(
                resolved.project_paths,  # type: ignore[attr-defined]
                settings.tls_ca_bundle_file,
                forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
            )
        ),
    )


def sam3_client_from_settings(
    resolved: object,
    *,
    authorization_value: str,
    transport: Sam3MultipartTransport | None = None,
) -> Sam3ExternalClient:
    """Create an external client from explicit settings and an opaque in-memory credential."""

    return Sam3ExternalClient(
        sam3_client_config_from_settings(
            resolved,
            authorization_value=authorization_value,
        ),
        transport=transport,
    )


def _validate_source(
    work_item: SamWorkItem,
    max_image_bytes: int,
    max_image_pixels: int,
) -> tuple[str, str]:
    if (
        not isinstance(work_item.image_bytes, bytes)
        or not 0 < len(work_item.image_bytes) <= max_image_bytes
    ):
        raise Sam3ClientError("invalid_image", "External SAM 3 image payload is invalid.")
    if hashlib.sha256(work_item.image_bytes).hexdigest() != work_item.request.image_sha256:
        raise Sam3ClientError("invalid_image", "External SAM 3 image digest does not match.")
    try:
        media_type, filename = _image_media(work_item.image_bytes)
        validate_encoded_image_header(
            work_item.image_bytes,
            expected_sha256=work_item.request.image_sha256,
            expected_width=work_item.request.image_width,
            expected_height=work_item.request.image_height,
            expected_media_type=media_type,
            max_image_pixels=max_image_pixels,
        )
    except Sam3ClientError:
        raise
    except ValueError as error:
        raise Sam3ClientError("invalid_image", f"External SAM 3 {error}.") from error
    return media_type, filename


def _image_media(data: bytes) -> tuple[str, str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "source.png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "source.jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "source.webp"
    raise Sam3ClientError(
        "invalid_image", "External SAM 3 image could not be decoded or its format is unsupported."
    )


# Structured service errors the client reports with their own code (protocol-bound);
# every other non-200 response stays the generic ``service_failed``.
_MAX_ERROR_RESPONSE_BYTES = 4 * 1024
_REMOTE_ERROR_MESSAGES = {
    (504, "startup_timed_out"): "External SAM 3 worker did not become ready in time.",
    (504, "deadline_exceeded"): "External SAM 3 deadline was exceeded.",
}


def _service_error(response: MultipartResponse) -> Sam3ClientError:
    fallback = Sam3ClientError("service_failed", "External SAM 3 service rejected the request.")
    if (
        not 0 < len(response.body) <= _MAX_ERROR_RESPONSE_BYTES
        or response.content_type.casefold().split(";", 1)[0].strip() != "application/json"
    ):
        return fallback
    try:
        payload = _parse_json_object(response.body)
    except Sam3ClientError:
        return fallback
    error = payload.get("error")
    if set(payload) != {"error"} or not isinstance(error, Mapping):
        return fallback
    code = error.get("code")
    if not isinstance(code, str):
        return fallback
    message = _REMOTE_ERROR_MESSAGES.get((response.status_code, code))
    if message is None or error.get("retryable") is not False:
        return fallback
    return Sam3ClientError(code, message)


def _parse_json_object(body: bytes) -> Mapping[str, Any]:
    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON constant")

    def reject_duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        value = loads_bounded(
            body.decode("utf-8"),
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicate,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as error:
        raise Sam3ClientError(
            "invalid_response", "External SAM 3 returned invalid JSON."
        ) from error
    if not isinstance(value, Mapping):
        raise Sam3ClientError("invalid_response", "External SAM 3 returned invalid JSON.")
    return value
