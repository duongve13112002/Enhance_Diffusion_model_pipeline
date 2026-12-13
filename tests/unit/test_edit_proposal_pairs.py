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


def _reply(index: int, action: Any) -> dict[str, Any]:
    return {
        f"r{index}": {
            "requirement": ledger().requirements[index].text,
            "instruction": "Change the lighting to twilight.",
            "action": action,
            "target": "scene",
            "selection": "one",
        }
    }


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
    trusted = ledger()
    settings = policy(allow_global_edit=allow_global)
    schema = edit_schema(trusted, (index,), settings)
    choices = schema["properties"][f"r{index}"]["properties"]["action"]["enum"]
    expected = set(PAIRS)
    if not allow_global or index != GLOBAL_INDEX:
        expected.remove("whole_image")
    assert set(choices) == expected
    if isinstance(action, str) and action in expected:
        proposal = parse_edit_proposals(trusted, _reply(index, action), (index,), settings)[index]
        actual = proposal.scope, None if proposal.operation is None else proposal.operation.value
        assert actual == PAIRS[action]
    else:
        with pytest.raises(ObservationAuditError):
            parse_edit_proposals(trusted, _reply(index, action), (index,), settings)
