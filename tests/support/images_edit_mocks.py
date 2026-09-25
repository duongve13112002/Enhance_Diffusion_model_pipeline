"""Test-only loopback mocks of three OpenAI-compatible ``POST /v1/images/edits`` servers.

These are test doubles, not runtime services: no source module, profile or CLI path may
import or resolve them (``tests/unit/test_images_edit_mock_isolation.py`` enforces it).
Each profile emulates only behavior that N030 records as source-confirmed for its
pinned runtime. Where N030 marks a fact unconfirmed, the mock does not invent it:

- vLLM-Omni ``v0.30.0rc1`` (FLUX.2 Klein): ``image``/``image[]`` parts, a four-input cap
  with the exact HTTP 400 message, HTTP 400 for a model mismatch, a non-``b64_json``
  ``response_format`` or ``stream=true``, and HTTP 422 without an image. ``mask_image`` and
  ``reference_image`` binding is unconfirmed, so the mock records such parts as unbound.
  The non-streaming ``metrics`` object is documented but not source-confirmed and is
  omitted.
- SGLang Diffusion ``main`` at or after ``f9c2791460b3`` (Qwen-Image-2.1): ``image``/
  ``image[]`` parts, HTTP 422 without an image and HTTP 400 for an undecodable image. The
  ``mask`` part is accepted and ignored (a source-confirmed no-op). No reference cap and
  no status for the divisible-by-32 geometry rule are emulated because both are
  unconfirmed. ``strength`` is not a route field and is recorded as unbound.
- ``openai_reference``: a third-party OpenAI-style endpoint used only to exercise the
  ``openai_alpha`` mask path. It validates that the mask is a source-sized RGBA PNG with
  alpha 0 or 255 only.

Every error body uses the FastAPI ``{"detail": ...}`` shape recorded for both runtimes.
The wrong-key response (HTTP 401 with ``UNAUTHORIZED_BODY``) is a test assumption: N030
records neither runtime's authentication failure status or body (see
``UNCONFIRMED_ASSUMPTIONS``).
Unknown multipart fields are recorded and otherwise ignored, which is the FastAPI default
for undeclared form parts; tests assert the adapter never sends one instead of relying on
a server rejection. Faults (status codes, slow responses, truncated and oversized bodies)
are injected explicitly by a test. Ports are OS-assigned on 127.0.0.1 and ``close`` stops
the server, releases every delayed handler and joins the serving thread with a bound.
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import MappingProxyType
from typing import Any, Literal

from PIL import Image

ResponseStyle = Literal["vllm_omni", "sglang_diffusion", "openai_reference"]
FaultKind = Literal["none", "status", "delay", "truncated", "oversized", "malformed_json"]

# Test-only bounds: a handler never reads more than this and never waits longer.
_MAX_TEST_REQUEST_BYTES = 64 * 1024 * 1024
_HANDLER_SOCKET_TIMEOUT_SECONDS = 5.0
_SHUTDOWN_JOIN_SECONDS = 5.0


# Test assumptions that N030 does not confirm for any pinned runtime. Tests must not
# treat them as runtime facts.
UNAUTHORIZED_STATUS = 401
UNAUTHORIZED_BODY = MappingProxyType({"detail": "Invalid API key"})
UNCONFIRMED_ASSUMPTIONS = MappingProxyType(
    {
        "unauthorized_response": (
            "a wrong or missing bearer key returns HTTP 401 with a FastAPI detail body; the "
            "real status and body depend on each deployment's authentication layer"
        ),
    }
)


@dataclass(frozen=True, slots=True)
class MockRuntimeProfile:
    """Route behavior of one runtime, limited to N030's confirmed facts."""

    name: str
    response_style: ResponseStyle
    bound_fields: frozenset[str]
    mask_field: str | None
    applies_mask: bool
    max_input_images: int | None
    enforce_served_model: bool
    b64_json_only: bool
    reject_stream_true: bool


VLLM_OMNI_FLUX2_KLEIN = MockRuntimeProfile(
    name="vllm_omni",
    response_style="vllm_omni",
    bound_fields=frozenset(
        {
            "prompt",
            "model",
            "n",
            "size",
            "seed",
            "num_inference_steps",
            "guidance_scale",
            "guidance_scale_2",
            "true_cfg_scale",
            "strength",
            "negative_prompt",
            "response_format",
            "output_format",
            "background",
            "output_compression",
            "stream",
            "url",
            "url[]",
        }
    ),
    # ``mask_image``/``reference_image`` binding is unconfirmed (N030 B.1): recorded only.
    mask_field=None,
    applies_mask=False,
    max_input_images=4,
    enforce_served_model=True,
    b64_json_only=True,
    reject_stream_true=True,
)

SGLANG_DIFFUSION_QWEN_IMAGE_2_1 = MockRuntimeProfile(
    name="sglang_diffusion",
    response_style="sglang_diffusion",
    bound_fields=frozenset(
        {
            "prompt",
            "n",
            "size",
            "seed",
            "num_inference_steps",
            "guidance_scale",
            "true_cfg_scale",
            "negative_prompt",
            "response_format",
            "output_format",
            "background",
            "output_quality",
            "output_compression",
            "url",
            "url[]",
        }
    ),
    # ``mask`` is declared and never read (N030 B.1, PM addendum): accepted, no effect.
    mask_field="mask",
    applies_mask=False,
    max_input_images=None,
    enforce_served_model=False,
    b64_json_only=False,
    reject_stream_true=False,
)

OPENAI_REFERENCE = MockRuntimeProfile(
    name="openai_reference",
    response_style="openai_reference",
    bound_fields=frozenset(
        {"prompt", "model", "n", "size", "response_format", "output_format", "stream", "seed"}
    ),
    mask_field="mask",
    applies_mask=True,
    max_input_images=None,
    enforce_served_model=True,
    b64_json_only=True,
    reject_stream_true=True,
)


@dataclass(frozen=True, slots=True)
class MockFault:
    """One explicitly injected server behavior for the next matching requests."""

    kind: FaultKind = "none"
    status: int = 0
    detail: str = ""
    delay_seconds: float = 0.0
    oversized_bytes: int = 0


@dataclass(frozen=True, slots=True)
class RecordedPart:
    name: str
    filename: str | None
    content_type: str
    data: bytes


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    """One received request; image bytes stay in memory and are never logged."""

    path: str
    authorized: bool
    parts: tuple[RecordedPart, ...]

    def fields(self) -> dict[str, list[str]]:
        values: dict[str, list[str]] = {}
        for part in self.parts:
            if part.filename is None:
                values.setdefault(part.name, []).append(part.data.decode("utf-8"))
        return values

    def files(self, *names: str) -> tuple[RecordedPart, ...]:
        return tuple(
            part for part in self.parts if part.filename is not None and part.name in names
        )

    def image_parts(self) -> tuple[RecordedPart, ...]:
        return self.files("image", "image[]")


def paint_box_candidate(
    box: tuple[int, int, int, int], color: tuple[int, int, int] = (250, 10, 10)
) -> Callable[[bytes, tuple[int, int]], bytes]:
    """Return a candidate factory that edits only ``box`` of the first image."""

    def factory(source: bytes, size: tuple[int, int]) -> bytes:
        with Image.open(io.BytesIO(source)) as decoded:
            image = decoded.convert("RGB")
        if image.size != size:
            image = image.resize(size)
        x0, y0, x1, y1 = box
        for x in range(max(0, x0), min(size[0], x1)):
            for y in range(max(0, y0), min(size[1], y1)):
                image.putpixel((x, y), color)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    return factory


def echo_candidate(source: bytes, size: tuple[int, int]) -> bytes:
    """Return the first image unchanged, as a PNG of the requested size."""

    with Image.open(io.BytesIO(source)) as decoded:
        image = decoded.convert("RGB")
    if image.size != size:
        image = image.resize(size)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    mock: ImagesEditMockServer


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = _HANDLER_SOCKET_TIMEOUT_SECONDS

    def log_message(self, format: str, *args: Any) -> None:
        """Keep test output free of request lines."""

    def do_GET(self) -> None:
        self._send_json(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        mock = self.server.mock
        with mock._lock:
            mock._in_flight += 1
            mock.peak_in_flight = max(mock.peak_in_flight, mock._in_flight)
        try:
            self._handle_post(mock)
        finally:
            with mock._lock:
                mock._in_flight -= 1

    def _handle_post(self, mock: ImagesEditMockServer) -> None:
        if self.path != "/v1/images/edits":
            self._send_json(404, {"detail": "Not Found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > _MAX_TEST_REQUEST_BYTES:
            self._send_json(413, {"detail": "Request body too large"})
            return
        body = self.rfile.read(length)
        authorized = self.headers.get("Authorization") == f"Bearer {mock.expected_api_key}"
        parts = _parse_multipart(self.headers.get("Content-Type", ""), body)
        recorded = RecordedRequest(path=self.path, authorized=authorized, parts=parts)
        with mock._lock:
            mock.requests.append(recorded)
            fault = mock.next_fault()
        if not authorized:
            self._send_json(UNAUTHORIZED_STATUS, dict(UNAUTHORIZED_BODY))
            return
        if fault.kind == "status":
            self._send_json(fault.status, {"detail": fault.detail or "injected failure"})
            return
        if fault.kind == "delay":
            mock._released.wait(fault.delay_seconds)
        status, payload = mock._respond(recorded)
        if status != 200:
            self._send_json(status, payload)
            return
        if fault.kind == "oversized":
            payload["data"][0]["b64_json"] = base64.b64encode(b"\0" * fault.oversized_bytes).decode(
                "ascii"
            )
        if fault.kind == "malformed_json":
            self._send_raw(200, b'{"data": [', declared_length=None)
            return
        encoded = json.dumps(payload).encode("utf-8")
        if fault.kind == "truncated":
            self._send_raw(200, encoded[: len(encoded) // 2], declared_length=len(encoded))
            return
        self._send_raw(200, encoded, declared_length=None)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send_raw(status, json.dumps(payload).encode("utf-8"), declared_length=None)

    def _send_raw(self, status: int, body: bytes, *, declared_length: int | None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(declared_length or len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True


def _parse_multipart(content_type: str, body: bytes) -> tuple[RecordedPart, ...]:
    if not content_type.startswith("multipart/form-data"):
        return ()
    message = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + body
    )
    if not message.is_multipart():
        return ()
    parts: list[RecordedPart] = []
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not isinstance(name, str):
            continue
        payload = part.get_payload(decode=True)
        parts.append(
            RecordedPart(
                name=name,
                filename=part.get_filename(),
                content_type=part.get_content_type(),
                data=payload if isinstance(payload, bytes) else b"",
            )
        )
    return tuple(parts)


@dataclass(slots=True)
class ImagesEditMockServer:
    """One running loopback mock bound to a test-owned dummy API key."""

    profile: MockRuntimeProfile
    served_model: str
    expected_api_key: str
    candidate_factory: Callable[[bytes, tuple[int, int]], bytes] = echo_candidate
    requests: list[RecordedRequest] = field(default_factory=list)
    faults: list[MockFault] = field(default_factory=list)
    default_fault: MockFault = field(default_factory=MockFault)
    peak_in_flight: int = 0
    _in_flight: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _released: threading.Event = field(default_factory=threading.Event)
    _server: _Server | None = None
    _thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def next_fault(self) -> MockFault:
        return self.faults.pop(0) if self.faults else self.default_fault

    def start(self) -> None:
        server = _Server(("127.0.0.1", 0), _Handler)
        server.mock = self
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"images-edit-mock-{self.profile.name}",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        self._released.set()
        server, thread = self._server, self._thread
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=_SHUTDOWN_JOIN_SECONDS)
            if thread.is_alive():
                raise RuntimeError("images-edit mock did not stop within its bound")
        self._server = None
        self._thread = None

    def _respond(self, recorded: RecordedRequest) -> tuple[int, dict[str, Any]]:
        profile = self.profile
        fields = recorded.fields()
        images = recorded.image_parts()
        if not images:
            return 422, {"detail": "Either image or url must be provided"}
        if "prompt" not in fields:
            return 422, {"detail": "prompt is required"}
        if profile.enforce_served_model and fields.get("model", [self.served_model])[0] != (
            self.served_model
        ):
            return 400, {"detail": "The model does not exist."}
        if profile.b64_json_only and fields.get("response_format", ["b64_json"])[0] != ("b64_json"):
            return 400, {"detail": "Only response_format 'b64_json' is supported now."}
        if profile.reject_stream_true and fields.get("stream", ["false"])[0] == "true":
            return 400, {"detail": "Streaming is not supported for this model."}
        if profile.max_input_images is not None and len(images) > profile.max_input_images:
            return 400, {
                "detail": (
                    f"Received {len(images)} input images. At most "
                    f"{profile.max_input_images} images are supported by this model."
                )
            }
        if "seed" in fields:
            try:
                int(fields["seed"][0])
            except ValueError:
                return 422, {"detail": "seed must be an integer"}
        try:
            with Image.open(io.BytesIO(images[0].data)) as decoded:
                decoded.load()
                source_size = decoded.size
        except OSError:
            return 400, {"detail": "Failed to decode input image"}
        if profile.applies_mask and profile.mask_field is not None:
            masks = recorded.files(profile.mask_field)
            if masks and not _valid_alpha_mask(masks[0].data, source_size):
                return 400, {"detail": "Invalid mask image"}
        size = source_size
        requested = fields.get("size", [None])[0]
        if requested and requested != "auto":
            width, _, height = requested.partition("x")
            size = (int(width), int(height))
        candidate = self.candidate_factory(images[0].data, size)
        return 200, _response_payload(
            profile.response_style,
            base64.b64encode(candidate).decode("ascii"),
            size=size,
            output_format=fields.get("output_format", ["png"])[0],
        )

    def unbound_fields(self, recorded: RecordedRequest) -> set[str]:
        """Return received part names that this runtime's route does not declare."""

        declared = set(self.profile.bound_fields) | {"image", "image[]"}
        if self.profile.mask_field is not None:
            declared.add(self.profile.mask_field)
        return {part.name for part in recorded.parts} - declared


def _valid_alpha_mask(data: bytes, size: tuple[int, int]) -> bool:
    try:
        with Image.open(io.BytesIO(data)) as decoded:
            decoded.load()
            if decoded.format != "PNG" or decoded.mode != "RGBA" or decoded.size != size:
                return False
            colors = decoded.getchannel("A").getcolors(maxcolors=3)
    except OSError:
        return False
    return colors is not None and all(value in {0, 255} for _, value in colors)


def _response_payload(
    style: ResponseStyle, b64_json: str, *, size: tuple[int, int], output_format: str
) -> dict[str, Any]:
    created = int(time.time())
    if style == "vllm_omni":
        return {
            "created": created,
            "data": [{"b64_json": b64_json, "url": None, "revised_prompt": None}],
            "output_format": output_format,
            "size": f"{size[0]}x{size[1]}",
        }
    if style == "sglang_diffusion":
        return {
            "id": "test-owned-edit-id",
            "created": created,
            "data": [
                {
                    "b64_json": b64_json,
                    "url": None,
                    "revised_prompt": None,
                    "file_path": None,
                    "resize": None,
                }
            ],
            "peak_memory_mb": 0.0,
            "inference_time_s": 0.0,
            "usage": {
                "prompt_tokens": 0,
                "total_tokens": 0,
                "completion_tokens": 0,
                "prompt_tokens_details": {"cached_tokens": 0},
                "reasoning_tokens": 0,
                "image_count": 1,
            },
        }
    return {"created": created, "data": [{"b64_json": b64_json}]}


@contextmanager
def running_mock(
    profile: MockRuntimeProfile,
    *,
    served_model: str,
    expected_api_key: str,
    candidate_factory: Callable[[bytes, tuple[int, int]], bytes] = echo_candidate,
) -> Iterator[ImagesEditMockServer]:
    """Run one mock for the duration of a ``with`` block and always stop it."""

    mock = ImagesEditMockServer(
        profile=profile,
        served_model=served_model,
        expected_api_key=expected_api_key,
        candidate_factory=candidate_factory,
    )
    mock.start()
    try:
        yield mock
    finally:
        mock.close()
