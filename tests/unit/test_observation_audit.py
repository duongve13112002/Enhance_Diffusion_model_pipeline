"""Observation-first audit: grammar schemas, parsing, plan assembly and service flow."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from image_correction.add_counts import (
    EDIT_COUNT_VERDICT_REQUIRED,
    AuditCountAuthority,
    PromptCountVerdict,
)
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    Recommendation,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.audit_receipt import STAGE_EDIT_PROPOSALS, STAGE_PLACEMENT
from image_correction.audit_reply_failure import classify_audit_reply_error
from image_correction.audit_service import (
    _PLACEMENT_REPLY_FAILURES,
    UNGATED_CHANGE_KINDS,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGate, ChangeScope, grants_from_pairs
from image_correction.contracts import CorrectionPolicy
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.language_fields import attach_language_record, ledger_count_readings
from image_correction.observation_audit import (
    MAX_INSTRUCTION_CHARACTERS,
    MAX_TARGET_CHARACTERS,
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    PlacementCode,
    PlacementLimits,
    PlacementOutcome,
    _audit_counts_authorized,
    assemble_audit_plan,
    edit_schema,
    observation_schema,
    parse_edit_proposals,
    parse_observations,
    parse_placement_reply,
    placement_proposal_groups,
    preservation_goals,
    remove_count_offered,
    validate_placement,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_attribution import collect_edit_provider_failures
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClient, QwenClientError
from image_correction.requirement_ledger import (
    BoundEditCount,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
    replacement_sources,
)
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    reconcile_audit_plan,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.integration.test_qwen_audit_service import request_and_source, response
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.model_ledger_fixtures import declare_standalone_exclusions
from tests.support.planner_payload import model_item, model_ledger

PROMPT = "a red fox, no hat, twilight"
# Decision 930: the verdict call always names the profile's N/A kinds (committed value).
_schema = partial(observation_schema, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)
_parse = partial(parse_observations, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)


def ledger(
    raw: str = PROMPT, *, coverage_complete: bool = True, tagged: bool = False
) -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    items: list[dict[str, Any]] = [
        {"segment": 0, "kind": "entity", "excerpt": "fox", "atomic": True},
        {
            "segment": 0,
            "kind": "attribute",
            "excerpt": "a red fox",
            "atomic": True,
            "depends_on": [0],
        },
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "no hat",
            "atomic": True,
            "depends_on": [],
        },
        {"segment": 0, "kind": "global", "excerpt": "twilight", "atomic": True},
    ]
    if tagged:
        items[0]["change_kind"] = "attribute"
        items[1]["change_kind"] = "attribute"
        items[2]["change_kind"] = "object_remove"
        items[3]["change_kind"] = "lighting_or_time"
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": coverage_complete,
            "stage": "requirement_planning",
            "requirements": items,
        }
    )
    result = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )
    assert [item.text for item in result.requirements] == ["a red fox", "fox", "no hat", "twilight"]
    # The common audit rig exercises an application-authored standalone exclusion.
    return declare_standalone_exclusions(result)


def policy(**changes: Any) -> CorrectionPolicy:
    return CorrectionPolicy.model_validate({"allow_global_edit": True, **changes})


def observations(*answers: str) -> dict[str, Any]:
    trusted = ledger()
    labels = [
        f"must NOT appear: {item.text}" if item.kind.value == "negative" else item.text
        for item in trusted.requirements
    ]
    return {
        f"r{index}": {"requirement": label, "evidence": f"Evidence {index}.", "answer": answer}
        for index, (label, answer) in enumerate(zip(labels, answers, strict=True))
    }


def validate(plan: dict[str, Any], trusted: RequirementLedger, **policy_changes: Any) -> AuditPlan:
    return AuditPlan.validate_payload(
        plan,
        context=AuditPlanValidationContext(original_prompt=PROMPT, policy=policy(**policy_changes)),
    )


def test_observation_schema_restates_each_requirement_and_enumerates_legal_answers() -> None:
    schema = _schema(ledger())

    assert schema["required"] == ["r0", "r1", "r2", "r3"]
    first = schema["properties"]["r0"]
    assert first["required"] == ["requirement", "evidence", "answer"]
    assert first["properties"]["requirement"]["const"] == "a red fox"
    assert "no - shown but different" in first["properties"]["answer"]["enum"]
    negative = schema["properties"]["r2"]["properties"]
    assert negative["requirement"]["const"] == "must NOT appear: no hat"
    assert negative["answer"]["enum"][0] == "yes - it is absent"
    assert "yes - clearly shown" not in negative["answer"]["enum"]
    # Inferred-relation answers are offered for actions and relations only.
    assert "no - not happening" not in first["properties"]["answer"]["enum"]
    assert "yes - implied by the scene" not in first["properties"]["answer"]["enum"]
    evidence = first["properties"]["evidence"]["pattern"]
    assert re.fullmatch(evidence, "The fox is orange, not red [left].")
    assert re.fullmatch(evidence, "Con cáo màu cam.")
    for rejected in ('ends "early', "back\\slash", "two\nlines", "x" * 401, ""):
        assert not re.fullmatch(evidence, rejected)


def test_action_kinds_keep_the_inferred_relation_answers() -> None:
    prompt = "a fox jumping"
    # Model-authored v3 items: atomic exact quotes; the event states its one entity participant.
    trusted = model_ledger(
        prompt,
        [
            model_item(prompt, "a fox", "entity"),
            model_item(prompt, "fox jumping", "event", depends_on=[0]),
        ],
    )
    assert trusted.status is LedgerStatus.COMPLETE
    kinds = {item.text: index for index, item in enumerate(trusted.requirements)}
    schema = _schema(trusted)["properties"]
    event_answers = schema[f"r{kinds['fox jumping']}"]["properties"]["answer"]["enum"]
    entity_answers = schema[f"r{kinds['a fox']}"]["properties"]["answer"]["enum"]
    for answer in ("no - not happening", "yes - implied by the scene"):
        assert answer in event_answers
        assert answer not in entity_answers


def test_parsing_maps_plain_answers_to_contract_pairs_and_rejects_drift() -> None:
    trusted = ledger()
    verdicts = _parse(
        trusted,
        observations(
            "yes - clearly shown",
            "yes - clearly shown",
            "yes - it is absent",
            "no - shown but different",
        ),
    )
    assert [(item.status, item.observation_type) for item in verdicts] == [
        (RequirementStatus.SATISFIED, ObservationType.VISIBLE),
        (RequirementStatus.SATISFIED, ObservationType.VISIBLE),
        (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED),
        (RequirementStatus.VIOLATED, ObservationType.VISIBLE),
    ]
    wrong_answer = observations(
        "yes - clearly shown", "yes - clearly shown", "yes - clearly shown", "no - missing"
    )
    with pytest.raises(ObservationAuditError, match="not allowed"):
        _parse(trusted, wrong_answer)
    drifted = observations(
        "yes - clearly shown", "yes - clearly shown", "yes - it is absent", "no - missing"
    )
    drifted["r3"]["requirement"] = "daylight"
    with pytest.raises(ObservationAuditError, match="restate"):
        _parse(trusted, drifted)
    with pytest.raises(ObservationAuditError, match="keys"):
        _parse(trusted, {"r0": drifted["r0"]})


def _verdicts(*pairs: tuple[RequirementStatus, ObservationType]) -> tuple[ObservationVerdict, ...]:
    return tuple(ObservationVerdict(status, observation, "Seen.") for status, observation in pairs)


SAT = (RequirementStatus.SATISFIED, ObservationType.VISIBLE)
ABSENT = (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED)
WRONG = (RequirementStatus.VIOLATED, ObservationType.VISIBLE)
HIDDEN = (RequirementStatus.UNVERIFIABLE, ObservationType.OCCLUDED)


def test_all_satisfied_assembles_a_valid_no_op() -> None:
    trusted = ledger()
    plan = validate(
        assemble_audit_plan(ledger=trusted, verdicts=_verdicts(SAT, SAT, ABSENT, SAT)), trusted
    )

    assert plan.recommendation is Recommendation.UNCHANGED
    assert not plan.edits and not plan.regions
    assert OBSERVATION_AUDIT_REVISION in plan.coverage_notes
    assert [item.id for item in plan.requirements] == [item.id for item in trusted.requirements]
    assert reconcile_audit_plan(trusted, plan).outcome is ReconciliationOutcome.NO_OP


def test_unverifiable_evidence_assembles_a_review_plan() -> None:
    trusted = ledger()
    plan = validate(
        assemble_audit_plan(ledger=trusted, verdicts=_verdicts(SAT, HIDDEN, ABSENT, SAT)), trusted
    )

    assert plan.recommendation is Recommendation.REVIEW
    assert reconcile_audit_plan(trusted, plan).outcome is ReconciliationOutcome.NEEDS_REVIEW


def test_whole_image_and_existing_object_proposals_become_bound_edits() -> None:
    trusted = ledger()
    verdicts = _verdicts(WRONG, SAT, ABSENT, WRONG)
    proposals = {
        0: EditProposal("existing_object", "fox", None, "Make the fox red."),
        3: EditProposal("whole_image", "scene", None, "Change the lighting to twilight."),
    }
    proposals[0] = EditProposal(
        "existing_object",
        "fox",
        parse_operation("attribute"),
        "Make the fox red.",
        selection=RegionSelection.ONE,
    )
    plan = validate(
        assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals), trusted
    )

    assert plan.recommendation is Recommendation.EDIT
    assert {region.kind.value for region in plan.regions} == {"global", "existing"}
    existing = next(region for region in plan.regions if region.kind.value == "existing")
    assert existing.sam_text == "fox" and existing.selection is RegionSelection.ONE
    assert all(edit.preserve_content == ("fox",) for edit in plan.edits)
    reconciliation = reconcile_audit_plan(trusted, plan)
    assert reconciliation.outcome is ReconciliationOutcome.EDIT
    assert reconciliation.edit_authorized


def parse_operation(value: str) -> Any:
    from image_correction.audit_plan import EditOperationKind

    return EditOperationKind(value)


@pytest.mark.parametrize("scope", ["add_missing_object", "needs_human"])
def test_unsupported_scopes_become_explicit_review(scope: str) -> None:
    trusted = ledger()
    verdicts = _verdicts(SAT, SAT, ABSENT, WRONG)
    proposals = {3: EditProposal(scope, "scene", None, "Do something.")}  # type: ignore[arg-type]
    plan = validate(
        assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals), trusted
    )

    assert plan.recommendation is Recommendation.REVIEW
    assert plan.open_questions and not plan.edits


def test_already_ok_second_look_records_satisfied_and_no_edit() -> None:
    trusted = ledger()
    verdicts = _verdicts(SAT, SAT, ABSENT, WRONG)
    proposals = {3: EditProposal("already_ok", "scene", None, "No change needed.")}
    plan = validate(
        assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals), trusted
    )

    assert plan.recommendation is Recommendation.UNCHANGED
    assert plan.requirements[3].status is RequirementStatus.SATISFIED
    assert plan.requirements[3].evidence.startswith("Re-checked")


def test_edit_schema_and_parser_follow_global_edit_policy() -> None:
    trusted = ledger(tagged=True)
    allowed = edit_schema(trusted, (3,), policy())
    denied = edit_schema(trusted, (3,), policy(allow_global_edit=False))
    assert "whole_image" in allowed["properties"]["r3"]["properties"]["action"]["enum"]
    assert "whole_image" not in denied["properties"]["r3"]["properties"]["action"]["enum"]
    assert "selection" not in allowed["properties"]["r3"]["required"]
    assert allowed["properties"]["r3"]["properties"]["requirement"]["const"] == "twilight"
    reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
        }
    }
    assert parse_edit_proposals(trusted, reply, (3,), policy())[3].operation.value == "global"
    with pytest.raises(ObservationAuditError, match="global_edit_not_permitted"):
        parse_edit_proposals(trusted, reply, (3,), policy(allow_global_edit=False))
    reply["r3"]["action"] = "existing_object:none"
    with pytest.raises(ObservationAuditError, match="operation"):
        parse_edit_proposals(trusted, reply, (3,), policy())
    with pytest.raises(ObservationAuditError):
        edit_schema(trusted, (), policy())


def test_existing_object_scope_requires_a_known_operation_in_the_wire_action() -> None:
    trusted = ledger(tagged=True)
    fox_id = trusted.requirements[1].id
    schema = edit_schema(trusted, (0,), policy())
    action = schema["properties"]["r0"]["properties"]["action"]["enum"]
    assert "existing_object" not in action
    assert "existing_object:attribute" in action
    assert schema["properties"]["r0"]["properties"]["target"] == {
        "type": "string",
        "const": "fox",
    }
    row = {
        "requirement": schema["properties"]["r0"]["properties"]["requirement"]["const"],
        "instruction": "Change the animal's coat to red.",
        "action": "existing_object",
        "target": "fox",
        "target_requirement_id": fox_id,
        "selection": "one",
    }
    with pytest.raises(ObservationAuditError, match="operation"):
        parse_edit_proposals(trusted, {"r0": row}, (0,), policy())
    row["action"] = "existing_object:attribute"
    proposals = parse_edit_proposals(trusted, {"r0": row}, (0,), policy())
    assert proposals[0].operation is not None and proposals[0].operation.value == "attribute"


def test_preservation_goals_use_satisfied_positive_requirements_or_a_fixed_fallback() -> None:
    trusted = ledger()
    assert preservation_goals(trusted, _verdicts(WRONG, SAT, ABSENT, WRONG)) == ("fox",)
    assert preservation_goals(trusted, _verdicts(WRONG, WRONG, WRONG, WRONG)) == (
        "all image content that the change instruction does not name",
    )


class ScriptedTransport:
    def __init__(self, contents: list[str]) -> None:
        self.contents = deque(contents)
        self.calls: list[dict[str, Any]] = []

    def create_completion(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return response(self.contents.popleft())

    def close(self) -> None:
        return None


def _service(root: Path, transport: ScriptedTransport, protocol: str) -> QwenAuditService:
    @contextmanager
    def client_context() -> Iterator[QwenClient]:
        with QwenClient(
            project_root=root,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1", expected_model="qwen35-2b"
            ),
            transport=transport,
        ) as client:
            yield client

    return QwenAuditService(
        paths=ProjectPaths(root),
        renderer=VlmPromptRenderer(Path(__file__).resolve().parents[2]),
        client_context=client_context,
        protocol=protocol,  # type: ignore[arg-type]
        not_applicable_kinds=(
            COMMITTED_AUDIT_NA_KINDS if protocol == "observation_first_v1" else None
        ),
    )


def _invocation(
    root: Path, trusted: RequirementLedger | None, name: str = "observation-audit"
) -> AuditInvocation:
    request, source = request_and_source(root, name)
    request = request.model_copy(
        update={"original_prompt": PROMPT, "policy": policy(max_extra_vlm_calls=0)}
    )
    return AuditInvocation(
        request=request,
        source_image=source,
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        trusted_requirement_ledger=trusted,
    )


def test_service_runs_verdict_then_edit_call_and_binds_receipt(project_tmp: Path) -> None:
    trusted = ledger(tagged=True)
    edit_reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
        }
    }
    transport = ScriptedTransport(
        [
            json.dumps(
                observations(
                    "yes - clearly shown",
                    "yes - clearly shown",
                    "yes - it is absent",
                    "no - shown but different",
                )
            ),
            json.dumps(edit_reply),
        ]
    )
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation(project_tmp, trusted)
    )

    assert len(transport.calls) == 2
    assert transport.calls[0]["response_schema"] == _schema(trusted)
    assert transport.calls[1]["response_schema"]["required"] == ["r3"]
    # Qwen route label: the verdict call says V02, the edit call keeps V01 (the wire text).
    verdict_wire, edit_wire = (str(call["messages"]) for call in transport.calls)
    assert OBSERVATION_AUDIT_OBSERVE_REVISION in verdict_wire
    assert OBSERVATION_AUDIT_REVISION not in verdict_wire
    assert OBSERVATION_AUDIT_REVISION in edit_wire
    assert OBSERVATION_AUDIT_OBSERVE_REVISION not in edit_wire
    assert execution.plan.recommendation is Recommendation.EDIT
    assert execution.reconciliation is not None and execution.reconciliation.edit_authorized
    assert len(execution.raw_response_artifacts) == 2
    assert execution.qwen_live_receipt is not None
    assert (
        execution.qwen_live_receipt.response_sha256 == execution.raw_response_artifacts[-1].sha256
    )


def test_service_skips_the_edit_call_when_everything_is_satisfied(project_tmp: Path) -> None:
    transport = ScriptedTransport(
        [
            json.dumps(
                observations(
                    "yes - clearly shown",
                    "yes - clearly shown",
                    "yes - it is absent",
                    "yes - clearly shown",
                )
            )
        ]
    )
    execution = _service(project_tmp, transport, "observation_first_v1").audit(
        _invocation(project_tmp, ledger())
    )

    assert len(transport.calls) == 1
    assert execution.plan.recommendation is Recommendation.UNCHANGED


def test_identical_replies_for_two_jobs_are_both_retained(project_tmp: Path) -> None:
    # Greedy decoding reproduces the same reply for the same prompt and image; the
    # shared artifact registry must still accept it for a second job.
    reply = json.dumps(
        observations(
            "yes - clearly shown",
            "yes - clearly shown",
            "yes - it is absent",
            "yes - clearly shown",
        )
    )
    service = _service(project_tmp, ScriptedTransport([reply, reply]), "observation_first_v1")

    first = service.audit(_invocation(project_tmp, ledger(), "observation-audit-a"))
    second = service.audit(_invocation(project_tmp, ledger(), "observation-audit-b"))

    assert first.raw_response_artifacts[0].sha256 == second.raw_response_artifacts[0].sha256
    assert (
        first.raw_response_artifacts[0].artifact_id != second.raw_response_artifacts[0].artifact_id
    )


def test_service_retains_raw_reply_when_verdict_is_invalid(project_tmp: Path) -> None:
    bad = observations("yes - clearly shown", "yes - clearly shown", "yes - it is absent", "x")
    transport = ScriptedTransport([json.dumps(bad)])
    with pytest.raises(AuditExecutionError) as error:
        _service(project_tmp, transport, "observation_first_v1").audit(
            _invocation(project_tmp, ledger())
        )
    assert error.value.code == "response_validation_failed"
    assert len(error.value.artifacts) == 1


def test_observation_protocol_requires_a_trusted_ledger_and_known_protocol(
    project_tmp: Path,
) -> None:
    transport = ScriptedTransport([])
    with pytest.raises(AuditExecutionError) as error:
        _service(project_tmp, transport, "observation_first_v1").audit(
            _invocation(project_tmp, None)
        )
    assert error.value.code == "observation-audit-requires-ledger"
    assert transport.calls == []
    with pytest.raises(ValueError, match="protocol"):
        _service(project_tmp, transport, "free_form")


def test_an_item_the_model_does_not_declare_atomic_is_refused_by_the_schema() -> None:
    prompt = "a fox jumping"
    # tasks/archive/closed-20261231/R3_AUDIT_FIX_A2_TASK.md:165-169, decision 630: the model
    # declares atomicity.
    items = [
        model_item(prompt, "a fox", "entity"),
        model_item(prompt, "fox jumping", "event", depends_on=[0]),
    ]
    assert _schema(model_ledger(prompt, items))["required"] == ["r0", "r1"]
    items[1]["atomic"] = False
    refused = model_ledger(prompt, items)
    assert refused.status is not LedgerStatus.COMPLETE
    assert [item.code for item in refused.diagnostics] == ["planner_segment_not_atomic"]
    with pytest.raises(ObservationAuditError, match="requires a complete ledger"):
        _schema(refused)


def test_deployed_threshold_refuses_uncovered_prompt_unit() -> None:
    from image_correction.requirement_ledger import CoverageVerdict

    complete = ledger()
    assert complete.coverage_verdict is CoverageVerdict.TRUSTED
    # A2: coverage is the model's own claim, never inferred from uncovered words. The model that
    # leaves "spoon" out says so (coverage_complete false), and only then is the ledger refused.
    omitted = ledger(PROMPT + ", spoon", coverage_complete=False)
    assert omitted.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert [item.code for item in omitted.diagnostics] == ["planner_segment_uncovered"]
    with pytest.raises(ObservationAuditError, match="requires a complete ledger"):
        _schema(omitted)


def _fielded_add_ledger(
    prompt: str,
    items: list[dict[str, Any]],
    *,
    edit_instruction: bool = True,
    contract_version: str = "5",
    non_visual: list[dict[str, Any]] | None = None,
    stage_count_review: bool = False,
) -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="add-target-test",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload_dict: dict[str, Any] = {
        "contract_version": contract_version,
        "coverage_complete": True,
        "source_selectors": [],
        "requirements": items,
    }
    if contract_version == "6":
        payload_dict.update(
            {
                "stage": "requirement_planning",
                "language": ["en"],
                "clarification": {
                    "interpretation": "none",
                    "question": "No clarification needed.",
                },
                "non_visual": non_visual or [],
            }
        )
        payload = decode_planner_reply(payload_dict, "v16")
    else:
        payload = RequirementPlannerPayload.model_validate(payload_dict)
    built = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=edit_instruction,
        order_verdicts=None,
        stage_count_review=stage_count_review,
    )
    source_spans = (
        tuple(
            (row.source.start, row.source.end)
            if row.source.start is not None and row.source.end is not None
            else None
            for row in built.requirements
        )
        if contract_version == "6"
        else None
    )
    return attach_language_record(
        built, payload, original, max_quote_characters=128, source_spans=source_spans
    )


def test_plain_noun_object_add_pins_target_const_and_rejects_drifted_targets() -> None:
    prompt = "Add a small potted plant on the windowsill"
    built = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "small potted plant",
                "atomic": True,
                "change_kind": "object_add",
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "kind": "event",
                "excerpt": "Add",
                "atomic": True,
                "change_kind": "object_add",
                "depends_on": [0],
                "negative_target": "none",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "small",
                "atomic": True,
                "change_kind": "attribute",
                "depends_on": [0],
                "negative_target": "none",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "windowsill",
                "atomic": True,
                "change_kind": "layout",
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "on the windowsill",
                "atomic": True,
                "change_kind": "object_add",
                "depends_on": [0, 3],
                "negative_target": "none",
                "polarity": "affirmative",
            },
        ],
    )
    by_text = {row.text: index for index, row in enumerate(built.requirements)}
    entity_idx = by_text["small potted plant"]
    event_idx = by_text["Add"]
    attr_idx = by_text["small"]
    rel_idx = by_text["on the windowsill"]
    host_idx = by_text["windowsill"]
    entity_id = built.requirements[entity_idx].id

    violated = (entity_idx, event_idx, attr_idx, rel_idx, host_idx)
    schema = edit_schema(built, violated, policy())
    props = schema["properties"]
    for idx in (entity_idx, event_idx, attr_idx):
        row_schema = props[f"r{idx}"]["properties"]
        assert row_schema["action"]["enum"] == ["add_missing_object", "needs_human"]
        assert row_schema["target_requirement_id"]["const"] == entity_id
        assert row_schema["target"] == {"type": "string", "const": "small potted plant"}

    # Relation with two dependencies and unpinned host without intent keep unpinned target.
    assert "const" not in props[f"r{rel_idx}"]["properties"]["target"]
    assert "const" not in props[f"r{host_idx}"]["properties"]["target"]
    assert props[f"r{host_idx}"]["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
    assert "selection" not in props[f"r{host_idx}"]["required"]
    assert "target_requirement_id" not in props[f"r{host_idx}"]["required"]

    valid_reply = {
        f"r{entity_idx}": {
            "requirement": "small potted plant",
            "instruction": "Add a small potted plant on the windowsill.",
            "action": "add_missing_object",
            "target": "small potted plant",
            "target_requirement_id": entity_id,
        },
        f"r{event_idx}": {
            "requirement": "Add",
            "instruction": "Add a small potted plant on the windowsill.",
            "action": "add_missing_object",
            "target": "small potted plant",
            "target_requirement_id": entity_id,
        },
        f"r{attr_idx}": {
            "requirement": "small",
            "instruction": "Add a small potted plant on the windowsill.",
            "action": "needs_human",
            "target": "small potted plant",
            "target_requirement_id": entity_id,
        },
        f"r{rel_idx}": {
            "requirement": "on the windowsill",
            "instruction": "Add a small potted plant on the windowsill.",
            "action": "add_missing_object",
            "target": "small potted plant",
        },
        f"r{host_idx}": {
            "requirement": "windowsill",
            "instruction": "Keep the windowsill.",
            "action": "already_ok",
            "target": "windowsill",
        },
    }
    parsed = parse_edit_proposals(built, valid_reply, violated, policy())
    assert parsed[entity_idx].target == "small potted plant"
    assert parsed[attr_idx].scope == "needs_human"

    for idx in (entity_idx, event_idx, attr_idx):
        for bad_target in ("windowsill", "background"):
            drifted = {
                **valid_reply,
                f"r{idx}": {**valid_reply[f"r{idx}"], "target": bad_target},
            }
            with pytest.raises(ObservationAuditError, match="different target entity"):
                parse_edit_proposals(built, drifted, violated, policy())


@pytest.mark.parametrize("plain_flag", [False, None])
def test_non_plain_noun_or_untyped_rows_preserve_unpinned_target_and_existing_actions(
    plain_flag: bool | None,
) -> None:
    prompt = "a detailed compound noun object"
    item: dict[str, Any] = {
        "segment": 0,
        "kind": "entity",
        "excerpt": prompt,
        "atomic": True,
        "change_kind": "object_add",
        "polarity": "affirmative",
    }
    if plain_flag is not None:
        item["plain_noun_phrase"] = plain_flag
    non_plain = _fielded_add_ledger(prompt, [item])
    schema_non_plain = edit_schema(non_plain, (0,), policy())["properties"]["r0"]["properties"]
    assert "const" not in schema_non_plain["target"]
    reply = {
        "r0": {
            "requirement": prompt,
            "instruction": "Add the object.",
            "action": "add_missing_object",
            "target": "background",
            "target_requirement_id": non_plain.requirements[0].id,
        }
    }
    assert parse_edit_proposals(non_plain, reply, (0,), policy())[0].target == "background"

    # Untyped (intent is None) entity marked plain_noun_phrase=True restricts to non-edit actions
    # and never exposes existing_object:* without target_requirement_id.
    untyped = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": prompt,
                "atomic": True,
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            }
        ],
    )
    untyped_schema = edit_schema(untyped, (0,), policy())["properties"]["r0"]
    assert untyped_schema["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
    assert "selection" not in untyped_schema["required"]
    assert "target_requirement_id" not in untyped_schema["required"]
    assert "const" not in untyped_schema["properties"]["target"]
    untyped_reply = {
        "r0": {
            "requirement": prompt,
            "instruction": "Needs human review.",
            "action": "needs_human",
            "target": "background",
        }
    }
    parsed_untyped = parse_edit_proposals(untyped, untyped_reply, (0,), policy())
    assert parsed_untyped[0].scope == "needs_human" and parsed_untyped[0].target == "background"
    forged_untyped = {"r0": {**untyped_reply["r0"], "action": "existing_object:attribute"}}
    with pytest.raises(ObservationAuditError, match="conflicts with trusted"):
        parse_edit_proposals(untyped, forged_untyped, (0,), policy())


def test_long_plain_noun_entity_over_target_limit_is_not_pinned_contradictorily() -> None:
    prompt = "x" * (MAX_TARGET_CHARACTERS + 1)
    built = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": prompt,
                "atomic": True,
                "change_kind": "object_add",
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            }
        ],
    )
    target_schema = edit_schema(built, (0,), policy())["properties"]["r0"]["properties"]["target"]
    assert "const" not in target_schema and target_schema["maxLength"] == MAX_TARGET_CHARACTERS
    reply = {
        "r0": {
            "requirement": prompt,
            "instruction": "Add the object.",
            "action": "add_missing_object",
            "target": "short object",
            "target_requirement_id": built.requirements[0].id,
        }
    }
    assert parse_edit_proposals(built, reply, (0,), policy())[0].target == "short object"


def test_replacement_destination_plain_noun_object_add_keeps_unpinned_target() -> None:
    prompt = "Replace the dog with a cat"
    built = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "dog",
                "atomic": True,
                "change_kind": "object_replace",
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "cat",
                "atomic": True,
                "change_kind": "object_add",
                "polarity": "affirmative",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "with",
                "atomic": True,
                "change_kind": "object_replace",
                "depends_on": [0, 1],
                "negative_target": "none",
                "polarity": "affirmative",
            },
        ],
    )
    dog_idx = next(i for i, row in enumerate(built.requirements) if row.text == "dog")
    cat_idx = next(i for i, row in enumerate(built.requirements) if row.text == "cat")
    cat_schema = edit_schema(built, (cat_idx,), policy())["properties"][f"r{cat_idx}"]
    assert cat_schema["properties"]["action"]["enum"] == ["existing_object:replace", "needs_human"]
    assert (
        cat_schema["properties"]["target_requirement_id"]["const"] == built.requirements[dog_idx].id
    )
    assert "const" not in cat_schema["properties"]["target"]
    assert "selection" in cat_schema["required"]
    reply = {
        f"r{cat_idx}": {
            "requirement": "cat",
            "instruction": "Replace the dog with a cat.",
            "action": "existing_object:replace",
            "target": "dog",
            "target_requirement_id": built.requirements[dog_idx].id,
            "selection": "one",
        }
    }
    parsed = parse_edit_proposals(built, reply, (cat_idx,), policy())
    assert parsed[cat_idx].operation is not None and parsed[cat_idx].operation.value == "replace"
    assert parsed[cat_idx].target == "dog"


def test_placement_reply_failures_are_not_recorded_as_placement_transport_refused(
    project_tmp: Path,
) -> None:
    service = _service(project_tmp, ScriptedTransport([]), "observation_first_v1")

    class _FailingClient:
        def __init__(self, code: str) -> None:
            self._code = code

        def request_validated(self, **_kwargs: Any) -> Any:
            raise QwenClientError(self._code, f"failure:{self._code}")

    for reply_code in sorted(_PLACEMENT_REPLY_FAILURES):
        with (
            collect_edit_provider_failures() as failures,
            pytest.raises(QwenClientError) as caught,
        ):
            service._ask(_FailingClient(reply_code), STAGE_PLACEMENT)  # type: ignore[arg-type]
        assert caught.value.code == reply_code
        assert failures == []

    with (
        collect_edit_provider_failures() as edit_failures,
        pytest.raises(QwenClientError),
    ):
        service._ask(
            _FailingClient("request_failed"),  # type: ignore[arg-type]
            STAGE_EDIT_PROPOSALS,
        )
    assert edit_failures == []

    with (
        collect_edit_provider_failures() as transport_failures,
        pytest.raises(QwenClientError) as caught_transport,
    ):
        service._ask(_FailingClient("request_failed"), STAGE_PLACEMENT)  # type: ignore[arg-type]
    assert caught_transport.value.code == "request_failed"
    assert len(transport_failures) == 1
    assert transport_failures[0].reason == "placement_transport_refused"
    assert transport_failures[0].role == "placement"
    assert transport_failures[0].phase == "placement"


def test_relation_only_object_add_pins_subject_target_and_resolves_satisfied_host() -> None:
    prompt = "Add a small potted plant on the windowsill."
    limits = PlacementLimits(
        max_placements_per_audit=1,
        min_box_area_fraction=0.002,
        max_box_area_fraction=0.25,
        max_occlusion_fraction=0.3,
        min_host_contact_fraction=0.2,
        host_match_min_iou=0.9,
        max_adjacency_gap_fraction=0.05,
        max_instance_scale_ratio=3.0,
        max_schema_repairs=1,
        request_timeout_seconds=30.0,
        max_placement_context_bytes=4096,
        automatic=True,
        ordinal_requests=True,
    )
    items = [
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "a small potted plant",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "Add ",
            "right_context": " on",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "relation",
            "excerpt": "on the windowsill",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "plant ",
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "relation_type": "on",
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "the windowsill",
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": "on ",
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
    ]
    nv = [
        {"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " a small"},
        {"segment": 0, "excerpt": ".", "left_context": "windowsill", "right_context": ""},
    ]
    built = _fielded_add_ledger(prompt, items, contract_version="6", non_visual=nv)
    by_text = {row.text: index for index, row in enumerate(built.requirements)}
    plant_idx = by_text["a small potted plant"]
    rel_idx = by_text["on the windowsill"]
    host_idx = by_text["the windowsill"]
    plant_id = built.requirements[plant_idx].id
    edit_policy = policy(allow_global_edit=False, placement_approval="approved_scope")

    schema = edit_schema(built, (rel_idx,), edit_policy)
    rel_schema = schema["properties"][f"r{rel_idx}"]["properties"]
    assert rel_schema["action"]["enum"] == ["add_missing_object", "needs_human"]
    assert rel_schema["target_requirement_id"]["const"] == plant_id
    assert rel_schema["target"] == {"type": "string", "const": "a small potted plant"}

    for bad_target in ("white windowsill beneath the kitchen window", "the windowsill"):
        drifted = {
            f"r{rel_idx}": {
                "requirement": "on the windowsill",
                "instruction": "Add a small potted plant on the windowsill.",
                "action": "add_missing_object",
                "target": bad_target,
                "target_requirement_id": plant_id,
            }
        }
        with pytest.raises(ObservationAuditError, match="different target entity"):
            parse_edit_proposals(built, drifted, (rel_idx,), edit_policy)

    pinned_reply = {
        f"r{rel_idx}": {
            "requirement": "on the windowsill",
            "instruction": "Add a small potted plant on the windowsill.",
            "action": "add_missing_object",
            "target": "a small potted plant",
            "target_requirement_id": plant_id,
        }
    }
    parsed = parse_edit_proposals(built, pinned_reply, (rel_idx,), edit_policy)
    assert parsed[rel_idx].target == "a small potted plant"

    verdict_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == rel_idx else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == rel_idx else ObservationType.VISIBLE,
            "Host windowsill visible." if i == host_idx else "Checked.",
        )
        for i in range(len(built.requirements))
    )
    pinned_plan = placement_proposal_groups(
        ledger=built, verdicts=verdict_tuple, proposals=parsed, policy=edit_policy, limits=limits
    )
    assert not pinned_plan.failures
    (group,) = pinned_plan.groups
    assert (group.target, group.relation, group.anchor_name) == (
        "a small potted plant",
        "on",
        "the windowsill",
    )
    assert group.keep_indices == (host_idx,)

    # Direct host-named proposal resolves to the subject when host is SAT.
    host_named = {
        rel_idx: EditProposal(
            "add_missing_object",
            "the windowsill",
            None,
            "Place a small potted plant on the windowsill.",
        )
    }
    resolved_plan = placement_proposal_groups(
        ledger=built,
        verdicts=verdict_tuple,
        proposals=host_named,
        policy=edit_policy,
        limits=limits,
    )
    assert not resolved_plan.failures and resolved_plan.groups[0].target == "a small potted plant"

    unplaced = assemble_audit_plan(
        ledger=built,
        verdicts=verdict_tuple,
        proposals=parsed,
        placements=PlacementOutcome(failures={rel_idx: PlacementCode.NOT_PERMITTED}),
        original_prompt=prompt,
    )
    assert unplaced["requirements"][host_idx]["status"] == "satisfied"
    assert unplaced["requirements"][host_idx]["evidence"] == "Host windowsill visible."

    # Without plain-noun subject confirmation, naming the satisfied host fails closed.
    non_plain_items = [dict(entry) for entry in items]
    non_plain_items[0]["plain_noun_phrase"] = False
    non_plain_built = _fielded_add_ledger(
        prompt, non_plain_items, contract_version="6", non_visual=nv
    )
    ambiguous_plan = placement_proposal_groups(
        ledger=non_plain_built,
        verdicts=verdict_tuple,
        proposals=host_named,
        policy=edit_policy,
        limits=limits,
    )
    assert not ambiguous_plan.groups
    assert ambiguous_plan.failures[rel_idx] is PlacementCode.TARGET_AMBIGUOUS


def test_row_actions_constrain_global_negative_and_edit_non_add_entities() -> None:
    edit_prompt = "Add a bowl, no hat, keep the woman in twilight"
    edit_items = [
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "bowl",
            "atomic": True,
            "change_kind": "object_add",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "hat",
            "atomic": True,
            "change_kind": "attribute",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "no hat",
            "atomic": True,
            "change_kind": "attribute",
            "depends_on": [1],
            "negative_target": 1,
            "requested_edit": False,
            "negation_quote": "no hat",
            "polarity": "negative",
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "the woman",
            "atomic": True,
            "change_kind": "identity",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "global",
            "excerpt": "in twilight",
            "atomic": True,
            "change_kind": "background",
            "polarity": "affirmative",
        },
    ]
    edit_ledger = _fielded_add_ledger(edit_prompt, edit_items)
    e_by = {(r.text, r.kind): idx for idx, r in enumerate(edit_ledger.requirements)}
    bowl_idx = e_by[("bowl", RequirementKind.ENTITY)]
    woman_idx = e_by[("the woman", RequirementKind.ENTITY)]
    neg_idx = e_by[("no hat", RequirementKind.NEGATIVE)]
    global_idx = e_by[("in twilight", RequirementKind.GLOBAL)]

    denied = edit_schema(
        edit_ledger,
        (bowl_idx, woman_idx, neg_idx, global_idx),
        policy(allow_global_edit=False),
    )["properties"]
    assert denied[f"r{bowl_idx}"]["properties"]["action"]["enum"] == [
        "add_missing_object",
        "needs_human",
    ]
    woman_actions = denied[f"r{woman_idx}"]["properties"]["action"]["enum"]
    assert woman_actions == ["needs_human", "already_ok"]
    assert "selection" not in denied[f"r{woman_idx}"]["required"]

    neg_actions = denied[f"r{neg_idx}"]["properties"]["action"]["enum"]
    assert neg_actions == ["needs_human", "already_ok"]

    global_denied_actions = denied[f"r{global_idx}"]["properties"]["action"]["enum"]
    assert global_denied_actions == ["needs_human", "already_ok"]
    assert "selection" not in denied[f"r{global_idx}"]["required"]

    allowed = edit_schema(edit_ledger, (global_idx,), policy(allow_global_edit=True))["properties"]
    global_allowed_actions = allowed[f"r{global_idx}"]["properties"]["action"]["enum"]
    assert "add_missing_object" not in global_allowed_actions
    assert "existing_object:attribute" not in global_allowed_actions
    assert "whole_image" in global_allowed_actions
    assert {"needs_human", "already_ok"} <= set(global_allowed_actions)
    assert "selection" not in allowed[f"r{global_idx}"]["required"]

    # Non-edit generation ledgers (edit_job is None) keep add_missing_object on object_add ENTITY
    # rows and close unbindable / unflagged / disallowed rows safely.
    gen_ledger = _fielded_add_ledger(edit_prompt, edit_items, edit_instruction=False)
    assert edit_ledger.edit_job == "edit-v1" and gen_ledger.edit_job is None
    gen_bowl_idx = next(i for i, r in enumerate(gen_ledger.requirements) if r.text == "bowl")
    gen_woman_idx = next(i for i, r in enumerate(gen_ledger.requirements) if r.text == "the woman")
    gen_neg_idx = next(
        i for i, r in enumerate(gen_ledger.requirements) if r.kind is RequirementKind.NEGATIVE
    )
    gen_global_idx = next(
        i for i, r in enumerate(gen_ledger.requirements) if r.kind is RequirementKind.GLOBAL
    )
    gen_props = edit_schema(
        gen_ledger,
        (gen_bowl_idx, gen_woman_idx, gen_neg_idx, gen_global_idx),
        policy(allow_global_edit=False),
    )["properties"]
    assert gen_props[f"r{gen_bowl_idx}"]["properties"]["action"]["enum"] == [
        "add_missing_object",
        "needs_human",
    ]
    assert gen_props[f"r{gen_woman_idx}"]["properties"]["action"]["enum"] == [
        "needs_human",
        "already_ok",
    ]
    assert gen_props[f"r{gen_neg_idx}"]["properties"]["action"]["enum"] == [
        "needs_human",
        "already_ok",
    ]
    assert gen_props[f"r{gen_global_idx}"]["properties"]["action"]["enum"] == [
        "needs_human",
        "already_ok",
    ]


def test_audit_counts_authorized_allows_unplaced_add_counts_and_keeps_remove_gate() -> None:
    prompt = "Add two cats"
    items = [
        {
            "segment": 0,
            "kind": "count",
            "excerpt": "two cats",
            "atomic": True,
            "change_kind": "count",
            "role": "final",
            "left_context": "Add ",
            "right_context": "",
            "depends_on": [1],
            "negative_target": "none",
            "requested_edit": False,
            "count_basis": "added",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "cats",
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "cats",
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": "two ",
            "right_context": "",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
    ]
    nv = [{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " two"}]
    built = _fielded_add_ledger(
        prompt, items, contract_version="6", non_visual=nv, stage_count_review=True
    )
    by_text = {row.text: index for index, row in enumerate(built.requirements)}
    cat_idx = by_text["cats"]
    cnt_idx = by_text["two cats"]
    cnt_id = built.requirements[cnt_idx].id
    assert built.bound_edit_counts

    verdict_tuple = tuple(
        ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Missing.")
        for _ in built.requirements
    )
    proposals = {
        cat_idx: EditProposal("add_missing_object", "cats", None, "Add two cats."),
        cnt_idx: EditProposal("add_missing_object", "cats", None, "Add two cats."),
    }

    refused_placement = PlacementOutcome(
        failures={
            cat_idx: PlacementCode.COUNT_VERDICT_REQUIRED,
            cnt_idx: PlacementCode.COUNT_VERDICT_REQUIRED,
        }
    )
    plan_refused = assemble_audit_plan(
        ledger=built,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=refused_placement,
        original_prompt=prompt,
        count_verdicts=(),
    )
    assert plan_refused["recommendation"] == "review"
    assert EDIT_COUNT_VERDICT_REQUIRED not in plan_refused["open_questions"]
    assert any(
        PlacementCode.COUNT_VERDICT_REQUIRED.value in question
        for question in plan_refused["open_questions"]
    )

    plan_unconfigured = assemble_audit_plan(
        ledger=built,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=None,
        original_prompt=prompt,
        count_verdicts=(),
    )
    assert plan_unconfigured["recommendation"] == "review"
    assert EDIT_COUNT_VERDICT_REQUIRED not in plan_unconfigured["open_questions"]
    assert any(
        PlacementCode.NOT_CONFIGURED.value in question
        for question in plan_unconfigured["open_questions"]
    )

    # Unplaced add_missing_object without bound_edit_counts also skips the REMOVE gate.
    without_claims = built.model_copy(update={"bound_edit_counts": ()})
    plan_no_claims = assemble_audit_plan(
        ledger=without_claims,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=None,
        original_prompt=prompt,
        count_verdicts=(),
    )
    assert EDIT_COUNT_VERDICT_REQUIRED not in plan_no_claims["open_questions"]

    # Fail-closed control: a REMOVE claim without a PromptCountVerdict keeps the REMOVE gate.
    remove_claim = BoundEditCount(
        requirement_id=cnt_id,
        target_ids=(built.requirements[cat_idx].id,),
        basis="removed",
        value=2,
        quantity_span=(4, 7),
        noun_span=(8, 12),
    )
    remove_ledger = built.model_copy(update={"bound_edit_counts": (remove_claim,)})
    plan_remove = assemble_audit_plan(
        ledger=remove_ledger,
        verdicts=verdict_tuple,
        proposals=proposals,
        placements=None,
        original_prompt=prompt,
        count_verdicts=(),
    )
    assert plan_remove["recommendation"] == "review"
    assert plan_remove["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]

    # Fail-closed F3 control: non-ADD proposals with non-"removed" BoundEditCount and no
    # remove_count / PromptCountVerdict must fail _audit_counts_authorized.
    total_claim = BoundEditCount(
        requirement_id=cnt_id,
        target_ids=(built.requirements[cat_idx].id,),
        basis="total",
        value=2,
        quantity_span=(4, 7),
        noun_span=(8, 12),
    )
    for checked_ledger in (built, built.model_copy(update={"bound_edit_counts": (total_claim,)})):
        for bad_proposals in (
            {
                cat_idx: EditProposal(
                    "existing_object",
                    "cats",
                    EditOperationKind.REMOVE,
                    "Remove cats.",
                    selection=RegionSelection.ONE,
                ),
                cnt_idx: EditProposal(
                    "existing_object",
                    "cats",
                    EditOperationKind.REMOVE,
                    "Remove cats.",
                    selection=RegionSelection.ONE,
                ),
            },
            {
                cat_idx: EditProposal(
                    "whole_image", "scene", EditOperationKind.GLOBAL, "Add two cats."
                ),
                cnt_idx: EditProposal(
                    "whole_image", "scene", EditOperationKind.GLOBAL, "Add two cats."
                ),
            },
        ):
            assert not _audit_counts_authorized(
                checked_ledger, (cat_idx, cnt_idx), bad_proposals, {}, prompt, ()
            )
            bad_plan = assemble_audit_plan(
                ledger=checked_ledger,
                verdicts=verdict_tuple,
                proposals=bad_proposals,
                placements=None,
                original_prompt=prompt,
                count_verdicts=(),
            )
            assert bad_plan["recommendation"] == "review"
            assert bad_plan["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]


@pytest.mark.parametrize(
    ("count_change_kind", "count_basis", "other_basis"),
    [
        ("count", "total", "added"),
        ("object_add", "total", "added"),
        ("object_add", "added", "total"),
    ],
)
def test_replacement_count_audit_requires_verdict_and_skips_remove_count(
    count_change_kind: str, count_basis: str, other_basis: str
) -> None:
    prompt = "Đổi bát mì trên bàn thành một bát phở bò."
    original = build_prompt_envelope(
        prompt_id="vn02-replace-count",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload_dict: dict[str, Any] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["vi"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
        "requirements": [
            {
                "segment": 0,
                "excerpt": "bát mì",
                "kind": "entity",
                "change_kind": "object_replace",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Đổi ",
                "right_context": " trên bàn thành một bát phở bò.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "bàn",
                "kind": "entity",
                "change_kind": "layout",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "trên ",
                "right_context": " thành một bát phở bò.",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "bát mì",
                "kind": "negative",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "Đổi ",
                "right_context": " trên bàn thành một bát phở bò.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "bát phở bò",
                "kind": "entity",
                "change_kind": "object_add",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "thành một ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "một bát phở bò",
                "kind": "count",
                "change_kind": count_change_kind,
                "atomic": True,
                "depends_on": [3],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "thành ",
                "right_context": ".",
                "role": "final",
                "count_basis": count_basis,
                "count_value": 1,
                "count_unit": "single",
                "count_quote": "một",
                "count_noun_quote": "bát phở bò",
            },
            {
                "segment": 0,
                "excerpt": "thành",
                "kind": "relation",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [0, 3],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "bàn ",
                "right_context": " một bát phở bò.",
                "role": "swap",
                "relation_type": "other",
                "relation_anchor": 3,
            },
            {
                "segment": 0,
                "excerpt": "Đổi",
                "kind": "event",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0, 2, 3, 5],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " bát mì trên bàn thành một bát phở bò.",
                "role": "command",
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "trên bàn",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
                "left_context": "bát mì ",
                "right_context": " thành một bát phở bò.",
            }
        ],
    }
    payload = decode_planner_reply(payload_dict, "v16")
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    built = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        analysis=analysis,
        stage_count_review=True,
    )
    trusted = attach_language_record(
        built, payload, original, max_quote_characters=128, source_spans=analysis.source_spans
    )
    src_idx = next(
        i
        for i, row in enumerate(trusted.requirements)
        if row.text == "bát mì" and row.kind is RequirementKind.ENTITY
    )
    anchor_idx = next(i for i, row in enumerate(trusted.requirements) if row.text == "bàn")
    neg_idx = next(
        i for i, row in enumerate(trusted.requirements) if row.kind is RequirementKind.NEGATIVE
    )
    dest_idx = next(i for i, row in enumerate(trusted.requirements) if row.text == "bát phở bò")
    cnt_idx = next(
        i for i, row in enumerate(trusted.requirements) if row.kind is RequirementKind.COUNT
    )
    rel_idx = next(
        i for i, row in enumerate(trusted.requirements) if row.kind is RequirementKind.RELATION
    )

    assert trusted.requirements[cnt_idx].id in ledger_count_readings(trusted)
    assert not remove_count_offered(trusted, cnt_idx, count_removal=True)
    assert not remove_count_offered(trusted, cnt_idx, count_removal=False)

    violated = (src_idx, neg_idx, dest_idx, cnt_idx, rel_idx)
    schema = edit_schema(trusted, violated, policy(), count_removal=True)["properties"]
    assert "remove_count" not in schema[f"r{cnt_idx}"]["required"]
    assert schema[f"r{cnt_idx}"]["properties"]["action"]["enum"] == [
        "existing_object:replace",
        "needs_human",
    ]

    src_id = trusted.requirements[src_idx].id
    proposal_reply = {
        f"r{idx}": {
            "requirement": schema[f"r{idx}"]["properties"]["requirement"]["const"],
            "instruction": "Replace the bowl of noodles with one bowl of beef pho.",
            "action": "existing_object:replace",
            "target": "bát mì",
            "target_requirement_id": src_id,
            "source_selector_box_xyxy_norm": [0.1, 0.1, 0.4, 0.4],
        }
        for idx in violated
    }
    parsed = parse_edit_proposals(trusted, proposal_reply, violated, policy(), count_removal=True)
    assert parsed[cnt_idx].operation is EditOperationKind.REPLACE
    assert parsed[cnt_idx].remove_count is None

    verdicts_by_idx = {
        src_idx: ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Noodles visible."
        ),
        anchor_idx: ObservationVerdict(
            RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Table visible."
        ),
        neg_idx: ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Noodles still present."
        ),
        dest_idx: ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Pho missing."
        ),
        cnt_idx: ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "One pho missing."
        ),
        rel_idx: ObservationVerdict(
            RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Swap pending."
        ),
    }
    verdict_tuple = tuple(verdicts_by_idx[i] for i in range(len(trusted.requirements)))

    qty_start = prompt.index("một")
    noun_start = prompt.index("bát phở bò")
    matching_verdict = PromptCountVerdict(
        prompt_sha256=trusted.original_prompt_sha256,
        target_ids=(trusted.requirements[dest_idx].id,),
        basis=count_basis,
        unit="single",
        value=1,
        value_high=None,
        quantity_span=(qty_start, qty_start + len("một")),
        noun_span=(noun_start, noun_start + len("bát phở bò")),
    )
    wrong_value_verdict = PromptCountVerdict(
        prompt_sha256=trusted.original_prompt_sha256,
        target_ids=(trusted.requirements[dest_idx].id,),
        basis=count_basis,
        unit="single",
        value=2,
        value_high=None,
        quantity_span=(qty_start, qty_start + len("một")),
        noun_span=(noun_start, noun_start + len("bát phở bò")),
    )
    wrong_span_verdict = PromptCountVerdict(
        prompt_sha256=trusted.original_prompt_sha256,
        target_ids=(trusted.requirements[dest_idx].id,),
        basis=count_basis,
        unit="single",
        value=1,
        value_high=None,
        quantity_span=(qty_start, qty_start + len("một")),
        noun_span=(noun_start, noun_start + 1),
    )
    wrong_basis_verdict = PromptCountVerdict(
        prompt_sha256=trusted.original_prompt_sha256,
        target_ids=(trusted.requirements[dest_idx].id,),
        basis=other_basis,
        unit="single",
        value=1,
        value_high=None,
        quantity_span=(qty_start, qty_start + len("một")),
        noun_span=(noun_start, noun_start + len("bát phở bò")),
    )

    for bad_verdicts in (
        (),
        (wrong_value_verdict,),
        (wrong_span_verdict,),
        (wrong_basis_verdict,),
    ):
        assert not _audit_counts_authorized(trusted, violated, parsed, {}, prompt, bad_verdicts)
        refused = assemble_audit_plan(
            ledger=trusted,
            verdicts=verdict_tuple,
            proposals=parsed,
            placements=None,
            original_prompt=prompt,
            count_verdicts=bad_verdicts,
        )
        assert refused["recommendation"] == "review"
        assert refused["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]

    assert _audit_counts_authorized(trusted, violated, parsed, {}, prompt, (matching_verdict,))
    accepted_plan = assemble_audit_plan(
        ledger=trusted,
        verdicts=verdict_tuple,
        proposals=parsed,
        placements=None,
        original_prompt=prompt,
        count_verdicts=(matching_verdict,),
    )
    assert accepted_plan["open_questions"] == []
    assert accepted_plan["recommendation"] == "edit"
    assert len(accepted_plan["edits"]) == 1
    assert accepted_plan["edits"][0]["operation"] == "replace"
    assert accepted_plan["edits"][0]["change_kind"] == "object_replace"
    assert accepted_plan["edits"][0]["replacement_source_id"] == src_id
    assert set(accepted_plan["edits"][0]["requirement_ids"]) == {
        trusted.requirements[idx].id for idx in violated
    }
    vn_grants = grants_from_pairs({(ChangeKind.OBJECT_REPLACE, ChangeScope.TARGET)})
    vn_gate = ChangeKindGate(
        requested=vn_grants,
        ceiling=vn_grants,
        requirement_kinds={row.id: row.change_kind for row in trusted.requirements},
        negative_requirement_ids=frozenset(
            row.id for row in trusted.requirements if row.kind is RequirementKind.NEGATIVE
        ),
        requested_edit_requirement_ids=frozenset(
            row.id for row in trusted.requirements if row.requested_edit
        ),
        replacement_source_ids={
            key: value for key, value in replacement_sources(trusted).items() if value is not None
        },
    )
    validated_vn = AuditPlan.validate_payload(
        accepted_plan,
        context=AuditPlanValidationContext(
            original_prompt=prompt, policy=policy(), change_kind_gate=vn_gate
        ),
    )
    validated_vn._prompt_count_authority = AuditCountAuthority(
        "vn02-replace-count",
        trusted.sha256,
        canonical_plan_sha256(validated_vn),
        "test-count-reader",
        "a" * 64,
        "b" * 64,
    )
    reconciled_vn = reconcile_audit_plan(trusted, validated_vn)
    assert reconciled_vn.outcome is ReconciliationOutcome.EDIT
    assert reconciled_vn.edit_authorized is True


def test_untagged_and_unflagged_rows_restrict_actions_and_refuse_invalid_edits() -> None:
    untagged = ledger(tagged=False).model_copy(update={"planner_payload_version": "5"})
    schema = edit_schema(untagged, (0, 1, 2, 3), policy())["properties"]
    for key in ("r0", "r1", "r2", "r3"):
        row_schema = schema[key]
        assert row_schema["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
        assert "target_requirement_id" not in row_schema["required"]
        assert "selection" not in row_schema["required"]

    # Unflagged negative (even when tagged object_remove on edit_instruction=True) restricts to
    # needs_human / already_ok and rejects forged edit actions.
    edit_neg_ledger = _fielded_add_ledger(
        "no hat",
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "hat",
                "atomic": True,
                "change_kind": "object_remove",
                "polarity": "negative",
            },
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "no hat",
                "atomic": True,
                "change_kind": "object_remove",
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": False,
                "negation_quote": "no hat",
                "polarity": "negative",
            },
        ],
        edit_instruction=True,
    )
    assert edit_neg_ledger.status is LedgerStatus.COMPLETE
    neg_idx = next(
        i
        for i, row in enumerate(edit_neg_ledger.requirements)
        if row.kind is RequirementKind.NEGATIVE
    )
    neg_schema = edit_schema(edit_neg_ledger, (neg_idx,), policy())["properties"][f"r{neg_idx}"]
    assert neg_schema["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
    assert "target_requirement_id" not in neg_schema["required"]
    assert "selection" not in neg_schema["required"]
    for bad_action in ("existing_object:remove", "existing_object:attribute", "add_missing_object"):
        bad_reply = {
            f"r{neg_idx}": {
                "requirement": neg_schema["properties"]["requirement"]["const"],
                "instruction": "Force remove.",
                "action": bad_action,
                "target": "hat",
            }
        }
        with pytest.raises(ObservationAuditError, match="conflicts with trusted"):
            parse_edit_proposals(edit_neg_ledger, bad_reply, (neg_idx,), policy())

    # Multi-dependency attribute (attribute is None, no single target_requirement_id) also stays
    # restricted to needs_human / already_ok.
    multi_ledger = _fielded_add_ledger(
        "blue cup and plate",
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "cup",
                "atomic": True,
                "change_kind": "attribute",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "plate",
                "atomic": True,
                "change_kind": "attribute",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "blue",
                "atomic": True,
                "change_kind": "attribute",
                "depends_on": [0, 1],
                "negative_target": "none",
                "polarity": "affirmative",
            },
        ],
        edit_instruction=False,
    )
    assert multi_ledger.status is LedgerStatus.COMPLETE
    multi_idx = next(
        i for i, row in enumerate(multi_ledger.requirements) if len(row.depends_on) == 2
    )
    multi_schema = edit_schema(multi_ledger, (multi_idx,), policy())["properties"][f"r{multi_idx}"]
    assert multi_schema["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
    assert "target_requirement_id" not in multi_schema["required"]
    assert "selection" not in multi_schema["required"]
    bad_multi_reply = {
        f"r{multi_idx}": {
            "requirement": multi_schema["properties"]["requirement"]["const"],
            "instruction": "Force attribute edit.",
            "action": "existing_object:attribute",
            "target": "cup",
        }
    }
    with pytest.raises(ObservationAuditError, match="conflicts with trusted"):
        parse_edit_proposals(multi_ledger, bad_multi_reply, (multi_idx,), policy())


def test_single_entity_attribute_binds_target_requirement_id_on_generation_ledger() -> None:
    prompt = "a red fox"
    gen_ledger = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "fox",
                "atomic": True,
                "change_kind": "attribute",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "red",
                "atomic": True,
                "change_kind": "attribute",
                "depends_on": [0],
                "negative_target": "none",
                "polarity": "affirmative",
            },
        ],
        edit_instruction=False,
    )
    assert gen_ledger.edit_job is None
    fox_idx = next(i for i, row in enumerate(gen_ledger.requirements) if row.text == "fox")
    red_idx = next(i for i, row in enumerate(gen_ledger.requirements) if row.text == "red")
    fox_id = gen_ledger.requirements[fox_idx].id
    schema = edit_schema(gen_ledger, (red_idx,), policy())["properties"][f"r{red_idx}"]
    assert schema["properties"]["action"]["enum"] == ["existing_object:attribute", "needs_human"]
    assert schema["properties"]["target"] == {"type": "string", "const": "fox"}
    assert schema["properties"]["target_requirement_id"]["const"] == fox_id
    assert "target_requirement_id" in schema["required"]
    assert "selection" in schema["required"]

    reply = {
        f"r{red_idx}": {
            "requirement": "red",
            "instruction": "Make the fox red.",
            "action": "existing_object:attribute",
            "target": "fox",
            "target_requirement_id": fox_id,
            "selection": "one",
        }
    }
    bad_target_reply = {f"r{red_idx}": {**reply[f"r{red_idx}"], "target": "wolf"}}
    with pytest.raises(ObservationAuditError, match="different source entity"):
        parse_edit_proposals(gen_ledger, bad_target_reply, (red_idx,), policy())

    parsed = parse_edit_proposals(gen_ledger, reply, (red_idx,), policy())
    assert parsed[red_idx].attribute_target_id == fox_id
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == red_idx else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "Observed.",
        )
        for i in range(len(gen_ledger.requirements))
    )
    payload = assemble_audit_plan(
        ledger=gen_ledger, verdicts=verdicts, proposals=parsed, policy=policy()
    )
    grants = grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)})
    gate = ChangeKindGate(
        requested=grants,
        ceiling=grants,
        requirement_kinds={row.id: row.change_kind for row in gen_ledger.requirements},
    )
    context = AuditPlanValidationContext(
        original_prompt=prompt, policy=policy(), change_kind_gate=gate
    )
    plan = AuditPlan.validate_payload(payload, context=context)
    assert plan.recommendation is Recommendation.EDIT
    assert len(plan.edits) == 1 and plan.edits[0].change_kind is ChangeKind.ATTRIBUTE
    assert len(plan.entities) == 1
    assert plan.entities[0].description == "fox"
    assert plan.entities[0].visibility.value == "visible"
    assert plan.edits[0].target_entity_ids == (plan.entities[0].id,)

    # An attribute row with an attribute_target cannot override its violation via already_ok.
    already_ok_payload = assemble_audit_plan(
        ledger=gen_ledger,
        verdicts=verdicts,
        proposals={red_idx: EditProposal("already_ok", "fox", None, "Already red.")},
        policy=policy(),
    )
    assert already_ok_payload["recommendation"] == "review"
    assert not already_ok_payload["edits"]

    # Guarded attribute / entity observation states must route to REVIEW, never visible EDIT.
    for fox_verdict, red_verdict in (
        (
            ObservationVerdict(
                RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Fox absent."
            ),
            ObservationVerdict(
                RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Red absent."
            ),
        ),
        (
            ObservationVerdict(
                RequirementStatus.SATISFIED, ObservationType.INFERRED_RELATION, "Fox inferred."
            ),
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Not red."),
        ),
        (
            ObservationVerdict(
                RequirementStatus.SATISFIED, ObservationType.VISIBLE, "Fox visible."
            ),
            ObservationVerdict(
                RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED, "Red unobserved."
            ),
        ),
    ):
        guarded_verdicts = tuple(
            fox_verdict if i == fox_idx else red_verdict
            for i in range(len(gen_ledger.requirements))
        )
        review_payload = assemble_audit_plan(
            ledger=gen_ledger, verdicts=guarded_verdicts, proposals=parsed, policy=policy()
        )
        assert review_payload["recommendation"] == "review"
        assert not review_payload["edits"]
        validated_review = AuditPlan.validate_payload(review_payload, context=context)
        assert validated_review.recommendation is Recommendation.REVIEW


def test_assemble_audit_plan_returns_clean_review_for_inadmissible_change_kinds() -> None:
    # 1. Untagged requirement (change_kind=None) with forced edit proposal returns clean REVIEW.
    untagged = ledger(tagged=False)
    verdicts_untagged = _verdicts(WRONG, SAT, ABSENT, SAT)
    bad_untagged_proposals = {
        0: EditProposal(
            "existing_object",
            "fox",
            EditOperationKind.ATTRIBUTE,
            "Make the fox red.",
            selection=RegionSelection.ONE,
        )
    }
    review_untagged = assemble_audit_plan(
        ledger=untagged,
        verdicts=verdicts_untagged,
        proposals=bad_untagged_proposals,
        policy=policy(),
    )
    assert review_untagged["recommendation"] == "review"
    assert review_untagged["open_questions"] and not review_untagged["edits"]
    validated_untagged = AuditPlan.validate_payload(
        review_untagged,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=policy(),
            change_kind_gate=ChangeKindGate(
                requested=grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)}),
                ceiling=grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)}),
                requirement_kinds={row.id: row.change_kind for row in untagged.requirements},
            ),
        ),
    )
    assert validated_untagged.recommendation is Recommendation.REVIEW

    # 2. Unflagged negative, policy-disallowed change kind, and incompatible scope return REVIEW.
    prompt = "No hat, change identity, in twilight"
    mixed = _fielded_add_ledger(
        prompt,
        [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "hat",
                "atomic": True,
                "change_kind": "object_remove",
                "polarity": "negative",
            },
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "No hat",
                "atomic": True,
                "change_kind": "object_remove",
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": False,
                "negation_quote": "No hat",
                "polarity": "negative",
            },
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "identity",
                "atomic": True,
                "change_kind": "identity",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "kind": "global",
                "excerpt": "in twilight",
                "atomic": True,
                "change_kind": "background",
                "polarity": "affirmative",
            },
        ],
    )
    neg_idx = next(
        i for i, row in enumerate(mixed.requirements) if row.kind is RequirementKind.NEGATIVE
    )
    id_idx = next(i for i, row in enumerate(mixed.requirements) if row.text == "identity")
    bg_idx = next(i for i, row in enumerate(mixed.requirements) if row.text == "in twilight")
    grants = grants_from_pairs(policy().effective_change_kinds())
    gate = ChangeKindGate(
        requested=grants,
        ceiling=grants,
        requirement_kinds={row.id: row.change_kind for row in mixed.requirements},
        negative_requirement_ids=frozenset(
            row.id for row in mixed.requirements if row.kind is RequirementKind.NEGATIVE
        ),
        requested_edit_requirement_ids=frozenset(
            row.id for row in mixed.requirements if row.requested_edit
        ),
    )
    for bad_idx, bad_proposal in (
        (
            neg_idx,
            EditProposal(
                "existing_object",
                "hat",
                EditOperationKind.REMOVE,
                "Remove hat.",
                selection=RegionSelection.ONE,
            ),
        ),
        (
            id_idx,
            EditProposal(
                "existing_object",
                "identity",
                EditOperationKind.ATTRIBUTE,
                "Change identity.",
                selection=RegionSelection.ONE,
            ),
        ),
        (
            bg_idx,
            EditProposal(
                "existing_object",
                "background",
                EditOperationKind.ATTRIBUTE,
                "Edit background as object.",
                selection=RegionSelection.ONE,
            ),
        ),
    ):
        verdicts_bad = tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == bad_idx else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE
                if mixed.requirements[i].kind is not RequirementKind.NEGATIVE or i == bad_idx
                else ObservationType.NOT_OBSERVED,
                "Checked.",
            )
            for i in range(len(mixed.requirements))
        )
        assembled = assemble_audit_plan(
            ledger=mixed,
            verdicts=verdicts_bad,
            proposals={bad_idx: bad_proposal},
            policy=policy(),
        )
        assert assembled["recommendation"] == "review"
        assert assembled["open_questions"] and not assembled["edits"]
        validated = AuditPlan.validate_payload(
            assembled,
            context=AuditPlanValidationContext(
                original_prompt=prompt, policy=policy(), change_kind_gate=gate
            ),
        )
        assert validated.recommendation is Recommendation.REVIEW


def test_wire05_empty_policy_change_kinds_respects_change_kind_ceiling_without_crash(
    project_tmp: Path,
) -> None:
    trusted = ledger(tagged=True)
    # Wire-0.5 omission leaves policy.change_kinds empty; effective_change_kinds() includes
    # (LIGHTING_OR_TIME, WHOLE_IMAGE) when allow_global_edit=True, exceeding the restrictive
    # deployment ceiling (and plain CorrectionPolicy(change_kinds=()) includes OBJECT_REMOVE).
    wire05_policy = CorrectionPolicy(change_kinds=(), allow_global_edit=True, max_extra_vlm_calls=0)
    assert (ChangeKind.LIGHTING_OR_TIME, ChangeScope.WHOLE_IMAGE) in (
        wire05_policy.effective_change_kinds()
    )
    restrictive_ceiling = grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)})

    schema = edit_schema(trusted, (3,), wire05_policy, change_kind_ceiling=restrictive_ceiling)
    actions = schema["properties"]["r3"]["properties"]["action"]["enum"]
    assert "whole_image" not in actions
    assert actions == ["needs_human", "already_ok"]

    disallowed_reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
        }
    }
    with pytest.raises(ObservationAuditError):
        parse_edit_proposals(
            trusted,
            disallowed_reply,
            (3,),
            wire05_policy,
            change_kind_ceiling=restrictive_ceiling,
        )

    forced_proposal = {
        3: EditProposal("whole_image", "scene", None, "Change the lighting to twilight.")
    }
    assembled = assemble_audit_plan(
        ledger=trusted,
        verdicts=_verdicts(SAT, SAT, ABSENT, WRONG),
        proposals=forced_proposal,
        policy=wire05_policy,
        change_kind_ceiling=restrictive_ceiling,
    )
    assert assembled["recommendation"] == "review"
    assert assembled["open_questions"] and not assembled["edits"]

    request, source = request_and_source(project_tmp, "wire05-ceiling")
    request = request.model_copy(update={"original_prompt": PROMPT, "policy": wire05_policy})
    invocation = AuditInvocation(
        request=request,
        source_image=source,
        change_kind_ceiling=restrictive_ceiling,
        trusted_requirement_ledger=trusted,
    )
    validated = AuditPlan.validate_payload(assembled, context=invocation.validation_context())
    assert validated.recommendation is Recommendation.REVIEW

    transport = ScriptedTransport(
        [
            json.dumps(
                observations(
                    "yes - clearly shown",
                    "yes - clearly shown",
                    "yes - it is absent",
                    "no - shown but different",
                )
            ),
            json.dumps(
                {
                    "r3": {
                        "requirement": "twilight",
                        "instruction": "Lighting adjustment exceeds allowed scope.",
                        "action": "needs_human",
                        "target": "scene",
                    }
                }
            ),
        ]
    )
    execution = _service(project_tmp, transport, "observation_first_v1").audit(invocation)
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits
    assert execution.plan.open_questions
    assert transport.calls[1]["response_schema"]["properties"]["r3"]["properties"]["action"][
        "enum"
    ] == ["needs_human", "already_ok"]


@pytest.mark.parametrize("version", ["5", "6"])
def test_ungated_assemble_audit_plan_accepts_untagged_selector_ledger_and_gated_refuses(
    version: str,
) -> None:
    untagged = ledger(tagged=False).model_copy(update={"planner_payload_version": version})
    verdicts = _verdicts(WRONG, SAT, ABSENT, WRONG)
    proposals = {
        0: EditProposal(
            "existing_object",
            "fox",
            EditOperationKind.ATTRIBUTE,
            "Make the fox red.",
            selection=RegionSelection.ONE,
        ),
        3: EditProposal("whole_image", "scene", None, "Change the lighting to twilight."),
    }
    ungated = assemble_audit_plan(ledger=untagged, verdicts=verdicts, proposals=proposals)
    assert ungated["recommendation"] == "edit" and len(ungated["edits"]) == 2

    gated_policy = assemble_audit_plan(
        ledger=untagged, verdicts=verdicts, proposals=proposals, policy=policy()
    )
    assert gated_policy["recommendation"] == "review" and not gated_policy["edits"]

    ceiling = grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)})
    gated_ceiling = assemble_audit_plan(
        ledger=untagged, verdicts=verdicts, proposals=proposals, change_kind_ceiling=ceiling
    )
    assert gated_ceiling["recommendation"] == "review" and not gated_ceiling["edits"]


@pytest.mark.parametrize("version", ["3", "4"])
def test_legacy_untagged_rows_preserve_edit_actions_except_negative_and_global(
    version: str,
) -> None:
    legacy = ledger(tagged=False).model_copy(update={"planner_payload_version": version})
    schema = edit_schema(legacy, (0, 1, 2, 3), policy())["properties"]
    for key in ("r0", "r1"):
        actions = schema[key]["properties"]["action"]["enum"]
        assert "add_missing_object" in actions and "existing_object:attribute" in actions
        assert "selection" in schema[key]["required"]
    for key in ("r2", "r3"):
        assert schema[key]["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
        assert "selection" not in schema[key]["required"]

    v6_untagged = ledger(tagged=False).model_copy(update={"planner_payload_version": "6"})
    v6_schema = edit_schema(v6_untagged, (0, 1, 2, 3), policy())["properties"]
    for key in ("r0", "r1", "r2", "r3"):
        assert v6_schema[key]["properties"]["action"]["enum"] == ["needs_human", "already_ok"]
        assert "selection" not in v6_schema[key]["required"]


def _windowsill_add_case(
    *,
    relation_type: str = "on",
    prompt: str = "Add a small potted plant on the windowsill.",
    object_excerpt: str = "a small potted plant",
    relation_excerpt: str = "on the windowsill",
    host_excerpt: str = "the windowsill",
    left_obj: str = "Add ",
    right_obj: str = " on",
    left_rel: str = "plant ",
    left_host: str = "on ",
) -> tuple[RequirementLedger, tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    items = [
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": object_excerpt,
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": left_obj,
            "right_context": right_obj,
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "relation",
            "excerpt": relation_excerpt,
            "atomic": True,
            "change_kind": "object_add",
            "role": "final",
            "left_context": left_rel,
            "right_context": ".",
            "depends_on": [0, 2],
            "negative_target": "none",
            "requested_edit": False,
            "relation_type": relation_type,
            "relation_anchor": 2,
            "polarity": "affirmative",
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": host_excerpt,
            "atomic": True,
            "change_kind": "layout",
            "role": "final",
            "left_context": left_host,
            "right_context": ".",
            "plain_noun_phrase": True,
            "polarity": "affirmative",
        },
    ]
    nv = [
        {
            "segment": 0,
            "excerpt": "Add",
            "left_context": "",
            "right_context": f" {object_excerpt[:7]}",
        },
        {"segment": 0, "excerpt": ".", "left_context": host_excerpt, "right_context": ""},
    ]
    built = _fielded_add_ledger(prompt, items, contract_version="6", non_visual=nv)
    by_text = {row.text: index for index, row in enumerate(built.requirements)}
    rel_idx = by_text[relation_excerpt]
    host_idx = by_text[host_excerpt]
    obj_id = built.requirements[by_text[object_excerpt]].id
    edit_policy = policy(allow_global_edit=False, placement_approval="approved_scope")
    parsed = parse_edit_proposals(
        built,
        {
            f"r{rel_idx}": {
                "requirement": relation_excerpt,
                "instruction": prompt,
                "action": "add_missing_object",
                "target": object_excerpt,
                "target_requirement_id": obj_id,
            }
        },
        (rel_idx,),
        edit_policy,
    )
    verdict_tuple = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == rel_idx else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i == rel_idx else ObservationType.VISIBLE,
            "Host visible." if i == host_idx else "Checked.",
        )
        for i in range(len(built.requirements))
    )
    return built, verdict_tuple, parsed


def test_on_relation_checks_surface_width_not_2d_area_for_tall_objects() -> None:
    """Defect 1A (edit-obj-01): tall object on thin horizontal 'on' surface passes width check."""
    built, verdict_tuple, parsed = _windowsill_add_case()
    limits = PlacementLimits(
        max_placements_per_audit=1,
        min_box_area_fraction=0.002,
        max_box_area_fraction=0.25,
        max_occlusion_fraction=1.0,
        min_host_contact_fraction=0.2,
        host_match_min_iou=0.9,
        max_adjacency_gap_fraction=0.05,
        max_instance_scale_ratio=3.0,
        max_schema_repairs=1,
        request_timeout_seconds=30.0,
        max_placement_context_bytes=4096,
        automatic=True,
        ordinal_requests=True,
        host_contact_base_fraction=0.25,
    )
    edit_policy = policy(allow_global_edit=False, placement_approval="approved_scope")
    plan = placement_proposal_groups(
        ledger=built, verdicts=verdict_tuple, proposals=parsed, policy=edit_policy, limits=limits
    )
    assert not plan.failures
    (group,) = plan.groups
    sill = [215, 451, 899, 498]  # width 0.684, height 0.047, area 0.032148

    def _run(  # type: ignore[no-untyped-def]
        new_box: list[int], existing_boxes: list[list[int]] | None = None
    ):
        reply_payload = {
            "object": "a small potted plant",
            "count_form": "unquantified",
            "count_value": 1,
            "count_span": "a small potted plant",
            "existing_boxes": existing_boxes or [],
            "visible_count": len(existing_boxes or []),
            "anchor": {
                "name": "the windowsill",
                "relation": "on",
                "keep_item": "k0",
                "box": sill,
            },
            "keep": {"k0": {"item": "the windowsill", "boxes": [sill]}},
            "scene_objects": [],
            "new_boxes": [new_box],
            "status": "proposed",
        }
        return validate_placement(
            built,
            group,
            parse_placement_reply(built, group, limits, reply_payload),
            limits,
            original_prompt="Add a small potted plant on the windowsill.",
        )

    # Tall potted plant (area 0.0405 >= sill area 0.032148, width 0.150 <= 0.684) passes.
    tall_decision = _run([240, 220, 390, 490])
    assert tall_decision.code is None

    # Equal width at a shifted offset (0.900-0.216=0.684 vs 0.899-0.215=0.6839999999999999) passes.
    equal_width = _run([216, 410, 900, 490])
    assert equal_width.code is None

    # Object wider than the windowsill surface (0.700 > 0.684) is still refused.
    too_wide = _run([200, 410, 900, 490])
    assert too_wide.code is PlacementCode.SCALE_IMPLAUSIBLE


def test_in_relation_retains_containment_area_scale_refusal() -> None:
    """Containment host ('in') still refuses added objects with area >= host area."""
    prompt = "Add a painting in the frame."
    built, verdict_tuple, parsed = _windowsill_add_case(
        relation_type="in",
        prompt=prompt,
        object_excerpt="a painting",
        relation_excerpt="in the frame",
        host_excerpt="the frame",
        left_obj="Add ",
        right_obj=" in",
        left_rel="painting ",
        left_host="in ",
    )
    limits = PlacementLimits(
        max_placements_per_audit=1,
        min_box_area_fraction=0.002,
        max_box_area_fraction=0.25,
        max_occlusion_fraction=1.0,
        min_host_contact_fraction=0.5,
        host_match_min_iou=0.9,
        max_adjacency_gap_fraction=0.05,
        max_instance_scale_ratio=3.0,
        max_schema_repairs=1,
        request_timeout_seconds=30.0,
        max_placement_context_bytes=4096,
        automatic=True,
        ordinal_requests=True,
        host_contact_base_fraction=0.25,
    )
    edit_policy = policy(allow_global_edit=False, placement_approval="approved_scope")
    (group,) = placement_proposal_groups(
        ledger=built, verdicts=verdict_tuple, proposals=parsed, policy=edit_policy, limits=limits
    ).groups
    frame = [250, 250, 500, 500]  # area 0.0625, width 0.250

    def _run(new_box: list[int]):  # type: ignore[no-untyped-def]
        reply_payload = {
            "object": "a painting",
            "count_form": "unquantified",
            "count_value": 1,
            "count_span": "a painting",
            "existing_boxes": [],
            "visible_count": 0,
            "anchor": {"name": "the frame", "relation": "in", "keep_item": "k0", "box": frame},
            "keep": {"k0": {"item": "the frame", "boxes": [frame]}},
            "scene_objects": [],
            "new_boxes": [new_box],
            "status": "proposed",
        }
        return validate_placement(
            built,
            group,
            parse_placement_reply(built, group, limits, reply_payload),
            limits,
            original_prompt=prompt,
        )

    # Narrower width (0.200 <= 0.250) but area 0.064 >= 0.0625 refuses for 'in' containment.
    oversized_area = _run([300, 100, 500, 420])
    assert oversized_area.code is PlacementCode.SCALE_IMPLAUSIBLE

    inside = _run([300, 280, 450, 480])  # area 0.030 < 0.0625
    assert inside.code is None


def test_edit_obj_01_r20_instance_scale_ratio_behavior() -> None:
    """lr779-edit-obj-01-r20 boxes pass host width/area and hit instance-scale at ratio 3.0."""
    built, verdict_tuple, parsed = _windowsill_add_case()
    base_limits = PlacementLimits(
        max_placements_per_audit=1,
        min_box_area_fraction=0.002,
        max_box_area_fraction=0.25,
        max_occlusion_fraction=0.2,
        min_host_contact_fraction=0.2,
        host_match_min_iou=0.9,
        max_adjacency_gap_fraction=0.05,
        max_instance_scale_ratio=3.0,
        max_schema_repairs=1,
        request_timeout_seconds=30.0,
        max_placement_context_bytes=4096,
        automatic=True,
        ordinal_requests=True,
        host_contact_base_fraction=0.25,
    )
    edit_policy = policy(allow_global_edit=False, placement_approval="approved_scope")
    (group,) = placement_proposal_groups(
        ledger=built,
        verdicts=verdict_tuple,
        proposals=parsed,
        policy=edit_policy,
        limits=base_limits,
    ).groups
    sill = [215, 451, 899, 498]
    r20_reply = {
        "object": "a small potted plant",
        "count_form": "unquantified",
        "count_value": 1,
        "count_span": "a small potted plant",
        "existing_boxes": [[54, 0, 210, 183]],
        "visible_count": 1,
        "anchor": {"name": "the windowsill", "relation": "on", "keep_item": "k0", "box": sill},
        "keep": {"k0": {"item": "the windowsill", "boxes": [sill]}},
        "scene_objects": [],
        "new_boxes": [[240, 410, 300, 490]],
        "status": "proposed",
    }
    ratio_3 = validate_placement(
        built,
        group,
        parse_placement_reply(built, group, base_limits, r20_reply),
        base_limits,
        original_prompt="Add a small potted plant on the windowsill.",
    )
    assert ratio_3.code is PlacementCode.SCALE_IMPLAUSIBLE
    assert ratio_3.detail == "1 requested, 0 pass the instance-scale check"

    wider_ratio = replace(base_limits, max_instance_scale_ratio=6.0)
    ratio_6 = validate_placement(
        built,
        group,
        parse_placement_reply(built, group, wider_ratio, r20_reply),
        wider_ratio,
        original_prompt="Add a small potted plant on the windowsill.",
    )
    assert ratio_6.code is None


def test_an_over_bound_target_is_refused_under_its_own_label_and_the_bound_is_stated() -> None:
    """n7rca case 2: an 82-character target was reported as "non-blank bounded text"."""

    prompt = "Đổi bát mì trên bàn thành một bát phở bò."
    built = _fielded_add_ledger(
        prompt,
        [{"segment": 0, "kind": "entity", "excerpt": "bát mì", "atomic": True}],
    )
    schema = edit_schema(built, (0,), policy())["properties"]["r0"]["properties"]
    # The bounds are stated where a provider that ignores maxLength can read them.
    assert str(MAX_TARGET_CHARACTERS) in schema["target"]["description"]
    assert str(MAX_INSTRUCTION_CHARACTERS) in schema["instruction"]["description"]
    base = {
        "requirement": schema["requirement"]["const"],
        "instruction": "Replace the noodle bowl with a bowl of beef pho.",
        "action": "needs_human",
        "target": "bowl",
    }
    cases = {
        "target": ("x" * (MAX_TARGET_CHARACTERS + 1), "target exceeds its character bound"),
        "instruction": (
            "x" * (MAX_INSTRUCTION_CHARACTERS + 1),
            "instruction exceeds its character bound",
        ),
    }
    for field, (value, message) in cases.items():
        with pytest.raises(ObservationAuditError) as raised:
            parse_edit_proposals(built, {"r0": {**base, field: value}}, (0,), policy())
        assert str(raised.value) == message
        assert classify_audit_reply_error(raised.value).codes == (message.replace(" ", "_"),)
    # The bound itself is accepted; blank and non-text keep their own sentences.
    edge = {**base, "target": "x" * MAX_TARGET_CHARACTERS}
    assert parse_edit_proposals(built, {"r0": edge}, (0,), policy())[0].target == edge["target"]
    for value, message in (("  ", "target must not be blank"), (7, "target must be text")):
        with pytest.raises(ObservationAuditError) as raised:
            parse_edit_proposals(built, {"r0": {**base, "target": value}}, (0,), policy())
        assert str(raised.value) == message
