"""The planner-payload builder emits only what a model could author; the A2 refusal stands.

R-261, decisions 628-633. The builder (``tests/support/planner_payload.py``) must refuse a fixture
that no model could have authored (non-NFC, absent or repeated quote, uncovered segment, an edge
the test did not state). The ledger-side tests prove the A2 refusal is still reached when an item
is not atomic, unbound, ambiguous or uncovered, so the migration did not weaken it.
"""

from __future__ import annotations

import unicodedata

import pytest

from image_correction.requirement_ledger import (
    RequirementPlannerPayload,
    resolve_planner_payload,
)
from tests.support.planner_payload import (
    MISSING,
    PlannerFixtureError,
    UnboundQuoteError,
    model_item,
    model_ledger,
    model_non_visual,
    model_payload,
    prompt_envelope,
    uncovered_segments,
)

PROMPT = "a red cat on a sofa"


def _issues(items: list[dict], *, prompt: str = PROMPT, coverage_complete: bool | None = True):
    body = {"contract_version": "3", "stage": "requirement_planning", "requirements": items}
    if coverage_complete is not None:
        body["coverage_complete"] = coverage_complete
    reply = RequirementPlannerPayload.model_validate(body)
    return resolve_planner_payload(prompt_envelope(prompt), reply)[1]


def _codes(issues) -> set[str]:
    return {issue.code for issue in issues}


# builder refusals ---------------------------------------------------------------------------


def test_the_builder_emits_only_version_3_and_a_valid_payload() -> None:
    body = model_payload(PROMPT, [model_item(PROMPT, "a red cat on a sofa", "entity")])
    assert body["contract_version"] == "3"
    assert body["coverage_complete"] is True
    RequirementPlannerPayload.model_validate(body)


def test_the_builder_refuses_a_quote_that_is_not_in_the_prompt() -> None:
    with pytest.raises(UnboundQuoteError, match="not in segment"):
        model_item(PROMPT, "a green dog", "entity")


@pytest.mark.parametrize("quote", ["A RED CAT", "a  red cat", "a rèd cat"])
def test_the_builder_refuses_a_quote_folded_by_case_space_or_accent(quote: str) -> None:
    with pytest.raises(UnboundQuoteError):
        model_item(PROMPT, quote, "entity")


def test_the_builder_refuses_a_quote_that_is_not_nfc() -> None:
    prompt = "đổi nền thành biển"
    nfd = unicodedata.normalize("NFD", "đổi nền")
    assert nfd != unicodedata.normalize("NFC", nfd)
    with pytest.raises(UnboundQuoteError, match="not NFC"):
        model_item(prompt, nfd, "entity")


def test_the_builder_accepts_an_nfc_quote_of_an_nfd_prompt() -> None:
    # Decision 631 option A: the ledger NFC-normalises the needle and the prompt, so the NFC
    # form binds; the builder checks the same way the ledger does.
    prompt = unicodedata.normalize("NFD", "đổi nền thành biển")
    item = model_item(prompt, "đổi nền", "entity")
    assert item["atomic"] is True


def test_the_builder_refuses_a_repeated_substring_as_ambiguous() -> None:
    prompt = "a cat and a cat"
    with pytest.raises(UnboundQuoteError, match="ambiguous"):
        model_item(prompt, "cat", "entity")


def test_the_builder_refuses_a_blank_excerpt_and_a_missing_segment() -> None:
    with pytest.raises(UnboundQuoteError):
        model_item(PROMPT, "   ", "entity")
    with pytest.raises(UnboundQuoteError, match="segment 5 does not exist"):
        model_item(PROMPT, "cat", "entity", segment=5)


@pytest.mark.parametrize(
    "kind", ["attribute", "count", "identity", "relation", "event", "negative"]
)
def test_the_builder_refuses_a_dependent_kind_without_stated_edges(kind: str) -> None:
    with pytest.raises(PlannerFixtureError, match="depends_on"):
        model_item(PROMPT, "red", kind)


def test_an_explicit_empty_edge_list_is_a_statement_and_is_accepted() -> None:
    # [] declares "no entity"; the test that writes it says why. The builder never defaults it.
    item = model_item(PROMPT, "red", "attribute", depends_on=[])
    assert item["depends_on"] == []
    assert MISSING is not None


def test_the_builder_refuses_a_flagged_event_without_covered_by() -> None:
    with pytest.raises(PlannerFixtureError, match="covered_by"):
        model_item(PROMPT, "on", "event", requested_edit=True, depends_on=[0])
    stated = model_item(PROMPT, "on", "event", requested_edit=True, depends_on=[0], covered_by=[0])
    assert stated["covered_by"] == [0]


def test_the_builder_refuses_an_unknown_kind() -> None:
    with pytest.raises(PlannerFixtureError, match="unknown requirement kind"):
        model_item(PROMPT, "cat", "animal")


def test_the_builder_refuses_coverage_complete_for_an_uncovered_segment() -> None:
    prompt = "a red cat.\n\nOn a sofa."
    first = model_item(prompt, "a red cat", "entity")
    segments_left = uncovered_segments(prompt, [first])
    assert segments_left, "the prompt must have a segment no item covers"
    with pytest.raises(PlannerFixtureError, match="coverage_complete"):
        model_payload(prompt, [first])
    # The refusal fixture is written explicitly: coverage omitted or false.
    assert "coverage_complete" not in model_payload(prompt, [first], coverage_complete=None)
    assert model_payload(prompt, [first], coverage_complete=False)["coverage_complete"] is False


def test_a_non_visual_row_covers_its_segment_and_its_quote_is_checked() -> None:
    row = model_non_visual(PROMPT, "a red cat on a sofa")
    assert uncovered_segments(PROMPT, [], [row]) == []
    with pytest.raises(UnboundQuoteError):
        model_non_visual(PROMPT, "not here")


def test_a_non_atomic_item_does_not_cover_its_segment() -> None:
    item = model_item(PROMPT, "a red cat on a sofa", "entity", atomic=False)
    assert uncovered_segments(PROMPT, [item]) == [0]
    with pytest.raises(PlannerFixtureError, match="coverage_complete"):
        model_payload(PROMPT, [item])


def test_a_non_atomic_item_is_a_refusal_fixture_and_skips_quote_and_edge_checks() -> None:
    item = model_item(PROMPT, "the sky", "attribute", atomic=False)
    assert item["atomic"] is False and "depends_on" not in item


# ledger-side A2 refusals: the migration did not weaken them ---------------------------------


def test_a_non_atomic_item_is_refused_by_the_ledger() -> None:
    items = [model_item(PROMPT, "a red cat on a sofa", "entity", atomic=False)]
    assert "segment_not_atomic" in _codes(_issues(items))
    ledger = model_ledger(PROMPT, items, coverage_complete=None)
    assert ledger.status.value == "needs_review"


def test_a_compound_excerpt_marked_atomic_binds_only_as_a_quote() -> None:
    # The builder cannot tell a compound from prose and does not try: it checks the quote and
    # the edges only. Whether "a red cat on a sofa" is one obligation is the model's declaration;
    # the ledger-side refusal of non-atomic items above is what keeps a wrong declaration out.
    item = model_item(PROMPT, "a red cat on a sofa", "entity")
    assert item["excerpt"] in PROMPT and item["atomic"] is True


def test_an_unbound_quote_is_refused_by_the_ledger() -> None:
    items = [{"segment": 0, "atomic": True, "kind": "entity", "excerpt": "a green dog"}]
    assert "binding_unbound" in _codes(_issues(items))
    # The builder refuses this quote; only a plain dict (as a model authors it) reaches the ledger.
    with pytest.raises(UnboundQuoteError):
        model_item(PROMPT, "a green dog", "entity")


def test_an_ambiguous_quote_is_refused_by_the_ledger() -> None:
    prompt = "a cat and a cat"
    items = [{"segment": 0, "atomic": True, "kind": "entity", "excerpt": "cat"}]
    assert "binding_ambiguous" in _codes(_issues(items, prompt=prompt))


def test_a_dependent_item_without_depends_on_is_refused_by_the_ledger() -> None:
    items = [{"segment": 0, "atomic": True, "kind": "attribute", "excerpt": "red"}]
    assert "binding_unbound" in _codes(_issues(items))


def test_a_flagged_event_without_covered_by_is_refused_by_the_ledger() -> None:
    items = [
        {"segment": 0, "atomic": True, "kind": "entity", "excerpt": "cat"},
        {
            "segment": 0,
            "atomic": True,
            "kind": "event",
            "excerpt": "on",
            "requested_edit": True,
            "depends_on": [0],
        },
    ]
    assert "binding_unbound" in _codes(_issues(items))


def test_an_uncovered_segment_is_refused_by_the_ledger() -> None:
    prompt = "a red cat.\n\nOn a sofa."
    items = [model_item(prompt, "a red cat", "entity")]
    assert "segment_uncovered" in _codes(_issues(items, prompt=prompt))
    ledger = model_ledger(prompt, items, coverage_complete=None)
    assert ledger.status.value == "needs_review"


def test_a_v2_payload_is_still_refused_for_the_v3_fields() -> None:
    # The builder never upgrades a v2 payload: a v2 body carrying an A2 field does not validate.
    body = {
        "contract_version": "2",
        "stage": "requirement_planning",
        "requirements": [{"segment": 0, "atomic": True, "kind": "entity", "excerpt": "cat"}],
    }
    with pytest.raises(ValueError):
        RequirementPlannerPayload.model_validate(body)
