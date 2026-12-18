"""R3 invariant I1: one shared "introduces content" predicate at every gate.

User decision 148 makes every addition need a human SOURCE count and a final count.
An edit introduces content when its operation is ADD or when any entity it touches
(its own targets or the targets of any region it uses) is not observed in SOURCE. The
label and the instruction text are author-chosen, so neither may decide alone. A
placement footprint or host subregion is otherwise usable only by a spatial edit
(reshape_pose, relation, interaction) of observed content. These CPU tests use
labelled test doubles (synthetic plans, an in-memory review store and a SAM double).
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import HealthCheck, event, given, reject, settings
from hypothesis import strategies as st
from test_reviewed_authorizations import _stored_review_probe
from test_support_assembly import SamExecutor, _approved, _mask, _request, with_plan

from image_correction.audit_plan import EditOperationKind, EntityVisibility
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.placement_authority import (
    EditContentFacts,
    payload_edit_facts,
    plan_content,
    plan_edit_facts,
)
from image_correction.reference_pipeline import bind_schema_05_request
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_placement import authorization_requires_final_count
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)

# Every permission a plan could ask for except global edits, so only I1 can refuse.
_PERMISSIVE = CorrectionPolicy(
    allow_pose_change=True,
    allow_layout_change=True,
    placement_approval="approved_scope",
    preservation_mode="semantic",
)
_INTRODUCES = "addition requires attested placement authority"
_FORBIDDEN = "placement or host support requires an attested addition or an observed spatial edit"
_EXTRA_OBJECT = "Keep the existing target unchanged and introduce one new dog in the region."

# (fixture kind, operation, requirement says the object is missing, expected class).
# ``placement`` targets an entity SOURCE does not show; ``footprint`` and ``host`` use
# a placement footprint or host subregion for an observed entity; ``visible`` is plain
# EXISTING support. The first six rows are Opus's R2-O1 probes and the host and
# footprint ``replace`` rows are Sol's R2-F1 siblings.
_ROWS: tuple[tuple[str, str, bool, str], ...] = (
    ("placement", "replace", False, "introduces"),
    ("placement", "attribute", False, "introduces"),
    ("placement", "interaction", False, "introduces"),
    ("placement", "relation", False, "introduces"),
    ("placement", "reshape_pose", False, "introduces"),
    ("placement", "replace", True, "introduces"),
    ("placement", "remove", False, "introduces"),
    ("placement", "add", False, "introduces"),
    ("visible", "add", False, "introduces"),
    ("host", "add", False, "introduces"),
    ("footprint", "add", False, "introduces"),
    ("footprint", "replace", False, "forbidden"),
    ("footprint", "attribute", False, "forbidden"),
    ("footprint", "remove", False, "forbidden"),
    ("host", "replace", False, "forbidden"),
    ("host", "attribute", False, "forbidden"),
    ("host", "remove", False, "forbidden"),
    ("footprint", "reshape_pose", False, "ordinary"),
    ("footprint", "relation", False, "ordinary"),
    ("footprint", "interaction", False, "ordinary"),
    ("host", "relation", False, "ordinary"),
    ("host", "interaction", False, "ordinary"),
    ("visible", "attribute", False, "ordinary"),
    ("visible", "replace", False, "ordinary"),
    ("visible", "remove", False, "ordinary"),
    ("visible", "relation", False, "ordinary"),
)
_ROW_IDS = [
    f"{kind}-{operation}{'-missing-requirement' if missing else ''}"
    for kind, operation, missing, _ in _ROWS
]


def _support(kind: str, operation: str, missing_requirement: bool) -> SupportAssemblyRequest:
    def mutate(plan: dict[str, Any]) -> None:
        edit = plan["edits"][0]
        edit["operation"] = operation
        # The instruction never matters: it may ask for an extra object on every row.
        edit["change_instruction"] = _EXTRA_OBJECT
        if missing_requirement:
            plan["requirements"][0]["observation_type"] = "not_observed"

    request = with_plan(_request(kind), mutate, _PERMISSIVE)
    if kind in {"visible", "host"}:
        request = _approved(request, SamExecutor((_mask((0, 0, 8, 8)),)))
    return request


@pytest.mark.parametrize(("kind", "operation", "missing", "expected"), _ROWS, ids=_ROW_IDS)
def test_r3_i1_support_assembly_attack_table(
    kind: str, operation: str, missing: bool, expected: str
) -> None:
    request = _support(kind, operation, missing)
    assert plan_content(plan_edit_facts(request.reviewed_plan.plan)) == expected
    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    if expected == "ordinary":
        assert work.support_status is SupportStatus.READY, work.support_reason_code
        assert work.edit_request is not None
        return
    # No registry authority exists, so an introduction or a misused footprint refuses
    # before SAM, whatever the operation label, the policy or the instruction says.
    assert executor.calls == 0 and work.edit_request is None
    assert work.support_status is SupportStatus.UNSUPPORTED
    assert work.support_reason_code == "placement_not_permitted"


@pytest.mark.parametrize(("kind", "operation", "missing", "expected"), _ROWS, ids=_ROW_IDS)
def test_r3_i1_registry_and_final_count_attack_table(
    kind: str, operation: str, missing: bool, expected: str
) -> None:
    """Registration (operator, CLI and jobs-API import), every load and candidate review."""

    store, registry, authorization, _ = _stored_review_probe(_support(kind, operation, missing))
    payload = store.payloads["authorization"]
    if expected == "ordinary":
        assert registry.resolve_authority(authorization)
        assert registry.resolve_manifest(payload) == authorization
        assert authorization_requires_final_count(payload) is False
        return
    message = _INTRODUCES if expected == "introduces" else _FORBIDDEN
    with pytest.raises(ReviewedAuthorizationError, match=message):
        registry.resolve_authority(authorization)
    with pytest.raises(ReviewedAuthorizationError, match=message):
        registry.resolve_manifest(payload)
    # The jobs-API manifest importer registers through ``import_manifest``.
    request = CorrectionRequest.model_validate_json(store.payloads["request"])
    with pytest.raises(ReviewedAuthorizationError, match=message):
        registry.import_manifest(
            payload,
            idempotency_key="r3-i1-import",
            destination_references=replace(bind_schema_05_request(request), expires_at=None),
        )
    assert authorization_requires_final_count(payload) is True


def test_r3_i1_predicate_edges_are_fail_closed() -> None:
    # An empty edit list has nothing to introduce; the final-count reader still refuses
    # it separately because a candidate of an empty plan is itself doubtful.
    assert plan_content(()) == "ordinary"
    unknown = EditContentFacts("paint", ("visible",), ("existing",))
    undefined_region = EditContentFacts("replace", ("visible",), (None,))
    undefined_entity = EditContentFacts("replace", (None,), ("existing",))
    for facts in (unknown, undefined_region, undefined_entity):
        assert plan_content((facts,)) == "introduces"
    with pytest.raises(ValueError):
        payload_edit_facts({"entities": [], "regions": [{"id": "r", "kind": "Placement"}]})
    with pytest.raises(ValueError):
        payload_edit_facts([])


_FAMILIES = ("existing", "host", "placement", "existing+placement")
_OPERATIONS = tuple(item.value for item in EditOperationKind)
_VISIBILITIES = tuple(item.value for item in EntityVisibility)
_OBSERVED = {"visible", "partial"}
_SPATIAL = {"reshape_pose", "relation", "interaction"}


def _region(
    identifier: str,
    kind: str,
    targets: list[str],
    *,
    parent: str | None = None,
) -> dict[str, object]:
    existing = kind == "existing"
    return {
        "id": identifier,
        "kind": kind,
        "target_entity_ids": targets,
        "sam_text": "target item" if existing else None,
        "selection": "one" if existing else None,
        "selector_box_xyxy_norm": None,
        "parent_region_id": parent,
        "box_xyxy_norm": None if existing else [0.25, 0.25, 0.75, 0.75],
        "purpose": "Generated region for the I1 property.",
    }


@settings(deadline=None, suppress_health_check=[HealthCheck.filter_too_much])
@given(
    family=st.sampled_from(_FAMILIES),
    operation=st.sampled_from(_OPERATIONS),
    visibility=st.sampled_from(_VISIBILITIES),
    footprint_target=st.sampled_from(("e1", "e2")),
    edit_targets=st.sampled_from((("e1",), ("e2",), ("e1", "e2"))),
)
def test_r3_i1_property_operation_visibility_region_family(
    family: str,
    operation: str,
    visibility: str,
    footprint_target: str,
    edit_targets: tuple[str, ...],
) -> None:
    """Generated operation x visibility x region-family cases against an oracle.

    ``e1`` is the observed host; ``e2`` takes every visibility. Every gate (the typed
    and the raw-payload predicate, the final-count reader and support assembly) must
    agree with an oracle written from the invariant text, not from the implementation.
    """

    observed_box = [0.1, 0.1, 0.4, 0.4] if visibility in _OBSERVED else None
    entities = [
        {"id": "e1", "description": "Observed host.", "visibility": "visible",
         "box_xyxy_norm": [0.0, 0.0, 1.0, 1.0]},
        {"id": "e2", "description": "Second entity.", "visibility": visibility,
         "box_xyxy_norm": observed_box},
    ]  # fmt: skip
    regions: list[dict[str, object]] = []
    if family in {"existing", "host", "existing+placement"}:
        regions.append(_region("r-host", "existing", ["e1"]))
    if family == "host":
        regions.append(_region("r-sub", "host_subregion", ["e1"], parent="r-host"))
    if family in {"placement", "existing+placement"}:
        parent = "r-host" if family == "existing+placement" else None
        regions.append(_region("r-placement", "placement", [footprint_target], parent=parent))

    def mutate(plan: dict[str, Any]) -> None:
        plan["entities"] = entities
        plan["regions"] = regions
        plan["edits"][0].update(
            operation=operation,
            target_entity_ids=list(edit_targets),
            region_ids=[str(item["id"]) for item in regions],
            change_instruction=_EXTRA_OBJECT,
        )

    base = _request("visible")
    placement_ids = frozenset({"r-placement"}) if "placement" in family else frozenset()
    try:
        request = with_plan(base, mutate, _PERMISSIVE, approved_placement_region_ids=placement_ids)
    except ValueError:
        # Combinations the AuditPlan schema refuses never reach a gate.
        reject()
    plan = request.reviewed_plan.plan

    visibilities = {"e1": "visible", "e2": visibility}
    touched = set(edit_targets)
    if family != "placement":
        touched.add("e1")
    if "placement" in family:
        touched.add(footprint_target)
    introduces = operation == "add" or any(visibilities[item] not in _OBSERVED for item in touched)
    if introduces:
        expected = "introduces"
    elif family != "existing" and operation not in _SPATIAL:
        expected = "forbidden"
    else:
        expected = "ordinary"
    event(f"class={expected}")

    assert plan_content(plan_edit_facts(plan)) == expected
    raw_plan = plan.model_dump(mode="json")
    assert plan_content(payload_edit_facts(raw_plan)) == expected
    stored = json.dumps({"support_request": {"reviewed_plan": {"plan": raw_plan}}}).encode()
    assert authorization_requires_final_count(stored) is (expected != "ordinary")

    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    if "existing" in family or family == "host":
        request = _approved(request, executor)
    work = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    if expected == "ordinary":
        assert work.support_reason_code != "placement_not_permitted"
    else:
        assert executor.calls == 0 and work.edit_request is None
        assert work.support_reason_code == "placement_not_permitted"
