"""Decision 940 (R-261), review fixes: no model-visible field of a count call states the number.

Two routes still carried it after the first blind-count change: the region purpose of a counted
removal ("N of the visible X selected for removal") shown as ``requested_change_scope``, and a
noun quote that overlaps the count quote ("three horses"). Both are closed by position and
structure only: an allowlist of region fields, and a span-overlap refusal at the mint. CPU only.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.correction_pipeline import SupportStatus
from image_correction.count_qualification import trial_request
from image_correction.language_fields import CountReading
from image_correction.observation_verify import (
    blind_change_scope,
    render_verification_user_text,
)
from image_correction.visual_verifier import observation_prompt
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.unit.test_blind_count import _CANDIDATE, _SOURCE
from tests.unit.test_count_noun_binding import evaluated, item
from tests.unit.test_count_removal_support import assemble, count_request

pytestmark = pytest.mark.usefixtures("explicit_count_models")


def _real_removal_scope() -> dict[str, Any]:
    """The region scope of a real counted-removal plan, as ``visual_composition`` builds it."""

    request, _executor, _preview = count_request()
    work = assemble(request)
    assert work.support_status is SupportStatus.READY, work.support_reason_code
    scope = {
        region.region_id: {
            "support_kind": region.support_kind.value,
            "description": region.description,
            "requirement_ids": list(region.requirement_ids),
            "edit_ids": list(region.edit_ids),
        }
        for region in work.edit_request.regions
    }
    assert scope
    return scope


def _removal_call(scope: dict[str, Any]) -> Any:
    request = trial_request(
        request_id="blind-scope",
        trial_kind="relative",
        claim="remove one of the cups",
        entity="cups",
        source_total=3,
        source=_SOURCE,
        candidate=_CANDIDATE,
        provider_id="local",
        model_id="qwen35-2b",
        reading=CountReading("removed", 1, None, "single", False, "cups"),
    )
    return observation_prompt(request.model_copy(update={"region_scope_summary": scope}))


def test_a_real_removal_plans_purpose_never_reaches_a_count_call() -> None:
    scope = _real_removal_scope()
    purposes = [region["description"] for region in scope.values()]
    assert any("removal" in purpose for purpose in purposes)  # the real plan states the number
    body = json.loads(_removal_call(scope).user_text)
    assert [row["requirement"] for row in body["requirements"]] == ["count: cups"]
    shown = body["requested_change_scope"]
    assert set(shown) == set(scope)
    for region_id, region in shown.items():
        assert set(region) <= {"support_kind", "requirement_ids", "edit_ids"}
        assert region["support_kind"] == scope[region_id]["support_kind"]
        assert region["edit_ids"] == scope[region_id]["edit_ids"]
    text = _removal_call(scope).user_text
    assert all(purpose not in text for purpose in purposes)


def test_a_call_with_no_count_row_keeps_the_region_purpose() -> None:
    scope = _real_removal_scope()
    text = render_verification_user_text(
        original_prompt="remove one cup",
        requirements=(("the table is clear", True, RequirementKind.ENTITY),),
        preservation_goals=(),
        change_scope=scope,
        image_manifest=[],
        schema={},
    )
    shown = json.loads(text)["requested_change_scope"]
    assert shown == scope


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner),
    max_leaves=6,
)


@given(
    scope=st.dictionaries(
        st.text(min_size=1, max_size=8),
        st.one_of(
            st.dictionaries(st.text(max_size=8), _JSON, max_size=5),
            _JSON,
        ),
        max_size=4,
    )
)
def test_property_a_blind_scope_holds_only_allowlisted_fields(scope: dict[str, Any]) -> None:
    shown = blind_change_scope(scope)
    assert set(shown) == set(scope)
    for region_id, region in shown.items():
        assert set(region) <= {"support_kind", "requirement_ids", "edit_ids"}
        original = scope[region_id]
        for key, value in region.items():
            assert isinstance(original, dict) and original[key] == value


@pytest.mark.parametrize(
    ("text", "number", "noun"),
    [
        ("three horses", "three", "three horses"),
        ("3 horses", "3", "3 horses"),
        ("三匹の馬", "三匹", "三匹の馬"),
        ("three horses", "three horses", "horses"),
        ("3 horses", "3", "3"),
    ],
)
def test_a_noun_quote_overlapping_the_count_quote_is_refused(
    text: str, number: str, noun: str
) -> None:
    verdict = evaluated(text, item(text, number, noun))
    assert "count_noun_overlaps_count_quote" in verdict.reasons
    assert verdict.count is None


@pytest.mark.parametrize(
    ("text", "number", "noun"),
    [
        ("three horses", "three", "horses"),
        ("3 horses", "3", "horses"),
        ("三匹の馬", "三匹", "馬"),
        ("horses: 3", "3", "horses"),
        # Padded quotes share only the layout space between them, which is not content.
        (" three horses ", " three ", " horses "),
    ],
)
def test_a_noun_quote_beside_the_count_quote_is_kept(text: str, number: str, noun: str) -> None:
    verdict = evaluated(text, item(text, number, noun))
    assert verdict.reasons == ()
    assert verdict.count is not None and verdict.count.noun == noun


@given(
    head=st.text(alphabet="abcdefgh", min_size=1, max_size=6),
    gap=st.sampled_from(["", " ", " - "]),
    tail=st.text(alphabet="ijklmnop", min_size=1, max_size=6),
    overlap=st.booleans(),
)
def test_property_the_noun_quote_is_kept_exactly_when_its_span_misses_the_count_quote(
    head: str, gap: str, tail: str, overlap: bool
) -> None:
    text = f"{head}{gap}{tail}"
    noun = text if overlap else tail
    reasons = evaluated(text, item(text, head, noun)).reasons
    assert ("count_noun_overlaps_count_quote" in reasons) is overlap
