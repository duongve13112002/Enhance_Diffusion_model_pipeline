"""R3-ROUTE-A-W2 in the orchestrator: the route-A stage between planning and the one freeze.

Labelled doubles only (``ScriptedStages`` with a scripted stage and the GEN-RETRIEVAL service
double); nothing here is live inference or a live Claude call. Pre-mortem items covered: the stage
runs before the one retrieval (D2), a stage failure or overrun caps catalogue retrieval,
mode off has no stage call and no record key, a resumed job never runs the stage
again, a cancelled job stays cancelled.

Invariant under test: the stage is called exactly when ``retrieval.concept_selection`` is set and
the keyword set exists, exactly once per fresh job, before ``retrieve``; its record lands in
``job.json`` whatever the outcome; its picks reach the retrieval call and nothing else does.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_selection_schema import (
    ConceptSelectionRecord,
    StageFailureRecord,
    assets_outside_pick,
    parse_record,
)
from image_correction.generation_concept_selection import (
    PICKED,
    POOL_EMPTY,
    POOL_UNAVAILABLE,
    RESUMED_JOB,
    STAGE_ERROR,
    STAGE_OVERRUN,
    STAGE_TIMEOUT,
    ConceptPick,
    ConceptSelection,
    ConceptSelectionStage,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_references import build_generation_bundle
from image_correction.generation_retrieval import retrieve_generation_references
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings
from tests.unit.route_a_doubles import (
    ORIGINAL_SHA,
    PoolDouble,
    concept,
    keyword,
    same,
    selection_settings,
    stage_for,
)
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    PAIR,
    dated,
    finished,
    no_sleep,
    retrieval_setup,
    submit,
)
from tests.unit.test_generation_resume_pipeline import crash, crash_with_hook, job_of, restart
from tests.unit.test_generation_retrieval import (
    Service,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)
from tests.unit.test_route_a_retrieval import V3Service

State = GenerationJobState
ROLE = "concept_select_primary"
POOL = "d" * 64
RECORD = {
    "label": "experimental_claude_route_a",
    "qwen_2b_evidence": False,
    "calls_dispatched": 1,
    "calls_ok": 1,
}


def route_a_setup(*, on: bool = True, **selection: Any) -> tuple[Any, ScriptedStages, Service]:
    """Retrieval ``auto`` over the labelled service double; the block only when ``on``."""

    keyword_set = _keyword_set(PAIR)
    service = V3Service(_refs(keyword_set))
    block = {"concept_selection": selection_settings(**selection)} if on else {}
    settings = pipeline_settings(retrieval=retrieval_settings(**block))
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    stages.plan_text = PAIR
    return settings, stages, service


def one_pick(stages: ScriptedStages) -> ConceptPick:
    keyword_set = _keyword_set(PAIR)
    first = keyword_set.requested[0]
    pick = ConceptPick(
        first.keyword_id, first.requirement_id, "concept-cat", "Cat", POOL, ("asset-cat",)
    )
    stages.concept_selection = ConceptSelection({first.requirement_id: pick})
    return pick


@pytest.mark.parametrize("required", [True, False], ids=["required", "optional"])
@pytest.mark.asyncio
async def test_catalogue_stage_error_caps_the_final_verdict(tmp_path: Path, required: bool) -> None:
    settings, stages, knowledge = route_a_setup()
    settings = settings.model_copy(
        update={"retrieval": settings.retrieval.model_copy(update={"catalogue_required": required})}
    )
    stages.settings = settings

    async def fail(_context: Any) -> None:
        raise RuntimeError("selector unavailable")

    stages.on_select = fail
    service, _, _ = dated(tmp_path, settings, stages)
    try:
        job = await finished(service, n=1)
        assert job.state is not State.COMPLETED
        assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
        assert set(job.record["retrieval"]["catalogue_selection"].values()) == {STAGE_ERROR}
        assert not knowledge.requests
    finally:
        await service.aclose()


@given(st.sampled_from([STAGE_ERROR, STAGE_TIMEOUT, "pool_unavailable", "provider_timeout"]))
def test_a_failed_catalogue_requirement_cannot_clear_its_bound_cap(code: str) -> None:
    settings, _, _ = route_a_setup()
    outcome = retrieve_generation_references(
        _keyword_set(PAIR),
        settings=settings.retrieval,
        client_factory=lambda: pytest.fail("a keyword with no pick must not freeze"),
        job_id="gen-job-1",
        now=NOW,
        horizon=NOW,
        generator_max_reference_images=1,
        cloud_route=False,
    )
    body = outcome.bundle.model_dump(exclude={"sha256"})
    body["catalogue_selection"] = tuple(
        (item.requirement_id, code) for item in outcome.bundle.keywords if item.status == "request"
    )
    with pytest.raises(ValueError, match="must carry its retrieval cap"):
        build_generation_bundle(body)
    body["cap_reasons"] = ("retrieval_unavailable",)
    assert build_generation_bundle(body).cap_reasons == ("retrieval_unavailable",)


@pytest.mark.asyncio
async def test_the_stage_runs_once_before_the_one_freeze_and_its_record_lands_in_the_job(
    tmp_path: Path,
) -> None:
    settings, stages, _ = route_a_setup()
    stages.concept_records["*"] = dict(RECORD)
    stages.concept_selection = ConceptSelection(
        {}, {item.requirement_id: POOL_EMPTY for item in _keyword_set(PAIR).requested}
    )
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert job.state is State.COMPLETED, job.record
    names = stages.names()
    assert names.count("select_concepts") == 1 and names.count("retrieve") == 1
    assert names.index("plan") < names.index("select_concepts") < names.index("retrieve")
    assert job.record["concept_selection"] == RECORD
    assert job.record["concept_selection"] is not stages.concept_records["*"]
    entry = next(item for item in job.record["timeline"] if item["stage"] == "concept_selection")
    assert entry["started_at"] is not None and entry["finished_at"] >= entry["started_at"]
    await service.aclose()


@pytest.mark.asyncio
async def test_pick_and_empty_result_both_reach_retrieval(tmp_path: Path) -> None:
    settings, stages, _ = route_a_setup()
    pick = one_pick(stages)
    sent: list[Any] = []
    original = stages.retrieve

    def spy(context: Any, plan: Any, **kwargs: Any) -> Any:
        sent.append(plan.concept_selection)
        return original(context, plan, **kwargs)

    stages.retrieve = spy  # type: ignore[method-assign]
    service, _, _ = dated(tmp_path, settings, stages)
    await finished(service, n=1)
    assert sent and sent[0] is not None
    assert [item.concept_id for item in sent[0].route_a_picks()] == [pick.concept_id]

    # An empty return still carries selection evidence for the configured route.
    settings, stages, _ = route_a_setup()
    sent.clear()
    original = stages.retrieve
    stages.retrieve = spy  # type: ignore[method-assign]
    other, _, _ = dated(tmp_path / "empty", settings, stages)
    await finished(other, n=1)
    assert sent == [ConceptSelection({})]
    await service.aclose()
    await other.aclose()


@pytest.mark.parametrize(
    ("behaviour", "code"),
    [
        pytest.param("overrun", STAGE_TIMEOUT, id="overrun"),
        pytest.param("error", STAGE_ERROR, id="error"),
    ],
)
@pytest.mark.asyncio
async def test_a_stage_overrun_or_error_caps_catalogue_retrieval_and_leaves_legacy_available(
    tmp_path: Path, behaviour: str, code: str
) -> None:
    # A one-second stage that still holds the worst case (the wait, 4 pool requests and 3 calls).
    settings, stages, knowledge = route_a_setup(
        stage_seconds=1,
        pool_timeout_seconds=0.1,
        pool_retry_interval_seconds=0.05,
        catalogue_wait_seconds=0.15,
        call_timeout_seconds=0.1,
    )
    stages.concept_records["*"] = dict(RECORD)
    one_pick(stages)

    async def fail(_context: Any) -> None:
        if behaviour == "overrun":
            await asyncio.sleep(1.4)
        raise RuntimeError("stage bug")

    stages.on_select = fail
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert job.state is not State.COMPLETED, job.record
    assert job.record["concept_selection"]["stage_outcome"] == code
    assert job.record["retrieval"]["references"] == 0
    assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
    assert set(job.record["retrieval"]["catalogue_selection"].values()) == {code}
    assert not knowledge.requests
    assert stages.calls["generate_args"][0][2] == ()
    assert stages.names().count("retrieve") == 1
    await service.aclose()

    # Legacy mode still has the cosine path. A selector failure cannot put a catalogue job on it.
    legacy, legacy_stages, _ = retrieval_setup()
    legacy_service, _, _ = dated(tmp_path / "legacy", legacy, legacy_stages)
    legacy_job = await finished(legacy_service, n=1)
    assert legacy_job.state is State.COMPLETED, legacy_job.record
    assert legacy_job.record["retrieval"]["references"] > 0
    assert legacy_stages.names().count("retrieve") == 1
    assert "select_concepts" not in legacy_stages.names()
    await legacy_service.aclose()


@pytest.mark.asyncio
async def test_a_stage_that_fails_before_any_record_still_names_its_label_and_code(
    tmp_path: Path,
) -> None:
    settings, stages, _ = route_a_setup()

    def fail(_context: Any) -> None:
        raise RuntimeError("stage bug")

    stages.on_select = fail
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert job.state is not State.COMPLETED, job.record
    assert job.record["concept_selection"] == {
        "label": "experimental_claude_route_a",
        "evidence_class": "experimental_claude_route_a",
        "qwen_2b_evidence": False,
        "arm_role": "concept_select_primary",
        "window_decision": "439",
        "stage_outcome": STAGE_ERROR,
    }
    parsed = parse_record(job.record["concept_selection"])
    assert isinstance(parsed, StageFailureRecord) and parsed.stage_outcome == STAGE_ERROR
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_that_leaves_no_record_leaves_the_key_out(tmp_path: Path) -> None:
    settings, stages, _ = route_a_setup()
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert job.state is not State.COMPLETED and "concept_selection" not in job.record
    assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
    await service.aclose()


@pytest.mark.asyncio
async def test_mode_off_never_calls_the_stage_and_writes_no_key(tmp_path: Path) -> None:
    settings, stages, _ = route_a_setup(on=False)
    stages.concept_records["*"] = dict(RECORD)  # a record that must never be read
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert job.state is State.COMPLETED, job.record
    assert "select_concepts" not in stages.names() and "concept_selection" not in job.record
    assert all(item["stage"] != "concept_selection" for item in job.record["timeline"])
    await service.aclose()


@pytest.mark.asyncio
async def test_retrieval_off_never_calls_the_stage(tmp_path: Path) -> None:
    settings = pipeline_settings(
        retrieval=retrieval_settings(concept_selection=selection_settings()).model_copy(
            update={"mode": "off"}
        )
    )
    stages = ScriptedStages(settings)
    service, _, _ = dated(tmp_path, settings, stages)

    job = await finished(service, n=1)

    assert "select_concepts" not in stages.names() and "concept_selection" not in job.record
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resumed_job_never_runs_the_stage_again(tmp_path: Path) -> None:
    settings, stages, service = route_a_setup()
    crashed = await crash(tmp_path, at="prepare", settings=settings, stages=stages)
    assert stages.names().count("select_concepts") == 1

    second = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    second.plan_text = PAIR
    restarted, second, _ = await restart(crashed, tmp_path, stages=second)

    assert "select_concepts" not in second.names() and "retrieve" not in second.names()
    await restarted.aclose()


@pytest.mark.asyncio
async def test_a_cancel_during_the_stage_is_cancelled_and_never_retrieves(tmp_path: Path) -> None:
    settings, stages, _ = route_a_setup()
    entered = asyncio.Event()

    async def hold(_context: Any) -> None:
        entered.set()
        await asyncio.Event().wait()

    stages.on_select = hold
    service, _, _ = dated(tmp_path, settings, stages)
    job = await submit(service, n=1)
    await asyncio.wait_for(entered.wait(), timeout=10)

    final = await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()

    assert final.state is State.CANCELLED
    assert "retrieve" not in stages.names()
    await service.aclose()


class RealStageStages(ScriptedStages):
    """``ScriptedStages`` whose concept stage is the REAL stage over the real SQLite ledger.

    Labelled doubles remain for Claude (``ScriptedClaude``), the pool and the freeze service; the
    stage, its ledger admission and its record are the production code. ``hold`` runs after the
    stage and lets a test crash the service inside the stage.
    """

    def __init__(
        self,
        settings: Any,
        stage: ConceptSelectionStage,
        service: Service,
        *,
        keywords: int = 1,
        hold: Any = None,
    ) -> None:
        super().__init__(settings, retrieval_client_factory=lambda: _client(service))
        self.stage = stage
        self.records: dict[str, Any] = {}
        self.keywords = keywords
        self.hold = hold
        self.plan_text = PAIR

    async def select_concepts(self, context: Any, plan: Any) -> ConceptSelection:
        self._log("select_concepts", context)
        record = self.stage.new_record()
        self.records[context.job_id] = record
        selection = await self.stage.select(
            job_id=context.job_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL_SHA,
            keywords=[keyword(index) for index in range(1, self.keywords + 1)],
            record=record,
        )
        if self.hold is not None:
            await self.hold()
        return selection

    def concept_selection_record(self, job_id: str) -> Any:
        record = self.records.get(job_id)
        return None if record is None else record.as_record()


@pytest.mark.parametrize("required", [True, False], ids=["required", "optional"])
@pytest.mark.asyncio
async def test_caught_pool_failure_caps_catalogue_retrieval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, required: bool
) -> None:
    settings, stages, knowledge = route_a_setup()
    settings = settings.model_copy(
        update={"retrieval": settings.retrieval.model_copy(update={"catalogue_required": required})}
    )
    stages.settings = settings
    selector, _, transport, pool = stage_for(
        tmp_path / "stage", pool=PoolDouble(error="unavailable")
    )

    async def select(context: Any, plan: Any) -> ConceptSelection:
        record = selector.new_record()
        outcome = await selector.select(
            job_id=context.job_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL_SHA,
            keywords=plan.keyword_set.requested,
            record=record,
        )
        stages.concept_records[context.job_id] = record.as_record()
        return outcome

    monkeypatch.setattr(stages, "select_concepts", select)
    service, _, _ = dated(tmp_path / "service", settings, stages)
    try:
        job = await finished(service, n=1)
        assert not transport.calls and not knowledge.requests
        assert len(pool.requests) == len(_keyword_set(PAIR).requested) > 0
        assert job.state is not State.COMPLETED, job.record
        assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
        assert set(job.record["retrieval"]["catalogue_selection"].values()) == {POOL_UNAVAILABLE}
    finally:
        await service.aclose()
        await selector.close()


@pytest.mark.asyncio
async def test_a_pick_cannot_clear_a_failed_siblings_retrieval_cap(tmp_path: Path) -> None:
    settings, stages, knowledge = route_a_setup()
    pick = one_pick(stages)
    other = _keyword_set(PAIR).requested[1]
    stages.concept_selection = ConceptSelection(
        {pick.requirement_id: pick}, {other.requirement_id: POOL_UNAVAILABLE}
    )
    service, _, _ = dated(tmp_path, settings, stages)
    try:
        job = await finished(service, n=1)
        assert len(knowledge.requests) == 1
        assert job.state is not State.COMPLETED, job.record
        assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
        assert job.record["retrieval"]["catalogue_selection"] == {
            pick.requirement_id: PICKED,
            other.requirement_id: POOL_UNAVAILABLE,
        }
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a_crash_inside_the_stage_never_spends_the_jobs_route_a_calls_again(
    tmp_path: Path,
) -> None:
    settings, _, service = route_a_setup()
    stage, store, claude, pool = stage_for(
        tmp_path / "stage",
        same("C1", of=1),
        same("C1", of=1),
        pool=PoolDouble(default=[concept(1)]),
    )
    entered = asyncio.Event()

    async def hold() -> None:
        entered.set()
        await asyncio.Event().wait()

    first = RealStageStages(settings, stage, service, hold=hold)
    crashed = await crash_with_hook(tmp_path / "first", first, entered, settings)
    # The crash left the job in the retrieval phase with one settled route-A call on the ledger.
    assert job_of(crashed).state is State.RETRIEVING
    assert len(claude.calls) == 1
    assert store.escalation_role_reservations(crashed.job_id, ROLE) == 1

    second = RealStageStages(settings, stage, service)
    restarted, second, _ = await restart(
        crashed, tmp_path / "second", stages=second, clock=lambda: NOW, sleep=no_sleep
    )

    job = job_of(crashed)
    block = job.record["concept_selection"]
    assert second.names().count("select_concepts") == 1 and second.names().count("retrieve") == 1
    assert len(claude.calls) == 1 and len(pool.requests) == 1  # no pool request, no new call
    assert store.escalation_role_reservations(crashed.job_id, ROLE) == 1
    assert block["refusal"] == RESUMED_JOB and block["calls_dispatched"] == 0
    assert block["ledger_calls"] == 1
    assert [row["outcome"] for row in block["keywords"]] == [RESUMED_JOB]
    assert job.state is not State.COMPLETED, job.record
    assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
    await restarted.aclose()


@pytest.mark.asyncio
async def test_a_stage_overrun_after_a_pick_leaves_no_row_claiming_the_pick(
    tmp_path: Path,
) -> None:
    # The second keyword's call hangs until the one-second stage is cut off; the first keyword
    # was picked, but the pipeline then retrieves WITHOUT any pick, so the job must say so.
    settings, _, service = route_a_setup(
        stage_seconds=1,
        pool_timeout_seconds=0.1,
        pool_retry_interval_seconds=0.05,
        catalogue_wait_seconds=0.15,
        call_timeout_seconds=0.1,
    )
    stage, store, claude, _ = stage_for(
        tmp_path / "stage",
        same("C1", of=1),
        30.0,
        pool=PoolDouble(default=[concept(1, ["asset-1a", "asset-1b"])]),
    )
    stages = RealStageStages(settings, stage, service, keywords=2)
    dated_service, _, _ = dated(tmp_path / "svc", settings, stages)

    job = await finished(dated_service, n=1)

    assert job.state is not State.COMPLETED, job.record
    assert "retrieval_unavailable" in job.record["retrieval"]["cap_reasons"]
    block = job.record["concept_selection"]
    assert block["stage_outcome"] == STAGE_TIMEOUT
    assert [row["outcome"] for row in block["keywords"]] == [STAGE_OVERRUN, STAGE_TIMEOUT]
    assert all(row["bound_assets"] == [] for row in block["keywords"])
    assert all(c["asset_ids"] == [] for row in block["keywords"] for c in row["candidates"])
    assert [row["calls"] for row in block["keywords"]] == [1, 1]
    assert block["calls_dispatched"] == 2 and block["ledger_calls"] == 2
    assert len(claude.calls) == 2 and block["calls_ok"] == 1
    parsed = parse_record(block)
    assert isinstance(parsed, ConceptSelectionRecord) and assets_outside_pick(parsed) == {}
    assert PICKED not in {row["outcome"] for row in block["keywords"]}
    assert store.escalation_role_reservations(job.job_id, ROLE) == 2
    await dated_service.aclose()
