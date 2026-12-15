"""CPU-only tests for context-bound AuditPlan domain validation."""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    Entity,
    RegionProposal,
    Requirement,
)
from image_correction.contracts import CorrectionPolicy


def validation_context(**overrides: object) -> AuditPlanValidationContext:
    data: dict[str, object] = {
        "original_prompt": "a person wearing a red shirt in a park",
        "user_selection_sources": {"selection-1": "the person at image center"},
        "approved_standard_sources": {"standard-1": "official red collar geometry"},
        "system_default_sources": {"default-1": "preserve the source camera view"},
        "knowledge_candidate_ids": {"standard-1", "candidate-2"},
        "reference_ids": {"reference-1"},
        "reference_requirement_allowlist": {"reference-1": {"q2"}},
        "policy": {},
    }
    data.update(overrides)
    return AuditPlanValidationContext.model_validate(data)


def valid_plan() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "A person is present",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "a person",
                },
                "depends_on": [],
                "status": "satisfied",
                "evidence": "One person is visible near the center.",
                "observation_type": "visible",
            },
            {
                "id": "q2",
                "kind": "attribute",
                "text": "The person wears a red shirt",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "wearing a red shirt",
                },
                "depends_on": ["q1"],
                "status": "violated",
                "evidence": "The visible shirt is blue rather than red.",
                "observation_type": "visible",
            },
        ],
        "entities": [
            {
                "id": "e1",
                "description": "The person at image center",
                "visibility": "visible",
                "box_xyxy_norm": [0.2, 0.1, 0.8, 0.9],
            }
        ],
        "knowledge_decisions": [
            {
                "record_id": "standard-1",
                "applicability": "excluded",
                "reason": "The prompt does not request the referenced collar geometry.",
            },
            {
                "record_id": "candidate-2",
                "applicability": "excluded",
                "reason": "The candidate is unrelated to the requested shirt color.",
            },
        ],
        "regions": [
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "sam_text": "shirt",
                "selection": "roi",
                "selector_box_xyxy_norm": [0.25, 0.25, 0.75, 0.7],
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Locate the person's existing shirt.",
            }
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q2"],
                "operation": "attribute",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "reference_ids": ["reference-1"],
                "change_instruction": "Change the existing shirt from blue to red.",
                "preserve_content": ["The person's identity", "The park and camera view"],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "The person and requested shirt color are covered.",
    }


def validate(
    payload: dict[str, object],
    context: AuditPlanValidationContext | None = None,
) -> AuditPlan:
    return AuditPlan.validate_payload(payload, context=context or validation_context())


def test_complete_edit_plan_validates_and_preserves_wire_schema() -> None:
    plan = validate(valid_plan())

    assert plan.schema_version == "0.5"
    assert plan.stage == "audit_plan"
    assert plan.requirements[1].source.span == "wearing a red shirt"
    assert plan.model_dump(mode="json")["regions"][0]["box_xyxy_norm"] is None
    assert AuditPlan.model_json_schema()["additionalProperties"] is False


def test_root_validation_cannot_bypass_trusted_context() -> None:
    with pytest.raises(ValidationError, match="trusted application context"):
        AuditPlan.model_validate(valid_plan())


def test_exact_source_spans_and_source_registry_kinds_are_enforced() -> None:
    wrong_case = valid_plan()
    wrong_case["requirements"][0]["source"]["span"] = "A person"  # type: ignore[index]
    with pytest.raises(ValidationError, match="occur exactly"):
        validate(wrong_case)

    wrong_ref = valid_plan()
    wrong_ref["requirements"][0]["source"]["ref"] = "selection-1"  # type: ignore[index]
    with pytest.raises(ValidationError, match="original_prompt"):
        validate(wrong_ref)

    supplied_selection = valid_plan()
    supplied_selection["requirements"][0]["source"] = {  # type: ignore[index]
        "kind": "user_selection",
        "ref": "selection-1",
        "span": "person at image center",
    }
    assert validate(supplied_selection).requirements[0].source.ref == "selection-1"


def test_approved_standard_requires_supplied_applied_decision() -> None:
    payload = valid_plan()
    payload["requirements"][1]["source"] = {  # type: ignore[index]
        "kind": "approved_standard",
        "ref": "standard-1",
        "span": "red collar geometry",
    }
    with pytest.raises(ValidationError, match="applied applicability"):
        validate(payload)

    payload["knowledge_decisions"][0]["applicability"] = "applied"  # type: ignore[index]
    assert validate(payload).requirements[1].source.ref == "standard-1"


def test_candidate_decisions_are_unique_known_and_complete() -> None:
    missing = valid_plan()
    missing["knowledge_decisions"].pop()  # type: ignore[union-attr]
    with pytest.raises(ValidationError, match="exactly the supplied"):
        validate(missing)

    duplicate = valid_plan()
    duplicate["knowledge_decisions"][1]["record_id"] = "standard-1"  # type: ignore[index]
    with pytest.raises(ValidationError, match="knowledge decision IDs"):
        validate(duplicate)


@pytest.mark.parametrize("dependency", ["unknown-q", "q2"])
def test_unknown_or_self_requirement_dependencies_are_rejected(dependency: str) -> None:
    payload = valid_plan()
    payload["requirements"][1]["depends_on"] = [dependency]  # type: ignore[index]
    with pytest.raises(ValidationError, match="depend"):
        validate(payload)


def test_requirement_dependency_cycles_are_rejected() -> None:
    payload = valid_plan()
    payload["requirements"][0]["depends_on"] = ["q2"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="acyclic"):
        validate(payload)


def test_domain_ids_are_unique_across_namespaces() -> None:
    payload = valid_plan()
    payload["entities"][0]["id"] = "q1"  # type: ignore[index]
    with pytest.raises(ValidationError, match="globally unique"):
        validate(payload)


@pytest.mark.parametrize(
    "box",
    [
        [-0.1, 0.1, 0.8, 0.9],
        [0.2, 0.1, 1.1, 0.9],
        [0.8, 0.1, 0.2, 0.9],
        [0.2, 0.4, 0.8, 0.4],
    ],
)
def test_normalized_boxes_have_bounded_nonzero_ordered_geometry(box: list[float]) -> None:
    payload = valid_plan()
    payload["entities"][0]["box_xyxy_norm"] = box  # type: ignore[index]
    with pytest.raises(ValidationError):
        validate(payload)


def test_visibility_and_observed_box_must_agree() -> None:
    visible_without_localization = Entity.model_validate(
        {
            "id": "e1",
            "description": "Visible person with uncertain bounds",
            "visibility": "visible",
            "box_xyxy_norm": None,
        }
    )
    assert visible_without_localization.box_xyxy_norm is None

    with pytest.raises(ValidationError, match="forbid an observed box"):
        Entity.model_validate(
            {
                "id": "e1",
                "description": "Missing person",
                "visibility": "not_observed",
                "box_xyxy_norm": [0.1, 0.1, 0.2, 0.2],
            }
        )


def test_observation_status_pairs_reject_false_visual_certainty() -> None:
    requirement = deepcopy(valid_plan()["requirements"][0])  # type: ignore[index]
    requirement["status"] = "satisfied"
    requirement["observation_type"] = "occluded"
    with pytest.raises(ValidationError, match="unverifiable"):
        Requirement.model_validate(requirement)

    requirement["status"] = "not_applicable"
    with pytest.raises(ValidationError, match="used together"):
        Requirement.model_validate(requirement)


def test_region_kind_fields_and_parent_graph_are_validated() -> None:
    with pytest.raises(ValidationError, match="require sam_text"):
        RegionProposal.model_validate(
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "sam_text": None,
                "selection": "one",
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Locate the shirt.",
            }
        )

    payload = valid_plan()
    payload["regions"].append(  # type: ignore[union-attr]
        {
            "id": "r2",
            "kind": "placement",
            "target_entity_ids": ["e1"],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": "r3",
            "box_xyxy_norm": [0.3, 0.3, 0.6, 0.7],
            "purpose": "Future support one.",
        }
    )
    payload["regions"].append(  # type: ignore[union-attr]
        {
            "id": "r3",
            "kind": "placement",
            "target_entity_ids": ["e1"],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": "r2",
            "box_xyxy_norm": [0.4, 0.3, 0.7, 0.7],
            "purpose": "Future support two.",
        }
    )
    payload["edits"][0]["region_ids"] = ["r1", "r2", "r3"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="acyclic"):
        validate(
            payload,
            validation_context(policy={"placement_approval": "approved_scope"}),
        )


def test_absent_entities_cannot_be_sent_to_sam() -> None:
    payload = valid_plan()
    payload["entities"][0] = {
        "id": "e1",
        "description": "The requested person is absent",
        "visibility": "not_observed",
        "box_xyxy_norm": None,
    }
    with pytest.raises(ValidationError, match="SAM-backed"):
        validate(payload)


def test_missing_object_uses_approved_placement_not_sam() -> None:
    payload = valid_plan()
    payload["requirements"][0]["status"] = "violated"  # type: ignore[index]
    payload["requirements"][0]["observation_type"] = "not_observed"  # type: ignore[index]
    payload["requirements"][1]["status"] = "unverifiable"  # type: ignore[index]
    payload["requirements"][1]["observation_type"] = "not_observed"  # type: ignore[index]
    payload["entities"][0] = {
        "id": "e1",
        "description": "The requested person is absent",
        "visibility": "not_observed",
        "box_xyxy_norm": None,
    }
    payload["regions"][0] = {
        "id": "r1",
        "kind": "placement",
        "target_entity_ids": ["e1"],
        "sam_text": None,
        "selection": None,
        "selector_box_xyxy_norm": None,
        "parent_region_id": None,
        "box_xyxy_norm": [0.2, 0.1, 0.8, 0.9],
        "purpose": "Propose future support for the absent person.",
    }
    payload["edits"][0].update(  # type: ignore[index]
        {
            "requirement_ids": ["q1", "q2"],
            "operation": "add",
            "change_instruction": "Generate the requested person with the red shirt.",
        }
    )

    with pytest.raises(ValidationError, match="placement approval"):
        validate(payload)
    plan = validate(
        payload,
        validation_context(policy={"placement_approval": "approved_scope"}),
    )
    assert plan.regions[0].sam_text is None


def test_edit_must_bind_a_violation_or_its_unverifiable_dependency() -> None:
    no_violation = valid_plan()
    no_violation["requirements"][1]["status"] = "satisfied"  # type: ignore[index]
    with pytest.raises(ValidationError, match="violated requirement"):
        validate(no_violation)

    unrelated = valid_plan()
    unrelated["requirements"].append(  # type: ignore[union-attr]
        {
            "id": "q3",
            "kind": "event",
            "text": "The person is running",
            "source": {
                "kind": "user_selection",
                "ref": "selection-1",
                "span": "the person",
            },
            "depends_on": [],
            "status": "unverifiable",
            "evidence": "A still image does not establish the temporal event.",
            "observation_type": "not_observed",
        }
    )
    unrelated["edits"][0]["requirement_ids"] = ["q2", "q3"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="must depend"):
        validate(unrelated)


def test_unknown_entities_regions_requirements_and_references_are_rejected() -> None:
    cases = [
        ("target_entity_ids", ["invented-entity"], "targets"),
        ("region_ids", ["invented-region"], "regions"),
        ("requirement_ids", ["invented-requirement"], "requirements"),
        ("reference_ids", ["invented-reference"], "reference allowlist"),
    ]
    for field, value, message in cases:
        payload = valid_plan()
        payload["edits"][0][field] = value  # type: ignore[index]
        with pytest.raises(ValidationError, match=message):
            validate(payload)


def test_reference_requirement_allowlist_preserves_binding_scope() -> None:
    context = validation_context(reference_requirement_allowlist={"reference-1": {"q1"}})
    with pytest.raises(ValidationError, match="not allowed"):
        validate(valid_plan(), context)

    context = validation_context(reference_requirement_allowlist={"reference-1": {"q2"}})
    assert validate(valid_plan(), context).edits[0].reference_ids == ("reference-1",)

    with pytest.raises(ValidationError, match="cover every"):
        validation_context(reference_requirement_allowlist={})
    with pytest.raises(ValidationError, match="not allowed"):
        validate(
            valid_plan(),
            validation_context(reference_requirement_allowlist={"reference-1": set()}),
        )


@pytest.mark.parametrize(
    ("operation", "region", "policy", "message"),
    [
        (
            "reshape_pose",
            {
                "kind": "placement",
                "sam_text": None,
                "selection": None,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": [0.1, 0.1, 0.9, 0.9],
            },
            {"placement_approval": "approved_scope"},
            "pose-change permission",
        ),
        (
            "global",
            {
                "kind": "global",
                "target_entity_ids": [],
                "sam_text": None,
                "selection": None,
                "selector_box_xyxy_norm": None,
                "parent_region_id": None,
                "box_xyxy_norm": None,
            },
            {},
            "global-edit permission",
        ),
    ],
)
def test_pose_and_global_changes_require_trusted_policy(
    operation: str,
    region: dict[str, object],
    policy: dict[str, object],
    message: str,
) -> None:
    payload = valid_plan()
    payload["regions"][0].update(region)  # type: ignore[index]
    payload["edits"][0]["operation"] = operation  # type: ignore[index]
    if operation == "global":
        payload["edits"][0]["target_entity_ids"] = []  # type: ignore[index]
    with pytest.raises(ValidationError, match=message):
        validate(payload, validation_context(policy=policy))


def test_spatial_relation_edits_require_layout_permission() -> None:
    relation = valid_plan()
    relation["edits"][0]["operation"] = "relation"  # type: ignore[index]
    with pytest.raises(ValidationError, match="layout-change"):
        validate(relation)
    assert (
        validate(
            relation,
            validation_context(policy={"allow_layout_change": True}),
        )
        .edits[0]
        .operation
        == "relation"
    )


def test_requirement_observation_semantics_fail_closed() -> None:
    negative = valid_plan()["requirements"][0]  # type: ignore[index]
    negative["kind"] = "negative"
    negative["status"] = "satisfied"
    negative["observation_type"] = "visible"
    with pytest.raises(ValidationError, match="negative"):
        Requirement.model_validate(negative)

    negative["status"] = "violated"
    negative["observation_type"] = "not_observed"
    with pytest.raises(ValidationError, match="negative"):
        Requirement.model_validate(negative)

    positive = valid_plan()["requirements"][0]  # type: ignore[index]
    positive["status"] = "satisfied"
    positive["observation_type"] = "not_observed"
    with pytest.raises(ValidationError, match="positive"):
        Requirement.model_validate(positive)


def test_unchanged_is_a_complete_resolved_no_op() -> None:
    payload = valid_plan()
    payload["requirements"][1]["status"] = "satisfied"  # type: ignore[index]
    payload["regions"] = []
    payload["edits"] = []
    payload["recommendation"] = "unchanged"
    assert validate(payload).recommendation == "unchanged"

    hidden = deepcopy(payload)
    hidden["open_questions"] = ["Should the shirt be brighter?"]
    with pytest.raises(ValidationError, match="complete no-op"):
        validate(hidden)


def test_review_requires_and_preserves_an_explicit_reason() -> None:
    payload = valid_plan()
    payload["regions"] = []
    payload["edits"] = []
    payload["recommendation"] = "review"
    payload["open_questions"] = ["Editing permission is missing."]
    assert validate(payload).open_questions == ("Editing permission is missing.",)

    payload["requirements"][1]["status"] = "satisfied"  # type: ignore[index]
    payload["open_questions"] = []
    with pytest.raises(ValidationError, match="explicit unresolved"):
        validate(payload)


def test_query_requests_reject_uri_locators_and_oversized_text() -> None:
    payload = valid_plan()
    payload["regions"] = []
    payload["edits"] = []
    payload["recommendation"] = "review"
    payload["retrieval_requests"] = [
        {"query": "Fetch https://example.test/reference", "reason": "Need evidence."}
    ]
    with pytest.raises(ValidationError, match="URL"):
        validate(payload)

    payload["retrieval_requests"] = []
    payload["open_questions"] = ["x" * 2_049]
    with pytest.raises(ValidationError):
        validate(payload)


def test_retrieval_text_is_review_evidence_without_edit_authority() -> None:
    payload = valid_plan()
    notes = [{"query": "Credential icons and etiquetas de contraseña", "reason": "Need evidence."}]
    payload["retrieval_requests"] = notes
    with pytest.raises(ValidationError, match="edit recommendation cannot hide"):
        validate(payload)

    payload.update(regions=[], edits=[], recommendation="review")
    plan = validate(payload)
    assert plan.model_dump(mode="json")["retrieval_requests"] == notes
    assert validate(plan.model_dump(mode="json")) == plan

    notes[0]["query"] = "Tệp local+review://example.test/reference"
    with pytest.raises(ValidationError, match="URL"):
        validate(payload)


def test_plan_and_trusted_context_collections_are_deeply_immutable() -> None:
    context = validation_context()
    plan = validate(valid_plan(), context)

    with pytest.raises(AttributeError):
        plan.requirements.append(plan.requirements[0])  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        context.user_selection_sources["selection-2"] = "new"  # type: ignore[index]
    with pytest.raises(ValidationError):
        plan.recommendation = "review"  # type: ignore[misc]


def test_unknown_fields_and_collection_bounds_are_rejected() -> None:
    payload = valid_plan()
    payload["endpoint"] = "http://outside.test"
    with pytest.raises(ValidationError):
        validate(payload)

    payload = valid_plan()
    payload["open_questions"] = [f"question {index}" for index in range(513)]
    with pytest.raises(ValidationError):
        validate(payload)


def test_context_source_registries_are_immutable_disjoint_and_authorized() -> None:
    with pytest.raises(ValidationError, match="exactly one source kind"):
        validation_context(system_default_sources={"selection-1": "duplicate ID"})
    with pytest.raises(ValidationError, match="supplied knowledge candidates"):
        validation_context(knowledge_candidate_ids={"candidate-2"})
    with pytest.raises(ValidationError):
        validation_context(
            policy=CorrectionPolicy(allow_global_edit="yes")  # type: ignore[arg-type]
        )


def test_host_relation_is_application_owned_and_hidden_from_model_schema() -> None:
    region_properties = AuditPlan.model_json_schema()["$defs"]["RegionProposal"]["properties"]
    assert "host_relation" not in region_properties

    payload = valid_plan()
    payload["requirements"].append(  # type: ignore[union-attr]
        {
            "id": "q3",
            "kind": "entity",
            "text": "The park setting",
            "source": {
                "kind": "user_prompt",
                "ref": "original_prompt",
                "span": "in a park",
            },
            "depends_on": [],
            "status": "violated",
            "evidence": "The park setting is missing.",
            "observation_type": "not_observed",
        }
    )
    payload["entities"].append(  # type: ignore[union-attr]
        {
            "id": "e2",
            "description": "The requested park setting",
            "visibility": "not_observed",
            "box_xyxy_norm": None,
        }
    )
    payload["regions"].append(  # type: ignore[union-attr]
        {
            "id": "r2",
            "kind": "placement",
            "target_entity_ids": ["e2"],
            "sam_text": None,
            "selection": None,
            "selector_box_xyxy_norm": None,
            "parent_region_id": "r1",
            "box_xyxy_norm": [0.3, 0.2, 0.5, 0.4],
            "purpose": "Place the park setting relative to the person.",
            "host_relation": "on",
        }
    )
    payload["edits"].append(  # type: ignore[union-attr]
        {
            "id": "ed2",
            "requirement_ids": ["q3"],
            "operation": "add",
            "target_entity_ids": ["e2"],
            "region_ids": ["r2"],
            "reference_ids": [],
            "change_instruction": "Add the requested park setting.",
            "preserve_content": ["The person at image center"],
        }
    )
    context = validation_context(policy={"placement_approval": "approved_scope"})

    with pytest.raises(ValidationError) as exc_info:
        AuditPlan.validate_model_reply(payload, context=context)
    assert any(
        err["type"] == "extra_forbidden" and err["loc"] == ("regions", 1, "host_relation")
        for err in exc_info.value.errors()
    )

    plan = AuditPlan.validate_payload(payload, context=context)
    assert plan.regions[1].host_relation == "on"
