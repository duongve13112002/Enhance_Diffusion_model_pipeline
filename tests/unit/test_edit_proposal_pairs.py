"""Scope/operation pairs of an edit proposal (8 GB jobs a5, c1, c2, c3).

The edit schema offers every operation value with every scope, so the parser must decide
each pair itself: ``operation`` belongs to ``existing_object`` only, and permission alone
decides a whole-image proposal.
"""

from __future__ import annotations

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

SCOPES = ("whole_image", "existing_object", "add_missing_object", "needs_human", "already_ok")
GLOBAL_INDEX = 3  # "twilight", a global requirement
ENTITY_INDEX = 1  # "fox", never a whole-image requirement


def _reply(index: int, scope: str, operation: Any) -> dict[str, Any]:
    return {
        f"r{index}": {
            "requirement": ledger().requirements[index].text,
            "instruction": "Change the lighting to twilight.",
            "scope": scope,
            "target": "scene",
            "operation": operation,
        }
    }


def _schema_operations() -> list[str]:
    row = edit_schema(ledger(), (GLOBAL_INDEX,), policy())["properties"][f"r{GLOBAL_INDEX}"]
    return list(row["properties"]["operation"]["enum"])


def test_schema_offers_every_operation_with_every_scope() -> None:
    # The premise of the parser rule below: the schema cannot rule a pair out by itself.
    assert set(_schema_operations()) == {"attribute", "replace", "remove", "none"}


@pytest.mark.parametrize("operation", ["attribute", "replace", "remove", "none"])
def test_whole_image_accepts_every_schema_operation(operation: str) -> None:
    proposal = parse_edit_proposals(
        ledger(), _reply(GLOBAL_INDEX, "whole_image", operation), (GLOBAL_INDEX,), policy()
    )[GLOBAL_INDEX]
    assert proposal.scope == "whole_image"
    assert proposal.operation is not None and proposal.operation.value == "global"


@pytest.mark.parametrize("operation", ["banana", "global", "", None, 3, ["none"], {"a": 1}])
def test_whole_image_refuses_unlisted_operation_without_crashing(operation: Any) -> None:
    with pytest.raises(ObservationAuditError, match="not recognised"):
        parse_edit_proposals(
            ledger(), _reply(GLOBAL_INDEX, "whole_image", operation), (GLOBAL_INDEX,), policy()
        )


@pytest.mark.parametrize("operation", ["replace", "none"])
def test_whole_image_still_needs_permission(operation: str) -> None:
    with pytest.raises(ObservationAuditError, match="policy"):
        parse_edit_proposals(
            ledger(),
            _reply(GLOBAL_INDEX, "whole_image", operation),
            (GLOBAL_INDEX,),
            policy(allow_global_edit=False),
        )
    with pytest.raises(ObservationAuditError, match="global_edit_not_permitted"):
        parse_edit_proposals(
            ledger(), _reply(ENTITY_INDEX, "whole_image", operation), (ENTITY_INDEX,), policy()
        )


def test_existing_object_without_operation_stays_refused() -> None:
    # Job c2: "operation none" for an existing object names nothing to do.
    with pytest.raises(ObservationAuditError, match="need an operation"):
        parse_edit_proposals(
            ledger(), _reply(ENTITY_INDEX, "existing_object", "none"), (ENTITY_INDEX,), policy()
        )


@given(
    scope=st.sampled_from(SCOPES),
    operation=st.one_of(
        st.sampled_from(["attribute", "replace", "remove", "none", "global"]),
        st.text(max_size=12),
        st.none(),
        st.integers(),
        st.lists(st.text(max_size=3), max_size=2),
    ),
)
def test_pair_acceptance_follows_the_allowlist(scope: str, operation: Any) -> None:
    # Invariant: accepted iff (existing_object with a local operation) or (whole_image with
    # a listed value) or (a scope that never reads the operation); nothing else is
    # accepted and no other exception type escapes.
    listed = isinstance(operation, str) and operation in {"attribute", "replace", "remove", "none"}
    local = isinstance(operation, str) and operation in {"attribute", "replace", "remove"}
    expected = {
        "whole_image": listed,
        "existing_object": local,
    }.get(scope, True)
    reply = _reply(GLOBAL_INDEX, scope, operation)
    if expected:
        parse_edit_proposals(ledger(), reply, (GLOBAL_INDEX,), policy())
    else:
        with pytest.raises(ObservationAuditError):
            parse_edit_proposals(ledger(), reply, (GLOBAL_INDEX,), policy())
