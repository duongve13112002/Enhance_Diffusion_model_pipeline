"""R3-ROUTE-A-W2 composition: the production stages carry the route-A stage and its picks.

Labelled doubles only: the Claude client is ``ScriptedClaude``, the knowledge pool the
``PoolDouble``, the freeze service the GEN-RETRIEVAL ``V3Service`` behind ``MockTransport``, and
the merged step a recording stub. ``no_network`` fails any socket; composition is inert (no key
file is read). Nothing here is live evidence of Claude, the pool or the knowledge service.

Invariant under test: the stage is composed exactly when the profile carries the block (else
None, nothing read), from the profile's own values and the shared ledger; a pick travels only
beside the merged call that binds it, and a pick that cannot travel is recorded as such and the
keyword keeps the cosine path.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.concept_selection_schema import (
    ConceptSelectionRecord,
    assets_outside_pick,
    parse_record,
)
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.generation_concept_selection import (
    BINDING_REFUSED,
    PICKED,
    ConceptSelectionStage,
)
from image_correction.generation_pipeline import PlanOutcome, StageContext, StageFailureError
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
    concept_selection_stage_from_settings,
)
from tests.support.generation_polarity import JudgeDouble
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.support.store_transfer import fixture_store_policy
from tests.support.vlm_backend_profiles import bind_role_to_cloud
from tests.unit.claude_fixtures import ROOT, paths
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    NOW,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.merged_vlm_service_doubles import TransportDouble, oracle, service_for, step_for
from tests.unit.route_a_doubles import PoolDouble, concept, same, selection_settings, stage_for
from tests.unit.test_generation_pipeline_runtime import (
    PLANNER,
    FakeReference,
    FakeText,
    ScriptedTransport,
    real_verifier,
    word_budget_factory,
)
from tests.unit.test_generation_polarity_admission import as_reader
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)
from tests.unit.test_merged_vlm_service import CAT, HAT
from tests.unit.test_route_a_config import block, stack
from tests.unit.test_route_a_provider import Lease, VlmClientDouble, local_stage, owned
from tests.unit.test_route_a_retrieval import V3Service

pytestmark = pytest.mark.usefixtures("no_network")

PAIR = "entity:cat, entity:hat"
JOB = "gen-job-1"
MANIFEST = ROOT / "configs/evaluation/haiku-arm-jobs-439-20261021.json"


def resolved_at(root: Path, raw: dict[str, Any]) -> Any:
    paths(root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    target = root / "configs/evaluation"
    target.mkdir(parents=True, exist_ok=True)
    (target / MANIFEST.name).write_bytes(MANIFEST.read_bytes())
    raw["correction"] = None
    # The generation-only fixture uses the 439 stack's Claude verifier.
    bind_role_to_cloud(raw, "generation_verifier")
    without_partial_results(raw)
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)


# --- composition --------------------------------------------------------------------------------


def test_the_stage_is_composed_from_the_profile_values_and_the_shared_ledger(
    project_tmp: Path,
) -> None:
    resolved = resolved_at(project_tmp / "on", stack())
    claude = resolved.settings.claude
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)

    built = concept_selection_stage_from_settings(resolved, ledger=ledger)

    assert isinstance(built, ConceptSelectionStage)
    record = built.new_record()
    selection = resolved.settings.generation_pipeline.retrieval.concept_selection
    assert (record.prompt_id, record.prompt_sha256) == (
        selection.prompt_id,
        selection.prompt_sha256,
    )
    assert (record.window_decision, record.arm_role) == ("439", "concept_select_primary")
    assert record.max_calls_per_job == selection.max_calls_per_job == 3
    assert record.arm_id == claude.escalation.primary_vlm_arm.arm_id


def test_without_the_block_nothing_is_composed_even_without_a_ledger(project_tmp: Path) -> None:
    raw = stack(("merged-concepts", "claude-haiku-primary-arm", "claude-haiku-primary-verifier"))
    resolved = resolved_at(project_tmp / "off", raw)

    assert concept_selection_stage_from_settings(resolved, ledger=None) is None


def test_the_block_without_a_ledger_fails_the_composition(project_tmp: Path) -> None:
    resolved = resolved_at(project_tmp / "noledger", stack())

    with pytest.raises(ClaudeSetupError, match="ledger"):
        concept_selection_stage_from_settings(resolved, ledger=None)


def test_the_block_reads_its_own_values_not_a_second_copy(project_tmp: Path) -> None:
    raw = stack()
    block(raw)["max_calls_per_job"] = 2
    resolved = resolved_at(project_tmp / "two", raw)
    ledger = ClaudeCallLedger(resolved.project_paths, resolved.settings.claude.ledger)

    built = concept_selection_stage_from_settings(resolved, ledger=ledger)

    assert built is not None and built.new_record().max_calls_per_job == 2


# --- picks and the merged call ------------------------------------------------------------------


class MergedStub:
    """A labelled stand-in for the merged step: records what ``apply`` was handed."""

    def __init__(self) -> None:
        self.route_a: list[Any] = []

    def apply(self, merged: Any, bundle: Any, *, route_a: Any = None) -> Any:
        self.route_a.append(route_a)
        return bundle


def generator_clients(_generator: Any) -> GeneratorClients:
    return GeneratorClients(FakeText(), FakeReference())  # type: ignore[arg-type]


def production(
    service: V3Service,
    stage: ConceptSelectionStage | None,
    merged: Any,
    *,
    catalogue_required: bool = False,
) -> ProductionGenerationStages:
    selection = (
        stage._settings if stage is not None and catalogue_required else selection_settings()
    )
    settings = pipeline_settings(
        retrieval=retrieval_settings(
            concept_selection=selection,
            catalogue_required=catalogue_required,
            **({"reference_verification": REFERENCE_VERIFICATION} if catalogue_required else {}),
        )
    )
    # The trusted judge asks only under ``language_fields.mode: required`` with a judge reader.
    fields = PLANNER.language_fields
    judged = fields.model_copy(
        update={
            "mode": "required",
            "reviewed_second_reader": fields.reviewed_second_reader.model_copy(
                update={"mode": "judge"}
            ),
        }
    )
    return ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER.model_copy(update={"language_fields": judged}),
        planner=object(),  # type: ignore[arg-type]
        enhancer=None,
        clients=generator_clients,
        retrieval_client_factory=lambda: _client(service),
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        merged=merged,
        concept_stage=stage,
        # Labelled double: the profile's second reader affirms every requested keyword.
        second_reader=as_reader(JudgeDouble({"N1": "affirmed", "N2": "affirmed"})),
        transfer_reader_policy=fixture_store_policy(),
    )


def context() -> StageContext:
    return StageContext(
        job_id=JOB,
        submission=resolved_submission(PAIR, None, 1, GENERATOR, None, True),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


async def planned(built: ProductionGenerationStages) -> Any:
    """A plan whose keyword set the stage has picked for (the first keyword says ``same``)."""

    _, ledger = tags_ledger(PAIR)
    base = PlanOutcome(ledger, _keyword_set(PAIR), "qwen", "qwen-planner")
    selection = await built.select_concepts(context(), base)
    return replace(base, concept_selection=selection)


def pick_stage(
    root: Path, original_sha: str, pool: PoolDouble | None = None
) -> ConceptSelectionStage:
    stage, _store, _claude, _pool = stage_for(
        root,
        same("C1", of=1),
        same("C1", of=1),
        pool=pool or PoolDouble(default=[concept(1)]),
    )
    stage._provider._manifest = ArmJobManifest(  # type: ignore[attr-defined]
        "439", "0" * 64, frozenset({("generate", original_sha)})
    )
    return stage


@pytest.mark.asyncio
async def test_a_pick_travels_with_the_merged_call_and_the_binding_is_noted(
    project_tmp: Path,
) -> None:
    _, ledger = tags_ledger(PAIR)
    pool = PoolDouble(
        {
            "cat": [concept(1, ["asset-cat-1", "asset-cat-2"])],
            "hat": [concept(2, ["asset-hat-1"])],
        }
    )
    stage = pick_stage(project_tmp / "with", ledger.original_prompt_sha256, pool)
    service = V3Service(_refs(_keyword_set(PAIR)))
    merged = MergedStub()
    built = production(service, stage, merged)
    plan = await planned(built)
    # A real merged outcome, from an explicitly labelled in-memory model transport.
    merged_service = service_for(
        TransportDouble(default=oracle({"cat_c": "wanted", "hat_c": "wanted"}, prompt=PAIR))
    )
    merged_outcome = await merged_service.run(step_for(PAIR, job_id=JOB, concepts=(CAT, HAT)))
    assert merged_outcome.call.reply is not None
    plan = replace(plan, merged=merged_outcome)
    assert plan.concept_selection is not None and plan.concept_selection.picks

    outcome = built.retrieve(
        context(),
        plan,
        now=NOW,
        horizon=NOW + timedelta(seconds=600),
        generator_max_reference_images=4,
    )

    assert len(outcome.route_a_picks) == len(plan.concept_selection.picks)
    assert merged.route_a == [outcome.route_a_picks]
    document = built.concept_selection_record(JOB)
    assert document is not None
    assert all(row["outcome"] != BINDING_REFUSED for row in document["keywords"])
    # The record's assets are the frozen bundle's assets for each keyword, inside the pick.
    parsed = parse_record(document)
    assert isinstance(parsed, ConceptSelectionRecord)
    for row in parsed.keywords:
        frozen = sorted(
            {
                item.reference_asset_id
                for item in outcome.bundle.references
                if row.keyword_id in item.keyword_ids
            }
        )
        assert row.outcome == PICKED and row.bound_assets == frozen and frozen
    assert assets_outside_pick(parsed) == {}


@pytest.mark.asyncio
async def test_the_stage_is_handed_the_prompts_the_keyword_offsets_index_with_their_digests(
    project_tmp: Path,
) -> None:
    _, ledger = tags_ledger(PAIR)
    stage = pick_stage(project_tmp / "sources", ledger.original_prompt_sha256)
    seen: dict[str, Any] = {}
    real_select = stage.select

    async def spy(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return await real_select(**kwargs)

    stage.select = spy  # type: ignore[method-assign]
    built = production(V3Service(_refs(_keyword_set(PAIR))), stage, MergedStub())
    base = PlanOutcome(ledger, _keyword_set(PAIR), "qwen", "qwen-planner")

    await built.select_concepts(context(), base)

    sources = seen["sources"]
    assert sources.texts == {"original": context().submission.prompt}
    assert sources.sha256 == {
        "original": base.keyword_set.original_prompt_sha256,  # type: ignore[union-attr]
        "caller_enhanced": base.keyword_set.enhanced_prompt_sha256,  # type: ignore[union-attr]
    }


@pytest.mark.parametrize("merged_step", [False, True])
@pytest.mark.asyncio
async def test_a_pick_without_the_merged_call_never_travels_and_is_recorded_as_unbound(
    project_tmp: Path, merged_step: bool
) -> None:
    _, ledger = tags_ledger(PAIR)
    stage = pick_stage(project_tmp / f"without-{merged_step}", ledger.original_prompt_sha256)
    service = V3Service(_refs(_keyword_set(PAIR)))
    merged = MergedStub() if merged_step else None
    built = production(service, stage, merged)
    plan = await planned(built)  # plan.merged stays None: the merged call did not run
    document = built.concept_selection_record(JOB)
    assert document is not None
    assert any(row["outcome"] == PICKED for row in document["keywords"])

    outcome = built.retrieve(
        context(),
        plan,
        now=NOW,
        horizon=NOW + timedelta(seconds=600),
        generator_max_reference_images=4,
    )

    assert outcome.route_a_picks == () and outcome.route_a_refusal is None
    assert all("concept_id" not in str(r.content) for r in service.requests)
    after = built.concept_selection_record(JOB)
    assert after is not None
    picked = [row for row in after["keywords"] if row["detail"] == "merged_call_missing"]
    assert picked and all(row["outcome"] == BINDING_REFUSED for row in picked)
    assert merged is None or merged.route_a == []


@pytest.mark.asyncio
async def test_local_laptop_catalogue_affirms_and_binds_without_the_merged_stage() -> None:
    pool = PoolDouble({"cat": [concept(1, ["asset-cat-1", "asset-cat-2"])]})
    client = VlmClientDouble(
        owned('{"reading":"The query names the concept.","relations":{"C1":"same"}}')
    )
    stage, _ = local_stage(Lease(client), pool=pool)
    service = V3Service(_refs(_keyword_set(PAIR)))
    built = production(service, stage, None, catalogue_required=True)
    outcome = built.retrieve(
        context(),
        await planned(built),
        now=NOW,
        horizon=NOW + timedelta(seconds=600),
        generator_max_reference_images=4,
    )
    assert len(client.calls) == 1
    assert len(outcome.bundle.route_a) == 1
    assert outcome.bundle.route_a[0].asset_ids == ("asset-cat-1", "asset-cat-2")
    assert {record.reference_asset_id for record in outcome.bundle.references} <= {
        "asset-cat-1",
        "asset-cat-2",
    }
    assert len(outcome.catalogue_unselected) == 1


@pytest.mark.asyncio
async def test_a_stage_that_is_absent_with_the_block_present_fails_closed(
    project_tmp: Path,
) -> None:
    built = production(V3Service(_refs(_keyword_set(PAIR))), None, None)
    _, ledger = tags_ledger(PAIR)
    plan = PlanOutcome(ledger, _keyword_set(PAIR), "qwen", "qwen-planner")

    with pytest.raises(StageFailureError) as raised:
        await built.select_concepts(context(), plan)

    assert raised.value.code == "concept_selection_not_configured"
    assert built.concept_selection_record(JOB) is None


@pytest.mark.asyncio
async def test_the_job_record_is_dropped_on_release(project_tmp: Path) -> None:
    _, ledger = tags_ledger(PAIR)
    stage = pick_stage(project_tmp / "release", ledger.original_prompt_sha256)
    built = production(V3Service(_refs(_keyword_set(PAIR))), stage, MergedStub())
    await planned(built)
    assert built.concept_selection_record(JOB) is not None

    await built.release(JOB)

    assert built.concept_selection_record(JOB) is None


@pytest.mark.asyncio
async def test_a_negated_object_is_no_keyword_and_never_reaches_the_pool_or_the_model(
    project_tmp: Path,
) -> None:
    text = "entity:cat, negative:hat"
    _, ledger = tags_ledger(text)
    pool = PoolDouble(default=[concept(1)])
    stage = pick_stage(project_tmp / "negated", ledger.original_prompt_sha256, pool)
    built = production(V3Service({}), stage, MergedStub())
    keyword_set = _keyword_set(text)
    assert [item.query for item in keyword_set.requested] == ["cat"]

    selection = await built.select_concepts(
        context(), PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner")
    )

    assert [request.text for request in pool.requests] == ["cat"]
    assert [item.requirement_id for item in selection.route_a_picks()] == [
        keyword_set.requested[0].requirement_id
    ]
