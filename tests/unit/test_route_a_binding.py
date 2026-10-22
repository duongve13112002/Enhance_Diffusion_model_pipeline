"""R3-ROUTE-A-W2: a route-A pick as an explicit, validated row of the generation bundle.

Pre-mortem w2-premortem items 5, 12, 13, 16, 39 (decision 130). Labelled doubles only: the bundle
is the GEN-RETRIEVAL double bundle, the merged call the labelled ``MergedVlmDouble``; nothing is a
model. Invariant under test (fail closed, never weaker than the merged survival rule for anything
the merged call judged): a reference governed by a pick survives only if the merged call was
applied, no merged row of ANOTHER concept owns its record, and a merged row of the SAME concept (if
any) says ``wanted``; with no merged row the pick is the verdict. A merged ``excluded`` or
``unclear`` verdict of the picked concept always wins, and without picks the result is
byte-identical to the merged rule.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_concept_selection import (
    NO_REFERENCE_BOUND,
    PICKED,
    ConceptSelectionJobRecord,
    KeywordSelectionRecord,
    record_binding,
)
from image_correction.generation_references import (
    GenerationReferenceBundle,
    GenerationReferenceError,
    build_generation_bundle,
    generation_bundle_sha256,
)
from image_correction.merged_vlm_references import ConceptBinding, apply_concepts_to_bundle
from image_correction.route_a_evidence import RouteAPick
from tests.unit.test_generation_reference_verification import retrieved
from tests.unit.test_merged_vlm_references import _body, _gen_result

CAT = "req_921d20a326350a35e2366f92"
HAT = "req_e10a6312451f9781c1b2edfe"
POOL = "c" * 64
CAT_ASSETS = ("asset-cat-1", "asset-cat-2")
RECORDS = {"cat-1": CAT, "cat-2": CAT, "hat-1": HAT}
ASSETS = {"cat-1": "asset-cat-1", "cat-2": "asset-cat-2", "hat-1": "asset-hat-1"}
PICK = RouteAPick(CAT, "route_cat", POOL, CAT_ASSETS)


def apply_route(
    gold: dict[str, str],
    binding: dict[str, tuple[str, ...]],
    picks: tuple[RouteAPick, ...] | None = (PICK,),
    *,
    unavailable: bool = False,
    rule: dict[str, str] | None = None,
) -> tuple[GenerationReferenceBundle, GenerationReferenceBundle]:
    bundle, _, _ = retrieved()
    applied = apply_concepts_to_bundle(
        bundle,
        _gen_result(bundle, gold, unavailable=unavailable),
        rule_net=rule or {},
        binding=ConceptBinding(binding),
        route_a=picks,
    )
    return bundle, applied


def kept(applied: GenerationReferenceBundle) -> list[str]:
    return [item.record_id for item in applied.references]


def outcomes(applied: GenerationReferenceBundle) -> dict[str, str]:
    return {item.record_id: item.outcome for item in applied.allocations}


# --- the pick is the verdict only where the merged call said nothing about its concept -----------


def test_a_pick_keeps_its_references_when_the_merged_call_ruled_other_concepts_only() -> None:
    before, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)})

    assert kept(after) == ["cat-1", "hat-1", "cat-2"] and after.cap_reasons == ()
    assert [row.model_dump() for row in after.route_a] == [
        {
            "keyword_id": "G1",
            "requirement_id": CAT,
            "concept_id": "route_cat",
            "pool_sha256": POOL,
            "asset_ids": CAT_ASSETS,
            "bound": ("cat-1", "cat-2"),
        }
    ]
    assert after.sha256 != before.sha256 == generation_bundle_sha256(before)
    assert build_generation_bundle(_body(after)) == after  # the honest body re-validates


def test_without_the_pick_the_same_references_drop_as_unbound_and_cap() -> None:
    _, plain = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=None)

    assert kept(plain) == ["hat-1"] and plain.cap_reasons == ("concept_unbound",)
    assert plain.route_a == () and "route_a" not in plain.model_dump(mode="json")


@pytest.mark.parametrize("verdict", ["excluded", "unclear"])
def test_a_merged_verdict_of_the_picked_concept_vetoes_the_pick(verdict: str) -> None:
    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}

    _, after = apply_route({"route_cat": verdict, "hat_c": "wanted"}, binding)

    assert kept(after) == ["hat-1"]
    expected = "dropped_concept_excluded" if verdict == "excluded" else "dropped_concept_unclear"
    assert outcomes(after) == {"cat-1": expected, "hat-1": "sent", "cat-2": expected}
    assert after.route_a and after.route_a[0].bound == ("cat-1", "cat-2")
    assert build_generation_bundle(_body(after)) == after


def test_a_merged_wanted_verdict_of_the_picked_concept_agrees_with_the_pick() -> None:
    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}

    _, after = apply_route({"route_cat": "wanted", "hat_c": "wanted"}, binding)

    assert kept(after) == ["cat-1", "hat-1", "cat-2"] and after.cap_reasons == ()


def test_a_rule_net_veto_of_the_picked_concept_wins_over_the_pick() -> None:
    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}

    _, after = apply_route(
        {"route_cat": "wanted", "hat_c": "wanted"}, binding, rule={"route_cat": "ledger_negative"}
    )

    assert kept(after) == ["hat-1"]


def test_a_merged_row_of_another_concept_that_owns_the_record_makes_it_ambiguous() -> None:
    binding = {"other_c": ("cat-1",), "hat_c": ("hat-1",)}

    _, after = apply_route({"other_c": "wanted", "hat_c": "wanted"}, binding)

    assert "cat-1" not in kept(after) and after.cap_reasons == ("concept_binding_ambiguous",)
    assert outcomes(after)["cat-1"] == "dropped_concept_ambiguous"
    assert "cat-2" in kept(after)  # the pick still governs the record nobody else owns


def test_an_unavailable_merged_call_drops_the_picked_references_and_caps() -> None:
    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, unavailable=True)

    assert after.references == () and after.status == "text_only"
    assert "merged_vlm_unavailable" in after.cap_reasons
    assert set(outcomes(after).values()) == {"dropped_concept_unavailable"}


def test_a_pick_governs_only_references_of_its_own_keyword_and_pool_assets() -> None:
    narrow = RouteAPick(CAT, "route_cat", POOL, ("asset-cat-1",))
    foreign = RouteAPick(CAT, "route_hat", POOL, ("asset-hat-1",))

    _, only_one = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=(narrow,))
    _, none_bound = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=(foreign,))

    assert kept(only_one) == ["cat-1", "hat-1"] and only_one.route_a[0].bound == ("cat-1",)
    assert outcomes(only_one)["cat-2"] == "dropped_concept_unbound"
    assert kept(none_bound) == ["hat-1"] and none_bound.route_a == ()


def test_a_pick_for_a_keyword_the_bundle_does_not_have_binds_nothing() -> None:
    ghost = RouteAPick("req_ghost", "route_cat", POOL, CAT_ASSETS)

    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=(ghost,))

    assert after.route_a == () and kept(after) == ["hat-1"]


def test_two_picks_for_one_keyword_cannot_claim_the_same_record() -> None:
    twin = RouteAPick(CAT, "route_cat_two", POOL, CAT_ASSETS)

    with pytest.raises(ValueError, match="one route-A pick"):
        apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=(PICK, twin))


def test_a_bundle_already_bound_to_route_a_is_not_bound_twice() -> None:
    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)})

    with pytest.raises(GenerationReferenceError):
        apply_concepts_to_bundle(
            after,
            _gen_result(after, {"hat_c": "wanted"}),
            rule_net={},
            binding=ConceptBinding({"hat_c": ("hat-1",)}),
            route_a=(PICK,),
        )


# --- mode off: the merged rule exactly ---------------------------------------------------------


@pytest.mark.parametrize("picks", [None, ()])
def test_without_picks_the_result_equals_the_merged_rule_and_its_digest(
    picks: tuple[RouteAPick, ...] | None,
) -> None:
    gold = {"cat_c": "excluded", "hat_c": "wanted"}
    binding = {"cat_c": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    bundle, _, _ = retrieved()
    baseline = apply_concepts_to_bundle(
        bundle, _gen_result(bundle, gold), rule_net={}, binding=ConceptBinding(binding)
    )

    _, with_none = apply_route(gold, binding, picks=picks)

    assert with_none == baseline and with_none.sha256 == baseline.sha256
    assert with_none.route_a == () and "route_a" not in with_none.model_dump(mode="json")


# --- a forged bundle cannot smuggle a route-A claim --------------------------------------------


def _row(body: dict[str, Any]) -> dict[str, Any]:
    return body["route_a"][0]


def test_a_forged_route_a_row_is_refused() -> None:
    _, honest = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)})
    base = _body(honest)

    def foreign_record(body: dict[str, Any]) -> None:
        _row(body)["bound"] = ["cat-1", "cat-2", "hat-1"]

    def asset_not_in_pool(body: dict[str, Any]) -> None:
        _row(body)["asset_ids"] = ["asset-cat-1"]

    def unknown_keyword(body: dict[str, Any]) -> None:
        _row(body)["requirement_id"] = "req_unknown"

    def duplicate_row(body: dict[str, Any]) -> None:
        body["route_a"] = [body["route_a"][0], dict(body["route_a"][0], bound=["cat-1"])]

    def without_merged_record(body: dict[str, Any]) -> None:
        body["merged_concepts"] = None

    def unsorted_bound(body: dict[str, Any]) -> None:
        _row(body)["bound"] = ["cat-2", "cat-1"]

    def pool_digest_malformed(body: dict[str, Any]) -> None:
        _row(body)["pool_sha256"] = "XYZ"

    def concept_id_malformed(body: dict[str, Any]) -> None:
        _row(body)["concept_id"] = "bad id!"

    def extra_key(body: dict[str, Any]) -> None:
        _row(body)["verdict"] = "wanted"

    for forge in (
        foreign_record,
        asset_not_in_pool,
        unknown_keyword,
        duplicate_row,
        without_merged_record,
        unsorted_bound,
        pool_digest_malformed,
        concept_id_malformed,
        extra_key,
    ):
        body = {**base, "route_a": [dict(item) for item in base["route_a"]]}
        forge(body)
        with pytest.raises((ValidationError, GenerationReferenceError, ValueError)):
            build_generation_bundle(body)


def test_a_dropped_reference_cannot_be_put_back_by_a_forged_route_a_row() -> None:
    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    _, vetoed = apply_route({"route_cat": "excluded", "hat_c": "wanted"}, binding)
    before, _ = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)})
    body = _body(vetoed)
    body["references"] = _body(before)["references"]
    allocations = _body(before)["allocations"]
    body["allocations"] = allocations

    with pytest.raises((ValidationError, GenerationReferenceError, ValueError)):
        build_generation_bundle(body)


# --- the job record -------------------------------------------------------------------------------


def _record(*requirement_ids: str) -> ConceptSelectionJobRecord:
    record = ConceptSelectionJobRecord(
        label="experimental_claude_route_a",
        provider_id="claude-api",
        model_id="claude-haiku-5-5",
        arm_id="arm",
        window_decision="439",
        arm_role="concept_select_primary",
        prompt_id="p",
        prompt_sha256="0" * 64,
        pick_relations=("same",),
        max_calls_per_job=3,
        order_policy="planner_order",
        context_mode="none",
        context_max_characters=400,
        missing_context="keyword_only",
        pool_concurrency=1,
        reply_excerpt_bytes=512,
    )
    for index, requirement_id in enumerate(requirement_ids, start=1):
        record.keywords.append(
            KeywordSelectionRecord(f"G{index}", requirement_id, "q", outcome=PICKED, pick="c")
        )
    return record


def test_the_record_lists_the_bound_records_and_their_fate() -> None:
    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    _, after = apply_route({"route_cat": "excluded", "hat_c": "wanted"}, binding)
    record = _record(CAT)

    record_binding(record, after, None)

    row = record.keywords[0]
    assert row.bound_records == ["cat-1", "cat-2"]
    assert row.reference_outcomes == {
        "cat-1": "dropped_concept_excluded",
        "cat-2": "dropped_concept_excluded",
    }


def test_a_pick_without_a_governed_reference_says_so_and_a_refused_binding_is_recorded() -> None:
    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=())
    record = _record(CAT)

    record_binding(record, after, None)
    assert (
        record.keywords[0].detail == NO_REFERENCE_BOUND and record.keywords[0].bound_records == []
    )

    refused = _record(CAT, HAT)
    record_binding(refused, after, "concept_binding_stale")
    assert [(row.outcome, row.detail) for row in refused.keywords] == [
        ("binding_refused", "concept_binding_stale")
    ] * 2


def test_a_text_only_freeze_keeps_the_retrieval_cause_in_the_row_detail() -> None:
    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)}, picks=())
    failed = after.model_copy(update={"retrieval_failure": "knowledge_http_503"})
    record = _record(CAT)

    record_binding(record, failed, None)

    assert record.keywords[0].detail == f"{NO_REFERENCE_BOUND}:knowledge_http_503"


# --- property: the binding/veto invariant against an independent oracle ------------------------

VERDICTS = st.sampled_from(["wanted", "excluded", "unclear"])
CONCEPTS = ("route_cat", "cat_c", "hat_c")


@given(
    verdicts=st.tuples(VERDICTS, VERDICTS, VERDICTS),
    owners=st.fixed_dictionaries(
        {record: st.sets(st.sampled_from(CONCEPTS)) for record in RECORDS}
    ),
    assets=st.sets(st.sampled_from(sorted(ASSETS.values())), min_size=1),
    unavailable=st.booleans(),
    with_pick=st.booleans(),
    route_known=st.booleans(),
)
def test_property_a_reference_survives_only_by_the_binding_rule(
    verdicts: tuple[str, str, str],
    owners: dict[str, set[str]],
    assets: set[str],
    unavailable: bool,
    with_pick: bool,
    route_known: bool,
) -> None:
    # ``route_known``: the merged call ruled the picked concept id at all. When it did, its verdict
    # decides the pick even for a record it did not bind (an excluded concept is excluded); when it
    # did not, the pick alone is the verdict for the records nobody else owns.
    concepts = CONCEPTS if route_known else CONCEPTS[1:]
    verdict = dict(zip(CONCEPTS, verdicts, strict=True))
    held_by = {record: held & set(concepts) for record, held in owners.items()}
    binding = {
        concept: tuple(sorted(record for record, held in held_by.items() if concept in held))
        for concept in concepts
    }
    pick = RouteAPick(CAT, "route_cat", POOL, tuple(sorted(assets)))

    _, applied = apply_route(
        {concept: verdict[concept] for concept in concepts},
        binding,
        picks=(pick,) if with_pick else None,
        unavailable=unavailable,
    )

    survivors = set(kept(applied))
    for record, requirement in RECORDS.items():
        held = held_by[record]
        governed = with_pick and requirement == CAT and ASSETS[record] in assets
        if unavailable:
            expect = False
        elif governed:
            if held - {"route_cat"}:
                expect = False
            elif route_known:
                expect = verdict["route_cat"] == "wanted"
            else:
                expect = True
        else:
            expect = len(held) == 1 and verdict[next(iter(held))] == "wanted"
        assert (record in survivors) == expect, (record, held, verdict, assets, route_known)
        # M2 floor: a merged verdict that is not wanted never survives on any owner.
        if record in survivors and not unavailable:
            assert all(verdict[concept] == "wanted" for concept in held)
    assert build_generation_bundle(_body(applied)) == applied
