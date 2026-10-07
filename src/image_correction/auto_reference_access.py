"""Reference-only carriers and the dispatch-local automatic-image materializer.

Carriers are claims, not capabilities. Neither copying nor serializing one reads a
blob. Only a live dispatch scope can materialize it, through the store's bound read.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, NoReturn, SupportsIndex

if TYPE_CHECKING:
    from image_correction.correction_jobs import AutoReferenceLease, AutoReferenceUse
    from image_correction.editor_contracts import ImageDescriptor
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry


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
    algorithm: Literal["lanczos", "bicubic"]
    width: int
    height: int
    max_decode_pixels: int
    png_compress_level: int
    sha256: str

    def __post_init__(self) -> None:
        if (
            self.algorithm not in {"lanczos", "bicubic"}
            or any(
                type(value) is not int or value <= 0
                for value in (self.width, self.height, self.max_decode_pixels)
            )
            or not 0 <= self.png_compress_level <= 9
        ):
            raise ValueError("automatic reference transform provenance is invalid")


@dataclass(frozen=True, slots=True)
class AutomaticReferenceImage:
    descriptor: ImageDescriptor
    blob: AutoReferenceBlob
    transforms: tuple[ReferenceTransform, ...] = ()

    @property
    def data(self) -> bytes:
        # Deliberately not a dataclass/Pydantic field or a cached property.
        return materialize(self).data


@dataclass(frozen=True, slots=True)
class AutomaticReferenceEvidence:
    reference_asset_id: str
    image_id: str
    image: AutomaticReferenceImage


class MaterializedReferenceImage:
    """Immutable opaque CPU input, including when formatted by ValidationError.json.

    A dataclass is unsafe here: Pydantic expands its fields despite a redacted repr.
    A cached instance also loses its data accessor when its admitting dispatch ends.
    """

    __slots__ = ("_data", "_descriptor", "_owner")
    _data: bytes
    _descriptor: ImageDescriptor
    _owner: _Scope

    def __init__(self, descriptor: ImageDescriptor, data: bytes) -> None:
        object.__setattr__(self, "_descriptor", descriptor)
        object.__setattr__(self, "_data", data)
        object.__setattr__(self, "_owner", _scope())

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("materialized automatic reference input is immutable")

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> NoReturn:
        raise TypeError("materialized automatic reference input cannot be serialized")

    @property
    def descriptor(self) -> ImageDescriptor:
        result: ImageDescriptor = self._descriptor
        return result

    @property
    def data(self) -> bytes:
        from image_correction.correction_jobs import AutoReferenceRevokedError

        scope = _scope()
        if scope is not self._owner or scope.registry.auto_reference_now() >= scope.lease.deadline:
            raise AutoReferenceRevokedError("automatic reference materialization has expired")
        scope.use.require_current()
        result: bytes = self._data
        return result

    def __repr__(self) -> str:
        return "MaterializedReferenceImage(<redacted>)"


@dataclass(slots=True)
class _Scope:
    registry: ReviewedExecutionRegistry
    use: AutoReferenceUse
    lease: AutoReferenceLease
    consumer: Callable[..., object]
    active: bool = True


_SCOPE: ContextVar[_Scope | None] = ContextVar("automatic_reference_dispatch", default=None)


def _scope() -> _Scope:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    scope = _SCOPE.get()
    if scope is None or not scope.active:
        raise AutoReferenceRevokedError("automatic reference read requires a live dispatch")
    return scope


@contextmanager
def materialization_scope(
    registry: ReviewedExecutionRegistry,
    use: AutoReferenceUse,
    lease: AutoReferenceLease,
    consumer: Callable[..., object],
) -> Iterator[None]:
    scope = _Scope(registry, use, lease, consumer)
    token = _SCOPE.set(scope)
    try:
        yield
    finally:
        scope.active = False
        _SCOPE.reset(token)


def materialize(image: AutomaticReferenceImage) -> MaterializedReferenceImage:
    """The sole store automatic-image read site; never caches bytes on a carrier."""
    from image_correction.correction_jobs import AutoReferenceRevokedError

    scope = _scope()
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
            data = _transform(data, transform)
        except Exception:
            raise AutoReferenceRevokedError("automatic reference transform failed") from None
        if hashlib.sha256(data).hexdigest() != transform.sha256:
            raise AutoReferenceRevokedError("automatic reference transform digest changed")
    if (
        hashlib.sha256(data).hexdigest() != image.descriptor.sha256
        or len(data) != image.descriptor.byte_count
    ):
        raise AutoReferenceRevokedError("automatic reference material digest changed")
    return MaterializedReferenceImage(image.descriptor, data)


def _transform(data: bytes, transform: ReferenceTransform) -> bytes:
    from image_correction.deterministic_composite import canonical_rgba8, downscaled_png
    from image_correction.reference_downscale import downscale_reference_png

    target = (transform.width, transform.height)
    if transform.algorithm == "lanczos":
        return downscale_reference_png(data, target, max_decode_pixels=transform.max_decode_pixels)
    decoded = canonical_rgba8(data, max_image_pixels=transform.max_decode_pixels, role="source")
    return downscaled_png(decoded, target, transform.png_compress_level)


def transformed_reference(
    original: AutomaticReferenceImage,
    descriptor: ImageDescriptor,
    *,
    algorithm: Literal["lanczos", "bicubic"],
    max_decode_pixels: int,
    png_compress_level: int,
) -> AutomaticReferenceImage:
    """Register only provenance in the issuer; transformed bytes never escape the call."""
    scope = _scope()
    scope.registry.validate_auto_reference_image(scope.use, original)
    if (
        descriptor.size.width > original.descriptor.size.width
        or descriptor.size.height > original.descriptor.size.height
    ):
        from image_correction.correction_jobs import AutoReferenceRevokedError

        raise AutoReferenceRevokedError("automatic reference transforms cannot upscale")
    step = ReferenceTransform(
        algorithm,
        descriptor.size.width,
        descriptor.size.height,
        max_decode_pixels,
        png_compress_level,
        descriptor.sha256,
    )
    result = replace(original, descriptor=descriptor, transforms=(*original.transforms, step))
    scope.registry.register_auto_reference_transform(scope.use, original, result)
    # Independently derive and verify the declared digest before retaining provenance.
    materialize(result)
    return result
