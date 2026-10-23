"""R3-ROUTE-A-W2: the record schema and the asset evidence the preflight gate reads.

CPU only, labelled doubles (``ScriptedClaude``, ``PoolDouble``, the real SQLite ledger). The gate
of R3-PREFLIGHT-WIRE must prove that no sent reference asset lies outside the pick, so every
route-A record carries ``candidates[].asset_ids`` (the picked candidate's catalogue assets) and
``bound_assets`` (the assets that entered the bundle for the keyword).

Invariant under test: both fields are present on every row, sorted, unique and bounded; they are
non-empty only on a ``picked`` row (the picked candidate's assets, and the bound ones); every
other outcome, each failure included, records empty lists; ``assets_outside_pick`` names exactly
the bound assets that are not the pick's. ``OUTCOMES`` and the record models are importable from
``concept_selection_schema`` alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.generation_concept_selection as stage_module
from image_correction.concept_selection_schema import (
    BINDING_REFUSED,
    CANDIDATE_KEYS,
    CLAUDE_REFUSAL,
    CLAUDE_TIMEOUT,
    CLOUD_NOT_ALLOWED,
    JOB_CAP,
    JOB_NOT_REGISTERED,
    KEYWORD_KEYS,
    MAX_RECORD_ASSETS,
    OUTCOMES,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    POOL_FAILED,
    POOL_TOO_LARGE,
    POOL_UNAVAILABLE,
    RECORD_KEYS,
    REPLY_INVALID,
    RESUMED_JOB,
    STAGE_ERROR,
    STAGE_OUTCOMES,
    STAGE_OVERRUN,
    STAGE_TIMEOUT,
    WINDOW_EXHAUSTED,
    ConceptSelectionRecord,
    KeywordRecord,
    StageFailureRecord,
    assets_outside_pick,
    parse_record,
)
from image_correction.generation_concept_selection import (
    ConceptSelectionJobRecord,
    KeywordSelectionRecord,
    mark_unbound,
    record_binding,
)
from image_correction.route_a_evidence import MAX_ROUTE_A_ASSETS
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import message
from tests.unit.route_a_doubles import PoolDouble, concept, same, stage_for
from tests.unit.test_generation_concept_selection import run

pytestmark = pytest.mark.usefixtures("no_network")

PICKED_ASSETS = ["asset-2a", "asset-2b"]
POOL_TWO = [concept(1, ["asset-9"]), concept(2, ["asset-2b", "asset-2a"])]


# --- one importable place ---------------------------------------------------------------------


def test_the_outcome_vocabulary_is_the_one_object_both_modules_expose() -> None:
    assert stage_module.OUTCOMES is OUTCOMES
    assert len(set(OUTCOMES)) == len(OUTCOMES)
    assert {PICKED, PICKED_NONE, BINDING_REFUSED, *STAGE_OUTCOMES} <= set(OUTCOMES)
    assert STAGE_OUTCOMES == (STAGE_TIMEOUT, STAGE_ERROR)
    assert {RESUMED_JOB, STAGE_OVERRUN} <= set(OUTCOMES)
    assert MAX_RECORD_ASSETS == MAX_ROUTE_A_ASSETS


@pytest.mark.asyncio
async def test_the_record_keys_are_the_schema_keys(project_tmp: Path) -> None:
    stage, _, _, _ = stage_for(project_tmp, same("C2", of=2), pool=PoolDouble(default=POOL_TWO))
    _, record = await run(stage)
    document = record.as_record()
    row = document["keywords"][0]

    # A Claude record keeps run 439's keys: vlm_stage appears on a local-provider record only.
    assert RECORD_KEYS - set(document) == {"refusal", "stage_outcome", "vlm_stage"}
    assert set(row) | {"detail", "reply_failure"} == KEYWORD_KEYS
    assert set(row["candidates"][0]) == CANDIDATE_KEYS
    assert isinstance(parse_record(document), ConceptSelectionRecord)


# --- the stage writes the asset evidence --------------------------------------------------------


@pytest.mark.asyncio
async def test_the_picked_candidate_carries_the_catalogue_assets_and_the_others_none(
    project_tmp: Path,
) -> None:
    stage, _, _, _ = stage_for(project_tmp, same("C2", of=2), pool=PoolDouble(default=POOL_TWO))

    _, record = await run(stage)

    row = record.as_record()["keywords"][0]
    assert row["outcome"] == PICKED and row["pick"] == "concept-2"
    assert {item["concept_id"]: item["asset_ids"] for item in row["candidates"]} == {
        "concept-1": [],
        "concept-2": PICKED_ASSETS,
    }
    assert row["bound_assets"] == []  # nothing is bound before the freeze


def _scenario(name: str, root: Path) -> tuple[Any, dict[str, Any]]:
    """(stage, run arguments) of one outcome; the stage double is built per scenario."""

    pool = PoolDouble(default=POOL_TWO)
    reply = same("C2", of=2)
    options: dict[str, Any] = {}
    run_args: dict[str, Any] = {}
    if name == PICKED_NONE:
        reply = same(of=2)
    elif name == PICK_AMBIGUOUS:
        reply = same("C1", "C2", of=2)
    elif name == POOL_EMPTY:
        pool = PoolDouble(default=[])
    elif name == POOL_UNAVAILABLE:
        pool = PoolDouble(error="knowledge_http_503")
    elif name == POOL_FAILED:
        pool = PoolDouble(failed="retrieval_busy")
    elif name == POOL_TOO_LARGE:
        options["selection"] = {"max_pool_candidates": 1}
    elif name == CLAUDE_REFUSAL:
        reply = message("", stop="refusal")
    elif name == REPLY_INVALID:
        reply = message("not json")
    elif name == CLAUDE_TIMEOUT:
        reply = 30.0
        options["selection"] = {"call_timeout_seconds": 0.2}
    elif name == WINDOW_EXHAUSTED:
        options["arm"] = {"max_window_calls": 1}
        run_args["keywords"] = 2
    elif name == JOB_CAP:
        options["selection"] = {"max_calls_per_job": 1}
        run_args["keywords"] = 2
    elif name == CLOUD_NOT_ALLOWED:
        run_args["allow_cloud"] = False
    elif name == JOB_NOT_REGISTERED:
        options["registered"] = False
    stage, *_ = stage_for(root, reply, reply, pool=pool, **options)
    return stage, run_args


FAILURES = [
    PICKED_NONE,
    PICK_AMBIGUOUS,
    POOL_EMPTY,
    POOL_UNAVAILABLE,
    POOL_FAILED,
    POOL_TOO_LARGE,
    CLAUDE_REFUSAL,
    REPLY_INVALID,
    CLAUDE_TIMEOUT,
    WINDOW_EXHAUSTED,
    JOB_CAP,
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
]


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", FAILURES)
async def test_every_non_picked_outcome_records_empty_asset_lists_never_missing(
    project_tmp: Path, outcome: str
) -> None:
    stage, run_args = _scenario(outcome, project_tmp / outcome)

    _, record = await run(stage, **run_args)

    document = record.as_record()
    parsed = parse_record(document)  # the whole block validates against the schema
    assert isinstance(parsed, ConceptSelectionRecord)
    seen = {row["outcome"] for row in document["keywords"]}
    assert outcome in seen and seen <= set(OUTCOMES)
    for row in document["keywords"]:
        assert "bound_assets" in row and all("asset_ids" in item for item in row["candidates"])
        if row["outcome"] != PICKED:
            assert row["bound_assets"] == []
            assert all(item["asset_ids"] == [] for item in row["candidates"])
    assert assets_outside_pick(parsed) == {}


@pytest.mark.asyncio
async def test_the_pipeline_failure_block_is_a_schema_shape(project_tmp: Path) -> None:
    base = {
        "label": "experimental_x",
        "evidence_class": "experimental_claude_route_a",
        "qwen_2b_evidence": False,
        "arm_role": "concept_select_primary",
        "window_decision": "439",
    }
    for code in STAGE_OUTCOMES:
        parsed = parse_record({**base, "stage_outcome": code})
        assert isinstance(parsed, StageFailureRecord) and parsed.stage_outcome == code
    for bad in (
        {**base, "qwen_2b_evidence": True, "stage_outcome": STAGE_ERROR},
        {**base, "stage_outcome": "picked"},
        {**base, "evidence_class": "qwen_2b", "stage_outcome": STAGE_ERROR},
        {key: value for key, value in base.items() if key != "evidence_class"}
        | {"stage_outcome": STAGE_ERROR},
        {key: value for key, value in base.items() if key != "window_decision"}
        | {"stage_outcome": STAGE_ERROR},
        base,
    ):
        with pytest.raises(ValidationError):
            parse_record(bad)


# --- the binding writes the bound assets ---------------------------------------------------------


def _bound_record(requirement_ids: tuple[str, ...]) -> ConceptSelectionJobRecord:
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
        row = KeywordSelectionRecord(
            f"G{index}", requirement_id, "q", outcome=PICKED, pick="route_cat"
        )
        row.candidates = [
            {
                "wire_id": "C1",
                "concept_id": "route_cat",
                "name": "Cat",
                "score": 0.9,
                "asset_ids": ["asset-cat-1", "asset-cat-2"],
            }
        ]
        record.keywords.append(row)
    return record


def test_bound_assets_equal_the_final_bundles_assets_for_the_keyword() -> None:
    from tests.unit.test_route_a_binding import CAT, HAT, apply_route

    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    _, after = apply_route({"route_cat": "wanted", "hat_c": "wanted"}, binding)
    record = _bound_record((CAT, HAT))
    record.keywords[1].candidates[0]["asset_ids"] = ["asset-hat-1"]

    record_binding(record, after, None)

    by_keyword = {
        row.keyword_id: sorted(
            {
                item.reference_asset_id
                for item in after.references
                if row.keyword_id in item.keyword_ids
            }
        )
        for row in record.keywords
    }
    assert [row.bound_assets for row in record.keywords] == [
        by_keyword["G1"],
        by_keyword["G2"],
    ]
    assert record.keywords[0].bound_assets == ["asset-cat-1", "asset-cat-2"]
    assert record.keywords[1].bound_assets == ["asset-hat-1"]


def test_a_vetoed_pick_records_only_the_assets_that_stayed_in_the_bundle() -> None:
    from tests.unit.test_route_a_binding import CAT, apply_route

    binding = {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    _, after = apply_route({"route_cat": "excluded", "hat_c": "wanted"}, binding)
    record = _bound_record((CAT,))

    record_binding(record, after, None)

    assert record.keywords[0].bound_assets == []  # the dropped references left the bundle


def test_a_refused_binding_and_an_unbound_pick_clear_every_asset() -> None:
    from tests.unit.test_route_a_binding import CAT, HAT, apply_route

    _, after = apply_route({"hat_c": "wanted"}, {"hat_c": ("hat-1",)})
    refused = _bound_record((CAT, HAT))
    record_binding(refused, after, "concept_binding_stale")
    unbound = _bound_record((CAT, HAT))
    mark_unbound(unbound, "merged_call_missing")

    for record in (refused, unbound):
        for row in record.keywords:
            assert row.outcome == BINDING_REFUSED and row.bound_assets == []
            assert all(item["asset_ids"] == [] for item in row.candidates)


# --- the schema and the proof ----------------------------------------


def _row(**updates: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "keyword_id": "G1",
        "requirement_id": "R1",
        "query": "q",
        "outcome": PICKED,
        "pool_sha256": "a" * 64,
        "restoration": "off",
        "candidates": [
            {"wire_id": "C1", "concept_id": "c1", "name": "n", "score": 0.5, "asset_ids": ["a1"]},
            {"wire_id": "C2", "concept_id": "c2", "name": "n", "score": 0.4, "asset_ids": []},
        ],
        "relations": {"c1": "same", "c2": "unrelated"},
        "reading": None,
        "pick": "c1",
        "reply_sha256": None,
        "calls": 1,
        "bound_records": [],
        "reference_outcomes": {},
        "bound_assets": ["a1"],
    }
    row.update(updates)
    return row


def test_a_well_formed_picked_row_validates_and_a_missing_field_does_not() -> None:
    KeywordRecord.model_validate(_row())
    for key in ("bound_assets",):
        broken = _row()
        del broken[key]
        with pytest.raises(ValidationError):
            KeywordRecord.model_validate(broken)
    broken = _row()
    del broken["candidates"][0]["asset_ids"]
    with pytest.raises(ValidationError):
        KeywordRecord.model_validate(broken)


@pytest.mark.parametrize(
    "updates",
    [
        {"bound_assets": ["b", "a"]},
        {"bound_assets": ["a", "a"]},
        {"bound_assets": [""]},
        {"bound_assets": [f"a{i:05d}" for i in range(MAX_RECORD_ASSETS + 1)]},
        {"outcome": PICKED_NONE},
        {"outcome": "made_up"},
        {"pick": None},
        {"pick": "c2"},
        {"outcome": BINDING_REFUSED, "bound_assets": []},
    ],
)
def test_a_row_that_breaks_the_asset_rules_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        KeywordRecord.model_validate(_row(**updates))


def test_assets_outside_the_pick_are_named_per_keyword() -> None:
    document = {
        "label": "x",
        "evidence_class": "experimental_claude_route_a",
        "qwen_2b_evidence": False,
        "route": "primary_cloud",
        "provider_id": "claude-api",
        "model_id": "m",
        "arm_id": "a",
        "window_decision": "439",
        "arm_role": "r",
        "prompt_id": "p",
        "prompt_sha256": "0" * 64,
        "parser_version": "v",
        "pick_relations": ["same"],
        "pool_contract": "c",
        "max_calls_per_job": 3,
        "calls_dispatched": 1,
        "calls_ok": 1,
        "ledger_calls": 1,
        "keywords": [_row(bound_assets=["a1", "zz-stray"]), _row(requirement_id="R2")],
    }
    parsed = parse_record(document)
    assert isinstance(parsed, ConceptSelectionRecord)

    assert assets_outside_pick(parsed) == {"R1": ("zz-stray",)}


ASSET = st.sampled_from(["a1", "a2", "a3", "a4"])


@given(
    outcome=st.sampled_from(OUTCOMES),
    pick_assets=st.lists(ASSET, unique=True, max_size=3),
    other_assets=st.lists(ASSET, unique=True, max_size=3),
    bound=st.lists(ASSET, unique=True, max_size=3),
    pick_named=st.booleans(),
    raw_order=st.booleans(),
)
def test_property_assets_are_empty_unless_picked_and_then_belong_to_one_candidate(
    outcome: str,
    pick_assets: list[str],
    other_assets: list[str],
    bound: list[str],
    pick_named: bool,
    raw_order: bool,
) -> None:
    # An independent oracle of the schema rule.
    first = sorted(pick_assets) if not raw_order else sorted(pick_assets, reverse=True)
    document = _row(
        outcome=outcome,
        pick="c1" if pick_named else None,
        candidates=[
            {"wire_id": "C1", "concept_id": "c1", "name": "n", "score": 0.5, "asset_ids": first},
            {
                "wire_id": "C2",
                "concept_id": "c2",
                "name": "n",
                "score": 0.4,
                "asset_ids": sorted(other_assets),
            },
        ],
        bound_assets=sorted(bound),
    )
    sorted_ok = first == sorted(first)
    if outcome != PICKED:
        expected = not pick_assets and not other_assets and not bound
    else:
        expected = pick_named and sorted_ok and bool(pick_assets) and not other_assets
    try:
        KeywordRecord.model_validate(document)
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted is expected
