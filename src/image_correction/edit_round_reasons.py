"""Reason codes the edit-round loop appends to a result after its gate decision was made."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

# Named skips (RR2): a retry-shaped result that gets no further round always says why.
ROUND_SCOPE_UNSUPPORTED: Final = "edit_round_scope_unsupported"
ROUNDS_NOT_APPLICABLE_RESIZED: Final = "edit_rounds_not_applicable_resized"
ROUNDS_DEADLINE_UNAVAILABLE: Final = "edit_rounds_deadline_unavailable"
EDIT_ROUNDS_EXHAUSTED: Final = "edit_rounds_exhausted"
# A round narrowed to a local edit would be composited, but the request turned that off.
ROUND_KEEP_UNCHANGED_OFF: Final = "edit_round_keep_unchanged_off_refused"

# Protocol-bound: the closed set of annotations a round loop adds to ``result.reason_codes`` only.
# ``final_decision.reason_codes`` is attested gate evidence and never carries them, so a binding
# check compares the result's codes with these removed (every other extra code stays a mismatch).
ROUND_ANNOTATION_REASON_CODES: Final = frozenset(
    {
        ROUND_SCOPE_UNSUPPORTED,
        ROUNDS_NOT_APPLICABLE_RESIZED,
        ROUNDS_DEADLINE_UNAVAILABLE,
        EDIT_ROUNDS_EXHAUSTED,
        ROUND_KEEP_UNCHANGED_OFF,
    }
)


def without_round_annotations(codes: Iterable[str]) -> tuple[str, ...]:
    """The codes the result gate decided, in order, without the round loop's annotations."""

    return tuple(code for code in codes if code not in ROUND_ANNOTATION_REASON_CODES)
