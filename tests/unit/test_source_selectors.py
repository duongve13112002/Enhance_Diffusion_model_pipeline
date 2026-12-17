from __future__ import annotations

import json
import unicodedata
from copy import deepcopy
from typing import Any, Literal

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import requirement_ledger as ledger_module
from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED, PromptCountVerdict
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.automatic_review import AutomaticRefusal
from image_correction.change_kinds import ChangeKind
from image_correction.claude_schema import project_claude_response_schema
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_review_operator import _count_selection_approval
from image_correction.merged_vlm_contract import MergedReplyError, validate_merged_plan
from image_correction.observation_audit import (
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    _requirement_label,
    assemble_audit_plan,
    parse_edit_proposals,
)
from image_correction.planner_attribution import classify_ledger_failure_cause
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import (
    MAX_SOURCE_SELECTOR_CHARACTERS,
    SELECTOR_REPAIR_SKIPPED,
    BoundSourceSelector,
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptKind,
    PlannerSourceSelector,
    RequirementLedger,
    RequirementPlannerPayload,
    _validate_stored_selectors,
    analyse_planner_reply,
    ledger_from_planner_payload,
    negative_scope_baseline,
    repair_changes_selectors,
    selector_baseline,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
    _reply_negative_scopes,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.reviewed_ledger import (
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    construct_reviewed_ledger,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import prompt_envelope
from tests.unit.test_language_fields_runtime import settings_with
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

PROMPT = "Remove the bicycle leaning against the wall."


def _row(excerpt: str, kind: str, change_kind: str, **fields: Any) -> dict[str, Any]:
    return dict(
        segment=0, excerpt=excerpt, kind=kind, change_kind=change_kind, atomic=True, **fields
    )


def _reply() -> dict[str, Any]:
    return {
        "contract_version": "5",
        "coverage_complete": True,
        "non_visual": [],
        "requirements": [
            _row("bicycle", "entity", "object_remove"),
            _row("wall", "entity", "attribute"),
            _row(
                "Remove the bicycle",
                "negative",
                "object_remove",
                depends_on=[0],
                requested_edit=True,
                negative_target=0,
            ),
            _row(
                "Remove",
                "event",
                "object_remove",
                depends_on=[0],
                requested_edit=True,
                negative_target="none",
                covered_by=[2],
            ),
        ],
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "leaning against the wall",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
            },
        ],
    }


def _ledger(
    body: dict[str, Any],
    prompt: str = PROMPT,
    *,
    edit: bool = True,
    count_verdicts: tuple[PromptCountVerdict, ...] = (),
) -> RequirementLedger:
    return ledger_from_planner_payload(
        original=prompt_envelope(prompt),
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(body),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=edit,
        order_verdicts=None,
        count_verdicts=count_verdicts,
    )


def _trusted(ledger: RequirementLedger) -> bool:
    return ledger.coverage_verdict is CoverageVerdict.TRUSTED


def test_selector_retains_anchor_and_historical_conflict_is_unsafe() -> None:
    body = _reply()
    ledger = _ledger(body)
    assert _trusted(ledger), ledger.diagnostics
    (selector,) = ledger.source_selectors
    assert {row.id: row.text for row in ledger.requirements}[selector.source_target] == "bicycle"
    assert {row.id: row.text for row in ledger.requirements}[selector.retained_anchors[0]] == "wall"
    historical = deepcopy(body)
    del historical["source_selectors"]
    historical["contract_version"] = "4"
    historical["coverage_complete"] = False
    historical["requirements"].insert(
        2,
        _row(
            "leaning against the wall",
            "relation",
            "pose",
            depends_on=[0, 1],
            negative_target="none",
        ),
    )
    del historical["requirements"][-1]["covered_by"]
    original = prompt_envelope(PROMPT)
    payload = RequirementPlannerPayload.model_validate(historical)
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    assert {issue.code for issue in analysis.issues} == {
        "binding_negative_scope",
        "binding_unbound",
        "segment_uncovered",
    }
    assert _reply_negative_scopes(original, json.dumps(historical), 65536).state == "unsafe"
    assert not _trusted(_ledger(historical))


@pytest.mark.asyncio
async def test_conflicting_selector_stops_before_repair_dispatch() -> None:
    body = _reply()
    body["source_selectors"][0]["source_target"] = 1
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    service: RequirementPlannerService = make_requirement_planner_service(
        qwen=provider, include_source_image=False, primary_repair_attempts=0, max_attempts=4
    )
    request = invocation(raw=PROMPT).model_copy(update={"edit_instruction": True})
    result = await service.plan(request)
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert not result.ledger.source_selectors
    (attempt,) = result.ledger.planner_attempts
    assert attempt.repair_skip_reason == SELECTOR_REPAIR_SKIPPED
    assert SELECTOR_REPAIR_SKIPPED in {item.code for item in result.ledger.diagnostics}
    assert classify_ledger_failure_cause(SELECTOR_REPAIR_SKIPPED) == "model"


@pytest.mark.asyncio
async def test_generation_with_valid_edit_selector_cannot_dispatch_repair() -> None:
    body = _reply()
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    service: RequirementPlannerService = make_requirement_planner_service(
        qwen=provider, include_source_image=False, primary_repair_attempts=0, max_attempts=4
    )
    result = await service.plan(invocation(raw=PROMPT))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    (attempt,) = result.ledger.planner_attempts
    assert attempt.repair_skip_reason == SELECTOR_REPAIR_SKIPPED
    assert not result.ledger.source_selectors
    assert attempt.detail is not None
    assert [(i.code, i.role) for i in attempt.detail.issues if i.selector_index is not None] == [
        ("binding_selector_scope", "edit_carrier")
    ]


@pytest.mark.parametrize("edit_instruction", [False, True])
def test_reviewed_selector_requires_a_typed_edit_request(edit_instruction: bool) -> None:
    original = prompt_envelope(PROMPT)
    proposal = ReviewedLedgerProposal(
        schema_version="reviewed-ledger-proposal-v1",
        original_prompt_id=original.prompt_id,
        original_prompt_sha256=original.sha256,
        enhanced_prompt_id=None,
        enhanced_prompt_sha256=None,
        payload=RequirementPlannerPayload.model_validate(_reply()),
    )

    def build() -> RequirementLedger:
        return construct_reviewed_ledger(
            proposal,
            original=original,
            enhanced=None,
            settings=settings_with(mode="off"),
            policy=CorrectionPolicy(),
            provider_id="reviewed-fixture",
            edit_instruction=edit_instruction,
        )

    if edit_instruction:
        ledger = build()
        assert _trusted(ledger) and ledger.edit_job == "edit-v1"
        assert ledger.source_selectors == _ledger(_reply()).source_selectors
        assert any(row.kind is RequirementKind.EVENT for row in ledger.requirements)
        assert not any(row.kind is RequirementKind.EVENT for row in _ledger(_reply()).requirements)
    else:
        with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
            build()


@pytest.mark.parametrize(
    "quote", ["wall", "all inside", "wallet inside the", "leaning against the wall. "]
)
def test_selector_quote_refuses_ambiguous_midword_or_unbound(quote: str) -> None:
    body = _reply()
    body["source_selectors"][0]["excerpt"] = quote
    assert not _trusted(_ledger(body, PROMPT.replace("the wall", "the wallet inside the wall")))


@given(
    form=st.sampled_from(["NFC", "NFD"]),
    quote_form=st.sampled_from(["NFC", "NFD"]),
    repeated=st.booleans(),
)
def test_selector_nfc_span_is_unique_and_preserves_authority(
    form: Literal["NFC", "NFD"],
    quote_form: Literal["NFC", "NFD"],
    repeated: bool,
) -> None:
    prompt = unicodedata.normalize(form, PROMPT.replace("wall", "tường"))
    if repeated:
        prompt = prompt.replace(".", " leaning against the tường.")
    body = _reply()
    body["requirements"][1]["excerpt"] = "tường"
    body["source_selectors"][0]["excerpt"] = unicodedata.normalize(
        quote_form, "leaning against the tường"
    )
    ledger = _ledger(body, prompt)
    assert _trusted(ledger) is not repeated
    if not repeated:
        assert ledger.requirements == _ledger({**body, "source_selectors": []}, prompt).requirements
        (selector,) = ledger.source_selectors
        assert prompt[selector.start : selector.end] == selector.excerpt


@pytest.mark.parametrize("variant", ["nonvisual", "overlap", "segment", "long", "combining"])
def test_selector_coverage_is_disjoint_local_and_bounded(variant: str) -> None:
    body = _reply()
    prompt = PROMPT
    if variant == "nonvisual":
        # A non_visual row fully inside a bound selector is dropped at admission (n7fx3);
        # one that straddles the selector boundary stays refused.
        body["non_visual"] = [{"segment": 0, "excerpt": "wall."}]
    elif variant == "overlap":
        body["source_selectors"].append(deepcopy(body["source_selectors"][0]))
    elif variant == "segment":
        body["source_selectors"][0]["segment"] = 1
    elif variant == "long":
        body["source_selectors"][0]["excerpt"] = "a" * 4097
        with pytest.raises(ValidationError):
            RequirementPlannerPayload.model_validate(body)
        return
    else:
        prompt = PROMPT.replace("leaning", "leaning\u0338")
        body["source_selectors"][0]["excerpt"] = "leaning"
    assert not _trusted(_ledger(body, prompt))


@pytest.mark.parametrize("prefix", ["one of", "all but one of", "all except two of"])
def test_group_quantity_cannot_be_omitted_from_selector_segment(prefix: str) -> None:
    body = _reply()
    body["requirements"][2]["excerpt"] = "the bicycle"
    assert not _trusted(_ledger(body, PROMPT.replace("the bicycle", f"{prefix} the bicycle")))


def test_selector_does_not_grant_a_prohibition_permission() -> None:
    body = _reply()
    body["requirements"][2]["requested_edit"] = False
    body["requirements"].pop()
    assert not _trusted(_ledger(body))


@pytest.mark.parametrize("bad_value", [True, 1.0, "1", -1, 512])
def test_selector_indices_are_strict(bad_value: object) -> None:
    body = _reply()
    body["source_selectors"][0]["source_target"] = bad_value
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(body)


@pytest.mark.parametrize(
    "field,value",
    [
        ("edit_carrier", 0),
        ("edit_carrier", 32),
        ("source_target", 1),
        ("retained_anchors", [0]),
        ("retained_anchors", [2]),
        ("retained_anchors", [1, 1]),
    ],
)
def test_selector_reference_must_have_its_declared_role(field: str, value: Any) -> None:
    body = _reply()
    body["source_selectors"][0][field] = value
    assert not _trusted(_ledger(body))


@pytest.mark.parametrize("remove_anchor", [False, True])
def test_anchor_can_locate_a_target_but_cannot_be_consumed(remove_anchor: bool) -> None:
    body = _reply()
    if remove_anchor:
        body["requirements"].append(
            _row(
                "the wall",
                "negative",
                "object_remove",
                negative_target=1,
                depends_on=[1],
                requested_edit=True,
            )
        )
    assert _trusted(_ledger(body)) is not remove_anchor


@pytest.mark.parametrize("change_kind", ["object_add", "object_replace"])
def test_bind_rejects_an_edited_anchor_before_stored_validation(change_kind: str) -> None:
    body = _reply()
    body["requirements"][1]["change_kind"] = change_kind
    detail = analyse_planner_reply(
        prompt_envelope(PROMPT),
        RequirementPlannerPayload.model_validate(body),
        edit_instruction=True,
    ).detail
    assert [(i.code, i.role) for i in detail.issues if i.selector_index is not None] == [
        ("binding_selector_scope", "retained_anchor")
    ]


def _replacement_reply(depends_on: list[int]) -> tuple[str, dict[str, Any]]:
    prompt = "Đổi bát mì trên bàn thành một bát phở bò."
    body = {
        "contract_version": "5",
        "coverage_complete": True,
        "non_visual": [],
        "requirements": [
            _row("bát mì", "entity", "object_replace"),
            _row("bát phở bò", "entity", "object_add"),
            _row("bàn", "entity", "attribute"),
            _row(
                "Đổi bát mì",
                "negative",
                "object_replace",
                requested_edit=True,
                depends_on=[0],
                negative_target=0,
            ),
            _row(
                "thành một",
                "event",
                "object_replace",
                requested_edit=True,
                depends_on=[0, 1],
                negative_target="none",
                covered_by=[0, 1, 3],
            ),
            _row(
                "trên bàn",
                "relation",
                "layout",
                depends_on=depends_on,
                negative_target="none",
            ),
        ],
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "trên bàn",
                "edit_carrier": 3,
                "source_target": 0,
                "retained_anchors": [2],
            }
        ],
    }
    return prompt, body


@pytest.mark.parametrize("old_dependency", [False, True])
def test_replacement_can_share_selector_text_with_destination_relation(
    old_dependency: bool,
) -> None:
    prompt, body = _replacement_reply([0 if old_dependency else 1, 2])
    ledger = _ledger(body, prompt)
    assert _trusted(ledger) is not old_dependency
    if not old_dependency:
        assert any(row.text == "trên bàn" for row in ledger.requirements)
        body["source_selectors"][0]["source_target"] = 1
        assert not _trusted(_ledger(body, prompt))


def test_selector_overlap_exemption_refuses_extra_dependency_at_binding() -> None:
    prompt, body = _replacement_reply([0, 1, 2])
    detail = analyse_planner_reply(
        prompt_envelope(prompt),
        RequirementPlannerPayload.model_validate(body),
        edit_instruction=True,
    ).detail
    assert [
        (i.code, i.role, i.dependent_item) for i in detail.issues if i.selector_index is not None
    ] == [("binding_selector_scope", "final_dependent", 5)]


def test_selector_cannot_hide_final_relation_or_expand_negative_span() -> None:
    body = _reply()
    body["requirements"].append(
        _row(
            "leaning against the wall",
            "relation",
            "pose",
            depends_on=[0, 1],
            negative_target="none",
        )
    )
    assert not _trusted(_ledger(body))
    body["requirements"].pop()
    body["requirements"][2]["excerpt"] = PROMPT.removesuffix(".")
    assert not _trusted(_ledger(body))


@pytest.mark.parametrize(
    "kind", sorted(set(ChangeKind) - {ChangeKind.OBJECT_REMOVE, ChangeKind.OBJECT_REPLACE})
)
def test_non_removal_selector_is_refused(kind: ChangeKind) -> None:
    body = _reply()
    body["source_selectors"][0]["edit_carrier"] = 0
    body["requirements"][0]["change_kind"] = kind.value
    assert not _trusted(_ledger(body))


def test_selector_is_bound_to_original_edit_only() -> None:
    body = _reply()
    assert not _trusted(_ledger(body, edit=False))
    assert not _trusted(_ledger(body, PROMPT.replace("leaning", "resting")))


def test_wire_v15_selector_shape_and_historical_cross_feed() -> None:
    current = _reply()
    plan = {key: value for key, value in current.items() if key != "contract_version"}
    assert validate_merged_plan(plan).source_selectors
    with pytest.raises(MergedReplyError):
        validate_merged_plan(plan, historical=True)
    legacy = {key: value for key, value in plan.items() if key != "source_selectors"}
    with pytest.raises(MergedReplyError):
        validate_merged_plan(legacy)
    assert validate_merged_plan(legacy, historical=True).contract_version == "4"
    for language in (False, True):
        schema = project_requirement_planner_wire_schema(
            [0],
            EXCERPT_CHARACTER_PATTERN,
            language_fields=language,
            count_noun=language,
            relation=language,
        )
        hosted = project_claude_response_schema(schema)
        assert "source_selectors" in hosted["required"]
        selector = hosted["properties"]["source_selectors"]["items"]
        assert set(selector["required"]) == set(selector["properties"])
        assert selector["additionalProperties"] is False


def test_selector_evidence_changes_digest_and_empty_evidence_is_omitted() -> None:
    ledger = _ledger(_reply())
    empty = _ledger({**_reply(), "source_selectors": []})
    assert "source_selectors" not in empty.model_dump(mode="json")
    assert ledger.sha256 != empty.sha256
    data = ledger.model_dump(mode="json")
    stripped = deepcopy(data)
    del stripped["source_selectors"]
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate(stripped)
    data["source_selectors"][0]["excerpt"] += "!"
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate(data)


def test_selector_repair_baseline_is_tri_state_and_fail_closed() -> None:
    original = prompt_envelope(PROMPT)
    body = _reply()
    baseline = _reply_negative_scopes(original, json.dumps(body), 65536, edit_instruction=True)
    assert baseline.selectors.state == "present"
    assert not repair_changes_selectors(
        baseline, original, RequirementPlannerPayload.model_validate(body)
    )
    assert repair_changes_selectors(
        baseline,
        original,
        RequirementPlannerPayload.model_validate({**body, "source_selectors": []}),
    )
    assert _reply_negative_scopes(original, None, 65536).selectors.state == "absent"
    assert (
        _reply_negative_scopes(original, '{"source_selectors":[', 65536).selectors.state
        == "unreadable"
    )
    plan = {key: value for key, value in body.items() if key != "contract_version"}
    merged = _reply_negative_scopes(
        original, json.dumps({"plan": plan}), 65536, merged=True, edit_instruction=True
    )
    assert merged.selectors == baseline.selectors
    plan["source_selectors"][0]["excerpt"] = "invented selection"
    invalid = RequirementPlannerPayload.model_validate({**plan, "contract_version": "5"})
    assert negative_scope_baseline(original, invalid) is None
    plan["source_selectors"][0]["edit_carrier"] = 99
    invalid = RequirementPlannerPayload.model_validate({**plan, "contract_version": "5"})
    assert negative_scope_baseline(original, invalid) is None
    assert (
        _reply_negative_scopes(
            original, '{"source_selectors":[],"source_selectors":[]}', 65536
        ).state
        == "unsafe"
    )


@given(order=st.permutations((0, 1, 2, 3)))
def test_selector_binding_and_repair_follow_identities_across_permutations(
    order: list[int],
) -> None:
    original = prompt_envelope(PROMPT)
    body = _reply()
    baseline = negative_scope_baseline(original, RequirementPlannerPayload.model_validate(body))
    shuffled = deepcopy(body)
    shuffled["requirements"] = [shuffled["requirements"][i] for i in order]
    indexes = {index: position for position, index in enumerate(order)}
    for row in shuffled["requirements"]:
        for field in ("depends_on", "covered_by"):
            if field in row:
                row[field] = [indexes[i] for i in row[field]]
        if type(row.get("negative_target")) is int:
            row["negative_target"] = indexes[row["negative_target"]]
    selector = shuffled["source_selectors"][0]
    selector.update(
        edit_carrier=indexes[2], source_target=indexes[0], retained_anchors=[indexes[1]]
    )
    assert _ledger(shuffled).sha256 == _ledger(body).sha256
    assert not repair_changes_selectors(
        baseline, original, RequirementPlannerPayload.model_validate(shuffled)
    )
    if any(indexes[i] != i for i in (0, 1, 2)):
        shuffled["source_selectors"] = body["source_selectors"]
        assert not _trusted(_ledger(shuffled))


def test_selector_detail_has_bounded_indices_and_no_quote() -> None:
    body = _reply()
    body["source_selectors"][0]["source_target"] = 8
    analysis = analyse_planner_reply(
        prompt_envelope(PROMPT),
        RequirementPlannerPayload.model_validate(body),
        edit_instruction=True,
    )
    (issue,) = analysis.detail.issues
    assert (issue.code, issue.item, issue.target_item, issue.role, issue.selector_index) == (
        "binding_selector_target_missing",
        2,
        8,
        "source_target",
        0,
    )
    assert "leaning against" not in analysis.detail.model_dump_json()


def test_unchanged_cases_can_use_empty_selectors() -> None:
    for prompt, kind in (
        ("Add a plant on the windowsill", ChangeKind.OBJECT_ADD),
        ("Change her jacket to dark green", ChangeKind.ATTRIBUTE),
        ("Put Landmark 81 behind her", ChangeKind.OBJECT_ADD),
        ("doi nen phia sau thanh Vinh Ha Long", ChangeKind.BACKGROUND),
    ):
        body = _reply()
        body.update(requirements=[_row(prompt, "global", kind.value)], source_selectors=[])
        assert _trusted(_ledger(body, prompt))


def _count_reply() -> dict[str, Any]:
    body = _reply()
    body["requirements"] = [
        _row("birds", "entity", "object_remove"),
        _row("wire", "entity", "attribute"),
        _row(
            "Remove one of the birds",
            "count",
            "object_remove",
            depends_on=[0],
            negative_target="none",
            count_basis="removed",
            count_value=1,
            count_unit="single",
            count_quote="one",
            count_noun_quote="birds",
        ),
        _row(
            "Remove",
            "event",
            "object_remove",
            depends_on=[0],
            requested_edit=True,
            negative_target="none",
            covered_by=[2],
        ),
    ]
    body["source_selectors"][0]["excerpt"] = "from the wire"
    return body


def _read_count_fixture() -> tuple[str, RequirementLedger, PromptCountVerdict]:
    """The independent-reader double supplies the one amount for the fixture prompt."""
    prompt = "Remove one of the birds from the wire."
    body = _count_reply()
    source = prompt_envelope(prompt)
    trace = analyse_planner_reply(
        source, RequirementPlannerPayload.model_validate(body), edit_instruction=True
    )._admission.trace
    (selector,) = trace.source_selectors
    one, birds = prompt.index("one"), prompt.index("birds")
    verdict = PromptCountVerdict(
        source.sha256,
        (selector.source_target,),
        "removed",
        "single",
        1,
        None,
        (one, one + 3),
        (birds, birds + 5),
    )
    return prompt, _ledger(body, prompt, count_verdicts=(verdict,)), verdict


def test_count_change_kind_without_a_count_verdict_requires_review() -> None:
    raw = "Add three more oranges"
    body = _reply()
    body.update(requirements=[_row(raw, "global", ChangeKind.COUNT.value)], source_selectors=[])
    # v15 historically treats this declaration like an ordinary operation.
    assert EDIT_COUNT_VERDICT_REQUIRED not in {
        issue.code for issue in _ledger(body, raw).diagnostics
    }


def test_count_selector_issue_blocks_negative_baseline_before_selector_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = _count_reply()
    body["source_selectors"][0]["excerpt"] = "one of the birds"
    original = prompt_envelope("Remove one of the birds from the wire.")
    payload = RequirementPlannerPayload.model_validate(body)

    def unexpected_selector_recovery(*args: Any, **kwargs: Any) -> None:
        pytest.fail("A blocking issue on the count carrier must stop baseline recovery.")

    monkeypatch.setattr(ledger_module, "selector_baseline", unexpected_selector_recovery)
    assert negative_scope_baseline(original, payload) is None


def test_two_count_carriers_cannot_select_the_same_source_at_binding() -> None:
    prompt = "Remove one of the birds from the wire and two of them from the pond."
    body = _count_reply()
    body["requirements"] += [
        _row("pond", "entity", "attribute"),
        {
            **body["requirements"][2],
            "excerpt": "two of them",
            "count_value": 2,
            "count_quote": "two",
            "count_noun_quote": "them",
        },
        {**body["requirements"][3], "excerpt": "and", "covered_by": [5]},
    ]
    body["source_selectors"].append(
        {
            **body["source_selectors"][0],
            "excerpt": "from the pond",
            "edit_carrier": 5,
            "retained_anchors": [4],
        }
    )
    detail = analyse_planner_reply(
        prompt_envelope(prompt),
        RequirementPlannerPayload.model_validate(body),
        edit_instruction=True,
    ).detail
    assert {(i.code, i.role, i.item) for i in detail.issues if i.selector_index is not None} == {
        ("binding_selector_target_conflict", "source_target", 2),
        ("binding_selector_target_conflict", "source_target", 5),
    }


def test_stored_selector_anchor_cannot_be_targeted_by_another_negative() -> None:
    ledger = _ledger(_reply())
    (selector,) = ledger.source_selectors
    by_id = {row.id: row for row in ledger.requirements}
    (anchor,) = selector.retained_anchors
    added = by_id[selector.edit_carrier].model_copy(
        update={"id": "another-negative", "depends_on": (anchor,), "negative_target": anchor}
    )
    # Exercise the stored-selector invariant independently of bind-time prompt overlaps.
    tampered = ledger.model_copy(update={"requirements": (*ledger.requirements, added)})
    with pytest.raises(ValueError, match="source selector evidence is inconsistent"):
        _validate_stored_selectors(tampered, {**by_id, added.id: added})


def test_selectorless_count_removal_cannot_consume_a_retained_anchor() -> None:
    prompt = "Remove one of the birds from the wire."
    body = _count_reply()
    other_count = deepcopy(body["requirements"][2])
    other_count.update(excerpt="wire", depends_on=[1], count_noun_quote="wire")
    body["requirements"].append(other_count)
    detail = analyse_planner_reply(
        prompt_envelope(prompt),
        RequirementPlannerPayload.model_validate(body),
        edit_instruction=True,
    ).detail
    assert any(
        issue.code == "binding_selector_scope" and issue.role == "retained_anchor"
        for issue in detail.issues
    )
    _, ledger, _ = _read_count_fixture()
    (selector,) = ledger.source_selectors
    (anchor,) = selector.retained_anchors
    by_id = {row.id: row for row in ledger.requirements}
    added = by_id[selector.edit_carrier].model_copy(
        update={"id": "another-count", "depends_on": (anchor,)}
    )
    tampered = ledger.model_copy(update={"requirements": (*ledger.requirements, added)})
    with pytest.raises(ValueError, match="source selector evidence is inconsistent"):
        _validate_stored_selectors(tampered, {**by_id, added.id: added})


def test_source_selector_excerpt_protocol_limit_matches_ledger_bound() -> None:
    ledger = _ledger(_reply())
    (bound,) = ledger.source_selectors
    for model, values in (
        (PlannerSourceSelector, _reply()["source_selectors"][0]),
        (BoundSourceSelector, bound.model_dump()),
    ):
        assert model.model_validate({**values, "excerpt": "x" * MAX_SOURCE_SELECTOR_CHARACTERS})
        with pytest.raises(ValidationError, match="excerpt"):
            model.model_validate({**values, "excerpt": "x" * (MAX_SOURCE_SELECTOR_CHARACTERS + 1)})


def test_selector_repair_digest_freezes_unrelated_requirement_metadata() -> None:
    prompt = PROMPT + " At dusk."
    body = _reply()
    body["requirements"].append({**_row("At dusk", "global", "background"), "segment": 1})
    original = prompt_envelope(prompt)
    first = RequirementPlannerPayload.model_validate(body)
    baseline = negative_scope_baseline(original, first)
    assert baseline is not None and baseline.selectors.state == "present"
    body["requirements"][-1]["change_kind"] = "style"
    repaired = RequirementPlannerPayload.model_validate(body)
    after = selector_baseline(original, repaired)
    assert after.state == "present" and after.selectors == baseline.selectors.selectors
    assert repair_changes_selectors(baseline, original, repaired)


@given(
    carrier=st.integers(-1, 5),
    target=st.integers(-1, 5),
    anchors=st.lists(st.integers(-1, 5), max_size=3),
    excerpt=st.sampled_from(
        [
            "leaning against the wall",
            "leaning against",
            "leaning",
            "against the wall",
            "against",
            "the wall",
            "wall",
            "Remove the bicycle",
            "bicycle",
            "bicycle leaning",
            "eaning",
            "ceiling",
        ]
    ),
    flip=st.sampled_from(["none", "unflag", "wrong_kind", "non_atomic"]),
)
@example(carrier=2, target=0, anchors=[1], excerpt="leaning against the wall", flip="none")
def test_generated_selectors_preserve_ledger_authority(
    carrier: int, target: int, anchors: list[int], excerpt: str, flip: str
) -> None:
    body = _reply()
    body["source_selectors"][0].update(
        edit_carrier=carrier, source_target=target, retained_anchors=anchors, excerpt=excerpt
    )
    if flip == "unflag":
        body["requirements"][2]["requested_edit"] = False
    elif flip == "wrong_kind":
        body["requirements"][2]["change_kind"] = "attribute"
    elif flip == "non_atomic":
        body["requirements"][2]["atomic"] = False
    try:
        RequirementPlannerPayload.model_validate(body)
    except ValidationError as error:
        assert min(carrier, target, *anchors) < 0 or (
            flip in {"unflag", "wrong_kind"}
            and any(issue["type"] == "planner_negative_target_edit" for issue in error.errors())
        )
        return
    ledger = _ledger(body)
    if not _trusted(ledger):
        return
    assert flip == "none"
    (selector,) = ledger.source_selectors
    by_id = {row.id: row for row in ledger.requirements}
    assert by_id[selector.edit_carrier].text == "Remove the bicycle"
    assert by_id[selector.source_target].text == "bicycle"
    assert {by_id[row_id].text for row_id in selector.retained_anchors} <= {"wall"}
    assert ledger.requirements == _ledger({**body, "source_selectors": []}).requirements
    for row in ledger.requirements:
        assert row.source.start is not None and row.source.end is not None
        assert row.id in selector.retained_anchors or (
            row.source.end <= selector.start or selector.end <= row.source.start
        )


@pytest.mark.parametrize("count", [0, 1, 2])
def test_counted_selector_audit_uses_typed_decrement(count: int) -> None:
    prompt, ledger, verdict = _read_count_fixture()
    assert _trusted(ledger)
    index = next(
        i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.COUNT
    )
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == index else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals={
            index: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "Remove one bird.",
                count,
                "birds",
                (0.1, 0.2, 0.7, 0.8),
            )
        },
        original_prompt=prompt,
        count_verdicts=(verdict,),
    )
    if count != 1:
        assert plan["recommendation"] == "review" and not plan["regions"]
    else:
        (region,) = plan["regions"]
        assert region["selection"] == "count"
        assert region["selection_count"] == 1
        assert region["source_selector_box_xyxy_norm"] == (0.1, 0.2, 0.7, 0.8)


def test_stored_selector_count_is_held_without_an_independent_prompt_verdict() -> None:
    prompt, ledger, verdict = _read_count_fixture()
    ledger = ledger.model_copy(update={"planner_payload_version": "6"})
    ledger = RequirementLedger.model_validate_json(ledger.model_dump_json())
    index = next(
        i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.COUNT
    )
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == index else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    proposals = {
        index: EditProposal(
            "existing_object",
            "birds",
            EditOperationKind.REMOVE,
            "Remove one bird.",
            1,
            "birds",
            (0.1, 0.2, 0.7, 0.8),
        )
    }
    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        original_prompt=prompt,
        proposals=proposals,
    )
    assert plan["recommendation"] == "review"
    assert plan["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]
    assert not plan["regions"]
    # A replay can carry a counted plan along with its v6 ledger, but the raw
    # plan and ledger have no way to convey the ephemeral independent verdict.
    old_plan = AuditPlan.validate_payload(
        assemble_audit_plan(
            ledger=ledger,
            verdicts=verdicts,
            original_prompt=prompt,
            proposals=proposals,
            count_verdicts=(verdict,),
        ),
        context=AuditPlanValidationContext(original_prompt=prompt, policy=CorrectionPolicy()),
    )
    assert reconcile_audit_plan(ledger, old_plan).reason_codes == (EDIT_COUNT_VERDICT_REQUIRED,)

    def unexpected_selector(*args: Any) -> Any:
        pytest.fail("a stored planner count spent a selection call without a prompt verdict")

    with pytest.raises(AutomaticRefusal, match=EDIT_COUNT_VERDICT_REQUIRED):
        _count_selection_approval(
            old_plan,
            ledger,
            old_plan.regions[0].id,
            None,
            unexpected_selector,  # type: ignore[arg-type]
            width=10,
            height=10,
            deadline_seconds=1,
            tie_break_policy="refuse_ambiguous",
        )


def test_counted_selector_empty_box_and_echoed_count_route_to_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, ledger, _ = _read_count_fixture()
    index = next(
        i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.COUNT
    )
    # Exercise the parser when the existing language-fields offer includes a count.
    monkeypatch.setattr(
        "image_correction.observation_audit.remove_count_offered", lambda *a, **k: True
    )
    row = {
        "requirement": _requirement_label(ledger, ledger.requirements[index]),
        "instruction": "Check the anchor.",
        "action": "needs_human",
        "target": "birds",
        "remove_count": 1,
        "target_requirement_id": ledger.source_selectors[0].source_target,
        "source_selector_box_xyxy_norm": [],
    }

    def parse(candidate: dict[str, Any]) -> dict[int, EditProposal]:
        return parse_edit_proposals(
            ledger, {f"r{index}": candidate}, (index,), CorrectionPolicy(), count_removal=True
        )

    proposals = parse(row)
    assert proposals[index].scope == "needs_human" and proposals[index].remove_count is None
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == index else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    plan = assemble_audit_plan(ledger=ledger, verdicts=verdicts, proposals=proposals)
    assert plan["recommendation"] == "review" and not plan["regions"]
    for updates in (
        {"remove_count": 2},
        {"source_selector_box_xyxy_norm": [0.1, 0.2, 0.7, 0.8]},
        {"action": "existing_object:remove"},
    ):
        with pytest.raises(ObservationAuditError):
            parse({**row, **updates})
