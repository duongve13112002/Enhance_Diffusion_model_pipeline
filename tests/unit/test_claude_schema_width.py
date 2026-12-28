"""Claude Structured Outputs compiler budgets, exercised without provider calls."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, RequirementKind
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import run_negation_judgement
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_requirement_provider import _source_images
from image_correction.claude_schema import (
    project_claude_response_schema,
    validate_claude_schema_budget,
)
from image_correction.claude_settings import ClaudeSettings
from image_correction.concept_selection_prompts import _relations_schema, _selection_schema
from image_correction.contracts import CorrectionPolicy, PlannerWireRevision
from image_correction.count_reader import CountReader, count_targets
from image_correction.count_source_counter import SOURCE_COUNT_SCHEMA
from image_correction.fold_order_check import order_check_response_schema
from image_correction.generation_reference_verification import response_schema
from image_correction.merged_vlm_contract import (
    build_merged_request,
    project_merged_reply_schema,
)
from image_correction.model_memory_pass import RESPONSE_SCHEMA as MEMORY_SCHEMA
from image_correction.observation_audit import (
    edit_schema,
    observation_schema,
    placement_schema,
)
from image_correction.observation_verify import verification_schema
from image_correction.prompt_enhancement import EnhancementOutput, SameIntentOutput
from image_correction.requirement_ledger import PlannerAttemptKind, planner_payload_version
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
)
from image_correction.sam_count_route import CONCEPT_SCHEMA
from image_correction.verification_contracts import VerificationPayload
from scripts.claude_schema_complexity import (
    DOCUMENTED_OPTIONAL_LIMIT,
    DOCUMENTED_UNION_LIMIT,
    measure,
)
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit.claude_fixtures import DummySecretLoader, client, image, profile, request, settings
from tests.unit.test_merged_count_noun import LIMITS as MERGED_LIMITS
from tests.unit.test_missing_object_placement import LIMITS, _vacant_region_case
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_v16_count_reader import MODEL, ReaderDouble, _ledger


def _assert_wire_budget(schema: Mapping[str, Any], budget: int) -> None:
    counts = measure(schema)
    assert counts.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT
    assert counts.union_valued_properties <= DOCUMENTED_UNION_LIMIT
    assert counts.max_optional_per_object <= budget


@pytest.mark.parametrize("predicate", [False, True], ids=["legacy", "predicate"])
@pytest.mark.parametrize("version", ["v15", "v16"])
@pytest.mark.parametrize("edit", [False, True], ids=["generation", "edit"])
@pytest.mark.parametrize("attach_source", [False, True], ids=["text-only", "with-source"])
@pytest.mark.parametrize("repair", [False, True], ids=["normal", "repair"])
def test_planner_wire_budget(
    tmp_path: Path,
    predicate: bool,
    version: PlannerWireRevision,
    edit: bool,
    attach_source: bool,
    repair: bool,
) -> None:
    # An Images Edit request may include user references. Only SOURCE is an input
    # to the requirement planner, so both zero and one reference use this schema.
    source = image()
    job = RequirementPlanningInvocation(
        request_id="compiler-budget",
        original_prompt=env("Add a bowl on the right. Keep the glass."),
        source_image=(
            PlannerImage(
                image_id=source.image_id,
                sha256=source.sha256,
                media_type=source.media_type,
                width=source.width,
                height=source.height,
                data=source.data,
            )
            if edit
            else None
        ),
        edit_instruction=edit,
        allow_cloud=True,
    )
    prompt = render_requirement_planner_prompt(
        job,
        attempt=PlannerAttemptKind.REPAIR if repair else PlannerAttemptKind.NORMAL,
        previous_content="{}" if repair else None,
        include_source_image=attach_source,
        language_fields=True,
        count_noun=True,
        relation=True,
        scoped_generation=not edit,
        predicate_generation=predicate and not edit,
        wire_revision=version,
    )
    stage = replace(
        request(),
        planner_payload_version=planner_payload_version(version),
        planner_anchor_roles=prompt.anchor_roles,
        prompt_revision=prompt.prompt_revision,
        schema=prompt.response_schema,
        system_text=prompt.system_text,
        user_text=prompt.user_text,
        images=_source_images(job, prompt),
    )
    transport, _, factory = client(tmp_path)
    kwargs, _ = transport.prepare(stage)
    schema = kwargs["output_config"]["format"]["schema"]
    _assert_wire_budget(schema, transport.settings.max_optional_parameters_per_object)
    assert len(stage.images) == int(edit and attach_source)
    assert not factory.calls


def _other_schemas(predicate: bool) -> dict[str, Mapping[str, Any]]:
    placed, group, _, _ = _vacant_region_case()
    raw, ledger = _ledger(2)
    target = ledger.requirements[-1]
    double = ReaderDouble("none")
    run_negation_judgement(
        CountReader(
            double,
            prompt=raw,
            job_id="offline",
            model=MODEL,
            targets=count_targets(ledger),
            max_reply_bytes=65536,
        ),
        questions=(NegationQuestion(target.id, target.text, (target.text,)),) if predicate else (),
        request_text=raw,
        ledger=ledger,
        timeout_seconds=12.0,
        owner_run_id="offline.auto-reference-negation",
        count_enabled=True,
    )
    (reader_call,) = double.calls
    merged = build_merged_request(
        env("Two cups on a table. No spoons."),
        (),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=MERGED_LIMITS,
        language_fields=True,
        predicate_generation=predicate,
    )
    verdict_rows = (
        ("Add a bowl", True, RequirementKind.ENTITY),
        ("Two cups", True, RequirementKind.COUNT),
        ("No spoons", True, RequirementKind.NEGATIVE),
    )
    return {
        "audit/legacy": AuditPlan.model_json_schema(mode="validation"),
        "audit/observations": observation_schema(
            placed, not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS, anchor_observations=True
        ),
        "audit/edit": edit_schema(placed, group.indices, CorrectionPolicy()),
        "audit/placement": placement_schema(placed, group, LIMITS),
        "verification/legacy": VerificationPayload.model_json_schema(mode="validation"),
        "verification/edit": verification_schema(
            verdict_rows, ("Keep the glass",), sources=frozenset({1})
        ),
        "verification/global": verification_schema(
            verdict_rows, ("Keep the glass",), require_global_structure=True
        ),
        "verification_primary/generation": verification_schema(
            verdict_rows,
            (),
            generation=True,
            predicate_rows=frozenset({2}) if predicate else frozenset(),
        ),
        "planner/fold-order": order_check_response_schema(),
        "reader/count-or-coalesced": reader_call["response_schema"],
        "count/SOURCE": SOURCE_COUNT_SCHEMA,
        "merged_vlm_primary/generate/normal-and-repair": project_merged_reply_schema(merged),
        "merged_vlm_primary/edit/normal-and-repair": project_merged_reply_schema(
            replace(merged, mode="edit", inventories=False)
        ),
        "merged_vlm_primary/without-plan": project_merged_reply_schema(
            replace(merged, plan_required=False, plan_segments=(), inventories=False)
        ),
        "reference_verify_primary": response_schema(["R1", "R2"]),
        "model_memory_confirm": MEMORY_SCHEMA,
        "concept_select_primary/selection": _selection_schema(["C1", "C2"], 256),
        "concept_select_primary/relations": _relations_schema(["C1", "C2"]),
        "sam_concept": CONCEPT_SCHEMA,
        "prompt_enhancement_primary/rewrite": EnhancementOutput.model_json_schema(),
        "prompt_enhancement_primary/same-intent": SameIntentOutput.model_json_schema(),
    }


@pytest.mark.parametrize("predicate", [False, True], ids=["legacy", "predicate"])
def test_other_claude_roles_fit_wire_budget(predicate: bool) -> None:
    budget = settings().max_optional_parameters_per_object
    for shape, raw_schema in _other_schemas(predicate).items():
        wire = project_claude_response_schema(raw_schema)
        try:
            _assert_wire_budget(wire, budget)
            validate_claude_schema_budget(wire, max_optional_parameters_per_object=budget)
        except (AssertionError, ValueError) as error:
            pytest.fail(f"{shape}: {measure(wire)}: {error}")


@pytest.mark.parametrize("value", [None, 0, -1, True, 1.5, "12"])
def test_per_object_budget_refuses_invalid_value(value: object) -> None:
    with pytest.raises(ValidationError, match="max_optional_parameters_per_object"):
        settings(max_optional_parameters_per_object=value)


def test_per_object_budget_is_required() -> None:
    raw = profile()
    del raw["max_optional_parameters_per_object"]
    with pytest.raises(
        ValidationError, match="Claude profile must declare every setting explicitly"
    ):
        ClaudeSettings.model_validate(raw)


async def test_per_object_budget_override_refuses_nested_growth_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema: dict[str, Any] = {
        "type": "object",
        "required": ["row"],
        "properties": {"row": {"type": "object", "properties": {"first": {"type": "string"}}}},
    }
    stage = replace(request(), schema=schema)
    secret = DummySecretLoader()
    transport, ledger, factory = client(
        tmp_path, configured=settings(max_optional_parameters_per_object=1), secret=secret
    )
    transport.prepare(stage)
    schema["properties"]["row"]["properties"]["second"] = {"type": "string"}
    grown = replace(stage, schema=schema)

    def unexpected_reservation(*args: object, **kwargs: object) -> None:
        pytest.fail("an oversized schema reached ledger reservation")

    monkeypatch.setattr(ledger, "reserve", unexpected_reservation)
    with pytest.raises(ClaudeSetupError, match="per-object optional parameter budget"):
        await transport.complete(grown, dict)
    assert secret.calls == 0
    assert not factory.calls
    allowed, _, _ = client(tmp_path, configured=settings(max_optional_parameters_per_object=2))
    allowed.prepare(grown)
