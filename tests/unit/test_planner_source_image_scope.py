"""PLANIMG (decision 1069): ``include_source_image`` applies to a call that carries a source image.

Invariant under test: with the key on, the planner is shown SOURCE exactly when the call has it. A
text-to-image job owes no image and plans from the text-only prompt; an edit whose image was lost
is refused by name before admission and before any provider call. The key off, and an edit with its
image under the key on, keep every prompt, request and record byte of commit 81e4df0b (the pinned
digests below were printed by this module's own helpers on that commit).

Attack classes: identity and binding (lost image, false image claim), concurrency and lifecycle
(mixed jobs on one service, repair and fresh calls, slots after a refusal), protocol (no image part
in the provider request) and failures (names, unchanged profiles). Every provider is a labelled CPU
double; nothing here is live inference.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from image_correction import generation_pipeline_runtime, generation_retrieval
from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_planning import plan_generation_prompt, planner_evidence
from image_correction.generation_retrieval import plan_caller_enhanced_keywords
from image_correction.prompts import PromptRole
from image_correction.qwen_client import AsyncQwenClient, OwnedRawResponse
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import PLANNER_SOURCE_IMAGE_MISSING_CODE as MISSING
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerProviderCompletion,
    PlannerProviderKind,
    PlannerSourceImageMissingError,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_generation_batch_e1_pipeline import INPUT, image
from tests.unit.test_generation_input_edit_intent import planning_source
from tests.unit.test_generation_original_dispatch_1050 import (
    REFUSED_PAYLOAD,
    QwenDouble,
    keys,
    local_pipeline,
    qwen_provider,
    run_job,
    unavailable,
)
from tests.unit.test_generation_pipeline_runtime import (
    PLANNER,
    context,
    enabled_references,
    pipeline_settings,
    stages,
)
from tests.unit.test_generation_planner import entity_reply, envelope
from tests.unit.test_generation_planner_rejection_dispatch import RecordingGenerator, job_pipeline
from tests.unit.test_planner_fresh_attempts import (
    LabelledClaudeDouble,
    captured_reply,
    plan_args,
    repaired_reply,
    skipped_reply,
)
from tests.unit.test_requirement_planner import descriptor

TEXT = "Replace the lamp with a lantern."
ENHANCED = "Replace the lamp with a red paper lantern."
SOURCE_KEY = "source_image_shown"

# (include_source_image, has an image, edit) -> digest of every rendered prompt, on 81e4df0b.
# The two edit-with-image rows are from 21ac7de9 (decision 1137): such an edit asks for anchor
# roles when the language fields are required, whether or not the image is shown. Every edit row
# here and below moved with the keep-clause rule (revisions V62 to V65); no other row did.
FROZEN_PROMPTS: dict[tuple[bool, bool, bool], str] = {
    (False, False, False): "fa4b129ac3be37a1be515d1e5215b4443b74138882855ba71a628886b11b43f0",
    (False, False, True): "db9d7d2fce3f9d07060df645b0a85b6e2137e00a408b388712a2c926aa99ebea",
    (False, True, False): "fa4b129ac3be37a1be515d1e5215b4443b74138882855ba71a628886b11b43f0",
    (False, True, True): "aada152a01d196b6856fb15a6d3569e5c73cef0d1079369d4c23cc8c81c1ec29",
    (True, True, False): "ec4ba18808254409eb47409c62a4ac5c76d2f42949f9ddf2612a8eb465104d6a",
    (True, True, True): "4e7722913c908f7271e39958a59ef4037f9351ba269f23df13dcc36b348a6cf6",
}
# (include_source_image, edit with its image) -> digest of the provider request and job record.
FROZEN_JOBS: dict[tuple[bool, bool], str] = {
    (False, False): "db491c43b83f5fb5a089d4759e3348bc5579bbd1f33429ac4d1adbd7a0c3508f",
    (False, True): "d1f53bf72d52510f618a4504d641282b4a3f1e4ae2ee3e233206c888e1e0138b",
    (True, True): "635e3abfa42c1d7825b6d3bfe2848fefcc56c45350deaeaead0351690b259c0c",
}


def work(*, has_image: bool, edit: bool, request_id: str = "scope-1") -> Any:
    return RequirementPlanningInvocation(
        request_id=request_id,
        allow_cloud=False,
        original_prompt=envelope(TEXT, role=PromptRole.ORIGINAL),
        enhanced_prompt=None,
        source_image=planning_source() if has_image else None,
        edit_instruction=edit,
    )


def prompts(include: bool, has_image: bool, edit: bool) -> list[RenderedPlannerPrompt]:
    return [
        render_requirement_planner_prompt(
            work(has_image=has_image, edit=edit),
            attempt=attempt,
            previous_content="{}" if attempt is PlannerAttemptKind.REPAIR else None,
            include_source_image=include,
            language_fields=fields,
            count_noun=fields,
            relation=fields,
            wire_revision=cast(Any, wire),
        )
        for wire in ("v15", "v16")
        for attempt in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR)
        for fields in (False, True)
    ]


def digest(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def prompts_digest(items: list[RenderedPlannerPrompt]) -> str:
    return digest(
        [
            [
                item.stage,
                item.system_text,
                item.user_text,
                item.response_schema,
                item.prompt_revision,
                item.sha256,
                item.include_source_image,
                item.wire_revision,
                item.fresh_ordinal,
            ]
            for item in items
        ]
    )


class LocalWire:
    """Labelled double of the local inference client: records every request it is sent."""

    def __init__(self, *excerpts: str) -> None:
        self.excerpts = excerpts or (TEXT,)  # The reply of each call, in call order.
        self.requests: list[dict[str, Any]] = []

    async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
        content = entity_reply(((0, self.excerpts[len(self.requests)]),))
        self.requests.append(kwargs)
        return OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage=kwargs["stage"],
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            utf8_bytes=len(content.encode()),
            response_id="double-response",
            model=descriptor(PlannerProviderKind.LOCAL).model_id,
            finish_reason="stop",
        )


def wired_stages(
    include: bool, wire: LocalWire | None = None, settings: Any = None
) -> tuple[Any, LocalWire]:
    wire = LocalWire() if wire is None else wire

    @asynccontextmanager
    async def lease(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, wire)

    service = make_requirement_planner_service(
        primary=QwenRequirementPlannerProvider(
            descriptor=descriptor(PlannerProviderKind.LOCAL),
            client_context=lease,
            request_timeout_seconds=30.0,
        ),
        include_source_image=include,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    runtime, _, _ = stages(planner=service, settings=settings)
    # Production builds the service and the stages from one profile; so does this rig.
    runtime._planner_settings = PLANNER.model_copy(update={"include_source_image": include})
    return runtime, wire


async def planned(include: bool, edit: bool) -> tuple[Any, dict[str, Any]]:
    """One job through the generation stages: its outcome and the one request it sent."""

    runtime, wire = wired_stages(include)
    base = context(TEXT)
    if edit:
        base = replace(
            base,
            submission=replace(base.submission, input_image=image(INPUT)),
            planning_source=planning_source(),
        )
    outcome = await runtime.plan(base)
    (request,) = wire.requests
    return outcome, request


def job_digest(outcome: Any, request: dict[str, Any]) -> str:
    return digest(
        {
            "record": outcome.evidence,
            "ledger": outcome.ledger.sha256,
            "system": request["system_text"],
            "user": request["user_text"],
            "schema": request["response_schema"],
            "images": [hashlib.sha256(item.data).hexdigest() for item in request["images"]],
            "stage": request["stage"],
        }
    )


@pytest.mark.parametrize("case", list(FROZEN_PROMPTS))
def test_frozen_prompts_keep_their_bytes(case: tuple[bool, bool, bool]) -> None:
    assert prompts_digest(prompts(*case)) == FROZEN_PROMPTS[case]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(FROZEN_JOBS))
async def test_frozen_jobs_keep_their_request_and_record_bytes(case: tuple[bool, bool]) -> None:
    outcome, request = await planned(*case)
    assert SOURCE_KEY not in outcome.evidence
    assert job_digest(outcome, request) == FROZEN_JOBS[case]


def test_a_text_only_call_renders_the_same_prompt_under_both_profile_values() -> None:
    shown = prompts(True, False, False)
    assert shown == prompts(False, False, False)
    assert all(not item.include_source_image for item in shown)
    assert all("source_image" not in json.loads(item.user_text) for item in shown)


@pytest.mark.asyncio
async def test_a_generation_job_plans_from_text_under_a_profile_that_shows_the_source() -> None:
    """The measured failure (job G02): refused in 3.3 s with no provider call."""

    outcome, request = await planned(True, False)
    plain, plain_request = await planned(False, False)
    assert request["images"] == () and "source_image" not in json.loads(request["user_text"])
    # Only the per-run request limits may differ between the two calls.
    for key in ("system_text", "user_text", "response_schema", "images", "stage"):
        assert request[key] == plain_request[key]
    assert outcome.ledger == plain.ledger and outcome.ledger_trusted
    assert outcome.ledger.edit_job is None
    # The record says no image was shown although the profile asks for one.
    assert outcome.evidence == {**plain.evidence, SOURCE_KEY: False}
    assert plain.evidence == planner_evidence(plain.ledger)


@pytest.mark.asyncio
async def test_an_edit_still_shows_its_source_under_the_same_profile() -> None:
    outcome, request = await planned(True, True)
    (attached,) = request["images"]
    assert attached.label == "SOURCE" and attached.data == INPUT
    assert json.loads(request["user_text"])["source_image"]["sha256"] == attached.sha256
    assert outcome.ledger.edit_job == "edit-v1"


@pytest.mark.asyncio
async def test_an_edit_that_lost_its_source_is_refused_by_the_job_facts() -> None:
    runtime, wire = wired_stages(True)
    base = context(TEXT)
    with pytest.raises(StageFailureError, match="planner_source_binding_mismatch"):
        await runtime.plan(
            replace(base, submission=replace(base.submission, input_image=image(INPUT)))
        )
    assert wire.requests == []


def test_the_merged_route_keeps_its_own_record() -> None:
    runtime, _ = wired_stages(True)
    assert runtime._source_not_shown(context(TEXT)) is True
    runtime._merged = object()  # The merged call derives its image from the request itself.
    assert runtime._source_not_shown(context(TEXT)) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("include", [False, True])
@pytest.mark.parametrize("route", ["cloud_rejected", "local_rejected", "unavailable", "stopped"])
async def test_a_failed_text_plan_records_that_no_image_was_shown(
    tmp_path: Path, route: str, include: bool
) -> None:
    generator = RecordingGenerator()
    service: Any
    if route == "cloud_rejected":
        service = job_pipeline(tmp_path, generator)
    else:
        reply = unavailable("deadline") if route == "unavailable" else REFUSED_PAYLOAD
        service = local_pipeline(
            tmp_path,
            generator,
            qwen_provider(QwenDouble([reply])),
            settings=keys(a1=route == "local_rejected", a3=route == "unavailable"),
        )
    rig = service._stages
    rig._planner._include_source_image = include
    rig._planner_settings = rig._planner_settings.model_copy(
        update={"include_source_image": include}
    )
    try:
        job = await run_job(service)
    finally:
        await service.aclose()
    evidence = job.record["failure_evidence"]
    assert len(evidence["attempts"]) == 1
    assert (SOURCE_KEY in evidence) is include and evidence.get(SOURCE_KEY, False) is False
    assert len(generator.calls) == (0 if route == "stopped" else 1)
    if route == "stopped":
        assert job.reason_code == "planner_identity_missing"


@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_the_renderer_refuses_an_edit_without_its_source(attempt: PlannerAttemptKind) -> None:
    lost = work(has_image=False, edit=True)
    previous = "{}" if attempt is PlannerAttemptKind.REPAIR else None
    with pytest.raises(PlannerSourceImageMissingError, match=MISSING):
        render_requirement_planner_prompt(
            lost, attempt=attempt, previous_content=previous, include_source_image=True
        )


class GatedProvider:
    """Labelled double that holds every call until ``width`` calls are in flight."""

    def __init__(self, width: int) -> None:
        self.descriptor = descriptor(PlannerProviderKind.LOCAL)
        self.width = width
        self.ready = asyncio.Event()
        self.seen: dict[str, tuple[bool, bool]] = {}

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        invocation, prompt = kwargs["invocation"], kwargs["prompt"]
        self.seen[invocation.request_id] = (
            prompt.include_source_image,
            "source_image" in json.loads(prompt.user_text),
        )
        if len(self.seen) == self.width:
            self.ready.set()
        await asyncio.wait_for(self.ready.wait(), 10)
        content = entity_reply(((0, TEXT),))
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
        )


@pytest.mark.asyncio
async def test_one_service_plans_overlapping_text_and_edit_jobs_and_refuses_a_lost_image() -> None:
    provider = GatedProvider(4)
    service = make_requirement_planner_service(
        primary=provider,
        include_source_image=True,
        max_concurrency=4,
        max_queue_size=0,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    jobs = {f"job-{index}": index % 2 == 1 for index in range(4)}
    running = [
        asyncio.create_task(service.plan(work(has_image=edit, edit=edit, request_id=name)))
        for name, edit in jobs.items()
    ]
    await asyncio.wait_for(provider.ready.wait(), 10)
    # Every slot is taken: a lost image is refused by name, never as a busy planner.
    with pytest.raises(PlannerSourceImageMissingError, match=MISSING):
        await service.plan(work(has_image=False, edit=True, request_id="lost"))
    results = await asyncio.gather(*running)
    assert provider.seen == {name: (edit, edit) for name, edit in jobs.items()}
    assert [item.ledger.edit_job for item in results] == [None, "edit-v1", None, "edit-v1"]
    state = service.snapshot()
    assert (state.admitted, state.rejected) == (4, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(("repair", "fresh"), [(1, 0), (0, 1)])
async def test_every_further_call_of_a_text_job_stays_text_only(repair: int, fresh: int) -> None:
    first = json.dumps(captured_reply() if repair else skipped_reply())
    prompts_by_profile = []
    for include in (False, True):
        provider = LabelledClaudeDouble([first, json.dumps(repaired_reply())])
        service = make_requirement_planner_service(
            primary=provider,
            wire_revision="v16",
            include_source_image=include,
            local_attempts=1,
            max_attempts=2,
            primary_repair_attempts=repair,
            primary_fresh_attempts=fresh,
            language_fields_mode="required",
            language_fields_max_quote_characters=64,
        )
        await service.plan(plan_args().model_copy(update={"source_image": None}))
        assert len(provider.prompts) == 2
        prompts_by_profile.append(provider.prompts)
    assert prompts_by_profile[0] == prompts_by_profile[1]
    assert not any(item.include_source_image for item in prompts_by_profile[1])


@pytest.mark.asyncio
async def test_the_facade_plans_a_text_job_and_keeps_an_edit_an_edit() -> None:
    provider = GatedProvider(1)
    service = make_requirement_planner_service(
        primary=provider, include_source_image=True, primary_repair_attempts=0, max_attempts=1
    )
    for name, source in (("text", None), ("edit", planning_source())):
        ledger = await plan_generation_prompt(
            service,
            request_id=name,
            original_prompt=TEXT,
            allow_cloud=False,
            source_image=source,
        )
        assert (ledger.edit_job is not None) is (source is not None)
    assert provider.seen == {"text": (False, False), "edit": (True, True)}


def two_call_rig(include: bool, *, edit: bool) -> tuple[Any, LocalWire, Any]:
    """Stages that also plan the caller's enhanced prompt, their wire and the job context."""

    settings = enabled_references(pipeline_settings())
    retrieval = settings.retrieval.model_copy(
        update={
            "mode": "auto",
            "keyword_source": "original_plus_caller_enhanced",
            "enhanced_keyword_budget_calls": 1,
        }
    )
    runtime, wire = wired_stages(
        include,
        LocalWire(TEXT, ENHANCED),
        settings.model_copy(update={"retrieval": retrieval}),
    )
    job = context(TEXT, enhanced=ENHANCED)
    if edit:
        job = replace(
            job,
            submission=replace(job.submission, input_image=image(INPUT)),
            planning_source=planning_source(),
        )
    return runtime, wire, job


def request_digest(request: dict[str, Any]) -> str:
    return digest(
        {
            "system": request["system_text"],
            "user": request["user_text"],
            "schema": request["response_schema"],
            "images": [hashlib.sha256(item.data).hexdigest() for item in request["images"]],
            "stage": request["stage"],
        }
    )


# edit -> digest of both requests of a job planned with the key off, on 81e4df0b.
FROZEN_TWO_CALLS: dict[bool, tuple[str, ...]] = {
    False: (
        "b700c9590330886afcd72e8aa43a83000beeb74ff72f68dd207c0630522759a5",
        "6a9c249cb0a53181398d99c0f3514fe5c9c021c8c38799ba250d75e142aa0966",
    ),
    True: (
        "ae2f863ed50b931627b79f4f4978486c76c7707a550b1b7fe0e2a12950d3eb84",
        "6a9c249cb0a53181398d99c0f3514fe5c9c021c8c38799ba250d75e142aa0966",
    ),
}


@pytest.mark.asyncio
async def test_both_planning_calls_of_an_edit_carry_its_source() -> None:
    """Review finding F1: the caller-enhanced prompt of an edit was planned from text."""

    runtime, wire, job = two_call_rig(True, edit=True)
    outcome = await runtime.plan(job)
    assert [len(request["images"]) for request in wire.requests] == [1, 1]
    for request, prompt in zip(wire.requests, (TEXT, ENHANCED), strict=True):
        (attached,) = request["images"]
        user = json.loads(request["user_text"])
        assert attached.label == "SOURCE" and attached.data == INPUT
        assert user["source_image"]["sha256"] == attached.sha256
        assert "object_replace" in json.dumps(request["response_schema"])
        assert prompt in request["user_text"]
    # Every planning call followed the profile, so the record stays silent.
    assert SOURCE_KEY not in outcome.evidence


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", [False, True])
async def test_both_planning_calls_keep_their_bytes_with_the_key_off(edit: bool) -> None:
    runtime, wire, job = two_call_rig(False, edit=edit)
    outcome = await runtime.plan(job)
    assert [request["images"] for request in wire.requests] == [(), ()]
    assert tuple(request_digest(item) for item in wire.requests) == FROZEN_TWO_CALLS[edit]
    assert SOURCE_KEY not in outcome.evidence


@pytest.mark.asyncio
async def test_both_planning_calls_of_a_text_job_stay_text_only_with_the_key_on() -> None:
    runtime, wire, job = two_call_rig(True, edit=False)
    outcome = await runtime.plan(job)
    assert tuple(request_digest(item) for item in wire.requests) == FROZEN_TWO_CALLS[False]
    assert outcome.evidence[SOURCE_KEY] is False


@pytest.mark.asyncio
async def test_an_enhanced_plan_of_an_edit_without_its_source_is_refused_by_name() -> None:
    runtime, wire, _ = two_call_rig(True, edit=True)
    with pytest.raises(PlannerSourceImageMissingError, match=MISSING):
        await plan_caller_enhanced_keywords(
            runtime._planner,
            request_id="lost",
            caller_enhanced_prompt=ENHANCED,
            allow_cloud=False,
            budget_calls=1,
            source_image=None,
            edit_job=True,
        )
    assert wire.requests == []


@pytest.mark.asyncio
async def test_the_stage_names_a_refused_enhanced_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime, wire, job = two_call_rig(True, edit=True)

    async def loses_the_image(*args: Any, **kwargs: Any) -> Any:
        return await plan_caller_enhanced_keywords(*args, **{**kwargs, "source_image": None})

    monkeypatch.setattr(
        generation_pipeline_runtime, "plan_caller_enhanced_keywords", loses_the_image
    )
    with pytest.raises(StageFailureError, match="planner_source_image_misconfigured"):
        await runtime.plan(job)
    assert len(wire.requests) == 1  # Only the first plan; nothing was planned from text.


@pytest.mark.asyncio
@pytest.mark.parametrize("include", [False, True])
async def test_every_retry_of_the_enhanced_plan_follows_the_key(
    monkeypatch: pytest.MonkeyPatch, include: bool
) -> None:
    sent: list[Any] = []

    async def busy(_service: Any, **kwargs: Any) -> Any:
        sent.append(kwargs["source_image"])
        raise PlannerBusyError("queue full")

    monkeypatch.setattr(generation_retrieval, "plan_generation_prompt", busy)
    runtime, _, job = two_call_rig(include, edit=True)
    plan = await plan_caller_enhanced_keywords(
        runtime._planner,
        request_id="retry",
        caller_enhanced_prompt=ENHANCED,
        allow_cloud=False,
        budget_calls=2,
        source_image=job.planning_source,
        edit_job=True,
    )
    assert (plan.source, plan.calls) == ("caller_enhanced_unavailable", 2)
    assert sent == [job.planning_source if include else None] * 2
