"""Observation-first audit: grammar schemas, parsing, plan assembly and service flow."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    ObservationType,
    Recommendation,
    RegionSelection,
    RequirementStatus,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.language_fields import attach_language_record
from image_correction.observation_audit import (
    MAX_TARGET_CHARACTERS,
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    assemble_audit_plan,
    edit_schema,
    observation_schema,
    parse_edit_proposals,
    parse_observations,
    preservation_goals,
)
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClient
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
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


def ledger(raw: str = PROMPT, *, coverage_complete: bool = True) -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": coverage_complete,
            "stage": "requirement_planning",
            "requirements": [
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
            ],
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
    trusted = ledger()
    allowed = edit_schema(trusted, (3,), policy())
    denied = edit_schema(trusted, (3,), policy(allow_global_edit=False))
    assert "whole_image" in allowed["properties"]["r3"]["properties"]["action"]["enum"]
    assert "whole_image" not in denied["properties"]["r3"]["properties"]["action"]["enum"]
    assert allowed["properties"]["r3"]["properties"]["requirement"]["const"] == "twilight"
    reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
            "selection": "one",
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
    trusted = ledger()
    schema = edit_schema(trusted, (0,), policy())
    action = schema["properties"]["r0"]["properties"]["action"]["enum"]
    assert "existing_object" not in action
    assert "existing_object:attribute" in action
    row = {
        "requirement": schema["properties"]["r0"]["properties"]["requirement"]["const"],
        "instruction": "Change the animal's coat to red.",
        "action": "existing_object",
        "target": "animal",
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
    trusted = ledger()
    edit_reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
            "selection": "one",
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
    # R3_AUDIT_FIX_A2_TASK.md:163-167, decision 630: the model declares atomicity.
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
) -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="add-target-test",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "5",
            "coverage_complete": True,
            "source_selectors": [],
            "requirements": items,
        }
    )
    built = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=edit_instruction,
        order_verdicts=None,
    )
    return attach_language_record(built, payload, original, max_quote_characters=128)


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

    # Relation with two dependencies and untyped host keep unpinned target.
    assert "const" not in props[f"r{rel_idx}"]["properties"]["target"]
    assert "const" not in props[f"r{host_idx}"]["properties"]["target"]
    assert "selection" in props[f"r{host_idx}"]["required"]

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
            "selection": "one",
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

    # Untyped (intent is None) entity marked plain_noun_phrase=True still offers existing_object:*
    # and selection without pinning target.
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
    assert "existing_object:attribute" in untyped_schema["properties"]["action"]["enum"]
    assert "add_missing_object" in untyped_schema["properties"]["action"]["enum"]
    assert "selection" in untyped_schema["required"]
    assert "target_requirement_id" not in untyped_schema["required"]
    assert "const" not in untyped_schema["properties"]["target"]
    untyped_reply = {
        "r0": {
            "requirement": prompt,
            "instruction": "Edit the existing object.",
            "action": "existing_object:attribute",
            "target": "background",
            "selection": "one",
        }
    }
    parsed_untyped = parse_edit_proposals(untyped, untyped_reply, (0,), policy())
    assert parsed_untyped[0].scope == "existing_object" and parsed_untyped[0].target == "background"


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
