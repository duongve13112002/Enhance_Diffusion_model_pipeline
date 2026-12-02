"""CPU contracts for source-only delivery and historical fallback classification."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import best_effort_edit as effort
from image_correction.deliverable_label import REASON_EDITOR_MASK_REQUIRED


@pytest.mark.parametrize("code", sorted(effort.PLANNING_TRIGGERS))
def test_every_planning_trigger_is_accepted_alone(code: str) -> None:
    assert effort.planning_trigger((code,)) == code


def test_the_audit_error_detail_rides_with_its_audit_failure() -> None:
    codes = ("audit_execution_failed", "audit_error:transport_timeout")
    assert effort.planning_trigger(codes) == "audit_execution_failed"


@pytest.mark.parametrize(
    "codes",
    [
        (),
        ("planning_requires_review",),
        ("planner_incomplete", "add_count_unestablished"),
        ("audit_error:transport_timeout",),
        ("audit_execution_failed", "audit_error:bad detail"),
        ("audit_execution_failed", "user_mask_editor_unsupported"),
        ("global_edit_not_permitted",),
        ("rights_refused",),
    ],
)
def test_a_reason_outside_the_allowlist_never_triggers(codes: tuple[str, ...]) -> None:
    assert effort.planning_trigger(codes) is None


@pytest.mark.parametrize("code", sorted(effort.SUPPORT_TRIGGERS))
def test_every_support_trigger_is_accepted_alone(code: str) -> None:
    assert effort.support_trigger((code,)) == code


def test_planning_and_support_triggers_do_not_overlap() -> None:
    assert not effort.PLANNING_TRIGGERS & effort.SUPPORT_TRIGGERS
    assert effort.planning_trigger(("sam_executor_unavailable",)) is None
    assert effort.support_trigger(("planner_incomplete",)) is None


@given(st.lists(st.text(max_size=40), max_size=6))
def test_property_only_an_all_allowlisted_set_triggers(codes: list[str]) -> None:
    """Fail-closed invariant: one reason outside the allowlist keeps the old refusal."""

    allowed = set(effort.PLANNING_TRIGGERS)
    result = effort.planning_trigger(tuple(codes))
    if result is not None:
        assert result in allowed
        assert all(code in allowed or code.startswith("audit_error:") for code in codes)
    if codes and all(code in allowed for code in codes):
        assert result is not None


def planning_evidence(**changes: Any) -> bytes:
    document: dict[str, Any] = {
        "status": "needs_review",
        "reason_codes": ["planner_incomplete"],
        "placement_proposal": None,
    }
    document.update(changes)
    return json.dumps(document).encode()


def test_the_trigger_is_re_read_from_the_stored_planning_evidence() -> None:
    assert effort.planning_evidence_trigger(planning_evidence()) == "planner_incomplete"
    for broken in (
        b"not json",
        planning_evidence(status="ready"),
        planning_evidence(reason_codes=["planner_incomplete", "other"]),
        planning_evidence(placement_proposal={"x": 1}),
        b"[]",
    ):
        assert effort.planning_evidence_trigger(broken) is None


# --- stored request facts -----------------------------------------------------------------------


def request_bytes(**policy: Any) -> bytes:
    body: dict[str, Any] = {
        "policy": {"allow_cloud": False, "preservation_mode": "semantic", **policy},
        "explicit_reference_ids": [],
    }
    return json.dumps(body).encode()


def facts_of(data: bytes) -> effort.RequestFacts:
    facts = effort.request_facts(data)
    assert facts is not None
    return facts


def test_request_facts_read_the_policy_and_references() -> None:
    assert facts_of(request_bytes()) == effort.RequestFacts(
        allow_cloud=False,
        semantic=True,
        has_references=False,
    )
    assert facts_of(request_bytes(allow_cloud=True)).allow_cloud is True
    assert facts_of(request_bytes(preservation_mode="pixel_exact")).semantic is False
    with_ids = json.loads(request_bytes())
    with_ids["explicit_reference_ids"] = ["ref-1"]
    assert facts_of(json.dumps(with_ids).encode()).has_references is True
    with_bundle = json.loads(request_bytes())
    with_bundle["reference_bundle"] = {"bundle_id": "b"}
    assert facts_of(json.dumps(with_bundle).encode()).has_references is True


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        json.dumps({"policy": {"allow_cloud": "yes"}, "explicit_reference_ids": []}).encode(),
        json.dumps({"policy": {"allow_cloud": False}}).encode(),
        json.dumps({"explicit_reference_ids": []}).encode(),
    ],
)
def test_an_unreadable_request_has_no_facts(data: bytes) -> None:
    assert effort.request_facts(data) is None


@pytest.mark.parametrize(
    ("user_mask", "route", "allow_cloud", "cloud_calls", "expected"),
    [
        (True, effort.BestEffortRoute(True, False, True, False), True, 1, effort.REFUSED_NO_ROUTE),
        (
            False,
            effort.BestEffortRoute(True, False, True, False),
            True,
            1,
            effort.REFUSED_CHANGE_SCOPE,
        ),
        (False, effort.BestEffortRoute(True, False, True, True), False, 1, effort.REFUSED_CLOUD),
        (
            False,
            effort.BestEffortRoute(True, False, True, True),
            True,
            0,
            effort.REFUSED_CLOUD_BUDGET,
        ),
    ],
)
def test_refusals_keep_their_reason(
    user_mask: bool,
    route: effort.BestEffortRoute,
    allow_cloud: bool,
    cloud_calls: int,
    expected: str,
) -> None:
    chosen = effort.choose_route(
        (route,), user_mask=user_mask, allow_cloud=allow_cloud, cloud_calls=cloud_calls
    )
    assert chosen == effort.BestEffortChoice("none", expected)


@given(
    routes=st.lists(
        st.builds(
            effort.BestEffortRoute, st.booleans(), st.booleans(), st.booleans(), st.booleans()
        ),
        max_size=6,
    ),
    user_mask=st.booleans(),
    allow_cloud=st.booleans(),
    cloud_calls=st.integers(min_value=0, max_value=3),
)
def test_source_requires_a_mask_only_chain(
    routes: list[effort.BestEffortRoute], user_mask: bool, allow_cloud: bool, cloud_calls: int
) -> None:
    chosen = effort.choose_route(
        routes, user_mask=user_mask, allow_cloud=allow_cloud, cloud_calls=cloud_calls
    )
    production = [route for route in routes if route.production and not route.editor_placed_only]
    returns_source = (
        bool(production) and not user_mask and all(not route.mask_free for route in production)
    )
    assert (chosen.action == "source") == returns_source
    if returns_source:
        assert chosen.reason == REASON_EDITOR_MASK_REQUIRED
