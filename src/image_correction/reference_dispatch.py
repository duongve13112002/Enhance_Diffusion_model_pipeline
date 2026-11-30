"""Job-local observers of payloads handed to an image transport."""

from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from image_correction.auto_reference_access import AutomaticReferenceImage

if TYPE_CHECKING:
    from image_correction.editor_contracts import EditorReferenceBinding


@dataclass(frozen=True, slots=True)
class EditDispatch:
    automatic: tuple[str, ...]
    user: tuple[str, ...]


GENERATION_DISPATCH: ContextVar[Callable[[tuple[int, ...]], None] | None] = ContextVar(
    "generation_reference_dispatch", default=None
)
EDIT_DISPATCH: ContextVar[Callable[[EditDispatch], None] | None] = ContextVar(
    "edit_reference_dispatch", default=None
)


def observe_generation_dispatch(positions: tuple[int, ...]) -> None:
    """Report the zero-based request positions attached to one transport call."""

    observer = GENERATION_DISPATCH.get()
    if observer is not None:
        observer(positions)


def observe_edit_dispatch(references: Sequence["EditorReferenceBinding"]) -> None:
    observer = EDIT_DISPATCH.get()
    if observer is not None:
        automatic: list[str] = []
        user: list[str] = []
        for reference in references:
            image = reference.image
            (automatic if isinstance(image, AutomaticReferenceImage) else user).append(
                image.descriptor.image_id
            )
        observer(EditDispatch(tuple(automatic), tuple(user)))
