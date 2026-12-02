"""Job-local observers of payloads handed to an image transport."""

from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from pydantic import TypeAdapter

from image_correction.auto_reference_access import AutomaticReferenceImage

if TYPE_CHECKING:
    from image_correction.editor_contracts import EditorReferenceBinding


@dataclass(frozen=True, slots=True)
class EditDispatchBinding:
    reference_id: str
    image_id: str
    requirement_ids: tuple[str, ...]
    edit_ids: tuple[str, ...]
    region_ids: tuple[str, ...]
    store_record_id: str | None
    blob_sha256: str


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
    scope = EDIT_DISPATCH.get()
    if scope is None:
        return
    job_id, observer = scope
    automatic: list[EditDispatchBinding] = []
    user: list[EditDispatchBinding] = []
    for reference in references:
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
                    image.blob.sha256
                    if isinstance(image, AutomaticReferenceImage)
                    else image.descriptor.sha256
                ),
            )
        )
    observer(EditDispatch(job_id, uuid4(), tuple(automatic), tuple(user)))
