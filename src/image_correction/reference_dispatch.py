"""Job-local observers of payloads handed to an image transport."""

import hashlib
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, model_validator

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.contracts import RegistryId, Sha256Digest

if TYPE_CHECKING:
    from image_correction.editor_contracts import EditorReferenceBinding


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


@dataclass(frozen=True, slots=True)
class EditDispatch:
    job_id: str
    event_id: UUID
    automatic: tuple[EditDispatchBinding, ...]
    user: tuple[EditDispatchBinding, ...]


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


def observe_edit_dispatch(references: Sequence["EditorReferenceBinding"]) -> None:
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
                sent_sha256=None if planned is None else image.descriptor.sha256,
            )
        )
    observer(EditDispatch(job_id, uuid4(), tuple(automatic), tuple(user)))
