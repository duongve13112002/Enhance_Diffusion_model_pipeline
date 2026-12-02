"""Job binding and identity invariants for editor dispatch receipts."""

from dataclasses import replace
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.reference_dispatch import (
    EditDispatch,
    EditDispatchBinding,
    unique_edit_dispatches,
)


@given(st.lists(st.uuids(), unique=True, max_size=8))
def test_receipt_count_uses_event_identity(event_ids: list[UUID]) -> None:
    receipts = tuple(EditDispatch("job", event_id, (), ()) for event_id in event_ids)
    assert unique_edit_dispatches("job", (*receipts, *reversed(receipts))) == receipts
    if receipts:
        with pytest.raises(ValueError, match="another job"):
            unique_edit_dispatches("foreign", receipts)
        binding = EditDispatchBinding("ref", "image", ("r1",), ("e1",), (), None, "a" * 64)
        conflict = replace(receipts[0], user=(binding,))
        with pytest.raises(ValueError, match="conflicting"):
            unique_edit_dispatches("job", (*receipts, conflict))
