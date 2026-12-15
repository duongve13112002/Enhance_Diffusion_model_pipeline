"""The action grammar and parser agree on every scope and operation pairing."""

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.observation_audit import (
    ObservationAuditError,
    edit_schema,
    parse_edit_proposals,
)
from tests.unit.test_observation_audit import ledger, policy

GLOBAL_INDEX = 3
ENTITY_INDEX = 1
PAIRS = {
    "existing_object:attribute": ("existing_object", "attribute"),
    "existing_object:replace": ("existing_object", "replace"),
    "existing_object:remove": ("existing_object", "remove"),
    "whole_image": ("whole_image", "global"),
    "add_missing_object": ("add_missing_object", None),
    "needs_human": ("needs_human", None),
    "already_ok": ("already_ok", None),
}


def _reply(index: int, action: Any, *, include_selection: bool) -> dict[str, Any]:
    row = {
        "requirement": ledger().requirements[index].text,
        "instruction": "Change the lighting to twilight.",
        "action": action,
        "target": "scene",
    }
    if include_selection:
        row["selection"] = "one"
    return {f"r{index}": row}


@given(
    action=st.one_of(
        st.sampled_from([*PAIRS, "existing_object:none", "whole_image:replace"]),
        st.text(max_size=32),
        st.none(),
        st.integers(),
        st.lists(st.text(max_size=3), max_size=2),
    ),
    allow_global=st.booleans(),
    index=st.sampled_from([GLOBAL_INDEX, ENTITY_INDEX]),
)
def test_action_grammar_and_parser_agree(action: Any, allow_global: bool, index: int) -> None:
    # Entity rows exercise legacy untagged existing/add actions; global rows must carry a kind tag.
    trusted = ledger(tagged=index == GLOBAL_INDEX)
    settings = policy(allow_global_edit=allow_global)
    schema = edit_schema(trusted, (index,), settings)
    row_schema = schema["properties"][f"r{index}"]
    choices = row_schema["properties"]["action"]["enum"]
    if index == GLOBAL_INDEX:
        expected = {"whole_image", "needs_human", "already_ok"}
        if not allow_global:
            expected.remove("whole_image")
    else:
        expected = set(PAIRS) - {"whole_image"}
    assert set(choices) == expected
    reply = _reply(index, action, include_selection="selection" in row_schema["required"])
    if isinstance(action, str) and action in expected:
        proposal = parse_edit_proposals(trusted, reply, (index,), settings)[index]
        actual = proposal.scope, None if proposal.operation is None else proposal.operation.value
        assert actual == PAIRS[action]
    else:
        with pytest.raises(ObservationAuditError):
            parse_edit_proposals(trusted, reply, (index,), settings)
