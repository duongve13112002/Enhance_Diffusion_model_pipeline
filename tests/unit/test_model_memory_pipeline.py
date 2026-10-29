"""T-E2f: the model-memory pass inside the generation pipeline (decisions 347, 352, 514).

Fail-closed invariants under test: the pass lifts exactly one cap (``identity_unreferenced``) and
only when it is the job's sole cap, before acceptance and the verdict gate read the caps (so the
verdict's cap set equals the job's); the exact label reaches the record, result, deliverable and
nothing else, and only on a job that passed; a confirmation is bound to the job, ledger, prompt,
candidates, keywords and confirmers, and a resumed job replays only a record that re-verifies;
every confirmer's fault leaves the job ``completed_unverified``.

Labelled doubles only: the confirmers are scripted callables and the stages are ``ScriptedStages``;
nothing here is live inference and no paid call is made.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import GenerationModelMemoryPassSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    PlanOutcome,
    PromptOutcome,
    StageContext,
    _correction_pass_is_bound,
    _CorrectionClaim,
    _Facts,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.model_memory_pass import LABEL
from image_correction.model_memory_stage import ConfirmerHandle, ModelMemoryStage, StageLimits
from tests.unit.generation_acceptance_doubles import ScriptedTransport
from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings
from tests.unit.test_generation_pipeline_failures import dated, finished
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_model_memory_stage import Confirmer, reply

State = GenerationJobState
ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/model-memory-pass.example.yaml"
UNREFERENCED = "entity:cap, identity:Nike"
CAP = "identity_unreferenced"


def block(**overrides: Any) -> GenerationModelMemoryPassSettings:
    raw = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))["generation_pipeline"][
        "model_memory_pass"
    ]
    return GenerationModelMemoryPassSettings.model_validate({**raw, **overrides})


def stage_for(
    memory: GenerationModelMemoryPassSettings, confirmers: list[Confirmer]
) -> ModelMemoryStage:
    handles = [
        ConfirmerHandle(item.provider_id, source.model, source, None, item.timeout_seconds)
        for item, source in zip(memory.confirmers, confirmers, strict=True)
    ]
    return ModelMemoryStage(
        handles,
        StageLimits(
            memory.min_confirmers,
            memory.require_distinct_providers,
            memory.max_calls_per_job,
            memory.stage_seconds,
            memory.max_image_pixels,
            memory.max_image_bytes,
        ),
    )


class MemoryStages(ScriptedStages):
    """ScriptedStages plus the real ``confirm_model_memory`` over scripted confirmers."""

    def __init__(self, settings: Any, stage: ModelMemoryStage | None, **kwargs: Any) -> None:
        super().__init__(settings, **kwargs)
        self._model_memory = stage
        self.plan_text = UNREFERENCED

    def confirm_model_memory(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        items: Any,
        candidates: Any,
        stored: Any,
    ) -> Any:
        return ProductionGenerationStages.confirm_model_memory(
            self,  # type: ignore[arg-type]
            context,
            plan,
            items=items,
            candidates=candidates,
            stored=stored,
        )


def rig(
    mode: str = "on", **answers: dict[str, Any]
) -> tuple[Any, Confirmer, Confirmer, GenerationModelMemoryPassSettings]:
    memory = block(mode=mode)
    local = Confirmer("qwen35-2b", answers.get("local"))
    cloud = Confirmer("claude-haiku-5-5", answers.get("claude"))
    settings = pipeline_settings(model_memory_pass=memory)
    return settings, local, cloud, memory


async def run(
    tmp_path: Path, mode: str = "on", *, n: int = 1, prompt_caps: bool = False, **answers: Any
) -> tuple[Any, Any, Confirmer, Confirmer, MemoryStages]:
    settings, local, cloud, memory = rig(mode, **answers)
    stages = MemoryStages(settings, stage_for(memory, [local, cloud]))
    if prompt_caps:
        stages.prompt_override = PromptOutcome(
            generator_prompt=UNREFERENCED,
            enhanced_prompt=None,
            send_references=False,
            cap_reasons=("enhancement_timeout",),
            enhancer_saw=(),
            lineage={"double": True},
        )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=n)
    await service.aclose()
    return job, service, local, cloud, stages


# --- the pass lifts the one cap and labels the pass ----------------------------------------


@pytest.mark.asyncio
async def test_a_unanimous_pass_completes_the_job_with_the_exact_label(tmp_path: Path) -> None:
    job, _, local, cloud, stages = await run(tmp_path)

    assert job.state is State.COMPLETED, job.record
    assert job.record["caps"] == []
    # The verdicts were asked for without the cap, so their cap set equals the job's.
    assert stages.calls["accept_args"][0]["caps"] == ()
    assert len(local.calls) == len(cloud.calls) == 1
    waiver = job.record["model_memory_pass"]
    assert waiver["status"] == "confirmed" and waiver["label"] == LABEL
    assert waiver["reference"] is None and waiver["waived_cap"] == CAP
    assert LABEL in job.record["labels"]
    assert job.record["result"]["model_memory_label"] == LABEL
    assert job.record["deliverable"]["model_memory_label"] == LABEL
    assert job.record["result"]["passed"] is True


@pytest.mark.asyncio
async def test_the_label_is_the_exact_bytes_and_the_pass_is_never_reference_evidence(
    tmp_path: Path,
) -> None:
    job, *_ = await run(tmp_path)

    assert job.record["labels"].count(LABEL) == 1
    assert LABEL.encode() == b"verified by model memory, no reference"
    # No reference lineage anywhere: the pass names no reference and the job sent none.
    assert job.record["model_memory_pass"]["reference"] is None
    assert not job.record.get("retrieval", {}).get("references")
    assert "reference_verification" not in job.record.get("labels", [])


@pytest.mark.asyncio
async def test_the_record_binds_the_job_candidates_and_every_reading(tmp_path: Path) -> None:
    job, _, local, _cloud, _ = await run(tmp_path, n=2)

    waiver = job.record["model_memory_pass"]
    shas = [call["images"][0].sha256 for call in local.calls]
    assert sorted(waiver["candidates"]) == sorted(shas) and len(set(shas)) == 2
    assert waiver["job_id"] == job.job_id
    assert len(waiver["readings"]) == 4  # 2 candidates x 1 keyword x 2 confirmers
    assert {row["provider_id"] for row in waiver["readings"]} == {"local", "claude"}
    assert all(
        row["response_sha256"] and row["verdict"] == "recognised" for row in waiver["readings"]
    )
    # Each candidate was shown by exact bytes.
    assert {call["images"][0].sha256 for call in local.calls} == set(shas)
    assert job.state is State.COMPLETED


@pytest.mark.asyncio
async def test_a_dissent_on_any_candidate_defeats_the_whole_job(tmp_path: Path) -> None:
    seen: list[str] = []

    def second_unsure(who: Confirmer, kwargs: dict[str, Any]) -> Any:
        sha = kwargs["images"][0].sha256
        seen.append(sha)
        return reply(who.model, "unsure" if len(set(seen)) > 1 else "recognised")

    job, *_ = await run(tmp_path, n=2, local={"Nike": second_unsure})

    assert job.state is State.COMPLETED_UNVERIFIED
    assert CAP in job.record["caps"] and LABEL not in job.record.get("labels", [])
    assert job.record["model_memory_pass"]["status"] == "not_confirmed"


# --- every fault leaves the job completed_unverified ---------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("side", ["local", "claude"])
@pytest.mark.parametrize("word", ["not_recognised", "unsure"])
async def test_one_dissenting_confirmer_leaves_the_job_unverified_with_its_cap(
    tmp_path: Path, side: str, word: str
) -> None:
    job, *_ = await run(tmp_path, **{side: {"Nike": word}})

    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["caps"] == [CAP]
    assert LABEL not in job.record.get("labels", [])
    assert "model_memory_label" not in job.record["result"]
    assert job.record["model_memory_pass"]["status"] == "not_confirmed"
    assert job.record["result"]["passed"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        TimeoutError("late"),
        ConnectionError("down"),
        RuntimeError("boom"),
        lambda who, _kwargs: reply(who.model, content="recognised"),  # not a JSON object
        lambda who, _kwargs: reply(who.model, content='{"verdict":"recognised","x":1}'),
    ],
)
async def test_an_error_timeout_or_odd_reply_never_confirms(tmp_path: Path, fault: Any) -> None:
    job, *_ = await run(tmp_path, claude={"Nike": fault})

    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert LABEL not in job.record.get("labels", [])


@pytest.mark.asyncio
async def test_a_refused_cloud_admission_asks_nothing_and_leaves_the_cap(tmp_path: Path) -> None:
    settings, local, cloud, _memory = rig()

    def refuse(**_: Any) -> str:
        return "cloud_not_allowed"

    stage = ModelMemoryStage(
        [
            ConfirmerHandle("local", local.model, local, None, 30),
            ConfirmerHandle("claude", cloud.model, cloud, refuse, 30),
        ],
        StageLimits(2, False, 8, 30, 10**6, 10**6),
    )
    stages = MemoryStages(settings, stage)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED_UNVERIFIED and not local.calls and not cloud.calls
    assert job.record["model_memory_pass"]["reason_code"] == "model_memory_confirmer_refused"


@pytest.mark.asyncio
async def test_a_call_cap_below_the_plan_asks_nothing(tmp_path: Path) -> None:
    memory = block(max_calls_per_job=1)
    local, cloud = Confirmer("qwen35-2b"), Confirmer("claude-haiku-5-5")
    settings = pipeline_settings(model_memory_pass=memory)
    stages = MemoryStages(settings, stage_for(memory, [local, cloud]))
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED_UNVERIFIED and not local.calls and not cloud.calls
    assert job.record["model_memory_pass"]["reason_code"] == "model_memory_call_cap"


@pytest.mark.asyncio
async def test_a_stage_that_raises_leaves_the_cap_and_does_not_fail_the_job(tmp_path: Path) -> None:
    settings, *_ = rig()

    class Broken(MemoryStages):
        def confirm_model_memory(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("boom")

    stages = Broken(settings, None)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert job.record["model_memory_pass"]["status"] == "not_confirmed"


@pytest.mark.asyncio
async def test_a_stage_that_returns_a_forged_record_does_not_lift_the_cap(tmp_path: Path) -> None:
    settings, *_ = rig()

    class Forger(MemoryStages):
        def confirm_model_memory(self, context: Any, plan: Any, **kwargs: Any) -> Any:
            return {
                "status": "confirmed",
                "label": LABEL,
                "reference": None,
                "job_id": context.job_id,
            }

    service, _, _ = dated(tmp_path, settings, Forger(settings, None))
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert LABEL not in job.record.get("labels", [])


@pytest.mark.asyncio
async def test_a_confirmation_covering_only_some_candidates_does_not_lift_the_cap(
    tmp_path: Path,
) -> None:
    settings, local, cloud, memory = rig()

    class FirstOnly(MemoryStages):
        def confirm_model_memory(self, context: Any, plan: Any, **kwargs: Any) -> Any:
            kwargs["candidates"] = tuple(kwargs["candidates"])[:1]
            return super().confirm_model_memory(context, plan, **kwargs)

    stages = FirstOnly(settings, stage_for(memory, [local, cloud]))
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=2)
    await service.aclose()

    assert job.record["model_memory_pass"]["status"] == "confirmed"
    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert LABEL not in job.record.get("labels", [])


# --- scope: nothing but the one cap is lifted ----------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["off"])
async def test_an_off_block_asks_nothing_and_changes_nothing(tmp_path: Path, mode: str) -> None:
    job, _, local, cloud, _ = await run(tmp_path, mode)

    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert not local.calls and not cloud.calls and "model_memory_pass" not in job.record


@pytest.mark.asyncio
async def test_the_committed_off_block_asks_nothing(tmp_path: Path) -> None:
    settings = pipeline_settings()
    assert settings.model_memory_pass.mode == "off"
    stages = MemoryStages(settings, None)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert "model_memory_pass" not in job.record


@pytest.mark.asyncio
async def test_another_cap_is_never_lifted_and_nothing_is_asked(tmp_path: Path) -> None:
    job, _, local, cloud, _ = await run(tmp_path, prompt_caps=True)

    assert job.state is State.COMPLETED_UNVERIFIED
    assert set(job.record["caps"]) == {CAP, "enhancement_timeout"}
    assert not local.calls and not cloud.calls
    assert LABEL not in job.record.get("labels", [])


@pytest.mark.asyncio
async def test_a_job_with_nothing_unreferenced_asks_nothing(tmp_path: Path) -> None:
    settings, local, cloud, memory = rig()
    stages = MemoryStages(settings, stage_for(memory, [local, cloud]))
    stages.plan_text = "entity:cap"
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.state is State.COMPLETED and job.record["caps"] == []
    assert not local.calls and not cloud.calls
    assert LABEL not in job.record.get("labels", []) and "model_memory_pass" not in job.record


@pytest.mark.asyncio
async def test_a_confirmed_job_that_does_not_pass_gets_no_label(tmp_path: Path) -> None:
    settings, local, cloud, memory = rig()
    # The verifier cannot read the candidate: the confirmation stands in the record, the cap is
    # lifted, but the job is unverified for its own reasons and must not wear the label.
    stages = MemoryStages(
        settings,
        stage_for(memory, [local, cloud]),
        transport=ScriptedTransport(error=RuntimeError("verifier down")),
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    await service.aclose()

    assert job.record["model_memory_pass"]["status"] == "confirmed"
    assert job.state is not State.COMPLETED and job.record["result"]["passed"] is False
    assert LABEL not in job.record.get("labels", [])
    assert "model_memory_label" not in job.record["result"]
    assert "model_memory_label" not in job.record.get("deliverable", {})


def test_a_correction_never_takes_over_a_model_memory_pass() -> None:
    claim = _CorrectionClaim(
        correction_job_id="corr-1",
        source_sha256="a" * 64,
        ledger_sha256="l" * 64,
        bundle_id=None,
        bundle_sha256=None,
        result_sha256="b" * 64,
        cap_reasons=(),
        passed=True,
    )
    facts: dict[str, Any] = {
        "job_id": "j",
        "job_caps": frozenset(),
        "stage_failure": None,
        "verdict": None,
        "selection_status": "automatic",
        "stored_sha256": "a" * 64,
        "ledger_sha256": "l" * 64,
        "original_prompt_sha256": "p" * 64,
        "references_sha256": "r" * 64,
        "correction": claim,
    }
    assert _correction_pass_is_bound(_Facts(**facts)) is True
    assert _correction_pass_is_bound(_Facts(**facts, model_memory_waiver=True)) is False


# --- resume: a stored record is replayed only when it re-binds -----------------------------


async def crash_after_pass(tmp_path: Path, n: int = 2) -> Any:
    settings, local, cloud, memory = rig()
    first = MemoryStages(settings, stage_for(memory, [local, cloud]))
    crashed = await crash(tmp_path, at="accept", n=n, settings=settings, stages=first)
    assert len(local.calls) == len(cloud.calls) == n  # the first run asked once per candidate
    return crashed, memory


@pytest.mark.asyncio
async def test_a_resumed_job_replays_the_stored_record_and_asks_nobody_again(
    tmp_path: Path,
) -> None:
    crashed, memory = await crash_after_pass(tmp_path)
    local, cloud = Confirmer("qwen35-2b"), Confirmer("claude-haiku-5-5")
    second = MemoryStages(crashed.settings, stage_for(memory, [local, cloud]))

    service, _, _ = await restart(crashed, tmp_path, stages=second)
    job = job_of(crashed)
    await service.aclose()

    assert not local.calls and not cloud.calls
    assert job.state is State.COMPLETED and job.record["caps"] == []
    assert job.record["model_memory_pass"]["status"] == "confirmed"
    assert LABEL in job.record["labels"] and job.record["result"]["model_memory_label"] == LABEL


@pytest.mark.asyncio
async def test_a_resumed_job_with_other_confirmers_does_not_replay_the_old_record(
    tmp_path: Path,
) -> None:
    crashed, _ = await crash_after_pass(tmp_path)
    other = block(
        confirmers=[
            {**block().confirmers[0].model_dump(), "model_id": "qwen35-9b"},
            block().confirmers[1].model_dump(),
        ]
    )
    local, cloud = Confirmer("qwen35-9b"), Confirmer("claude-haiku-5-5")
    second = MemoryStages(
        crashed.settings.model_copy(update={"model_memory_pass": other}),
        stage_for(other, [local, cloud]),
    )

    service, _, _ = await restart(crashed, tmp_path, stages=second)
    job = job_of(crashed)
    await service.aclose()

    assert not local.calls and not cloud.calls  # fail closed: no second spend
    assert job.state is State.COMPLETED_UNVERIFIED and job.record["caps"] == [CAP]
    assert LABEL not in job.record.get("labels", [])


@pytest.mark.asyncio
async def test_a_resumed_job_whose_stored_record_was_edited_is_not_waived(tmp_path: Path) -> None:
    crashed, memory = await crash_after_pass(tmp_path)
    stored = dict(job_of(crashed).record["model_memory_pass"])
    stored["readings"] = [dict(row) for row in stored["readings"]]
    stored["readings"][0]["verdict"] = "unsure"  # the digest no longer matches
    version = job_of(crashed).record.get("resumes", 0)
    crashed.store.merge_record(
        crashed.job_id, expected_resumes=version, record_update={"model_memory_pass": stored}
    )
    local, cloud = Confirmer("qwen35-2b"), Confirmer("claude-haiku-5-5")
    second = MemoryStages(crashed.settings, stage_for(memory, [local, cloud]))

    service, _, _ = await restart(crashed, tmp_path, stages=second)
    job = job_of(crashed)
    await service.aclose()

    assert not local.calls and job.state is State.COMPLETED_UNVERIFIED
    assert job.record["caps"] == [CAP] and LABEL not in job.record.get("labels", [])


# --- the cap is applied in one place only --------------------------------------------------


def test_the_cap_string_occurs_only_in_the_files_that_own_or_report_it() -> None:
    """Neither the coordinator nor the automatic review applies or reads the cap, so the waiver
    that acts before ``accept`` reaches every path that applies it."""

    source = ROOT / "src" / "image_correction"
    holders = sorted(
        path.name
        for path in source.glob("*.py")
        if re.search(rb"identity_unreferenced", path.read_bytes())
    )
    assert holders == [
        "config.py",
        "generation_correction_skip.py",
        "generation_pipeline.py",
        "generation_retrieval.py",
        "model_memory_pass.py",
    ]
    for name in ("candidate_coordinator.py", "automatic_review.py"):
        assert b"identity_unreferenced" not in (source / name).read_bytes(), name
    applied = re.findall(
        rb"caps\.(?:add|update)\(\s*IDENTITY_UNREFERENCED",
        (source / "generation_pipeline.py").read_bytes(),
    )
    assert len(applied) == 1
