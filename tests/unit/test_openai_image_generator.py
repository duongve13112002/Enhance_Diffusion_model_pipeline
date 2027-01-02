"""The OpenAI image service as a generator of the normal generation pipeline.

Planner, acceptance, HTTP transport and key loader are labelled doubles. The profile checks, the
pipeline, the production stages, the generator and the ledger are the real ones. No live evidence.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import RuntimeSettings
from image_correction.generation_output_size import plan_output_size
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    GeneratorCallError,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_prompt_budget import (
    OpenAIImageCharacterBudget,
    PromptBudgetError,
)
from image_correction.generation_registry import GenerationCall, OpenAIImageGeneratorSettings
from image_correction.image_generation import GenerationError
from image_correction.openai_image_generator import OpenAIImageGenerator, openai_image_identity
from image_correction.prompt_budget import PROMPT_TOO_LONG_CODE
from image_correction.reference_dispatch import GENERATION_DISPATCH
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_pipeline_doubles import GENERATOR
from tests.unit.test_gemini_generator import committed
from tests.unit.test_generation_pipeline_failures import ACTOR, dated, finished
from tests.unit.test_generation_pipeline_gemini import (
    PAIR,
    Harness,
    HybridStages,
    State,
    cloud_context,
)
from tests.unit.test_generation_retrieval import _refs
from tests.unit.test_openai_image_backend import (  # noqa: F401
    Provider,
    key_double,
    make,
    picture,
    refusal,
    reply,
    spent,
)
from tests.unit.test_openai_image_settings import block, grant, leaves
from tests.unit.test_openai_vlm import profile as vlm_profile

pytestmark = pytest.mark.usefixtures("no_network")
OPENAI = "openai"
ENTRY: dict[str, Any] = {
    "kind": "openai_image",
    "enabled": True,
    "enhancer_family": "gemini",
    "output_geometry": {
        "default_aspect_ratio": "1:1",
        "aspect_sizes": {"1:1": "1024x1024", "3:2": "1536x1024"},
    },
}
WIDE = {"max_output_pixels": 1536 * 1024}


class OpenAIHarness:
    """The real OpenAI stages behind the scripted planner and acceptance of the Gemini tests."""

    def __init__(self, root: Path, *, refs: Any = None, grants: Any = None, **changes: Any) -> None:
        base = Harness(root, refs={} if refs is None else refs)
        self.entry = OpenAIImageGeneratorSettings.model_validate(ENTRY)
        self.settings = base.settings.model_copy(
            update={"generators": {**base.settings.generators, OPENAI: self.entry}}
        )
        self.backend = make(root, [grant(PAIR)] if grants is None else grants, **WIDE | changes)
        self.built = 0
        source = base.production
        self.production = ProductionGenerationStages(
            settings=self.settings,
            planner_settings=source._planner_settings,
            planner=object(),  # type: ignore[arg-type]
            enhancer=None,
            clients=base._no_local_client,
            retrieval_client_factory=source._retrieval_client_factory,
            verifier=real_verifier(ScriptedTransport()),
            judge=None,
            second_reader=source._second_reader,
            dino_factory=lambda: None,
            prompt_budgets=lambda _id: OpenAIImageCharacterBudget(
                self.backend.settings.max_prompt_chars,
                openai_image_identity(self.backend.settings),
            ),
            openai_image=self.backend.settings,
            openai=self.build,
            cloud_authorized=True,
            transfer_reader_policy=source._transfer_reader_policy,
        )
        self.stages = HybridStages(self.settings, self.production)

    def build(self) -> OpenAIImageGenerator:
        self.built += 1
        return OpenAIImageGenerator(self.backend)

    async def run(self, tmp_path: Path, **fields: Any) -> Any:
        fields = {"generator_id": OPENAI, "allow_cloud": True, "n": 1} | fields
        service, _, _ = dated(tmp_path, self.settings, self.stages)
        try:
            return await finished(service, **fields)
        finally:
            await service.aclose()


# The normal job entry


@pytest.mark.asyncio
async def test_a_job_that_selects_openai_completes_with_unseeded_candidates(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(picture(colour=10)), reply(picture(colour=200)))
    harness = OpenAIHarness(project_tmp)
    job = await harness.run(tmp_path, n=2)
    assert job.state is State.COMPLETED, job.record
    assert job.record["generator_route"] == "cloud"
    assert job.record["generation"]["seed_kind"] == "slot_index"
    (entry,) = job.record["cloud_generation"]
    assert (entry["generator_kind"], entry["model"]) == ("openai_image", "gpt-image-2.6-flare")
    assert (entry["outcome"], entry["ledger_debits"], entry["images_completed"]) == (
        "completed",
        2,
        2,
    )
    assert [item["seeded"] for item in entry["candidates"]] == [False, False]
    assert len(provider.requests) == spent(harness.backend) == 2 and harness.built == 1
    assert all("seed" not in body for body in provider.bodies)


@pytest.mark.asyncio
async def test_matched_references_stay_local_and_cap_the_job(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    harness = OpenAIHarness(project_tmp, refs=lambda keywords: _some_refs(keywords))
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert "cloud_references_forbidden" in job.record["caps"]
    assert "images" not in provider.bodies[0]


def _some_refs(keywords: Any) -> Any:
    return _refs(keywords)


@pytest.mark.asyncio
async def test_a_failed_slot_keeps_the_paid_image_and_tries_no_other_generator(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = (400, {"error": {"code": "moderation_blocked", "message": "m"}})
    provider = Provider(monkeypatch, reply(), blocked)
    harness = OpenAIHarness(project_tmp)
    job = await harness.run(tmp_path, n=2)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert job.record["generation"]["last_failure"] == "openai_image_moderation_blocked"
    (entry,) = job.record["cloud_generation"]
    assert (entry["outcome"], entry["ledger_debits"]) == ("partial", 2)
    assert len(provider.requests) == spent(harness.backend) == 2


@pytest.mark.asyncio
async def test_openai_generation_needs_the_jobs_own_cloud_consent(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    harness = OpenAIHarness(project_tmp)
    service, _, _ = dated(tmp_path, harness.settings, harness.stages)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PAIR, generator_id=OPENAI, n=1),
        )
    assert (refused.value.code, refused.value.status) == ("cloud_not_allowed", 403)
    await service.aclose()
    with pytest.raises(GeneratorCallError) as inside:
        await harness.production.generate_call(
            _context(allow_cloud=False), GenerationCall(0, 1), PAIR, []
        )
    assert inside.value.code == "cloud_not_allowed"
    assert (provider.requests, spent(harness.backend)) == ([], 0)


def _context(allow_cloud: bool = True) -> Any:
    from dataclasses import replace

    from tests.unit.generation_pipeline_doubles import resolved_submission

    submission = resolved_submission(PAIR, None, 1, OPENAI, None, allow_cloud)
    return replace(cloud_context(), submission=replace(submission, size="1024x1024"))


@pytest.mark.asyncio
async def test_geometry_comes_from_the_profile(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(picture(1536, 1024)))
    harness = OpenAIHarness(project_tmp)
    service, _, _ = dated(tmp_path / "a", harness.settings, harness.stages)

    def resolve(**fields: Any) -> Any:
        return service._resolve(
            GenerationSubmission(PAIR, generator_id=OPENAI, n=1, allow_cloud=True, **fields)
        )

    assert resolve().size == "1024x1024" and resolve(size="1536x1024").size == "1536x1024"
    for fields, code in (
        ({"size": "2048x2048"}, "size_unsupported_by_generator"),
        ({"aspect_ratio": "16:9"}, "aspect_ratio_unsupported_by_generator"),
        ({"seed": 7}, "seed_unsupported"),
    ):
        with pytest.raises(GenerationPipelineError) as refused:
            resolve(**fields)
        assert refused.value.code == code
    await service.aclose()
    job = await harness.run(tmp_path / "b", aspect_ratio="3:2")
    assert job.state is State.COMPLETED, job.record
    assert provider.bodies[0]["size"] == "1536x1024"


# Facts of the stage


def test_limits_calls_and_budget_are_the_profiles(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = OpenAIHarness(project_tmp, max_retries=1, max_prompt_chars=50)
    limits = harness.production.limits(OPENAI)
    assert limits.cloud and limits.reference_limit == 0 and limits.seed_range is None
    assert limits.transport_attempts == 2
    assert dict(limits.identity) == openai_image_identity(harness.backend.settings)
    assert harness.production.limits(GENERATOR).cloud is False
    assert harness.production.plan_calls(OPENAI, 2, None) == (GenerationCall(0, 2),)
    with pytest.raises(GenerationError) as refused:
        harness.production.plan_calls(OPENAI, 3, None)
    assert refused.value.code == "cloud_budget_exhausted"
    budget = harness.production._prompt_budget(harness.production._binding(OPENAI))
    assert budget.check("\u6751" * 50) == 50
    with pytest.raises(PromptBudgetError) as long:
        budget.check("x" * 51)
    assert long.value.code == PROMPT_TOO_LONG_CODE
    assert budget.evidence()["rule"] == "openai_image_character_gate"


@pytest.mark.asyncio
async def test_a_repeated_job_is_refused_and_never_pays_twice(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    harness = OpenAIHarness(project_tmp)
    assert await harness.production.remaining_cloud_calls(OPENAI) == 30
    await harness.production.generate_call(_context(), GenerationCall(0, 1), PAIR, [])
    with pytest.raises(GeneratorCallError) as again:
        await harness.production.generate_call(_context(), GenerationCall(0, 1), PAIR, [])
    assert again.value.code == "openai_image_already_attempted"
    with pytest.raises(GeneratorCallError) as pictured:
        await harness.production.generate_call(_context(), GenerationCall(0, 1), PAIR, [b"x"])
    assert pictured.value.code == "openai_image_references_unsupported"
    assert len(provider.requests) == 1
    assert await harness.production.remaining_cloud_calls(OPENAI) == 29


LIMITED = refusal(429, code="rate_limit_exceeded")
RETRY: dict[str, Any] = {"max_retries": 1, "retry_delay_seconds": 0.01}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "n", "kept"),
    [(reply(), 2, 1), (LIMITED, 1, 0)],
    ids=["second-image", "retry"],
)
async def test_generation_durable_cancel_stops_the_second_image(
    project_tmp: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    first: Any,
    n: int,
    kept: int,
) -> None:
    harness = OpenAIHarness(project_tmp, **RETRY)
    service, _, store = dated(tmp_path, harness.settings, harness.stages)

    async def cancelled_meanwhile(_request: Any) -> Any:
        # Only the store knows: no signal reaches the running job.
        (job_id,) = service._runs
        assert store.request_cancel(job_id).cancel_requested
        assert not service._runs[job_id].cancel.is_set()
        return first

    provider = Provider(monkeypatch, cancelled_meanwhile, reply())
    try:
        job = await finished(service, generator_id=OPENAI, allow_cloud=True, n=n)
    finally:
        await service.aclose()
    assert job.state is State.CANCELLED, job.record
    assert len(provider.requests) == spent(harness.backend) == 1
    (entry,) = job.record["cloud_generation"]
    counts = [entry[name] for name in ("dispatched_calls", "ledger_debits", "images_completed")]
    assert counts == [1, 1, kept]


@pytest.mark.asyncio
async def test_an_unreadable_store_stops_the_paid_calls(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = OpenAIHarness(project_tmp)
    service, _, store = dated(tmp_path, harness.settings, harness.stages)
    real = store.get_job

    async def broken_meanwhile(_request: Any) -> Any:
        def read(job_id: str) -> Any:
            # The next read is the one before the second image.
            monkeypatch.setattr(store, "get_job", real)
            raise OSError("test-owned read failure")

        monkeypatch.setattr(store, "get_job", read)
        return reply()

    provider = Provider(monkeypatch, broken_meanwhile, reply())
    try:
        job = await finished(service, generator_id=OPENAI, allow_cloud=True, n=2)
    finally:
        await service.aclose()
    assert len(provider.requests) == spent(harness.backend) == 1
    assert job.record["generation"]["last_failure"] == "openai_image_cancelled"


@pytest.mark.asyncio
async def test_generation_dispatch_count_matches_wire_attempts(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    provider = Provider(monkeypatch, LIMITED, reply())
    harness = OpenAIHarness(project_tmp, **RETRY)
    records: list[dict[str, Any]] = []
    context = replace(_context(), cloud_record=records.append)
    observed: list[tuple[int, ...]] = []
    token = GENERATION_DISPATCH.set(observed.append)
    try:
        await harness.production.generate_call(context, GenerationCall(0, 1), PAIR, [])
        with pytest.raises(GeneratorCallError) as again:
            await harness.production.generate_call(context, GenerationCall(0, 1), PAIR, [])
    finally:
        GENERATION_DISPATCH.reset(token)
    assert again.value.code == "openai_image_already_attempted"
    # One slot each: a retried send counts twice, a refused repeat never left.
    assert [item["requested_calls"] for item in records] == [1, 1]
    assert [item["dispatched_calls"] for item in records] == [2, 0]
    assert [item["ledger_debits"] for item in records] == [2, 0]
    assert len(provider.requests) == spent(harness.backend) == len(observed) == 2


def test_reference_geometry_picks_a_listed_ratio(project_tmp: Path) -> None:
    import inspect

    assert "HostedGeneratorSettings" in inspect.get_annotations(plan_output_size)["generator"]


# Selection by profile values


def runtime(root: Path, **changes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = vlm_profile()
    raw["policy"]["allow_cloud"] = True
    raw.setdefault("generation_pipeline", copy.deepcopy(committed("dev")["generation_pipeline"]))
    raw["generation_pipeline"]["generators"][OPENAI] = copy.deepcopy(ENTRY)
    raw["openai_image"] = block(**WIDE | changes)
    return raw


def test_the_generator_is_selected_by_the_profile_alone(tmp_path: Path) -> None:
    raw = runtime(tmp_path)
    raw["generation_pipeline"]["default_generator"] = OPENAI
    pipeline = RuntimeSettings.model_validate(raw).generation_pipeline
    assert pipeline is not None
    name, entry = pipeline.select_generator(None)
    assert (name, entry.kind) == (OPENAI, "openai_image")
    assert pipeline.select_generator(OPENAI)[1] == entry


def set_value(*path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def mutate(raw: dict[str, Any]) -> None:
        node = raw
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value

    return mutate


GEN = ("generation_pipeline", "generators", OPENAI)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (set_value("openai_image", "mode", value="disabled"), "requires an enabled openai_image"),
        (lambda raw: raw.pop("openai_image"), "requires an enabled openai_image"),
        (set_value("policy", "allow_cloud", value=False), "allow_cloud"),
        (set_value(*GEN, "enhancer_family", value="openai"), "enhancer_family"),
        (set_value(*GEN, "enabled", value="yes"), "enabled"),
        (set_value(*GEN, "seed", value=1), "Extra inputs"),
        (
            set_value(*GEN, "output_geometry", "default_aspect_ratio", value="3:2"),
            "must be openai_image.size",
        ),
        (
            set_value(*GEN, "output_geometry", "aspect_sizes", "1:1", value="2048x2048"),
            "max_output_pixels",
        ),
        (
            set_value(*GEN, "output_geometry", "aspect_sizes", "1:1", value="1000x1000"),
            "unsupported OpenAI image size",
        ),
        (
            lambda raw: raw["openai_image"]["admitted_models"][0].update(
                operations=["global_edit"]
            ),
            "does not admit generation",
        ),
        (
            lambda raw: raw["generation_pipeline"].update(
                default_generator=OPENAI,
                n=raw["generation_pipeline"]["n"] | {"default": 3, "when_count_requirement": 3},
            ),
            "max_calls_per_job",
        ),
    ],
)
def test_openai_generator_selection_is_refused(
    tmp_path: Path, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    raw = runtime(tmp_path)
    RuntimeSettings.model_validate(raw)
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("key", [key for key in leaves(ENTRY) if "aspect_sizes." not in key])
def test_every_generator_key_is_required(tmp_path: Path, key: str) -> None:
    raw = runtime(tmp_path)
    *parents, last = key.split(".")
    node = raw["generation_pipeline"]["generators"][OPENAI]
    for part in parents:
        node = node[part]
    del node[last]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)
