"""Scoped text evidence cannot borrow the editor-placed gate's authority."""

import asyncio
import hashlib
import json
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from image_correction import candidate_coordinator
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.candidate_text import (
    CandidateTextChecker,
    FrozenTextPlan,
    ScopedText,
    TextMark,
    TextMarkShadow,
    TextOutcome,
    TextRead,
    TextReads,
    judge_candidate_text,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport
from image_correction.generation_correction import _delivered_text_scope
from image_correction.masking import encode_binary_mask
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.text_check import TextExpectation
from tests.unit import test_candidate_coordinator as coordinator_fixture
from tests.unit import test_correction_pipeline as pipeline_fixture
from tests.unit.test_editor_placed_gate import ScriptedJudge, _answer
from tests.unit.test_editor_placed_pipeline import Doubles, verification
from tests.unit.test_editor_placed_support import editor_authority, support_request
from tests.unit.test_phase2_text_gate import settings as ocr_settings


def test_editor_placed_visual_pass_does_not_supply_active_text_scope() -> None:
    request = support_request(MaskTransport.NONE)
    plan = FrozenTextPlan(
        (ScopedText(TextExpectation("present", "EXIT"), ("q1",), None, False, True),),
        "e" * 64,
        "text_scope_unverified",
    )
    work = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=editor_authority(request),
        text_plan_sha256=plan.sha256,
        host_contact_base_fraction=1.0,
    )
    judge = ScriptedJudge(_answer("no_change"))
    doubles = Doubles(work)
    result = doubles.pipeline(verification("visual", judge)).run(work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(judge.calls) == 1
    assert result.final_candidate is not None
    assert result.text_scope is None and work._text_regions == {}
    candidate = result.final_candidate.descriptor.sha256
    evidence = judge_candidate_text(
        plan, TextReads(candidate, (8, 8), ()), candidate_sha256=candidate, quorum=1
    )
    assert evidence.outcome is TextOutcome.UNVERIFIED
    assert evidence.reason == "text_scope_unverified"


def test_scoped_report_cannot_be_borrowed_from_another_attempt() -> None:
    plan, source, candidate = "a" * 64, "b" * 64, "c" * 64
    job = "correction-job"
    data = {}

    def stored(kind, artifact_id, document):
        payload = json.dumps(document).encode()
        data[artifact_id] = payload
        return SimpleNamespace(
            kind=kind, artifact_id=artifact_id, sha256=hashlib.sha256(payload).hexdigest()
        )

    valid = stored(
        CorrectionArtifactKind.FINAL_REPORT,
        "valid",
        {
            "job_id": job,
            "text_scope": {
                "schema_version": "text-scope/1",
                "plan_sha256": plan,
                "source_sha256": source,
                "candidate_sha256": candidate,
                "size": {"width": 8, "height": 8},
                "regions": {"q1": [1, 1, 3, 4]},
            },
        },
    )
    missing = stored(CorrectionArtifactKind.FINAL_REPORT, "missing", {"job_id": job})
    handoff = SimpleNamespace(text_plan_sha256=plan, candidate_sha256=source, width=8, height=8)
    store = SimpleNamespace(read_artifact=data.__getitem__)

    def selected(report):
        disposition = stored(
            CorrectionArtifactKind.AUTOMATIC_DISPOSITION,
            "disposition",
            {
                "job_id": job,
                "delivered_candidate": {
                    "candidate_sha256": candidate,
                    "result_artifact_id": report.artifact_id,
                    "result_sha256": report.sha256,
                },
            },
        )
        return _delivered_text_scope(store, job, [valid, missing, disposition], candidate, handoff)

    scope = selected(valid)
    assert scope is not None and scope.regions == {"q1": (1, 1, 3, 4)}
    assert selected(missing) is None
    data["valid"] += b" "
    assert selected(valid) is None


@pytest.mark.asyncio
async def test_concurrent_shadow_drains_at_durable_terminal_without_duplicating_reports(
    project_tmp, monkeypatch
) -> None:
    store = coordinator_fixture.job_store(project_tmp)
    jobs = [coordinator_fixture.queue_candidate(store, key) for key in ("shadow-a", "shadow-b")]
    ids = [job.job_id for job in jobs]
    started = {key: asyncio.Event() for key in ids}
    drained = {key: asyncio.Event() for key in ids}
    release = {key: threading.Event() for key in ids}
    source = pipeline_fixture.pipeline_input().edit_request.source

    def execute(context):
        key = context.job_id
        checker = CandidateTextChecker(ocr_settings(), lambda: ())

        async def read(data, **_options):
            assert data == source.data
            started[key].set()
            try:
                await asyncio.Event().wait()
            finally:
                drained[key].set()

        monkeypatch.setattr(checker, "read", read)
        assert TextMarkShadow(checker, 8).start(source, None) is not None
        assert release[key].wait(4)
        if context.cancel_requested():
            return coordinator_fixture.cancelled_result(key)
        return coordinator_fixture.passed_result(key)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(coordinator_fixture.route("sdxl", execute, lambda: None),),
        settings=coordinator_fixture.settings("sdxl"),
        observe_source_marks=True,
    )
    tasks = [
        asyncio.create_task(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))
        for job in jobs
    ]
    try:
        async with asyncio.timeout(9):
            await asyncio.gather(*(event.wait() for event in started.values()))
            cancelled, other = ids
            coordinator.request_cancel(cancelled, expected_etag=store.get_job(cancelled).etag)
            release[cancelled].set()
            assert (await tasks[0]).state is CorrectionJobState.CANCELLED
            assert drained[cancelled].is_set() and not drained[other].is_set()
            release[other].set()
            assert (await tasks[1]).state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
            assert drained[other].is_set()
            records = store.candidates_for_job(other)
            assert len(records) == 1
            report = store.read_artifact(records[0].result_artifact_id)
            assert hashlib.sha256(report).hexdigest() == records[0].result_sha256
            assert json.loads(report)["job_id"] == other
    finally:
        for event in release.values():
            event.set()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_off_coordinator_does_not_enter_or_await_a_shadow_owner(project_tmp, monkeypatch):
    store = coordinator_fixture.job_store(project_tmp)
    job = coordinator_fixture.queue_candidate(store, "off-shadow")

    def unexpected_owner():
        pytest.fail("off mode entered the asynchronous shadow owner")

    monkeypatch.setattr(candidate_coordinator, "own_text_mark_shadow", unexpected_owner)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            coordinator_fixture.route(
                "sdxl", lambda ctx: coordinator_fixture.passed_result(ctx.job_id), lambda: None
            ),
        ),
        settings=coordinator_fixture.settings("sdxl"),
    )
    result = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert result.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert store.get_job(job.job_id) == result


@pytest.mark.parametrize("slow_candidate", [False, True], ids=["completes", "expires"])
@pytest.mark.asyncio
async def test_shadow_drains_after_durable_publish_within_one_read_budget(
    project_tmp, monkeypatch, caplog, slow_candidate
):
    store = coordinator_fixture.job_store(project_tmp)
    job = coordinator_fixture.queue_candidate(store, "shadow-drain")
    published = asyncio.Event()
    candidate_started, candidate_exited = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    receipt = {}
    budget = 0.8
    settings = ocr_settings()
    settings = settings.model_copy(
        update={
            "readers": (settings.readers[0].model_copy(update={"total_deadline_seconds": budget}),)
        }
    )
    checker = CandidateTextChecker(settings, lambda: ())

    async def read(data, *, allow_cloud, deadline_monotonic):
        assert not allow_cloud
        if data == pipeline_fixture.SOURCE_BYTES:
            await published.wait()
            await asyncio.sleep(0.25)
            text_box = (TextMark("SALE", (3, 0, 4, 1)),)
        else:
            assert published.is_set()
            candidate_started.set()
            try:
                if slow_candidate:
                    await asyncio.Event().wait()
                text_box = (TextMark("OTHER", (0, 0, 1, 1)),)
            finally:
                candidate_exited.set()
        return TextReads(hashlib.sha256(data).hexdigest(), (4, 3), (TextRead("reader", text_box),))

    monkeypatch.setattr(checker, "read", read)
    support = Image.new("L", (4, 3))
    support.putpixel((0, 0), 255)
    work = pipeline_fixture.pipeline_input().model_copy(
        update={"diagnostic_support_mask_png": encode_binary_mask(support)}
    )
    pipeline = CorrectionPipeline(
        editor=lambda *_: pipeline_fixture.editor_result(),
        technical_verifier=lambda *_: pipeline_fixture.technical_report(),
        visual_verifier=lambda *_: pipeline_fixture.visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
        text_mark_shadow=TextMarkShadow(checker, 8),
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            coordinator_fixture.route(
                "sdxl",
                lambda ctx: coordinator_fixture._with_job(pipeline.run(work), ctx.job_id),
                lambda: None,
            ),
        ),
        settings=coordinator_fixture.settings("sdxl"),
        observe_source_marks=True,
    )
    admitted = coordinator._run_admitted

    async def mark_published(*args, **kwargs):
        result = await admitted(*args, **kwargs)
        receipt["time"] = loop.time()
        assert store.get_job(job.job_id) == result
        assert result.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert not candidate_started.is_set()
        published.set()
        return result

    monkeypatch.setattr(coordinator, "_run_admitted", mark_published)
    with caplog.at_level("INFO", logger="image_correction.candidate_text"):
        result = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    elapsed = loop.time() - receipt["time"]
    print(f"shadow durable-to-return: {elapsed:.3f}s (read budget {budget:.3f}s)")
    assert candidate_started.is_set() and candidate_exited.is_set()
    assert 0.25 <= elapsed <= budget + 0.15
    assert store.get_job(job.job_id) == result
    evidence = json.loads(caplog.messages[-1].removeprefix("source_mark_shadow "))
    assert evidence["inventory_status"] == "complete"
    assert evidence["shadow_outcome"] == ("unverified" if slow_candidate else "failed")
