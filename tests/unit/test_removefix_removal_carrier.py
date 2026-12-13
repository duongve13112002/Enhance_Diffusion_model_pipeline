"""R-261, R-260: fail-closed removal carrier tests (neg-03-r8, neg-01, cnt-02)."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import EditOperationKind
from image_correction.change_kinds import ChangeKind, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    ObservationAuditError,
    assemble_audit_plan,
    parse_edit_proposals,
    parse_observations,
    render_observation_prompt,
)
from image_correction.planner_attribution import LEDGER_CAUSE_TABLE
from image_correction.prompts import (
    PromptEnvelope,
    PromptFormat,
    PromptRole,
    build_prompt_envelope,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptDetail,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerDetailIssue,
    PlannerDetailItem,
    PlannerDetailTruncation,
    RequirementKind,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    operation_facts,
    uncarried_removal_targets,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    RequirementPlanningInvocation,
    _feedback_text,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_requirement_planner import ScriptedProvider, invocation


def _fixture_path() -> Path:
    return Path(__file__).resolve().parents[1] / "fixtures" / "removefix_neg03_r8_reply.json"


def _planfail_fixture_path() -> Path:
    return Path(__file__).resolve().parents[1] / "fixtures" / "planfail_haiku_edit_replies.json"


def _source_image() -> ImageManifestEntry:
    return ImageManifestEntry("SOURCE", "source-img", "a" * 64, 512, 512)


def _remove_policy() -> CorrectionPolicy:
    return CorrectionPolicy(
        change_kinds=grants_from_pairs(((ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET),))
    )


def _envelope(prompt: str, prompt_id: str = "original_prompt") -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id=prompt_id,
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _attempts(response_sha256: str | None = None) -> tuple[PlannerAttemptEvidence, ...]:
    return (
        PlannerAttemptEvidence(
            provider_id="claude",
            model_id="claude-haiku-5-5",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SUCCEEDED,
            response_sha256=response_sha256,
        ),
    )


def _edit_invocation(
    prompt: str, prompt_id: str = "original_prompt"
) -> RequirementPlanningInvocation:
    return invocation(raw=prompt).model_copy(
        update={
            "original_prompt": _envelope(prompt, prompt_id=prompt_id),
            "edit_instruction": True,
            "enhanced_prompt": None,
        }
    )


def _planner_service(provider: ScriptedProvider, *, repair_attempts: int = 1) -> Any:
    if repair_attempts > 0:
        provider.descriptor = provider.descriptor.model_copy(update={"structured_repair": True})
    return make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=repair_attempts,
        local_attempts=1,
        max_attempts=4,
        wire_revision="v16",
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


def _vi_uncarried_first_and_repaired(mode: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    prompt = "Chỉ xóa chiếc xe máy, đừng thêm hay đổi gì khác."
    first: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["vi"],
        "coverage_complete": True,
        "requirements": [
            {
                "atomic": True,
                "change_kind": "object_remove",
                "depends_on": [],
                "excerpt": "xe máy",
                "kind": "entity",
                "left_context": "Chỉ xóa chiếc ",
                "plain_noun_phrase": True,
                "polarity": "affirmative",
                "requested_edit": False,
                "right_context": ", đừng thêm",
                "role": "final",
                "segment": 0,
            },
            {
                "atomic": True,
                "change_kind": "object_remove",
                "covered_by": [0],
                "depends_on": [0],
                "excerpt": "xóa",
                "kind": "event",
                "left_context": "Chỉ ",
                "negative_target": "none",
                "polarity": "affirmative",
                "requested_edit": True,
                "right_context": " chiếc xe máy",
                "role": "command",
                "segment": 0,
            },
        ],
        "non_visual": [
            {"segment": 0, "excerpt": "Chỉ", "left_context": "", "right_context": " xóa"},
            {"segment": 0, "excerpt": "chiếc", "left_context": "xóa ", "right_context": " xe máy"},
            {
                "segment": 0,
                "excerpt": "đừng thêm hay đổi gì khác.",
                "left_context": "xe máy, ",
                "right_context": "",
            },
        ],
        "source_selectors": [],
    }
    repaired = deepcopy(first)
    negative = {
        "atomic": True,
        "change_kind": "object_remove",
        "depends_on": [0],
        "excerpt": "xóa chiếc xe máy",
        "kind": "negative",
        "left_context": "Chỉ ",
        "negative_target": 0,
        "polarity": "negative",
        "requested_edit": True,
        "right_context": ", đừng thêm",
        "role": "negative",
        "segment": 0,
    }
    if mode == "keep_event_and_add_negative":
        repaired["requirements"].append(negative)
        repaired["requirements"][1]["covered_by"] = [0, 2]
    elif mode == "replace_event_with_negative":
        repaired["requirements"][1] = negative
    else:
        raise AssertionError(f"unexpected mode: {mode}")
    return prompt, first, repaired


def test_r8_uncarried_object_remove_is_refused_never_no_op() -> None:
    fixture = json.loads(_fixture_path().read_text(encoding="utf-8"))
    payload = RequirementPlannerPayload.model_validate(fixture["reply"])
    ledger = ledger_from_planner_payload(
        original=_envelope(
            fixture["prompt"], prompt_id="lr779-edit-neg-03-r8-edit-neg-03-original"
        ),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
    )
    assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert not ledger.folded_fragments
    assert "planner_operation_removal_carrier_missing" in [d.code for d in ledger.diagnostics]
    with pytest.raises(ObservationAuditError):
        assemble_audit_plan(ledger=ledger, verdicts=(), original_prompt=fixture["prompt"])


@pytest.mark.asyncio
async def test_r8_triggers_repair_attempt_and_never_settles_no_op() -> None:
    fixture = json.loads(_fixture_path().read_text(encoding="utf-8"))
    raw = json.dumps(fixture["reply"], ensure_ascii=False)
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [raw, raw])
    service = _planner_service(provider)
    result = await service.plan(
        _edit_invocation(fixture["prompt"], prompt_id="lr779-edit-neg-03-r8-edit-neg-03-original")
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_operation_removal_carrier_missing" in [
        d.code for d in result.ledger.diagnostics
    ]
    assert [issue.code for issue in result.ledger.planner_attempts[0].detail.issues] == [
        "operation_removal_carrier_missing",
        "operation_removal_carrier_missing",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["keep_event_and_add_negative", "replace_event_with_negative"])
async def test_repair_path_supplies_removal_carrier_and_plans_remove_edit(mode: str) -> None:
    prompt, first_obj, repaired_obj = _vi_uncarried_first_and_repaired(mode)
    first = json.dumps(first_obj, ensure_ascii=False)
    repaired = json.dumps(repaired_obj, ensure_ascii=False)
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [first, repaired])
    service = _planner_service(provider)
    result = await service.plan(_edit_invocation(prompt))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    ledger = result.ledger
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert not ledger.diagnostics
    assert any(
        row.kind is RequirementKind.NEGATIVE
        and row.requested_edit
        and row.change_kind is ChangeKind.OBJECT_REMOVE
        for row in ledger.requirements
    )
    rendered, schema = render_observation_prompt(
        ledger=ledger,
        original_prompt=prompt,
        source=_source_image(),
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    user_requirements = json.loads(rendered.user_text)["requirements"]
    assert any(
        row["requirement"] == "xóa chiếc xe máy (excluded: xe máy)" for row in user_requirements
    )
    obs_payload: dict[str, Any] = {}
    edit_payload: dict[str, Any] = {}
    violated_indices: list[int] = []
    for index, req in enumerate(ledger.requirements):
        key = f"r{index}"
        if key not in schema["required"]:
            continue
        label = schema["properties"][key]["properties"]["requirement"]["const"]
        if req.kind is RequirementKind.NEGATIVE and req.requested_edit:
            obs_payload[key] = {
                "requirement": label,
                "evidence": "The motorcycle is visible.",
                "answer": "no - it is present",
            }
            violated_indices.append(index)
            edit_payload[key] = {
                "requirement": label,
                "instruction": "Remove the motorcycle.",
                "action": "existing_object:remove",
                "target": "xe máy",
                "target_requirement_id": req.negative_target,
                "selection": "one",
            }
        else:
            obs_payload[key] = {
                "requirement": label,
                "evidence": "Visible in the source image.",
                "answer": "yes - clearly shown",
            }
    verdicts = parse_observations(
        ledger, obs_payload, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
    )
    proposals = parse_edit_proposals(
        ledger, edit_payload, tuple(violated_indices), _remove_policy()
    )
    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        original_prompt=prompt,
    )
    assert len(plan["edits"]) == 1
    assert plan["edits"][0]["operation"] == EditOperationKind.REMOVE.value
    assert plan["edits"][0]["change_kind"] == ChangeKind.OBJECT_REMOVE.value
    assert plan["recommendation"] != "no_op"


@pytest.mark.asyncio
async def test_neg01_uncarried_sibling_remove_refused_and_repaired() -> None:
    planfail = json.loads(_planfail_fixture_path().read_text(encoding="utf-8"))
    neg01 = planfail["neg-01-r2"]
    reply = deepcopy(neg01["reply"])
    # Move preservation text to non_visual and drop negative carrier (uncarried split like r8).
    reply["requirements"] = [item for item in reply["requirements"] if item["kind"] != "negative"]
    reply["requirements"][2]["covered_by"] = [0]
    reply["non_visual"].append(
        {
            "segment": 0,
            "excerpt": "keep the rest unchanged",
            "left_context": "and ",
            "right_context": ".",
        }
    )
    repaired = deepcopy(reply)
    repaired["requirements"].append(
        {
            "segment": 0,
            "excerpt": "Remove all the people",
            "kind": "negative",
            "change_kind": "object_remove",
            "atomic": True,
            "depends_on": [0],
            "negative_target": 0,
            "requested_edit": True,
            "polarity": "negative",
            "left_context": "",
            "right_context": " from the beach",
            "role": "negative",
        }
    )
    repaired["requirements"][2]["covered_by"] = [0, 3]
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(reply), json.dumps(repaired)]
    )
    service = _planner_service(provider)
    result = await service.plan(_edit_invocation(neg01["prompt"]))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert "operation_removal_carrier_missing" in [
        issue.code for issue in result.ledger.planner_attempts[0].detail.issues
    ]


def test_cnt02_counted_removal_admission_and_non_affirmative_audit_row() -> None:
    planfail = json.loads(_planfail_fixture_path().read_text(encoding="utf-8"))
    cnt02 = planfail["cnt-02-r2"]
    conforming = deepcopy(cnt02["reply"])
    conforming["source_selectors"] = []
    payload = RequirementPlannerPayload.model_validate(conforming)
    trusted = ledger_from_planner_payload(
        original=_envelope(cnt02["prompt"]),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    assert trusted.coverage_verdict is CoverageVerdict.TRUSTED
    rendered, schema = render_observation_prompt(
        ledger=trusted,
        original_prompt=cnt02["prompt"],
        source=_source_image(),
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    count_index = next(
        i for i, row in enumerate(trusted.requirements) if row.kind is RequirementKind.COUNT
    )
    count_label = schema["properties"][f"r{count_index}"]["properties"]["requirement"]["const"]
    assert count_label == "must remove 1 of birds: one of the birds"
    assert 'A requirement that starts with "must remove" is violated' in rendered.system_text

    # Changing count_basis to "total" on object_remove fails schema validation, and dropping the
    # count carrier (leaving uncarried object_remove) fails closed at ledger admission.
    wrong_basis = deepcopy(conforming)
    wrong_basis["requirements"][3]["count_basis"] = "total"
    wrong_basis["requirements"][3]["role"] = "final"
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(wrong_basis)

    no_carrier = deepcopy(conforming)
    no_carrier["requirements"] = [
        row for row in no_carrier["requirements"] if row["kind"] != "count"
    ]
    no_carrier["requirements"][3]["covered_by"] = [0]
    no_carrier["non_visual"].append(
        {
            "segment": 0,
            "excerpt": "one of the birds",
            "left_context": "Remove ",
            "right_context": " from",
        }
    )
    refused = ledger_from_planner_payload(
        original=_envelope(cnt02["prompt"]),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(no_carrier),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    assert refused.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_operation_removal_carrier_missing" in [d.code for d in refused.diagnostics]


def test_class_sweep_carriers_in_operation_ledger() -> None:
    # Uncarried object_remove (no negative / counted_removal) fails admission and operation_facts.
    uncarried_remove = shapes.ledger(
        "take cup",
        shapes.spans(
            "take cup",
            ("cup", "entity", "object_remove", None),
            ("take", "event", "object_remove", (0,)),
        ),
        edit_instruction=True,
    )
    assert uncarried_remove.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_operation_removal_carrier_missing" in [
        d.code for d in uncarried_remove.diagnostics
    ]
    reused_uncarried = uncarried_remove.model_copy(
        update={
            "status": LedgerStatus.COMPLETE,
            "coverage_verdict": CoverageVerdict.TRUSTED,
            "diagnostics": (),
        }
    )
    assert any(
        p.code == "operation_removal_carrier_missing"
        for p in operation_facts(reused_uncarried, edit_instruction=True).problems
    )

    # Attribute event covered ONLY by entity without an attribute carrier must not fold cleanly.
    attr_prompt = "Make the coat green."
    attr_reply = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": [
            {
                "segment": 0,
                "excerpt": "the coat",
                "kind": "entity",
                "change_kind": "attribute",
                "atomic": True,
                "left_context": "Make ",
                "right_context": " green.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "Make",
                "kind": "event",
                "change_kind": "attribute",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " the coat",
                "role": "command",
            },
        ],
        "non_visual": [
            {"segment": 0, "excerpt": "green.", "left_context": "coat ", "right_context": ""},
        ],
        "source_selectors": [],
    }
    attr_ledger = ledger_from_planner_payload(
        original=_envelope(attr_prompt),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(attr_reply),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
    )
    assert not attr_ledger.folded_fragments
    assert not operation_facts(attr_ledger).attribute_targets


def test_attribution_and_prompt_feedback_cover_removal_carrier_missing() -> None:
    assert LEDGER_CAUSE_TABLE["planner_operation_removal_carrier_missing"] == "model"
    rendered = render_requirement_planner_prompt_for_envelopes(
        _envelope("Remove the bike."),
        None,
        source_image=None,
        edit_instruction=True,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        wire_revision="v16",
    )
    assert rendered.prompt_revision == "REQUIREMENT_LEDGER_V46"
    feedback = _feedback_text(
        type(
            "Issue",
            (),
            {
                "code": "operation_removal_carrier_missing",
                "segment": 0,
                "item": 0,
                "detail": "missing",
                "spans": (),
            },
        )(),
        {0: "bike"},
    )
    assert "operation_removal_carrier_missing" in feedback


@given(
    has_negative=st.booleans(),
    negative_requested_edit=st.booleans(),
    negative_change_kind=st.sampled_from(["object_remove", "object_replace"]),
    has_count=st.booleans(),
    count_basis=st.sampled_from(["removed", "total"]),
    has_event=st.booleans(),
    event_covered_by_entity_only=st.booleans(),
)
@settings(max_examples=40, deadline=None)
def test_property_no_trusted_ledger_with_uncarried_object_remove(
    has_negative: bool,
    negative_requested_edit: bool,
    negative_change_kind: str,
    has_count: bool,
    count_basis: str,
    has_event: bool,
    event_covered_by_entity_only: bool,
) -> None:
    prompt = "Remove two bikes."
    rows: list[dict[str, Any]] = [
        {
            "segment": 0,
            "excerpt": "bikes",
            "kind": "entity",
            "change_kind": "object_remove",
            "atomic": True,
            "left_context": "two ",
            "right_context": ".",
            "role": "final",
            "plain_noun_phrase": True,
        }
    ]
    non_visual: list[dict[str, Any]] = []
    if has_negative:
        rows.append(
            {
                "segment": 0,
                "excerpt": "Remove two bikes",
                "kind": "negative",
                "change_kind": negative_change_kind,
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": negative_requested_edit,
                "polarity": "negative",
                "left_context": "",
                "right_context": ".",
                "role": "negative" if negative_requested_edit else "preservation",
            }
        )
    if has_event:
        count_index = len(rows) + 1
        covered_by = [0]
        if not event_covered_by_entity_only:
            if has_negative:
                covered_by = [1]
            elif has_count:
                covered_by = [count_index]
        rows.append(
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": covered_by,
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " two bikes",
                "role": "command",
            }
        )
    if not has_negative and not has_event:
        non_visual.append(
            {"segment": 0, "excerpt": "Remove", "left_context": "", "right_context": " two bikes."}
        )
    if has_count:
        rows.append(
            {
                "segment": 0,
                "excerpt": "two bikes",
                "kind": "count",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "Remove ",
                "right_context": ".",
                "role": "counted_removal" if count_basis == "removed" else "final",
                "count_basis": count_basis,
            }
        )
    else:
        non_visual.append(
            {"segment": 0, "excerpt": "two", "left_context": "Remove ", "right_context": " bikes."}
        )
    try:
        payload = RequirementPlannerPayload.model_validate(
            {
                "contract_version": "6",
                "stage": "requirement_planning",
                "coverage_complete": True,
                "requirements": rows,
                "non_visual": non_visual,
                "source_selectors": [],
            }
        )
    except ValidationError:
        return
    ledger = ledger_from_planner_payload(
        original=_envelope(prompt),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    if ledger.coverage_verdict is CoverageVerdict.TRUSTED:
        removed_count_ids = {
            claim.requirement_id for claim in ledger.bound_edit_counts if claim.basis == "removed"
        }
        edit_carried = {
            row.negative_target
            for row in ledger.requirements
            if row.kind is RequirementKind.NEGATIVE
            and row.requested_edit
            and row.change_kind is ChangeKind.OBJECT_REMOVE
            and row.negative_target is not None
        } | {
            dep
            for row in ledger.requirements
            if row.kind is RequirementKind.COUNT
            and row.change_kind is ChangeKind.OBJECT_REMOVE
            and row.id in removed_count_ids
            for dep in row.depends_on
        }
        unflagged_carried = {
            row.negative_target
            for row in ledger.requirements
            if row.kind is RequirementKind.NEGATIVE
            and not row.requested_edit
            and row.negative_target is not None
        }
        if has_event:
            for row in ledger.requirements:
                if (
                    row.kind is RequirementKind.ENTITY
                    and row.change_kind is ChangeKind.OBJECT_REMOVE
                ):
                    assert row.id in edit_carried
        else:
            for row in ledger.requirements:
                if (
                    row.kind is RequirementKind.ENTITY
                    and row.change_kind is ChangeKind.OBJECT_REMOVE
                ):
                    assert row.id in (edit_carried | unflagged_carried)


@pytest.mark.asyncio
@pytest.mark.parametrize("hijack_bird", [True, False])
async def test_repair_cannot_add_negative_to_already_counted_bird(hijack_bird: bool) -> None:
    # F1 reviewer probe: bird already has a COUNT(removed) carrier; only dog is uncarried.
    prompt = "Remove 1 bird and remove dog."
    first_obj: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": [
            {
                "segment": 0,
                "excerpt": "bird",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "left_context": "1 ",
                "right_context": " and",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "1 bird",
                "kind": "count",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "Remove ",
                "right_context": " and",
                "role": "counted_removal",
                "count_basis": "removed",
                "count_value": 1,
                "count_unit": "single",
                "count_quote": "1",
                "count_noun_quote": "bird",
            },
            {
                "segment": 0,
                "excerpt": "dog",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "left_context": "remove ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [2],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [2],
                "polarity": "affirmative",
                "left_context": "and ",
                "right_context": " dog.",
                "role": "command",
            },
        ],
        "non_visual": [
            {"segment": 0, "excerpt": "Remove", "left_context": "", "right_context": " 1 bird"},
            {"segment": 0, "excerpt": "and", "left_context": "bird ", "right_context": " remove"},
        ],
        "source_selectors": [],
    }
    repaired_obj = deepcopy(first_obj)
    repaired_obj["requirements"].append(
        {
            "segment": 0,
            "excerpt": "remove dog",
            "kind": "negative",
            "change_kind": "object_remove",
            "atomic": True,
            "depends_on": [2],
            "negative_target": 2,
            "requested_edit": True,
            "polarity": "negative",
            "left_context": "and ",
            "right_context": ".",
            "role": "negative",
        }
    )
    repaired_obj["requirements"][3]["covered_by"] = [2, 4]
    if hijack_bird:
        repaired_obj["requirements"].append(
            {
                "segment": 0,
                "excerpt": "Remove 1 bird",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "negative",
                "left_context": "",
                "right_context": " and",
                "role": "negative",
            }
        )
        repaired_obj["non_visual"] = [repaired_obj["non_visual"][1]]
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [json.dumps(first_obj), json.dumps(repaired_obj)],
    )
    provider.descriptor = provider.descriptor.model_copy(update={"structured_repair": True})
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=1,
        local_attempts=1,
        max_attempts=4,
        wire_revision="v16",
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        stage_count_review=True,
    )
    result = await service.plan(_edit_invocation(prompt))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    if hijack_bird:
        assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
        assert any(
            d.code
            in {"planner_repair_changed_negative_scope", "planner_repair_changed_source_selectors"}
            for d in result.ledger.diagnostics
        )
    else:
        assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
        assert not result.ledger.diagnostics


def test_uncarried_removal_targets_refuses_truncated_or_ambiguous_detail() -> None:
    prompt = "Remove dog."
    ledger = ledger_from_planner_payload(
        original=_envelope(prompt),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "6",
                "stage": "requirement_planning",
                "coverage_complete": True,
                "requirements": [
                    {
                        "segment": 0,
                        "excerpt": "dog",
                        "kind": "entity",
                        "change_kind": "object_remove",
                        "atomic": True,
                        "left_context": "Remove ",
                        "right_context": ".",
                        "role": "final",
                        "plain_noun_phrase": True,
                    },
                    {
                        "segment": 0,
                        "excerpt": "Remove dog",
                        "kind": "negative",
                        "change_kind": "object_remove",
                        "atomic": True,
                        "depends_on": [0],
                        "negative_target": 0,
                        "requested_edit": True,
                        "polarity": "negative",
                        "left_context": "",
                        "right_context": ".",
                        "role": "negative",
                    },
                ],
                "non_visual": [],
                "source_selectors": [],
            }
        ),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
    )
    dog_item = PlannerDetailItem(
        index=0,
        segment=0,
        kind=RequirementKind.ENTITY,
        change_kind=ChangeKind.OBJECT_REMOVE,
        start=7,
        end=10,
    )
    dog_issue = PlannerDetailIssue(
        code="operation_removal_carrier_missing",
        blocking=True,
        item=0,
        segment=0,
        start=7,
        end=10,
        role="operation_source",
    )
    valid_attempt = PlannerAttemptEvidence(
        provider_id="claude",
        model_id="claude-haiku-5-5",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        detail=PlannerAttemptDetail(
            items=(dog_item,),
            issues=(dog_issue,),
            uncovered=(),
            item_count=1,
            issue_count=1,
            blocking_issue_count=1,
            uncovered_count=0,
        ),
    )
    assert len(uncarried_removal_targets((valid_attempt,), ledger.requirements)) == 1

    truncated_attempt = valid_attempt.model_copy(
        update={
            "detail": valid_attempt.detail.model_copy(
                update={
                    "item_count": 2,
                    "truncation": PlannerDetailTruncation(
                        omitted_items=1, omitted_issues=0, omitted_uncovered=0
                    ),
                }
            )
        }
    )
    assert uncarried_removal_targets((truncated_attempt,), ledger.requirements) == frozenset()

    ambiguous_issue = PlannerDetailIssue(
        code="operation_removal_carrier_missing",
        blocking=True,
        item=None,
        segment=0,
        role="operation_source",
    )
    ambiguous_attempt = valid_attempt.model_copy(
        update={"detail": valid_attempt.detail.model_copy(update={"issues": (ambiguous_issue,)})}
    )
    assert uncarried_removal_targets((ambiguous_attempt,), ledger.requirements) == frozenset()


def test_v44_object_replace_command_without_carrier_does_not_fold() -> None:
    prompt = "replace cup."
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "6",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": 0,
                    "excerpt": "cup",
                    "kind": "entity",
                    "change_kind": "object_replace",
                    "atomic": True,
                    "left_context": "replace ",
                    "right_context": ".",
                    "role": "final",
                    "plain_noun_phrase": True,
                },
                {
                    "segment": 0,
                    "excerpt": "replace",
                    "kind": "event",
                    "change_kind": "object_replace",
                    "atomic": True,
                    "depends_on": [0],
                    "negative_target": "none",
                    "requested_edit": True,
                    "covered_by": [0],
                    "polarity": "affirmative",
                    "left_context": "",
                    "right_context": " cup.",
                    "role": "command",
                },
            ],
            "non_visual": [],
            "source_selectors": [],
        }
    )
    ledger = ledger_from_planner_payload(
        original=_envelope(prompt),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=_attempts(),
        edit_instruction=True,
        order_verdicts=None,
    )
    assert not ledger.folded_fragments


@pytest.mark.asyncio
async def test_repair_refuses_extra_retained_dep_on_supplied_negative() -> None:
    # F5 probe: repaired negative must keep depends_on == (target,).
    prompt = "Remove bike keep car."
    first_obj: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "requirements": [
            {
                "segment": 0,
                "excerpt": "bike",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "left_context": "Remove ",
                "right_context": " keep",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "car",
                "kind": "entity",
                "change_kind": "layout",
                "atomic": True,
                "left_context": "keep ",
                "right_context": ".",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " bike",
                "role": "command",
            },
        ],
        "non_visual": [
            {"segment": 0, "excerpt": "keep", "left_context": "bike ", "right_context": " car."},
        ],
        "source_selectors": [],
    }
    repaired_obj = deepcopy(first_obj)
    repaired_obj["requirements"].append(
        {
            "segment": 0,
            "excerpt": "Remove bike",
            "kind": "negative",
            "change_kind": "object_remove",
            "atomic": True,
            "depends_on": [0, 1],
            "negative_target": 0,
            "requested_edit": True,
            "polarity": "negative",
            "left_context": "",
            "right_context": " keep",
            "role": "negative",
        }
    )
    repaired_obj["requirements"][2]["covered_by"] = [0, 3]
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [json.dumps(first_obj), json.dumps(repaired_obj)],
    )
    service = _planner_service(provider)
    result = await service.plan(_edit_invocation(prompt))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert "planner_repair_changed_negative_scope" in [d.code for d in result.ledger.diagnostics]
