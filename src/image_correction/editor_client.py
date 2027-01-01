"""Provider-neutral HTTPS multipart client for an external local editor."""

from __future__ import annotations

import base64
import json
import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN,
    observe_edit_dispatch,
    validate_edit_reference_plan,
)
from image_correction.wait_limits import bounded_wait

from .auto_reference_access import explicit_bytes
from .edit_compiler import compile_edit_instruction
from .editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
    reference_input_manifest,
)
from .editor_source_media import (
    EditSourceOrientation,
    prepare_editor_source,
    rebind_oriented_source,
    record_source_orientation,
)
from .image_headers import validate_encoded_image_header
from .outbound_tls import client_verify, require_https_for_bundle, resolve_ca_bundle
from .qwen_client import validate_base_url


class EditorClientError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = False


MultipartPart = tuple[str, tuple[str, bytes, str]]

_MAX_ERROR_RESPONSE_BYTES = 4 * 1024
_MAX_RESULT_METADATA_BYTES = 64 * 1024
_REMOTE_ERROR_MESSAGES = {
    (422, "invalid_image"): "External editor rejected the source or mask geometry.",
    (422, "unsupported"): "External editor does not support this request.",
    (422, "prompt_too_long"): "External editor instruction exceeds its token budget.",
    (429, "overloaded"): "External editor is overloaded.",
    (429, "resource_limited"): "External editor reached a resource limit.",
    (500, "runtime_failed"): "External editor runtime failed.",
    (503, "setup_required"): "External editor setup is incomplete.",
    (504, "deadline_exceeded"): "External editor deadline was exceeded.",
    (504, "startup_timed_out"): "External editor worker did not start before its deadline.",
    (507, "out_of_memory"): "External editor ran out of memory.",
    **{
        (500, code): "External FLUX editor rejected non-finite intermediate values."
        for code in (
            "flux_non_finite_prompt",
            "flux_non_finite_latent_init",
            "flux_non_finite_conditioning",
            "flux_non_finite_transformer",
            "flux_non_finite_scheduler_step",
            "flux_non_finite_scheduler_scale_noise",
            "flux_non_finite_mask_blend",
            "flux_non_finite_decode",
        )
    },
    **{
        (500, code): "External Qwen-Image editor rejected non-finite intermediate values."
        for code in (
            "qwen_non_finite_prompt",
            "qwen_non_finite_latent_init",
            "qwen_non_finite_transformer",
            "qwen_non_finite_scheduler_step",
            "qwen_non_finite_denoise",
            "qwen_non_finite_decode",
        )
    },
}


@dataclass(frozen=True, slots=True)
class MultipartResponse:
    status_code: int
    content_type: str
    body: bytes


class EditorMultipartTransport(Protocol):
    def post(
        self,
        *,
        url: str,
        headers: Mapping[str, str],
        files: Sequence[MultipartPart],
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> MultipartResponse: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True, repr=False)
class EditorExternalClientConfig:
    base_url: str
    authorization_value: str | None
    timeout_seconds: float
    max_image_bytes: int
    max_image_pixels: int
    max_request_body_bytes: int
    max_candidate_bytes: int
    max_response_bytes: int
    max_concurrent_requests: int
    max_prompt_characters: int
    reference_contract_version: str
    reference_hard_limit: int
    max_total_reference_pixels: int
    edit_source_orientation: EditSourceOrientation
    # Safety-bound: plain HTTP is allowed only on loopback and only when the caller says so.
    allow_loopback_http: bool = False
    # Resolved, preflighted CA bundle of the route (``tls_ca_bundle_file``); None keeps
    # the default trust store.
    tls_ca_bundle: Path | None = None

    def __post_init__(self) -> None:
        normalized = validate_base_url(self.base_url, allow_remote_endpoint=True)
        require_https_for_bundle(self.tls_ca_bundle, normalized, "external editor")
        parsed = urlsplit(normalized)
        loopback_http = (
            self.allow_loopback_http
            and parsed.scheme == "http"
            and parsed.hostname in {"127.0.0.1", "::1"}
        )
        if parsed.scheme != "https" and not loopback_http:
            raise ValueError("external editor endpoint must use HTTPS")
        object.__setattr__(self, "base_url", normalized)
        if type(self.allow_loopback_http) is not bool:
            raise TypeError("editor loopback HTTP policy must be boolean")
        if self.authorization_value is None and not loopback_http:
            raise ValueError("external editor authorization is required")
        if self.authorization_value is not None and (
            not self.authorization_value
            or len(self.authorization_value) > 8_192
            or any(character in self.authorization_value for character in "\r\n\x00")
        ):
            raise ValueError("external editor authorization value is invalid")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or not self.timeout_seconds > 0
        ):
            raise ValueError("external editor timeout is invalid")
        for value in (
            self.max_image_bytes,
            self.max_request_body_bytes,
            self.max_candidate_bytes,
            self.max_response_bytes,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("external editor byte bound is invalid")
        if type(self.max_concurrent_requests) is not int or self.max_concurrent_requests < 2:
            raise ValueError("external editor concurrency is invalid")
        if type(self.max_prompt_characters) is not int or self.max_prompt_characters < 1_024:
            raise ValueError("external editor prompt bound is invalid")
        if type(self.max_image_pixels) is not int or self.max_image_pixels < 1:
            raise ValueError("external editor pixel bound is invalid")
        if self.max_request_body_bytes < 2 * self.max_image_bytes:
            raise ValueError("external editor body bound cannot hold source and mask")
        if self.max_response_bytes < editor_response_body_limit(self.max_candidate_bytes):
            raise ValueError("external editor response bound cannot hold a candidate")
        if (
            self.reference_contract_version not in {"0.1", "0.2"}
            or type(self.reference_hard_limit) is not int
            or self.reference_hard_limit < 0
            or type(self.max_total_reference_pixels) is not int
            or self.max_total_reference_pixels < 1
            or (self.reference_contract_version == "0.1" and self.reference_hard_limit != 0)
        ):
            raise ValueError("external editor reference contract is invalid")

    def __repr__(self) -> str:
        return (
            "EditorExternalClientConfig(base_url=<configured>, "
            "authorization_value=<redacted>, "
            f"timeout_seconds={self.timeout_seconds!r}, "
            f"max_image_bytes={self.max_image_bytes}, "
            f"max_image_pixels={self.max_image_pixels}, "
            f"max_request_body_bytes={self.max_request_body_bytes}, "
            f"max_candidate_bytes={self.max_candidate_bytes}, "
            f"max_response_bytes={self.max_response_bytes}, "
            f"max_concurrent_requests={self.max_concurrent_requests}, "
            f"max_prompt_characters={self.max_prompt_characters}, "
            f"custom_ca={self.tls_ca_bundle is not None})"
        )


class _HttpxMultipartTransport:
    def __init__(self, ca_bundle: Path | None = None) -> None:
        import httpx

        # A verifying context or the default store; there is no unverified path.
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
                        raise EditorClientError(
                            "response_too_large", "External editor response exceeded its bound."
                        )
                return MultipartResponse(
                    response.status_code,
                    response.headers.get("content-type", ""),
                    bytes(body),
                )
        except EditorClientError:
            raise
        except Exception as error:
            raise EditorClientError(
                "transport_failed", "External editor transport has unknown completion."
            ) from error

    def close(self) -> None:
        self._client.close()


class EditorExternalClient:
    """Upload one request without remote paths, redirects, retries or fallback."""

    def __init__(
        self,
        config: EditorExternalClientConfig,
        *,
        transport: EditorMultipartTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = (
            transport if transport is not None else _HttpxMultipartTransport(config.tls_ca_bundle)
        )
        self._semaphore = threading.BoundedSemaphore(config.max_concurrent_requests)

    def edit(self, request: EditRequest) -> EditorResult:
        with self._semaphore:
            return self._edit_admitted(request)

    def _edit_admitted(self, request: EditRequest) -> EditorResult:
        validate_edit_reference_plan(request.references, EDIT_REFERENCE_PLAN.get(), exact=True)
        if len(compile_edit_instruction(request).text) > self.config.max_prompt_characters:
            raise EditorClientError(
                "request_too_large",
                "External editor prompt exceeds its bound.",
            )
        # A native-mask capability requires its mask part; an instruction-only
        # capability (mask_transport=none) sends none. Region guides are never sent.
        instruction_only = request.capabilities.mask_transport is MaskTransport.NONE
        if request.region_guide is not None or (request.native_mask is None) != instruction_only:
            raise EditorClientError("unsupported", "External local editor request is unsupported.")
        if (
            len(request.references) > self.config.reference_hard_limit
            or (request.references and self.config.reference_contract_version != "0.2")
            or (request.references and request.schema_version != "0.2")
            or (request.schema_version == "0.2" and self.config.reference_contract_version != "0.2")
        ):
            raise EditorClientError(
                "unsupported", "External editor reference contract is unsupported."
            )
        if not 0 < len(request.source.data) <= self.config.max_image_bytes:
            raise EditorClientError("request_too_large", "External editor image exceeds its bound.")
        try:
            prepared_source, orientation = prepare_editor_source(
                request,
                self.config.edit_source_orientation,
                max_image_pixels=self.config.max_image_pixels,
            )
            request = rebind_oriented_source(request, prepared_source)
        except (OSError, ValueError) as error:
            raise EditorClientError(
                "invalid_image", "External editor source is invalid."
            ) from error
        source = prepared_source.data
        mask = b"" if request.native_mask is None else request.native_mask.image.data
        if request.native_mask is not None and (
            request.source.descriptor.size != request.native_mask.image.descriptor.size
            or request.native_mask.image.descriptor.media_type.value != "image/png"
        ):
            raise EditorClientError("invalid_image", "External editor mask geometry is invalid.")
        if not 0 < len(source) <= self.config.max_image_bytes or (
            request.native_mask is not None and not 0 < len(mask) <= self.config.max_image_bytes
        ):
            raise EditorClientError("request_too_large", "External editor image exceeds its bound.")
        if (
            sum(
                ref.image.descriptor.size.width * ref.image.descriptor.size.height
                for ref in request.references
            )
            > self.config.max_total_reference_pixels
        ):
            raise EditorClientError(
                "request_too_large", "External editor reference pixels exceed budget."
            )
        for image in (
            request.source,
            *(() if request.native_mask is None else (request.native_mask.image,)),
            *(ref.image for ref in request.references),
        ):
            if len(image.data) > self.config.max_image_bytes:
                raise EditorClientError(
                    "request_too_large", "External editor image exceeds its bound."
                )
            try:
                validate_encoded_image_header(
                    image.data,
                    expected_sha256=image.descriptor.sha256,
                    expected_width=image.descriptor.size.width,
                    expected_height=image.descriptor.size.height,
                    expected_media_type=image.descriptor.media_type.value,
                    max_image_pixels=self.config.max_image_pixels,
                )
            except ValueError as error:
                raise EditorClientError(
                    "invalid_image", "External editor image is invalid."
                ) from error
        metadata = _request_metadata(request)
        if (
            len(metadata)
            + len(source)
            + len(mask)
            + sum(len(explicit_bytes(ref.image)) for ref in request.references)
            > self.config.max_request_body_bytes
        ):
            raise EditorClientError(
                "request_too_large", "External editor request exceeds its bound."
            )
        headers = {
            "Accept": "application/json",
            "X-Editor-Contract-Version": request.schema_version,
        }
        if self.config.authorization_value is not None:
            headers["Authorization"] = self.config.authorization_value
        files = (
            ("metadata", ("request.json", metadata, "application/json")),
            (
                "source",
                ("source.bin", source, request.source.descriptor.media_type.value),
            ),
            *(
                ()
                if request.native_mask is None
                else (
                    (
                        "mask",
                        (
                            "mask.bin",
                            mask,
                            request.native_mask.image.descriptor.media_type.value,
                        ),
                    ),
                )
            ),
            *(
                (
                    f"reference-{index}",
                    (
                        f"reference-{index}.bin",
                        explicit_bytes(reference.image),
                        reference.image.descriptor.media_type.value,
                    ),
                )
                for index, reference in enumerate(request.references)
            ),
        )
        try:
            response = self._transport.post(
                url=f"{self.config.base_url}/edit",
                headers=headers,
                files=files,
                timeout_seconds=self.config.timeout_seconds,
                max_response_bytes=self.config.max_response_bytes,
            )
        finally:
            observe_edit_dispatch(
                request.references,
                source_sha256=orientation.original_sha256,
                source_orientation=orientation,
            )
        if 300 <= response.status_code < 400:
            raise EditorClientError("redirect_rejected", "External editor redirect was rejected.")
        if response.status_code != 200:
            raise _service_error(response)
        if not response.body or len(response.body) > self.config.max_response_bytes:
            raise EditorClientError(
                "response_too_large", "External editor response exceeded its bound."
            )
        if response.content_type.casefold().split(";", 1)[0].strip() != "application/json":
            raise EditorClientError(
                "invalid_content_type", "External editor response was not JSON."
            )
        try:
            payload = _parse_object(response.body)
            candidate = payload.get("candidate")
            if isinstance(candidate, dict) and isinstance(candidate.get("data"), str):
                encoded = candidate["data"]
                if len(encoded) > _base64_encoded_size(self.config.max_candidate_bytes):
                    raise ValueError("candidate exceeds raw byte bound")
                decoded = base64.b64decode(encoded, validate=True)
                if not 0 < len(decoded) <= self.config.max_candidate_bytes:
                    raise ValueError("candidate exceeds raw byte bound")
                candidate["data"] = decoded
            result = EditorResult.model_validate(payload)
        except (ValidationError, ValueError, TypeError) as error:
            raise EditorClientError(
                "invalid_response", "External editor response is invalid."
            ) from error
        if (
            result.request_id != request.request_id
            or result.capability_id != request.capabilities.capability_id
        ):
            raise EditorClientError(
                "invalid_response", "External editor response identity changed."
            )
        if (
            request.references
            and result.status is EditorResultStatus.COMPLETED
            and (
                result.provenance is None
                or result.provenance.reference_inputs != reference_input_manifest(request)
            )
        ):
            raise EditorClientError(
                "invalid_response", "External editor reference provenance changed."
            )
        if result.candidate is not None:
            try:
                descriptor = result.candidate.descriptor
                validate_encoded_image_header(
                    result.candidate.data,
                    expected_sha256=descriptor.sha256,
                    expected_width=descriptor.size.width,
                    expected_height=descriptor.size.height,
                    expected_media_type=descriptor.media_type.value,
                    max_image_pixels=self.config.max_image_pixels,
                )
            except ValueError as error:
                raise EditorClientError(
                    "invalid_response", "External editor candidate is invalid."
                ) from error
        try:
            if result.provenance is not None:
                downstream = result.provenance.source_orientation
                if result.provenance.source_sha256 not in (None, orientation.sent_sha256) or (
                    downstream is not None and downstream.original_sha256 != orientation.sent_sha256
                ):
                    raise ValueError("response names a different source")
            return record_source_orientation(result, orientation)
        except ValueError as error:
            raise EditorClientError(
                "invalid_response", "External editor source binding is invalid."
            ) from error

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> EditorExternalClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def editor_client_config_from_settings(
    resolved: object,
    *,
    authorization_value: str,
) -> EditorExternalClientConfig:
    """Build external transport settings without opening the credential file."""

    from .config import outbound_ca_forbidden_secret_root

    settings = resolved.settings.editor.local  # type: ignore[attr-defined]
    if settings is None:
        raise ValueError("external editor is not configured")
    if settings.deployment_mode != "external":
        raise ValueError("managed-local editor deployment has no external client")
    if settings.external_protocol != "project_editor_v1":
        raise ValueError("external editor does not use the project editor protocol")
    if settings.backend is not None:
        raise ValueError("external editor backend identity comes from capabilities")
    return EditorExternalClientConfig(
        base_url=settings.base_url,
        authorization_value=authorization_value,
        timeout_seconds=settings.end_to_end_deadline_seconds,
        max_image_bytes=settings.max_image_bytes,
        max_image_pixels=settings.max_image_pixels,
        max_request_body_bytes=settings.max_request_body_bytes,
        max_candidate_bytes=settings.max_output_bytes,
        max_response_bytes=editor_response_body_limit(settings.max_output_bytes),
        max_concurrent_requests=settings.max_concurrent_requests,
        max_prompt_characters=settings.max_prompt_characters,
        reference_contract_version=("0.2" if settings.reference_evaluation_enabled else "0.1"),
        reference_hard_limit=settings.reference_hard_limit,
        max_total_reference_pixels=settings.max_total_reference_pixels,
        edit_source_orientation=settings.edit_source_orientation,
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


def editor_response_body_limit(max_candidate_bytes: int) -> int:
    """Return the bounded JSON response capacity for one raw candidate."""

    if type(max_candidate_bytes) is not int or max_candidate_bytes < 1:
        raise ValueError("external editor candidate bound is invalid")
    return _base64_encoded_size(max_candidate_bytes) + _MAX_RESULT_METADATA_BYTES


def _base64_encoded_size(byte_count: int) -> int:
    return 4 * ((byte_count + 2) // 3)


def _service_error(response: MultipartResponse) -> EditorClientError:
    fallback = EditorClientError("service_failed", "External editor rejected the request.")
    if (
        not 0 < len(response.body) <= _MAX_ERROR_RESPONSE_BYTES
        or response.content_type.casefold().split(";", 1)[0].strip() != "application/json"
    ):
        return fallback
    try:
        payload = _parse_object(response.body)
        if set(payload) != {"error"} or not isinstance(payload["error"], dict):
            return fallback
        error = payload["error"]
        if set(error) != {"code", "message", "retryable"}:
            return fallback
        code = error["code"]
        if (
            not isinstance(code, str)
            or not isinstance(error["message"], str)
            or error["retryable"] is not False
        ):
            return fallback
    except ValueError:
        return fallback
    message = _REMOTE_ERROR_MESSAGES.get((response.status_code, code))
    if message is None:
        return fallback
    return EditorClientError(code, message)


def _request_metadata(request: EditRequest) -> bytes:
    payload = request.model_dump(mode="python")
    payload["source"].pop("data")
    if request.native_mask is not None:
        payload["native_mask"]["image"].pop("data")
    for reference in payload["references"]:
        reference["image"].pop("data")
    return json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
        default=_json_default,
    ).encode("utf-8")


def _parse_object(body: bytes) -> dict[str, Any]:
    try:
        value = loads_bounded(
            body.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ValueError("external editor JSON is invalid") from error
    if not isinstance(value, dict):
        raise ValueError("external editor JSON must be an object")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate external editor JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("non-finite external editor JSON value")


def _json_default(value: object) -> object:
    if isinstance(value, (set, frozenset)):
        return list(value)
    raise TypeError("external editor metadata contains an unsupported value")
