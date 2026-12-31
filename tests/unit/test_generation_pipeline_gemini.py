"""R3 GEN-GEMINI-PIPELINE-WIRING: the hosted Gemini generator inside the generation pipeline.

Fail-closed invariant under test (an allowlist, not a denylist): a job ends ``completed`` only
when ``allow_cloud`` was set, the call slots were reserved atomically in the generator's own
ledger, every reference either carried a verified cloud grant or was withheld (the job is
then capped ``cloud_references_forbidden``), the candidate identity matched the configured
generator and no cap is open. Every other path ends ``failed``, ``needs_review`` or a cap,
never a fallback to a local generator.

Test IDs name the Gemini pre-mortem rows
(``tasks/archive/closed-20261231/R3_GEN_GEMINI_WIRING_PREMORTEM_GEMINI.md``). Labelled doubles only:
``FakeInteractions`` stands in for the Gemini transport (reused from ``test_gemini_generator``),
``HybridStages`` runs the real ``ProductionGenerationStages`` for the generation-side stages over a
scripted planner and acceptance, and the knowledge service is the JSON double of the GEN-RETRIEVAL
tests. Nothing here is live inference; no key is read.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
import yaml
from google.genai import errors as genai_errors

from image_correction import gemini_generator
from image_correction.config import (
    GenerationRosterStyleSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.gemini_call_ledger import GeminiCallRole
from image_correction.gemini_generator import (
    GeminiGenerator,
    GeminiGeneratorError,
    gemini_generator_identity,
)
from image_correction.gemini_models import GeminiModelKind
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    GeneratedChunk,
    GenerationPipelineError,
    GenerationSubmission,
    GeneratorCallError,
    GeneratorLimits,
    PlanOutcome,
    PromptOutcome,
    StageContext,
)
from image_correction.generation_pipeline_runtime import (
    CAP_CLOUD_REFERENCES_FORBIDDEN,
    FAMILY_GEMINI,
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.generation_prompt_budget import (
    PROMPT_NOT_ENCODABLE_CODE,
    PROMPT_TOKENIZER_SETUP_CODE,
    PROMPT_TOO_LONG_CODE,
    GeminiCharacterBudget,
    PromptBudgetError,
    gemini_prompt_limit,
)
from image_correction.generation_registry import GenerationCall
from image_correction.generation_retrieval import retrieve_generation_references
from image_correction.image_generation import GenerationError
from image_correction.prompt_enhancement import EnhancementResult
from image_correction.references import RightsDecision
from image_correction.requirement_runtime import configured_store_transfer_policy
from image_correction.vlm_prompts import GENERATION_ENHANCER_PROMPT_IDS
from tests.support.generation_polarity import JudgeDouble
from tests.support.store_transfer import fixture_store_policy
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.test_gemini_generator import (
    DUMMY_KEY,
    FakeInteractions,
    build,
    committed,
    encoded,
    gemini_settings,
    interaction,
    overlaid,
)
from tests.unit.test_generation_pipeline_failures import ACTOR, dated, finished
from tests.unit.test_generation_pipeline_runtime import FakeEnhancer
from tests.unit.test_generation_polarity_admission import as_reader
from tests.unit.test_generation_retrieval import (
    PLANNER,
    Service,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)

State = GenerationJobState
GEMINI = "gemini"
PAIR = "entity:cat, entity:hat"
JOB = "gen-0123456789abcdef01234567"
COLORS = ("red", "green", "blue", "yellow")
GRANTED: dict[str, Any] = {"cloud": RightsDecision.GRANTED, "cloud_retention": True}


def distinct(count: int = 4) -> list[object]:
    """One response per call with a different image, so no two candidates are duplicates."""

    return [
        interaction(((encoded(color=COLORS[index % len(COLORS)]), "image/jpeg"),))
        for index in range(count)
    ]


def granted_refs(keyword_set: Any, **changes: Any) -> dict[str, list[Ref]]:
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    return {
        cat: [Ref("cat-1", raw=0.9, **GRANTED), Ref("cat-2", raw=0.8, **GRANTED)],
        hat: [Ref("hat-1", raw=0.85, **{**GRANTED, **changes})],
    }


def cloud_context(allow_cloud: bool = True) -> StageContext:
    return StageContext(
        job_id=JOB,
        submission=resolved_submission(PAIR, None, 1, GEMINI, None, allow_cloud),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


class HybridStages(ScriptedStages):
    """TEST DOUBLE: scripted planner and acceptance, real production generation stages."""

    def __init__(self, settings: Any, production: ProductionGenerationStages) -> None:
        super().__init__(settings)
        self.production = production
        self.plan_text = PAIR
        self.chunks: list[GeneratedChunk] = []

    def limits(self, generator_id: str) -> GeneratorLimits:
        return self.production.limits(generator_id)

    def plan_calls(self, generator_id: str, n: int, seed: int | None) -> tuple[GenerationCall, ...]:
        return self.production.plan_calls(generator_id, n, seed)

    async def remaining_cloud_calls(self, generator_id: str) -> int | None:
        self.calls.setdefault("remaining", []).append(generator_id)
        return await self.production.remaining_cloud_calls(generator_id)

    def retrieve(self, context: StageContext, plan: PlanOutcome, **kwargs: Any) -> Any:
        self._log("retrieve", context)
        return self.production.retrieve(context, plan, **{**kwargs, "now": NOW, "horizon": NOW})

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: Any,
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        self._log("prepare_prompt", context)
        await self._behave(self.on_prepare, context)
        return await self.production.prepare_prompt(context, plan, references, images)

    async def fallback_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: Any,
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        self._log("fallback_prompt", context)
        return await self.production.fallback_prompt(context, plan, references, images)

    async def generate_call(
        self, context: StageContext, call: GenerationCall, prompt: str, references: Sequence[bytes]
    ) -> GeneratedChunk:
        self._log("generate_call", context)
        self.calls.setdefault("generate_args", []).append((call, prompt, tuple(references)))
        chunk = await self.production.generate_call(context, call, prompt, references)
        self.chunks.append(chunk)
        return chunk

    async def release(self, job_id: str) -> None:
        await self.production.release(job_id)
        await super().release(job_id)


class Harness:
    """The real Gemini stages and generator behind a scripted planner and acceptance."""

    def __init__(
        self,
        project_tmp: Path,
        *,
        refs: Any = None,
        transport: FakeInteractions | None = None,
        deadlines: Any = None,
        **changes: Any,
    ) -> None:
        self.entry = gemini_settings(**changes)
        base = pipeline_settings(retrieval=retrieval_settings())
        if deadlines is not None:
            base = base.model_copy(update={"deadlines": deadlines})
        generators = {**base.generators, GEMINI: self.entry}
        self.settings = base.model_copy(update={"generators": generators})
        keyword_set = _keyword_set(PAIR)
        if refs is None:
            refs = _refs(keyword_set)
        elif callable(refs):
            refs = refs(keyword_set)
        self.service = Service(refs)
        self.transport = transport or FakeInteractions(script=distinct())
        self.generator, _, _, self.ledger = build(
            self.transport, ledger_path=project_tmp / "ledger.sqlite3", now=NOW, **changes
        )
        self.local_clients: list[str] = []
        fields = PLANNER.language_fields
        reader = fields.reviewed_second_reader.model_copy(update={"mode": "judge"})
        self.production = ProductionGenerationStages(
            settings=self.settings,
            planner_settings=PLANNER.model_copy(
                update={
                    "language_fields": fields.model_copy(update={"reviewed_second_reader": reader})
                }
            ),
            planner=object(),  # type: ignore[arg-type]
            enhancer=None,
            clients=self._no_local_client,
            retrieval_client_factory=lambda: _client(self.service),
            verifier=real_verifier(ScriptedTransport()),
            judge=None,
            second_reader=as_reader(JudgeDouble({"N1": "affirmed", "N2": "affirmed"})),
            dino_factory=lambda: None,
            prompt_budgets=lambda _id: GeminiCharacterBudget(
                self.entry, gemini_generator_identity(self.entry)
            ),
            gemini=lambda _id: self.generator,
            # The store fixtures carry the labelled-reader stamp (tests.support.store_transfer).
            transfer_reader_policy=fixture_store_policy(),
        )
        self.stages = HybridStages(self.settings, self.production)

    def _no_local_client(self, generator_id: str) -> GeneratorClients:
        self.local_clients.append(generator_id)
        raise AssertionError("a local generator client must never be built for a Gemini job")

    def open_service(self, tmp_path: Path, **kwargs: Any) -> Any:
        return dated(tmp_path, self.settings, self.stages, **kwargs)[0]

    async def run(self, tmp_path: Path, **fields: Any) -> Any:
        fields.setdefault("generator_id", GEMINI)
        fields.setdefault("allow_cloud", True)
        fields.setdefault("n", 1)
        service, _, _ = dated(tmp_path, self.settings, self.stages)
        try:
            return await finished(service, **fields)
        finally:
            await service.aclose()

    async def used(self) -> int:
        return await self.ledger.used(GeminiCallRole.GENERATION)


@pytest.fixture
def harness_for(project_tmp: Path) -> Any:
    def make(**kwargs: Any) -> Harness:
        return Harness(project_tmp, **kwargs)

    return make


def sent_images(call: dict[str, Any]) -> int:
    content = call["input"]
    parts = content if isinstance(content, list) else []
    return sum(1 for part in parts if isinstance(part, dict) and part.get("type") == "image")


# --- facts: limits, calls, the character budget (BQ-01, UN-02) -----------------------------


def test_limits_declare_a_cloud_generator_with_a_zero_reference_limit_by_default(
    harness_for: Any,
) -> None:
    harness = harness_for()
    limits = harness.production.limits(GEMINI)
    assert limits.cloud is True and limits.reference_limit == 0
    assert dict(limits.identity) == gemini_generator_identity(harness.entry)
    assert harness.production.limits(GENERATOR).cloud is False


def test_the_rights_checked_mode_offers_the_configured_reference_limit(harness_for: Any) -> None:
    harness = harness_for(cloud_references="rights_checked", max_reference_images=3)
    assert harness.production.limits(GEMINI).reference_limit == 3


def test_a_gemini_job_is_one_request_of_n_calls_and_never_split(harness_for: Any) -> None:
    harness = harness_for(max_calls_per_job=3)
    assert harness.production.plan_calls(GEMINI, 3, None) == (GenerationCall(0, 3),)
    assert harness.production.plan_calls(GEMINI, 1, None) == (GenerationCall(0, 1),)


def test_bq01_a_job_above_the_per_job_budget_is_refused_before_any_work(harness_for: Any) -> None:
    harness = harness_for(max_calls_per_job=2)
    with pytest.raises(GenerationError) as refused:
        harness.production.plan_calls(GEMINI, 3, None)
    assert refused.value.code == "cloud_budget_exhausted"


@pytest.mark.parametrize("n", [0, -1, True, 1.5])
def test_an_invalid_n_is_refused(harness_for: Any, n: Any) -> None:
    with pytest.raises(GenerationError) as refused:
        harness_for().production.plan_calls(GEMINI, n, None)
    assert refused.value.code == "inference_setting_out_of_bounds"


def test_a_seed_is_refused_because_the_provider_has_no_seed(harness_for: Any) -> None:
    with pytest.raises(GenerationError) as refused:
        harness_for().production.plan_calls(GEMINI, 1, 7)
    assert refused.value.code == "seed_unsupported"


def test_the_character_budget_is_an_upper_bound_with_the_configured_factor(
    harness_for: Any,
) -> None:
    harness = harness_for(max_prompt_characters=100, max_tokens_per_character=3)
    budget = GeminiCharacterBudget(harness.entry, gemini_generator_identity(harness.entry))
    assert budget.limit == gemini_prompt_limit(harness.entry) == 300
    assert budget.count("abcd") == 12 and budget.check("a" * 100) == 300
    with pytest.raises(PromptBudgetError) as long:
        budget.check("a" * 101)
    assert long.value.code == PROMPT_TOO_LONG_CODE
    # P3: the message carries the counted size and the limit.
    assert str(long.value).endswith("303 counted, limit 300")
    assert budget.identity == gemini_generator_identity(harness.entry)
    assert budget.evidence()["tokens_per_character"] == 3 and budget.evidence()["limit"] == 300


def test_the_character_budget_follows_a_profile_ceiling_above_65_536(harness_for: Any) -> None:
    harness = harness_for(
        max_prompt_characters=100_000, max_tokens_per_character=2, max_input_tokens=200_000
    )
    budget = GeminiCharacterBudget(harness.entry, gemini_generator_identity(harness.entry))
    assert budget.limit == gemini_prompt_limit(harness.entry) == 200_000
    assert budget.check("a" * 70_000) == 140_000


@pytest.mark.parametrize("prompt", ["a\x00b", "a\ud800b"])
def test_un02_text_no_provider_request_can_carry_is_refused(harness_for: Any, prompt: str) -> None:
    harness = harness_for()
    budget = GeminiCharacterBudget(harness.entry, gemini_generator_identity(harness.entry))
    with pytest.raises(PromptBudgetError) as refused:
        budget.check(prompt)
    assert refused.value.code == PROMPT_NOT_ENCODABLE_CODE


def test_a_non_text_prompt_and_another_model_revision_are_refused(harness_for: Any) -> None:
    harness = harness_for()
    identity = gemini_generator_identity(harness.entry)
    with pytest.raises(PromptBudgetError) as refused:
        GeminiCharacterBudget(harness.entry, identity).check(b"bytes")  # type: ignore[arg-type]
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE
    with pytest.raises(PromptBudgetError):
        GeminiCharacterBudget(harness.entry, {**identity, "model_revision": "other"})


def test_the_character_gate_follows_the_revision_of_the_configured_reviewed_model(
    harness_for: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # D8 (decision 315): the gate compares with the reviewed-table entry of the configured model,
    # not a constant. TEST-ONLY: a second reviewed image model with its own hosted revision.
    harness = harness_for()
    reviewed = gemini_generator.GEMINI_REVIEWED_MODELS
    second = dataclasses.replace(
        reviewed[harness.entry.model],
        model_id="test-only-image-model",
        hosted_revision="test-only-image-model-hosted",
    )
    monkeypatch.setattr(
        gemini_generator,
        "GEMINI_REVIEWED_MODELS",
        MappingProxyType({**reviewed, second.model_id: second}),
    )
    entry = harness.entry.model_copy(update={"model": second.model_id})
    identity = gemini_generator_identity(entry)
    assert identity["model_revision"] == "test-only-image-model-hosted"
    assert GeminiCharacterBudget(entry, identity).identity == identity
    # The first model's revision is another model's gate now, and the reverse holds too.
    with pytest.raises(PromptBudgetError) as other:
        GeminiCharacterBudget(
            entry, {**identity, "model_revision": reviewed[harness.entry.model].hosted_revision}
        )
    assert other.value.code == PROMPT_TOKENIZER_SETUP_CODE
    with pytest.raises(PromptBudgetError):
        GeminiCharacterBudget(
            harness.entry, {**gemini_generator_identity(harness.entry), "model_revision": "x"}
        )


def test_the_character_gate_refuses_a_reviewed_text_model_at_construction(harness_for: Any) -> None:
    # A2 review A finding 3: the gate is approved for image models only, whatever the identity
    # claims; the text model's own hosted revision must not open it.
    harness = harness_for()
    text_model = next(
        model
        for model in gemini_generator.GEMINI_REVIEWED_MODELS.values()
        if model.kind is GeminiModelKind.TEXT
    )
    entry = harness.entry.model_copy(update={"model": text_model.model_id})
    identity = {
        **gemini_generator_identity(harness.entry),
        "model": text_model.model_id,
        "model_revision": text_model.hosted_revision,
    }
    with pytest.raises(PromptBudgetError) as refused:
        GeminiCharacterBudget(entry, identity)
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_the_character_gate_refuses_a_model_the_reviewed_table_lacks(harness_for: Any) -> None:
    harness = harness_for()
    entry = harness.entry.model_copy(update={"model": "not-a-reviewed-model"})
    with pytest.raises(PromptBudgetError) as unreviewed:
        GeminiCharacterBudget(entry, {**gemini_generator_identity(harness.entry)})
    assert unreviewed.value.code == PROMPT_TOKENIZER_SETUP_CODE


# --- the end to end rows --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rr01_forbidden_default_sends_text_only_and_caps_the_job(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for()
    job = await harness.run(tmp_path)
    # Matched references are dropped on the cloud route: nothing leaves, the job is capped.
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.record["automatic_passes"] == []
    assert "cloud_references_forbidden" in job.record["caps"]
    assert job.record["generator_route"] == "cloud"
    assert sent_images(harness.transport.calls[0]) == 0
    assert harness.local_clients == []
    assert job.record["cloud_generation"][0]["cloud_references"]["sent"] == []


@pytest.mark.asyncio
async def test_a_job_without_matched_references_completes_text_only(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    assert job.record["caps"] == [] and job.record["generator_route"] == "cloud"
    assert sent_images(harness.transport.calls[0]) == 0
    assert await harness.used() == 1


@pytest.mark.asyncio
async def test_the_cloud_evidence_binds_provider_model_and_generator_kind(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    job = await harness.run(tmp_path, n=2)
    assert job.state is State.COMPLETED, job.record
    identity = gemini_generator_identity(harness.entry)
    cloud = job.record["cloud_generation"]
    entry = cloud[0] if isinstance(cloud, list) else cloud
    assert entry["generator_kind"] == "gemini"
    assert entry["provider_id"] == identity["provider_id"] and entry["model"] == identity["model"]
    assert entry["reserved_calls"] == 2 and len(entry["provider_response_ids"]) == 2
    assert await harness.used() == 2


@pytest.mark.asyncio
async def test_rr_rights_checked_sends_the_granted_references_with_their_lineage(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    assert job.record["caps"] == []
    assert sent_images(harness.transport.calls[0]) == 3
    lineage = job.record["cloud_generation"][0]["cloud_references"]
    assert len(lineage["sent"]) == 3 and "cat-1" in repr(lineage)
    assert len(harness.stages.calls["generate_args"][0][2]) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "denied",
    [
        {"cloud": RightsDecision.DENIED},  # RR-02: no SEND_TO_CLOUD
        {"cloud_retention": False},  # RR-04: retention not granted
        {"cloud_retention": None},  # RR-04: retention unknown
    ],
)
async def test_rr02_to_rr04_one_missing_grant_withholds_every_reference_and_caps(
    harness_for: Any, tmp_path: Path, denied: dict[str, Any]
) -> None:
    harness = harness_for(
        cloud_references="rights_checked", refs=lambda ks: granted_refs(ks, **denied)
    )
    job = await harness.run(tmp_path)
    # The roster names images by position, so a partly sendable set sends nothing at all.
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.record["automatic_passes"] == []
    assert CAP_CLOUD_REFERENCES_FORBIDDEN in job.record["caps"]
    assert sent_images(harness.transport.calls[0]) == 0


@pytest.mark.asyncio
async def test_retention_is_not_required_when_the_generator_does_not_require_it(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(
        cloud_references="rights_checked",
        require_cloud_retention=False,
        refs=lambda ks: granted_refs(ks, cloud_retention=None),
    )
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    assert sent_images(harness.transport.calls[0]) == 3


def test_rr_rights_are_recovered_only_from_the_bundle_the_outcome_binds(harness_for: Any) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    outcome = retrieve_generation_references(
        _keyword_set(PAIR),
        settings=harness.settings.retrieval,
        client_factory=lambda: _client(harness.service),
        job_id="job-r1",
        now=NOW,
        horizon=NOW,
        generator_max_reference_images=4,
        cloud_route=False,
        cancelled=lambda: False,
        transfer_reader_policy=fixture_store_policy(),
    )
    production = harness.production
    production._remember_rights("job-r1", outcome)
    assert set(production._rights["job-r1"]) == {"cat-1", "cat-2", "hat-1"}
    # A bundle whose hash is not the one the generation bundle binds yields no rights.
    forged = outcome.bundle.model_copy(update={"service_bundle_sha256": "0" * 64})
    production._remember_rights("job-r2", dataclasses.replace(outcome, bundle=forged))
    assert production._rights["job-r2"] == {}
    # Unparseable bytes and an absent bundle yield none either.
    production._remember_rights("job-r3", dataclasses.replace(outcome, service_bundle_bytes=b"{"))
    assert production._rights["job-r3"] == {}
    production._remember_rights("job-r4", dataclasses.replace(outcome, service_bundle_bytes=None))
    assert production._rights["job-r4"] == {}


def test_the_committed_profile_refuses_the_labelled_reader_stamp(harness_for: Any) -> None:
    # Decision 658 integration: reader-off drops stamped entries during allocation.
    resolved = load_runtime_settings("configs/dev.yaml", Path(__file__).resolve().parents[2])
    expected = configured_store_transfer_policy(resolved, index=False)
    assert expected is None
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    result = retrieve_generation_references(
        _keyword_set(PAIR),
        settings=harness.settings.retrieval,
        client_factory=lambda: _client(harness.service),
        job_id="job-r0",
        now=NOW,
        horizon=NOW,
        generator_max_reference_images=4,
        cloud_route=False,
        cancelled=lambda: False,
        transfer_reader_policy=expected,
    )
    assert {item.record_id: item.outcome for item in result.bundle.allocations} == {
        "cat-1": "dropped_unsafe_transfer_text",
        "cat-2": "dropped_unsafe_transfer_text",
        "hat-1": "dropped_unsafe_transfer_text",
    }
    assert result.bundle.references == ()
    assert result.images == {}
    assert "reference_transfer_unsafe" in result.bundle.cap_reasons


def _canvas_permit(harness: Any, **ref_changes: Any) -> tuple[Any, Any, Any]:
    """The production stage with the rights of one retrieval remembered, and that retrieval."""

    outcome = retrieve_generation_references(
        _keyword_set(PAIR),
        settings=harness.settings.retrieval,
        client_factory=lambda: _client(harness.service),
        job_id=JOB,
        now=NOW,
        horizon=NOW,
        generator_max_reference_images=4,
        cloud_route=False,
        cancelled=lambda: False,
        transfer_reader_policy=fixture_store_policy(),
    )
    harness.production._remember_rights(JOB, outcome)
    record = next(item for item in outcome.bundle.references if item.record_id == "hat-1")
    return harness.production, cloud_context(), record


def test_a_canvas_asset_goes_to_the_cloud_only_under_the_reference_paths_grant(
    harness_for: Any,
) -> None:
    # Decision 352 / Review 1 F1: the canvas is the candidate, so its bytes follow the rule of
    # a retrieved reference: cloud transfer, model-input use, retention, frozen identity.
    granted = harness_for(cloud_references="rights_checked", refs=granted_refs)
    stage, context, record = _canvas_permit(granted)
    assert stage.canvas_cloud_withhold_reason(context, record) is None
    denied = harness_for(
        cloud_references="rights_checked",
        refs=lambda ks: granted_refs(ks, cloud=RightsDecision.DENIED),
    )
    stage, context, record = _canvas_permit(denied)
    assert stage.canvas_cloud_withhold_reason(context, record) == "cloud_rights_not_granted"
    for retention in (False, None):
        harness = harness_for(
            cloud_references="rights_checked",
            refs=lambda ks, value=retention: granted_refs(ks, cloud_retention=value),
        )
        stage, context, record = _canvas_permit(harness)
        assert stage.canvas_cloud_withhold_reason(context, record) == "cloud_retention_not_granted"


def test_a_canvas_asset_without_a_proven_frozen_grant_is_withheld(harness_for: Any) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    stage, context, record = _canvas_permit(harness)
    # Another record's grant, or none remembered at all, proves nothing.
    forged = record.model_copy(update={"rights_payload_sha256": "0" * 64})
    assert stage.canvas_cloud_withhold_reason(context, forged) == "cloud_rights_unproven"
    stage._rights.pop(JOB)
    assert stage.canvas_cloud_withhold_reason(context, record) == "cloud_rights_unproven"


@pytest.mark.asyncio
async def test_a_record_whose_rights_cannot_be_proven_is_never_sent(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    production = harness.production
    original = production._remember_rights
    production._remember_rights = lambda job_id, outcome: original(  # type: ignore[method-assign]
        job_id, dataclasses.replace(outcome, service_bundle_bytes=None)
    )
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.record["automatic_passes"] == []
    assert CAP_CLOUD_REFERENCES_FORBIDDEN in job.record["caps"]
    assert sent_images(harness.transport.calls[0]) == 0


@pytest.mark.asyncio
async def test_unbound_reference_bytes_are_refused_before_any_provider_call(
    harness_for: Any,
) -> None:
    harness = harness_for(refs={})
    with pytest.raises(GeneratorCallError) as refused:
        await harness.production.generate_call(
            cloud_context(), GenerationCall(0, 1), PAIR, [b"unstaged"]
        )
    assert refused.value.code == "gemini_references_unbound"
    assert harness.transport.calls == [] and await harness.used() == 0


@pytest.mark.asyncio
async def test_cloud_not_allowed_is_refused_at_admission_and_inside_the_stage(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    service, _, _ = dated(tmp_path, harness.settings, harness.stages)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PAIR, generator_id=GEMINI, n=1),
        )
    assert refused.value.code == "cloud_not_allowed" and refused.value.status == 403
    await service.aclose()
    with pytest.raises(GeneratorCallError) as inside:
        await harness.production.generate_call(
            cloud_context(allow_cloud=False), GenerationCall(0, 1), PAIR, []
        )
    assert inside.value.code == "cloud_not_allowed"
    assert harness.transport.calls == [] and await harness.used() == 0


@pytest.mark.asyncio
async def test_v2_geometry_of_a_hosted_generator_is_an_aspect_wire_value_and_never_buys_it(
    harness_for: Any, tmp_path: Path
) -> None:
    """R3-REQUEST-V2 AC-30: a geometry field never opts in to cloud work; a hosted generator
    takes only its aspect wire values and refuses an explicit size (labelled: every optional
    field enabled through ``request_capabilities``)."""

    harness = harness_for(refs={})
    service, _, _ = dated(
        tmp_path,
        harness.settings,
        harness.stages,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )

    def refused(**fields: Any) -> tuple[str, int]:
        with pytest.raises(GenerationPipelineError) as caught:
            service._resolve(GenerationSubmission(PAIR, generator_id=GEMINI, n=1, **fields))
        return caught.value.code, caught.value.status

    assert refused(aspect_ratio="16:9") == ("cloud_not_allowed", 403)
    assert refused(aspect_ratio="16:9", allow_cloud=False) == ("cloud_not_allowed", 403)
    assert refused(size="1024x1024", allow_cloud=True) == ("size_unsupported_by_generator", 400)
    assert refused(aspect_ratio="5:7", allow_cloud=True) == (
        "aspect_ratio_unsupported_by_generator",
        400,
    )
    chosen = service._resolve(
        GenerationSubmission(PAIR, generator_id=GEMINI, n=1, allow_cloud=True, aspect_ratio="9:16")
    )
    assert (chosen.aspect_ratio, chosen.size) == ("9:16", None)
    default = service._resolve(
        GenerationSubmission(PAIR, generator_id=GEMINI, n=1, allow_cloud=True)
    )
    profile = harness.settings.select_generator(GEMINI)[1]
    assert (default.aspect_ratio, default.size) == (profile.aspect_ratio, None)
    await service.aclose()
    assert harness.transport.calls == [] and await harness.used() == 0


@pytest.mark.asyncio
async def test_v2_a_requested_aspect_ratio_reaches_the_call_only_from_the_profile_allowlist(
    harness_for: Any, tmp_path: Path
) -> None:
    """R3-REQUEST-V2 B2, AC-32: the profile ``allowed_aspect_ratios`` decides what a request
    may name (production capability set; labelled fake transport, no provider call)."""

    harness = harness_for(refs={}, aspect_ratio="1:1", allowed_aspect_ratios=["1:1", "21:9"])
    job = await harness.run(tmp_path, aspect_ratio="21:9")
    assert job.state is State.COMPLETED, job.record
    (call,) = harness.transport.calls
    assert call["response_format"]["aspect_ratio"] == "21:9"
    assert job.record["cloud_generation"][0]["outcome"] == "completed"
    service = harness.open_service(tmp_path / "second")
    with pytest.raises(GenerationPipelineError) as refused:
        service._resolve(
            GenerationSubmission(
                PAIR, generator_id=GEMINI, n=1, allow_cloud=True, aspect_ratio="16:9"
            )
        )
    assert refused.value.code == "aspect_ratio_unsupported_by_generator"
    await service.aclose()
    assert len(harness.transport.calls) == 1 and await harness.used() == 1


@pytest.mark.asyncio
async def test_a_true_profile_cloud_default_never_buys_a_hosted_generator(
    harness_for: Any, tmp_path: Path
) -> None:
    """Decision 296d: only an explicit per-request true opts in to a paid generator."""

    harness = harness_for(refs={})
    admission = harness.settings.admission.model_copy(update={"default_allow_cloud": True})
    settings = harness.settings.model_copy(update={"admission": admission})
    service, _, _ = dated(tmp_path, settings, harness.stages)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PAIR, generator_id=GEMINI, n=1),
        )
    assert refused.value.code == "cloud_not_allowed" and refused.value.status == 403
    await service.aclose()
    assert harness.transport.calls == [] and await harness.used() == 0


# --- failures map to precise causes and never fall back (IB-03, FP-01..FP-04, BQ-02) -------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ([interaction(status="failed", with_error=True)], "gemini_provider_blocked"),
        ([interaction(images=())], "gemini_image_missing"),
        ([interaction(((b"", "image/jpeg"),))], "gemini_image_data_invalid"),
        (
            [genai_errors.APIError(429, {"status": "RESOURCE_EXHAUSTED", "message": DUMMY_KEY})],
            "gemini_rate_limited",
        ),
        ([TimeoutError(DUMMY_KEY)], "gemini_timeout_ambiguous"),
    ],
)
async def test_provider_failures_end_the_job_with_the_precise_cause_and_stay_charged(
    harness_for: Any, tmp_path: Path, script: list[object], reason: str
) -> None:
    harness = harness_for(refs={}, transport=FakeInteractions(script=script))
    job = await harness.run(tmp_path)
    assert job.state is State.FAILED, job.record
    assert job.record["generator_errors"] == [job.reason_code]
    assert job.reason_code == reason, job.record
    assert job.record["cloud_generation"][0]["failure"] == reason
    assert DUMMY_KEY not in repr(job.record)
    assert harness.local_clients == []  # No fallback to a local generator.
    assert await harness.used() == 1  # A call that reached the provider stays counted.


@pytest.mark.asyncio
async def test_bq02_an_exhausted_total_budget_is_refused_at_admission_without_a_job_or_fallback(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={}, max_calls_per_job=1, max_calls_total=1)
    first = await harness.run(tmp_path)
    assert first.state is State.COMPLETED, first.record
    service = harness.open_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="key-2",
            submission=GenerationSubmission(PAIR, generator_id=GEMINI, n=1, allow_cloud=True),
        )
    await service.aclose()
    assert (refused.value.code, refused.value.status) == ("cloud_budget_exhausted", 400)
    assert len(harness.transport.calls) == 1 and await harness.used() == 1
    assert harness.local_clients == []


@pytest.mark.asyncio
async def test_the_admission_budget_read_is_advisory_and_the_reservation_stays_authoritative(
    harness_for: Any, tmp_path: Path
) -> None:
    # Race: the read said "enough" (another job took the slots after it). The atomic
    # reservation inside the generator still refuses, before any call is sent.
    harness = harness_for(refs={}, max_calls_per_job=1, max_calls_total=1)
    first = await harness.run(tmp_path)
    assert first.state is State.COMPLETED, first.record

    async def stale_read(_generator_id: str) -> int:
        return 1

    harness.stages.remaining_cloud_calls = stale_read  # type: ignore[method-assign]
    second = await harness.run(tmp_path, key="key-2")
    assert second.state is State.FAILED and second.reason_code == "cloud_budget_exhausted"
    assert len(harness.transport.calls) == 1 and await harness.used() == 1


@pytest.mark.asyncio
async def test_an_unreadable_budget_defers_to_the_reservation_and_a_local_job_never_asks(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})

    async def broken(_generator_id: str) -> int:
        raise OSError("ledger unreadable")

    harness.stages.remaining_cloud_calls = broken  # type: ignore[method-assign]
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    service, _, _ = dated(tmp_path / "local", settings, stages)
    await finished(service, n=1)
    await service.aclose()
    assert "remaining" not in stages.calls


@pytest.mark.asyncio
async def test_fp03_a_failed_candidate_keeps_the_paid_ones_and_caps_the_job(
    harness_for: Any, tmp_path: Path
) -> None:
    script: list[object] = [interaction(), interaction(images=())]
    harness = harness_for(
        refs={}, transport=FakeInteractions(script=script), max_concurrent_requests=1
    )
    job = await harness.run(tmp_path, n=2)
    # The pipeline's partial-candidate rule (as for a local generator): the paid candidate is
    # kept, still verified later, and the job is capped; it can never pass automatically.
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert "n_incomplete" in job.record["caps"] and job.record["automatic_passes"] == []
    generation = job.record["generation"]
    assert generation["produced"] == 1 and generation["failed_seeds"] == [1]
    assert generation["last_failure"] == "gemini_image_missing"
    assert generation["seed_kind"] == "slot_index"
    entry = job.record["cloud_generation"][0]
    assert entry["outcome"] == "partial" and entry["failure"] == "gemini_image_missing"
    assert entry["images_completed"] == 1 and entry["reserved_calls"] == 2
    assert await harness.used() == 2  # Both slots stay spent.


@pytest.mark.asyncio
async def test_bq04_a_rerun_of_the_same_job_id_is_refused_and_never_pays_twice(
    harness_for: Any,
) -> None:
    # Decision 246: only the ``fail`` policy exists for hosted work; the continuation is out of
    # scope, so a repeated job id fails closed instead of re-spending its slots.
    harness = harness_for(refs={})
    await harness.production.generate_call(cloud_context(), GenerationCall(0, 1), PAIR, [])
    with pytest.raises(GeneratorCallError) as again:
        await harness.production.generate_call(cloud_context(), GenerationCall(0, 1), PAIR, [])
    assert again.value.code == "gemini_call_already_attempted"
    assert len(harness.transport.calls) == 1 and await harness.used() == 1


# --- identity and bytes (IB-01, IB-04) -------------------------------------------------------


@pytest.mark.asyncio
async def test_ib01_a_candidate_with_another_identity_fails_the_job(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    real = harness.production.generate_call

    async def spoofed(*args: Any) -> GeneratedChunk:
        chunk = await real(*args)
        return GeneratedChunk(
            images=chunk.images,
            seeds=chunk.seeds,
            sha256s=chunk.sha256s,
            identity={"provider_id": "openai", "model": "flux2-klein"},
        )

    harness.production.generate_call = spoofed  # type: ignore[method-assign]
    job = await harness.run(tmp_path)
    assert job.state is State.FAILED and job.reason_code == "generator_identity_mismatch"


@pytest.mark.asyncio
async def test_ib04_a_candidate_whose_digest_differs_from_its_bytes_fails_the_job(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    real = harness.production.generate_call

    async def tampered(*args: Any) -> GeneratedChunk:
        chunk = await real(*args)
        return GeneratedChunk(
            images=chunk.images,
            seeds=chunk.seeds,
            sha256s=(hashlib.sha256(b"other").hexdigest(),) * len(chunk.images),
            identity=chunk.identity,
        )

    harness.production.generate_call = tampered  # type: ignore[method-assign]
    job = await harness.run(tmp_path)
    assert job.state is State.FAILED and job.reason_code == "candidate_digest_mismatch"


# --- concurrency and the GPU lease (CL-01, CL-02, decision 253) ------------------------------


@pytest.mark.asyncio
async def test_a_gemini_job_holds_no_local_heavy_slot_while_the_provider_call_runs(
    harness_for: Any, tmp_path: Path
) -> None:
    harness = harness_for(refs={})
    service, _, _ = dated(tmp_path, harness.settings, harness.stages)
    free = service._settings.admission.max_concurrent_heavy_stages
    seen: list[int] = []
    real = harness.production.generate_call

    async def probe(*args: Any) -> GeneratedChunk:
        seen.append(service._heavy._value)
        return await real(*args)

    harness.production.generate_call = probe  # type: ignore[method-assign]
    job = await finished(service, generator_id=GEMINI, allow_cloud=True, n=1)
    await service.aclose()
    # The planning, prompt and acceptance stages still take the lease (local VLM work); the
    # hosted generation stage does not wait for it.
    assert job.state is State.COMPLETED, job.record
    assert seen == [free]


@pytest.mark.asyncio
async def test_a_local_job_holds_a_heavy_slot_while_it_generates(tmp_path: Path) -> None:
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    service, _, _ = dated(tmp_path, settings, stages)
    free = service._settings.admission.max_concurrent_heavy_stages
    seen: list[int] = []

    async def probe(_context: Any, _call: Any) -> None:
        seen.append(service._heavy._value)

    stages.on_generate = probe
    job = await finished(service, n=1)
    await service.aclose()
    assert job.state is State.COMPLETED, job.record
    assert seen == [free - 1]


@pytest.mark.asyncio
async def test_cl01_two_jobs_overlap_their_provider_calls_within_the_configured_limit(
    harness_for: Any, tmp_path: Path
) -> None:
    transport = FakeInteractions(script=distinct(4), overlap=2)
    harness = harness_for(refs={}, transport=transport, max_concurrent_requests=2)
    service, _, _ = dated(tmp_path, harness.settings, harness.stages)
    for key in ("k1", "k2"):
        await service.submit(
            actor_id=ACTOR,
            idempotency_key=key,
            submission=GenerationSubmission(PAIR, generator_id=GEMINI, allow_cloud=True, n=1),
        )
    await service.wait_idle()
    await service.aclose()
    assert transport.peak == 2 and len(transport.calls) == 2


@pytest.mark.asyncio
async def test_cl02_the_configured_concurrency_limit_bounds_the_in_flight_calls(
    harness_for: Any, tmp_path: Path
) -> None:
    transport = FakeInteractions(script=distinct(4), delay=0.05)
    harness = harness_for(refs={}, transport=transport, max_concurrent_requests=1)
    job = await harness.run(tmp_path, n=3)
    assert job.state is State.COMPLETED, job.record
    assert transport.peak == 1 and len(transport.calls) == 3


# --- lifecycle, enhancer template, configuration ----------------------------------------------


@pytest.mark.asyncio
async def test_release_drops_the_per_job_cloud_material(harness_for: Any, tmp_path: Path) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    assert harness.production._rights == {} and harness.production._cloud_references == {}
    assert harness.stages.released == [job.job_id]


@pytest.mark.asyncio
async def test_the_generator_is_built_once_per_id_and_never_without_a_factory(
    harness_for: Any,
) -> None:
    harness = harness_for(refs={})
    built: list[str] = []

    def factory(generator_id: str) -> GeminiGenerator:
        built.append(generator_id)
        return harness.generator

    harness.production._gemini_factory = factory
    first = await harness.production._gemini_generator(GEMINI)
    second = await harness.production._gemini_generator(GEMINI)
    assert first is second and built == [GEMINI]
    harness.production._gemini_generators.clear()
    harness.production._gemini_factory = None
    with pytest.raises(GeminiGeneratorError) as unavailable:
        await harness.production._gemini_generator(GEMINI)
    assert unavailable.value.reason == "generator_unavailable"


@pytest.mark.asyncio
async def test_a_generator_of_another_identity_is_refused_and_not_cached(
    harness_for: Any,
) -> None:
    harness = harness_for(refs={})
    other = SimpleNamespace(identity={**gemini_generator_identity(harness.entry), "model": "x"})
    harness.production._gemini_factory = lambda _id: other  # type: ignore[assignment,return-value]
    with pytest.raises(GeminiGeneratorError) as refused:
        await harness.production._gemini_generator(GEMINI)
    assert refused.value.reason == "generator_identity_mismatch"
    assert harness.production._gemini_generators == {}


def test_the_gemini_family_names_one_approved_enhancer_template() -> None:
    assert FAMILY_GEMINI == "gemini"
    assert GENERATION_ENHANCER_PROMPT_IDS[FAMILY_GEMINI] == (
        "PROMPT_ENHANCER_GEN_GEMINI_V02",
        "PROMPT_ENHANCER_GEN_GEMINI_V03",
        "PROMPT_ENHANCER_GEN_GEMINI_V04",
    )


@pytest.mark.asyncio
async def test_the_enhancer_is_asked_for_the_gemini_family_and_the_hosted_budget(
    harness_for: Any,
) -> None:
    harness = harness_for(refs={})
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": "fallback"}))
    harness.production._enhancer = enhancer  # type: ignore[assignment]
    ctx = cloud_context()
    plan = await harness.stages.plan(ctx)
    await harness.production.prepare_prompt(ctx, plan, (), {})
    call = enhancer.calls[0]
    assert call["generator_family"] == "gemini"
    assert call["generator_identity"] == gemini_generator_identity(harness.entry)
    assert call["generator_limit"] == gemini_prompt_limit(harness.entry)
    assert call["compose"] is None and call["references"] == ()


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_committed_profiles_keep_the_pipeline_off_and_name_a_gemini_roster_style(
    name: str,
) -> None:
    settings = RuntimeSettings.model_validate(committed(name))
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled is False
    assert pipeline.roster_style.gemini == "image_n"
    assert settings.enabled_gemini_generators() == {}


@pytest.mark.parametrize("style", ["image_n", "caption"])
def test_the_gemini_roster_style_is_a_validated_explicit_setting(style: str) -> None:
    block = dict(committed("dev")["generation_pipeline"]["roster_style"])
    block["gemini"] = style
    assert GenerationRosterStyleSettings.model_validate(block).gemini == style
    block["gemini"] = "other"
    with pytest.raises(ValueError):
        GenerationRosterStyleSettings.model_validate(block)
    del block["gemini"]
    with pytest.raises(ValueError):
        GenerationRosterStyleSettings.model_validate(block)


def test_the_enhancer_template_for_the_gemini_family_is_required_in_the_profile() -> None:
    raw = committed("dev")
    assert (
        raw["generation_pipeline"]["enhancement"]["prompt_ids"]["gemini"]
        == "PROMPT_ENHANCER_GEN_GEMINI_V04"
    )
    broken = yaml.safe_load(yaml.safe_dump(raw))
    del broken["generation_pipeline"]["enhancement"]["prompt_ids"]["gemini"]
    with pytest.raises(ValueError, match="every generator family"):
        RuntimeSettings.model_validate(broken)


def test_the_overlay_enables_the_pipeline_with_an_enabled_gemini_entry() -> None:
    raw = overlaid()
    raw["policy"]["allow_cloud"] = True
    raw["generation_pipeline"]["enabled"] = True
    raw["generation_pipeline"]["default_generator"] = GEMINI
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    assert settings.generation_pipeline is not None and settings.generation_pipeline.enabled
    assert set(settings.enabled_gemini_generators()) == {GEMINI}
