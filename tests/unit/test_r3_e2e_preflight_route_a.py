"""R3-PREFLIGHT-WIRE phase 2: the ``route_a`` check against the record W2 really writes.

Every block here comes from ``ConceptSelectionJobRecord.as_record()`` (and is checked with
``parse_record``), never from a hand-written dict. The profile side is built from the real
``GenerationConceptSelectionSettings`` of the tracked route-A overlay.
"""

from __future__ import annotations

import copy
import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_pool_contracts import CONCEPT_POOL_CONTRACT_VERSION
from image_correction.concept_selection_prompts import PARSER_VERSION
from image_correction.concept_selection_schema import (
    EVIDENCE_CLASS,
    JOB_CAP,
    LEDGER_REFUSED,
    OUTCOMES,
    PICK_AMBIGUOUS,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    REPLY_INVALID,
    ConceptSelectionRecord,
    StageFailureRecord,
    assets_outside_pick,
    parse_record,
)
from image_correction.generation_concept_selection import (
    ConceptSelectionJobRecord,
    KeywordSelectionRecord,
)
from scripts.r3_e2e import preflight_check as pf
from scripts.r3_e2e.tool_config import ToolError
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_r3_e2e_preflight import (
    ARM,
    ASSET_A,
    ASSET_B,
    CONFIG_TEXT,
    PROFILE_SHA,
    codes,
    config,
    good_job,
    good_terminal,
    make_tree,
    run,
)

SELECTION = selection_settings()
POOL_SHA = "d" * 64
REPLY_SHA = "e" * 64
# A called row of a profile that sends no sentence: the payload digest, no context.
SENT_NOTHING = {"status": "not_requested", "user_text_sha256": "f" * 64}
ACCEPTED = (PICKED, PICKED_NONE, PICK_AMBIGUOUS, POOL_EMPTY)
ABSENT = object()


def resolved_with(selection: Any, *, pipeline: bool = True) -> Any:
    """The slice of ``ResolvedRuntime`` that ``route_a_profile`` reads."""

    stage = SimpleNamespace(retrieval=SimpleNamespace(concept_selection=selection))
    return SimpleNamespace(
        settings=SimpleNamespace(generation_pipeline=stage if pipeline else None)
    )


def route_profile(selection: Any) -> pf.RouteAProfile:
    profile = pf.route_a_profile(resolved_with(selection))
    assert profile is not None
    return profile


ROUTE_A = route_profile(SELECTION)
PROFILE_ON = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM, ROUTE_A)
PROFILE_OFF = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM)

POOL: dict[str, tuple[str, ...]] = {"concept-1": (ASSET_A,), "concept-2": (ASSET_B,)}


def candidate_rows(
    pool: dict[str, tuple[str, ...]], carrier: str | None = None
) -> list[dict[str, Any]]:
    return [
        {
            "wire_id": f"w{index}",
            "concept_id": concept,
            "name": concept.title(),
            "score": 0.5,
            "asset_ids": sorted(assets) if concept == carrier else [],
        }
        for index, (concept, assets) in enumerate(pool.items(), start=1)
    ]


def picked_row() -> KeywordSelectionRecord:
    return KeywordSelectionRecord(
        "k1",
        "R1",
        "a paper lantern",
        outcome=PICKED,
        pool_sha256=POOL_SHA,
        candidates=candidate_rows(POOL, "concept-1"),
        relations={"concept-1": "same", "concept-2": "unrelated"},
        reading="the first concept is the lantern",
        pick="concept-1",
        reply_sha256=REPLY_SHA,
        calls=1,
        context=SENT_NOTHING,
        bound_records=["record-1"],
        reference_outcomes={ASSET_A: "sent"},
        bound_assets=[ASSET_A],
    )


def none_row() -> KeywordSelectionRecord:
    return KeywordSelectionRecord(
        "k2",
        "R2",
        "a stone bridge",
        outcome=PICKED_NONE,
        pool_sha256=POOL_SHA,
        candidates=candidate_rows(POOL),
        relations={"concept-1": "unrelated", "concept-2": "unrelated"},
        reading="neither concept is the bridge",
        reply_sha256=REPLY_SHA,
        calls=1,
        context=SENT_NOTHING,
    )


def empty_row() -> KeywordSelectionRecord:
    return KeywordSelectionRecord(
        "k3", "R3", "a rare thing", outcome=POOL_EMPTY, pool_sha256=POOL_SHA
    )


def real_record(
    rows: list[KeywordSelectionRecord] | None = None, **changes: Any
) -> ConceptSelectionJobRecord:
    values: dict[str, Any] = {
        "label": SELECTION.label,
        "provider_id": SELECTION.provider_id,
        "model_id": SELECTION.model_id,
        "arm_id": ARM.arm_id,
        "window_decision": ARM.authorizing_decision,
        "arm_role": SELECTION.arm_role,
        "prompt_id": SELECTION.prompt_id,
        "prompt_sha256": SELECTION.prompt_sha256,
        "pick_relations": tuple(SELECTION.pick_relations),
        "max_calls_per_job": SELECTION.max_calls_per_job,
        "order_policy": SELECTION.order_policy,
        "context_mode": SELECTION.context_mode,
        "context_max_characters": SELECTION.context_max_characters,
        "missing_context": SELECTION.missing_context,
        "pool_concurrency": SELECTION.pool_concurrency,
        "reply_excerpt_bytes": SELECTION.reply_excerpt_bytes,
        "calls_dispatched": 2,
        "calls_ok": 2,
        "ledger_calls": 2,
        "keywords": [picked_row(), none_row(), empty_row()] if rows is None else rows,
    }
    return ConceptSelectionJobRecord(**(values | changes))


def good_block() -> dict[str, Any]:
    return real_record().as_record()


def recounted(index: int, **fields: Any) -> Any:
    """An edit of one row that keeps the job's call counts equal to its rows (and the ledger)."""

    def edit(block: dict[str, Any]) -> None:
        block["keywords"][index].update(fields)
        total = sum(row["calls"] for row in block["keywords"])
        block.update(calls_dispatched=total, calls_ok=total, ledger_calls=total)

    return edit


def mutated(edit: Any) -> dict[str, Any]:
    block = copy.deepcopy(good_block())
    edit(block)
    return block


def verdict_for(
    tmp_path: Path,
    block: Any,
    *,
    profile: pf.ProfileView = PROFILE_ON,
    cfg: pf.PreflightConfig | None = None,
    job: dict[str, Any] | None = None,
) -> dict[str, Any]:
    job = good_job() if job is None else job
    if block is not ABSENT:
        job["record"]["concept_selection"] = block
    return run(make_tree(tmp_path, job, good_terminal(job)), profile=profile, cfg=cfg)


def route_codes(verdict: dict[str, Any]) -> list[str]:
    return [code for check, code in codes(verdict) if check == "route_a"]


def direct(
    block: Any,
    *,
    profile: pf.ProfileView = PROFILE_ON,
    cfg: pf.PreflightConfig | None = None,
    sent: tuple[str, ...] = (ASSET_A,),
    kind: str = pf.KIND_GENERATION,
) -> str:
    """The check's own answer: a code, ``pass`` or ``not_applicable``."""

    record: dict[str, Any] = {"retrieval": {"reference_trim": {"sent": list(sent)}}}
    if block is not ABSENT:
        record["concept_selection"] = block
    try:
        pf.check_route_a({"record": record}, kind, profile, cfg or config())
    except pf._CheckError as failure:
        return failure.code
    except pf._NotApplicableError:
        return "not_applicable"
    return "pass"


def test_the_real_good_block_parses_and_the_whole_run_passes(tmp_path: Path) -> None:
    block = good_block()
    parsed = parse_record(block)
    assert isinstance(parsed, ConceptSelectionRecord)
    assert assets_outside_pick(parsed) == {}
    verdict = verdict_for(tmp_path, block)
    assert verdict["verdict"] == "PASS", verdict["failures"]
    detail = verdict["checks"]["route_a"]["detail"]
    assert verdict["checks"]["route_a"]["status"] == "pass"
    assert detail["window_decision"] == "439"
    assert [item["outcome"] for item in detail["keywords"]] == [PICKED, PICKED_NONE, POOL_EMPTY]
    assert detail["keywords"][0]["bound_assets"] == [ASSET_A]


@pytest.mark.parametrize(
    ("name", "edit", "block_absent", "code"),
    [
        (
            "pick_not_in_pool",
            lambda block: block["keywords"][0].update(pick="concept-9"),
            False,
            "pick_outside_pool",
        ),
        (
            "wrong_arm_id",
            lambda block: block.update(arm_id="other-arm"),
            False,
            "window_mismatch",
        ),
        ("block_missing", None, True, "route_a_block_missing"),
        (
            "undercounted_calls",
            lambda block: block.update(calls_dispatched=1, calls_ok=1),
            False,
            "calls_undercounted",
        ),
        (
            "asset_outside_the_pick",
            lambda block: block["keywords"][0].update(bound_assets=[ASSET_A, ASSET_B]),
            False,
            "asset_outside_pick",
        ),
        (
            "unknown_outcome",
            lambda block: block["keywords"][1].update(outcome="surprise"),
            False,
            "outcome_unknown",
        ),
    ],
)
def test_each_corrupted_variant_fails_with_its_own_code(
    tmp_path: Path, name: str, edit: Any, block_absent: bool, code: str
) -> None:
    block = ABSENT if block_absent else mutated(edit)
    verdict = verdict_for(tmp_path, block)
    assert verdict["verdict"] == "FAIL", name
    assert codes(verdict) == [("route_a", code)], name


def test_a_wrong_window_decision_and_a_profile_window_that_differs_both_fail() -> None:
    assert direct(mutated(lambda block: block.update(window_decision="999"))) == "window_mismatch"
    other = pf.ArmView(ARM.arm_id, "440", ARM.jobs)
    profile = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", other, ROUTE_A)
    assert direct(good_block(), profile=profile) == "window_mismatch"
    no_arm = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", None, ROUTE_A)
    assert direct(good_block(), profile=no_arm) == "window_mismatch"
    # The stage's own window_key must name the arm's window even when the block matches the arm.
    other_key = dataclasses.replace(ROUTE_A, window_key="440")
    keyed = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM, other_key)
    assert direct(good_block(), profile=keyed) == "window_mismatch"


LOCAL_SELECTION = selection_settings(
    provider_id="local",
    arm_role=None,
    window_key=None,
    vlm_stage="planner",
    label="experimental_local_route_a",
)
LOCAL_ROUTE = route_profile(LOCAL_SELECTION)
LOCAL_PROFILE = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", None, LOCAL_ROUTE)


def local_block(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "provider_id": "local",
        "arm_id": None,
        "window_decision": None,
        "arm_role": None,
        "vlm_stage": "planner",
        "label": LOCAL_SELECTION.label,
    }
    return real_record(**(values | changes)).as_record()


def test_a_local_vlm_role_block_passes_without_an_arm_or_a_window() -> None:
    block = local_block()
    assert block["route"] == "local"
    assert block["evidence_class"] == "experimental_local_route_a"
    assert LOCAL_ROUTE.vlm_stage == "planner"
    assert direct(block, profile=LOCAL_PROFILE) == "pass"


def test_a_local_block_naming_a_window_or_the_wrong_role_fails() -> None:
    # An arm value on a vlm-role record is a record of another provider: the schema refuses it.
    named = local_block()
    named["window_decision"] = "451"
    assert direct(named, profile=LOCAL_PROFILE) == "route_a_record_invalid"
    # The provider is a closed vocabulary in the record: an unknown one never parses.
    unknown = good_block()
    unknown["provider_id"] = "other-provider"
    assert direct(unknown) == "route_a_record_invalid"
    # A local profile that still carries a window key is refused by the check itself.
    keyed = dataclasses.replace(LOCAL_ROUTE, window_key="451")
    keyed_profile = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", None, keyed)
    assert direct(local_block(), profile=keyed_profile) == "window_mismatch"
    # The VLM role the calls ran through must equal the profile's.
    assert direct(local_block(vlm_stage="concept_cards"), profile=LOCAL_PROFILE) == (
        "route_a_profile_mismatch"
    )
    # A Claude block is never a local profile's block.
    assert direct(good_block(), profile=LOCAL_PROFILE) == "route_a_profile_mismatch"


@pytest.mark.parametrize("outcome", [item for item in OUTCOMES if item not in ACCEPTED])
def test_every_outcome_outside_the_policy_fails_the_run(outcome: str) -> None:
    def edit(block: dict[str, Any]) -> None:
        block["keywords"][1]["outcome"] = outcome
        if outcome == REPLY_INVALID:
            # A version-2 reply_invalid row always names its cause.
            block["keywords"][1]["reply_failure"] = {"code": "truncated"}

    assert direct(mutated(edit)) == "route_a_keyword_failed"


@pytest.mark.parametrize("outcome", ACCEPTED)
def test_every_outcome_of_the_policy_passes_when_its_row_is_consistent(outcome: str) -> None:
    ambiguous = none_row()
    ambiguous.outcome = PICK_AMBIGUOUS
    ambiguous.relations = {"concept-1": "same", "concept-2": "same"}
    rows = {
        PICKED: picked_row(),
        PICKED_NONE: none_row(),
        PICK_AMBIGUOUS: ambiguous,
        POOL_EMPTY: empty_row(),
    }
    calls = rows[outcome].calls
    record = real_record(
        [rows[outcome]], calls_dispatched=calls, calls_ok=calls, ledger_calls=calls
    )
    assert direct(record.as_record()) == "pass"


def test_the_accepted_outcomes_are_a_profile_value_and_a_policy_override_changes_the_verdict() -> (
    None
):
    block = real_record(
        [picked_row(), KeywordSelectionRecord("k2", "R2", "x", outcome=JOB_CAP)],
        calls_dispatched=1,
        calls_ok=1,
        ledger_calls=1,
    ).as_record()
    assert direct(block) == "route_a_keyword_failed"
    widened = config(route_a_accepted_outcomes=[*ACCEPTED, JOB_CAP])
    assert direct(block, cfg=widened) == "pass"
    narrowed = config(route_a_accepted_outcomes=[PICKED])
    assert direct(good_block(), cfg=narrowed) == "route_a_keyword_failed"


def test_a_dispatched_call_without_a_ledger_row_is_legitimate() -> None:
    # A duplicate call id the ledger refused, or a deadline that passed before the reservation,
    # leaves a dispatched call with no ledger row: the ledger may count fewer, never more.
    refused = KeywordSelectionRecord(
        "k2",
        "R2",
        "x",
        outcome=LEDGER_REFUSED,
        candidates=candidate_rows(POOL),
        calls=1,
        context=SENT_NOTHING,
    )
    block = real_record(
        [picked_row(), refused], calls_dispatched=2, calls_ok=1, ledger_calls=1
    ).as_record()
    cfg = config(route_a_accepted_outcomes=[*ACCEPTED, LEDGER_REFUSED])
    assert direct(block, cfg=cfg) == "pass"
    block["keywords"][1]["outcome"] = REPLY_INVALID
    block["keywords"][1]["reply_failure"] = {"code": "truncated"}
    cfg = config(route_a_accepted_outcomes=[*ACCEPTED, REPLY_INVALID])
    assert direct(block, cfg=cfg) == "pass"
    block["ledger_calls"] = 3  # the ledger counts a call the block never claimed
    assert direct(block, cfg=cfg) == "calls_undercounted"


@pytest.mark.parametrize(
    ("edit", "code"),
    [
        (lambda block: block.update(ledger_calls=None), "ledger_unreadable"),
        (
            lambda block: block.update(calls_dispatched=4, calls_ok=2, ledger_calls=4),
            "calls_over_cap",
        ),
        (lambda block: block.update(ledger_calls=3), "calls_undercounted"),
        (lambda block: block.update(ledger_calls=2), "pass"),
        # calls_ok (parsed replies) sits between the called rows and the ledger's count.
        (lambda block: block.update(ledger_calls=1), "field_inconsistent"),
        (lambda block: block.update(calls_ok=1), "field_inconsistent"),
        (lambda block: block.update(calls_ok=0), "field_inconsistent"),
        (lambda block: block.update(calls_dispatched=3, calls_ok=3, ledger_calls=3), "pass"),
        (lambda block: block.update(calls_dispatched=3, ledger_calls=3), "pass"),
        (lambda block: block.update(calls_dispatched=3, ledger_calls=2), "pass"),
        (
            lambda block: block.update(calls_dispatched=1, calls_ok=1, ledger_calls=1),
            "calls_undercounted",
        ),
    ],
)
def test_the_call_count_is_proven_against_the_rows_the_cap_and_the_ledger(
    edit: Any, code: str
) -> None:
    assert direct(mutated(edit)) == code


@pytest.mark.parametrize(
    "field",
    [
        "label",
        "model_id",
        "arm_role",
        "prompt_id",
        "prompt_sha256",
        "pick_relations",
        "max_calls_per_job",
    ],
)
def test_the_block_must_equal_the_profile_it_ran_under(field: str) -> None:
    other: dict[str, Any] = {
        "label": "another_label",
        "model_id": "claude-other-9",
        "arm_role": "other_role",
        "prompt_id": "other_prompt",
        "prompt_sha256": "0" * 64,
        "pick_relations": ["same", "similar"],
        "max_calls_per_job": 9,
    }
    block = mutated(lambda item: item.update({field: other[field]}))
    assert direct(block) == "route_a_profile_mismatch"


@pytest.mark.parametrize(
    ("edit", "code"),
    [
        (
            lambda block: block["keywords"][0]["relations"].update({"concept-9": "same"}),
            "pick_relation_mismatch",
        ),
        (
            lambda block: block["keywords"][0]["relations"].update({"concept-2": "same"}),
            "pick_relation_mismatch",
        ),
        (
            lambda block: block["keywords"][1]["relations"].update({"concept-2": "same"}),
            "pick_relation_mismatch",
        ),
        (
            lambda block: block["keywords"][0]["relations"].update({"concept-1": "unrelated"}),
            "pick_relation_mismatch",
        ),
        (lambda block: block["keywords"][1].update(reply_sha256=None), "field_inconsistent"),
        (recounted(1, calls=0, reply_sha256=None), "field_inconsistent"),
        (recounted(2, calls=1), "field_inconsistent"),
        (lambda block: block["keywords"][0].update(pool_sha256=None), "field_inconsistent"),
        (lambda block: block["keywords"][1].update(pick="concept-1"), "field_inconsistent"),
    ],
)
def test_a_row_must_agree_with_its_own_relations_pick_and_calls(edit: Any, code: str) -> None:
    assert direct(mutated(edit)) == code


def test_a_pick_relation_decides_the_outcome_whatever_the_other_labels_are() -> None:
    profile = pf.ProfileView(
        PROFILE_SHA,
        "local",
        "qwen35-2b",
        ARM,
        pf.route_a_profile(resolved_with(selection_settings(pick_relations=["same", "narrower"]))),
    )
    row = picked_row()
    row.relations = {"concept-1": "same", "concept-2": "narrower"}
    record = real_record([row], calls_dispatched=1, calls_ok=1, ledger_calls=1)
    record.pick_relations = ("same", "narrower")
    assert direct(record.as_record(), profile=profile) == "pick_relation_mismatch"


@pytest.mark.parametrize("field", ["parser_version", "pool_contract"])
def test_the_block_must_come_from_this_builds_parser_and_pool_contract(field: str) -> None:
    assert good_block()[field] in (PARSER_VERSION, CONCEPT_POOL_CONTRACT_VERSION)
    block = mutated(lambda item: item.update({field: "older-build-0"}))
    assert direct(block) == "route_a_profile_mismatch"


def with_relations(index: int, relations: dict[str, str], outcome: str | None = None) -> Any:
    def edit(block: dict[str, Any]) -> None:
        row = block["keywords"][index]
        row["relations"] = relations
        if outcome is not None:
            row["outcome"] = outcome

    return edit


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (with_relations(1, {}), "relations_incomplete"),
        (with_relations(1, {}, PICK_AMBIGUOUS), "relations_incomplete"),
        (with_relations(0, {}), "relations_incomplete"),
        (with_relations(0, {"concept-1": "same"}), "relations_incomplete"),
        (with_relations(1, {"concept-1": "unrelated"}), "relations_incomplete"),
        (
            with_relations(0, {"concept-1": "banana", "concept-2": "unrelated"}),
            "relation_label_unknown",
        ),
        (
            with_relations(1, {"concept-1": "different", "concept-2": "unrelated"}),
            "relation_label_unknown",
        ),
        (with_relations(0, {"concept-9": "same"}), "relation_outside_pool"),
        # An "ambiguous" row with one pick-set label is a picked row; a picked row with two is not.
        (with_relations(1, {"concept-1": "same", "concept-2": "unrelated"}, PICK_AMBIGUOUS), None),
        (
            with_relations(1, {"concept-1": "unrelated", "concept-2": "unrelated"}, PICK_AMBIGUOUS),
            None,
        ),
    ],
)
def test_a_called_row_must_prove_its_outcome_with_a_complete_set_of_known_relations(
    edit: Any, reason: str | None
) -> None:
    block = mutated(edit)
    with pytest.raises(pf._CheckError) as caught:
        pf.check_route_a(
            {"record": {"concept_selection": block}}, pf.KIND_GENERATION, PROFILE_ON, config()
        )
    assert caught.value.code == "pick_relation_mismatch"
    if reason is not None:
        assert caught.value.detail["reason"] == reason


def test_a_picks_prompt_records_no_relations_and_a_relations_prompt_always_does() -> None:
    picks = dataclasses.replace(ROUTE_A, pick_relations=())
    profile = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM, picks)

    def as_picks(block: dict[str, Any], *, relations: bool) -> dict[str, Any]:
        block["pick_relations"] = []
        for row in block["keywords"]:
            row["relations"] = {} if not relations else row["relations"]
        return block

    assert direct(as_picks(good_block(), relations=False), profile=profile) == "pass"
    assert (
        direct(as_picks(good_block(), relations=True), profile=profile) == "pick_relation_mismatch"
    )
    assert direct(as_picks(good_block(), relations=False)) == "route_a_profile_mismatch"


def test_a_reply_digest_must_be_a_sha256_not_just_present() -> None:
    for digest in ("x", "E" * 64, "e" * 63):
        block = mutated(lambda item, d=digest: item["keywords"][0].update(reply_sha256=d))
        assert direct(block) == "field_inconsistent"


def test_a_repeated_keyword_row_is_inconsistent() -> None:
    twice = real_record(
        [picked_row(), picked_row()], calls_dispatched=2, calls_ok=2, ledger_calls=2
    )
    assert direct(twice.as_record()) == "field_inconsistent"


@pytest.mark.parametrize(
    "edit",
    [
        lambda block: block.update(keywords=None),
        lambda block: block.update(keywords=5),
        lambda block: block.update(keywords={"a": 1}),
        lambda block: block["keywords"][0]["candidates"][1].update(concept_id=["x"]),
        lambda block: block["keywords"][0].update(candidates=7),
        lambda block: block["keywords"][0].update(pick=["concept-1"]),
        lambda block: block["keywords"][0].update(outcome=["picked"]),
    ],
)
def test_malformed_raw_rows_are_a_finding_not_a_crash(edit: Any) -> None:
    assert direct(mutated(edit)) == "route_a_record_invalid"


def test_a_sent_list_with_a_non_string_is_a_finding_not_a_crash() -> None:
    record = {
        "concept_selection": good_block(),
        "retrieval": {"reference_trim": {"sent": [ASSET_A, [1]]}},
    }
    with pytest.raises(pf._CheckError) as caught:
        pf.check_route_a({"record": record}, pf.KIND_GENERATION, PROFILE_ON, config())
    assert caught.value.code == "field_invalid"


@pytest.mark.parametrize("raised", [TypeError("boom"), ValueError("boom")])
def test_an_unanticipated_shape_in_any_check_is_a_structured_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raised: Exception
) -> None:
    def explode(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise raised

    monkeypatch.setattr(pf, "check_route_a", explode)
    verdict = verdict_for(tmp_path, good_block())
    assert verdict["verdict"] == "FAIL"
    assert codes(verdict) == [("route_a", "record_unreadable")]
    assert verdict["checks"]["route_a"]["detail"] == {"error": type(raised).__name__}
    assert verdict["checks"]["references"]["status"] == "pass"


def test_a_tool_error_still_ends_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def unusable(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ToolError("gate cannot run")

    monkeypatch.setattr(pf, "check_route_a", unusable)
    with pytest.raises(ToolError):
        verdict_for(tmp_path, good_block())


def test_a_missing_identity_file_is_named_by_its_own_name(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    env_file = tmp_path / "arms" / "haiku-gen" / "environment.json"
    env_file.unlink()
    verdict = run(job_dir)
    assert verdict["checks"]["verifier"]["detail"]["missing"] == "environment.json"
    (tmp_path / "arms" / "haiku-gen" / "vlm-arm.json").unlink()
    verdict = run(job_dir)
    assert verdict["checks"]["verifier"]["detail"]["missing"] == "vlm-arm.json"


def test_a_pass_that_bound_too_few_keywords_is_vacuous_and_the_floor_is_a_profile_value(
    tmp_path: Path,
) -> None:
    empty_only = real_record(
        [empty_row()], calls_dispatched=0, calls_ok=0, ledger_calls=0
    ).as_record()
    assert direct(empty_only) == "pass"  # the shipped floor of the tests is 0
    floor = config(route_a_min_bound_keywords=1)
    assert direct(empty_only, cfg=floor) == "route_a_vacuous"
    assert direct(good_block(), cfg=floor) == "pass"
    assert direct(good_block(), cfg=config(route_a_min_bound_keywords=2)) == "route_a_vacuous"
    unbound = mutated(
        lambda block: block["keywords"][0].update(bound_assets=[], detail="no_reference_bound")
    )
    assert direct(unbound, cfg=floor) == "route_a_vacuous"
    verdict = verdict_for(tmp_path, unbound, cfg=floor)
    assert codes(verdict) == [("route_a", "route_a_vacuous")]
    rows = verdict["failures"][0]["detail"]["keywords"]
    assert rows[0]["detail"] == "no_reference_bound"


def test_the_bound_floor_config_is_required_and_validated() -> None:
    import yaml

    base = yaml.safe_load(CONFIG_TEXT)
    del base["route_a_min_bound_keywords"]
    with pytest.raises(ValidationError):
        pf.PreflightConfig.model_validate(base)
    for bad in (-1, 1.5, "1", True, None):
        with pytest.raises(ValidationError):
            pf.PreflightConfig.model_validate({**base, "route_a_min_bound_keywords": bad})
    ok = pf.PreflightConfig.model_validate({**base, "route_a_min_bound_keywords": 3})
    assert ok.route_a_min_bound_keywords == 3


def test_a_bound_asset_must_be_in_the_pick_and_in_the_sent_bundle() -> None:
    assert direct(good_block(), sent=(ASSET_B,)) == "bound_asset_not_sent"
    assert direct(good_block(), sent=()) == "bound_asset_not_sent"
    assert direct(good_block(), sent=(ASSET_A, ASSET_B)) == "pass"
    outside = mutated(lambda block: block["keywords"][0].update(bound_assets=[ASSET_B]))
    assert direct(outside, sent=(ASSET_A, ASSET_B)) == "asset_outside_pick"


def test_a_stage_that_failed_or_a_refused_block_never_passes() -> None:
    failed = {
        "label": SELECTION.label,
        "evidence_class": EVIDENCE_CLASS,
        "qwen_2b_evidence": False,
        "arm_role": SELECTION.arm_role,
        "window_decision": ARM.authorizing_decision,
        "stage_outcome": "stage_timeout",
    }
    assert isinstance(parse_record(failed), StageFailureRecord)
    assert direct(failed) == "route_a_stage_failed"
    assert direct(mutated(lambda block: block.update(stage_outcome="stage_error"))) == (
        "route_a_stage_failed"
    )
    assert direct(mutated(lambda block: block.update(refusal="window_exhausted"))) == (
        "route_a_refused"
    )


@pytest.mark.parametrize(
    "edit",
    [
        lambda block: block.update(extra=1),
        lambda block: block.update(calls_dispatched="2"),
        lambda block: block.update(evidence_class="other"),
        lambda block: block.update(qwen_2b_evidence=True),
        lambda block: block["keywords"][0]["candidates"][1].update(asset_ids=[ASSET_B]),
        lambda block: block["keywords"][0].update(bound_assets=[ASSET_B, ASSET_A]),
        lambda block: block.update(calls_ok=3),
        lambda block: block.pop("keywords"),
    ],
)
def test_a_block_the_schema_refuses_is_named_without_echoing_its_content(edit: Any) -> None:
    verdict = direct(mutated(edit))
    assert verdict == "route_a_record_invalid"


def test_the_invalid_record_finding_lists_locations_and_codes_only() -> None:
    block = mutated(lambda item: item["keywords"][0].update(query=["secret-text"]))
    with pytest.raises(pf._CheckError) as caught:
        pf.check_route_a(
            {"record": {"concept_selection": block}}, pf.KIND_GENERATION, PROFILE_ON, config()
        )
    assert caught.value.code == "route_a_record_invalid"
    assert "secret-text" not in repr(caught.value.detail)
    assert all(set(item) == {"at", "type"} for item in caught.value.detail["problems"])


@pytest.mark.parametrize("block", [[], "text", 3, None])
def test_a_block_that_is_not_a_mapping_is_invalid(block: Any) -> None:
    assert direct(block) == "route_a_record_invalid"


def test_route_a_off_means_the_block_is_absent_and_the_check_does_not_apply(
    tmp_path: Path,
) -> None:
    verdict = verdict_for(tmp_path / "a", ABSENT, profile=PROFILE_OFF)
    assert verdict["verdict"] == "PASS"
    assert verdict["checks"]["route_a"] == {
        "status": "not_applicable",
        "detail": {"reason": "profile_off"},
    }
    assert direct(good_block(), profile=PROFILE_OFF) == "route_a_unexpected"
    assert direct(ABSENT, profile=PROFILE_OFF) == "not_applicable"


def test_a_route_a_edit_job_is_not_applicable_and_a_block_on_it_is_unexpected() -> None:
    assert direct(ABSENT, kind=pf.KIND_EDIT) == "not_applicable"
    assert direct(good_block(), kind=pf.KIND_EDIT) == "route_a_unexpected"


def test_route_a_profile_is_read_from_the_real_settings_and_none_when_off() -> None:
    assert (
        pf.RouteAProfile(
            label=SELECTION.label,
            provider_id=SELECTION.provider_id,
            model_id=SELECTION.model_id,
            arm_role=SELECTION.arm_role,
            window_key=SELECTION.window_key,
            prompt_id=SELECTION.prompt_id,
            prompt_sha256=SELECTION.prompt_sha256,
            pick_relations=tuple(SELECTION.pick_relations),
            max_calls_per_job=SELECTION.max_calls_per_job,
            order_policy=SELECTION.order_policy,
            context_mode=SELECTION.context_mode,
            context_max_characters=SELECTION.context_max_characters,
            missing_context=SELECTION.missing_context,
            pool_concurrency=SELECTION.pool_concurrency,
            reply_excerpt_bytes=SELECTION.reply_excerpt_bytes,
        )
        == ROUTE_A
    )
    assert pf.route_a_profile(resolved_with(None)) is None
    assert pf.route_a_profile(resolved_with(SELECTION, pipeline=False)) is None
    assert pf.route_a_profile(resolved_with(selection_settings(max_calls_per_job=5))) != ROUTE_A


def test_the_accepted_outcomes_config_is_required_and_validated() -> None:
    import yaml

    base = yaml.safe_load(CONFIG_TEXT)
    del base["route_a_accepted_outcomes"]
    with pytest.raises(ValidationError):
        pf.PreflightConfig.model_validate(base)
    for bad in (["picked", "picked"], ["picked", "not_an_outcome"], "picked", [3]):
        with pytest.raises(ValidationError):
            pf.PreflightConfig.model_validate({**base, "route_a_accepted_outcomes": bad})
    ok = pf.PreflightConfig.model_validate({**base, "route_a_accepted_outcomes": []})
    assert ok.route_a_accepted_outcomes == ()


def test_the_repo_example_config_carries_the_q3_policy() -> None:
    root = Path(__file__).resolve().parents[2]
    loaded = pf.load_config(root / "configs/evaluation/r3-preflight.example.yaml")
    assert set(loaded.route_a_accepted_outcomes) == set(ACCEPTED)
    assert loaded.route_a_min_bound_keywords == 1


CASE_OUTCOMES = (
    PICKED,
    PICKED_NONE,
    PICK_AMBIGUOUS,
    POOL_EMPTY,
    JOB_CAP,
    REPLY_INVALID,
    LEDGER_REFUSED,
)
CONFIGS = {
    "default": ACCEPTED,
    "picked_only": (PICKED,),
    "widened": (*ACCEPTED, JOB_CAP, LEDGER_REFUSED),
}
SENT_CASES = ((ASSET_A,), (ASSET_A, ASSET_B), ())


GOOD_CASE: dict[str, Any] = {
    "outcome": PICKED,
    "pick": "concept-1",
    "carrier": "concept-1",
    "rel1": "same",
    "rel2": "unrelated",
    "calls": 1,
    "reply": REPLY_SHA,
    "bound": [ASSET_A],
    "dispatched": 2,
    "ledger": 2,
    "ok": 2,
    "arm_id": ARM.arm_id,
    "refusal": None,
    "config": "default",
    "sent": (ASSET_A,),
    "parser": PARSER_VERSION,
    "contract": CONCEPT_POOL_CONTRACT_VERSION,
    "min_bound": 0,
    "kind": "relations",
}
# Edge values per knob, valid and not; `None` as a relation means the concept is not listed.
VALUES: dict[str, list[Any]] = {
    "outcome": list(CASE_OUTCOMES),
    "pick": ["concept-1", "concept-2", None, "concept-9"],
    "carrier": ["concept-1", "concept-2", None],
    "rel1": ["same", "unrelated", "banana", None],
    "rel2": ["same", "unrelated", "banana", None],
    "calls": [0, 1, 2],
    "reply": [REPLY_SHA, "x", None],
    "bound": [[], [ASSET_A], [ASSET_B], [ASSET_A, ASSET_B]],
    "dispatched": [0, 1, 2, 3, 4],
    "ledger": [None, 0, 1, 2, 3, 4],
    "ok": [0, 1, 2, 3],
    "arm_id": [ARM.arm_id, "other-arm"],
    "refusal": [None, JOB_CAP],
    "config": sorted(CONFIGS),
    "sent": list(SENT_CASES),
    "parser": [PARSER_VERSION, "relations_v0"],
    "contract": [CONCEPT_POOL_CONTRACT_VERSION, "concept-pool-v0"],
    "min_bound": [0, 1],
    "kind": ["relations", "picks"],
}


@st.composite
def cases(draw: st.DrawFn) -> dict[str, Any]:
    """Mostly a good block with up to four knobs moved (so passes are reached), else all random."""

    if draw(st.booleans()):
        return {key: draw(st.sampled_from(values)) for key, values in VALUES.items()}
    moved = draw(st.lists(st.sampled_from(sorted(VALUES)), max_size=4))
    return GOOD_CASE | {key: draw(st.sampled_from(VALUES[key])) for key in moved}


def case_profile(case: dict[str, Any]) -> pf.ProfileView:
    if case["kind"] == "relations":
        return PROFILE_ON
    picks = dataclasses.replace(ROUTE_A, pick_relations=())
    return pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM, picks)


def case_relations(case: dict[str, Any]) -> dict[str, str]:
    listed = (("concept-1", case["rel1"]), ("concept-2", case["rel2"]))
    return {concept: label for concept, label in listed if label is not None}


def case_block(case: dict[str, Any]) -> dict[str, Any]:
    block = good_block()
    first = block["keywords"][0]
    first.update(
        outcome=case["outcome"],
        pick=case["pick"],
        calls=case["calls"],
        reply_sha256=case["reply"],
        bound_assets=list(case["bound"]),
        relations=case_relations(case),
        candidates=candidate_rows(POOL, case["carrier"]),
    )
    block.update(
        calls_dispatched=case["dispatched"],
        calls_ok=case["ok"],
        ledger_calls=case["ledger"],
        arm_id=case["arm_id"],
        parser_version=case["parser"],
        pool_contract=case["contract"],
    )
    if case["kind"] == "picks":
        block["pick_relations"] = []
        block["keywords"][1]["relations"] = {}
    if case["refusal"] is not None:
        block["refusal"] = case["refusal"]
    return block


def oracle(case: dict[str, Any]) -> bool:
    """Independent statement of when the check must pass for `case_block`."""

    outcome, pick, carrier = case["outcome"], case["pick"], case["carrier"]
    bound = set(case["bound"])
    if case["refusal"] is not None or case["arm_id"] != ARM.arm_id:
        return False
    accepted = CONFIGS[case["config"]]
    # Rows 2 and 3 are fixed at picked_none and pool_empty, so a policy without them fails too.
    if not {outcome, PICKED_NONE, POOL_EMPTY} <= set(accepted):
        return False
    if pick is not None and pick not in POOL:
        return False
    if outcome == PICKED:
        if pick is None or carrier != pick:
            return False
        if not bound <= set(POOL[pick]):
            return False
    elif carrier is not None or bound:
        return False
    if (pick is not None) != (outcome == PICKED):
        return False
    called = outcome in (PICKED, PICKED_NONE, PICK_AMBIGUOUS)
    if called and (case["calls"] < 1 or case["reply"] != REPLY_SHA):
        return False
    if outcome == POOL_EMPTY and case["calls"] != 0:
        return False
    if case["parser"] != PARSER_VERSION or case["contract"] != CONCEPT_POOL_CONTRACT_VERSION:
        return False
    labels = {"concept-1": case["rel1"], "concept-2": case["rel2"]}
    listed = {name: label for name, label in labels.items() if label is not None}
    if case["kind"] == "picks":
        if listed:  # a picks prompt records no relations
            return False
    else:
        if any(label not in ("same", "unrelated") for label in listed.values()):
            return False
        if called:
            if set(listed) != set(POOL):
                return False
            same = [name for name, label in listed.items() if label == "same"]
            if outcome == PICKED and same != [pick]:
                return False
            if outcome == PICKED_NONE and same:
                return False
            if outcome == PICK_AMBIGUOUS and len(same) < 2:
                return False
    rows = case["calls"] + 1  # row 2 holds one call, row 3 none
    ledger, dispatched, ok = case["ledger"], case["dispatched"], case["ok"]
    if dispatched > SELECTION.max_calls_per_job or ledger is None:
        return False
    if dispatched < max(rows, ledger):  # only an undercount is a defect
        return False
    replies = 1 + int(called)  # row 2 is a parsed reply
    if not replies <= ok <= min(ledger, dispatched):
        return False
    if int(bool(bound)) < case["min_bound"]:  # row 1 is the only row that can bind
        return False
    return bound <= set(case["sent"])


@given(case=cases())
@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_route_a_passes_exactly_when_an_independent_oracle_proves_the_block(
    case: dict[str, Any],
) -> None:
    block = case_block(case)
    # The first row's outcome is rewritten, so a schema-invalid combination is a legal input too.
    cfg = config(
        route_a_accepted_outcomes=list(CONFIGS[case["config"]]),
        route_a_min_bound_keywords=case["min_bound"],
    )
    answer = direct(block, cfg=cfg, sent=case["sent"], profile=case_profile(case))
    assert (answer == "pass") == oracle(case), (case, answer)


def test_the_oracle_knows_a_passing_and_a_failing_case() -> None:
    assert oracle(GOOD_CASE) and direct(case_block(GOOD_CASE)) == "pass"
    for key, value in (
        ("ledger", 3),
        ("dispatched", 1),
        ("bound", [ASSET_B]),
        ("sent", ()),
        ("rel2", "same"),
        ("rel2", None),
        ("rel1", "banana"),
        ("ok", 0),
        ("ok", 3),
        ("parser", "relations_v0"),
        ("contract", "concept-pool-v0"),
        ("reply", "x"),
        ("kind", "picks"),
    ):
        broken = GOOD_CASE | {key: value}
        cfg = config()
        answer = direct(
            case_block(broken), cfg=cfg, sent=broken["sent"], profile=case_profile(broken)
        )
        assert not oracle(broken) and answer != "pass", (key, value, answer)
    picks = GOOD_CASE | {"kind": "picks", "rel1": None, "rel2": None}
    answer = direct(case_block(picks), profile=case_profile(picks))
    assert oracle(picks) and answer == "pass"
