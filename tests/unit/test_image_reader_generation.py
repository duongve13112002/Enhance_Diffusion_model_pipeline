"""T-LANG-MODEL-FIRST B7: reader 2 of a model-stated image number in the generation plan stage.

Real ``ProductionGenerationStages``; the planner result (monkeypatched, as the neighbouring stage
tests do) and the judge are labelled doubles. A request whose image numbers reader 2 does not
confirm stops in ``needs_review`` with no candidate (``StageReviewError``); nothing is retrieved.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import (
    ImageReaderSettings,
    LanguageFieldsSettings,
    ReviewedSecondReaderSettings,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    IMAGE_READING_RECORD_KEY,
    RequestImage,
    StageContext,
    StageReviewError,
    _incident_terminal,
)
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.image_references import (
    IMAGE_READER_MISMATCH,
    IMAGE_READER_UNAVAILABLE,
    IMAGE_READER_UNKNOWN,
)
from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, ScriptedTransport, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    make_service,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.test_generation_pipeline_failures import finished
from tests.unit.test_generation_pipeline_runtime import (
    JOB,
    FakeReference,
    FakeText,
    enabled_references,
    ledger_with_planner,
)
from tests.unit.test_generation_retrieval import PLANNER

SHA = hashlib.sha256(b"user-reference").hexdigest()
# The ``reader_judges.reader_identity_record`` of the labelled judge double.
IDENTITY = {
    "provider_id": "local",
    "model_id": "judge",
    "relation": "same_model",
    "same_model": True,
    "require_different_model": False,
}


def reader_settings(mode: str, *, timeout: float = 6.0) -> ImageReaderSettings:
    return ImageReaderSettings(
        mode=mode,  # type: ignore[arg-type]
        provider_id="local",
        role="audit",
        require_different_model=False,
        timeout_seconds=timeout,
        max_calls=1,
    )


def planner_with(mode: str, *, timeout: float = 6.0) -> Any:
    fields = LanguageFieldsSettings(
        mode="required" if mode == "judge" else "off",
        max_quote_characters=64,
        authority=(),
        reviewed_second_reader=ReviewedSecondReaderSettings(
            mode="off",
            provider_id="local",
            role="audit",
            require_different_model=False,
            timeout_seconds=1.0,
        ),
        image_reader=reader_settings(mode, timeout=timeout),
    )
    return PLANNER.model_copy(update={"language_fields": fields})


class Judge:
    """Labelled double of the judge: one scripted verdict per image-number question."""

    def __init__(self, affirmed: tuple[int, ...] = (), *, unknown: tuple[int, ...] = ()) -> None:
        self.affirmed, self.unknown = affirmed, unknown
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *, user_text: str, timeout_seconds: float, **_: Any) -> NegationJudgeReply:
        payload = json.loads(user_text)
        self.calls.append(
            {
                "numbers": [item["object"] for item in payload["keywords"]],
                "timeout": timeout_seconds,
                "veto": READER_REQUEST_ALLOW_CLOUD.get(),
            }
        )

        def verdict(requirement_id: str) -> str:
            number = int(requirement_id.rsplit("-", 1)[1])
            if number in self.unknown:
                return "unknown"
            return "affirmed" if number in self.affirmed else "negated"

        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "verdicts": [
                    {
                        "keyword_id": item["keyword_id"],
                        "verdict": verdict(item["requirement_id"]),
                        "reason": "r",
                    }
                    for item in payload["keywords"]
                ],
            }
        )
        return NegationJudgeReply(
            content=content, sha256=hashlib.sha256(content.encode()).hexdigest(), model="judge"
        )


def built(mode: str, judge: Any, *, timeout: float = 6.0) -> ProductionGenerationStages:
    chosen = enabled_references(pipeline_settings())
    return ProductionGenerationStages(
        settings=chosen,
        planner_settings=planner_with(mode, timeout=timeout),
        planner=object(),
        enhancer=None,
        clients=lambda _generator: GeneratorClients(FakeText(), FakeReference()),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(chosen),
        image_reader=judge,
        image_reader_identity=IDENTITY,
    )


def context(references: int, *, allow_cloud: bool = False) -> StageContext:
    submission = resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, allow_cloud)
    images = tuple(RequestImage(SHA, "image/png", None) for _ in range(references))
    return StageContext(
        job_id=JOB,
        submission=dataclasses.replace(submission, user_references=images or None),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


@pytest.fixture(autouse=True)
def planner_result(monkeypatch: pytest.MonkeyPatch) -> None:
    async def plan_generation_prompt(_service: Any, **_kwargs: Any) -> Any:
        # The tags ledger binds the request text; it states no image number (reader 1 missed it).
        return ledger_with_planner()

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", plan_generation_prompt)


@pytest.mark.asyncio
async def test_a_number_reader_one_missed_stops_the_job_for_review() -> None:
    judge = Judge(affirmed=(2,))
    with pytest.raises(StageReviewError) as stopped:
        await built("judge", judge).plan(context(3))
    assert stopped.value.code == IMAGE_READER_MISMATCH and len(judge.calls) == 1
    assert judge.calls[0]["numbers"] == ["image number 1", "image number 2", "image number 3"]


@pytest.mark.asyncio
async def test_a_request_naming_no_image_plans_normally_with_one_call() -> None:
    judge = Judge()
    outcome = await built("judge", judge).plan(context(2))
    assert outcome.ledger is not None and len(judge.calls) == 1


@pytest.mark.asyncio
async def test_unknown_and_a_missing_reader_stop_for_review() -> None:
    with pytest.raises(StageReviewError) as unknown:
        await built("judge", Judge(unknown=(1,))).plan(context(2))
    assert unknown.value.code == IMAGE_READER_UNKNOWN
    with pytest.raises(StageReviewError) as missing:
        await built("judge", None).plan(context(2))
    assert missing.value.code == IMAGE_READER_UNAVAILABLE


@pytest.mark.asyncio
async def test_a_failed_call_stops_for_review() -> None:
    def broken(**_: Any) -> NegationJudgeReply:
        raise RuntimeError("transport")

    with pytest.raises(StageReviewError) as stopped:
        await built("judge", broken).plan(context(2))
    assert stopped.value.code == "image_reader_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "references"), [("off", 2), ("judge", 0)])
async def test_off_and_no_attached_image_make_no_call(mode: str, references: int) -> None:
    judge = Judge(affirmed=(1,))
    outcome = await built(mode, judge).plan(context(references))
    assert outcome.ledger is not None and judge.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [True, False])
async def test_the_requests_cloud_veto_and_the_profile_timeout_reach_the_call(
    allow_cloud: bool,
) -> None:
    judge = Judge()
    await built("judge", judge, timeout=1.5).plan(context(2, allow_cloud=allow_cloud))
    assert judge.calls[0]["veto"] is allow_cloud and judge.calls[0]["timeout"] == 1.5


@pytest.mark.asyncio
async def test_a_plan_stage_review_ends_the_real_job_needs_review_with_no_candidate(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path)
    judge = Judge(affirmed=(2,))
    with pytest.raises(StageReviewError) as stopped:
        await built("judge", judge).plan(context(3))
    evidence = stopped.value.evidence
    assert evidence is not None

    def stop(_context: Any) -> None:
        raise StageReviewError(IMAGE_READER_MISMATCH, evidence)

    stages.on_plan = stop
    job = await finished(service)
    assert job.state is GenerationJobState.NEEDS_REVIEW
    assert job.reason_code == IMAGE_READER_MISMATCH
    assert job.record["deliverable"] is None and not stages.calls.get("generate_args")
    # The stopped job's record says why: the two sets, the call, the reader.
    assert job.record[IMAGE_READING_RECORD_KEY] == evidence
    assert (evidence["stated"], evidence["confirmed"], evidence["review"]) == (
        [],
        [2],
        IMAGE_READER_MISMATCH,
    )
    assert evidence["reader"]["same_model"] is True and evidence["calls"] == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_a_passing_reading_is_written_to_the_job_record(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    judge = Judge()
    outcome = await built("judge", judge).plan(context(2))
    assert outcome.image_reading is not None
    original = stages.plan

    async def plan(plan_context: StageContext) -> Any:
        return dataclasses.replace(
            await original(plan_context), image_reading=outcome.image_reading
        )

    stages.plan = plan  # type: ignore[method-assign]
    job = await finished(service)
    assert job.record[IMAGE_READING_RECORD_KEY] == outcome.image_reading
    assert job.record[IMAGE_READING_RECORD_KEY]["review"] is None
    await service.aclose()


@pytest.mark.asyncio
async def test_the_plan_outcome_carries_the_reading_of_every_exit() -> None:
    passed = await built("judge", Judge()).plan(context(2))
    assert passed.image_reading is not None
    assert (passed.image_reading["calls"], passed.image_reading["attached_images"]) == (1, 2)
    none_attached = await built("judge", Judge()).plan(context(0))
    empty = none_attached.image_reading
    assert empty is not None and (empty["calls"], empty["review"]) == (0, None)
    assert (await built("off", Judge()).plan(context(2))).image_reading is None
    for judge, code in (
        (Judge(unknown=(1,)), IMAGE_READER_UNKNOWN),
        (None, IMAGE_READER_UNAVAILABLE),
    ):
        with pytest.raises(StageReviewError) as stopped:
            await built("judge", judge).plan(context(2))
        assert stopped.value.evidence is not None and stopped.value.evidence["review"] == code


def test_a_stage_review_ends_the_job_needs_review_and_never_failed() -> None:
    assert _incident_terminal(
        cancelled=False,
        deadline=False,
        shutdown=False,
        failure=None,
        candidates=0,
        review="image_reader_mismatch",
    ) == (GenerationJobState.NEEDS_REVIEW, "image_reader_mismatch")
    # A real failure, a cancel or a shutdown still outrank a review.
    for kwargs, state in (
        ({"failure": "boom"}, GenerationJobState.FAILED),
        ({"cancelled": True}, GenerationJobState.CANCELLED),
        ({"shutdown": True}, GenerationJobState.FAILED),
    ):
        base: dict[str, Any] = {
            "cancelled": False,
            "deadline": False,
            "shutdown": False,
            "failure": None,
            "candidates": 0,
            "review": "image_reader_mismatch",
        }
        base.update(kwargs)
        assert _incident_terminal(**base)[0] is state


def test_a_stage_review_code_outside_the_closed_shape_is_replaced() -> None:
    assert StageReviewError("Not A Code!").code == "stage_review"
    assert StageReviewError("image_reader_mismatch").code == "image_reader_mismatch"
