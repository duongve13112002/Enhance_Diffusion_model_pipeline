"""Text-to-image and edits, with a soft mask or none, through the hosted OpenAI Images API.

One call sends one registered job to one destination with one model. Every refusal that can be
decided locally happens before the ledger debit, the debit is committed before the send, and a
failure is always a typed ``OpenAIImageError``. The hosted service takes no seed, strength, steps
or guidance, so a candidate is evidence of its own bytes and never a replayable result.

``python -m image_correction.openai_image_backend`` drafts and sends the registered smoke jobs.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import ssl
import threading
import time
import warnings
import zlib
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, get_args
from uuid import uuid4
from weakref import WeakValueDictionary

import httpx2
import openai
from openai._base_client import make_request_options
from openai._response import (
    AsyncAPIResponse,
    AsyncResponseContextManager,
    async_to_streamed_response_wrapper,
)
from openai.types import ImagesResponse
from PIL import Image, ImageDraw, ImageMode

from .editor_reference_transfer import ConsentedReference, fit_editor_references
from .editor_source_media import SourceOrientationRecord, orient_edit_source, validate_edit_support
from .image_headers import read_encoded_image_header, read_image_orientation, read_webp_canvas_size
from .image_transfer import ImageTransferRecord
from .openai_image_ledger import (
    DispatchDeadlineError,
    DuplicateAttemptError,
    JobCapError,
    LedgerError,
    OpenAIImageLedger,
    WindowExhaustedError,
)
from .openai_image_settings import (
    GENERATION_OPERATIONS,
    MANIFEST_SCHEMA,
    MEDIA_TYPES,
    REFERENCE_GENERATION,
    AssetGrant,
    ImageGrant,
    OpenAIImageSettings,
    Operation,
    ReferenceGrantRight,
    data_url_characters,
)
from .openai_images_editor import encode_route_mask
from .openai_transport_safety import reject_ambient_openai_configuration
from .openai_vlm_provider import _document, openai_client, retry_at
from .openai_vlm_settings import SDK_VERSION
from .outbound_tls import client_verify, resolve_ca_bundle
from .paths import ProjectPaths, resolved_path_key
from .resources import run_non_abandonable_thread
from .route_a_credential_shape import contains_key, fold, secret_value_shaped
from .safe_artifact_io import read_at_most, require_safe_project_artifact_path
from .secrets import SecretLoader
from .sqlite_driver import SqliteConnection
from .wait_limits import bounded_wait

if TYPE_CHECKING:
    from .config import RuntimeSettings

# Protocol-bound: the two endpoint paths below the API base.
_PATHS: Final = {"generate": "/images/generations", "edit": "/images/edits"}
# Protocol-bound parser limit of an error body. Only its short structured fields are kept.
MAX_ERROR_BYTES: Final = 65_536
_ERROR_FIELD: Final = re.compile(r"[A-Za-z0-9_.\[\]-]{1,64}")
# Protocol-bound codes: the image guide's moderation refusal, the SDK's rate limit code and the
# code of an account without credit.
_MODERATION_CODE: Final = "moderation_blocked"
_RATE_LIMIT_CODE: Final = "rate_limit_exceeded"
_QUOTA_CODE: Final = "insufficient_quota"
# Protocol-bound: where the three output formats keep text. JPEG: COM, APP1 (EXIF, XMP) and
# APP13 (IPTC). Every other block is only searched as bytes.
_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_PNG_METADATA: Final = frozenset({b"tEXt", b"zTXt", b"iTXt", b"iCCP", b"eXIf"})
_JPEG_METADATA: Final = frozenset({b"\xfe", b"\xe1", b"\xed"})
_WEBP_METADATA: Final = frozenset({b"EXIF", b"XMP "})
# Protocol-bound parser limit of the text in one picture. Pillow inflates no larger text chunk.
_MAX_METADATA_BYTES: Final = 1_048_576
# Bytes searched at a time, so that a search never copies a whole picture. It changes no result.
_SCAN_STEP: Final = 1_048_576
# Artifact-bound: host bytes per pixel while Pillow 12.3 decodes. It stores every mode of more than
# one band in 4 bytes. A WebP exists as two canvases, a frame and an image of that size.
_BANDS_PIXEL_BYTES: Final = 4
_WEBP_PIXEL_BYTES: Final = 16
# Artifact-bound: a one-byte mask also exists as a grey copy, an alpha band and an RGBA picture.
_MASK_COPIES: Final = 7


class ImageCode(StrEnum):
    """Every way an image call can end other than with a candidate."""

    DISABLED = "disabled"
    SETUP_REFUSED = "setup_refused"
    BUSY = "busy"
    FORBIDDEN = "forbidden"
    UNSUPPORTED = "unsupported"
    REFERENCES_UNSUPPORTED = "references_unsupported"
    REFERENCE_SOURCE_REQUIRED = "reference_source_required"
    REFERENCE_JOB_UNBOUND = "reference_job_unbound"
    USER_REFERENCE_CONSENT_REQUIRED = "user_reference_consent_required"
    STORE_REFERENCE_NOT_GRANTED = "store_reference_not_granted"
    REFERENCE_ORIGINAL_MISMATCH = "reference_original_mismatch"
    REFERENCE_UNFIT = "reference_unfit"
    INPUT_INVALID = "input_invalid"
    MEMORY_BUDGET_EXCEEDED = "memory_budget_exceeded"
    SIZE_UNSUPPORTED = "size_unsupported"
    WINDOW_EXHAUSTED = "window_exhausted"
    JOB_CAP_EXHAUSTED = "job_cap_exhausted"
    ALREADY_ATTEMPTED = "already_attempted"
    LEDGER_REFUSED = "ledger_refused"
    MODERATION_BLOCKED = "moderation_blocked"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    VERIFICATION_REQUIRED = "verification_required"
    CREDENTIAL_REJECTED = "credential_rejected"
    PERMISSION_DENIED = "permission_denied"
    MODEL_UNAVAILABLE = "model_unavailable"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    SIZE_REJECTED = "size_rejected"
    REQUEST_REJECTED = "request_rejected"
    PROVIDER_FAILED = "provider_failed"
    RESPONSE_INVALID = "response_invalid"
    CREDENTIAL_IN_IMAGE = "credential_in_image"


@dataclass(frozen=True, slots=True)
class ProviderDiagnostic:
    """Bounded structured fields of a provider reply. Free text is never kept."""

    status: int | None = None
    error_type: str | None = None
    error_code: str | None = None
    error_param: str | None = None
    reported_model: str | None = None
    request_id_sha256: str | None = None


class OpenAIImageError(RuntimeError):
    """A typed ending. ``dispatched`` with ``TIMED_OUT`` means the provider may have billed."""

    def __init__(
        self,
        code: ImageCode,
        *,
        debits: int = 0,
        dispatched: bool = False,
        diagnostic: ProviderDiagnostic | None = None,
        raw_reply: bytes | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.debits = debits
        self.dispatched = dispatched
        self.diagnostic = diagnostic
        # An unverified paid reply, kept so that a refused echo does not lose the evidence. It is
        # absent when it holds the credential or is not readable enough to rule that out.
        self.raw_reply = raw_reply


class _StopError(Exception):
    """Ends one attempt. ``run`` adds the debit state and raises the public error."""

    def __init__(
        self,
        code: ImageCode,
        diagnostic: ProviderDiagnostic | None = None,
        *,
        retry_target: float | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.diagnostic = diagnostic
        self.retry_target = retry_target


@dataclass(frozen=True, slots=True)
class ImageRequest:
    """One registered job. ``transfer_opt_in`` is asked again right before the bytes leave."""

    job_id: str
    operation: Operation
    # The exact wire text.
    prompt: str = field(repr=False)
    source: bytes | None = field(default=None, repr=False)
    references: tuple[bytes, ...] = field(default=(), repr=False)
    # The project's support mask, white where the edit may happen. The wire form is its inverse.
    mask: bytes | None = field(default=None, repr=False)
    transfer_opt_in: Callable[[], bool] | None = None
    # The user's own prompt, which the grant names. ``None`` when it is sent unchanged.
    original_prompt: str | None = field(default=None, repr=False)
    # A requested generation size. ``None`` takes the profile's.
    size: tuple[int, int] | None = None
    # The caller has proven that the source is a candidate of the project's own generation leg.
    generated_source: bool = False
    # Calls this live job has already made. A restarted job starts at zero and is refused.
    prior_debits: int = 0
    # The job's durable cancellation. It may block, so it is asked in a thread, before every debit
    # including each retry and once more between the debit and the send.
    cancelled: Callable[[], bool] | None = None
    # A stop known to the running event loop. It must not block: it is asked right at the handoff.
    stopped: Callable[[], bool] | None = None
    # Told the job's debits after each commit, and of each request handed to the transport. A
    # caller that is cancelled later still knows both.
    on_debit: Callable[[int], None] | None = None
    on_dispatch: Callable[[], None] | None = None
    on_edit_media_dispatch: (
        Callable[[SourceOrientationRecord | None, tuple[ImageTransferRecord, ...]], None] | None
    ) = None
    reference_rights: tuple[ReferenceGrantRight, ...] = ()
    reference_authorization: Callable[[], ImageCode | None] | None = None
    deadline_monotonic: float | None = None


@dataclass(frozen=True, slots=True)
class SentImage:
    role: str
    sha256: str
    media_type: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class ImageEvidence:
    """What was asked, sent and received. There is no seed field because none exists."""

    endpoint: str
    requested_model: str
    reported_model: str | None
    operation: str
    job_id: str
    parent_id: str
    authorizing_decision: str
    arm_id: str
    profile_sha256: str
    manifest_sha256: str
    sdk_version: str
    call_id: str
    debits: int
    prompt_sha256: str
    sent_images: tuple[SentImage, ...]
    request_sha256: str
    response_sha256: str
    request_id_sha256: str | None
    candidate_sha256: str
    candidate_media_type: str
    width: int
    height: int
    revised_prompt_sha256: str | None
    usage: Mapping[str, int]
    elapsed_seconds: float
    seeded: bool = False
    # ``prompt_sha256`` is the user's prompt and this is the text that was sent.
    wire_prompt_sha256: str | None = None
    # The project mask behind the sent soft mask. The provider may still change pixels outside it.
    support_mask_sha256: str | None = None
    source_orientation: SourceOrientationRecord | None = None
    reference_transfers: tuple[ImageTransferRecord, ...] = ()

    def as_record(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.source_orientation is None:
            payload.pop("source_orientation")
        if not self.reference_transfers:
            payload.pop("reference_transfers")
        return payload


@dataclass(frozen=True, slots=True)
class ImageCandidate:
    data: bytes = field(repr=False)
    evidence: ImageEvidence


@dataclass(frozen=True, slots=True)
class _Prepared:
    grant: ImageGrant
    path: str
    body: dict[str, Any] = field(repr=False)
    images: tuple[SentImage, ...]
    width: int
    height: int
    source_orientation: SourceOrientationRecord | None
    reference_transfers: tuple[ImageTransferRecord, ...]


@dataclass(frozen=True, slots=True)
class _EditMedia:
    urls: list[str] = field(repr=False)
    images: tuple[SentImage, ...]
    orientation: SourceOrientationRecord | None = None
    references: tuple[ImageTransferRecord, ...] = ()
    mask_url: str | None = field(default=None, repr=False)


@dataclass(slots=True)
class _Wire:
    """Mutable state of one attempt, readable after a cancellation."""

    call_id: str
    debited: bool = False
    sent: bool = False
    request_sha256: str = ""
    request_id_sha256: str | None = None


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _error_field(value: object) -> str | None:
    return value if isinstance(value, str) and _ERROR_FIELD.fullmatch(value) else None


@dataclass(frozen=True, slots=True)
class _Screen:
    """Finds the key, or any ``minimum`` consecutive characters of it, in what a provider sent.

    Case never matters. Text is also searched in its folded form, which undoes escapes, dash
    variants and invisible characters. A key shorter than ``minimum`` is searched as a whole.
    """

    key: str = field(repr=False)
    minimum: int

    def _parts(self, known: str) -> list[str]:
        size = min(self.minimum, len(known))
        return [known[at : at + size] for at in range(len(known) - size + 1)]

    def in_text(self, text: str) -> bool:
        """Also true for the shape of another credential."""
        forms = (
            (self.key.lower(), text.lower()),
            (fold(self.key, keep_space=False), fold(text, keep_space=False)),
        )
        return secret_value_shaped(text) or any(
            part in form for known, form in forms for part in self._parts(known)
        )

    def in_bytes(self, data: bytes) -> bool:
        """Without its NUL bytes, UTF-16 and UTF-32 text reads like plain text."""
        parts = [part.encode() for part in self._parts(self.key.lower())]
        overlap = 4 * len(parts[0])
        for start in range(0, len(data), _SCAN_STEP):
            window = data[start : start + _SCAN_STEP + overlap].replace(b"\0", b"").lower()
            if any(part in window for part in parts):
                return True
        return False

    def in_picture(self, data: bytes) -> bool:
        """Raise ``ValueError`` when the metadata cannot be read far enough to rule it out."""
        return self.in_bytes(data) or any(
            self.in_bytes(block)
            or any(self.in_text(block.decode(codec, "replace")) for codec in ("utf-8", "latin-1"))
            for block in _metadata_blocks(data)
        )

    def clean(self, value: str | None) -> str | None:
        return None if value is None or self.in_text(value) else value


def _is_webp(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _is_picture(data: bytes) -> bool:
    return data.startswith((_PNG_SIGNATURE, b"\xff\xd8\xff")) or _is_webp(data)


def _metadata_blocks(data: bytes) -> list[bytes]:
    """The text blocks of a PNG, JPEG or WebP picture, inflated where the format packs them.

    A picture that ends early yields what is there. Packed text that does not inflate completely,
    or more text than the parser limit, is a ``ValueError``.
    """
    blocks: list[bytes] = []
    left = _MAX_METADATA_BYTES

    def add(*parts: bytes) -> None:
        nonlocal left
        for part in parts:
            left -= len(part)
            if left < 0:
                raise ValueError("too much picture metadata")
            blocks.append(part)

    def inflate(packed: bytes) -> bytes:
        stream = zlib.decompressobj()
        try:
            plain = stream.decompress(packed, left + 1)
        except zlib.error:
            raise ValueError("damaged picture metadata") from None
        if not stream.eof or stream.unused_data:
            raise ValueError("incomplete picture metadata")
        return plain

    if data.startswith(_PNG_SIGNATURE):
        offset = len(_PNG_SIGNATURE)
        while offset < len(data):
            length = int.from_bytes(data[offset : offset + 4], "big")
            kind = data[offset + 4 : offset + 8]
            if kind in _PNG_METADATA:
                name, _, rest = data[offset + 8 : offset + 8 + length].partition(b"\0")
                if kind in {b"zTXt", b"iCCP"}:
                    rest = inflate(rest[1:])
                elif kind == b"iTXt":
                    packed = rest[:1] != b"\0"
                    language, _, rest = rest[2:].partition(b"\0")
                    translated, _, rest = rest.partition(b"\0")
                    rest = inflate(rest) if packed else rest
                    add(language, translated)
                add(name, rest)
                if name.startswith(b"Raw profile type"):
                    # A profile name, its length and the profile itself as hexadecimal lines.
                    for digits in rest.split(maxsplit=2)[2:]:
                        add(bytes.fromhex(digits.decode("ascii")))
            offset += length + 12
    elif data.startswith(b"\xff\xd8"):
        offset = 2
        # Segments up to the first scan. Nothing in a JPEG is packed, so the rest is plain bytes.
        while data[offset : offset + 1] == b"\xff" and data[offset + 1 : offset + 2] != b"\xda":
            marker = data[offset + 1 : offset + 2]
            if marker == b"\xff":
                offset += 1
                continue
            length = int.from_bytes(data[offset + 2 : offset + 4], "big")
            if marker in _JPEG_METADATA:
                add(data[offset + 4 : offset + 2 + length])
            offset += 2 + length
    elif _is_webp(data):
        offset = 12
        while offset < len(data):
            length = int.from_bytes(data[offset + 4 : offset + 8], "little")
            if data[offset : offset + 4] in _WEBP_METADATA:
                add(data[offset + 8 : offset + 8 + length])
            offset += 8 + length + length % 2
    return blocks


def _base64_bytes(text: str) -> bytes:
    """What ``text`` holds as base64, alone or in a data URL, or nothing when it is not base64."""
    packed = "".join(text.split())
    if packed.startswith("data:"):
        packed = packed.partition(",")[2]
    packed = packed.replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(packed[: len(packed) // 4 * 4], validate=True)
    except ValueError:
        return b""


def _storable_reply(raw: bytes, screen: _Screen) -> bytes | None:
    """``raw`` when it is readable JSON whose text and images are free of the credential."""
    images: list[bytes] = []

    def without_images(value: Any) -> Any:
        if isinstance(value, dict):
            return {name: without_images(item) for name, item in value.items()}
        if isinstance(value, list):
            return [without_images(item) for item in value]
        if isinstance(value, str) and (data := _base64_bytes(value)):
            images.append(data)
            # The encoded text of a picture is no prose, and the raw search has covered it.
            return None if _is_picture(data) else value
        return value

    if screen.in_bytes(raw):
        return None
    try:
        document = without_images(_document(b'{"reply":' + raw + b"}"))
        if screen.in_text(json.dumps(document, ensure_ascii=False)):
            return None
        return None if any(screen.in_picture(data) for data in images) else raw
    except ValueError:
        return None


def _may_have_more_scans(data: bytes, bands: int) -> bool:
    """Whether a JPEG decoder may keep the coefficients of the whole picture.

    It does when the first scan leaves out a component. A file that is not read cleanly up to its
    first scan, or that holds the bytes of a further one, counts as such a picture.
    """
    offset = 2
    while data[offset : offset + 1] == b"\xff":
        marker = data[offset + 1 : offset + 2]
        if marker == b"\xff":
            offset += 1
            continue
        if marker == b"\xda":
            return (
                data[offset + 4 : offset + 5] != bytes([bands])
                or data.find(b"\xff\xda", offset + 2) != -1
            )
        offset += 2 + int.from_bytes(data[offset + 2 : offset + 4], "big")
    return True


def _decoded_bytes(data: bytes) -> int:
    """Host memory that decoding ``data`` takes, read from its header without decoding it."""
    if _is_webp(data):
        # Opening a WebP already allocates its canvases, so the container is read here instead.
        width, height = read_webp_canvas_size(data)
        return width * height * _WEBP_PIXEL_BYTES + len(data)
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as opened:
        bands = len(opened.getbands())
        # A type string such as ``<u2`` ends with the bytes of one sample.
        sample = int(ImageMode.getmode(opened.mode).typestr[2:])
        pixel = sample if bands == 1 else _BANDS_PIXEL_BYTES
        if opened.info.get("progressive") or (
            opened.format == "JPEG" and _may_have_more_scans(data, bands)
        ):
            # The decoder keeps a 16-bit coefficient per band until the last scan.
            pixel += 2 * bands
        return opened.width * opened.height * pixel


def _decodes_upright(data: bytes) -> bool:
    """Decode every pixel or raise. The caller has already bounded the declared pixel count."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        # ``load`` skips the chunk checksums of a PNG. ``verify`` reads them and closes the file.
        with Image.open(io.BytesIO(data)) as checked:
            checked.verify()
        with Image.open(io.BytesIO(data)) as opened:
            upright = read_image_orientation(data, opened) == 1
            opened.load()
    return upright


def _request_id(response: httpx2.Response) -> str | None:
    value = response.headers.get("x-request-id")
    return None if value is None else _digest(value.encode())


def read_error(raw: bytes) -> dict[str, str | None]:
    """The structured fields of an error body, or none of them when it is not the known shape."""
    try:
        error = _document(raw).get("error")
    except ValueError:
        error = None
    known = error if isinstance(error, dict) else {}
    return {name: _error_field(known.get(name)) for name in ("type", "code", "param")}


def classify_rejection(
    status: int, error: Mapping[str, str | None], verification_codes: Sequence[str]
) -> ImageCode:
    """Map a non-200 reply. An unknown combination gets the plain code of its status class."""
    code = error["code"]
    if 400 <= status < 500 and code == _MODERATION_CODE:
        return ImageCode.MODERATION_BLOCKED
    if status in {400, 403} and code is not None and code in verification_codes:
        return ImageCode.VERIFICATION_REQUIRED
    if status == 400 and error["param"] == "size":
        return ImageCode.SIZE_REJECTED
    if status == 429 and _QUOTA_CODE in (code, error["type"]):
        return ImageCode.QUOTA_EXHAUSTED
    by_status = {
        401: ImageCode.CREDENTIAL_REJECTED,
        403: ImageCode.PERMISSION_DENIED,
        404: ImageCode.MODEL_UNAVAILABLE,
        429: ImageCode.RATE_LIMITED,
    }
    if status in by_status:
        return by_status[status]
    return ImageCode.REQUEST_REJECTED if 400 <= status < 500 else ImageCode.PROVIDER_FAILED


async def _bounded(chunks: AsyncIterator[bytes], limit: int) -> bytes | None:
    data = bytearray()
    async for chunk in chunks:
        if len(data) + len(chunk) > limit:
            return None
        data.extend(chunk)
    return bytes(data)


def _counts(usage: object) -> dict[str, int]:
    """Flat, non-negative token counts. An absent or odd usage block is reported as empty."""
    if not isinstance(usage, dict):
        return {}
    found = {k: usage.get(k) for k in ("input_tokens", "output_tokens", "total_tokens")}
    for side in ("input", "output"):
        details = usage.get(f"{side}_tokens_details")
        if isinstance(details, dict):
            for kind in ("image", "text"):
                found[f"{side}_{kind}_tokens"] = details.get(f"{kind}_tokens")
    return {k: v for k, v in found.items() if type(v) is int and v >= 0}


def _require_time(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise _StopError(ImageCode.TIMED_OUT)


# The check that the ledger write of the running thread still has to pass.
_LAST_CHECK: ContextVar[Callable[[], None] | None] = ContextVar("last_check", default=None)


class CheckedImageLedger(OpenAIImageLedger):
    """The image ledger with one last check per write, made once the write lock is held.

    Neither the row nor the witness file is written at that point, so a check that raises costs
    nothing and no committed debit ever has to be returned.
    """

    @contextmanager
    def last_check(self, check: Callable[[], None]) -> Iterator[None]:
        token = _LAST_CHECK.set(check)
        try:
            yield
        finally:
            _LAST_CHECK.reset(token)

    @contextmanager
    def _transaction(self) -> Iterator[SqliteConnection]:
        with super()._transaction() as db:
            check = _LAST_CHECK.get()
            if check is not None:
                check()
            yield db


class _Slots:
    """The request and queue limits of one backend, shared by every event loop that uses it."""

    def __init__(self, capacity: int, queue: int) -> None:
        self._lock = threading.Lock()
        self._capacity = self._free = capacity
        self._queue = queue
        self._waiting: deque[tuple[asyncio.AbstractEventLoop, asyncio.Future[None]]] = deque()

    @property
    def idle(self) -> bool:
        with self._lock:
            return self._free == self._capacity and not self._waiting

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        with self._lock:
            if self._free > 0:
                self._free -= 1
                return
            if len(self._waiting) >= self._queue:
                raise OpenAIImageError(ImageCode.BUSY)
            waiter = (loop, loop.create_future())
            self._waiting.append(waiter)
        try:
            await waiter[1]
        except asyncio.CancelledError:
            with self._lock:
                handed_over = waiter not in self._waiting
                if not handed_over:
                    self._waiting.remove(waiter)
            if handed_over:
                self.release()
            raise

    def release(self) -> None:
        """Hand the slot to the first waiter whose loop still runs, or free it."""

        def grant(future: asyncio.Future[None]) -> None:
            if not future.done():
                future.set_result(None)

        with self._lock:
            while self._waiting:
                loop, future = self._waiting.popleft()
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(grant, future)
                    return
            self._free += 1


class OpenAIImageBackend:
    """The adapter of one enabled ``openai_image`` profile block."""

    def __init__(
        self,
        settings: OpenAIImageSettings,
        ledger: CheckedImageLedger,
        loader: SecretLoader,
        *,
        key_file: str,
        verify: ssl.SSLContext | bool,
        reference_generation_qualified: bool = False,
    ) -> None:
        self.settings = settings
        self.ledger = ledger
        self._loader = loader
        self._key_file = key_file
        self._verify = verify
        self._slots = _Slots(settings.max_in_flight, settings.max_queue)
        self.reference_generation_limit = settings.reference_generation_limit(
            qualified=reference_generation_qualified
        )

    @classmethod
    def from_settings(cls, settings: RuntimeSettings, paths: ProjectPaths) -> OpenAIImageBackend:
        """Compose the backend, or refuse before a ledger or key is touched."""
        block = settings.openai_image
        if block is None or block.mode == "disabled":
            raise OpenAIImageError(ImageCode.DISABLED)
        if settings.policy.allow_cloud is not True or settings.loopback_test_security is not None:
            raise OpenAIImageError(ImageCode.FORBIDDEN)
        # ``credential_ref`` is limited to blocks whose key is an OpenAI key. A block that
        # talks to a compatible server holds that server's key, which must not go to OpenAI.
        owner = getattr(settings, block.credential_ref)
        if (
            owner is None
            or owner.api_key_file is None
            or owner.base_url != block.endpoint
            or resolved_path_key(paths.resolve(owner.ledger.path))
            == resolved_path_key(paths.resolve(block.ledger.path))
        ):
            raise OpenAIImageError(ImageCode.SETUP_REFUSED)
        try:
            verify = client_verify(resolve_ca_bundle(paths, owner.tls_ca_bundle_file))
            qualified = block.reference_generation_qualified(paths)
            ledger = CheckedImageLedger(paths, block)
        except LedgerError:
            raise OpenAIImageError(ImageCode.LEDGER_REFUSED) from None
        except (ValueError, OSError):
            raise OpenAIImageError(ImageCode.SETUP_REFUSED) from None
        return cls(
            block,
            ledger,
            SecretLoader(paths),
            key_file=owner.api_key_file,
            verify=verify,
            reference_generation_qualified=qualified,
        )

    @classmethod
    def shared(cls, settings: RuntimeSettings, paths: ProjectPaths) -> OpenAIImageBackend:
        """The one live backend of this profile, so the generator and the editor of a process
        share its request, queue and memory limits."""
        key = (str(paths.root), _digest(settings.model_dump_json().encode("utf-8")))
        with _SHARED_LOCK:
            backend = _SHARED.get(key)
            if backend is None:
                backend = _SHARED[key] = cls.from_settings(settings, paths)
            return backend

    async def remaining(self) -> int:
        """How many calls the window still allows. Advisory: the debit is the authority."""
        return await asyncio.to_thread(self.ledger.remaining)

    def _opted_in(self, request: ImageRequest) -> bool:
        return (
            self.settings.image_transfer_policy == "per_job_opt_in"
            and request.transfer_opt_in is not None
            and request.transfer_opt_in() is True
        )

    def registered(self, operation: str, original_prompt: str) -> ImageGrant | None:
        """The job registered for a user prompt, or ``None``. It proves nothing about images."""
        mode = "generate" if operation in GENERATION_OPERATIONS else "edit"
        try:
            return self.ledger.jobs.get((mode, _digest(original_prompt.encode("utf-8"))))
        except UnicodeEncodeError:
            return None

    def _grant(self, request: ImageRequest) -> ImageGrant:
        """The registered job with this exact user prompt and operation."""
        original = request.prompt if request.original_prompt is None else request.original_prompt
        try:
            request.prompt.encode("utf-8")
            original.encode("utf-8")
        except (UnicodeEncodeError, AttributeError):
            raise _StopError(ImageCode.INPUT_INVALID) from None
        if not request.prompt.strip() or len(request.prompt) > self.settings.max_prompt_chars:
            raise _StopError(ImageCode.INPUT_INVALID)
        grant = self.registered(request.operation, original)
        if (
            grant is None
            or grant.job_id != request.job_id
            or grant.operation != request.operation
            or grant.operation not in self.settings.model.operations
        ):
            raise _StopError(ImageCode.FORBIDDEN)
        return grant

    def _require_transfer(self, request: ImageRequest) -> None:
        if request.operation == REFERENCE_GENERATION:
            check = request.reference_authorization
            code = ImageCode.REFERENCE_JOB_UNBOUND if check is None else check()
            if code is not None:
                raise _StopError(code)
        elif not self._opted_in(request):
            raise _StopError(ImageCode.FORBIDDEN)

    def _covers(
        self, request: ImageRequest, grant: ImageGrant, asset: AssetGrant, digest: str
    ) -> bool:
        """Whether the consent of ``asset`` is for the picture with this digest."""
        if asset.sha256 == digest:
            return True
        if asset.role != "source":
            return False
        if request.prior_debits > 0 and self.ledger.made(grant.job_id, digest):
            # A later step of the same job edits what the provider itself returned for it.
            return True
        if asset.rights != "generated" or request.generated_source is not True:
            return False
        # Another generator's candidate has no row here, so the caller's proof stands alone. A
        # registered parent has one, and only its picture is linked.
        return grant.parent_id == grant.job_id or self.ledger.made(grant.parent_id, digest)

    def _wire_mask(self, mask: bytes, source: SentImage) -> tuple[str, SentImage]:
        """The soft mask as the endpoint reads it: transparent where the edit may happen."""
        try:
            if source.media_type != "image/png":
                raise ValueError("the source and its mask must have one format")
            wire = encode_route_mask(
                mask, encoding="openai_alpha", width=source.width, height=source.height
            )
            if len(wire) > self.settings.max_mask_bytes:
                raise ValueError("oversized mask")
        except Exception:
            raise _StopError(ImageCode.INPUT_INVALID) from None
        url = f"data:image/png;base64,{base64.b64encode(wire).decode('ascii')}"
        return url, SentImage("mask", _digest(wire), "image/png", source.width, source.height)

    def _data_urls(
        self, request: ImageRequest, grant: ImageGrant, body: Mapping[str, Any]
    ) -> _EditMedia:
        """Check every image against its own consent and decode it before any is encoded."""
        settings = self.settings
        supplied = (() if request.source is None else (request.source,)) + request.references
        reference_generation = request.operation == REFERENCE_GENERATION
        invalid_media = (
            ImageCode.REFERENCE_UNFIT if reference_generation else ImageCode.INPUT_INVALID
        )
        if supplied:
            self._require_transfer(request)
        if any(type(data) is not bytes or not data for data in supplied):
            raise _StopError(invalid_media)
        if (
            request.source is not None and len(request.source) > settings.max_input_image_bytes
        ) or sum(map(len, request.references)) > settings.reference_transfer.max_original_bytes:
            raise _StopError(invalid_media)
        mask = request.mask
        if mask is not None and (
            type(mask) is not bytes or not 0 < len(mask) <= settings.max_mask_bytes
        ):
            raise _StopError(ImageCode.INPUT_INVALID)
        digests = [_digest(data) for data in supplied]
        if len(digests) != len(grant.assets) or not all(
            self._covers(request, grant, asset, digest)
            for asset, digest in zip(grant.assets, digests, strict=True)
        ):
            raise _StopError(
                ImageCode.REFERENCE_ORIGINAL_MISMATCH
                if reference_generation
                else ImageCode.FORBIDDEN
            )
        if reference_generation and request.reference_rights != tuple(
            asset.rights for asset in grant.assets
        ):
            raise _StopError(ImageCode.REFERENCE_JOB_UNBOUND)
        try:
            decoded = sum(_decoded_bytes(data) for data in supplied)
            if mask is not None:
                decoded += _MASK_COPIES * _decoded_bytes(mask)
        except Exception:  # Pillow reports damaged files with unrelated exception types.
            raise _StopError(invalid_media) from None
        if not settings.admits_inputs(decoded):
            raise _StopError(ImageCode.MEMORY_BUDGET_EXCEEDED)
        if not supplied:
            return _EditMedia([], ())
        source_count = int(request.source is not None)
        source = None
        orientation = None
        source_image = None
        mask_url, sent_mask = None, None
        try:
            empty_slots = {
                **body,
                "images": [{"image_url": ""} for _ in supplied],
                "store": False,
            }
            if request.source is not None:
                source = orient_edit_source(
                    request.source,
                    settings.edit_source_orientation,
                    max_image_pixels=settings.max_input_pixels,
                )
                orientation = source.record
                # Both edit canvas rules require the uploaded and displayed dimensions to agree.
                if orientation.sent_size != orientation.displayed_size:
                    raise _StopError(ImageCode.INPUT_INVALID)
                width, height = orientation.displayed_size
                empty_slots["size"] = f"{width}x{height}"
                source_image = SentImage(
                    "source", orientation.sent_sha256, source.media_type, *orientation.sent_size
                )
                if mask is not None:
                    validate_edit_support(
                        mask, orientation, max_image_pixels=settings.max_input_pixels
                    )
                    mask_url, sent_mask = self._wire_mask(mask, source_image)
            if mask_url is not None:
                empty_slots["mask"] = {"image_url": ""}
            # The pinned httpx2 JSON encoder uses compact UTF-8 and leaves Unicode unescaped.
            fixed_wire_bytes = len(
                json.dumps(empty_slots, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
            if source is not None:
                fixed_wire_bytes += data_url_characters(source.media_type, len(source.data))
            fixed_wire_bytes += 0 if mask_url is None else len(mask_url)
            # Bound MIME prefix and incomplete base64 group independently for every reference.
            reference_overhead = len(request.references) * max(
                data_url_characters(kind, 1) for kind in settings.input_formats
            )
            wire_room = settings.max_request_bytes - fixed_wire_bytes - reference_overhead
            fitted = fit_editor_references(
                tuple(
                    ConsentedReference(data, digest)
                    for data, digest in zip(request.references, digests[source_count:], strict=True)
                ),
                settings.reference_transfer,
                destination_image_bytes=settings.max_input_image_bytes,
                destination_set_bytes=wire_room // 4 * 3,
                destination_pixels=settings.max_input_pixels,
                destination_edge=settings.model.limits.max_edge,
            )
            supplied = (() if source is None else (source.data,)) + tuple(
                item.data for item in fitted
            )
            if not settings.admits_inputs(
                sum(_decoded_bytes(data) for data in supplied)
                + (0 if mask is None else _MASK_COPIES * _decoded_bytes(mask))
            ):
                raise _StopError(ImageCode.MEMORY_BUDGET_EXCEEDED)
        except (Image.DecompressionBombWarning, Image.DecompressionBombError, OSError, ValueError):
            raise _StopError(invalid_media) from None
        sent: list[SentImage] = []
        for asset, data in zip(grant.assets, supplied, strict=True):
            try:
                header = read_encoded_image_header(data, max_image_pixels=settings.max_input_pixels)
                upright = _decodes_upright(data)
                if (
                    len(data) > settings.max_input_image_bytes
                    or header.media_type not in settings.input_formats
                    or (not upright and asset.role != "source")
                ):
                    raise ValueError("not an image this profile admits")
            except Exception:
                raise _StopError(invalid_media) from None
            sent.append(
                SentImage(asset.role, _digest(data), header.media_type, header.width, header.height)
            )
        if source_image is not None:
            sent[0] = source_image
        lengths = [
            data_url_characters(image.media_type, len(data))
            for image, data in zip(sent, supplied, strict=True)
        ]
        if fixed_wire_bytes + sum(lengths[source_count:]) > settings.max_request_bytes:
            raise _StopError(invalid_media)
        urls = [
            f"data:{image.media_type};base64,{base64.b64encode(data).decode('ascii')}"
            for image, data in zip(sent, supplied, strict=True)
        ]
        if sent_mask is not None:
            sent.append(sent_mask)
        return _EditMedia(
            urls, tuple(sent), orientation, tuple(item.record for item in fitted), mask_url
        )

    def _prepare(self, request: ImageRequest) -> _Prepared:
        """Build the exact wire body after checking the registered original inputs."""
        settings = self.settings
        reference_generation = request.operation == REFERENCE_GENERATION
        if (
            request.operation not in get_args(Operation)
            or (request.mask is not None) != (request.operation == "mask_edit")
            or (request.size is not None and request.operation not in GENERATION_OPERATIONS)
            or (request.operation == "generation" and request.references)
        ):
            raise _StopError(ImageCode.UNSUPPORTED)
        if reference_generation:
            if not settings.reference_generation.enabled:
                raise _StopError(ImageCode.REFERENCES_UNSUPPORTED)
            if settings.reference_generation_needs_source:
                raise _StopError(ImageCode.REFERENCE_SOURCE_REQUIRED)
            if not 0 < len(request.references) <= self.reference_generation_limit:
                raise _StopError(ImageCode.REFERENCES_UNSUPPORTED)
            if request.size is None:
                raise _StopError(ImageCode.SIZE_UNSUPPORTED)
        grant = self._grant(request)
        if (request.source is None) != (request.operation in GENERATION_OPERATIONS):
            raise _StopError(ImageCode.FORBIDDEN)
        width, height = settings.dimensions if request.size is None else request.size
        if request.size is not None:
            try:
                settings.check_output(width, height)
            except ValueError:
                raise _StopError(ImageCode.SIZE_UNSUPPORTED) from None
        body: dict[str, Any] = {
            "model": settings.model_id,
            "prompt": request.prompt,
            # Protocol-bound: one image per request, because one request is one debit.
            "n": 1,
            "size": f"{width}x{height}",
            "quality": settings.quality,
            "background": settings.background,
            "moderation": settings.moderation,
            "output_format": settings.output_format,
        }
        if settings.output_compression is not None:
            body["output_compression"] = settings.output_compression
        if settings.complexity is not None:
            body["complexity"] = settings.complexity
        media = self._data_urls(request, grant, body)
        urls, images = media.urls, media.images
        if request.source is not None:
            # Under either canvas rule an admitted source is edited at its own size.
            width, height = images[0].width, images[0].height
            if not settings.admits_source(width, height):
                raise _StopError(ImageCode.SIZE_UNSUPPORTED)
            body["size"] = f"{width}x{height}"
        if images:
            body["images"] = [{"image_url": url} for url in urls]
            # Safety-bound: the provider must not keep the edit for a later continuation.
            body["store"] = False
        if media.mask_url is not None:
            body["mask"] = {"image_url": media.mask_url}
        path = _PATHS["edit" if reference_generation else grant.mode]
        return _Prepared(
            grant, path, body, images, width, height, media.orientation, media.references
        )

    async def _key(self, prompt: str) -> str:
        try:
            key = (await run_non_abandonable_thread(self._loader.load, self._key_file)).value
        except Exception:
            raise _StopError(ImageCode.SETUP_REFUSED) from None
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise _StopError(ImageCode.SETUP_REFUSED)
        if contains_key(prompt, key):
            raise _StopError(ImageCode.INPUT_INVALID)
        return key

    def _screen(self, key: str) -> _Screen:
        return _Screen(key, self.settings.credential_fragment_min_chars)

    async def _send(
        self,
        request: ImageRequest,
        prepared: _Prepared,
        wire: _Wire,
        *,
        key: str,
        ordinal: int,
        deadline: float,
    ) -> bytes:
        """Debit and send once. The hook sees the final wire bytes, whatever the SDK built."""
        settings = self.settings
        body = prepared.body
        path = prepared.path
        owner = asyncio.current_task()
        seconds = min(settings.request_timeout_seconds, deadline - time.monotonic())
        if seconds <= 0:
            raise TimeoutError()

        def require_consent() -> None:
            if prepared.images:
                self._require_transfer(request)

        def matches(content: bytes) -> bool:
            return len(content) <= settings.max_request_bytes and _document(content) == body

        def may_still_send() -> None:
            # The event loop waits for the debit thread, so a cancellation shows only here.
            if owner is not None and owner.cancelling():
                raise _StopError(ImageCode.CANCELLED)
            if request.cancelled is not None and request.cancelled():
                raise _StopError(ImageCode.CANCELLED)
            _require_time(deadline)
            require_consent()

        def debit() -> None:
            with self.ledger.last_check(may_still_send):
                self.ledger.debit(
                    wire.call_id,
                    prepared.grant,
                    ordinal=ordinal,
                    request_sha256=wire.request_sha256,
                    deadline=deadline,
                )
            wire.debited = True
            if request.on_debit is not None:
                request.on_debit(ordinal + 1)

        async def authorize(sending: httpx2.Request) -> None:
            if (
                wire.request_sha256
                or sending.method != "POST"
                or sending.url != httpx2.URL(settings.endpoint + path)
                or sending.headers.get_list("authorization") != ["Bearer " + key]
                or not await run_non_abandonable_thread(matches, sending.content)
            ):
                raise _StopError(ImageCode.SETUP_REFUSED)
            wire.request_sha256 = _digest(sending.content)
            require_consent()
            await run_non_abandonable_thread(debit)
            # The debit is never returned. Whatever ended the job during the commit still keeps the
            # bytes here, so every check is repeated. No await follows the last two.
            await run_non_abandonable_thread(may_still_send)
            if request.stopped is not None and request.stopped():
                raise _StopError(ImageCode.CANCELLED)
            _require_time(deadline)
            wire.sent = True
            if request.on_dispatch is not None:
                request.on_dispatch()
            if request.on_edit_media_dispatch is not None:
                request.on_edit_media_dispatch(
                    prepared.source_orientation, prepared.reference_transfers
                )

        async def check_response(response: httpx2.Response) -> None:
            wire.request_id_sha256 = _request_id(response)
            plain = response.headers.get("content-encoding", "identity") == "identity"
            status = response.status_code
            if status == 200 and plain:
                return
            raw = await _bounded(response.aiter_bytes(), MAX_ERROR_BYTES) if plain else None
            await response.aclose()
            error = read_error(raw or b"")
            code = classify_rejection(status, error, settings.verification_error_codes)
            if status == 200:
                code = ImageCode.RESPONSE_INVALID
            screen = self._screen(key)
            raise _StopError(
                code,
                ProviderDiagnostic(
                    status=status,
                    error_type=screen.clean(error["type"]),
                    error_code=screen.clean(error["code"]),
                    error_param=screen.clean(error["param"]),
                    request_id_sha256=wire.request_id_sha256,
                ),
                retry_target=self._retry_target(response, error),
            )

        async with (
            asyncio.timeout(seconds),
            openai_client(
                key=key,
                credential_required=True,
                base_url=settings.endpoint,
                verify=self._verify,
                timeout=httpx2.Timeout(
                    bounded_wait(seconds),
                    connect=bounded_wait(min(seconds, settings.connect_timeout_seconds)),
                ),
                authorize=authorize,
                check_response=check_response,
            ) as client,
        ):
            try:
                async with _call(client, body, path) as reply:
                    raw = await _bounded(reply.iter_bytes(), settings.max_response_bytes)
            except openai.APITimeoutError:
                raise TimeoutError() from None
            except openai.APIConnectionError as error:
                cause = error.__cause__
                if isinstance(cause, (_StopError, LedgerError, TimeoutError)):
                    raise cause from None
                raise
        if raw is None:
            raise _StopError(ImageCode.RESPONSE_INVALID)
        return raw

    def _retry_target(
        self, response: httpx2.Response, error: Mapping[str, str | None]
    ) -> float | None:
        """When a rejected call may be tried again. ``None`` means never.

        Only the structured rate limit code proves that the call was refused before any work.
        """
        if response.status_code != 429 or error["code"] != _RATE_LIMIT_CODE:
            return None
        settings = self.settings
        earliest = asyncio.get_running_loop().time() + settings.retry_delay_seconds
        if not any(name in response.headers for name in ("retry-after", "retry-after-ms")):
            return earliest
        advised = retry_at(response, settings.max_retry_after_seconds)
        return None if advised is None else max(advised, earliest)

    def _read_candidate(
        self, raw: bytes, prepared: _Prepared, screen: _Screen
    ) -> tuple[bytes, str | None, str | None, dict[str, int]]:
        """Verify the reply against the request and decode every pixel of its one image."""
        settings = self.settings
        reported: str | None = None
        try:
            data = _document(raw)
            reported = _error_field(data.get("model"))
            if data.get("model") is not None and reported not in settings.model.reported_model_ids:
                raise ValueError("unregistered model identity")
            for name in ("size", "quality", "output_format", "background"):
                echo = data.get(name)
                asked = prepared.body[name]
                if echo is not None and asked != "auto" and echo != asked:
                    raise ValueError("contradicting echo")
            (item,) = data["data"]
            encoded = item["b64_json"]
            if type(encoded) is not str or item.get("url") is not None:
                raise ValueError("unexpected image field")
            if len(encoded) > 4 * ((settings.max_candidate_bytes + 2) // 3):
                raise ValueError("oversized candidate")
            candidate = base64.b64decode(encoded, validate=True)
            if len(candidate) > settings.max_candidate_bytes:
                raise ValueError("oversized candidate")
            if screen.in_picture(candidate):
                raise _StopError(ImageCode.CREDENTIAL_IN_IMAGE, ProviderDiagnostic(status=200))
            header = read_encoded_image_header(
                candidate, max_image_pixels=settings.max_output_pixels
            )
            if (
                MEDIA_TYPES[header.media_type] != settings.output_format  # type: ignore[index]
                or (header.width, header.height) != (prepared.width, prepared.height)
            ):
                raise ValueError("another image than requested")
            _decodes_upright(candidate)
            revised = item.get("revised_prompt")
            if revised is not None and type(revised) is not str:
                raise ValueError("unexpected revised prompt")
            revised_sha = None if revised is None else _digest(revised.encode("utf-8"))
        except _StopError:
            raise
        except Exception:
            raise _StopError(
                ImageCode.RESPONSE_INVALID,
                ProviderDiagnostic(status=200, reported_model=screen.clean(reported)),
            ) from None
        counts = _counts(data.get("usage"))
        counts = {name: count for name, count in counts.items() if not screen.in_text(str(count))}
        return candidate, reported, revised_sha, counts

    async def _close(self, wire: _Wire, outcome: str) -> None:
        """Record a failed attempt. The row already counts, so a refusal here loses no debit."""
        if wire.debited:
            with suppress(LedgerError):
                await run_non_abandonable_thread(self.ledger.close_attempt, wire.call_id, outcome)

    async def _attempt(
        self,
        request: ImageRequest,
        prepared: _Prepared,
        wire: _Wire,
        *,
        key: str,
        ordinal: int,
        deadline: float,
    ) -> ImageCandidate:
        started = time.monotonic()
        raw: bytes | None = None
        screen = self._screen(key)

        def settle(response_sha256: str, candidate_sha256: str) -> None:
            with self.ledger.last_check(lambda: _require_time(deadline)):
                self.ledger.close_attempt(
                    wire.call_id,
                    "completed",
                    response_sha256=response_sha256,
                    candidate_sha256=candidate_sha256,
                )

        try:
            raw = await self._send(
                request, prepared, wire, key=key, ordinal=ordinal, deadline=deadline
            )
            candidate, reported, revised, usage = await run_non_abandonable_thread(
                self._read_candidate, raw, prepared, screen
            )
            response_sha256, candidate_sha256 = _digest(raw), _digest(candidate)
            await run_non_abandonable_thread(settle, response_sha256, candidate_sha256)
            # The row can say "completed" by now. The caller's time is over all the same.
            _require_time(deadline)
        except asyncio.CancelledError:
            await self._close(wire, ImageCode.CANCELLED)
            raise
        except Exception as error:
            stop = _as_stop(error)
            await self._close(wire, stop.code)
            if raw is not None:
                raw = await run_non_abandonable_thread(_storable_reply, raw, screen)
            if stop.code is ImageCode.RATE_LIMITED and stop.retry_target is not None:
                raise stop from None
            raise OpenAIImageError(
                stop.code,
                debits=ordinal + int(wire.debited),
                dispatched=wire.sent,
                diagnostic=stop.diagnostic,
                raw_reply=raw,
            ) from None
        settings = self.settings
        grant = prepared.grant
        return ImageCandidate(
            candidate,
            ImageEvidence(
                endpoint=settings.endpoint + prepared.path,
                requested_model=settings.model_id,
                reported_model=reported,
                operation=grant.operation,
                job_id=grant.job_id,
                parent_id=grant.parent_id,
                authorizing_decision=settings.window.authorizing_decision,
                arm_id=settings.window.arm_id,
                profile_sha256=settings.profile_sha256,
                manifest_sha256=settings.window.job_manifest_sha256,
                sdk_version=openai.__version__,
                call_id=wire.call_id,
                debits=ordinal + 1,
                prompt_sha256=grant.original_sha256,
                sent_images=prepared.images,
                request_sha256=wire.request_sha256,
                response_sha256=response_sha256,
                request_id_sha256=wire.request_id_sha256,
                candidate_sha256=candidate_sha256,
                candidate_media_type=f"image/{settings.output_format}",
                width=prepared.width,
                height=prepared.height,
                revised_prompt_sha256=revised,
                usage=usage,
                elapsed_seconds=time.monotonic() - started,
                wire_prompt_sha256=_digest(request.prompt.encode("utf-8")),
                support_mask_sha256=None if request.mask is None else _digest(request.mask),
                source_orientation=prepared.source_orientation,
                reference_transfers=prepared.reference_transfers,
            ),
        )

    async def _run(self, request: ImageRequest, deadline: float) -> ImageCandidate:
        try:
            _require_safe_sdk()
            prepared = await run_non_abandonable_thread(self._prepare, request)
            key = await self._key(request.prompt)
        except _StopError as stop:
            raise OpenAIImageError(stop.code, diagnostic=stop.diagnostic) from None
        ordinal = request.prior_debits
        while True:
            wire = _Wire(uuid4().hex)
            try:
                return await self._attempt(
                    request, prepared, wire, key=key, ordinal=ordinal, deadline=deadline
                )
            except _StopError as limited:
                target = limited.retry_target
                assert target is not None
                retries = ordinal - request.prior_debits
                if retries >= self.settings.max_retries or target >= deadline:
                    raise OpenAIImageError(
                        limited.code,
                        debits=ordinal + 1,
                        dispatched=True,
                        diagnostic=limited.diagnostic,
                    ) from None
                await asyncio.sleep(max(0.0, target - time.monotonic()))
                ordinal += 1

    async def run(self, request: ImageRequest, *, timeout: float | None = None) -> ImageCandidate:
        """Send one registered job, or raise ``OpenAIImageError``.

        ``timeout`` is the caller's remaining time. It can shorten the configured deadline only.
        """
        seconds = self.settings.deadline_seconds
        if timeout is not None:
            seconds = min(seconds, timeout)
        now = time.monotonic()
        deadline = now + seconds
        if request.deadline_monotonic is not None:
            deadline = min(deadline, request.deadline_monotonic)
        try:
            async with asyncio.timeout(deadline - now):
                await self._slots.acquire()
        except TimeoutError:
            raise OpenAIImageError(ImageCode.TIMED_OUT) from None
        try:
            return await self._run(request, deadline)
        finally:
            self._slots.release()


# Held weakly: a backend lives as long as the composition that uses it.
_SHARED: Final[WeakValueDictionary[tuple[str, str], OpenAIImageBackend]] = WeakValueDictionary()
_SHARED_LOCK: Final = threading.Lock()


def _require_safe_sdk() -> None:
    """The SDK reads ambient variables and logs bodies at debug level. Refuse both."""
    try:
        reject_ambient_openai_configuration()
    except RuntimeError:
        raise _StopError(ImageCode.SETUP_REFUSED) from None
    if openai.__version__ != SDK_VERSION or any(
        logging.getLogger(name).isEnabledFor(logging.DEBUG)
        for name in ("openai._base_client", "httpx2", "httpcore")
    ):
        raise _StopError(ImageCode.SETUP_REFUSED)


def _as_stop(error: Exception) -> _StopError:
    if isinstance(error, _StopError):
        return error
    if isinstance(error, (TimeoutError, DispatchDeadlineError)):
        return _StopError(ImageCode.TIMED_OUT)
    if isinstance(error, WindowExhaustedError):
        return _StopError(ImageCode.WINDOW_EXHAUSTED)
    if isinstance(error, JobCapError):
        return _StopError(ImageCode.JOB_CAP_EXHAUSTED)
    if isinstance(error, DuplicateAttemptError):
        return _StopError(ImageCode.ALREADY_ATTEMPTED)
    if isinstance(error, LedgerError):
        return _StopError(ImageCode.LEDGER_REFUSED)
    return _StopError(ImageCode.PROVIDER_FAILED)


def _call(
    client: openai.AsyncOpenAI, body: Mapping[str, Any], path: str
) -> AsyncResponseContextManager[AsyncAPIResponse[Any]]:
    """The SDK call whose reply body is still unread.

    The SDK's own ``images.edit`` always sends multipart, so the JSON edit uses its generic
    ``post``. ``complexity`` is not a parameter of the pinned ``images.generate``.
    """
    if path == _PATHS["generate"]:
        known = {name: value for name, value in body.items() if name != "complexity"}
        extra = {name: body[name] for name in ("complexity",) if name in body}
        return client.images.with_streaming_response.generate(**known, extra_body=extra or None)

    async def post(*, extra_headers: dict[str, str] | None = None) -> ImagesResponse:
        return await client.post(
            path,
            cast_to=ImagesResponse,
            body=body,
            options=make_request_options(
                extra_headers=extra_headers, security={"bearer_auth": True}
            ),
        )

    return async_to_streamed_response_wrapper(post)()


# Smoke command. The two synthetic images and the job names are test-only fixtures.
_SMOKE_JOBS: Final = {
    "generation": "openai-image-smoke-generation",
    "reference_edit": "openai-image-smoke-reference-edit",
}
_SMOKE_IMAGES: Final = ("source.png", "reference.png")


def _synthetic_image(width: int, height: int, *, reference: bool) -> bytes:
    """A flat scene: a blue square on grey as the source, an orange disc as the reference."""
    image = Image.new("RGB", (width, height), (225, 225, 220))
    draw = ImageDraw.Draw(image)
    box = (width // 4, height // 4, 3 * width // 4, 3 * height // 4)
    if reference:
        draw.ellipse(box, fill=(230, 120, 20))
    else:
        draw.rectangle(box, fill=(40, 80, 190))
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return encoded.getvalue()


def _load_settings(paths: ProjectPaths, names: Sequence[str]) -> RuntimeSettings:
    from .config import MAX_CONFIG_BYTES, RuntimeSettings, load_profile_yaml
    from .profile_overlay import merge_overlay

    merged: dict[str, Any] = {}
    for name in names:
        path = paths.resolve(name, approved_directories={"configs"}, require_exists=True)
        with path.open("rb") as stream:
            data = stream.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise ValueError("a profile exceeds the configuration byte cap")
        profile = load_profile_yaml(data.decode("utf-8"))
        if not isinstance(profile, dict):
            raise ValueError("a profile must be a mapping")
        merge_overlay(merged, profile)
    return RuntimeSettings.model_validate(merged)


def _smoke_directory(paths: ProjectPaths, block: OpenAIImageSettings) -> Path:
    """The link-free artifact folder of a profile that is fit for the smoke jobs."""
    if block.max_retries != 0:
        # One confirmed send is one paid call. A retry would be a second one.
        raise OpenAIImageError(ImageCode.SETUP_REFUSED)
    name = f"{block.artifact_dir}/smoke"
    paths.resolve(name, approved_directories={"runs", ".tmp"})
    directory = require_safe_project_artifact_path(
        paths.root / name, project_root=paths.root, must_exist=False, require_file=False
    )
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _publish(paths: ProjectPaths, target: Path, data: bytes) -> None:
    """Move a complete new file to ``target``. A hard link found there only loses that name."""
    require_safe_project_artifact_path(target, project_root=paths.root, must_exist=False)
    staging = target.with_name(f".{uuid4().hex}.tmp")
    try:
        with staging.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def draft_smoke(
    paths: ProjectPaths, block: OpenAIImageSettings, generation_prompt: str, edit_prompt: str
) -> dict[str, str]:
    """Write the synthetic images and an unapproved manifest. It authorizes nothing by itself."""
    directory = _smoke_directory(paths, block)
    width, height = block.dimensions
    images = [_synthetic_image(width, height, reference=flag) for flag in (False, True)]
    grants = [
        {
            "mode": "generate" if operation == "generation" else "edit",
            "original_sha256": _digest(prompt.encode("utf-8")),
            "job_id": _SMOKE_JOBS[operation],
            "parent_id": _SMOKE_JOBS[operation],
            "operation": operation,
            "assets": []
            if operation == "generation"
            else [
                {"role": role, "sha256": _digest(data), "rights": "synthetic"}
                for role, data in zip(("source", "reference"), images, strict=True)
            ],
        }
        for operation, prompt in (
            ("generation", generation_prompt),
            ("reference_edit", edit_prompt),
        )
    ]
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {
            "destination": block.endpoint,
            "profiles": [block.profile_sha256],
            "grants": grants,
        },
        "jobs": [{name: g[name] for name in ("mode", "original_sha256")} for g in grants],
    }
    encoded = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    draft = directory / "openai-image-jobs.draft.json"
    for path, data in (
        *zip((directory / name for name in _SMOKE_IMAGES), images, strict=True),
        (draft, encoded),
    ):
        _publish(paths, path, data)
    return {"manifest": draft.as_posix(), "job_manifest_sha256": _digest(encoded)}


async def send_smoke(
    paths: ProjectPaths, settings: RuntimeSettings, operation: str, prompt: str
) -> dict[str, Any]:
    """Send one registered smoke job and keep its raw candidate and evidence."""
    if settings.openai_image is None:
        raise OpenAIImageError(ImageCode.DISABLED)
    directory = _smoke_directory(paths, settings.openai_image)
    backend = OpenAIImageBackend.from_settings(settings, paths)
    images: list[bytes] = []
    if operation != "generation":
        for name in _SMOKE_IMAGES:
            with (directory / name).open("rb") as stream:
                images.append(read_at_most(stream, backend.settings.max_input_image_bytes + 1))
    grant = next(
        (g for g in backend.ledger.jobs.values() if g.job_id == _SMOKE_JOBS[operation]), None
    )
    if grant is None or any(asset.rights != "synthetic" for asset in grant.assets):
        raise OpenAIImageError(ImageCode.FORBIDDEN)
    before = await run_non_abandonable_thread(backend.ledger.remaining)
    report: dict[str, Any] = {"job_id": grant.job_id, "remaining_before": before}
    try:
        candidate = await backend.run(
            ImageRequest(
                job_id=grant.job_id,
                operation=grant.operation,
                prompt=prompt,
                source=images[0] if images else None,
                references=tuple(images[1:]),
                transfer_opt_in=lambda: True,
            )
        )
    except OpenAIImageError as error:
        diagnostic = None if error.diagnostic is None else asdict(error.diagnostic)
        report |= {"code": error.code.value, "debits": error.debits, "diagnostic": diagnostic}
        report["dispatched"] = error.dispatched
        kept, suffix = error.raw_reply, "unverified-reply.json"
    else:
        report |= {"code": "completed", "evidence": candidate.evidence.as_record()}
        kept, suffix = candidate.data, f"candidate.{backend.settings.output_format}"
    report["remaining_after"] = await run_non_abandonable_thread(backend.ledger.remaining)
    stem = f"{grant.job_id}-{uuid4().hex[:8]}"
    if kept is not None:
        output = directory / f"{stem}-{suffix}"
        _publish(paths, output, kept)
        report["output"] = output.as_posix()
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    _publish(paths, directory / f"{stem}-report.json", encoded.encode())
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draft or send the registered image smoke jobs.")
    commands = parser.add_subparsers(dest="command", required=True)
    draft = commands.add_parser("draft", help="write synthetic images and an unapproved manifest")
    send = commands.add_parser("send", help="send one registered job; costs one image call")
    for command in (draft, send):
        command.add_argument("--project-root", required=True)
        command.add_argument("--config", required=True)
        command.add_argument("--overlay", action="append", default=[])
    draft.add_argument("--generation-prompt", required=True)
    draft.add_argument("--edit-prompt", required=True)
    send.add_argument("--step", choices=sorted(_SMOKE_JOBS), required=True)
    send.add_argument("--prompt", required=True)
    send.add_argument("--decision", required=True)
    send.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "send" and not args.confirm_live:
        parser.error("send pays for an image and needs --confirm-live")
    paths = ProjectPaths(Path(args.project_root))
    settings = _load_settings(paths, [args.config, *args.overlay])
    block = settings.openai_image
    if block is None:
        parser.error("the profile has no openai_image block")
    if block.max_retries != 0:
        parser.error("the smoke jobs need a profile with max_retries: 0")
    if args.command == "draft":
        print(json.dumps(draft_smoke(paths, block, args.generation_prompt, args.edit_prompt)))
        return 0
    if args.decision != block.window.authorizing_decision:
        parser.error("--decision is not the profile's authorizing decision")
    try:
        report = asyncio.run(send_smoke(paths, settings, args.step, args.prompt))
    except OpenAIImageError as error:
        report = {"code": error.code.value, "debits": error.debits}
    print(json.dumps(report, sort_keys=True))
    return 0 if report["code"] == "completed" else 1


__all__ = [
    "ImageCandidate",
    "ImageCode",
    "ImageEvidence",
    "ImageRequest",
    "OpenAIImageBackend",
    "OpenAIImageError",
    "ProviderDiagnostic",
    "SentImage",
    "classify_rejection",
    "draft_smoke",
    "main",
    "read_error",
    "send_smoke",
]


if __name__ == "__main__":
    raise SystemExit(main())
