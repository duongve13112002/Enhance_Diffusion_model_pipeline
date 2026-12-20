"""Decision 295 F3: count reseed of a count-only generation shortfall (R-249).

Labelled doubles only: ``ScriptedStages`` makes tiny synthetic PNGs and the verifier
transport is scripted (``observation_reply``); acceptance, ranking and selection are the
real code. Nothing here is live inference or a measured latency.
"""

from __future__ import annotations

import math
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

import image_correction.generation_pipeline as pipeline_module
from image_correction.audit_plan import RequirementKind
from image_correction.config import GenerationCountReseedSettings, GenerationPipelineSettings
from image_correction.count_observation import CountDirection
from image_correction.generation_acceptance import (
    GenerationCountGate,
    count_shortfall_only,
    judge_candidate,
    rank_candidates,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationSubmission,
    GeneratorLimits,
    PlanOutcome,
)
from image_correction.generation_retrieval import build_generation_keyword_set
from image_correction.image_generation import MAX_CANDIDATES_PER_JOB
from image_correction.language_fields import CountReading
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.references import BindingStrength, ReferenceRole
from image_correction.requirement_ledger import RequirementLedger
from image_correction.visual_verifier import VisualVerifierCall
from tests.support.generation_polarity import stated_ledger
from tests.support.tracked_configs import tracked_configs
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    MISSING,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    make_report,
    observation_reply,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ROOT,
    ScriptedStages,
    make_service,
)
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    USER,
    finish,
    image,
    request_settings,
    sha,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_pipeline_failures import dated
from tests.unit.test_generation_retrieval import PLANNER, Service, _client, retrieval_settings

ACTOR = "actor-1"
# The count job runs on a planner ledger that binds its COUNT to the ENTITY (invariant I3); a
# structured-tags count is never bound, so its reading is untyped (``UNBOUND_TAGS``).
FUR = "r1"
UNBOUND_TAGS = "entity:horse, count:2 horses"
RESEED = {
    "enabled": True,
    "max_rounds": 1,
    "candidates_per_round": 2,
    "deadline_share": 0.75,
    "seed_policy": "next_candidate",
    "max_seed_draws": 8,
}


def _block(**sections: Any) -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    block: dict[str, Any] = raw["generation_pipeline"]
    block["enabled"] = True
    block["generators"][GENERATOR]["client"]["request"]["mode"] = "qualification"
    for name, value in sections.items():
        if isinstance(value, dict) and isinstance(block.get(name), dict):
            block[name] = {**block[name], **value}
        else:
            block[name] = value
    return block


def reseed_settings(
    reseed: dict[str, Any] | None = None, **sections: Any
) -> GenerationPipelineSettings:
    """The dev pipeline block with ``count_reseed`` (merged over RESEED) and section updates,
    validated like a profile."""

    return GenerationPipelineSettings.model_validate(
        _block(count_reseed={**RESEED, **(reseed or {})}, **sections)
    )


def _index(call: VisualVerifierCall) -> int:
    return int(call.request_id.rsplit("-c", 1)[1])


def count_miss(below: int) -> ScriptedTransport:
    """Candidates with index < ``below`` show one horse too many; later ones are exact."""

    def per_call(call: VisualVerifierCall) -> str:
        schema: Any = call.response_schema
        counted = [
            key
            for key, prop in schema["properties"].items()
            if key != "other" and "counted" in prop["properties"]
        ]
        answers = dict.fromkeys(counted, MISSING) if _index(call) < below else {}
        shown = 3 if _index(call) < below else 2
        return observation_reply(
            call,
            answers,
            counts={
                key: {"requested_form": "exactly", "requested_number": 2, "counted": shown}
                for key in counted
            },
        )

    return ScriptedTransport(per_call=per_call)


VERIFIER_STATUS_GATE = GenerationCountGate(
    enforcement="verifier_status", route="vlm", attesting_providers=("local",)
)


async def run(
    tmp_path: Path, settings: GenerationPipelineSettings, transport: ScriptedTransport, **kw: Any
) -> tuple[Any, ScriptedStages]:
    stages = kw.pop("stages", None) or ScriptedStages(settings, transport=transport)
    # The reseed loop is under test: a satisfied count stands on the verifier's status
    # (enforcement verifier_status, decision 317(1)) unless the caller passes a gate.
    stages.count_gate = kw.pop("count_gate", VERIFIER_STATUS_GATE)
    prompt, ledger = kw.pop("source", None) or count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    stages.plan_override = PlanOutcome(ledger, None, "qwen", "qwen-planner")
    service, _, _ = make_service(tmp_path, stages, settings=settings, **kw.pop("service", {}))
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-1",
        submission=GenerationSubmission(prompt=prompt, n=2, seed=0, **kw),
    )
    assert created
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    await service.aclose()
    return final, stages


def _accepted(stages: ScriptedStages) -> list[list[tuple[int, int | None]]]:
    return [
        [(item.index, item.seed) for item in entry["candidates"]]
        for entry in stages.calls.get("accept_args", [])
    ]


# --- pipeline behaviour ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_absent_reseed_keeps_one_verification_and_no_pass(tmp_path: Path) -> None:
    settings = GenerationPipelineSettings.model_validate(_block())
    assert settings.count_reseed is None
    job, stages = await run(tmp_path, settings, count_miss(below=99))
    assert _accepted(stages) == [[(0, 0), (1, 1)]]
    assert job.state is GenerationJobState.NOT_COMPLETED
    assert "count_reseed" not in job.record


@pytest.mark.asyncio
async def test_disabled_reseed_is_inert(tmp_path: Path) -> None:
    job, stages = await run(tmp_path, reseed_settings({"enabled": False}), count_miss(below=99))
    assert len(_accepted(stages)) == 1 and "count_reseed" not in job.record


@pytest.mark.asyncio
async def test_count_only_shortfall_reseeds_and_passes_on_its_own_verdict(
    tmp_path: Path,
) -> None:
    job, stages = await run(tmp_path, reseed_settings(), count_miss(below=2))
    # Only the new seeds are verified in the round; the first verdicts are kept and merged.
    assert _accepted(stages) == [[(0, 0), (1, 1)], [(2, 2), (3, 3)]]
    assert job.state is GenerationJobState.COMPLETED
    record = job.record
    assert record["result"]["passed"] is True and record["caps"] == []
    assert record["result"]["selected_candidate"] in (2, 3)
    assert record["count_reseed"] == {
        "seed_policy": "next_candidate",
        "rounds": [{"seeds": [[2, 2]], "produced": 2, "failed_seeds": [], "last_failure": None}],
        "stopped": "automatic_pass",
    }
    generation = record["generation"]
    assert generation["requested"] == 2 and generation["produced"] == 4
    assert [item["index"] for item in generation["candidates"]] == [0, 1, 2, 3]
    assert {item["candidate_index"] for item in record["ranking"]} == {0, 1, 2, 3}


@pytest.mark.asyncio
@pytest.mark.parametrize("canvas", ["source", "source_with_sample", "retrieved_canvas"])
async def test_an_adopted_canvas_cannot_reseed_even_for_an_attested_count_shortfall(
    tmp_path: Path, canvas: str
) -> None:
    prompt, ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    settings = reseed_settings().model_copy(
        update={"correction": corrected(correct_when="always").correction}
    )
    corrector = StubCorrector(state="needs_review")
    if canvas == "retrieved_canvas":
        # The retrieval gate needs checked affirmative entity polarity in addition to the
        # model-declared count. Preserve the exact existing count record and its source span.
        count_fields = ledger.language_fields
        ledger = stated_ledger(ledger)
        polarity_fields = ledger.language_fields
        assert count_fields is not None and polarity_fields is not None
        counts = {item.item: item.count for item in count_fields.items}
        ledger = ledger.model_copy(
            update={
                "language_fields": polarity_fields.model_copy(
                    update={
                        "items": tuple(
                            item.model_copy(update={"count": counts.get(item.item)})
                            for item in polarity_fields.items
                        ),
                        "language": count_fields.language,
                    }
                )
            }
        )
        settings = settings.model_copy(
            update={
                "retrieval": retrieval_settings(),
                "request_images": request_settings(
                    reference_as_canvas="on", canvas_roles=(ReferenceRole.PLACEMENT_GUIDE,)
                ),
            }
        )
        keywords = build_generation_keyword_set(
            ledger,
            original=build_prompt_envelope(
                prompt_id=ledger.original_prompt_id,
                role=PromptRole.ORIGINAL,
                raw_content=prompt,
                declared_format=PromptFormat.NATURAL_LANGUAGE,
            ),
            planner_settings=PLANNER,
            settings=settings.retrieval,
        )
        assert keywords.keywords
        refs = {
            row.requirement_id: [
                Ref(
                    f"canvas-{index}",
                    role=ReferenceRole.PLACEMENT_GUIDE,
                    strength=BindingStrength.SHOULD_GUIDE,
                    width=40,
                    height=20,
                )
            ]
            for index, row in enumerate(keywords.keywords, start=1)
        }
        knowledge = Service(refs)
        stages = ScriptedStages(
            settings,
            transport=count_miss(below=1),
            retrieval_client_factory=lambda: _client(knowledge),
        )
        stages.reference_family = "qwen_image"
        stages.plan_override = PlanOutcome(ledger, keywords, "qwen", "qwen-planner")
        submission = GenerationSubmission(prompt, n=1, seed=0)
        material = ()
    else:
        ledger = ledger.model_copy(update={"edit_job": "edit-v1"})
        stages = ScriptedStages(settings, transport=count_miss(below=1))
        stages.plan_override = PlanOutcome(ledger, None, "qwen", "qwen-planner")
        user_references = (image(USER),) if canvas == "source_with_sample" else None
        submission = GenerationSubmission(
            prompt, n=1, seed=0, input_image=image(INPUT), user_references=user_references
        )
        material = (INPUT, USER) if user_references else (INPUT,)
    stages.count_gate = VERIFIER_STATUS_GATE
    accept = stages.accept
    evaluated = []

    async def observe(*args, **kwargs):
        result = await accept(*args, **kwargs)
        evaluated.append(result)
        return result

    stages.accept = observe  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    try:
        job = await finish(service, submission, material)
        assert len(evaluated) == 1 and count_shortfall_only(evaluated[0]), job.record
        assert _accepted(stages) == [[(0, None)]]
        assert not stages.calls.get("generate_args")
        assert job.record["count_reseed"] == {
            "seed_policy": "next_candidate",
            "rounds": [],
            "stopped": "adopted_edit_source",
        }
        assert len(corrector.calls) == 1, job.record
        adopted = job.record["generation"]["candidates"][0]["sha256"]
        expected = (
            job.record["canvas"]["source_sha256"] if canvas == "retrieved_canvas" else sha(INPUT)
        )
        assert corrector.calls[0].candidate_sha256 == adopted == expected
        assert corrector.calls[0].ledger is ledger
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a_non_count_miss_never_reseeds(tmp_path: Path) -> None:
    transport = ScriptedTransport(
        {FUR: MISSING},
        counts={"r0": {"requested_form": "exactly", "requested_number": 2, "counted": 2}},
    )
    job, stages = await run(tmp_path, reseed_settings(), transport)
    assert len(_accepted(stages)) == 1
    assert job.state is not GenerationJobState.COMPLETED
    assert job.record["count_reseed"]["stopped"] == "not_count_only"
    assert job.record["count_reseed"]["rounds"] == []


@pytest.mark.asyncio
async def test_a_first_round_pass_never_reseeds(tmp_path: Path) -> None:
    job, stages = await run(tmp_path, reseed_settings(), count_miss(below=0))
    assert len(_accepted(stages)) == 1 and job.state is GenerationJobState.COMPLETED
    assert job.record["count_reseed"]["stopped"] == "automatic_pass"
    assert job.record["ranking"][0]["count_basis"] == "verifier_status_unqualified"


@pytest.mark.asyncio
async def test_an_unattested_count_never_passes_and_never_reseeds(tmp_path: Path) -> None:
    # ATK-AUTH-04, decision 317(1): under the committed qualified_route with no bound report
    # the shown count is satisfied by the verifier but not attested, so the job ends
    # completed_unverified; an unattested row is not a count miss, so no round is spent.
    job, stages = await run(tmp_path, reseed_settings(), count_miss(below=0), count_gate=None)
    assert len(_accepted(stages)) == 1
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["result"]["passed"] is False
    assert job.record["ranking"][0]["count_basis"] == "qualified_route"
    assert job.record["ranking"][0]["count_unattested"] == 1
    assert job.record["count_reseed"]["rounds"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("below", [99, 0])
async def test_a_tags_count_never_reseeds_or_passes(tmp_path: Path, below: int) -> None:
    # PM decision pending user review (i): a structured-tags ledger never binds its COUNT to
    # an ENTITY, so the count is unverifiable (I3) whether the image misses or shows it.
    source = tags_ledger(UNBOUND_TAGS)
    job, stages = await run(tmp_path, reseed_settings(), count_miss(below=below), source=source)
    assert len(_accepted(stages)) == 1
    assert job.state is not GenerationJobState.COMPLETED
    assert job.record["result"]["passed"] is False
    assert job.record["count_reseed"]["rounds"] == []


SHORT = {"generation_seconds": 600, "verification_seconds": 600}


@pytest.mark.asyncio
async def test_max_rounds_bounds_the_reseeding(tmp_path: Path) -> None:
    settings = reseed_settings({"max_rounds": 2, "deadline_share": 1.0}, deadlines=SHORT)
    job, stages = await run(tmp_path, settings, count_miss(below=99))
    assert _accepted(stages) == [[(0, 0), (1, 1)], [(2, 2), (3, 3)], [(4, 4), (5, 5)]]
    assert job.state is GenerationJobState.NOT_COMPLETED
    assert job.record["count_reseed"]["stopped"] == "max_rounds"
    assert job.record["result"]["passed"] is False


def count_miss_or_doubt() -> ScriptedTransport:
    """Even candidates miss the count (a typed surplus, which reseeds); odd ones could not be
    counted (unverifiable, which a Claude call could still lift)."""

    def per_call(call: VisualVerifierCall) -> str:
        counted = [
            key
            for key, prop in call.response_schema["properties"].items()
            if key != "other" and "counted" in prop["properties"]
        ]
        shown: dict[str, Any] = {"counted": 3} if _index(call) % 2 == 0 else {"counted": "unknown"}
        return observation_reply(call, counts=dict.fromkeys(counted, shown))

    return ScriptedTransport(per_call=per_call)


@pytest.mark.asyncio
async def test_the_deadline_share_stops_a_round_that_cannot_fit(tmp_path: Path) -> None:
    # 0.75 * 7200 s fits one 3600 + 1800 s round, never a second.
    job, stages = await run(tmp_path, reseed_settings({"max_rounds": 3}), count_miss(below=99))
    assert len(_accepted(stages)) == 2
    assert job.record["count_reseed"]["stopped"] == "deadline_share_spent"


@pytest.mark.asyncio
async def test_a_round_that_cannot_fit_the_remaining_job_time_is_not_started(
    tmp_path: Path,
) -> None:
    # Labelled clock double: the first verification appears to take 2000 s, leaving 5200 s of
    # the 7200 s job, less than one 5400 s round (the 0.75 share alone would admit it).
    offset = [0.0]
    settings = reseed_settings()
    stages = ScriptedStages(settings, transport=count_miss(below=99))

    def slow(_context: Any) -> None:
        offset[0] = 2_000.0

    stages.on_accept = slow
    job, _ = await run(
        tmp_path,
        settings,
        stages.transport,
        stages=stages,
        service={"monotonic": lambda: time.monotonic() + offset[0]},
    )
    assert len(_accepted(stages)) == 1
    assert job.record["count_reseed"] == {
        "seed_policy": "next_candidate",
        "rounds": [],
        "stopped": "job_deadline",
    }
    assert job.record["result"]["passed"] is False


@pytest.mark.asyncio
async def test_a_round_never_exceeds_the_candidate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline_module, "MAX_CANDIDATES_PER_JOB", 3)
    settings = reseed_settings({"max_rounds": 3, "deadline_share": 1.0}, deadlines=SHORT)
    job, stages = await run(tmp_path, settings, count_miss(below=99))
    assert _accepted(stages) == [[(0, 0), (1, 1)], [(2, 2)]]
    assert job.record["count_reseed"]["stopped"] == "candidate_limit"


@pytest.mark.asyncio
async def test_new_seed_rounds_draw_disjoint_seeds_in_range(tmp_path: Path) -> None:
    settings = reseed_settings({"seed_policy": "new_seed"})
    job, stages = await run(tmp_path, settings, count_miss(below=2))
    (first, size), *_ = job.record["count_reseed"]["rounds"][0]["seeds"]
    seed_range = stages.limits(GENERATOR).seed_range
    assert seed_range is not None
    assert seed_range[0] <= first and first + size - 1 <= seed_range[1]
    assert not {first, first + size - 1} & {0, 1}
    assert [seed for _, seed in _accepted(stages)[1]] == [first, first + 1]
    assert job.record["count_reseed"]["seed_policy"] == "new_seed"


class _Limited(ScriptedStages):
    """A labelled double whose limits are rewritten (cloud route or unknown seed range)."""

    def __init__(self, settings: GenerationPipelineSettings, **changes: Any) -> None:
        super().__init__(settings, transport=count_miss(below=99))
        self.changes = changes

    def limits(self, generator_id: str) -> GeneratorLimits:
        return replace(super().limits(generator_id), **self.changes)


@pytest.mark.asyncio
async def test_an_unknown_seed_range_refuses_a_new_seed_round(tmp_path: Path) -> None:
    settings = reseed_settings({"seed_policy": "new_seed"})
    stages = _Limited(settings, seed_range=None)
    job, _ = await run(tmp_path, settings, stages.transport, stages=stages)
    assert len(_accepted(stages)) == 1
    assert job.record["count_reseed"]["stopped"] == "seed_range_unknown"


@pytest.mark.asyncio
async def test_an_exhausted_seed_range_refuses_the_next_round(tmp_path: Path) -> None:
    stages = _Limited(reseed_settings(), seed_range=(0, 2))
    job, _ = await run(tmp_path, stages.settings, stages.transport, stages=stages)
    assert len(_accepted(stages)) == 1
    assert job.record["count_reseed"]["stopped"] == "seed_range_exhausted"


@pytest.mark.asyncio
async def test_a_hosted_generator_is_never_reseeded(tmp_path: Path) -> None:
    stages = _Limited(reseed_settings(), cloud=True)
    job, _ = await run(tmp_path, stages.settings, stages.transport, stages=stages)
    assert len(_accepted(stages)) == 1
    assert job.record["count_reseed"]["stopped"] == "cloud_generator"


# --- seed planning ----------------------------------------------------------------------


def test_next_candidate_continues_after_the_planned_seeds() -> None:
    first = pipeline_module._reseed_first_seed
    assert first("next_candidate", (0, 99), [(5, 2), (0, 2)], 3, 8) == 7
    assert first("next_candidate", None, [(5, 2)], 3, 8) == 7
    assert first("next_candidate", (0, 9), [(5, 2)], 3, 8) == 7
    assert first("next_candidate", (0, 9), [(5, 2)], 4, 8) is None


def test_new_seed_without_room_or_range_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # The draw is scripted: with the real source, the last case misses its one free start in
    # all 8 draws about 4% of the time.
    monkeypatch.setattr(pipeline_module.secrets, "randbelow", lambda starts: starts - 1)
    first = pipeline_module._reseed_first_seed
    assert first("new_seed", None, [(0, 2)], 2, 8) is None
    assert first("new_seed", (0, 3), [(0, 2)], 3, 8) is None
    assert first("new_seed", (0, 1), [(0, 2)], 1, 8) is None
    assert first("new_seed", (0, 3), [(0, 2)], 2, 8) == 2


def test_new_seed_draw_budget_is_the_configured_count(monkeypatch: pytest.MonkeyPatch) -> None:
    # Range (0, 9) with seeds 0-1 used and size 2: starts 0 and 1 collide, start 2+ is free.
    draws: list[int] = []

    def scripted(starts: int) -> int:
        draws.append(starts)
        return 0 if len(draws) < 3 else 5

    monkeypatch.setattr(pipeline_module.secrets, "randbelow", scripted)
    first = pipeline_module._reseed_first_seed
    assert first("new_seed", (0, 9), [(0, 2)], 2, 2) is None and len(draws) == 2
    draws.clear()
    assert first("new_seed", (0, 9), [(0, 2)], 2, 3) == 5 and len(draws) == 3


@given(
    low=st.integers(0, 50),
    span=st.integers(0, 60),
    size=st.integers(1, 8),
    used=st.lists(st.tuples(st.integers(0, 120), st.integers(1, 8)), min_size=1, max_size=4),
    policy=st.sampled_from(["next_candidate", "new_seed"]),
)
def test_a_planned_round_is_inside_the_range_and_disjoint(
    low: int, span: int, size: int, used: list[tuple[int, int]], policy: str
) -> None:
    high = low + span
    first = pipeline_module._reseed_first_seed(policy, (low, high), used, size, 8)
    if first is None:
        return
    assert first + size - 1 <= high
    assert all(first + size <= seed or first >= seed + n for seed, n in used)
    if policy == "new_seed":
        assert first >= low


# --- count_shortfall_only ----------------------------------------------------------------


Source = tuple[str, RequirementLedger]
# A deliberately absent model reading remains untyped regardless of its wording.
LOCATED = ("Two horses on grass.", (("entity", "horses"), ("count", "Two horses on grass")))


def _verdict(
    source: Source,
    statuses: dict[str, str],
    *,
    observed: int,
    caps: tuple[str, ...] = (),
    gate: GenerationCountGate = VERIFIER_STATUS_GATE,
) -> Any:
    prompt, ledger = source
    candidate = generation_candidate(0, "red")
    report = make_report(
        ledger,
        candidate,
        original_prompt=prompt,
        statuses=statuses,
        counts={
            _key(source): {"requested_form": "exactly", "requested_number": 2, "counted": observed}
        },
    )
    return judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        report=report,
        cap_reasons=caps,
        count_gate=gate,
    )


def _key(source: Source, kind: RequirementKind = RequirementKind.COUNT) -> str:
    index = next(i for i, item in enumerate(source[1].requirements) if item.kind is kind)
    return f"r{index}"


def _shortfall(source: Source, statuses: dict[str, str], *, observed: int, **kw: Any) -> bool:
    verdict = _verdict(source, statuses, observed=observed, **kw)
    return count_shortfall_only(rank_candidates([verdict], identity_metric="off"))


def _untyped() -> list[Source]:
    return [
        tags_ledger(UNBOUND_TAGS),
        count_ledger(LOCATED[0], LOCATED[1], readings=None, tags=("en",)),
    ]


def test_a_typed_count_miss_alone_is_a_count_shortfall() -> None:
    source = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    assert _shortfall(source, {_key(source): MISSING}, observed=3)


def test_a_pass_or_another_miss_is_not_a_count_shortfall() -> None:
    source = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    assert not _shortfall(source, {}, observed=2)
    fur = {_key(source): MISSING, _key(source, RequirementKind.ATTRIBUTE): MISSING}
    assert not _shortfall(source, fur, observed=3)


def test_an_untyped_count_miss_is_not_a_count_shortfall() -> None:
    # Neither fixture supplies model count fields, so neither may reseed.
    for source in _untyped():
        assert not _shortfall(source, {_key(source): MISSING}, observed=3)


def test_an_untyped_surplus_is_not_a_count_shortfall() -> None:
    # Labelled double: the reader counts 3 for an untyped item; the application has no checked
    # reading to compare with, so it records no direction and no shortfall (decision 940).
    for source in _untyped():
        verdict = _verdict(source, {_key(source): MISSING}, observed=3)
        assert verdict.verification is not None
        counts = [item.count for item in verdict.verification.payload.checks if item.count]
        assert [(c.typed, c.direction) for c in counts] == [(False, CountDirection.UNKNOWN)]
        assert not count_shortfall_only(rank_candidates([verdict], identity_metric="off"))


def test_a_count_miss_of_an_unlisted_verifier_is_not_a_count_shortfall() -> None:
    # Decision 537: a reseed is decided on a trusted, listed report only.
    source = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    unlisted = GenerationCountGate(
        enforcement="verifier_status", route="vlm", attesting_providers=("claude",)
    )
    verdict = _verdict(source, {_key(source): MISSING}, observed=3, gate=unlisted)
    assert verdict.verifier_listed is False
    assert not count_shortfall_only(rank_candidates([verdict], identity_metric="off"))


def test_a_capped_count_miss_is_not_a_count_shortfall() -> None:
    source = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")}, tags=("en",)
    )
    assert not _shortfall(source, {_key(source): MISSING}, observed=3, caps=("n_incomplete",))


def test_count_shortfall_only_refuses_another_type() -> None:
    with pytest.raises(TypeError):
        count_shortfall_only(object())  # type: ignore[arg-type]


# --- configuration -----------------------------------------------------------------------


def test_every_field_takes_a_non_default_override() -> None:
    settings = reseed_settings(
        {
            "max_rounds": 9,
            "candidates_per_round": 100,
            "deadline_share": 1.0,
            "max_seed_draws": 50,
        },
        deadlines=SHORT,
    )
    reseed = settings.count_reseed
    assert reseed is not None
    assert (
        reseed.max_rounds,
        reseed.candidates_per_round,
        reseed.deadline_share,
        reseed.max_seed_draws,
    ) == (9, 100, 1.0, 50)
    fresh = reseed_settings({"seed_policy": "new_seed"}).count_reseed
    assert fresh is not None and fresh.seed_policy == "new_seed"


def test_the_seed_draw_budget_has_no_source_ceiling() -> None:
    above_the_old_cap = MAX_CANDIDATES_PER_JOB + 1
    reseed = reseed_settings({"max_seed_draws": above_the_old_cap}).count_reseed
    assert reseed is not None and reseed.max_seed_draws == above_the_old_cap


def test_the_round_count_has_no_source_ceiling_and_the_job_limits_still_stop_it() -> None:
    above_the_old_cap = MAX_CANDIDATES_PER_JOB + 1
    reseed = reseed_settings({"max_rounds": above_the_old_cap}).count_reseed
    assert reseed is not None and reseed.max_rounds == above_the_old_cap


@pytest.mark.parametrize("field", list(RESEED))
def test_a_missing_field_is_refused(field: str) -> None:
    payload = {key: value for key, value in RESEED.items() if key != field}
    with pytest.raises(ValueError):
        GenerationCountReseedSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("enabled", "yes"),
        ("enabled", 1),
        ("max_rounds", 0),
        ("max_rounds", -1),
        ("max_rounds", True),
        ("max_rounds", 1.0),
        ("candidates_per_round", 0),
        ("candidates_per_round", MAX_CANDIDATES_PER_JOB + 1),
        ("max_seed_draws", 0),
        ("max_seed_draws", -1),
        ("max_seed_draws", True),
        ("max_seed_draws", 1.0),
        ("deadline_share", 0.0),
        ("deadline_share", 1.5),
        ("deadline_share", math.nan),
        ("deadline_share", math.inf),
        ("deadline_share", "0.5"),
        ("seed_policy", "same_seed"),
        ("seed_policy", ""),
    ],
)
def test_an_invalid_value_is_refused(field: str, value: Any) -> None:
    with pytest.raises(ValueError):
        GenerationCountReseedSettings.model_validate({**RESEED, field: value})


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValueError):
        GenerationCountReseedSettings.model_validate({**RESEED, "retries": 2})


def test_reseed_is_refused_with_the_resume_policy() -> None:
    with pytest.raises(ValueError, match="interruption_policy resume"):
        reseed_settings(store={"interruption_policy": "resume"})
    # Off, the block is accepted under resume (it never runs).
    reseed_settings({"enabled": False}, store={"interruption_policy": "resume"})


def test_a_share_that_cannot_fit_one_round_is_refused() -> None:
    with pytest.raises(ValueError, match="deadline_share cannot fit one round"):
        reseed_settings({"deadline_share": 0.74})


def test_committed_profiles_leave_the_reseed_absent() -> None:
    profiles = sorted(tracked_configs(ROOT, "*.yaml"))
    assert profiles
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("generation_pipeline") if isinstance(raw, dict) else None
        assert not (isinstance(block, dict) and "count_reseed" in block), path


def test_the_documented_example_block_validates() -> None:
    text = (ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text(encoding="utf-8")
    lines = text.splitlines()
    start = lines.index("  # count_reseed:")
    body = []
    for line in lines[start + 1 :]:
        if not line.startswith("  #   "):
            break
        body.append(line.removeprefix("  #   ").split("  #", 1)[0])
    example = yaml.safe_load("\n".join(body))
    assert set(example) == set(RESEED)
    assert GenerationCountReseedSettings.model_validate(example) == (
        GenerationCountReseedSettings.model_validate(RESEED)
    )
