"""Regressions for v16 edit planner selector binding, role-conflict fallback, and repair guards."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    SELECTOR_REPAIR_SKIPPED,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    _scope_free_contextual_declarations,
    analyse_planner_reply,
    decode_planner_reply,
    negative_scope_baseline,
    repair_changes_selectors,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlanningInvocation,
    _feedback_text,
    _review_ledger,
)
from tests.unit.test_requirement_planner import ScriptedProvider, make_requirement_planner_service


def _env(raw: str, prompt_id: str = "orig") -> Any:
    return build_prompt_envelope(
        prompt_id=prompt_id,
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _attr_prompt_and_reply() -> tuple[str, dict[str, Any]]:
    prompt = "Change her jacket from blue to dark green."
    reply = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["en"],
        "requirements": [
            {
                "segment": 0,
                "excerpt": "jacket",
                "kind": "entity",
                "change_kind": "attribute",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Change her ",
                "right_context": " from blue to dark green.",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "dark green",
                "kind": "attribute",
                "change_kind": "attribute",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "to ",
                "right_context": ".",
                "role": "final",
            },
            {
                "segment": 0,
                "excerpt": "Change",
                "kind": "event",
                "change_kind": "attribute",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " her jacket from blue to dark green.",
                "role": "command",
                "covered_by": [0, 1],
            },
        ],
        "non_visual": [
            {
                "segment": 0,
                "excerpt": "her",
                "left_context": "Change ",
                "right_context": " jacket from blue to dark green.",
            },
            {
                "segment": 0,
                "excerpt": "from blue to",
                "left_context": "jacket ",
                "right_context": " dark green.",
            },
        ],
        "coverage_complete": True,
        "source_selectors": [],
    }
    return prompt, reply


def _neg_prompt_and_reply() -> tuple[str, dict[str, Any]]:
    prompt = "Remove all the people from the beach and keep the rest unchanged."
    reply = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["en"],
        "requirements": [
            {
                "segment": 0,
                "excerpt": "all the people",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "plain_noun_phrase": True,
                "left_context": "Remove ",
                "right_context": " from the beach and keep the rest unchanged.",
                "role": "final",
            },
            {
                "segment": 0,
                "excerpt": "the beach",
                "kind": "entity",
                "change_kind": "background",
                "atomic": True,
                "polarity": "affirmative",
                "plain_noun_phrase": True,
                "left_context": "people from ",
                "right_context": " and keep the rest unchanged.",
                "role": "retained",
            },
            {
                "segment": 0,
                "excerpt": "all the people",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "left_context": "Remove ",
                "right_context": " from the beach and keep the rest unchanged.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [2],
                "left_context": "",
                "right_context": " all the people from the beach and keep the rest unchanged.",
                "role": "command",
            },
        ],
        "non_visual": [
            {
                "segment": 0,
                "excerpt": "keep the rest unchanged",
                "left_context": "from the beach and ",
                "right_context": ".",
            }
        ],
        "coverage_complete": True,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "from the beach",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
                "left_context": "people ",
                "right_context": " and keep the rest unchanged.",
            }
        ],
    }
    return prompt, reply


def _vn_prompt_and_reply(*, include_count: bool = True) -> tuple[str, dict[str, Any]]:
    if include_count:
        prompt = "Đổi bát mì trên bàn thành một bát phở bò."
        target_left = "một "
        relation_right = " một"
        selector_right = " thành một bát phở bò."
    else:
        prompt = "Đổi bát mì trên bàn thành bát phở bò."
        target_left = "thành "
        relation_right = " bát phở bò."
        selector_right = " thành bát phở bò."
    requirements: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bát mì",
            "kind": "entity",
            "change_kind": "object_replace",
            "atomic": True,
            "polarity": "affirmative",
            "left_context": "Đổi ",
            "right_context": " trên bàn",
            "role": "final",
            "plain_noun_phrase": True,
        },
        {
            "segment": 0,
            "excerpt": "bàn",
            "kind": "entity",
            "change_kind": "attribute",
            "atomic": True,
            "polarity": "affirmative",
            "left_context": "trên ",
            "right_context": " thành",
            "role": "retained",
            "plain_noun_phrase": True,
        },
        {
            "segment": 0,
            "excerpt": "bát phở bò",
            "kind": "entity",
            "change_kind": "object_add",
            "atomic": True,
            "polarity": "affirmative",
            "left_context": target_left,
            "right_context": ".",
            "role": "final",
            "plain_noun_phrase": True,
        },
        {
            "segment": 0,
            "excerpt": "bát mì",
            "kind": "negative",
            "change_kind": "object_replace",
            "atomic": True,
            "polarity": "affirmative",
            "depends_on": [0],
            "negative_target": 0,
            "requested_edit": True,
            "left_context": "Đổi ",
            "right_context": " trên",
            "role": "negative",
        },
        {
            "segment": 0,
            "excerpt": "Đổi",
            "kind": "event",
            "change_kind": "object_replace",
            "atomic": True,
            "polarity": "affirmative",
            "depends_on": [],
            "negative_target": "none",
            "requested_edit": True,
            "covered_by": [0, 2, 3, 5],
            "left_context": "",
            "right_context": " bát mì",
            "role": "command",
        },
        {
            "segment": 0,
            "excerpt": "thành",
            "kind": "relation",
            "change_kind": "object_replace",
            "atomic": True,
            "polarity": "affirmative",
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "relation_type": "other",
            "relation_anchor": 2,
            "left_context": "bàn ",
            "right_context": relation_right,
            "role": "swap",
        },
    ]
    if include_count:
        requirements.append(
            {
                "segment": 0,
                "excerpt": "một bát phở bò",
                "kind": "count",
                "change_kind": "count",
                "atomic": True,
                "polarity": "affirmative",
                "depends_on": [2],
                "negative_target": "none",
                "requested_edit": False,
                "count_basis": "total",
                "count_value": 1,
                "count_unit": "single",
                "count_quote": "một",
                "count_noun_quote": "bát phở bò",
                "left_context": "thành ",
                "right_context": ".",
                "role": "final",
            }
        )
    reply: dict[str, Any] = {
        "clarification": {"interpretation": "clear", "question": "Không cần làm rõ."},
        "contract_version": "6",
        "coverage_complete": True,
        "language": ["vi"],
        "non_visual": [
            {
                "segment": 0,
                "excerpt": "trên",
                "left_context": "bát mì ",
                "right_context": " bàn",
            }
        ],
        "requirements": requirements,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "trên bàn",
                "edit_carrier": 3,
                "source_target": 0,
                "retained_anchors": [1],
                "left_context": "Đổi bát mì ",
                "right_context": selector_right,
            }
        ],
        "stage": "requirement_planning",
    }
    return prompt, reply


async def _run_claude_service(
    prompt: str,
    replies: list[dict[str, Any]],
    *,
    primary_repair_attempts: int = 1,
) -> tuple[Any, ScriptedProvider]:
    provider = ScriptedProvider(
        PlannerProviderKind.CLAUDE, [json.dumps(item, ensure_ascii=False) for item in replies]
    )
    service = make_requirement_planner_service(
        primary=provider,
        fallback=None,
        fallback_enabled=False,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1 if primary_repair_attempts == 0 else 2,
        local_attempts=1,
        primary_repair_attempts=primary_repair_attempts,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    invocation = RequirementPlanningInvocation(
        request_id="req-n5-test",
        allow_cloud=True,
        original_prompt=_env(prompt),
        source_image=None,
        edit_instruction=True,
    )
    result = await service.plan(invocation)
    return result, provider


@pytest.mark.asyncio
async def test_2a_scope_free_fallback_honors_repairable_role_conflict() -> None:
    prompt, attempt0 = _attr_prompt_and_reply()
    repaired = copy.deepcopy(attempt0)
    repaired["requirements"][2]["role"] = "final"
    repaired["requirements"][2].pop("covered_by")

    result, provider = await _run_claude_service(prompt, [attempt0, repaired])
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert result.ledger.status is LedgerStatus.COMPLETE
    assert [attempt.outcome for attempt in result.ledger.planner_attempts] == [
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.SUCCEEDED,
    ]


@pytest.mark.asyncio
async def test_2a_scope_free_fallback_still_blocks_tampering_and_non_repairable_conflicts() -> None:
    prompt, attempt0 = _attr_prompt_and_reply()
    orig = _env(prompt)

    # Raising requested_edit=True instead of setting role="final" is refused.
    raised_edit = copy.deepcopy(attempt0)
    raised_edit["requirements"][2]["requested_edit"] = True
    res_raised, _ = await _run_claude_service(prompt, [attempt0, raised_edit])
    assert res_raised.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_repair_dropped_requirement" in [d.code for d in res_raised.ledger.diagnostics]

    # Tampering a non-conflicting row's role ("retained" -> "final") is refused.
    tamper_entity = copy.deepcopy(attempt0)
    tamper_entity["requirements"][2]["role"] = "final"
    tamper_entity["requirements"][2].pop("covered_by")
    tamper_entity["requirements"][0]["role"] = "final"
    res_tamper, _ = await _run_claude_service(prompt, [attempt0, tamper_entity])
    assert res_tamper.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_repair_changed_source_selectors" in [
        d.code for d in res_tamper.ledger.diagnostics
    ]

    # Non-repairable role conflict (requested_edit=True, role="final") retains its role in
    # scope-free protected_declarations and cannot flip to "command".
    non_repairable = copy.deepcopy(attempt0)
    non_repairable["requirements"][2]["requested_edit"] = True
    non_repairable["requirements"][2]["role"] = "final"
    prot = _scope_free_contextual_declarations(orig, non_repairable)
    assert prot is not None
    assert '[[[0, 6], "event"], "role", "final"]' in prot

    rep_prot = _scope_free_contextual_declarations(orig, attempt0)
    assert rep_prot is not None
    assert '[[[0, 6], "event"], "role", "command"]' not in rep_prot
    assert '[[[11, 17], "entity"], "role", "retained"]' in rep_prot


@pytest.mark.asyncio
async def test_2b1_v16_valid_selector_with_segment_uncovered_allows_non_visual_repair() -> None:
    prompt, attempt0 = _neg_prompt_and_reply()
    orig = _env(prompt)

    # Attempt 0 alone still fails single-reply trust cleanly, without false "from" uncovered text
    # or SELECTOR_REPAIR_SKIPPED.
    single, _ = await _run_claude_service(prompt, [attempt0], primary_repair_attempts=0)
    assert single.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert single.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert single.ledger.planner_attempts[0].repair_skip_reason is None
    assert [d.code for d in single.ledger.diagnostics] == [
        "planner_segment_uncovered",
        "trusted_ledger_incomplete",
    ]
    analysis0 = analyse_planner_reply(
        orig, decode_planner_reply(attempt0, "v16"), edit_instruction=True
    )
    assert [(i.code, i.spans) for i in analysis0.issues] == [("segment_uncovered", ((37, 40),))]

    # Repair adding the uncovered gap "and" to non_visual preserves the selector and succeeds.
    add_gap = copy.deepcopy(attempt0)
    add_gap["non_visual"].append(
        {"segment": 0, "excerpt": "and", "left_context": "beach ", "right_context": " keep"}
    )
    res_add, provider = await _run_claude_service(prompt, [attempt0, add_gap])
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert res_add.decision is PlannerServiceDecision.COMPLETE
    assert res_add.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert len(res_add.ledger.source_selectors) == 1
    assert (res_add.ledger.source_selectors[0].start, res_add.ledger.source_selectors[0].end) == (
        22,
        36,
    )

    # Repair merging the uncovered gap into the adjacent non_visual row also succeeds.
    merged_gap = copy.deepcopy(attempt0)
    merged_gap["non_visual"] = [
        {
            "segment": 0,
            "excerpt": "and keep the rest unchanged",
            "left_context": "from the beach ",
            "right_context": ".",
        }
    ]
    res_merged, _ = await _run_claude_service(prompt, [attempt0, merged_gap])
    assert res_merged.ledger.coverage_verdict is CoverageVerdict.TRUSTED

    # Standalone negative_scope_baseline + repair_changes_selectors (without first_payload).
    baseline = negative_scope_baseline(
        orig, decode_planner_reply(attempt0, "v16"), edit_instruction=True
    )
    assert baseline is not None and baseline.uncovered_spans == frozenset({(37, 40)})
    assert not repair_changes_selectors(
        baseline, orig, decode_planner_reply(add_gap, "v16"), edit_instruction=True
    )


@pytest.mark.asyncio
async def test_2b1_v16_uncovered_repair_rejects_selector_tampering_and_broken_carriers() -> None:
    prompt, attempt0 = _neg_prompt_and_reply()
    orig = _env(prompt)
    baseline = negative_scope_baseline(
        orig, decode_planner_reply(attempt0, "v16"), edit_instruction=True
    )
    assert baseline is not None

    # Shrinking source_selectors ("from the beach" -> "the beach") and moving "from" to non_visual
    # is rejected.
    shrunk = copy.deepcopy(attempt0)
    shrunk["source_selectors"][0]["excerpt"] = "the beach"
    shrunk["source_selectors"][0]["left_context"] = "from "
    shrunk["non_visual"].extend(
        [
            {
                "segment": 0,
                "excerpt": "from",
                "left_context": "people ",
                "right_context": " the beach",
            },
            {"segment": 0, "excerpt": "and", "left_context": "beach ", "right_context": " keep"},
        ]
    )
    assert repair_changes_selectors(
        baseline,
        orig,
        decode_planner_reply(shrunk, "v16"),
        first_payload=decode_planner_reply(attempt0, "v16"),
        edit_instruction=True,
    )

    # Dropping an existing non_visual span ("keep the rest unchanged") is rejected.
    dropped_nv = copy.deepcopy(attempt0)
    dropped_nv["non_visual"] = [
        {"segment": 0, "excerpt": "and", "left_context": "beach ", "right_context": " keep"}
    ]
    assert repair_changes_selectors(
        baseline, orig, decode_planner_reply(dropped_nv, "v16"), edit_instruction=True
    )

    # Decision 990: a broken edit_carrier is refused by the payload model with a repairable label
    # (``binding_kind``), so it gets the one repair as a whole refusal (no selector baseline is
    # read); a repair that stays broken is refused again and ends the unit.
    bad_carrier = copy.deepcopy(attempt0)
    bad_carrier["source_selectors"][0]["edit_carrier"] = 0
    res_bad, provider = await _run_claude_service(prompt, [bad_carrier, bad_carrier])
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert res_bad.ledger.planner_attempts[0].repair_skip_reason is None
    assert res_bad.decision is PlannerServiceDecision.NEEDS_REVIEW


def test_2b1_v15_legacy_selector_segment_uncovered_stays_binding_selector_scope() -> None:
    prompt, attempt0 = _neg_prompt_and_reply()
    v15 = copy.deepcopy(attempt0)
    v15["contract_version"] = "5"
    for item in (*v15["requirements"], *v15["source_selectors"], *v15["non_visual"]):
        for key in ("role", "left_context", "right_context"):
            item.pop(key, None)
    analysis = analyse_planner_reply(
        _env(prompt), decode_planner_reply(v15, "v15"), edit_instruction=True
    )
    assert any(
        issue.code == "binding_selector_scope"
        and issue.detail == "Selector segment has undeclared text."
        for issue in analysis.issues
    )


def _vn_partial_overlap(reply: dict[str, Any]) -> dict[str, Any]:
    """The vn-02 reply with a non_visual row that STRADDLES the selector start (partial overlap).

    A row fully inside the selector is dropped at admission (n7fx3); only a straddling row still
    needs the repair path, so the repair and tamper guards below start from this shape.
    """

    reply = copy.deepcopy(reply)
    reply["non_visual"] = [
        {"segment": 0, "excerpt": "mì trên", "left_context": "bát ", "right_context": " bàn"}
    ]
    return reply


# The repaired row keeps the letters outside the selector ("mì") and drops the covered ones.
def _vn_repaired_non_visual() -> list[dict[str, Any]]:
    return [{"segment": 0, "excerpt": "mì", "left_context": "bát ", "right_context": " trên"}]


@pytest.mark.asyncio
async def test_2b2_v16_nonvisual_selector_overlap_repair_and_tamper_guards() -> None:
    # Edit-vn-02 r11 shape with a partial overlap: attempt 0 is untrusted with clear non_visual
    # overlap feedback, and repair reaches SUCCEEDED without selector-scope or selector-change
    # errors.
    prompt_cnt, vn_cnt_full = _vn_prompt_and_reply(include_count=True)
    vn_cnt0 = _vn_partial_overlap(vn_cnt_full)
    orig_cnt = _env(prompt_cnt)
    single_cnt, _ = await _run_claude_service(prompt_cnt, [vn_cnt0], primary_repair_attempts=0)
    assert single_cnt.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert single_cnt.ledger.source_selectors == ()
    assert single_cnt.ledger.planner_attempts[0].repair_skip_reason is None
    an_cnt = analyse_planner_reply(
        orig_cnt, decode_planner_reply(vn_cnt0, "v16"), edit_instruction=True
    )
    assert len(an_cnt.issues) == 1
    issue0 = an_cnt.issues[0]
    assert (issue0.code, issue0.detail, issue0.spans) == (
        "binding_selector_scope",
        "Source selector overlaps non_visual.",
        ((8, 15),),
    )
    assert "'mì trên'" in _feedback_text(issue0, raw=prompt_cnt)

    vn_cnt_rep = copy.deepcopy(vn_cnt0)
    vn_cnt_rep["non_visual"] = _vn_repaired_non_visual()
    res_cnt, provider_cnt = await _run_claude_service(prompt_cnt, [vn_cnt0, vn_cnt_rep])
    assert provider_cnt.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert [attempt.outcome for attempt in res_cnt.ledger.planner_attempts] == [
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.SUCCEEDED,
    ]
    assert [d.code for d in res_cnt.ledger.diagnostics] == ["planner_edit_count_verdict_required"]

    # Count-free object_replace variant passes full E2E trust & _hold_repair_to_first_reply
    # (including folded OBJECT_REPLACE edit_verb_event) and catches tampering without crashing.
    prompt_vn, vn_full = _vn_prompt_and_reply(include_count=False)
    vn0 = _vn_partial_overlap(vn_full)
    vn_rep = copy.deepcopy(vn0)
    vn_rep["non_visual"] = _vn_repaired_non_visual()
    res_ok, prov_ok = await _run_claude_service(prompt_vn, [vn0, vn_rep])
    assert prov_ok.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert res_ok.decision is PlannerServiceDecision.COMPLETE
    assert res_ok.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert len(res_ok.ledger.source_selectors) == 1
    assert (res_ok.ledger.source_selectors[0].start, res_ok.ledger.source_selectors[0].end) == (
        11,
        19,
    )

    # _review_ledger on a trusted OBJECT_REPLACE selector ledger clears selectors cleanly.
    downgraded = _review_ledger(
        res_ok.ledger,
        attempts=res_ok.ledger.planner_attempts,
        code="planner_repair_changed_source_selectors",
        message="test downgrade",
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
    )
    assert downgraded.source_selectors == ()
    assert downgraded.source_selector_count == 0

    # Dropping or shrinking the selector in repair is rejected cleanly with NEEDS_REVIEW.
    vn_drop = copy.deepcopy(vn0)
    vn_drop["source_selectors"] = []
    res_drop, _ = await _run_claude_service(prompt_vn, [vn0, vn_drop])
    assert res_drop.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert res_drop.ledger.source_selectors == ()
    assert "planner_repair_changed_source_selectors" in [
        d.code for d in res_drop.ledger.diagnostics
    ]

    vn_shrink = copy.deepcopy(vn0)
    vn_shrink["source_selectors"][0]["excerpt"] = "bàn"
    vn_shrink["source_selectors"][0]["left_context"] = "trên "
    res_shrink, _ = await _run_claude_service(prompt_vn, [vn0, vn_shrink])
    assert res_shrink.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert res_shrink.ledger.source_selectors == ()
    assert "planner_repair_changed_source_selectors" in [
        d.code for d in res_shrink.ledger.diagnostics
    ]

    # Overlap + places conflict (covering final entity "bát mì") still skips repair immediately.
    vn_conflict = copy.deepcopy(vn0)
    vn_conflict["source_selectors"][0]["excerpt"] = "bát mì trên bàn"
    vn_conflict["source_selectors"][0]["left_context"] = "Đổi "
    res_conflict, prov_conflict = await _run_claude_service(prompt_vn, [vn_conflict])
    assert prov_conflict.calls == [PlannerAttemptKind.NORMAL]
    assert res_conflict.ledger.planner_attempts[0].repair_skip_reason == SELECTOR_REPAIR_SKIPPED


@pytest.mark.asyncio
async def test_2b2_dropping_non_overlapping_non_visual_is_refused() -> None:
    prompt, base = _neg_prompt_and_reply()
    orig = _env(prompt)
    attempt0 = copy.deepcopy(base)
    # "beach and" straddles the selector end ("from the beach" ends before "and"): a partial
    # overlap, so it still needs the repair path (a row fully inside is dropped at admission).
    attempt0["non_visual"] = [
        {"segment": 0, "excerpt": "beach and", "left_context": "the ", "right_context": " keep"},
        {
            "segment": 0,
            "excerpt": "keep the rest unchanged",
            "left_context": "and ",
            "right_context": ".",
        },
    ]
    valid = copy.deepcopy(base)
    valid["non_visual"] = [
        {"segment": 0, "excerpt": "and", "left_context": "beach ", "right_context": " keep"},
        {
            "segment": 0,
            "excerpt": "keep the rest unchanged",
            "left_context": "and ",
            "right_context": ".",
        },
    ]
    res_valid, _ = await _run_claude_service(prompt, [attempt0, valid])
    assert res_valid.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert len(res_valid.ledger.source_selectors) == 1

    # Dropping non-overlapping "and" alongside "from" is refused by repair_changes_selectors.
    dropped_external = copy.deepcopy(valid)
    dropped_external["non_visual"] = [
        {
            "segment": 0,
            "excerpt": "keep the rest unchanged",
            "left_context": "and ",
            "right_context": ".",
        }
    ]
    baseline = negative_scope_baseline(
        orig, decode_planner_reply(attempt0, "v16"), edit_instruction=True
    )
    assert baseline is not None and baseline.nonvisual_selector_spans == frozenset({(22, 36)})
    assert repair_changes_selectors(
        baseline,
        orig,
        decode_planner_reply(dropped_external, "v16"),
        edit_instruction=True,
    )
