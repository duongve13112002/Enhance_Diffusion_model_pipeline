"""R-261: repair evidence cannot be reconstructed from prose overlap."""

import json

from image_correction.audit_plan import ChangeKind, RequirementKind
from image_correction.requirement_planner import (
    EntityKindBinding,
    ReplyObligation,
    _reply_obligations,
    _retagged_entities,
    _unmet_obligations,
)
from tests.unit.test_planner_contract_v3 import build, env, wire


def test_non_atomic_obligation_is_not_kept_by_one_contained_fragment() -> None:
    ledger = build("cat red and blue", [("cat", "entity", None), ("red", "attribute", [0])])
    obligation = ReplyObligation(4, 16, RequirementKind.ATTRIBUTE, False, None)
    assert _unmet_obligations(frozenset({obligation}), ledger.requirements) == frozenset(
        {obligation}
    )


def test_entity_change_binding_needs_its_exact_source_declaration() -> None:
    ledger = build("red cat", [("cat", "entity", None)])
    binding = EntityKindBinding(0, 7, ChangeKind.OBJECT_ADD)
    assert _retagged_entities(frozenset({binding}), ledger.requirements) == frozenset({binding})


def test_model_declared_entities_are_repair_obligations_too() -> None:
    text = "cat dog"
    first = wire([("cat", "entity", None), ("dog", "entity", None)])
    first["coverage_complete"] = False
    obligations = _reply_obligations(
        env(text), json.dumps(first), max_response_bytes=1_048_576, wire_revision="v15"
    )
    assert {item.kind for item in obligations} == {RequirementKind.ENTITY}
    repaired = build(text, [("cat", "entity", None)])
    unmet = _unmet_obligations(obligations, repaired.requirements)
    assert {(item.start, item.end) for item in unmet} == {(4, 7)}
