"""Reference-only carriers and the single release gate for automatic reference bytes.

Carriers are claims, not capabilities: no accessor on a carrier, attachment or plan
returns automatic bytes, and copying or serializing one reads nothing. Automatic bytes
exist only inside ``release_to_transport`` or ``release_to_transport_async``. Each reads
and encodes every automatic field of the complete transport plan first. A private
SQLite writer reservation covers fresh durable validation and the local recheck under
``AUTHORITY_LOCK``. Both end before invocation; the transport owns
the resolved buffers until it returns. Admission is an allowlist: the dispatch thread
itself, or an operation admitted through ``admitted_threads`` whose token is still live.
``verify_material`` and ``transformed_reference`` read through the same private reader
and discard the bytes before returning.

Declared boundary: a revocation linearized after the handoff addresses a copy already
handed to the transport, the SDK or the remote; it cannot be recalled.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, NoReturn, SupportsIndex
from weakref import WeakSet

from image_correction.admitted_threads import (
    AUTHORITY_LOCK,
    current_admission,
    submit_ephemeral_cpu_work,
)
from image_correction.correction_jobs import (
    _AUTO_REFERENCE_DISPATCH,
    AutoReferenceHandoffBusyError,
    AutoReferenceRevokedError,
)
from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING:
    from image_correction.correction_jobs import AutoReferenceLease, AutoReferenceUse
    from image_correction.deterministic_composite import RestoreResample
    from image_correction.editor_contracts import ImageDescriptor, ImagePayload
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

WireEncoding = Literal["bytes", "base64", "url"]
_ENCODINGS: frozenset[str] = frozenset({"bytes", "base64", "url"})


@dataclass(frozen=True, slots=True)
class AutoReferenceBlob:
    job_id: str
    bundle_id: str
    artifact_id: str
    sha256: str
    media_type: str
    width: int
    height: int
    byte_count: int
    authorization_id: str
    route: str


@dataclass(frozen=True, slots=True)
class ReferenceTransform:
    algorithm: Literal["lanczos", "bicubic", "composite_source"]
    width: int
    height: int
    max_decode_pixels: int
    png_compress_level: int
    sha256: str
    composite_source_resample: RestoreResample | None

    def __post_init__(self) -> None:
        _validate_transform_filter(self.algorithm, self.composite_source_resample)
        if (
            any(
                type(value) is not int or value <= 0
                for value in (self.width, self.height, self.max_decode_pixels)
            )
            or type(self.png_compress_level) is not int
            or not 0 <= self.png_compress_level <= 9
        ):
            raise ValueError("automatic reference transform provenance is invalid")


def _validate_transform_filter(algorithm: str, resample: RestoreResample | None) -> None:
    from image_correction.deterministic_composite import RESTORE_RESAMPLE_FILTERS

    if algorithm == "composite_source":
        if type(resample) is not str or resample not in RESTORE_RESAMPLE_FILTERS:
            raise ValueError("composite source transform requires its configured resample filter")
    elif algorithm not in {"lanczos", "bicubic"} or resample is not None:
        raise ValueError("named reference transforms require a null composite source filter")


@dataclass(frozen=True, slots=True)
class AutomaticReferenceImage:
    """A carrier: descriptor and provenance only; it has no byte accessor by design."""

    descriptor: ImageDescriptor
    blob: AutoReferenceBlob
    transforms: tuple[ReferenceTransform, ...] = ()


@dataclass(frozen=True, slots=True)
class AutomaticReferenceEvidence:
    reference_asset_id: str
    image_id: str
    image: AutomaticReferenceImage
    # C11 round 2: the sub-span subject of a reference sent for a sub-span keyword (the plan's
    # ENTITY text is the parent's mixed span); None keeps the plan-derived subject.
    subject: str | None = None


def refuse_direct_read() -> NoReturn:
    """The fixed refusal for any accessor asked for automatic bytes outside the gate."""
    from image_correction.correction_jobs import AutoReferenceRevokedError

    raise AutoReferenceRevokedError("automatic reference bytes leave only through the release gate")


def is_release_refusal(error: BaseException) -> bool:
    """A refused release is lost authority; consumers re-raise it instead of mapping it."""
    from image_correction.correction_jobs import AutoReferenceRevokedError

    return isinstance(error, AutoReferenceRevokedError)


def explicit_bytes(image: ImagePayload | AutomaticReferenceImage) -> bytes:
    """Bytes of explicit input only; a carrier is refused, never read, on byte-only paths."""
    if isinstance(image, AutomaticReferenceImage):
        refuse_direct_read()
    return image.data


class ReferenceWireValue:
    """An opaque encoding recipe over a carrier; it holds no bytes and resolves nowhere."""

    __slots__ = ("_encoding", "_image")
    _image: AutomaticReferenceImage
    _encoding: WireEncoding

    def __init__(self, image: AutomaticReferenceImage, encoding: WireEncoding) -> None:
        if type(image) is not AutomaticReferenceImage or encoding not in _ENCODINGS:
            raise ValueError("automatic reference wire input is invalid")
        object.__setattr__(self, "_image", image)
        object.__setattr__(self, "_encoding", encoding)

    @property
    def image(self) -> AutomaticReferenceImage:
        return self._image

    @property
    def encoding(self) -> WireEncoding:
        return self._encoding

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("automatic reference wire input is immutable")

    def __repr__(self) -> str:
        return "ReferenceWireValue(<redacted>)"

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> NoReturn:
        raise TypeError("automatic reference wire input cannot be serialized")


@dataclass(slots=True)
class _Scope:
    registry: ReviewedExecutionRegistry
    use: AutoReferenceUse
    lease: AutoReferenceLease
    consumer: Callable[..., object]
    thread_ident: int
    origin_pid: int = field(default_factory=os.getpid)
    thread: threading.Thread = field(default_factory=threading.current_thread)
    active: bool = True
    releases: WeakSet[_Release] = field(default_factory=WeakSet)


_SCOPE: ContextVar[_Scope | None] = ContextVar("automatic_reference_dispatch", default=None)


def _scope() -> _Scope:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    scope = _SCOPE.get()
    if scope is None or scope.origin_pid != os.getpid() or not scope.active:
        raise AutoReferenceRevokedError("automatic reference read requires a live dispatch")
    return scope


def _admitted(scope: _Scope) -> bool:
    """The allowlist: the dispatch thread, or an owned worker whose token is live."""
    admission = current_admission()
    if scope.origin_pid != os.getpid():
        return False
    if admission is not None:
        return admission.live()
    return (
        threading.current_thread() is scope.thread and threading.get_ident() == scope.thread_ident
    )


def _check_release(
    scope: _Scope,
    retry_deadline: float | None = None,
    request_deadline: datetime | None = None,
) -> None:
    """Local leaf checks under L after durable validation under B.

    The lease deadline already carries the configured safety margin
    (``expiry_safety_margin_seconds``); the clock test is ``now < deadline``.
    """

    def local() -> bool:
        process = os.getpid()
        admission = current_admission()
        grant = scope.registry._auto_reference_uses.get(scope.use)
        return (
            scope.origin_pid == process
            and scope.lease.origin_pid == process
            and scope.active
            and scope.lease in scope.registry.store._auto_reference_leases
            and grant is not None
            and grant.origin_pid == process
            and grant.active.locked()
            and grant.dispatch_owner == [_AUTO_REFERENCE_DISPATCH.get()]
            and (
                admission._live_locked(process)
                if admission is not None
                else threading.current_thread() is scope.thread
                and threading.get_ident() == scope.thread_ident
            )
        )

    if not local():
        raise AutoReferenceRevokedError("automatic reference release refused")
    now = scope.registry.auto_reference_now()
    # Normalize comparison before the last local check: an aware datetime subclass
    # or tzinfo can execute Python during comparison, just like the injected clock.
    expired = bool(now >= scope.lease.deadline)
    request_expired = bool(request_deadline is not None and now >= request_deadline)
    # Sample the monotonic cap after durable validation too. Both clocks and their
    # comparisons precede the last local check, since either can reenter L.
    retry_expired = bool(retry_deadline is not None and time.monotonic() >= retry_deadline)
    # The injected clock can reenter L. Nothing callback-bearing follows this check.
    if not local() or expired:
        raise AutoReferenceRevokedError("automatic reference release refused")
    if retry_expired or request_expired:
        raise AutoReferenceRevokedError("automatic reference retry deadline expired")


@contextmanager
def dispatch_scope(
    registry: ReviewedExecutionRegistry,
    use: AutoReferenceUse,
    lease: AutoReferenceLease,
    consumer: Callable[..., object],
) -> Iterator[None]:
    scope = _Scope(registry, use, lease, consumer, threading.get_ident())
    token = _SCOPE.set(scope)
    try:
        yield
    finally:
        with AUTHORITY_LOCK:
            scope.active = False
            for release in list(scope.releases):
                # A handed-off release stays owned by its transport until it returns.
                if not release.handed:
                    release.clear()
        _SCOPE.reset(token)


def _read(image: AutomaticReferenceImage) -> bytes:
    """The private reader: admission, allocation, store door, re-derivation, identity."""
    from image_correction.correction_jobs import AutoReferenceRevokedError
    from image_correction.image_headers import read_encoded_image_header

    scope = _scope()
    if not _admitted(scope):
        raise AutoReferenceRevokedError("automatic reference read is not admitted")
    if type(image) is not AutomaticReferenceImage:
        raise AutoReferenceRevokedError("automatic reference carrier type is invalid")
    scope.registry.validate_auto_reference_image(scope.use, image)
    blob = image.blob
    data = scope.registry.store.read_auto_reference_image(
        blob.artifact_id,
        lease=scope.lease,
        job_id=blob.job_id,
        bundle_id=blob.bundle_id,
        blob_sha256=blob.sha256,
        consumer=scope.consumer,
        route=blob.route,
        authorization_id=blob.authorization_id,
    )
    for transform in image.transforms:
        try:
            data = _transform(
                data,
                algorithm=transform.algorithm,
                width=transform.width,
                height=transform.height,
                max_decode_pixels=transform.max_decode_pixels,
                png_compress_level=transform.png_compress_level,
                composite_source_resample=transform.composite_source_resample,
            )
        except Exception:
            raise AutoReferenceRevokedError("automatic reference transform failed") from None
        if hashlib.sha256(data).hexdigest() != transform.sha256:
            raise AutoReferenceRevokedError("automatic reference transform digest changed")
    descriptor = image.descriptor
    if hashlib.sha256(data).hexdigest() != descriptor.sha256 or len(data) != descriptor.byte_count:
        raise AutoReferenceRevokedError("automatic reference material digest changed")
    size = descriptor.size
    try:
        header = read_encoded_image_header(data, max_image_pixels=size.width * size.height)
    except ValueError:
        raise AutoReferenceRevokedError("automatic reference material header is invalid") from None
    if header.media_type != descriptor.media_type.value or (header.width, header.height) != (
        size.width,
        size.height,
    ):
        raise AutoReferenceRevokedError("automatic reference material header differs")
    return data


def verify_material(image: AutomaticReferenceImage) -> None:
    """Read and verify a carrier now, for a consumer's preflight; nothing is returned."""
    _read(image)


def _contains_wire_values(value: Any) -> bool:
    if isinstance(value, ReferenceWireValue):
        return True
    if isinstance(value, dict):
        return any(_contains_wire_values(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_wire_values(item) for item in value)
    return False


def _encode(value: ReferenceWireValue) -> bytes | str:
    data = _read(value.image)
    if value.encoding == "bytes":
        return data
    encoded = base64.b64encode(data).decode("ascii")
    if value.encoding == "url":
        return f"data:{value.image.descriptor.media_type.value};base64,{encoded}"
    return encoded


class _Release:
    """One released plan: encodings computed before the gate, containers owned here."""

    __slots__ = (
        "__weakref__",
        "_owned",
        "_plan",
        "_request_deadline",
        "_resolved",
        "_retry_deadline",
        "_scope",
        "handed",
    )

    def __init__(self, plan: Any) -> None:
        self._plan = plan
        self._owned: list[Any] = []
        self._scope: _Scope | None = None
        self._retry_deadline: float | None = None
        self._request_deadline: datetime | None = None
        self._resolved: Any = None
        self.handed = False
        if not _contains_wire_values(plan):
            # Explicit-input plans keep their identity and lifetime; no scope is needed.
            return
        scope = _scope()
        self._scope = scope
        with AUTHORITY_LOCK:
            scope.releases.add(self)
        try:
            self._resolved = self._resolve(plan)
        except BaseException:
            self.clear()
            raise

    def _resolve(self, value: Any) -> Any:
        if isinstance(value, ReferenceWireValue):
            return _encode(value)
        if isinstance(value, dict):
            mapping: dict[Any, Any] = {}
            self._owned.append(mapping)
            for key, item in value.items():
                mapping[key] = self._resolve(item)
            return mapping
        if isinstance(value, (list, tuple)):
            items: list[Any] = []
            self._owned.append(items)
            for item in value:
                items.append(self._resolve(item))
            # Multipart tuples are a wire constant required by the OpenAI SDK.
            return tuple(items) if isinstance(value, tuple) else items
        return value

    def hand_off(self) -> Any:
        """The handoff point: checks and commit under ``AUTHORITY_LOCK``, nothing else.

        The lock is released before the transport runs, so no network I/O is ever
        performed under it; the resolved buffers stay owned until the invocation returns.
        """
        scope = self._scope
        if scope is None:
            return self._plan
        from image_correction.correction_jobs import AutoReferenceRevokedError

        if self.handed:
            raise AutoReferenceRevokedError("automatic reference release was already handed")
        if self._retry_deadline is not None and time.monotonic() >= self._retry_deadline:
            raise AutoReferenceRevokedError("automatic reference retry deadline expired")
        with scope.registry.store._handoff_reservation():
            scope.use.require_current()
            with AUTHORITY_LOCK:
                _check_release(scope, self._retry_deadline, self._request_deadline)
                if self.handed:
                    raise AutoReferenceRevokedError(
                        "automatic reference release was already handed"
                    )
                self.handed = True
        return self._resolved

    def clear(self) -> None:
        self._resolved = None
        for container in reversed(self._owned):
            container.clear()
        self._owned.clear()

    def retry_delays(self) -> Iterator[float]:
        """Bound admission attempts by policy and the already bound request lease.

        Sleeping never holds B or L. A monotonic cap prevents clock rollback from
        extending this retry budget; every H still performs its final live checks.
        """
        scope = self._scope
        if scope is None:
            yield 0.0
            return
        limits = scope.registry.store._limits
        try:
            job = scope.registry.store.get_job(scope.lease.job_id)
        except Exception as error:
            raise AutoReferenceRevokedError("automatic reference job is unreadable") from error
        if job is None:
            raise AutoReferenceRevokedError("automatic reference job is unavailable")
        self._request_deadline = job.deadline_at
        request_deadline = min(scope.lease.deadline, self._request_deadline)
        remaining = (request_deadline - scope.registry.auto_reference_now()).total_seconds()
        deadline = time.monotonic() + max(0.0, remaining)
        self._retry_deadline = deadline
        for attempt in range(limits.handoff_max_attempts):
            remaining = min(
                deadline - time.monotonic(),
                (request_deadline - scope.registry.auto_reference_now()).total_seconds(),
            )
            if remaining <= 0:
                raise AutoReferenceRevokedError("automatic reference retry deadline expired")
            if attempt:
                yield min(limits.handoff_retry_backoff_seconds, remaining)
            else:
                yield 0.0


def release_to_transport[ResultT](plan: Any, invoke: Callable[[Any], ResultT]) -> ResultT:
    """Release ``plan`` to a synchronous transport invocation through the single gate."""
    release = _Release(plan)
    try:
        for delay in release.retry_delays():
            if delay:
                time.sleep(bounded_wait(delay))
            try:
                resolved = release.hand_off()
            except AutoReferenceHandoffBusyError:
                continue
            return invoke(resolved)
        raise AutoReferenceHandoffBusyError("handoff_busy")
    finally:
        release.clear()


async def release_to_transport_async[ResultT](
    plan: Any,
    invoke: Callable[[Any], Awaitable[ResultT]],
    *,
    final_admission_in_callback: bool = False,
) -> ResultT:
    """Release ``plan`` to an asynchronous transport invocation through the single gate."""
    if _contains_wire_values(plan):
        return await _release_in_worker(plan, invoke, final_admission_in_callback)
    release = _Release(plan)
    token = _TRANSPORT_RELEASE.set(None)
    try:
        for delay in release.retry_delays():
            if delay:
                await asyncio.sleep(delay)
            try:
                resolved = release.hand_off()
            except AutoReferenceHandoffBusyError:
                continue
            return await invoke(resolved)
        raise AutoReferenceHandoffBusyError("handoff_busy")
    finally:
        _TRANSPORT_RELEASE.reset(token)
        release.clear()


_TRANSPORT_RELEASE: ContextVar[_Release | None] = ContextVar(
    "automatic_reference_transport_release", default=None
)


async def _release_in_worker[ResultT](
    plan: Any,
    invoke: Callable[[Any], Awaitable[ResultT]],
    final_admission_in_callback: bool,
) -> ResultT:
    """Prepare H off-loop once, preserving its reservation and retry ordering."""
    release: _Release | None = None

    def prepare() -> Any:
        nonlocal release
        admission = current_admission()
        if admission is None or not admission.live():
            raise AutoReferenceRevokedError("automatic reference worker admission refused")
        release = _Release(plan)
        for delay in release.retry_delays():
            if not admission.live() or (delay and admission.wait_revoked(delay)):
                raise AutoReferenceRevokedError("automatic reference worker admission refused")
            # Revocation can win after the wait expires and before the next H.
            if not admission.live():
                raise AutoReferenceRevokedError("automatic reference worker admission refused")
            try:
                return release.hand_off()
            except AutoReferenceHandoffBusyError:
                continue
        raise AutoReferenceHandoffBusyError("handoff_busy")

    work = submit_ephemeral_cpu_work(prepare)
    try:
        try:
            resolved = await work
        except asyncio.CancelledError:
            # Task.cancel revokes the admitted waiter synchronously. Drain the
            # worker before clearing any containers it might still be filling.
            while not work.done():
                try:
                    await work.wait(None)
                except asyncio.CancelledError:
                    continue
            with suppress(BaseException):
                work.result()
            raise
        token = _TRANSPORT_RELEASE.set(release)
        try:
            if not final_admission_in_callback:
                validate_transport_release()
            return await invoke(resolved)
        finally:
            _TRANSPORT_RELEASE.reset(token)
    finally:
        if release is not None:
            release.clear()


def validate_transport_release(validate_destination: Callable[[], None] | None = None) -> None:
    """Final local union admission after preparation, with no durable reads.

    This does not reserve B or release bytes again. H remains the durable boundary
    under decision 176a; only live local authority and clocks are rechecked here.
    """
    # Preserve the registry's lock order: its guard/clock runs before A3's L.
    if validate_destination is not None:
        validate_destination()
    task = asyncio.current_task()
    if task is None or task.cancelling():
        raise asyncio.CancelledError()
    with AUTHORITY_LOCK:
        release = _TRANSPORT_RELEASE.get()
        if release is not None:
            if not release.handed or release._scope is None:
                raise AutoReferenceRevokedError("automatic reference transport was not prepared")
            _check_release(release._scope, release._retry_deadline, release._request_deadline)
        else:
            admission = current_admission()
            if admission is None or not admission._live_locked(os.getpid()):
                raise AutoReferenceRevokedError("transport operation admission refused")
        # Injected clocks/destination callbacks may request cancellation synchronously.
        if task.cancelling():
            raise asyncio.CancelledError()


def _transform(
    data: bytes,
    *,
    algorithm: Literal["lanczos", "bicubic", "composite_source"],
    width: int,
    height: int,
    max_decode_pixels: int,
    png_compress_level: int,
    composite_source_resample: RestoreResample | None,
) -> bytes:
    from image_correction.deterministic_composite import canonical_rgba8, downscaled_png
    from image_correction.reference_downscale import downscale_reference_png

    _validate_transform_filter(algorithm, composite_source_resample)
    target = (width, height)
    if algorithm == "lanczos":
        return downscale_reference_png(data, target, max_decode_pixels=max_decode_pixels)
    decoded = canonical_rgba8(data, max_image_pixels=max_decode_pixels, role="source")
    # Bicubic is the explicitly named legacy method; composite source uses its profile filter.
    source_resample: RestoreResample = "bicubic"
    if algorithm == "composite_source":
        assert composite_source_resample is not None
        source_resample = composite_source_resample
    return downscaled_png(decoded, target, png_compress_level, source_resample=source_resample)


def transformed_reference(
    original: AutomaticReferenceImage,
    *,
    image_id: str,
    algorithm: Literal["lanczos", "bicubic", "composite_source"],
    width: int,
    height: int,
    max_decode_pixels: int,
    png_compress_level: int,
    composite_source_resample: RestoreResample | None,
) -> AutomaticReferenceImage:
    """Derive a downscaled PNG carrier inside the access layer; its bytes never escape.

    A derivation failure propagates unwrapped from the first derivation so the caller
    keeps its own refusal mapping; the registered provenance is then re-derived and
    verified through the private reader before the carrier is returned.
    """
    from image_correction.contracts import ImageSize
    from image_correction.correction_jobs import AutoReferenceRevokedError
    from image_correction.editor_contracts import ImageDescriptor, ImageMediaType, ImageRole

    scope = _scope()
    scope.registry.validate_auto_reference_image(scope.use, original)
    size = original.descriptor.size
    if width > size.width or height > size.height:
        raise AutoReferenceRevokedError("automatic reference transforms cannot upscale")
    derived = _transform(
        _read(original),
        algorithm=algorithm,
        width=width,
        height=height,
        max_decode_pixels=max_decode_pixels,
        png_compress_level=png_compress_level,
        composite_source_resample=composite_source_resample,
    )
    digest = hashlib.sha256(derived).hexdigest()
    byte_count = len(derived)
    del derived
    descriptor = ImageDescriptor(
        image_id=image_id,
        role=ImageRole.REFERENCE,
        sha256=digest,
        media_type=ImageMediaType.PNG,
        size=ImageSize(width=width, height=height),
        byte_count=byte_count,
    )
    step = ReferenceTransform(
        algorithm,
        width,
        height,
        max_decode_pixels,
        png_compress_level,
        digest,
        composite_source_resample,
    )
    result = replace(original, descriptor=descriptor, transforms=(*original.transforms, step))
    scope.registry.register_auto_reference_transform(scope.use, original, result)
    # Independently re-derive and verify the registered digest before handing out provenance.
    _read(result)
    return result
