"""R-261, R-267. CPU-only labelled planner and provider doubles for QA 1226."""

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    ObservationType,
    Requirement,
    RequirementStatus,
)
from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.auto_reference_synthesis import instruction_for, keyword_subject
from image_correction.observation_audit import ObservationVerdict, _requirement_payload
from image_correction.prompt_enhancement import ORIGINAL_WITH_REFERENCES
from image_correction.reference_prompt_compiler import plan_reference_subject
from image_correction.requirement_ledger import RequirementPlannerPayload
from image_correction.requirement_planner import (
    RequirementPlannerService,
    _trusted,
    merged_repair_drops_bindings,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.generation_polarity import planner_attempt
from tests.unit.generation_pipeline_doubles import pipeline_settings
from tests.unit.test_audit_plan import valid_plan, validation_context
from tests.unit.test_generation_enhancement import GenHarness
from tests.unit.test_generation_pipeline_runtime import (
    context,
    enabled_references,
    references_and_images,
    stages,
    tags_plan,
)
from tests.unit.test_generation_retrieval import PLANNER
from tests.unit.test_planner_binding_invariants import PROVIDERS, typed_wire
from tests.unit.test_planner_contract_v3 import Item, build, env, planner_service
from tests.unit.test_requirement_planner import invocation


def edit_work(text: str) -> Any:
    return invocation(raw=text, allow_cloud=True).model_copy(
        update={"enhanced_prompt": None, "edit_instruction": True}
    )


def split_replies(
    kind: str, tags: tuple[str | None, str | None], parent_tag: str | None = "attribute"
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    prefix: list[Item] = [] if kind == "entity" else [("cup", "entity", None)]
    owner = [0] if prefix else None
    text = "cup red shiny" if prefix else "red shiny"
    first = typed_wire([*prefix, ("red shiny", kind, owner)])
    repair = typed_wire([*prefix, ("red", kind, owner), ("shiny", kind, owner)])
    first["requirements"][-1]["atomic"] = False
    if parent_tag is not None:
        first["requirements"][-1]["change_kind"] = parent_tag
    for row, tag in zip(repair["requirements"][-2:], tags, strict=True):
        if tag is not None:
            row["change_kind"] = tag
    return text, first, repair


@pytest.mark.parametrize("kind", ["entity", "identity", "attribute"])
@pytest.mark.parametrize(
    "tags", [("attribute", "attribute"), ("attribute", "style"), (None, "attribute")]
)
def test_standalone_edit_requires_the_parent_tag_on_each_piece(
    kind: str, tags: tuple[str | None, str | None]
) -> None:
    text, first, second = split_replies(kind, tags)
    provider = PROVIDERS["claude"]([json.dumps(first), json.dumps(second)])
    ledger = asyncio.run(planner_service(provider, repair=1).plan(edit_work(text))).ledger
    expected = tags == ("attribute", "attribute")
    assert _trusted(ledger) == expected, [item.code for item in ledger.diagnostics]
    if not expected:
        assert "planner_repair_dropped_requirement" in {d.code for d in ledger.diagnostics}


@given(
    st.sampled_from(["entity", "attribute", "identity"]),
    st.sampled_from([None, "attribute", "style"]),
    st.sampled_from([None, "attribute", "style"]),
    st.sampled_from([None, "attribute", "style"]),
)
def test_merged_split_edit_permission_is_exact(
    kind: str, parent: str | None, left: str | None, right: str | None
) -> None:
    text, first, second = split_replies(kind, (left, right), parent)
    payload = RequirementPlannerPayload.model_validate(second)
    prefix: list[Item] = [] if kind == "entity" else [("cup", "entity", None)]
    target = [0] if prefix else None
    ledger = build(text, [*prefix, ("red", kind, target), ("shiny", kind, target)])
    rows = tuple(
        row.model_copy(update={"change_kind": item.change_kind})
        for row, item in zip(ledger.requirements, payload.requirements, strict=True)
    )
    repaired = ledger.model_copy(update={"requirements": rows})
    for editing in (True, False):
        dropped = merged_repair_drops_bindings(
            env(text),
            RequirementPlannerPayload.model_validate(first),
            repaired,
            None,
            edit_instruction=editing,
        )
        assert dropped == (editing and (parent != left or parent != right))


@pytest.mark.parametrize("denied", [False, True])
@pytest.mark.parametrize("separate_negative", [False, True])
def test_checked_ledger_binds_the_stored_edit_instruction(
    denied: bool, separate_negative: bool
) -> None:
    name = "sombrero nón quai thao"
    text = "sombrero unlike Fedora" if denied else name
    items: list[Item] = [
        ("sombrero", "entity", None),
        ("Fedora" if denied else name, "identity", [0]),
    ]
    if separate_negative:
        text += ", no patio"
        items.extend([("patio", "entity", None), ("no patio", "negative", [2])])
    body = typed_wire(items)
    quotes = {"patio": "no patio", "no patio": "no"}
    if denied:
        quotes["Fedora"] = "unlike"
    for row in body["requirements"]:
        quote = quotes.get(row["excerpt"])
        row["polarity"] = "negative" if quote else "affirmative"
        if quote:
            row["negation_quote"] = quote
    # A scripted offline reply with the polarity reader identity the test profile lists.
    provider = PROVIDERS["claude"]([json.dumps(body)])
    service: RequirementPlannerService = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        timeout_seconds=30.0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    ledger = asyncio.run(service.plan(edit_work(text))).ledger
    assert _trusted(ledger), [d.code for d in ledger.diagnostics]
    ledger = ledger.model_copy(update={"planner_attempts": (planner_attempt(),)})
    extracted = extract_reference_keywords(
        ledger, None, original=env(text), planner_settings=PLANNER, max_keywords=4
    )
    keyword = extracted.requested[0]
    expected = "sombrero" if denied else name
    assert keyword.query == expected
    verdict = ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "different")
    absent = ObservationVerdict(RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED, "absent")
    verdicts = tuple(
        absent if row.kind.value == "negative" else verdict for row in ledger.requirements
    )
    rows = _requirement_payload(ledger, verdicts)
    stored = tuple(Requirement.model_validate_json(json.dumps(row)) for row in rows)
    plan: Any = SimpleNamespace(requirements=stored)
    subject = keyword_subject(plan, keyword.requirement_id)
    assert subject == expected
    identity = next(row.id for row in stored if row.kind.value == "identity")
    assert plan_reference_subject(stored, (identity,)) == expected
    assert plan_reference_subject(stored, (identity, keyword.requirement_id)) == expected
    assert instruction_for(EditOperationKind.ATTRIBUTE, subject) == (
        f"Change the {expected} so that it meets the requirements listed for this change."
    )


def test_reference_subject_cannot_be_authored_by_an_auditor() -> None:
    payload: dict[str, Any] = valid_plan()
    row = payload["requirements"][0]
    properties = AuditPlan.model_json_schema()["$defs"]["Requirement"]["properties"]
    assert "reference_subject" not in properties
    assert "reference_subject" not in Requirement.model_validate(row).model_dump()
    row["reference_subject"] = "unbound"
    with pytest.raises(ValidationError, match="reference_subject"):
        AuditPlan.validate_model_reply(payload, context=validation_context())
    # An old plan has no affirmative proof, even if a typed exclusion carried all offsets.
    old = Requirement.model_validate({k: v for k, v in row.items() if k != "reference_subject"})
    assert plan_reference_subject((old,), (old.id,)) == old.text


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, "rewrite_refused"])
@pytest.mark.parametrize(
    "policy, send", [("original", True), ("enhance", True), ("original", False)]
)
async def test_an_unavailable_merged_candidate_only_caps_a_required_rewrite(
    reason: str | None, policy: str, send: bool
) -> None:
    settings = enabled_references(pipeline_settings())
    enhancement = settings.enhancement.model_copy(update={"with_references": policy})
    harness = GenHarness(with_references=policy)
    runtime, _, _ = stages(
        settings=settings.model_copy(update={"enhancement": enhancement}), enhancer=harness.enhancer
    )
    runtime._merged = Mock()
    merged: Any = SimpleNamespace(candidate_prompt=None, fallback_reason=reason) if reason else None
    plan = replace(tags_plan(), merged=merged)
    records, images = references_and_images(int(send))
    result = await runtime.prepare_prompt(context(), plan, records, images)
    assert result.send_references == send
    if policy == "original" and send:
        assert result.cap_reasons == ()
        assert result.lineage["reason"] == ORIGINAL_WITH_REFERENCES
        assert result.generator_prompt.splitlines()[0] == context().submission.prompt
    else:
        assert result.cap_reasons == ("enhancement_unavailable",)
    assert harness.calls == [] and harness.entered == 0
