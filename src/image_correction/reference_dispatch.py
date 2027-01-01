"""Job-local observers of payloads handed to an image transport."""

import hashlib
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, model_validator

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.editor_source_media import SourceOrientationRecord
from image_correction.image_transfer import ImageTransferRecord

if TYPE_CHECKING:
    from image_correction.editor_contracts import EditorReferenceBinding, EditRequest
    from image_correction.reference_downscale import SentReferenceRecord


EDIT_REFERENCE_PLAN_SHA256 = "edit_reference_plan_sha256"
EDIT_REFERENCE_PLAN_MISMATCH = "edit_reference_plan_mismatch"


class EditReferencePlanMismatchError(ValueError):
    """The route's reference roster differs from the planned transport roster."""


class PlannedEditReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_id: RegistryId
    automatic: bool
    original_sha256: Sha256Digest
    requirement_ids: tuple[RegistryId, ...]
    sent_sha256: Sha256Digest
    sent_width: StrictInt = Field(gt=0)
    sent_height: StrictInt = Field(gt=0)
    sent_byte_count: StrictInt = Field(gt=0)


class EditReferencePlan(BaseModel):
    """Ordered correction references admitted for a source and frozen bundle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    bundle_sha256: Sha256Digest | None
    canvas_sha256: Sha256Digest | None
    route_id: RegistryId
    references: tuple[PlannedEditReference, ...]

    @model_validator(mode="after")
    def check_roster(self) -> "EditReferencePlan":
        if len({row.reference_id for row in self.references}) != len(self.references):
            raise ValueError("the edit reference plan repeats an identity")
        saw_automatic = False
        for row in self.references:
            if saw_automatic and not row.automatic:
                raise ValueError("the edit reference plan must put user references first")
            saw_automatic |= row.automatic
        return self

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


EDIT_REFERENCE_PLAN: ContextVar[tuple[PlannedEditReference, ...] | None] = ContextVar(
    "edit_reference_plan", default=None
)


def validate_edit_reference_plan(
    references: Sequence["EditorReferenceBinding"],
    planned: tuple[PlannedEditReference, ...] | None,
    *,
    original: bool = False,
    required_ids: frozenset[str] = frozenset(),
    exact: bool = False,
) -> tuple[PlannedEditReference, ...] | None:
    """Match the user prefix and an ordered automatic subset to its planned rows."""
    if planned is None:
        return None
    remaining = iter(planned)
    matched: list[PlannedEditReference] = []
    for reference in references:
        for row in remaining:
            if row.reference_id == reference.reference_id:
                break
            if exact or not row.automatic or row.reference_id in required_ids:
                raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
        else:
            raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
        image = reference.image
        descriptor = image.descriptor
        automatic = isinstance(image, AutomaticReferenceImage)
        if (
            automatic != row.automatic
            or (
                isinstance(image, AutomaticReferenceImage)
                and image.blob.sha256 != row.original_sha256
            )
            or (
                row.requirement_ids
                and not set(reference.requirement_ids).issubset(row.requirement_ids)
            )
            or (
                descriptor.sha256 != row.original_sha256
                if original
                else (
                    descriptor.sha256,
                    descriptor.size.width,
                    descriptor.size.height,
                    descriptor.byte_count,
                )
                != (row.sent_sha256, row.sent_width, row.sent_height, row.sent_byte_count)
            )
        ):
            raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
        matched.append(row)
    if any(exact or not row.automatic or row.reference_id in required_ids for row in remaining):
        raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
    if not required_ids.issubset(row.reference_id for row in matched):
        raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
    return tuple(matched)


@dataclass(frozen=True, slots=True)
class EditDispatchBinding:
    reference_id: str
    image_id: str
    requirement_ids: tuple[str, ...]
    edit_ids: tuple[str, ...]
    region_ids: tuple[str, ...]
    store_record_id: str | None
    blob_sha256: str
    sent_sha256: Annotated[Sha256Digest | None, Field(exclude_if=lambda value: value is None)] = (
        None
    )
    original_sha256: Annotated[
        Sha256Digest | None, Field(exclude_if=lambda value: value is None)
    ] = None
    prepared_sha256: Annotated[
        Sha256Digest | None, Field(exclude_if=lambda value: value is None)
    ] = None


@dataclass(frozen=True, slots=True)
class EditDispatch:
    job_id: str
    event_id: UUID
    automatic: tuple[EditDispatchBinding, ...]
    user: tuple[EditDispatchBinding, ...]
    source_sha256: Annotated[Sha256Digest | None, Field(exclude_if=lambda value: value is None)] = (
        None
    )
    source_original_sha256: Annotated[
        Sha256Digest | None, Field(exclude_if=lambda value: value is None)
    ] = None
    source_orientation: Annotated[
        SourceOrientationRecord | None, Field(exclude_if=lambda value: value is None)
    ] = None
    reference_transfers: Annotated[
        tuple[ImageTransferRecord, ...], Field(exclude_if=lambda value: not value)
    ] = ()


_EDIT_RECEIPTS = TypeAdapter(tuple[EditDispatch, ...])


def unique_edit_dispatches(
    job_id: str, dispatches: Iterable[EditDispatch]
) -> tuple[EditDispatch, ...]:
    receipts: dict[UUID, EditDispatch] = {}
    for dispatch in dispatches:
        if dispatch.job_id != job_id:
            raise ValueError("edit dispatch belongs to another job")
        previous = receipts.setdefault(dispatch.event_id, dispatch)
        if previous != dispatch:
            raise ValueError("conflicting edit dispatch receipts")
    return tuple(receipts.values())


def read_edit_dispatches(job_id: str, payload: object) -> tuple[EditDispatch, ...]:
    """Validate a persisted roster against its owning job and event identities."""

    receipts = _EDIT_RECEIPTS.validate_python(payload)
    unique = unique_edit_dispatches(job_id, receipts)
    if len(unique) != len(receipts):
        raise ValueError("a persisted dispatch roster repeats an event")
    return unique


GENERATION_DISPATCH: ContextVar[Callable[[tuple[int, ...]], None] | None] = ContextVar(
    "generation_reference_dispatch", default=None
)
EDIT_DISPATCH: ContextVar[tuple[str, Callable[[EditDispatch], None]] | None] = ContextVar(
    "edit_reference_dispatch", default=None
)


def observe_generation_dispatch(positions: tuple[int, ...]) -> None:
    """Report the zero-based request positions attached to one transport call."""

    observer = GENERATION_DISPATCH.get()
    if observer is not None:
        observer(positions)


def observe_edit_dispatch(
    references: Sequence["EditorReferenceBinding"],
    *,
    source_sha256: str | None = None,
    source_orientation: SourceOrientationRecord | None = None,
    reference_transfers: tuple[ImageTransferRecord, ...] = (),
) -> None:
    planned = EDIT_REFERENCE_PLAN.get()
    validate_edit_reference_plan(references, planned, exact=True)
    scope = EDIT_DISPATCH.get()
    if scope is None:
        return
    job_id, observer = scope
    automatic: list[EditDispatchBinding] = []
    user: list[EditDispatchBinding] = []
    for index, reference in enumerate(references):
        image = reference.image
        proof = reference.store_transfer_proof
        is_automatic = isinstance(image, AutomaticReferenceImage)
        (automatic if is_automatic else user).append(
            EditDispatchBinding(
                reference_id=reference.reference_id,
                image_id=image.descriptor.image_id,
                requirement_ids=reference.requirement_ids,
                edit_ids=reference.edit_ids,
                region_ids=reference.region_ids,
                store_record_id=None if proof is None else proof.record_id,
                blob_sha256=(
                    planned[index].original_sha256
                    if planned is not None
                    else image.blob.sha256
                    if isinstance(image, AutomaticReferenceImage)
                    else image.descriptor.sha256
                ),
                sent_sha256=(
                    image.descriptor.sha256
                    if planned is not None or source_sha256 is not None
                    else None
                ),
            )
        )
    observer(
        EditDispatch(
            job_id,
            uuid4(),
            tuple(automatic),
            tuple(user),
            source_sha256,
            source_orientation=source_orientation,
            reference_transfers=reference_transfers,
        )
    )


def bind_edit_media(
    dispatch: EditDispatch,
    *,
    original: "EditRequest",
    sent: "EditRequest",
    reviewed: "EditRequest",
    source_original_sha256: str,
    records: Sequence["SentReferenceRecord"],
) -> EditDispatch:
    """Bind an actual transport receipt to the independently prepared input identities."""
    if dispatch.source_sha256 != sent.source.descriptor.sha256:
        return dispatch
    expected = {
        (
            item.reference_id,
            item.image.descriptor.image_id,
            item.image.descriptor.sha256,
            isinstance(item.image, AutomaticReferenceImage),
        )
        for item in sent.references
    }
    actual_roster = [
        (row.reference_id, row.image_id, row.sent_sha256, automatic)
        for automatic, rows in ((True, dispatch.automatic), (False, dispatch.user))
        for row in rows
    ]
    if len(actual_roster) != len(expected) or set(actual_roster) != expected:
        return dispatch
    originals = {item.reference_id: item for item in original.references}
    prepared = {item.reference_id: item for item in sent.references}
    reviewed_references = {item.reference_id: item for item in reviewed.references}
    caps = {item.reference_id: item for item in records}

    def bind(row: EditDispatchBinding, automatic: bool) -> EditDispatchBinding:
        before = originals.get(row.reference_id)
        after = prepared.get(row.reference_id)
        reviewed_reference = reviewed_references.get(row.reference_id)
        if before is None or after is None or reviewed_reference is None:
            return row
        original_image = before.image
        reviewed_image = reviewed_reference.image
        actual = after.image.descriptor
        initial = original_image.descriptor
        if (
            isinstance(original_image, AutomaticReferenceImage) != automatic
            or isinstance(after.image, AutomaticReferenceImage) != automatic
            or isinstance(reviewed_image, AutomaticReferenceImage) != automatic
            or (row.image_id, row.sent_sha256) != (actual.image_id, actual.sha256)
        ):
            return row
        cap = caps.get(row.reference_id)
        if cap is None:
            if initial.sha256 != actual.sha256 or initial.image_id != actual.image_id:
                return row
        elif (
            cap.original_image_id,
            cap.original_sha256,
            cap.sent_image_id,
            cap.sent_sha256,
        ) != (initial.image_id, initial.sha256, actual.image_id, actual.sha256):
            return row
        if isinstance(reviewed_image, AutomaticReferenceImage):
            origin = reviewed_image.blob.sha256
            if (
                not isinstance(original_image, AutomaticReferenceImage)
                or original_image.blob.sha256 != origin
            ):
                return row
        else:
            origin = reviewed_image.descriptor.sha256
        if row.blob_sha256 not in {origin, initial.sha256, actual.sha256}:
            return row
        return replace(
            row,
            original_sha256=origin,
            prepared_sha256=(
                initial.sha256 if initial.sha256 not in {origin, actual.sha256} else None
            ),
        )

    return replace(
        dispatch,
        source_original_sha256=source_original_sha256,
        automatic=tuple(bind(row, True) for row in dispatch.automatic),
        user=tuple(bind(row, False) for row in dispatch.user),
    )
