"""Compact, position-indexed FLUX.2 Klein prompt projection for reference routes.

Decision 54 introduced a compact projection because the shared ``EDIT_INSTRUCTION_V06``
text, with three ordered references, can exceed the qualified 512-token FLUX ceiling.
R3-A1 replaces ``flux_reference_compact_v1`` with ``flux_reference_compact_v2``: image 1 is
the canvas, each reference is named by its sent position and its plan-bound subject noun
("the cup from image 2"), and every sentence is positive (N058). The text is rendered by
``reference_prompt_compiler``, which never truncates or rewrites reviewed text and
refuses a request it cannot express. A request that is still too long is refused by the
correction-side character and token checks before review and dispatch, with a serving-
runtime token check as the final boundary.
"""

from __future__ import annotations

from typing import Final, Literal

from image_correction.editor_contracts import EditRequest
from image_correction.reference_prompt_compiler import (
    FLUX_REFERENCE_COMPACT_V2,
    compile_flux_reference_text,
)

# Protocol-bound projection name, bound in configuration and in capability evidence.
FLUX_REFERENCE_PROMPT_PROJECTION: Final[Literal["flux_reference_compact_v2"]] = (
    FLUX_REFERENCE_COMPACT_V2
)


def compile_flux_reference_instruction(request: EditRequest) -> str:
    """Return the compact projection of one validated request.

    Raises ``ValueError`` (``ReferencePromptError``) for a request this projection cannot
    express: a visual region guide, a reference without a truthful subject, plan text that
    already names an image index, or an oversized result.
    """

    return compile_flux_reference_text(request)
